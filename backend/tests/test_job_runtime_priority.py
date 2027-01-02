"""job 실행 상한과 `dagster/priority`, run 시작 기준 deadline."""

from __future__ import annotations

import asyncio
import time
from pathlib import Path
from types import SimpleNamespace

from app.core.config import Settings
from app.dagster import definitions as defs
from app.dagster.recovery import OWNER_LEASE, OwnerLease
from app.services.source_features import ADDED_DATASETS

FACILITIES = "trail_facility_collection_job"


def test_every_collection_job_keeps_its_cap_and_no_negative_priority() -> None:
    """숲길 편의·안내시설만 한 시간이다. 매시간 도는 산사태 예보가 그보다 오래 기다리지 않는다."""
    jobs = {job.name: job.tags for job in defs.definitions.jobs}
    assert {name: tags["dagster/max_runtime"] for name, tags in jobs.items() if tags["dagster/max_runtime"] != str(defs.MAX_RUNTIME_SECONDS)} == {
        FACILITIES: "3600"}
    # 공용 큐에서 다른 앱(기본 0)보다 뒤로 미는 음수는 두지 않는다.
    assert all(int(tags.get("dagster/priority", "0")) >= 0 for tags in jobs.values())


def test_infrastructure_retry_runs_get_the_same_runtime_as_the_job() -> None:
    """common 재시도 sensor는 새 run의 태그를 정책으로 덮는다(정책이 4시간이면 재시도 run만 다시 4시간이 된다)."""
    retry_sensors = [sensor for sensor in defs.definitions.sensors if sensor.name.startswith("forest_infra_retry_")]
    assert {sensor.name.removeprefix("forest_infra_retry_") for sensor in retry_sensors} == set(defs.IDEMPOTENT_JOBS) - {
        dataset.job_name for dataset in ADDED_DATASETS}
    for name in defs.IDEMPOTENT_JOBS:
        assert defs._recovery_policy(name).max_runtime_seconds == (3600 if name == FACILITIES else defs.MAX_RUNTIME_SECONDS)


class _Instance:
    def __init__(self, started: float, runtime: str | None) -> None:
        self.started, self.runtime = started, runtime

    def get_run_record_by_id(self, run_id):
        tags = {"dagster/max_runtime": self.runtime} if self.runtime else {}
        return SimpleNamespace(start_time=self.started, dagster_run=SimpleNamespace(tags=tags))


def _deadline(instance, max_runtime: int) -> float:
    token = OWNER_LEASE.set(OwnerLease("run-1", instance))
    try:
        return defs._run_deadline_seconds(max_runtime)
    finally:
        OWNER_LEASE.reset(token)


def test_deadline_counts_from_the_run_start_not_the_step_start() -> None:
    """여러 step이 한 상한을 나눈다. 늦은 step은 run 시작부터 남은 시간만 쓴다."""
    remaining = _deadline(_Instance(time.time() - 1_500, "1800"), defs.MAX_RUNTIME_SECONDS)
    assert 1800 - 1500 - 60 - 5 <= remaining <= 1800 - 1500 - 60
    # 기동이 늦은 첫 step도 run monitoring보다 먼저 끝난다.
    assert _deadline(_Instance(time.time() - 120, "1200"), 1200) <= 1200 - 120 - 60
    # 이미 거의 다 쓴 run도 정리할 최소 시간은 준다.
    assert _deadline(_Instance(time.time() - 5_000, "1800"), 1800) == defs.MIN_RUN_DEADLINE_SECONDS


def test_deadline_falls_back_to_the_step_budget_without_run_metadata() -> None:
    assert defs._run_deadline_seconds(900) == 900 - defs.RUN_DEADLINE_MARGIN_SECONDS  # Dagster 밖

    class Broken:
        def get_run_record_by_id(self, run_id):
            raise RuntimeError("metadata down")

    assert _deadline(Broken(), 1200) == 1200 - defs.RUN_DEADLINE_MARGIN_SECONDS


def test_run_with_session_uses_the_run_deadline(tmp_path: Path, monkeypatch) -> None:
    settings = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'deadline.sqlite3'}")
    seen: list[float] = []
    original = asyncio.timeout

    def spy(delay):
        seen.append(delay)
        return original(delay)

    monkeypatch.setattr(defs.asyncio, "timeout", spy)

    async def action(session):
        return {"status": "success"}

    asyncio.run(defs._run_with_session(settings, action, max_runtime_seconds=900))
    assert seen == [900 - defs.RUN_DEADLINE_MARGIN_SECONDS]
