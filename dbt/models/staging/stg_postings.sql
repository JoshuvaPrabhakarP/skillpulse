-- One row per posting, straight from the loaded table; only derives what every mart needs.
select
    job_id,
    company_id,
    company_name,
    title,
    description_hash,
    has_description,
    location,
    job_posting_url,
    listed_at,
    listed_date,
    work_type,
    experience_level,
    remote_allowed,
    views,
    applies,
    pay_period,
    -- A range wider than 3x is a data error (e.g. $10,000 to $500,000), so it is dropped, not shown.
    iff(salary_max_yearly <= 3 * salary_min_yearly, salary_min_yearly, null) as salary_min_yearly,
    iff(salary_max_yearly <= 3 * salary_min_yearly, salary_max_yearly, null) as salary_max_yearly,
    iff(salary_max_yearly <= 3 * salary_min_yearly, (salary_min_yearly + salary_max_yearly) / 2, null) as salary_mid_yearly,
    is_tech_role,
    kafka_offset
from {{ source('raw', 'postings') }}
