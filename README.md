# SkillPulse

A job-market intelligence platform: which kinds of roles, companies and job functions show up in job postings, and what do they pay? Phase 1 (the data pipeline and trend API) is built; the LLM skill extraction, search and agent come next.

## Architecture

```mermaid
flowchart LR
    CSV[("Kaggle CSV<br/>123,849 postings")] --> P["Replay producer<br/>(confluent-kafka)"]
    P --> K[("Kafka topic<br/>job_postings<br/>3 partitions")]
    K -->|"batch read from<br/>stored offsets"| RAW[("Raw Delta<br/>immutable log")]
    RAW -->|"parse, type, dedupe,<br/>annualize salary"| CL[("Cleaned Delta<br/>by listed_date")]
    CL --> Q{"Quality gate<br/>9 checks"}
    Q -->|pass| L["Load: Parquet to stage,<br/>COPY, MERGE"]
    L --> SF[("Snowflake<br/>RAW.POSTINGS")]
    SF --> DBT["dbt: staging, role rules,<br/>star schema, tests"]
    DBT --> M[("Marts: fact_postings,<br/>dim_company, dim_role,<br/>dim_job_function, aggregates")]
    M --> API["FastAPI<br/>cache + rate limit"]
    AF{{"Airflow DAG<br/>daily, retries"}} -.orchestrates.-> RAW
    AF -.-> CL
    AF -.-> Q
    AF -.-> L
    AF -.-> DBT
```

Every step is safe to re-run: the raw layer is insert-only on (Kafka partition, offset), the cleaned layer and the Snowflake load are `MERGE`s on `job_id`, and the quality results are keyed by run. Running the whole pipeline twice leaves every table unchanged.

## Metrics (measured 2026-12-16, one laptop)

| Metric | Value |
|---|---|
| Postings processed | 123,849 in one end-to-end Airflow run of about 3.5 minutes (Kafka to dbt marts) (the data spans 13 listing days: 9,527 per day on average, peak 33,721) |
| Replay producer throughput | about 10,100 messages/s unthrottled |
| Data-quality checks | 37 of 38 pass; all 36 gating checks pass. The one warning is a known source-data issue: 7,990 job-function tag rows point to postings that are not in the dataset |
| API latency, cached (normal path) | p50 28 ms, **p95 34 ms**, p99 100 ms; 650 requests/s, 0 errors out of 3,000 |
| API latency, uncached (every request queries Snowflake) | p50 785 ms, **p95 1,531 ms**, p99 3.4 s; 0 errors out of 300 |
| First request after the warehouse suspends | about 3.4 s |
| Tests | 92 pytest tests, 6 DAG-integrity tests (run inside the Airflow container), 29 dbt tests |
| Extraction accuracy, retrieval Hit@10 / MRR | Phase 2, not measured yet |

The load test ran on the same machine as the API, so absolute numbers are indicative.

## API

| Endpoint | Returns |
|---|---|
| `GET /health` | liveness, never rate limited, never touches the database |
| `GET /roles` | the 16 role families with posting counts, median salary and remote share |
| `GET /roles/{slug}/functions?limit=` | the most common LinkedIn job-function tags on postings in that role family |
| `GET /roles/{slug}/companies?limit=` | the companies posting the most in that role family |

Role slugs come from `/roles` (for example `data-engineering`, `devops-cloud-sre`). Requests are limited per client with a token bucket and answer `429` with `Retry-After`. Results are cached for 5 minutes.

## Run it

```bash
cp .env.example .env            # then fill it in; Snowflake setup is in docs/snowflake_setup.sql
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
docker compose up -d            # Kafka, Postgres, Airflow (http://localhost:8080)
.venv/bin/python -m producer.replay                    # replay the postings into Kafka
# trigger the skillpulse_pipeline DAG in Airflow, or run the steps by hand:
.venv/bin/python -m spark.raw_ingest && .venv/bin/python -m spark.clean
.venv/bin/python -m spark.quality && .venv/bin/python -m spark.snowflake_load
set -a; . ./.env; set +a; DBT_PROFILES_DIR=dbt .venv/bin/dbt seed --project-dir dbt   # once
DBT_PROFILES_DIR=dbt .venv/bin/dbt build --project-dir dbt --exclude resource_type:seed
.venv/bin/uvicorn api.main:app --port 8000
.venv/bin/pytest
```

## Data

[LinkedIn Job Postings (2023-2024)](https://www.kaggle.com/datasets/arshkon/linkedin-job-postings) by Arsh Koneru, licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The postings were scraped from LinkedIn, so LinkedIn's terms may also apply; the raw data is not redistributed in this repo (`data/` is gitignored).

Things to know before reading the numbers:
- The file holds 123,849 postings listed between 2024-03-24 and 2024-04-20 on only 13 distinct days, so this is a snapshot by role, company and function, not a long-term trend.
- It covers all industries; about 7% of postings fall in a tech role family.
- Role families come from title keyword rules (`dbt/seeds/role_family_rules.csv`, checked against a 34-title golden set). They are heuristics: some titles are misfiled, and 44% land in "Other".
- The dataset's own "skills" are LinkedIn's 35 job-function categories (such as "Information Technology" or "Sales"). They are not skills like Kafka or Python, so the API serves them as job functions. Real skill extraction is Phase 2.
- About 10% of postings are reposts of identical text; they are flagged (`is_repost`) and kept.
- Salary is USD only, annualized, and nulled outside 10,000-1,000,000 a year; about 29% of postings have a usable salary.

## Status

Build started 2026-12-15.

**Phase 1 (data pipeline and trend API): built 2026-12-16.** Skills demonstrated and demoable from this repo: Kafka (producer, partitioning, idempotent delivery), PySpark, Delta Lake and Parquet with partitioning, a raw/cleaned lake layout, Airflow (retries, backoff, idempotent tasks), Snowflake, dbt and dimensional modeling, data-quality validation, and REST API design with caching and rate limiting.

Not claimed: Spark Structured Streaming (the Spark side reads the topic in batches), anything LLM, search or agent related (Phase 2), and Kubernetes, Terraform, React, CI and observability (Phase 3).

## License

Code: [MIT](LICENSE). The dataset keeps its own license (CC BY-SA 4.0, see Data above) and is not part of this repository.
