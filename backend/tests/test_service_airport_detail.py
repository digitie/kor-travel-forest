"""공항 상세 service export: 출도착(공개 비행편 조회 재사용·single-flight·실패 보류)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from krairport.exceptions import KrairportRateLimitError

from app.core.time_utils import now_utc, to_seoul
from app.main import create_app
from app.services import export_airport_detail
from app.services.export_airport_detail import (
    FLIGHT_FAILURE_HOLD_SECONDS, FlightHolds, fetch_flights,
)
from app.core.config import Settings
from app.services.flight_status import (
    UPSTREAM_ERROR_CACHE_SECONDS, FixtureFlightStatusClient, FlightStatusClient, FlightStatusService,
)
from app.services import flight_status as flight_status_module
from fastapi import HTTPException
from test_service_exports import HEADERS, LOOPBACK_CLIENT, TOKEN

FLIGHTS = "/v1/service/exports/airports/{iata}/flights"


@pytest.fixture
def detail_client(test_settings):
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        yield client


def _problem(response, status, code):
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == code
    return response


class CountingClient(FlightStatusClient):
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    async def fetch_status(self, airport_code, local_date):
        self.calls += 1
        raise self.error


# --- 출도착 -------------------------------------------------------------------------------------------------------


def test_flights_export_matches_public_status_and_filters_direction(detail_client):
    today = to_seoul(now_utc()).date().isoformat()
    response = detail_client.get(FLIGHTS.format(iata="gmp"), headers=HEADERS)
    assert response.status_code == 200
    body = response.json()
    public = detail_client.get("/v1/flights/status", params={"airport_code": "GMP", "local_date": today}).json()
    # 같은 계산·같은 캐시(공개 응답 generated_at = 이 응답의 근거 시각)·같은 item schema다.
    assert body["items"] == public["items"] and body["items"]
    assert body["airport_code"] == "GMP" and body["local_date"] == today and body["direction"] is None
    assert body["status"] == "sample" and body["source"] == public["source"]
    assert body["meta"]["source_status"] == "ok" and body["meta"]["item_count"] == len(body["items"])
    assert datetime.fromisoformat(body["meta"]["source_collected_at"]) == datetime.fromisoformat(public["generated_at"])
    departures = detail_client.get(FLIGHTS.format(iata="GMP"), headers=HEADERS, params={"direction": "departure"}).json()
    assert departures["items"] and {item["direction"] for item in departures["items"]} == {"departure"}
    assert departures["meta"]["item_count"] == len(departures["items"]) < len(body["items"])


def test_flights_export_etag_revalidates(detail_client):
    first = detail_client.get(FLIGHTS.format(iata="GMP"), headers=HEADERS)
    assert first.headers["cache-control"] == "private, no-cache" and first.headers["etag"].startswith('W/"')
    cached = detail_client.get(FLIGHTS.format(iata="GMP"), headers={**HEADERS, "If-None-Match": first.headers["etag"]})
    assert cached.status_code == 304 and not cached.content


def test_flights_export_unknown_and_unsupported_airports(detail_client, monkeypatch):
    body = _problem(detail_client.get(FLIGHTS.format(iata="ZZZ"), headers=HEADERS), 404, "AIRPORT_NOT_FOUND").json()
    assert body["detail"] == "운영 중인 국내 공항 IATA 코드가 아닙니다."
    assert detail_client.get(FLIGHTS.format(iata="GM1"), headers=HEADERS).status_code == 422
    monkeypatch.setattr(export_airport_detail, "get_airport_or_none",
                        lambda code: SimpleNamespace(active=True, provider="other"))
    _problem(detail_client.get(FLIGHTS.format(iata="GMP"), headers=HEADERS), 404, "AIRPORT_FLIGHTS_UNSUPPORTED")


def test_flights_export_accepts_only_today_plus_minus_one_day(detail_client):
    today = to_seoul(now_utc()).date()
    for offset in (-1, 1):
        day = (today + timedelta(days=offset)).isoformat()
        assert detail_client.get(FLIGHTS.format(iata="GMP"), headers=HEADERS,
                                 params={"local_date": day}).status_code == 200
    for offset in (-2, 2):
        day = (today + timedelta(days=offset)).isoformat()
        assert detail_client.get(FLIGHTS.format(iata="GMP"), headers=HEADERS,
                                 params={"local_date": day}).status_code == 422


def test_flights_provider_down_is_503_and_held_without_calling_again(detail_client):
    fake = CountingClient(httpx.ConnectError("down"))
    detail_client.app.state.flight_status_service.client = fake
    first = _problem(detail_client.get(FLIGHTS.format(iata="PUS"), headers=HEADERS), 503,
                     "FLIGHTS_UPSTREAM_UNAVAILABLE")
    assert 1 <= int(first.headers["retry-after"]) <= FLIGHT_FAILURE_HOLD_SECONDS
    assert "etag" not in first.headers
    again = _problem(detail_client.get(FLIGHTS.format(iata="PUS"), headers=HEADERS), 503,
                     "FLIGHTS_UPSTREAM_UNAVAILABLE")
    assert 1 <= int(again.headers["retry-after"]) <= FLIGHT_FAILURE_HOLD_SECONDS
    # 실패 보류 동안은 제공기관을 다시 부르지 않는다(공개 경로는 upstream_error를 캐시하지 않는다).
    assert fake.calls == 1
    # 다른 날짜·공항은 보류와 무관하다.
    detail_client.get(FLIGHTS.format(iata="CJU"), headers=HEADERS)
    assert fake.calls == 2


def test_flights_rate_limited_and_disabled_codes(detail_client):
    service = detail_client.app.state.flight_status_service
    service.client = CountingClient(KrairportRateLimitError("quota"))
    limited = _problem(detail_client.get(FLIGHTS.format(iata="CJU"), headers=HEADERS), 503, "FLIGHTS_RATE_LIMITED")
    # 보류는 공개 경로 캐시의 남은 시간이다(Retry-After가 없으면 upstream_rate_limit_backoff_seconds).
    assert 1 <= int(limited.headers["retry-after"]) <= service.settings.upstream_rate_limit_backoff_seconds
    assert service.client.calls == 1
    _problem(detail_client.get(FLIGHTS.format(iata="CJU"), headers=HEADERS), 503, "FLIGHTS_RATE_LIMITED")
    assert service.client.calls == 1
    service.settings.enable_flight_status_markers = False
    disabled = _problem(detail_client.get(FLIGHTS.format(iata="TAE"), headers=HEADERS), 503, "EXPORT_DISABLED")
    assert disabled.headers["retry-after"] == "3600"


class GatedClient(FlightStatusClient):
    """gate가 열릴 때까지 제공기관 응답을 붙잡는 가짜 client."""

    def __init__(self) -> None:
        self.gate = asyncio.Event()
        self.calls = 0

    async def fetch_status(self, airport_code, local_date):
        self.calls += 1
        await self.gate.wait()
        return await FixtureFlightStatusClient().fetch_status(airport_code, local_date)


def _service(**overrides):
    return FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=False,
                                        flight_status_cache_seconds=300, **overrides))


def test_flight_service_single_flight_is_shared_and_survives_a_cancelled_waiter(monkeypatch):
    """공개 경로와 export가 쓰는 서비스: 동시 요청은 한 조회를 기다리고, export 대기 상한으로 끊긴 대기는 조회를 취소하지
    않아 다음 요청이 그 결과(캐시)를 받는다."""
    async def scenario():
        service, client = _service(), GatedClient()
        service.client = client
        day = to_seoul(now_utc()).date()
        waiters = [asyncio.create_task(service.get_status("GMP", day)) for _ in range(3)]
        await asyncio.sleep(0)
        client.gate.set()
        results = await asyncio.gather(*waiters)
        assert client.calls == 1 and all(result["items"] for result in results)

        client.gate.clear()
        holds = FlightHolds()
        monkeypatch.setattr(export_airport_detail, "FLIGHT_WAIT_SECONDS", 0.01)
        with pytest.raises(HTTPException) as caught:
            await fetch_flights(service, holds, "PUS", day)
        assert caught.value.code == "FLIGHTS_UPSTREAM_UNAVAILABLE" and caught.value.retry_after == 15
        # 대기 초과는 실패가 아니다(보류하지 않는다). 조회는 계속 돌아 끝나면 캐시를 채운다.
        assert holds.held_seconds(("PUS", day)) is None
        client.gate.set()
        await asyncio.sleep(0.05)
        assert service.peek("PUS", day) is not None
        assert (await fetch_flights(service, holds, "PUS", day))["items"] and client.calls == 2

        # 앱 종료: 진행 중인 조회를 취소한다.
        client.gate.clear()
        pending = asyncio.create_task(service.get_status("CJU", day))
        await asyncio.sleep(0)
        await service.aclose()
        with pytest.raises(asyncio.CancelledError):
            await pending

    asyncio.run(scenario())


def test_non_today_dates_are_cached_longer():
    async def scenario():
        service = _service()
        service.client = GatedClient()
        service.client.gate.set()
        today = to_seoul(now_utc()).date()
        for day, minimum in ((today, 290), (today + timedelta(days=1), 1790)):
            await service.get_status("GMP", day)
            assert (service.cached_until("GMP", day) - now_utc()).total_seconds() > minimum
        assert (service.cached_until("GMP", today) - now_utc()).total_seconds() < 400

    asyncio.run(scenario())


def test_unexpected_provider_exception_is_503_and_held(detail_client):
    fake = CountingClient(RuntimeError("boom"))
    detail_client.app.state.flight_status_service.client = fake
    response = _problem(detail_client.get(FLIGHTS.format(iata="GMP"), headers=HEADERS), 503,
                        "FLIGHTS_UPSTREAM_UNAVAILABLE")
    assert response.headers["retry-after"] == str(FLIGHT_FAILURE_HOLD_SECONDS) and "boom" not in response.text
    _problem(detail_client.get(FLIGHTS.format(iata="GMP"), headers=HEADERS), 503, "FLIGHTS_UPSTREAM_UNAVAILABLE")
    assert fake.calls == 1


def test_held_failure_serves_a_cache_refilled_by_the_public_route(detail_client, monkeypatch):
    service = detail_client.app.state.flight_status_service
    failing = CountingClient(httpx.ConnectError("down"))
    service.client = failing
    _problem(detail_client.get(FLIGHTS.format(iata="PUS"), headers=HEADERS), 503, "FLIGHTS_UPSTREAM_UNAVAILABLE")
    today = to_seoul(now_utc()).date().isoformat()
    # 실패는 서비스가 짧게 캐시한다: 그동안 공개 경로도 제공기관을 다시 부르지 않는다.
    cached = detail_client.get("/v1/flights/status", params={"airport_code": "PUS", "local_date": today}).json()
    assert cached["status"] == "upstream_error" and failing.calls == 1
    # 실패 캐시가 지난 뒤(서비스 시계만 앞으로), export 보류 중에 공개 경로가 제공기관 회복 뒤 캐시를 채웠다.
    start = flight_status_module.now_utc()
    monkeypatch.setattr(flight_status_module, "now_utc",
                        lambda: start + timedelta(seconds=UPSTREAM_ERROR_CACHE_SECONDS + 1))
    service.client = GatedClient()
    service.client.gate.set()
    public = detail_client.get("/v1/flights/status", params={"airport_code": "PUS", "local_date": today}).json()
    assert public["items"]
    exported = detail_client.get(FLIGHTS.format(iata="PUS"), headers=HEADERS)
    assert exported.status_code == 200 and exported.json()["items"] == public["items"]


def test_flights_export_requires_service_token_and_allowed_peer(detail_client):
    path = FLIGHTS.format(iata="GMP")
    assert detail_client.get(path).status_code == 404
    assert "code" not in detail_client.get(path).json()
    assert detail_client.get(path, headers={"X-Kor-Travel-Forest-Service-Token": "x" * 40}).status_code == 404
    remote = TestClient(detail_client.app, client=("192.168.1.50", 40000))
    assert remote.get(path, headers=HEADERS).status_code == 404
