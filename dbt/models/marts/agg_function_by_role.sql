-- "What do postings in this role family get tagged with?" (job functions, not skills)
with role_totals as (
    select role_family, count(*) as role_postings
    from {{ ref('fact_postings') }}
    group by role_family
)

select
    p.role_family,
    b.function_code,
    d.function_name,
    count(*) as postings,
    round(count(*) / t.role_postings, 4) as pct_of_role_postings
from {{ ref('fact_postings') }} as p
inner join {{ ref('bridge_posting_job_function') }} as b on p.job_id = b.job_id
inner join {{ ref('dim_job_function') }} as d on b.function_code = d.function_code
inner join role_totals as t on p.role_family = t.role_family
group by p.role_family, b.function_code, d.function_name, t.role_postings
