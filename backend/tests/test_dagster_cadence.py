"""Forest의 실제 Dagster 일정·태그·중복 방지 계약을 확인한다."""
import json
from datetime import datetime, timedelta
from itertools import islice
from zoneinfo import ZoneInfo

import pytest
from dagster import DagsterInstance, DagsterRunStatus, build_schedule_context
from kortravelcommon.cron_period import cron_period
from test_common_recovery_adoption import origin

from app.dagster.definitions import definitions
from app.services.source_features import DATASETS

JOBS = {dataset.job_name: dataset.cron if isinstance(dataset.cron, str) else list(dataset.cron) for dataset in DATASETS.values()}


@pytest.mark.parametrize("name", JOBS)
def test_schedule_and_resource_contract(name):
    schedule = definitions.get_schedule_def(name + "_schedule")
    job = definitions.get_job_def(name)
    assert schedule.job.name == name
    assert schedule.cron_schedule == JOBS[name]
    assert schedule.execution_timezone == "Asia/Seoul"
    assert schedule.default_status.name == "STOPPED"
    assert job.executor_def.name == "in_process"
    assert set(job.resource_defs) == {"io_manager"}
    assert job.tags == {
        "kortravelcommon/project": "forest",
        "kortravelcommon/job": f"forest/{name}",
        "dagster/max_runtime": "3600" if name == "trail_facility_collection_job" else "14400",
        "dagster/max_retries": "1",
        "dagster/retry_on_asset_or_op_failure": "false",
        "kortravelforest/run_group": "reference",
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


@pytest.mark.parametrize(("start", "expected"), [
    # 4시간마다 받다가 5월 1일부터 매시간, 11월 1일부터 다시 4시간마다다.
    ("2027-04-30T17:00", ["04-30 17:20", "04-30 21:20", "05-01 00:20", "05-01 01:20"]),
    ("2027-10-31T22:00", ["10-31 22:20", "10-31 23:20", "11-01 01:20", "11-01 05:20"]),
])
def test_landslide_forecast_changes_its_pace_with_the_season(start, expected):
    from dagster._utils.schedules import schedule_execution_time_iterator

    schedule = definitions.get_schedule_def("landslide_forecast_collection_job_schedule")
    begin = datetime.fromisoformat(start).replace(tzinfo=ZoneInfo("Asia/Seoul"))
    ticks = schedule_execution_time_iterator(begin.timestamp(), schedule.cron_schedule, schedule.execution_timezone)
    assert [tick.strftime("%m-%d %H:%M") for tick in islice(ticks, 4)] == expected


def test_stated_interval_covers_the_longest_gap_between_ticks():
    for dataset in DATASETS.values():
        raw = dataset.cron if isinstance(dataset.cron, str) else json.dumps(list(dataset.cron))
        period = cron_period(raw)
        assert period is not None, dataset.key
        assert timedelta(seconds=period.max_gap_seconds) <= dataset.interval, dataset.key


@pytest.mark.parametrize(("moment", "hours"), [
    ("2027-04-30T23:59", 4), ("2027-05-01T03:59", 4), ("2027-05-01T04:00", 1), ("2027-10-31T23:59", 1), ("2027-11-01T00:00", 4),
])
def test_landslide_forecast_interval_follows_the_season(moment, hours):
    """바뀌는 날의 첫 수집 전에는 앞 주기를 쓴다. 한국 시각이다."""
    at = datetime.fromisoformat(moment).replace(tzinfo=ZoneInfo("Asia/Seoul"))
    assert DATASETS["krforest_landslide_forecast_issues"].interval_at(at.astimezone(ZoneInfo("UTC"))) == timedelta(hours=hours)
