"""run 하나 = 프로세스 하나의 forest 배선.

`kortravelcommon.dagster_runtime`(py 0.1.0.dev5)의 일반 계약 — 단일 프로세스 executor, 독립 사슬의 실패 격리·실행 순서·별칭,
job 수준 `op_retry_policy` 대기, run 요약 태그의 단조 상향 — 은 kortravelcommon 시험이 소유한다. 여기서는 forest 배선만 본다:
모든 job이 단일 프로세스 executor(재시도 대기가 있는 job만 `RETRY_WAIT_EXECUTOR`)이고, 죽은 run은 한 번 다시 뜬다.
"""

from __future__ import annotations

import pytest
from dagster import DagsterEventType, DagsterInstance
from kortravelcommon.dagster_runtime import RETRY_WAIT_EXECUTOR, SINGLE_PROCESS_EXECUTOR, executor_for

from app.dagster import definitions as dagster_definitions


# ---------------------------------------------------------------------------
# forest 배선


def test_every_forest_job_runs_in_one_process_unless_it_waits_before_retry():
    jobs = [job for job in dagster_definitions.definitions.jobs if not job.name.startswith("address_refresh")]
    assert jobs
    waiting = {job.name for job in jobs
               if any(node.definition.retry_policy is not None and node.definition.retry_policy.delay
                      for node in job.graph.nodes)}
    assert waiting == {"fuel_collection_job"}
    for job in jobs:
        expected = RETRY_WAIT_EXECUTOR if job.name in waiting else SINGLE_PROCESS_EXECUTOR
        assert job.executor_def is expected, job.name
        # 공용 선택 규칙과 같은 답이다(job 수준 기본 재시도 포함).
        ops = [node.definition for node in job.graph.nodes]
        assert executor_for(*ops, op_retry_policy=getattr(job, "op_retry_policy", None)) is expected, job.name


@pytest.mark.parametrize("name", ["recreation_forest_collection_job", "trail_point_collection_job"])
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
