# SkillPulse: Progress Log

> Claude: update this file at the end of every work session. Be factual. Record only what was actually built and verified.

**Started:** 2026-12-15
**Current phase:** Phase 1 (not started)
**Overall status:** 0 of 3 core phases complete

## Dashboard

| Phase | Status | Started | Finished | Delivered |
|---|---|---|---|---|
| 1. Data pipeline MVP | Not started | | | none yet |
| 2. AI layer | Not started | | | none yet |
| 3. Platform | Not started | | | none yet |
| 4. Stretch (optional) | Not started | | | none yet |

## Metrics (fill in as measured)

| Metric | Value | Date measured |
|---|---|---|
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
- [ ] Repo, README skeleton, folder layout
- [ ] Docker Compose: Kafka, Postgres, Airflow
- [ ] Choose public dataset and check its license
- [ ] Kafka producer replaying postings
- [ ] PySpark consumer → Delta/Parquet (raw → cleaned), partitioned
- [ ] Unit tests for transforms
- [ ] Airflow DAG with retries and idempotent loads
- [ ] Load to Snowflake
- [ ] dbt dimensional models and tests
- [ ] FastAPI trend API with rate limiting
- [ ] Record Phase 1 metrics
- [ ] README with architecture diagram

### Session log

(Add one entry per session using the template below.)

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
