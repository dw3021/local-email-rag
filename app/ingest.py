"""Import EML snapshots, transactionally replacing only changed message trees."""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from email import policy
from email.parser import BytesParser
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import re
from time import perf_counter
from uuid import uuid4, uuid5

from bs4 import BeautifulSoup
from psycopg.types.json import Jsonb

from .extract import extract
from .store import tenant

MAX_MAIL = 25 * 1024**2


@dataclass
class Document:
    part: str
    title: str
    sections: list
    status: str
    metadata: dict
    original: str = ""


def addresses(msg, key):
    return [{"name": a.display_name, "address": a.addr_spec.casefold()}
            for h in msg.get_all(key, []) for a in h.addresses]


def parse(msg):
    date = None
    if msg["Date"]:
        try:
            date = parsedate_to_datetime(str(msg["Date"]))
        except (ValueError, TypeError, OverflowError):
            pass
    meta = {"sender": addresses(msg, "from"), "to": addresses(msg, "to"),
            "cc": addresses(msg, "cc"), "date": str(msg.get("Date", "")),
            "message_id": str(msg.get("Message-ID", "")),
            "thread": (str(msg.get("References") or msg.get("In-Reply-To")
                           or msg.get("Message-ID") or "-").split() or ["-"])[0]}
    body = msg.get_body(preferencelist=("plain", "html"))
    original = ""
    if body is not None:
        try:
            original = body.get_content()
        except LookupError:
            original = body.get_payload(decode=True).decode("utf8", "replace")
    original = original.replace("\x00", "")
    text = original
    if body is not None and body.get_content_type() == "text/html":
        soup = BeautifulSoup(original, "html.parser")
        for item in soup.select("script,style,head,blockquote,.gmail_quote"):
            item.decompose()
        text = soup.get_text("\n", strip=True)
    lines = []
    for line in text.splitlines():
        if line == "-- " or re.match(r"^On .+ wrote:$|^-+Original Message-+$", line, re.I):
            break
        if not line.lstrip().startswith(">"):
            lines.append(line)
    title = str(msg.get("Subject", "")).strip() or "(no subject)"
    clean = "\n".join(lines).strip() or title
    docs = [Document("", title, [("Email", clean)], "indexed", meta, original)]
    for index, item in enumerate(msg.walk()):
        if item is body or item.is_multipart():
            continue
        kind = item.get_content_type()
        if not (item.get_filename() or item.is_attachment() or kind.startswith("image/")):
            continue
        name = item.get_filename() or f"part-{index}" + {
            "application/pdf": ".pdf", "text/plain": ".txt", "image/png": ".png",
            "image/jpeg": ".jpg"}.get(kind, "")
        if len(docs) > 25:
            status, sections = "limit", []
        else:
            status, sections = extract(name, item.get_payload(decode=True) or b"")
        docs.append(Document(str(index), name, sections, status, {"mime": kind}))
    sent = date.astimezone(timezone.utc) if date and date.tzinfo else None
    return docs, sent


def split(text):
    # Approximate token budget by words and cap long, unbroken input.
    units = re.findall(r"\S{1,300}\s*", text)
    start = 0
    while start < len(units):
        end = start
        size = 0
        while end < len(units) and end - start < 300 and size < 1450:
            size += len(units[end])
            end += 1
        yield "".join(units[start:end]).strip()
        if end == len(units):
            return
        start = end - min(38, (end - start) // 3)


def prepare(docs, model):
    records, inputs = [], []
    for doc in docs:
        for page, (label, section) in enumerate(doc.sections, 1):
            for text in split(section):
                records.append((doc.part, page, label, text))
                heading = f"{docs[0].title} {doc.title if doc.part else ''} {label}"[:300]
                inputs.append(f"search_document: {heading}\n{text}")
    vectors = []
    for start in range(0, len(inputs), 32):
        vectors.extend(model.embed(inputs[start:start+32]))
    if len(vectors) != len(records) or any(len(v) != 768 for v in vectors):
        raise ValueError("Unexpected embedding shape")
    return zip(records, vectors, strict=True)


def import_one(pool, owner, account, raw, model, encoder, fallback=None, self_addresses=(),
               *, gmail=None):
    if account.startswith("drive:"):
        raise ValueError("The drive: namespace is reserved for Drive files")
    if account.startswith("gmail:") != (gmail is not None):
        raise ValueError("The gmail: namespace is reserved for linked mailboxes")
    if not raw or len(raw) > MAX_MAIL:
        raise ValueError("Message size outside limits")
    msg = BytesParser(policy=policy.default).parsebytes(raw)
    if not msg.keys():
        raise ValueError("Missing headers")
    if gmail:
        # A label change can affect the index even when the MIME bytes are identical.
        key = gmail["gmail_id"]
        metadata = json.dumps(gmail, sort_keys=True).encode()
        digest = hashlib.sha256(raw + metadata).hexdigest()
    else:
        digest = hashlib.sha256(raw).hexdigest()
        message_id = str(msg.get("Message-ID", "")).strip()
        key = message_id or fallback or digest
    if not account.strip() or len(key) > 1000 or len(account) > 128:
        raise ValueError("Invalid source identity")
    root = uuid5(owner, json.dumps([account, key]))
    aliases = sorted({x.strip().casefold() for x in self_addresses if x.strip()})
    with tenant(pool, owner) as db:
        old = db.execute("""SELECT digest,encoder,coalesce(metadata->'self_addresses','[]')
                            FROM documents WHERE id=%s""", (root,)).fetchone()
        if old == (digest, encoder, aliases):
            statuses = db.execute("SELECT status FROM documents WHERE parent=%s", (root,)).fetchall()
            if not any(s in ("failed", "timeout") for s, in statuses):
                counts = Counter(unchanged=1)
                counts.update("attachments_" + s for s, in statuses if s != "indexed")
                return root, counts
    docs, sent = parse(msg)
    meta = docs[0].metadata
    if gmail:
        meta.update(gmail)
        if sent is None:
            sent = datetime.fromtimestamp(int(gmail["internal_date"]) / 1000, timezone.utc)
    meta["self_addresses"] = aliases
    if any(person["address"] in aliases for person in meta["sender"]):
        meta["direction"] = "outgoing"
    return save_documents(pool, owner, account, root, key, digest, encoder, docs, sent, model)


def save_documents(pool, owner, account, root, key, digest, encoder, docs, sent, model):
    """Finish embedding before replacing the previous version in one transaction."""
    prepared = prepare(docs, model)
    counts = Counter()
    with tenant(pool, owner) as db:
        db.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))", (str(root),))
        existing = db.execute("SELECT part FROM documents WHERE id=%s OR parent=%s",
                              (root, root)).fetchall()
        counts["updated" if existing else "imported"] += 1
        counts["removed_attachments"] = len({r[0] for r in existing} - {d.part for d in docs})
        if existing:
            db.execute("""DELETE FROM chunks WHERE document IN
                       (SELECT id FROM documents WHERE id=%s OR parent=%s)""", (root, root))
            db.execute("DELETE FROM documents WHERE id=%s OR parent=%s", (root, root))
        ids = {}
        for doc in docs:
            ids[doc.part] = uuid5(root, doc.part) if doc.part else root
            db.execute("""INSERT INTO documents
                (owner,id,parent,title,body,account,source_key,part,digest,encoder,
                 metadata,sent_at,status,original)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                       (owner, ids[doc.part], root if doc.part else None, doc.title,
                        "\n".join(s[1] for s in doc.sections), account, key, doc.part,
                        digest, encoder, Jsonb(doc.metadata), sent, doc.status, doc.original))
            if doc.part:
                counts["attachments_" + doc.status] += 1
        for ordinal, ((part, page, label, text), vector) in enumerate(prepared):
            db.execute("""INSERT INTO chunks
                (owner,document,page,content,embedding,ordinal,location)
                VALUES (%s,%s,%s,%s,%s::vector,%s,%s)""",
                       (owner, ids[part], page, text, json.dumps(vector, allow_nan=False),
                        ordinal, label))
            counts["chunks_written"] += 1
    return root, counts


def import_folder(pool, owner, account, folder, model, self_addresses=()):
    started = perf_counter()
    stats = Counter(imported=0, updated=0, unchanged=0, failed=0, skipped=0)
    encoder = model.encoder()
    paths = sorted(Path(folder).rglob("*"))
    for index, path in enumerate(paths, 1):
        if not path.is_file() or path.suffix.lower() != ".eml" or path.is_symlink():
            continue
        try:
            if path.stat().st_size > MAX_MAIL:
                stats["skipped"] += 1
                continue
            _, counts = import_one(pool, owner, account, path.read_bytes(), model, encoder,
                                   "path:" + path.relative_to(folder).as_posix(), self_addresses)
            stats.update(counts)
        except Exception as exc:
            stats["failed"] += 1
            print(f"Message {index} failed ({type(exc).__name__})")
    return dict(stats, seconds=round(perf_counter() - started, 3))
