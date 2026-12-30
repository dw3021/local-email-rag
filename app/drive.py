"""Read selected Drive files. Google exports Workspace formats before local extraction."""
from collections import Counter
from datetime import datetime
import json
import re
from uuid import uuid5

from . import google_auth
from .extract import LIMIT, extract
from .google_auth import GoogleError
from .ingest import Document, save_documents
from .store import tenant

SCOPE = "https://www.googleapis.com/auth/drive.readonly"
BASE = "https://www.googleapis.com/drive/v3"
FILE_ID = re.compile(r"[A-Za-z0-9_-]{1,256}")
OFFICE = "application/vnd.openxmlformats-officedocument."
BINARY = {
    OFFICE + "wordprocessingml.document": ".docx",
    OFFICE + "spreadsheetml.sheet": ".xlsx",
    OFFICE + "presentationml.presentation": ".pptx",
    "application/pdf": ".pdf", "text/plain": ".txt", "text/csv": ".csv",
    "image/png": ".png", "image/jpeg": ".jpg", "image/tiff": ".tiff",
    "image/bmp": ".bmp",
}
EXPORT = {
    "application/vnd.google-apps.document": OFFICE + "wordprocessingml.document",
    "application/vnd.google-apps.spreadsheet": OFFICE + "spreadsheetml.sheet",
    "application/vnd.google-apps.presentation": OFFICE + "presentationml.presentation",
}


def source_url(metadata):
    key = metadata.get("drive_id", "")
    if FILE_ID.fullmatch(key) and not metadata.get("simulated"):
        return f"https://drive.google.com/open?id={key}"
    return None


def verify(client, address):
    response = client.get(BASE + "/about", params={"fields": "user(emailAddress)"},
                          timeout=30, allow_redirects=False)
    response.raise_for_status()
    actual = response.json()["user"]["emailAddress"]
    if not actual or actual.casefold() != address.casefold():
        raise GoogleError("The Google account does not match the requested Drive address.")


def prune(db, address, keep):
    # Filter by provider as well as account so legacy EML labels are never removed.
    ids = [row[0] for row in db.execute("""
        SELECT id FROM documents WHERE account=%s AND metadata ? 'drive_id'
        AND NOT (source_key = ANY(%s::text[]))""", ("drive:" + address, keep))]
    if ids:
        db.execute("DELETE FROM chunks WHERE document=ANY(%s)", (ids,))
        db.execute("DELETE FROM documents WHERE id=ANY(%s)", (ids,))
    return len(ids)


def link(pool, owner, address, path, keys):
    keys = list(dict.fromkeys(keys))
    if not keys or not all(FILE_ID.fullmatch(k) for k in keys):
        raise GoogleError("Supply a Drive file ID for each --file-id, without the URL.")
    credentials = google_auth.authorize(path, address, SCOPE)
    with google_auth.session(credentials) as client:
        verify(client, address)
    protected = google_auth.seal(credentials, owner, "drive:" + address)
    with tenant(pool, owner) as db:
        db.execute("""INSERT INTO drive_links(owner,address,protected,file_ids)
                      VALUES (%s,%s,%s,%s) ON CONFLICT (owner,address) DO UPDATE
                      SET protected=excluded.protected,file_ids=excluded.file_ids""",
                   (owner, address, protected, keys))
        prune(db, address, keys)


def unlink(pool, owner, address):
    with tenant(pool, owner) as db:
        if not db.execute("DELETE FROM drive_links WHERE address=%s RETURNING address",
                          (address,)).fetchone():
            raise GoogleError("No Drive link for this account.")
        return {"removed": prune(db, address, [])}


def download(client, url, mime):
    if mime in EXPORT:
        url += "/export"
        params = {"mimeType": EXPORT[mime]}
    else:
        params = {"alt": "media", "supportsAllDrives": "true"}
    with client.get(url, params=params, stream=True, timeout=45, allow_redirects=False) as response:
        if response.status_code == 404:
            return "unavailable", []
        if response.status_code != 200:
            raise GoogleError(f"Drive download failed (HTTP {response.status_code}). Retry sync.")
        data = bytearray()
        for block in response.iter_content(65536):
            if len(data) + len(block) > LIMIT:
                return "oversize", []
            data.extend(block)
    return extract("file" + BINARY[EXPORT.get(mime, mime)], bytes(data))


def sync_file(client, pool, owner, address, key, model, encoder, *, simulated=False):
    url = f"{BASE}/files/{key}"
    fields = "id,name,mimeType,modifiedTime,version,trashed,capabilities(canDownload)"
    response = client.get(url, params={"fields": fields, "supportsAllDrives": "true"},
                          timeout=30, allow_redirects=False)
    if response.status_code == 404:
        return "unavailable"
    response.raise_for_status()
    file = response.json()
    if file["id"] != key:
        raise GoogleError("Unexpected Drive file identity.")
    if file.get("trashed") or not file.get("capabilities", {}).get("canDownload"):
        return "unavailable"
    mime = file["mimeType"]
    if mime not in EXPORT and mime not in BINARY:
        return "unsupported"

    account = "drive:" + address
    root = uuid5(owner, json.dumps(["drive", address, key]))
    version = json.dumps([file["version"], file["name"], mime, file["modifiedTime"]])
    with tenant(pool, owner) as db:
        previous = db.execute("SELECT digest,encoder FROM documents WHERE id=%s", (root,)).fetchone()
    if previous == (version, encoder):
        return "unchanged"

    status, sections = download(client, url, mime)
    if status != "indexed":
        return status
    metadata = {"drive_id": key, "mime": mime, "version": file["version"],
                "export_mime": EXPORT.get(mime), "simulated": simulated}
    doc = Document("", file["name"], sections, status, metadata)
    modified = datetime.fromisoformat(file["modifiedTime"])
    save_documents(pool, owner, account, root, key, version, encoder, [doc], modified, model)
    return "updated" if previous else "imported"


def index_selection(client, pool, owner, address, keys, model, *, simulated=False):
    verify(client, address)
    counts = Counter(imported=0, updated=0, unchanged=0, skipped=0, removed=0)
    encoder = model.encoder()
    for key in keys:
        status = sync_file(client, pool, owner, address, key, model, encoder, simulated=simulated)
        counts[status] += 1
        if status not in ("imported", "updated", "unchanged"):
            counts["skipped"] += 1
            # Drop stale content for this file only, even if a later request fails.
            with tenant(pool, owner) as db:
                counts["removed"] += prune(db, address, [k for k in keys if k != key])
    return counts


def sync(pool, owner, address, model):
    with tenant(pool, owner) as db:
        row = db.execute("SELECT protected,file_ids FROM drive_links WHERE address=%s",
                         (address,)).fetchone()
    if not row:
        raise GoogleError("Run drive-link first.")
    credentials = google_auth.unseal(row[0], owner, "drive:" + address, SCOPE)
    with google_auth.session(credentials) as client:
        return index_selection(client, pool, owner, address, row[1], model)
