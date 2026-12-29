import importlib
import os

import pytest
from kedro.framework.project import configure_project
from kedro.framework.session import KedroSession

from .conftest import ALL_ENVS, PROJECT_PATH, _can_connect_to_postgres, reload_project_modules


def _env_tag_pipeline_triplets():
    """Build (env, tag, pipeline_name) triplets by inspecting settings per env.

    We reload the settings module for each env to read the available tags and
    derive the associated pipeline names for that environment.
    """
    triplets = []
    for env in ALL_ENVS:
        os.environ["KEDRO_ENV"] = env
        settings_mod = importlib.import_module("kedro_dagster_example.settings")
        importlib.reload(settings_mod)

        # Pipelines are registered in pipeline_registry; choose names per env.
        # companies_partitions writes the partitions that data_processing reads.
        pipeline_names = ["companies_partitions", "data_processing", "data_science"]
        if env in ("local", "dev"):
            pipeline_names.append("model_tuning")

        for tag in settings_mod.DYNAMIC_PIPELINES_MAPPING.keys():
            for pipeline_name in pipeline_names:
                triplets.append((env, tag, pipeline_name))

    return triplets


def test_registry_defaults_to_local_without_kedro_env(monkeypatch):
    # Plain `kedro run` with no KEDRO_ENV uses the conf of `local`, so the registry must
    # register the pipelines of `local`, including model_tuning.
    monkeypatch.delenv("KEDRO_ENV", raising=False)
    configure_project("kedro_dagster_example")
    registry = importlib.reload(importlib.import_module("kedro_dagster_example.pipeline_registry"))

    assert registry.KEDRO_ENV == "local"
    assert "model_tuning" in registry.register_pipelines()


@pytest.mark.parametrize("env,tag,pipeline_name", _env_tag_pipeline_triplets())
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

    with KedroSession.create(project_path=PROJECT_PATH, env=env) as session:
        if pipeline_name == "data_processing":
            # A KedroSession allows one run only, so the partitions that
            # data_processing reads are written in the same run. The test then
            # also passes when it is selected alone.
            run_kwargs = {"pipeline_names": ["companies_partitions", "data_processing"]}
        else:
            run_kwargs = {"pipeline_name": pipeline_name}
        if pipeline_name in ("data_science", "model_tuning"):
            run_kwargs["tags"] = [tag]
        session.run(**run_kwargs)
