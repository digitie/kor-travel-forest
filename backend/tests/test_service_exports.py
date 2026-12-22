"""내부 서비스 export `/v1/service/exports/*` (ADR-013)."""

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
from app.services.forest_collection import OPINET_SOURCE, upsert_latest_fuel_prices
from fastapi.testclient import TestClient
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
    "/v1/service/forest/fuel-stations",
    "/v1/service/exports/fuel-stations",
    "/v1/service/exports/source-features/krforest_recreation_forests",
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
        assert bridge.get("/v1/service/exports/fuel-stations", headers=HEADERS).status_code == 503
    with TestClient(app, client=("192.168.1.50", 40000)) as lan:
        assert lan.get("/v1/service/exports/fuel-stations", headers=HEADERS).status_code == 404
    with pytest.raises(ValueError, match="SERVICE_EXPORT_ALLOWED_CLIENTS_CSV"):
        Settings(service_export_allowed_clients_csv="127.0.0.1,not-a-network")


def test_exports_stay_closed_when_the_token_is_short(test_settings: Settings) -> None:
    test_settings.forest_service_export_token = "short"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        response = client.get("/v1/service/exports/fuel-stations",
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
    # @forest_export_busy는 export limit_conn 거절 전용 named location(외부 URI로 선택되지 않는다).
    assert locations[5:] == [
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
    assert re.findall(r"POST:/v1/service/forest/([^ ]+) 1;", gateway) == ["fuel-stations/near-batch"]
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

    async def collect_fuel(self):
        raise TimeoutError()

    def next_fuel_interval(self) -> timedelta:
        return timedelta(hours=8)


def test_fuel_station_export_grace_follows_a_real_failed_collection(export_client: TestClient) -> None:
    """수집 서비스 경로 회귀: 성공 → 시간 초과 실패 뒤에도 export는 마지막 성공 집합을 200으로 낸다."""
    service = export_client.app.state.forest_collection_service
    success_at = now_utc() - timedelta(hours=9)

    async def seed(session) -> None:
        await _seed_fuel_station(session, seen_at=success_at)
        await _set_state(session, OPINET_SOURCE, last_success_at=success_at, last_error=None, next_due_at=None)

    _run(export_client, seed)
    service.provider = _TimingOutFuelProvider()
    result = _run(export_client, lambda session: service.collect(session, trigger="export_test"))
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
    result = _run(export_client, lambda session: service.collect(session, trigger="export_test"))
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


@pytest.mark.parametrize("variant", [
    "valid", "moved", "missing", "invalid_code", "wrong_provider", "retained_error", "retained_not_found",
])
def test_export_admin_uses_only_the_current_coordinate(export_client, variant):
    from kortravelcommon.address_providers import VworldKakaoAddressResolver
    from kortravelcommon.reverse_address import AddressTarget, reverse_address_tables
    from app.models import Base

    async def seed(session):
        now = now_utc()
        await _seed_fuel_station(session, seen_at=now)
        row = await session.scalar(select(FuelStation).where(FuelStation.source == OPINET_SOURCE))
        await _set_state(session, OPINET_SOURCE, last_success_at=now)
        if variant == "missing":
            return
        key = f"fuel_station:{row.id}"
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
    response = export_client.get("/v1/service/exports/fuel-stations", headers=HEADERS)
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
