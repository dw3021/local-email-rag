"""Small, deterministic query grammar. No model-generated SQL or identities."""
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


def interpret(question):
    text = " ".join(question.casefold().split()).strip(" ?.!")
    text = re.sub(r"\b(?:sent by|authored by|written by)\b", "from", text)
    text = re.sub(r"\b(?:related to|relating to|talking about|that discuss|that mention)\b", "about", text)
    text = re.sub(r"\b(?:can|could|would) you ", "", text)
    text = re.sub(r"\b(?:e-mail|mail)\b(?!@)", "email", text)
    text = re.sub(r"\bcontact with\b", "contact from", text)
    text = re.sub(r"\bwho most recently contacted me\b", "latest email", text)
    text = re.sub(r"\b(?:give me|show me) (?:a )?summary of\b", "summarize", text)
    summary = re.search(r"\b(summari[sz]e|summary|recap|overview|sum up|roundup)\b", text)
    chronological = re.search(r"\b(latest|last|most recent(?:ly)?|newest|oldest|earliest|first)\b", text)
    listing = re.search(r"^(?:please )?(show|list|find|search|display|which|give me|pull up)\b", text)
    route = "summary" if summary else "date" if chronological else "list" if listing else "answer"
    result = Intent(route, oldest=bool(re.search(r"\b(oldest|earliest|first)\b", text)))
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
    result.attachments = bool(re.search(r"\b(attachments? only|only attachments?|attached files?)\b", text))
    text = re.sub(r"\b(attachments? only|only attachments?|attached files?)\b", " ", text)
    said = re.search(r"\b(?:did|has|have) (.+?) (?:say|said|mention|mentioned|write|written|send|sent|tell me)\b", text)
    if said:
        result.sender = said[1]
        text = text[said.end():]
    for field, word in (("sender", "from"), ("recipient", "to")):
        found = re.search(rf"\b{word}\s+(?:the )?(.+?)(?=\s+(?:from|to|about|on|regarding|concerning|discussing|mentioning|for|with)\b|$)", text)
        if found and (route != "answer" or word == "from" or "sent to " in text):
            setattr(result, field, found[1].strip())
            text = text[:found.start()] + " " + text[found.end():]
    text = re.sub(r"\s+", " ", text).strip()
    if route == "date":
        text = re.sub(r"\b(when|did|i|we|last|first|hear|heard|contact|was|my|our|most|recently|recent|latest|newest|oldest|earliest|receive|received|sent|send|me)\b", " ", text)
    text = re.sub(r"\b(please|show|find|list|display|search|pull up|give|me|summari[sz]e|summary|recap|overview|sum up|roundup|which|what|is|was|are|were|all|emails?|e-mails?|messages?|conversations?|threads?|discussions?|discussing|mentioning|regarding|concerning|about|the|a|an|of|for|on|my|our|sent)\b", " ", text)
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
