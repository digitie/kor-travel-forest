from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.dagster import definitions as dagster_definitions
from app.dagster.definitions import definitions
from app.services.forest_collection import ForestCollectionService


@pytest.mark.parametrize("provider_mode", ["sample", "disabled"])
def test_real_unavailable_fuel_service_reports_deferred_without_false_ready(tmp_path, monkeypatch, provider_mode):
    from app.db.session import create_engine_and_session_factory, init_database
    from app.services.forest_collection import DisabledForestProvider, FixtureForestProvider
    from test_forest_collection import build_settings

    settings = build_settings(tmp_path)
    settings.scheduler_mode = "dagster"
    provider = FixtureForestProvider() if provider_mode == "sample" else DisabledForestProvider()
    summaries = []
    async def run_with_session(settings, action, *args, **kwargs):
        engine, factory = create_engine_and_session_factory(settings.database_url)
        try:
            await init_database(engine)
            async with factory() as session:
                summary = await action(session, *args, **kwargs)
                summaries.append(summary)
                return summary
        finally:
            await engine.dispose()

    monkeypatch.setattr(dagster_definitions, "_settings", lambda: settings)
    monkeypatch.setattr(dagster_definitions, "get_settings", lambda: settings)
    monkeypatch.setattr(dagster_definitions, "_run_with_session", run_with_session)
    monkeypatch.setattr(dagster_definitions, "ForestCollectionService",
                        lambda settings: ForestCollectionService(settings, provider))
    result = dagster_definitions.fuel_collection_job.execute_in_process(raise_on_error=False)
    assert summaries[0]["status"] == "skipped"
    assert summaries[0]["fuel_ready"] is False
    assert result.success
    output = result.output_for_node("collect_fuel_forest")
    assert output["collection_outcome"] == "deferred"
    assert output["fuel_ready"] is False
    assert f"provider={provider_mode}" in " ".join(output["errors"])
    assert not any(event.is_step_up_for_retry for event in result.all_events)


def test_native_disabled_retry_sensors_target_only_idempotent_jobs():
    from dagster import Definitions

    Definitions.validate_loadable(definitions)
    sensors = definitions.get_repository_def().sensor_defs
    retry_sensors = [item for item in sensors if item.name.startswith("forest_infra_retry_")]
    expected = {"realtime_collection_job", "rest_area_reference_collection_job", "rest_area_food_collection_job"}
    assert {item.name.removeprefix("forest_infra_retry_") for item in retry_sensors} == expected
    assert all(item.default_status.name == "RUNNING" for item in retry_sensors)
    assert all(item.minimum_interval_seconds == 60 for item in retry_sensors)
    assert {item.job.name for item in retry_sensors} == expected


@pytest.mark.parametrize("scope", ["fuel", "highway"])
@pytest.mark.parametrize("status", ["success", "skipped", "failed", "partial_success"])
def test_forest_failure_is_visible_after_commit_without_retry(monkeypatch, scope, status):
    lifecycle = []

    class FakeService:
        def __init__(self, settings):
            pass

        async def collect(self, session, **kwargs):
            # 손으로 쓴 dict가 아니라 실제 서비스의 요약 함수로 만든다. 예전 대역은 `run_id`를 돌려줘
            # 실제 키(`collection_run_id`)와 어긋난 채 통과했고, 운영에서는 실패마다 KeyError가 났다.
            result = ForestCollectionService._summary(
                SimpleNamespace(id=19387, status=status), client_mode="live", raw_count=0,
                traffic_count=0, incident_count=0, fuel_station_count=0, fuel_price_count=0,
                errors=["Opinet browser action failed: phase=search:station:region=경기도/용인시수지구:attempt=2; cause=TimeoutError",
                        "GET https://api.example/x?serviceKey=raw-service-key&page=1 secret-provider-detail",
                        "Opinet browser action failed: phase=search:station:region=경기도/용인시수지구:attempt=2; cause=TimeoutError"],
            )
            if scope == "fuel" and status == "skipped":
                result["fuel_ready"] = True  # 정상 호출 유예만 성공으로 표시한다.
            return result

        async def close(self):
            lifecycle.append("closed")

    async def committed_run(settings, action, **kwargs):
        result = await action(None, **kwargs)
        lifecycle.append("committed")
        return result

    monkeypatch.setattr(dagster_definitions, "_settings", lambda: None)
    monkeypatch.setattr(dagster_definitions, "_secret_forms", lambda: ["secret-provider-detail"])
    monkeypatch.setattr(dagster_definitions, "ForestCollectionService", FakeService)
    monkeypatch.setattr(dagster_definitions, "_run_with_session", committed_run)
    # 유가 op의 브라우저 시간 초과는 자동 재시도 대상이다(`test_fuel_retry_dagster.py`). 여기서는 재시도 예산을
    # 닫아 "실패가 commit 뒤에 보인다"만 본다(정의의 RetryPolicy 지연 5분을 시험에서 기다리지 않는다).
    monkeypatch.setattr(dagster_definitions, "_retry_budget_left", lambda context: False)
    if scope == "fuel":
        result = dagster_definitions.fuel_collection_job.execute_in_process(raise_on_error=False)
    else:
        result = dagster_definitions.realtime_collection_job.execute_in_process(raise_on_error=False)
    assert lifecycle == ["committed", "closed"]
    assert result.success is (status in {"success", "skipped"})
    assert not any(event.is_step_up_for_retry for event in result.all_events)
    if not result.success:
        failure = result.failure_data_for_node(f"collect_{scope}_forest").user_failure_data
        assert failure.metadata["run_id"].value == 19387
        assert failure.metadata["status"].value == status
        assert failure.metadata["error_count"].value == 3
        assert failure.description.startswith(f"교통정보 수집에 실패했습니다(status={status}): ")
        # 다음 진단이 DB를 보지 않아도 되게 실제 원인을 싣되(중복은 한 번), 비밀값과 serviceKey 값은 가린다.
        assert failure.description.count("phase=search:station:region=경기도/용인시수지구:attempt=2; cause=TimeoutError") == 1
        assert "serviceKey=<redacted>" in failure.description
        assert "raw-service-key" not in str(failure)
        assert "secret-provider-detail" not in str(failure)


def test_forest_failure_cause_is_redacted_stripped_and_bounded(monkeypatch):
    """krex WAF 차단 페이지(HTML) 같은 긴 원인도 태그를 걷고 잘라서 싣는다. 가림은 태그 제거보다 먼저 한다."""
    monkeypatch.setattr(dagster_definitions, "_secret_forms", lambda: ["k<e>y"])
    waf = ('<!DOCTYPE HTML PUBLIC "-//IETF/DTD HTML 2.0//EN"> <HTML><HEAD> <TITLE>400 Bad Request</TITLE> </HEAD>'
           "<BODY> <H1>Request Blocked</H1> </BODY></HTML> <br><br><br>")
    cause = dagster_definitions._redacted_causes([waf, "x" * 1000, "token k<e>y leaked", waf])
    assert cause.startswith("400 Bad Request Request Blocked | ")
    assert "<" not in cause.replace("<redacted>", "")
    assert "k<e>y" not in cause and "token <redacted> leaked" in cause
    assert max(len(part) for part in cause.split(" | ")) <= dagster_definitions.MAX_FAILURE_CAUSE_CHARS
    assert dagster_definitions._redacted_causes([]) == "원인 미기록"
    assert dagster_definitions._redacted_causes(None) == "원인 미기록"


def _output_metadata(result, op_name: str) -> dict:
    events = [event for event in result.all_events
              if event.step_key == op_name and event.event_type_value == "STEP_OUTPUT"]
    return events[0].event_specific_data.metadata


def test_dagster_definitions_register_every_collection_domain() -> None:
    job_names = {
        "realtime_collection_job",
        "fuel_collection_job",
        "address_refresh_job",
        "recreation_forest_collection_job",
        "mountain_course_collection_job",
        "trail_point_collection_job",
    }
    assert {definitions.get_job_def(name).name for name in job_names} == job_names


def test_dagster_definitions_enable_every_schedule_and_serialize_overlapping_groups() -> None:
    schedule_names = {
        "realtime_collection_job_schedule",
        "fuel_collection_job_schedule",
    }
    assert {definitions.get_schedule_def(name).default_status.name for name in schedule_names} == {"RUNNING"}

    dagster_yaml = (Path(__file__).parents[1] / "dagster_home" / "dagster.yaml").read_text(encoding="utf-8")
    assert "value: realtime\n        limit: 1" in dagster_yaml
    assert "value: highway\n        limit: 1" in dagster_yaml
    shared_compose_path = Path(__file__).parents[2] / "docker-compose.shared.yml"
    if not shared_compose_path.exists():
        shared_compose_path = Path("/app/compose-contract/docker-compose.shared.yml")
    shared_compose = shared_compose_path.read_text(encoding="utf-8")
    assert 'RUN_DB_MIGRATIONS: "false"' in shared_compose
    assert 'image: "${BACKEND_RUNTIME_IMAGE:-kor-travel-forest-backend:latest}"' in shared_compose


async def test_terminal_native_owner_does_not_start_a_fresh_provider_session():
    from dagster import DagsterInstance, DagsterRunStatus
    from app.dagster.recovery import CollectionLeaseLost, collection_owner

    async def provider(_session):
        pytest.fail("종료된 owner의 provider를 호출해서는 안 된다")

    with DagsterInstance.local_temp() as instance:
        run = instance.create_run_for_job(dagster_definitions.realtime_collection_job, status=DagsterRunStatus.FAILURE)
        with collection_owner(run.run_id, instance):
            with pytest.raises(CollectionLeaseLost):
                await dagster_definitions._run_with_session(
                    Settings(database_url="sqlite+aiosqlite:///unused.sqlite3"), provider
                )


async def test_owner_metadata_error_is_fail_closed_without_revoking_a_live_owner(monkeypatch):
    from dagster import DagsterInstance, DagsterRunStatus
    from app.dagster.recovery import collection_owner

    calls = []

    async def provider(_session):
        calls.append("provider")
        return {"status": "success"}

    with DagsterInstance.local_temp() as instance:
        run = instance.create_run_for_job(dagster_definitions.realtime_collection_job, status=DagsterRunStatus.STARTED)
        original = instance.get_run_by_id
        with collection_owner(run.run_id, instance):
            monkeypatch.setattr(instance, "get_run_by_id", lambda _: (_ for _ in ()).throw(ConnectionError("metadata offline")))
            with pytest.raises(ConnectionError):
                await dagster_definitions._run_with_session(Settings(database_url="sqlite+aiosqlite://"), provider)
            assert calls == []
            monkeypatch.setattr(instance, "get_run_by_id", original)
            assert await dagster_definitions._run_with_session(Settings(database_url="sqlite+aiosqlite://"), provider) == {"status": "success"}
            assert calls == ["provider"]


def test_forest_provider_lifecycle_stays_in_one_event_loop(monkeypatch) -> None:
    loop_ids: list[int] = []

    class FakeForestService:
        def __init__(self, _settings: Settings) -> None:
            pass

        async def collect(self, _session, *, trigger: str, scope: str) -> dict[str, str]:
            loop_ids.append(id(asyncio.get_running_loop()))
            assert trigger == "dagster_fuel"
            assert scope == "fuel"
            return {"status": "success"}

        async def close(self) -> None:
            loop_ids.append(id(asyncio.get_running_loop()))

    async def fake_run_with_session(_settings, action, *args, **kwargs):
        return await action(None, *args, **kwargs)

    monkeypatch.setattr(dagster_definitions, "ForestCollectionService", FakeForestService)
    monkeypatch.setattr(dagster_definitions, "_run_with_session", fake_run_with_session)

    result = asyncio.run(
        dagster_definitions._collect_forest_in_one_loop(
            Settings(database_url="sqlite+aiosqlite:///unused.sqlite3", scheduler_mode="dagster"), "fuel"
        )
    )

    assert result == {"status": "success"}
    assert len(loop_ids) == 2
    assert loop_ids[0] == loop_ids[1]
