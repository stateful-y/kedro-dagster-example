from __future__ import annotations

from pathlib import Path

import kedro_dagster
import pandas as pd
import pytest
from kedro.framework.project import configure_project

from .conftest import ALL_ENVS, PROJECT_PATH, _can_connect_to_postgres, reload_definitions

KEYED_PIPELINE = "companies_partitions"


def _product(job_def) -> str:
    """Return the product namespace of a job, from the name of one of its ops."""
    return next(iter(job_def.graph.nodes)).name.split("__")[0]


def _partitions_dir(env: str, product: str) -> Path:
    return PROJECT_PATH / "data" / "02_intermediate" / env / product / "preprocessed_companies"


def _job_params():
    """Build one test parameter per job run, and one per keyed job for the no-key test.

    The definitions of each environment are reloaded here, at collection time. A keyed
    job gives one parameter per partition key. Keyed jobs come first, then the other
    jobs in `dagster.yml` order, so that `data_processing` finds the partitions that
    the keyed runs wrote.
    """
    runs, no_key = [], []
    for env in ALL_ENVS:
        definitions_module = reload_definitions(env)
        configure_project("kedro_dagster_example")
        location = definitions_module.dagster_code_location
        named_jobs = location.named_jobs
        assert named_jobs, f"No Dagster jobs found for env={env}"

        keyed = {key: job for key, job in named_jobs.items() if KEYED_PIPELINE in key}
        others = {key: job for key, job in named_jobs.items() if KEYED_PIPELINE not in key}
        for key, job_def in keyed.items():
            for partition_key in job_def.partitions_def.get_partition_keys():
                runs.append(
                    pytest.param(env, key, partition_key, location, id=f"{env}-{key}-{partition_key}"),
                )
            no_key.append(pytest.param(env, key, location, id=f"{env}-{key}"))
        for key in others:
            runs.append(pytest.param(env, key, None, location, id=f"{env}-{key}"))
    return runs, no_key


RUN_PARAMS, NO_KEY_PARAMS = _job_params()


def _execute(location, job_def, partition_key=None):
    return kedro_dagster.execute_in_process(
        job_def,
        location.kedro_runs,
        resources=location.named_resources,
        partition_key=partition_key,
        raise_on_error=True,
    )


def _file_times(folder: Path) -> dict[str, int]:
    if not folder.exists():
        return {}
    return {path.name: path.stat().st_mtime_ns for path in folder.iterdir()}


@pytest.mark.parametrize("env,job_key,partition_key,location", RUN_PARAMS)
def test_all_dagster_jobs_run_for_all_envs(env, job_key, partition_key, location):
    job_def = location.named_jobs[job_key]

    # If this is the dev environment, the model_tuning pipeline relies on an
    # Optuna StudyDataset backed by PostgreSQL. When Postgres is not
    # available (e.g. on a developer machine without Docker running), we
    # skip these tests rather than fail the suite.
    if env == "dev" and "model_tuning" in job_key and not _can_connect_to_postgres():
        pytest.skip("Postgres is not available; skipping dev environment tests for `model_tuning`.")

    product = _product(job_def)
    partitions_dir = _partitions_dir(env, product)

    if partition_key is not None:
        before = _file_times(partitions_dir)
        _execute(location, job_def, partition_key)
        after = _file_times(partitions_dir)
        written = {name for name, mtime in after.items() if before.get(name) != mtime}
        assert written == {partition_key}
        return

    if "data_processing" in job_key:
        # Write the partitions that are missing, so that this test also passes when
        # it is selected alone.
        keyed_job = location.named_jobs[job_key.replace("data_processing", KEYED_PIPELINE)]
        for key in keyed_job.partitions_def.get_partition_keys():
            if not (partitions_dir / key).exists():
                _execute(location, keyed_job, key)

    if "data_processing" in job_key:
        # Remove the table of an earlier run, so the row check below reads this run's table.
        partitions_dir.with_suffix(".pq").unlink(missing_ok=True)

    _execute(location, job_def)

    if "data_processing" in job_key:
        expected_rows = sum(len(pd.read_csv(partitions_dir / key)) for key in ("10.csv", "20.csv", "30.csv"))
        preprocessed = pd.read_parquet(partitions_dir.with_suffix(".pq"))
        assert len(preprocessed) == expected_rows


@pytest.mark.parametrize("env,job_key,location", NO_KEY_PARAMS)
def test_keyed_jobs_refuse_a_run_with_no_key(env, job_key, location):
    """The helper refuses a keyed job with no partition key, before any run exists."""
    job_def = location.named_jobs[job_key]
    with pytest.raises(ValueError, match="A partition key is required"):
        _execute(location, job_def)
