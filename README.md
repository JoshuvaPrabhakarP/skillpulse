# SkillPulse

A job-market intelligence platform that shows which skills keep recurring in job postings, by role, company and salary.

## Architecture

_Diagram to be added when Phase 1 ships._

## Metrics

| Metric | Value |
|---|---|
| Postings processed per day | TBD |
| Data-quality test pass rate | TBD |
| API p95 latency | TBD |
| Extraction accuracy (vs. hand-labeled set) | TBD |
| Retrieval Hit@10 / MRR | TBD |

## Status

Build started 2026-12-15. Currently in Phase 1 (data pipeline MVP), .
No skills are claimed yet; they will be listed here only after the phase that uses them has shipped, been tested and can be demoed.

## Data

[LinkedIn Job Postings (2023-2024)](https://www.kaggle.com/datasets/arshkon/linkedin-job-postings) by Arsh Koneru, licensed [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/). The postings were scraped from LinkedIn, so LinkedIn's terms may also apply; the raw data is not redistributed in this repo (`data/` is gitignored).
The file holds 123,849 postings listed between 2024-03-24 and 2024-04-20, so results are a snapshot by role, company and skill, not a long-term trend.
