from datetime import date

import pytest

from spark.transforms import POSTING_COLUMNS, clean_postings, dedupe_latest, parse_raw_postings

BASE = {c: "" for c in POSTING_COLUMNS}
BASE.update(job_id="1.0", title="Data Engineer", company_name="Acme", description="Build pipelines",
            listed_time="1713397508000.0", work_type="FULL_TIME", remote_allowed="1.0")


def posting(**over):
    return {**BASE, **over}


def clean(spark, *rows):
    import json
    raw = spark.createDataFrame(
        [(r["job_id"], json.dumps(r), 0, i) for i, r in enumerate(rows)],
        "job_id string, value_json string, kafka_partition int, kafka_offset long")
    return clean_postings(parse_raw_postings(raw))


def one(spark, **over):
    return clean(spark, posting(**over)).collect()[0]


# --- parsing and casting -------------------------------------------------

def test_parse_and_cast_ids_and_counts(spark):
    r = one(spark, job_id="921716.0", company_id="2774458.0", views="20.0", applies="")
    assert r.job_id == 921716 and r.company_id == 2774458
    assert r.views == 20 and r.applies is None


def test_listed_time_ms_becomes_utc_timestamp_and_date(spark):
    r = one(spark, listed_time="1713397508000.0")  # 2024-04-17 23:45:08 UTC
    assert r.listed_date == date(2024, 4, 17)
    assert r.listed_at.year == 2024


def test_remote_allowed_is_boolean_with_missing_meaning_false(spark):
    assert one(spark, remote_allowed="1.0").remote_allowed is True
    assert one(spark, remote_allowed="").remote_allowed is False


def test_empty_description_becomes_null_and_is_flagged(spark):
    r = one(spark, description="  ")
    assert r.description is None and r.has_description is False
    assert one(spark).has_description is True


def test_missing_company_stays_null(spark):
    r = one(spark, company_name="", company_id="")
    assert r.company_name is None and r.company_id is None


# --- salary normalization ------------------------------------------------

@pytest.mark.parametrize("period,lo,hi,exp_lo,exp_hi", [
    ("YEARLY", "100000.0", "150000.0", 100000, 150000),
    ("HOURLY", "30.0", "50.0", 62400, 104000),
    ("MONTHLY", "7000.0", "9000.0", 84000, 108000),
    ("WEEKLY", "2000.0", "3000.0", 104000, 156000),
    ("BIWEEKLY", "4000.0", "5000.0", 104000, 130000),
])
def test_salary_is_annualized(spark, period, lo, hi, exp_lo, exp_hi):
    r = one(spark, pay_period=period, min_salary=lo, max_salary=hi, currency="USD")
    assert (r.salary_min_yearly, r.salary_max_yearly) == (exp_lo, exp_hi)


@pytest.mark.parametrize("period,lo,hi", [
    ("HOURLY", "100000.0", "275000.0"),   # a yearly figure mislabeled hourly
    ("YEARLY", "1.0", "120000000.0"),     # implausible both ends
])
def test_implausible_salary_is_nulled_not_kept(spark, period, lo, hi):
    r = one(spark, pay_period=period, min_salary=lo, max_salary=hi, currency="USD")
    assert r.salary_min_yearly is None and r.salary_max_yearly is None


def test_non_usd_salary_is_nulled(spark):
    r = one(spark, pay_period="YEARLY", min_salary="60000.0", max_salary="80000.0", currency="GBP")
    assert r.salary_min_yearly is None


def test_single_med_salary_is_used_as_both_ends_when_no_range(spark):
    # ~6k real postings carry only med_salary (e.g. HOURLY 38.5), no min/max
    r = one(spark, pay_period="HOURLY", med_salary="40.0", min_salary="", max_salary="", currency="USD")
    assert (r.salary_min_yearly, r.salary_max_yearly) == (83200, 83200)


def test_range_wins_over_med_salary(spark):
    r = one(spark, pay_period="YEARLY", min_salary="100000.0", max_salary="120000.0",
            med_salary="999999.0", currency="USD")
    assert (r.salary_min_yearly, r.salary_max_yearly) == (100000, 120000)


def test_no_pay_period_means_no_salary(spark):
    r = one(spark, min_salary="", max_salary="", pay_period="", currency="")
    assert r.salary_min_yearly is None and r.salary_max_yearly is None


# --- tech role flag --------------------------------------------------------

@pytest.mark.parametrize("title,expected", [
    ("Senior Software Engineer", True),
    ("Data Engineer - Remote", True),
    ("Machine Learning Scientist", True),
    ("DevOps Engineer", True),
    ("Full Stack Developer", True),
    ("Business Intelligence Analyst", True),
    ("Registered Nurse - RN - LTAC", False),
    ("Assistant Store Manager", False),
    ("Real Estate Developer", False),
    ("Civil Engineer", False),
    ("Sales Manager", False),
])
def test_is_tech_role(spark, title, expected):
    assert one(spark, title=title).is_tech_role is expected


# --- repost hash and dedupe ----------------------------------------------

def test_description_hash_ignores_case_and_whitespace_but_not_content(spark):
    a, b, c = clean(spark,
                    posting(job_id="1.0", title="Sales Manager", description="Sell things"),
                    posting(job_id="2.0", title=" sales manager ", description="sell THINGS "),
                    posting(job_id="3.0", title="Sales Manager", description="Sell other things")).collect()
    assert a.description_hash == b.description_hash != c.description_hash


def test_dedupe_keeps_latest_offset_per_job_id(spark):
    df = spark.createDataFrame(
        [(1, 0, 5, "old"), (1, 0, 9, "new"), (2, 1, 3, "only")],
        "job_id long, kafka_partition int, kafka_offset long, title string")
    got = {r.job_id: r.title for r in dedupe_latest(df).collect()}
    assert got == {1: "new", 2: "only"}
