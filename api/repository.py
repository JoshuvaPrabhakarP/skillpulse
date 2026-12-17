"""Reads the dbt marts in Snowflake. One lazily-opened connection, guarded by a lock: the
connector's connections are not safe for concurrent use, and the cache keeps traffic low."""
import os
import threading
from decimal import Decimal

import httpx

from api.explore import build_filter, phrase_pattern
from api.settings import snowflake_params

SCHEMA = "SKILLPULSE.ANALYTICS"


def _rows(cursor):
    names = [c[0].lower() for c in cursor.description]
    return [{n: (float(v) if isinstance(v, Decimal) else v) for n, v in zip(names, row)} for row in cursor.fetchall()]


class SnowflakeRepository:
    def __init__(self, params=None):
        self._params, self._conn, self._lock = params, None, threading.Lock()

    def _query(self, sql, args=()):
        import snowflake.connector
        with self._lock:
            for attempt in (1, 2):
                try:
                    if self._conn is None:
                        self._conn = snowflake.connector.connect(**(self._params or snowflake_params()))
                    cur = self._conn.cursor()
                    cur.execute(sql, args)
                    return _rows(cur)
                except Exception:
                    self._conn = None       # stale or dropped connection: reconnect once, then give up
                    if attempt == 2:
                        raise

    def roles(self):
        return self._query(
            f"select role_family, postings, unique_postings, share_of_postings, median_salary_mid, remote_share "
            f"from {SCHEMA}.agg_role_summary order by postings desc")

    def functions(self, role_family, limit):
        return self._query(
            f"select function_code, function_name, postings, pct_of_role_postings from {SCHEMA}.agg_function_by_role "
            f"where role_family = %s order by postings desc limit %s", (role_family, limit))

    def companies(self, role_family, limit):
        return self._query(
            f"select company_id, company_name, postings, unique_postings from {SCHEMA}.agg_company_by_role "
            f"where role_family = %s order by postings desc, company_name limit %s", (role_family, limit))

    def explore(self, role, salary_min, salary_max, skills, limit):
        where, args = build_filter(role, salary_min, salary_max, skills)
        matched, with_salary = self._query(
            f"select count(*) as matched, count(f.salary_min_yearly) as with_salary "
            f"from {SCHEMA}.fact_postings f where {where}", args)[0].values()
        postings = self._query(
            f"select f.job_id, f.title, c.company_name, f.location, f.role_family, f.salary_min_yearly, "
            f"f.salary_max_yearly, f.job_posting_url, "
            f"(select listagg(b.skill_name, '|') within group (order by b.skill_name) "
            f" from {SCHEMA}.bridge_posting_skill b where b.job_id = f.job_id) as skills "
            f"from {SCHEMA}.fact_postings f join {SCHEMA}.dim_company c on c.company_id = f.company_id "
            f"where {where} order by (f.title ilike %s) desc, f.salary_max_yearly desc nulls last, f.listed_at desc "
            f"limit %s", [*args, phrase_pattern(role), limit])
        for p in postings:
            p["skills"] = p["skills"].split("|") if p["skills"] else []
        skills_out = self._query(
            f"select b.skill_name, count(*) as postings from {SCHEMA}.fact_postings f "
            f"join {SCHEMA}.bridge_posting_skill b on b.job_id = f.job_id where {where} "
            f"group by b.skill_name order by postings desc, b.skill_name limit 25", args)
        return dict(matched=int(matched), with_salary=int(with_salary), postings=postings, skills=skills_out)


class SearchUnavailable(Exception):
    """The search backend is down or erroring; the API turns this into a 503."""


class ElasticExplore:
    """Everything the API serves, from Elasticsearch: searches with skill counts, and the role, job-function and
    company aggregates. Failures are translated so the API can answer 503 instead of crashing."""

    def __init__(self, es=None):
        if es is None:
            from search.es import ElasticClient
            es = ElasticClient(os.getenv("ELASTICSEARCH_URL", "http://localhost:9200"))
        self._es = es

    def _call(self, method, *args):
        try:
            return getattr(self._es, method)(*args)
        except (httpx.HTTPError, RuntimeError) as e:
            raise SearchUnavailable(str(e)) from None

    def explore(self, role, salary_min, salary_max, skills, limit):
        return self._call("explore", role, salary_min, salary_max, skills, limit)

    def roles(self):
        return self._call("roles")

    def functions(self, role_family, limit):
        return self._call("functions", role_family, limit)

    def companies(self, role_family, limit):
        return self._call("companies", role_family, limit)


class ServingRepository:
    """Search-shaped questions go to Elasticsearch (fast, and it does not wake the warehouse); the curated
    aggregates (roles, job functions, companies) stay in Snowflake."""

    def __init__(self, warehouse, search):
        self._warehouse, self._search = warehouse, search

    def roles(self):
        return self._warehouse.roles()

    def functions(self, role_family, limit):
        return self._warehouse.functions(role_family, limit)

    def companies(self, role_family, limit):
        return self._warehouse.companies(role_family, limit)

    def explore(self, role, salary_min, salary_max, skills, limit):
        return self._search.explore(role, salary_min, salary_max, skills, limit)


def build_default_repository():
    """The repository the API and the MCP server share, chosen by API_BACKEND:
    elasticsearch (default): everything from Elasticsearch, so a deployment needs no warehouse;
    mixed: searches from Elasticsearch, curated aggregates from Snowflake;
    snowflake: everything from Snowflake (also selected by the older SEARCH_BACKEND=snowflake)."""
    from api.cache import CachedRepository
    backend = os.getenv("API_BACKEND") or ("snowflake" if os.getenv("SEARCH_BACKEND") == "snowflake" else "elasticsearch")
    if backend == "snowflake":
        repo = SnowflakeRepository()
    elif backend == "mixed":
        repo = ServingRepository(SnowflakeRepository(), ElasticExplore())
    else:
        repo = ElasticExplore()
    return CachedRepository(repo, ttl_seconds=int(os.getenv("API_CACHE_TTL_SECONDS", "300")))
