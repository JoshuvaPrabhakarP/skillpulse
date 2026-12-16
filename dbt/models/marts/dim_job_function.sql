select function_code, function_name
from {{ ref('job_function_names') }}
