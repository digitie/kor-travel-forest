"""유가 수집 실패의 재시도(FUEL-RETRY-20261123).

운영(odroid, 2026-11-11~23) 유가 정기 run 36건 중 15건이 실패했다. 실패한 시도를 같은 run 안의 Dagster
step 재시도나 관리자 "재시도"로 다시 할 때, 서비스는 (1) 직전 시도가 실패였을 때만 정기 예약을 앞당기고
(2) 정기 예약 자체(다음 8시간 tick)는 옮기지 않아야 한다.
"""

from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path

from sqlalchemy import select

from app.core.time_utils import now_utc, serialize_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.models import ForestCollectionState
from app.services.forest_collection import (
    FUEL_NEXT_DUE_START_SLACK,
    OPINET_SOURCE,
    ForestCollectionService,
    _fuel_last_attempt_failed,
)
from test_forest_collection import FakeForestProvider, build_settings


def _run_twice(tmp_path: Path, provider, *, first_fails: bool, retry: bool, second_fails: bool = False):
    settings = build_settings(tmp_path)
    real_collect = provider.collect_fuel
    calls = {"count": 0}

    async def collect_fuel():
        calls["count"] += 1
        if (calls["count"] == 1 and first_fails) or (calls["count"] == 2 and second_fails):
            raise RuntimeError("Opinet browser resource policy failed command=Fetch.failRequest cause=Error")
        return await real_collect()

    provider.collect_fuel = collect_fuel

    async def run():
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)
        async with factory() as session:
            first = await service.collect(session, trigger="test")
            before = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE).execution_options(populate_existing=True))
            snapshot = {name: getattr(before, name) for name in (
                "last_started_at", "last_success_at", "next_due_at", "last_error")}
            second = await service.collect(session, trigger="test", retry_failed_fuel=retry)
            after = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE).execution_options(populate_existing=True))
        await engine.dispose()
        return first, snapshot, second, after

    result = asyncio.run(run())
    return (*result, calls["count"])


def test_retry_after_a_failed_attempt_runs_without_moving_the_regular_reservation(tmp_path: Path) -> None:
    first, before, second, after, calls = _run_twice(
        tmp_path, FakeForestProvider(), first_fails=True, retry=True)
    assert first["status"] == "failed"
    assert before["last_error"] is not None
    assert second["status"] == "success"
    assert calls == 2
    assert after.last_error is None
    # 재시도는 실패한 시도의 예약(시작 + 주기 - 여유 = 다음 정기 tick)을 그대로 둔다.
    assert serialize_utc(after.next_due_at) == serialize_utc(before["next_due_at"])
    assert serialize_utc(after.last_started_at) > serialize_utc(before["last_started_at"])
    assert second["fuel_ready"] is True


def test_failed_retry_still_keeps_the_regular_reservation(tmp_path: Path) -> None:
    first, before, second, after, calls = _run_twice(
        tmp_path, FakeForestProvider(), first_fails=True, retry=True, second_fails=True)
    assert (first["status"], second["status"], calls) == ("failed", "failed", 2)
    assert serialize_utc(after.next_due_at) == serialize_utc(before["next_due_at"])
    assert after.last_error is not None


def test_retry_does_not_bypass_the_reservation_after_a_success(tmp_path: Path) -> None:
    first, before, second, after, calls = _run_twice(
        tmp_path, FakeForestProvider(), first_fails=False, retry=True)
    assert first["status"] == "success"
    assert second["status"] == "skipped"
    assert calls == 1  # 성공 뒤의 재시도 요청은 오피넷을 다시 부르지 않는다.
    assert serialize_utc(after.next_due_at) == serialize_utc(before["next_due_at"])


def test_regular_run_does_not_bypass_the_reservation_after_a_failure(tmp_path: Path) -> None:
    provider = FakeForestProvider()
    first, before, second, after, calls = _run_twice(tmp_path, provider, first_fails=True, retry=False)
    assert (first["status"], second["status"], calls) == ("failed", "skipped", 1)
    due = serialize_utc(after.next_due_at)
    assert due == serialize_utc(before["last_started_at"]) + provider.next_fuel_interval() - FUEL_NEXT_DUE_START_SLACK


def test_last_attempt_failed_needs_an_error_newer_than_the_last_success() -> None:
    now = now_utc()
    state = ForestCollectionState(source=OPINET_SOURCE, last_started_at=now, last_success_at=now - timedelta(hours=8),
                                     last_error="x")
    assert _fuel_last_attempt_failed(state)
    assert not _fuel_last_attempt_failed(None)
    assert not _fuel_last_attempt_failed(ForestCollectionState(source=OPINET_SOURCE, last_started_at=now))
    # 성공 뒤 같은 시작의 오류(통계 등)는 "마지막 시도 실패"가 아니다.
    assert not _fuel_last_attempt_failed(ForestCollectionState(
        source=OPINET_SOURCE, last_started_at=now, last_success_at=now + timedelta(minutes=30), last_error="x"))
