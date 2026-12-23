"""The web API.

Run with: uvicorn permission_aware_search.app:create_app --factory
"""

import logging
import os
import secrets
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from itsdangerous import BadSignature, URLSafeTimedSerializer
from pydantic import BaseModel, StringConstraints

from permission_aware_search.access import AccessRules, load_rules
from permission_aware_search.answer import (
    DEFAULT_MODEL,
    UNAVAILABLE,
    Gemini,
    LLMUnavailable,
    write_answer,
)
from permission_aware_search.index import Embedder
from permission_aware_search.search import Result, Searcher

logger = logging.getLogger("uvicorn.error")

SESSION_SECONDS = 8 * 60 * 60
EXCERPT_CHARS = 400


class SessionRequest(BaseModel):
    role: str


class SessionReply(BaseModel):
    token: str


class QuestionRequest(BaseModel):
    # Only the question. Anything else in the request, such as a role, is ignored.
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class SearchResult(BaseModel):
    title: str
    url: str
    excerpt: str


class SearchReply(BaseModel):
    results: list[SearchResult]


class AskReply(BaseModel):
    answer: str
    found: bool
    sources: list[SearchResult]


def excerpt(text: str) -> str:
    text = " ".join(text.split())
    if len(text) <= EXCERPT_CHARS:
        return text
    return text[:EXCERPT_CHARS].rsplit(" ", 1)[0] + "…"


def show(results: list[Result]) -> list[SearchResult]:
    return [SearchResult(title=r.title, url=r.url, excerpt=excerpt(r.text)) for r in results]


def gemini_from_environment() -> Gemini | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    return Gemini(key, os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL) if key else None


def create_app(
    rules: AccessRules | None = None,
    searcher: Searcher | None = None,
    secret: str | None = None,
    llm=None,
) -> FastAPI:
    if searcher is None:  # running for real, not in a test
        load_dotenv(".env")
        llm = llm or gemini_from_environment()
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
    def search(
        request: QuestionRequest, role: Annotated[str, Depends(current_role)]
    ) -> SearchReply:
        return SearchReply(results=show(searcher.search(request.question, role)))

    @app.post("/ask")
    def ask(request: QuestionRequest, role: Annotated[str, Depends(current_role)]) -> AskReply:
        results = searcher.search(request.question, role)
        try:
            answer = write_answer(request.question, results, llm)
        except LLMUnavailable as error:
            logger.warning("%s", error)
            return AskReply(answer=UNAVAILABLE, found=False, sources=show(results))
        return AskReply(answer=answer.text, found=answer.found, sources=show(answer.sources))

    return app
