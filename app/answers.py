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
    return row["stamp"].astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC") if row["stamp"] else "Undated"


def cite(row):
    entry = {"url": f"/sources/{row['doc']}", "page": row["page"], "file": row["title"]}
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


def listing(fused, lexical, intent):
    exact = {(r["doc"], r["ordinal"]) for r in lexical}
    relevant = [r for r in fused if not intent.topic or (r["doc"], r["ordinal"]) in exact or
                (not exact and r.get("similarity", 0) >= 0.70)]
    rows = list(distinct(relevant, "mail", 10))
    if not rows:
        return empty()
    lines = [f"{stamp(r)} · {r['sender'] or 'Unknown sender'} · {r['subject']} [{i}]"
             for i, r in enumerate(rows, 1)]
    return numbered(lines, rows, route="list")


def focused(question, model, hits, intent):
    # Extractive answers are accepted only when they occur in the cited passage.
    selected = []
    for row in distinct(hits, "content", 6):
        if not row["content"].strip():
            continue
        # The sender constraint has already been verified against parent metadata.
        # An attached page often contains neither the sender's name nor address.
        prompt = intent.topic if intent.sender and intent.topic else question
        quote = model.answer(prompt, row["content"])
        if quote and quote != "NONE" and quote in row["content"]:
            selected.append((row, quote))
            if not intent.sender or len(selected) >= 4:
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
        items = [item for batch in batches(items)
                 for item in select(batch, min(3, max(1, len(batch)//2)))]
    return select(items, 3)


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
    lines = [f"Indexed matches · {count} messages in {len(groups)} threads · {period}"]
    missing = sum({r["mail"]: r["missing"] for r in rows}.values())
    undated = len({r["mail"] for r in rows if not r["stamp"]})
    if missing or undated:
        lines.append(f"Coverage gaps · {missing} unindexed attachments · {undated} undated messages")
    sources = []
    for group in groups.values():
        seen, items = set(), []
        for row in group:
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", row["content"]):
                sentence = sentence.strip()
                if not sentence or sentence in seen:
                    continue
                seen.add(sentence)
                for start in range(0, len(sentence), 650):
                    items.append((row, sentence[start:start+650]))
        lines.append("\n" + group[0]["subject"])
        for row, text in reduce_thread(model, question, items):
            sources.append(row)
            lines.append(f"• {stamp(row)} · {text} [{len(sources)}]")
    return numbered(lines, sources, route="summary",
                    coverage={"messages": count, "threads": len(groups),
                              "undated": undated, "unindexed_attachments": missing,
                              "scope": "Indexed text in matching threads within filters"})


def ask(pool, owner, model, question):
    try:
        intent = interpret(question)
        if intent.route in ("date", "summary"):
            with tenant(pool, owner) as db:
                if intent.route == "date":
                    row = chronological(db, intent)
                    if not row:
                        return empty()
                    return numbered([f"{stamp(row)} · {row['sender'] or 'Unknown sender'} · "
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
