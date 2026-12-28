"""Start a loopback-only, disposable demo. Credentials expire with this process."""
import secrets

import uvicorn

from .api import create_app
from .local import Ollama
from .sample import seed
from .store import sandbox


def main():
    passwords = {name: secrets.token_urlsafe(16) for name in ("alice", "bob")}
    model = Ollama()
    with sandbox(passwords) as (pool, users):
        seed(pool, users, model)
        print("Open http://127.0.0.1:8000 and use these temporary logins:")
        for name, password in passwords.items():
            print(name, password)
        uvicorn.run(create_app(pool, model, secrets.token_bytes(32)),
                    host="127.0.0.1", port=8000, access_log=False)


if __name__ == "__main__":
    main()
