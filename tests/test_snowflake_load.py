import pytest
from pyspark.sql.types import (BooleanType, DateType, DoubleType, IntegerType, LongType, StringType,
                               StructField, StructType, TimestampType)

from spark.snowflake_load import compare_totals, connection_params, create_table_sql, merge_sql, to_snowflake_type

SCHEMA = StructType([
    StructField("job_id", LongType()), StructField("title", StringType()),
    StructField("remote_allowed", BooleanType()), StructField("views", IntegerType()),
    StructField("salary_min_yearly", DoubleType()), StructField("listed_date", DateType()),
    StructField("listed_at", TimestampType()),
])


@pytest.mark.parametrize("spark_type,expected", [
    (LongType(), "NUMBER(38,0)"), (IntegerType(), "NUMBER(38,0)"), (DoubleType(), "FLOAT"),
    (StringType(), "VARCHAR"), (BooleanType(), "BOOLEAN"), (DateType(), "DATE"),
    (TimestampType(), "TIMESTAMP_NTZ"),
])
def test_type_mapping(spark_type, expected):
    assert to_snowflake_type(spark_type) == expected


def test_unsupported_type_fails_loudly():
    from pyspark.sql.types import ArrayType
    with pytest.raises(ValueError, match="array"):
        to_snowflake_type(ArrayType(StringType()))


def test_create_table_sql_has_all_columns_and_a_load_timestamp():
    sql = create_table_sql("RAW.POSTINGS", SCHEMA)
    assert sql.startswith("CREATE TABLE IF NOT EXISTS RAW.POSTINGS")
    for col in ["job_id NUMBER(38,0)", "title VARCHAR", "remote_allowed BOOLEAN", "listed_at TIMESTAMP_NTZ"]:
        assert col in sql
    assert "loaded_at TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()" in sql


def test_merge_matches_on_key_and_never_updates_the_key():
    sql = merge_sql("RAW.POSTINGS", "STAGING.POSTINGS_STG", ["job_id", "title", "views"], key="job_id")
    assert "MERGE INTO RAW.POSTINGS t USING STAGING.POSTINGS_STG s ON t.job_id = s.job_id" in sql
    update = sql.split("WHEN MATCHED THEN UPDATE SET")[1].split("WHEN NOT MATCHED")[0]
    assert "t.title = s.title" in update and "t.views = s.views" in update
    assert "t.job_id" not in update and "loaded_at = CURRENT_TIMESTAMP()" in update
    insert = sql.split("WHEN NOT MATCHED THEN INSERT")[1]
    assert "(job_id, title, views)" in insert and "VALUES (s.job_id, s.title, s.views)" in insert


def test_connection_params_reads_the_environment():
    env = dict(SNOWFLAKE_ACCOUNT="org-acct", SNOWFLAKE_USER="u", SNOWFLAKE_ROLE="r", SNOWFLAKE_WAREHOUSE="w",
               SNOWFLAKE_DATABASE="d", SNOWFLAKE_PRIVATE_KEY_PATH="/k.p8")
    p = connection_params(env)
    assert p == dict(account="org-acct", user="u", role="r", warehouse="w", database="d", private_key_file="/k.p8",
                     # the account default is America/Los_Angeles, which silently shifted every timestamp by 7h
                     session_parameters={"TIMEZONE": "UTC"})


def test_missing_settings_are_named_in_the_error_and_the_key_is_never_printed():
    with pytest.raises(RuntimeError) as e:
        connection_params(dict(SNOWFLAKE_ACCOUNT="a", SNOWFLAKE_PRIVATE_KEY_PATH="/secret.p8"))
    assert "SNOWFLAKE_USER" in str(e.value) and "/secret.p8" not in str(e.value)


def test_matching_control_totals_report_no_mismatch():
    t = dict(rows=10, views=55, min_listed=1713000000, max_listed=1713999999)
    assert compare_totals(t, dict(t)) == []


def test_a_timezone_shift_is_caught_by_the_timestamp_totals():
    src = dict(rows=10, views=55, min_listed=1713000000, max_listed=1713999999)
    wh = dict(src, min_listed=1713000000 - 7 * 3600, max_listed=1713999999 - 7 * 3600)
    assert compare_totals(src, wh) == ["min_listed", "max_listed"]


def test_missing_values_count_as_zero_views_but_dont_hide_row_loss():
    src = dict(rows=10, views=None, min_listed=1, max_listed=2)
    assert compare_totals(src, dict(rows=9, views=0, min_listed=1, max_listed=2)) == ["rows"]
