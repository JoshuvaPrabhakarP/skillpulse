# SkillPulse: Project Documentation

A complete record of what was built, how, why, what went wrong, what was measured and what is not done. Facts only: where something is unmeasured or unbuilt, it says so.

Build started 2026-12-15. Documented as of 2026-12-17.

## Contents
1. [What SkillPulse is](#1-what-skillpulse-is)
2. [Status at a glance](#2-status-at-a-glance)
3. [Architecture](#3-architecture)
4. [The data](#4-the-data)
5. [Components: what each does and why it was chosen](#5-components)
6. [Phase 1: data pipeline](#6-phase-1-data-pipeline)
7. [Phase 2: AI layer](#7-phase-2-ai-layer)
8. [Phase 3: platform and deployment](#8-phase-3-platform-and-deployment)
9. [Metrics](#9-metrics)
10. [Testing and CI](#10-testing-and-ci)
11. [Security and safety](#11-security-and-safety)
12. [Cost](#12-cost)
13. [Operating it](#13-operating-it)
14. [Decisions log](#14-decisions-log)
15. [Problems hit and what they taught](#15-problems-hit-and-what-they-taught)
16. [Skills: claimable and not](#16-skills-claimable-and-not)
17. [Known limitations](#17-known-limitations)
18. [What is left](#18-what-is-left)
19. [Repository map](#19-repository-map)

---

## 1. What SkillPulse is

A job-market intelligence platform. It answers: *which skills, roles and companies recur in job postings, and what do they pay?*

A public dataset of 123,849 LinkedIn postings is replayed as a stream through Kafka, cleaned into a Delta Lake with PySpark, checked by a data-quality gate, loaded into Snowflake and modeled with dbt. The postings are also indexed in Elasticsearch (text search) and embedded into pgvector (meaning search). A web explorer lets you pick a role and salary range and see the matching postings and the skills they ask for. A chat page answers questions through an agent that calls tools over an MCP server. The serving layer runs on Google Kubernetes Engine with Terraform, CI, Prometheus, Grafana and OpenTelemetry tracing.

The project was designed so that every skill it claims is one that was actually built, tested and can be demonstrated.

## 2. Status at a glance

| Phase | Status | Notes |
|---|---|---|
| 1. Data pipeline | **Complete** (2026-12-16) | Stream to Snowflake to API, quality gate, Airflow, dbt |
| 2. AI layer | **Open: one piece left** | Search, agent, MCP, retrieval and agent evals are done. The LLM extractor's accuracy is **not measured**: it needs the 200 draft labels reviewed by hand |
| 3. Platform | **Built and live** (2026-12-17) | Docker, CI, Terraform, GKE, HTTPS, monitoring. React/Node deliberately skipped; no demo video (dropped by choice) |
| 4. Stretch | Not started | Nothing from this phase is claimed |

Live check on 2026-12-17: 26 of 27 automated checks passed on the first full run; the one failure was a bug in the check script itself (fixed), and all 324 tests pass.

## 3. Architecture

```mermaid
flowchart LR
    CSV[("Kaggle CSV<br/>123,849 postings")] --> P["Replay producer"]
    P --> K[("Kafka<br/>job_postings, 3 partitions")]
    K --> RAW[("Raw Delta<br/>immutable log")]
    RAW --> CL[("Cleaned Delta<br/>partitioned by listed_date")]
    CL --> Q{"Quality gate<br/>9 checks"}
    Q -->|pass| L["Parquet, stage, COPY, MERGE"]
    L --> SF[("Snowflake RAW.POSTINGS")]
    SF --> EX["Skill extraction"]
    EX --> DBT["dbt star schema + tests"]
    SF --> ES[("Elasticsearch")]
    SF -.-> PGV[("pgvector embeddings")]
    ES --> API["FastAPI<br/>cache, rate limit"]
    DBT --> API
    API --> UI["Explorer page"]
    API --> CH["Chat page"]
    CH --> AG["LangGraph agent"]
    AG -->|MCP stdio| MCP["MCP server tools"]
    MCP --> ES
    API --> PROM["Prometheus"] --> GRAF["Grafana"]
    API -->|OpenTelemetry| TEMPO["Tempo"] --> GRAF
    AF{{"Airflow, daily"}} -.-> RAW
    AF -.-> Q
    AF -.-> L
    AF -.-> DBT
```

**Two halves.**
- **The pipeline runs locally** (Kafka, Spark, Airflow, Snowflake, dbt). It is a batch system that produces the finished data.
- **The serving layer runs in the cloud** (Elasticsearch, the API, the agent, the monitoring). It receives only a *copy of the Elasticsearch index*, so no warehouse credentials ever enter the cluster.

**Idempotency everywhere.** The raw layer is insert-only on (Kafka partition, offset). The cleaned layer and the Snowflake load are `MERGE`s on `job_id`. Quality results are keyed by run. Running the whole pipeline twice leaves every table unchanged; this was tested, not assumed.

## 4. The data

[LinkedIn Job Postings (2023-2024)](https://www.kaggle.com/datasets/arshkon/linkedin-job-postings) by Arsh Koneru, **CC BY-SA 4.0**. The license was read from the Kaggle API metadata. A Hugging Face mirror tagged MIT was rejected because a mirror cannot relicense someone else's data. The raw data is not redistributed (`data/` is gitignored).

Caveats that shape every number:
- 123,849 postings listed between 2024-03-24 and 2024-04-20 on only **13 distinct days**. It is a snapshot, not a time series: there are no trends over time.
- All industries; only about 7% of postings fall in a tech role family.
- Role families come from title keyword rules (`dbt/seeds/role_family_rules.csv`, checked by a 34-title golden test). They are heuristics: some titles are misfiled and 44% land in "Other".
- The dataset's own "skills" are LinkedIn's 35 job-function categories ("Information Technology", "Sales"). They are not skills like Kafka or Python, so the API serves them as *job functions*. Real skills come from the extractors.
- About 10% of postings are reposts of identical text; they are flagged (`is_repost`) and kept, and the explorer excludes them.
- Salary is USD only, annualized (hourly x 2,080), and nulled outside 10,000 to 1,000,000 a year or when the range is wider than 3x (data errors such as "$10,000 to $500,000"). About 29% of postings have a usable salary.

## 5. Components

What each part does, and why it is in the project.

### Data pipeline (local)
| Component | Job | Why this choice |
|---|---|---|
| **Kafka** (3.9, KRaft, no Zookeeper) | Carries postings as a stream: key = `job_id`, value = the row as JSON | Real pipelines receive data as a stream, not a file. Idempotent producer, 3 partitions. Spark reads it in batches (not Structured Streaming), so "real-time streaming" is **not** claimed |
| **PySpark + Delta Lake** | `raw_ingest` stores every message untouched; `clean` parses, types, dedupes and annualizes salary into a table partitioned by `listed_date` | Versioned, queryable lake layers; `MERGE` makes re-runs safe. Pure transforms are unit-tested |
| **Quality gate** (`spark/quality.py`) | 9 checks (8 error-level, 1 warning) in one Spark pass; a failing error exits non-zero | Bad data stops before the warehouse instead of reaching dashboards. Results are upserted per run so a retry cannot duplicate them |
| **Snowflake** | Warehouse. Parquet is `PUT` to a stage, `COPY`ed into a per-run staging table, row-count checked, `MERGE`d into `RAW.POSTINGS`, then **control totals** (rows, sums, min/max timestamps) are compared with Delta | A mismatch fails the load. Least-privilege role and a service user that logs in with an RSA key pair (a scheduled job cannot answer an MFA prompt) |
| **dbt** (1.12) | Staging views, role rules, star schema: `fact_postings`, `dim_company`, `dim_role`, `dim_skill`, `dim_job_function`, bridges, three aggregates; 39 tests | Dimensional modeling, tested transformations. Runs in its own virtualenv because it conflicts with Airflow's pinned dependencies |
| **Airflow** (3.4.1, LocalExecutor) | One daily DAG: `raw_ingest`, `clean`, `quality_checks`, `load_snowflake`, `extract_skills`, `dbt_build`. 3 retries with exponential backoff, 30-minute timeout, no overlapping runs, no backfill. A second, manual DAG loads dbt seeds | Orchestration with retries. LocalExecutor, because the stock Celery setup needs Redis, which is outside the approved tool table |

### Search and AI
| Component | Job | Why |
|---|---|---|
| **Elasticsearch 9.2** | Text search and aggregations; serves **every** API endpoint in the cloud | 16-80 ms queries, no warehouse wake-up. The query builder never uses `query_string`: user text is reduced to a safe alphabet |
| **pgvector** (in the existing Postgres) | Stores 384-dimension embeddings of 111,121 non-repost postings | Meaning-based search. Embeddings come from a **local** model (fastembed `BAAI/bge-small-en-v1.5`) because no Together embedding model was serverless |
| **Hybrid search** | Reciprocal-rank fusion of keyword and vector results, keyword weight 0.3 | Equal weighting was worse than vector alone, so the weight was tuned on one half of the queries and reported on the other |
| **Together AI client** | A thin httpx client: retries 429/5xx, never retries 4xx, refuses models with no known price, **stops before a call that would exceed a hard budget**, logs tokens, cost and latency of every call | Cost and latency tracking is a requirement, and the key never appears in error messages |
| **Extractor** | Structured-output prompt and schema shared with the labeling tool, tolerant JSON parsing, one repair attempt, failures recorded (never silently skipped) | The model is held to the same rules as a human labeler |
| **MCP server** (stdio) | Tools: `search_postings`, `list_role_families`, `top_companies`, `semantic_search`. Results are capped and carry ready-to-quote percentages | The standard way to give an agent tools |
| **LangGraph agent** | The model decides, tools run over MCP, the model answers. Bounded tool rounds; tool errors go back to the model instead of crashing; the prompt forbids invented numbers | Answers come from retrieved data, with the lookups shown under every answer |

### Serving, platform and observability
| Component | Job | Why |
|---|---|---|
| **FastAPI** | `/health`, `/roles`, `/roles/{slug}/functions`, `/roles/{slug}/companies`, `/explore`, `/explorer`, `/chat`, `POST /ask` | Typed, tested, fast. 5-minute cache; per-visitor token-bucket rate limit (`/health` exempt) |
| **Explorer page** | Filters on top, postings left, skills right, click a skill to filter | The product. DOM-safe rendering (no `innerHTML`) |
| **Docker** | One 425 MB non-root image for the API, agent and MCP server | The cloud runs exactly what was tested |
| **GitHub Actions** | On every push: all tests plus `dbt parse`; builds the image and checks it starts | A clean machine catches "works only on mine" bugs (it caught one, see section 15) |
| **Terraform** | Creates the cloud resources from files | Repeatable and reviewable; `terraform destroy` removes everything. Powers the stop/start switch |
| **GKE Autopilot** | Google-managed Kubernetes: 5 pods billed by what they request | No idle node pool to pay for |
| **Artifact Registry** | Stores the API image | The cluster pulls from it |
| **Static IP + nip.io** | A fixed address and a free DNS name (`skillpulse.8.233.85.150.nip.io`) | A stable HTTPS URL without buying a domain |
| **Ingress + ManagedCertificate** | Google's load balancer, free auto-renewing HTTPS, HTTP redirects to HTTPS | Public entry point |
| **NetworkPolicy** | Only the API pod may talk to Elasticsearch | Elasticsearch has no password; the policy is its protection |
| **Prometheus** | Scrapes the API's private metrics port every 15 s | Numbers over time: request rate, latency, errors, cache hits, chat cost |
| **Grafana** | Draws a 10-panel dashboard from Prometheus and shows traces from Tempo | A readable view of the above |
| **Tempo + OpenTelemetry** | One trace per request; for chat, a span per model call and per tool lookup with tokens and cost (never the question text) | Shows where time and money go inside one question |
| **`deploy/check.sh`** | 27 automated checks across the live site, cluster, monitoring, cost, CI and repository hygiene | One command answers "is everything right?" |

## 6. Phase 1: data pipeline

**Built 2026-12-15 to 2026-12-16.** Result: stream to Snowflake to API works end to end; quality checks pass; README, diagram and metrics recorded.

1. **Lake .** Producer (key = `job_id`, rate-limited against a fixed schedule, retries on a full buffer, delivery counting). `raw_ingest` reads from the offsets after the highest stored one and inserts with a `MERGE` on (partition, offset). `clean` parses, types, dedupes and upserts by date partition. 44 tests first.
2. **Orchestration and quality .** Airflow added to Compose; DAG with retries; the 9-check quality gate; a negative test pointed the gate at a deliberately corrupted copy (null and duplicate `job_id`) and it failed 3 checks and exited 1.
3. **Warehouse .** Snowflake load with staging, `MERGE` and control totals. First load inserted 123,849; second inserted 0 and updated 123,849, leaving the table unchanged.
4. **Modeling and API .** dbt star schema and tests; FastAPI endpoints with cache and rate limiting; latency measured; README written.

## 7. Phase 2: AI layer

### Done and measured
- **Evaluation sample** (`eval/sampling.py`): 200 postings, stratified by role family with a seeded hash (8 tech families x 14, 7 non-tech x 6, "Other" 46; 112 tech, 88 non-tech), split 50 dev / 150 test so the test set stays unseen until the final measurement.
- **Labeling tool** (`eval/label_app.py`): append-only JSONL, latest label wins, history kept, fsync on every save. **Review mode:** a model drafts skills, role family and salary; the human removes and adds. Every label records `assisted`, `draft_model` and `edited`.
  - The draft model (`Step-5`) is **refused by the scoring runner**, so it can never be graded against its own errors.
  - Anchoring is the cost of review mode, so results will be described as *scored against model-drafted, human-corrected labels*, and the share of drafts the human edited will be reported.
- **Dictionary baseline** (`extraction/baseline.py`): about 200 skills with aliases, precision-first (ambiguous words like Go, R, Spark, Swift are deliberately not matched; longest match wins). Finds a skill in 50% of postings, 163 distinct skills. It is the number the LLM extractor must beat.
- **Accuracy metrics** (`eval/metrics.py`): micro precision/recall/F1 and per-posting F1 for skills (k8s = Kubernetes), role-family accuracy, salary presence and value accuracy within 1%, failure rate, tech vs non-tech split. A failed extraction counts as an empty prediction, so a model cannot look good by failing on hard postings.
- **Retrieval evaluation** (100 held-out queries; the query writer was blocked from naming the title or company): keyword Hit@10 23% / MRR 0.110, vector 29% / 0.152, hybrid 30% / 0.143. The strict metric (exact source posting) understates quality, since misses are mostly near-duplicates: a posting with the same title is in the top 10 for 25% (keyword) vs 38% (vector, hybrid).
- **Agent evaluation** (19 questions with expected answers computed from the data): correctness 0.95, RAGAS faithfulness 0.82 (18 judged by a different model family), right tool 19/19, latency p50 3.1 s / p95 9.2 s, 3.9 cents total.
- **Chat** (`/chat`, `POST /ask`): its own limit of 6 questions a minute, a spending cap, tool lookups listed under each answer.

### Not done
- The 200 drafts need human review (about 2 hours, 50 dev postings first).
- Then: bake-off of 2-3 serverless models on the dev set (not `Step-5`), the winner on the 150 test postings against the baseline, and the extraction failure analysis.
- **Until then the extraction accuracy is unmeasured and no extraction accuracy is claimed anywhere.**

Failure analysis so far (retrieval and agent) is in [failure_analysis.md](failure_analysis.md).

## 8. Phase 3: platform and deployment

### What runs where
```
GKE Autopilot cluster "skillpulse" (us-central1)
 namespace skillpulse
  elasticsearch-0   StatefulSet, 1 CPU / 3 GB, 10 GB disk       (search, only the API can reach it)
  skillpulse-api    Deployment, 0.5 CPU / 1 GB                  (REST, explorer, chat, agent, MCP; metrics on private :9100)
  prometheus        0.25 CPU / 0.5 GB                           (ClusterIP only)
  grafana           0.25 CPU / 0.5 GB                           (ClusterIP only)
  tempo             0.25 CPU / 0.5 GB                           (ClusterIP only)
 Ingress "skillpulse" -> Google load balancer -> 8.233.85.150, HTTPS via ManagedCertificate
```
Terraform manages 14 resources (cluster, registry, static IP, node identity and its permissions, four Google services). It does not manage the pods: those are the Kubernetes files in `deploy/k8s`, applied by `deploy/deploy.sh`.

### How a deployment happens
1. `terraform apply` creates the cluster, registry, IP and identity.
2. `deploy/deploy.sh` builds the image, pushes it to Artifact Registry, creates the model-key Secret from `.env`, applies the manifests and restarts Prometheus and Grafana so they re-read their configuration.
3. `deploy/load_data.sh` copies the local Elasticsearch index into the cluster through a port-forward (123,849 documents in about 7 minutes).
4. `deploy/check.sh` verifies it.

CI builds and tests on every push but does **not** deploy: there is no continuous delivery, and deployment is by script.

### Observability
- **Metrics:** requests and response time per route *template* (not raw paths, so scanners cannot create unlimited series), cache hits, rate-limit rejections, chat outcomes, cost and answer time, tool lookups. Served on a separate private port; `/metrics` is a 404 from the Internet. A test checks that every metric the dashboard queries is really exported.
- **Logs:** one JSON line per request; no visitor address or user agent.
- **Traces:** every request is a trace; each chat question adds spans for each model call and tool lookup.
- **Access:** nothing is public. Use `kubectl port-forward` (section 13).

## 9. Metrics

Measured on one laptop on 2026-12-16 unless noted.

| Metric | Value |
|---|---|
| Postings processed | 123,849 in one end-to-end Airflow run of about 7 minutes (Kafka to dbt marts, including skill extraction); 13 listing days, 9,527 a day on average, peak 33,721 |
| Replay producer throughput | about 10,100 messages/s unthrottled |
| Data-quality checks | 47 of 48 pass (9 Spark, 39 dbt); all 46 gating checks pass. The one warning is a source-data issue: 7,990 job-function tag rows point at postings missing from the dataset |
| API latency, cached | p50 28 ms, **p95 34 ms**, p99 100 ms; 650 requests/s; 0 errors in 3,000 |
| API latency, uncached (every request hits Snowflake) | p50 785 ms, **p95 1,531 ms**, p99 3.4 s; 0 errors in 300 |
| First request after the warehouse suspends | about 3.4 s |
| Explorer search (Elasticsearch) | 16-80 ms per query |
| Elasticsearch vs Snowflake agreement | counts, unique counts and remote shares identical for all 16 role families; medians identical after raising the approximation precision |
| Retrieval, 100 held-out queries | Hit@10 / MRR: keyword 23% / 0.110, vector 29% / 0.152, hybrid 30% / 0.143 |
| Agent, 19 questions | correctness 0.95, faithfulness 0.82, right tool 19/19, p50 3.1 s, p95 9.2 s, 3.9 cents |
| Tests | 324 pytest (1 skipped by design), 6 DAG-integrity tests (in the Airflow container), 39 dbt tests |
| Cloud (2026-12-17) | 5 pods Ready, certificate Active, 123,849 postings in the index, no Terraform drift, 0 restarts |
| **Skill extraction accuracy** | **Not measured yet** |

The load tests ran on the same machine as the API, so absolute latencies are indicative.

## 10. Testing and CI

- **pytest** (324): producer, Spark transforms, MERGE idempotence, raw-ingest offsets, quality rules, Snowflake SQL generation, API endpoints with a fake repository and fake clock, rate limiter, client-IP logic, cache, metrics, logging, search query builder, hybrid ranking, extraction schema and metrics, labeling app, MCP tools, agent loop, Kubernetes manifest wiring (selectors match, no inline secrets, JVM heap leaves room for off-heap memory, only the API is public).
- **DAG-integrity tests** (6) run inside the Airflow container: task order, quality gate before load, retries with backoff and a timeout on every task, no overlap, no backfill.
- **dbt tests** (39): keys, relationships, accepted values, salary sanity, role-rule golden set.
- **CI** (`.github/workflows/ci.yml`): job 1 installs everything fresh, runs the tests and `dbt parse`; job 2 builds the image, starts it and checks `/health` and the explorer. Test-first was used where reasonable; several real bugs were caught only by checks that compared reality, not by unit tests (section 15).

## 11. Security and safety

- **Secrets:** the model key lives in `.env` (gitignored) and a Kubernetes Secret, never in files git publishes, Terraform state or images. `check.sh` scans for secrets in anything git would publish.
- **No warehouse in the cloud:** the cluster receives an index copy only.
- **Least privilege:** Snowflake role limited to the project database; a dedicated GKE node identity with only image-read and log/metric-write.
- **Public chat is cost-bounded:** 6 questions a minute per visitor; a hard spend cap (`AGENT_BUDGET_USD`, $2.00 per pod lifetime). The visitor address is read from the trusted end of `X-Forwarded-For` (2 hops), so a forged header cannot pick the address.
- **Injection:** query text is reduced to a safe alphabet; SQL uses bound parameters; the page never uses `innerHTML`.
- **Private monitoring:** Prometheus, Grafana and Tempo are ClusterIP only; `/metrics` is not routed publicly.
- **Network policy:** only the API can reach Elasticsearch.
- **Known weak point:** Elasticsearch has no authentication of its own.

## 12. Cost

| State | Cost |
|---|---|
| Cluster running | about **$0.14 an hour** (about $3.40 a day), including the monitoring pods |
| Stopped (`deploy/stop.sh`) | about **$0.25 a day** (the reserved IP and the stored image) |
| Together AI | a few cents for evals; hard budget caps in code |
| Snowflake | 30-day trial from 2026-12-16 (ends about 2027-01-15); XSMALL warehouse, 60 s auto-suspend, 25-credit resource monitor |
| Google Cloud | $300 trial credit, expires 2027-03-17 |

An optional $25 budget alert can be set in Billing, Budgets & alerts.

## 13. Operating it

```bash
# Everything is healthy?
deploy/check.sh               # add --tests for the test suite, --chat for one real question

# Stop the hourly cost, and bring it back (same URL, about 20 minutes)
deploy/stop.sh
docker compose up -d elasticsearch && deploy/start.sh

# Look at the cluster
eval "$(terraform -chdir=deploy/terraform output -raw get_credentials)"
kubectl -n skillpulse get pods,svc,ingress
kubectl -n skillpulse logs deploy/skillpulse-api --tail 20
kubectl -n skillpulse describe pod <name>

# Dashboards (private tunnel, then http://localhost:3000, user admin)
kubectl -n skillpulse port-forward svc/grafana 3000:3000
kubectl -n skillpulse get secret grafana-admin -o jsonpath='{.data.password}' | base64 -d; echo
# Dashboard: SkillPulse, SkillPulse API.  Traces: Explore, Tempo, service.name = skillpulse-api

# Terraform
cd deploy/terraform && terraform state list && terraform plan -var project_id=<id>   # "no changes" = no drift
```

The local pipeline and the full run commands are in the README ("Run it"). The Terraform state is a local file (`terraform.tfstate`, gitignored); losing it makes Terraform forget the cluster, and a larger project would store it remotely.

## 14. Decisions log

| Date | Decision | Why |
|---|---|---|
| 2026-12-15 | New project; one primary tool per slot | Fresh skills, depth over breadth |
| 2026-12-15 | CC BY-SA dataset from the original author, not a relicensed mirror | Licensing must be defensible |
| 2026-12-15 | Airflow LocalExecutor instead of Celery | Celery needs Redis, outside the approved tools |
| 2026-12-16 | Snowflake key-pair auth for the service user | Scheduled jobs cannot answer MFA |
| 2026-12-16 | `dim_job_function`, not `dim_skill`, until real extraction exists | The dataset's "skills" are not skills |
| 2026-12-16 | Together AI as the LLM provider | Open models behind an OpenAI-compatible API, existing credits, budget cap in code |
| 2026-12-16 | Local embeddings (fastembed) | No Together embedding model was serverless; avoided hourly billing |
| 2026-12-16 | Review-mode labeling with a draft model that is excluded from scoring | Writing 200 labels from scratch was the wrong job; the exclusion rule limits anchoring |
| 2026-12-16 | LLM extraction on tech postings only (planned) | All 124k would cost about $45; the dictionary covers the rest |
| 2026-12-16 | Explorer kept as the UI; React/Node skipped | Chosen UI; those skills are therefore not claimed |
| 2026-12-16 | Google Cloud (GKE Autopilot) | No idle node pool; fits the credit |
| 2026-12-17 | Elasticsearch serves every endpoint in the cloud | No warehouse credentials in the cluster; Snowflake trial ends soon |
| 2026-12-17 | `stop.sh`/`start.sh` via a Terraform `cluster_enabled` switch | Keeps the address and registry while the cluster is off |
| 2026-12-17 | No demo video | Chosen by the owner; the live site and this documentation replace it |

## 15. Problems hit and what they taught

| Problem | Cause | Fix and lesson |
|---|---|---|
| Kafka topic deleted by a container restart | Volume mounted at a path the image does not use | `KAFKA_LOG_DIRS`; verified offsets survive a forced recreate. Lake offsets are tied to the topic's life |
| Every Snowflake timestamp 7 hours early | Account time zone was America/Los_Angeles | Session and user pinned to UTC; control totals now compare min/max timestamps. **Row counts matched; only a timestamp comparison caught it** |
| About 6,300 postings lost their salary | Logic ignored `med_salary`-only postings | Found by asking why coverage looked low; test first, then fix |
| dbt test found orphan companies | Postings with an id but no name | Kept as "Unnamed" |
| Explorer showed $13k to $831k ranges and ranked off-topic titles | Real-data use exposed what tests had not | Failing dbt test written first (263 rows); phrase-in-title ranking |
| Airflow stopped seeing DAG changes | A stash recreated a mounted folder | `--force-recreate` the services after folders are recreated |
| Together listed 78 models but only 23 were serverless | A listed price is not availability | Cost guard treats $0 as unknown; probed list saved |
| 600 wasted calls (8 cents) | Reasoning models hid output inside the token limit | Circuit breaker; higher limits |
| Agent invented a comparison baseline | Prompt allowed unsupported comparisons | Prompt tightened; documented in the failure analysis |
| `/ask` returned 500 on the second request | Async cancel scope: MCP connection opened in the first request's task | A dedicated owner task; regression test |
| A log-write failure turned a paid answer into a 500 | Logging was fatal | Non-fatal, counted in `log_failures` |
| API key pasted into a committed file | `.env.example` instead of `.env` | Caught before any commit |
| Pods in `ImagePullBackOff` | New project's default node identity has no permissions | Dedicated least-privilege identity |
| Identity change did not reach running nodes | Autopilot reuses the node-pool template | Cluster recreated with the identity from the start |
| Metrics port served zeros | Module `__getattr__` rebuilt the app on every lookup | Build once, cache in globals; regression test |
| Grafana ignored the new Tempo data source | Config read only at startup | `deploy.sh` restarts Prometheus and Grafana |
| CI failed on `prometheus-client` | Installed locally by hand, undeclared | Declared; **local installs can hide missing dependencies, CI exposed it** |
| My claim that the address survives teardown was wrong | `teardown.sh` releases the IP | `stop.sh`/`start.sh` with a `cluster_enabled` switch |
| `check.sh` false alarms (twice), then a failed test step on 2026-12-17 | An uncommitted file, a self-matching regex, an in-progress CI run, and finally judging the tests by the last line of output, which was Spark shutdown noise | Each fixed; the test step now uses pytest's exit status |
| After `start.sh`, 14 checks failed | Deployment had stopped partway (2 of 5 pods) | Re-ran `deploy.sh` and `load_data.sh`; 26 of 27 then passed. **Check the cluster is fully deployed before judging a failure** |

## 16. Skills: claimable and not

The project's rule: claim a skill only after the phase that uses it has shipped, been tested and can be demonstrated.

**Claimable now (built, tested, running):**
- *Phase 1:* Kafka (producer, partitioning, idempotent delivery), PySpark, Delta Lake, Parquet and partitioning, lakehouse raw/cleaned design, Airflow with retries and idempotency, Snowflake, dbt, dimensional modeling, data-quality validation, ELT, REST API design (FastAPI, caching, rate limiting).
- *Phase 3:* Docker and containerization, Kubernetes (GKE), Terraform, GitHub Actions CI, automated and system testing with pytest, observability with Prometheus, Grafana, OpenTelemetry and Tempo, and structured logs. Cloud security basics (least privilege, network policy, secrets).

**Built and measured, but not to be claimed until Phase 2 closes:** LLM APIs, Elasticsearch, vector search with pgvector, MCP, LangGraph agents, RAGAS-style evaluation, retrieval metrics. The reason is the project's own rule: the phase is open until extraction accuracy is measured.

**Not claimed (not built, or deliberately not part of this project):**
- React and Node.js (the explorer is plain HTML served by FastAPI)
- Spark Structured Streaming and "real-time streaming" (Spark reads Kafka in batches)
- Continuous delivery (CI exists; deployment is by script)
- LLM extraction accuracy (unmeasured), LoRA fine-tuning, Temporal, ADF/Fabric/Purview, Datadog, Jenkins/GitLab, Modal/Fireworks/Baseten
- MongoDB and PostgreSQL as application stores (Postgres holds only Airflow metadata and the vectors)

## 17. Known limitations

- 13 listing days of data: no trend over time. Questions about change over time are refused by the agent by design.
- Role families are heuristics, 44% "Other".
- The explorer's skills come from the dictionary baseline until the LLM extractor is measured and adopted. It cannot see skills it does not know.
- Retrieval Hit@10 is 30% under a strict exact-posting metric; the true usefulness is higher but unmeasured by that metric.
- Single API replica: the rate limiter and spend cap live in the process, so they reset on restart and do not span replicas.
- Metrics and traces live in memory and are lost when the monitoring pods restart.
- The warehouse trial ends around 2027-01-15; the cloud copy does not depend on it, but the local pipeline's Snowflake load does.
- Local pipeline only: Airflow, Kafka and Spark run in Docker on one laptop.
- No auth on Elasticsearch, and the Terraform state is local.

## 18. What is left

1. **Phase 2 closing (the only unfinished core item):** review the 200 drafted postings (dev 50 first), bake-off of 2-3 serverless models, the winner on the 150 test postings against the baseline, the extraction failure analysis, then fill in Phase 2's claimable-skills list.
2. **Run `deploy/stop.sh`** when finished with the live site, to end the hourly cost.
3. **Optional:** a budget alert, refreshed LinkedIn post and project text with final numbers.
4. **Phase 4 stretch:** not started; nothing in it is claimed.

## 19. Repository map

| Path | Contents |
|---|---|
| `producer/` | Kafka replay producer |
| `spark/` | raw ingest, clean, quality gate, Snowflake load, transforms |
| `airflow/` | image and the DAGs |
| `dbt/` | models, seeds (role rules), tests |
| `extraction/` | baseline, LLM client, schema, extractor, skill extraction job |
| `search/` | Elasticsearch mapping and indexing, embeddings, pgvector, hybrid ranking |
| `agent/` | LangGraph agent, MCP server, service |
| `api/` | FastAPI app, repository layer, cache, rate limiter, metrics, logs, tracing, explorer and chat pages |
| `eval/` | sampling, labeling tool, metrics, retrieval and agent evaluations |
| `deploy/` | Terraform, Kubernetes manifests, monitoring config, deploy/stop/start/check scripts |
| `docs/` | this document, architecture page, failure analysis, labeling guidelines, Snowflake setup, demo script |
| `tests/` | the pytest suite |
| `.github/workflows/ci.yml` | CI |
| `PROGRESS.md` | the session-by-session log |
