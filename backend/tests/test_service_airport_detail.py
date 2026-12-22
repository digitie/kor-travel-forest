"""공항 상세 service export: 출도착(공개 비행편 조회 재사용·single-flight·실패 보류)과 주차(현재·평소 대비·요일×시)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import httpx
import pytest
from fastapi.testclient import TestClient
from krairport.exceptions import KrairportRateLimitError
from sqlalchemy import select

from app.core.time_utils import now_utc, to_seoul
from app.main import create_app
from app.models import Airport, ParkingLot, ParkingSnapshot
from app.schemas import ParkingOutlookLot, ParkingStatus
from app.services import export_airport_detail
from app.services.analytics_cache import refresh_default_analytics_cache
from app.services.export_airport_detail import (
    COMPARISON_THRESHOLD_POINTS, FLIGHT_FAILURE_HOLD_SECONDS, FlightHolds, build_parking_page, fetch_flights,
)
from app.core.config import Settings
from app.services.flight_status import (
    UPSTREAM_ERROR_CACHE_SECONDS, FixtureFlightStatusClient, FlightStatusClient, FlightStatusService,
)
from app.services import flight_status as flight_status_module
from fastapi import HTTPException
from test_service_exports import HEADERS, LOOPBACK_CLIENT, TOKEN, _run

FLIGHTS = "/v1/service/exports/airports/{iata}/flights"
PARKING = "/v1/service/exports/airports/{iata}/parking"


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


# --- 주차 ---------------------------------------------------------------------------------------------------------


def _freshen(client, code="GMP"):
    """샘플 관측은 반시간 격자라 최신 관측이 30분을 넘을 수 있다. 모든 주차장에 방금 관측 1행을 더한다."""
    async def seed(session):
        airport = await session.scalar(select(Airport).where(Airport.code == code))
        lots = (await session.scalars(select(ParkingLot).where(ParkingLot.airport_id == airport.id))).all()
        stamp = now_utc() - timedelta(minutes=1)
        for index, lot in enumerate(lots):
            total = lot.total_spaces_hint or 100
            available = total // (index + 2)
            session.add(ParkingSnapshot(airport_id=airport.id, parking_lot_id=lot.id, source="kac_parking",
                                        observed_at=stamp, collected_at=stamp, occupied_spaces=total - available,
                                        total_spaces=total, available_spaces=available))
    _run(client, seed)


def test_parking_export_matches_public_current_outlook_and_weekday_hour(detail_client):
    _freshen(detail_client)
    response = detail_client.get(PARKING.format(iata="gmp"), headers=HEADERS)
    assert response.status_code == 200, response.text
    body = response.json()
    current = detail_client.get("/v1/parking/current", params={"airport_code": "GMP"}).json()["items"]
    assert [(lot["parking_lot_id"], lot["parking_lot_name"], lot["available_spaces"], lot["total_spaces"])
            for lot in body["lots"]] == [(item["parking_lot_id"], item["parking_lot_name"], item["available_spaces"],
                                          item["total_spaces"]) for item in current]
    assert body["airport_code"] == "GMP" and body["airport_name"] and body["meta"]["item_count"] == len(current)
    assert body["meta"]["source_status"] == "ok" and all(lot["fresh"] for lot in body["lots"])
    totals = body["totals"]
    assert totals["lot_count"] == len(current)
    assert totals["available_spaces"] == sum(item["available_spaces"] for item in current)
    assert totals["total_spaces"] == sum(item["total_spaces"] for item in current)
    # 샘플 이력은 7일이라 같은 요일·시 표본이 하루뿐이다 → 평소 비교는 insufficient(200).
    typical_now = body["typical_now"]
    assert typical_now["comparison"] == "insufficient" and typical_now["label"] is None
    assert typical_now["lot_count"] == 0 and typical_now["minimum_sample_days"] == 2
    local = to_seoul(now_utc())
    assert (typical_now["weekday"], typical_now["hour"]) in {(local.weekday(), local.hour),
                                                             ((local - timedelta(minutes=1)).weekday(),
                                                              (local - timedelta(minutes=1)).hour)}
    assert all(lot["comparison"] == "insufficient" for lot in body["lots"])


def _refresh_analytics(client):
    async def refresh(session):
        await refresh_default_analytics_cache(session, client.app.state.settings)
    _run(client, refresh)


def test_parking_weekday_hour_matches_the_public_heatmap(detail_client):
    """요일×시 칸은 대시보드 히트맵(`by-weekday-hour`, 14일)의 사전집계 그대로다."""
    _refresh_analytics(detail_client)
    body = detail_client.get(PARKING.format(iata="GMP"), headers=HEADERS).json()
    assert body["weekday_hour_available"] is True
    grid = detail_client.get("/v1/parking/analytics/by-weekday-hour", params={"airport_code": "GMP"}).json()
    assert body["weekday_hour"]["history_days"] == 14 and len(grid) == 7
    assert [row["weekday"] for row in body["weekday_hour"]["rows"]] == [row["weekday"] for row in grid]
    for row, public in zip(body["weekday_hour"]["rows"], grid, strict=True):
        assert row["average_available_spaces"] == [bucket["average_available_spaces"] for bucket in public["hourly_buckets"]]
        assert len(row["average_available_spaces"]) == 24 and row["observations"] == public["observations"]


def test_parking_weekday_hour_is_null_without_precompute_and_never_computed_on_request(detail_client, monkeypatch):
    """사전집계가 없으면 요청 경로에서 14일 원본을 다시 계산하지 않고 null + weekday_hour_available=false다."""
    async def missing(*args, **kwargs):
        return None

    def forbidden(*args, **kwargs):
        raise AssertionError("요청 경로에서 요일×시를 계산했다")
    monkeypatch.setattr(export_airport_detail, "load_cached_analytics", missing)
    monkeypatch.setattr("app.services.analytics.build_weekday_hour_patterns", forbidden)
    monkeypatch.setattr("app.services.analytics_cache.load_compact_analytics_snapshots", forbidden)
    response = detail_client.get(PARKING.format(iata="GMP"), headers=HEADERS)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["weekday_hour_available"] is False and body["weekday_hour"] is None and body["lots"]


def test_parking_export_compares_with_the_same_weekday_hour(detail_client):
    """같은 요일·시 표본이 2일 이상이면 평소 값이 생기고 공개 outlook과 같은 평균이다."""
    async def seed(session):
        airport = await session.scalar(select(Airport).where(Airport.code == "GMP"))
        lots = (await session.scalars(select(ParkingLot).where(ParkingLot.airport_id == airport.id))).all()
        local = to_seoul(now_utc())
        for weeks in (2, 3):
            observed = local.replace(minute=5, second=0, microsecond=0) - timedelta(days=7 * weeks)
            for lot in lots:
                total = lot.total_spaces_hint or 100
                session.add(ParkingSnapshot(airport_id=airport.id, parking_lot_id=lot.id, source="kac_parking",
                                            observed_at=observed.astimezone(timezone.utc),
                                            collected_at=observed.astimezone(timezone.utc),
                                            occupied_spaces=0, total_spaces=total, available_spaces=total))
    _run(detail_client, seed)
    _freshen(detail_client)
    body = detail_client.get(PARKING.format(iata="GMP"), headers=HEADERS).json()
    outlook = {item["parking_lot_id"]: item for item in detail_client.get(
        "/v1/parking/outlook", params={"airport_code": "GMP"}).json()["items"]}
    typical_now = body["typical_now"]
    assert typical_now["lot_count"] == len(body["lots"]) and typical_now["comparison"] != "insufficient"
    assert typical_now["label"] in {"평소보다 붐빔", "평소와 비슷", "평소보다 여유"}
    assert typical_now["difference_points"] == round(
        typical_now["occupancy_ratio"] - typical_now["typical_occupancy_ratio"], 1)
    for lot in body["lots"]:
        typical, public = lot["typical"], outlook[lot["parking_lot_id"]]
        assert typical["sample_days"] == public["sample_days"] >= 2
        assert typical["average_available_spaces"] == public["average_available_spaces"]
        assert typical["capacity"] == public["maximum_capacity"]
        assert lot["comparison"] in {"busier", "usual", "quieter"}


def _status(lot_id, available, total, observed_at):
    return ParkingStatus(airport_code="TST", airport_name="시험", parking_lot_id=lot_id, parking_lot_name=f"P{lot_id}",
                         observed_at=observed_at, collected_at=observed_at, occupied_spaces=total - available,
                         total_spaces=total, available_spaces=available, status_level="stable")


def _outlook(lot_id, average, capacity, sample_days=3):
    return ParkingOutlookLot(parking_lot_id=lot_id, parking_lot_name=f"P{lot_id}", sample_days=sample_days,
                             observations=sample_days * 6, average_available_spaces=average,
                             minimum_available_spaces=0, maximum_available_spaces=capacity, full_days=0,
                             full_day_ratio=0.0, minimum_capacity=capacity, maximum_capacity=capacity,
                             latest_observed_at=datetime(2026, 12, 1, tzinfo=timezone.utc))


@pytest.mark.parametrize(("available", "expected", "label"), [
    (20, "busier", "평소보다 붐빔"),     # 지금 80% vs 평소 50% → +30%p
    (45, "usual", "평소와 비슷"),        # 55% vs 50% → +5%p
    (90, "quieter", "평소보다 여유"),    # 10% vs 50% → −40%p
])
def test_parking_comparison_thresholds(available, expected, label):
    now = datetime(2026, 12, 2, 3, tzinfo=timezone.utc)
    airport = SimpleNamespace(code="TST", name_ko="시험")
    stale = now - timedelta(hours=2)
    page = build_parking_page(
        airport, [_status(1, available, 100, now - timedelta(minutes=5)), _status(2, 0, 50, stale),
                  _status(3, 10, 100, now)],
        [_outlook(1, 50, 100), _outlook(2, 50, 50), _outlook(3, 10, 100, sample_days=1)], 2, 12, [], now)
    lots = {lot.parking_lot_id: lot for lot in page.lots}
    assert lots[1].comparison == expected and lots[1].typical.occupancy_ratio == 50.0
    # 30분 넘은 관측·표본 1일은 비교하지 않는다. 합계는 신선한 관측만이다.
    assert lots[2].fresh is False and lots[2].comparison == "insufficient"
    assert lots[3].comparison == "insufficient" and lots[3].typical.sample_days == 1
    assert page.typical_now.lot_count == 1 and page.typical_now.comparison == expected
    assert page.typical_now.label == label and page.typical_now.threshold_points == COMPARISON_THRESHOLD_POINTS
    assert page.totals.lot_count == 2 and page.totals.total_spaces == 200
    assert page.totals.available_spaces == available + 10
    assert page.meta.source_status == "ok" and page.meta.item_count == 3


def test_typical_occupancy_uses_the_current_total_spaces():
    """일부 구역이 닫혀 총면이 줄면(100 → 50) 평소 점유율도 지금 총면으로 본다 — 평소를 한가하게 보는 치우침이 없다."""
    now = datetime(2026, 12, 2, 3, tzinfo=timezone.utc)
    page = build_parking_page(SimpleNamespace(code="TST", name_ko="시험"), [_status(1, 25, 50, now)],
                              [_outlook(1, 25, 100)], 2, 12, None, now)
    lot = page.lots[0]
    assert lot.typical.capacity == 100 and lot.typical.occupancy_ratio == 50.0
    assert lot.occupancy_ratio == 50.0 and lot.comparison == "usual"
    assert page.typical_now.typical_occupancy_ratio == 50.0 and page.typical_now.difference_points == 0.0
    assert page.weekday_hour is None and page.weekday_hour_available is False


def test_parking_page_is_stale_when_no_lot_is_current():
    now = datetime(2026, 12, 2, 3, tzinfo=timezone.utc)
    page = build_parking_page(SimpleNamespace(code="TST", name_ko="시험"),
                              [_status(1, 10, 100, now - timedelta(hours=3))], [_outlook(1, 50, 100)], 2, 12, [], now)
    assert page.meta.source_status == "stale" and page.totals.lot_count == 0
    assert page.totals.available_spaces is None and page.totals.occupancy_ratio is None
    assert page.typical_now.comparison == "insufficient" and page.typical_now.lot_count == 0


def test_parking_export_unknown_and_airport_without_parking(detail_client):
    _problem(detail_client.get(PARKING.format(iata="ZZZ"), headers=HEADERS), 404, "AIRPORT_NOT_FOUND")
    # 운영 중인 공항이지만 주차 관측이 없다(`/airports` export의 has_parking_data=false).
    airports = {item["code"]: item for item in detail_client.get(
        "/v1/service/exports/airports", headers=HEADERS).json()["items"]}
    assert airports["YNY"]["has_parking_data"] is False
    body = _problem(detail_client.get(PARKING.format(iata="YNY"), headers=HEADERS), 404, "AIRPORT_NO_PARKING_DATA").json()
    assert "has_parking_data=false" in body["detail"]
    assert detail_client.get(PARKING.format(iata="YNY"), headers=HEADERS).headers["cache-control"] == "private, no-cache"

    async def lot_without_snapshots(session):
        stamp = now_utc()
        airport = Airport(code="YNY", name_ko="양양국제공항", source="test", created_at=stamp, updated_at=stamp)
        session.add(airport)
        await session.flush()
        session.add(ParkingLot(airport_id=airport.id, source_lot_id="P1", name="P1", is_active=True,
                               created_at=stamp, updated_at=stamp))
    _run(detail_client, lot_without_snapshots)
    _problem(detail_client.get(PARKING.format(iata="YNY"), headers=HEADERS), 404, "AIRPORT_NO_PARKING_DATA")


def test_parking_export_etag_gzip_and_auth(detail_client):
    path = PARKING.format(iata="GMP")
    first = detail_client.get(path, headers=HEADERS)
    assert first.headers["etag"].startswith('W/"') and first.headers["cache-control"] == "private, no-cache"
    assert detail_client.get(path, headers={**HEADERS, "If-None-Match": first.headers["etag"]}).status_code == 304
    zipped = detail_client.get(path, headers={**HEADERS, "Accept-Encoding": "gzip"})
    assert zipped.headers["content-encoding"] == "gzip" and zipped.json()["lots"] == first.json()["lots"]
    assert detail_client.get(path).status_code == 404
    remote = TestClient(detail_client.app, client=("192.168.1.50", 40000))
    assert remote.get(path, headers=HEADERS).status_code == 404


def test_parking_export_marks_old_observations_stale(detail_client, monkeypatch):
    fresh = detail_client.get(PARKING.format(iata="GMP"), headers=HEADERS)
    later = datetime.now(timezone.utc) + timedelta(hours=2)
    monkeypatch.setattr(export_airport_detail, "now_utc", lambda: later)
    stale = detail_client.get(PARKING.format(iata="GMP"), headers={**HEADERS, "If-None-Match": fresh.headers["etag"]})
    assert stale.status_code == 200
    body = stale.json()
    assert body["meta"]["source_status"] == "stale" and body["totals"]["lot_count"] == 0
    assert all(lot["fresh"] is False for lot in body["lots"])
    assert body["typical_now"]["comparison"] == "insufficient"
    assert to_seoul(later).astimezone(ZoneInfo("Asia/Seoul")).hour == body["typical_now"]["hour"]
