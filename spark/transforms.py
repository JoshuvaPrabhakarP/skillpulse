"""Pure DataFrame transforms: raw Kafka JSON rows -> typed, cleaned postings."""
from pyspark.sql import Window
from pyspark.sql import functions as F
from pyspark.sql.types import StringType, StructField, StructType

# Columns of the source CSV; the producer ships every one as a string.
POSTING_COLUMNS = [
    "job_id", "company_name", "title", "description", "max_salary", "pay_period", "location",
    "company_id", "views", "med_salary", "min_salary", "formatted_work_type", "applies",
    "original_listed_time", "remote_allowed", "job_posting_url", "application_url",
    "application_type", "expiry", "closed_time", "formatted_experience_level", "skills_desc",
    "listed_time", "posting_domain", "sponsored", "work_type", "currency", "compensation_type",
    "normalized_salary", "zip_code", "fips",
]
POSTING_SCHEMA = StructType([StructField(c, StringType()) for c in POSTING_COLUMNS])

# pay period -> multiplier to a yearly figure (2080 = 40h x 52 weeks)
ANNUAL_FACTOR = {"YEARLY": 1, "MONTHLY": 12, "BIWEEKLY": 26, "WEEKLY": 52, "HOURLY": 2080}
# Outside this range a figure is a data-entry error (seen: hourly=275000, yearly=1).
SALARY_MIN, SALARY_MAX = 10_000, 1_000_000

TECH_TITLE_REGEX = (
    r"\b(software|data (engineer|scientist|analyst)|machine learning|devops|site reliability|sre|"
    r"cloud|cyber ?security|information security|security engineer|sdet|qa engineer|programmer|"
    r"etl|business intelligence|dba|database|(web|mobile|application|java|python|\.net|ios|android|"
    r"game|full[- ]?stack|front[- ]?end|back[- ]?end) (developer|engineer)|"
    r"(ai|ml) (engineer|scientist|researcher))\b"
)


def parse_raw_postings(raw):
    """Raw layer (value_json string + Kafka position) -> one string column per CSV field."""
    parsed = raw.withColumn("p", F.from_json("value_json", POSTING_SCHEMA))
    return parsed.select("p.*", "kafka_partition", "kafka_offset")


def _num(col):
    # try_cast: '' or junk becomes NULL instead of failing the whole job (Spark 4 runs ANSI mode)
    return F.col(col).try_cast("double")  # the CSV writes ints as '12.0'


def _blank_to_null(col):
    return F.when(F.trim(F.col(col)) == "", None).otherwise(F.trim(F.col(col)))


def _annualize(col, factor):
    # postings give either a min/max range or a single med_salary; the range wins
    value = F.coalesce(_num(col), _num("med_salary")) * factor
    return F.when(value.between(SALARY_MIN, SALARY_MAX), value)


def clean_postings(df):
    factor = F.create_map(*[x for k, v in ANNUAL_FACTOR.items() for x in (F.lit(k), F.lit(v))])[F.col("pay_period")]
    usd = F.col("currency") == "USD"
    norm = lambda c: F.lower(F.trim(F.coalesce(F.col(c), F.lit(""))))  # noqa: E731
    description = _blank_to_null("description")
    listed_at = (_num("listed_time") / 1000).cast("timestamp")

    return df.select(
        _num("job_id").cast("long").alias("job_id"),
        _num("company_id").cast("long").alias("company_id"),
        _blank_to_null("company_name").alias("company_name"),
        _blank_to_null("title").alias("title"),
        description.alias("description"),
        description.isNotNull().alias("has_description"),
        F.sha2(F.concat_ws("|", norm("company_name"), norm("title"), norm("description")), 256).alias("description_hash"),
        _blank_to_null("location").alias("location"),
        listed_at.alias("listed_at"),
        listed_at.cast("date").alias("listed_date"),
        _blank_to_null("work_type").alias("work_type"),
        _blank_to_null("formatted_experience_level").alias("experience_level"),
        (F.col("remote_allowed") == "1.0").alias("remote_allowed"),
        _num("views").cast("int").alias("views"),
        _num("applies").cast("int").alias("applies"),
        _blank_to_null("currency").alias("currency"),
        _blank_to_null("pay_period").alias("pay_period"),
        F.when(usd, _annualize("min_salary", factor)).alias("salary_min_yearly"),
        F.when(usd, _annualize("max_salary", factor)).alias("salary_max_yearly"),
        F.lower(F.coalesce(F.col("title"), F.lit(""))).rlike(TECH_TITLE_REGEX).alias("is_tech_role"),
        _blank_to_null("skills_desc").alias("skills_desc"),
        _blank_to_null("job_posting_url").alias("job_posting_url"),
        "kafka_partition",
        "kafka_offset",
    )


def dedupe_latest(df):
    """One row per job_id: the one read last from Kafka (highest offset)."""
    w = Window.partitionBy("job_id").orderBy(F.col("kafka_offset").desc(), F.col("kafka_partition").desc())
    return df.withColumn("_rn", F.row_number().over(w)).filter("_rn = 1").drop("_rn")
