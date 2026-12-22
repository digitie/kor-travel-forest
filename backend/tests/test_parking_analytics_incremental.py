"""누적 집계(`analytics_rollup`) 갱신이 예전 전체 재계산과 같은 사전집계를 만드는지 무작위 데이터로 고정한다.

기준(oracle)은 원본 관측 전체를 ORM으로 읽어 Python 중복 제거·분석 함수로 네 payload를 독립 계산한다
(`test_parking_analytics_compact._legacy_payloads`와 같은 방식). 매 단계에서 시계를 옮기고 원본을 바꾼 뒤(새 관측, 늦게 도착한
과거 관측, 같은 시각의 우선순위 다른 소스, 값 수정, 관측 삭제, 주차장 이름 변경·비활성·삭제) 갱신해 모든 범위·metric을 비교한다.
Asia/Seoul 날짜 경계(UTC 15:00)와 창 하한(마이크로초)에 걸친 관측을 일부러 넣는다.
"""
from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, event, select, text, update

from app.core.time_utils import ensure_tz
from app.main import create_app
from app.models import (
    Airport,
    AnalyticsCache,
    ParkingAnalyticsAirportSlot,
    ParkingAnalyticsRollupState,
    CollectionRun,
    ParkingAnalyticsDirty,
    ParkingAnalyticsLotSlot,
    ParkingLot,
    ParkingSnapshot,
)
from app.services import analytics_cache as cache
from app.services import analytics_rollup as rollup
from app.services.analytics import (
    build_threshold_insights,
    build_time_series,
    build_weekday_hour_patterns,
    deduplicate_snapshot_rows,
    deduplicate_snapshots,
    detect_threshold_events,
)

UTC = timezone.utc
START = datetime(2026, 11, 3, 14, 57, 41, 123456, tzinfo=UTC)
VALUES = [0, 3, 9, 10, 11, 30, 49, 50, 51, 75, 120]


class Clock:
    def __init__(self, value: datetime) -> None:
        self.value = value

    def __call__(self) -> datetime:
        return self.value


@pytest.fixture
def incremental_app(test_settings, monkeypatch):
    settings = test_settings.model_copy(update={
        "seed_sample_data": False, "scheduler_mode": "dagster", "airport_codes_csv": "GMP,PUS",
        "forest_map_current_enabled": False,
    })
    clock = Clock(START)
    monkeypatch.setattr(cache, "now_utc", clock)
    monkeypatch.setattr("app.main.now_utc", clock)
    monkeypatch.setattr("app.services.analytics.now_utc", clock)
    with TestClient(create_app(settings)) as client:
        yield client, settings, clock


def _snapshot(lot, observed_at, available, *, source="live", collected_at=None):
    total = 120
    return ParkingSnapshot(
        airport_id=lot.airport_id, parking_lot_id=lot.id, source=source, observed_at=observed_at,
        collected_at=collected_at or observed_at + timedelta(seconds=40), available_spaces=available,
        occupied_spaces=total - available, total_spaces=total,
    )


async def _seed(session, rng: random.Random, now: datetime) -> None:
    for code, name in [("GMP", "김포국제공항"), ("PUS", "김해국제공항")]:
        airport = Airport(code=code, name_ko=name, source="test", created_at=now, updated_at=now)
        session.add(airport)
        await session.flush()
        for index in range(4):
            lot = ParkingLot(airport_id=airport.id, source_lot_id=f"{code}-{index}", name=f"{name} 주차장 {index}",
                             is_active=index != 2, created_at=now, updated_at=now)
            session.add(lot)
            await session.flush()
            if index == 3:
                continue  # 활성이나 관측이 없는 주차장
            cursor = now - timedelta(days=24, minutes=rng.randrange(0, 600))
            while cursor < now:
                if rng.random() < 0.004:
                    cursor += timedelta(hours=rng.choice([2, 7, 30]))  # 수집 공백
                    continue
                # 같은 5분 격자 위 관측이 많아야 임계치 이벤트의 동률 정렬을 시험한다. 일부는 마이크로초까지 흩뜨린다.
                observed = cursor.replace(second=0, microsecond=0) if rng.random() < 0.7 else cursor
                session.add(_snapshot(lot, observed, rng.choice(VALUES)))
                if rng.random() < 0.02:
                    # 같은 관측 시각의 다른 소스: migration_ 접두어는 뒤로, 그 밖에는 늦게 수집한 쪽이 앞선다.
                    session.add(_snapshot(lot, observed, rng.choice(VALUES), source=rng.choice(["migration_http", "live_b"]),
                                          collected_at=observed + timedelta(minutes=rng.choice([-3, 5]))))
                cursor += timedelta(minutes=rng.choice([5, 5, 5, 10, 15]), microseconds=rng.randrange(0, 3) * 7)
    await session.commit()


def _oracle(airport, lot_id, snapshots, lots, now, tz="Asia/Seoul"):
    scoped = [s for s in snapshots if s.airport_id == airport.id and (lot_id is None or s.parking_lot_id == lot_id)]

    def window(days, buffer=0):
        cutoff = now - timedelta(days=days, minutes=buffer)
        return deduplicate_snapshots([s for s in scoped if ensure_tz(s.observed_at, "UTC") >= cutoff])

    events = deduplicate_snapshot_rows([
        (s, lots[s.parking_lot_id], airport) for s in scoped
        if ensure_tz(s.observed_at, "UTC") >= now - timedelta(days=14) and s.parking_lot_id in lots
    ])
    insights = build_threshold_insights(build_time_series(window(21, 10), days=21, interval_minutes=10, tz_name=tz),
                                        tz_name=tz)
    return cache.serialize_json_payload({
        "timeseries": {"generated_at": now, "airport_code": airport.code, "parking_lot_id": lot_id,
                       "days": 7, "interval_minutes": 10, "future_hours": 0,
                       "items": build_time_series(window(7, 10), days=7, interval_minutes=10, tz_name=tz)},
        "weekday_hour": build_weekday_hour_patterns(window(14), tz_name=tz),
        "threshold_events": [{**event, "crossed_at": ensure_tz(event["crossed_at"], "UTC")}
                             for event in detect_threshold_events(events, limit=20)],
        "threshold_insights": {"generated_at": now, "airport_code": airport.code, "parking_lot_id": lot_id,
                               "days": 21, "interval_minutes": 10, **insights},
    })


async def _refresh_and_compare(session, settings, now: datetime) -> dict:
    outcome: dict = {}
    await cache.refresh_default_analytics_cache(session, settings, outcome=outcome)
    await session.commit()
    session.expire_all()  # 원본을 SQL·COPY로 바꾼 경우에도 oracle이 DB 값을 읽게 한다(expire_on_commit=False).
    airports = (await session.scalars(select(Airport).order_by(Airport.id))).all()
    lots = {lot.id: lot for lot in (await session.scalars(select(ParkingLot))).all()}
    snapshots = (await session.scalars(select(ParkingSnapshot))).all()
    rows = (await session.scalars(select(AnalyticsCache).where(AnalyticsCache.generated_at == now))).all()
    actual = {(row.airport_code, row.parking_lot_id, row.metric): row for row in rows}
    compared = 0
    for airport in airports:
        scopes = [None, *sorted(lot.id for lot in lots.values() if lot.airport_id == airport.id and lot.is_active)]
        for lot_id in scopes:
            expected = _oracle(airport, lot_id, snapshots, lots, now, settings.app_timezone)
            source_times = [ensure_tz(s.observed_at, "UTC") for s in snapshots if s.airport_id == airport.id
                            and (lot_id is None or s.parking_lot_id == lot_id)]
            for metric, payload in expected.items():
                row = actual[(airport.code, lot_id, metric)]
                # 응답으로 내는 payload(생성 시각은 행을 쓴 시각, 7일 시계열 항목은 누적 집계 경로에서 칸 표로 만든다)가 원본 재계산과 같다.
                served = cache.serialize_json_payload(await cache.cached_payload(session, row))
                assert served == payload, (airport.code, lot_id, metric, now)
                assert row.payload_digest == cache.payload_digest(row.payload_json)
                if isinstance(row.payload_json, dict):
                    assert "generated_at" not in row.payload_json  # 같은 결과면 본문을 다시 쓰지 않게 생성 시각을 저장하지 않는다
                if metric == "timeseries":
                    # 누적 집계 경로는 항목을 저장하지 않는다(원본 계산 대체 경로만 저장한다).
                    assert ("items" in row.payload_json) == ("rollup_fallback" in outcome), (outcome, now)
                assert (ensure_tz(row.source_observed_at, "UTC") if row.source_observed_at else None) == max(
                    source_times, default=None)
                compared += 1
    assert compared == len(actual)
    return outcome


async def _mutate(session, rng: random.Random, now: datetime, step: int) -> None:
    lots = (await session.scalars(select(ParkingLot).order_by(ParkingLot.id))).all()
    observed_lots = [lot for lot in lots if lot.source_lot_id[-1] != "3"]
    for lot in observed_lots:
        if rng.random() < 0.85:  # 새 관측(가끔 같은 칸에 둘)
            for offset in sorted(rng.sample([0, 1, 3, 4, 6, 9], k=rng.choice([1, 1, 2]))):
                session.add(_snapshot(lot, now - timedelta(minutes=offset, seconds=rng.randrange(0, 60)),
                                      rng.choice(VALUES)))
    for _ in range(rng.randrange(1, 4)):  # 늦게 도착한 과거 관측(창 경계 근처 포함)
        lot = rng.choice(observed_lots)
        days = rng.choice([0.2, 3, 6.99, 7.0069, 13.99, 14.0001, 20.99, 21.007, 23])
        observed = now - timedelta(days=days, microseconds=rng.randrange(0, 10**6))
        session.add(_snapshot(lot, observed, rng.choice(VALUES), source=f"late_{step}_{rng.randrange(10**6)}"))
    existing = (await session.scalars(select(ParkingSnapshot).where(
        ParkingSnapshot.observed_at >= now - timedelta(days=21, minutes=30)).order_by(ParkingSnapshot.id))).all()
    for snapshot in rng.sample(existing, k=min(3, len(existing))):  # 관측 삭제
        await session.delete(snapshot)
    for snapshot in rng.sample(existing, k=min(6, len(existing))):  # 값 수정
        if snapshot in session.deleted:
            continue
        value = rng.choice(VALUES)
        snapshot.available_spaces, snapshot.occupied_spaces = value, snapshot.total_spaces - value
    if step == 2:  # 같은 관측 시각에 더 우선하는 소스가 늦게 들어온다.
        target = existing[len(existing) // 2]
        if target not in session.deleted:
            session.add(_snapshot(await session.get(ParkingLot, target.parking_lot_id), target.observed_at,
                                  rng.choice(VALUES), source="live_late", collected_at=now))
    if step == 3:
        rng.choice(observed_lots).name = f"이름 바뀐 주차장 {step}"
    if step == 4:
        lot = rng.choice([lot for lot in observed_lots if lot.is_active])
        lot.is_active = False
    await session.commit()
    if step == 5:  # 주차장 삭제(관측은 DB의 ON DELETE CASCADE)
        await session.execute(delete(ParkingLot).where(ParkingLot.id == rng.choice(observed_lots).id))
        await session.commit()
        session.expunge_all()


@pytest.mark.parametrize(("seed", "tz_name"), [
    (20261211, "Asia/Seoul"), (7, "Asia/Seoul"),
    # 정시 단위 DST(2026-11-01 뉴욕 서머타임 해제)도 UTC 격자로 같다 — 현지 시가 한 번 반복되는 날을 지난다.
    (11, "America/New_York"),
])
def test_incremental_refresh_matches_full_recompute_on_random_changes(incremental_app, seed, tz_name):
    client, settings, clock = incremental_app
    settings = settings.model_copy(update={"app_timezone": tz_name})
    rng = random.Random(seed)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            for step in range(9):
                # 5분 주기 + 가끔 몇 시간(현지 날짜·정시·창 하한이 넘어가게).
                clock.value += timedelta(minutes=rng.choice([5, 5, 7, 11]), seconds=rng.randrange(0, 60),
                                         microseconds=rng.randrange(0, 10**6))
                if step in (1, 6):
                    clock.value += timedelta(hours=rng.choice([3, 9, 26]))
                await _mutate(session, rng, clock.value, step)
                outcome = await _refresh_and_compare(session, settings, clock.value)
                assert not outcome["rollup"]["rebuilt"]
            # 바뀐 것 없이 시계만 가도(창이 밀려도) 같다.
            clock.value += timedelta(minutes=13)
            await _refresh_and_compare(session, settings, clock.value)

    asyncio.run(scenario())


def test_rebuild_marker_restores_rollups_from_source(incremental_app):
    client, settings, clock = incremental_app
    rng = random.Random(3)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            # 누적 집계를 망가뜨린 뒤 재구성 표지만 넣는다(migration·TRUNCATE와 같은 경로).
            await session.execute(update(ParkingAnalyticsLotSlot).values(available_spaces=0))
            session.add(ParkingAnalyticsDirty(parking_lot_id=None))
            await session.commit()
            clock.value += timedelta(minutes=5)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert outcome["rollup"]["rebuilt"]

    asyncio.run(scenario())


def test_steady_refresh_does_not_rescan_the_source_window(incremental_app):
    client, settings, clock = incremental_app
    rng = random.Random(11)
    engine = client.app.state.engine.sync_engine
    statements: list[str] = []
    refresh_connection = None

    def capture(connection, _cursor, statement, _parameters, _context, _executemany):
        if connection is refresh_connection and statement.lstrip().lower().startswith("select"):
            statements.append(statement.lower())

    async def scenario():
        nonlocal refresh_connection
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 0)
            refresh_connection = (await session.connection()).sync_connection
            event.listen(engine, "before_cursor_execute", capture)
            try:
                await cache.refresh_default_analytics_cache(session, settings)
            finally:
                event.remove(engine, "before_cursor_execute", capture)
            await session.rollback()

    asyncio.run(scenario())
    raw_reads = [sql for sql in statements if "parking_snapshots.available_spaces" in sql]
    # 원본은 (1) 바뀐 주차장 범위를 한 번에, (2) 그 범위 앞 6시간에 관측이 없던 주차장의 직전 관측 한 시각, (3) 공항별 요일×시간 창
    # 앞 1시간 미만 조각만 읽는다. 공항별 21일(하한만 있는) 원본 조회는 없다.
    changed = [sql for sql in raw_reads if " or " in sql]
    predecessors = [sql for sql in raw_reads if "parking_snapshots.observed_at = " in sql]
    partial_hours = [sql for sql in raw_reads if "parking_snapshots.airport_id = " in sql
                     and "parking_snapshots.observed_at < " in sql]
    assert len(changed) == 1 and len(partial_hours) == 2
    assert len(raw_reads) == len(changed) + len(predecessors) + len(partial_hours)


def test_snapshot_triggers_mark_only_analytic_changes(incremental_app):
    client, _settings, clock = incremental_app

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, random.Random(5), clock.value)
            await session.execute(delete(ParkingAnalyticsDirty))
            run = CollectionRun(trigger="test", status="success", started_at=clock.value)
            session.add(run)
            await session.flush()
            snapshot = await session.scalar(select(ParkingSnapshot).order_by(ParkingSnapshot.id).limit(1))
            await session.execute(update(ParkingSnapshot).where(ParkingSnapshot.id == snapshot.id)
                                  .values(collection_run_id=run.id))
            await session.commit()
            # 분석 밖 열(수집 실행 연결)만 바뀌면 표지가 없다.
            assert (await session.scalars(select(ParkingAnalyticsDirty))).all() == []
            await session.execute(update(ParkingSnapshot).where(ParkingSnapshot.id == snapshot.id)
                                  .values(available_spaces=snapshot.total_spaces))
            await session.execute(delete(ParkingSnapshot).where(ParkingSnapshot.id == snapshot.id + 1))
            await session.commit()
            markers = (await session.scalars(select(ParkingAnalyticsDirty))).all()
            assert {marker.parking_lot_id for marker in markers} == {snapshot.parking_lot_id}
            if session.bind.dialect.name == "postgresql":
                await session.execute(text("TRUNCATE parking_snapshots CASCADE"))
                await session.commit()
                markers = (await session.scalars(select(ParkingAnalyticsDirty))).all()
                assert any(marker.parking_lot_id is None for marker in markers)

    asyncio.run(scenario())


@pytest.mark.parametrize(("tz_name", "supported"), [
    ("Asia/Seoul", True), ("UTC", True), ("America/New_York", True), ("Asia/Kolkata", False),
    ("Australia/Lord_Howe", False),
])
def test_rollup_requires_whole_hour_offsets(tz_name, supported):
    # 2026-10~11월: 뉴욕(정시 전환)·로드하우(30분 DST 전환)를 모두 지난다.
    start = datetime(2026, 9, 25, tzinfo=UTC)
    assert rollup.rollup_supported(tz_name, start, start + timedelta(days=60)) is supported


def _postgres_only(client):
    if client.app.state.engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL 문장 단위 trigger·savepoint·COPY·migration 시험")


async def _markers(session):
    return (await session.scalars(select(ParkingAnalyticsDirty))).all()


def test_bulk_upsert_and_copy_statements_are_marked(incremental_app):
    """여러 주차장·여러 행을 한 문장으로 쓰는 경로(VALUES 여러 행 upsert, COPY)도 표지를 남겨 같은 결과를 낸다."""
    client, settings, clock = incremental_app
    _postgres_only(client)
    rng = random.Random(21)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            lots = (await session.scalars(select(ParkingLot).where(ParkingLot.source_lot_id.not_like("%-3"))
                                          .order_by(ParkingLot.id))).all()
            clock.value += timedelta(minutes=6)
            existing = (await session.scalars(select(ParkingSnapshot).where(
                ParkingSnapshot.observed_at >= clock.value - timedelta(days=10)).order_by(ParkingSnapshot.id).limit(40))).all()
            rows = [(lot.airport_id, lot.id, clock.value - timedelta(minutes=2), rng.choice(VALUES)) for lot in lots]
            rows += [(s.airport_id, s.parking_lot_id, s.observed_at, rng.choice(VALUES)) for s in existing[::4]]
            values = ", ".join(
                f"({airport}, {lot}, 'live', '{observed.isoformat()}', '{clock.value.isoformat()}', {120 - value}, 120, {value})"
                for airport, lot, observed, value in rows)
            await session.execute(text(
                "INSERT INTO parking_snapshots (airport_id, parking_lot_id, source, observed_at, collected_at, "
                "occupied_spaces, total_spaces, available_spaces) VALUES " + values +
                " ON CONFLICT (parking_lot_id, observed_at, source) DO UPDATE SET "
                "available_spaces = EXCLUDED.available_spaces, occupied_spaces = EXCLUDED.occupied_spaces"))
            await session.commit()
            await _refresh_and_compare(session, settings, clock.value)

            clock.value += timedelta(minutes=5)
            raw = (await session.connection()).sync_connection.connection.driver_connection
            records = [(lot.airport_id, lot.id, "copy", clock.value - timedelta(minutes=1, seconds=i), clock.value,
                        120 - (v := rng.choice(VALUES)), 120, v)
                       for i, lot in enumerate(lots) for _ in range(1)]
            records += [(lots[0].airport_id, lots[0].id, "copy_late", clock.value - timedelta(days=13, minutes=i),
                         clock.value, 60, 120, 60) for i in range(3)]
            await raw.copy_records_to_table("parking_snapshots", records=records, columns=[
                "airport_id", "parking_lot_id", "source", "observed_at", "collected_at",
                "occupied_spaces", "total_spaces", "available_spaces"])
            await session.commit()
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert not outcome["rollup"]["rebuilt"]

    asyncio.run(scenario())


def test_snapshot_committed_during_refresh_is_picked_up_next_time(incremental_app, monkeypatch):
    """표지를 꺼낸 뒤 다른 세션이 관측을 commit해도(표지는 남는다) 다음 갱신이 반영한다."""
    client, settings, clock = incremental_app
    _postgres_only(client)
    rng = random.Random(33)
    original = rollup._recompute_ranges
    injected = []

    async def racing(session, ranges, horizon, result, *, chunk_size):
        if not injected:
            async with client.app.state.session_factory() as other:
                lots = (await other.scalars(select(ParkingLot).where(ParkingLot.source_lot_id.not_like("%-3")))).all()
                for lot in lots:
                    other.add(_snapshot(lot, clock.value - timedelta(seconds=30), rng.choice(VALUES), source="racing"))
                await other.commit()
            injected.append(True)
        return await original(session, ranges, horizon, result, chunk_size=chunk_size)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 0)
            monkeypatch.setattr(rollup, "_recompute_ranges", racing)
            await cache.refresh_default_analytics_cache(session, settings)
            await session.commit()
            monkeypatch.setattr(rollup, "_recompute_ranges", original)
            assert injected and any(m.parking_lot_id is not None for m in await _markers(session))
            clock.value += timedelta(minutes=1)
            await _refresh_and_compare(session, settings, clock.value)

    asyncio.run(scenario())


def test_failed_rollup_sync_falls_back_to_source_and_recovers(incremental_app, monkeypatch):
    client, settings, clock = incremental_app
    rng = random.Random(44)
    original = rollup._recompute_ranges

    async def failing(*_args, **_kwargs):
        raise RuntimeError("statement timeout (simulated)")

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 0)
            monkeypatch.setattr(rollup, "_recompute_ranges", failing)
            outcome = await _refresh_and_compare(session, settings, clock.value)  # 원본 계산으로 같은 결과
            assert outcome["rollup_fallback"] == "sync_failed" and "rollup" not in outcome
            # PostgreSQL은 savepoint로 꺼낸 표지가 되돌아오고, SQLite는 전체 재구성 표지로 바뀐다. 어느 쪽이든 남는다.
            assert await _markers(session)
            monkeypatch.setattr(rollup, "_recompute_ranges", original)
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 1)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert "rollup_fallback" not in outcome

    asyncio.run(scenario())


def test_unsupported_timezone_does_not_accumulate_markers(incremental_app):
    client, settings, clock = incremental_app
    settings = settings.model_copy(update={"app_timezone": "Asia/Kolkata"})  # +05:30
    rng = random.Random(55)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            for step in range(3):
                outcome = await _refresh_and_compare(session, settings, clock.value)
                assert outcome["rollup_fallback"] == "timezone_unsupported"
                markers = await _markers(session)
                assert [m.parking_lot_id for m in markers] == [None]
                clock.value += timedelta(minutes=5)
                await _mutate(session, rng, clock.value, step)

    asyncio.run(scenario())


def test_disabled_trigger_is_not_trusted_and_forces_rebuild(incremental_app):
    client, settings, clock = incremental_app
    _postgres_only(client)
    rng = random.Random(66)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            fingerprint = (await session.get(ParkingAnalyticsRollupState, 1)).trigger_fingerprint
            await session.execute(text("ALTER TABLE parking_snapshots DISABLE TRIGGER trg_parking_analytics_dirty_insert"))
            await session.commit()
            try:
                clock.value += timedelta(minutes=5)
                await _mutate(session, rng, clock.value, 0)  # INSERT는 표지 없이 들어간다
                outcome = await _refresh_and_compare(session, settings, clock.value)
                assert outcome["rollup_fallback"] == "trigger_untrusted"
                assert [m.parking_lot_id for m in await _markers(session)] == [None]
            finally:
                await session.execute(text("ALTER TABLE parking_snapshots ENABLE TRIGGER trg_parking_analytics_dirty_insert"))
                await session.commit()
            # 다시 켠 뒤: 표지를 비워도 trigger 정의 지문이 바뀌어 전체 재구성한다.
            await session.execute(delete(ParkingAnalyticsDirty))
            await session.commit()
            clock.value += timedelta(minutes=5)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert outcome["rollup"]["rebuilt"]
            session.expire_all()
            assert (await session.get(ParkingAnalyticsRollupState, 1)).trigger_fingerprint != fingerprint

    asyncio.run(scenario())


def test_migration_downgrade_and_upgrade_over_existing_data_rebuilds(incremental_app):
    """0062 downgrade → (0062 이전 덤프 복원처럼 남은 파생 표) → upgrade가 실패하지 않고, 첫 갱신이 기존 원본으로 채운다."""
    from test_parking_coverage_migration import _step

    from app.db.session import ALEMBIC_HEAD

    client, settings, clock = incremental_app
    _postgres_only(client)
    rng = random.Random(77)
    previous = "0061_reference_revision_memos"

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
        engine = client.app.state.engine
        async with engine.begin() as connection:
            await connection.run_sync(lambda sync: _step(sync, "downgrade", previous))
        async with engine.begin() as connection:
            assert not (await connection.execute(text(
                "SELECT tgname FROM pg_trigger WHERE tgname LIKE 'trg_parking_analytics%'"))).all()
            assert (await connection.execute(text("SELECT to_regclass('parking_analytics_lot_slots')"))).scalar() is None
            await connection.execute(text("CREATE TABLE parking_analytics_lot_slots (leftover int)"))
        async with engine.begin() as connection:
            await connection.run_sync(lambda sync: _step(sync, "upgrade", ALEMBIC_HEAD))
        async with client.app.state.session_factory() as session:
            assert [m.parking_lot_id for m in await _markers(session)] == [None]
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 0)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert outcome["rollup"]["rebuilt"]
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 1)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert not outcome["rollup"]["rebuilt"]

    asyncio.run(scenario())


def _api_json(model, payload):
    return model(**payload).model_dump(mode="json")


def test_public_routes_serve_slot_built_timeseries_identical_to_source(incremental_app):
    """단독 route·대시보드 묶음이 칸 표에서 만든 7일 시계열·행 생성 시각을 넣은 인사이트를 원본 재계산과 같은 JSON으로 낸다."""
    from app.schemas import ParkingTimeSeriesResponse, ThresholdInsightsResponse

    client, settings, clock = incremental_app
    rng = random.Random(91)

    async def prepare():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            clock.value += timedelta(minutes=7)
            await _mutate(session, rng, clock.value, 0)
            await _refresh_and_compare(session, settings, clock.value)
            airports = (await session.scalars(select(Airport).order_by(Airport.id))).all()
            lots = {lot.id: lot for lot in (await session.scalars(select(ParkingLot))).all()}
            snapshots = (await session.scalars(select(ParkingSnapshot))).all()
            return [(airport.code, lot_id, _oracle(airport, lot_id, snapshots, lots, clock.value, settings.app_timezone))
                    for airport in airports
                    for lot_id in [None, *sorted(lot.id for lot in lots.values()
                                                 if lot.airport_id == airport.id and lot.is_active)]]

    for code, lot_id, expected in asyncio.run(prepare()):
        scope = f"airport_code={code}" + (f"&parking_lot_id={lot_id}" if lot_id else "")
        series = client.get(f"/v1/parking/analytics/timeseries?{scope}")
        assert series.status_code == 200
        assert series.json() == _api_json(ParkingTimeSeriesResponse, expected["timeseries"])
        insights = client.get(f"/v1/parking/analytics/threshold-insights?{scope}")
        assert insights.json() == _api_json(ThresholdInsightsResponse, expected["threshold_insights"])
        bundle = client.get(f"/v1/dashboard/analytics?{scope}")
        # _mutate의 관측은 수집 시각이 생성 시각보다 늦을 수 있어 유예로 낼 수 있다(값은 같은 사전집계).
        assert bundle.headers["X-Analytics-Source"] in {"cache", "cache-grace"}
        assert bundle.json()["time_series"] == _api_json(ParkingTimeSeriesResponse, expected["timeseries"])
        assert bundle.json()["threshold_insights"] == _api_json(ThresholdInsightsResponse, expected["threshold_insights"])


def test_timeseries_cache_is_not_built_from_a_later_rollup_generation(incremental_app):
    """칸 표가 사전집계 행의 생성 시점과 다르면(그 뒤 갱신 commit, 갱신에서 빠진 범위) 칸 표로 만들지 않는다 — 원본으로 계산한다."""
    from app.schemas import ParkingTimeSeriesResponse

    client, settings, clock = incremental_app
    rng = random.Random(92)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            state = await session.get(ParkingAnalyticsRollupState, 1)
            assert ensure_tz(state.synced_at, "UTC") == clock.value
            original = rollup.load_timeseries_items
            calls = []

            async def counting(session, **kwargs):
                calls.append(kwargs["generated_at"])
                return await original(session, **kwargs)

            rollup.load_timeseries_items = counting
            try:
                # 칸 표가 더 오래된 동기화(이 행만 갱신에서 빠짐)면 다시 골라도 같다 — 한 번만 읽고 원본 계산으로 넘어간다.
                state.synced_at = clock.value - timedelta(seconds=1)
                await session.commit()
                assert await cache.load_cached_analytics(
                    session, metric=cache.METRIC_TIMESERIES, airport_code="GMP", parking_lot_id=None, days=7,
                    interval_minutes=10, refresh_grace=True) is None
                assert len(calls) == 1
                # 더 새 동기화(그 사이 갱신 commit)면 행을 다시 고른다(여기서는 행이 그대로라 상한까지).
                calls.clear()
                state.synced_at = clock.value + timedelta(seconds=1)
                await session.commit()
                assert await cache.load_cached_analytics(
                    session, metric=cache.METRIC_TIMESERIES, airport_code="GMP", parking_lot_id=None, days=7,
                    interval_minutes=10, refresh_grace=True) is None
                assert len(calls) == 3
            finally:
                rollup.load_timeseries_items = original
            # 인사이트는 칸 표와 무관하게 그대로 낸다.
            assert await cache.load_cached_analytics(
                session, metric=cache.METRIC_THRESHOLD_INSIGHTS, airport_code="GMP", parking_lot_id=None, days=21,
                interval_minutes=10) is not None
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            lots = {lot.id: lot for lot in (await session.scalars(select(ParkingLot))).all()}
            snapshots = (await session.scalars(select(ParkingSnapshot))).all()
            return _oracle(airport, None, snapshots, lots, clock.value, settings.app_timezone)["timeseries"]

    expected = asyncio.run(scenario())
    response = client.get("/v1/dashboard/analytics?airport_code=GMP")
    assert response.headers["X-Analytics-Source"] == "mixed"
    assert response.json()["time_series"] == _api_json(ParkingTimeSeriesResponse, expected)


def test_timeseries_cache_reselects_when_refresh_commits_between_reads(incremental_app, monkeypatch):
    """고른 행과 칸 표 읽기 사이에 갱신이 commit되면 새 행을 다시 골라 그 생성 시점의 칸 표로 만든다."""
    client, settings, clock = incremental_app
    rng = random.Random(93)
    original = rollup.load_timeseries_items
    calls = []

    async def racing(session, **kwargs):
        if not calls:
            # 다른 세션의 갱신이 이 사이에 commit된다.
            async with client.app.state.session_factory() as other:
                await cache.refresh_default_analytics_cache(other, settings)
                await other.commit()
        calls.append(kwargs["generated_at"])
        return await original(session, **kwargs)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            first = clock.value
            clock.value += timedelta(minutes=3)
            await _mutate(session, rng, clock.value, 0)
            monkeypatch.setattr(rollup, "load_timeseries_items", racing)
            payload = await cache.load_cached_analytics(
                session, metric=cache.METRIC_TIMESERIES, airport_code="PUS", parking_lot_id=None, days=7,
                interval_minutes=10, refresh_grace=True)
            monkeypatch.setattr(rollup, "load_timeseries_items", original)
            assert [ensure_tz(value, "UTC") for value in calls] == [first, clock.value]
            airport = await session.scalar(select(Airport).where(Airport.code == "PUS"))
            lots = {lot.id: lot for lot in (await session.scalars(select(ParkingLot))).all()}
            snapshots = (await session.scalars(select(ParkingSnapshot))).all()
            assert cache.serialize_json_payload(payload) == _oracle(
                airport, None, snapshots, lots, clock.value, settings.app_timezone)["timeseries"]

    asyncio.run(scenario())


def test_steady_refresh_rewrites_only_changed_payload_bodies(incremental_app):
    """정상 갱신은 7일 시계열 본문을 쓰지 않고, 생성 시각만 바뀐 인사이트·이벤트 본문도 다시 쓰지 않는다."""
    client, settings, clock = incremental_app
    rng = random.Random(94)
    engine = client.app.state.engine.sync_engine
    updated_ids: list[int] = []

    def capture(_connection, _cursor, statement, parameters, _context, executemany):
        normalized = statement.lower().lstrip()
        if normalized.startswith("update analytics_caches") and "payload_json=" in normalized:
            rows = parameters if executemany else [parameters]
            updated_ids.extend(row[-1] if isinstance(row, (tuple, list)) else row["analytics_caches_id"] for row in rows)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            for _ in range(3):
                clock.value += timedelta(minutes=5)
                await _mutate(session, rng, clock.value, 0)
                event.listen(engine, "before_cursor_execute", capture)
                try:
                    await _refresh_and_compare(session, settings, clock.value)
                finally:
                    event.remove(engine, "before_cursor_execute", capture)
            metrics = {row.id: row.metric for row in (await session.scalars(select(AnalyticsCache))).all()}
            return {metrics[row_id] for row_id in updated_ids}

    rewritten = asyncio.run(scenario())
    assert "timeseries" not in rewritten
    assert rewritten <= {"weekday_hour", "threshold_events", "threshold_insights"}


def test_first_refresh_after_0063_rebuilds_airport_slots_from_lot_slots(incremental_app):
    """배포 전환: 0063 migrate 뒤 새 이미지 전에 옛(0062) 코드 갱신이 돌면 주차장 칸만 바뀌고 공항 칸 합계는 그대로다(또는 비었다).
    새 코드의 첫 갱신(`synced_at` 없음)은 공항 칸 합계를 주차장 칸에서 통째로 다시 만들어, 응답이 원본 재계산과 같다."""
    client, settings, clock = incremental_app
    rng = random.Random(95)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            # 0063 직후 상태: synced_at 없음. 옛 코드 갱신이 주차장 칸을 바꾸고 공항 칸 합계는 건드리지 않은 상황을 공항 칸 합계 삭제로 만든다.
            state = await session.get(ParkingAnalyticsRollupState, 1)
            state.synced_at = None
            state.lot_count = state.lot_id_sum = None
            await session.execute(delete(ParkingAnalyticsAirportSlot))
            await session.commit()
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 0)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert outcome["rollup"]["airport_slots_backfilled"] and not outcome["rollup"]["rebuilt"]
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 1)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert not outcome["rollup"]["airport_slots_backfilled"]

    asyncio.run(scenario())


def test_deleted_lot_is_not_read_from_stale_airport_slots(incremental_app):
    """주차장 삭제(CASCADE)는 갱신 밖에서 주차장 칸을 지운다. 다음 갱신 전까지 공항 칸 합계(삭제된 주차장 포함)와 주차장별 최신 칸(제외)이
    어긋나므로 칸 표로 만들지 않고 원본으로 계산한다."""
    from app.schemas import ParkingTimeSeriesResponse

    client, settings, clock = incremental_app
    rng = random.Random(96)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            victim = await session.scalar(select(ParkingLot).where(
                ParkingLot.airport_id == airport.id, ParkingLot.source_lot_id == "GMP-0"))
            await session.execute(delete(ParkingLot).where(ParkingLot.id == victim.id))
            await session.commit()
            assert await cache.load_cached_analytics(
                session, metric=cache.METRIC_TIMESERIES, airport_code="GMP", parking_lot_id=None, days=7,
                interval_minutes=10, refresh_grace=True) is None
            lots = {lot.id: lot for lot in (await session.scalars(select(ParkingLot))).all()}
            snapshots = (await session.scalars(select(ParkingSnapshot))).all()
            return _oracle(airport, None, snapshots, lots, clock.value, settings.app_timezone)["timeseries"]

    expected = asyncio.run(scenario())
    response = client.get("/v1/dashboard/analytics?airport_code=GMP")
    assert response.json()["time_series"] == _api_json(ParkingTimeSeriesResponse, expected)


def test_migration_0063_backfills_airport_slots_without_a_rebuild_marker(incremental_app):
    """운영은 0062에서 0063만 올린다. 0063은 공항 칸 합계를 주차장 칸에서 바로 채우고 재구성 표지를 넣지 않는다(옛 코드가 꺼내 가면
    공항 칸 합계 없이 끝난다)."""
    from test_parking_coverage_migration import _step

    from app.db.session import ALEMBIC_HEAD

    client, settings, clock = incremental_app
    _postgres_only(client)
    rng = random.Random(97)

    async def scenario():
        async with client.app.state.session_factory() as session:
            await _seed(session, rng, clock.value)
            await _refresh_and_compare(session, settings, clock.value)
        engine = client.app.state.engine
        async with engine.begin() as connection:
            await connection.run_sync(lambda sync: _step(sync, "downgrade", "0062_parking_analytics_rollup"))
        async with engine.begin() as connection:
            await connection.run_sync(lambda sync: _step(sync, "upgrade", ALEMBIC_HEAD))
        async with client.app.state.session_factory() as session:
            assert await _markers(session) == []
            expected = (await session.execute(text(
                "SELECT airport_id, slot_at, sum(available_spaces), sum(occupied_spaces), sum(total_spaces), count(*) "
                "FROM parking_analytics_lot_slots GROUP BY 1, 2 ORDER BY 1, 2"))).all()
            actual = (await session.execute(text(
                "SELECT airport_id, slot_at, available_sum, occupied_sum, total_sum, lot_count "
                "FROM parking_analytics_airport_slots ORDER BY 1, 2"))).all()
            assert expected and [tuple(row) for row in actual] == [tuple(row) for row in expected]
            clock.value += timedelta(minutes=5)
            await _mutate(session, rng, clock.value, 0)
            outcome = await _refresh_and_compare(session, settings, clock.value)
            assert not outcome["rollup"]["rebuilt"]

    asyncio.run(scenario())
