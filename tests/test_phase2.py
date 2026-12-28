"""Restart, edit, OCR, cross-owner and vector lookup acceptance tests."""
from email import policy
from email.parser import BytesParser
from io import BytesIO
import os
from pathlib import Path
import secrets

import pytest
from pypdf import PdfWriter

from app.ingest import import_folder, import_one, parse, split
from app.extract import extract
from app.api import create_app
from app.local import Ollama
from app.sample import fixture
from app.store import database, tenant
from app.retrieval import hybrid
from app.routing import Intent
from test_phase1 import serve

ROOT = Path("data/sample")


class Fake:
    def encoder(self):
        return "test"

    def embed(self, texts):
        return [[1] + [0]*767 for _ in texts]


def search(db, model, question):
    vector, = model.embed(["search_query: " + question])
    rows, _ = hybrid(db, Intent("answer", topic=question), vector)
    return rows[0]["title"], rows[0]["content"], rows[0]["location"]


def test_full_import_and_restart(tmp_path):
    live = os.getenv("RAG_LIVE") == "1"
    model = Ollama() if live else Fake()
    create = {name: secrets.token_urlsafe(20) for name in ("alice", "bob")}
    with database(tmp_path, create) as (pool, users):
        for name, owner in users.items():
            result = import_folder(pool, owner, "sample", ROOT / name, model)
            print(name, result)
            assert result["imported"] == 60 and result["attachments_indexed"] == 8
            assert result["failed"] == 0
    with database(tmp_path) as (pool, restored):
        assert restored == users
        for name, owner in users.items():
            stats = import_folder(pool, owner, "sample", ROOT / name, model)
            assert stats["unchanged"] == 60 and "chunks_written" not in stats
            code, amount, foreign = (("Maple", "42,500", "Willow") if name == "alice"
                                     else ("Willow", "19,700", "Maple"))
            with tenant(pool, owner) as db:
                assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 68
                rows = db.execute("""SELECT d.title,c.content,c.location FROM chunks c
                                    JOIN documents d ON (d.owner,d.id)=(c.owner,c.document)""").fetchall()
                assert len(rows) == 69
                assert not any(foreign in text for _, text, _ in rows)
                assert not any("Old draft" in text or "Sent from my desk" in text for _, text, _ in rows)
                meta, hour = db.execute("""SELECT metadata, extract(hour from sent_at AT TIME ZONE 'UTC')
                                FROM documents WHERE source_key='<mail-0@example.test>' AND part=''""").fetchone()
                assert meta["sender"][0]["address"] == "sarah@example.test" and hour == 14
                assert meta["to"][0]["address"] == name + "@example.test"
                assert meta["cc"][0]["address"] == "operations@example.test"
                cases = [
                    ("decision.pdf", amount, "approved Q4 budget", "Page 1"),
                    ("brief.docx", code + " Hall", "launch venue", "Document"),
                    ("brief.docx", code + " Arts", "stage sponsor", "Table 1"),
                    ("orders.xlsx", code + "-871", "supplier order number", "Purchasing row 2"),
                    ("workshop.pptx", code + " Academy", "training workshop", "Slide 1"),
                    ("team.csv", code + " Jones", "logistics manager", "CSV row 2"),
                    ("travel.txt", code + " Station", "shuttle departs", "Text"),
                    ("poster.png", code + " Gallery", "Gallery", "Image 1"),
                    ("scan.pdf", code + " Library", "Library", "Page 1")]
                for title, fact, question, location in cases:
                    assert any(t == title and fact in text and loc == location
                               for t, text, loc in rows), title
                    if live:
                        hit = search(db, model, question)
                        print(question, hit)
                        assert hit[0] == title and fact in hit[1] and hit[2] == location
                if live:
                    assert "checkpoint 60" in search(db, model, "Supplier review checkpoint 60")[1]
        if live:
            with serve(create_app(pool, model, secrets.token_bytes(32))) as client:
                sessions = {}
                for name in users:
                    login = client.post("/login", json={"username": name, "password": create[name]})
                    sessions[name] = {"Authorization": "Bearer " + login.json()["access_token"]}
                for name, project, amount, other in [
                        ("alice", "Orion", "42,500", "bob"), ("bob", "Cedar", "19,700", "alice")]:
                    query = {"question": f"What is the {project} Q4 approved budget?"}
                    reply = client.post("/query", json=query, headers=sessions[name]).json()
                    assert amount in reply["answer"], reply
                    link = reply["sources"][0]["url"]
                    assert amount in client.get(link, headers=sessions[name]).json()["text"]
                    assert client.get(link, headers=sessions[other]).status_code == 404
                def ask(question):
                    res = client.post("/query", headers=sessions["alice"], json={"question": question})
                    assert res.status_code == 200
                    payload = res.json()
                    for source in payload["sources"]:
                        url = source["url"]
                        opened = client.get(url, headers=sessions["alice"])
                        assert opened.status_code == 200
                        assert source["excerpt"] in opened.json()["text"]
                        assert client.get(url, headers=sessions["bob"]).status_code == 404
                    return payload

                budget = ask("What did Sarah say about the Q4 budget?")
                assert "42,500" in budget["answer"] and "19,700" not in budget["answer"]
                assert budget["sources"][0]["file"] == "decision.pdf"
                listing = ask("Show me emails discussing the API integration project")
                assert listing["route"] == "list" and len(listing["sources"]) == 8
                assert all("API integration" in s["subject"] for s in listing["sources"])
                latest = ask("When did I last hear from the marketing team?")
                assert "2025-11-28 14:00 UTC" in latest["answer"]
                summary = ask("Summarize all conversations about the product launch")
                assert summary["coverage"]["messages"] == 8
                assert summary["coverage"]["threads"] == 1
                assert 1 <= len(summary["sources"]) <= 3
                assert "Willow" not in summary["answer"]
                assert ask("What did Sarah say about moon rock permits?")["sources"] == []
                assert "42,500" in ask("Has Sarah mentioned the Q4 budget?")["answer"]
                assert len(ask("List emails related to API integration")["sources"]) == 8
                assert "2025-11-28" in ask("Newest email from marketing")["answer"]
                assert ask("Give me a recap of the product launch")["coverage"]["messages"] == 8


def test_atomic_change_removal_and_failure(tmp_path):
    with database(tmp_path, {"user": "random-demo"}) as (pool, users):
        owner = users["user"]

        def put(data, account="a", model=None, version="test"):
            return import_one(pool, owner, account, data, model or Fake(), version, "file")

        first = fixture("user", "old-price")
        second = fixture("user", "new-price")
        uid, _ = put(first)
        assert put(first)[1]["unchanged"] == 1

        class Broken(Fake):
            def embed(self, texts):
                return [[float("nan")]*768 for _ in texts]

        with pytest.raises(ValueError):
            put(second, model=Broken())
        with tenant(pool, owner) as db:
            assert db.execute("SELECT count(*) FROM chunks WHERE content='old-price'").fetchone()[0] == 1
        assert put(second)[0] == uid
        with tenant(pool, owner) as db:
            assert db.execute("SELECT count(*) FROM chunks WHERE content='old-price'").fetchone()[0] == 0
            assert db.execute("SELECT count(*) FROM chunks WHERE content='new-price'").fetchone()[0] == 1
        assert put(second, version="new-encoder")[1]["updated"] == 1
        assert put(b"Subject: Changed\n\nNo attachment")[1]["removed_attachments"] == 1
        assert put(first, account="b")[0] != uid
        with tenant(pool, owner) as db:
            assert not db.execute("SELECT * FROM chunks WHERE content='new-price'").fetchall()


def test_unreadable_attachments_and_chunk_overlap():
    msg = BytesParser(policy=policy.default).parsebytes(b"Subject: Report\nContent-Type: text/plain\n\nKeep this text")
    msg.add_attachment(b"bad", maintype="application", subtype="pdf", filename="broken.pdf")
    msg.add_attachment(b"x", maintype="application", subtype="octet-stream", filename="unknown.zip")
    docs, _ = parse(msg)
    assert [d.status for d in docs] == ["indexed", "failed", "unsupported"]
    assert docs[0].sections == [("Email", "Keep this text")]
    parts = list(split(" ".join(str(i) for i in range(800))))
    assert len(parts) >= 3 and parts[1].split()[0] == parts[0].split()[-38]


def test_encrypted_and_oversize():
    writer = PdfWriter()
    writer.add_blank_page(width=300, height=300)
    writer.encrypt("synthetic-password")
    data = BytesIO()
    writer.write(data)
    assert extract("locked.pdf", data.getvalue()) == ("encrypted", [])
    assert extract("large.txt", bytes(8 * 1024**2 + 1)) == ("oversize", [])


def test_mailbox_cli(tmp_path, monkeypatch, capsys):
    from app import mailbox

    home, source = tmp_path / "state", tmp_path / "inbox"
    source.mkdir()
    (source / "test.eml").write_bytes((ROOT / "alice/02.eml").read_bytes())
    password = secrets.token_urlsafe(20)
    monkeypatch.setattr(mailbox, "getpass", lambda prompt: password)
    if not os.getenv("RAG_LIVE"):
        monkeypatch.setattr(mailbox, "Ollama", Fake)

    def run(*args):
        monkeypatch.setattr("sys.argv", ["mailbox", "--home", str(home), *args])
        mailbox.main()

    run("create-user", "local")
    run("import", "local", str(source), "--account", "archive")
    assert '"imported": 1' in capsys.readouterr().out
    monkeypatch.setattr(mailbox, "getpass", lambda prompt: "wrong")
    with pytest.raises(SystemExit):
        run("import", "local", str(source), "--account", "archive")
    with database(home) as (pool, users), tenant(pool, users["local"]) as db:
        assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 2
