"""All queries run in an existing RLS-scoped transaction."""
from collections import defaultdict
import json
import re

from psycopg.rows import dict_row

from .routing import Clarify

# The parent supplies the sender and subject even for an attachment-only hit.
BASE = """
SELECT d.id AS doc, m.id AS mail, d.title, m.title AS subject, m.sent_at AS stamp,
       CASE WHEN m.metadata ? 'drive_id' THEN 'drive' ELSE 'email' END AS provider,
       m.account, m.metadata->'sender'->0->>'address' AS sender,
       coalesce(nullif(m.metadata->>'thread','-'),m.id::text) AS thread,
       c.ordinal, c.page, c.location, c.content, c.embedding,
       c.terms AS body_terms,
       c.terms || to_tsvector('simple',m.title || ' ' || d.title) AS words
FROM chunks c JOIN documents d ON (d.owner,d.id)=(c.owner,c.document)
JOIN documents m ON (m.owner,m.id)=(d.owner,coalesce(d.parent,d.id))
"""
FIELDS = "provider,doc,mail,title,subject,stamp,account,sender,thread,ordinal,page,location,content"
ORDER = "stamp ASC NULLS LAST,mail,doc,ordinal"


def resolve(db, name, role):
    if not name:
        return None
    target = re.sub(r"^the | team$", "", name).strip()
    fields = ("sender",) if role == "sender" else ("to", "cc")
    matches = set()
    for field in fields:
        rows = db.execute("""
            SELECT DISTINCT p->>'name',p->>'address'
            FROM documents d CROSS JOIN LATERAL jsonb_array_elements(d.metadata->%s::text) p
            WHERE d.parent IS NULL
        """, (field,)).fetchall()
        for label, address in rows:
            local = address.split("@")[0]
            if target in (address, local, label.casefold()) or target in re.findall(
                    r"\w+", label.casefold() + " " + local.replace("_", " ")):
                matches.add(address)
    if len(matches) > 1:
        raise Clarify(f"Several addresses match that {role}. Please use a full email address.")
    return sorted(matches)


def scope(db, intent):
    clauses, args = ["TRUE"], {}
    if intent.source == "drive":
        clauses.append("m.metadata ? 'drive_id'")
    elif intent.source == "email":
        clauses.append("NOT (m.metadata ? 'drive_id')")
    for field in ("sender", "recipient"):
        matches = resolve(db, getattr(intent, field), field)
        if matches is not None:
            args[field] = matches
            arrays = ("m.metadata->'sender'" if field == "sender" else
                      "coalesce(m.metadata->'to','[]') || coalesce(m.metadata->'cc','[]')")
            clauses.append(f"""EXISTS (SELECT 1 FROM jsonb_array_elements({arrays}) person
                                WHERE person->>'address' = ANY(%({field})s::text[]))""")
    for key, op in (("since", ">="), ("until", "<")):
        if getattr(intent, key):
            args[key] = getattr(intent, key)
            clauses.append(f"m.sent_at {op} (%({key})s::date::timestamp AT TIME ZONE 'UTC')")
    if intent.attachments:
        clauses.append("d.parent IS NOT NULL")
    if intent.route == "date":
        clauses += ["m.sent_at IS NOT NULL",
                    "coalesce(m.metadata->>'direction','') <> 'outgoing'",
                    """NOT EXISTS (SELECT 1 FROM jsonb_array_elements(m.metadata->'sender') s
                         WHERE lower(s->>'address') = lower(m.account))"""]
    return BASE + " WHERE " + " AND ".join(clauses), args


def fuse(lexical, semantic):
    scores = defaultdict(float)
    hits = {}
    for ranked in (lexical, semantic):
        for rank, item in enumerate(ranked, 1):
            key = item["doc"], item["ordinal"]
            hits[key] = item
            scores[key] += 1 / (60 + rank)
    return [hits[k] for k in sorted(hits, key=lambda k: -scores[k])]


def hybrid(db, intent, vector):
    base, args = scope(db, intent)
    if intent.single_message:
        # Select the first/last matching parent before ranking its passages.
        row = chronological(db, intent)
        if not row:
            return [], []
        base += " AND m.id = %(selected_mail)s"
        args["selected_mail"] = row["mail"]
    args.update(topic=intent.topic, vector=json.dumps(vector))
    with db.cursor(row_factory=dict_row) as cur:
        if not intent.topic and intent.route == "list":
            rows = cur.execute(f"""
                WITH hits AS ({base}), grouped AS (
                    SELECT DISTINCT ON (mail) {FIELDS} FROM hits
                    ORDER BY mail,(doc=mail) DESC,doc,ordinal
                )
                SELECT * FROM grouped ORDER BY stamp DESC NULLS LAST,mail LIMIT 10
            """, args).fetchall()
            return rows, rows
        lexical = cur.execute(f"""
            WITH hits AS ({base}), query AS (SELECT plainto_tsquery('simple',%(topic)s) AS q)
            SELECT {FIELDS} FROM hits,query WHERE words @@ q
            ORDER BY (body_terms @@ q) DESC,ts_rank_cd(words,q) DESC,
                     stamp DESC NULLS LAST,doc,ordinal LIMIT 20
        """, args).fetchall()
        semantic = cur.execute(f"""
            WITH hits AS ({base})
            SELECT {FIELDS}, 1-(embedding <=> %(vector)s::vector) AS similarity FROM hits
            ORDER BY embedding <=> %(vector)s::vector,doc,ordinal LIMIT 20
        """, args).fetchall()
    return fuse(lexical, semantic), lexical


def chronological(db, intent):
    base, args = scope(db, intent)
    args["topic"] = intent.topic
    direction = "ASC" if intent.oldest else "DESC"
    with db.cursor(row_factory=dict_row) as cur:
        return cur.execute(f"""
            WITH hits AS ({base}) SELECT {FIELDS} FROM hits
            WHERE %(topic)s::text = '' OR words @@ plainto_tsquery('simple',%(topic)s)
            ORDER BY stamp {direction},mail,(doc=mail) DESC,doc,ordinal LIMIT 1
        """, args).fetchone()


def threads(db, intent):
    """Stream every in-scope page of matching conversations, including follow-ups."""
    base, args = scope(db, intent)
    args["topic"] = intent.topic
    with db.cursor(name="summary_pages", row_factory=dict_row) as cur:
        cur.itersize = 64
        cur.execute(f"""
            WITH hits AS ({base}), matched AS (
                SELECT DISTINCT account,thread FROM hits WHERE %(topic)s::text=''
                OR words @@ plainto_tsquery('simple',%(topic)s)
            )
            SELECT {FIELDS}, (SELECT count(*) FROM documents a
                WHERE a.parent=hits.mail AND a.status <> 'indexed') AS missing
            FROM hits JOIN matched USING(account,thread)
            ORDER BY account,thread,{ORDER}
        """, args)
        rows = list(cur)
    return rows
