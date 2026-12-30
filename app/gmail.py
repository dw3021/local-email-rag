"""Read-only Gmail v1 adapter. Full raw messages include MIME attachments."""
import base64
from collections import Counter
from datetime import datetime, timezone
import hashlib
import re
from time import sleep
from urllib.parse import quote

from psycopg.types.json import Jsonb
import requests

from .google_auth import GmailError, authorize, seal, session, unseal
from .ingest import MAX_MAIL, import_one
from .store import tenant

BASE = "https://gmail.googleapis.com/gmail/v1/users/me/"


class Missing(GmailError):
    pass


class Oversize(GmailError):
    pass


class Gmail:
    def __init__(self, http):
        self.http = http

    def get(self, resource, **params):
        for attempt in range(4):
            delay = 2**attempt
            try:
                r = self.http.get(BASE + resource, params=params, timeout=45, allow_redirects=False)
            except (requests.Timeout, requests.ConnectionError):
                pass
            else:
                if r.status_code == 200:
                    return r.json()
                if r.status_code == 404:
                    raise Missing("Gmail resource unavailable.")
                limited = r.status_code == 403 and any(
                    reason in r.text for reason in ("rateLimitExceeded", "userRateLimitExceeded"))
                if not limited and r.status_code not in (429, 500, 502, 503, 504):
                    raise GmailError(f"Gmail HTTP {r.status_code}. Check consent and API access.")
                retry = r.headers.get("Retry-After", "")
                if retry.isdigit():
                    delay = min(60, max(delay, int(retry)))
            if attempt < 3:
                sleep(delay)
        raise GmailError("Gmail unavailable after retries. Run sync again.")

    def pages(self, resource, **params):
        seen = set()
        while True:
            result = self.get(resource, maxResults=100, **params)
            yield result
            token = result.get("nextPageToken")
            if not token:
                break
            if token in seen:
                raise GmailError("Repeated Gmail page token. Sync stopped.")
            seen.add(token)
            params["pageToken"] = token

    def profile(self, address):
        profile = self.get("profile")
        if profile["emailAddress"].casefold() != address.casefold():
            raise GmailError("Google account differs from the requested mailbox. No sync performed.")
        return profile["historyId"]

    def selection(self, label, since, before):
        if not (label or since):
            raise GmailError("Choose a label or a starting date.")
        if before and since and before <= since:
            raise GmailError("The end date must follow the start date.")
        label_id = None
        if label:
            matches = [item["id"] for item in self.get("labels")["labels"]
                       if item["name"] == label or item["id"] == label]
            if len(matches) != 1 or matches[0] in ("TRASH", "SPAM", "DRAFT"):
                raise GmailError("Choose a unique existing label other than Spam, Trash or Drafts.")
            label_id, = matches

        def midnight(day):
            if day:
                return int(datetime(day.year, day.month, day.day, tzinfo=timezone.utc).timestamp())

        return {"label": label_id, "since": midnight(since), "before": midnight(before)}

    def snapshot(self, selection):
        options = {}
        if selection["label"]:
            options["labelIds"] = selection["label"]
        query = ["-in:drafts"]
        if selection["since"] is not None:
            query.append(f"after:{selection['since']-1}")
        if selection["before"] is not None:
            query.append(f"before:{selection['before']}")
        ids = set()
        for page in self.pages("messages", q=" ".join(query), **options):
            ids.update(m["id"] for m in page.get("messages", []))
        return ids

    def changes(self, checkpoint):
        changed = set()
        for page in self.pages("history", startHistoryId=checkpoint):
            for event in page.get("history", []):
                for kind in ("messagesAdded", "messagesDeleted", "labelsAdded", "labelsRemoved"):
                    changed.update(x["message"]["id"] for x in event.get(kind, []))
                changed.update(x["id"] for x in event.get("messages", []))
        return changed, page["historyId"]

    def message(self, mid, selection):
        path = "messages/" + quote(mid, safe="")
        # Check membership before fetching bodies, including on label removal.
        def allowed(item):
            labels = set(item.get("labelIds", []))
            if labels & {"TRASH", "SPAM", "DRAFT"}:
                return False
            if selection["label"] and selection["label"] not in labels:
                return False
            ms = int(item["internalDate"])
            return ((selection["since"] is None or ms >= selection["since"] * 1000) and
                    (selection["before"] is None or ms < selection["before"] * 1000))

        try:
            meta = self.get(path, format="metadata", fields="id,labelIds,internalDate,sizeEstimate")
            if not allowed(meta):
                return None
            if int(meta.get("sizeEstimate", 0)) > MAX_MAIL:
                raise Oversize()
            full = self.get(path, format="raw", fields="id,threadId,labelIds,internalDate,raw")
        except Missing:
            return None
        if full["id"] != mid:
            raise GmailError("Unexpected Gmail message identity.")
        if not allowed(full):
            return None
        data = full["raw"].encode("ascii")
        raw = base64.b64decode(data + b"=" * (-len(data) % 4), altchars=b"-_", validate=True)
        if len(raw) > MAX_MAIL:
            raise Oversize()
        info = {"gmail_id": mid, "thread": full["threadId"], "internal_date": full["internalDate"]}
        if "SENT" in full.get("labelIds", []):
            info["direction"] = "outgoing"
        return raw, info


def account_key(address):
    return "gmail:" + hashlib.sha256(address.encode()).hexdigest()


def gmail_url(address, mid):
    if not address or not mid or not re.fullmatch("[A-Za-z0-9_-]+", mid):
        return None
    return f"https://mail.google.com/mail/u/?authuser={quote(address, safe='')}#all/{mid}"


def link(pool, owner, address, path, label, since, before):
    credentials = authorize(path, address)
    with session(credentials) as http:
        api = Gmail(http)
        api.profile(address)
        selection = api.selection(label, since, before)
    with tenant(pool, owner) as db:
        db.execute("""INSERT INTO gmail_links(owner,address,protected,selection)
            VALUES (%s,%s,%s,%s)
            ON CONFLICT (owner,address) DO UPDATE SET protected=excluded.protected,
            selection=excluded.selection, checkpoint=NULL, synced_at=NULL""",
                   (owner, address, seal(credentials, owner, address), Jsonb(selection)))


def remove(db, account, ids):
    if not ids:
        return 0
    params = (account, list(ids))
    db.execute("""DELETE FROM chunks WHERE document IN
               (SELECT id FROM documents WHERE account=%s AND source_key=ANY(%s))""", params)
    removed = db.execute("""DELETE FROM documents WHERE account=%s AND source_key=ANY(%s)
                         RETURNING parent""", params)
    return sum(parent is None for parent, in removed)


def unlink(pool, owner, address):
    with tenant(pool, owner) as db:
        if not db.execute("DELETE FROM gmail_links WHERE address=%s RETURNING address",
                          (address,)).fetchone():
            raise GmailError("No link for this user and mailbox.")
        account = account_key(address)
        ids = [x for x, in db.execute("SELECT source_key FROM documents WHERE account=%s AND parent IS NULL",
                                      (account,))]
        return {"removed": remove(db, account, ids)}


def sync(pool, owner, address, model, full=False):
    with tenant(pool, owner) as db:
        row = db.execute("""SELECT protected,selection,checkpoint,encoder,pending
                         FROM gmail_links WHERE address=%s""", (address,)).fetchone()
    if not row:
        raise GmailError("Link this mailbox first.")
    blob, selection, checkpoint, old_encoder, pending = row
    credentials = unseal(blob, owner, address)
    with session(credentials) as http:
        api = Gmail(http)
        # Profile first: changes during the initial scan must survive into the next poll.
        watermark = api.profile(address)
        encoder = model.encoder()
        account = account_key(address)
        stats = Counter(imported=0, updated=0, unchanged=0, removed=0)
        mode = "full"
        if checkpoint and not full and old_encoder == encoder:
            try:
                ids, watermark = api.changes(checkpoint)
                ids.update(pending)
                mode = "incremental"
            except Missing:
                mode = "recovery"
        stale = set()
        if mode != "incremental":
            ids = api.snapshot(selection)
            with tenant(pool, owner) as db:
                existing = db.execute("""SELECT source_key FROM documents
                                       WHERE account=%s AND parent IS NULL""", (account,))
                stale = {x for x, in existing} - ids
        retry = []
        for mid in sorted(ids):
            try:
                message = api.message(mid, selection)
            except Oversize:
                stats["oversize"] += 1
                continue
            if message is None:
                stale.add(mid)
                continue
            raw, info = message
            info["gmail_address"] = address
            _, result = import_one(pool, owner, account, raw, model, encoder,
                                   self_addresses=[address], gmail=info)
            stats.update(result)
            if result["attachments_failed"] or result["attachments_timeout"]:
                retry.append(mid)
        with tenant(pool, owner) as db:
            stats["removed"] = remove(db, account, stale)
            db.execute("""UPDATE gmail_links SET checkpoint=%s,encoder=%s,
                       protected=%s,pending=%s,synced_at=now() WHERE address=%s""",
                       (watermark, encoder, seal(credentials, owner, address), retry, address))
        return dict(stats, mode=mode, examined=len(ids), pending=len(retry))
