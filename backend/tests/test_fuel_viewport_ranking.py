"""공개 순위 페이지의 범위, 총개수, 필터 및 페이지 간 정렬 계약."""
import math
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import update

from app.models import FuelStation, FuelStatisticsPoint, FuelStatisticsState
from app.services.fuel_station_filters import FLAG_COLUMNS, OPINET


PATH = "/v1/forest/fuel/nearby"
CENTER = {"latitude": 37.5, "longitude": 127.0, "product_code": "C004"}
RADIUS = {**CENTER, "search_area": "radius_5km"}
BOUNDS = {"west": 126.99, "south": 37.49, "east": 127.01, "north": 37.56}
VIEWPORT = {**CENTER, "search_area": "viewport", "bounds": BOUNDS}


def group(client, body):
    response = client.post(PATH, json=body)
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-store"
    result = response.json()
    assert result["search_area"] == body["search_area"]
    product, = result["products"]
    assert product["product_code"] == body["product_code"] and "count" not in product
    return product


def point(stamp, key, price, north_m=0, **values):
    location = {"latitude": CENTER["latitude"] + math.degrees(north_m / 6371008.8), "longitude": CENTER["longitude"]}
    return FuelStatisticsPoint(source=OPINET, station_key=str(key), generated_at=stamp, name=f"주유소 {key}",
                               price=price, **{"product_code": "C004", **location, **values})


def publish(client, stamp, rows):
    async def seed():
        async with client.app.state.session_factory() as session:
            session.add(FuelStatisticsState(source=OPINET, generated_at=stamp, day=stamp.date()))
            session.add_all(rows)
            await session.commit()
    client.portal.call(seed)


def test_radius_pages_include_all_stations_in_price_distance_key_order(client):
    stamp = datetime.now(UTC)
    keys = [str(i) for i in range(1000, 1205)]
    publish(client, stamp, [
        *(point(stamp, key, 1800) for key in reversed(keys)),
        point(stamp, 5, 1500, 4999.99), point(stamp, 6, 1000, 5000.01),
        point(stamp, 7, 1300, 4500, longitude=127.04),
        point(stamp, 4, 1600, 400.001), point(stamp, 3, 1600, 400.001), point(stamp, 2, 1600, 400.003),
        point(stamp, 8, 100, product_code="B027"), point(stamp, 9, 0),
        point(stamp - timedelta(days=1), 10, 100),
    ])
    ordered = ["5", "3", "4", "2", *keys]
    for offset in (0, 100, 200, 209, 9000):
        product = group(client, {**RADIUS, "offset": offset})
        assert product["station_count"] == len(ordered)
        assert [s["station_key"] for s in product["ranked_stations"]] == ordered[offset:offset + 100]
    assert [s["distance_m"] for s in group(client, RADIUS)["ranked_stations"][:4]] == [4999.99, 400, 400, 400]

    # 좁고 긴 화면은 반경 밖도 포함하고, 더 가까워도 화면 바깥이면 제외한다.
    viewport = group(client, VIEWPORT)
    assert viewport["station_count"] == len(ordered) + 1
    assert viewport["ranked_stations"][0]["station_key"] == "6"


def test_viewport_uses_exact_edges_and_center(client):
    stamp = datetime.now(UTC)
    publish(client, stamp, [
        point(stamp, 1, 1500, longitude=BOUNDS["east"], latitude=BOUNDS["north"]),
        point(stamp, 2, 1500, longitude=BOUNDS["west"], latitude=BOUNDS["south"]),
        point(stamp, 3, 1000, longitude=BOUNDS["west"] - .000001),
        point(stamp, 4, 1000, latitude=BOUNDS["north"] + .000001),
    ])
    product = group(client, VIEWPORT)
    assert product["station_count"] == 2
    assert [s["station_key"] for s in product["ranked_stations"]] == ["2", "1"]
    shifted = group(client, {**VIEWPORT, "latitude": BOUNDS["north"], "longitude": BOUNDS["east"]})
    assert shifted["ranked_stations"][0]["distance_m"] == 0 and shifted["ranked_stations"][0]["station_key"] == "1"


@pytest.mark.parametrize("body", [RADIUS, VIEWPORT])
def test_near_min_follows_station_and_area_filters(client, body):
    stamp = datetime.now(UTC)
    flags = {attr.key: True for attr in FLAG_COLUMNS.values()}
    rows = []

    def station(key, price, brand="RTE", north_m=0, **overrides):
        rows.extend((point(stamp, key, price, north_m), FuelStation(
            id=key, source=OPINET, identity_key=str(key), name=str(key), brand_code=brand,
            query_level="sigungu", source_kinds=[], sido_value="", sido_name="", sigungu_value="", sigungu_name="",
            first_seen_at=stamp, last_seen_at=stamp, **{**flags, **overrides},
        )))

    station(1, 1500)
    station(2, 1510, "RTO")
    station(3, 1510.01)
    station(4, 1100, "SKE")
    station(5, 900, north_m=8000)
    station(6, 1505, None)
    for key, column in enumerate(FLAG_COLUMNS.values(), 10):
        station(key, 1000, **{column.key: False})
    publish(client, stamp, rows)
    filtered = {**body, **dict.fromkeys(FLAG_COLUMNS, True), "near_min": 10}
    result = group(client, {**filtered, "brands": ["ALT", "ETC"]})
    assert result["station_count"] == 3
    assert [s["station_key"] for s in result["ranked_stations"]] == ["1", "6", "2"]
    empty = group(client, {**filtered, "brands": ["SOL"]})
    assert empty["station_count"] == 0 and isinstance(empty["cohort_revision"], str)


def test_ranked_stations_carry_quality_certification(client):
    stamp = datetime.now(UTC)
    rows = [point(stamp, key, 1500 + key) for key in range(1, 5)]
    for key, certified in ((1, True), (2, False), (3, None)):
        rows.append(FuelStation(
            id=key, source=OPINET, identity_key=str(key), name=str(key), is_kpetro=certified,
            query_level="sigungu", source_kinds=[], sido_value="", sido_name="", sigungu_value="", sigungu_name="",
            first_seen_at=stamp, last_seen_at=stamp,
        ))
    publish(client, stamp, rows)
    for body in (RADIUS, VIEWPORT):
        product = group(client, body)
        # 주유소 행이 없는 4번도 순위에서 빠지지 않는다.
        assert product["station_count"] == 4
        assert [s["is_kpetro"] for s in product["ranked_stations"]] == [True, False, None, None]
    certified, = group(client, {**RADIUS, "kpetro": True})["ranked_stations"]
    assert certified["station_key"] == "1" and certified["is_kpetro"] is True


def test_filtered_cohort_detects_equal_count_swap_across_pages(client):
    stamp = datetime.now(UTC)
    rows = []
    for key in range(1, 121):
        rows.extend((point(stamp, key, 1400 + key), FuelStation(
            id=key, source=OPINET, identity_key=str(key), name=str(key), is_self=key != 1,
            query_level="sigungu", source_kinds=[], sido_value="", sido_name="", sigungu_value="", sigungu_name="",
            first_seen_at=stamp, last_seen_at=stamp,
        )))
    publish(client, stamp, rows)
    query = {**VIEWPORT, "self_only": True}
    first = group(client, query)
    assert first["ranked_stations"][-1]["station_key"] == "101"
    revision = first["cohort_revision"]
    assert isinstance(revision, str) and revision
    assert group(client, {**query, "offset": 200})["cohort_revision"] == revision
    assert group(client, {**VIEWPORT, "near_min": 20})["cohort_revision"] is None

    async def swap_members():
        async with client.app.state.session_factory.begin() as session:
            await session.execute(update(FuelStation).where(FuelStation.id.in_([1, 120])).values(
                is_self=(FuelStation.id == 1)))
    client.portal.call(swap_members)

    response = client.post(PATH, json={**query, "offset": 100}).json()
    assert datetime.fromisoformat(response["collection"]["generated_at"]) == stamp
    second, = response["products"]
    assert first["station_count"] == second["station_count"] == 119
    assert second["ranked_stations"][0]["station_key"] == "101"
    assert second["cohort_revision"] != revision
    restarted = group(client, query)
    assert restarted["cohort_revision"] == second["cohort_revision"]
    keys = [row["station_key"] for row in restarted["ranked_stations"] + second["ranked_stations"]]
    assert keys == [str(i) for i in range(1, 120)]


@pytest.mark.parametrize("code", ["B027", "B034", "D047", "K015", "C004"])
def test_unpublished_page_distinct_from_empty(client, code):
    body = {**VIEWPORT, "product_code": code}
    result = client.post(PATH, json=body).json()
    assert result["collection"]["status"] == "unavailable"
    assert result["products"][0]["cohort_revision"] is None
    assert result["products"][0]["station_count"] is None and result["products"][0]["ranked_stations"] == []
    publish(client, datetime.now(UTC), [])
    product = group(client, body)
    assert product["station_count"] == 0 and product["ranked_stations"] == []


@pytest.mark.parametrize("body", [
    {**CENTER, "offset": 1}, {**CENTER, "search_area": "viewport"}, {**RADIUS, "bounds": BOUNDS},
    {**VIEWPORT, "bounds": {**BOUNDS, "east": 125}}, {**VIEWPORT, "bounds": {**BOUNDS, "south": -95}},
    {**RADIUS, "search_area": "radius_10km"}, {**RADIUS, "offset": -1}, {**VIEWPORT, "offset": 1.5},
    {**RADIUS, "brands": ["unknown"]}, {**RADIUS, "near_min": 11}, {**RADIUS, "open_24h": 1},
    {**VIEWPORT, "limit": 101},
])
def test_invalid_paged_body(client, body):
    assert client.post(PATH, json=body).status_code == 422


def test_shared_rank_keeps_sql_population_and_detects_same_stamp_edits(client):
    from app.services.forest_valkey import Store
    from test_forest_valkey import Memory

    stamp = datetime.now(UTC)
    publish(client, stamp, [point(stamp, "1", 1600, address="비공유"), point(stamp, "2", 1650)])
    original = group(client, VIEWPORT)
    memory = Memory()
    client.app.state.forest_store = Store(memory, b"fixture")
    assert group(client, VIEWPORT) == original
    calls = memory.calls
    assert group(client, RADIUS) == original
    assert memory.calls == calls + 1
    assert len(memory.data) == 2
    for raw in memory.data.values():
        assert "비공유".encode() not in raw and b"127.0" not in raw

    async def correct():
        async with client.app.state.session_factory.begin() as session:
            await session.execute(update(FuelStatisticsPoint).where(
                FuelStatisticsPoint.station_key == "1",
            ).values(name="정정", price=1700))

    client.portal.call(correct)
    assert [(r["name"], r["price"]) for r in group(client, VIEWPORT)["ranked_stations"]] == [
        ("주유소 2", 1650), ("정정", 1700),
    ]
    assert len(memory.data) == 3
