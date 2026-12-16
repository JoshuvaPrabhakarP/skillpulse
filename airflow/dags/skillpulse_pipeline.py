"""SkillPulse pipeline: Kafka -> raw Delta -> cleaned Delta -> quality gate -> Snowflake -> skill extraction -> dbt models + tests.

Every step is safe to re-run (insert-only / upsert MERGE), which is what makes the
retries below harmless: a task that died half-way can simply run again.
"""
from datetime import datetime, timedelta

from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

default_args = {
    "owner": "josh",
    "retries": 3,
    "retry_delay": timedelta(seconds=30),
    "retry_exponential_backoff": True,   # 30s, 60s, 120s ... so a briefly-down broker gets time to recover
    "max_retry_delay": timedelta(minutes=5),
    "execution_timeout": timedelta(minutes=30),
}

with DAG(
    dag_id="skillpulse_pipeline",
    start_date=datetime(2026, 12, 15),
    schedule="@daily",
    catchup=False,
    max_active_runs=1,   # two runs writing the same Delta tables at once would conflict
    default_args=default_args,
    tags=["skillpulse", "phase1"],
) as dag:
    run = lambda module, *args: f"python -m spark.{module} {' '.join(args)}"  # noqa: E731

    raw_ingest = BashOperator(task_id="raw_ingest", cwd="/opt/project", bash_command=run("raw_ingest"))
    clean = BashOperator(task_id="clean", cwd="/opt/project", bash_command=run("clean"))
    quality_checks = BashOperator(
        task_id="quality_checks", cwd="/opt/project",
        bash_command=run("quality", '--run-id "{{ run_id }}"'))

    load_snowflake = BashOperator(
        task_id="load_snowflake", cwd="/opt/project",
        bash_command=run("snowflake_load", '--run-id "{{ run_id }}"'))

    # Baseline dictionary extractor over every posting; replaces its own rows in one transaction.
    extract_skills = BashOperator(
        task_id="extract_skills", cwd="/opt/project", bash_command="python -m extraction.extract_skills")

    # Seeds (reference tables) are loaded by the separate manual DAG; here only models + tests run.
    dbt_build = BashOperator(
        task_id="dbt_build", cwd="/opt/project",
        bash_command="/home/airflow/dbt-venv/bin/dbt build --project-dir dbt --profiles-dir dbt --exclude resource_type:seed")

    # Quality is a gate: nothing reaches the warehouse unless every error-level check passed.
    raw_ingest >> clean >> quality_checks >> load_snowflake >> extract_skills >> dbt_build
