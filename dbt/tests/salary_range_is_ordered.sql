select job_id, salary_min_yearly, salary_max_yearly
from {{ ref('fact_postings') }}
where salary_min_yearly > salary_max_yearly
