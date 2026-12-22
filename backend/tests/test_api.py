from __future__ import annotations

import asyncio
import base64
import json
from datetime import date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time_utils import ensure_tz, now_utc
from app.main import create_app
from app.services.analytics import build_time_series, deduplicate_snapshots
from app.services.forest_collection import upsert_latest_fuel_prices
from datagokr.exceptions import ApiErrorResponse
from kric import KricRateLimitError
from app.models import AnalyticsCache, Airport, BusTerminalReference, CollectionRun, FerryPort, FerryTimetableSnapshot, FuelPriceSnapshot, FuelStation, ParkingLot, ParkingSnapshot, RailStationReference


def assert_is_utc_iso(value: str | None) -> None:
    assert value is not None
    assert value.endswith("Z") or value.endswith("+00:00")


ADMIN_TOKEN = "a" * 40
ADMIN_HEADERS = {"x-forest-admin-token": ADMIN_TOKEN}


def build_client(tmp_path: Path, *, raise_server_exceptions: bool = True, **overrides) -> TestClient:
    settings = Settings(
        **{
            "forest_admin_write_token": ADMIN_TOKEN,
            "database_url": f"sqlite+aiosqlite:///{tmp_path / 'test.sqlite3'}",
            "seed_sample_data": True,
            "enable_scheduler": False,
            "manual_collect_enabled": True,
            "collect_interval_seconds": 300,
            "manual_collect_min_interval_seconds": 300,
            "data_go_kr_service_key": None,
            "use_sample_client_when_no_key": True,
            "airport_codes_csv": "GMP,PUS,CJU",
            "cors_origins_csv": "http://localhost:3000",
            **overrides,
        }
    )
    app = create_app(settings)
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


async def insert_collection_run(
    client: TestClient,
    *,
    status: str,
    trigger: str,
    error_message: str | None,
    started_at: datetime | None = None,
) -> None:
    session_factory = client.app.state.session_factory
    started_at = started_at or (now_utc() - timedelta(minutes=1))
    finished_at = started_at + timedelta(seconds=1)
    async with session_factory() as session:
        session.add(
            CollectionRun(
                started_at=started_at,
                finished_at=finished_at,
                status=status,
                trigger=trigger,
                error_message=error_message,
            )
        )
        await session.commit()


async def insert_isolated_snapshot(client: TestClient, *, airport_code: str, observed_at: datetime) -> None:
    """Adds one extra snapshot at an exact timestamp, for tests that need a snapshot at a
    controlled instant (e.g. to create a deliberate trailing gap before a range's end)."""
    session_factory = client.app.state.session_factory
    async with session_factory() as session:
        airport = await session.scalar(select(Airport).where(Airport.code == airport_code))
        assert airport is not None
        lot = await session.scalar(select(ParkingLot).where(ParkingLot.airport_id == airport.id))
        assert lot is not None
        session.add(
            ParkingSnapshot(
                airport_id=airport.id,
                parking_lot_id=lot.id,
                source="kac_parking",
                observed_at=observed_at,
                collected_at=observed_at,
                occupied_spaces=10,
                total_spaces=100,
                available_spaces=90,
            )
        )
        await session.commit()


async def replace_default_timeseries_cache(client: TestClient) -> datetime:
    session_factory = client.app.state.session_factory
    async with session_factory() as session:
        cached = await session.scalar(
            select(AnalyticsCache).where(
                AnalyticsCache.metric == "timeseries",
                AnalyticsCache.scope_key == "GMP:*",
                AnalyticsCache.days == 7,
                AnalyticsCache.interval_minutes == 10,
                AnalyticsCache.future_hours == 0,
            )
        )
        assert cached is not None
        # 저장 payload에는 생성 시각이 없다(응답은 행의 generated_at). 항목을 저장한 행(원본 계산 대체 경로)은 그대로 낸다.
        cached.payload_json = {
            "airport_code": "GMP",
            "parking_lot_id": None,
            "days": 7,
            "interval_minutes": 10,
            "future_hours": 0,
            "items": [],
        }
        generated_at = cached.generated_at
        await session.commit()
        return generated_at


def test_map_fuel_filter_requires_latest_positive_price(client) -> None:
    async def seed() -> None:
        now = now_utc()
        async with client.app.state.session_factory() as session:
            for index, (name, latest) in enumerate([
                ("고급유 판매", 2000.35), ("고급유 미제공", None), ("고급유 0", 0),
                ("같은 수집시각 최신 미제공", None),
            ]):
                station = FuelStation(source="opinet", identity_key=f"premium-{index}", name=name,
                    query_level="sigungu", source_kinds=[], longitude=127, latitude=37,
                    sido_value="11", sido_name="서울", sigungu_value="110", sigungu_name="테스트",
                    first_seen_at=now, last_seen_at=now)
                session.add(station)
                await session.flush()
                # 과거 판매 이력이나 NULL인 유종 row만으로는 필터에 포함하면 안 된다.
                session.add(FuelPriceSnapshot(fuel_station_id=station.id, source="opinet",
                    product_code="B034", price=1900, observed_at=now - timedelta(days=1),
                    collected_at=now if index == 3 else now - timedelta(days=1)))
                await session.flush()
                session.add(FuelPriceSnapshot(fuel_station_id=station.id, source="opinet",
                    product_code="B034", price=latest, observed_at=now, collected_at=now))
                session.add(FuelPriceSnapshot(fuel_station_id=station.id, source="opinet",
                    product_code="D047", price=1600, observed_at=now, collected_at=now))
            await session.flush()
            await upsert_latest_fuel_prices(session)
            await session.commit()
    asyncio.run(seed())
    path = "/v1/forest/features/places"
    for key in ["product_code", "product_codes"]:
        result = client.get(path, params={"kind": "fuel_station", key: "B034", "limit": 1}).json()
        assert result["total"] == 1
        assert result["truncated"] is False
        assert result["items"][0]["name"] == "고급유 판매"
        assert len(result["items"][0]["prices"]) == 2
    assert client.get(path, params={"kind": "fuel_station", "product_codes": "B034,D047"}).json()["total"] == 4
    assert client.get(path, params={"kind": "fuel_station", "product_codes": "B034,K015"}).json()["total"] == 1
    assert client.get(path, params={"kind": "fuel_station"}).json()["total"] == 4
    # 지도·목록의 중첩 가격 검증 경로가 달라도 소수·0·NULL·UTC·유종 순서는 같다.
    mapped = {item["name"]: item["prices"] for item in client.get(
        path, params={"kind": "fuel_station"},
    ).json()["items"]}
    loaded_types = []
    def record_loaded(_session, instance):
        loaded_types.append(type(instance).__name__)
    event.listen(Session, "loaded_as_persistent", record_loaded)
    try:
        listed = {item["name"]: item["prices"] for item in client.get(
            "/v1/forest/fuel/stations", params={"days": 7},
        ).json()["items"]}
    finally:
        event.remove(Session, "loaded_as_persistent", record_loaded)
    assert "FuelStation" not in loaded_types
    assert "FuelLatestPrice" not in loaded_types
    assert mapped == listed
    detail = client.get(path, params={"kind": "fuel_station", "product_codes": "B034"}).json()["items"][0]
    assert detail["longitude"] == 127 and detail["latitude"] == 37
    assert detail["line_names"] == [] and detail["facilities"] == []
    assert detail["provider_id"] is None and detail["latest_price"] == 2000.35
    assert detail["price_product_code"] == "B034"
    assert_is_utc_iso(detail["updated_at"])
    for name, premium in [("고급유 판매", 2000.35), ("고급유 미제공", None),
                          ("고급유 0", 0), ("같은 수집시각 최신 미제공", None)]:
        prices = mapped[name]
        assert [item["product_code"] for item in prices] == ["B034", "D047"]
        assert [item["price"] for item in prices] == [premium, 1600]
        for price in prices:
            assert price["provider_updated_at"] is None
            assert_is_utc_iso(price["observed_at"])
            assert_is_utc_iso(price["collected_at"])


def test_health(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert payload["seeded"] is True
    assert payload["release_sha"] == "unknown"


def test_forest_place_features_exposes_saved_map_markers_and_rejects_unknown_kind(client) -> None:
    async def seed() -> None:
        now = now_utc()
        async with client.app.state.session_factory() as session:
            fuel = FuelStation(source="opinet", identity_key="station-1", source_station_id="S1", name="테스트주유소", brand_code="SK", brand_name="SK에너지", phone=None, address="서울 테스트로", business_number=None, cb_code=None, station_type="A", query_level="sigungu", sido_value="11", sido_name="서울", sigungu_value="110", sigungu_name="테스트", dong_value=None, dong_name=None, katec_x=None, katec_y=None, longitude=127.1, latitude=37.5, source_kinds=[], is_illegal=None, is_self=None, is_24h=None, is_kpetro=None, is_electronic=None, is_good=None, is_good_strong=None, is_region_franchise=None, has_carwash=None, has_maintenance=None, has_cvs=None, cs_yn=None, discount_info=None, save_event_info=None, representative_event_info=None, on_event_info=None, other_business_info=None, first_seen_at=now, last_seen_at=now, raw_item_json=None)
            session.add(fuel)
            await session.flush()
            session.add(FuelPriceSnapshot(fuel_station_id=fuel.id, source="opinet", product_code="B027", price=1700, provider_updated_at=now, observed_at=now, collected_at=now, collection_run_id=None))
            session.add(FuelPriceSnapshot(fuel_station_id=fuel.id, source="opinet", product_code="D047", price=1600, observed_at=now, collected_at=now))
            session.add(FuelPriceSnapshot(fuel_station_id=fuel.id, source="opinet", product_code="B027", price=1800, observed_at=now - timedelta(days=1), collected_at=now - timedelta(days=1)))
            session.add(RailStationReference(source="kric_public_file", identity_key="line|101|테스트역", rail_operator_name="테스트운영사", operating_line_name="테스트선", station_type=None, station_number="101", station_name="테스트역", english_name=None, longitude=127.2, latitude=37.6, lot_address=None, road_address="서울 테스트길", station_phone_number=None, data_reference_date=None, first_seen_at=now, last_seen_at=now, raw_item_json=None))
            session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="테스트항", latitude=35.1, longitude=129.1, location_source="komsa_port_call", location_point_count=1, first_seen_at=now, last_seen_at=now, raw_item_json=None))
            await session.flush()
            await upsert_latest_fuel_prices(session)
            await session.commit()
    asyncio.run(seed())

    response = client.get("/v1/forest/features/places")
    assert response.status_code == 200
    payload = response.json()
    by_kind = {item["kind"]: item for item in payload["items"]}
    assert payload["total"] == 7
    assert len([item for item in payload["items"] if item["kind"] == "airport"]) == 4
    assert payload["truncated"] is False
    multi_sources = client.get("/v1/forest/features/places", params={"sources": "opinet,data_go_kr_maritime", "product_codes": "B027,D047"}).json()
    assert multi_sources["total"] == 2
    longest_sources = ",".join(f"{index:02d}" + "a" * 78 for index in range(10))
    assert len(longest_sources) == 809
    boundary = client.get("/v1/forest/features/places", params={"sources": longest_sources})
    assert boundary.status_code == 200
    assert boundary.json()["total"] == 0
    assert {item["kind"] for item in multi_sources["items"]} == {"fuel_station", "ferry_port"}
    airport_source = next(item["source"] for item in payload["items"] if item["kind"] == "airport")
    airport_multi = client.get("/v1/forest/features/places", params={"kind": "airport", "sources": f"absent,{airport_source}"}).json()
    expected_airports = [item for item in payload["items"] if item["kind"] == "airport" and item["source"] == airport_source]
    assert airport_multi["total"] == len(expected_airports)
    assert {item["id"] for item in airport_multi["items"]} == {item["id"] for item in expected_airports}
    assert by_kind["fuel_station"]["latest_price"] == 1700
    assert by_kind["fuel_station"]["prices"][0]["product_code"] == "B027"
    assert {row["product_code"]: row["price"] for row in by_kind["fuel_station"]["prices"]} == {"B027": 1700, "D047": 1600}
    assert by_kind["rail_station"]["line_names"] == ["테스트선"]
    assert by_kind["ferry_port"]["location_point_count"] == 1
    assert by_kind["ferry_port"]["subtitle"] == "공식 기항지 위치"
    bounded = client.get("/v1/forest/features/places?kind=fuel_station&min_longitude=127.0&min_latitude=37.4&max_longitude=127.15&max_latitude=37.55")
    assert bounded.status_code == 200
    assert bounded.json()["total"] == 1
    clustered = client.get("/v1/forest/features/places", params={
        "kinds": "fuel_station,rail_station,ferry_port", "zoom": 7, "include_sources": "false",
        "min_longitude": 124, "min_latitude": 32, "max_longitude": 132, "max_latitude": 39,
    })
    assert clustered.status_code == 200
    cluster_payload = clustered.json()
    assert cluster_payload["clustered"] is True
    assert cluster_payload["items"] == []
    assert cluster_payload["kind_totals"] == {"fuel_station": 1, "rail_station": 1, "ferry_port": 1}
    assert sum(item["count"] for item in cluster_payload["clusters"]) == 2
    # 원본만 저장한 legacy source를 미발행 지역 통계로 즉석 집계하지 않는다.
    # 공개 세대 요약의 값·발행 시점은 test_fuel_regions에서 별도로 검산한다.
    assert cluster_payload["fuel_regions"] == []
    assert sum(sum(item["kind_counts"].values()) for item in cluster_payload["clusters"]) == 2
    unlocated_cluster_payload = client.get("/v1/forest/features/places", params={
        "kinds": "fuel_station,rail_station,ferry_port", "zoom": 7, "include_unlocated": "true",
        "min_longitude": 124, "min_latitude": 32, "max_longitude": 132, "max_latitude": 39,
    }).json()
    assert unlocated_cluster_payload["clustered"] is True
    assert unlocated_cluster_payload["items"] == []
    detailed = client.get("/v1/forest/features/places", params={
        "kinds": "fuel_station,rail_station,ferry_port", "zoom": 12,
        "min_longitude": 124, "min_latitude": 32, "max_longitude": 132, "max_latitude": 39,
    }).json()
    assert detailed["clustered"] is False
    assert {item["kind"] for item in detailed["items"]} == {"fuel_station", "rail_station", "ferry_port"}
    assert client.get("/v1/forest/features/places?kinds=fuel_station,rail_station&kind=fuel_station").status_code == 422
    assert client.get("/v1/forest/features/places?kinds=unknown&min_longitude=124&min_latitude=32&max_longitude=132&max_latitude=39&zoom=7").status_code == 422
    assert client.get("/v1/forest/features/places?kinds=fuel_station&zoom=7").status_code == 422
    assert client.get("/v1/forest/features/places?kind=fuel_station&source=opinet&query=테스트&product_code=D047&limit=1").json()["total"] == 1
    assert client.get("/v1/forest/features/places?kind=fuel_station&query=%25").json()["total"] == 0
    assert client.get("/v1/forest/features/places?kind=fuel_station&product_code=K015").json()["total"] == 0
    for codes in ["B027,D047", "K015,D047", "D047,D047"]:
        multi = client.get("/v1/forest/features/places", params={"kind": "fuel_station", "sources": "absent,opinet", "product_codes": codes, "limit": 1})
        assert multi.status_code == 200
        assert multi.json()["total"] == 1
        assert multi.json()["items"][0]["name"] == "테스트주유소"
        assert len(multi.json()["items"][0]["prices"]) == 2  # 상세는 모든 유종 보존
    assert client.get("/v1/forest/features/places?kind=fuel_station&product_codes=K015,C004").json()["total"] == 0
    assert [item["name"] for item in bounded.json()["items"]] == ["테스트주유소"]
    assert client.get("/v1/forest/features/places?kind=unknown").status_code == 422
    assert client.get("/v1/forest/features/places?kind=fuel_station&min_longitude=127.0").status_code == 422
    assert client.get("/v1/forest/ports/P1/timetable").status_code == 503
    assert client.get("/v1/forest/ports/P1/timetable?date=2000-01-01").status_code == 422


def test_guideline_port_is_searchable_but_not_a_map_location(client) -> None:
    async def seed() -> None:
        async with client.app.state.session_factory() as session:
            now = now_utc()
            session.add(FerryPort(source="data_go_kr_maritime", port_id="old-guideline", port_name="인천",
                latitude=37.07833333, longitude=126.2683333, location_source="data_go_kr_port_guideline",
                location_point_count=445, first_seen_at=now, last_seen_at=now))
            await session.commit()
    asyncio.run(seed())
    assert client.get("/v1/forest/features/places?kind=ferry_port").json()["total"] == 0
    listing = client.get("/v1/forest/features/places?kind=ferry_port&include_unlocated=true").json()
    assert listing["total"] == 1
    assert listing["items"][0]["latitude"] is None
    assert listing["items"][0]["longitude"] is None
    assert listing["items"][0]["provider_id"] == "old-guideline"
    bounded = client.get("/v1/forest/features/places?kind=ferry_port&include_unlocated=true&min_longitude=124&max_longitude=132&min_latitude=32&max_latitude=39")
    assert bounded.json()["total"] == 0


def test_forest_place_invalid_saved_coordinates_remain_searchable(client) -> None:
    async def seed() -> None:
        now = now_utc()
        async with client.app.state.session_factory() as session:
            session.add(RailStationReference(
                source="kric_public_file", identity_key="invalid-coordinate",
                station_name="용유", longitude=37.424805, latitude=126.423637,
                first_seen_at=now, last_seen_at=now,
                raw_item_json={"역 위치(경도)": 37.424805, "역 위치(위도)": 126.423637},
            ))
            await session.commit()
    asyncio.run(seed())
    located = client.get("/v1/forest/features/places?kind=rail_station").json()
    assert located["total"] == 0 and located["items"] == []
    unlocated = client.get("/v1/forest/features/places?kind=rail_station&include_unlocated=true&query=용유").json()
    assert unlocated["total"] == 1
    assert unlocated["items"][0]["name"] == "용유"
    assert unlocated["items"][0]["longitude"] is None
    assert unlocated["items"][0]["latitude"] is None
    async def verify_raw() -> None:
        async with client.app.state.session_factory() as session:
            row = await session.scalar(select(RailStationReference).where(RailStationReference.identity_key == "invalid-coordinate"))
            assert row.latitude == 126.423637
            assert row.raw_item_json["역 위치(위도)"] == 126.423637
    asyncio.run(verify_raw())


def test_forest_port_timetable_caches_one_live_provider_call(tmp_path: Path) -> None:
    class FakeMaritimeClient:
        calls = 0

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

        async def get_domestic_ship_operations(self, *, departure_port_id: str, departure_date: date):
            type(self).calls += 1
            assert departure_port_id == "P1"
            assert departure_date == now_utc().astimezone(ZoneInfo("Asia/Seoul")).date()
            return (
                SimpleNamespace(
                    vessel_name="테스트호",
                    departure_port_name="테스트항",
                    arrival_port_name="도착항",
                    departure_planned_time="09:00",
                    arrival_planned_time="10:00",
                    fare="10000",
                ),
            )

    with build_client(tmp_path, data_go_kr_service_key="test-key") as client:
        async def seed() -> None:
            now = now_utc()
            async with client.app.state.session_factory() as session:
                session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="테스트항", latitude=129.1, longitude=35.1, location_source="data_go_kr_port_guideline", location_point_count=1, first_seen_at=now, last_seen_at=now, raw_item_json=None))
                await session.commit()

        asyncio.run(seed())
        with patch("app.main.DataGoKrMaritimeClient", FakeMaritimeClient):
            first = client.get("/v1/forest/ports/P1/timetable")
            second = client.get("/v1/forest/ports/P1/timetable")

        async def stored_snapshot() -> FerryTimetableSnapshot | None:
            async with client.app.state.session_factory() as session:
                return await session.scalar(select(FerryTimetableSnapshot))

        snapshot = asyncio.run(stored_snapshot())

    with build_client(tmp_path, data_go_kr_service_key=None) as restarted_client:
        persisted = restarted_client.get("/v1/forest/ports/P1/timetable")

    assert first.status_code == 200
    assert second.status_code == 200
    assert persisted.status_code == 200
    assert first.json() == second.json()
    assert persisted.json() == first.json()
    assert first.json()["items"] == [{"vessel_name": "테스트호", "departure_port_name": "테스트항", "arrival_port_name": "도착항", "departure_planned_time": "09:00", "arrival_planned_time": "10:00", "fare": "10000"}]
    assert FakeMaritimeClient.calls == 1
    assert snapshot is not None
    assert snapshot.items_json[0]["vessel_name"] == "테스트호"


def test_forest_port_timetable_bounds_cached_ports(tmp_path: Path) -> None:
    class FakeMaritimeClient:
        calls: list[str] = []

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

        async def get_domestic_ship_operations(self, *, departure_port_id: str, **_kwargs):
            type(self).calls.append(departure_port_id)
            return ()

    with build_client(
        tmp_path,
        data_go_kr_service_key="test-key",
        ferry_timetable_cache_max_entries=1,
    ) as client:
        async def seed() -> None:
            now = now_utc()
            async with client.app.state.session_factory() as session:
                for port_id in ("P1", "P2"):
                    session.add(FerryPort(source="data_go_kr_maritime", port_id=port_id, port_name=port_id, latitude=129.1, longitude=35.1, location_source=None, location_point_count=1, first_seen_at=now, last_seen_at=now, raw_item_json=None))
                await session.commit()

        asyncio.run(seed())
        with patch("app.main.DataGoKrMaritimeClient", FakeMaritimeClient):
            first = client.get("/v1/forest/ports/P1/timetable")
            client.app.state.ferry_timetable_last_provider_call_at = now_utc() - timedelta(seconds=61)
            second = client.get("/v1/forest/ports/P2/timetable")

    assert first.status_code == 200
    assert second.status_code == 200
    assert FakeMaritimeClient.calls == ["P1", "P2"]
    assert len(client.app.state.ferry_timetable_cache) == 1


def test_forest_bus_lists_saved_terminals_and_caches_live_timetable(tmp_path: Path) -> None:
    class FakeBusClient:
        calls = 0

        def __init__(self, *_args, **_kwargs) -> None:
            self.express_bus = self
            self.intercity_bus = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

        async def timetable_list(self, **kwargs):
            type(self).calls += 1
            assert kwargs["departure_terminal_id"] == "A"
            assert kwargs["arrival_terminal_id"] == "B"
            fare = 38_000 if kwargs["bus_grade_id"] == "1" else 31_000
            return SimpleNamespace(items=(SimpleNamespace(route_id="R1", dep_place_name="서울", arr_place_name="부산", dep_planned_time="20260925060000", arr_planned_time="20260925094000", grade_name="우등", adult_charge=fare),))

    with build_client(
        tmp_path,
        data_go_kr_service_key="test-key",
        bus_timetable_cache_max_entries=1,
        bus_timetable_min_interval_seconds=30,
    ) as client:
        async def seed() -> None:
            now = now_utc()
            async with client.app.state.session_factory() as session:
                for terminal_id, name in (("A", "서울터미널"), ("B", "부산터미널")):
                    session.add(BusTerminalReference(source="data_go_kr_tago", service_type="express", terminal_id=terminal_id, terminal_name=name, city_name=None, first_seen_at=now, last_seen_at=now, raw_item_json=None))
                await session.commit()

        asyncio.run(seed())
        listed = client.get("/v1/forest/bus/terminals", params={"service_type": "express", "query": "서울"})
        with patch("app.main.DataGoKrClient", FakeBusClient):
            first = client.get("/v1/forest/bus/timetable", params={"service_type": "express", "departure_terminal_id": "A", "arrival_terminal_id": "B", "date": "2026-09-25", "bus_grade_id": "1"})
            second = client.get("/v1/forest/bus/timetable", params={"service_type": "express", "departure_terminal_id": "A", "arrival_terminal_id": "B", "date": "2026-09-25", "bus_grade_id": "1"})
            client.app.state.bus_timetable_last_provider_call_at = now_utc() - timedelta(seconds=30)
            another_grade = client.get("/v1/forest/bus/timetable", params={"service_type": "express", "departure_terminal_id": "A", "arrival_terminal_id": "B", "date": "2026-09-25", "bus_grade_id": "2"})

    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["terminal_id"] == "A"
    assert first.status_code == 200
    assert first.json()["items"][0]["adult_fare"] == 38000
    assert first.json() == second.json()
    assert another_grade.status_code == 200
    assert another_grade.json()["items"][0]["adult_fare"] == 31000
    assert FakeBusClient.calls == 2
    assert len(client.app.state.bus_timetable_cache) == 1


def test_forest_bus_timetable_applies_provider_rate_limit_backoff(tmp_path: Path) -> None:
    class RateLimitedBusClient:
        def __init__(self, *_args, **_kwargs) -> None:
            self.express_bus = self
            self.intercity_bus = self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

        async def timetable_list(self, **_kwargs):
            raise ApiErrorResponse(code="22", message="LIMITED_NUMBER_OF_SERVICE_REQUESTS_EXCEEDS_ERROR")

    with build_client(tmp_path, data_go_kr_service_key="test-key", upstream_rate_limit_backoff_seconds=60) as client:
        async def seed() -> None:
            now = now_utc()
            async with client.app.state.session_factory() as session:
                for terminal_id in ("A", "B"):
                    session.add(BusTerminalReference(source="data_go_kr_tago", service_type="express", terminal_id=terminal_id, terminal_name=terminal_id, city_name=None, first_seen_at=now, last_seen_at=now, raw_item_json=None))
                await session.commit()

        asyncio.run(seed())
        params = {"service_type": "express", "departure_terminal_id": "A", "arrival_terminal_id": "B", "date": "2026-09-25"}
        with patch("app.main.DataGoKrClient", RateLimitedBusClient):
            limited = client.get("/v1/forest/bus/timetable", params=params)
            blocked = client.get("/v1/forest/bus/timetable", params=params)

    assert limited.status_code == 429
    assert 1 <= int(limited.headers["retry-after"]) <= 60
    assert blocked.status_code == 429
    assert 1 <= int(blocked.headers["retry-after"]) <= 60


def test_forest_port_timetable_rate_limit_uses_provider_wide_backoff(tmp_path: Path) -> None:
    class RateLimitedMaritimeClient:
        calls: list[str] = []

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

        async def get_domestic_ship_operations(self, *, departure_port_id: str, **_kwargs):
            type(self).calls.append(departure_port_id)
            if departure_port_id == "P1":
                return (
                    SimpleNamespace(
                        vessel_name="테스트호",
                        departure_port_name="테스트항",
                        arrival_port_name="도착항",
                        departure_planned_time="09:00",
                        arrival_planned_time="10:00",
                        fare="10000",
                    ),
                )
            raise KricRateLimitError("provider quota reached")

    with build_client(tmp_path, data_go_kr_service_key="test-key", upstream_rate_limit_backoff_seconds=60) as client:
        async def seed() -> None:
            now = now_utc()
            async with client.app.state.session_factory() as session:
                session.add(FerryPort(source="data_go_kr_maritime", port_id="P1", port_name="테스트항", latitude=129.1, longitude=35.1, location_source="data_go_kr_port_guideline", location_point_count=1, first_seen_at=now, last_seen_at=now, raw_item_json=None))
                session.add(FerryPort(source="data_go_kr_maritime", port_id="P2", port_name="제한항", latitude=129.2, longitude=35.2, location_source="data_go_kr_port_guideline", location_point_count=1, first_seen_at=now, last_seen_at=now, raw_item_json=None))
                await session.commit()

        asyncio.run(seed())
        with patch("app.main.DataGoKrMaritimeClient", RateLimitedMaritimeClient):
            cached_before_limit = client.get("/v1/forest/ports/P1/timetable")
            client.app.state.ferry_timetable_last_provider_call_at = now_utc() - timedelta(seconds=61)
            first = client.get("/v1/forest/ports/P2/timetable")
            second = client.get("/v1/forest/ports/P1/timetable")

    assert cached_before_limit.status_code == 200
    assert first.status_code == 429
    assert second.status_code == 200
    assert first.headers["retry-after"]
    assert RateLimitedMaritimeClient.calls == ["P1", "P2"]


def test_forest_port_timetable_applies_provider_wide_minimum_interval(tmp_path: Path) -> None:
    class FakeMaritimeClient:
        calls = 0

        def __init__(self, *_args, **_kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args) -> None:
            return None

        async def get_domestic_ship_operations(self, **_kwargs):
            type(self).calls += 1
            return ()

    with build_client(tmp_path, data_go_kr_service_key="test-key", ferry_timetable_min_interval_seconds=30) as client:
        async def seed() -> None:
            now = now_utc()
            async with client.app.state.session_factory() as session:
                for port_id in ("P1", "P2"):
                    session.add(FerryPort(source="data_go_kr_maritime", port_id=port_id, port_name=port_id, latitude=35.1, longitude=129.1, location_source=None, location_point_count=1, first_seen_at=now, last_seen_at=now, raw_item_json=None))
                await session.commit()

        asyncio.run(seed())
        with patch("app.main.DataGoKrMaritimeClient", FakeMaritimeClient):
            first = client.get("/v1/forest/ports/P1/timetable")
            second = client.get("/v1/forest/ports/P2/timetable")

    assert first.status_code == 200
    assert second.status_code == 429
    assert int(second.headers["retry-after"]) >= 1
    assert FakeMaritimeClient.calls == 1


def test_security_headers(client) -> None:
    response = client.get("/health", headers={"x-forwarded-proto": "https"})
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"


def test_api_docs_can_be_disabled(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_api_docs=False) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_openapi_declares_rfc7807_validation_errors(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_api_docs=True) as client:
        schema = client.get("/openapi.json").json()
        response = client.get("/v1/forest/highways/traffic", params={"days": 0})

    validation_response = schema["paths"]["/v1/forest/highways/traffic"]["get"]["responses"]["422"]
    assert validation_response["content"]["application/problem+json"]["schema"] == {
        "$ref": "#/components/schemas/ProblemDetails"
    }
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 422
    collect_responses = schema["paths"]["/v1/admin/collect"]["post"]["responses"]
    for code in ("404", "409", "429", "502"):
        assert collect_responses[code]["content"]["application/problem+json"]["schema"] == {
            "$ref": "#/components/schemas/ProblemDetails"
        }


def test_unhandled_exception_returns_sanitized_problem_json(tmp_path: Path) -> None:
    test_client = build_client(tmp_path, raise_server_exceptions=False)

    @test_client.app.get("/v1/test-unhandled-error")
    async def unhandled_error() -> None:
        raise RuntimeError("synthetic-secret exception-body SELECT private_column FROM private_table")

    with test_client as client:
        response = client.get("/v1/test-unhandled-error?key=synthetic-query-secret")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "about:blank",
        "title": "Internal Server Error",
        "status": 500,
        "detail": "서버 내부 오류가 발생했습니다.",
        "instance": "/v1/test-unhandled-error",
    }
    for private_value in ("synthetic-secret", "synthetic-query-secret", "exception-body", "SELECT"):
        assert private_value not in response.text


def test_forest_database_error_returns_sanitized_problem_json(tmp_path: Path) -> None:
    error = OperationalError(
        "SELECT private_column FROM highway_traffic_snapshots WHERE api_key = :key",
        {"key": "synthetic-db-secret"},
        RuntimeError("synthetic-driver-error postgresql://private-user:private-password@private-host"),
    )
    with build_client(tmp_path, raise_server_exceptions=False) as client:
        with patch("app.main.AsyncSession.execute", new=AsyncMock(side_effect=error)) as execute:
            response = client.get("/v1/forest/highways/traffic?route_no=0010")
            execute.assert_awaited_once()
        assert client.get("/v1/forest/highways/traffic").status_code == 200

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json() == {
        "type": "about:blank",
        "title": "Internal Server Error",
        "status": 500,
        "detail": "서버 내부 오류가 발생했습니다.",
        "instance": "/v1/forest/highways/traffic",
    }
    for private_value in (
        "SELECT", "private_column", "highway_traffic_snapshots", "synthetic-db-secret",
        "synthetic-driver-error", "private-password", "OperationalError", "RuntimeError",
    ):
        assert private_value not in response.text


def test_openapi_declares_rfc7807_internal_server_errors(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_api_docs=True) as client:
        schema = client.get("/openapi.json").json()

    for path_item in schema["paths"].values():
        for operation in path_item.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            error_response = operation["responses"]["500"]
            assert error_response["content"] == {
                "application/problem+json": {
                    "schema": {"$ref": "#/components/schemas/ProblemDetails"}
                }
            }


def test_trusted_host_rejects_unexpected_hosts(tmp_path: Path) -> None:
    with build_client(tmp_path, trusted_hosts_csv="parking.local") as client:
        rejected = client.get("/health", headers={"host": "unexpected.local"})
        accepted = client.get("/health", headers={"host": "parking.local"})

    assert rejected.status_code == 400
    assert accepted.status_code == 200


def test_airports(client) -> None:
    response = client.get("/v1/airports")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload) >= 4

    airports = {airport["code"]: airport for airport in payload}
    assert len(airports["PUS"]["parking_lots"]) == 3
    assert len(airports["GMP"]["parking_lots"]) >= 4
    assert any(lot["name"].startswith("P1") for lot in airports["PUS"]["parking_lots"])


def test_dashboard_aggregate_endpoints(client) -> None:
    bootstrap = client.get("/v1/dashboard/bootstrap")
    assert bootstrap.status_code == 200
    bootstrap_payload = bootstrap.json()
    assert bootstrap_payload["airports"]
    assert bootstrap_payload["current"]["items"]
    assert bootstrap_payload["collector"]["latest_snapshot_observed_at"]
    assert "sentence" in bootstrap_payload["holidays"]

    analytics = client.get("/v1/dashboard/analytics", params={"airport_code": "GMP"})
    assert analytics.status_code == 200
    analytics_payload = analytics.json()
    assert analytics_payload["time_series"]["items"]
    assert analytics_payload["weekday_hour_patterns"]
    assert "threshold_events" in analytics_payload


def test_parking_history_prefers_live_overlap_without_returning_duplicates(client) -> None:
    observed_at = (now_utc() - timedelta(minutes=5)).replace(microsecond=123456)

    async def seed() -> int:
        async with client.app.state.session_factory() as session:
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            lot = await session.scalar(select(ParkingLot).where(ParkingLot.airport_id == airport.id))
            session.add_all([
                ParkingSnapshot(airport_id=airport.id, parking_lot_id=lot.id, source="migration_http",
                    observed_at=observed_at, collected_at=observed_at + timedelta(minutes=2),
                    occupied_spaces=90, total_spaces=100, available_spaces=10),
                ParkingSnapshot(airport_id=airport.id, parking_lot_id=lot.id, source="kac_parking",
                    observed_at=observed_at, collected_at=observed_at + timedelta(minutes=1),
                    occupied_spaces=40, total_spaces=100, available_spaces=60),
            ])
            await session.commit()
            return lot.id

    lot_id = asyncio.run(seed())
    response = client.get("/v1/parking/history", params={"parking_lot_id": lot_id, "days": 1})
    assert response.status_code == 200
    selected = [item for item in response.json()["items"] if
                datetime.fromisoformat(item["observed_at"].replace("Z", "+00:00")) == observed_at]
    assert len(selected) == 1
    assert selected[0]["occupied_spaces"] == 40


def test_parking_history_pages_same_timestamp_without_losing_lots(client) -> None:
    observed_at = now_utc() + timedelta(minutes=2)

    async def seed() -> tuple[int, int]:
        async with client.app.state.session_factory() as session:
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            lots = (await session.scalars(
                select(ParkingLot).where(ParkingLot.airport_id == airport.id)
                .order_by(ParkingLot.id).limit(2)
            )).all()
            assert len(lots) == 2
            session.add_all([
                ParkingSnapshot(
                    airport_id=airport.id, parking_lot_id=lot.id, source="kac_parking",
                    observed_at=observed_at, collected_at=observed_at,
                    occupied_spaces=10, total_spaces=100, available_spaces=90,
                )
                for lot in lots
            ])
            await session.commit()
            return lots[0].id, lots[1].id

    first_lot, second_lot = asyncio.run(seed())
    legacy = client.get("/v1/parking/history", params={"airport_code": "GMP"})
    assert legacy.status_code == 200
    observed_times = [item["observed_at"] for item in legacy.json()["items"]]
    assert observed_times == sorted(observed_times)
    first = client.get("/v1/parking/history", params={"airport_code": "GMP", "limit": 1})
    assert first.status_code == 200
    first_payload = first.json()
    assert first_payload["items"][0]["parking_lot_id"] == second_lot
    assert first_payload["items"][0]["airport_code"] == "GMP"
    assert first_payload["next_cursor"]

    second = client.get("/v1/parking/history", params={
        "airport_code": "GMP", "limit": 1, "cursor": first_payload["next_cursor"],
    })
    assert second.status_code == 200
    with TestClient(create_app(client.app.state.settings)) as restarted:
        assert restarted.get("/v1/parking/history", params={
            "airport_code": "GMP", "limit": 1, "cursor": first_payload["next_cursor"],
        }).status_code == 200
    assert second.json()["items"][0]["parking_lot_id"] == first_lot
    assert second.json()["items"][0]["observed_at"] == first_payload["items"][0]["observed_at"]
    assert second.json()["next_cursor"] != first_payload["next_cursor"]
    first_token = first_payload["next_cursor"]
    assert len(first_token) <= 200
    second_token = second.json()["next_cursor"]
    first_cutoff = json.loads(base64.urlsafe_b64decode(first_token + "=" * (-len(first_token) % 4)))[0]
    second_cutoff = json.loads(base64.urlsafe_b64decode(second_token + "=" * (-len(second_token) % 4)))[0]
    assert first_cutoff == second_cutoff
    assert client.get("/v1/parking/history", params={
        "airport_code": "GMP", "days": 2, "limit": 1, "cursor": first_token,
    }).status_code == 422
    forged = json.loads(base64.urlsafe_b64decode(first_token + "=" * (-len(first_token) % 4)))
    forged[0] = (datetime.fromisoformat(forged[0]) - timedelta(minutes=30)).isoformat()
    forged_token = base64.urlsafe_b64encode(json.dumps(forged).encode()).decode().rstrip("=")
    assert client.get("/v1/parking/history", params={
        "airport_code": "GMP", "limit": 1, "cursor": forged_token,
    }).status_code == 422

    invalid = client.get("/v1/parking/history", params={"limit": 1, "cursor": "invalid"})
    assert invalid.status_code == 422
    assert client.get("/v1/parking/history", params={"limit": 1001}).status_code == 422


def test_parking_history_preserves_oversized_legacy_response_without_truncation(client) -> None:
    observed_at = now_utc() - timedelta(minutes=2)

    async def seed() -> int:
        async with client.app.state.session_factory() as session:
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            lot = await session.scalar(select(ParkingLot).where(ParkingLot.airport_id == airport.id))
            session.add_all([
                ParkingSnapshot(
                    airport_id=airport.id, parking_lot_id=lot.id, source="test_history",
                    observed_at=observed_at - timedelta(seconds=index),
                    collected_at=observed_at, occupied_spaces=10,
                    total_spaces=100, available_spaces=90,
                )
                for index in range(1001)
            ])
            await session.commit()
            return lot.id

    lot_id = asyncio.run(seed())
    legacy = client.get("/v1/parking/history", params={"parking_lot_id": lot_id, "days": 1})
    assert legacy.status_code == 200
    legacy_items = legacy.json()["items"]
    assert len(legacy_items) >= 1001
    observed_times = [datetime.fromisoformat(item["observed_at"].replace("Z", "+00:00"))
                      for item in legacy_items]
    assert observed_times == sorted(observed_times)
    paged = client.get("/v1/parking/history", params={
        "parking_lot_id": lot_id, "days": 1, "limit": 1000,
    })
    assert paged.status_code == 200
    assert len(paged.json()["items"]) == 1000
    assert paged.json()["next_cursor"]


def test_parking_history_accepts_its_own_cursor_when_observation_is_in_future(client) -> None:
    async def seed() -> None:
        async with client.app.state.session_factory() as session:
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            lot = await session.scalar(select(ParkingLot).where(ParkingLot.airport_id == airport.id))
            session.add(ParkingSnapshot(
                airport_id=airport.id, parking_lot_id=lot.id, source="test_future",
                observed_at=now_utc() + timedelta(hours=2), collected_at=now_utc(),
                occupied_spaces=10, total_spaces=100, available_spaces=90,
            ))
            await session.commit()

    asyncio.run(seed())
    first = client.get("/v1/parking/history", params={"airport_code": "GMP", "limit": 1})
    assert first.status_code == 200
    token = first.json()["next_cursor"]
    assert token
    assert client.get("/v1/parking/history", params={
        "airport_code": "GMP", "limit": 1, "cursor": token,
    }).status_code == 200


def test_parking_history_cursor_excludes_late_inserted_older_observation(client) -> None:
    base = now_utc() + timedelta(hours=1)

    async def seed(*, late: bool = False) -> None:
        async with client.app.state.session_factory() as session:
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            lot = await session.scalar(select(ParkingLot).where(ParkingLot.airport_id == airport.id))
            minutes = (150,) if late else (180, 120, 60)
            session.add_all([ParkingSnapshot(
                airport_id=airport.id, parking_lot_id=lot.id, source="test_backfill",
                observed_at=base + timedelta(minutes=minute), collected_at=now_utc(),
                occupied_spaces=10, total_spaces=100, available_spaces=90,
            ) for minute in minutes])
            await session.commit()

    asyncio.run(seed())
    first = client.get("/v1/parking/history", params={"airport_code": "GMP", "limit": 1})
    assert first.status_code == 200
    token = first.json()["next_cursor"]
    assert token and len(token) <= 200
    asyncio.run(seed(late=True))
    second = client.get("/v1/parking/history", params={
        "airport_code": "GMP", "limit": 1, "cursor": token,
    })
    assert second.status_code == 200
    assert datetime.fromisoformat(second.json()["items"][0]["observed_at"].replace("Z", "+00:00")) == (
        base + timedelta(minutes=120)
    )


def test_parking_history_postgres_uses_bounded_lateral_page_query(client) -> None:
    included = next(route for route in client.app.routes if hasattr(route, "original_router"))
    route = next(route for route in included.original_router.routes
                 if route.path == "/parking/history")

    class FakeSession:
        bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        async def scalar(self, _statement):
            return 123

        async def execute(self, statement):
            compiled = str(statement.compile(dialect=postgresql.dialect()))
            assert "LATERAL" in compiled
            assert "history_keys" in compiled
            assert compiled.count("parking_snapshots.id <=") == 2
            assert "LIMIT" in compiled
            return SimpleNamespace(all=lambda: [])

    response = asyncio.run(route.endpoint(SimpleNamespace(headers={}), None, None, 30, 1000, None, FakeSession()))
    assert response.status_code == 200
    assert response.body == b'{"items":[],"next_cursor":null}'


def test_parking_history_postgres_legacy_uses_single_pass_distinct_query(client) -> None:
    included = next(route for route in client.app.routes if hasattr(route, "original_router"))
    route = next(route for route in included.original_router.routes
                 if route.path == "/parking/history")

    streamed = []

    class EmptyResult:
        async def partitions(self, _size):
            return
            yield

        async def close(self):
            return None

    class FakeSession:
        bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))

        async def connection(self):
            return SimpleNamespace(stream=self.stream)

        async def stream(self, statement):
            compiled = str(statement.compile(dialect=postgresql.dialect()))
            assert "DISTINCT ON" in compiled
            assert "LATERAL" not in compiled
            streamed.append(statement)
            return EmptyResult()

    response = asyncio.run(route.endpoint(SimpleNamespace(headers={}), None, None, 30, None, None, FakeSession()))
    assert response.status_code == 200
    assert response.body == b'{"items":[],"next_cursor":null}'
    assert len(streamed) == 1


def test_current_and_analytics(client) -> None:
    current = client.get("/v1/parking/current", params={"airport_code": "GMP"})
    assert current.status_code == 200
    current_payload = current.json()
    assert current_payload["items"]
    assert_is_utc_iso(current_payload["generated_at"])
    assert_is_utc_iso(current_payload["items"][0]["observed_at"])
    assert_is_utc_iso(current_payload["items"][0]["collected_at"])

    hourly = client.get("/v1/parking/analytics/by-hour", params={"airport_code": "GMP"})
    weekday = client.get("/v1/parking/analytics/by-weekday", params={"airport_code": "GMP"})
    weekday_hour = client.get("/v1/parking/analytics/by-weekday-hour", params={"airport_code": "GMP"})
    timeseries = client.get(
        "/v1/parking/analytics/timeseries",
        params={"airport_code": "GMP", "days": 7},
    )
    holiday_summary = client.get(
        "/v1/holidays/summary",
        params={"start_date": "2026-05-01", "end_date": "2026-05-31"},
    )
    holiday_patterns = client.get("/v1/parking/analytics/holiday-patterns", params={"airport_code": "GMP"})
    thresholds = client.get("/v1/parking/analytics/threshold-events", params={"airport_code": "GMP"})
    threshold_insights = client.get(
        "/v1/parking/analytics/threshold-insights",
        params={"airport_code": "GMP", "days": 21, "interval_minutes": 10},
    )
    assert hourly.status_code == 200
    assert weekday.status_code == 200
    assert weekday_hour.status_code == 200
    assert timeseries.status_code == 200
    assert holiday_summary.status_code == 200
    assert holiday_patterns.status_code == 200
    assert thresholds.status_code == 200
    assert threshold_insights.status_code == 200
    assert hourly.json()
    assert weekday.json()
    weekday_hour_payload = weekday_hour.json()
    assert weekday_hour_payload
    assert weekday_hour_payload[0]["hourly_buckets"]
    assert len(weekday_hour_payload[0]["hourly_buckets"]) == 24

    timeseries_payload = timeseries.json()
    assert_is_utc_iso(timeseries_payload["generated_at"])
    assert timeseries_payload["days"] == 7
    assert timeseries_payload["interval_minutes"] == 10
    assert timeseries_payload["future_hours"] == 0
    assert len(timeseries_payload["items"]) in (1008, 1009)
    assert max(point["lot_observations"] for point in timeseries_payload["items"]) >= 1
    assert_is_utc_iso(timeseries_payload["items"][0]["bucket_at"])
    latest_observed_point = next(
        point for point in reversed(timeseries_payload["items"]) if point["lot_observations"] > 0
    )
    latest_at = datetime.fromisoformat(latest_observed_point["bucket_at"].replace("Z", "+00:00"))
    fresh_cutoff = latest_at - timedelta(minutes=timeseries_payload["interval_minutes"])
    fresh_items = [item for item in current_payload["items"]
                   if datetime.fromisoformat(item["observed_at"].replace("Z", "+00:00")) >= fresh_cutoff]
    assert latest_observed_point["lot_observations"] == len(fresh_items)
    assert latest_observed_point["available_spaces"] == sum(item["available_spaces"] for item in fresh_items)
    assert timeseries_payload["items"][-1]["available_spaces"] == sum(
        item["available_spaces"] for item in fresh_items
    )

    holiday_summary_payload = holiday_summary.json()
    assert holiday_summary_payload["status"] == "sample"
    assert "5/5 (화) 어린이날" in holiday_summary_payload["sentence"]
    assert any(item["name"] == "부처님오신 날" for item in holiday_summary_payload["items"])

    holiday_patterns_payload = holiday_patterns.json()
    assert holiday_patterns_payload["items"]
    assert len(holiday_patterns_payload["items"][0]["hourly_buckets"]) == 24
    assert {item["day_type"] for item in holiday_patterns_payload["items"]} & {"saturday", "sunday"}

    threshold_payload = thresholds.json()
    assert threshold_payload
    assert_is_utc_iso(threshold_payload[0]["crossed_at"])

    threshold_insights_payload = threshold_insights.json()
    assert_is_utc_iso(threshold_insights_payload["generated_at"])
    assert threshold_insights_payload["interval_minutes"] == 10
    assert len(threshold_insights_payload["weekday_items"]) == 14
    assert "sample_count" in threshold_insights_payload["weekday_items"][0]


def test_default_time_series_uses_precomputed_cache(client) -> None:
    generated_at = asyncio.run(replace_default_timeseries_cache(client))

    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={"airport_code": "GMP", "days": 7},
    )

    assert response.status_code == 200
    payload = response.json()
    assert datetime.fromisoformat(payload["generated_at"].replace("Z", "+00:00")) == ensure_tz(generated_at, "UTC")
    assert payload["items"] == []


def test_time_series_explicit_date_range_returns_data(client) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    start = today - timedelta(days=2)

    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={"airport_code": "GMP", "start_date": start.isoformat(), "end_date": today.isoformat()},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["start_date"] == start.isoformat()
    assert payload["end_date"] == today.isoformat()
    assert payload["days"] == 3
    assert payload["future_hours"] == 0
    assert payload["items"]
    assert max(point["lot_observations"] for point in payload["items"]) >= 1


def test_time_series_date_range_keeps_ten_minute_default(client) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    response = client.get("/v1/parking/analytics/timeseries", params={
        "airport_code": "GMP", "start_date": (today - timedelta(days=3)).isoformat(),
        "end_date": today.isoformat(),
    })
    assert response.status_code == 200
    assert response.json()["interval_minutes"] == 10
    assert len(response.json()["items"]) == 4 * 24 * 6


def test_time_series_postgres_uses_single_scan_for_high_resolution_range(client) -> None:
    included = next(route for route in client.app.routes if hasattr(route, "original_router"))
    route = next(route for route in included.original_router.routes
                 if route.path == "/parking/analytics/timeseries")

    class FakeSession:
        bind = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
        scalar_calls = 0

        async def scalar(self, _statement):
            self.scalar_calls += 1
            return SimpleNamespace(id=1) if self.scalar_calls == 1 else 1

        async def execute(self, statement, params):
            sql = str(statement)
            assert "date_bin" in sql and "DISTINCT ON" in sql
            assert "CROSS JOIN LATERAL (VALUES" in sql
            assert "LEFT JOIN LATERAL" not in sql
            assert params["bucket_count"] == 90 * 24 * 6
            return SimpleNamespace(mappings=lambda: SimpleNamespace(all=lambda: []))

    response = asyncio.run(route.endpoint(
        "GMP", None, 7, 10, 0, FakeSession(), "2026-07-04", "2026-10-01",
    ))
    assert response.status_code == 200


def test_time_series_explicit_date_range_with_no_data_returns_empty_items(client) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    start = today + timedelta(days=30)
    end = today + timedelta(days=32)

    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={"airport_code": "GMP", "start_date": start.isoformat(), "end_date": end.isoformat()},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["items"] == []


def test_time_series_late_observation_after_last_bucket_keeps_empty_buckets(client) -> None:
    asyncio.run(insert_isolated_snapshot(
        client, airport_code="GMP",
        observed_at=datetime(2026, 1, 1, 14, 59, tzinfo=ZoneInfo("UTC")),
    ))
    response = client.get("/v1/parking/analytics/timeseries", params={
        "airport_code": "GMP", "start_date": "2026-01-01", "end_date": "2026-01-01",
        "interval_minutes": 60,
    })
    assert response.status_code == 200
    assert len(response.json()["items"]) == 24
    assert all(point["lot_observations"] == 0 for point in response.json()["items"])


def test_time_series_date_range_preserves_kst_boundary_and_live_source_priority(client) -> None:
    async def seed() -> None:
        async with client.app.state.session_factory() as session:
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            lots = (await session.scalars(select(ParkingLot).where(
                ParkingLot.airport_id == airport.id,
            ).order_by(ParkingLot.id).limit(2))).all()
            assert len(lots) == 2
            for lot, source, observed_at, available, collected_at in (
                (lots[0], "migration_http", datetime(2026, 1, 1, 15, 0, tzinfo=ZoneInfo("UTC")), 10,
                 datetime(2026, 1, 1, 16, 0, tzinfo=ZoneInfo("UTC"))),
                (lots[0], "kac_parking", datetime(2026, 1, 1, 15, 0, tzinfo=ZoneInfo("UTC")), 80,
                 datetime(2026, 1, 1, 15, 0, tzinfo=ZoneInfo("UTC"))),
                (lots[1], "kac_parking", datetime(2026, 1, 1, 14, 50, tzinfo=ZoneInfo("UTC")), 30,
                 datetime(2026, 1, 1, 14, 50, tzinfo=ZoneInfo("UTC"))),
            ):
                session.add(ParkingSnapshot(
                    airport_id=airport.id, parking_lot_id=lot.id, source=source,
                    observed_at=observed_at, collected_at=collected_at,
                    occupied_spaces=100 - available, total_spaces=100,
                    available_spaces=available,
                ))
            await session.commit()

    asyncio.run(seed())
    response = client.get("/v1/parking/analytics/timeseries", params={
        "airport_code": "GMP", "start_date": "2026-01-01", "end_date": "2026-01-02",
        "interval_minutes": 10,
    })
    assert response.status_code == 200
    points = {datetime.fromisoformat(point["bucket_at"].replace("Z", "+00:00")): point
              for point in response.json()["items"]}
    before = points[datetime(2026, 1, 1, 14, 40, tzinfo=ZoneInfo("UTC"))]
    midnight = points[datetime(2026, 1, 1, 15, 0, tzinfo=ZoneInfo("UTC"))]
    next_bucket = points[datetime(2026, 1, 1, 15, 10, tzinfo=ZoneInfo("UTC"))]
    assert (before["lot_observations"], before["available_spaces"]) == (0, 0)
    assert (midnight["lot_observations"], midnight["available_spaces"]) == (2, 110)
    assert (next_bucket["lot_observations"], next_bucket["available_spaces"]) == (1, 80)

    async def legacy_expected() -> list[dict]:
        async with client.app.state.session_factory() as session:
            airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
            snapshots = (await session.scalars(select(ParkingSnapshot).where(
                ParkingSnapshot.airport_id == airport.id,
                ParkingSnapshot.observed_at >= datetime(2025, 12, 31, 15, 0, tzinfo=ZoneInfo("UTC")),
                ParkingSnapshot.observed_at < datetime(2026, 1, 2, 15, 0, tzinfo=ZoneInfo("UTC")),
            ))).all()
            return build_time_series(
                deduplicate_snapshots(snapshots), days=2, interval_minutes=10,
                tz_name="Asia/Seoul",
                anchor_at=datetime(2026, 1, 2, 23, 50, tzinfo=ZoneInfo("Asia/Seoul")),
            )

    expected = asyncio.run(legacy_expected())
    actual = response.json()["items"]
    assert len(actual) == len(expected)
    for item, legacy in zip(actual, expected, strict=True):
        assert datetime.fromisoformat(item["bucket_at"].replace("Z", "+00:00")) == legacy["bucket_at"]
        for field in ("available_spaces", "occupied_spaces", "total_spaces", "lot_observations"):
            assert item[field] == legacy[field]


def test_time_series_range_keeps_ten_minute_default_at_every_duration(client) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    for span_days in (3, 4, 14, 15, 90):
        start = today - timedelta(days=span_days - 1)
        response = client.get("/v1/parking/analytics/timeseries", params={
            "airport_code": "GMP", "start_date": start.isoformat(), "end_date": today.isoformat(),
        })
        assert response.status_code == 200
        payload = response.json()
        assert payload["interval_minutes"] == 10
        if payload["items"]:
            assert len(payload["items"]) == span_days * 24 * 60 // 10


def test_time_series_rejects_reversed_date_range(client) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={
            "airport_code": "GMP",
            "start_date": today.isoformat(),
            "end_date": (today - timedelta(days=1)).isoformat(),
        },
    )
    assert response.status_code == 400
    assert "end_date" in response.json()["detail"]


def test_time_series_requires_both_dates_together(client) -> None:
    today = datetime.now(ZoneInfo("Asia/Seoul")).date()
    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={"airport_code": "GMP", "start_date": today.isoformat()},
    )
    assert response.status_code == 400
    assert "함께 지정" in response.json()["detail"]


def test_time_series_rejects_range_exceeding_cap(client) -> None:
    end = date(2026, 6, 1)
    start = end - timedelta(days=120)
    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={"airport_code": "GMP", "start_date": start.isoformat(), "end_date": end.isoformat()},
    )
    assert response.status_code == 400
    assert "90일" in response.json()["detail"]


def test_time_series_rejects_unscoped_date_range(client) -> None:
    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={"start_date": "2026-05-01", "end_date": "2026-05-07"},
    )
    assert response.status_code == 400
    assert "airport_code" in response.json()["detail"]


def test_time_series_rejects_invalid_date_format(client) -> None:
    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={"airport_code": "GMP", "start_date": "2026/06/01", "end_date": "2026-06-02"},
    )
    assert response.status_code == 400
    assert "YYYY-MM-DD" in response.json()["detail"]


def test_time_series_range_stays_pinned_to_requested_end_despite_trailing_gap(client) -> None:
    # Isolated far-past date so this test's single snapshot never overlaps the sample
    # fixture's own "last 7 days ending now" data.
    asyncio.run(
        insert_isolated_snapshot(
            client,
            airport_code="GMP",
            observed_at=datetime(2026, 1, 1, 1, 0, tzinfo=ZoneInfo("UTC")),
        )
    )

    response = client.get(
        "/v1/parking/analytics/timeseries",
        params={
            "airport_code": "GMP",
            "start_date": "2026-01-01",
            "end_date": "2026-01-05",
            "interval_minutes": 60,
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["start_date"] == "2026-01-01"
    assert payload["end_date"] == "2026-01-05"
    assert payload["items"]

    first_bucket = datetime.fromisoformat(payload["items"][0]["bucket_at"].replace("Z", "+00:00"))
    last_bucket = datetime.fromisoformat(payload["items"][-1]["bucket_at"].replace("Z", "+00:00"))
    range_start_seoul = datetime(2026, 1, 1, 0, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    range_end_exclusive_seoul = datetime(2026, 1, 6, 0, 0, tzinfo=ZoneInfo("Asia/Seoul"))

    # The window must stay pinned to the *requested* range even though the only real
    # snapshot is on day 1 - not silently shift back to wherever that snapshot happens
    # to be (hostile-review P0: build_time_series previously anchored on the latest
    # *observed* snapshot instead of the requested end_date).
    assert first_bucket >= range_start_seoul
    assert last_bucket < range_end_exclusive_seoul
    # The tail (days 2-5, after the only snapshot) must be honestly reported as
    # no-observation, not fabricated and not silently dropped from the response.
    trailing = [point for point in payload["items"]
                if datetime.fromisoformat(point["bucket_at"].replace("Z", "+00:00"))
                >= datetime(2026, 1, 2, 0, 0, tzinfo=ZoneInfo("Asia/Seoul"))]
    assert trailing
    assert all(point["lot_observations"] == 0 and point["available_spaces"] == 0 for point in trailing)


def test_collector_status_reports_earliest_snapshot(client) -> None:
    response = client.get("/v1/admin/collector-status")
    assert response.status_code == 200
    payload = response.json()
    assert_is_utc_iso(payload["earliest_snapshot_observed_at"])
    assert_is_utc_iso(payload["latest_snapshot_observed_at"])
    assert payload["earliest_snapshot_observed_at"] <= payload["latest_snapshot_observed_at"]


def test_flight_status_returns_sample_markers(client) -> None:
    today = now_utc().astimezone(ZoneInfo("Asia/Seoul")).date().isoformat()
    response = client.get("/v1/flights/status", params={"airport_code": "GMP", "local_date": today})
    assert response.status_code == 200
    payload = response.json()

    assert payload["airport_code"] == "GMP"
    assert payload["local_date"] == today
    assert payload["status"] == "sample"
    assert payload["items"]
    assert {item["direction"] for item in payload["items"]} >= {"departure", "arrival"}
    assert_is_utc_iso(payload["generated_at"])
    assert_is_utc_iso(payload["items"][0]["marker_at"])
    assert payload["items"][0]["flight_number"]
    assert payload["items"][0]["origin_airport"]
    assert payload["items"][0]["destination_airport"]


def test_flight_status_rejects_invalid_local_date(client) -> None:
    response = client.get("/v1/flights/status", params={"airport_code": "GMP", "local_date": "2026/04/25"})
    assert response.status_code == 400
    assert "YYYY-MM-DD" in response.json()["detail"]


def test_flight_status_only_accepts_today_plus_minus_one_day(client) -> None:
    """공항 출도착 export와 같은 창. 임의 날짜가 제공기관 호출·프로세스 캐시를 늘리지 않게 한다."""
    today = now_utc().astimezone(ZoneInfo("Asia/Seoul")).date()
    for offset in (-1, 1):
        day = (today + timedelta(days=offset)).isoformat()
        assert client.get("/v1/flights/status", params={"airport_code": "GMP", "local_date": day}).status_code == 200
    for offset in (-2, 2, -400):
        day = (today + timedelta(days=offset)).isoformat()
        response = client.get("/v1/flights/status", params={"airport_code": "GMP", "local_date": day})
        assert response.status_code == 400
        assert "앞뒤 하루" in response.json()["detail"]


def test_fee_calculation(client) -> None:
    airport = next(item for item in client.get("/v1/airports").json() if item["code"] == "GMP")
    entry = datetime(2026, 4, 24, 9, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    exit_at = entry + timedelta(hours=2)
    response = client.post(
        "/v1/fees/calculate",
        json={
            "airport_code": "GMP",
            "parking_lot_id": airport["parking_lots"][0]["id"],
            "vehicle_size": "small",
            "entry_at": entry.isoformat(),
            "exit_at": exit_at.isoformat(),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["supported"] is True
    assert payload["total_fee"] == 5700


def test_incheon_fee_calculation_is_supported(client) -> None:
    airport = next(item for item in client.get("/v1/airports").json() if item["code"] == "ICN")
    entry = datetime(2026, 4, 24, 9, 0, tzinfo=ZoneInfo("Asia/Seoul"))
    response = client.post(
        "/v1/fees/calculate",
        json={
            "airport_code": "ICN",
            "parking_lot_id": next(lot["id"] for lot in airport["parking_lots"] if "장기" in lot["name"]),
            "vehicle_size": "small",
            "entry_at": entry.isoformat(),
            "exit_at": (entry + timedelta(hours=1)).isoformat(),
        },
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["supported"] is True
    assert payload["total_fee"] == 2000


def test_admin_collect_returns_cooldown_error(tmp_path: Path) -> None:
    with build_client(tmp_path, manual_collect_min_interval_seconds=999999999) as client:
        response = client.post("/v1/admin/collect", headers=ADMIN_HEADERS)
        assert response.status_code == 409
        assert response.json()["detail"]


def test_admin_collect_is_disabled_without_explicit_enablement(tmp_path: Path) -> None:
    with build_client(tmp_path, manual_collect_enabled=False) as client:
        response = client.post("/v1/admin/collect", headers=ADMIN_HEADERS)

    assert response.status_code == 404


def test_admin_restore_requires_a_scheduler_maintenance_window(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_scheduler=True, seed_sample_data=False) as client:
        response = client.post(
            "/v1/admin/backups/restore",
            files={"file": ("restore.dump", b"dump", "application/octet-stream")},
            headers=ADMIN_HEADERS,
        )

    assert response.status_code == 409
    assert "scheduler" in response.json()["detail"]


def test_admin_collect_succeeds_when_cooldown_is_disabled(tmp_path: Path) -> None:
    with build_client(tmp_path, manual_collect_min_interval_seconds=0) as client:
        response = client.post("/v1/admin/collect", headers=ADMIN_HEADERS)
        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] in {"success", "partial_success"}
        assert payload["client_mode"] == "sample"
        assert payload["raw_response_count"] >= 1


def test_admin_collector_status(client) -> None:
    response = client.get("/v1/admin/collector-status")
    assert response.status_code == 200
    payload = response.json()

    assert payload["scheduler_enabled"] is False
    assert payload["collect_interval_seconds"] == 300
    assert payload["manual_collect_enabled"] is True
    assert payload["manual_collect_min_interval_seconds"] == 300
    assert payload["client_mode"] == "sample"
    assert payload["enabled_sources"] == ["kac_parking", "incheon_parking"]
    assert payload["data_go_kr_service_key_configured"] is False
    assert payload["supported_airport_codes"] == ["GMP", "PUS", "CJU"]
    assert_is_utc_iso(payload["latest_snapshot_observed_at"])
    assert_is_utc_iso(payload["latest_snapshot_collected_at"])
    assert isinstance(payload["manual_collect_blocked"], bool)
    if payload["manual_collect_available_at"] is not None:
        assert_is_utc_iso(payload["manual_collect_available_at"])
    assert payload["upstream_rate_limited"] is False
    assert payload["upstream_rate_limited_until"] is None
    assert payload["recent_runs"] == []


def test_collector_status_filters_airport_runs_before_limit(client) -> None:
    """같은 Dagster 실행의 고속도로 수집과 더 늦은 타 원천 실행이 공항 이력을 밀어내지 않는다."""

    async def seed_runs() -> None:
        started = now_utc() - timedelta(minutes=1)
        async with client.app.state.session_factory() as session:
            for trigger in ("manual", "scheduler", "dagster_airport", "forest_dagster_highway"):
                running = trigger == "dagster_airport"
                session.add(CollectionRun(
                    trigger=trigger, started_at=started, finished_at=None if running else started,
                    status="running" if running else "success",
                    orchestrator_run_id="shared" if "dagster" in trigger else None,
                ))
            later = started + timedelta(seconds=30)
            for trigger in (
                "dagster_public_parking", "dagster_kric_timetable", "dagster_rail",
                "dagsterXairport", "dagster_airport_extra", "dagster_ferry_timetable",
            ):
                session.add(CollectionRun(trigger=trigger, started_at=later, finished_at=later, status="success"))
            await session.commit()

    client.portal.call(seed_runs)
    status = client.get("/v1/admin/collector-status").raise_for_status().json()
    assert status["latest_snapshot_observed_at"] is not None
    assert status["last_run"]["trigger"] == "dagster_airport"
    assert status["last_run"]["status"] == "running"
    assert status["last_run"]["raw_response_count"] == 0
    assert status["last_run"] == status["recent_runs"][0]
    assert [row["trigger"] for row in status["recent_runs"]] == ["dagster_airport", "scheduler", "manual"]
    bootstrap = client.get("/v1/dashboard/bootstrap").raise_for_status().json()
    assert bootstrap["collector"]["recent_runs"] == status["recent_runs"]
    forest = client.get("/v1/forest/collector-status").raise_for_status().json()
    assert forest["last_run"]["trigger"] == "forest_dagster_highway"


def test_collector_status_without_airport_runs(tmp_path: Path) -> None:
    with build_client(tmp_path, seed_sample_data=False) as client:
        asyncio.run(insert_collection_run(
            client, status="success", trigger="dagster_ferry_timetable", error_message=None,
        ))
        status = client.get("/v1/admin/collector-status").raise_for_status().json()
        assert status["last_run"] is None
        assert status["recent_runs"] == []


def test_admin_collector_status_reports_upstream_rate_limit(tmp_path: Path) -> None:
    with build_client(
        tmp_path,
        data_go_kr_service_key="test-key",
        use_sample_client_when_no_key=False,
        seed_sample_data=False,
    ) as client:
        asyncio.run(
            insert_collection_run(
                client,
                status="failed",
                trigger="scheduler",
                error_message="kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.",
            )
        )

        response = client.get("/v1/admin/collector-status")
        assert response.status_code == 200
        payload = response.json()
        assert payload["upstream_rate_limited"] is True
        assert_is_utc_iso(payload["upstream_rate_limited_until"])


def test_public_collector_status_hides_raw_run_errors(tmp_path: Path) -> None:
    """공개 collector-status·대시보드는 예외 원문(URL·키·SQL) 대신 오류 코드만 보인다."""
    leaked = (
        "HTTPStatusError: Client error '401' for url "
        "'https://apis.data.go.kr/B551177/parking?serviceKey=SECRET-KEY-123' "
        "[SQL: SELECT * FROM collection_runs WHERE id = 7]"
    )
    with build_client(tmp_path, seed_sample_data=False) as client:
        asyncio.run(insert_collection_run(client, status="failed", trigger="scheduler", error_message=leaked))
        asyncio.run(
            insert_collection_run(
                client,
                status="failed",
                trigger="scheduler",
                error_message="kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.",
            )
        )
        asyncio.run(insert_collection_run(client, status="success", trigger="scheduler", error_message=None))
        status = client.get("/v1/admin/collector-status")
        bootstrap = client.get("/v1/dashboard/bootstrap")

    assert status.status_code == 200
    assert bootstrap.status_code == 200
    for body in (status.text, bootstrap.text):
        for fragment in ("SECRET-KEY-123", "apis.data.go.kr", "SELECT", "LIMITED NUMBER", "HTTPStatusError"):
            assert fragment not in body
    errors = sorted(run["error_message"] for run in status.json()["recent_runs"] if run["error_message"])
    assert errors == ["collection_failed", "upstream_rate_limited"]
    assert bootstrap.json()["collector"]["recent_runs"] == status.json()["recent_runs"]


def test_admin_collect_returns_upstream_rate_limit_error(tmp_path: Path) -> None:
    with build_client(
        tmp_path,
        data_go_kr_service_key="test-key",
        use_sample_client_when_no_key=False,
        seed_sample_data=False,
        enable_incheon_collection=False,
        enable_incheon_fee_collection=False,
    ) as client:
        asyncio.run(
            insert_collection_run(
                client,
                status="failed",
                trigger="scheduler",
                error_message="kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.",
            )
        )

        response = client.post("/v1/admin/collect", headers=ADMIN_HEADERS)
        assert response.status_code == 429
        assert "공공데이터 API 요청 한도" in response.json()["detail"]


def test_admin_collect_continues_incheon_when_kac_rate_limited(tmp_path: Path) -> None:
    with build_client(
        tmp_path,
        seed_sample_data=False,
        enable_incheon_collection=True,
        enable_incheon_fee_collection=False,
    ) as client:
        service = client.app.state.collection_service
        blocked_state = type(
            "State",
            (),
            {
                "is_blocked": True,
                "blocked_until": now_utc() + timedelta(hours=1),
                "source": "kac_parking",
                "error_message": "kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.",
            },
        )()

        with patch.object(
            service,
            "get_upstream_rate_limit_state",
            new=AsyncMock(return_value=blocked_state),
        ):
            response = client.post("/v1/admin/collect", headers=ADMIN_HEADERS)

        assert response.status_code == 200
        payload = response.json()
        assert payload["status"] == "partial_success"
        assert payload["raw_response_count"] == 1
        assert payload["snapshot_count"] >= 1
        assert "LIMITED NUMBER OF SERVICE REQUESTS" in payload["errors"][0]


def test_admin_collector_status_does_not_extend_rate_limit_from_skipped_runs(tmp_path: Path) -> None:
    with build_client(
        tmp_path,
        data_go_kr_service_key="test-key",
        use_sample_client_when_no_key=False,
        seed_sample_data=False,
    ) as client:
        expired_failed_at = now_utc() - timedelta(days=2)
        recent_skipped_at = now_utc() - timedelta(minutes=5)
        asyncio.run(
            insert_collection_run(
                client,
                status="failed",
                trigger="scheduler",
                error_message="kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.",
                started_at=expired_failed_at,
            )
        )
        asyncio.run(
            insert_collection_run(
                client,
                status="skipped",
                trigger="scheduler",
                error_message=(
                    "kac_parking upstream rate limit active until 2099-01-01T00:05:00Z: "
                    "kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR."
                ),
                started_at=recent_skipped_at,
            )
        )

        response = client.get("/v1/admin/collector-status")
        assert response.status_code == 200
        payload = response.json()
        assert payload["upstream_rate_limited"] is False
        assert payload["upstream_rate_limited_until"] is None


def test_admin_collect_raises_429_when_collection_fails_due_to_rate_limit(tmp_path: Path) -> None:
    with build_client(
        tmp_path,
        data_go_kr_service_key="test-key",
        use_sample_client_when_no_key=False,
        seed_sample_data=False,
    ) as client:
        service = client.app.state.collection_service
        unblocked_state = type(
            "State",
            (),
            {
                "is_blocked": False,
                "blocked_until": None,
            },
        )()
        blocked_state = type(
            "State",
            (),
            {
                "is_blocked": True,
                "blocked_until": now_utc() + timedelta(hours=1),
            },
        )()
        with patch.object(
            service,
            "collect",
            new=AsyncMock(
                return_value={
                    "collection_run_id": 1,
                    "status": "failed",
                    "client_mode": "live",
                    "raw_response_count": 1,
                    "snapshot_count": 0,
                    "fee_rule_count": 0,
                    "errors": ["kac_parking API error 99: LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR."],
                }
            ),
        ), patch.object(
            service,
            "get_upstream_rate_limit_state",
            new=AsyncMock(side_effect=[unblocked_state, blocked_state]),
        ):
            response = client.post("/v1/admin/collect", headers=ADMIN_HEADERS)

        assert response.status_code == 429
        assert "공공데이터 API 요청 한도" in response.json()["detail"]
