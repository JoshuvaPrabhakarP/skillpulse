"""Loads the small reference tables (role rules, function names, job-function tags) with dbt seed.

Manual only: these change rarely, and the 213k-row tag file takes about 40s to load, so the
daily pipeline skips them (dbt build --exclude resource_type:seed).
"""
from datetime import datetime

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

with DAG(
    dag_id="skillpulse_reference_data",
    start_date=datetime(2026, 12, 15),
    schedule=None,
    catchup=False,
    default_args={"owner": "josh", "retries": 2},
    tags=["skillpulse", "phase1"],
) as dag:
    BashOperator(
        task_id="dbt_seed", cwd="/opt/project",
        bash_command="/home/airflow/dbt-venv/bin/dbt seed --project-dir dbt --profiles-dir dbt")
