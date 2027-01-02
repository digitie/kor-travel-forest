"""수집 화면: 수집 설명, 저장한 주기를 일정에 싣는 것, 주기를 바꾸는 권한과 경계."""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, Mock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from kortravelcommon.collection_spec import check_collections, locked_reason
from kortravelcommon.dagster_schedule_settings import load_schedule_settings
from kortravelcommon.schedule_settings import stored_cron_problem
from sqlalchemy import delete, insert, select, text

from app.core import ops_console
from app.core.config import Settings
from app.core.ops_bridge import OpsBridge
from app.core.ops_dagster import REPOSITORY, OpsDagster
from app.dagster import definitions as dagster_definitions
from app.main import create_app
from app.models import collection_loads, schedule_settings
from app.services.collection_catalog import CATALOG
from app.services.source_features import DATASETS

TOKEN = "v" * 40
PG_URL = os.getenv("TEST_DATABASE_URL", "")
needs_pg = pytest.mark.skipif(not PG_URL.startswith("postgres") or os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") != "1",
                             reason="PostgreSQL 운영 콘솔 통합 시험")
TRAIL_CONTROL = "trail_control_collection_job_schedule"
SHELTER, LANDSLIDE = "shelter_collection_job_schedule", "landslide_forecast_collection_job_schedule"


def test_catalog_describes_every_schedule() -> None:
    assert check_collections(CATALOG) == []
    assert CATALOG.schedules.keys() == {s.name for s in dagster_definitions.definitions.schedules}


@pytest.mark.parametrize("spec", CATALOG.specs, ids=lambda spec: spec.schedule)
def test_only_the_day_and_time_of_monthly_collections_can_change(spec) -> None:
    default = CATALOG.schedules[spec.schedule]
    if spec.schedule == LANDSLIDE:
        assert locked_reason(spec) == "소유자가 정한 주기"
        return

    def problem(cron: str) -> str | None:
        found = stored_cron_problem(spec, cron, default_cron=default)
        return found and found.code

    if spec.schedule == TRAIL_CONTROL:
        # 날마다 받는 자료는 시각만 바꾼다.
        assert problem("30 2 * * *") is None
        for cron in ("30 2 20 * *", "30 2,14 * * *", "30 2 * * 1"):
            assert problem(cron) == "SCHEDULE_LOCKED", cron
        return
    assert problem("30 2 20 * *") is None
    # 더 자주, 더 드물게, 2월에 빠지는 날은 모두 월 1회가 아니다.
    for cron in ("30 2 5,20 * *", "30 2 * * 1", "30 2 20 */2 *", "30 2 30 * *"):
        assert problem(cron) == "SCHEDULE_LOCKED", cron


def _settings(**values: Any) -> Settings:
    return Settings(_env_file=None, database_url=PG_URL, enable_scheduler=False, ops_telemetry_enabled=True,
                    ops_purge_interval_seconds=0, forest_admin_write_token=TOKEN, **values)


class FakeDagster:
    """다시 읽으면 저장한 주기를 싣는 공유 Dagster."""

    def __init__(self) -> None:
        self.reloads = 0
        self.loaded: dict[str, Any] = {}

    async def send(self, client: OpsDagster, name: str, document: str, variables: dict[str, Any]) -> dict[str, Any]:
        if name == "OpsServerSchedules":
            return {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": [{
                "name": REPOSITORY, "location": {"name": client.location}, "schedules": [self.schedule(s) for s in CATALOG.schedules],
            }]}}
        if name == "OpsReloadLocation":
            self.reloads += 1
            await asyncio.to_thread(self.load)
            return {"change": {"locationOrLoadError": {"__typename": "RepositoryLocation"}}}
        return {}

    def load(self) -> None:
        saved = load_schedule_settings(dagster_definitions._saved_schedules, CATALOG.specs, is_code_server=lambda: True)
        for name, cron in CATALOG.schedules.items():
            self.loaded[name] = (saved.cron(name, cron), saved.metadata(name))

    def schedule(self, name: str) -> dict[str, Any]:
        if not self.loaded:
            self.load()
        cron, metadata = self.loaded[name]
        return {"name": name, "cronSchedule": cron if isinstance(cron, str) else str(cron), "executionTimezone": "Asia/Seoul",
                "pipelineName": name.removesuffix("_schedule"), "scheduleState": {"status": "RUNNING"},
                "metadataEntries": [{"label": key, "text": value} for key, value in metadata.items()]}


def _database(*statements: Any) -> list[Any]:
    async def run() -> list[Any]:
        engine = ops_console.ops_engine(PG_URL, application_name="forest-collections-test")
        try:
            async with engine.begin() as conn:
                results = [await conn.execute(statement) for statement in statements]
                return list(results[-1]) if results[-1].returns_rows else []
        finally:
            await engine.dispose()
    return asyncio.run(run())


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    clean = [delete(table) for table in (schedule_settings, *collection_loads)]
    _database(*clean)
    fake = FakeDagster()

    async def send(client, name, document, variables, **_kwargs):
        return {"data": await fake.send(client, name, document, variables)}

    dagster_definitions._sync_engine.cache_clear()
    monkeypatch.setattr(dagster_definitions, "get_settings", _settings)
    monkeypatch.setattr(OpsDagster, "_send", send)
    with TestClient(create_app(_settings())) as found:
        yield SimpleNamespace(http=found, dagster=fake)
    dagster_definitions._sync_engine.cache_clear()
    _database(*clean)


def _headers(roles: str) -> dict[str, str]:
    # 관리 화면 서버와 같다: 주체는 해시로, 보일 이름은 URL 인코딩으로 보낸다.
    return {"X-Forest-Admin-Token": TOKEN, "X-Forest-Admin-Actor": "0" * 64,
            "X-Forest-Admin-Actor-Name": "%EA%B4%80%EB%A6%AC%EC%9E%90", "X-Forest-Admin-Roles": roles}


def _change(client, schedule: str, *, roles: str = "admin", action: str = "schedule.set_cron", **params: Any):
    return client.http.post("/v1/ops/actions", headers={**_headers(roles), "Idempotency-Key": str(uuid4())}, json={
        "action": action, "target": {"kind": "schedule", "id": schedule}, "reason": "다른 작업과 겹쳐 옮깁니다", "params": params})


@needs_pg
def test_admin_moves_a_monthly_collection_and_puts_it_back(client) -> None:
    default = CATALOG.schedules[SHELTER]
    moved = _change(client, SHELTER, cron="30 2 20 * *", expected_revision=0, expected_cron=default)
    assert moved.status_code == 200, moved.text
    assert moved.json()["data"]["effect"] | {"applied": True, "after_cron": "30 2 20 * *"} == moved.json()["data"]["effect"]
    assert client.dagster.reloads == 1

    detail = client.http.get(f"/v1/ops/collections/{SHELTER}", headers=_headers("viewer")).json()["data"]
    assert detail["collection"]["current"]["cron"] == "30 2 20 * *" and detail["collection"]["applied"] is True
    assert detail["collection"]["allowed_actions"] == []
    assert detail["changes"][0]["reason"] == "다른 작업과 겹쳐 옮깁니다" and detail["changes"][0]["actor"] == "관리자"
    assert detail["about"]["source"] == DATASETS["knps_shelters"].attribution

    stale = _change(client, SHELTER, cron="30 1 20 * *", expected_revision=0, expected_cron=default)
    assert (stale.status_code, stale.json()["code"]) == (409, "REVISION_CONFLICT")
    back = _change(client, SHELTER, action="schedule.clear_cron", expected_revision=1, expected_cron="30 2 20 * *")
    assert back.status_code == 200 and client.dagster.loaded[SHELTER][0] == default
    [row] = _database(select(schedule_settings.c.cron, schedule_settings.c.revision, schedule_settings.c.applied_revision))
    assert tuple(row) == (None, 2, 2)


@needs_pg
def test_what_cannot_change_stays_closed_without_the_screen(client) -> None:
    default = CATALOG.schedules[SHELTER]
    change = {"cron": "30 2 20 * *", "expected_revision": 0, "expected_cron": default}
    assert _change(client, SHELTER, roles="operator", **change).status_code == 403
    assert _change(client, SHELTER, roles="viewer", **change).status_code == 403
    more = _change(client, SHELTER, **{**change, "cron": "30 2 * * *"})
    assert (more.status_code, more.json()["code"]) == (409, "SCHEDULE_LOCKED")
    landslide = _change(client, LANDSLIDE, **{**change, "expected_cron": str(list(CATALOG.schedules[LANDSLIDE])).replace("'", '"')})
    assert (landslide.status_code, landslide.json()["code"]) == (409, "SCHEDULE_LOCKED")
    assert _change(client, SHELTER, cron="30 2 20 * *").json()["code"] == "BAD_PARAMS"
    assert _change(client, "forest_worker_recovery", **change).status_code == 404
    assert _database(select(schedule_settings)) == [] and client.dagster.reloads == 0
    assert client.http.get("/v1/ops/collections").status_code == 404


@needs_pg
def test_old_load_records_are_deleted(client) -> None:
    loads = collection_loads[0]
    numbers = {column.name: 0 for column in loads.columns if column.name not in ("run_id", "job_name", "started_at", "sampled_at", "finished")}
    rows = [{"run_id": name, "job_name": "shelter_collection_job", "finished": True, **numbers,
             "started_at": text(f"now() - interval '{days} days'"), "sampled_at": text("now()")} for name, days in (("old", 91), ("new", 1))]
    _database(*(insert(loads).values(**row) for row in rows))

    async def purge() -> int:
        engine = ops_console.ops_engine(PG_URL, application_name="forest-collections-test")
        try:
            return await ops_console._purge_loads(engine, 100)
        finally:
            await engine.dispose()

    assert asyncio.run(purge()) == 1
    assert [row.run_id for row in _database(select(loads.c.run_id))] == ["new"]


async def test_bridge_checks_saved_schedules_once_a_minute_and_survives_failure() -> None:
    reconcile = AsyncMock(side_effect=RuntimeError("http://내부주소"))
    engine = ops_console.ops_engine("postgresql+asyncpg://u:p@db.invalid/x", application_name="test")
    bridge = OpsBridge(Settings(_env_file=None), engine=engine, hub=Mock(), reconcile=reconcile)
    try:
        await bridge._reconcile_schedules()
        await bridge._reconcile_schedules()
        assert reconcile.await_count == 1
        bridge._next_reconcile = 0.0
        await bridge._reconcile_schedules()
        assert reconcile.await_count == 2
    finally:
        await bridge.stop()
        await engine.dispose()
