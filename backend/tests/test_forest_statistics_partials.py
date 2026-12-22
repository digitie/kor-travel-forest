"""통합 교통 통계의 부분 집계가 옛 단일 문장과 같은 값을 내고, 데운 뒤에는 기간만큼 다시 읽지 않는다."""

from __future__ import annotations

import asyncio
import math
import random
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import event, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from incident_fixtures import seed_incident_history

from app.core.config import Settings
from app.db.session import create_engine_and_session_factory
from app.models import (
    FuelPriceSnapshot,
    FuelStation,
    HighwayIncident,
    HighwayTrafficFiveMinuteStatistic,
    HighwayTrafficSnapshot,
    ForestCollectionState,
)
from app.services.forest_collection import OPINET_SOURCE
from app.services.forest_statistics import (
    DAY,
    HOUR,
    SEGMENT_STABLE_LAG,
    ForestStatisticsPartials,
    fuel_price_statistics_rows,
    incident_statistics_rows,
    plan_segments,
    traffic_statistics_rows,
)

NOW = datetime(2026, 11, 20, 13, 17, 23, 456000, tzinfo=UTC)
ROUTES = ("001", "002", None)
PRODUCTS = ("B027", "D047", "K015")


def at(text_value: str) -> datetime:
    return datetime.fromisoformat(text_value).replace(tzinfo=UTC)


# ---------------------------------------------------------------- 구간 계획(순수 함수)


def test_plan_segments_reads_the_first_partial_day_live_and_shares_days() -> None:
    plan = plan_segments(at("2026-11-17 13:20"), at("2026-11-20 10:17"))
    assert plan.head_end == at("2026-11-18 00:00")  # 첫날 남은 부분은 직접 읽는다(구간은 cutoff와 무관)
    assert plan.tail_start == at("2026-11-20 10:00")
    days = [(at("2026-11-18 00:00"), DAY), (at("2026-11-19 00:00"), DAY)]
    hours_tail = [(at(f"2026-11-20 {hour:02d}:00"), HOUR) for hour in range(0, 10)]
    assert list(plan.segments) == days + hours_tail
    shorter = plan_segments(at("2026-11-18 16:45"), at("2026-11-20 10:17"))
    assert set(shorter.segments) <= set(plan.segments)


def test_plan_segments_without_a_stable_hour_reads_everything_live() -> None:
    start = at("2026-11-20 09:05")
    plan = plan_segments(start, at("2026-11-20 09:55"))
    assert plan.segments == ()
    assert plan.head_end == start and plan.tail_start == start


def test_plan_segments_on_exact_boundaries_has_no_partial_head() -> None:
    plan = plan_segments(at("2026-11-18 00:00"), at("2026-11-19 00:00"))
    assert plan.segments == ((at("2026-11-18 00:00"), DAY),)
    assert plan.head_end == at("2026-11-18 00:00") and plan.tail_start == at("2026-11-19 00:00")


def test_plan_segments_cover_the_window_without_gaps() -> None:
    rng = random.Random(7)
    for _ in range(300):
        start = NOW - timedelta(minutes=rng.randrange(0, 90 * 24 * 60))
        stable_end = NOW - timedelta(minutes=rng.randrange(0, 600))
        plan = plan_segments(start, stable_end)
        cursor = plan.head_end
        for segment_start, length in plan.segments:
            assert segment_start == cursor
            assert segment_start + length <= stable_end
            cursor = segment_start + length
        assert cursor == plan.tail_start
        assert start <= plan.head_end <= plan.tail_start


# ---------------------------------------------------------------- 실제 PostgreSQL 동등성


def _postgres(test_settings: Settings) -> None:
    if not test_settings.database_url.startswith("postgresql"):
        pytest.skip("date_bin·array_agg 부분 집계는 PostgreSQL에서만 쓴다")


async def _seed(session_factory) -> None:
    rng = random.Random(20261203)
    async with session_factory() as session:
        # 5분 통계: 4일 + 여유, 노선 키 ""(노선 없음) 포함.
        bucket = NOW.replace(minute=NOW.minute - NOW.minute % 5, second=0, microsecond=0) - timedelta(days=4, hours=2)
        rows = []
        while bucket <= NOW + timedelta(minutes=5):
            for route_key, direction_key in (("001", "E"), ("001", "S"), ("002", "E"), ("", ""), ("002", "")):
                if rng.random() < 0.15:
                    continue
                observations = rng.randint(1, 40)
                speed_observations = rng.randint(0, observations)
                free_flow = rng.randint(0, speed_observations)
                rows.append({
                    "bucket_start": bucket, "route_no_key": route_key, "direction_key": direction_key,
                    "observations": observations, "speed_observations": speed_observations,
                    "speed_sum": speed_observations * rng.uniform(40, 110) if speed_observations else None,
                    "minimum_speed": rng.uniform(5, 60) if speed_observations else None,
                    "maximum_speed": rng.uniform(60, 140) if speed_observations else None,
                    "free_flow_speed_observations": free_flow,
                    "free_flow_speed_sum": free_flow * rng.uniform(80, 110) if free_flow else None,
                    "latest_observed_at": bucket + timedelta(minutes=rng.randint(0, 4)),
                })
            bucket += timedelta(minutes=5)
        await session.execute(HighwayTrafficFiveMinuteStatistic.__table__.insert(), rows)

        # 원본 교통: 각 cutoff 경계 주변 20분(시작 경계 원본 결합 경로).
        raw = []
        for days in range(1, 5):
            boundary = NOW - timedelta(days=days)
            for minute in range(-10, 11):
                observed = boundary + timedelta(minutes=minute, seconds=rng.randint(0, 59))
                for zone in range(4):
                    if minute == 0 and zone == 0:
                        observed = boundary  # cutoff와 정확히 같은 관측(>= 경계)
                    raw.append({
                        "source": "ex", "identity_key": f"zone-{days}-{zone}", "observed_at": observed,
                        "collected_at": observed, "route_no": rng.choice(ROUTES),
                        "direction": rng.choice(("E", "S", None)),
                        "speed": rng.choice((None, rng.uniform(10, 120))),
                        "free_flow_speed": rng.choice((None, rng.uniform(80, 110))),
                    })
        await session.execute(HighwayTrafficSnapshot.__table__.insert(), raw)

        incidents = []
        observed = NOW - timedelta(days=4, hours=3)
        index = 0
        while observed <= NOW + timedelta(minutes=3):
            index += 1
            incidents.append({"source": "krex", "identity_key": f"incident-{index}", "observed_at": observed,
                              "collected_at": observed, "route_no": rng.choice(ROUTES)})
            observed += timedelta(minutes=rng.randint(3, 11), seconds=rng.randint(0, 59))
        # 경계와 정확히 같은 관측: cutoff, 머리 끝(정시), 자정, 꼬리 시작(안정 지연 정시).
        exact = {NOW - timedelta(days=days) for days in range(1, 5)}
        exact |= {at((NOW - timedelta(days=days)).strftime("%Y-%m-%d %H:00")) + HOUR for days in range(1, 5)}
        exact |= {at((NOW - timedelta(days=days)).strftime("%Y-%m-%d 00:00")) for days in range(0, 4)}
        exact.add(at((NOW - SEGMENT_STABLE_LAG).strftime("%Y-%m-%d %H:00")))
        for index, observed in enumerate(sorted(exact)):
            incidents.append({"source": "krex", "identity_key": f"exact-{index}", "observed_at": observed,
                              "collected_at": observed, "route_no": "001"})
        await seed_incident_history(session, incidents)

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
# 6369060e(이 PR 직전 main) `backend/app/main.py`의 `_forest_traffic_statistics_rows`와 `forest_statistics`
# 집계 부분을 그대로 옮겼다. 새 구현과 코드를 나누지 않는 독립 oracle이다.


async def _legacy_traffic_rows(
    session: AsyncSession,
    *,
    cutoff: datetime,
    route_no: str | None,
    raw_query,
) -> list:
    """5분 사전 집계와 시작 경계의 원본만 결합해 정확한 통계를 만든다.

    사전 집계가 없는 SQLite 단위 테스트/첫 배포 직후에는 기존 원본 집계를 그대로
    실행한다. 운영 PostgreSQL에서는 최대 5분의 원본 행만 읽는다.
    """
    bucket_start = cutoff.replace(second=0, microsecond=0) - timedelta(minutes=cutoff.minute % 5)
    first_complete_bucket = bucket_start + timedelta(minutes=5)
    aggregate_query = select(
        HighwayTrafficFiveMinuteStatistic.route_no_key,
        HighwayTrafficFiveMinuteStatistic.direction_key,
        func.sum(HighwayTrafficFiveMinuteStatistic.observations).label("observations"),
        func.sum(HighwayTrafficFiveMinuteStatistic.speed_observations).label("speed_observations"),
        func.sum(HighwayTrafficFiveMinuteStatistic.speed_sum).label("speed_sum"),
        func.min(HighwayTrafficFiveMinuteStatistic.minimum_speed).label("minimum_speed"),
        func.max(HighwayTrafficFiveMinuteStatistic.maximum_speed).label("maximum_speed"),
        func.sum(HighwayTrafficFiveMinuteStatistic.free_flow_speed_observations).label(
            "free_flow_speed_observations"
        ),
        func.sum(HighwayTrafficFiveMinuteStatistic.free_flow_speed_sum).label("free_flow_speed_sum"),
        func.max(HighwayTrafficFiveMinuteStatistic.latest_observed_at).label("latest_observed_at"),
    ).where(HighwayTrafficFiveMinuteStatistic.bucket_start >= first_complete_bucket)
    if route_no:
        aggregate_query = aggregate_query.where(HighwayTrafficFiveMinuteStatistic.route_no_key == route_no)
    aggregate_rows = (
        await session.execute(
            aggregate_query.group_by(
                HighwayTrafficFiveMinuteStatistic.route_no_key,
                HighwayTrafficFiveMinuteStatistic.direction_key,
            )
        )
    ).all()
    if not aggregate_rows:
        return (
            await session.execute(
                raw_query.group_by(
                    HighwayTrafficSnapshot.route_no,
                    HighwayTrafficSnapshot.direction,
                ).order_by(
                    HighwayTrafficSnapshot.route_no,
                    HighwayTrafficSnapshot.direction,
                )
            )
        ).all()

    boundary_query = select(
        HighwayTrafficSnapshot.route_no,
        HighwayTrafficSnapshot.direction,
        func.count().label("observations"),
        func.count(HighwayTrafficSnapshot.speed).label("speed_observations"),
        func.sum(HighwayTrafficSnapshot.speed).label("speed_sum"),
        func.min(HighwayTrafficSnapshot.speed).label("minimum_speed"),
        func.max(HighwayTrafficSnapshot.speed).label("maximum_speed"),
        func.count(HighwayTrafficSnapshot.free_flow_speed).label("free_flow_speed_observations"),
        func.sum(HighwayTrafficSnapshot.free_flow_speed).label("free_flow_speed_sum"),
        func.max(HighwayTrafficSnapshot.observed_at).label("latest_observed_at"),
    ).where(
        HighwayTrafficSnapshot.observed_at >= cutoff,
        HighwayTrafficSnapshot.observed_at < first_complete_bucket,
    )
    if route_no:
        boundary_query = boundary_query.where(HighwayTrafficSnapshot.route_no == route_no)
    boundary_rows = (
        await session.execute(
            boundary_query.group_by(
                HighwayTrafficSnapshot.route_no,
                HighwayTrafficSnapshot.direction,
            )
        )
    ).all()

    totals: dict[tuple[str, str], dict[str, object]] = {}

    def merge(row, *, route_key: str, direction_key: str) -> None:
        values = totals.setdefault(
            (route_key, direction_key),
            {
                "observations": 0,
                "speed_observations": 0,
                "speed_sum": 0.0,
                "minimum_speed": None,
                "maximum_speed": None,
                "free_flow_speed_observations": 0,
                "free_flow_speed_sum": 0.0,
                "latest_observed_at": None,
            },
        )
        for name in ("observations", "speed_observations", "free_flow_speed_observations"):
            values[name] = int(values[name]) + int(getattr(row, name) or 0)
        for name in ("speed_sum", "free_flow_speed_sum"):
            values[name] = float(values[name]) + float(getattr(row, name) or 0.0)
        for name, reducer in (("minimum_speed", min), ("maximum_speed", max)):
            candidate = getattr(row, name)
            current = values[name]
            values[name] = candidate if current is None else current if candidate is None else reducer(current, candidate)
        candidate_latest = getattr(row, "latest_observed_at")
        current_latest = values["latest_observed_at"]
        values["latest_observed_at"] = (
            candidate_latest
            if current_latest is None or (candidate_latest is not None and candidate_latest > current_latest)
            else current_latest
        )

    for row in aggregate_rows:
        merge(row, route_key=row.route_no_key, direction_key=row.direction_key)
    for row in boundary_rows:
        merge(row, route_key=row.route_no or "", direction_key=row.direction or "")

    return [
        SimpleNamespace(
            route_no=route_key or None,
            direction=direction_key or None,
            observations=values["observations"],
            average_speed=(
                values["speed_sum"] / values["speed_observations"]
                if values["speed_observations"] else None
            ),
            minimum_speed=values["minimum_speed"],
            maximum_speed=values["maximum_speed"],
            average_free_flow_speed=(
                values["free_flow_speed_sum"] / values["free_flow_speed_observations"]
                if values["free_flow_speed_observations"] else None
            ),
            latest_observed_at=values["latest_observed_at"],
        )
        for (route_key, direction_key), values in sorted(totals.items())
    ]


async def _direct_statistics_oracle(session, cutoff, route_no, now):
    normalized_route_no = route_no.strip() if route_no else None

    traffic_query = (
        select(
            HighwayTrafficSnapshot.route_no,
            HighwayTrafficSnapshot.direction,
            func.count().label("observations"),
            func.avg(HighwayTrafficSnapshot.speed).label("average_speed"),
            func.min(HighwayTrafficSnapshot.speed).label("minimum_speed"),
            func.max(HighwayTrafficSnapshot.speed).label("maximum_speed"),
            func.avg(HighwayTrafficSnapshot.free_flow_speed).label("average_free_flow_speed"),
            func.max(HighwayTrafficSnapshot.observed_at).label("latest_observed_at"),
        )
        .where(HighwayTrafficSnapshot.observed_at >= cutoff)
    )
    if normalized_route_no:
        traffic_query = traffic_query.where(HighwayTrafficSnapshot.route_no == normalized_route_no)
    traffic_rows = await _legacy_traffic_rows(
        session,
        cutoff=cutoff,
        route_no=normalized_route_no,
        raw_query=traffic_query,
    )

    incidents_query = (
        select(
            HighwayIncident.route_no,
            func.count().label("incidents"),
            func.max(HighwayIncident.last_seen_at).label("latest_observed_at"),
        )
        .where(HighwayIncident.last_seen_at >= cutoff, HighwayIncident.first_seen_at <= now)
    )
    if normalized_route_no:
        incidents_query = incidents_query.where(HighwayIncident.route_no == normalized_route_no)
    incident_rows = (
        await session.execute(
            incidents_query.group_by(HighwayIncident.route_no).order_by(
                HighwayIncident.route_no
            )
        )
    ).all()

    fuel_rows = (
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
    return traffic_rows, incident_rows, fuel_rows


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


TRAFFIC_FIELDS = ("route_no", "direction", "observations", "average_speed", "minimum_speed", "maximum_speed",
                  "average_free_flow_speed", "latest_observed_at")
INCIDENT_FIELDS = ("route_no", "incidents", "latest_observed_at")
FUEL_FIELDS = ("product_code", "stations", "observations", "average_price", "minimum_price", "maximum_price",
               "latest_observed_at", "latest_collected_at")


def _assert_same(actual: list[tuple], expected: list[tuple], *, exact: bool) -> None:
    assert len(actual) == len(expected), (actual, expected)
    for left, right in zip(actual, expected, strict=True):
        for a, b in zip(left, right, strict=True):
            if not exact and isinstance(a, float) and isinstance(b, float):
                # 교통 평균 속도: float 합의 순서만 다르다.
                assert math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-9), (left, right)
            else:
                assert a == b, (left, right)


async def _statistics(session_factory, partials, days: int, route_no: str | None, now: datetime = NOW):
    cutoff = now - timedelta(days=days)
    async with session_factory() as session:
        traffic = await traffic_statistics_rows(session, partials, cutoff=cutoff, route_no=route_no, now=now)
        incidents = await incident_statistics_rows(session, partials, cutoff=cutoff, route_no=route_no, now=now)
        fuel = await fuel_price_statistics_rows(session, partials, cutoff=cutoff)
    return (_normalize(traffic, TRAFFIC_FIELDS), _normalize(incidents, INCIDENT_FIELDS),
            _normalize(fuel, FUEL_FIELDS))


async def _oracle(session_factory, days: int, route_no: str | None, now: datetime = NOW):
    async with session_factory() as session:
        traffic, incidents, fuel = await _direct_statistics_oracle(session, now - timedelta(days=days), route_no, now)
    return (_normalize(traffic, TRAFFIC_FIELDS), _normalize(incidents, INCIDENT_FIELDS),
            _normalize(fuel, FUEL_FIELDS))


async def _assert_matches_direct(session_factory, partials, days: int, route_no: str | None) -> None:
    expected = await _oracle(session_factory, days, route_no)
    actual = await _statistics(session_factory, partials, days, route_no)
    # 부분 집계 없는 경로(SQLite와 같은 문장)도 독립 집계와 같다.
    direct = await _statistics(session_factory, None, days, route_no)
    for index, (actual_part, expected_part, direct_part) in enumerate(zip(actual, expected, direct, strict=True)):
        assert expected_part, "시험 데이터가 이 창을 비우면 동등성이 의미 없다"
        _assert_same(actual_part, expected_part, exact=index != 0)
        # 교통 평균 속도는 float 합이라 행을 읽는 순서에 따라 마지막 자리가 다르다. 관측 이력이 하루 분할 표가 된 뒤(0056)
        # 원본 직접 집계와 시작 경계 집계가 분할을 읽는 순서가 계획마다 다르다.
        _assert_same(direct_part, expected_part, exact=index != 0)


def test_partials_match_the_direct_statements_cold_and_warm(test_settings: Settings) -> None:
    _postgres(test_settings)

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        try:
            await _seed(session_factory)
            for order in ((1, 2, 3, 4), (4, 3, 2, 1)):
                partials = ForestStatisticsPartials()
                for days in order:
                    for route_no in (None, "001", "002"):
                        await _assert_matches_direct(session_factory, partials, days, route_no)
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
                await _assert_matches_direct(session_factory, partials, days, None)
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
                await _assert_matches_direct(session_factory, partials, days, None)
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
                await _assert_matches_direct(session_factory, partials, days, None)
            # 상태를 건드리지 않은 쓰기도 새 id로 세대를 바꾼다.
            async with session_factory() as session:
                session.add(FuelPriceSnapshot(fuel_station_id=2, source=OPINET_SOURCE, product_code="K015",
                                              price=Decimal("1.50"), observed_at=new_collection,
                                              collected_at=new_collection))
                await session.commit()
            await _assert_matches_direct(session_factory, partials, 2, None)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_warm_requests_do_not_rescan_the_window(test_settings: Settings) -> None:
    """성능 회귀 방지: 데운 뒤의 다른 기간 요청은 유가 원본을 다시 집계하지 않고 캐시 구간도 다시 읽지 않는다."""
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
            await _statistics(session_factory, partials, 4, None)
            cold = list(statements)
            # 8시간 수집 14회 중 4일 창 안 12회 + 경계 수집 1회 → 3개씩 5문장. 기간 전체의 count(DISTINCT) 문장은 없다.
            assert sum("array_agg" in statement for statement in cold) == 5
            assert not any("count(DISTINCT" in statement for statement in cold)

            # 교통은 하루·정시 구간을 집계하고, 돌발은 사건 행을 한 번 읽는다.
            assert sum("date_bin" in statement for statement in cold) == 2
            assert sum("FROM highway_incidents" in statement for statement in cold) == 1
            assert not any("highway_incident_snapshots" in statement for statement in cold)

            # 다른 기간의 첫 요청도 다시 읽지 않는다(하루·정시 구간은 모든 기간이 같이 쓰고 첫날 남은 부분은 직접 읽는다).
            statements.clear()
            for days in (1, 2, 3):
                await _statistics(session_factory, partials, days, "001")
            first = list(statements)
            assert not any("array_agg" in statement or "count(DISTINCT" in statement or "date_bin" in statement
                           for statement in first), first

            # 같은 기간을 다시: 캐시 구간은 다시 읽지 않는다.
            statements.clear()
            for days in (1, 2, 3, 4):
                await _statistics(session_factory, partials, days, "001")
            warm = list(statements)
            assert not any("array_agg" in statement or "date_bin" in statement for statement in warm), warm
            # 요청마다: 유가 세대 확인 2 + 유가 numeric 평균 1 + 교통 직접 1(+원본 경계 1) + 돌발 직접 1(+노선 정렬 1).
            assert len(warm) <= 4 * 7
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", record)
            await engine.dispose()

    asyncio.run(scenario())


def test_segments_expire_after_ttl(test_settings: Settings) -> None:
    _postgres(test_settings)

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        try:
            await _seed(session_factory)
            partials = ForestStatisticsPartials(ttl_seconds=3600)
            await _assert_matches_direct(session_factory, partials, 2, None)
            # 안정 지연보다 오래된 bucket을 고쳐도(지연 관측·repair) TTL이 지나면 반영된다.
            async with session_factory() as session:
                old_bucket = await session.scalar(
                    select(func.min(HighwayTrafficFiveMinuteStatistic.bucket_start)).where(
                        HighwayTrafficFiveMinuteStatistic.bucket_start >= NOW - timedelta(days=1),
                        HighwayTrafficFiveMinuteStatistic.route_no_key == "001",
                    )
                )
                assert old_bucket < NOW - SEGMENT_STABLE_LAG
                await session.execute(text(
                    "UPDATE highway_traffic_five_minute_statistics SET observations = observations + 1000 "
                    "WHERE bucket_start = :bucket AND route_no_key = '001'"
                ), {"bucket": old_bucket})
                await session.commit()
            # TTL 안에서는 캐시 구간이 옛 값을 낸다(문서화한 반영 지연).
            stale = await _statistics(session_factory, partials, 2, None)
            direct = await _oracle(session_factory, 2, None)
            assert stale[0] != direct[0]
            partials.ttl_seconds = 0
            await asyncio.sleep(0.01)
            await _assert_matches_direct(session_factory, partials, 2, None)
        finally:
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
            await _assert_matches_direct(session_factory, partials, 1, None)  # 1일 창: 수집 3회 → 1문장
            assert partials.fuel is not None and len(partials.fuel.partials) == 3
            monkeypatch.setattr(module, "_load_fuel_partials", flaky)
            with pytest.raises(TimeoutError):
                await _statistics(session_factory, partials, 4, None)
            assert loaded == [3, 3, -1] and len(partials.fuel.partials) == 9
            loaded.clear()
            await _assert_matches_direct(session_factory, partials, 4, None)
            assert loaded == [3, 1]  # 남은 수집 4회(4일 창 13회 - 이미 읽은 9회)만
        finally:
            await engine.dispose()

    asyncio.run(scenario())


def test_segment_refill_is_chunked_and_resumes_after_a_deadline(test_settings: Settings, monkeypatch) -> None:
    """긴 기간의 첫 미적중이 시한에 끊겨도 읽은 하루 구간은 남고 다음 요청은 나머지만 읽는다."""
    _postgres(test_settings)
    from app.services import forest_statistics as module

    async def scenario() -> None:
        engine, session_factory = create_engine_and_session_factory(test_settings.database_url)
        runs: list[tuple[timedelta, datetime, datetime]] = []
        original = module._fetch_traffic_run
        failed = []

        async def flaky(session, length, start, end):
            runs.append((length, start, end))
            if len(runs) == 2 and not failed:
                failed.append(True)
                raise TimeoutError
            return await original(session, length, start, end)

        try:
            await _seed(session_factory)
            monkeypatch.setitem(module.MAX_SEGMENT_RUN, DAY, 1)
            monkeypatch.setattr(module, "_fetch_traffic_run", flaky)
            partials = ForestStatisticsPartials()
            with pytest.raises(TimeoutError):
                await _statistics(session_factory, partials, 4, None)
            # 최근 구간부터: 오늘 정시 구간 한 문장 → 하루 구간(한 문장에 하루)에서 끊김.
            assert [length for length, _start, _end in runs] == [HOUR, DAY]
            assert runs[1][2] - runs[1][1] == DAY
            done = runs[0]
            runs.clear()
            await _assert_matches_direct(session_factory, partials, 4, None)
            assert done not in runs and [length for length, _s, _e in runs] == [DAY, DAY, DAY]  # 남은 하루 구간만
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
        original_traffic = module._fetch_traffic_run
        original_fuel = module._load_fuel_partials

        async def slow_traffic(session, length, start, end):
            await asyncio.sleep(BATCH)
            return await original_traffic(session, length, start, end)

        async def slow_fuel(session, generation, values):
            await asyncio.sleep(BATCH)
            await original_fuel(session, generation, values)

        try:
            await _seed(session_factory)
            monkeypatch.setitem(module.MAX_SEGMENT_RUN, DAY, 1)
            monkeypatch.setattr(module, "_fetch_traffic_run", slow_traffic)
            monkeypatch.setattr(module, "_load_fuel_partials", slow_fuel)
            partials = ForestStatisticsPartials()
            finished: dict[str, float] = {}
            loop = asyncio.get_running_loop()
            begin = loop.time()

            async def run(name: str, days: int, delay: float) -> None:
                await asyncio.sleep(delay)
                await _statistics(session_factory, partials, days, None)
                finished[name] = loop.time() - begin

            # 긴 요청의 교통 채우기만 4묶음 × BATCH. 짧은 요청은 묶음 하나(+자기 유가 한 묶음)만 기다려야 한다 —
            # 잠금을 채우기 전체 동안 쥐면 짧은 요청은 교통 4묶음이 끝난 뒤에야 끝난다.
            await asyncio.gather(run("long", 4, 0), run("short", 1, 0.1))
            assert finished["short"] < 4 * BATCH, finished
            assert finished["short"] < finished["long"], finished
            await _assert_matches_direct(session_factory, partials, 1, None)
            await _assert_matches_direct(session_factory, partials, 4, None)
        finally:
            await engine.dispose()

    asyncio.run(scenario())
