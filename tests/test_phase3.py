"""Exercise routing, retrieval, coverage and citation validation independently of model speed."""
from datetime import date
from email.message import EmailMessage
import secrets

import pytest

from app.answers import ask
from app.ingest import import_one
from app.retrieval import fuse
from app.routing import Clarify, interpret
from app.store import sandbox


class Selector:
    def embed(self, texts):
        return [[1] + [0] * 767 for _ in texts]

    def answer(self, question, evidence):
        return evidence if "budget" in question and "budget" in evidence else "NONE"

    def select(self, question, candidates, limit):
        return [0, len(candidates)-1, -1, 9999, "untrusted"]


def test_rank_fusion_uses_both_lists():
    a, b, c = [{"doc": name, "ordinal": 0} for name in "abc"]
    assert fuse([a, b], [c, b]) == [b, a, c]
    assert fuse([], [a, b]) == [a, b]


@pytest.mark.parametrize("text,route,topic,sender", [
    ("What did Sarah say about the Q4 budget?", "answer", "q4 budget", "sarah"),
    ("Has Sarah mentioned the Q4 budget?", "answer", "q4 budget", "sarah"),
    ("Can you list emails related to API integration?", "list", "api integration", ""),
    ("Which messages were sent by Sarah about Orion?", "list", "orion", "sarah"),
    ("When did I last hear from the marketing team?", "date", "", "marketing team"),
    ("Newest email from Sarah about the launch", "date", "launch", "sarah"),
    ("Give me a recap of all conversations about launch", "summary", "launch", ""),
])
def test_intent(text, route, topic, sender):
    intent = interpret(text)
    assert (intent.route, intent.topic, intent.sender) == (route, topic, sender)


def test_dates():
    intent = interpret("List emails to Bob between 2025-12-01 and 2025-12-31")
    assert (intent.recipient, intent.since, intent.until) == ("bob", date(2025,12,1), date(2026,1,1))
    for text in ("email on 2025-02-29", "email from last month", "email on 05/06/2025",
                 "email since 2026-02-01 before 2025-02-01"):
        with pytest.raises(Clarify):
            interpret(text)


@pytest.fixture(scope="module")
def mail():
    with sandbox({"a": secrets.token_hex(), "b": secrets.token_hex()}) as (pool, users):
        def add(index, sender, subject, body, day=None, thread=None, owner="a", account="me@example.test"):
            msg = EmailMessage()
            msg["From"] = sender
            msg["To"] = "Pat <pat@example.test>"
            msg["Message-ID"] = f"<{index}@example.test>"
            if thread is not None:
                msg["References"] = f"<{thread}@example.test>"
            if day:
                msg["Date"] = f"{day} Nov 2025 23:00:00 -0500"
            msg["Subject"] = subject
            msg.set_content(body)
            return import_one(pool, users[owner], account, msg.as_bytes(), Selector(), "fixture",
                              self_addresses=["alias@example.test"])[0]

        for i in range(26):
            add(i, "Morgan <marketing@example.test>", "Launch plan",
                f"Launch milestone {i}.", i+1, 0)
        add(26, "Morgan <marketing@example.test>", "Follow-up", "Final approval granted.", 27, 0)
        add(27, "me@example.test", "Outgoing", "Self copy.", 29)
        add(28, "Morgan <marketing@example.test>", "No date", "No timestamp.")
        add(29, "Sarah <sarah@example.test>", "Budget", "Proposed budget was 11.", 3)
        add(30, "Sarah <sarah@example.test>", "Budget", "Revised budget is 22.", 8, 29)
        add(31, "Sam <sam1@example.test>", "Meeting", "First meeting.", 1)
        add(32, "Sam <sam2@example.test>", "Meeting", "Other meeting.", 2)
        add(33, "other@example.test", "Unrelated", "Separate account.", 1, 0, account="work")
        add(34, "other@example.test", "Launch plan", "Second launch approved.", 5)
        add(35, "Morgan <marketing@example.test>", "Launch plan", "Private milestone.", 30, 0, owner="b")
        add(36, "alias@example.test", "My other address", "Sent.", 30)
        for i in range(75):
            add(100+i, "more@example.test", "Review notes", f"Note {i}.", thread=100)

        def run(question, model=None):
            return ask(pool, users["a"], model or Selector(), question)
        yield run


def test_chronology_and_scoped_addresses(mail):
    assert "2025-11-28 04:00 UTC" in mail("Latest email")["answer"]
    assert "2025-11-28" in mail("When did I last hear from marketing?")["answer"]
    assert "2025-11-02" in mail("Earliest email from marketing")["answer"]
    assert "2025-11-09" in mail("Newest message from Sarah to Pat about budget")["answer"]
    assert "2025-11-04" in mail("Latest email from Sarah before 2025-11-09")["answer"]
    assert mail("Last email from Sam")["route"] == "clarify"
    assert mail("Last email from nobody")["sources"] == []
    assert mail("Latest email from marketing to nobody")["sources"] == []
    assert len(mail("Show emails from marketing")["sources"]) == 10
    assert mail("Who most recently contacted me from marketing?")["route"] == "date"


def test_ordinal_question_limits_answer_to_one_message(mail):
    first = mail("What did Sarah say in her first email about the budget?")
    assert first["route"] == "answer"
    assert "11." in first["answer"] and "22." not in first["answer"]
    last = mail("What did Sarah say in her latest email about the budget?")
    assert "22." in last["answer"] and "11." not in last["answer"]


def test_long_summary_and_scoped_threads(mail):
    result = mail("Summarize all conversations about the launch")
    assert result["coverage"]["threads"] == 2
    assert result["coverage"]["messages"] == 28
    assert "Final approval granted" in result["answer"]
    assert "Second launch approved" in result["answer"]
    assert "Private milestone" not in result["answer"]
    assert "Separate account" not in result["answer"]
    assert "9999" not in result["answer"]
    assert len(result["sources"]) <= 6
    for i, source in enumerate(result["sources"], 1):
        assert f"[{i}]" in result["answer"] and source["url"].startswith("/sources/")
    assert mail("Summarize emails about zebras")["sources"] == []
    beyond_page = mail("Summarize review notes")
    assert beyond_page["coverage"]["messages"] == 75
    assert beyond_page["coverage"]["undated"] == 75
    assert "Coverage gaps" in beyond_page["answer"]


def test_conflicts_and_unsupported_claims(mail):
    answer = mail("What did Sarah say about the budget?")
    assert answer["answer"].index("11.") < answer["answer"].index("22.")
    assert len(answer["sources"]) == 2

    class Invented(Selector):
        def answer(self, question, evidence):
            return "Unsupported claim [123]"

    assert mail("What was the budget?", Invented())["sources"] == []
    assert mail("What did Sarah say about zebras?")["sources"] == []
