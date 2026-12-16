-- Reconciliation: the fact table must hold exactly the postings that were loaded.
select s.n as source_rows, f.n as fact_rows
from (select count(*) as n from {{ source('raw', 'postings') }}) as s
cross join (select count(*) as n from {{ ref('fact_postings') }}) as f
where s.n <> f.n
