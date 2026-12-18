# SkillPulse

A job-market intelligence platform: which kinds of roles, companies and skills show up in job postings, and what do they pay? Phase 1 (the data pipeline and trend API) is built. Phase 2 (search, an MCP server, an agent that answers questions about the data, and LLM skill extraction) is built and measured; the extraction answer key was written by a reviewer model, not by hand, so its numbers are agreement with that reviewer.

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
    SF --> EX["Skill extraction<br/>keyword baseline, LLM next"]
    EX --> DBT["dbt: staging, role rules,<br/>star schema, tests"]
    DBT --> M[("Marts: fact_postings,<br/>dim_company, dim_role,<br/>aggregates")]
    SF --> ES[("Elasticsearch<br/>text search, skill counts")]
    SF -.->|"local embeddings"| PGV[("pgvector<br/>posting vectors")]
    M --> API["FastAPI<br/>cache + rate limit"]
    ES --> API
    API --> UI["Explorer page"]
    API --> CH["Chat page: /ask"]
    CH --> AG["LangGraph agent"]
    AG -->|"MCP over stdio"| MCP["MCP server<br/>search + overview tools"]
    MCP --> ES
    MCP --> M
    API --> PROM["Prometheus<br/>metrics"] --> GRAF["Grafana<br/>dashboard"]
    API -->|"OpenTelemetry"| TEMPO["Tempo<br/>traces"] --> GRAF
    AF{{"Airflow DAG<br/>daily, retries"}} -.orchestrates.-> RAW
    AF -.-> CL
    AF -.-> Q
    AF -.-> L
    AF -.-> EX
    AF -.-> DBT
```

Every step is safe to re-run: the raw layer is insert-only on (Kafka partition, offset), the cleaned layer and the Snowflake load are `MERGE`s on `job_id`, and the quality results are keyed by run. Running the whole pipeline twice leaves every table unchanged.

## Metrics (measured 2026-12-16, one laptop)

| Metric | Value |
|---|---|
| Postings processed | 123,849 in one end-to-end Airflow run of about 7 minutes (Kafka to dbt marts, including skill extraction) (the data spans 13 listing days: 9,527 per day on average, peak 33,721) |
| Replay producer throughput | about 10,100 messages/s unthrottled |
| Data-quality checks | 47 of 48 pass (9 Spark checks, 39 dbt tests); all 46 gating checks pass. The one warning is a known source-data issue: 7,990 job-function tag rows point to postings that are not in the dataset |
| API latency, cached (normal path) | p50 28 ms, **p95 34 ms**, p99 100 ms; 650 requests/s, 0 errors out of 3,000 |
| API latency, uncached (every request queries Snowflake) | p50 785 ms, **p95 1,531 ms**, p99 3.4 s; 0 errors out of 300 |
| First request after the warehouse suspends | about 3.4 s |
| Tests | 324 pytest tests, 6 DAG-integrity tests (run inside the Airflow container), 39 dbt tests; CI runs them on every push |
| Explorer search latency (Elasticsearch) | 16-80 ms per query, no warehouse wake-up |
| Retrieval, 100 held-out queries | Hit@10 / MRR@10: keyword 23% / 0.110, vector 29% / 0.152, hybrid 30% / 0.143 (strict: the exact source posting; see docs/failure_analysis.md) |
| Agent, 19 questions | correctness 0.95, faithfulness 0.82 (RAGAS, 18 judged), right tool 19/19, latency p50 3.1 s / p95 9.2 s, 3.9 cents total |
| Skill extraction, 150 test postings (agreement with labels written by a reviewer model, not by hand; see docs/failure_analysis.md) | skills F1 **78.6%** (precision 72.2%, recall 86.2%) vs the dictionary baseline 39.4%; role family 90.7% vs 67.3%; stated salary read correctly 96.6%; 0 failures; $0.17 |
| Fine-tuned extractor (stretch): Qwen3.5-9B + LoRA, same 150 test postings | skills F1 **69.4%** (precision 60.1%, recall 82.1%), below the 78.6% API model; role family 82.0%; 8.7% failed. Serving it costs about $5.49 an hour, so it is not used in production |

The load test ran on the same machine as the API, so absolute numbers are indicative.

## API

| Endpoint | Returns |
|---|---|
| `GET /health` | liveness, never rate limited, never touches the database |
| `GET /roles` | the 16 role families with posting counts, median salary and remote share |
| `GET /roles/{slug}/functions?limit=` | the most common LinkedIn job-function tags on postings in that role family |
| `GET /roles/{slug}/companies?limit=` | the companies posting the most in that role family |
| `GET /explore?role=&salary_min=&salary_max=&skills=&limit=` | postings whose title has every word of `role`, within a yearly salary range and naming every skill in `skills`; plus the skills those postings name most often |
| `POST /ask` | ask the agent a question about the postings; returns the answer, the tool lookups behind it, cost and latency. Limited to 6 questions a minute per client and a total spending cap |
| `GET /chat` | the chat page; the lookups behind each answer are listed under it |
| `GET /explorer` | the explorer page: filters on top, matching postings on the left, the skills they ask for on the right; click any skill to filter by it |

Role slugs come from `/roles` (for example `data-engineering`, `devops-cloud-sre`). Requests are limited per client with a token bucket and answer `429` with `Retry-After`. Results are cached for 5 minutes. The explorer is served by Elasticsearch (a job-role search matches every word in the title) and excludes re-posts, so one company re-posting identical text cannot dominate the counts, and a salary filter keeps only the postings that state a salary.

## Run it

```bash
cp .env.example .env            # then fill it in; Snowflake setup is in docs/snowflake_setup.sql
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
docker compose up -d            # Kafka, Postgres, Airflow (http://localhost:8080)
.venv/bin/python -m producer.replay                    # replay the postings into Kafka
# trigger the skillpulse_pipeline DAG in Airflow, or run the steps by hand:
.venv/bin/python -m spark.raw_ingest && .venv/bin/python -m spark.clean
.venv/bin/python -m spark.quality && .venv/bin/python -m spark.snowflake_load
.venv/bin/python -m extraction.extract_skills            # skills per posting, about 3 minutes
set -a; . ./.env; set +a; DBT_PROFILES_DIR=dbt .venv/bin/dbt seed --project-dir dbt   # once
DBT_PROFILES_DIR=dbt .venv/bin/dbt build --project-dir dbt --exclude resource_type:seed
.venv/bin/python -m search.index_postings --recreate       # Elasticsearch: all postings, about a minute
.venv/bin/python -m search.embed_postings                # local embeddings into pgvector, about 50 minutes on a laptop CPU
set -a; . ./.env; set +a                                 # the API and the MCP server read their settings from the environment
.venv/bin/uvicorn api.main:app --port 8000               # then open http://localhost:8000/explorer or /chat
.venv/bin/python -m agent.run "What skills do data engineer postings ask for most?"   # the agent from the command line
.venv/bin/python -m eval.retrieval_eval generate && .venv/bin/python -m eval.retrieval_eval run
.venv/bin/python -m eval.agent_eval                      # needs TOGETHER_API_KEY in .env; costs a few cents
.venv/bin/pytest
```

## Container and CI

`docker compose --profile app up -d api` builds and starts the API (REST endpoints, explorer, chat page, agent and MCP server) from the `Dockerfile`. It needs only Elasticsearch (and `TOGETHER_API_KEY` for the chat): every endpoint, including the role, job-function and company overviews, is answered from the search index, so a deployment needs no warehouse. `API_BACKEND=mixed` or `snowflake` bring the warehouse back for those overviews. GitHub Actions (`.github/workflows/ci.yml`) runs the test suite and `dbt parse`, and builds the image and checks that it starts, on every push. A fresh clone without the dataset needs an empty `data/raw/jobs/job_skills.csv` (header `job_id,skill_abr`) for dbt to parse; the real file comes from the Kaggle download.

## Observability

The API exports Prometheus metrics on a private port (requests and response time per page route, cache hits, rate-limit rejections, chat questions with their outcome, cost and answer time, tool lookups), writes one JSON log line per request (no visitor addresses), and emits OpenTelemetry traces: every request is a trace, and each chat question adds a span per model call and per tool lookup, with token counts and cost but never the question text. `docker compose --profile app --profile observability up -d` starts Prometheus, Grafana (with the dashboard pre-loaded, `deploy/monitoring/grafana/dashboards/skillpulse.json`) and Tempo locally; the same configuration files run in the cluster, where none of them is public (`kubectl port-forward`, see `deploy/README.md`). A test checks that every metric the dashboard queries is really exported.

## Cloud deployment

The serving layer runs on Google Kubernetes Engine (Autopilot), created with Terraform: Elasticsearch plus the API (explorer, chat, agent, MCP server), behind HTTPS with a managed certificate and a per-visitor rate limit. While the cluster is up it answers at `https://skillpulse.8.233.85.150.nip.io/explorer`; to save credits the cluster is stopped between demos (`deploy/stop.sh`) and recreated in about 20 minutes at the same address with `deploy/start.sh`. See `deploy/README.md` for the architecture, cost (about $0.14 an hour, $3.40 a day while running, about 25 cents a day stopped) and what went wrong the first time.

## Data

[LinkedIn Job Postings (2023-2024)](https://www.kaggle.com/datasets/arshkon/linkedin-job-postings) by Arsh Koneru, licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The postings were scraped from LinkedIn, so LinkedIn's terms may also apply; the raw data is not redistributed in this repo (`data/` is gitignored).

Things to know before reading the numbers:
- The file holds 123,849 postings listed between 2024-03-24 and 2024-04-20 on only 13 distinct days, so this is a snapshot by role, company and function, not a long-term trend.
- It covers all industries; about 7% of postings fall in a tech role family.
- Role families come from title keyword rules (`dbt/seeds/role_family_rules.csv`, checked against a 34-title golden set). They are heuristics: some titles are misfiled, and 44% land in "Other".
- The explorer's skills come from a keyword dictionary of about 200 known skills (the baseline extractor): it finds at least one skill in 50% of postings and 163 distinct skills, and it cannot see skills it does not know. An LLM extractor (DeepSeek V4.1 Flash) was measured against it on 150 test postings (F1 78.6% vs 39.4%), but the explorer has not been switched to it: that would mean running it over the tech postings, about $10.
- The dataset's own "skills" are LinkedIn's 35 job-function categories (such as "Information Technology" or "Sales"). They are not skills like Kafka or Python, so the API serves them as job functions. Real skill extraction is Phase 2.
- About 10% of postings are reposts of identical text; they are flagged (`is_repost`) and kept.
- Salary is USD only, annualized, and nulled outside 10,000-1,000,000 a year or when the range is wider than 3x (data errors such as $10,000 to $500,000); about 29% of postings have a usable salary.

## Status

Build started 2026-12-15.

**Phase 1 (data pipeline and trend API): built 2026-12-16.** Skills demonstrated and demoable from this repo: Kafka (producer, partitioning, idempotent delivery), PySpark, Delta Lake and Parquet with partitioning, a raw/cleaned lake layout, Airflow (retries, backoff, idempotent tasks), Snowflake, dbt and dimensional modeling, data-quality validation, and REST API design with caching and rate limiting.

**Phase 3 (platform): built and deployed 2026-12-17.** Skills demonstrated and demoable: Docker, GitHub Actions CI, Terraform and Kubernetes on Google Cloud (GKE), automated testing, and observability with Prometheus, Grafana, OpenTelemetry and Tempo. There is no demo video; the live site and [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) stand in for it.

**Phase 4 (stretch): in progress.** Done and measured: LoRA fine-tune of the extractor, served from a temporary dedicated GPU endpoint (since deleted); result and cost in [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md) section 20. Not built: Modal, Temporal, Datadog.

**Phase 2 (AI layer): built and measured 2026-12-17.** Demonstrated: LLM APIs with a hard spending cap, structured-output extraction, hybrid search (Elasticsearch and pgvector), an MCP server, a LangGraph agent, and evaluation of retrieval, the agent and the extractor. The extraction answer key is model-reviewed, not hand-labeled (7 of 200 postings were reviewed by hand), so it is described as agreement with a reviewer model. Not claimed: React and Node (deliberately not part of this project; the explorer is plain HTML served by FastAPI), Spark Structured Streaming (the Spark side reads the topic in batches), continuous delivery (CI runs on every push, deployment is by script), and human-verified extraction accuracy.

Full write-up of what was built, why, what went wrong and what was measured: [docs/PROJECT_DOCUMENTATION.md](docs/PROJECT_DOCUMENTATION.md).

## License

Code: [MIT](LICENSE). The dataset keeps its own license (CC BY-SA 4.0, see Data above) and is not part of this repository.
