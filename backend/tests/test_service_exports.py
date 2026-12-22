"""내부 서비스 export `/v1/service/exports/*`와 휴게소 수집 (ADR-013)."""

from __future__ import annotations

import asyncio
import re
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc
from app.dagster.definitions import definitions
from app.main import create_app
from app.models import FuelPriceSnapshot, FuelStation, ForestCollectionState
from app.services.rest_area_collection import (
    REST_AREA_FUEL_SOURCE,
    REST_AREA_SOURCE,
    EmptyRestAreaCollectionError,
    RestAreaCollectionService,
    rest_area_identity,
)
from app.services.forest_collection import (
    INCIDENT_SOURCE,
    OPINET_SOURCE,
    HighwayPayload,
    upsert_latest_fuel_prices,
)
from fastapi.testclient import TestClient
from krex import Incident, RestArea, RestAreaFuelPrice
from sqlalchemy import select

TOKEN = "s" * 40
HEADERS = {"X-Kor-Travel-Forest-Service-Token": TOKEN}
REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
# Docker 회귀 이미지(`/app/tests`)는 gateway template을 `compose-contract/deploy/`에만 싣는다.
_GATEWAY_ROOT = _BACKEND_ROOT / "compose-contract" if (_BACKEND_ROOT / "compose-contract" / "deploy").is_dir() else REPO_ROOT


LOOPBACK_CLIENT = ("127.0.0.1", 50123)


@pytest.fixture
def export_client(test_settings: Settings):
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,pr-api.example.test,127.0.0.1"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        yield client


def _run(client: TestClient, action):
    async def wrapper():
        async with client.app.state.session_factory() as session:
            result = await action(session)
            await session.commit()
            return result
    return asyncio.run(wrapper())


async def _set_state(session, source: str, **values) -> None:
    state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == source))
    if state is None:
        state = ForestCollectionState(source=source, updated_at=now_utc())
        session.add(state)
    for key, value in values.items():
        setattr(state, key, value)


@pytest.mark.parametrize("path", [
    "/v1/service/forest/airports",
    "/v1/service/exports/mobility/shelters",
    "/v1/service/exports/fuel-stations",
    "/v1/service/exports/rest-areas",
    "/v1/service/exports/rest-area-fuel-prices",
    "/v1/service/exports/highway-incidents/active",
    "/v1/service/exports/airports",
])
def test_exports_hide_without_token_or_from_a_remote_peer(test_settings: Settings, path: str) -> None:
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1,localhost"
    app = create_app(test_settings)
    with TestClient(app, client=LOOPBACK_CLIENT) as local:
        assert local.get(path).status_code == 404
        assert local.get(path, headers={"X-Kor-Travel-Forest-Service-Token": "x" * 40}).status_code == 404
        # 같은 토큰이라도 loopback 밖 peer는 닫힌다 — Host 헤더를 loopback으로 꾸며도 마찬가지다
        # (`curl -H 'Host: 127.0.0.1' http://192.168.1.14:14001/...`).
        assert local.get(path, headers=HEADERS).status_code in {200, 503}
    with TestClient(app, client=("192.168.1.50", 40000)) as remote:
        assert remote.get(path, headers=HEADERS).status_code == 404
        assert remote.get(path, headers={**HEADERS, "Host": "127.0.0.1"}).status_code == 404
        assert remote.get(path, headers={**HEADERS, "Host": "localhost"}).status_code == 404
    with TestClient(app, client=("::ffff:192.168.1.50", 40000)) as mapped:
        assert mapped.get(path, headers={**HEADERS, "Host": "127.0.0.1"}).status_code == 404
    with TestClient(app, client=("::ffff:127.0.0.1", 40000)) as mapped_loopback:
        assert mapped_loopback.get(path, headers=HEADERS).status_code in {200, 503}
    # Starlette TestClient 기본 peer("testclient")처럼 IP가 아닌 값도 닫힌다.
    with TestClient(app) as unknown:
        assert unknown.get(path, headers=HEADERS).status_code == 404


def test_allowed_clients_widen_only_by_cidr(test_settings: Settings) -> None:
    """standalone 개발(Map이 docker bridge에서 host.docker.internal로 접속)은 대역을 명시해 연다."""
    test_settings.forest_service_export_token = TOKEN
    test_settings.service_export_allowed_clients_csv = "127.0.0.1/32,172.16.0.0/12"
    app = create_app(test_settings)
    with TestClient(app, client=("172.18.0.5", 40000)) as bridge:
        assert bridge.get("/v1/service/exports/airports", headers=HEADERS).status_code == 200
    with TestClient(app, client=("192.168.1.50", 40000)) as lan:
        assert lan.get("/v1/service/exports/airports", headers=HEADERS).status_code == 404
    with pytest.raises(ValueError, match="SERVICE_EXPORT_ALLOWED_CLIENTS_CSV"):
        Settings(service_export_allowed_clients_csv="127.0.0.1,not-a-network")


def test_exports_stay_closed_when_the_token_is_short(test_settings: Settings) -> None:
    test_settings.forest_service_export_token = "short"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        response = client.get("/v1/service/exports/airports",
                              headers={"X-Kor-Travel-Forest-Service-Token": "short"})
    assert response.status_code == 404


def test_public_proxy_never_forwards_service_exports() -> None:
    public = REPO_ROOT / "packages/kor-travel-forest-admin/frontend/app/api/public/forest"
    if not public.is_dir():
        pytest.skip("Docker 회귀 이미지에는 공개 화면의 route 파일이 없다 — 저장소 checkout(CI)에서 검사한다")
    routes = [path for path in public.rglob("route.ts")]
    assert routes
    proxy = "\n".join(path.read_text(encoding="utf-8") for path in routes)
    assert "service/" not in proxy and '"service' not in proxy


def test_gateway_requires_consumer_allowlist_for_service_exports() -> None:
    gateway = (_GATEWAY_ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text(encoding="utf-8")
    # 운영 소비자 전용 경로만 예외이며, 공개 프록시는 계속 service 경로를 전달하지 않는다.
    locations = re.findall(r"^    location (.+?) \{", gateway, re.MULTILINE)
    assert locations[0] == "= /health"
    # 공개 장소 조회는 limit 상한을 고정하는 정확 일치 location이 정규식보다 먼저 선택된다.
    assert locations[1] == "= /v1/forest/features/places"
    assert locations[2].startswith("~ ^/v1/forest/")
    assert locations[2].endswith("$")
    # 장기 유가 추이는 동시 상한이 있는 정확 일치 location과 그 거절 전용 named location이다.
    assert locations[3:5] == ["= /v1/forest/fuel/statistics/history", "@forest_fuel_history_busy"]
    assert locations[5] == "~ ^/v1/forest/rail/general/(catalog|stations|timetable|guide)$"
    # @forest_export_busy는 export limit_conn 거절 전용 named location(외부 URI로 선택되지 않는다).
    assert locations[6:] == [
        "^~ /v1/service/exports/", "@forest_export_busy", "^~ /v1/service/forest/", "= /mcp", "= /v1/ops/live", "/",
    ]
    export = gateway.split("    location ^~ /v1/service/exports/ {", 1)[1].split("\n    }", 1)[0]
    assert "include /etc/nginx/forest-export-allow.conf;" in export
    assert "limit_except GET { deny all; }" in export
    assert 'proxy_set_header X-Forwarded-For "";' in export
    assert "allow all;" not in export
    state = gateway.split("    location ^~ /v1/service/forest/ {", 1)[1].split("\n    }", 1)[0]
    assert "include /etc/nginx/forest-export-allow.conf;" in state
    assert "allow all;" not in state and 'proxy_set_header X-Forwarded-For "";' in state
    assert "map_hash_bucket_size 128;" in gateway
    assert "if ($forest_state_allowed = 0) { return 405; }" in state
    assert "client_max_body_size 16k;" in state and "limit_conn forest_export_detail 8;" in state
    assert re.findall(r"POST:/v1/service/forest/([^ ]+) 1;", gateway) == [
        "fuel-stations/near-batch", "highway-incidents/near-batch"]
    mcp = gateway.split("    location = /mcp {", 1)[1].split("\n    }", 1)[0]
    assert "include /etc/nginx/forest-mcp-allow.conf;" in mcp
    assert "limit_except GET POST { deny all; }" in mcp
    assert 'proxy_set_header X-Forwarded-For "";' in mcp
    assert 'proxy_set_header Host 127.0.0.1;' in mcp
    assert "proxy_buffering off;" in mcp and "proxy_cache off;" in mcp
    assert "location / { return 404; }" in gateway


def test_fuel_station_export_pages_stable_ids_with_latest_prices(export_client: TestClient) -> None:
    async def seed(session) -> None:
        now = now_utc()
        for index, station_id in enumerate(["A0000001", "A0000002", None]):
            station = FuelStation(
                source=OPINET_SOURCE, identity_key=f"station:{station_id or index}", source_station_id=station_id,
                name=f"주유소{index}", query_level="sigungu", sido_value="11", sido_name="서울",
                sigungu_value="110", sigungu_name="종로", source_kinds=["station"], latitude=37.5,
                longitude=127.0, first_seen_at=now, last_seen_at=now, raw_item_json={"UNI_ID": station_id},
            )
            session.add(station)
            await session.flush()
            session.add(FuelPriceSnapshot(fuel_station_id=station.id, source=OPINET_SOURCE, product_code="B027",
                                          price=1700 + index, observed_at=now, collected_at=now))
        await session.flush()
        await upsert_latest_fuel_prices(session)
        await _set_state(session, OPINET_SOURCE, last_success_at=now)

    _run(export_client, seed)
    first = export_client.get("/v1/service/exports/fuel-stations", params={"limit": 1}, headers=HEADERS).json()
    assert first["has_more"] is True and first["collection"]["stale"] is False
    assert [item["natural_key"] for item in first["items"]] == ["A0000001"]
    assert first["items"][0]["prices"][0] == {**first["items"][0]["prices"][0], "product_code": "B027", "price": 1700.0}
    assert first["items"][0]["raw"] == {"UNI_ID": "A0000001"}
    second = export_client.get("/v1/service/exports/fuel-stations",
                               params={"limit": 1, "cursor": first["next_cursor"]}, headers=HEADERS).json()
    # 안정 ID가 없는 행(fallback identity)은 자연키가 될 수 없어 내보내지 않는다.
    assert [item["natural_key"] for item in second["items"]] == ["A0000002"]
    assert second["has_more"] is False and second["next_cursor"] is None
    bad = export_client.get("/v1/service/exports/fuel-stations", params={"cursor": "abc"}, headers=HEADERS)
    assert bad.status_code == 422


@pytest.mark.parametrize(("state", "code"), [
    (None, "EXPORT_NO_HISTORY"),
    ({"last_success_at": None}, "EXPORT_NO_HISTORY"),
    ({"last_success_at": None, "last_error": "collection_failed"}, "EXPORT_NO_HISTORY"),
    ({"last_success_at_age": timedelta(hours=27, minutes=31)}, "EXPORT_SOURCE_NOT_CURRENT"),
    ({"last_success_at_age": timedelta(hours=27, minutes=31), "last_error": "collection_failed"},
     "EXPORT_SOURCE_NOT_CURRENT"),
])
def test_fuel_station_export_refuses_without_a_current_collection(export_client: TestClient, state, code) -> None:
    """이력 없음·마지막 성공이 유예(24시간 + 유가 수집 상한 3.5시간) 초과면 503 — 빈·낡은 집합을 현재로 주지
    않는다(ADR-013). 사유는 가산 `code`와 `Retry-After`로 가른다(ADR-013 개정 2026-11-24)."""
    async def seed(session) -> None:
        if state is None:
            return
        values = dict(state)
        age = values.pop("last_success_at_age", timedelta(0))
        values.setdefault("last_success_at", now_utc() - age)
        await _set_state(session, OPINET_SOURCE, **values)

    _run(export_client, seed)
    response = export_client.get("/v1/service/exports/fuel-stations", headers=HEADERS)
    assert response.status_code == 503
    body = response.json()
    assert body["code"] == code
    assert body["detail"] == f"{OPINET_SOURCE} 수집이 최근에 성공하지 않았습니다."
    # 다음 예정을 모르는 상태라 기본값이다(이력 없음 3600초, stale 1800초).
    assert response.headers["retry-after"] == ("3600" if code == "EXPORT_NO_HISTORY" else "1800")


async def _seed_fuel_station(session, *, seen_at) -> None:
    station = FuelStation(
        source=OPINET_SOURCE, identity_key="station:A0000001", source_station_id="A0000001",
        name="주유소", query_level="sigungu", sido_value="11", sido_name="서울", sigungu_value="110",
        sigungu_name="종로", source_kinds=["station"], latitude=37.5, longitude=127.0,
        first_seen_at=seen_at, last_seen_at=seen_at, raw_item_json={"UNI_ID": "A0000001"},
    )
    session.add(station)
    await session.flush()
    session.add(FuelPriceSnapshot(fuel_station_id=station.id, source=OPINET_SOURCE, product_code="B027",
                                  price=1700, observed_at=seen_at, collected_at=seen_at))
    await session.flush()
    await upsert_latest_fuel_prices(session)


@pytest.mark.parametrize("age", [timedelta(hours=1), timedelta(hours=23, minutes=50)])
def test_fuel_station_export_keeps_serving_the_last_success_after_a_failed_attempt(
    export_client: TestClient, age: timedelta,
) -> None:
    """2026-10-23 소유자 결정: 마지막 성공이 24시간 안이면 그 뒤 시도가 실패해도 마지막 성공 수집의 집합을
    200으로 낸다(옛 계약은 실패 즉시 503 → 다음 시도까지 약 32시간 공백). 실패 사실은 `last_attempt_failed`로
    알리고, Map이 다시 확인하는 `failed`·`stale`은 false다."""
    success_at = now_utc() - age

    async def seed(session) -> None:
        await _seed_fuel_station(session, seen_at=success_at)
        await _set_state(session, OPINET_SOURCE, last_success_at=success_at,
                         last_error="TimeoutError: fuel browser collection timed out")

    _run(export_client, seed)
    response = export_client.get("/v1/service/exports/fuel-stations", headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    assert [item["natural_key"] for item in body["items"]] == ["A0000001"]
    assert body["items"][0]["prices"][0]["price"] == 1700.0
    assert body["collection"] == {
        "source": OPINET_SOURCE, "last_success_at": body["collection"]["last_success_at"],
        "failed": False, "stale": False, "last_attempt_failed": True,
    }
    assert body["collection"]["last_success_at"] is not None
    # 오류 문구는 내보내지 않는다.
    assert "TimeoutError" not in response.text

    # 성공하면 실패 표시는 걷힌다.
    _run(export_client, lambda session: _set_state(session, OPINET_SOURCE, last_error=None))
    assert export_client.get("/v1/service/exports/fuel-stations",
                             headers=HEADERS).json()["collection"]["last_attempt_failed"] is False


class _TimingOutFuelProvider:
    mode = "fixture"
    enabled_sources = (OPINET_SOURCE,)

    async def collect_highway(self, *, sources=()) -> HighwayPayload:
        return HighwayPayload(traffic=None, incidents=None)

    async def collect_fuel(self):
        raise TimeoutError()

    def next_fuel_interval(self) -> timedelta:
        return timedelta(hours=8)

    async def aclose(self) -> None:
        return None


def test_fuel_station_export_grace_follows_a_real_failed_collection(export_client: TestClient) -> None:
    """수집 서비스 경로 회귀: 성공 → 시간 초과 실패 뒤에도 export는 마지막 성공 집합을 200으로 낸다."""
    service = export_client.app.state.forest_collection_service
    success_at = now_utc() - timedelta(hours=9)

    async def seed(session) -> None:
        await _seed_fuel_station(session, seen_at=success_at)
        await _set_state(session, OPINET_SOURCE, last_success_at=success_at, last_error=None, next_due_at=None)

    _run(export_client, seed)
    service.provider = _TimingOutFuelProvider()
    result = _run(export_client, lambda session: service.collect(session, scope="fuel", trigger="export_test"))
    assert result["status"] == "failed"

    async def opinet_error(session):
        state = await session.scalar(select(ForestCollectionState).where(
            ForestCollectionState.source == OPINET_SOURCE))
        return state.last_error
    assert _run(export_client, opinet_error)  # 실패는 상태에 남는다
    body = export_client.get("/v1/service/exports/fuel-stations", headers=HEADERS).json()
    assert [item["natural_key"] for item in body["items"]] == ["A0000001"]
    assert body["collection"]["last_attempt_failed"] is True
    assert body["collection"]["failed"] is False and body["collection"]["stale"] is False

    # 24시간을 넘어도 유가 수집 한 번의 상한(3.5시간)까지는 마지막 성공 집합을 낸다(감사 G1-F4(a)).
    _run(export_client, lambda session: _set_state(
        session, OPINET_SOURCE, last_success_at=now_utc() - timedelta(hours=24, minutes=1)))
    assert export_client.get("/v1/service/exports/fuel-stations", headers=HEADERS).status_code == 200
    # 유예(27.5시간)를 넘으면 예전처럼 503이다.
    _run(export_client, lambda session: _set_state(
        session, OPINET_SOURCE, last_success_at=now_utc() - timedelta(hours=27, minutes=31)))
    assert export_client.get("/v1/service/exports/fuel-stations", headers=HEADERS).status_code == 503


def test_fuel_export_grace_is_not_polluted_by_a_store_that_failed_after_writing(export_client: TestClient) -> None:
    """가장 위험한 경로: provider는 새 주유소를 담은 스냅샷을 돌려주고, 저장이 행을 쓴 **뒤** 두 번 실패한다.

    유예 구간의 200은 마지막 성공 집합 그대로여야 한다 — 새 주유소는 없고, 기존 주유소의 `last_seen_at`과
    가격도 옮겨지지 않는다(저장 transaction rollback).
    """
    from test_forest_collection import FakeForestProvider

    service = export_client.app.state.forest_collection_service
    success_at = now_utc() - timedelta(hours=9)

    async def seed(session) -> None:
        await _seed_fuel_station(session, seen_at=success_at)
        await _set_state(session, OPINET_SOURCE, last_success_at=success_at, last_error=None, next_due_at=None)

    _run(export_client, seed)
    service.provider = FakeForestProvider()  # 새 주유소 "S-1"(1700.5원)을 돌려준다
    original_store = service._store_fuel_snapshot

    async def store_then_fail(*args):
        await original_store(*args)  # 행을 실제로 쓴 뒤
        raise ValueError("deterministic store failure after upsert")

    service._store_fuel_snapshot = store_then_fail
    result = _run(export_client, lambda session: service.collect(session, scope="fuel", trigger="export_test"))
    assert result["status"] == "failed"

    async def stations(session):
        rows = (await session.scalars(select(FuelStation).where(FuelStation.source == OPINET_SOURCE))).all()
        return {row.source_station_id: row.last_seen_at for row in rows}
    stored = _run(export_client, stations)
    assert set(stored) == {"A0000001"}
    body = export_client.get("/v1/service/exports/fuel-stations", headers=HEADERS).json()
    assert [item["natural_key"] for item in body["items"]] == ["A0000001"]
    assert body["items"][0]["prices"][0]["price"] == 1700.0
    assert body["items"][0]["last_seen_at"] == body["collection"]["last_success_at"]
    assert body["collection"]["last_attempt_failed"] is True and body["collection"]["failed"] is False


def test_rest_area_export_refuses_once_the_reference_is_older_than_three_days(export_client: TestClient) -> None:
    _run(export_client, lambda session: _set_state(
        session, REST_AREA_SOURCE, last_success_at=now_utc() - timedelta(days=3, minutes=1)))
    assert export_client.get("/v1/service/exports/rest-areas", headers=HEADERS).status_code == 503
    _run(export_client, lambda session: _set_state(session, REST_AREA_SOURCE, last_success_at=now_utc()))
    ok = export_client.get("/v1/service/exports/rest-areas", headers=HEADERS)
    assert ok.status_code == 200 and ok.json()["collection"]["stale"] is False


def _rest_area(name: str, *, lat: float = 36.9) -> RestArea:
    return RestArea(name=name, route_name="서해안고속도로", direction="목포방향", lat=lat, lon=126.8,
                    has_gas_station=True, has_lpg_station=False, has_ev_charger=True, phone_number="031-000-0000",
                    reference_date=date(2026, 9, 1), raw={"restAreaNm": name})


def _fuel(code: str, gasoline: int) -> RestAreaFuelPrice:
    return RestAreaFuelPrice(route_code="0150", service_area_code=code, route_name="서해안선", direction="목포",
                             oil_company="SK", has_lpg=False, service_area_name="행담도", phone_number=None,
                             gasoline_price=gasoline, diesel_price=1600, lpg_price=None,
                             raw={"serviceAreaCode": code, "gasolinePrice": f"{gasoline}원"})


class FakeKrex:
    def __init__(self, rest_areas, fuel) -> None:
        self.rest_areas, self.fuel = rest_areas, fuel
        self.restarea = self
        self.closed = False

    async def list_all(self, *, num_of_rows: int, page_no: int):
        return SimpleNamespace(items=tuple(self.rest_areas), total_count=len(self.rest_areas), num_of_rows=num_of_rows)

    async def fuel_prices(self, *, num_of_rows: int, page_no: int):
        return SimpleNamespace(items=tuple(self.fuel), total_count=len(self.fuel), num_of_rows=num_of_rows)

    async def aclose(self) -> None:
        self.closed = True


def test_rest_area_hours_keep_source_without_exposing_raw_on_map(export_client: TestClient) -> None:
    settings = export_client.app.state.settings
    settings.rest_area_collection_enabled = True
    settings.data_go_kr_service_key = "go-key"
    areas = [_rest_area(name) for name in ("주간", "부분", "누락")]
    areas[0].raw.update(operOpenHhmm="00:00", operCloseHhmm="23:59", extra="비공개 필드")
    areas[1].raw.update(operOpenHhmm=900, operCloseHhmm="02:00")
    service = RestAreaCollectionService(settings, client_factory=lambda **_: FakeKrex(areas, []))
    assert _run(export_client, service.collect_references)["stored"] == 3

    response = export_client.get("/v1/forest/features/places", params={"kind": "rest_area"})
    assert response.status_code == 200 and "비공개 필드" not in response.text
    expected = {
        "주간": {"open": "00:00", "close": "23:59"},
        "부분": {"open": None, "close": "02:00"},
        "누락": {"open": None, "close": None},
    }
    assert {r["name"]: r["opening_hours"] for r in response.json()["items"]} == expected
    exported = export_client.get("/v1/service/exports/rest-areas", headers=HEADERS).json()["items"]
    assert {r["name"]: r["opening_hours"] for r in exported} == expected
    assert {r["name"]: r["raw"] for r in exported} == {area.name: area.raw for area in areas}


def test_rest_area_collection_and_exports(export_client: TestClient) -> None:
    settings = export_client.app.state.settings
    assert _run(export_client, RestAreaCollectionService(settings).collect_references)["status"] == "skipped"
    # 수집이 꺼져 있어 이력이 없으면 빈 200이 아니라 503이다(소비자가 전량 삭제로 읽지 않게).
    for path in ("/v1/service/exports/rest-areas", "/v1/service/exports/rest-area-fuel-prices"):
        assert export_client.get(path, headers=HEADERS).status_code == 503
    settings.rest_area_collection_enabled = True
    settings.data_go_kr_service_key = "go-key"
    settings.kex_ex_api_key = "ex-key"
    fake = FakeKrex([_rest_area(" 행담도휴게소 "), _rest_area("행담도휴게소")], [_fuel("A00001", 1700)])
    service = RestAreaCollectionService(settings, client_factory=lambda **_: fake)
    assert _run(export_client, service.collect_references)["stored"] == 1
    assert _run(export_client, service.collect_fuel_prices)["stored"] == 1
    assert fake.closed

    areas = export_client.get("/v1/service/exports/rest-areas", headers=HEADERS).json()
    assert [item["natural_key"] for item in areas["items"]] == ["행담도휴게소::서해안고속도로::목포방향"]
    assert areas["items"][0]["natural_key"] == rest_area_identity("행담도휴게소", "서해안고속도로", "목포방향")
    assert areas["collection"] == {**areas["collection"], "source": REST_AREA_SOURCE, "stale": False, "failed": False}
    prices = export_client.get("/v1/service/exports/rest-area-fuel-prices", headers=HEADERS).json()
    assert prices["items"][0]["service_area_code"] == "A00001"
    assert prices["items"][0]["gasoline_price"] == 1700
    assert prices["items"][0]["raw"] == {"serviceAreaCode": "A00001", "gasolinePrice": "1700원"}
    assert prices["collection"]["source"] == REST_AREA_FUEL_SOURCE

    # 같은 코드의 다음 수집은 현재값을 덮는다. 실패는 상태에만 남고 기존 행은 유지된다.
    fake.fuel = [_fuel("A00001", 1750)]
    _run(export_client, service.collect_fuel_prices)
    assert export_client.get("/v1/service/exports/rest-area-fuel-prices",
                             headers=HEADERS).json()["items"][0]["gasoline_price"] == 1750

    async def boom(**_):
        raise RuntimeError("secret-url?serviceKey=ex-key")
    fake.fuel_prices = boom
    with pytest.raises(RuntimeError):
        _run(export_client, service.collect_fuel_prices)
    # 실패한 시도는 저장을 되돌리므로, 마지막 성공(12시간 기준 안)의 집합을 그대로 낸다. 실패 사실은
    # `last_attempt_failed`로만 알리고 오류 문구는 내지 않는다(ADR-013).
    failed = export_client.get("/v1/service/exports/rest-area-fuel-prices", headers=HEADERS)
    assert failed.status_code == 200
    assert failed.json()["items"][0]["gasoline_price"] == 1750
    assert failed.json()["collection"] == {**failed.json()["collection"], "failed": False, "stale": False,
                                           "last_attempt_failed": True}
    assert "secret-url" not in failed.text
    _run(export_client, lambda session: _set_state(
        session, REST_AREA_FUEL_SOURCE, last_success_at=now_utc() - timedelta(hours=12, minutes=1)))
    assert export_client.get("/v1/service/exports/rest-area-fuel-prices", headers=HEADERS).status_code == 503
    status = {row["source"]: row for row in export_client.get("/v1/forest/providers").json()["items"]}
    assert status[REST_AREA_FUEL_SOURCE]["status"] == "failed"
    assert "secret-url" not in export_client.get("/v1/forest/providers").text


def test_an_empty_rest_area_collection_fails_so_the_export_goes_503(export_client: TestClient) -> None:
    """전국 집합이 0건이면 성공이 아니다 — 빈 200(전량 삭제로 읽힘)을 내지 않게 실패로 남긴다.

    실패는 마지막 성공 시각을 옮기지 않으므로 export는 그 성공의 집합을 stale 기준까지 내고, 그 뒤 503이다.
    """
    settings = export_client.app.state.settings
    settings.rest_area_collection_enabled = True
    settings.data_go_kr_service_key = "go-key"
    settings.kex_ex_api_key = "ex-key"
    fake = FakeKrex([_rest_area("행담도휴게소")], [_fuel("A00001", 1700)])
    service = RestAreaCollectionService(settings, client_factory=lambda **_: fake)
    assert _run(export_client, service.collect_references)["stored"] == 1
    assert _run(export_client, service.collect_fuel_prices)["stored"] == 1

    # 0건, 그리고 저장할 수 없는 행만(이름 없음) 온 경우 모두 실패다.
    for rest_areas in ([], [_rest_area("  ")]):
        fake.rest_areas = rest_areas
        with pytest.raises(EmptyRestAreaCollectionError):
            _run(export_client, service.collect_references)
        served = export_client.get("/v1/service/exports/rest-areas", headers=HEADERS).json()
        assert [item["natural_key"] for item in served["items"]] == ["행담도휴게소::서해안고속도로::목포방향"]
        assert served["collection"]["last_attempt_failed"] is True
    fake.fuel = []
    with pytest.raises(EmptyRestAreaCollectionError):
        _run(export_client, service.collect_fuel_prices)
    served = export_client.get("/v1/service/exports/rest-area-fuel-prices", headers=HEADERS).json()
    assert [item["service_area_code"] for item in served["items"]] == ["A00001"]
    assert served["collection"]["last_attempt_failed"] is True
    for source, path, age in (
        (REST_AREA_SOURCE, "/v1/service/exports/rest-areas", timedelta(days=3, minutes=1)),
        (REST_AREA_FUEL_SOURCE, "/v1/service/exports/rest-area-fuel-prices", timedelta(hours=12, minutes=1)),
    ):
        _run(export_client, lambda session, source=source, age=age: _set_state(
            session, source, last_success_at=now_utc() - age))
        assert export_client.get(path, headers=HEADERS).status_code == 503

    async def states(session):
        rows = (await session.scalars(select(ForestCollectionState).where(
            ForestCollectionState.source.in_([REST_AREA_SOURCE, REST_AREA_FUEL_SOURCE])))).all()
        return {row.source: row.last_error for row in rows}
    assert _run(export_client, states) == {
        REST_AREA_SOURCE: "EmptyRestAreaCollectionError",
        REST_AREA_FUEL_SOURCE: "EmptyRestAreaCollectionError",
    }


class IncidentProvider:
    mode = "fixture"
    enabled_sources = (INCIDENT_SOURCE,)

    def __init__(self) -> None:
        self.incidents: list[Incident] = []
        # 이 fixture는 원천의 명시 total_count까지 검증된 완결 집합을 나타낸다.
        self.complete = True

    async def collect_highway(self, *, sources=()) -> HighwayPayload:
        return HighwayPayload(traffic=None, incidents=tuple(self.incidents),
                              complete_sources=(INCIDENT_SOURCE,) if self.complete else ())

    async def collect_fuel(self):
        return None

    def next_fuel_interval(self) -> timedelta:
        return timedelta(hours=8)

    async def aclose(self) -> None:
        return None


def _incident(series: int, point: str) -> Incident:
    return Incident(occurred_date="2026.10.02", occurred_time=f"09:{series // 60:02}:{series % 60:02}", incident_type="작업",
                    incident_type_code="03", direction="부산방향", message=f"{point} 작업", point_name=point,
                    route_no="0010", route_name="경부선", process_status="진행", process_status_code="1",
                    latitude=37.0, longitude=127.0, congestion_length=None, series_no=series,
                    raw={"seriesNM": str(series), "accPointNM": point})


def test_active_incident_set_reflects_only_the_last_successful_collection(export_client: TestClient) -> None:
    path = "/v1/service/exports/highway-incidents/active"
    never = export_client.get(path, headers=HEADERS)
    assert never.status_code == 503
    # 5분 주기 돌발의 첫 성공 전은 5분 뒤 다시 본다.
    assert never.json()["code"] == "EXPORT_NO_HISTORY" and never.headers["retry-after"] == "300"
    service = export_client.app.state.forest_collection_service
    provider = IncidentProvider()
    service.provider = provider

    async def collect(session):
        await _set_state(session, INCIDENT_SOURCE, next_due_at=None)
        return await service.collect(session, scope="highway", trigger="export_test")

    provider.incidents = [_incident(1, "서울IC"), _incident(2, "수원IC")]
    assert _run(export_client, collect)["status"] == "success"
    first = export_client.get(path, headers=HEADERS).json()
    assert sorted(item["point_name"] for item in first["items"]) == ["서울IC", "수원IC"]
    assert first["items"][0]["raw"]["seriesNM"] in {"1", "2"}

    by_point = {item["point_name"]: item for item in first["items"]}
    assert by_point["서울IC"]["identity_key"] == "acc:2026.10.02 09:00:01|0010|부산방향|03"

    # 다음 수집에서 사라진 사건은 빠지고 응답 순번이 바뀐 사건은 그대로 남는다.
    provider.incidents = [_incident(1, "서울IC").model_copy(update={"series_no": 7, "raw": {"seriesNM": "7"}})]
    _run(export_client, collect)
    second = export_client.get(path, headers=HEADERS).json()
    assert [item["point_name"] for item in second["items"]] == ["서울IC"]
    assert second["collected_at"] > first["collected_at"]
    incident = second["items"][0]
    assert incident["collected_at"] == second["collected_at"]
    for field in ("identity_key", "observed_at", "series_no", "raw"):
        assert incident[field] == by_point["서울IC"][field]

    # 전국 활성 돌발 0건은 상류 이상이다(운영 0건 집합 37회) — 성공으로 받지 않고 export는 503(not-ready)이다.
    # #265 뒤 0건 수집은 실패(last_error)로 남으므로 0건 안전망(EXPORT_EMPTY_SET)이 아니라 not-current로 나온다.
    provider.incidents = []
    assert _run(export_client, collect)["status"] == "failed"
    empty = export_client.get(path, headers=HEADERS)
    assert empty.status_code == 503
    assert empty.json()["code"] == "EXPORT_INCIDENTS_NOT_CURRENT" and empty.headers["retry-after"] == "300"
    provider.incidents = [_incident(1, "서울IC")]
    assert _run(export_client, collect)["status"] == "success"

    assert export_client.get(path, headers=HEADERS).json()["collection"]["last_attempt_failed"] is False
    # 돌발 활성 집합은 "지금"의 집합이라 참조 데이터와 달리 실패 즉시 503이다.
    _run(export_client, lambda session: _set_state(session, INCIDENT_SOURCE, last_error="provider failed"))
    failed = export_client.get(path, headers=HEADERS)
    assert failed.status_code == 503 and failed.json()["code"] == "EXPORT_INCIDENTS_NOT_CURRENT"
    assert failed.json()["detail"] == "고속도로 돌발 수집이 최근에 성공하지 않았습니다."
    assert "provider failed" not in failed.text
    _run(export_client, lambda session: _set_state(
        session, INCIDENT_SOURCE, last_error=None, last_success_at=now_utc() - timedelta(hours=1)))
    old = export_client.get(path, headers=HEADERS)
    assert old.status_code == 503 and old.json()["code"] == "EXPORT_INCIDENTS_NOT_CURRENT"


def test_active_incident_export_never_serves_an_empty_set_even_after_a_recorded_success(export_client) -> None:
    """배포 직전의 옛 "0건 성공" 상태(성공 시각만 있고 행 없음)도 빈 집합 200이 아니라 503이다."""
    path = "/v1/service/exports/highway-incidents/active"
    _run(export_client, lambda session: _set_state(
        session, INCIDENT_SOURCE, last_error=None, last_success_at=now_utc(), next_due_at=None))
    response = export_client.get(path, headers=HEADERS)
    assert response.status_code == 503
    # 상태는 현재인데 행이 없는 안전망 분기만 EXPORT_EMPTY_SET이다.
    assert response.json()["code"] == "EXPORT_EMPTY_SET" and response.headers["retry-after"] == "300"
    assert response.json()["detail"] == "고속도로 돌발 활성 집합이 비었습니다(상류 이상으로 보고 내지 않습니다)."


def test_airport_export_covers_every_active_bundled_airport(export_client: TestClient) -> None:
    payload = export_client.get("/v1/service/exports/airports", headers=HEADERS).json()
    by_code = {item["code"]: item for item in payload["items"]}
    assert "KPO" in by_code and "ICN" in by_code
    assert by_code["ICN"]["icao_code"] == "RKSI"
    assert by_code["ICN"]["latitude"] is not None and by_code["ICN"]["municipality"]
    assert "has_parking_data" not in by_code["GMP"]


def test_rest_area_jobs_are_scheduled_and_running() -> None:
    for job_name, cron in [("rest_area_reference_collection_job", "40 3 * * *"),
                           ("rest_area_fuel_price_collection_job", "25 */4 * * *"),
                           ("rest_area_food_collection_job", "50 3 * * *")]:
        assert definitions.get_job_def(job_name).name == job_name
        schedule = definitions.get_schedule_def(f"{job_name}_schedule")
        assert schedule.cron_schedule == cron
        assert schedule.execution_timezone == "Asia/Seoul"
        assert schedule.default_status.name == "RUNNING"


def test_empty_incident_set_never_closes_106_incidents_even_with_complete_evidence(export_client):
    """INCIDENT-EMPTY-SET-20261124: KREX가 `count=0`·빈 목록을 정상 응답으로 준 수집을 성공으로 받아 export가 0건 집합을
    37회 냈다(직전 167~351건). 완결 증거가 있는 0건도 다시 조회하고, 그래도 비면 실패로 남겨 마지막 성공 집합을 유지한다."""
    path = "/v1/service/exports/highway-incidents/active"
    service = export_client.app.state.forest_collection_service
    provider = IncidentProvider()
    provider.incidents = [_incident(index, f"사건{index}") for index in range(106)]
    service.provider = provider

    async def collect(session):
        await _set_state(session, INCIDENT_SOURCE, next_due_at=None)
        return await service.collect(session, scope="highway", trigger="empty_guard_test")

    assert _run(export_client, collect)["status"] == "success"
    first = export_client.get(path, headers=HEADERS).json()
    assert len(first["items"]) == 106
    provider.incidents = []
    provider.complete = False
    assert _run(export_client, collect)["status"] == "failed"
    # legacy 소비자는 503이면 이전 집합을 유지한다. 빈200으로 전량 종료하지 않는다.
    assert export_client.get(path, headers=HEADERS).status_code == 503

    async def last_success(session):
        state = await session.scalar(select(ForestCollectionState).where(
            ForestCollectionState.source == INCIDENT_SOURCE))
        return serialize_utc(state.last_success_at)
    assert _run(export_client, last_success).isoformat().replace("+00:00", "Z") == first["collected_at"]
    provider.complete = True
    assert _run(export_client, collect)["status"] == "failed"
    assert export_client.get(path, headers=HEADERS).status_code == 503
    assert _run(export_client, last_success).isoformat().replace("+00:00", "Z") == first["collected_at"]
    provider.incidents = [_incident(index, f"사건{index}") for index in range(106)]
    assert _run(export_client, collect)["status"] == "success"
    recovered = export_client.get(path, headers=HEADERS)
    assert recovered.status_code == 200 and len(recovered.json()["items"]) == 106


@pytest.mark.parametrize("kind,path", [
    ("fuel_station", "/v1/service/exports/fuel-stations"),
    ("rest_area", "/v1/service/exports/rest-areas"),
])
@pytest.mark.parametrize("variant", [
    "valid", "moved", "missing", "invalid_code", "wrong_provider", "retained_error", "retained_not_found",
])
def test_reference_export_admin_uses_only_the_current_coordinate(
    export_client, kind, path, variant,
):
    from kortravelcommon.address_providers import VworldKakaoAddressResolver
    from kortravelcommon.reverse_address import AddressTarget, reverse_address_tables
    from app.models import Base, RestAreaReference

    async def seed(session):
        now = now_utc()
        if kind == "fuel_station":
            await _seed_fuel_station(session, seen_at=now)
            row = await session.scalar(select(FuelStation).where(FuelStation.source == OPINET_SOURCE))
            source = OPINET_SOURCE
        else:
            row = RestAreaReference(source=REST_AREA_SOURCE, identity_key="휴게소::노선::방향",
                                    name="휴게소", longitude=127.0, latitude=37.5,
                                    first_seen_at=now, last_seen_at=now)
            session.add(row)
            await session.flush()
            source = REST_AREA_SOURCE
        await _set_state(session, source, last_success_at=now)
        if variant == "missing":
            return
        key = f"{kind}:{row.id}"
        coordinate = AddressTarget(key, row.longitude, row.latitude)
        entries, _ = reverse_address_tables(Base.metadata)
        await session.execute(entries.insert().values(
            provider_id=VworldKakaoAddressResolver.provider_id, target_key=key,
            coordinate_key=coordinate.coordinate_key, longitude=row.longitude, latitude=row.latitude,
            status=("error" if variant == "retained_error" else
                    "not_found" if variant == "retained_not_found" else "ok"),
            failures=1 if variant == "retained_error" else 0,
            checked_at=now, resolved_at=now,
            payload={"provider": [] if variant == "wrong_provider" else "vworld",
                     "address": {"legal_dong_code": "123" if variant == "invalid_code" else "0123456789",
                                 "admin_dong_code": "0012345678", "road_address": "도로 주소",
                                 "parcel_address": "지번 주소", "postal_code": "01234"},
                     "region": {"sido": "시도", "sigungu": "시군구", "legal_dong": "법정동"},
                     "private_extra": "must-not-export"},
        ))
        if variant == "moved":
            # 같은 표시 반올림 좌표여도 exact coordinate_key는 달라야 한다.
            row.longitude += 0.00000001

    _run(export_client, seed)
    response = export_client.get(path, headers=HEADERS)
    assert response.status_code == 200
    item = response.json()["items"][0]
    address = item["admin"]
    if variant in {"missing", "moved", "wrong_provider", "retained_not_found"}:
        assert address is None
    else:
        assert address["legal_dong_code"] == (None if variant == "invalid_code" else "0123456789")
        assert address["admin_dong_code"] == "0012345678"
        assert address["postal_code"] == "01234"
        assert address["sido_name"] == "시도" and address["sigungu_name"] == "시군구"
        assert address["legal_dong_name"] == "법정동"
        assert address["road_address"] == "도로 주소" and address["parcel_address"] == "지번 주소"
        assert address["provider"] == "vworld" and address["resolved_at"]
        assert "private_extra" not in address


def test_station_projection_never_grants_export_or_retains_raw(export_client):
    from app.services.forest_valkey import Store
    from test_forest_valkey import Memory

    async def seed(session):
        stamp = now_utc()
        await _seed_fuel_station(session, seen_at=stamp)
        await _set_state(session, OPINET_SOURCE, last_success_at=stamp)

    _run(export_client, seed)
    memory = Memory()
    export_client.app.state.forest_store = Store(memory, b"fixture")
    url = "/v1/service/exports/fuel-stations"
    page = export_client.get(url, headers=HEADERS).json()
    assert page["items"][0]["raw"] == {"UNI_ID": "A0000001"}
    calls = memory.calls
    assert len(memory.data) == 1
    assert export_client.get(url).status_code == 404 and memory.calls == calls
    assert b"A0000001" not in b"".join(memory.data.values())
    result = export_client.get("/v1/forest/fuel/stations").json()
    assert result["items"][0]["name"] == page["items"][0]["name"]
    assert memory.calls == calls + 1
