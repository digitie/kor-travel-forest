"""실시간 돌발 급감 보류와 실제 감소 승격의 수집·export 계약."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from app.core.time_utils import serialize_utc
from app.models import RawApiResponse, ForestCollectionState
from app.services.forest_collection import INCIDENT_SOURCE, LiveForestProvider
from test_service_exports import HEADERS, _incident, _run, _set_state, export_client  # noqa: F401

BASE = datetime(2026, 12, 12, 12, tzinfo=UTC)
ACTIVE = "/v1/service/exports/highway-incidents/active"


@pytest.fixture
def collector(export_client, monkeypatch):
    clock = [BASE]
    monkeypatch.setattr("app.services.forest_collection.now_utc", lambda: clock[0])
    monkeypatch.setattr("app.service_exports.now_utc", lambda: clock[0])
    service = export_client.app.state.forest_collection_service
    provider = LiveForestProvider.__new__(LiveForestProvider)
    provider.settings = service.settings
    provider.enabled_sources = (INCIDENT_SOURCE,)
    provider.krex = SimpleNamespace(traffic=SimpleNamespace(), aclose=AsyncMock())
    service.provider = provider
    incidents = tuple(_incident(i, f"시험 {i}") for i in range(350))

    def page(result, *, reported_size):
        if isinstance(result, Exception):
            return result
        items = incidents[:result] if isinstance(result, int) else incidents[result]
        return SimpleNamespace(items=items, total_count=len(items), page_no=1, num_of_rows=reported_size)

    def collect(minute, *responses, tick=None, force=False, scheduled=True):
        clock[0] = BASE + timedelta(minutes=minute)
        incident = AsyncMock(side_effect=[
            page(response, reported_size=1000 if index == 0 else 100)
            for index, response in enumerate(responses)
        ])
        provider.krex.traffic.incident = incident

        async def run(session):
            if force:
                await _set_state(session, INCIDENT_SOURCE, next_due_at=None)
            scheduled_at = BASE + timedelta(minutes=tick if tick is not None else minute) if scheduled else None
            return await service.collect(
                session, trigger="dagster_highway" if scheduled else "manual",
                scope="highway", scheduled_at=scheduled_at,
            )

        result = _run(export_client, run)
        assert [call.kwargs for call in incident.await_args_list] == [
            {"page_no": 1, "num_of_rows": 1000},
        ] * len(responses)
        return result

    def active(minute=None):
        if minute is not None:
            clock[0] = BASE + timedelta(minutes=minute)
        return export_client.get(ACTIVE, headers=HEADERS)

    def recorded():
        async def read(session):
            state = (await session.scalars(select(ForestCollectionState).where(
                ForestCollectionState.source == INCIDENT_SOURCE,
            ))).one()
            receipts = (await session.scalars(select(RawApiResponse).where(
                RawApiResponse.source == INCIDENT_SOURCE,
            ).order_by(RawApiResponse.id))).all()
            return state, receipts
        return _run(export_client, read)

    return collect, active, recorded


def _confirmations(result):
    return result["incident_shrink_hold"]["confirmations"]


def test_holds_97_twice_and_recovery_publishes_330_with_numeric_evidence(collector):
    collect, active, recorded = collector
    assert collect(0, 350)["status"] == "success"
    first = active().json()
    held = collect(5, 97, 97)
    assert held["status"] == "skipped" and held["skip_reason"] == "incident_shrink_hold"
    assert held["errors"] == [] and held["raw_response_count"] == 1 and _confirmations(held) == 1
    response = active()
    assert response.status_code == 200
    assert response.json()["items"] == first["items"] and response.json()["collected_at"] == first["collected_at"]

    state, receipts = recorded()
    assert state.last_error is None and serialize_utc(state.last_success_at) == BASE
    assert [row.parse_status for row in receipts] == ["received", "held"]
    evidence = receipts[-1].request_params_json["incident_guard"]
    assert [attempt["page_count"] for attempt in evidence["envelopes"]] == [1, 1]
    assert [attempt["pages"] for attempt in evidence["envelopes"]] == [
        [{"provider_count": 97, "page_no": 1, "num_of_rows": 1000, "parsed_rows": 97}],
        [{"provider_count": 97, "page_no": 1, "num_of_rows": 100, "parsed_rows": 97}],
    ]
    assert all(type(attempt["duration_ms"]) is int and attempt["duration_ms"] >= 0
               for attempt in evidence["envelopes"])

    assert collect(10, 97, 330)["status"] == "success"
    assert len(active().json()["items"]) == 330
    assert _confirmations(collect(15, 97, 97)) == 1  # 복구된 정상 시도가 streak를 끊는다.
    assert len(active().json()["items"]) == 330


def test_third_distinct_scheduled_confirmation_promotes_120(collector):
    collect, active, recorded = collector
    assert collect(0, 350)["status"] == "success"
    assert _confirmations(collect(5, 120, 120)) == 1
    assert _confirmations(collect(6, 120, 120, tick=5, force=True)) == 1
    assert _confirmations(collect(7, 120, 120, scheduled=False, force=True)) == 1
    assert _confirmations(collect(10, 120, 120, force=True)) == 2
    assert len(active().json()["items"]) == 350

    assert collect(15, 120, 120)["status"] == "success"
    assert len(active().json()["items"]) == 120
    state, receipts = recorded()
    assert serialize_utc(state.last_success_at) == BASE + timedelta(minutes=15)
    assert receipts[-1].parse_status == "received"
    assert receipts[-1].request_params_json["incident_guard"]["confirmations"] == 3
    assert collect(20, 120)["status"] == "success"  # 새 승인 집합이 다음 기준이다.


def test_failed_run_resets_the_streak_and_empty_path_still_fails_closed(collector):
    collect, active, recorded = collector
    assert collect(0, 350)["status"] == "success"
    assert _confirmations(collect(5, 120, 120)) == 1
    assert _confirmations(collect(10, 120, 120)) == 2
    assert collect(15, 0, 0)["status"] == "failed"
    previous, _ = recorded()
    assert "empty incident set" in previous.last_error
    assert active().json()["code"] == "EXPORT_INCIDENTS_NOT_CURRENT"

    assert _confirmations(collect(21, 120, 120, tick=20)) == 1
    current, receipts = recorded()
    assert current.last_error == previous.last_error
    assert serialize_utc(current.last_success_at) == BASE
    assert [row.parse_status for row in receipts] == ["received", "held", "held", "failed", "held"]


def test_schedule_lag_can_cross_the_unchanged_30_minute_export_boundary(collector):
    collect, active, recorded = collector
    assert collect(0, 350)["status"] == "success"
    assert _confirmations(collect(12, 120, 120, tick=10)) == 1
    assert _confirmations(collect(23, 120, 120, tick=20)) == 2
    current, _ = recorded()
    assert serialize_utc(current.next_due_at) == BASE + timedelta(minutes=24, seconds=30)
    assert current.last_error is None and serialize_utc(current.last_success_at) == BASE
    at_limit = active(30)
    assert at_limit.status_code == 200 and len(at_limit.json()["items"]) == 350
    expired = active(30 + 1 / 60)
    assert expired.status_code == 503 and expired.json()["code"] == "EXPORT_INCIDENTS_NOT_CURRENT"
    assert collect(32, 120, 120, tick=30)["status"] == "success"
    assert len(active().json()["items"]) == 120


def test_same_size_disjoint_retry_does_not_qualify_as_confirmation(collector):
    collect, active, _ = collector
    assert collect(0, 350)["status"] == "success"
    assert _confirmations(collect(5, 120, slice(150, 270))) == 0
    assert len(active().json()["items"]) == 350


def test_recent_accepted_baseline_resists_stepwise_shrink(collector):
    collect, active, _ = collector
    assert collect(0, 350)["status"] == "success"
    assert collect(5, 350)["status"] == "success"
    assert collect(10, 220)["status"] == "success"
    held = collect(15, 135, 135)
    assert held["incident_shrink_hold"] == {"item_count": 135, "baseline": 350, "confirmations": 1}
    assert len(active().json()["items"]) == 220


def test_short_retry_after_timeout_does_not_count_as_two_matching_responses(collector):
    from krex import KrexTimeoutError

    collect, active, recorded = collector
    assert collect(0, 350)["status"] == "success"
    assert _confirmations(collect(5, 120, 120)) == 1
    assert _confirmations(collect(10, KrexTimeoutError("timeout"), 120)) == 0
    state, receipts = recorded()
    assert serialize_utc(state.last_success_at) == BASE
    assert receipts[-1].parse_status == "held"
    attempts = receipts[-1].request_params_json["incident_guard"]["envelopes"]
    assert [attempt["page_count"] for attempt in attempts] == [0, 1]
    assert len(active().json()["items"]) == 350
    assert _confirmations(collect(15, 120, 120)) == 1
