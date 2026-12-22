"""run 하나 = 프로세스 하나, 5분 수집 통합 job의 forest 배선(DAGSTER-RUN-OVERHEAD-20261211).

`kortravelcommon.dagster_runtime`(py 0.1.0.dev5)의 일반 계약 — 단일 프로세스 executor, 독립 사슬의 실패 격리·실행 순서·별칭,
job 수준 `op_retry_policy` 대기, run 요약 태그의 단조 상향 — 은 kortravelcommon 시험이 소유한다. 여기서는 forest 배선만 본다:
모든 job이 단일 프로세스 executor(재시도 대기가 있는 job만 `RETRY_WAIT_EXECUTOR`)이고, 5분 실시간 수집은 고속도로 → 공항 → 기준정보
본문 준비 순서로 한 run에서 돌며 한쪽 실패가 다른 쪽을 막지 않는다.
"""

from __future__ import annotations

import pytest
from dagster import DagsterEventType, DagsterInstance
from kortravelcommon.dagster_runtime import RETRY_WAIT_EXECUTOR, SINGLE_PROCESS_EXECUTOR, executor_for

from app.core.config import Settings
from app.dagster import definitions as dagster_definitions


def _started(result) -> list[str]:
    return [event.step_key for event in result.all_events if event.event_type == DagsterEventType.STEP_START]


# ---------------------------------------------------------------------------
# forest 배선


def test_every_forest_job_runs_in_one_process_unless_it_waits_before_retry():
    jobs = [job for job in dagster_definitions.definitions.jobs if not job.name.startswith("address_refresh")]
    assert jobs
    waiting = {job.name for job in jobs
               if any(node.definition.retry_policy is not None and node.definition.retry_policy.delay
                      for node in job.graph.nodes)}
    assert waiting == {"fuel_collection_job", "rest_area_fuel_price_collection_job"}
    for job in jobs:
        expected = RETRY_WAIT_EXECUTOR if job.name in waiting else SINGLE_PROCESS_EXECUTOR
        assert job.executor_def is expected, job.name
        # 공용 선택 규칙과 같은 답이다(job 수준 기본 재시도 포함).
        ops = [node.definition for node in job.graph.nodes]
        assert executor_for(*ops, op_retry_policy=getattr(job, "op_retry_policy", None)) is expected, job.name


def test_five_minute_collections_are_one_job_and_one_schedule():
    names = {job.name for job in dagster_definitions.definitions.jobs}
    assert dagster_definitions.REALTIME_COLLECTION_JOB in names
    assert not names & {"airport_collection_job", "highway_collection_job"}
    five_minute = [schedule for schedule in dagster_definitions.definitions.schedules
                   if schedule.cron_schedule.split()[0].count(",") >= 11 or "/5" in schedule.cron_schedule.split()[0]]
    assert [schedule.job.name for schedule in five_minute] == [dagster_definitions.REALTIME_COLLECTION_JOB]
    graph = dagster_definitions.realtime_collection_job.graph
    assert set(graph.node_names()) == {*dagster_definitions.REALTIME_AIRPORT_OPS, *dagster_definitions.REALTIME_HIGHWAY_OPS}
    # 두 원천의 회수 sensor 판정은 같은 schedule을 본다.
    assert set(dagster_definitions._TRIGGER_SCHEDULES.values()) == {"realtime_collection_job_schedule"}


def _realtime_settings() -> Settings:
    return Settings(database_url="sqlite+aiosqlite:///unused.sqlite3", scheduler_mode="dagster",
                    forest_map_current_enabled=False)


@pytest.mark.parametrize("failing", ["dagster_airport", "dagster_highway"])
def test_realtime_job_runs_highway_then_airport_and_isolates_a_failed_source(monkeypatch, failing):
    calls: list[str] = []

    async def fake_run_with_session(_settings, _action, *args, **kwargs):
        trigger = kwargs.get("trigger")
        calls.append(trigger)
        if trigger == failing:
            return {"status": "failed", "collection_run_id": 1, "errors": ["boom"]}
        return {"status": "success", "collection_run_id": 1}

    settings = _realtime_settings()
    monkeypatch.setattr(dagster_definitions, "_settings", lambda: settings)
    monkeypatch.setattr(dagster_definitions, "get_settings", lambda: settings)
    monkeypatch.setattr(dagster_definitions, "_run_with_session", fake_run_with_session)
    with DagsterInstance.ephemeral() as instance:
        result = dagster_definitions.realtime_collection_job.execute_in_process(instance=instance, raise_on_error=False)
    assert not result.success
    # 실패와 무관하게 두 원천 모두 시도한다(고속도로 → 공항).
    assert calls == ["dagster_highway", "dagster_airport"]
    failed = [event.step_key for event in result.all_events if event.event_type == DagsterEventType.STEP_FAILURE]
    started = _started(result)
    if failing == "dagster_airport":
        assert failed == ["collect_airport_parking"]
        assert started == ["collect_highway_forest", "collect_airport_parking"]  # 공항 꼬리(준비)만 건너뛴다
    else:
        assert failed == ["collect_highway_forest"]
        assert started == ["collect_highway_forest", "collect_airport_parking", "prepare_reference_exports"]


def test_realtime_ops_use_their_own_runtime_caps(monkeypatch):
    caps: dict[str, int] = {}

    async def fake_run_with_session(_settings, _action, *args, max_runtime_seconds=None, **kwargs):
        caps.setdefault(kwargs.get("trigger") or "prepare", max_runtime_seconds)
        return {"status": "success", "collection_run_id": 1}

    settings = _realtime_settings()
    monkeypatch.setattr(dagster_definitions, "_settings", lambda: settings)
    monkeypatch.setattr(dagster_definitions, "get_settings", lambda: settings)
    monkeypatch.setattr(dagster_definitions, "_run_with_session", fake_run_with_session)
    assert dagster_definitions.realtime_collection_job.execute_in_process().success
    assert caps == {"dagster_airport": dagster_definitions.OP_MAX_RUNTIME_SECONDS["collect_airport_parking"],
                    "dagster_highway": dagster_definitions.OP_MAX_RUNTIME_SECONDS["collect_highway_forest"]}


@pytest.mark.parametrize("name", ["realtime_collection_job", "rest_area_reference_collection_job"])
def test_in_process_run_worker_crash_is_retried_once(name, monkeypatch):
    """in-process run worker가 죽은 경로(OOM SIGKILL): code-server `_check_for_orphaned_runs`가 엔진 event를 남기고
    `report_run_failed`로 끝낸다. step 자식 프로세스가 없어도 infra 재시도 sensor가 그 run을 한 번 다시 띄운다."""
    import kortravelcommon.dagster as common_dagster
    from dagster import DagsterEvent, DagsterRunStatus, build_sensor_context

    from test_common_recovery_adoption import origin

    monkeypatch.setattr(common_dagster, "FAILURE_SETTLE_SECONDS", 0)
    job = dagster_definitions.definitions.get_job_def(name)
    sensor = dagster_definitions.definitions.get_sensor_def("forest_infra_retry_" + name)
    with DagsterInstance.local_temp() as instance:
        run = instance.create_run_for_job(job, status=DagsterRunStatus.STARTED, tags=job.tags,
                                          remote_job_origin=origin(name))
        instance.report_dagster_event(DagsterEvent(event_type_value=DagsterEventType.RUN_START.value, job_name=name),
                                      run.run_id)
        instance.report_dagster_event(DagsterEvent(event_type_value=DagsterEventType.STEP_START.value, job_name=name,
                                                   step_key=job.graph.node_names()[0]), run.run_id)
        instance.report_engine_event(f"Run execution process for {run.run_id} unexpectedly exited with code -9", run)
        instance.report_run_failed(instance.get_run_by_id(run.run_id))
        result = sensor.evaluate_tick(build_sensor_context(instance=instance))
        assert len(result.run_requests) == 1
