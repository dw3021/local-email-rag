"""Operator CLI. Each command owns an exclusive local database session."""
import argparse
from datetime import date
from getpass import getpass
import json
import os
from pathlib import Path
import secrets

from argon2.exceptions import VerifyMismatchError
from google.auth.exceptions import RefreshError
import uvicorn

from .api import create_app
from . import gmail
from .ingest import import_folder
from .local import Ollama
from .store import database, hasher


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--home", type=Path,
                        default=Path(os.environ["LOCALAPPDATA"]) / "LocalEmailRAG")
    commands = parser.add_subparsers(dest="action", required=True)
    register = commands.add_parser("create-user")
    register.add_argument("username")
    ingest = commands.add_parser("import")
    ingest.add_argument("username")
    ingest.add_argument("folder", type=Path)
    ingest.add_argument("--account", required=True)
    ingest.add_argument("--self-address", action="append", default=[],
                        help="Your address for excluding sent mail from date queries. Repeat for aliases.")
    commands.add_parser("serve")
    for action in ("gmail-link", "gmail-sync", "gmail-unlink"):
        cmd = commands.add_parser(action)
        cmd.add_argument("username")
        cmd.add_argument("--email", required=True, type=str.casefold)
        if action == "gmail-link":
            cmd.add_argument("--client", type=Path, required=True)
            cmd.add_argument("--label")
            cmd.add_argument("--since", type=date.fromisoformat)
            cmd.add_argument("--before", type=date.fromisoformat)
        elif action == "gmail-sync":
            cmd.add_argument("--full", action="store_true")
        else:
            cmd.add_argument("--remove-local-data", action="store_true", required=True)
    args = parser.parse_args()
    home = args.home.resolve()
    if home.is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error("Choose a database folder outside this checkout")
    create = {}
    if args.action == "create-user":
        if not 1 <= len(args.username.strip()) <= 80:
            parser.error("Username must be 1 to 80 characters")
        password = getpass("New password: ")
        if not 12 <= len(password) <= 256 or password != getpass("Repeat password: "):
            parser.error("Use matching passwords with 12 to 256 characters")
        create[args.username] = password
    with database(home, create) as (pool, users):
        model = Ollama()
        if args.action == "serve":
            uvicorn.run(create_app(pool, model, secrets.token_bytes(32)),
                        host="127.0.0.1", port=8000, access_log=False)
        elif args.action == "import" or args.action.startswith("gmail-"):
            if args.action == "import" and not args.folder.is_dir():
                parser.error("A directory containing EML files is required")
            with pool.connection() as db:
                row = db.execute("SELECT * FROM lookup_login(%s)", (args.username,)).fetchone()
            password = getpass("Local app password (never your Google password): ")
            try:
                if not row or not hasher.verify(row[1], password):
                    parser.error("Invalid credentials")
            except VerifyMismatchError:
                parser.error("Invalid credentials")
            if args.action.startswith("gmail-"):
                try:
                    run_gmail(args, pool, row[0], model)
                except gmail.GmailError as exc:
                    parser.error(str(exc))
                except RefreshError:
                    parser.error("Google rejected the saved grant. Run gmail-link again.")
                except Exception as exc:
                    # OAuth exceptions can include tokens, redirect URIs or message content.
                    parser.error(f"Gmail operation failed ({type(exc).__name__}). "
                                 "Check client configuration, account consent and local services.")
                return
            stats = import_folder(pool, row[0], args.account, args.folder, model, args.self_address)
            print(json.dumps(stats, indent=2))
            if stats["failed"] or stats["skipped"] or any(
                    k.startswith("attachments_") and k != "attachments_indexed" for k in stats):
                raise SystemExit(1)
        else:
            print("User created.")


def run_gmail(args, pool, owner, model):
    if args.action == "gmail-link":
        if not (args.label or args.since):
            raise gmail.GmailError("Choose --label or --since before connecting.")
        if args.before and args.since and args.before <= args.since:
            raise gmail.GmailError("--before must be later than --since.")
        print("Google grants mailbox-wide read access. The app filters imports locally and via Gmail.")
        gmail.link(pool, owner, args.email, args.client, args.label, args.since, args.before)
        print("Linked. Run gmail-sync to index the selection.")
    elif args.action == "gmail-sync":
        print(json.dumps(gmail.sync(pool, owner, args.email, model, args.full), indent=2))
    else:
        print(json.dumps(gmail.unlink(pool, owner, args.email), indent=2))


if __name__ == "__main__":
    main()
