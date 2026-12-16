"""Run the baseline skill finder over every posting and load the result into Snowflake.

python -m extraction.extract_skills   ->   SKILLPULSE.RAW.POSTING_SKILLS (job_id, skill, extractor)

Idempotent per extractor: the rows of this extractor are replaced inside one transaction, so a
re-run (or an Airflow retry) never duplicates or half-loads. A future LLM extractor writes the same
table under its own name.
"""
import csv
import gzip
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from extraction.baseline import find_skills

EXTRACTOR = "baseline_v1"
TABLE, STAGING = "RAW.POSTING_SKILLS", "STAGING.POSTING_SKILLS_STG"
OUT = "data/tmp/posting_skills.csv.gz"


def _chunk_rows(chunk):
    return [(job_id, skill) for job_id, text in chunk for skill in find_skills(text or "")]


def skill_rows(postings, workers=None, chunk=2000):
    postings = list(postings)
    workers = workers or os.cpu_count() or 1
    if workers == 1:
        return _chunk_rows(postings)
    chunks = [postings[i:i + chunk] for i in range(0, len(postings), chunk)]
    with ProcessPoolExecutor(workers) as pool:
        return [row for part in pool.map(_chunk_rows, chunks) for row in part]


def _env():
    return dict(line.rstrip("\n").split("=", 1) for line in open(".env") if "=" in line and not line.startswith("#"))


def main():
    import snowflake.connector
    from api.settings import snowflake_params

    with snowflake.connector.connect(**snowflake_params({**_env(), **os.environ})) as conn:
        cur = conn.cursor()
        t0 = time.monotonic()
        cur.execute("select job_id, description from SKILLPULSE.RAW.POSTINGS where has_description")
        postings = cur.fetchall()
        rows = skill_rows(postings)
        print(f"{len(postings)} postings -> {len(rows)} skill rows in {time.monotonic() - t0:.1f}s")

        Path(OUT).parent.mkdir(parents=True, exist_ok=True)
        with gzip.open(OUT, "wt", newline="") as f:
            csv.writer(f, quoting=csv.QUOTE_MINIMAL).writerows(rows)

        cur.execute(f"create table if not exists {TABLE} (job_id number(38,0), skill varchar, extractor varchar, "
                    f"extracted_at timestamp_ntz default current_timestamp())")
        cur.execute(f"create or replace transient table {STAGING} (job_id number(38,0), skill varchar)")
        cur.execute("remove @STAGING.LOAD_STAGE/skills/")
        cur.execute(f"put 'file://{Path(OUT).resolve()}' @STAGING.LOAD_STAGE/skills/ auto_compress=false overwrite=true")
        cur.execute(f"copy into {STAGING} from @STAGING.LOAD_STAGE/skills/ "
                    f"file_format=(type=csv field_optionally_enclosed_by='\"' compression=gzip) on_error=abort_statement")
        staged = cur.execute(f"select count(*) from {STAGING}").fetchone()[0]
        if staged != len(rows):
            raise RuntimeError(f"staged {staged} rows but extracted {len(rows)}")

        conn.autocommit(False)
        try:
            cur.execute(f"delete from {TABLE} where extractor = %s", (EXTRACTOR,))
            cur.execute(f"insert into {TABLE} (job_id, skill, extractor) select job_id, skill, %s from {STAGING}", (EXTRACTOR,))
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        total = cur.execute(f"select count(*), count(distinct job_id), count(distinct skill) from {TABLE} "
                            f"where extractor = %s", (EXTRACTOR,)).fetchone()
        cur.execute("remove @STAGING.LOAD_STAGE/skills/")
        cur.execute(f"drop table if exists {STAGING}")
        print(f"{TABLE}: {total[0]} rows, {total[1]} postings with a skill, {total[2]} distinct skills ({EXTRACTOR})")


if __name__ == "__main__":
    sys.exit(main())
