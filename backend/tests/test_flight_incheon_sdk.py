"""고정 SDK의 인천 DeOdp 조회부터 공개 비행편 API·공항 출도착 export까지 실제 공개 행(2026-12-02)으로 검증한다."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from copy import deepcopy
from datetime import date, datetime, timezone
from pathlib import Path

import httpx
import pytest
from krairport import KrairportClient

from app.core.config import Settings
from app.services.flight_status import (
    PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS,
    PUBLIC_REQUEST_RETRIES,
    FlightStatusService,
)

FIXTURE = Path(__file__).parent / "fixtures" / "iiac_icn_flights_20261202.json"
DAY = date(2026, 12, 2)


@pytest.fixture
def sdk_replay(monkeypatch):
    # 공개 경로는 오늘(KST) ±1일만 받는다: 기록한 날을 "오늘"로 둔다.
    monkeypatch.setattr("app.main.now_utc", lambda: datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc))
    recorded = json.loads(FIXTURE.read_text(encoding="utf-8"))
    calls: list[tuple[str, str]] = []
    page_size = {"value": 1000}

    def respond(request: httpx.Request) -> httpx.Response:
        operation = request.url.path.rsplit("/", 1)[-1]
        assert request.url.scheme == "https"
        assert request.url.params["searchday"] == "20261202"
        assert request.url.params["numOfRows"] == "1000"
        assert request.url.params["inqtimechcd"] == "S"   # 예정시각 기준(자정 경계 운항을 잃지 않는다)
        page = int(request.url.params["pageNo"])
        calls.append((operation, str(page)))
        rows = recorded["departure" if operation == "getPassengerDeparturesDeOdp" else "arrival"]
        size = page_size["value"]
        body = {"items": rows[(page - 1) * size: page * size], "numOfRows": size, "pageNo": page,
                "totalCount": len(rows)}
        return httpx.Response(200, json={"response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."}, "body": body}})

    @asynccontextmanager
    async def offline_client(**kwargs):
        assert kwargs["retries"] == PUBLIC_REQUEST_RETRIES
        assert kwargs["max_retry_after"] == PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as session:
            async with KrairportClient(**kwargs, session=session) as sdk:
                yield sdk

    monkeypatch.setattr("app.services.flight_status.KrairportClient", offline_client)
    return recorded, calls, page_size


def _settings() -> Settings:
    return Settings(data_go_kr_service_key="offline-only-key", flight_status_cache_seconds=300)


def _status() -> dict:
    return asyncio.run(FlightStatusService(_settings()).get_status("ICN", DAY))


def test_codeshare_sale_rows_fold_into_their_operating_flight(sdk_replay) -> None:
    recorded, calls, _ = sdk_replay
    payload = _status()
    assert payload["status"] == "success" and payload["source"] == "incheon_flight_status"
    assert payload["error_message"] is None
    assert calls == [("getPassengerDeparturesDeOdp", "1"), ("getPassengerArrivalsDeOdp", "1")]
    rows = recorded["departure"] + recorded["arrival"]
    # 판매편(Slave)은 대표 운항편(Master) 마커 하나에 모이고, 모든 원천 편명이 남는다.
    assert len(payload["items"]) == sum(row["codeshare"] == "Master" for row in rows)
    assert sorted(n for item in payload["items"] for n in item["codeshare_flight_numbers"]) == sorted(
        row["flightId"] for row in rows)

    qr = next(item for item in payload["items"] if "QR859" in item["codeshare_flight_numbers"])
    assert qr["codeshare_flight_numbers"] == ["AH4917", "AT5713", "BA2293", "IB6329", "LA6037", "OZ6889", "QR859"]
    assert qr["flight_number"] == " / ".join(qr["codeshare_flight_numbers"])
    assert (qr["origin_airport"], qr["destination_airport"]) == ("인천", "도하")
    assert qr["scheduled_at"].isoformat() == "2026-12-01T15:20:00+00:00"
    assert qr["estimated_at"].isoformat() == "2026-12-01T15:12:00+00:00"
    assert qr["marker_at"] == qr["estimated_at"]
    assert qr["status"] == "출발" and qr["line_type"] == "I"

    cx = next(item for item in payload["items"] if "CX426" in item["codeshare_flight_numbers"])
    assert (cx["direction"], cx["origin_airport"], cx["destination_airport"]) == ("arrival", "홍콩", "인천")
    assert next(item for item in payload["items"] if item["flight_number"] == "HU450")["status"] is None


def test_unrelated_flights_with_the_same_time_and_place_stay_separate(sdk_replay) -> None:
    """7C1401과 OZ132는 둘 다 06:24 후쿠오카행이다. 예전 시각·노선 추정 묶음은 둘을 한 마커로 합쳤다."""
    fukuoka = [item for item in _status()["items"] if item["destination_airport"] == "후쿠오카"]
    assert sorted(item["codeshare_flight_numbers"] for item in fukuoka) == [
        ["7C1401"], ["EY8457", "KE5481", "NH6962", "OZ132"]]
    assert len({item["marker_at"] for item in fukuoka}) == 1


def test_all_pages_are_read(sdk_replay) -> None:
    recorded, calls, page_size = sdk_replay
    page_size["value"] = 10  # 서버가 페이지 크기를 줄여도(요청은 1000) 끝까지 읽는다.
    payload = _status()
    assert payload["status"] == "success"
    departures = len(recorded["departure"])
    assert [call for call in calls if call[0] == "getPassengerDeparturesDeOdp"] == [
        ("getPassengerDeparturesDeOdp", str(page)) for page in range(1, (departures + 9) // 10 + 1)]


@pytest.mark.parametrize(("fault", "flight"), [
    ("orphan_slave", "BA2293"), ("missing_schedule", "HU450"), ("unknown_role", "BA2293"),
])
def test_row_faults_do_not_fail_the_day(sdk_replay, fault, flight) -> None:
    """행 하나의 이탈은 라이브러리가 그 행만 버리거나(편명·예정시각 없음) 자기 마커로 둔다(대표 없는 판매편)."""
    recorded, _calls, _ = sdk_replay
    row = next(row for row in recorded["departure"] if row["flightId"] == flight)
    if fault == "orphan_slave":
        row["masterflightid"] = "ZZ999"
    elif fault == "missing_schedule":
        row["scheduleDateTime"] = None
    else:
        row["codeshare"] = "Partner"
    payload = _status()
    assert payload["status"] == "success"
    numbers = [item["codeshare_flight_numbers"] for item in payload["items"]]
    if fault == "missing_schedule":
        assert all(flight not in group for group in numbers)
    else:
        assert [flight] in numbers   # 자기 마커
        qr = next(group for group in numbers if "QR859" in group)
        assert flight not in qr and len(qr) == 6


def test_renamed_source_key_surfaces_as_upstream_error_in_the_public_api(client, sdk_replay) -> None:
    """키 이름이 바뀌면(형식 변경) 모든 행이 조용히 버려지는 대신 오늘의 제공기관 실패처럼 upstream_error다."""
    recorded, calls, _ = sdk_replay
    recorded["departure"][:] = [
        {("flightID" if key == "flightId" else key): value for key, value in row.items()}
        for row in recorded["departure"]
    ]
    client.app.state.flight_status_service = FlightStatusService(_settings())
    response = client.get("/v1/flights/status", params={"airport_code": "ICN", "local_date": DAY.isoformat()})
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "upstream_error"
    assert payload["items"] == []
    assert payload["error_message"].startswith("비행편 API 응답을 읽지 못했습니다: IIAC")
    assert "offline-only-key" not in response.text
    assert calls == [("getPassengerDeparturesDeOdp", "1")]
    # 실패는 짧게 캐시한다: 다음 방문이 제공기관을 다시 부르지 않는다.
    client.get("/v1/flights/status", params={"airport_code": "ICN", "local_date": DAY.isoformat()})
    assert calls == [("getPassengerDeparturesDeOdp", "1")]


def test_public_api_serializes_incheon_markers_without_new_fields(client, sdk_replay) -> None:
    recorded, _calls, _ = sdk_replay
    client.app.state.flight_status_service = FlightStatusService(_settings())
    response = client.get("/v1/flights/status", params={"airport_code": "ICN", "local_date": DAY.isoformat()})
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "success"
    assert set(payload["items"][0]) == {
        "airport_code", "direction", "flight_number", "codeshare_flight_numbers", "airline", "scheduled_at",
        "estimated_at", "marker_at", "origin_airport", "destination_airport", "status", "line_type",
    }
    assert "offline-only-key" not in response.text
    assert deepcopy(payload) == client.get(
        "/v1/flights/status", params={"airport_code": "ICN", "local_date": DAY.isoformat()}).json()
