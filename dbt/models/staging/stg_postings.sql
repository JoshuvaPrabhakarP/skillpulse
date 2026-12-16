-- One row per posting, straight from the loaded table; only derives what every mart needs.
select
    job_id,
    company_id,
    company_name,
    title,
    description_hash,
    has_description,
    location,
    listed_at,
    listed_date,
    work_type,
    experience_level,
    remote_allowed,
    views,
    applies,
    pay_period,
    salary_min_yearly,
    salary_max_yearly,
    (salary_min_yearly + salary_max_yearly) / 2 as salary_mid_yearly,
    is_tech_role,
    kafka_offset
from {{ source('raw', 'postings') }}
