"""Turn a mailbox question into a search route and filters."""
from dataclasses import dataclass
from datetime import date, timedelta
import re


class Clarify(ValueError):
    pass


@dataclass
class Intent:
    route: str
    topic: str = ""
    sender: str = ""
    recipient: str = ""
    since: date | None = None
    until: date | None = None
    oldest: bool = False
    attachments: bool = False
    source: str = "all"


def normalize_question(question):
    text = " ".join(question.casefold().split()).strip(" ?.!")
    text = re.sub(r"\b(?:sent by|authored by|written by)\b", "from", text)
    text = re.sub(r"\b(?:related to|relating to|talking about|that discuss|that mention)\b", "about", text)
    text = re.sub(r"\b(?:can|could|would) you ", "", text)
    text = re.sub(r"\b(?:e-mail|mail)\b(?!@)", "email", text)
    text = re.sub(r"\bcontact with\b", "contact from", text)
    text = re.sub(r"\bwho most recently contacted me\b", "latest email", text)
    text = re.sub(r"\b(?:give me|show me) (?:a )?summary of\b", "summarize", text)
    return text


def choose_route(text):
    # "Show me the latest email" asks for a date even though it starts like a list.
    if re.search(r"\b(summari[sz]e|summary|recap|overview|sum up|roundup)\b", text):
        return "summary"
    if re.search(r"\b(latest|last|most recent(?:ly)?|newest|oldest|earliest|first)\b", text):
        return "date"
    if re.search(r"^(?:please )?(show|list|find|search|display|which|give me|pull up)\b", text):
        return "list"
    return "answer"


def extract_dates(text, result):
    """Store a half-open date range and leave the rest of the question intact."""
    if re.search(r"\b(last|this|next) (week|month|year|quarter)\b|\b\d+/\d+/\d+\b", text):
        raise Clarify("Please use an explicit date, for example since 2025-10-01.")

    def bound(match):
        word, raw = match.groups()
        try:
            day = date.fromisoformat(raw)
            following = day + timedelta(days=1)
        except (ValueError, OverflowError):
            raise Clarify("Please use a valid date in YYYY-MM-DD format.") from None
        if word in ("since", "from", "after", "on"):
            result.since = following if word == "after" else day
        if word in ("until", "through", "before", "on", "to", "and"):
            result.until = day if word == "before" else following
        return " "

    text = re.sub(r"\bbetween (?=\d{4}-)", "from ", text)
    text = re.sub(r"\b(since|from|after|on|until|through|before|to|and) (\d{4}-\d\d-\d\d)\b",
                  bound, text).strip()
    if result.since and result.until and result.since >= result.until:
        raise Clarify("Please specify a date range with the start before the end.")
    return text


def interpret(question, source="all"):
    text = normalize_question(question)
    combined = r"\b(?:emails? and (?:google )?drive (?:files?|documents?)|(?:google )?drive (?:files?|documents?) and emails?)\b"
    if re.search(combined, text):
        text = re.sub(combined, " ", text).strip()
    elif re.search(r"\b(?:google )?drive (?:files?|documents?)\b", text):
        if source == "all":
            source = "drive"
        text = re.sub(r"\b(?:google )?drive (?:files?|documents?)\b", " ", text).strip()
    elif source == "all" and re.search(r"\b(emails?|messages?|conversations?|threads?)\b", text):
        source = "email"
    route = choose_route(text)
    result = Intent(route, oldest=bool(re.search(r"\b(oldest|earliest|first)\b", text)))

    if route in ("date", "summary") and source == "all":
        source = "email"
    result.source = source

    # Parse "from 2025-10-01" before looking for a sender such as "from Sarah".
    text = extract_dates(text, result)
    attachment_filter = r"\b(attachments? only|only attachments?|attached files?)\b"
    text, matches = re.subn(attachment_filter, " ", text)
    result.attachments = matches > 0

    said = re.search(r"\b(?:did|has|have) (.+?) (?:say|said|mention|mentioned|write|written|send|sent|tell me)\b", text)
    if said:
        result.sender = said[1]
        text = text[said.end():]
    for field, word in (("sender", "from"), ("recipient", "to")):
        found = re.search(
            rf"\b{word}\s+(?:the )?(.+?)"
            r"(?=\s+(?:from|to|about|on|regarding|concerning|discussing|mentioning|for|with)\b|$)",
            text,
        )
        if found and (route != "answer" or word == "from" or "sent to " in text):
            setattr(result, field, found[1].strip())
            text = text[:found.start()] + " " + text[found.end():]
    text = re.sub(r"\s+", " ", text).strip()
    if route == "date":
        text = re.sub(
            r"\b(when|did|i|we|last|first|hear|heard|contact|was|my|our|most|recently|recent|"
            r"latest|newest|oldest|earliest|receive|received|sent|send|me)\b", " ", text,
        )
    text = re.sub(
        r"\b(please|show|find|list|display|search|pull up|give|me|summari[sz]e|summary|recap|"
        r"overview|sum up|roundup|which|what|is|was|are|were|all|emails?|e-mails?|messages?|"
        r"conversations?|threads?|discussions?|discussing|mentioning|regarding|concerning|"
        r"about|the|a|an|of|for|on|my|our|sent)\b", " ", text,
    )
    result.topic = " ".join(text.split()).strip(" '\"")
    if re.search(r"\b\d{4}-\d\d-\d\d\b", result.topic):
        raise Clarify("Use on, since, through or before with the date.")
    if len(result.topic.split()) > 1:
        result.topic = result.topic.removesuffix(" project")
    if not result.topic and route == "summary" and not any(
            (result.sender, result.recipient, result.since, result.until, "all" in text,
             "all" in question.casefold().split())):
        raise Clarify("Which topic or sender should I summarize?")
    return result
