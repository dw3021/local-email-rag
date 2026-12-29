"""Run the synthetic demo through authenticated HTTP with local models."""
import secrets
import sys
from ipaddress import ip_address
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api import create_app
from app.fixtures import generate
from app.ingest import import_folder
from app.local import Ollama
from app.store import sandbox
from eval.server import serve


def loopback_only(event, args):
    if event == "socket.connect" and not ip_address(args[1][0]).is_loopback:
        raise RuntimeError("External connection blocked in synthetic demo")


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def sign_in(client, passwords):
    sessions = {}
    for user, password in passwords.items():
        result = client.post("/login", json={"username": user, "password": password})
        token = result.raise_for_status().json()["access_token"]
        sessions[user] = {"Authorization": "Bearer " + token}

    return sessions


def verify_source(client, source, owner, other):
    """Check the attachment and its parent email with both logins."""
    url = source["url"]
    page = client.get(url, headers=owner).raise_for_status().json()
    check(source["excerpt"] in page["text"], f"Missing excerpt at {url}")
    check(client.get(url, headers=other).status_code == 404, f"Other user could read {url}")

    parent = page.get("parent")
    if parent:
        client.get(parent, headers=owner).raise_for_status()
        check(client.get(parent, headers=other).status_code == 404, f"Parent exposed at {parent}")
    print("  Verified", source.get("file") or source["subject"], url, "| other user 404")


def check_budget(reply, expected, unexpected):
    answer = reply["answer"]
    sources = reply["sources"]
    check(expected in answer and unexpected not in answer, f"Expected only {expected} in {answer}")
    check(sources and sources[0]["file"] == "decision.pdf", "Missing budget PDF")


def demonstrate(client, passwords):
    sessions = sign_in(client, passwords)

    def ask(user, question):
        print(f"\n{user} > {question}")
        headers = sessions[user]
        other = sessions["bob" if user == "alice" else "alice"]
        reply = client.post("/query", json={"question": question}, headers=headers)
        data = reply.raise_for_status().json()
        print(data["answer"])
        for source in data["sources"]:
            verify_source(client, source, headers, other)
        return data

    question = "What did Sarah say about the Q4 budget?"
    check_budget(ask("alice", question), "42,500", "19,700")

    listing = ask("alice", "Show me emails discussing the API integration project")
    check(listing["route"] == "list" and len({s["url"] for s in listing["sources"]}) == 8
          and all("API integration" in s["subject"] for s in listing["sources"]), "List mismatch")
    latest = ask("alice", "When did I last hear from the marketing team?")
    check(latest["sources"] and "2025-11-28 14:00 UTC" in latest["answer"], "Date mismatch")
    summary = ask("alice", "Summarize all conversations about the product launch")
    check(summary["coverage"]["messages"] == 8 and summary["coverage"]["threads"] == 1
          and 1 <= len(summary["sources"]) <= 3, "Summary mismatch")
    check(not ask("alice", "What did Sarah say about moon rock permits?")["sources"],
          "Unexpected evidence")
    check_budget(ask("bob", question), "19,700", "42,500")


def check_imports(pool, owner, name, path, model):
    first = import_folder(pool, owner, "sample", path, model)
    repeat = import_folder(pool, owner, "sample", path, model)
    check(first["imported"] == 60 and first["attachments_indexed"] == 8
          and first["chunks_written"] == 69, f"Incomplete import for {name}: {first}")
    check(repeat["unchanged"] == 60 and not repeat.get("chunks_written"),
          f"Reimport changed {name}'s mailbox: {repeat}")
    print(f"{name}: 60 emails, 8 attachments, 69 chunks. Second import skipped 60 unchanged emails.")


def main():
    sys.addaudithook(loopback_only)
    passwords = {name: secrets.token_urlsafe(20) for name in ("alice", "bob")}
    model = Ollama()
    with sandbox(passwords) as (pool, users), TemporaryDirectory() as folder:
        generate(Path(folder))
        for name, owner in users.items():
            check_imports(pool, owner, name, Path(folder) / name, model)
        with serve(create_app(pool, model, secrets.token_bytes(32))) as client:
            demonstrate(client, passwords)
    print("PASS - imports, queries, citations and user isolation")


if __name__ == "__main__":
    main()
