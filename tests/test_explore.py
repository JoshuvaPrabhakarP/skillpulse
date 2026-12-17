import pytest
from fastapi.testclient import TestClient

from api.cache import CachedRepository
from api.explore import build_filter, phrase_pattern, role_tokens
from api.main import create_app


# --- the SQL filter builder (pure) ---------------------------------------------------------------

def test_tokens_are_lowercased_and_stripped_of_wildcards_and_quotes():
    assert role_tokens("Senior  Data_Engineer %") == ["senior", "data", "engineer"]
    assert role_tokens("C++ / C# dev'; drop table x;--") == ["c++", "c#", "dev", "drop", "table", "x"]
    assert role_tokens("") == [] and role_tokens(None) == []


def test_tokens_are_capped():
    assert len(role_tokens("a b c d e f g h i j")) == 6


def test_empty_search_still_excludes_reposts_and_binds_nothing():
    where, args = build_filter(None, None, None, [])
    assert "not f.is_repost" in where and args == []


def test_every_role_word_must_appear_in_the_title_and_is_bound_not_pasted():
    where, args = build_filter("data engineer", None, None, [])
    assert where.count("f.title ilike %s") == 2 and args == ["%data%", "%engineer%"]
    assert "engineer" not in where          # never interpolated into the SQL text


def test_salary_range_means_overlap_with_the_posting_range():
    where, args = build_filter(None, 100000, 150000, [])
    assert "f.salary_max_yearly >= %s" in where and "f.salary_min_yearly <= %s" in where
    assert args == [100000, 150000]
    where, args = build_filter(None, 100000, None, [])
    assert "salary_min_yearly <=" not in where and args == [100000]


def test_each_selected_skill_is_a_separate_required_condition():
    where, args = build_filter("qa", None, None, ["Python", "SQL"])
    assert where.count("exists (select 1 from") == 2 and args == ["%qa%", "Python", "SQL"]


def test_postings_containing_the_whole_phrase_are_ranked_first():
    assert phrase_pattern("Data  Engineer") == "%data engineer%"
    assert phrase_pattern("engineer") == "%" and phrase_pattern("") == "%" and phrase_pattern(None) == "%"


# --- the endpoint ------------------------------------------------------------------------------

RESULT = dict(
    matched=212, with_salary=61,
    postings=[dict(job_id=1, title="Data Engineer", company_name="Acme", location="Austin, TX",
                   role_family="Data Engineering", salary_min_yearly=120000.0, salary_max_yearly=150000.0,
                   job_posting_url="https://example.com/1", skills=["Python", "SQL"])],
    skills=[dict(skill_name="Python", postings=170), dict(skill_name="SQL", postings=150)])


class FakeRepo:
    def __init__(self):
        self.calls = []

    def explore(self, role, salary_min, salary_max, skills, limit):
        self.calls.append((role, salary_min, salary_max, tuple(skills), limit))
        return RESULT

    def roles(self):
        return []


def client(repo=None):
    return TestClient(create_app(repository=repo or FakeRepo()))


def test_explore_returns_postings_and_skills_with_percentages():
    body = client().get("/explore?role=data engineer&salary_min=100000&salary_max=160000").json()
    assert body["matched"] == 212 and body["with_salary"] == 61
    assert body["postings"][0]["skills"] == ["Python", "SQL"]
    assert body["skills"][0] == dict(skill="Python", postings=170, pct=round(170 / 212, 4))


def test_filters_are_passed_through_and_skills_are_split():
    repo = FakeRepo()
    client(repo).get("/explore?role=qa&skills=Python,SQL&limit=10")
    assert repo.calls == [("qa", None, None, ("Python", "SQL"), 10)]


@pytest.mark.parametrize("query", ["salary_min=-1", "limit=0", "limit=101", "salary_min=200000&salary_max=100000",
                                   "skills=a,b,c,d,e,f", "role=" + "x" * 81])
def test_bad_input_is_rejected(query):
    assert client().get("/explore?" + query).status_code == 422


def test_an_empty_result_is_a_valid_answer_not_an_error():
    class Empty(FakeRepo):
        def explore(self, *a):
            return dict(matched=0, with_salary=0, postings=[], skills=[])
    body = client(Empty()).get("/explore?role=underwater basket").json()
    assert body == dict(matched=0, with_salary=0, postings=[], skills=[])


def test_identical_searches_are_cached_regardless_of_skill_order():
    repo = FakeRepo()
    c = client(CachedRepository(repo, ttl_seconds=300, clock=lambda: 0.0))
    c.get("/explore?role=qa&skills=SQL,Python"); c.get("/explore?role=qa&skills=Python,SQL")
    assert len(repo.calls) == 1


def test_the_explorer_page_is_served_and_root_redirects_to_it():
    c = client()
    page = c.get("/explorer")
    assert page.status_code == 200 and "Skills in these postings" in page.text
    assert c.get("/", follow_redirects=False).headers["location"] == "/explorer"


def test_a_search_backend_outage_is_a_503_not_a_crash():
    from api.repository import SearchUnavailable

    class Down(FakeRepo):
        def explore(self, *a):
            raise SearchUnavailable("connection refused")
    r = client(Down()).get("/explore?role=qa")
    assert r.status_code == 503 and "unavailable" in r.json()["detail"]


def test_the_serving_repository_sends_explore_to_search_and_everything_else_to_the_warehouse():
    from api.repository import ServingRepository

    class Warehouse:
        def roles(self): return ["warehouse-roles"]
        def functions(self, r, n): return ["warehouse-functions"]
        def companies(self, r, n): return ["warehouse-companies"]
        def explore(self, *a): raise AssertionError("explore must not touch the warehouse")

    class Search:
        def explore(self, *a): return RESULT

    repo = ServingRepository(Warehouse(), Search())
    assert repo.roles() == ["warehouse-roles"] and repo.functions("x", 1) == ["warehouse-functions"]
    assert repo.explore("qa", None, None, [], 5) == RESULT


def test_elasticsearch_failures_are_translated_for_the_api():
    import httpx
    from api.repository import ElasticExplore, SearchUnavailable

    class Broken:
        def explore(self, *a):
            raise RuntimeError("Elasticsearch returned 503: shards unavailable")

    class Unreachable:
        def explore(self, *a):
            raise httpx.ConnectError("refused")

    for es in (Broken(), Unreachable()):
        try:
            ElasticExplore(es).explore("qa", None, None, [], 5)
        except SearchUnavailable:
            continue
        raise AssertionError("expected SearchUnavailable")


# --- Elasticsearch can serve every endpoint; a factory picks the backend -------------------------------------

def test_the_elasticsearch_repository_serves_roles_functions_and_companies_too():
    from api.repository import ElasticExplore

    class Es:
        def roles(self): return ["roles"]
        def functions(self, rf, n): return ["functions", rf, n]
        def companies(self, rf, n): return ["companies", rf, n]

    repo = ElasticExplore(Es())
    assert repo.roles() == ["roles"] and repo.functions("Sales", 3) == ["functions", "Sales", 3]
    assert repo.companies("Sales", 4) == ["companies", "Sales", 4]


def test_aggregate_failures_are_also_translated_to_search_unavailable():
    import httpx
    from api.repository import ElasticExplore, SearchUnavailable

    class Down:
        def roles(self): raise httpx.ConnectError("refused")
        def companies(self, rf, n): raise RuntimeError("Elasticsearch returned 503")

    for call in (lambda r: r.roles(), lambda r: r.companies("x", 1)):
        try:
            call(ElasticExplore(Down()))
        except SearchUnavailable:
            continue
        raise AssertionError("expected SearchUnavailable")


def test_the_backend_factory_defaults_to_elasticsearch_for_everything(monkeypatch):
    from api.repository import ElasticExplore, SnowflakeRepository, ServingRepository, build_default_repository
    monkeypatch.delenv("API_BACKEND", raising=False)
    monkeypatch.delenv("SEARCH_BACKEND", raising=False)
    repo = build_default_repository()
    assert isinstance(repo._repo, ElasticExplore)                         # cached wrapper around the Elasticsearch repository

    monkeypatch.setenv("API_BACKEND", "snowflake")
    assert isinstance(build_default_repository()._repo, SnowflakeRepository)

    monkeypatch.setenv("API_BACKEND", "mixed")                            # search in Elasticsearch, aggregates in the warehouse
    assert isinstance(build_default_repository()._repo, ServingRepository)


def test_the_old_search_backend_switch_still_means_all_snowflake(monkeypatch):
    from api.repository import SnowflakeRepository, build_default_repository
    monkeypatch.delenv("API_BACKEND", raising=False)
    monkeypatch.setenv("SEARCH_BACKEND", "snowflake")
    assert isinstance(build_default_repository()._repo, SnowflakeRepository)
