from __future__ import annotations

import asyncio
from datetime import timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.main import create_app
from app.services.forest_collection import upsert_latest_fuel_prices
from app.models import FuelPriceSnapshot, FuelStation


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
    assert payload["seeded"] is False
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
            await session.flush()
            await upsert_latest_fuel_prices(session)
            await session.commit()
    asyncio.run(seed())

    response = client.get("/v1/forest/features/places")
    assert response.status_code == 200
    payload = response.json()
    by_kind = {item["kind"]: item for item in payload["items"]}
    assert payload["total"] == 1
    assert payload["truncated"] is False
    multi_sources = client.get("/v1/forest/features/places", params={"sources": "opinet,absent", "product_codes": "B027,D047"}).json()
    assert multi_sources["total"] == 1
    longest_sources = ",".join(f"{index:02d}" + "a" * 78 for index in range(10))
    assert len(longest_sources) == 809
    boundary = client.get("/v1/forest/features/places", params={"sources": longest_sources})
    assert boundary.status_code == 200
    assert boundary.json()["total"] == 0
    assert {item["kind"] for item in multi_sources["items"]} == {"fuel_station"}
    assert by_kind["fuel_station"]["latest_price"] == 1700
    assert by_kind["fuel_station"]["prices"][0]["product_code"] == "B027"
    assert {row["product_code"]: row["price"] for row in by_kind["fuel_station"]["prices"]} == {"B027": 1700, "D047": 1600}
    bounded = client.get("/v1/forest/features/places?kind=fuel_station&min_longitude=127.0&min_latitude=37.4&max_longitude=127.15&max_latitude=37.55")
    assert bounded.status_code == 200
    assert bounded.json()["total"] == 1
    clustered = client.get("/v1/forest/features/places", params={
        "kinds": "fuel_station", "zoom": 7, "include_sources": "false",
        "min_longitude": 124, "min_latitude": 32, "max_longitude": 132, "max_latitude": 39,
    })
    assert clustered.status_code == 200
    cluster_payload = clustered.json()
    assert cluster_payload["clustered"] is True
    assert cluster_payload["items"] == []
    assert cluster_payload["kind_totals"] == {"fuel_station": 1}
    assert cluster_payload["clusters"] == []
    # 원본만 저장한 legacy source를 미발행 지역 통계로 즉석 집계하지 않는다.
    # 공개 세대 요약의 값·발행 시점은 test_fuel_regions에서 별도로 검산한다.
    assert cluster_payload["fuel_regions"] == []
    unlocated_cluster_payload = client.get("/v1/forest/features/places", params={
        "kinds": "fuel_station", "zoom": 7, "include_unlocated": "true",
        "min_longitude": 124, "min_latitude": 32, "max_longitude": 132, "max_latitude": 39,
    }).json()
    assert unlocated_cluster_payload["clustered"] is True
    assert unlocated_cluster_payload["items"] == []
    detailed = client.get("/v1/forest/features/places", params={
        "kinds": "fuel_station", "zoom": 12,
        "min_longitude": 124, "min_latitude": 32, "max_longitude": 132, "max_latitude": 39,
    }).json()
    assert detailed["clustered"] is False
    assert {item["kind"] for item in detailed["items"]} == {"fuel_station"}
    assert client.get("/v1/forest/features/places?kinds=fuel_station&kind=fuel_station").status_code == 422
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
    for removed in ("rail_station", "ferry_port", "bus_terminal"):
        assert client.get("/v1/forest/features/places", params={"kind": removed}).status_code == 422


def test_forest_place_invalid_saved_coordinates_remain_searchable(client) -> None:
    async def seed() -> None:
        now = now_utc()
        async with client.app.state.session_factory() as session:
            session.add(FuelStation(
                source="opinet", identity_key="invalid-coordinate", name="용유주유소",
                query_level="sigungu", source_kinds=[], longitude=37.424805, latitude=126.423637,
                sido_value="28", sido_name="인천", sigungu_value="110", sigungu_name="중구",
                first_seen_at=now, last_seen_at=now,
            ))
            await session.commit()
    asyncio.run(seed())
    located = client.get("/v1/forest/features/places?kind=fuel_station").json()
    assert located["total"] == 0 and located["items"] == []
    unlocated = client.get("/v1/forest/features/places?kind=fuel_station&include_unlocated=true&query=용유").json()
    assert unlocated["total"] == 1
    assert unlocated["items"][0]["name"] == "용유주유소"
    assert unlocated["items"][0]["longitude"] is None
    assert unlocated["items"][0]["latitude"] is None
    async def verify_raw() -> None:
        async with client.app.state.session_factory() as session:
            row = await session.scalar(select(FuelStation).where(FuelStation.identity_key == "invalid-coordinate"))
            assert row.latitude == 126.423637
            assert row.longitude == 37.424805
    asyncio.run(verify_raw())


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


def test_admin_restore_requires_a_scheduler_maintenance_window(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_scheduler=True) as client:
        response = client.post(
            "/v1/admin/backups/restore",
            files={"file": ("restore.dump", b"dump", "application/octet-stream")},
            headers=ADMIN_HEADERS,
        )

    assert response.status_code == 409
    assert "scheduler" in response.json()["detail"]
