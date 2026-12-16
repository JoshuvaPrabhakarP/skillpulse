# SkillPulse: Progress Log

> Update this file at the end of every work session. Be factual. Record only what was actually built and verified.

**Started:** 2026-12-15
**Current phase:** Phase 1 complete (2026-12-16); next: Phase 2 (AI layer)
**Overall status:** 1 of 3 core phases complete

## Dashboard

| Phase | Status | Started | Finished | Delivered |
|---|---|---|---|---|
| 1. Data pipeline MVP | Complete | 2026-12-15 | 2026-12-16 | Kafka (producer, partitioning, idempotent delivery), PySpark, Delta Lake, Parquet, partitioning, lakehouse raw/cleaned layout, Airflow, retries and idempotency, Snowflake, dbt, dimensional modeling, data-quality validation, ELT, REST API design |
| 2. AI layer | Not started | | | none yet |
| 3. Platform | Not started | | | none yet |
| 4. Stretch (optional) | Not started | | | none yet |

## Metrics (fill in as measured)

| Metric | Value | Date measured |
|---|---|---|
| Producer replay throughput (local, unthrottled) | 123,849 postings in 12.2s (~10,100 msg/s) | 2026-12-15 |
| Raw ingest Kafka -> Delta (full topic, local[*]) | 123,849 rows in ~18s | 2026-12-15 |
| Raw -> cleaned Delta (full table, local[*]) | 123,849 rows in ~27-34s | 2026-12-15 |
| Full pipeline DAG run, Airflow, from an empty lake (raw_ingest -> clean -> quality) | ~2 min wall, 123,849 postings | 2026-12-15 |
| Snowflake load (Parquet -> PUT -> COPY -> MERGE), 123,849 rows | ~41-46s | 2026-12-16 |
| Postings processed (end-to-end Airflow run, Kafka to dbt marts) | 123,849 in ~3.5 min; data spans 13 listing days (avg 9,527/day, peak 33,721) | 2026-12-16 |
| Data-quality checks | 37 of 38 pass (9 Spark + 29 dbt); all 36 error-level checks pass; the 1 warning is 7,990 orphan job-function tag rows in the source data | 2026-12-16 |
| API p95 latency, cached | 34 ms (p50 28, p99 100; 650 req/s; 3,000 requests, 0 errors) | 2026-12-16 |
| API p95 latency, uncached (every request queries Snowflake) | 1,531 ms (p50 785, p99 3.4 s; 300 requests, 0 errors) | 2026-12-16 |
| Extraction accuracy (vs. ~200 hand-labeled postings) | | |
| Retrieval Hit@10 / MRR | | |

## Decisions log

| Date | Decision | Why |
|---|---|---|
| 2026-12-15 | New project, not an extension of old ones | Show fresh, current-market skills |
| 2026-12-15 | One primary tool per slot; alternatives are stretch only | Avoid keyword stuffing, keep depth |
| 2026-12-15 | Hard core = labeled extraction eval, trustworthy pipeline, agent evals, real deployment | These are the hiring signals that stand out |

---

## Phase 1: Data pipeline MVP

### Remaining to do
- [x] Repo, README skeleton, folder layout
- [x] Docker Compose: Kafka, Postgres (Airflow deferred to , when the DAG exists)
- [x] Docker Compose: add Airflow (3.4.1, LocalExecutor, custom image with Java + pinned deps, verified running a task that imports our Spark code and reaches Kafka)
- [x] Choose public dataset and check its license
- [x] Kafka producer replaying postings
- [x] PySpark consumer → Delta/Parquet (raw → cleaned), partitioned
- [x] Unit tests for transforms
- [x] Airflow DAG skeleton with retries (3, exponential backoff), no overlapping runs, quality gate; re-run proven idempotent
- [x] Airflow DAG: Snowflake load task (idempotent MERGE) after the quality gate
- [x] Load to Snowflake
- [x] dbt dimensional models and tests
- [x] FastAPI trend API with rate limiting
- [x] Record Phase 1 metrics
- [x] README with architecture diagram

### Session log

(Add one entry per session using the template below.)

### 2026-12-15: Foundations  and the lake 
**What we did:** Built the repo skeleton, local Kafka + Postgres, a Kafka replay producer, and the PySpark raw -> cleaned Delta lake, test-first.
**How we did it:**
- Docker Compose: `apache/kafka:3.9.0` in KRaft mode (no Zookeeper) with a host listener (`localhost:9092`) and an internal one (`kafka:19092`) for future containers; `postgres:16`; named volumes and healthchecks.
- Dataset: Kaggle `arshkon/linkedin-job-postings`, license CC BY-SA 4.0 (read from the Kaggle API metadata); the Hugging Face mirror tagged MIT was rejected because a mirror cannot relicense. Downloaded with the Kaggle CLI into gitignored `data/raw/`.
- Producer (`producer/replay.py`, `confluent-kafka`): key = `job_id`, value = raw row as JSON strings, idempotent producer, rate limiting against a fixed schedule, retry on full buffer, delivery counting. Topic has 3 partitions.
- Lake (`spark/`, PySpark 4.3.0 + Delta 4.5.0, Java 21): `raw_ingest.py` reads the topic from the offsets after the highest stored one and does an insert-only MERGE on (partition, offset); `clean.py` parses, types, dedupes on `job_id`, and upserts into the cleaned table partitioned by `listed_date`. Pure transforms are in `transforms.py`, the MERGE helper in `lake.py`.
**Accomplished (verified):**
- 44 pytest tests pass (8 producer, 36 Spark: transforms, MERGE idempotence, raw ingest offsets).
- Full replay: 123,849 delivered, 0 failed; per-partition offsets sum to 123,849.
- Raw Delta = 123,849 rows; cleaned Delta = 123,849 rows, 13 `listed_date` partitions.
- Idempotence: re-running both jobs with no new data changed nothing. Replaying 1,000 postings a second time grew raw to 124,849 (immutable log) while cleaned stayed at 123,849.
- Cleaned table facts: 111,121 distinct `description_hash` (reposts exist), 7 empty descriptions, 6,322 rows flagged `is_tech_role` (a title-keyword heuristic), 35,564 rows with a usable annualized USD salary.
**Problems hit and fixes:**
- Docker was not visible in WSL: enabled Docker Desktop WSL integration.
- `kaggle` CLI failed on a missing `six` dependency: installed it and pinned it in `requirements-dev.txt`.
- A scratch file named `profile.py` shadowed the stdlib `profile` module and broke PySpark imports: deleted it.
- Spark 4 ANSI mode raised on casting `''` to a number: switched to `try_cast`.
- The salary logic dropped about 6,300 postings that only have `med_salary` (found by checking why salary coverage looked low, not by a test): added failing tests, then used the range if present, else `med_salary`. Coverage went from 29,328 to 35,564 rows; the re-run updated rows in place.
**Metrics / results:** see the Metrics table. Dataset caveats: all industries (tech is about 5%), and listings span only 2024-03-24 to 2024-04-20 on 13 distinct dates, so results are a snapshot by role/company/skill, not a trend over time. Salary is plausible-range USD only (10k-1M per year after annualizing; hourly x2080).
**Remaining / next step:** add Airflow to Compose, DAG (ingest -> transform -> load -> quality checks) with retries and idempotent loads, Snowflake trial account and load. Note: the raw layer is currently a batch read of the topic, not Structured Streaming; decide whether to claim "streaming" only after that is settled. Data-quality tests and the "pass rate" metric do not exist yet.

### 2026-12-15 (later): so far - Airflow, DAG, quality gate
**What we did:** Added Airflow to Compose, wrote the pipeline DAG and a data-quality gate, ran it end to end through the scheduler. Snowflake load (3.4/3.5) not started: it needs a Snowflake trial account.
**How we did it:**
- Airflow 3.4.1, LocalExecutor (the official file uses Celery + Redis; Redis is outside the section 4 table). Custom image (`airflow/Dockerfile`): official image + JRE + pinned requirements under Airflow's constraints; repo mounted at `/opt/project` so tasks run the same `spark/` modules as the host. Metadata in a separate `airflow` database in the existing Postgres.
- `spark/quality.py`: 9 checks (8 `error`, 1 `warn`) computed in one Spark pass; pass/fail rules are pure Python and unit-tested. Results are upserted to a Delta table keyed on (run_id, check) so a retry cannot duplicate rows. A failing `error` check exits 1.
- `airflow/dags/skillpulse_pipeline.py`: raw_ingest >> clean >> quality_checks; `@daily`, `catchup=False`, `max_active_runs=1`, 3 retries with exponential backoff, 30 min timeout. Quality is a gate before any future warehouse load.
**Accomplished (verified):**
- 62 tests: 59 pass on the host (1 module skipped by design), 3 DAG-integrity tests pass inside the Airflow container.
- DAG run from an empty lake went green through the scheduler (~2 min); a second run left raw=123,849 and cleaned=123,849 unchanged; quality pass rate 9/9 both times.
- Negative test: pointing the quality job at a deliberately corrupted copy (null and duplicate job_id) failed 3 checks and exited 1.
- A real failure exercised the retries: a task failed, was retried with backoff, then marked failed with downstream tasks `upstream_failed`, so nothing ran on bad input.
**Problems hit and fixes:**
- bug found: the Kafka volume was mounted at `/var/lib/kafka/data` but the image logs to `/tmp/kraft-combined-logs`, so the volume held nothing and `docker compose down` deleted the topic. Fixed with `KAFKA_LOG_DIRS`; verified the offsets (123,849) survive a forced container recreate. Because the raw table stores Kafka offsets, the lake had to be reset and rebuilt after the topic was lost: the raw layer is tied to the life of its topic.
- `delta-spark` caps `importlib_metadata` below Airflow's pin: installed with `--no-deps` and import-checked at build.
- Constraints file was for Python 3.12 but the image runs 3.13: the Dockerfile now derives the version.
- Containers run as host uid 1000, image owns files as 50000: the Spark jar cache directory is world-writable.
- Java had an empty trust store (base image lacks `which`, so Debian skipped building it; `debianutils` installs it only as `which.debianutils`): symlinked it, and the build now fails if the store is empty.
- The repo's `airflow/` folder shadows the `airflow` package on the host, so the DAG test skip-guard now checks `airflow.dag_processing.dagbag`.
**Metrics / results:** see the Metrics table (pipeline run time, quality pass rate).
**Remaining / next step:** 3.4 load cleaned data to Snowflake (needs the Snowflake trial account details in `.env`), 3.5 idempotent load via staging table + MERGE, prove with two DAG runs. Quality pass rate so far covers only the checks implemented; it has not been run against a known-bad load in the DAG itself (only via the standalone negative test).

### 2026-12-16: finished - Snowflake load
**What we did:** Set up Snowflake, wrote the load, added it to the DAG after the quality gate, proved it idempotent and checked it against the Delta source.
**How we did it:**
- Snowflake trial (started 2026-12-16, 30 days, so it ends about 2027-01-15): `docs/snowflake_setup.sql` creates an XSMALL warehouse (auto-suspend 60s) with a 25-credit resource monitor, database `SKILLPULSE` with `STAGING`/`RAW`/`ANALYTICS` schemas, and a least-privilege `SKILLPULSE_ROLE` plus a service user `SKILLPULSE_SVC` that logs in with an RSA key pair (the private key lives in `~/.snowflake/`, outside the repo, and is mounted read-only into Airflow). A scheduled job cannot answer an MFA prompt, which is why it is not a password.
- `spark/snowflake_load.py`: Spark writes Parquet, `PUT` to an internal stage, `COPY INTO` a per-run transient staging table, row-count check against the source, `MERGE` into `RAW.POSTINGS` on `job_id`, then control totals (rows, sum of views, min/max `listed_at`) compared with the Delta table. A mismatch fails the task. The SQL generation (type mapping, DDL, MERGE) is pure string logic with unit tests.
**Accomplished (verified):**
- 74 tests pass on the host (1 module skipped by design), 4 DAG-integrity tests pass in the Airflow container.
- First load: 123,849 inserted. Second load: 0 inserted, 123,849 updated, table unchanged (123,849 rows, 123,849 distinct `job_id`).
- Aggregates match between Delta and Snowflake: counts, tech and remote flags, both salary sums, description lengths, views, distinct content hashes, min/max timestamps.
- The full four-task DAG (raw_ingest, clean, quality_checks, load_snowflake) ran green through the scheduler in about 2.5 minutes.
**Problems hit and fixes:**
- Every `listed_at` in Snowflake was 7 hours early. The account's session time zone is America/Los_Angeles and the Parquet instants were loaded as LA wall-clock time. Row counts and most totals still matched, so it was only found by comparing timestamps directly. Fixed by pinning the connection to `TIMEZONE=UTC`; a re-run corrected the rows in place via the MERGE. The load now compares min/max timestamps with the source on every run, so this class of bug fails the job. Anything else that connects to Snowflake (dbt, the API) must also use UTC.
- The Snowsight Run button runs only the statement under the cursor; the setup script needed "Run all".
**Metrics / results:** see the Metrics table. Quality pass rate is still 9/9 on every run.
**Remaining / next step:** dbt dimensional models (`fact_postings`, `dim_skill`, `dim_company`, `dim_role`) in `ANALYTICS` with tests; FastAPI trend endpoints with rate limiting; record API p95; README architecture diagram. Open issue for Phase 2: the Snowflake trial ends about 2027-01-15, before the agent/MCP work over the warehouse; decide then whether to upgrade or serve from elsewhere. `dim_skill` will need the Phase 2 LLM extraction; the dataset's own skill tags are only about 35 coarse categories, so can use those as a placeholder and must say so.

### 2026-12-16 (later): - dbt models, trend API, Phase 1 wrap-up
**What we did:** Built the dbt dimensional models and tests on Snowflake, added dbt to the Airflow DAG, wrote the FastAPI trend API with caching and rate limiting, measured latency, and wrote the README.
**How we did it:**
- dbt 1.12 (Snowflake adapter) with key-pair auth and a UTC session hook. Models: staging views, `int_posting_roles`, marts `fact_postings`, `dim_company`, `dim_role`, `dim_job_function`, `bridge_posting_job_function`, plus three aggregates for the API. Role families come from title regex rules held in a seed (`role_family_rules`), checked by a 34-title golden-set test.
- The dataset's "skills" are LinkedIn's 35 job-function categories, not skills, so the dimension is named `dim_job_function`. A real `dim_skill` waits for Phase 2.
- Airflow: `dbt_build` after `load_snowflake` in the daily DAG; a separate manual DAG loads the seeds. dbt runs from its own virtualenv in the image because dbt-core needs `pathspec<1.1`, which conflicts with Airflow's constraints.
- API (`api/`): repository layer over the marts, TTL cache (5 min), token-bucket rate limiter (written here, per client IP, `/health` exempt), role slugs in URLs (role names contain slashes), pydantic response models. Tests use an in-memory fake repository and a fake clock.
**Accomplished (verified):**
- Full 5-task DAG (raw_ingest, clean, quality_checks, load_snowflake, dbt_build) green through the scheduler in about 3.5 min; the reference-data DAG also green.
- 92 host pytest tests, 6 DAG tests in the container, 28 of 29 dbt tests pass (the 29th is an intentional warning).
- API live against Snowflake: endpoints, 404 for unknown roles, 422 for bad limits, verified by hand and by load test.
- Phase 1 "done means": stream to Snowflake tables to an API endpoint works; data-quality tests pass; README with architecture diagram written; first metrics recorded.
**Problems hit and fixes:**
- dbt tests caught a real defect: 2 postings had a `company_id` but no name, so `dim_company` dropped them and the fact table pointed at a missing row. Fixed (such ids stay as 'Unnamed').
- Spot-checking real output found rule weaknesses the golden set missed ("Inside Sales Representative - Software As Service" filed under Software Engineering; "Azure Data Architect" under Other). Added the cases to the golden set first (3 failed), then fixed the rules.
- `pkill -f` and `ps | grep` matched the invoking shell's own command line and killed it twice; switched to PID files.
- dbt 1.12 deprecation: generic test arguments must be nested under `arguments`.
**Metrics / results:** see the Metrics table. Uncached API p95 (1.5 s) is dominated by Snowflake query time and warehouse wake-up; the cache is what makes the normal path fast. The load generator ran on the same machine as the API.
**Remaining / next step:** Phase 2. (Done 2026-12-16: `ALTER USER SKILLPULSE_SVC SET TIMEZONE = 'UTC'` run and verified in Snowsight; the code also forces UTC per session.) Before that: commit the work and decide what happens to the Snowflake trial (ends about 2027-01-15). No Dockerfile or CI for the API yet (Phase 3). The role rules are heuristics: 44% of postings are 'Other'.

### Phase 1 complete: 2026-12-16
**Summary of how it was built:** A replayed Kafka stream feeds a PySpark job that writes an immutable raw Delta layer and a typed, deduplicated, date-partitioned cleaned Delta layer. A quality gate guards the load into Snowflake; dbt models a star schema there, and a FastAPI service serves aggregates with caching and rate limiting. One Airflow DAG runs it daily with retries, and every step is idempotent.
**What was accomplished:** The whole "done means" list: end-to-end run from stream to Snowflake to API, passing data-quality tests, README with architecture diagram, first metrics.
**Metrics:** 123,849 postings through one run in about 3.5 min; 37/38 quality checks pass (all 36 gating); API p95 34 ms cached, 1.5 s uncached.
**Known gaps / not done:** Not claimed: "real-time streaming" (the Spark side reads Kafka in batches, not Structured Streaming); Spark runs in local mode only; no real skills yet (the dataset's tags are job functions); role families are keyword heuristics; the API has no container image or CI yet; the Snowflake trial expires about 2027-01-15; the dataset covers only 13 listing days, so there is no time trend.
**LinkedIn post draft for this phase:**
> On December 15 I started building SkillPulse, a job-market intelligence platform. Phase 1 is done: a 124k-posting dataset is replayed through Kafka, processed by PySpark into a Delta Lake, loaded into Snowflake behind a data-quality gate, modeled with dbt, and served by a FastAPI trend API. One Airflow DAG runs it end to end in about 3.5 minutes, and re-running it changes nothing.
> What I measured: 37 of 38 data-quality checks pass (the one warning is a real issue in the source data), and the API's p95 is 34 ms cached and 1.5 s when every request hits Snowflake.
> What went wrong along the way, because that is where I learned the most: a time-zone setting silently shifted every timestamp by 7 hours (row counts still matched, so only a timestamp check caught it), and my Kafka volume was mounted in the wrong place, so a container restart deleted the topic.
> Next up: LLM skill extraction, measured against 200 postings I label by hand. Repo to follow.

---

## Phase 2: AI layer

### Remaining to do
- [ ] Extraction prompt and schema (structured output)
- [ ] Hand-label ~200 postings
- [ ] Measure extraction accuracy, precision and recall; write the failure analysis
- [ ] Elasticsearch index and vector store
- [ ] LangGraph agent and MCP server over the warehouse
- [ ] RAGAS eval suite (Hit@10, MRR, answer quality), cost and latency tracking
- [ ] Simple chat UI

### Session log

---

## Phase 3: Platform

### Remaining to do
- [ ] React/Node dashboard (thin)
- [ ] Dockerize all services
- [ ] Terraform for cloud resources
- [ ] Kubernetes deployment
- [ ] GitHub Actions CI/CD with pytest
- [ ] OpenTelemetry, Prometheus, Grafana dashboard
- [ ] Live demo URL, demo video, final README with metrics table

### Session log

---

## Session entry template

```
### YYYY-MM-DD: <short title>
**What we did:**
**How we did it:** (approach, key commands, files and tools used, and why)
**Accomplished (verified):**
**Problems hit and fixes:**
**Metrics / results:**
**Remaining / next step:**
```

## Phase completion template

```
### Phase N complete: YYYY-MM-DD
**Summary of how it was built:**
**What was accomplished:**
**Metrics:**
**Known gaps / not done:**
**LinkedIn post draft for this phase:**
```
