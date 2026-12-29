"""Dagster definitions."""

import os

import dagster as dg
from kedro_dagster import KedroProjectTranslator, with_kedro_hooks

from kedro_dagster_example.sensors import build_sensors

KEDRO_ENV = os.getenv("KEDRO_ENV", "local")

translator = KedroProjectTranslator(env=KEDRO_ENV)
dagster_code_location = translator.to_dagster()

# Default executor, used by asset runs. In process, because `evaluate_model`
# reads the model that `train_model` tracked with kedro-mlflow.
default_executor = with_kedro_hooks(dg.in_process_executor, dagster_code_location.kedro_runs)

defs = dg.Definitions(
    assets=list(dagster_code_location.named_assets.values()),
    resources=dagster_code_location.named_resources,
    jobs=list(dagster_code_location.named_jobs.values()),
    schedules=list(dagster_code_location.named_schedules.values()),
    sensors=[*dagster_code_location.named_sensors.values(), *build_sensors(dagster_code_location)],
    loggers=dagster_code_location.named_loggers,
    executor=default_executor,
)
