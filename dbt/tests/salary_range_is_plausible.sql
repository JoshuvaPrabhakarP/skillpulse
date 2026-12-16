-- A posted pay range wider than 3x ("$10,000 to $500,000") is a data-entry or parsing error, not a real range.
select job_id, title, salary_min_yearly, salary_max_yearly
from {{ ref('fact_postings') }}
where salary_max_yearly > 3 * salary_min_yearly
