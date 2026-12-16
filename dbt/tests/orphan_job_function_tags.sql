{{ config(severity='warn') }}
-- Known data issue, tracked not fixed: tags whose posting is not in our dataset.
select f.job_id
from {{ ref('stg_job_functions') }} as f
left join {{ ref('stg_postings') }} as p on f.job_id = p.job_id
where p.job_id is null
