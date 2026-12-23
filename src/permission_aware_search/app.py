"""The web API.

Run with: uvicorn permission_aware_search.app:create_app --factory
"""

import logging
import os
import re
import secrets
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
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
from permission_aware_search.limits import DailyLimit, SharedDailyLimit, VisitorLimit
from permission_aware_search.search import Result, Searcher
from permission_aware_search.store import Store, StoreUnavailable
from permission_aware_search.usage import Usage, UsageReply

logger = logging.getLogger("uvicorn.error")

SESSION_SECONDS = 8 * 60 * 60
EXCERPT_CHARS = 240
REQUESTS_PER_MINUTE = 30  # for each visitor; one question on the page uses two
ANSWERS_PER_DAY = 300  # for all visitors together
STATIC = Path(__file__).parent / "static"
PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'none'; script-src 'self'; style-src 'self'; "
    "connect-src 'self'; img-src 'self' data:; base-uri 'none'; form-action 'none'; "
    "frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}
DAILY_LIMIT_REACHED = (
    "Today's limit for written answers has been reached, but these pages may help."
)


class Role(BaseModel):
    id: str
    groups: list[str]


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
    text = re.sub(r"[*`#|]+|-{3,}", " ", text)  # Markdown marks are noise in a short excerpt
    text = " ".join(text.split())
    if len(text) <= EXCERPT_CHARS:
        return text
    return text[:EXCERPT_CHARS].rsplit(" ", 1)[0] + "…"


def show(results: list[Result]) -> list[SearchResult]:
    return [SearchResult(title=r.title, url=r.url, excerpt=excerpt(r.text)) for r in results]


def gemini_from_environment() -> Gemini | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    return Gemini(key, os.environ.get("GEMINI_MODEL") or DEFAULT_MODEL) if key else None


def on_vercel() -> bool:
    return bool(os.environ.get("VERCEL"))


def visitor_address(request: Request) -> str:
    if on_vercel():
        # Vercel sets this itself and overwrites whatever the visitor sent. Anywhere
        # else a visitor could make it up, so it is ignored.
        if address := request.headers.get("x-real-ip"):
            return address
    return request.client.host if request.client else "unknown"


def store_from_environment() -> Store | None:
    # Vercel's Upstash integration uses the first pair of names, Upstash the second.
    for names in (
        ("KV_REST_API_URL", "KV_REST_API_TOKEN"),
        ("UPSTASH_REDIS_REST_URL", "UPSTASH_REDIS_REST_TOKEN"),
    ):
        url, token = (os.environ.get(name, "").strip() for name in names)
        if url and token:
            return Store(url, token)
    return None


def daily_limit(store: Store | None) -> DailyLimit | SharedDailyLimit:
    if store is not None:
        return SharedDailyLimit(ANSWERS_PER_DAY, store)
    if on_vercel():
        # Vercel can run several copies, and each would count on its own.
        logger.warning("No shared Redis store is set, so written answers are off")
        return DailyLimit(0)
    return DailyLimit(ANSWERS_PER_DAY)


def create_app(
    rules: AccessRules | None = None,
    searcher: Searcher | None = None,
    secret: str | None = None,
    llm=None,
    visitors: VisitorLimit | None = None,
    answers: DailyLimit | None = None,
    store: Store | None = None,
) -> FastAPI:
    if searcher is None:  # running for real, not in a test
        load_dotenv(".env")
        store = store or store_from_environment()
        if on_vercel() and not os.environ.get("SESSION_SECRET"):
            raise RuntimeError("Set SESSION_SECRET, so every copy of the app accepts a session.")
        llm = llm or gemini_from_environment()
    rules = rules or load_rules()
    searcher = searcher or Searcher(rules, Embedder())
    # Without a secret, sessions are still signed but end when the app restarts.
    secret = secret or os.environ.get("SESSION_SECRET") or secrets.token_urlsafe(32)
    signer = URLSafeTimedSerializer(secret, salt="session")
    bearer = HTTPBearer(auto_error=False)
    visitors = visitors or VisitorLimit(REQUESTS_PER_MINUTE)
    answers = answers or daily_limit(store)
    usage = Usage(answers, ANSWERS_PER_DAY, store, on_vercel())

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        try:
            usage.save()  # the host is stopping this copy, so don't lose its last counts
        except StoreUnavailable as error:
            logger.warning("%s", error)

    app = FastAPI(title="Permission-aware company search", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.middleware("http")
    async def count_request(request: Request, call_next):
        started = time.monotonic()
        try:
            return await call_next(request)
        finally:
            await run_in_threadpool(usage.record, time.monotonic() - started)

    def limit_visitor(request: Request) -> None:
        if not visitors.allow(visitor_address(request)):
            raise HTTPException(
                429, "Too many requests. Please wait a minute.", headers={"Retry-After": "60"}
            )

    limited = [Depends(limit_visitor)]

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

    @app.get("/", include_in_schema=False)
    def page() -> FileResponse:
        return FileResponse(STATIC / "index.html", headers=PAGE_HEADERS)

    @app.get("/roles")
    def roles() -> list[Role]:
        return [Role(id=role, groups=sorted(groups)) for role, groups in rules.roles.items()]

    @app.get("/usage")
    def free_plan_usage() -> UsageReply:
        try:
            return usage.read()
        except StoreUnavailable as error:
            logger.warning("%s", error)
            raise HTTPException(503, "Usage can't be read right now.") from None

    @app.post("/session", dependencies=limited)
    def start_session(request: SessionRequest) -> SessionReply:
        # In this demo anyone can pick a role. A real company would use its sign-in here.
        if request.role not in rules.roles:
            raise HTTPException(422, f"Choose one of: {', '.join(rules.roles)}")
        return SessionReply(token=signer.dumps({"role": request.role}))

    @app.post("/search", dependencies=limited)
    def search(
        request: QuestionRequest, role: Annotated[str, Depends(current_role)]
    ) -> SearchReply:
        return SearchReply(results=show(searcher.search(request.question, role)))

    @app.post("/ask", dependencies=limited)
    def ask(request: QuestionRequest, role: Annotated[str, Depends(current_role)]) -> AskReply:
        results = searcher.search(request.question, role)
        try:
            if results and llm is not None and not answers.allow():
                return AskReply(answer=DAILY_LIMIT_REACHED, found=False, sources=show(results))
            usage.refresh()
            answer = write_answer(request.question, results, llm)
        except (LLMUnavailable, StoreUnavailable) as error:
            logger.warning("%s", error)
            return AskReply(answer=UNAVAILABLE, found=False, sources=show(results))
        return AskReply(answer=answer.text, found=answer.found, sources=show(answer.sources))

    return app
