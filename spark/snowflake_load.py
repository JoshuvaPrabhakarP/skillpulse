"""Cleaned Delta -> Snowflake RAW.POSTINGS. Idempotent: re-running leaves the same table.

Path: Spark writes Parquet -> PUT to an internal stage -> COPY INTO a per-run staging table
-> MERGE into the target on job_id. Bulk COPY is far faster than row-by-row inserts, and
MERGE (not INSERT) is what makes a retry or a second run safe.
"""
import argparse
import os
import re
import shutil
import sys
import time
from pathlib import Path

from pyspark.sql.types import (BooleanType, DateType, DoubleType, IntegerType, LongType, StringType,
                               TimestampType)

from spark.clean import CLEANED_PATH
from spark.session import get_spark

TARGET = "RAW.POSTINGS"
STAGING_TABLE = "STAGING.POSTINGS_STG"
STAGE = "STAGING.LOAD_STAGE"
FILE_FORMAT = "STAGING.PARQUET_FMT"
KEY = "job_id"
EXPORT_DIR = "data/tmp/snowflake_load"

_TYPES = {
    LongType: "NUMBER(38,0)", IntegerType: "NUMBER(38,0)", DoubleType: "FLOAT", StringType: "VARCHAR",
    BooleanType: "BOOLEAN", DateType: "DATE", TimestampType: "TIMESTAMP_NTZ",
}
_REQUIRED = ["ACCOUNT", "USER", "ROLE", "WAREHOUSE", "DATABASE", "PRIVATE_KEY_PATH"]


def to_snowflake_type(spark_type):
    if type(spark_type) in _TYPES:
        return _TYPES[type(spark_type)]
    raise ValueError(f"no Snowflake mapping for Spark type {spark_type.simpleString()}")


def create_table_sql(table, schema):
    cols = ",\n  ".join(f"{f.name} {to_snowflake_type(f.dataType)}" for f in schema.fields)
    return (f"CREATE TABLE IF NOT EXISTS {table} (\n  {cols},\n"
            f"  loaded_at TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()\n)")


def merge_sql(target, source, columns, key):
    updates = ", ".join([f"t.{c} = s.{c}" for c in columns if c != key] + ["t.loaded_at = CURRENT_TIMESTAMP()"])
    return (f"MERGE INTO {target} t USING {source} s ON t.{key} = s.{key} "
            f"WHEN MATCHED THEN UPDATE SET {updates} "
            f"WHEN NOT MATCHED THEN INSERT ({', '.join(columns)}) "
            f"VALUES ({', '.join('s.' + c for c in columns)})")


def connection_params(env):
    missing = [f"SNOWFLAKE_{k}" for k in _REQUIRED if not env.get(f"SNOWFLAKE_{k}")]
    if missing:  # names only: never echo a value, one of them is a path to a private key
        raise RuntimeError(f"missing Snowflake settings: {', '.join(missing)}")
    return dict(account=env["SNOWFLAKE_ACCOUNT"], user=env["SNOWFLAKE_USER"], role=env["SNOWFLAKE_ROLE"],
                warehouse=env["SNOWFLAKE_WAREHOUSE"], database=env["SNOWFLAKE_DATABASE"],
                private_key_file=env["SNOWFLAKE_PRIVATE_KEY_PATH"],
                # The account default is America/Los_Angeles; Parquet instants would be loaded into the
                # TIMESTAMP_NTZ columns as LA wall-clock time (7h early). Everything here speaks UTC.
                session_parameters={"TIMEZONE": "UTC"})


def load_settings():
    """Process environment (containers) with .env as a fallback (runs from the host shell)."""
    env = {}
    if Path(".env").exists():
        env = dict(line.rstrip("\n").split("=", 1) for line in open(".env") if "=" in line and not line.startswith("#"))
    return {**env, **os.environ}


TOTALS = ["rows", "views", "min_listed", "max_listed"]


def compare_totals(source, warehouse):
    """Names of the control totals that differ. A missing sum (all-null views) counts as 0."""
    norm = lambda t: {k: (t[k] or 0) if k == "views" else t[k] for k in TOTALS}  # noqa: E731
    a, b = norm(source), norm(warehouse)
    return [k for k in TOTALS if a[k] != b[k]]


def source_totals(df):
    from pyspark.sql import functions as F
    r = df.agg(F.count("*").alias("rows"), F.sum("views").alias("views"),
               F.min(F.unix_timestamp("listed_at")).alias("min_listed"),
               F.max(F.unix_timestamp("listed_at")).alias("max_listed")).collect()[0]
    return {k: r[k] for k in TOTALS}


def export_parquet(spark, df, out_dir, files=4):
    # Snowflake reads Parquet timestamps correctly only as logical types, not Spark's default INT96
    spark.conf.set("spark.sql.parquet.outputTimestampType", "TIMESTAMP_MICROS")
    shutil.rmtree(out_dir, ignore_errors=True)
    df.coalesce(files).write.mode("overwrite").parquet(str(out_dir))


def run_load(conn, schema, parquet_dir, run_id, expected):
    columns = [f.name for f in schema.fields]
    cur = conn.cursor()
    run = lambda sql: cur.execute(sql)  # noqa: E731
    path = f"@{STAGE}/{run_id}/"

    run(f"CREATE FILE FORMAT IF NOT EXISTS {FILE_FORMAT} TYPE = PARQUET USE_LOGICAL_TYPE = TRUE")
    run(f"CREATE STAGE IF NOT EXISTS {STAGE} FILE_FORMAT = {FILE_FORMAT}")
    run(create_table_sql(TARGET, schema))
    run(f"CREATE OR REPLACE TRANSIENT TABLE {STAGING_TABLE} LIKE {TARGET}")  # fresh every run

    run(f"REMOVE {path}")  # a retry must not see the failed attempt's files
    run(f"PUT 'file://{Path(parquet_dir).resolve()}/*.parquet' {path} AUTO_COMPRESS = FALSE OVERWRITE = TRUE")
    run(f"COPY INTO {STAGING_TABLE} FROM {path} FILE_FORMAT = (FORMAT_NAME = {FILE_FORMAT}) "
        f"MATCH_BY_COLUMN_NAME = CASE_INSENSITIVE ON_ERROR = ABORT_STATEMENT")

    staged = run(f"SELECT COUNT(*) FROM {STAGING_TABLE}").fetchone()[0]
    if staged != expected["rows"]:  # never merge a partial load
        raise RuntimeError(f"staged {staged} rows but the cleaned table has {expected['rows']}")

    run(merge_sql(TARGET, STAGING_TABLE, columns, KEY))
    merged = cur.fetchone()  # (rows inserted, rows updated)
    total, distinct = run(f"SELECT COUNT(*), COUNT(DISTINCT {KEY}) FROM {TARGET}").fetchone()

    # control totals over exactly the rows this run loaded, compared with the Delta source
    r = run(f"SELECT COUNT(*), SUM(views), MIN(DATE_PART(epoch_second, listed_at)), "
            f"MAX(DATE_PART(epoch_second, listed_at)) FROM {TARGET} t "
            f"WHERE EXISTS (SELECT 1 FROM {STAGING_TABLE} s WHERE s.{KEY} = t.{KEY})").fetchone()
    wh = dict(zip(TOTALS, (r[0], r[1], r[2], r[3])))
    wh["views"] = int(wh["views"]) if wh["views"] is not None else None
    mismatched = compare_totals(expected, wh)
    if mismatched:
        raise RuntimeError(f"warehouse control totals differ from source for {mismatched}: "
                           f"source={expected} warehouse={wh}")
    run(f"REMOVE {path}")
    run(f"DROP TABLE IF EXISTS {STAGING_TABLE}")
    return dict(staged=staged, inserted=merged[0], updated=merged[1], total=total, distinct=distinct)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cleaned-path", default=CLEANED_PATH)
    ap.add_argument("--run-id", default=time.strftime("manual_%Y%m%dT%H%M%S"))
    args = ap.parse_args(argv)
    run_id = re.sub(r"[^A-Za-z0-9_-]", "_", args.run_id)  # Airflow run ids contain ':' and '+'

    import snowflake.connector
    params = connection_params(load_settings())

    spark = get_spark("snowflake_load")
    df = spark.read.format("delta").load(args.cleaned_path)
    expected = source_totals(df)
    out_dir = Path(EXPORT_DIR) / run_id
    t0 = time.monotonic()
    export_parquet(spark, df, out_dir)
    with snowflake.connector.connect(**params) as conn:
        stats = run_load(conn, df.schema, out_dir, run_id, expected)
    shutil.rmtree(out_dir, ignore_errors=True)

    print(f"snowflake load: staged={stats['staged']} inserted={stats['inserted']} updated={stats['updated']} "
          f"target_total={stats['total']} target_distinct_ids={stats['distinct']} in {time.monotonic() - t0:.1f}s")
    if stats["total"] != stats["distinct"]:
        print("ERROR: duplicate job_id in the target table", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
