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


def demonstrate(client, passwords):
    sessions = {}
    for user, password in passwords.items():
        result = client.post("/login", json={"username": user, "password": password})
        token = result.raise_for_status().json()["access_token"]
        sessions[user] = {"Authorization": "Bearer " + token}

    def ask(user, question):
        print(f"\n{user} > {question}")
        headers = sessions[user]
        other = sessions["bob" if user == "alice" else "alice"]
        reply = client.post("/query", json={"question": question}, headers=headers)
        data = reply.raise_for_status().json()
        print(data["answer"])
        for source in data["sources"]:
            url = source["url"]
            page = client.get(url, headers=headers).raise_for_status().json()
            check(source["excerpt"] in page["text"], "Citation mismatch")
            check(client.get(url, headers=other).status_code == 404, "Cross-user read")
            if page.get("parent"):
                parent = page["parent"]
                client.get(parent, headers=headers).raise_for_status()
                check(client.get(parent, headers=other).status_code == 404, "Parent exposed")
            print("  Verified", source.get("file") or source["subject"], url, "| other user 404")
        return data

    question = "What did Sarah say about the Q4 budget?"
    budget = ask("alice", question)
    check("42,500" in budget["answer"] and "19,700" not in budget["answer"]
          and budget["sources"][0]["file"] == "decision.pdf", "Alice budget mismatch")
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
    bob = ask("bob", question)
    check("19,700" in bob["answer"] and "42,500" not in bob["answer"]
          and bob["sources"][0]["file"] == "decision.pdf", "Bob budget mismatch")


def main():
    sys.addaudithook(loopback_only)
    passwords = {name: secrets.token_urlsafe(20) for name in ("alice", "bob")}
    model = Ollama()
    with sandbox(passwords) as (pool, users), TemporaryDirectory() as folder:
        generate(Path(folder))
        for name, owner in users.items():
            path = Path(folder) / name
            first = import_folder(pool, owner, "sample", path, model)
            repeat = import_folder(pool, owner, "sample", path, model)
            print(name, first, "repeat", repeat)
            check(first["imported"] == 60 and first["attachments_indexed"] == 8
                  and first["chunks_written"] == 69 and repeat["unchanged"] == 60
                  and not repeat.get("chunks_written"), "Import count mismatch")
        with serve(create_app(pool, model, secrets.token_bytes(32))) as client:
            demonstrate(client, passwords)
    print("PASS - imports, queries, citations and user isolation")


if __name__ == "__main__":
    main()
