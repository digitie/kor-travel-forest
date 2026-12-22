from __future__ import annotations

import asyncio
from collections import OrderedDict
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from opinet import ProductCode, StationType
from opinet.experimental import (
    BrowserFuelPrice,
    BrowserRegion,
    BrowserStation,
    OpinetBrowserCollector,
    OpinetBrowserSnapshot,
    parse_browser_response,
)
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.main import cached_forest_statistics, create_app
from app.models import (
    CollectionRun,
    FuelLatestPrice,
    FuelPriceSnapshot,
    FuelStation,
    ForestCollectionState,
)
from app.services.forest_collection import (
    OPINET_SOURCE,
    LiveForestProvider,
    ForestCollectionService,
    upsert_latest_fuel_prices,
)


class FakeForestProvider:
    mode = "fixture"
    enabled_sources = (OPINET_SOURCE,)

    def __init__(self) -> None:
        self.observed_at = now_utc()

    async def collect_fuel(self) -> OpinetBrowserSnapshot:
        region = BrowserRegion(
            sido_value="11",
            sido_name="서울",
            sigungu_value="110",
            sigungu_name="테스트구",
        )
        station = BrowserStation(
            region=region,
            query_level="sigungu",
            source_kinds=("station",),
            station_id="S-1",
            name="테스트주유소",
            brand_code="SKE",
            brand_name="테스트",
            phone="02-000-0000",
            address="서울 테스트구",
            business_number="123-45-67890",
            cb_code="CB-1",
            station_type=StationType.GAS_STATION,
            katec_x=950000.0,
            katec_y=1950000.0,
            lon=127.1,
            lat=37.4,
            prices=(
                BrowserFuelPrice(
                    product_code=ProductCode.GASOLINE,
                    price=1700.5,
                    updated_at=self.observed_at,
                ),
            ),
            is_illegal=False,
            is_self=True,
            is_24h=True,
            is_kpetro=True,
            is_electronic=True,
            is_good=False,
            is_good_strong=False,
            is_region_franchise=False,
            has_carwash=True,
            has_maintenance=False,
            has_cvs=True,
            cs_yn=True,
            discount_info=None,
            save_event_info=None,
            representative_event_info=None,
            on_event_info=None,
            other_business_info=None,
            raw={"UNI_ID": "S-1"},
        )
        return OpinetBrowserSnapshot(
            collected_at=self.observed_at,
            source_url="https://www.opinet.co.kr/searRgSelect.do",
            regions=(region,),
            stations=(station,),
        )

    def next_fuel_interval(self) -> timedelta:
        return timedelta(hours=10)


def build_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'forest.sqlite3'}",
        enable_scheduler=False,
        forest_collection_enabled=True,
        forest_collect_interval_seconds=300,
    )


def test_live_provider_uses_the_safe_opinet_response_timeout_default(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    provider = LiveForestProvider(settings)
    assert settings.opinet_browser_timeout_ms == 60_000
    assert provider.opinet is not None
    assert provider.opinet.timeout_ms == 60_000


def test_lifespan_cancels_the_fuel_scheduler_task(tmp_path: Path, monkeypatch) -> None:
    settings = build_settings(tmp_path)
    settings.enable_scheduler = True
    ready = asyncio.Event()
    cancelled: list[bool] = []

    async def fuel_scheduler(_app):
        ready.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.append(True)

    monkeypatch.setattr("app.main._run_fuel_scheduler", fuel_scheduler)
    monkeypatch.setattr("app.services.forest_collection.build_forest_provider", lambda _settings: FakeForestProvider())
    with TestClient(create_app(settings)) as client:
        client.portal.call(asyncio.wait_for, ready.wait(), 5)
        assert cancelled == []
    assert cancelled == [True]


def test_second_collection_inside_the_interval_is_skipped(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    provider = FakeForestProvider()
    provider.collect_fuel = AsyncMock(wraps=provider.collect_fuel)

    async def run() -> tuple[dict, dict, int]:
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)
        async with factory() as session:
            first = await service.collect(session, trigger="test")
        async with factory() as session:
            second = await service.collect(session, trigger="test")
            assert (await service.status(session))["last_run"]["id"] == first["collection_run_id"]
        await engine.dispose()
        return first, second, provider.collect_fuel.await_count

    first, second, calls = asyncio.run(run())
    assert (first["status"], first["fuel_station_count"], first["fuel_price_count"]) == ("success", 1, 1)
    assert (second["status"], second["fuel_station_count"], second["fuel_price_count"]) == ("skipped", 0, 0)
    assert calls == 1


def test_fuel_collection_takes_its_database_lock() -> None:
    async def run() -> None:
        session = SimpleNamespace(
            get_bind=lambda: SimpleNamespace(dialect=SimpleNamespace(name="postgresql")),
            execute=AsyncMock(),
        )
        await ForestCollectionService._acquire_database_lock(session)
        assert [call.args[1]["lock_key"] for call in session.execute.await_args_list] == [420041]

    asyncio.run(run())


def test_postgres_slow_fuel_releases_transaction_and_reservation_excludes_duplicate(client) -> None:
    if client.app.state.engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL advisory lock 검증")

    async def run() -> None:
        provider = FakeForestProvider()
        fuel_started = asyncio.Event()
        release_fuel = asyncio.Event()
        original_collect_fuel = provider.collect_fuel

        async def slow_fuel():
            fuel_started.set()
            await release_fuel.wait()
            return await original_collect_fuel()

        provider.collect_fuel = AsyncMock(side_effect=slow_fuel)
        first = ForestCollectionService(client.app.state.settings, provider)
        second = ForestCollectionService(client.app.state.settings, provider)

        async def collect(service):
            async with client.app.state.session_factory() as session:
                return await service.collect(session)

        fuel = asyncio.create_task(collect(first))
        try:
            await asyncio.wait_for(fuel_started.wait(), 5)
            duplicate = await asyncio.wait_for(collect(second), 5)
            assert duplicate["status"] == "skipped"
            async with client.app.state.session_factory() as session:
                state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == OPINET_SOURCE))
                assert state.last_started_at is not None
                assert serialize_utc(state.next_due_at) > now_utc() + timedelta(hours=7)
        finally:
            release_fuel.set()
            await fuel
        provider.collect_fuel.assert_awaited_once()

    client.portal.call(run)


def test_cancelled_fuel_keeps_durable_reservation_and_has_no_open_transaction(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        started = asyncio.Event()
        provider = FakeForestProvider()
        async with factory() as session:
            async def collect_fuel():
                assert not session.in_transaction()
                started.set()
                await asyncio.Event().wait()

            provider.collect_fuel = AsyncMock(side_effect=collect_fuel)
            service = ForestCollectionService(settings, provider)
            task = asyncio.create_task(service.collect(session))
            await asyncio.wait_for(started.wait(), 5)
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        async with factory() as session:
            replacement = ForestCollectionService(settings, provider)
            result = await replacement.collect(session)
            assert result["status"] == "skipped"
            assert await replacement.next_collection_delay(session) > 7 * 3600
            state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == OPINET_SOURCE))
            assert state.last_error == "collection cancelled"
        provider.collect_fuel.assert_awaited_once()
        await engine.dispose()

    asyncio.run(run())


@pytest.mark.parametrize("lpg_first", [False, True], ids=["gasoline-first", "lpg-first"])
def test_opinet_cross_region_uid_merge_preserves_stored_prices_and_sources(client, monkeypatch, lpg_first) -> None:
    """실제 provider 병합 결과가 전역 UID 저장에서도 가격·출처를 보존해야 한다."""
    first_region = BrowserRegion(
        sido_value="11", sido_name="서울", sigungu_value="R1", sigungu_name="첫검색지역"
    )
    later_region = replace(first_region, sigungu_value="R2", sigungu_name="다음검색지역")
    gasoline_updated = "2026-09-19 10:00:00"
    lpg_updated = "2026-09-19 11:00:00"
    first_row = {
        "UNI_ID": "S-CROSS-REGION",
        "OS_NM": "지역경계주유소",
        "B034_P": "99999",
        "B027_P": "1700",
        "D047_P": "99999",
        "C004_P": "99999",
        "K015_P": "99999",
        "B027_DT": gasoline_updated,
        "LPG_YN": "N",
    }
    later_row = {
        **first_row,
        "B027_P": "99999",
        "K015_P": "1100",
        "K015_DT": lpg_updated,
        "LPG_YN": "Y",
    }
    if lpg_first:
        first_row, later_row = later_row, first_row
    first_stations = parse_browser_response(
        {"list": [first_row]}, region=first_region, station_kind="station", query_level="sigungu"
    )
    later_stations = parse_browser_response(
        {"list": [later_row]}, region=later_region, station_kind="lpg", query_level="sigungu"
    )
    expected_prices = {
        "B027": (1700, (later_stations if lpg_first else first_stations)[0]
                 .price_by_product[ProductCode.GASOLINE].updated_at),
        "K015": (1100, (first_stations if lpg_first else later_stations)[0]
                 .price_by_product[ProductCode.LPG].updated_at),
    }
    collector = OpinetBrowserCollector()
    page = object()
    discover = AsyncMock(return_value=[first_region, later_region])
    activate = AsyncMock()
    search = AsyncMock(side_effect=[first_stations, (), (), later_stations])
    # 네트워크/브라우저 경계만 대체하고 collect_page의 UID 병합은 실제 구현을 사용한다.
    monkeypatch.setattr(collector, "_discover_regions", discover)
    monkeypatch.setattr(collector, "_activate_tab", activate)
    monkeypatch.setattr(collector, "_search_region", search)
    provider = FakeForestProvider()
    provider.enabled_sources = (OPINET_SOURCE,)
    service = client.app.state.forest_collection_service
    service.provider = provider

    async def collect_and_verify() -> None:
        snapshot = await collector.collect_page(page)
        provider.collect_fuel = AsyncMock(return_value=snapshot)
        async with client.app.state.session_factory() as session:
            result = await service.collect(session, trigger="test")
        assert result["status"] == "success"
        assert result["fuel_station_count"] == 1
        # 새 세션에서 commit된 저장값을 검사한다. provider 병합을 backend에서 재구현하지 않는다.
        async with client.app.state.session_factory() as session:
            stations = (await session.scalars(select(FuelStation))).all()
            assert len(stations) == 1
            station = stations[0]
            prices = (await session.scalars(select(FuelPriceSnapshot).where(
                FuelPriceSnapshot.fuel_station_id == station.id
            ))).all()
            for product_code, (expected_price, expected_updated_at) in expected_prices.items():
                product_prices = [price for price in prices if price.product_code == product_code]
                assert len(product_prices) == 1
                price = product_prices[0]
                assert price.price == expected_price
                assert serialize_utc(price.provider_updated_at) == serialize_utc(expected_updated_at)
                assert serialize_utc(price.observed_at) == serialize_utc(expected_updated_at)
            assert station.source_station_id == "S-CROSS-REGION"
            assert station.source_kinds == ["station", "lpg"]
            assert station.station_type == StationType.BOTH.value
            # region은 실제 소재지가 아니라 최초 검색지역이라는 provider 계약이다.
            assert (station.sido_value, station.sigungu_value) == ("11", "R1")
            assert station.sigungu_name == first_region.sigungu_name
        assert len(snapshot.stations) == 1
        provider.collect_fuel.assert_awaited_once_with()
        discover.assert_awaited_once_with(page)
        assert [(call.args[1], call.kwargs["station_kind"]) for call in search.await_args_list] == [
            (first_region, "station"), (later_region, "station"),
            (first_region, "lpg"), (later_region, "lpg"),
        ]

    client.portal.call(collect_and_verify)


def test_station_only_opinet_snapshot_is_not_a_fuel_success(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    provider = FakeForestProvider()

    async def run() -> None:
        snapshot = await provider.collect_fuel()
        provider.collect_fuel = AsyncMock(return_value=replace(
            snapshot, stations=tuple(replace(station, prices=()) for station in snapshot.stations)
        ))
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)
        async with factory() as session:
            result = await service.collect(session)
            assert result["status"] == "failed"
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE
            ))
            assert state.last_success_at is None
            assert state.last_error is not None
        await engine.dispose()

    asyncio.run(run())


def test_empty_opinet_snapshot_does_not_mark_fuel_success(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)

    class EmptyFuelProvider(FakeForestProvider):
        async def collect_fuel(self) -> OpinetBrowserSnapshot:
            return OpinetBrowserSnapshot(
                collected_at=self.observed_at,
                source_url="https://www.opinet.co.kr/searRgSelect.do",
                regions=(),
                stations=(),
            )

    async def run() -> tuple[dict, ForestCollectionState | None]:
        engine, session_factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, EmptyFuelProvider())
        async with session_factory() as session:
            summary = await service.collect(session, trigger="test")
            fuel_state = await session.scalar(
                select(ForestCollectionState).where(ForestCollectionState.source == OPINET_SOURCE)
            )
        await engine.dispose()
        return summary, fuel_state

    summary, fuel_state = asyncio.run(run())

    assert summary["status"] == "partial_success"
    assert fuel_state is not None
    assert fuel_state.last_success_at is None
    assert fuel_state.last_error is not None


def test_forest_openapi_returns_stored_data_and_statistics(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        service = client.app.state.forest_collection_service
        provider = FakeForestProvider()
        service.provider = provider

        async def collect() -> None:
            async with client.app.state.session_factory() as session:
                await service.collect(session, trigger="test")

        asyncio.run(collect())

        fuel = client.get("/v1/forest/fuel/stations", params={"sido_value": "11"})
        statistics = client.get("/v1/forest/statistics")
        status = client.get("/v1/forest/collector-status")

    assert fuel.status_code == 200
    assert fuel.json()["items"][0]["prices"][0]["product_code"] == "B027"
    assert statistics.status_code == 200
    assert statistics.json()["fuel_prices"][0]["average_price"] == 1700.5
    assert status.status_code == 200
    assert {item["source"] for item in status.json()["sources"]} == {OPINET_SOURCE}
    assert status.json()["last_run"]["status"] == "success"
    assert status.json()["last_run"]["trigger"] == "forest_test"
    assert status.json()["recent_runs"][0]["id"] == status.json()["last_run"]["id"]


def test_forest_collector_status_keeps_older_running_run_visible(client) -> None:
    async def seed() -> int:
        async with client.app.state.session_factory() as session:
            running = CollectionRun(started_at=now_utc() - timedelta(minutes=1),
                                    status="running", trigger="forest_dagster_other")
            session.add(running)
            await session.flush()
            running_id = running.id
            for index in range(12):
                session.add(CollectionRun(started_at=now_utc() + timedelta(seconds=index),
                                          finished_at=now_utc(), status="success",
                                          trigger="forest_dagster_fuel"))
            await session.commit()
            return running_id

    running_id = asyncio.run(seed())
    payload = client.get("/v1/forest/collector-status").json()
    assert payload["last_run"]["status"] == "success"
    assert all(run["id"] != running_id for run in payload["recent_runs"])
    assert payload["running_run_count"] == 1
    assert any(run["id"] == running_id and run["status"] == "running"
               for run in payload["running_runs"])


def test_fuel_collection_upserts_latest_prices(client) -> None:
    service = client.app.state.forest_collection_service
    service.provider = FakeForestProvider()

    async def collect() -> dict:
        async with client.app.state.session_factory() as session:
            return await service.collect(session, trigger="test")

    result = asyncio.run(collect())
    assert result["status"] == "success"
    fuel = client.get("/v1/forest/fuel/stations", params={"sido_value": "11"})
    assert fuel.status_code == 200
    assert fuel.json()["items"][0]["prices"][0]["price"] == 1700.5
    place = client.get("/v1/forest/features/places", params={
        "kind": "fuel_station", "product_code": "B027",
    })
    assert place.status_code == 200
    assert place.json()["total"] == 1
    assert place.json()["items"][0]["latest_price"] == 1700.5


def test_fuel_freshness_follows_the_opinet_collection_state(client) -> None:
    """최신 유가는 원본과 함께 커밋되므로 stale은 수집 실패·정체만 뜻한다."""
    service = client.app.state.forest_collection_service
    service.provider = FakeForestProvider()
    empty = client.get("/v1/forest/fuel/stations").json()
    assert empty["items"] == [] and empty["fuel_prices_stale"] is False

    async def collect() -> None:
        async with client.app.state.session_factory() as session:
            assert (await service.collect(session, trigger="fresh"))["status"] == "success"

    asyncio.run(collect())
    fresh = client.get("/v1/forest/features/places?kind=fuel_station").json()
    assert fresh["fuel_prices_stale"] is False
    assert fresh["fuel_prices_last_refreshed_at"] is not None

    async def set_state(**values) -> None:
        async with client.app.state.session_factory() as session:
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE,
            ))
            for key, value in values.items():
                setattr(state, key, value)
            await session.commit()

    asyncio.run(set_state(last_error="opinet browser failed"))
    assert client.get("/v1/forest/fuel/stations").json()["fuel_prices_stale"] is True
    assert client.get("/v1/forest/collector-status").json()["fuel_prices_stale"] is True
    asyncio.run(set_state(last_error=None, last_success_at=now_utc() - timedelta(hours=25)))
    assert client.get("/v1/forest/features/places?kind=fuel_station").json()["fuel_prices_stale"] is True
    asyncio.run(set_state(last_success_at=now_utc()))
    assert client.get("/v1/forest/fuel/stations").json()["fuel_prices_stale"] is False


def test_forest_statistics_uses_short_lived_response_cache(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        service = client.app.state.forest_collection_service
        service.provider = FakeForestProvider()

        async def collect() -> None:
            async with client.app.state.session_factory() as session:
                await service.collect(session, trigger="test")

        asyncio.run(collect())
        first = client.get("/v1/forest/statistics", params={"days": 7})

        async def remove_snapshots() -> None:
            async with client.app.state.session_factory() as session:
                await session.execute(text("DELETE FROM fuel_price_snapshots"))
                await session.commit()

        asyncio.run(remove_snapshots())
        cached = client.get("/v1/forest/statistics", params={"days": 7})

    assert first.status_code == 200
    assert cached.status_code == 200
    assert cached.json() == first.json()


def test_opinet_latest_wait_policy_is_explicitly_forwarded(tmp_path, monkeypatch):
    from unittest.mock import Mock
    collector = Mock()
    monkeypatch.setattr('app.services.forest_collection.OpinetBrowserCollector', collector)
    provider = LiveForestProvider(build_settings(tmp_path))
    assert provider.settings.opinet_browser_timeout_ms == 60_000
    assert collector.call_args.kwargs['timeout_ms'] == 60_000
    assert collector.call_args.kwargs['query_level'] == 'sigungu'


def test_live_opinet_provider_keeps_requested_random_action_delays(tmp_path):
    provider = LiveForestProvider(build_settings(tmp_path))
    assert provider.opinet is not None
    assert provider.opinet.throttle.action_min_seconds == 0.15
    assert provider.opinet.throttle.action_max_seconds == 0.85


def test_forest_statistics_cache_coalesces_and_evicts_lru_entries() -> None:
    calls = 0
    state = SimpleNamespace(
        settings=SimpleNamespace(forest_statistics_cache_seconds=60, forest_statistics_timeout_seconds=20),
        forest_statistics_cache=OrderedDict(),
        forest_statistics_locks={},
        forest_statistics_miss_semaphore=asyncio.Semaphore(2),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=state))

    async def handler(*, request, days, session):
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return {"days": days}

    cached_handler = cached_forest_statistics(handler)

    async def exercise() -> list[dict[str, object]]:
        simultaneous = await asyncio.gather(
            *(cached_handler(request=request, days=-1, session=None) for _ in range(8))
        )
        for index in range(129):
            await cached_handler(request=request, days=index, session=None)
        return simultaneous

    simultaneous = asyncio.run(exercise())

    assert calls == 130
    assert simultaneous == [{"days": -1}] * 8
    assert len(state.forest_statistics_cache) == 128
    assert 0 not in state.forest_statistics_cache
    assert 128 in state.forest_statistics_cache


def test_forest_statistics_cache_limits_distinct_cache_misses() -> None:
    active = maximum_active = 0
    state = SimpleNamespace(
        settings=SimpleNamespace(forest_statistics_cache_seconds=60, forest_statistics_timeout_seconds=20),
        forest_statistics_cache=OrderedDict(),
        forest_statistics_locks={},
        forest_statistics_miss_semaphore=asyncio.Semaphore(2),
    )
    request = SimpleNamespace(app=SimpleNamespace(state=state))

    async def handler(*, request, days, session):
        nonlocal active, maximum_active
        active += 1
        maximum_active = max(maximum_active, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {"days": days}

    cached_handler = cached_forest_statistics(handler)
    async def exercise() -> list[object]:
        return await asyncio.gather(
            *(cached_handler(request=request, days=index, session=None) for index in range(4)),
            return_exceptions=True,
        )

    results = asyncio.run(exercise())

    assert maximum_active == 2
    assert sum(isinstance(result, HTTPException) and result.status_code == 429 for result in results) == 2

def test_forest_status_exposes_a_durable_failed_run(client) -> None:
    service = client.app.state.forest_collection_service
    service.provider = FakeForestProvider()
    service._store_fuel_snapshot = AsyncMock(side_effect=RuntimeError("database flush failed"))

    async def collect() -> None:
        async with client.app.state.session_factory() as session:
            await service.collect(session, trigger="test")

    asyncio.run(collect())

    status = client.get("/v1/forest/collector-status")

    assert status.status_code == 200
    assert status.json()["last_run"]["status"] == "failed"
    assert status.json()["last_run"]["trigger"] == "forest_test"
    assert status.json()["last_run"]["error"] == "collection_failed"


def test_forest_status_redacts_collection_errors(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        async def set_error() -> None:
            async with client.app.state.session_factory() as session:
                state = ForestCollectionState(
                    source=OPINET_SOURCE,
                    last_error="secret-key=do-not-return",
                    updated_at=now_utc(),
                )
                session.add(state)
                await session.commit()

        asyncio.run(set_error())
        status = client.get("/v1/forest/collector-status")

    assert status.status_code == 200
    assert status.json()["last_fuel_error"] == "collection_failed"
    opinet_status = next(item for item in status.json()["sources"] if item["source"] == OPINET_SOURCE)
    assert opinet_status["last_error"] == "collection_failed"


def test_fuel_openapi_returns_only_the_latest_price_per_product(tmp_path: Path) -> None:
    settings = build_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        service = client.app.state.forest_collection_service
        provider = FakeForestProvider()
        service.provider = provider

        async def collect_and_add_history() -> None:
            async with client.app.state.session_factory() as session:
                await service.collect(session, trigger="test")
                station = await session.scalar(select(FuelStation))
                assert station is not None
                session.add_all(
                    [
                        FuelPriceSnapshot(
                            fuel_station_id=station.id,
                            source=OPINET_SOURCE,
                            product_code="B027",
                            price=1600,
                            provider_updated_at=provider.observed_at - timedelta(hours=1),
                            observed_at=provider.observed_at - timedelta(hours=1),
                            collected_at=provider.observed_at,
                        ),
                        FuelPriceSnapshot(
                            fuel_station_id=station.id,
                            source=OPINET_SOURCE,
                            product_code="B027",
                            price=1800,
                            provider_updated_at=provider.observed_at - timedelta(days=10),
                            observed_at=provider.observed_at - timedelta(days=10),
                            collected_at=provider.observed_at + timedelta(minutes=1),
                        ),
                    ]
                )
                await session.flush()
                # 읽기 모델은 수집기 저장 경로의 증분 upsert로만 갱신된다.
                await upsert_latest_fuel_prices(session)
                await session.commit()

        asyncio.run(collect_and_add_history())
        fuel = client.get("/v1/forest/fuel/stations", params={"sido_value": "11"})

    assert fuel.status_code == 200
    assert fuel.json()["items"][0]["prices"] == [
        {
            "product_code": "B027",
            "price": 1800.0,
            "provider_updated_at": (provider.observed_at - timedelta(days=10)).isoformat().replace(
                "+00:00", "Z"
            ),
            "observed_at": (provider.observed_at - timedelta(days=10)).isoformat().replace(
                "+00:00", "Z"
            ),
            "collected_at": (provider.observed_at + timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
        }
    ]



def _run_fuel_with_store(tmp_path: Path, store) -> tuple[dict, CollectionRun, ForestCollectionState, AsyncMock]:
    """유가 수집을 한 번 돌린다. `store`가 `_store_fuel_snapshot`을 대신한다(원래 함수를 인자로 받는다)."""
    settings = build_settings(tmp_path)
    provider = FakeForestProvider()
    provider.collect_fuel = AsyncMock(wraps=provider.collect_fuel)

    async def run():
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)
        original = service._store_fuel_snapshot
        service._store_fuel_snapshot = lambda *args: store(original, *args)
        async with factory() as session:
            result = await service.collect(session, trigger="test")
            run_row = await session.get(CollectionRun, result["collection_run_id"])
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE))
        await engine.dispose()
        return result, run_row, state

    result, run_row, state = asyncio.run(run())
    return result, run_row, state, provider.collect_fuel


def test_fuel_store_retries_once_after_a_transient_database_timeout(tmp_path: Path) -> None:
    """2026-10-07·10-10 유가 실패: 브라우저 수집(30~50분)을 마친 뒤 저장 단계에서 asyncpg command_timeout이
    메시지 없는 내장 TimeoutError로 올라와 스냅샷 전체를 버렸다. 공급자를 다시 부르지 않고 저장만 한 번 더 한다."""
    calls = []

    async def flaky_store(original, *args):
        calls.append(len(calls) + 1)
        if len(calls) == 1:
            raise TimeoutError()
        return await original(*args)

    result, run_row, state, collect_fuel = _run_fuel_with_store(tmp_path, flaky_store)
    assert calls == [1, 2]
    collect_fuel.assert_awaited_once()
    assert result["status"] == "success"
    assert result["errors"] == []
    assert result["fuel_price_count"] == 1
    assert run_row.error_message is None
    assert state.last_success_at is not None and state.last_error is None


def test_fuel_store_repeated_timeout_is_recorded_with_its_location(tmp_path: Path) -> None:
    """두 번째도 실패하면 실패로 기록하되 "TimeoutError" 한 단어가 아니라 발생 위치를 남긴다."""
    calls = []

    async def failing_store(original, *args):
        calls.append(1)
        raise TimeoutError()

    result, run_row, state, collect_fuel = _run_fuel_with_store(tmp_path, failing_store)
    assert len(calls) == 2
    collect_fuel.assert_awaited_once()
    assert result["status"] == "failed"
    assert len(result["errors"]) == 1
    message = result["errors"][0]
    assert message.startswith("TimeoutError at tests/test_forest_collection.py:")
    assert "in failing_store" in message
    assert "(from app/services/forest_collection.py:" in message and "in _collect_unlocked)" in message
    assert run_row.error_message == message
    assert state.last_error == message and state.last_success_at is None


def test_fuel_store_does_not_retry_a_deterministic_error(tmp_path: Path) -> None:
    calls = []

    async def broken_store(original, *args):
        calls.append(1)
        raise ValueError("price column overflow")

    result, run_row, _state, _collect_fuel = _run_fuel_with_store(tmp_path, broken_store)
    assert len(calls) == 1
    assert result["status"] == "failed"
    assert result["errors"] == ["price column overflow"]


def test_transient_database_error_classification() -> None:
    from sqlalchemy.exc import DBAPIError, IntegrityError, OperationalError

    from app.services.forest_collection import _is_transient_database_error

    assert _is_transient_database_error(TimeoutError())
    assert _is_transient_database_error(ConnectionResetError())
    assert _is_transient_database_error(OperationalError("SELECT 1", {}, Exception("x"), connection_invalidated=True))
    assert not _is_transient_database_error(OperationalError("SELECT 1", {}, Exception("x")))
    assert not _is_transient_database_error(IntegrityError("INSERT", {}, Exception("dup")))
    assert not _is_transient_database_error(DBAPIError("INSERT", {}, Exception("x")))
    assert not _is_transient_database_error(ValueError("bad"))


def test_safe_error_keeps_messages_and_locates_empty_ones() -> None:
    from app.services.forest_collection import _safe_error

    settings = Settings(vworld_api_key="ex-secret", data_go_kr_service_key="go-secret")
    assert _safe_error(RuntimeError("blocked ex-secret go-secret"), settings) == "blocked <redacted> <redacted>"
    # 던져진 적 없는 예외는 위치가 없으니 종류 이름만 남는다(이전 동작).
    assert _safe_error(TimeoutError(), settings) == "TimeoutError"

    def raise_empty():
        raise TimeoutError()

    try:
        raise_empty()
    except TimeoutError as exc:
        located = _safe_error(exc, settings)
    assert located.startswith("TimeoutError at tests/test_forest_collection.py:")
    assert located.endswith("in raise_empty")

@pytest.mark.parametrize("failed_table", ["fuel_price_snapshots", "fuel_latest_prices"])
def test_fuel_store_retries_same_snapshot_after_price_write_rollback(tmp_path: Path, monkeypatch, failed_table) -> None:
    """가격 INSERT까지 실행된 실패도 주유소·가격을 되돌리고 원본으로 재시도한다."""
    execute = AsyncSession.execute
    price_writes = []
    snapshots = []
    empty_on_entry = []

    async def fail_first_price_write(session, statement, *args, **kwargs):
        result = await execute(session, statement, *args, **kwargs)
        if getattr(getattr(statement, "table", None), "name", None) == failed_table:
            price_writes.append(1)
            if len(price_writes) == 1:
                raise TimeoutError("after fixture price write")
        return result

    monkeypatch.setattr(AsyncSession, "execute", fail_first_price_write)

    async def observe_store(original, session, run_id, snapshot):
        snapshots.append((id(snapshot), repr(snapshot)))
        empty_on_entry.append((
            await session.scalar(select(func.count()).select_from(FuelStation)),
            await session.scalar(select(func.count()).select_from(FuelPriceSnapshot)),
            await session.scalar(select(func.count()).select_from(FuelLatestPrice)),
        ))
        return await original(session, run_id, snapshot)

    result, run_row, state, collect_fuel = _run_fuel_with_store(tmp_path, observe_store)
    assert empty_on_entry == [(0, 0, 0), (0, 0, 0)]
    assert len(snapshots) == 2 and snapshots[0] == snapshots[1]
    assert len(price_writes) == 2
    collect_fuel.assert_awaited_once()
    assert result["status"] == "success"
    assert result["fuel_price_count"] == 1
    assert run_row.error_message is None
    assert state.last_success_at is not None and state.last_error is None


def _fuel_state(tmp_path: Path, provider):
    """유가 수집을 한 번 돌리고 오피넷 상태를 돌려준다."""
    settings = build_settings(tmp_path)

    async def run():
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)
        async with factory() as session:
            started = now_utc()
            result = await service.collect(session, trigger="test")
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE))
        await engine.dispose()
        return result, state, started

    return asyncio.run(run())


def test_fuel_next_due_is_measured_from_the_collection_start(tmp_path: Path) -> None:
    """2026-10-23 소유자 결정: 성공한 유가 수집의 다음 예정은 시작 + 주기(조금 당김)다. 수집이 1~2시간 걸려도
    다음 8시간 tick을 건너뛰지 않는다(옛 규칙은 완료 + 주기라 실제 주기가 16시간이었다)."""
    from app.services.forest_collection import FUEL_NEXT_DUE_START_SLACK

    provider = FakeForestProvider()
    result, state, started = _fuel_state(tmp_path, provider)
    assert result["status"] == "success"
    interval = provider.next_fuel_interval()
    started_at = serialize_utc(state.last_started_at)
    assert started <= started_at <= now_utc()
    assert serialize_utc(state.next_due_at) == started_at + interval - FUEL_NEXT_DUE_START_SLACK
    assert timedelta(0) < FUEL_NEXT_DUE_START_SLACK <= timedelta(minutes=30)


def test_in_process_fuel_scheduler_still_waits_a_full_interval(tmp_path: Path) -> None:
    """tick 없는 in-process scheduler는 당긴 폭을 되돌려 기다린다 — 시작 간격 8시간 이상(하루 3회 이하)."""
    provider = FakeForestProvider()
    provider.next_fuel_interval = lambda: timedelta(hours=8)
    settings = build_settings(tmp_path)

    async def run():
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)
        async with factory() as session:
            assert (await service.collect(session, trigger="test"))["status"] == "success"
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE))
            delay = await service.next_collection_delay(session)
            next_start = now_utc() + timedelta(seconds=delay)
            assert next_start - serialize_utc(state.last_started_at) >= timedelta(hours=8)
        await engine.dispose()

    asyncio.run(run())


def test_fuel_failure_keeps_the_claimed_start_reservation(tmp_path: Path) -> None:
    """실패 후 시작 기준 예약을 보존해 다음 8시간 tick을 건너뛰지 않는다."""
    provider = FakeForestProvider()
    provider.collect_fuel = AsyncMock(side_effect=RuntimeError("opinet down"))
    result, state, _started = _fuel_state(tmp_path, provider)
    assert result["status"] == "failed"
    due = serialize_utc(state.next_due_at)
    interval = provider.next_fuel_interval()
    from app.services.forest_collection import FUEL_NEXT_DUE_START_SLACK
    assert due == serialize_utc(state.last_started_at) + interval - FUEL_NEXT_DUE_START_SLACK


def test_eight_hourly_ticks_keep_one_failure_inside_the_export_grace(tmp_path: Path, monkeypatch) -> None:
    """8시간 tick 타임라인: 00:00 tick 성공(완료 01:40) → 08:00 tick이 건너뛰지 않고 돈다 → 시간 초과 실패 →
    16:00 tick은 실패 + 8시간 예약으로 건너뜀 → 다음 00:00 tick이 마지막 성공에서 24시간 안에 다시 돈다.

    시작 지연은 run마다 다르다(00:00 tick은 5분, 08:00 tick은 30초). 그래도 08:00 tick이 due여야 한다.
    """
    from app.service_exports import REFERENCE_STALE_AFTER
    from app.services import forest_collection

    day = datetime(2026, 10, 23, 15, 0, tzinfo=timezone.utc)  # 00:00 KST tick
    clock = {"now": day}
    monkeypatch.setattr(forest_collection, "now_utc", lambda: clock["now"])
    settings = build_settings(tmp_path)
    settings.scheduler_mode = "dagster"
    provider = FakeForestProvider()
    provider.next_fuel_interval = lambda: timedelta(hours=8)  # 운영 provider 기본값

    async def run():
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)

        async def state(session):
            return await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE))

        async with factory() as session:
            # 00:00 tick, 5분 늦게 시작, 01:40에 수집 완료 → 성공.
            clock["now"] = day + timedelta(minutes=5)
            provider.observed_at = day + timedelta(hours=1, minutes=40)
            assert (await service.collect(session, trigger="test"))["status"] == "success"
            success_at = serialize_utc((await state(session)).last_success_at)

            # 08:00 tick, 30초 늦게 시작 → due여야 한다(옛 규칙이면 09:40까지 건너뜀).
            clock["now"] = day + timedelta(hours=8, seconds=30)
            assert await service._fuel_is_due(session)

            async def timeout_at_1130():
                clock["now"] = day + timedelta(hours=11, minutes=30)
                raise TimeoutError()
            provider.collect_fuel = timeout_at_1130
            assert (await service.collect(session, trigger="test"))["status"] == "failed"

            # 16:00 tick은 원래 시작 + 8시간 예약으로 재시도할 수 있다.
            clock["now"] = day + timedelta(hours=16, seconds=30)
            assert await service._fuel_is_due(session)
            # 다음 00:00 tick은 due이고, 그때 마지막 성공은 아직 export 유예(24시간) 안이다.
            clock["now"] = day + timedelta(hours=24, seconds=30)
            assert await service._fuel_is_due(session)
            assert clock["now"] - success_at < REFERENCE_STALE_AFTER[OPINET_SOURCE]
        await engine.dispose()

    asyncio.run(run())


def test_fuel_fetch_timeout_fits_inside_job_budget() -> None:
    """2026-10-23 소유자 결정: odroid 성공 수집 5,946~6,371초, 7,200초 상한에서 시간 초과 반복 → 12,600초.

    유가 수집 상한과 저장 여유(최소 20분)가 job 전체 상한(`MAX_RUNTIME_SECONDS - 60`)과 Dagster run 상한 안에
    들어야 한다. 그렇지 않으면 수집이 끝나기 전에 job이 끊겨 실패가 durable하게 남지 않는다.
    """
    from app.dagster.definitions import MAX_RUNTIME_SECONDS
    from app.services import forest_collection

    # odroid 성공 수집 최댓값(6,371초)의 거의 두 배를 넘겨야 상한이 다시 실패 원인이 되지 않는다.
    assert forest_collection.FUEL_FETCH_TIMEOUT_SECONDS >= 12_600
    assert MAX_RUNTIME_SECONDS <= 14_400
    # step 기동(spawn·import) 여유를 더 빼도 저장 여유 20분이 남아야 한다.
    step_startup_reserve = 120
    assert (forest_collection.FUEL_FETCH_TIMEOUT_SECONDS + 20 * 60 + step_startup_reserve
            <= MAX_RUNTIME_SECONDS - 60)


def test_fuel_fetch_timeout_is_enforced_and_logged(tmp_path: Path, monkeypatch, caplog) -> None:
    """상한을 넘긴 브라우저 수집은 실패로 남고, 시작·끝·경과 시간이 진행 로그에 남는다."""
    from app.services import forest_collection

    monkeypatch.setattr(forest_collection, "FUEL_FETCH_TIMEOUT_SECONDS", 0.05)
    settings = build_settings(tmp_path)
    provider = FakeForestProvider()

    async def slow_fuel():
        await asyncio.sleep(5)

    provider.collect_fuel = AsyncMock(side_effect=slow_fuel)

    async def run():
        engine, factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        service = ForestCollectionService(settings, provider)
        async with factory() as session:
            result = await service.collect(session, trigger="test")
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE))
        await engine.dispose()
        return result, state

    with caplog.at_level("INFO", logger="app.services.forest_collection"):
        result, state = asyncio.run(run())
    assert result["status"] == "failed"
    assert state.last_success_at is None and state.last_error
    messages = [record.getMessage() for record in caplog.records]
    assert any(m.startswith("fuel browser collection started run_id=") and "timeout=0.05s" in m for m in messages)
    assert any(m.startswith("fuel browser collection failed run_id=") and "elapsed=" in m for m in messages)
    assert any(m.startswith("fuel snapshot store skipped run_id=") for m in messages)


def test_fuel_success_logs_fetch_and_store_progress(tmp_path: Path, caplog) -> None:
    with caplog.at_level("INFO", logger="app.services.forest_collection"):
        result, _run_row, _state, _collect = _run_fuel_with_store(
            tmp_path, lambda original, *args: original(*args))
    assert result["status"] == "success"
    messages = [record.getMessage() for record in caplog.records]
    assert any(m.startswith("fuel browser collection finished run_id=") for m in messages)
    assert any(m.startswith("fuel snapshot store finished run_id=") and "prices=1" in m for m in messages)
