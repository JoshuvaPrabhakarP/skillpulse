"""SkillPulse trend API. Run: uvicorn api.main:app"""
import logging
import os
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

from pydantic import BaseModel, Field

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from api.cache import CachedRepository
from api.clientip import client_ip
from api.logs import setup_logging
from api.metrics import Metrics, serve_metrics
from api.tracing import setup_tracing
from api.ratelimit import TokenBucketLimiter
from api.repository import SearchUnavailable, build_default_repository
from api.schemas import CompanyCount, ExploreResponse, FunctionCount, Role

access_log = logging.getLogger("api.access")
MAX_LIMIT = 100
MAX_SKILL_FILTERS = 5
EXPLORER_PAGE = Path(__file__).with_name("explorer.html")
CHAT_PAGE = Path(__file__).with_name("chat.html")


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def create_app(repository=None, limiter=None, agent=None, ask_limiter=None, metrics_registry=None):
    setup_logging()
    chat = {"agent": agent}
    metrics = Metrics(metrics_registry)
    if os.getenv("METRICS_PORT"):
        serve_metrics(int(os.environ["METRICS_PORT"]), metrics.registry)

    @asynccontextmanager
    async def lifespan(app):
        yield
        if chat["agent"] is not None and hasattr(chat["agent"], "close"):
            await chat["agent"].close()                 # ends the MCP server subprocess with the app

    app = FastAPI(title="SkillPulse API", version="1.0.0", lifespan=lifespan,
                  description="Job-market trends from the SkillPulse warehouse (snapshot: 2024-03-24 to 2024-04-20).")
    if repository is None:
        repository = build_default_repository()
    setup_tracing(app)
    repo = repository
    if isinstance(repository, CachedRepository):
        repository.on_result = lambda hit: metrics.cache.labels(result="hit" if hit else "miss").inc()
    per_min = float(os.getenv("API_RATE_LIMIT_PER_MIN", "120"))
    limiter = limiter or TokenBucketLimiter(rate_per_sec=per_min / 60, burst=int(os.getenv("API_RATE_LIMIT_BURST", "30")))

    @app.exception_handler(SearchUnavailable)
    async def search_down(request: Request, exc: SearchUnavailable):
        metrics.search_unavailable.inc()
        return JSONResponse({"detail": "search is unavailable right now, try again shortly"}, status_code=503)

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        if request.url.path == "/health":       # liveness probes must never be throttled
            return await call_next(request)
        # behind a proxy this would be X-Forwarded-For; here the direct peer is the client
        allowed, retry_after = limiter.allow(client_ip(request))
        if not allowed:
            metrics.rate_limited.labels(scope="global").inc()
            return JSONResponse({"detail": "rate limit exceeded"}, status_code=429,
                                headers={"Retry-After": str(max(1, round(retry_after + 0.499)))})
        return await call_next(request)

    @app.middleware("http")                      # added last, so it is outermost and also sees the rate limiter's 429s
    async def measure(request: Request, call_next):
        started, status = time.perf_counter(), 500
        metrics.in_flight.inc()
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            label = route.path if route is not None else ("rate_limited" if status == 429 else "unmatched")
            metrics.requests.labels(method=request.method, route=label, status=str(status)).inc()
            metrics.duration.labels(route=label).observe(time.perf_counter() - started)
            metrics.in_flight.dec()
            elapsed = time.perf_counter() - started
            # no visitor address or user agent: the log is for operating the service, not for tracking people
            access_log.info("request", extra=dict(method=request.method, route=label, status=status, duration_ms=round(elapsed * 1000, 1)))

    def role_family(slug):
        for r in repo.roles():
            if slugify(r["role_family"]) == slug:
                return r["role_family"]
        raise HTTPException(status_code=404, detail=f"unknown role '{slug}'")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/roles", response_model=list[Role])
    def roles():
        return [{**r, "slug": slugify(r["role_family"])} for r in repo.roles()]

    @app.get("/roles/{slug}/functions", response_model=list[FunctionCount])
    def top_functions(slug: str, limit: int = Query(10, ge=1, le=MAX_LIMIT)):
        """Most common LinkedIn job-function tags on postings in this role family."""
        return repo.functions(role_family(slug), limit)

    @app.get("/roles/{slug}/companies", response_model=list[CompanyCount])
    def top_companies(slug: str, limit: int = Query(10, ge=1, le=MAX_LIMIT)):
        return repo.companies(role_family(slug), limit)

    @app.get("/explore", response_model=ExploreResponse)
    def explore(role: str | None = Query(None, max_length=80), salary_min: int | None = Query(None, ge=0),
                salary_max: int | None = Query(None, ge=0), skills: str | None = Query(None, max_length=200),
                limit: int = Query(30, ge=1, le=MAX_LIMIT)):
        """Postings whose title matches every word of `role`, optionally within a yearly salary range and
        naming every skill in `skills` (comma separated), plus the skills those postings name most often."""
        wanted = [x.strip() for x in (skills or "").split(",") if x.strip()]
        if len(wanted) > MAX_SKILL_FILTERS:
            raise HTTPException(status_code=422, detail=f"at most {MAX_SKILL_FILTERS} skill filters")
        if salary_min is not None and salary_max is not None and salary_min > salary_max:
            raise HTTPException(status_code=422, detail="salary_min must not exceed salary_max")
        result = repo.explore(role, salary_min, salary_max, wanted, limit)
        matched = result["matched"]
        return {**result, "skills": [dict(skill=s["skill_name"], postings=s["postings"],
                                          pct=round(s["postings"] / matched, 4) if matched else 0.0)
                                     for s in result["skills"]]}

    class Question(BaseModel):
        question: str = Field(min_length=1, max_length=500)

    # every question costs LLM money, so /ask has its own, much tighter, limit on top of the global one
    asker = ask_limiter or TokenBucketLimiter(rate_per_sec=float(os.getenv("API_ASK_PER_MIN", "6")) / 60,
                                              burst=int(os.getenv("API_ASK_BURST", "3")))
    @app.post("/ask")
    async def ask(body: Question, request: Request):
        """Ask the SkillPulse agent a question about the postings; it answers from tool lookups it lists back."""
        from agent.service import ChatNotConfigured, LiveAgent
        from extraction.llm_client import BudgetExceeded
        text = body.question.strip()
        if not text:
            raise HTTPException(status_code=422, detail="the question is empty")
        allowed, retry_after = asker.allow(client_ip(request))
        if not allowed:
            metrics.ask.labels(outcome="rate_limited").inc()
            metrics.rate_limited.labels(scope="ask").inc()
            return JSONResponse({"detail": "too many questions"}, status_code=429,
                                headers={"Retry-After": str(max(1, round(retry_after + 0.499)))})
        chat["agent"] = chat["agent"] or LiveAgent()
        try:
            result = await chat["agent"].ask(text)
        except ChatNotConfigured:
            metrics.ask.labels(outcome="not_configured").inc()
            raise HTTPException(status_code=503, detail="chat is not configured on this server") from None
        except BudgetExceeded:
            metrics.ask.labels(outcome="budget").inc()
            raise HTTPException(status_code=503, detail="the chat budget is used up for now") from None
        except Exception:
            metrics.ask.labels(outcome="error").inc()
            raise
        metrics.record_result(result)
        return dict(answer=result.answer, cost_usd=result.cost_usd, latency_s=result.latency_s,
                    tools=[dict(tool=t["tool"], arguments=t["arguments"]) for t in result.trace])

    @app.get("/chat", response_class=HTMLResponse, include_in_schema=False)
    def chat_page():
        return CHAT_PAGE.read_text()

    @app.get("/explorer", response_class=HTMLResponse, include_in_schema=False)
    def explorer_page():
        return EXPLORER_PAGE.read_text()

    @app.get("/", include_in_schema=False)
    def home():
        return RedirectResponse("/explorer")

    return app


def __getattr__(name):
    # `uvicorn api.main:app` builds the real app on first access, so importing this module
    # (as the tests do) never needs Snowflake credentials.
    if name == "app":
        # built once and remembered: every call to create_app() makes a new set of metric counters, and the one
        # served on the metrics port must be the one the requests update
        globals()["app"] = create_app()
        return globals()["app"]
    raise AttributeError(name)
