-- Skills for the extractor named in vars.skill_extractor. Several extractors can coexist in the
-- source table (baseline now, an LLM later); the marts read exactly one.
select
    job_id,
    skill as skill_name
from {{ source('raw', 'posting_skills') }}
where extractor = '{{ var("skill_extractor") }}'
