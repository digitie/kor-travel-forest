"""유가 통계의 부분 집계가 옛 단일 문장과 같은 값을 내고, 데운 뒤에는 기간만큼 다시 읽지 않는다."""

from __future__ import annotations

import asyncio
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import event, func, select, update

from app.core.config import Settings
from app.db.session import create_engine_and_session_factory
from app.models import (
    FuelPriceSnapshot,
    FuelStation,
    ForestCollectionState,
)
from app.services.forest_collection import OPINET_SOURCE
from app.services.forest_statistics import ForestStatisticsPartials, fuel_price_statistics_rows

NOW = datetime(2026, 11, 20, 13, 17, 23, 456000, tzinfo=UTC)
PRODUCTS = ("B027", "D047", "K015")


# ---------------------------------------------------------------- 실제 PostgreSQL 동등성


def _postgres(test_settings: Settings) -> None:
    if not test_settings.database_url.startswith("postgresql"):
        pytest.skip("date_bin·array_agg 부분 집계는 PostgreSQL에서만 쓴다")


async def _seed(session_factory) -> None:
    rng = random.Random(20261203)
    async with session_factory() as session:
        stations = [{"id": station_id, "source": OPINET_SOURCE, "identity_key": f"s{station_id}",
                     "name": f"주유소 {station_id}", "query_level": "sigungu", "sido_value": "01",
                     "sido_name": "서울", "sigungu_value": "0101", "sigungu_name": "종로구", "source_kinds": [],
                     "first_seen_at": NOW - timedelta(days=30), "last_seen_at": NOW}
                    for station_id in range(1, 42)]
        await session.execute(FuelStation.__table__.insert(), stations)
        prices = []
        for collection in range(14):  # 8시간마다, 약 4.7일
            collected_at = NOW - timedelta(hours=8 * collection, minutes=13, microseconds=collection)
            for station_id in range(1, 41):
                for product in PRODUCTS:
                    if rng.random() < 0.3:
                        continue
                    price = None if rng.random() < 0.1 else Decimal(rng.randint(120000, 260000)) / 100
                    prices.append({
                        "fuel_station_id": station_id, "source": OPINET_SOURCE, "product_code": product,
                        "price": price, "observed_at": collected_at - timedelta(seconds=station_id * 7),
                        "collected_at": collected_at,
                    })
        # days=2의 cutoff와 정확히 같은 수집 시각, 그때만 가격이 있는 주유소 41(주유소 수 경계).
        boundary_collection = NOW - timedelta(days=2)
        for station_id, product in ((41, "B027"), (3, "D047"), (4, "K015")):
            prices.append({"fuel_station_id": station_id, "source": OPINET_SOURCE, "product_code": product,
                           "price": Decimal("1777.70"), "observed_at": boundary_collection - timedelta(hours=1),
                           "collected_at": boundary_collection})
        await session.execute(FuelPriceSnapshot.__table__.insert(), prices)
        session.add(ForestCollectionState(source=OPINET_SOURCE, last_success_at=NOW, updated_at=NOW))
        await session.commit()


# ---------------------------------------------------------------- 옛 구현(시험 oracle)
# 직접 집계 문장 하나로 된 옛 구현이다. 새 구현과 코드를 나누지 않는 독립 oracle이다.


async def _direct_statistics_oracle(session, cutoff):
    return (
        await session.execute(
            select(
                FuelPriceSnapshot.product_code,
                func.count(func.distinct(FuelPriceSnapshot.fuel_station_id)).label("stations"),
                func.count().label("observations"),
                func.avg(FuelPriceSnapshot.price).label("average_price"),
                func.min(FuelPriceSnapshot.price).label("minimum_price"),
                func.max(FuelPriceSnapshot.price).label("maximum_price"),
                func.max(FuelPriceSnapshot.observed_at).label("latest_observed_at"),
                func.max(FuelPriceSnapshot.collected_at).label("latest_collected_at"),
            )
            .where(
                FuelPriceSnapshot.collected_at >= cutoff,
                FuelPriceSnapshot.price.is_not(None),
            )
            .group_by(FuelPriceSnapshot.product_code)
            .order_by(FuelPriceSnapshot.product_code)
        )
    ).all()


def _normalize(rows, names: tuple[str, ...]) -> list[tuple]:
    normalized = []
    for row in rows:
        values = []
        for name in names:
            value = getattr(row, name)
            if isinstance(value, Decimal):
                value = float(value)
            values.append(value)
        normalized.append(tuple(values))
    return normalized


FUEL_FIELDS = ("product_code", "stations", "observations", "average_price", "minimum_price", "maximum_price",
               "latest_observed_at", "latest_collected_at")


async def _statistics(session_factory, partials, days: int, now: datetime = NOW):
    async with session_factory() as session:
        fuel = await fuel_price_statistics_rows(session, partials, cutoff=now - timedelta(days=days))
    return _normalize(fuel, FUEL_FIELDS)


async def _assert_matches_direct(session_factory, partials, days: int) -> None:
    async with session_factory() as session:
        expected = _normalize(await _direct_statistics_oracle(session, NOW - timedelta(days=days)), FUEL_FIELDS)
    assert expected, "시험 데이터가 이 창을 비우면 동등성이 의미 없다"
    assert await _statistics(session_factory, partials, days) == expected
    # 부분 집계를 쓰지 않는 직접 집계도 독립 집계와 같다.
    assert await _statistics(session_factory, None, days) == expected


def test_partials_match_the_direct_statements_cold_and_warm(test_settings: Settings) -> None:
    _postgres(test_settings)

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        try:
            await _seed(session_factory)
            for order in ((1, 2, 3, 4), (4, 3, 2, 1)):
                partials = ForestStatisticsPartials()
                for days in order:
                    await _assert_matches_direct(session_factory, partials, days)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_fuel_partials_follow_every_committed_fuel_change(test_settings: Settings) -> None:
    _postgres(test_settings)

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        try:
            await _seed(session_factory)
            partials = ForestStatisticsPartials()
            for days in (1, 3):
                await _assert_matches_direct(session_factory, partials, days)
            new_collection = NOW + timedelta(minutes=1)
            async with session_factory() as session:
                # 오피넷 저장처럼: 새 행 + 같은 키 재확인(collected_at 이동, 가격 정정) + 성공 상태 갱신.
                session.add(FuelPriceSnapshot(fuel_station_id=1, source=OPINET_SOURCE, product_code="B027",
                                              price=Decimal("1999.00"), observed_at=new_collection,
                                              collected_at=new_collection))
                moved = await session.scalar(
                    select(FuelPriceSnapshot.id).where(FuelPriceSnapshot.price.is_not(None),
                                                       FuelPriceSnapshot.collected_at < NOW - timedelta(days=2))
                    .order_by(FuelPriceSnapshot.id).limit(1)
                )
                await session.execute(update(FuelPriceSnapshot).where(FuelPriceSnapshot.id == moved)
                                      .values(collected_at=new_collection, price=Decimal("1.00")))
                await session.execute(update(ForestCollectionState)
                                      .where(ForestCollectionState.source == OPINET_SOURCE)
                                      .values(updated_at=new_collection, last_success_at=new_collection))
                await session.commit()
            for days in (1, 3, 4):
                await _assert_matches_direct(session_factory, partials, days)
            # 새 행 없이 재확인만 있는 저장(가격 정정 + collected_at 이동)도 상태 갱신으로 세대를 바꾼다.
            second_collection = NOW + timedelta(minutes=2)
            async with session_factory() as session:
                moved = await session.scalar(
                    select(FuelPriceSnapshot.id).where(FuelPriceSnapshot.price.is_not(None),
                                                       FuelPriceSnapshot.collected_at < NOW - timedelta(days=1))
                    .order_by(FuelPriceSnapshot.id.desc()).limit(1)
                )
                await session.execute(update(FuelPriceSnapshot).where(FuelPriceSnapshot.id == moved)
                                      .values(collected_at=second_collection, price=Decimal("9999.00")))
                await session.execute(update(ForestCollectionState)
                                      .where(ForestCollectionState.source == OPINET_SOURCE)
                                      .values(updated_at=second_collection, last_success_at=second_collection))
                await session.commit()
            for days in (1, 2, 3, 4):
                await _assert_matches_direct(session_factory, partials, days)
            # 상태를 건드리지 않은 쓰기도 새 id로 세대를 바꾼다.
            async with session_factory() as session:
                session.add(FuelPriceSnapshot(fuel_station_id=2, source=OPINET_SOURCE, product_code="K015",
                                              price=Decimal("1.50"), observed_at=new_collection,
                                              collected_at=new_collection))
                await session.commit()
            await _assert_matches_direct(session_factory, partials, 2)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_warm_requests_do_not_rescan_the_window(test_settings: Settings) -> None:
    """성능 회귀 방지: 데운 뒤의 다른 기간 요청은 유가 원본을 다시 집계하지 않는다."""
    _postgres(test_settings)

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        statements: list[str] = []

        def record(_conn, _cursor, statement, _parameters, _context, _executemany) -> None:
            statements.append(statement)

        try:
            await _seed(session_factory)
            partials = ForestStatisticsPartials()
            event.listen(engine.sync_engine, "before_cursor_execute", record)
            await _statistics(session_factory, partials, 4)
            cold = list(statements)
            # 8시간 수집 14회 중 4일 창 안 12회 + 경계 수집 1회 → 3개씩 5문장. 기간 전체의 count(DISTINCT) 문장은 없다.
            assert sum("array_agg" in statement for statement in cold) == 5
            assert not any("count(DISTINCT" in statement for statement in cold)

            # 다른 기간의 첫 요청도 다시 읽지 않는다.
            statements.clear()
            for days in (1, 2, 3):
                await _statistics(session_factory, partials, days)
            first = list(statements)
            assert not any("array_agg" in statement or "count(DISTINCT" in statement for statement in first), first

            # 같은 기간을 다시 읽어도 요청마다 세대 확인 2 + numeric 평균 1뿐이다.
            statements.clear()
            for days in (1, 2, 3, 4):
                await _statistics(session_factory, partials, days)
            warm = list(statements)
            assert not any("array_agg" in statement for statement in warm), warm
            assert len(warm) <= 4 * 3
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", record)
            await engine.dispose()

    asyncio.run(scenario())


def test_fuel_cold_load_extends_and_resumes_after_a_deadline(test_settings: Settings, monkeypatch) -> None:
    """긴 기간의 첫 미적중이 시한에 끊겨도 읽은 수집 시각은 남고, 다음 요청은 나머지만 읽는다."""
    _postgres(test_settings)
    from app.services import forest_statistics as module

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        loaded: list[int] = []
        original = module._load_fuel_partials

        async def flaky(session, generation, values):
            if len(loaded) == 2:
                loaded.append(-1)
                raise TimeoutError
            loaded.append(len(values))
            await original(session, generation, values)

        try:
            await _seed(session_factory)
            partials = ForestStatisticsPartials()
            await _assert_matches_direct(session_factory, partials, 1)  # 1일 창: 수집 3회 → 1문장
            assert partials.fuel is not None and len(partials.fuel.partials) == 3
            monkeypatch.setattr(module, "_load_fuel_partials", flaky)
            with pytest.raises(TimeoutError):
                await _statistics(session_factory, partials, 4)
            assert loaded == [3, 3, -1] and len(partials.fuel.partials) == 9
            loaded.clear()
            await _assert_matches_direct(session_factory, partials, 4)
            assert loaded == [3, 1]  # 남은 수집 4회(4일 창 13회 - 이미 읽은 9회)만
        finally:
            await engine.dispose()

    asyncio.run(scenario())


BATCH = 0.5


def test_short_request_interleaves_with_a_long_refill(test_settings: Settings, monkeypatch) -> None:
    """긴 기간의 채우기가 도는 동안 짧은 요청은 묶음 하나만 기다리고 먼저 끝난다(잠금을 채우기 전체 동안 쥐지 않는다)."""
    _postgres(test_settings)
    from app.services import forest_statistics as module

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        original_fuel = module._load_fuel_partials

        async def slow_fuel(session, generation, values):
            await asyncio.sleep(BATCH)
            await original_fuel(session, generation, values)

        try:
            await _seed(session_factory)
            monkeypatch.setattr(module, "_load_fuel_partials", slow_fuel)
            partials = ForestStatisticsPartials()
            finished: dict[str, float] = {}
            loop = asyncio.get_running_loop()
            begin = loop.time()

            async def run(name: str, days: int, delay: float) -> None:
                await asyncio.sleep(delay)
                await _statistics(session_factory, partials, days)
                finished[name] = loop.time() - begin

            # 긴 요청의 채우기는 5묶음 × BATCH(3개씩 13회). 짧은 요청은 하나를 기다린 뒤 자기 묶음만 읽는다 —
            # 잠금을 채우기 전체 동안 쥐면 짧은 요청은 긴 요청이 끝난 뒤에야 끝난다.
            await asyncio.gather(run("long", 4, 0), run("short", 1, 0.1))
            assert finished["short"] < 4 * BATCH, finished
            assert finished["short"] < finished["long"], finished
            await _assert_matches_direct(session_factory, partials, 1)
            await _assert_matches_direct(session_factory, partials, 4)
        finally:
            await engine.dispose()

    asyncio.run(scenario())
