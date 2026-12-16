select job_id, skill_name, count(*) as n
from {{ ref('bridge_posting_skill') }}
group by job_id, skill_name
having count(*) > 1
