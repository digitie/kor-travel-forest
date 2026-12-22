"""원본 이력을 다시 읽지 않는 수집 완료 통계와 지도 전체 범위 집계 계약."""
import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from sqlalchemy import func, select, update

from app.models import (
    FuelLatestPrice, FuelPriceSnapshot, FuelStation, FuelStatisticsDaily, RestAreaFuelPrice,
    ForestCollectionState,
)
from app.services.fuel_statistics import (
    HIGHWAY, OPINET, fuel_statistics_page, publish_fuel_statistics, try_publish_fuel_statistics,
)
from app.services.forest_collection import upsert_latest_fuel_prices


async def seed(session, stamp):
    for index, (price, longitude) in enumerate(((1600, 127), (1800, 127.01), (1600, 128))):
        station = FuelStation(id=(2, 3, 10)[index], source=OPINET, identity_key=str(index), name=f"주유소{index}",
            address=f"서울 도로{index}", query_level="sigungu", source_kinds=[],
            sido_value="11", sido_name="서울", sigungu_value="110", sigungu_name="종로",
            longitude=longitude, latitude=37.5, first_seen_at=stamp, last_seen_at=stamp)
        session.add(station)
        await session.flush()
        session.add(FuelPriceSnapshot(fuel_station_id=station.id, source=OPINET,
            product_code="B027", price=price, observed_at=stamp, collected_at=stamp))
    await session.flush()
    await upsert_latest_fuel_prices(session, collected_at=stamp)


def test_summary_and_viewport_ignore_marker_limit(client):
    stamp = datetime.now(timezone.utc)
    async def setup():
        async with client.app.state.session_factory() as session:
            await seed(session, stamp)
            await publish_fuel_statistics(session, OPINET, stamp)
            await session.commit()
    asyncio.run(setup())
    response = client.get("/v1/forest/fuel/statistics")
    assert response.status_code == 200
    summary = response.json()["items"][0]
    assert summary["station_count"] == 3
    assert summary["average_price"] == 1666.67
    assert summary["minimum_price"] == 1600
    assert summary["price_spread"] == 200
    assert summary["saving_50l"] == 3333.33
    assert summary["cheapest_station_count"] == 2
    # 전국 집계와 지도 SQL은 같은 문자열 station_key 순서로 동률 대표를 고른다.
    assert summary["cheapest_station"]["name"] == "주유소2"
    for zoom in (7, 15):
        response = client.get("/v1/forest/features/places", params={
            "kind": "fuel_station", "limit": 1, "zoom": zoom, "include_fuel_statistics": True,
            "min_longitude": 126.9, "max_longitude": 127.1, "min_latitude": 37, "max_latitude": 38,
        })
        assert response.status_code == 200
        viewport = response.json()["fuel_statistics"][0]
        assert viewport["station_count"] == 2
        assert viewport["average_price"] == 1700
        assert viewport["saving_50l"] == 5000
        assert viewport["cheapest_station"]["name"] == "주유소0"
    assert client.get("/v1/forest/fuel/statistics", params={"scope": "bad"}).status_code == 422
    absent = client.get("/v1/forest/fuel/statistics", params={"scope_key": "removed"}).json()
    assert absent["history_scope_key"] == "all"
    filtered = client.get("/v1/forest/features/places", params={
        "kind": "fuel_station", "include_fuel_statistics": True, "query": "주유소1",
        "min_longitude": 124, "max_longitude": 132, "min_latitude": 32, "max_latitude": 39,
    }).json()
    assert filtered["fuel_statistics"][0]["station_count"] == 1
    assert filtered["fuel_statistics"][0]["average_price"] == 1800


def test_kst_retention_same_day_replace_and_atomic_failure(client):
    async def exercise():
        async with client.app.state.session_factory() as session:
            stamp = datetime(2026, 10, 12, 16, tzinfo=timezone.utc)
            await seed(session, stamp)
            for offset in range(8):
                await session.execute(update(FuelLatestPrice).values(collected_at=stamp + timedelta(days=offset)))
                await publish_fuel_statistics(session, OPINET, stamp + timedelta(days=offset))
            latest = stamp + timedelta(days=7, hours=1)
            await session.execute(update(FuelLatestPrice).values(collected_at=latest))
            await publish_fuel_statistics(session, OPINET, latest)
            await session.commit()
            page = await fuel_statistics_page(session, "nationwide", "B027")
            assert len(page["history"]) == 8
            assert str(page["history"][0]["day"]) == "2026-10-13"
            assert str(page["history"][-1]["day"]) == "2026-10-20"
            assert await session.scalar(select(func.count()).select_from(FuelStatisticsDaily)) == 24
            # 통계 도중 실패해도 기존 세대가 보이고 원본 트랜잭션은 계속 사용 가능하다.
            raw_price = await session.get(FuelLatestPrice, (2, "B027"))
            raw_price.price = 1900
            await session.execute(update(FuelLatestPrice).values(collected_at=latest + timedelta(hours=1)))
            session.add(ForestCollectionState(source=OPINET, last_success_at=latest + timedelta(hours=1),
                updated_at=latest + timedelta(hours=1)))
            with patch("app.services.fuel_statistics._Accumulator.metrics", side_effect=RuntimeError("failed")):
                await try_publish_fuel_statistics(session, OPINET, latest + timedelta(hours=1))
            await session.commit()
            after = await fuel_statistics_page(session, "nationwide", "B027")
            assert after["items"] == page["items"]
            assert after["update_pending"] is True
            assert float((await session.get(FuelLatestPrice, (2, "B027"))).price) == 1900
    asyncio.run(exercise())

    response = client.get("/v1/forest/features/places", params={
        "kind": "fuel_station", "include_fuel_statistics": True,
        "min_longitude": 124, "max_longitude": 132, "min_latitude": 32, "max_latitude": 39,
    })
    assert response.status_code == 200
    assert response.json()["fuel_statistics"][0]["update_pending"] is True


def test_highway_direction_and_old_station_exclusion(client):
    async def exercise():
        async with client.app.state.session_factory() as session:
            stamp = datetime.now(timezone.utc)
            for key, direction, price, seen in (("A", "상행", 1700, stamp), ("B", "하행", 1800, stamp), ("C", "상행", 1000, stamp-timedelta(days=1))):
                session.add(RestAreaFuelPrice(source=HIGHWAY, service_area_code=key,
                    service_area_name=key, route_code="0010", route_name="경부선", direction=direction,
                    gasoline_price=price, first_seen_at=seen, last_seen_at=seen))
            await publish_fuel_statistics(session, HIGHWAY, stamp)
            await session.commit()
            total = await fuel_statistics_page(session, "highways", "B027")
            assert total["items"][0]["average_price"] == 1750
            assert total["items"][0]["station_count"] == 2
            directions = await fuel_statistics_page(session, "highway_direction", "B027")
            assert {row["label"] for row in directions["items"]} == {"경부선 · 상행", "경부선 · 하행"}
    asyncio.run(exercise())


def test_highway_price_that_cannot_be_stored_is_left_out_instead_of_failing_publish(client, caplog):
    """휴게소 원천 가격(INTEGER)이 통계 열 NUMERIC(10,2) 상한(1억) 이상이면 그 값만 빼고 공개한다(PR #300 Popper#3).

    PostgreSQL에서는 예전 코드가 point insert의 numeric field overflow로 공개 transaction 전체를 실패시켰다."""
    from app.services.fuel_statistics import STATISTICS_PRICE_LIMIT

    async def exercise():
        async with client.app.state.session_factory() as session:
            stamp = datetime.now(timezone.utc)
            for key, gasoline, diesel in (("A", 1700, 1500), ("B", STATISTICS_PRICE_LIMIT, 1600),
                                          ("C", 1800, STATISTICS_PRICE_LIMIT - 1)):
                session.add(RestAreaFuelPrice(source=HIGHWAY, service_area_code=key,
                    service_area_name=key, route_code="0010", route_name="경부선", direction="상행",
                    gasoline_price=gasoline, diesel_price=diesel, first_seen_at=stamp, last_seen_at=stamp))
            await publish_fuel_statistics(session, HIGHWAY, stamp)
            await session.commit()
            gasoline = (await fuel_statistics_page(session, "highways", "B027"))["items"][0]
            assert gasoline["station_count"] == 2 and gasoline["average_price"] == 1750
            assert gasoline["maximum_price"] == 1800
            # 상한 바로 아래(99,999,999)는 저장할 수 있으므로 그대로 센다(이상값 판정은 원천 정정 몫이다).
            diesel = (await fuel_statistics_page(session, "highways", "D047"))["items"][0]
            assert diesel["station_count"] == 3 and diesel["maximum_price"] == STATISTICS_PRICE_LIMIT - 1
    with caplog.at_level("WARNING", logger="app.services.fuel_statistics"):
        asyncio.run(exercise())
    messages = [record.getMessage() for record in caplog.records]
    assert any("fuel_statistics_price_out_of_range" in message and "station_key=B" in message for message in messages)
    assert any("fuel_statistics_prices_out_of_range" in message and "count=1" in message for message in messages)


def test_publication_between_reads_keeps_current_day_history(client):
    async def exercise():
        async with client.app.state.session_factory() as session:
            stamp = datetime.now(timezone.utc)
            await seed(session, stamp)
            await session.execute(update(FuelLatestPrice).values(collected_at=stamp - timedelta(days=1)))
            await publish_fuel_statistics(session, OPINET, stamp - timedelta(days=1))
            await session.execute(update(FuelLatestPrice).values(collected_at=stamp))
            await publish_fuel_statistics(session, OPINET, stamp)
            await session.commit()
            execute = session.execute
            changed = False

            async def interleaved(statement, *args, **kwargs):
                nonlocal changed
                result = await execute(statement, *args, **kwargs)
                if not changed and statement.is_select and "fuel_statistics_daily" in str(statement):
                    changed = True
                    await execute(update(FuelLatestPrice).values(price=2100, collected_at=stamp + timedelta(hours=1)))
                    await publish_fuel_statistics(session, OPINET, stamp + timedelta(hours=1))
                    await session.commit()
                return result

            with patch.object(session, "execute", side_effect=interleaved):
                page = await fuel_statistics_page(session, "nationwide", "B027")
            assert changed
            assert len(page["history"]) == 2
            assert page["history"][-1]["average_price"] == page["items"][0]["average_price"] == 1666.67
    asyncio.run(exercise())


def test_deferred_publication_returns_false_and_logs_a_redacted_one_line_cause(caplog, monkeypatch):
    """발행 실패는 원본 성공을 취소하지 않되, 유형만이 아니라 가린 한 줄 원인을 남긴다(op metadata·event log용)."""
    import logging
    from contextlib import asynccontextmanager

    from app.services import fuel_statistics as module

    class Session:
        @asynccontextmanager
        async def begin_nested(self):
            yield

    async def timeout(*_args):
        raise TimeoutError("command timeout\n  while calling https://example.invalid/api?serviceKey=owned-secret-key&pageNo=1")

    monkeypatch.setattr(module, "publish_fuel_statistics", timeout)
    with caplog.at_level(logging.WARNING, logger="app.services.fuel_statistics"):
        assert asyncio.run(module.try_publish_fuel_statistics(Session(), OPINET, datetime.now(timezone.utc))) is False
    message = caplog.records[-1].getMessage()
    assert "cause=TimeoutError: command timeout while calling" in message
    assert "\n" not in message and "owned-secret-key" not in message


def test_all_products_30day_extremes_and_legacy_missing_values(client):
    async def setup():
        async with client.app.state.session_factory() as session:
            stamp = datetime(2026, 10, 1, 16, tzinfo=timezone.utc)
            await seed(session, stamp)
            session.add(FuelPriceSnapshot(fuel_station_id=2, source=OPINET, product_code="D047",
                price=1500, observed_at=stamp, collected_at=stamp))
            await session.flush()
            await upsert_latest_fuel_prices(session, collected_at=stamp)
            for offset in (0, 1, 30):
                current = stamp + timedelta(days=offset)
                await session.execute(update(FuelLatestPrice).values(collected_at=current))
                await publish_fuel_statistics(session, OPINET, current)
            # 과거 스키마에 실제 없던 극값은 채우지 않는다.
            legacy = await session.scalar(select(FuelStatisticsDaily).where(
                FuelStatisticsDaily.scope == "nationwide", FuelStatisticsDaily.product_code == "D047",
                FuelStatisticsDaily.day == (stamp + timedelta(days=1, hours=9)).date()))
            legacy.metrics_json = {key: value for key, value in legacy.metrics_json.items()
                                   if key not in {"minimum_price", "maximum_price", "cheapest_station"}}
            await session.commit()
    asyncio.run(setup())
    response = client.get("/v1/forest/fuel/statistics", params={"product_code": "ALL", "scope_key": "all"})
    assert response.status_code == 200
    body = response.json()
    assert {row["product_code"] for row in body["items"]} == {"B027", "D047"}
    assert len(body["history"]) == 4  # D-29와 D, 각 두 유종. D-30 제외.
    assert {row["day"] for row in body["history"]} == {"2026-10-03", "2026-11-01"}
    old = next(row for row in body["history"] if row["day"] == "2026-10-03" and row["product_code"] == "D047")
    assert old["minimum_price"] is old["maximum_price"] is old["cheapest_station"] is None
    latest = next(row for row in body["history"] if row["day"] == "2026-11-01" and row["product_code"] == "B027")
    assert (latest["minimum_price"], latest["maximum_price"]) == (1600, 1800)


def test_ranked_cheapest_ten_are_published_cohort_snapshot(client):
    async def setup():
        async with client.app.state.session_factory() as session:
            stamp = datetime(2026, 11, 13, 1, tzinfo=timezone.utc)
            for index in range(13):
                station = FuelStation(source=OPINET, identity_key=f"rank{index}", name=f"순위{index}",
                    address=f"주소{index}", query_level="sigungu", source_kinds=[],
                    sido_value="11", sido_name="서울", sigungu_value="110", sigungu_name="종로",
                    longitude=127 + index / 100, latitude=37.5, first_seen_at=stamp, last_seen_at=stamp)
                session.add(station)
                await session.flush()
                session.add(FuelPriceSnapshot(fuel_station_id=station.id, source=OPINET, product_code="B027",
                    price=100 if index == 12 else 1600 + index // 2, observed_at=stamp,
                    collected_at=stamp - timedelta(days=1) if index == 12 else stamp))
            await session.flush()
            await upsert_latest_fuel_prices(session)
            await publish_fuel_statistics(session, OPINET, stamp)
            # 이후 기준정보 변경으로 이미 공개된 주소/지역/순위를 바꾸지 않는다.
            await session.execute(update(FuelStation).values(address="이후 주소", sigungu_value="999"))
            await session.commit()
    asyncio.run(setup())
    response = client.get("/v1/forest/fuel/statistics", params={"product_code": "ALL"})
    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["station_count"] == 12
    assert item["ranking_complete"] is True
    ranks = item["cheapest_stations"]
    assert len(ranks) == 10
    assert [(row["price"], row["station_key"]) for row in ranks] == sorted((row["price"], row["station_key"]) for row in ranks)
    assert all(row["price"] >= 1600 and row["address"].startswith("주소") for row in ranks)
    assert ranks[0]["longitude"] is not None


def test_statistics_page_can_skip_thirty_day_history(client):
    """공개 통계 화면은 장기 추이 API를 따로 읽으므로 30일 이력 없이 현재 지표만 받는다."""

    async def exercise():
        async with client.app.state.session_factory() as session:
            stamp = datetime(2026, 10, 12, 16, tzinfo=timezone.utc)
            await seed(session, stamp)
            for offset in range(3):
                await session.execute(update(FuelLatestPrice).values(collected_at=stamp + timedelta(days=offset)))
                await publish_fuel_statistics(session, OPINET, stamp + timedelta(days=offset))
            await session.commit()
            full = await fuel_statistics_page(session, "nationwide", "B027")
            slim = await fuel_statistics_page(session, "nationwide", "B027", include_history=False)
            assert len(full["history"]) == 3 and slim["history"] == []
            assert slim["items"] == full["items"]
            assert slim["history_scope_key"] == full["history_scope_key"]
            assert slim["generated_at"] == full["generated_at"]
    asyncio.run(exercise())

    # 선택 범주(scope_key)의 가격순 목록은 이력 없이도 그대로 준다(시도 범위).
    keyed = client.get("/v1/forest/fuel/statistics", params={"scope": "sido", "include_history": "false"}).json()
    assert keyed["history"] == []
    target = keyed["items"][-1]["scope_key"]
    chosen = client.get("/v1/forest/fuel/statistics", params={
        "scope": "sido", "scope_key": target, "include_history": "false"}).json()
    full = client.get("/v1/forest/fuel/statistics", params={"scope": "sido", "scope_key": target}).json()
    assert chosen["history_scope_key"] == target and chosen["history"] == []
    assert [row["cheapest_stations"] for row in chosen["items"]] == [row["cheapest_stations"] for row in full["items"]]
    assert next(row for row in chosen["items"] if row["scope_key"] == target)["ranking_complete"] is True
    with_history = client.get("/v1/forest/fuel/statistics", params={"scope": "nationwide"}).json()
    without = client.get("/v1/forest/fuel/statistics", params={"scope": "nationwide", "include_history": "false"}).json()
    assert len(with_history["history"]) == 3 and without["history"] == []
    assert without["items"] == with_history["items"]


def test_page_orders_hangul_scope_keys_by_code_point_and_picks_the_first_by_default(client):
    """한글 scope_key 정렬·기본 범주는 DB 기본 collation이 아니라 코드포인트(가나다)순이다.

    운영 libc en_US.utf8은 한글 비교가 매우 느리고 순서도 달랐다(전남광주 강진군이 맨 앞). 유종 ALL처럼
    같은 범주가 유종마다 여러 행이어도 지정 범주 선택은 한 값이다.
    """
    from sqlalchemy import event, insert

    from app.models import FuelStatisticsState

    keys = ['["전남광주통합특별시","강진군"]', '["서울특별시","강남구"]', '["강원특별자치도","강릉시"]',
            '["강원특별자치도","고성군"]']
    stamp = datetime(2026, 11, 26, 0, 17, tzinfo=timezone.utc)
    day = stamp.date()
    metrics = {"station_count": 1, "average_price": 1800.0, "minimum_price": 1800, "maximum_price": 1800,
               "cheapest_station": None, "cheapest_station_count": 1}
    engine = client.app.state.engine
    captured = []

    async def exercise():
        async with client.app.state.session_factory() as session:
            await session.execute(insert(FuelStatisticsDaily), [
                {"source": OPINET, "scope": "sigungu", "scope_key": key, "product_code": product, "day": day,
                 "generated_at": stamp, "label": key, "metrics_json": metrics}
                for key in keys for product in ("B027", "D047")])
            session.add(FuelStatisticsState(source=OPINET, generated_at=stamp, day=day))
            await session.commit()
        listener = lambda conn, cursor, statement, parameters, context, many: captured.append(statement)  # noqa: E731
        event.listen(engine.sync_engine, "before_cursor_execute", listener)
        try:
            async with client.app.state.session_factory() as session:
                default = await fuel_statistics_page(session, "sigungu", "B027", include_history=False)
                every = await fuel_statistics_page(session, "sigungu", "ALL", scope_key=keys[0])
        finally:
            event.remove(engine.sync_engine, "before_cursor_execute", listener)
        assert [row["scope_key"] for row in default["items"]] == sorted(keys)
        assert default["history_scope_key"] == '["강원특별자치도","강릉시"]'
        assert every["history_scope_key"] == keys[0]
        assert [row["product_code"] for row in every["items"] if row["scope_key"] == keys[0]] == ["B027", "D047"]
        if engine.dialect.name == "postgresql":
            statement = next(item for item in captured if "fuel_current_keys" in item)
            assert statement.count('COLLATE "C"') == 2 and "DISTINCT" not in statement, statement
    asyncio.run(exercise())
