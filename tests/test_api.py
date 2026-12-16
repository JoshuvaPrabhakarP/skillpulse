import pytest
from fastapi.testclient import TestClient

from api.cache import CachedRepository
from api.main import create_app
from api.ratelimit import TokenBucketLimiter

ROLES = [
    dict(role_family="Data Engineering", postings=753, unique_postings=712, share_of_postings=0.0061,
         median_salary_mid=135200.0, remote_share=0.2829),
    dict(role_family="DevOps / Cloud / SRE", postings=1686, unique_postings=1597, share_of_postings=0.0136,
         median_salary_mid=138500.0, remote_share=0.2699),
]
FUNCTIONS = {"Data Engineering": [
    dict(function_code="IT", function_name="Information Technology", postings=612, pct_of_role_postings=0.8127),
    dict(function_code="ENG", function_name="Engineering", postings=132, pct_of_role_postings=0.1753),
    dict(function_code="BD", function_name="Business Development", postings=30, pct_of_role_postings=0.0398),
]}
COMPANIES = {"Data Engineering": [dict(company_id=1, company_name="Acme", postings=9, unique_postings=8)]}


class FakeRepo:
    def __init__(self):
        self.calls = 0

    def roles(self):
        self.calls += 1
        return ROLES

    def functions(self, role_family, limit):
        self.calls += 1
        return FUNCTIONS.get(role_family, [])[:limit]

    def companies(self, role_family, limit):
        self.calls += 1
        return COMPANIES.get(role_family, [])[:limit]


def client(repo=None, limiter=None):
    return TestClient(create_app(repository=repo or FakeRepo(), limiter=limiter))


def test_health_needs_no_database():
    class Exploding:
        def __getattr__(self, name):
            raise AssertionError("health must not touch the repository")
    assert client(repo=Exploding()).get("/health").json() == {"status": "ok"}


def test_roles_are_listed_with_url_safe_slugs():
    body = client().get("/roles").json()
    assert [r["slug"] for r in body] == ["data-engineering", "devops-cloud-sre"]
    assert body[0]["role_family"] == "Data Engineering" and body[0]["postings"] == 753


def test_top_functions_for_a_role_sorted_and_limited():
    body = client().get("/roles/data-engineering/functions?limit=2").json()
    assert [f["function_code"] for f in body] == ["IT", "ENG"]
    assert body[0]["pct_of_role_postings"] == 0.8127


def test_top_companies_for_a_role():
    assert client().get("/roles/data-engineering/companies").json()[0]["company_name"] == "Acme"


def test_unknown_role_is_a_404_not_an_empty_list():
    r = client().get("/roles/underwater-basket-weaving/functions")
    assert r.status_code == 404 and "underwater-basket-weaving" in r.json()["detail"]


@pytest.mark.parametrize("limit", ["0", "-1", "101", "abc"])
def test_limit_is_validated(limit):
    assert client().get(f"/roles/data-engineering/functions?limit={limit}").status_code == 422


def test_rate_limit_returns_429_with_retry_after_and_spares_health():
    t = [0.0]
    c = client(limiter=TokenBucketLimiter(rate_per_sec=1.0, burst=3, clock=lambda: t[0]))
    assert [c.get("/roles").status_code for _ in range(4)] == [200, 200, 200, 429]
    blocked = c.get("/roles")
    assert blocked.status_code == 429 and float(blocked.headers["retry-after"]) >= 1
    assert c.get("/health").status_code == 200
    t[0] += 5
    assert c.get("/roles").status_code == 200


def test_cache_serves_repeat_requests_without_asking_the_database_again():
    repo = FakeRepo()
    cached = CachedRepository(repo, ttl_seconds=300, clock=lambda: 0.0)
    c = client(repo=cached)
    for _ in range(5):
        c.get("/roles/data-engineering/functions?limit=2")
    assert repo.calls == 2      # one for the role lookup, one for the functions; the other 4 requests hit the cache


def test_cache_expires():
    repo, t = FakeRepo(), [0.0]
    cached = CachedRepository(repo, ttl_seconds=60, clock=lambda: t[0])
    cached.roles(); cached.roles()
    assert repo.calls == 1
    t[0] = 61
    cached.roles()
    assert repo.calls == 2
