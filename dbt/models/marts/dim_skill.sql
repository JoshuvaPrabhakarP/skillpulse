-- Every skill any posting was found to name. Names are the extractor's canonical spellings.
select
    skill_name,
    count(distinct job_id) as postings
from {{ ref('stg_posting_skills') }}
group by skill_name
