-- Many-to-many: a posting names several skills. Only postings that exist in the fact table.
select distinct
    s.job_id,
    s.skill_name
from {{ ref('stg_posting_skills') }} as s
inner join {{ ref('fact_postings') }} as p on s.job_id = p.job_id
