from datetime import date

import pytest

from spark.quality import compute_metrics, evaluate, pass_rate
from spark.lake import upsert_delta

CLEAN_SCHEMA = ("job_id long, title string, listed_date date, has_description boolean, "
                "salary_min_yearly double, salary_max_yearly double")


def good_metrics(**over):
    m = dict(total=1000, null_job_id=0, distinct_job_id=1000, null_title=0, bad_listed_date=0,
             salary_inverted=0, salary_out_of_bounds=0, no_description=0)
    return {**m, **over}


def by_name(results):
    return {r.name: r for r in results}


def test_clean_data_passes_every_check():
    results = evaluate(good_metrics(), raw_distinct_ids=1000)
    assert all(r.passed for r in results)
    assert pass_rate(results) == 1.0


@pytest.mark.parametrize("override,raw_ids,failing", [
    (dict(total=0, distinct_job_id=0), 0, "table_not_empty"),
    (dict(null_job_id=3, distinct_job_id=997), 997, "job_id_not_null"),
    (dict(total=1005, distinct_job_id=1000), 1000, "job_id_unique"),
    (dict(null_title=5), 1000, "title_present"),
    (dict(bad_listed_date=1), 1000, "listed_date_valid"),
    (dict(salary_inverted=2), 1000, "salary_range_ordered"),
    (dict(salary_out_of_bounds=1), 1000, "salary_within_bounds"),
    (dict(), 1002, "raw_to_cleaned_reconciliation"),   # 2 ids were lost between raw and cleaned
])
def test_each_error_check_fails_on_its_own_defect(override, raw_ids, failing):
    results = by_name(evaluate(good_metrics(**override), raw_distinct_ids=raw_ids))
    assert results[failing].passed is False and results[failing].severity == "error"
    assert [n for n, r in results.items() if not r.passed and r.severity == "error"] == [failing]


def test_missing_descriptions_are_a_warning_not_an_error():
    results = by_name(evaluate(good_metrics(no_description=50), raw_distinct_ids=1000))  # 5% missing
    r = results["description_present_rate"]
    assert r.passed is False and r.severity == "warn"


def test_a_few_missing_descriptions_are_tolerated():
    results = by_name(evaluate(good_metrics(no_description=7), raw_distinct_ids=1000))
    assert results["description_present_rate"].passed


def test_pass_rate_is_share_of_checks_passed():
    results = evaluate(good_metrics(null_title=5), raw_distinct_ids=1000)
    assert pass_rate(results) == pytest.approx((len(results) - 1) / len(results))


def test_empty_table_does_not_divide_by_zero():
    evaluate(good_metrics(total=0, distinct_job_id=0), raw_distinct_ids=0)


def test_compute_metrics_counts_real_defects(spark):
    df = spark.createDataFrame([
        (1, "ok", date(2024, 4, 1), True, 50000.0, 60000.0),
        (2, None, date(2024, 4, 1), True, None, None),               # null title
        (3, "ok", date(1999, 1, 1), False, 50000.0, 60000.0),        # date out of range, no description
        (3, "dup", date(2024, 4, 2), True, 70000.0, 60000.0),        # duplicate id, min > max
        (None, "x", None, True, 5.0, 2_000_000.0),                   # null id, null date, out of bounds
    ], CLEAN_SCHEMA)
    m = compute_metrics(df)
    assert m == dict(total=5, null_job_id=1, distinct_job_id=3, null_title=1, bad_listed_date=2,
                     salary_inverted=1, salary_out_of_bounds=1, no_description=1)


def test_results_table_is_idempotent_per_run(spark, tmp_path):
    from spark.quality import results_df
    path = str(tmp_path / "q")
    res = evaluate(good_metrics(), raw_distinct_ids=1000)
    for _ in range(2):  # an Airflow retry of the same run must not duplicate rows
        upsert_delta(spark, results_df(spark, res, run_id="run1"), path, keys=["run_id", "check_name"])
    upsert_delta(spark, results_df(spark, res, run_id="run2"), path, keys=["run_id", "check_name"])
    assert spark.read.format("delta").load(path).count() == 2 * len(res)
