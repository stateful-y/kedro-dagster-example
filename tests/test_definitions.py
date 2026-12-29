"""Checks of the Dagster definitions that each Kedro environment loads."""

from __future__ import annotations

from types import SimpleNamespace

import dagster as dg
import pytest
from kedro.framework.project import configure_project
from kedro_dagster import with_kedro_hooks

from kedro_dagster_example.sensors import pair_jobs

from .conftest import ALL_ENVS, reload_definitions

PARTITION_KEYS = ["10.csv", "20.csv", "30.csv"]

MULTIPROCESS = ("multiprocess", {"max_concurrent": 2})
IN_PROCESS = ("in_process", {})

# Expected jobs per environment: `dagster.yml` key -> (kind, product, executor).
# Dagster names each job `<env>__<key>`.
EXPECTED_JOBS = {
    "local": {
        "price_predictor_companies_partitions_test1": ("companies_partitions", "price_predictor", MULTIPROCESS),
        "price_predictor_data_processing_test1": ("data_processing", "price_predictor", MULTIPROCESS),
        "price_predictor_data_science_test1": ("data_science", "price_predictor", IN_PROCESS),
        "price_predictor_model_tuning_test1": ("model_tuning", "price_predictor", IN_PROCESS),
    },
    "dev": {
        "price_predictor_companies_partitions_test1": ("companies_partitions", "price_predictor", IN_PROCESS),
        "price_predictor_data_processing_test1": ("data_processing", "price_predictor", IN_PROCESS),
        "price_predictor_data_science_test1": ("data_science", "price_predictor", IN_PROCESS),
        "price_predictor_model_tuning_test1": ("model_tuning", "price_predictor", MULTIPROCESS),
    },
    "staging": {
        f"{product}__{kind}_candidate1": (kind, product, executor)
        for product in ("price_predictor", "reviews_predictor")
        for kind, executor in (
            ("companies_partitions", MULTIPROCESS),
            ("data_processing", MULTIPROCESS),
            ("data_science", IN_PROCESS),
        )
    },
    "prod": {
        f"{product}__{kind}_base": (kind, product, executor)
        for product, product_executor in (("price_predictor", IN_PROCESS), ("reviews_predictor", MULTIPROCESS))
        for kind, executor in (
            ("companies_partitions", product_executor),
            ("data_processing", product_executor),
            # evaluate_model reads the model that train_model tracked: one process.
            ("data_science", IN_PROCESS),
        )
    },
}

VARIANT = {"local": "test1", "dev": "test1", "staging": "candidate1", "prod": "base"}

DATA_PROCESSING_NODES = [
    "concatenate_preprocessed_companies_partitions_node",
    "concatenate_reviews_partitions_node",
    "concatenate_shuttless_partitions_node",
    "preprocess_shuttles_node",
    "create_model_input_table_node",
]
DATA_SCIENCE_NODES = ["split_data_node", "train_model_node", "evaluate_model_node"]
MODEL_TUNING_NODES = [
    "split_data_tuning_node",
    "create_study_node",
    "tune_model_node_0",
    "tune_model_node_1",
    "log_study_node",
]


def _expected_op_names(env: str, kind: str, product: str) -> set[str]:
    variant = VARIANT[env]
    if kind == "companies_partitions":
        return {f"{product}__preprocess_companies_node"}
    if kind == "data_processing":
        return {f"{product}__{node}" for node in DATA_PROCESSING_NODES}
    nodes = DATA_SCIENCE_NODES if kind == "data_science" else MODEL_TUNING_NODES
    return {f"{product}__{variant}__{node}" for node in nodes}


def _executor_name_and_config(executor_def: dg.ExecutorDefinition) -> tuple[str, dict]:
    """Return the executor name and its configuration, without Dagster's retry default.

    An executor that was never configured, such as `dg.in_process_executor`, runs with
    its defaults: its configuration is reported as empty.
    """
    resolve_config = getattr(executor_def.config_schema, "resolve_config", None)
    if resolve_config is None:
        return executor_def.name, {}
    resolved = resolve_config({})
    assert resolved.success, resolved.errors
    config = {key: value for key, value in resolved.value["config"].items() if key != "retries"}
    return executor_def.name, config


@pytest.fixture(scope="module", params=ALL_ENVS)
def env_defs(request):
    """Load the definitions module of one environment, once per environment."""
    env = request.param
    definitions_module = reload_definitions(env)
    configure_project("kedro_dagster_example")
    # A later reload re-runs the module in place, so keep the objects, not the module.
    loaded = SimpleNamespace(
        defs=definitions_module.defs,
        dagster_code_location=definitions_module.dagster_code_location,
    )
    return env, loaded


def test_job_set(env_defs):
    env, loaded = env_defs
    jobs = loaded.defs.get_repository_def().get_all_jobs()
    job_names = {job.name for job in jobs if job.name != "__ASSET_JOB"}

    assert job_names == {f"{env}__{key}" for key in EXPECTED_JOBS[env]}
    assert set(loaded.dagster_code_location.named_jobs) == set(EXPECTED_JOBS[env])


def test_partitions(env_defs):
    env, loaded = env_defs
    for key, job in loaded.dagster_code_location.named_jobs.items():
        kind = EXPECTED_JOBS[env][key][0]
        if kind == "companies_partitions":
            assert job.partitions_def is not None, key
            assert job.partitions_def.get_partition_keys() == PARTITION_KEYS, key
        else:
            assert job.partitions_def is None, key


def test_job_nodes(env_defs):
    env, loaded = env_defs
    for key, job in loaded.dagster_code_location.named_jobs.items():
        kind, product, _ = EXPECTED_JOBS[env][key]
        op_names = {node.name for node in job.graph.nodes}
        assert op_names == _expected_op_names(env, kind, product), key


def test_job_executors(env_defs):
    env, loaded = env_defs
    for key, job in loaded.dagster_code_location.named_jobs.items():
        expected = EXPECTED_JOBS[env][key][2]
        assert _executor_name_and_config(job.executor_def) == expected, key


def test_resources_and_definitions_executor(env_defs):
    _, loaded = env_defs
    location = loaded.dagster_code_location

    assert dict(loaded.defs.resources) == location.named_resources
    assert "io_manager" not in location.named_resources

    executor = loaded.defs.executor
    hooks_executor_type = type(with_kedro_hooks(dg.in_process_executor, location.kedro_runs))
    assert type(executor) is hooks_executor_type
    assert _executor_name_and_config(executor) == IN_PROCESS


def test_schedules(env_defs):
    env, loaded = env_defs
    # The schedules that dg.Definitions received, so a schedule left out of
    # definitions.py fails here.
    schedules = {schedule.name: schedule for schedule in loaded.defs.schedules}
    keyed_job_names = {
        f"{env}__{key}" for key, (kind, _, _) in EXPECTED_JOBS[env].items() if kind == "companies_partitions"
    }

    if env in ("local", "dev"):
        assert schedules == {}
        return

    assert {schedule.job_name for schedule in schedules.values()} == keyed_job_names
    for schedule in schedules.values():
        with dg.DagsterInstance.ephemeral() as instance:
            result = schedule.evaluate_tick(dg.build_schedule_context(instance=instance))
        assert [request.partition_key for request in result.run_requests] == PARTITION_KEYS, schedule.name


def test_assets(env_defs):
    env, loaded = env_defs
    asset_parents = {}
    for assets_def in loaded.defs.assets:
        if isinstance(assets_def, dg.AssetSpec):
            asset_parents[assets_def.key.to_user_string()] = {dep.asset_key.to_user_string() for dep in assets_def.deps}
            continue
        for asset_key, parents in assets_def.asset_deps.items():
            asset_parents[asset_key.to_user_string()] = {parent.to_user_string() for parent in parents}

    assert not [key for key in asset_parents if key.endswith("is_company_preprocessing_done")]
    products = {product for _, product, _ in EXPECTED_JOBS[env].values()}
    for product in products:
        assert asset_parents[f"{env}/{product}/preprocessed_companies"] == {
            f"{env}/{product}/preprocessed_companies_dagster_partition"
        }


def _job_name(env: str, kind: str, product: str) -> str:
    """Return the Dagster name of the job of one kind and product in an environment."""
    (key,) = [key for key, (k, p, _) in EXPECTED_JOBS[env].items() if k == kind and p == product]
    return f"{env}__{key}"


def test_sensors(env_defs):
    env, loaded = env_defs
    sensors = {sensor.name: sensor for sensor in loaded.defs.sensors}
    products = sorted({product for _, product, _ in EXPECTED_JOBS[env].values()})

    expected_targets = {}
    for product in products:
        processing = _job_name(env, "data_processing", product)
        training = _job_name(env, "data_science", product)
        expected_targets[f"collect_{processing}"] = processing
        expected_targets[f"train_{training}"] = training
    assert {name: sensor.job_name for name, sensor in sensors.items()} == expected_targets

    # Dagster has no public attribute for the jobs that a run status sensor monitors,
    # so the pairing that the sensors are built from is checked instead.
    triples = pair_jobs(loaded.dagster_code_location.named_jobs)
    assert sorted((keyed.name, processing.name, training.name) for keyed, processing, training in triples) == [
        (
            _job_name(env, "companies_partitions", product),
            _job_name(env, "data_processing", product),
            _job_name(env, "data_science", product),
        )
        for product in products
    ]

    expected_status = dg.DefaultSensorStatus.RUNNING if env in ("staging", "prod") else dg.DefaultSensorStatus.STOPPED
    assert {sensor.default_status for sensor in sensors.values()} == {expected_status}


def test_keyed_schedules_are_stopped_by_default(env_defs):
    _, loaded = env_defs
    for schedule in loaded.defs.schedules:
        assert schedule.default_status == dg.DefaultScheduleStatus.STOPPED, schedule.name


def test_r2_score_assets(env_defs):
    env, loaded = env_defs
    assets_by_key = {}
    for assets_def in loaded.defs.assets:
        keys = [assets_def.key] if isinstance(assets_def, dg.AssetSpec) else assets_def.keys
        for asset_key in keys:
            assets_by_key[asset_key.to_user_string()] = assets_def

    assert not [key for key in assets_by_key if key.endswith("/regressor")]

    variant = VARIANT[env]
    data_science_products = [product for kind, product, _ in EXPECTED_JOBS[env].values() if kind == "data_science"]
    assert data_science_products
    for product in data_science_products:
        assets_def = assets_by_key[f"{env}/{product}/{variant}/r2_score"]
        assert {node.name for node in assets_def.node_def.nodes} == _expected_op_names(env, "data_science", product)
