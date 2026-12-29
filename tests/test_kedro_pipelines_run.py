import importlib
import os
import shutil

import pandas as pd
import pytest
from kedro.framework.project import configure_project
from kedro.framework.session import KedroSession

from .conftest import (
    ALL_ENVS,
    PARTITION_KEYS,
    PROJECT_PATH,
    _can_connect_to_postgres,
    _partitions_dir,
    reload_project_modules,
)


def _env_tag_pipeline_params():
    """Build one (env, tag, pipeline_name) parameter per run.

    `companies_partitions` and `data_processing` run every product of the environment
    in one run, so they get one parameter per env with no tag. `data_science` and
    `model_tuning` run once per product tag, read from the settings of each env.
    """
    params = []
    for env in ALL_ENVS:
        os.environ["KEDRO_ENV"] = env
        settings_mod = importlib.reload(importlib.import_module("kedro_dagster_example.settings"))

        for pipeline_name in ("companies_partitions", "data_processing"):
            params.append(pytest.param(env, None, pipeline_name, id=f"{env}-{pipeline_name}"))

        tagged_pipeline_names = ["data_science"]
        if env in ("local", "dev"):
            tagged_pipeline_names.append("model_tuning")
        for tag in settings_mod.DYNAMIC_PIPELINES_MAPPING:
            for pipeline_name in tagged_pipeline_names:
                params.append(pytest.param(env, tag, pipeline_name, id=f"{env}-{tag}-{pipeline_name}"))

    return params


def test_registry_defaults_to_local_without_kedro_env(monkeypatch):
    # Plain `kedro run` with no KEDRO_ENV uses the conf of `local`, so the registry must
    # register the pipelines of `local`, including model_tuning.
    monkeypatch.delenv("KEDRO_ENV", raising=False)
    configure_project("kedro_dagster_example")
    registry = importlib.reload(importlib.import_module("kedro_dagster_example.pipeline_registry"))

    assert registry.KEDRO_ENV == "local"
    assert "model_tuning" in registry.register_pipelines()


@pytest.mark.parametrize("env", ["staging", "prod"])
def test_registry_leaves_out_model_tuning(monkeypatch, env):
    # `staging` and `prod` do not run model_tuning, so their registry does not register it.
    monkeypatch.setenv("KEDRO_ENV", env)
    configure_project("kedro_dagster_example")
    registry = importlib.reload(importlib.import_module("kedro_dagster_example.pipeline_registry"))

    assert set(registry.register_pipelines()) == {
        "__default__",
        "companies_partitions",
        "data_processing",
        "data_science",
    }


@pytest.mark.parametrize("env,tag,pipeline_name", _env_tag_pipeline_params())
def test_all_pipelines_run_for_all_tags(env, tag, pipeline_name):
    # Ensure modules reflect the selected env
    reload_project_modules(env)

    # Create a Kedro session with the chosen env and run each pipeline once
    # Each pipeline definition already expands across namespaces/variants
    configure_project("kedro_dagster_example")

    # If this is the dev environment, the model_tuning pipeline relies on an
    # Optuna StudyDataset backed by PostgreSQL. When Postgres is not available
    # (e.g. on a developer machine without Docker running), we skip these tests
    # rather than fail the suite.
    if env == "dev" and pipeline_name == "model_tuning":
        # Re-evaluate the Postgres availability mark here to avoid importing
        # the helper directly in this module.
        if not _can_connect_to_postgres():
            pytest.skip("Postgres is not available; skipping dev environment tests for `model_tuning`.")

    products = list(importlib.import_module("kedro_dagster_example.settings").DYNAMIC_PIPELINES_MAPPING)
    if pipeline_name == "data_processing":
        # Remove the outputs of earlier runs, so the checks below read this run's files.
        for product in products:
            shutil.rmtree(_partitions_dir(env, product), ignore_errors=True)
            _partitions_dir(env, product).with_suffix(".pq").unlink(missing_ok=True)

    with KedroSession.create(project_path=PROJECT_PATH, env=env) as session:
        if pipeline_name == "data_processing":
            # A KedroSession allows one run only, so the partitions that
            # data_processing reads are written in the same run. The test then
            # also passes when it is selected alone.
            run_kwargs = {"pipeline_names": ["companies_partitions", "data_processing"]}
        else:
            run_kwargs = {"pipeline_name": pipeline_name}
        if tag is not None:
            run_kwargs["tags"] = [tag]
        session.run(**run_kwargs)

    if pipeline_name == "data_processing":
        for product in products:
            partitions_dir = _partitions_dir(env, product)
            assert sorted(path.name for path in partitions_dir.iterdir()) == PARTITION_KEYS
            expected_rows = sum(len(pd.read_csv(partitions_dir / key)) for key in PARTITION_KEYS)
            assert len(pd.read_parquet(partitions_dir.with_suffix(".pq"))) == expected_rows
