"""Load every posting from Snowflake into Elasticsearch (idempotent: the document id is the job_id).

python -m search.index_postings [--recreate]
"""
import argparse
import os
import sys
import time
from decimal import Decimal

from search.es import ElasticClient

BATCH = 1000
SQL = """
select f.job_id, f.title, f.company_id, c.company_name, f.location, f.role_family, f.listed_date, f.salary_min_yearly,
       f.salary_max_yearly, f.salary_mid_yearly, f.remote_allowed, f.is_repost, f.job_posting_url,
       (select listagg(b.skill_name, '|') within group (order by b.skill_name)
          from SKILLPULSE.ANALYTICS.bridge_posting_skill b where b.job_id = f.job_id) as skills,
       (select listagg(b.function_code || '|' || d.function_name, ';') within group (order by b.function_code)
          from SKILLPULSE.ANALYTICS.bridge_posting_job_function b
          join SKILLPULSE.ANALYTICS.dim_job_function d on d.function_code = b.function_code
         where b.job_id = f.job_id) as job_functions,
       p.description
from SKILLPULSE.ANALYTICS.fact_postings f
join SKILLPULSE.ANALYTICS.dim_company c on c.company_id = f.company_id
join SKILLPULSE.RAW.POSTINGS p on p.job_id = f.job_id
"""


def _num(v):
    return None if v is None else float(v)


def row_to_doc(r):
    return dict(
        job_id=int(r["job_id"]), title=r["title"], company_name=r["company_name"], location=r["location"],
        company_id=int(r["company_id"]) if r["company_id"] is not None else -1, remote_allowed=bool(r["remote_allowed"]),
        salary_mid_yearly=_num(r["salary_mid_yearly"]), job_functions=r["job_functions"].split(";") if r["job_functions"] else [],
        role_family=r["role_family"], listed_date=r["listed_date"].isoformat() if r["listed_date"] else None,
        salary_min_yearly=_num(r["salary_min_yearly"]), salary_max_yearly=_num(r["salary_max_yearly"]),
        is_repost=bool(r["is_repost"]), job_posting_url=r["job_posting_url"],
        skills=r["skills"].split("|") if r["skills"] else [], description=r["description"] or "")


def _env():
    p = ".env"
    env = dict(l.rstrip("\n").split("=", 1) for l in open(p) if "=" in l and not l.startswith("#")) if os.path.exists(p) else {}
    return {**env, **os.environ}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--recreate", action="store_true", help="drop and rebuild the index first")
    ap.add_argument("--es", default=_env().get("ELASTICSEARCH_URL", "http://localhost:9200"))
    args = ap.parse_args(argv)

    import snowflake.connector
    from api.settings import snowflake_params

    es = ElasticClient(args.es)
    es.create_index(recreate=args.recreate)
    t0, total = time.monotonic(), 0
    with snowflake.connector.connect(**snowflake_params(_env())) as conn:
        cur = conn.cursor()
        cur.execute(SQL)
        names = [c[0].lower() for c in cur.description]
        while True:
            rows = cur.fetchmany(BATCH)
            if not rows:
                break
            total += es.bulk([row_to_doc(dict(zip(names, r))) for r in rows])
            if total % 10000 < BATCH:
                print(f"  indexed {total}", flush=True)
    es.refresh()
    print(f"indexed {total} postings in {time.monotonic() - t0:.0f}s; index now holds {es.count()} documents")


if __name__ == "__main__":
    sys.exit(main())
