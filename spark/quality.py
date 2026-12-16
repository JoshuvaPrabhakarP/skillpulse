"""Data-quality checks on the cleaned table. Failing 'error' checks fail the pipeline.

The pass/fail rules are pure Python (testable without Spark); only compute_metrics touches data.
"""
import argparse
import sys
from dataclasses import dataclass
from datetime import datetime, timezone

from pyspark.sql import functions as F

from spark.clean import CLEANED_PATH
from spark.lake import upsert_delta
from spark.raw_ingest import RAW_PATH
from spark.session import get_spark
from spark.transforms import SALARY_MAX, SALARY_MIN

QUALITY_PATH = "data/lake/quality/results"
EARLIEST_DATE = "2020-01-01"   # anything older than this is a parsing error, not a posting
MIN_DESCRIPTION_RATE = 0.99
MAX_NULL_TITLE_RATE = 0.001


@dataclass
class CheckResult:
    name: str
    passed: bool
    observed: float
    threshold: str
    severity: str  # 'error' fails the pipeline, 'warn' is recorded only


def compute_metrics(df):
    """One pass over the cleaned table; returns plain ints so the rules stay testable."""
    sal_min, sal_max = F.col("salary_min_yearly"), F.col("salary_max_yearly")
    row = df.agg(
        F.count("*").alias("total"),
        F.sum(F.col("job_id").isNull().cast("int")).alias("null_job_id"),
        F.countDistinct("job_id").alias("distinct_job_id"),
        F.sum(F.col("title").isNull().cast("int")).alias("null_title"),
        F.sum((F.col("listed_date").isNull() | (F.col("listed_date") < F.lit(EARLIEST_DATE).cast("date"))
               | (F.col("listed_date") > F.current_date())).cast("int")).alias("bad_listed_date"),
        F.sum((sal_min > sal_max).cast("int")).alias("salary_inverted"),
        F.sum(((sal_min < SALARY_MIN) | (sal_max > SALARY_MAX)).cast("int")).alias("salary_out_of_bounds"),
        F.sum((~F.col("has_description")).cast("int")).alias("no_description"),
    ).collect()[0]
    return {k: int(v or 0) for k, v in row.asDict().items()}


def evaluate(m, raw_distinct_ids):
    total = m["total"]
    rate = lambda n: n / total if total else 0.0  # noqa: E731
    return [
        CheckResult("table_not_empty", total > 0, total, "> 0", "error"),
        CheckResult("raw_to_cleaned_reconciliation", m["distinct_job_id"] == raw_distinct_ids,
                    m["distinct_job_id"] - raw_distinct_ids, "cleaned distinct job_id == raw distinct job_id", "error"),
        CheckResult("job_id_not_null", m["null_job_id"] == 0, m["null_job_id"], "== 0", "error"),
        CheckResult("job_id_unique", m["distinct_job_id"] == total - m["null_job_id"],
                    total - m["null_job_id"] - m["distinct_job_id"], "duplicates == 0", "error"),
        CheckResult("title_present", rate(m["null_title"]) <= MAX_NULL_TITLE_RATE,
                    rate(m["null_title"]), f"null rate <= {MAX_NULL_TITLE_RATE}", "error"),
        CheckResult("listed_date_valid", m["bad_listed_date"] == 0, m["bad_listed_date"],
                    f"== 0 (null, before {EARLIEST_DATE}, or in the future)", "error"),
        CheckResult("salary_range_ordered", m["salary_inverted"] == 0, m["salary_inverted"], "min <= max", "error"),
        CheckResult("salary_within_bounds", m["salary_out_of_bounds"] == 0, m["salary_out_of_bounds"],
                    f"within {SALARY_MIN}-{SALARY_MAX}", "error"),
        CheckResult("description_present_rate", 1 - rate(m["no_description"]) >= MIN_DESCRIPTION_RATE,
                    1 - rate(m["no_description"]), f">= {MIN_DESCRIPTION_RATE}", "warn"),
    ]


def pass_rate(results):
    return sum(r.passed for r in results) / len(results)


def results_df(spark, results, run_id):
    ts = datetime.now(timezone.utc)
    rows = [(run_id, r.name, r.passed, float(r.observed), r.threshold, r.severity, ts) for r in results]
    return spark.createDataFrame(rows, "run_id string, check_name string, passed boolean, observed double, "
                                       "threshold string, severity string, checked_at timestamp")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw-path", default=RAW_PATH)
    ap.add_argument("--cleaned-path", default=CLEANED_PATH)
    ap.add_argument("--quality-path", default=QUALITY_PATH)
    ap.add_argument("--run-id", default=datetime.now(timezone.utc).strftime("manual__%Y%m%dT%H%M%S"))
    args = ap.parse_args(argv)

    spark = get_spark("quality")
    cleaned = spark.read.format("delta").load(args.cleaned_path)
    raw_ids = (spark.read.format("delta").load(args.raw_path)
               .select(F.col("job_id").try_cast("double").cast("long").alias("j")).distinct()
               .filter("j is not null").count())
    results = evaluate(compute_metrics(cleaned), raw_ids)
    # keyed on (run_id, check): an Airflow retry of the same run overwrites instead of duplicating
    upsert_delta(spark, results_df(spark, results, args.run_id), args.quality_path, keys=["run_id", "check_name"])

    for r in results:
        print(f"{'PASS' if r.passed else 'FAIL':4} [{r.severity:5}] {r.name:32} observed={r.observed:g}  ({r.threshold})")
    print(f"quality pass rate={pass_rate(results):.4f} ({sum(r.passed for r in results)}/{len(results)})")
    failed = [r.name for r in results if not r.passed and r.severity == "error"]
    if failed:
        print(f"ERROR checks failed: {failed}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
