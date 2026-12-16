select job_id, function_code, count(*) as n
from {{ ref('bridge_posting_job_function') }}
group by job_id, function_code
having count(*) > 1
