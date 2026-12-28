"""Real PostgreSQL and PDF parsing in every run. Set RAG_LIVE=1 for Ollama."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
import secrets
import socket
from threading import Thread
import time
from uuid import uuid4

import httpx
import uvicorn
import jwt
import psycopg
import pytest

from app.api import create_app
from app.local import Ollama
from app.sample import seed
from app.store import sandbox, tenant


class Stub:
    def embed(self, texts):
        return [[1.0] + [0.0] * 767 for _ in texts]

    def answer(self, question, evidence):
        return evidence if question.split()[3] in evidence else "NONE"


@contextmanager
def serve(app):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
        thread = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Local test server failed to start")
                time.sleep(0.02)
            with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False,
                              timeout=600) as client:
                yield client
        finally:
            server.should_exit = True
            thread.join(timeout=10)
            assert not thread.is_alive()


@pytest.fixture(scope="module")
def setup():
    passwords = {name: secrets.token_urlsafe(20) for name in ("alice", "bob")}
    key = secrets.token_bytes(32)
    with sandbox(passwords) as (pool, users):
        model = Ollama() if os.getenv("RAG_LIVE") == "1" else Stub()
        ids = seed(pool, users, model)
        with serve(create_app(pool, model, key)) as client:
            headers = {}
            for name, password in passwords.items():
                response = client.post("/login", json={"username": name, "password": password})
                assert response.status_code == 200
                headers[name] = {"Authorization": "Bearer " + response.json()["access_token"]}
            yield client, headers, ids, pool, users, key


def test_local_page_and_invalid_input(setup):
    client, *_ = setup
    page = client.get("/")
    assert page.status_code == 200 and "Search your email" in page.text
    assert "https://" not in page.text
    response = client.post("/login", json={"password": "hidden-value"})
    assert response.status_code == 422 and "hidden-value" not in response.text


def test_login_and_tokens(setup):
    client, headers, ids, _, users, key = setup
    for name in ("alice", "unknown"):
        assert client.post("/login", json={"username": name, "password": "wrong"}).status_code == 401
    now = int(time.time())
    claims = dict(sub=str(users["alice"]), iat=now-120, exp=now+900, aud="mail", iss="local")
    invalid = [None, "broken", jwt.encode(claims, secrets.token_bytes(32)),
               jwt.encode(dict(claims, exp=now-10), key),
               jwt.encode(dict(claims, aud="other"), key),
               jwt.encode({k: v for k, v in claims.items() if k != "exp"}, key)]
    for token in invalid:
        auth = {"Authorization": "Bearer " + token} if token else {}
        assert client.post("/query", headers=auth, json={"question": "Budget?"}).status_code == 401
        assert client.get(f"/sources/{ids['alice'][1]}", headers=auth).status_code == 401
    res = client.post("/query", headers=headers["bob"],
                      json={"question": "Budget?", "user_id": str(users["alice"])})
    assert res.status_code == 422


@pytest.mark.parametrize("name,other,project,amount,foreign", [
    ("alice", "bob", "Orion", "42,500", "19,700"),
    ("bob", "alice", "Cedar", "19,700", "42,500")])
def test_cited_pdf_and_denials(setup, name, other, project, amount, foreign):
    client, headers, ids, *_ = setup
    question = {"question": f"What is the {project} Q4 approved budget?"}
    response = client.post("/query", headers=headers[name], json=question)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert amount in response.json()["answer"] and foreign not in response.text
    source, = response.json()["sources"]
    assert source == {"url": f"/sources/{ids[name][1]}", "file": "decision.pdf", "page": 1}
    pdf = client.get(source["url"], headers=headers[name]).json()
    assert amount in pdf["text"]
    assert pdf["parent"] == f"/sources/{ids[name][0]}"
    email = client.get(pdf["parent"], headers=headers[name]).json()
    assert "attached" in email["text"] and amount not in email["text"]
    for path in (source["url"], pdf["parent"]):
        assert client.get(path, headers=headers[other]).status_code == 404
    denied = client.post("/query", headers=headers[other], json=question)
    assert denied.json() == {"answer": "No matching evidence.", "sources": []}


def test_database_boundaries(setup):
    _, _, ids, pool, users, _ = setup
    alice, bob = users["alice"], users["bob"]
    with pool.connection() as db:
        pid = db.info.backend_pid
        assert db.execute("SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
                          "WHERE rolname=current_user").fetchone() == ("rag_runtime", False, False)
        assert not db.execute("SELECT * FROM documents").fetchall()
        assert not db.execute("SELECT * FROM chunks").fetchall()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("SELECT * FROM users")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("INSERT INTO documents VALUES (%s,%s,NULL,'a','b')", (alice, uuid4()))
    with tenant(pool, alice) as db:
        assert db.info.backend_pid == pid
        assert db.execute("SELECT DISTINCT owner FROM chunks").fetchall() == [(alice,)]
    with pool.connection() as db:
        assert not db.execute("SELECT * FROM documents").fetchall()
    with pytest.raises(psycopg.errors.InsufficientPrivilege), tenant(pool, alice) as db:
        db.execute("INSERT INTO documents VALUES (%s,%s,NULL,'a','b')", (bob, uuid4()))
    with pytest.raises(psycopg.errors.ForeignKeyViolation), tenant(pool, alice) as db:
        db.execute("INSERT INTO documents VALUES (%s,%s,%s,'a','b')", (alice, uuid4(), ids["bob"][0]))
    with pytest.raises(psycopg.errors.InsufficientPrivilege), tenant(pool, alice) as db:
        db.execute("INSERT INTO chunks VALUES (%s,%s,2,'bad',%s::vector)",
                   (bob, ids["bob"][1], str([1] * 768)))
    with pool.connection() as db:
        assert db.info.backend_pid == pid
        assert not db.execute("SELECT * FROM chunks").fetchall()
    with tenant(pool, bob) as db:
        assert db.info.backend_pid == pid
        assert db.execute("SELECT DISTINCT owner FROM documents").fetchall() == [(bob,)]


def test_concurrent_readers(setup):
    client, headers, ids, *_ = setup

    def read(pair):
        user, owner = pair
        response = client.get(f"/sources/{ids[owner][1]}", headers=headers[user])
        assert response.status_code == (200 if user == owner else 404)

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(read, [(a, b) for a in ids for b in ids] * 5))
