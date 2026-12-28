import json
from pathlib import Path
import secrets
import time
from uuid import UUID

from argon2.exceptions import VerifyMismatchError
from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
import jwt
from pydantic import BaseModel, ConfigDict, Field

from .store import hasher, tenant


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=256)


class Query(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    question: str = Field(min_length=1, max_length=500)


def create_app(pool, model, key):
    app = FastAPI(title="Local email RAG", version="0.1", docs_url=None, redoc_url=None)
    dummy = hasher.hash(secrets.token_urlsafe(24))

    @app.get("/", response_class=HTMLResponse)
    def viewer():
        return Path(__file__).with_name("index.html").read_text(encoding="utf8")

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, exc):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @app.middleware("http")
    async def no_cache(request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/login")
    def login(data: Credentials):
        with pool.connection() as db:
            row = db.execute("SELECT * FROM lookup_login(%s)", (data.username,)).fetchone()
        try:
            hasher.verify(row[1] if row else dummy, data.password)
        except VerifyMismatchError:
            raise HTTPException(401, "Invalid credentials") from None
        if not row:
            raise HTTPException(401, "Invalid credentials")
        now = int(time.time())
        claims = dict(sub=str(row[0]), iat=now, exp=now + 900, aud="mail", iss="local")
        return {"access_token": jwt.encode(claims, key, algorithm="HS256"),
                "token_type": "bearer", "expires_in": 900}

    def identity(auth: HTTPAuthorizationCredentials = Depends(HTTPBearer(auto_error=False))):
        if auth:
            try:
                claims = jwt.decode(auth.credentials, key, algorithms=["HS256"],
                                    audience="mail", issuer="local",
                                    options={"require": ["sub", "iat", "exp"]})
                return UUID(claims["sub"])
            except (jwt.InvalidTokenError, ValueError, TypeError):
                pass
        raise HTTPException(401, "Login required", headers={"WWW-Authenticate": "Bearer"})

    @app.get("/sources/{doc_id}")
    def source(doc_id: UUID, owner: UUID = Depends(identity)):
        with tenant(pool, owner) as db:
            row = db.execute("SELECT title, body, parent FROM documents WHERE id=%s",
                             (doc_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Source unavailable")
        return {"title": row[0], "text": row[1],
                "parent": f"/sources/{row[2]}" if row[2] else None}

    @app.post("/query")
    def query(data: Query, owner: UUID = Depends(identity)):
        vector, = model.embed(["search_query: " + data.question])
        with tenant(pool, owner) as db:
            row = db.execute("""
                SELECT c.document, c.page, c.content, d.title
                FROM chunks c JOIN documents d ON (d.owner,d.id)=(c.owner,c.document)
                ORDER BY c.embedding <=> %s::vector LIMIT 1
            """, (json.dumps(vector),)).fetchone()
        quote = model.answer(data.question, row[2]) if row else None
        if not quote or quote != row[2]:
            return {"answer": "No matching evidence.", "sources": []}
        return {"answer": quote, "sources": [
            {"url": f"/sources/{row[0]}", "page": row[1], "file": row[3]}]}

    return app
