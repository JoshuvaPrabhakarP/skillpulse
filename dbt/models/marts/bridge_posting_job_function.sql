-- Many-to-many: a posting can carry several function tags. Tags whose job_id is not in our
-- postings (about 4.7k orphans in the source data) are dropped by the inner join.
select distinct
    f.job_id,
    f.function_code
from {{ ref('stg_job_functions') }} as f
inner join {{ ref('fact_postings') }} as p on f.job_id = p.job_id
inner join {{ ref('dim_job_function') }} as d on f.function_code = d.function_code
