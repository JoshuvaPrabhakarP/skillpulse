# SkillPulse: Progress Log

> Update this file at the end of every work session. Be factual. Record only what was actually built and verified.

**Started:** 2026-12-15
**Current phase:** Phases 1-3 complete (Phase 2 with a caveat: the extraction answer key is model-reviewed, not hand-labeled); Phase 4 stretch started (LoRA fine-tune done and measured)
**Overall status:** 3 of 3 core phases complete

## Dashboard

| Phase | Status | Started | Finished | Delivered |
|---|---|---|---|---|
| 1. Data pipeline MVP | Complete | 2026-12-15 | 2026-12-16 | Kafka (producer, partitioning, idempotent delivery), PySpark, Delta Lake, Parquet, partitioning, lakehouse raw/cleaned layout, Airflow, retries and idempotency, Snowflake, dbt, dimensional modeling, data-quality validation, ELT, REST API design |
| 2. AI layer | Complete (caveat: model-reviewed answer key) | 2026-12-16 | 2026-12-17 | LLM APIs, structured extraction, document processing, context engineering, agentic workflows (LangGraph), MCP, vector databases (pgvector), Elasticsearch, FastAPI serving, LLM evaluation (retrieval, agent, extraction). Describe extraction results as agreement with a reviewer model, not hand-labeled accuracy |
| 3. Platform | Built and live (no demo video, by choice) | 2026-12-16 | 2026-12-17 | Docker, Kubernetes (GKE), Terraform, GitHub Actions CI, automated and system testing, observability (Prometheus, Grafana, OpenTelemetry, Tempo). Not claimed: React, Node.js, continuous delivery |
| 4. Stretch (optional) | In progress: LoRA done | 2026-12-17 | | LoRA fine-tuning of an open model, training-data generation, dedicated-endpoint serving, fine-tune evaluation (result: 69.4% F1, below the 78.6% API model). Not built: Modal, Temporal, Datadog |

## Metrics (fill in as measured)

| Metric | Value | Date measured |
|---|---|---|
| Producer replay throughput (local, unthrottled) | 123,849 postings in 12.2s (~10,100 msg/s) | 2026-12-15 |
| Raw ingest Kafka -> Delta (full topic, local[*]) | 123,849 rows in ~18s | 2026-12-15 |
| Raw -> cleaned Delta (full table, local[*]) | 123,849 rows in ~27-34s | 2026-12-15 |
| Full pipeline DAG run, Airflow, from an empty lake (raw_ingest -> clean -> quality) | ~2 min wall, 123,849 postings | 2026-12-15 |
| Snowflake load (Parquet -> PUT -> COPY -> MERGE), 123,849 rows | ~41-46s | 2026-12-16 |
| Postings processed (end-to-end Airflow run, Kafka to dbt marts incl. skill extraction) | 123,849 in ~7 min (3.5 min before skill extraction was added); data spans 13 listing days (avg 9,527/day, peak 33,721) | 2026-12-16 |
| Data-quality checks | 47 of 48 pass (9 Spark + 39 dbt); all 46 error-level checks pass; the 1 warning is 7,990 orphan job-function tag rows in the source data | 2026-12-16 |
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
- [x] Docker Compose: Kafka, Postgres (Airflow added later, when the DAG exists)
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

### 2026-12-15: Foundations and the lake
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
**Remaining / next step:** add Airflow to Compose, DAG (ingest -> transform -> load -> quality checks) with retries and idempotent loads, Snowflake trial account and load. Note: the raw layer is currently a batch read of the topic, not Structured Streaming; decide whether to call it streaming only after that is settled. Data-quality tests and the "pass rate" metric do not exist yet.

### 2026-12-15 (later): Airflow, DAG, quality gate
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
- Early bug found: the Kafka volume was mounted at `/var/lib/kafka/data` but the image logs to `/tmp/kraft-combined-logs`, so the volume held nothing and `docker compose down` deleted the topic. Fixed with `KAFKA_LOG_DIRS`; verified the offsets (123,849) survive a forced container recreate. Because the raw table stores Kafka offsets, the lake had to be reset and rebuilt after the topic was lost: the raw layer is tied to the life of its topic.
- `delta-spark` caps `importlib_metadata` below Airflow's pin: installed with `--no-deps` and import-checked at build.
- Constraints file was for Python 3.12 but the image runs 3.13: the Dockerfile now derives the version.
- Containers run as host uid 1000, image owns files as 50000: the Spark jar cache directory is world-writable.
- Java had an empty trust store (base image lacks `which`, so Debian skipped building it; `debianutils` installs it only as `which.debianutils`): symlinked it, and the build now fails if the store is empty.
- The repo's `airflow/` folder shadows the `airflow` package on the host, so the DAG test skip-guard now checks `airflow.dag_processing.dagbag`.
**Metrics / results:** see the Metrics table (pipeline run time, quality pass rate).
**Remaining / next step:** 3.4 load cleaned data to Snowflake (needs the Snowflake trial account details in `.env`), 3.5 idempotent load via staging table + MERGE, prove with two DAG runs. Quality pass rate so far covers only the checks implemented; it has not been run against a known-bad load in the DAG itself (only via the standalone negative test).

### 2026-12-16: Snowflake load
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
**Remaining / next step:** dbt dimensional models (`fact_postings`, `dim_skill`, `dim_company`, `dim_role`) in `ANALYTICS` with tests; FastAPI trend endpoints with rate limiting; record API p95; README architecture diagram. Open issue for Phase 2: the Snowflake trial ends about 2027-01-15, before the agent/MCP work over the warehouse; decide then whether to upgrade or serve from elsewhere. `dim_skill` will need the Phase 2 LLM extraction; the dataset's own skill tags are only about 35 coarse categories, so the first models use those as a placeholder and must say so.

### 2026-12-16 (later): dbt models, trend API, Phase 1 wrap-up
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
- [x] Extraction prompt and schema (structured output): built and unit-tested, not yet run against a real model
- [x] Label ~200 postings: drafted by Step-5, reviewed by Kimi K3.1 Pro (7 postings by hand); NOT hand-labeled as the brief planned
- [x] Measure extraction accuracy, precision and recall; write the failure analysis (`docs/failure_analysis.md` section 4)
- [x] Elasticsearch index and vector store (Elasticsearch 9.2 for text search; pgvector with local bge-small embeddings for meaning search)
- [x] LangGraph agent and MCP server over the warehouse and the search index
- [x] RAGAS eval suite (retrieval Hit@10 / MRR, agent correctness and RAGAS faithfulness), cost and latency tracking
- [x] Simple chat UI
- [x] Explorer page (interim version on baseline skills): role + salary filter, matching postings and the skills they name side by side; will switch to LLM-extracted skills

### Session log

### 2026-12-16 (Phase 2, step 5.1): evaluation sample and labeling tool
**What we did:** Started Phase 2 with the ground truth that everything else is measured against: a reproducible stratified sample of 200 postings and a local tool to label them by hand.
**How we did it:**
- `eval/sampling.py`: pulls a candidate pool from Snowflake (non-repost postings with a 600-8000 character description), then picks per role family with a seeded hash: 8 tech families x 14, 7 non-tech families x 6, 'Other' 46 (112 tech, 88 non-tech: the product focuses on tech, but the extractor must also work on the other 90% of postings). 50 dev postings (to tune the prompt) and 150 test postings (not looked at until the final measurement), split with the largest-remainder method so every family appears in both.
- `eval/labels.py` and `eval/label_app.py`: label schema (skills list, role family from the 16 families, optional salary stated in the text), validation, and an append-only JSONL store (latest label wins, history kept, fsync on every save). The tool is blind: it never shows the rule-based role family or any model output, so labels cannot be anchored by what they will grade. Dev postings are served first.
- `docs/labeling_guidelines.md`: what counts as a skill (hard, named, learnable things; no soft skills, degrees or generic duties), naming rules (shortest common name, no versions, split lists), role family and salary rules.
**Accomplished (verified):**
- 23 new tests pass (sampling quotas, reproducibility, split balance, label validation, store resume and corrections, app endpoints including "does not leak the heuristic family").
- Real sample written: 200 unique postings, 50 dev / 150 test, median description 3,241 characters; the labeling app serves the first dev posting with no rule-based family in the response.
**Problems hit and fixes:**
- The split tie-break depended on input order, so the same sample could split differently; found by the reproducibility test, fixed by tying to a fixed family order.
**Metrics / results:** none yet (nothing is labeled).
**Remaining / next step:** Labeling is my job: run `.venv/bin/uvicorn eval.label_app:app --port 8100`, open http://localhost:8100, label the 50 dev postings first. Then: extraction schema and prompt (5.3), rule-based keyword baseline, measurement on the test set (5.4). Open decision: which LLM provider and API key/budget to use.

### 2026-12-16 (Phase 2, step 5.1b): labeling tool revised after first use
**What we did:** Tried the labeling tool on real postings and fixed what the first use exposed.
**How we did it / decisions:**
- First labels had empty skills: the tool is a blank answer key by design, but that was not clear. Added select-text-to-add (Alt+A), a live yearly-equivalent salary preview and sensible number steps.
- Typing every skill was slow, so added a "Suggest skills" button (Alt+S) backed by `extraction/baseline.py`, a precision-first keyword dictionary (about 200 skills with aliases; ambiguous words such as Go, R, Spark, Swift and the verb "excel" are deliberately not matched; longest match wins, so SQL is not reported inside SQL Server). It doubles as the baseline the LLM extractor must beat.
- Decision (anchoring): suggestions are offered on the 50 dev postings only. The 150 test postings stay blind because they produce the headline accuracy number; a suggestion-filled answer key would inflate whichever extractor resembles the suggestions. Each label stores `assisted`, so results can be reported on blind-only labels. `LABEL_ASSIST_SPLITS=dev,test` switches test assistance on explicitly.
- Skills longer than 60 characters or 6 words are rejected (a pasted sentence is not a skill).
**Accomplished (verified):**
- 47 tests across the eval package, the labeling app and the baseline pass; the page JavaScript was syntax-checked and its logic exercised against a stubbed page (suggest, de-duplication, blind postings, assisted flag).
- On the 50 dev postings the baseline suggests 3.2 skills on average and finds none in 11 of them; per family it is strong on tech (Data Engineering 9.6, ML/AI 8.1) and weak on non-tech (Retail 0.2, Sales 0.3), which is where an LLM should add the most.
**Problems hit and fixed:**
- My first JavaScript edit mangled newline escapes (Python string escaping) and would have broken the page in the browser; the tests did not catch it, a Node syntax check did.
- Two empty-skill label files were set aside (`data/eval/labels.empty-skills*.bak.jsonl`, not deleted).
**Remaining / next step:** I label the 50 dev postings (suggestions available) and then the 150 test postings (blind). Open decisions: which LLM provider and API key; the explorer page (role + salary filter, postings list and extracted skills side by side) is now on the Phase 2 list.

### 2026-12-16 (Phase 2): skills per posting and the explorer
**What we did:** Built the explorer I specified (enter a job role and a salary range, see the matching postings and the skills they name, side by side) on top of the baseline dictionary extractor, so the product exists end to end before the LLM extractor does.
**How we did it:**
- `extraction/extract_skills.py` runs the baseline over all 123,842 postings (process pool, 2.6 min) and replaces its rows in `RAW.POSTING_SKILLS` inside one transaction (`extractor = 'baseline_v1'`), so a rerun or retry never duplicates; an LLM extractor will write the same table under its own name. It is now a DAG task between `load_snowflake` and `dbt_build`.
- dbt: `stg_posting_skills` (reads one extractor, chosen by `var('skill_extractor')`), a real `dim_skill`, `bridge_posting_skill`, `title` and the posting URL added to `fact_postings`.
- API: `GET /explore` (title words, yearly salary range, skill filters, limit) builds its WHERE clause with bound parameters only (role words are reduced to a safe alphabet first) and returns the matching postings plus the skills they name most. `GET /explorer` is the page: DOM-safe rendering (no innerHTML), click a skill in either panel to filter, debounced search, clear messages for 429/422/empty.
**Accomplished (verified):**
- Live against Snowflake: "data engineer" at 100-160k returns 141 postings and shows Python and SQL in 62% of them; adding an Airflow filter narrows to 61 postings and moves Snowflake and Kafka up; nurse postings surface BLS, CPR and ACLS; a SQL-injection attempt returns nothing and harms nothing. Cold query about 4.8 s (warehouse wake-up), uncached 0.6-1.8 s, cached about 3 ms.
- Baseline coverage: 156,104 skill rows, 163 distinct skills, at least one skill in 61,872 postings (50%).
- 159 pytest tests pass (plus 6 DAG tests in the container); dbt is 14 models and 39 tests (38 pass, 1 intentional warning).
**Problems hit and fixes:**
- Using the explorer on real data exposed two issues the earlier tests had missed. (1) Salary ranges like $13,824 to $831,891 (263 postings, 0.7%) topped the "highest pay first" list; a failing dbt test was written first (263 rows), then the staging model drops any range wider than 3x. (2) Matching every word of "data engineer" anywhere in the title ranked "Staff Software Engineer (Data...)" next to real data engineers; titles containing the whole phrase now rank first.
- Airflow had silently stopped seeing DAG changes: restoring files with `git stash` after the history rewrite deleted and recreated `airflow/dags`, so the running containers were bound to the old, deleted folder (queued runs never started, and a plain `docker compose restart` failed with a mount error). Fix: `docker compose up -d --force-recreate` the Airflow services after anything that recreates mounted folders. Verified by a full six-task run (7 min 2 s, all green).
- The baseline suggests only skills it already knows (for example "black box and automation testing" does not match "black box testing"); this is the gap the LLM extractor is meant to close.
**Metrics / results:** explorer latency numbers above; no extraction accuracy yet (needs the labels).
**Remaining / next step:** user labels the 50 dev postings; LLM provider and API key still undecided; then the LLM extractor, measured against the labels and against this baseline; Elasticsearch for the search side of the explorer.

### 2026-12-16 (Phase 2, step 5.3 groundwork): LLM client, extractor and accuracy metrics
**What we did:** Chose the LLM provider and built, test-first and against fakes (so nothing was spent), everything needed to run and score an LLM extractor the moment the API key and the labels exist.
**Decision:** Together AI. The brief only says "LLM API"; Together serves open models (DeepSeek, GLM, MiniMax, Kimi) behind an OpenAI-compatible API with JSON mode, tool calling and an embedding model, and I already have credits (about $15). Rough cost at DeepSeek V4.1 Flash prices ($0.24 in / $0.96 out per million tokens): 200 labeled postings about $0.07, a three-model bake-off on the dev set under $1, the roughly 8,700 tech-family postings about $4-5; all 124k postings would be about $45, so the LLM runs on tech postings only and the dictionary covers the rest.
**How we did it:**
- `extraction/llm_client.py`: thin httpx client (no SDK): retries 429/5xx with backoff and Retry-After, never retries 4xx, refuses a model with no known price, stops before the call that would exceed a hard budget (`BudgetExceeded`), and logs tokens, cost and latency of every call to `data/eval/runs/llm_calls.jsonl` (the cost and latency tracking the brief asks for). The API key never appears in an error message.
- `extraction/schema.py` (shared with the labeling tool, so a model is held to the same rules as a human): JSON-schema response format, tolerant JSON extraction (fences, `<think>` blocks, chatter), skill cleaning, salary validation; invalid families and salaries are flagged, not invented.
- `extraction/extractor.py`: system prompt that mirrors the labeling guidelines; one repair attempt on bad JSON, then a recorded failure (never a silent skip); the budget error is never swallowed.
- `eval/metrics.py`: micro precision/recall/F1 and per-posting F1 for skills (spellings of one skill compare equal: k8s = Kubernetes), role-family accuracy, salary presence and value accuracy on yearly equivalents within 1%, failure rate, split tech / non-tech. Failed extractions count as empty predictions, so a model cannot look good by failing on hard postings.
- `eval/run_eval.py`: runs the baseline or an LLM over the labeled postings of a split, resumable (appends each prediction and skips finished ones), optional `--blind-only` to score only labels made without suggestions; `extraction/list_models.py` lists chat models and prices from my account.
**Accomplished (verified):**
- 41 new tests (client, schema, extractor, metrics, runner) plus the labeling-tool changes; the full suite passes with no regressions.
- The baseline path ran end to end through the real command line against throwaway labels.
**Problems hit and fixed:**
- My first saved label had no skills and the wrong family (an Applied AI posting filed as Data Engineering), and finished postings were hidden, so it could not be reopened; it would have skewed the dev metrics. Added a "Review labeled" dropdown that reopens any saved posting.
**Remaining / next step:** I put `TOGETHER_API_KEY` in `.env` and label the dev postings. Then: list models and prices, bake-off of 2-3 models on the dev set (cost vs accuracy), pick one, run on the 150 test postings, write the failure analysis. After that: Elasticsearch, pgvector, MCP server, LangGraph agent, RAGAS, chat UI.

### 2026-12-16 (Phase 2): Elasticsearch search serving the explorer; the embedding provider problem
**What we did:** Put all postings in Elasticsearch, moved the explorer onto it, and prepared pgvector for meaning-based search.
**How we did it:**
- Compose: Elasticsearch 9.2 (single node, 1 GB heap, bound to localhost, security off for development) and the Postgres image swapped to `pgvector/pgvector:pg16` (same Postgres 16 data format; existing data and the Airflow database came through untouched).
- `search/es.py` + `search/index_postings.py`: index mapping, a query builder that never uses `query_string` (user text is reduced to a safe alphabet and only goes into `match`/`multi_match`), NDJSON bulk loading over plain httpx, result mapping. All 123,849 postings indexed in 65 s; the document id is the job_id, so re-indexing overwrites.
- Two search modes: a job-role search (every word must be in the title, whole phrase ranked higher) used by the explorer, and a free-text BM25 search over title and description (any word may match; found while wiring the searcher that the strict mode would match almost nothing for natural-language queries, so it was fixed test-first).
- API: `ServingRepository` sends explorer searches to Elasticsearch and keeps the curated aggregates in Snowflake; an Elasticsearch outage is a clean 503; `SEARCH_BACKEND=snowflake` keeps the SQL path as a fallback.
**Accomplished (verified):**
- Explorer queries now take 16-80 ms instead of 1-5 s, and no longer wake the Snowflake warehouse (which also removes the trial-expiry risk for this feature). Relevance improved: a "data engineer" search now leads with postings titled Data Engineer. Match counts agree with the SQL version (differences come from whole-word matching versus substring matching).
- Pointing the API at a dead Elasticsearch gives a 503 in 22 ms while the Snowflake-backed endpoints keep working.
- Full test suite passes.
**Problems hit and fixed:**
- The first live comparison hit my already-running explorer on port 8000 (old code), not the new test server, which had failed to bind; the identical counts and slow times gave it away. Tests now run on a different port.
- No embedding model on the Together account is serverless: `BAAI/bge-base-en-v1.5` and every other candidate returns "non-serverless" (dedicated endpoint, billed by the hour). Not used, to protect the credit balance.
**Remaining / next step:** Decision needed on where embeddings come from (local model via an added library, a paid dedicated endpoint, or skipping vectors). The vector store, embedding job, hybrid ranking (reciprocal rank fusion) and retrieval metrics are already written and tested with fakes; only the embedding source is open. Then: retrieval evaluation (Hit@10, MRR), MCP server, LangGraph agent, RAGAS, chat UI.

### 2026-12-16 (Phase 2): vectors, retrieval eval, MCP server, agent, agent eval, chat page
**What we did:** Finished everything in Phase 2 that does not depend on the hand-labeled data: meaning-based search, its evaluation, an MCP server, a LangGraph agent, an agent evaluation, and a chat page. Skill extraction accuracy (the core of the phase) is NOT done: it needs the 200 labels.
**How we did it:**
- Embeddings: no Together model is serverless for embeddings (all "non-serverless", billed by the hour), so embeddings run locally with fastembed (`BAAI/bge-small-en-v1.5`, 384 dimensions, title plus the first 800 characters) into pgvector in the existing Postgres. All 111,121 non-repost postings embedded in 52 minutes at about 36 per second, at no cost.
- Retrieval eval: for each of the 200 sampled postings an LLM wrote a realistic search (queries naming the title or the company are rejected); keyword, vector and hybrid (reciprocal rank fusion) were scored on whether the source posting is in the top 10. Keyword weight 0.3 chosen on queries 1-100, headline numbers on 101-200.
- MCP server (`agent/mcp_server.py`, MCP SDK v2): `search_postings`, `list_role_families`, `top_companies` (and `semantic_search` when a searcher is supplied), with result caps; tools return ready-to-quote percentages.
- Agent (`agent/graph.py`, LangGraph): model decides, tools run over MCP/stdio, model answers; bounded tool rounds, tool errors and bad arguments go back to the model instead of crashing, usage/cost/latency summed. The prompt forbids invented numbers and comparisons against data it did not retrieve.
- Agent evaluation (`eval/agent_eval.py`): 19 questions with expected answers computed from the data, plus RAGAS faithfulness judged by a different model family.
- Chat page (`/chat`, `POST /ask`): its own rate limit (6 a minute), a spending cap, the tool lookups shown under every answer, no HTML injection. The MCP connection lives in one dedicated owner task.
**Accomplished (verified):**
- Retrieval, 100 held-out queries, Hit@10 / MRR@10: keyword 23% / 0.110, vector 29% / 0.152, hybrid 30% / 0.143. The strict metric understates quality (misses are mostly near-duplicate postings); a posting with the same title appears in the top 10 for 25% (keyword) vs 38% (vector, hybrid).
- Agent, 19 questions: correctness 0.95, RAGAS faithfulness 0.82 (judged on 18), right tool 19/19, latency p50 3.1 s / p95 9.2 s, 3.9 cents.
- 275 pytest tests pass. Live: `/ask` answered a real question through MCP over stdio in 5 s the first time, about 2-3 s after.
- Written up in `docs/failure_analysis.md`.
**Problems hit and fixes:**
- Together listed prices for 78 chat models but only 23 are actually serverless; the cost guard now treats a $0 price as unknown, and `data/eval/serverless_models.json` records the probed list.
- My first API key went into `.env.example` (which is committed) instead of `.env`; caught before any commit, moved to `.env`.
- Reasoning models hid their answer inside the token limit: 600 wasted attempts (8 cents) before a circuit breaker was added.
- The agent invented a comparison baseline (AWS "more than the general market" when its own numbers said otherwise); tools returned fractions that the model converted to percentages; one answer mixed data with an opinion the data cannot support. All in the failure analysis.
- The second `/ask` request returned 500 (MCP connection opened in the first request's task); fixed with an owner task, with a regression test.
- Equal-weight hybrid fusion was worse than vector alone.
**Metrics / results:** see above and the Metrics table in the README.
**Remaining / next step:** (1) I label the 50 dev and 150 test postings; (2) then: bake-off of 2-3 serverless models on the dev set (DeepSeek V4.1 Flash 1214, GLM 5.3 Flash, MiniMax M3.1 Flash, Qwen3.5 9B are candidates), the winner on the test set against the dictionary baseline, and the extraction failure analysis; (3) rerun the agent's skill answers on LLM-extracted skills for tech postings. Phase 2 is complete only after (2). Judge spend for RAGAS is not in the tracked-cost log: check the Together balance.

### 2026-12-16 (Phase 2, labeling): switched to review mode
**What we did:** Replaced write-from-scratch labeling with review of a model's draft, after the first hands-on use showed that typing every skill was the wrong job (the dictionary suggested one skill, "CPR", for a physical therapist posting, and the first labels were saved empty).
**How we did it / decisions:**
- `eval/make_drafts.py`: a model drafts skills, role family and salary for all 200 sampled postings, using the same extraction prompt and validation as the real extractor. Draft model: `stepfun-ai/Step-5`, chosen after trying three families on the same postings (Step-5, Reflection Beam, Kimi K3.1 Pro): all three gave sensible drafts, Step-5 was the most inclusive (easier to prune than to extend) and the cheapest (about a tenth of a cent each). It is from a family that is not among the models to be scored. 200 of 200 drafts parsed, 14.5 skills on average, $0.26.
- Labeling tool rebuilt (`eval/label_app.py`, `eval/label.html`): skills are removable chips (x to remove, type and Enter to add, Alt+A for a selection), the family and salary are pre-selected, and an earlier saved label can be reopened from a dropdown. Every label saved from a draft records `assisted`, `draft_model` and `edited` (whether the human changed skills, family or salary).
- Anchoring is the cost of this method, so: the draft model is refused by `eval.run_eval` (scoring it would grade it against its own errors), results will be described as scored against model-drafted, human-corrected labels, and the edited share is reported as a measure of how much the human disagreed with the draft.
**Accomplished (verified):** 14 labeling-app tests (including draft, edited and assisted bookkeeping) and a stubbed-browser run of the page logic pass; the real app serves the first posting with its draft.
**Remaining / next step:** I review the 200 drafts (about 2 hours). Then the bake-off on the dev labels with the serverless candidates other than Step-5, the winner on the test labels against the dictionary baseline, and the extraction failure analysis.

---

## Phase 3: Platform

### Remaining to do
- [x] Decision: no React/Node. The explorer (plain HTML served by FastAPI) was chosen as the final UI and tagged `explorer-v1`; React and Node are therefore not part of the project
- [~] Dockerize all services: API/agent/MCP image done (`Dockerfile`, 425 MB, compose profile `app`); Airflow already has its own image; Kafka, Postgres and Elasticsearch use official images
- [x] Terraform for cloud resources (GKE Autopilot, registry, static IP, node identity)
- [x] Kubernetes deployment (live on GKE, HTTPS, network policy)
- [x] GitHub Actions CI with pytest, dbt parse and an image smoke test (green on first run; CD comes with the deployment)
- [x] OpenTelemetry, Prometheus, Grafana dashboard (plus JSON logs and Tempo traces)
- [x] Live demo URL (`https://skillpulse.8.233.85.150.nip.io/explorer`) and final README with metrics table
- [-] Demo video: dropped by the owner's decision (2026-12-17); `docs/demo_script.md` stays as a walkthrough guide
- [x] Complete project documentation: `docs/PROJECT_DOCUMENTATION.md`

### Session log

### 2026-12-16 (Phase 3, steps 3.1-3.2): container image and CI
**What we did:** Started Phase 3 with the parts that need no cloud account: a container image for the API (which also carries the agent and its MCP server) and continuous integration. Decisions: deploy to Google Cloud (GKE); keep the explorer as the final UI and skip React/Node.
**How we did it:**
- `Dockerfile` (python:3.12-slim, non-root, healthcheck, 425 MB) with a separate `requirements-serve.txt` so tests, dbt, Spark and the embedding model stay out of the image. A compose service `api` (profile `app`, opt-in so it does not clash with a local uvicorn on port 8000) is wired to Elasticsearch and mounts the Snowflake key read-only.
- Verified in the container: `/health`, `/roles` (Snowflake through the mounted key), `/explore` (Elasticsearch), and `/ask` (agent, MCP server subprocess, Snowflake) answering in 6.9 s including startup.
- `.github/workflows/ci.yml`: job 1 installs everything, runs the 280 tests and `dbt parse`; job 2 builds the image, starts it and checks `/health` and the explorer page.
**Accomplished (verified):** CI is green on GitHub on the first real run (both jobs); the image runs end to end locally.
**Problems hit and fixed:**
- A fresh clone could not parse the dbt project: the `job_skills` seed comes from the git-ignored dataset download. CI creates an empty stand-in with the right header; the same is needed for anyone cloning without the dataset.
- The container could not write the LLM call log (no `data/` folder) and a logging error surfaced as an HTTP 500 after the paid model call had already succeeded. The log path is now configurable (`LLM_CALL_LOG`) and a failed log write is counted, not raised, so an answer is never lost to a log line (test-first). The deployed chat also needs a price table for its spending cap, so the default agent model's price is built in.
- First container test ran against an image built before an edit: rebuild after changes.
**Remaining / next step:** 3.3 Prometheus metrics and a Grafana dashboard (plus OpenTelemetry traces); 3.4 serve roles, companies and functions without Snowflake (its trial ends about 2027-01-15); 3.5 Terraform and a GKE deployment with a live URL (needs a GCP project and billing set up by me); 3.7 demo video and final README. Phase 2 stays open until the extraction labels are done and scored.

### 2026-12-16 (Phase 3, step 3.4): serving without the warehouse; Google Cloud ready
**What we did:** Made Elasticsearch answer every API endpoint, so a deployment needs no Snowflake (its trial ends about 2027-01-15, and a cloud deployment should not hold warehouse credentials). Also set up Google Cloud: free-trial account ($300 credit to 2027-03-17), project, billing linked, gcloud and Terraform installed, the four services (Kubernetes Engine, Compute, Artifact Registry, Secret Manager) enabled.
**How we did it:**
- Added fields to the index (`company_id`, `salary_mid_yearly`, `remote_allowed`, `job_functions`) and aggregation queries for the role overview (count, unique count, median salary, remote share), job-function counts and top companies. `build_default_repository()` picks the backend (`API_BACKEND=elasticsearch` default, `mixed`, or `snowflake`) and is shared by the API and the MCP server.
- Compared the Elasticsearch answers with the Snowflake ones: counts, unique counts and remote shares were identical for all 16 role families, and so were the top job functions and companies. The median salary was 1.3% off for one family (Sales) with Elasticsearch's default approximation; raising the approximation precision made all 16 medians exactly equal.
- Ran the container with no Snowflake variables at all: every endpoint worked, `/roles` took 98 ms (3.3 s cold from the warehouse), and the chat answered a two-tool question.
**Accomplished (verified):** the tests pass (`pytest`), the rebuilt image serves everything from Elasticsearch alone, and `gcloud` is authenticated against the project with billing enabled.
**Remaining / next step:** 3.5 Terraform and Kubernetes on GKE (cluster, registry, secrets, Elasticsearch, API, an indexing job that loads the postings, a public address); 3.3 Prometheus, Grafana and OpenTelemetry; 3.7 demo video. The pipeline (Kafka, Spark, Airflow, Snowflake, dbt) stays a local batch system; the cloud holds only the serving layer.

### 2026-12-17 (Phase 3, step 3.5, part 1): the deployment is written, tested and planned; nothing created yet
**What we did:** Wrote everything needed to run the serving layer on Google Cloud, and previewed it without creating anything.
**How we did it:**
- Terraform (`deploy/terraform`): a GKE Autopilot cluster, an Artifact Registry repository, a static global IP and the four Google services. `terraform validate` passes and `terraform plan` shows 7 resources to create, 0 to change or destroy.
- Kubernetes (`deploy/k8s`): Elasticsearch StatefulSet with a 10 GB disk, the API Deployment (non-root, probes, equal requests and limits, the model key from a Secret), HTTPS ingress with a Google-managed certificate for a nip.io name, and a network policy so only the API can reach Elasticsearch. Static tests check the wiring (selectors match pods, no inline secrets, JVM heap leaves room for off-heap memory, only the API is public).
- Scripts: `deploy/deploy.sh` (build, push, create the Secret from `.env`, apply), `deploy/load_data.sh` (copy the local index into the cluster through a port-forward, so no warehouse credentials enter the cloud), `deploy/teardown.sh` (removes the Kubernetes-created load balancer and disk first, then runs `terraform destroy`; a bare destroy would leave them behind).
- Behind Google's load balancer every visitor would look like the same address to the rate limiter; the client address is now taken from the trusted end of `X-Forwarded-For` (two hops), so a forged header cannot choose the address (test-first).
**Accomplished (verified):** manifests and the client-address logic pass their tests; `terraform plan` is clean.
**Remaining / next step:** run `terraform apply` (creates billable resources, about $2.60 a day), then `deploy/deploy.sh` and `deploy/load_data.sh`, verify the public URL, and then Prometheus/Grafana, OpenTelemetry and the demo video.

### 2026-12-17 (Phase 3, step 3.5, part 2): deployed to Google Cloud
**What we did:** Created the infrastructure, deployed the serving layer to GKE and verified it end to end on a public HTTPS address.
**How we did it:** `terraform apply` (7 resources, 4 min 17 s), `deploy/deploy.sh` (image pushed to Artifact Registry, key stored as a cluster Secret, manifests applied), `deploy/load_data.sh` (123,849 postings copied through a port-forward in 7 min 22 s, no warehouse credentials in the cloud).
**Accomplished (verified on the public address `https://skillpulse.8.233.85.150.nip.io`):** explorer page and search work over HTTPS with an active Google-managed certificate; HTTP redirects to HTTPS; the chat answers correctly; five questions in a row from one visitor return 200, 200, 200, 429, 429, so the per-visitor rate limit works behind Google's load balancer; the in-cluster search takes 0.6 s and `/roles` 1.3 s on a cold start.
**Problems hit and fixes:**
- Pods stuck in `ImagePullBackOff`: a new project's default machine identity has no permissions, so the nodes could not read our own registry. Fixed with a dedicated least-privilege node identity in Terraform (image reader, log and metric writers).
- Setting that identity on the running cluster did not help: Autopilot reuses the machine template of an existing node pool, even for newly created machines. The cluster was recreated with the identity set from the start (Kubernetes side removed first so its load balancer was cleaned up; nothing lost, no data loaded yet). Lesson recorded in `deploy/README.md`.
- First attempts to refresh the machines (deleting the pod, scaling to zero, cordoning) all failed for the same reason; recreating was faster than any workaround.
**Metrics / results:** about $0.11 an hour while running (about $2.60 a day); trial credit $300.
**Remaining / next step:** Prometheus metrics and a Grafana dashboard (3.3), the demo video and final README (3.7), then tear the cluster down to save credit. The cluster is currently running.

### 2026-12-17 (Phase 3, step 3.3): observability, and what is left
**What we did:** Added metrics, structured logs and tracing, deployed them to the cluster, and wrote the demo script.
**How we did it:** `api/metrics.py` (Prometheus metrics with bounded label values: route templates, not raw paths, so scanners cannot create unlimited series; served on a separate private port), `api/logs.py` (one JSON line per request, no visitor address or user agent), `api/tracing.py` plus spans in the agent (one per model call and per tool lookup, with tokens and cost, never the question text), a Grafana dashboard of 10 panels, Tempo for traces. The same config files run in local compose and in Kubernetes. Prometheus, Grafana and Tempo are ClusterIP only.
**Accomplished (verified):** local and in the cluster, traffic sent to the public address appears in Prometheus (route counts, chat spend), the dashboard and both data sources are provisioned in Grafana, and a chat question shows up in Tempo as one trace (request, agent, 2 model calls, tool lookup, MCP call). `/metrics` is a 404 from the Internet and the metrics port is unreachable. 324 tests pass; a test checks that every metric the dashboard queries is really exported.
**Problems hit and fixes:**
- The module-level `app` was rebuilt on every attribute lookup, so the metrics port served counters no request ever touched (target "up", zero series). Fixed by building it once, with a regression test.
- A test double that raises on any attribute lookup exposed a fragile `hasattr` probe; replaced by an `isinstance` check.
- Setting up logging removed the test harness's own log handler; it now only adds its handler once.
- Grafana read its data-source config only at startup, so adding Tempo did nothing until a restart; `deploy.sh` now restarts Prometheus and Grafana after updating their config.
**Remaining:** record the demo video (`docs/demo_script.md`; needs the cluster running), then stop the cluster (`deploy/stop.sh`). Phase 2 stays open until the 200 draft labels are reviewed and the extraction accuracy is measured.

### 2026-12-17 (Phase 3 wrap-up): restart, full check, documentation
**What we did:** Brought the cluster back up after a restart, verified everything, dropped the demo video (owner's decision) and wrote the complete project documentation.
**How we did it:** `deploy/check.sh` right after a start showed 12 pass / 14 fail; `kubectl get pods` showed only 2 of 5 pods and no certificate, i.e. `deploy.sh` had stopped partway. Re-ran `deploy/deploy.sh` and `deploy/load_data.sh` (123,849 postings copied). Wrote `docs/PROJECT_DOCUMENTATION.md` from this log, the README and the deployment notes; corrected stale statements in the README (Phase 3 was still listed as not started, costs were out of date).
**Accomplished (verified):** `deploy/check.sh --tests`: 26 of 27 passed (5 pods Ready, certificate Active, 123,849 postings in the index, monitoring up, no Terraform drift, CI green); the one failure was the script's own test step. `pytest`: 324 passed, 1 skipped.
**Problems hit and fixes:** `check.sh` judged the test run by the last line of output, which was a harmless Spark-bridge shutdown message, so it reported a failure while all tests passed. It now uses pytest's exit status. Lesson: judge a command by its exit status, and confirm a deployment finished before reading its failures.
**Remaining / next step:** run `deploy/stop.sh` when done with the live site. Phase 2: review the 200 drafted postings in the labeling tool (dev 50 first), then the model bake-off, the test-set measurement against the baseline and the extraction failure analysis. Optional: a $25 budget alert, an updated LinkedIn post.

### 2026-12-17 (Phase 2 closed): model review of the labels, extractor comparison, test-set measurement
**What we did:** Replaced the manual review of 200 model drafts with a review by a stronger model (the owner's decision, after manual review proved slow and mostly rubber-stamped), compared four candidate extractors on the 50 dev postings, scored the selected one on the 150 test postings, and wrote the extraction failure analysis.
**How we did it:**
- `eval/auto_review.py` (test-first, 12 tests): the reviewer gets the posting, the labeling rules and the draft and returns corrected skills, role family and salary. It never overwrites an existing label, saves nothing on a failed review (a rerun retries it), runs model calls on parallel workers and stops at a spending cap. Each label records the drafter, the reviewer and `reviewed_by = model`; `eval.run_eval` now refuses to score either.
- Reviewer choice: trial on 8 postings. `Kimi K3.1 Pro` kept real skills and dropped vague ones; `Muse Spark` was 30x cheaper but over-pruned (dropped licenses and specialties).
- Compared on dev, then test (rule fixed before opening test: highest dev skills F1): DeepSeek V4.1 Flash, GLM 5.3 Flash, MiniMax M3.1 Flash, Qwen3.5 9B, and the dictionary baseline.
**Accomplished (verified):**
- 200 of 200 postings labeled (193 by the reviewer, 7 by hand); the reviewer changed 159 of its 193 drafts.
- Test set, 150 postings (agreement with the reviewer's labels): **DeepSeek V4.1 Flash skills F1 78.6%** (P 72.2%, R 86.2%), role family 90.7%, stated salary read right 96.6%, 0 failures, $0.17; GLM 5.3 Flash 77.0%; baseline 39.4% (role family 67.3%, no salary). Tech F1 83.3%, non-tech 69.0%.
- 336 tests pass.
**Problems hit and fixes:**
- The review cost **$9.72**, not the $6-7 estimated: a reasoning model, and a 4,000-token output limit that cut off 79 calls, which failed and were billed again on the repair attempt. Raised to 8,000 (16,000 for one stubborn posting). Lesson: measure completion tokens in a trial.
- Reasoning candidates (GLM, Qwen) failed on 38% and 100% of postings at the default 800-token limit: rerun with 6,000 so they were not scored on an artifact.
- The hand labels turned out to equal the drafts on skills (F1 1.00 on 7 postings, 4 saved within seconds), so they could not be used to choose a reviewer: another sign that review of model drafts invites rubber-stamping.
**Honest limits:** the answer key is a model's judgment; the reviewer's own error rate is unmeasured; 150 postings is a small sample; the top two models are within noise.
**Remaining / next step:** optional hand spot-check of about 20 postings; optional switch of the explorer to model-extracted skills (about $10 for the tech postings); `deploy/stop.sh` when done with the live site.

### 2026-12-17: Phase 4 stretch, LoRA fine-tune of the extractor
**What we did:** Fine-tuned Qwen3.5-9B with LoRA on about 3,000 DeepSeek-labeled postings and scored it on the same 150 test postings.
**How we did it:** `extraction/finetune_data.py` (quota sampling, leakage exclusion, labeling with budget cap), `extraction/finetune_run.py` (Together fine-tune API client), training on Together ($4.00), temporary dedicated endpoint managed with the `tg` CLI, scored with `eval.run_eval --price`/`--max-tokens`, then deleted. 15 new tests, written first.
**Accomplished (verified):** Test skills F1 **69.4%** (P 60.1%, R 82.1%), role family 82.0%, 8.7% failed; teacher DeepSeek 78.6%; dictionary baseline 39.4%. On dev, tuning raised recall 52% to 77% and cut failures 18% to 6% but F1 moved only 63.1% to 63.6%. Endpoint verified deleted.
**Problems hit and fixes:** API shape changes (LoRA settings in `training_type`, batch size cap 8, `/files/upload`, serverless LoRA discontinued so dedicated endpoint needed); my wait script read the wrong status field and a GPU idled about 30 minutes (about $2.75); fixed to read the deployment state, bound waits, and tear down in an exit trap.
**Metrics / results:** stretch cost about $19 (labels $3.10, training $4.00, endpoint about $9.30, idle about $2.75; estimates). The student is below the teacher and costs about $5.49 an hour to serve, so the API model stays the production extractor.
**Honest limits:** one training run; untuned model scored on dev only; answer key is model-reviewed.
**Remaining / next step:** Modal serving (needs a new account), Temporal for the agent workflow, Datadog trial (all optional, ask first); `deploy/stop.sh` when done with the live site.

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
