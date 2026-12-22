"""Forest의 실제 Dagster 일정·태그·중복 방지 계약을 확인한다."""
import pytest
from dagster import DagsterInstance, DagsterRunStatus, build_schedule_context
from test_common_recovery_adoption import origin

from app.dagster.definitions import definitions
from app.services.source_features import DATASETS

#: job → (cron, run_group, 우선순위, 실행기, infra 재시도 대상인가)
JOBS = {
    "fuel_collection_job": ("0 */8 * * *", "fuel", "5", "multiprocess", False),
    **{dataset.job_name: (dataset.cron, "reference", "0", "in_process", True) for dataset in DATASETS.values()},
}


@pytest.mark.parametrize("name", JOBS)
def test_schedule_and_resource_contract(name):
    cron, group, priority, executor, idempotent = JOBS[name]
    schedule = definitions.get_schedule_def(name + "_schedule")
    job = definitions.get_job_def(name)
    assert schedule.job.name == name
    assert schedule.cron_schedule == cron
    assert schedule.execution_timezone == "Asia/Seoul"
    assert schedule.default_status.name == "STOPPED"
    assert job.executor_def.name == executor
    assert set(job.resource_defs) == {"io_manager"}
    assert job.tags == {
        "kortravelcommon/project": "forest",
        "kortravelcommon/job": f"forest/{name}",
        "dagster/max_runtime": "14400",
        "dagster/max_retries": "1" if idempotent else "0",
        "dagster/retry_on_asset_or_op_failure": "false",
        "dagster/priority": priority,
        "kortravelforest/run_group": group,
        "dagster/code_location": "kor-travel-forest",
    }


@pytest.mark.parametrize("name", JOBS)
@pytest.mark.parametrize("status", [
    DagsterRunStatus.QUEUED, DagsterRunStatus.STARTING,
    DagsterRunStatus.STARTED, DagsterRunStatus.CANCELING,
])
def test_schedules_coalesce_until_the_previous_run_ends(name, status):
    schedule = definitions.get_schedule_def(name + "_schedule")
    job = definitions.get_job_def(name)
    with DagsterInstance.local_temp() as instance:
        run = instance.create_run_for_job(job, status=status, tags=job.tags, remote_job_origin=origin(name))
        context = build_schedule_context(instance=instance)
        assert schedule.evaluate_tick(context).skip_message
        instance.report_run_failed(run)
        assert len(schedule.evaluate_tick(context).run_requests) == 1
