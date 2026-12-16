"""SkillPulse trend API. Run: uvicorn api.main:app"""
import os
import re

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import JSONResponse

from api.cache import CachedRepository
from api.ratelimit import TokenBucketLimiter
from api.repository import SnowflakeRepository
from api.schemas import CompanyCount, FunctionCount, Role

MAX_LIMIT = 100


def slugify(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def create_app(repository=None, limiter=None):
    app = FastAPI(title="SkillPulse API", version="1.0.0",
                  description="Job-market trends from the SkillPulse warehouse (snapshot: 2024-03-24 to 2024-04-20).")
    repo = repository or CachedRepository(SnowflakeRepository(), ttl_seconds=int(os.getenv("API_CACHE_TTL_SECONDS", "300")))
    per_min = float(os.getenv("API_RATE_LIMIT_PER_MIN", "120"))
    limiter = limiter or TokenBucketLimiter(rate_per_sec=per_min / 60, burst=int(os.getenv("API_RATE_LIMIT_BURST", "30")))

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        if request.url.path == "/health":       # liveness probes must never be throttled
            return await call_next(request)
        # behind a proxy this would be X-Forwarded-For; here the direct peer is the client
        allowed, retry_after = limiter.allow(request.client.host if request.client else "unknown")
        if not allowed:
            return JSONResponse({"detail": "rate limit exceeded"}, status_code=429,
                                headers={"Retry-After": str(max(1, round(retry_after + 0.499)))})
        return await call_next(request)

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

    return app


def __getattr__(name):
    # `uvicorn api.main:app` builds the real app on first access, so importing this module
    # (as the tests do) never needs Snowflake credentials.
    if name == "app":
        return create_app()
    raise AttributeError(name)
