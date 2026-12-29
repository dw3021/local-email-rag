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
    # Keep the fused ranking, but only fall back to similarity when no keywords matched.
    if not intent.topic:
        relevant = fused
    elif lexical:
        matches = {(row["doc"], row["ordinal"]) for row in lexical}
        relevant = [row for row in fused if (row["doc"], row["ordinal"]) in matches]
    else:
        relevant = [row for row in fused if row.get("similarity", 0) >= 0.70]
    rows = list(distinct(relevant, "mail", 10))
    if not rows:
        return empty()
    lines = [f"{stamp(r)} · {origin(r)} · {r['subject']} [{i}]"
             for i, r in enumerate(rows, 1)]
    return numbered(lines, rows, route="list")


def focused(question, model, hits, intent):
    # We already checked the sender on the email. A PDF may never mention their name.
    prompt = intent.topic if intent.sender and intent.topic else question
    limit = 4 if intent.sender else 1
    selected = []
    for row in distinct(hits, "content", 6):
        passage = row["content"]
        if not passage.strip():
            continue
        quote = model.answer(prompt, passage)
        if not quote or quote == "NONE" or quote not in passage:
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
        groups[row["account"], row["thread"]].append(row)
        if row["stamp"]:
            dates.append(stamp(row))
    count = len({r["mail"] for r in rows})
    period = f"{min(dates)[:10]} to {max(dates)[:10]} UTC" if dates else "Dates unavailable"
    drive_only = rows[0].get("provider") == "drive"
    lines = [f"Indexed matches · {count} messages in {len(groups)} threads · {period}"]
    if drive_only:
        lines = [f"Indexed matches · {count} Drive files · {period}"]
    missing = sum({r["mail"]: r["missing"] for r in rows}.values())
    undated = len({r["mail"] for r in rows if not r["stamp"]})
    if missing or undated:
        lines.append(f"Coverage gaps · {missing} unindexed attachments · {undated} undated messages")
    sources = []
    for group in groups.values():
        items = thread_passages(group)
        lines.append("\n" + group[0]["subject"])
        for row, text in reduce_thread(model, question, items):
            sources.append(row)
            lines.append(f"• {stamp(row)} · {text} [{len(sources)}]")
    if drive_only:
        return numbered(lines, sources, route="summary", coverage={"files": count})
    return numbered(lines, sources, route="summary",
                    coverage={"messages": count, "threads": len(groups),
                              "undated": undated, "unindexed_attachments": missing,
                              "scope": "Indexed text in matching threads within filters"})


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
