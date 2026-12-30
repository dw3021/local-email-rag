"""Route questions and construct citations from authorized database records only."""
from collections import defaultdict
from datetime import timezone
import re

from .retrieval import chronological, hybrid, threads
from .routing import Clarify, interpret
from .store import tenant


def empty():
    return {"answer": "No matching evidence.", "sources": []}


def stamp(row):
    if not row["stamp"]:
        return "Undated"
    return row["stamp"].astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def cite(row):
    entry = {"url": f"/sources/{row['doc']}", "page": row["page"], "file": row["title"]}
    if row.get("provider") == "drive":
        entry["provider"] = "drive"
    if row["location"]:
        entry.update(location=row["location"], subject=row["subject"], date=stamp(row),
                     sender=row["sender"], ordinal=row["ordinal"], excerpt=row["content"])
    return entry


def distinct(rows, key, limit):
    seen = set()
    for row in rows:
        value = row[key]
        if value not in seen:
            seen.add(value)
            yield row
            if len(seen) >= limit:
                return


def numbered(lines, rows, **extra):
    return {"answer": "\n".join(lines), "sources": [cite(r) for r in rows], **extra}


def origin(row):
    if row.get("provider") == "drive":
        return "Google Drive"
    return row["sender"] or "Unknown sender"


def listing(fused, lexical, intent):
    matches = {(row["doc"], row["ordinal"]) for row in lexical}
    relevant = (row for row in fused if not intent.topic
                or (row["doc"], row["ordinal"]) in matches
                or row.get("similarity", 0) >= 0.70)
    rows = list(distinct(relevant, "mail", 10))
    if not rows:
        return empty()
    lines = [f"{stamp(r)} · {origin(r)} · {r['subject']} [{i}]"
             for i, r in enumerate(rows, 1)]
    return numbered(lines, rows, route="list")


_TYPOGRAPHY = str.maketrans("“”‘’–—", "\"\"''--")


def source_span(quote, passage):
    """Map minor formatting changes back to the original, never paraphrase."""
    if not quote or not quote.strip() or quote.strip() == "NONE":
        return None
    text = passage.translate(_TYPOGRAPHY)
    candidate = quote.translate(_TYPOGRAPHY).strip()
    wrapped = len(candidate) >= 2 and candidate[0] in "\"'" and candidate[-1] == candidate[0]
    if wrapped and candidate not in text:
        candidate = candidate[1:-1].strip()
    if not re.search(r"\w", candidate) or candidate == "NONE":
        return None
    # Keep signs, decimal points, currency, and internal punctuation literal.
    pattern = r"\s+".join(map(re.escape, candidate.removesuffix(".").split()))
    match = re.search(r"(?<![\w+-])" + pattern + r"(?!\w|[.,]\d)\.?", text)
    return passage[match.start():match.end()] if match else None


def focused(question, model, hits, intent):
    # We already checked the sender on the email. A PDF may never mention their name.
    prompt = intent.topic if intent.sender and intent.topic else question
    limit = 4 if intent.sender else 1
    selected = []
    for row in distinct(hits, "content", 6):
        passage = row["content"]
        if not passage.strip():
            continue
        quote = source_span(model.answer(prompt, passage), passage)
        if not quote:
            continue
        selected.append((row, quote))
        if len(selected) == limit:
            break
    if not selected:
        return empty()
    selected.sort(key=lambda pair: pair[0]["stamp"].timestamp() if pair[0]["stamp"] else float("inf"))
    lines = [f"{stamp(row)} · {quote} [{i}]" for i, (row, quote) in enumerate(selected, 1)]
    return numbered(lines, [r for r, _ in selected], route="answer")


def batches(items):
    batch, size = [], 0
    for item in items:
        length = len(item[1])
        if batch and (size + length > 4800 or len(batch) == 12):
            yield batch
            batch, size = [], 0
        batch.append(item)
        size += length
    if batch:
        yield batch


def reduce_thread(model, question, items):
    # Local IDs index a single batch. Model output can never introduce a source.
    def select(batch, limit):
        if len(batch) <= limit:
            return batch
        candidates = [f"{stamp(r)} | {text}" for r, text in batch]
        ids = model.select(question, candidates, limit)
        valid = sorted({i for i in ids if type(i) is int and 0 <= i < len(batch)})
        # Reserve one slot for the last update even if the model omits it.
        last = len(batch) - 1
        earlier = [i for i in valid if i != last] or [0]
        return [batch[i] for i in earlier[:limit-1] + [last]]

    while len(items) > 4:
        shortlist = []
        for batch in batches(items):
            limit = min(3, max(1, len(batch) // 2))
            shortlist.extend(select(batch, limit))
        items = shortlist
    return select(items, 3)


def thread_passages(group):
    """Skip repeated sentences and keep long excerpts tied to their source."""
    seen, items = set(), []
    for row in group:
        for sentence in re.split(r"(?<=[.!?])\s+|\n+", row["content"]):
            sentence = sentence.strip()
            if not sentence or sentence in seen:
                continue
            seen.add(sentence)
            for start in range(0, len(sentence), 650):
                items.append((row, sentence[start:start+650]))
    return items


def summarize(model, question, rows):
    if not rows:
        return empty()
    groups = defaultdict(list)
    dates = []
    for row in rows:
        groups[row.get("provider"), row["account"], row["thread"]].append(row)
        if row["stamp"]:
            dates.append(stamp(row))
    messages = {r["mail"]: r for r in rows if r.get("provider") != "drive"}
    files = {r["mail"]: r for r in rows if r.get("provider") == "drive"}
    period = f"{min(dates)[:10]} to {max(dates)[:10]} UTC" if dates else "Dates unavailable"
    parts, coverage = [], {}
    if messages:
        threads_count = sum(provider != "drive" for provider, _, _ in groups)
        parts.append(f"{len(messages)} messages in {threads_count} threads")
        missing = sum(r["missing"] for r in messages.values())
        undated = sum(not r["stamp"] for r in messages.values())
        coverage.update(messages=len(messages), threads=threads_count, undated=undated,
                        unindexed_attachments=missing,
                        scope="Indexed text in matching threads within filters")
    if files:
        parts.append(f"{len(files)} Drive files")
        coverage["files"] = len(files)
        if messages:
            coverage["scope"] += " and matching Drive files"
    lines = [" · ".join(["Indexed matches", *parts, period])]
    if messages and (missing or undated):
        lines.append(f"Coverage gaps · {missing} unindexed attachments · {undated} undated messages")
    sources = []
    for group in groups.values():
        items = thread_passages(group)
        lines.append("\n" + group[0]["subject"])
        for row, text in reduce_thread(model, question, items):
            sources.append(row)
            lines.append(f"• {stamp(row)} · {text} [{len(sources)}]")
    return numbered(lines, sources, route="summary", coverage=coverage)


def ask(pool, owner, model, question, source="all"):
    try:
        intent = interpret(question, source)
        if intent.route in ("date", "summary"):
            with tenant(pool, owner) as db:
                if intent.route == "date":
                    row = chronological(db, intent)
                    if not row:
                        return empty()
                    return numbered([f"{stamp(row)} · {origin(row)} · "
                                     f"{row['subject']} [1]"], [row], route="date")
                rows = threads(db, intent)
            return summarize(model, question, rows)
        vector = None
        if intent.topic or intent.route == "answer":
            vector, = model.embed(["search_query: " + (intent.topic or question)])
        with tenant(pool, owner) as db:
            hits, lexical = hybrid(db, intent, vector)
        if intent.route == "list":
            return listing(hits, lexical, intent)
        return focused(question, model, hits, intent)
    except Clarify as exc:
        return {"answer": str(exc), "route": "clarify", "sources": []}
