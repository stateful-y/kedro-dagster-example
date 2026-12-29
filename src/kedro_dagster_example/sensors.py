"""Sensors that launch the jobs with no key after the keyed jobs.

Each keyed job (`companies_partitions`) runs once per partition key. Its partner jobs
run with no key, in this order:

1. The collector sensor requests the `data_processing` job once the latest run of every
   key of the keyed job has succeeded and was created after the latest `data_processing`
   run.
2. The training sensor requests the `data_science` job when a `data_processing` run
   succeeds.

The sensors read runs of these jobs only. An asset run (Dagster's `__ASSET_JOB`) does
not count, so re-run a failed key from the Partitions tab of the keyed job, not from the
asset page.

The sensors are built from the code location, so this module holds no environment
name. They run by default where a schedule launches the keyed job, and are stopped by
default elsewhere.
"""

from __future__ import annotations

from collections.abc import Mapping

import dagster as dg

KEYED_PIPELINE = "companies_partitions"
PROCESSING_PIPELINE = "data_processing"
TRAINING_PIPELINE = "data_science"
PARTITION_TAG = "dagster/partition"


def pair_jobs(
    named_jobs: Mapping[str, dg.JobDefinition],
) -> list[tuple[dg.JobDefinition, dg.JobDefinition, dg.JobDefinition]]:
    """Pair each keyed job with its `data_processing` and `data_science` jobs.

    A keyed job is a job with a partition definition whose `dagster.yml` key contains
    `companies_partitions`. Its partners are the jobs whose keys replace that part with
    `data_processing` and with `data_science`. Every job with a partition definition
    must be a keyed job: with another key, no sensor would launch its partners.

    Parameters
    ----------
    named_jobs : Mapping[str, dg.JobDefinition]
        Jobs keyed by their `dagster.yml` key, as in `DagsterCodeLocation.named_jobs`.

    Returns
    -------
    list[tuple[dg.JobDefinition, dg.JobDefinition, dg.JobDefinition]]
        One `(keyed, processing, training)` triple per keyed job.

    Raises
    ------
    ValueError
        If a job with a partition definition has a key that does not contain
        `companies_partitions`, or if a keyed job has no `data_processing` or no
        `data_science` partner.
    """
    triples = []
    for key, job in named_jobs.items():
        if job.partitions_def is None:
            continue
        if KEYED_PIPELINE not in key:
            raise ValueError(
                f"The job '{key}' has a partition definition, but its key does not contain "
                f"'{KEYED_PIPELINE}', so no sensor would launch its partner jobs. Rename it "
                f"so that its key contains '{KEYED_PIPELINE}'."
            )
        partners = []
        for pipeline in (PROCESSING_PIPELINE, TRAINING_PIPELINE):
            partner_key = key.replace(KEYED_PIPELINE, pipeline)
            if partner_key not in named_jobs:
                raise ValueError(
                    f"The keyed job '{key}' has no partner job '{partner_key}' in dagster.yml. "
                    f"Declare it, or remove the keyed job."
                )
            partners.append(named_jobs[partner_key])
        triples.append((job, *partners))
    return triples


def _latest_run_record(instance: dg.DagsterInstance, filters: dg.RunsFilter):
    records = instance.get_run_records(filters=filters, limit=1)
    return records[0] if records else None


def _build_collector_sensor(
    keyed: dg.JobDefinition,
    processing: dg.JobDefinition,
    default_status: dg.DefaultSensorStatus,
) -> dg.SensorDefinition:
    partition_keys = keyed.partitions_def.get_partition_keys()

    @dg.sensor(
        name=f"collect_{processing.name}",
        job=processing,
        minimum_interval_seconds=60,
        default_status=default_status,
        description=(
            f"Requests a run of {processing.name} once the latest run of every key of {keyed.name} "
            f"has succeeded and was created after the latest run of {processing.name}."
        ),
    )
    def collector(context: dg.SensorEvaluationContext):
        instance = context.instance
        latest_processing = _latest_run_record(instance, dg.RunsFilter(job_name=processing.name))

        run_ids, waiting = [], []
        for partition_key in partition_keys:
            # The latest run of the key in any status, so that a newer run that is
            # queued, in progress or failed hides an older success of the same key.
            latest_keyed = _latest_run_record(
                instance,
                dg.RunsFilter(job_name=keyed.name, tags={PARTITION_TAG: partition_key}),
            )
            # Run records are numbered in creation order, so a keyed run counts only
            # when it was created after the latest data_processing run, in any status.
            if (
                latest_keyed is None
                or latest_keyed.dagster_run.status != dg.DagsterRunStatus.SUCCESS
                or (latest_processing is not None and latest_keyed.storage_id < latest_processing.storage_id)
            ):
                waiting.append(partition_key)
            else:
                run_ids.append(latest_keyed.dagster_run.run_id)

        if waiting:
            return dg.SkipReason(
                f"Waiting for the latest run of {keyed.name} to succeed, created after the latest "
                f"run of {processing.name}, for the keys: {', '.join(waiting)}."
            )
        # The same keyed runs give the same run key, so the sensor daemon drops a
        # repeated request until a newer keyed run succeeds for every key.
        return dg.RunRequest(run_key=",".join(run_ids))

    return collector


def _build_training_sensor(
    processing: dg.JobDefinition,
    training: dg.JobDefinition,
    default_status: dg.DefaultSensorStatus,
) -> dg.SensorDefinition:
    @dg.run_status_sensor(
        name=f"train_{training.name}",
        run_status=dg.DagsterRunStatus.SUCCESS,
        monitored_jobs=[processing],
        request_job=training,
        default_status=default_status,
        description=f"Requests a run of {training.name} when a run of {processing.name} succeeds.",
    )
    def trainer(context: dg.RunStatusSensorContext):
        # Under the sensor daemon, `run_status=SUCCESS` already filters out the other
        # runs, so this check never triggers there. It is here so that a direct call
        # of the sensor, as in the unit tests, also refuses a run that did not succeed.
        if context.dagster_run.status != dg.DagsterRunStatus.SUCCESS:
            return dg.SkipReason(
                f"Run {context.dagster_run.run_id} of {processing.name} has the status "
                f"{context.dagster_run.status.value}, not SUCCESS."
            )
        return dg.RunRequest(run_key=context.dagster_run.run_id)

    return trainer


def build_sensors(dagster_code_location) -> list[dg.SensorDefinition]:
    """Build the collector and training sensors of each keyed job.

    Parameters
    ----------
    dagster_code_location : kedro_dagster.DagsterCodeLocation
        Translated Kedro project.

    Returns
    -------
    list[dg.SensorDefinition]
        Two sensors per keyed job: `collect_<data_processing job name>` and
        `train_<data_science job name>`. They are running by default when a schedule
        targets the keyed job, and stopped by default otherwise.
    """
    scheduled_job_names = {schedule.job_name for schedule in dagster_code_location.named_schedules.values()}
    sensors = []
    for keyed, processing, training in pair_jobs(dagster_code_location.named_jobs):
        default_status = (
            dg.DefaultSensorStatus.RUNNING if keyed.name in scheduled_job_names else dg.DefaultSensorStatus.STOPPED
        )
        sensors.append(_build_collector_sensor(keyed, processing, default_status))
        sensors.append(_build_training_sensor(processing, training, default_status))
    return sensors
