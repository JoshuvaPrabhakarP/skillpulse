-- Grain: one row per job posting.
select
    p.job_id,
    p.title,
    p.job_posting_url,
    coalesce(p.company_id, -1) as company_id,
    r.role_family,
    p.listed_date,
    p.listed_at,
    p.location,
    p.work_type,
    p.experience_level,
    p.remote_allowed,
    p.pay_period,
    p.salary_min_yearly,
    p.salary_max_yearly,
    p.salary_mid_yearly,
    p.views,
    p.applies,
    p.has_description,
    p.description_hash,
    -- the same company reposts identical text many times; flag every copy after the first
    row_number() over (partition by p.description_hash order by p.listed_at, p.job_id) > 1 as is_repost
from {{ ref('stg_postings') }} as p
inner join {{ ref('int_posting_roles') }} as r on p.job_id = r.job_id
