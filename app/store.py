"""Phase 1 uses a disposable database for synthetic mail only."""
from contextlib import contextmanager
from pathlib import Path
import secrets
import tempfile
from uuid import uuid4

from argon2 import PasswordHasher
from psycopg import sql
from psycopg_pool import ConnectionPool

from scripts.phase0 import cluster

hasher = PasswordHasher()


@contextmanager
def tenant(pool, owner):
    with pool.connection() as db, db.transaction():
        db.execute("SELECT set_config('app.user_id', %s, true)", (str(owner),))
        yield db


@contextmanager
def sandbox(passwords):
    with tempfile.TemporaryDirectory(prefix="mail-") as folder, cluster(Path(folder)) as admin:
        secret = secrets.token_urlsafe(32)
        with admin.transaction():
            admin.execute(Path(__file__).with_name("001.sql").read_text(encoding="utf8"))
            admin.execute(sql.SQL("ALTER ROLE rag_runtime PASSWORD {}").format(sql.Literal(secret)))
            users = {name: uuid4() for name in passwords}
            for name, uid in users.items():
                admin.execute("INSERT INTO users VALUES (%s,%s,%s)",
                              (uid, name, hasher.hash(passwords[name])))
        config = dict(host="127.0.0.1", port=admin.info.port, dbname="postgres",
                      user="rag_runtime", password=secret, autocommit=True)
        with ConnectionPool(kwargs=config, min_size=1, max_size=1, open=False) as pool:
            pool.wait(timeout=10)
            yield pool, users
