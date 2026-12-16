select
    role_family,
    count(*) as postings,
    count_if(not is_repost) as unique_postings,
    round(count(*) / sum(count(*)) over (), 4) as share_of_postings,
    median(salary_mid_yearly) as median_salary_mid,
    count(salary_mid_yearly) as postings_with_salary,
    round(avg(iff(remote_allowed, 1, 0)), 4) as remote_share
from {{ ref('fact_postings') }}
group by role_family
