"""월간 추천의 예약·중복 방지·유료 호출 경계를 실제 Dagster 실행기로 검사한다."""

from datetime import datetime
from unittest.mock import Mock
from zoneinfo import ZoneInfo

import pytest
from dagster import DagsterInstance, DagsterRunStatus, build_schedule_context
from dagster._utils.schedules import schedule_execution_time_iterator
from pydantic import SecretStr

from app.core.config import Settings
from app.dagster import definitions as module
from app.services import rest_area_menu_recommendations as menus
from test_common_recovery_adoption import origin

KEY = "test-only-menu-key"
JOB = "rest_area_menu_recommendations_job"
OP = "refresh_rest_area_menu_recommendations"
KST = ZoneInfo("Asia/Seoul")


@pytest.fixture
def refresh(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", f"  {KEY}  ")
    monkeypatch.setattr(module, "get_settings", lambda: Settings(_env_file=None, scheduler_mode="dagster"))
    service = Mock(return_value={"updated": 2, "skipped": 1, "failed": 0})
    monkeypatch.setattr(menus, "refresh_menu_recommendations", service)
    return service


def test_monthly_schedule_and_paid_job_policy(refresh):
    job = module.definitions.get_job_def(JOB)
    (schedule,) = module._menu_schedules()
    assert schedule.job_name == JOB
    assert schedule.default_status.name == "RUNNING"
    assert schedule.execution_timezone == "Asia/Seoul"
    ticks = schedule_execution_time_iterator(
        datetime(2027, 12, 31, tzinfo=KST).timestamp(), schedule.cron_schedule, schedule.execution_timezone,
    )
    assert [next(ticks) for _ in range(3)] == [datetime(2028, month, 1, 6, 35, tzinfo=KST) for month in (1, 2, 3)]
    assert job.tags["kortravelforest/run_group"] == "reference"
    assert job.tags["dagster/max_retries"] == "0"
    assert job.graph.node_names() == [OP]
    assert job.graph.node_named(OP).definition.retry_policy is None
    assert JOB not in module.IDEMPOTENT_JOBS
    with DagsterInstance.local_temp() as instance:
        context = build_schedule_context(instance=instance)
        requests = schedule.evaluate_tick(context).run_requests
        assert len(requests) == 1
        assert KEY not in repr((requests[0].run_config, requests[0].tags, job.tags))
        instance.create_run_for_job(job, status=DagsterRunStatus.STARTED, tags=job.tags, remote_job_origin=origin(JOB))
        assert schedule.evaluate_tick(context).skip_message
    refresh.assert_not_called()


@pytest.mark.parametrize("value", [None, "", "  "])
def test_missing_key_skips_both_schedule_and_direct_run(refresh, monkeypatch, value):
    (schedule,) = module._menu_schedules()
    if value is None:
        monkeypatch.delenv("OPENAI_API_KEY")
    else:
        monkeypatch.setenv("OPENAI_API_KEY", value)
    assert module._menu_schedules() == []
    with DagsterInstance.local_temp() as instance:
        assert schedule.evaluate_tick(build_schedule_context(instance=instance)).skip_message
    result = module.definitions.get_job_def(JOB).execute_in_process()
    assert result.output_for_node(OP) == {"skipped": 1, "failed": 0}
    refresh.assert_not_called()


def test_key_stays_in_worker_and_only_counts_are_returned(refresh):
    settings = module.get_settings()
    assert isinstance(settings.openai_api_key, SecretStr)
    assert KEY not in repr(settings)
    assert "openai_api_key" not in settings.model_dump()
    assert KEY not in settings.model_dump_json()
    assert module._redact_text(KEY, module._secret_forms()) == "<redacted>"
    result = module.definitions.get_job_def(JOB).execute_in_process()
    refresh.assert_called_once_with(api_key=KEY)
    assert result.output_for_node(OP) == refresh.return_value
    assert KEY not in repr(result.all_events)


@pytest.mark.parametrize("case", ["partial", "pending", "exception", "raw", "invalid_count"])
def test_failure_never_retries_or_publishes_provider_data(refresh, case, capsys):
    if case == "partial":
        refresh.return_value = {"updated": 1, "failed": 1}
    elif case == "pending":
        refresh.return_value = {"failed": 0, "pending": 1}
    elif case == "exception":
        refresh.side_effect = RuntimeError(f"provider response {KEY}")
    elif case == "raw":
        refresh.return_value = {"failed": 0, "response": 1234}
    else:
        refresh.return_value = {"failed": 0, "updated": f"provider response {KEY}"}
    result = module.definitions.get_job_def(JOB).execute_in_process(raise_on_error=False)
    assert not result.success
    refresh.assert_called_once_with(api_key=KEY)
    assert not any(event.is_step_up_for_retry for event in result.all_events)
    failure = result.failure_data_for_node(OP).user_failure_data
    if case in ("partial", "pending"):
        assert all(failure.metadata[k].value == v for k, v in refresh.return_value.items())
        assert failure.metadata["failed_requests"].value == refresh.return_value["failed"]
    logs = capsys.readouterr()
    for secret in (KEY, "provider response"):
        assert secret not in repr(result.all_events) + logs.out + logs.err
