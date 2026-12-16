import asyncio
import json

from mcp.client.client import Client

from agent.mcp_server import build_server

EXPLORE = dict(
    matched=212, with_salary=61,
    postings=[dict(job_id=1, title="Data Engineer", company_name="Acme", location="Austin, TX", role_family="Data Engineering",
                   salary_min_yearly=120000.0, salary_max_yearly=150000.0, job_posting_url="https://e.com/1", skills=["Python", "SQL"])],
    skills=[dict(skill_name="Python", postings=170), dict(skill_name="SQL", postings=150)])
ROLES = [dict(role_family="Data Engineering", postings=753, unique_postings=712, share_of_postings=0.0061,
              median_salary_mid=135200.0, remote_share=0.2829)]


class FakeRepo:
    def __init__(self):
        self.calls = []

    def explore(self, role, salary_min, salary_max, skills, limit):
        self.calls.append(("explore", role, salary_min, salary_max, tuple(skills), limit))
        return EXPLORE

    def roles(self):
        return ROLES

    def companies(self, role_family, limit):
        return [dict(company_id=1, company_name="Acme", postings=9, unique_postings=8)]


def call(repo, name, args=None, searcher=None):
    async def go():
        async with Client(build_server(repo, searcher=searcher)) as client:
            tools = [t.name for t in (await client.list_tools()).tools]
            result = await client.call_tool(name, args or {}) if name else None
            return tools, result
    return asyncio.run(go())


def payload(result):
    """Tools returning a dict come back as the dict; tools returning a list come back as {"result": [...]}."""
    data = result.structured_content
    if data is None:                                  # a plain `-> dict` tool has no output schema: the JSON is in the text
        return json.loads(result.content[0].text)
    return data["result"] if list(data) == ["result"] else data


def test_the_server_offers_the_search_and_overview_tools_with_descriptions():
    async def go():
        async with Client(build_server(FakeRepo())) as client:
            return (await client.list_tools()).tools
    tools = {t.name: t for t in asyncio.run(go())}
    assert {"search_postings", "list_role_families", "top_companies"} <= set(tools)
    assert "salary" in tools["search_postings"].description.lower() and "skills" in tools["search_postings"].description.lower()
    assert "semantic_search" not in tools            # only offered when a vector index is available


def test_search_postings_returns_counts_postings_and_skill_percentages():
    repo = FakeRepo()
    _, res = call(repo, "search_postings", dict(role="data engineer", salary_min=100000, skills=["Python"], limit=3))
    out = payload(res)
    assert repo.calls == [("explore", "data engineer", 100000, None, ("Python",), 3)]
    assert out["matched"] == 212 and out["with_salary"] == 61
    assert out["top_skills"][0] == dict(skill="Python", postings=170, percent=80.2)     # ready to quote: no fraction-to-percent step for the model
    assert out["postings"][0]["title"] == "Data Engineer" and "description" not in out["postings"][0]


def test_limits_are_capped_so_a_model_cannot_flood_its_own_context():
    repo = FakeRepo()
    call(repo, "search_postings", dict(role="qa", limit=500))
    assert repo.calls[0][-1] == 25


def test_role_overview_and_company_tools():
    _, roles = call(FakeRepo(), "list_role_families")
    first = payload(roles)[0]
    assert first["role_family"] == "Data Engineering" and first["postings"] == 753
    assert first["share_percent"] == 0.6 and first["remote_percent"] == 28.3 and first["median_salary_mid"] == 135200.0
    assert "share_of_postings" not in first and "remote_share" not in first        # no fractions for the model to convert
    _, cos = call(FakeRepo(), "top_companies", dict(role_family="Data Engineering"))
    assert payload(cos)[0]["company_name"] == "Acme"


def test_semantic_search_appears_only_with_a_searcher_and_returns_titles():
    class FakeSearcher:
        def hybrid(self, query, k): return [1, 2]

    class Lookup:
        def describe(self, ids):
            return [dict(job_id=i, title=f"Job {i}", company_name="Acme", role_family="Other") for i in ids]

    tools, res = call(FakeRepo(), "semantic_search", dict(query="remote python fintech", limit=2),
                      searcher=(FakeSearcher(), Lookup()))
    assert "semantic_search" in tools and [p["title"] for p in payload(res)] == ["Job 1", "Job 2"]
