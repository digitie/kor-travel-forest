from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from krairport import Flight, FlightStatusReport
from krairport.exceptions import KrairportParseError, KrairportRateLimitError, KrairportSchemaDriftError

from app.core.config import Settings
from app.services import flight_status as flight_status_module
from app.services.flight_status import (
    FLIGHT_STATUS_CACHE_MAX_ENTRIES,
    FLIGHT_STATUS_CONCURRENCY,
    PER_SECOND_LIMIT_CACHE_SECONDS,
    UPSTREAM_ERROR_CACHE_SECONDS,
    FixtureFlightStatusClient,
    FlightSourceResponse,
    FlightStatusService,
    KrairportFlightStatusClient,
    PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS,
    PUBLIC_REQUEST_RETRIES,
)


def _mock_krairport_client(**method_results: object) -> AsyncMock:
    """Build a mock standing in for `async with KrairportClient(...) as client`."""

    client = AsyncMock()
    for name, result in method_results.items():
        method = getattr(client, name)
        if isinstance(result, Exception):
            method.side_effect = result
        else:
            method.return_value = result

    context_manager = AsyncMock()
    context_manager.__aenter__.return_value = client
    context_manager.__aexit__.return_value = False
    return context_manager


def _flight(**overrides: object) -> Flight:
    values: dict[str, object] = dict(
        provider="kac", airport_code="PUS", direction="departure", flight_id="BX8804",
        scheduled_at=datetime.fromisoformat("2026-05-17T09:10:00+09:00"),
        estimated_at=datetime.fromisoformat("2026-05-17T09:15:00+09:00"),
        departure_airport_name="김해", arrival_airport_name="김포", airline_name="에어부산",
        flight_unique_id=None, airline_code=None, departure_airport_code="PUS", arrival_airport_code="GMP",
        status_korean="출발", status_english=None, terminal=None, gate=None, codeshare=None, line_type="국내",
    )
    values.update(overrides)
    return Flight(**values)


class _FlakyFlightStatusClient:
    def __init__(self) -> None:
        self.calls = 0

    async def fetch_status(self, airport_code: str, local_date: date) -> FlightSourceResponse:
        self.calls += 1
        if self.calls == 1:
            request = httpx.Request("GET", "https://apis.data.go.kr/B551178/flight-status/depart?serviceKey=secret-key")
            response = httpx.Response(400, request=request, text='{"message":"bad condition"}')
            raise httpx.HTTPStatusError(
                "Client error '400 Bad Request' for url "
                "'https://apis.data.go.kr/B551178/flight-status/depart?serviceKey=secret-key&pageNo=1'",
                request=request,
                response=response,
            )
        return FlightSourceResponse(source="kac_flight_status_gateway", flights=(_flight(),))


def _later(monkeypatch, seconds: float) -> None:
    """서비스 시계를 앞으로 돌린다(캐시 만료 확인용)."""
    start = flight_status_module.now_utc()
    monkeypatch.setattr(flight_status_module, "now_utc", lambda: start + timedelta(seconds=seconds))


def test_flight_status_caches_upstream_errors_briefly_without_leaking_keys(monkeypatch) -> None:
    service = FlightStatusService(
        Settings(
            data_go_kr_service_key=None,
            use_sample_client_when_no_key=False,
            flight_status_cache_seconds=300,
        )
    )
    flaky_client = _FlakyFlightStatusClient()
    service.client = flaky_client

    day = date(2026, 5, 17)
    first_payload = asyncio.run(service.get_status("PUS", day))
    # 실패도 짧게 캐시한다: 방문마다 제공기관을 다시 부르지 않는다.
    assert asyncio.run(service.get_status("PUS", day)) == first_payload
    assert flaky_client.calls == 1
    _later(monkeypatch, UPSTREAM_ERROR_CACHE_SECONDS + 1)
    second_payload = asyncio.run(service.get_status("PUS", day))
    third_payload = asyncio.run(service.get_status("PUS", day))

    assert first_payload["status"] == "upstream_error"
    assert "secret-key" not in (first_payload["error_message"] or "")
    assert "serviceKey=" not in (first_payload["error_message"] or "")
    assert second_payload["status"] == "success"
    assert len(second_payload["items"]) == 1
    assert third_payload == second_payload
    assert flaky_client.calls == 2


class _RaisingFlightStatusClient:
    def __init__(self, error: Exception) -> None:
        self.error = error
        self.calls = 0

    async def fetch_status(self, airport_code: str, local_date: date) -> FlightSourceResponse:
        self.calls += 1
        raise self.error


def test_flight_status_caches_rate_limited_response_for_the_backoff_window() -> None:
    service = FlightStatusService(
        Settings(
            data_go_kr_service_key=None,
            use_sample_client_when_no_key=False,
            flight_status_cache_seconds=300,
            upstream_rate_limit_backoff_seconds=3600,
        )
    )
    rate_limited_client = _RaisingFlightStatusClient(
        KrairportRateLimitError("LIMITED NUMBER OF SERVICE REQUESTS EXCEEDS ERROR.")
    )
    service.client = rate_limited_client

    async def fetch_twice() -> tuple[dict, dict]:
        first = await service.get_status("PUS", date(2026, 5, 17))
        second = await service.get_status("PUS", date(2026, 5, 17))
        return first, second

    first_payload, second_payload = asyncio.run(fetch_twice())

    assert first_payload["status"] == "rate_limited"
    assert second_payload == first_payload
    # Cached under the longer backoff window -- the second call must not
    # re-trigger another upstream request.
    assert rate_limited_client.calls == 1


@pytest.mark.parametrize("error", [
    KrairportParseError("IIAC 출도착 페이지 메타데이터가 올바르지 않습니다."),
    KrairportSchemaDriftError("IIAC StatusOfPassengerFlightsDeOdp", {"flight_id": ("flightId",)}),
])
def test_library_format_errors_are_briefly_cached_upstream_errors(monkeypatch, error) -> None:
    """라이브러리의 페이지 이탈·형식 변경은 제공기관 실패처럼 upstream_error로 기록하고 60초만 캐시한다."""
    service = FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=False))
    drifting = _RaisingFlightStatusClient(error)
    service.client = drifting
    day = date(2026, 12, 2)

    async def fetch_twice() -> tuple[dict, dict]:
        return await service.get_status("ICN", day), await service.get_status("ICN", day)

    first, second = asyncio.run(fetch_twice())
    assert first["status"] == "upstream_error" and second == first
    assert first["items"] == []
    assert first["error_message"].startswith("비행편 API 응답을 읽지 못했습니다: IIAC")
    assert drifting.calls == 1
    _later(monkeypatch, UPSTREAM_ERROR_CACHE_SECONDS + 1)
    asyncio.run(service.get_status("ICN", day))
    assert drifting.calls == 2


@pytest.mark.parametrize(("code", "hint", "expected_seconds"), [
    ("23", None, PER_SECOND_LIMIT_CACHE_SECONDS),   # 초당 제한: 짧게
    ("23", 5, 30),                                    # Retry-After가 있어도 최소 30초
    ("22", None, 3600),                               # 일일 호출량: backoff 전체
    (None, None, 3600),                               # 코드 모름(HTTP 429 등): 기존대로
])
def test_per_second_limit_is_held_briefly_and_daily_quota_long(monkeypatch, code, hint, expected_seconds) -> None:
    service = FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=False,
                                           upstream_rate_limit_backoff_seconds=3600))
    service.client = _RaisingFlightStatusClient(
        KrairportRateLimitError("LIMITED", retry_after=hint, provider_code=code))
    origin = flight_status_module.now_utc()
    monkeypatch.setattr(flight_status_module, "now_utc", lambda: origin)
    payload = asyncio.run(service.get_status("GMP", date(2026, 5, 17)))
    assert payload["status"] == "rate_limited" and "_rate_limit_code" not in payload
    assert service.cached_until("GMP", date(2026, 5, 17)) == origin + timedelta(seconds=expected_seconds)


def test_cache_is_bounded_lru() -> None:
    service = FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=True))
    first = date(2026, 1, 1)
    days = [first + timedelta(days=offset) for offset in range(FLIGHT_STATUS_CACHE_MAX_ENTRIES)]
    for day in days:
        asyncio.run(service.get_status("PUS", day))
    assert service.peek("PUS", days[0]) is not None   # 읽으면 가장 최근으로 옮겨진다
    asyncio.run(service.get_status("GMP", first))      # 하나 넘친다
    assert len(service._cache) == FLIGHT_STATUS_CACHE_MAX_ENTRIES
    assert service.peek("PUS", days[0]) is not None
    assert service.peek("PUS", days[1]) is None       # 가장 오래 안 쓴 것이 나간다


class _SlowClient:
    def __init__(self, delay: float) -> None:
        self.delay = delay
        self.active = 0
        self.peak = 0

    async def fetch_status(self, airport_code: str, local_date: date) -> FlightSourceResponse:
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        return FlightSourceResponse(source="kac_flight_status_gateway", flights=())


def test_distinct_lookups_share_a_concurrency_limit() -> None:
    service = FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=False))
    slow = _SlowClient(0.05)
    service.client = slow

    async def many() -> list[dict]:
        day = date(2026, 5, 17)
        return await asyncio.gather(*(service.get_status(code, day)
                                      for code in ("GMP", "PUS", "CJU", "TAE", "KWJ", "RSU", "USN", "CJJ")))

    results = asyncio.run(many())
    assert all(result["status"] == "success" for result in results)
    assert slow.peak == FLIGHT_STATUS_CONCURRENCY


def test_whole_lookup_has_a_deadline(monkeypatch) -> None:
    monkeypatch.setattr(flight_status_module, "FLIGHT_STATUS_DEADLINE_SECONDS", 0.05)
    service = FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=False))
    service.client = _SlowClient(5)
    payload = asyncio.run(service.get_status("ICN", date(2026, 12, 2)))
    assert payload["status"] == "upstream_error"
    assert "초 안에 끝나지 않았습니다" in payload["error_message"]


@pytest.mark.parametrize(("airport", "source", "retries"), [
    ("GMP", "kac_flight_status_gateway", {"retries": 0}),
    ("icn", "incheon_flight_status",
     {"retries": PUBLIC_REQUEST_RETRIES, "max_retry_after": PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS}),
])
def test_krairport_client_reads_the_whole_day_through_the_library(airport, source, retries) -> None:
    settings = Settings(data_go_kr_service_key="test-key")
    flights = [_flight(airport_code=airport.upper())]
    mock_client = _mock_krairport_client(flight_status_report=FlightStatusReport(flights=flights))

    with patch("app.services.flight_status.KrairportClient", return_value=mock_client) as factory:
        response = asyncio.run(KrairportFlightStatusClient(settings).fetch_status(airport, date(2026, 5, 9)))

    assert response == FlightSourceResponse(source=source, flights=tuple(flights))
    for name, value in retries.items():
        assert factory.call_args.kwargs[name] == value
    assert ("max_retry_after" in factory.call_args.kwargs) == ("max_retry_after" in retries)
    mock_client.__aenter__.return_value.flight_status_report.assert_awaited_once_with(
        airport_code=airport.upper(), searchday=date(2026, 5, 9), max_pages=20,
    )


def test_kac_gateway_flight_becomes_a_marker() -> None:
    service = FlightStatusService(Settings(data_go_kr_service_key="test-key"))
    service.client = AsyncMock()
    service.client.fetch_status.return_value = FlightSourceResponse(
        source="kac_flight_status_gateway",
        flights=(_flight(airport_code="GMP", flight_id="KE1101", departure_airport_code="GMP",
                         arrival_airport_code="CJU", departure_airport_name="김포", arrival_airport_name="제주",
                         scheduled_at=datetime.fromisoformat("2026-05-09T08:30:00+09:00"),
                         estimated_at=datetime.fromisoformat("2026-05-09T08:40:00+09:00")),),
    )
    payload = asyncio.run(service.get_status("GMP", date(2026, 5, 9)))
    assert payload["status"] == "success"
    item = payload["items"][0]
    assert item["flight_number"] == "KE1101"
    assert item["codeshare_flight_numbers"] == ["KE1101"]
    assert (item["origin_airport"], item["destination_airport"]) == ("김포", "제주")
    assert item["marker_at"].isoformat() == "2026-05-08T23:40:00+00:00"
    assert item["status"] == "출발" and item["line_type"] == "국내"


def test_gateway_groups_explicit_codeshares_without_merging_unrelated_flights() -> None:
    base = dict(provider="kac", airport_code="GMP", direction="departure",
        scheduled_at=datetime.fromisoformat("2026-05-09T08:30:00+09:00"),
        estimated_at=None, departure_airport_name="김포", arrival_airport_name="제주",
        flight_unique_id=None, airline_code=None, airline_name=None,
        departure_airport_code="GMP", arrival_airport_code="CJU",
        status_korean=None, status_english=None, terminal=None, gate=None, codeshare=None)
    flights = [Flight(**base, flight_id="KE123", master_flight_id="KE123"),
        Flight(**{**base, "estimated_at": datetime.fromisoformat("2026-05-09T08:45:00+09:00")},
            flight_id="DL9123", master_flight_id="KE123"),
        Flight(**base, flight_id="7C123"),
        Flight(**{**base, "direction": "arrival"}, flight_id="KE123", master_flight_id="KE123"),
        Flight(**{**base, "scheduled_at": datetime.fromisoformat("2026-05-10T08:30:00+09:00")},
            flight_id="KE123", master_flight_id="KE123")]
    service = FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=False))
    service.client = AsyncMock()
    service.client.fetch_status.return_value = FlightSourceResponse(
        source="kac_flight_status_gateway", flights=tuple(flights))
    payload = asyncio.run(service.get_status("GMP", date(2026, 5, 9)))
    assert payload["status"] == "success"
    assert len(payload["items"]) == 4
    grouped = next(item for item in payload["items"] if item["flight_number"] == "DL9123 / KE123")
    assert grouped["codeshare_flight_numbers"] == ["DL9123", "KE123"]
    assert grouped["marker_at"] == base["scheduled_at"]
    assert all("_codeshare_identity" not in item for item in payload["items"])


def test_krairport_flight_status_client_rate_limit_error_propagates() -> None:
    settings = Settings(data_go_kr_service_key="test-key")
    mock_client = _mock_krairport_client(flight_status_report=KrairportRateLimitError("LIMITED"))

    with patch("app.services.flight_status.KrairportClient", return_value=mock_client):
        client = KrairportFlightStatusClient(settings)
        with pytest.raises(KrairportRateLimitError):
            asyncio.run(client.fetch_status("GMP", date(2026, 5, 9)))


@pytest.mark.parametrize(("airport", "source", "route"), [
    ("GMP", "sample_flight_status", ("김포", "제주")),
    ("ICN", "sample_incheon_flight_status", ("인천", "파리/샤를드골")),
])
def test_sample_client_serves_keyless_examples_on_the_requested_day(airport, source, route) -> None:
    service = FlightStatusService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=True))
    assert isinstance(service.client, FixtureFlightStatusClient)
    payload = asyncio.run(service.get_status(airport, date(2026, 5, 9)))
    assert payload["status"] == "sample" and payload["source"] == source
    departure = next(item for item in payload["items"] if item["direction"] == "departure")
    assert (departure["origin_airport"], departure["destination_airport"]) == route
    assert all(item["scheduled_at"].date().isoformat() in {"2026-05-08", "2026-05-09"} for item in payload["items"])


def test_sdk_clients_share_one_process_rate_limiter() -> None:
    settings = Settings(data_go_kr_service_key="test-key")
    client = KrairportFlightStatusClient(settings)
    mock_client = _mock_krairport_client(flight_status_report=FlightStatusReport(flights=[]))

    async def twice() -> None:
        await client.fetch_status("GMP", date(2026, 5, 9))
        await client.fetch_status("ICN", date(2026, 5, 9))

    with patch("app.services.flight_status.KrairportClient", return_value=mock_client) as factory:
        asyncio.run(twice())
    limiters = [call.kwargs["rate_limiter"] for call in factory.call_args_list]
    assert len(limiters) == 2 and limiters[0] is limiters[1]


def test_row_issue_counts_are_logged_without_values(caplog) -> None:
    settings = Settings(data_go_kr_service_key="test-key")
    report = FlightStatusReport(flights=[_flight()], dropped_rows={"missing_flight_id": 2}, orphan_codeshares=1)
    mock_client = _mock_krairport_client(flight_status_report=report)
    with patch("app.services.flight_status.KrairportClient", return_value=mock_client), caplog.at_level("WARNING"):
        response = asyncio.run(KrairportFlightStatusClient(settings).fetch_status("ICN", date(2026, 12, 2)))
    assert len(response.flights) == 1
    assert "missing_flight_id" in caplog.text and "orphan_codeshares=1" in caplog.text
    assert "BX8804" not in caplog.text


def test_public_incheon_flight_lookup_does_not_wait_minutes_on_429(monkeypatch):
    """공개 인천 조회는 SDK 재시도를 짧게 쓰고, 짧은 Retry-After의 rate_limited는 그 시간만큼만 캐시한다."""
    import asyncio
    from datetime import date, timedelta

    from app.core.config import Settings
    from krairport import KrairportRateLimitError

    from app.core.time_utils import now_utc
    from app.services import flight_status

    seen: dict = {}

    class Client:
        def __init__(self, **kwargs):
            seen.update(kwargs)

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            return None

        async def flight_status_report(self, **kwargs):
            raise KrairportRateLimitError("HTTP 429", retry_after=7)

    monkeypatch.setattr(flight_status, "KrairportClient", Client)
    settings = Settings(data_go_kr_service_key="k", use_sample_client_when_no_key=False,
                        upstream_rate_limit_backoff_seconds=3600)
    service = flight_status.FlightStatusService(settings)
    origin = now_utc()
    monkeypatch.setattr(flight_status, "now_utc", lambda: origin)
    payload = asyncio.run(service.get_status("ICN", date.today()))
    assert payload["status"] == "rate_limited" and "_retry_after_seconds" not in payload
    assert seen["retries"] == flight_status.PUBLIC_REQUEST_RETRIES <= 1
    assert seen["max_retry_after"] == flight_status.PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS <= 5
    expires_at, _ = next(iter(service._cache.values()))
    assert expires_at == origin + timedelta(seconds=flight_status.RATE_LIMITED_MIN_CACHE_SECONDS)
