from __future__ import annotations

import asyncio
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.main import create_app
from app.services.forest_collection import upsert_latest_fuel_prices
from datagokr.exceptions import ApiErrorResponse
from kric import KricRateLimitError
from app.models import BusTerminalReference, FerryPort, FerryTimetableSnapshot, FuelPriceSnapshot, FuelStation, RailStationReference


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
            "enable_scheduler": False,
            "data_go_kr_service_key": None,
            "use_sample_client_when_no_key": True,
            "airport_codes_csv": "GMP,PUS,CJU",
            "cors_origins_csv": "http://localhost:3000",
            **overrides,
        }
    )
    app = create_app(settings)
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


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
    restore_responses = schema["paths"]["/v1/admin/backups/restore"]["post"]["responses"]
    for code in ("400", "404", "409", "503"):
        assert restore_responses[code]["content"]["application/problem+json"]["schema"] == {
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
    with build_client(tmp_path, trusted_hosts_csv="allowed.local") as client:
        rejected = client.get("/health", headers={"host": "unexpected.local"})
        accepted = client.get("/health", headers={"host": "allowed.local"})

    assert rejected.status_code == 400
    assert accepted.status_code == 200


def test_airports(client) -> None:
    response = client.get("/v1/airports")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload) >= 4

    airports = {airport["code"]: airport for airport in payload}
    assert airports["GMP"] == {"code": "GMP", "name_ko": airports["GMP"]["name_ko"],
                               "name_en": airports["GMP"]["name_en"], "source": "kac"}
    assert airports["ICN"]["source"] == "incheon"
    assert all(airport["name_ko"] for airport in payload)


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


def test_admin_restore_requires_a_scheduler_maintenance_window(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_scheduler=True) as client:
        response = client.post(
            "/v1/admin/backups/restore",
            files={"file": ("restore.dump", b"dump", "application/octet-stream")},
            headers=ADMIN_HEADERS,
        )

    assert response.status_code == 409
    assert "scheduler" in response.json()["detail"]

