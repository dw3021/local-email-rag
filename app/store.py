"""Transaction-local tenant scope and project-owned PostgreSQL clusters."""
from contextlib import contextmanager
from pathlib import Path
import json
import secrets
import tempfile
from uuid import uuid4

from argon2 import PasswordHasher
from psycopg import sql
from psycopg_pool import ConnectionPool
import win32crypt

from scripts.phase0 import cluster

hasher = PasswordHasher()


@contextmanager
def tenant(pool, owner):
    with pool.connection() as db, db.transaction():
        db.execute("SELECT set_config('app.user_id', %s, true)", (str(owner),))
        yield db


def migrate(admin):
    admin.execute("CREATE TABLE IF NOT EXISTS migrations (name text PRIMARY KEY)")
    for file in sorted(Path(__file__).parent.glob("[0-9]*.sql")):
        if not admin.execute("SELECT 1 FROM migrations WHERE name=%s", (file.name,)).fetchone():
            admin.execute(file.read_text(encoding="utf8"))
            admin.execute("INSERT INTO migrations VALUES (%s)", (file.name,))


@contextmanager
def database(folder, create=None):
    """Local operator runs one command at a time. Only the runtime pool reaches the API."""
    folder.mkdir(parents=True, exist_ok=True)
    key = folder / "cluster.dpapi"
    if not key.exists():
        if (folder / "pg").exists():
            raise RuntimeError("Existing cluster has no local key")
        with key.open("xb") as stream:
            stream.write(win32crypt.CryptProtectData(
                secrets.token_urlsafe(32).encode(), "email-rag", None, None, None, 1))
    password = win32crypt.CryptUnprotectData(key.read_bytes(), None, None, None, 1)[1].decode()
    with cluster(folder, password) as admin:
        secret = secrets.token_urlsafe(32)
        with admin.transaction():
            migrate(admin)
            admin.execute(sql.SQL("ALTER ROLE rag_runtime PASSWORD {}").format(sql.Literal(secret)))
            for name, pwd in (create or {}).items():
                admin.execute("INSERT INTO users VALUES (%s,%s,%s)",
                              (uuid4(), name, hasher.hash(pwd)))
            users = dict(admin.execute("SELECT username,id FROM users"))
        config = dict(host="127.0.0.1", port=admin.info.port, dbname="postgres",
                      user="rag_runtime", password=secret, autocommit=True)
        with ConnectionPool(kwargs=config, min_size=1, max_size=1, open=False) as pool:
            pool.wait(timeout=10)
            yield pool, users


@contextmanager
def sandbox(passwords):
    with tempfile.TemporaryDirectory(prefix="mail-") as folder:
        with database(Path(folder), passwords) as instance:
            yield instance


def nearest(db, question, vector):
    """Prefer pages containing all search terms, then use exact cosine distance."""
    return db.execute("""
        SELECT c.document, c.page, c.content, d.title, c.location
        FROM chunks c JOIN documents d ON (d.owner,d.id)=(c.owner,c.document)
        ORDER BY (c.terms @@ plainto_tsquery('simple', %s)) DESC,
                 c.embedding <=> %s::vector, c.document, c.ordinal
        LIMIT 1
    """, (question, json.dumps(vector))).fetchone()
