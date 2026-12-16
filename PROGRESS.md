# SkillPulse: Progress Log

> Claude: update this file at the end of every work session. Be factual. Record only what was actually built and verified.

**Started:** 2026-12-15
**Current phase:** Phase 1, complete (next: , Airflow + Snowflake)
**Overall status:** 0 of 3 core phases complete

## Dashboard

| Phase | Status | Started | Finished | Delivered |
|---|---|---|---|---|
| 1. Data pipeline MVP | In progress (of 4 done) | 2026-12-15 | | none yet |
| 2. AI layer | Not started | | | none yet |
| 3. Platform | Not started | | | none yet |
| 4. Stretch (optional) | Not started | | | none yet |

## Metrics (fill in as measured)

| Metric | Value | Date measured |
|---|---|---|
| Producer replay throughput (local, unthrottled) | 123,849 postings in 12.2s (~10,100 msg/s) | 2026-12-15 |
| Raw ingest Kafka -> Delta (full topic, local[*]) | 123,849 rows in ~18s | 2026-12-15 |
| Raw -> cleaned Delta (full table, local[*]) | 123,849 rows in ~27-34s | 2026-12-15 |
| Postings processed per day | | |
| Data-quality test pass rate | | |
| API p95 latency | | |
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
- [ ] Airflow DAG with retries and idempotent loads
- [ ] Load to Snowflake
- [ ] dbt dimensional models and tests
- [ ] FastAPI trend API with rate limiting
- [ ] Record Phase 1 metrics
- [ ] README with architecture diagram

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
