"""Start a loopback-only, disposable demo. Credentials expire with this process."""
import secrets
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from .api import create_app
from .local import Ollama
from .fixtures import generate
from .ingest import import_folder
from .store import sandbox


def seed_demo(pool, users, model):
    # Generate only synthetic messages, regardless of what is in the checkout.
    with TemporaryDirectory(prefix="demo-eml-") as folder:
        generate(Path(folder))
        for name, owner in users.items():
            stats = import_folder(pool, owner, "sample", Path(folder) / name, model)
            if stats["imported"] != 60 or stats.get("attachments_indexed") != 8:
                raise RuntimeError(f"Incomplete demo import for {name}: {stats}")
            print(f"Loaded {name}: 60 messages and 8 attachments", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--drive", action="store_true", help="Add simulated Drive exports")
    args = parser.parse_args()
    passwords = {name: secrets.token_urlsafe(16) for name in ("alice", "bob")}
    model = Ollama()
    with sandbox(passwords) as (pool, users):
        seed_demo(pool, users, model)
        if args.drive:
            from scripts.drive_demo import seed_drive
            seed_drive(pool, users, model)
        print("Open http://127.0.0.1:8000 and use these temporary logins:")
        for name, password in passwords.items():
            print(name, password)
        uvicorn.run(create_app(pool, model, secrets.token_bytes(32), token_ttl=3600),
                    host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
