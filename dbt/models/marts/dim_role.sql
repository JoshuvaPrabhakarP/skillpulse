-- Sales has an extra high-priority rule, so a family can have several rules: collapse to one row.
select
    role_family,
    boolor_agg(is_tech_family) as is_tech_family,
    min(priority) as sort_order
from {{ ref('role_family_rules') }}
group by role_family
union all
select 'Other', false, 999
