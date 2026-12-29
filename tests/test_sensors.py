"""Unit tests of the ordering sensors, on stub jobs and an ephemeral Dagster instance.

The stub jobs are named `<env>__<key>`, like the jobs that kedro-dagster builds, with
an environment and a namespace that match none of the project's: no test here is
selected by `pytest -k <env>`. `tests_sensors` of the noxfile runs this module once.
"""

from __future__ import annotations

import dagster as dg
import pytest

from kedro_dagster_example.sensors import build_sensors, pair_jobs

KEYS = ["10.csv", "20.csv", "30.csv"]
KEYED_KEY = "shop_companies_partitions_v1"
PROCESSING_KEY = "shop_data_processing_v1"
TRAINING_KEY = "shop_data_science_v1"


@dg.op(config_schema={"fail": dg.Field(bool, default_value=False)})
def stub_step(context) -> None:
    if context.op_config["fail"]:
        raise RuntimeError("stub failure")


def _stub_job(key: str, partitions_def: dg.PartitionsDefinition | None = None) -> dg.JobDefinition:
    @dg.job(name=f"qa__{key}", partitions_def=partitions_def)
    def stub():
        stub_step()

    return stub


def _named_jobs() -> dict[str, dg.JobDefinition]:
    return {
        KEYED_KEY: _stub_job(KEYED_KEY, dg.StaticPartitionsDefinition(KEYS)),
        PROCESSING_KEY: _stub_job(PROCESSING_KEY),
        TRAINING_KEY: _stub_job(TRAINING_KEY),
    }


class _StubCodeLocation:
    """The two attributes of `DagsterCodeLocation` that `build_sensors` reads."""

    def __init__(self, named_jobs, named_schedules=None):
        self.named_jobs = named_jobs
        self.named_schedules = named_schedules or {}


@pytest.fixture
def jobs():
    return _named_jobs()


@pytest.fixture
def instance():
    with dg.DagsterInstance.ephemeral() as ephemeral:
        yield ephemeral


@pytest.fixture
def sensors(jobs):
    collector, trainer = build_sensors(_StubCodeLocation(jobs))
    return collector, trainer


def _run(job: dg.JobDefinition, instance, *, partition_key=None, fail=False) -> dg.ExecuteInProcessResult:
    return job.execute_in_process(
        instance=instance,
        partition_key=partition_key,
        run_config={"ops": {"stub_step": {"config": {"fail": fail}}}},
        raise_on_error=False,
    )


def _run_keys(jobs, instance, keys=KEYS, failing=()) -> list[str]:
    """Run the keyed stub job once per key, and return the run ids."""
    return [_run(jobs[KEYED_KEY], instance, partition_key=key, fail=key in failing).run_id for key in keys]


def _record_started_keyed_run(jobs, instance, key: str) -> dg.DagsterRun:
    return instance.create_run_for_job(
        job_def=jobs[KEYED_KEY],
        status=dg.DagsterRunStatus.STARTED,
        tags={"dagster/partition": key},
    )


def _mark_succeeded(instance, run: dg.DagsterRun) -> None:
    instance.handle_run_event(
        run.run_id,
        dg.DagsterEvent(
            event_type_value=dg.DagsterEventType.RUN_SUCCESS.value,
            job_name=run.job_name,
            message="Marked as succeeded by the test.",
        ),
    )


def _evaluate_collector(collector, instance):
    return collector(dg.build_sensor_context(instance=instance))


# Collector: requests


def test_collector_requests_a_run_when_every_key_succeeded_and_no_collection_exists(jobs, instance, sensors):
    run_ids = _run_keys(jobs, instance)

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.RunRequest)
    assert result.partition_key is None
    assert set(result.run_key.split(",")) == set(run_ids)


def test_collector_run_key_holds_only_the_keyed_runs_newer_than_the_last_collection(jobs, instance, sensors):
    older_ids = _run_keys(jobs, instance)
    _run(jobs[PROCESSING_KEY], instance)
    newer_ids = _run_keys(jobs, instance)

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.RunRequest)
    assert set(result.run_key.split(",")) == set(newer_ids)
    assert not set(result.run_key.split(",")) & set(older_ids)


def test_collector_requests_a_run_after_a_failed_collection_and_newer_keyed_runs(jobs, instance, sensors):
    _run_keys(jobs, instance)
    assert not _run(jobs[PROCESSING_KEY], instance, fail=True).success
    newer_ids = _run_keys(jobs, instance)

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.RunRequest)
    assert set(result.run_key.split(",")) == set(newer_ids)


# Collector: skips


def test_collector_skips_when_a_key_failed(jobs, instance, sensors):
    _run_keys(jobs, instance, failing=("30.csv",))

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert "30.csv" in result.skip_message
    assert "10.csv" not in result.skip_message


def test_collector_skips_when_a_key_is_still_running(jobs, instance, sensors):
    _run_keys(jobs, instance, keys=["10.csv", "20.csv"])
    _record_started_keyed_run(jobs, instance, "30.csv")

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert "30.csv" in result.skip_message
    assert "10.csv" not in result.skip_message


def test_collector_skips_when_a_key_has_no_run(jobs, instance, sensors):
    _run_keys(jobs, instance, keys=["10.csv", "20.csv"])

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert "30.csv" in result.skip_message
    assert "20.csv" not in result.skip_message


def test_collector_skips_when_a_key_has_only_a_success_older_than_the_last_collection(jobs, instance, sensors):
    # A later day: every key was collected once, then two keys succeeded again and
    # the third key failed. Its older success was already collected, so it waits.
    _run_keys(jobs, instance)
    _run(jobs[PROCESSING_KEY], instance)
    _run_keys(jobs, instance, failing=("30.csv",))

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert "30.csv" in result.skip_message
    assert "10.csv" not in result.skip_message
    assert "20.csv" not in result.skip_message


def test_collector_skips_when_newer_runs_of_other_keys_are_in_progress(jobs, instance, sensors):
    # A tick where 30.csv failed, so no collection. On the next tick 30.csv succeeds
    # first while the newer runs of 10.csv and 20.csv are still writing. Their older
    # successes must not count, or the table would mix two days.
    _run_keys(jobs, instance, keys=["10.csv", "20.csv"])
    _run_keys(jobs, instance, keys=["30.csv"], failing=("30.csv",))
    for key in ("10.csv", "20.csv"):
        _record_started_keyed_run(jobs, instance, key)
    _run_keys(jobs, instance, keys=["30.csv"])

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert "10.csv" in result.skip_message
    assert "20.csv" in result.skip_message
    assert "30.csv" not in result.skip_message


def test_collector_skips_once_the_requested_collection_exists(jobs, instance, sensors):
    _run_keys(jobs, instance)
    assert isinstance(_evaluate_collector(sensors[0], instance), dg.RunRequest)
    _run(jobs[PROCESSING_KEY], instance)

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert all(key in result.skip_message for key in KEYS)


def test_collector_skips_after_a_failed_collection_with_no_newer_keyed_run(jobs, instance, sensors):
    _run_keys(jobs, instance)
    assert not _run(jobs[PROCESSING_KEY], instance, fail=True).success

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert all(key in result.skip_message for key in KEYS)


def test_collector_skips_keyed_runs_created_before_a_collection_launched_by_hand(jobs, instance, sensors):
    # The keyed runs of a tick start, then someone launches data_processing by hand,
    # then the keyed runs succeed. They were created before the hand-launched run, so
    # they do not count, even though they finished after it.
    started = [_record_started_keyed_run(jobs, instance, key) for key in KEYS]
    _run(jobs[PROCESSING_KEY], instance)
    for run in started:
        _mark_succeeded(instance, run)
    assert all(instance.get_run_by_id(run.run_id).status == dg.DagsterRunStatus.SUCCESS for run in started)

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert all(key in result.skip_message for key in KEYS)


def test_collector_skips_keys_that_only_asset_runs_rebuilt(jobs, instance, sensors):
    # A key rebuilt from its asset page runs under Dagster's asset job, not the keyed
    # job, so it does not count.
    for key in KEYS:
        instance.add_run(
            dg.DagsterRun(job_name="__ASSET_JOB", status=dg.DagsterRunStatus.SUCCESS, tags={"dagster/partition": key})
        )

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert all(key in result.skip_message for key in KEYS)


def test_collector_skips_runs_of_another_keyed_job_with_the_same_keys(jobs, instance, sensors):
    # In staging and prod, the keyed jobs of the two products share the keys.
    other_keyed = _stub_job("other_companies_partitions_v1", dg.StaticPartitionsDefinition(KEYS))
    for key in KEYS:
        _run(other_keyed, instance, partition_key=key)

    result = _evaluate_collector(sensors[0], instance)

    assert isinstance(result, dg.SkipReason)
    assert all(key in result.skip_message for key in KEYS)


# Collector: repeated evaluation


def test_collector_repeats_the_same_run_key_until_a_newer_keyed_run_succeeds(jobs, instance, sensors):
    _run_keys(jobs, instance)

    first = _evaluate_collector(sensors[0], instance)
    second = _evaluate_collector(sensors[0], instance)

    assert isinstance(first, dg.RunRequest)
    assert isinstance(second, dg.RunRequest)
    assert first.run_key == second.run_key


# Training sensor


def _evaluate_trainer(trainer, instance, result: dg.ExecuteInProcessResult):
    event = result.get_run_success_event() if result.success else result.get_run_failure_event()
    context = dg.build_run_status_sensor_context(
        sensor_name=trainer.name,
        dagster_event=event,
        dagster_instance=instance,
        dagster_run=instance.get_run_by_id(result.run_id),
    )
    return trainer(context)


def test_trainer_requests_a_run_after_a_successful_collection(jobs, instance, sensors):
    collection = _run(jobs[PROCESSING_KEY], instance)

    result = _evaluate_trainer(sensors[1], instance, collection)

    assert isinstance(result, dg.RunRequest)
    # One run key per data_processing run: the sensor daemon drops a repeated key.
    assert result.run_key == collection.run_id


def test_trainer_monitors_only_the_data_processing_job(jobs, instance, sensors):
    # Under the daemon, the sensor reads run events after its cursor. A direct call
    # skips the job filter, so this test evaluates two ticks instead.
    trainer = sensors[1]
    repository = dg.Definitions(jobs=list(jobs.values()), sensors=list(sensors)).get_repository_def()
    first = trainer.evaluate_tick(dg.build_sensor_context(instance=instance, repository_def=repository))
    _run_keys(jobs, instance)
    collection = _run(jobs[PROCESSING_KEY], instance)

    second = trainer.evaluate_tick(
        dg.build_sensor_context(instance=instance, repository_def=repository, cursor=first.cursor)
    )

    assert [request.run_key for request in second.run_requests] == [collection.run_id]


def test_trainer_skips_a_failed_collection(jobs, instance, sensors):
    collection = _run(jobs[PROCESSING_KEY], instance, fail=True)
    assert not collection.success

    result = _evaluate_trainer(sensors[1], instance, collection)

    assert isinstance(result, dg.SkipReason)


# Sensor names, targets and default status


def test_sensor_names_and_targets(jobs, sensors):
    collector, trainer = sensors

    assert collector.name == f"collect_{jobs[PROCESSING_KEY].name}"
    assert trainer.name == f"train_{jobs[TRAINING_KEY].name}"
    assert collector.job_name == jobs[PROCESSING_KEY].name
    assert trainer.job_name == jobs[TRAINING_KEY].name


def test_sensors_are_stopped_by_default_without_a_schedule_of_the_keyed_job(sensors):
    assert all(sensor.default_status == dg.DefaultSensorStatus.STOPPED for sensor in sensors)


def test_sensors_are_running_by_default_with_a_schedule_of_the_keyed_job(jobs):
    schedule = dg.build_schedule_from_partitioned_job(jobs[KEYED_KEY], cron_schedule="30 2 * * *")
    location = _StubCodeLocation(jobs, {"daily": schedule})

    assert all(sensor.default_status == dg.DefaultSensorStatus.RUNNING for sensor in build_sensors(location))


# Job pairing


def test_pair_jobs_returns_one_triple_per_keyed_job(jobs):
    assert pair_jobs(jobs) == [(jobs[KEYED_KEY], jobs[PROCESSING_KEY], jobs[TRAINING_KEY])]


def test_pair_jobs_rejects_a_keyed_job_with_a_missing_partner(jobs):
    del jobs[TRAINING_KEY]

    with pytest.raises(ValueError, match=f"'{KEYED_KEY}' has no partner job '{TRAINING_KEY}'"):
        pair_jobs(jobs)


def test_pair_jobs_rejects_a_partitioned_job_whose_key_breaks_the_convention(jobs):
    jobs["shop_companies_v1"] = _stub_job("shop_companies_v1", dg.StaticPartitionsDefinition(KEYS))

    with pytest.raises(ValueError, match="'shop_companies_v1' has a partition definition"):
        pair_jobs(jobs)
