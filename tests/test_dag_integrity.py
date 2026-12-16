"""Runs only where Airflow is installed (inside the Airflow container)."""
import pytest

# our own ./airflow folder is importable on the host, so test for a module only real Airflow has
pytest.importorskip("airflow.dag_processing.dagbag")
from airflow.dag_processing.dagbag import DagBag  # noqa: E402


@pytest.fixture(scope="module")
def dag():
    bag = DagBag(dag_folder="airflow/dags")
    assert not bag.import_errors, bag.import_errors
    return bag.get_dag("skillpulse_pipeline")


def test_task_order_gates_on_quality(dag):
    assert [t.task_id for t in dag.topological_sort()] == ["raw_ingest", "clean", "quality_checks", "load_snowflake", "dbt_build"]


def test_nothing_is_loaded_unless_quality_checks_pass(dag):
    assert dag.get_task("load_snowflake").upstream_task_ids == {"quality_checks"}


def test_models_are_only_built_after_the_load(dag):
    assert dag.get_task("dbt_build").upstream_task_ids == {"load_snowflake"}


def test_reference_data_dag_is_manual_only():
    bag = DagBag(dag_folder="airflow/dags")
    seeds = bag.get_dag("skillpulse_reference_data")
    assert type(seeds.timetable).__name__ == "NullTimetable" and [t.task_id for t in seeds.tasks] == ["dbt_seed"]


def test_every_task_retries_with_backoff_and_a_timeout(dag):
    for t in dag.tasks:
        assert t.retries >= 3 and t.retry_exponential_backoff and t.execution_timeout


def test_runs_cannot_overlap_and_do_not_backfill(dag):
    assert dag.max_active_runs == 1 and dag.catchup is False
