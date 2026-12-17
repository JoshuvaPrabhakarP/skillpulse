import pytest
from fastapi.testclient import TestClient
from prometheus_client import CollectorRegistry

from agent.graph import AgentResult
from api.cache import CachedRepository
from api.main import create_app
from api.ratelimit import TokenBucketLimiter
from api.repository import SearchUnavailable
from extraction.llm_client import BudgetExceeded


class Repo:
    def roles(self): return [dict(role_family="Sales", postings=1, unique_postings=1, share_of_postings=0.1, median_salary_mid=None, remote_share=0.0)]
    def functions(self, rf, n): return []
    def companies(self, rf, n): return []
    def explore(self, *a): return dict(matched=0, with_salary=0, postings=[], skills=[])


class Agent:
    def __init__(self, error=None): self.error = error

    async def ask(self, q):
        if self.error:
            raise self.error
        return AgentResult("ok", trace=[dict(tool="search_postings", arguments={}, result="", content="")] * 2,
                           steps=2, cost_usd=0.002, latency_s=1.5)


def make(repo=None, agent=None, limiter=None, ask_limiter=None):
    reg = CollectorRegistry()
    app = create_app(repository=repo or Repo(), agent=agent or Agent(), limiter=limiter, ask_limiter=ask_limiter, metrics_registry=reg)
    return TestClient(app), reg


def sample(reg, name, **labels):
    return reg.get_sample_value(name, labels) or 0.0


def test_requests_are_counted_by_route_template_method_and_status_not_by_raw_path():
    c, reg = make()
    c.get("/roles"); c.get("/roles/sales/functions"); c.get("/roles/data-engineering/functions")
    assert sample(reg, "skillpulse_http_requests_total", method="GET", route="/roles", status="200") == 1
    # two different slugs fall into one series: raw paths would create unbounded label values
    assert sample(reg, "skillpulse_http_requests_total", method="GET", route="/roles/{slug}/functions", status="404") \
        + sample(reg, "skillpulse_http_requests_total", method="GET", route="/roles/{slug}/functions", status="200") == 2


def test_unknown_paths_share_one_label_so_scanners_cannot_blow_up_the_metrics():
    c, reg = make()
    for p in ("/wp-admin", "/.env", "/a/b/c"):
        c.get(p)
    assert sample(reg, "skillpulse_http_requests_total", method="GET", route="unmatched", status="404") == 3


def test_request_duration_is_recorded_as_a_histogram_per_route():
    c, reg = make()
    c.get("/roles")
    assert sample(reg, "skillpulse_http_request_duration_seconds_count", route="/roles") == 1
    assert sample(reg, "skillpulse_http_request_duration_seconds_bucket", route="/roles", le="+Inf") == 1


def test_a_successful_question_records_outcome_cost_latency_and_tool_calls():
    c, reg = make()
    c.post("/ask", json={"question": "q"})
    assert sample(reg, "skillpulse_ask_total", outcome="ok") == 1
    assert sample(reg, "skillpulse_llm_cost_usd_total") == pytest.approx(0.002)
    assert sample(reg, "skillpulse_ask_latency_seconds_count") == 1
    assert sample(reg, "skillpulse_agent_tool_calls_total", tool="search_postings") == 2


def test_failed_questions_are_counted_by_why_they_failed():
    c, reg = make(agent=Agent(error=BudgetExceeded("cap")))
    c.post("/ask", json={"question": "q"})
    assert sample(reg, "skillpulse_ask_total", outcome="budget") == 1
    t = [0.0]
    c, reg = make(ask_limiter=TokenBucketLimiter(rate_per_sec=1 / 60, burst=1, clock=lambda: t[0]))
    c.post("/ask", json={"question": "q"}); c.post("/ask", json={"question": "q"})
    assert sample(reg, "skillpulse_ask_total", outcome="rate_limited") == 1
    assert sample(reg, "skillpulse_rate_limited_total", scope="ask") == 1


def test_global_rate_limit_rejections_and_search_outages_are_counted():
    t = [0.0]
    c, reg = make(limiter=TokenBucketLimiter(rate_per_sec=1 / 60, burst=1, clock=lambda: t[0]))
    c.get("/roles"); c.get("/roles")
    assert sample(reg, "skillpulse_rate_limited_total", scope="global") == 1

    class Down(Repo):
        def explore(self, *a): raise SearchUnavailable("down")
    c, reg = make(repo=Down())
    c.get("/explore?role=qa")
    assert sample(reg, "skillpulse_search_unavailable_total") == 1


def test_cache_hits_and_misses_are_counted():
    calls = []

    class Counting(Repo):
        def roles(self): calls.append(1); return super().roles()
    reg = CollectorRegistry()
    app = create_app(repository=CachedRepository(Counting(), ttl_seconds=300), agent=Agent(), metrics_registry=reg)
    c = TestClient(app)
    c.get("/roles"); c.get("/roles"); c.get("/roles")
    assert sample(reg, "skillpulse_cache_requests_total", result="miss") == 1
    assert sample(reg, "skillpulse_cache_requests_total", result="hit") == 2 and len(calls) == 1


def test_the_module_level_app_is_built_once_so_the_served_metrics_are_the_ones_being_updated(monkeypatch):
    """Regression: `app` used to be rebuilt on every attribute lookup, so the metrics port exposed a registry that no
    request ever touched."""
    import api.main as main
    monkeypatch.delenv("METRICS_PORT", raising=False)
    monkeypatch.setattr(main, "build_default_repository", lambda: Repo())
    main.__dict__.pop("app", None)
    first, second = getattr(main, "app"), getattr(main, "app")      # ordinary attribute lookup, as uvicorn does
    assert first is second
    main.__dict__.pop("app", None)
