"""Synthetic Google endpoints. No real Google browser, account or network calls."""
import base64
from datetime import date
import json
import os
from pathlib import Path
import secrets
from threading import Thread
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import build_opener, ProxyHandler

from google.auth.exceptions import RefreshError
import pytest
import requests
from oauthlib.oauth2 import MismatchingStateError

from app import gmail, google_auth
from app.api import create_app
from app.google_auth import GmailError, SCOPE, TOKEN
from app.local import Ollama
from app.store import database, tenant
from test_phase1 import serve
from test_phase2 import Fake

ADDRESS = "demo@example.test"
CLIENT = {"client_id": "test.apps.googleusercontent.com", "client_secret": "fake-client",
          "auth_uri": "https://accounts.google.com/o/oauth2/auth", "token_uri": TOKEN}


def message(mid, filename="01.eml", labels=None):
    raw = (Path("data/sample/alice") / filename).read_bytes()
    return dict(id=mid, threadId="thread-" + mid, internalDate="1759327200000",
                labelIds=["L1"] if labels is None else labels,
                raw=base64.urlsafe_b64encode(raw).decode().rstrip("="))


class Google:
    """Intercept prepared HTTP requests, including Google's token refresh POST."""
    def __init__(self):
        self.mail = {"a1": message("a1"), "b2": message("b2", "09.eml")}
        self.history = []
        self.cursor = "101"
        self.address = ADDRESS
        self.calls = []
        self.errors = []
        self.revoked = False
        self.refreshes = 0
        self.bad_state = False
        self.expired = False

    def open(self, url, **kwargs):
        url = urlsplit(url)
        assert url.hostname == "accounts.google.com"
        params = parse_qs(url.query)
        assert params["scope"] == [SCOPE] and params["code_challenge_method"] == ["S256"]
        assert params["access_type"] == ["offline"] and params["login_hint"] == [ADDRESS]
        redirect = params["redirect_uri"][0]
        assert urlsplit(redirect).hostname == "127.0.0.1"
        state = "wrong" if self.bad_state else params["state"][0]
        callback = redirect + "?" + urlencode({"state": state, "code": "simulated-code"})

        def respond():
            with build_opener(ProxyHandler({})).open(callback, timeout=10) as r:
                r.read()
        Thread(target=respond, daemon=True).start()
        return True

    def send(self, request, **kwargs):
        def reply(data, status=200):
            response = requests.Response()
            response.status_code = status
            response.request = request
            response.url = request.url
            response.headers["Content-Type"] = "application/json"
            response._content = json.dumps(data).encode()
            return response

        if request.url == TOKEN:
            assert request.method == "POST"
            body = parse_qs(request.body.decode() if isinstance(request.body, bytes) else request.body)
            data = dict(access_token="test-access", expires_in=3600, scope=SCOPE, token_type="Bearer")
            if "refresh_token" in body:
                self.refreshes += 1
                assert body["refresh_token"] == ["dummy-refresh"]
                if self.revoked:
                    return reply({"error": "invalid_grant"}, 400)
            else:
                assert body["code"] == ["simulated-code"] and body["code_verifier"]
                data["refresh_token"] = "dummy-refresh"
            return reply(data)
        assert request.method == "GET" and request.url.startswith(gmail.BASE)
        assert request.headers["Authorization"] == "Bearer test-access"
        path = request.url[len(gmail.BASE):].split("?")[0]
        params = {k: v[0] for k, v in parse_qs(urlsplit(request.url).query).items()}
        self.calls.append((path, params))
        if self.errors:
            return reply({}, self.errors.pop(0))
        offset = int(params.get("pageToken", 0))

        def page(rows, key):
            data = {key: rows[offset:offset+1]}
            if len(rows) > offset+1:
                data["nextPageToken"] = str(offset+1)
            return data

        if path == "profile":
            return reply(dict(emailAddress=self.address, historyId=self.cursor))
        if path == "labels":
            return reply({"labels": [{"id": "L1", "name": "RAG Demo"}]})
        if path == "messages":
            assert params["labelIds"] == "L1"
            return reply(page([{"id": k} for k in self.mail], "messages"))
        if path == "history":
            if self.expired:
                return reply({}, 404)
            return reply(dict(page(self.history, "history"), historyId=self.cursor))
        assert path.startswith("messages/")
        item = self.mail.get(path.split("/")[1])
        if not item:
            return reply({}, 404)
        fields = params["fields"].split(",")
        assert ("raw" in fields) == (params["format"] == "raw")
        return reply({k: v for k, v in item.items() if k in fields})


def test_date_boundaries_retries_and_exclusions(google):
    credentials = google_auth.authorize(google.client, ADDRESS)
    with google_auth.session(credentials) as http:
        api = gmail.Gmail(http)
        google.errors = [429, 503]
        assert api.profile(ADDRESS) == "101"
        assert len(google.calls) == 3
        google.errors = [500] * 4
        with pytest.raises(GmailError, match="retries"):
            api.profile(ADDRESS)
        with pytest.raises(GmailError):
            api.selection(None, None, None)
        with pytest.raises(GmailError):
            api.selection("not a real label", None, None)
        scope = api.selection(None, date(2025, 10, 1), date(2025, 10, 2))
        mid = "a1"
        item = google.mail[mid]
        item["internalDate"] = str(scope["since"] * 1000)
        assert api.message(mid, scope)
        google.calls.clear()
        for ms in (scope["since"] * 1000 - 1, scope["before"] * 1000):
            item["internalDate"] = str(ms)
            assert api.message(mid, scope) is None
        item["internalDate"] = str(scope["since"] * 1000)
        for label in ("DRAFT", "SPAM", "TRASH"):
            item["labelIds"] = [label]
            assert api.message(mid, scope) is None
        item.update(labelIds=["L1"], sizeEstimate=100_000_000)
        with pytest.raises(gmail.Oversize):
            api.message(mid, scope)
        assert all(q.get("format") == "metadata" for _, q in google.calls)


def test_partial_sync_replay_and_pending(tmp_path, google, monkeypatch):
    from app import ingest
    with database(tmp_path / "restart", {"alice": secrets.token_hex()}) as (pool, users):
        owner = users["alice"]
        gmail.link(pool, owner, ADDRESS, google.client, "RAG Demo", None, None)
        google.mail = {}
        gmail.sync(pool, owner, ADDRESS, Fake())
        google.cursor = "105"
        google.mail = {"a": message("a", "09.eml"), "b": message("b", "09.eml")}
        google.history = [{"messages": [{"id": "a"}, {"id": "b"}]}]

        class Broken(Fake):
            calls = 0

            def embed(self, texts):
                self.calls += 1
                if self.calls == 2:
                    raise RuntimeError("interruption")
                return super().embed(texts)

        with pytest.raises(RuntimeError, match="interruption"):
            gmail.sync(pool, owner, ADDRESS, Broken())
        assert checkpoint(pool, owner) == "101"
        stats = gmail.sync(pool, owner, ADDRESS, Fake())
        assert stats["imported"] == stats["unchanged"] == 1
        with tenant(pool, owner) as db:
            assert db.execute("SELECT count(*) FROM documents").fetchone()[0] == 2
        google.cursor = "108"
        google.mail["a"] = message("a", "06.eml")
        google.history = [{"messages": [{"id": "a"}]}]
        with monkeypatch.context() as patch:
            patch.setattr(ingest, "extract", lambda *args: ("timeout", []))
            stats = gmail.sync(pool, owner, ADDRESS, Fake())
            assert stats["pending"] == 1
        google.history.clear()
        stats = gmail.sync(pool, owner, ADDRESS, Fake())
        assert stats["pending"] == 0 and stats["attachments_indexed"] == 1
        assert checkpoint(pool, owner) == "108"
        assert gmail.sync(pool, owner, ADDRESS, Fake(), full=True)["unchanged"] == 2


@pytest.fixture
def google(tmp_path, monkeypatch):
    remote = Google()
    monkeypatch.setattr("webbrowser.get", lambda *a, **kw: remote)
    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send",
                        lambda adapter, req, **kwargs: remote.send(req, **kwargs))
    monkeypatch.setattr(gmail, "sleep", lambda _: None)
    remote.client = tmp_path / "client.json"
    remote.client.write_text(json.dumps({"installed": CLIENT}))
    return remote


def test_oauth_state_and_endpoint_validation(google):
    google.bad_state = True
    with pytest.raises(MismatchingStateError):
        google_auth.authorize(google.client, ADDRESS)
    assert not google.calls
    google.client.write_text(json.dumps({"installed": dict(CLIENT, token_uri="https://wrong.invalid")}))
    with pytest.raises(GmailError):
        google_auth.desktop_flow(google.client)


def checkpoint(pool, owner):
    with tenant(pool, owner) as db:
        return db.execute("SELECT checkpoint FROM gmail_links").fetchone()[0]


def test_google_lifecycle(tmp_path, google):
    home = tmp_path / "mail"
    passwords = {user: secrets.token_hex() for user in ["alice", "bob"]}
    model = Ollama() if os.getenv("RAG_LIVE") == "1" else Fake()
    with database(home, passwords) as (pool, users):
        a, b = users["alice"], users["bob"]
        gmail.link(pool, a, ADDRESS, google.client, "RAG Demo", date(2025, 10, 1), None)
        with tenant(pool, b) as db:
            assert not db.execute("SELECT * FROM gmail_links").fetchall()
        with pytest.raises(GmailError):
            gmail.sync(pool, b, ADDRESS, model)
        with tenant(pool, a) as db:
            blob, = db.execute("SELECT protected FROM gmail_links").fetchone()
            assert b"dummy-refresh" not in bytes(blob)
        report = gmail.sync(pool, a, ADDRESS, model)
        assert report["mode"] == "full" and report["imported"] == 2
        assert report["attachments_indexed"] == 1
        assert checkpoint(pool, a) == "101"
        assert len([x for x in google.calls if x[0] == "messages"]) == 2

    with database(home) as (pool, users):
        google.calls.clear()
        assert gmail.sync(pool, a, ADDRESS, model)["examined"] == 0
        assert [x[0] for x in google.calls] == ["profile", "history"]
        assert google.refreshes >= 2
        with tenant(pool, a) as db:
            doc = db.execute("SELECT id FROM documents WHERE parent IS NOT NULL").fetchone()[0]
        with serve(create_app(pool, model, secrets.token_bytes(32))) as client:
            for user in passwords:
                login = client.post("/login", json={"username": user, "password": passwords[user]})
                headers = {"Authorization": "Bearer " + login.json()["access_token"]}
                source = client.get(f"/sources/{doc}", headers=headers)
                if user == "bob":
                    assert source.status_code == 404
                else:
                    assert source.json()["gmail_url"] == "https://mail.google.com/mail/u/?authuser=demo%40example.test#all/a1"
                    assert "42,500" in source.json()["text"]
                    if os.getenv("RAG_LIVE") == "1":
                        result = client.post("/query", headers=headers,
                                             json={"question": "What did Sarah say about the Q4 budget?"}).json()
                        assert "42,500" in result["answer"]
                        assert result["sources"][0]["url"] == f"/sources/{doc}"

        google.cursor = "107"
        google.mail["a1"]["labelIds"] = ["INBOX"]
        del google.mail["b2"]
        google.mail["c3"] = message("c3", "06.eml")
        google.history = [{"labelsRemoved": [{"message": {"id": "a1"}}]},
                          {"messagesDeleted": [{"message": {"id": "b2"}}]},
                          {"messagesAdded": [{"message": {"id": "c3"}}]},
                          {"labelsAdded": [{"message": {"id": "c3"}}]}]
        google.calls.clear()
        report = gmail.sync(pool, a, ADDRESS, model)
        assert report["mode"] == "incremental" and report["examined"] == 3
        assert report["removed"] == 2 and report["imported"] == 1
        assert [p for p, q in google.calls if q.get("format") == "raw"] == ["messages/c3"]
        assert all(q["startHistoryId"] == "101" for p, q in google.calls if p == "history")
        assert checkpoint(pool, a) == "107"
        with tenant(pool, a) as db:
            assert not db.execute("SELECT * FROM chunks WHERE document=%s", (doc,)).fetchall()
        google.expired = True
        google.cursor = "111"
        google.mail = {"d4": message("d4", "09.eml")}
        report = gmail.sync(pool, a, ADDRESS, model)
        assert report["mode"] == "recovery" and report["removed"] == 1
        assert checkpoint(pool, a) == "111"
        google.address = "different@example.test"
        with pytest.raises(GmailError, match="differs"):
            gmail.sync(pool, a, ADDRESS, model)
        google.address = ADDRESS
        google.revoked = True
        with pytest.raises(RefreshError):
            gmail.sync(pool, a, ADDRESS, model)
        assert checkpoint(pool, a) == "111"
        assert gmail.unlink(pool, a, ADDRESS) == {"removed": 1}
        with tenant(pool, a) as db:
            assert not db.execute("SELECT * FROM gmail_links").fetchall()
            assert not db.execute("SELECT * FROM documents").fetchall()
