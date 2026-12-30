"""Google traffic is intercepted. Exercise real OAuth, export parsing, RLS and HTTP."""
from io import BytesIO
import json
import os
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
import requests

from app import drive, google_auth
from app.api import create_app
from app.ingest import import_one
from app.local import Ollama
from app.store import database, tenant
from eval.server import serve
from scripts.drive_demo import SampleDrive, demonstrate, seed_drive
from app.demo import seed_demo
from test_phase2 import Fake
import test_phase4


class DriveServer(test_phase4.Google):
    def __init__(self):
        super().__init__()
        self.sample = SampleDrive("alice")
        self.sample.address = test_phase4.ADDRESS
        self.version = "1"
        self.downloads = []
        self.status = 200
        self.content = b"Original itinerary"

    def send(self, request, **kwargs):
        if request.url == google_auth.TOKEN:
            return super().send(request, **kwargs)
        assert request.method == "GET" and request.url.startswith(drive.BASE + "/")
        assert request.headers["Authorization"] == "Bearer test-access"
        url = request.url.split("?")[0]
        params = {k: v[0] for k, v in parse_qs(urlsplit(request.url).query).items()}
        if url.endswith("/files/text"):
            response = requests.Response()
            response.status_code = self.status
            if params.get("alt") == "media":
                self.downloads.append("text")
                response.raw = BytesIO(self.content)
            else:
                response._content = json.dumps(dict(
                    id="text", name="Travel", mimeType="text/plain", version=self.version,
                    modifiedTime="2025-10-01T00:00:00Z", capabilities={"canDownload": True}
                )).encode()
                response._content_consumed = True
            return response
        if url.endswith("/export"):
            self.downloads.append(params["mimeType"])
        return self.sample.get(url, params=params)


@pytest.fixture
def remote(tmp_path, monkeypatch):
    server = DriveServer()
    monkeypatch.setattr(test_phase4, "SCOPE", drive.SCOPE)
    monkeypatch.setattr("webbrowser.get", lambda *a, **kw: server)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send",
                        lambda adapter, req, **kwargs: server.send(req, **kwargs))
    server.client = tmp_path / "client.json"
    server.client.write_text(json.dumps({"installed": test_phase4.CLIENT}))
    return server


def test_selected_files_and_grant_lifecycle(remote, tmp_path):
    address = test_phase4.ADDRESS
    with database(tmp_path / "db", {"alice": "random", "bob": "random"}) as (pool, users):
        alice, bob = users["alice"], users["bob"]
        with pytest.raises(drive.GoogleError, match="file ID"):
            drive.link(pool, alice, address, remote.client, ["../wrong"])
        remote.sample.address = "wrong@example.test"
        with pytest.raises(drive.GoogleError, match="does not match"):
            drive.link(pool, alice, address, remote.client, ["notes"])
        remote.sample.address = address
        drive.link(pool, alice, address, remote.client, ["notes", "inventory", "agenda", "text"])
        with tenant(pool, bob) as db:
            assert not db.execute("SELECT * FROM drive_links").fetchall()
        with pytest.raises(drive.GoogleError):
            drive.sync(pool, bob, address, Fake())
        with pytest.raises(ValueError, match="reserved"):
            import_one(pool, alice, "drive:" + address, b"", Fake(), "test")

    with database(tmp_path / "db") as (pool, users):
        def sync():
            return drive.sync(pool, alice, address, Fake())

        assert sync()["imported"] == 4
        assert set(remote.downloads) == set(drive.EXPORT.values()) | {"text"}
        assert sync()["unchanged"] == 4 and len(remote.downloads) == 4
        assert remote.refreshes >= 2
        with tenant(pool, alice) as db:
            note = db.execute("SELECT metadata FROM documents WHERE source_key='notes'").fetchone()[0]
            assert drive.source_url(note) == "https://drive.google.com/open?id=notes"
        remote.version = "2"
        remote.content = b"New itinerary"
        assert sync()["updated"] == 1
        remote.status = 503
        with pytest.raises(requests.HTTPError):
            sync()
        with tenant(pool, alice) as db:
            assert db.execute("SELECT body FROM documents WHERE source_key='text'").fetchone()[0] == "New itinerary"
        remote.status = 404
        assert sync()["removed"] == 1
        drive.link(pool, alice, address, remote.client, ["notes"])
        assert drive.unlink(pool, alice, address)["removed"] == 1
        with tenant(pool, alice) as db:
            for table in ("drive_links", "documents", "chunks"):
                assert not db.execute(f"SELECT 1 FROM {table}").fetchone()


def test_unified_search_and_private_sources(tmp_path):
    class Model(Fake):
        def embed(self, texts):
            topics = ("rehearsal", "printer", "keynote", "launch")
            return [[1] + [int(t in text.casefold()) for t in topics] + [0] * 763 for text in texts]

        def select(self, question, candidates, limit):
            return list(range(limit))

        def answer(self, question, evidence):
            return evidence if "rehearsal is in" in evidence else "NONE"

    model = Ollama() if os.getenv("RAG_LIVE") == "1" else Model()
    passwords = {u: secrets.token_urlsafe(16) for u in ("alice", "bob")}
    with database(tmp_path, passwords) as (pool, users):
        seed_demo(pool, users, model)
        seed_drive(pool, users, model)
        with serve(create_app(pool, model, secrets.token_bytes(32))) as client:
            demonstrate(client, passwords)
            token = client.post("/login", json=dict(username="alice", password=passwords["alice"])).json()
            headers = {"Authorization": "Bearer " + token["access_token"]}

            def query(question, source="all"):
                return client.post("/query", headers=headers, json=dict(question=question, source=source))

            mixed = query("Summarize emails and Drive files about launch").json()
            assert mixed["coverage"]["files"] == 1
            assert mixed["coverage"]["messages"] > 0
            assert {s.get("provider", "email") for s in mixed["sources"]} == {"email", "drive"}
            assert query("Show launch", "unknown").status_code == 422
            for data in (query("Show emails about launch"), query("Show launch", "email")):
                assert all(s.get("provider") != "drive" for s in data.json()["sources"])
            result = query("Show Drive files about launch").json()
            assert len(result["sources"]) == 1
            url = result["sources"][0]["url"]
            assert client.get(url, headers=headers).json()["drive_url"] is None
            assert query("Summarize launch", "drive").json()["coverage"] == {"files": 1}
            assert "2025-12-20" in query("Latest keynote", "drive").json()["answer"]


def test_download_limit_and_link_validation(monkeypatch):
    monkeypatch.setattr(drive, "LIMIT", 4)
    sample = SampleDrive("alice")
    result = drive.download(sample, drive.BASE + "/files/notes", "application/vnd.google-apps.document")
    assert result == ("oversize", [])
    assert drive.source_url({"drive_id": "../bad"}) is None
