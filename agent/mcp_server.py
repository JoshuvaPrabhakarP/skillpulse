"""SkillPulse tools exposed over the Model Context Protocol.

python -m agent.mcp_server      (stdio: an MCP client such as the agent launches it as a subprocess)

The tools sit on the same data layer as the REST API (Elasticsearch for searches, Snowflake for the curated
aggregates), so an answer from the agent and a number on the explorer page come from the same queries.
"""
import os
import sys

from mcp.server.mcpserver import MCPServer

MAX_LIMIT = 25          # a model reads every result: keep what one tool call can return small


def _percent(count, total):
    """A percentage the model can quote as is (80.2): converting 0.8019 to "80%" itself is an easy place to slip."""
    return round(100 * count / total, 1) if total else 0.0


def build_server(repo, searcher=None):
    """repo needs explore/roles/companies; searcher is an optional (Searcher, lookup) pair for semantic search."""
    server = MCPServer("skillpulse")

    @server.tool()
    def search_postings(role: str | None = None, salary_min: int | None = None, salary_max: int | None = None,
                        skills: list[str] | None = None, limit: int = 10) -> dict:
        """Find job postings and summarise the skills they ask for.

        role: words that must all appear in the job title, e.g. "data engineer". salary_min / salary_max: yearly USD;
        a posting matches when its stated pay range overlaps yours, and postings with no stated salary (about 70%)
        never match a salary filter. skills: canonical skill names (e.g. "Python", "Apache Airflow"); every one must
        be named by the posting. Returns how many postings matched, how many of those state a salary, up to `limit`
        example postings (best match first), and top_skills: the skills most often named across ALL matches with the
        percent of matching postings naming each. The data is a snapshot of postings listed 2024-03-24 to 2024-04-20."""
        limit = max(1, min(int(limit), MAX_LIMIT))
        r = repo.explore(role, salary_min, salary_max, list(skills or []), limit)
        return dict(
            matched=r["matched"], with_salary=r["with_salary"],
            top_skills=[dict(skill=s["skill_name"], postings=s["postings"], percent=_percent(s["postings"], r["matched"]))
                        for s in r["skills"][:15]],
            postings=[{k: p.get(k) for k in ("job_id", "title", "company_name", "location", "role_family",
                                             "salary_min_yearly", "salary_max_yearly", "skills")} for p in r["postings"]])

    @server.tool()
    def list_role_families() -> list[dict]:
        """The 16 role families (for example Data Engineering, Healthcare, Sales) with their posting counts, share of
        all postings, median yearly salary and share of remote-allowed postings. Use it to see the market's shape or
        to get an exact role_family name for top_companies. share_percent and remote_percent are already percentages."""
        return [dict(role_family=r["role_family"], postings=r["postings"], unique_postings=r["unique_postings"],
                     share_percent=round(100 * r["share_of_postings"], 1), median_salary_mid=r["median_salary_mid"],
                     remote_percent=round(100 * r["remote_share"], 1)) for r in repo.roles()]

    @server.tool()
    def top_companies(role_family: str, limit: int = 10) -> list[dict]:
        """The companies with the most postings in one role family (use an exact name from list_role_families)."""
        return repo.companies(role_family, max(1, min(int(limit), MAX_LIMIT)))

    if searcher is not None:
        hybrid, lookup = searcher

        @server.tool()
        def semantic_search(query: str, limit: int = 10) -> list[dict]:
            """Find postings by meaning, not just keywords: describe the job in plain words, for example "remote
            python work at a fintech startup". Combines keyword and vector search; returns the best matches."""
            ids = hybrid.hybrid(query, max(1, min(int(limit), MAX_LIMIT)))
            return lookup.describe(ids)

    return server


def main():
    from api.cache import CachedRepository
    from api.repository import ElasticExplore, ServingRepository, SnowflakeRepository

    warehouse = SnowflakeRepository()
    repo = CachedRepository(ServingRepository(warehouse, ElasticExplore()),
                            ttl_seconds=int(os.getenv("API_CACHE_TTL_SECONDS", "300")))
    build_server(repo).run("stdio")


if __name__ == "__main__":
    sys.exit(main())
