"""Regression cases for retrieval, evidence and provider boundaries."""
from io import BytesIO
from unittest.mock import Mock, patch

from fastapi import HTTPException
from pypdf import PdfWriter
import pypdfium2
import pytest

from app import drive, extract
from app.answers import listing, source_span, summarize
from app.gmail import Gmail
from app.local import Ollama
from app.routing import interpret


def hit(key, score, provider="email"):
    return dict(doc=key, ordinal=0, mail=key, provider=provider, account="me",
                thread="same", stamp=None, missing=1, title=key, subject=key,
                sender="Sarah", location=None, page=None, content=key, similarity=score)


def test_semantic_list_preserves_rank_and_deduplicates():
    keyword = hit("keyword", 0.3)
    related = hit("related", 0.70)
    results = listing([related, keyword, related, hit("weak", 0.69)], [keyword],
                      interpret("Show emails about launch"))
    assert [s["file"] for s in results["sources"]] == ["related", "keyword"]


@pytest.mark.parametrize("order", [True, False])
def test_mixed_coverage(order):
    rows = [hit("file", 1, "drive"), hit("email", 1)]
    result = summarize(None, "launch", rows if order else rows[::-1])
    coverage = result["coverage"]
    assert coverage["files"] == coverage["messages"] == coverage["threads"] == 1
    assert coverage["unindexed_attachments"] == coverage["undated"] == 1
    assert "Drive files" in result["answer"] and "messages" in result["answer"]


def test_exact_source_after_normalization():
    original = "Sarah’s budget\n is $42,500."
    assert source_span('"Sarah\'s budget is $42,500"', original) == original
    for invalid in ["NONE", "Sarah’s budget is $42,501.", "$42", "approved", " "]:
        assert source_span(invalid, original) is None


def test_dates_and_content():
    q = interpret("What did Sarah say in her first email about the Q4 budget?")
    assert (q.route, q.sender, q.topic) == ("answer", "sarah", "q4 budget")
    assert q.single_message and q.oldest
    assert interpret("Show me the latest email from Sarah").route == "date"
    assert interpret("When did Sarah last write?").sender == "sarah"
    assert interpret("List emails about first aid").route == "list"
    assert interpret("When is the product launch?").route == "answer"


def test_missing_encoder():
    with patch("app.local.httpx.Client") as client:
        response = client.return_value.__enter__.return_value.get.return_value
        response.raise_for_status.return_value.json.return_value = {"models": []}
        with pytest.raises(HTTPException) as exc:
            Ollama().encoder()
    assert exc.value.status_code == 503 and "ollama pull" in exc.value.detail


def test_mixed_case_google_account():
    client = Mock()
    client.get.return_value = {"emailAddress": "ALICE@example.test", "historyId": "45"}
    assert Gmail.profile(client, "Alice@example.test") == "45"
    client.get.return_value = Mock()
    client.get.return_value.json.return_value = {"user": {"emailAddress": "ALICE@example.test"}}
    drive.verify(client, "Alice@example.test")


def test_open_pdfium_once_for_two_scans():
    pdf = PdfWriter()
    for _ in range(2):
        pdf.add_blank_page(width=50, height=50)
    stream = BytesIO()
    pdf.write(stream)
    with patch.object(pypdfium2, "PdfDocument", wraps=pypdfium2.PdfDocument) as opener, \
            patch.object(extract, "ocr", return_value="scan"):
        assert list(extract.read(".pdf", stream.getvalue())) == [("Page 1", "scan"), ("Page 2", "scan")]
        assert opener.call_count == 1
