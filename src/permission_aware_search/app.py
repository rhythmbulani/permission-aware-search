"""The web API.

Run with: uvicorn permission_aware_search.app:create_app --factory
"""

import os
import secrets
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, StringConstraints

from permission_aware_search.access import AccessRules, load_rules
from permission_aware_search.index import Embedder
from permission_aware_search.search import Searcher

SESSION_SECONDS = 8 * 60 * 60
EXCERPT_CHARS = 400


class SessionRequest(BaseModel):
    role: str


class SessionReply(BaseModel):
    token: str


class SearchRequest(BaseModel):
    # Only the question. Anything else in the request, such as a role, is ignored.
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SearchResult(BaseModel):
    title: str
    url: str
    excerpt: str


class SearchReply(BaseModel):
    results: list[SearchResult]


def excerpt(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= EXCERPT_CHARS:
        return text
    return text[:EXCERPT_CHARS].rsplit(" ", 1)[0] + "…"


def create_app(
    rules: AccessRules | None = None, searcher: Searcher | None = None, secret: str | None = None
) -> FastAPI:
    rules = rules or load_rules()
    searcher = searcher or Searcher(rules, Embedder())
    # Without a secret, sessions are still signed but end when the app restarts.
    secret = secret or os.environ.get("SESSION_SECRET") or secrets.token_urlsafe(32)
    signer = URLSafeTimedSerializer(secret, salt="session")
    bearer = HTTPBearer(auto_error=False)
    app = FastAPI(title="Permission-aware company search")

    def current_role(
        credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> str:
        try:
            role = signer.loads(credentials.credentials, max_age=SESSION_SECONDS)["role"]
        except (AttributeError, BadSignature):
            role = None
        if role not in rules.roles:
            raise HTTPException(401, "Start a session first.")
        return role

    @app.post("/session")
    def start_session(request: SessionRequest) -> SessionReply:
        # In this demo anyone can pick a role. A real company would use its sign-in here.
        if request.role not in rules.roles:
            raise HTTPException(422, f"Choose one of: {', '.join(rules.roles)}")
        return SessionReply(token=signer.dumps({"role": request.role}))

    @app.post("/search")
    def search(request: SearchRequest, role: Annotated[str, Depends(current_role)]) -> SearchReply:
        found = searcher.search(request.question, role)
        return SearchReply(
            results=[SearchResult(title=r.title, url=r.url, excerpt=excerpt(r.text)) for r in found]
        )

    return app
