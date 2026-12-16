-- One row per company_id. A company can appear under several spellings, so take the most common
-- non-null one; an id that only ever appears without a name stays in the dimension as 'Unnamed'
-- (dropping it would orphan its postings). Postings with no company id map to the explicit
-- 'Unknown' member (-1), never a NULL key.
with names as (
    select company_id, company_name, count(*) as n
    from {{ ref('stg_postings') }}
    where company_id is not null
    group by company_id, company_name
),

best as (
    select company_id, coalesce(company_name, 'Unnamed') as company_name
    from names
    qualify row_number() over (partition by company_id order by (company_name is null), n desc, company_name) = 1
)

select company_id, company_name from best
union all
select -1, 'Unknown'
