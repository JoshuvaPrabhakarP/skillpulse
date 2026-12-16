select
    p.role_family,
    p.company_id,
    c.company_name,
    count(*) as postings,
    count_if(not p.is_repost) as unique_postings
from {{ ref('fact_postings') }} as p
inner join {{ ref('dim_company') }} as c on p.company_id = c.company_id
where p.company_id <> -1
group by p.role_family, p.company_id, c.company_name
