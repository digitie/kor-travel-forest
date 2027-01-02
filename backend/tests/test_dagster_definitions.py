from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.core.config import Settings
from app.dagster import definitions as dagster_definitions
from app.dagster.definitions import definitions
from app.services.source_features import SourceFeatureCollectionService

JOB = "recreation_forest_collection_job"
JOBS = {
    "recreation_forest_collection_job", "arboretum_collection_job", "forest_welfare_collection_job",
    "mountain_course_collection_job", "trail_point_collection_job", "visitor_center_collection_job",
    "shelter_collection_job", "campground_collection_job", "restroom_collection_job", "geosite_collection_job",
    "park_trail_collection_job", "protected_area_collection_job", "mountain_trail_collection_job",
    "dulle_trail_collection_job", "landslide_forecast_collection_job",
}
#: 2027년에 더한 보강 자료. 재시도 센서를 두지 않는다.
ADDED_JOBS = {
    "trail_control_collection_job", "visit_course_collection_job", "trail_section_collection_job",
    "camp_shelter_collection_job", "visitor_office_collection_job", "park_overview_collection_job",
    "reservation_unit_collection_job", "scenic_resource_collection_job", "viewpoint_collection_job",
    "recreation_detail_collection_job", "arboretum_detail_collection_job", "healing_forest_collection_job",
    "barrier_free_trail_collection_job", "garden_collection_job", "kid_forest_collection_job",
    "renowned_forest_collection_job", "ecotour_place_collection_job", "top_mountain_collection_job",
    "trail_grade_collection_job", "mountain_info_collection_job", "dulle_section_collection_job",
    "trail_facility_collection_job", "mountain_peak_collection_job",
}
ALL_JOBS = JOBS | ADDED_JOBS


def test_native_disabled_retry_sensors_target_only_idempotent_jobs():
    from dagster import Definitions

    Definitions.validate_loadable(definitions)
    sensors = definitions.get_repository_def().sensor_defs
    retry_sensors = [item for item in sensors if item.name.startswith("forest_infra_retry_")]
    expected = JOBS
    assert {item.name.removeprefix("forest_infra_retry_") for item in retry_sensors} == expected
    assert all(item.default_status.name == "RUNNING" for item in retry_sensors)
    assert all(item.minimum_interval_seconds == 60 for item in retry_sensors)
    assert {item.job.name for item in retry_sensors} == expected


def test_dagster_definitions_register_every_collection_domain() -> None:
    assert {definitions.get_job_def(name).name for name in ALL_JOBS} == ALL_JOBS
    assert {job.name for job in definitions.jobs} == ALL_JOBS


def test_every_schedule_starts_stopped_and_code_server_never_migrates() -> None:
    schedules = definitions.schedules
    assert {schedule.job.name for schedule in schedules} == {job.name for job in definitions.jobs}
    assert {schedule.default_status.name for schedule in schedules} == {"STOPPED"}

    shared_compose_path = Path(__file__).parents[2] / "docker-compose.shared.yml"
    if not shared_compose_path.exists():
        shared_compose_path = Path("/app/compose-contract/docker-compose.shared.yml")
    shared_compose = shared_compose_path.read_text(encoding="utf-8")
    assert 'RUN_DB_MIGRATIONS: "false"' in shared_compose
    assert 'image: "${BACKEND_RUNTIME_IMAGE:-kor-travel-forest-backend:latest}"' in shared_compose


def test_schedule_and_sensor_names_are_fixed_for_deployment() -> None:
    """Manager는 배포 전후의 일정·센서 이름이 같은지 본다. 여기를 바꾸는 배포는 일반 교체 명령으로 할 수 없다(docs/runbooks/deployment.md)."""
    repository = definitions.get_repository_def()
    assert {item.name: item.default_status.name for item in repository.schedule_defs} == {
        f"{job}_schedule": "STOPPED" for job in ALL_JOBS}
    assert {item.name: item.default_status.name for item in repository.sensor_defs} == {
        "forest_worker_recovery": "RUNNING",
        **{f"forest_infra_retry_{job}": "RUNNING" for job in JOBS},
        "forest_collection_rerun": "STOPPED",
    }


async def test_terminal_native_owner_does_not_start_a_fresh_provider_session():
    from dagster import DagsterInstance, DagsterRunStatus
    from app.dagster.recovery import CollectionLeaseLost, collection_owner

    async def provider(_session):
        pytest.fail("종료된 owner의 provider를 호출해서는 안 된다")

    with DagsterInstance.local_temp() as instance:
        run = instance.create_run_for_job(definitions.get_job_def(JOB), status=DagsterRunStatus.FAILURE)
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
        run = instance.create_run_for_job(definitions.get_job_def(JOB), status=DagsterRunStatus.STARTED)
        original = instance.get_run_by_id
        with collection_owner(run.run_id, instance):
            monkeypatch.setattr(instance, "get_run_by_id", lambda _: (_ for _ in ()).throw(ConnectionError("metadata offline")))
            with pytest.raises(ConnectionError):
                await dagster_definitions._run_with_session(Settings(database_url="sqlite+aiosqlite://"), provider)
            assert calls == []
            monkeypatch.setattr(instance, "get_run_by_id", original)
            assert await dagster_definitions._run_with_session(Settings(database_url="sqlite+aiosqlite://"), provider) == {"status": "success"}
            assert calls == ["provider"]


def test_collection_lifecycle_stays_in_one_event_loop(monkeypatch) -> None:
    """원천 호출과 DB 세션이 같은 event loop에서 산다. 작업은 한 번만 시도하고 결과 숫자를 metadata에 남긴다."""
    calls: list[int] = []

    async def collect(self, session):
        calls.append(id(asyncio.get_running_loop()))
        assert session is None
        return {"status": "success", "run_id": 7, "received": 5, "stored": 4, "added": 1, "changed": 2, "retired": 3}

    async def run_with_session(_settings, action, *args, max_runtime_seconds, **kwargs):
        assert max_runtime_seconds == dagster_definitions.MAX_RUNTIME_SECONDS
        calls.append(id(asyncio.get_running_loop()))
        return await action(None, *args, **kwargs)

    monkeypatch.setattr(dagster_definitions, "_settings", lambda _dataset: Settings())
    monkeypatch.setattr(dagster_definitions, "_run_with_session", run_with_session)
    monkeypatch.setattr(SourceFeatureCollectionService, "collect", collect)
    result = definitions.get_job_def(JOB).execute_in_process()
    assert len(calls) == 2 and calls[0] == calls[1]
    assert not any(event.is_step_up_for_retry for event in result.all_events)
    [output] = [event for event in result.all_events if event.event_type_value == "STEP_OUTPUT"]
    assert {key: value.value for key, value in output.event_specific_data.metadata.items()} == {
        "status": "success", "collection_run_id": 7, "received": 5, "stored": 4, "added": 1, "changed": 2, "retired": 3}


@pytest.mark.parametrize("broken", [False, True])
def test_a_collection_succeeds_even_when_positions_are_not_found(monkeypatch, broken) -> None:
    """VWorld 키가 없거나 위치를 찾다가 멈춰도 수집은 성공이고, 이유가 실행 결과에 남는다."""
    async def collect(self, session):
        assert self.settings.vworld_api_key is None
        return {"status": "success", "run_id": 7, "received": 5, "stored": 4, "added": 1, "changed": 2, "retired": 3}

    async def locate(_session, settings, dataset, *, run_id):
        assert (settings.vworld_api_key, dataset, run_id) == (None, "krforest_kid_forests", 7)
        if broken:
            raise RuntimeError("server-key-value")
        return {"results": {"산 번지": 2, "아직 찾지 않음": 3}, "stopped": "VWorld 키가 없어 찾지 않았습니다"}

    async def run_with_session(_settings, action, *args, max_runtime_seconds, **kwargs):
        return await action(None, *args, **kwargs)

    monkeypatch.setattr(dagster_definitions, "_settings", lambda _dataset: Settings())
    monkeypatch.setattr(dagster_definitions, "_run_with_session", run_with_session)
    monkeypatch.setattr(dagster_definitions, "locate_addresses", locate)
    monkeypatch.setattr(SourceFeatureCollectionService, "collect", collect)
    result = definitions.get_job_def("kid_forest_collection_job").execute_in_process()
    [output] = [event for event in result.all_events if event.event_type_value == "STEP_OUTPUT"]
    shown = output.event_specific_data.metadata["주소로 위치 찾기"].value
    assert shown["stopped"] == ("RuntimeError" if broken else "VWorld 키가 없어 찾지 않았습니다")
