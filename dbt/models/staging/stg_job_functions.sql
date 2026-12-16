-- LinkedIn's own job-function tags (35 categories such as "Sales"). These are NOT skills:
-- real skills (Kafka, Python, ...) come from the Phase 2 LLM extraction.
select
    job_id,
    skill_abr as function_code
from {{ ref('job_skills') }}
