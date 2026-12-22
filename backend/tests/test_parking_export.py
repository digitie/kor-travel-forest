"""공항 주차장 source별 완결 receipt와 작은 typed current의 API 회귀."""

# ruff: noqa: F811

import json
from dataclasses import replace
from datetime import timedelta

from sqlalchemy import func, select, update

from app.core.time_utils import now_utc
from app.models import CollectionRun, ParkingCurrent, ParkingSnapshot, ReferenceExportState
from app.services.collection import CollectionService, FixturePublicDataClient
from app.services.parking_exports import KIND, parking_scope
from test_bus_export import PoolCounter
from test_service_exports import HEADERS, _run, export_client  # noqa: F401

PATH = "/v1/service/exports/parking/current"


class Fixture(FixturePublicDataClient):
    empty_kac = False
    missing_proof = False
    calls = 0
    pool = None
    subset = None
    bad_source = None
    bad_kind = None
    timestamp_variant = None
    kac_row_variant = None
    last_kac_body = None
    # KAC에서 망가뜨릴 행 수. 1행(10%)은 격리 대상, 3행(30%)은 원천 전체 거부(PARKING_MAX_INVALID_RATIO 20%).
    bad_rows = 1

    def __init__(self):
        self.moment = now_utc() + timedelta(hours=9)

    async def fetch_kac_parking(self):
        self.calls += 1
        if self.pool:
            # PG advisory lease connection 하나는 owner context의 종료까지 유지한다.
            assert self.pool.checkedout() <= 1
        response = await super().fetch_kac_parking()
        rows = json.loads(response.body_text)
        now = self.moment
        for row in rows:
            row["parkingGetdate"] = now.strftime("%Y-%m-%d")
            row["parkingGettime"] = now.strftime("%H:%M:%S")
        for bad in rows[:self.bad_rows]:
            if self.bad_source == "kac_parking":
                bad["parkingIstay" if self.bad_kind == "count" else "parkingGetdate"] = "upstream error"
            # SDK 해석은 되지만(용량 0) 또는 식별되지 않아(미매핑 공항) Map current 승격에서 거절하는 원천 행.
            if self.kac_row_variant == "zero_capacity":
                bad["parkingFullSpace"] = "0"
            elif self.kac_row_variant == "unmapped_airport":
                bad["aprKor"], bad["aprEng"] = "미매핑공항", "UNMAPPED AIRPORT"
        if self.subset is not None:
            rows = rows[:self.subset]
        if self.empty_kac:
            rows = []
        self.last_kac_body = json.dumps(rows)
        return replace(response, body_text=self.last_kac_body,
                       completion=None if self.missing_proof else {"complete": True, "item_count": len(rows)})

    async def fetch_incheon_parking(self):
        response = await super().fetch_incheon_parking()
        rows = json.loads(response.body_text)
        now = self.moment
        for row in rows:
            row["datetm"] = now.strftime("%Y-%m-%d %H:%M")
            if self.timestamp_variant is not None:
                row["datetm"] = now.replace(second=20).strftime(self.timestamp_variant)
        if self.bad_source == "incheon_parking":
            rows[0]["parking" if self.bad_kind == "count" else "datetm"] = "upstream error"
        return replace(response, body_text=json.dumps(rows))


def service(c, client=None):
    settings = c.app.state.settings
    settings.forest_map_current_enabled = True
    settings.enable_fee_collection = False
    settings.enable_incheon_fee_collection = False
    return CollectionService(settings, client=client or Fixture())


def test_parking_current_replay_and_frozen_pagination(export_client):
    c = export_client
    client = Fixture()
    collector = service(c, client)
    assert c.get(PATH).status_code == 404
    assert c.get(PATH, headers=HEADERS).status_code == 503
    async def collect(s):
        result = await collector.collect(s)
        assert result["status"] == "success", result
        return await s.scalar(select(func.count()).select_from(ParkingSnapshot))
    count = _run(c, collect)
    assert count >= 12
    first = c.get(PATH, headers=HEADERS, params={"limit": 3})
    assert first.status_code == 200, first.text
    data = first.json()
    assert data["total_count"] == 12
    assert data["meta"]["source_status"] == "ok"
    assert first.headers["content-encoding"] == "gzip"
    assert c.get(PATH, headers={**HEADERS, "If-None-Match": first.headers["etag"]}, params={"limit": 3}).status_code == 304
    assert all(item["location_source"] == "airport_anchor" for item in data["items"])
    async def update_current(s):
        await s.execute(update(ParkingCurrent).values(available_spaces=7))
    _run(c, update_current)
    items = list(data["items"])
    cursor = data["next_cursor"]
    while cursor:
        page = c.get(PATH, headers=HEADERS, params={"limit": 3, "cursor": cursor})
        assert page.status_code == 200, page.text
        items.extend(page.json()["items"])
        cursor = page.json()["next_cursor"]
    assert len(items) == 12 and len({row["natural_key"] for row in items}) == 12
    assert all(row["available_spaces"] != 7 for row in items)
    assert c.get(PATH, headers=HEADERS).json()["items"][0]["available_spaces"] == 7
    assert c.get(PATH, headers=HEADERS, params={"limit": 5001}).status_code == 422
    assert c.get(PATH, headers=HEADERS, params={"limit": 2, "cursor": data["next_cursor"]}).status_code == 422
    # 같은 timestamp raw를 replay해도 current와 성공 membership은 계속 존재한다.
    assert _run(c, collect) == count
    assert c.get(PATH, headers=HEADERS).status_code == 200


def test_empty_source_retry_preserves_other_success_and_stale_head(export_client):
    c = export_client
    client = Fixture()
    collector = service(c, client)
    _run(c, lambda s: collector.collect(s))
    async def before(s):
        head = await s.get(ReferenceExportState, (KIND, parking_scope(c.app.state.settings, "kac_parking")))
        return head.generation
    generation = _run(c, before)
    client.empty_kac = True
    client.pool = PoolCounter(c.app.state.engine)
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success"
    assert client.calls == 3
    assert _run(c, before) == generation
    page = c.get(PATH, headers=HEADERS)
    assert page.status_code == 200, page.text
    assert page.json()["total_count"] == 12 and page.json()["meta"]["source_status"] == "stale"
    async def native(s):
        run = await s.scalar(select(CollectionRun).order_by(CollectionRun.id.desc()).limit(1))
        return run.status
    assert _run(c, native) == "partial_success"


def test_unverified_raw_list_cannot_publish_parking_current(export_client):
    c = export_client
    client = Fixture()
    client.missing_proof = True
    collector = service(c, client)
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success" and client.calls == 2
    assert c.get(PATH, headers=HEADERS).status_code == 503


def test_rapid_shrink_reconfirmed_still_preserves_success_membership(export_client):
    c = export_client
    client = Fixture()
    collector = service(c, client)
    _run(c, lambda s: collector.collect(s))
    client.subset = 2
    assert _run(c, lambda s: collector.collect(s))["status"] == "partial_success"
    assert client.calls == 3
    page = c.get(PATH, headers=HEADERS)
    assert page.status_code == 200 and page.json()["total_count"] == 12
    assert page.json()["meta"]["source_status"] == "stale"


def test_late_history_failure_rolls_back_pointer_and_success_head(export_client):
    import pytest
    c = export_client
    client = Fixture()
    collector = service(c, client)
    _run(c, lambda s: collector.collect(s))
    async def generation(s):
        head = await s.get(ReferenceExportState, (KIND, parking_scope(c.app.state.settings, "kac_parking")))
        return head.generation
    before = _run(c, generation)
    original = collector._store_observations
    async def fail_late(s, run_id, rows, **kwargs):
        if rows[0].source == "incheon_parking":
            raise RuntimeError("fixture late source store failure")
        return await original(s, run_id, rows, **kwargs)
    collector._store_observations = fail_late
    with pytest.raises(RuntimeError):
        _run(c, lambda s: collector.collect(s))
    assert _run(c, generation) == before
    assert c.get(PATH, headers=HEADERS).json()["total_count"] == 12


def test_map_collector_consumes_public_sdk_complete_receipt(test_settings):
    import asyncio
    from types import SimpleNamespace
    from unittest.mock import patch
    from app.services.collection import KrairportPublicDataClient
    from test_collection_service import _mock_krairport_client
    test_settings.forest_map_current_enabled = True
    test_settings.data_go_kr_service_key = "fixture"
    mock = _mock_krairport_client(parking_raw_set=SimpleNamespace(
        items=({"floor": "시험"},), total_count=1, page_count=1,
        page_size=100, wire_page_metadata=True,
    ))
    with patch("app.services.collection.KrairportClient", return_value=mock):
        response = asyncio.run(KrairportPublicDataClient(test_settings).fetch_incheon_parking())
    assert response.completion["complete"] and response.completion["item_count"] == 1
    mock.__aenter__.return_value.parking_raw_set.assert_awaited_once_with(
        provider="iiac", page_size=100, max_pages=20,
    )


import pytest


@pytest.mark.parametrize("source", ["kac_parking", "incheon_parking"])
@pytest.mark.parametrize("kind", ["count", "timestamp"])
def test_bad_source_values_retry_then_preserve_head_and_failed_raw(export_client, source, kind):
    from app.models import RawApiResponse
    c = export_client
    client = Fixture()
    collector = service(c, client)
    _run(c, lambda s: collector.collect(s))
    async def head_generation(s):
        head = await s.get(ReferenceExportState, (KIND, parking_scope(c.app.state.settings, source)))
        return head.generation
    before = _run(c, head_generation)
    client.bad_source, client.bad_kind = source, kind
    client.bad_rows = 3  # 인천 2행 중 1행(50%)·KAC 10행 중 3행(30%) 모두 격리 상한을 넘는다.
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success"
    assert _run(c, head_generation) == before
    page = c.get(PATH, headers=HEADERS)
    assert page.status_code == 200 and page.json()["total_count"] == 12
    assert page.json()["meta"]["source_status"] == "stale"
    async def raw_count(s):
        return await s.scalar(select(func.count()).select_from(RawApiResponse).where(
            RawApiResponse.source == source, RawApiResponse.parse_status == "failed"))
    assert _run(c, raw_count) == 2
    # 거절 사유가 SDK 해석 오류의 이름·메시지로 남는다(원문 값 없음). 예전에는 삼켜서 건수만 보였다.
    async def failed_errors(s):
        return list((await s.scalars(select(RawApiResponse.parse_error).where(
            RawApiResponse.source == source, RawApiResponse.parse_status == "failed"))).all())
    expected = "parking count" if kind == "count" else "timestamp"
    for message in _run(c, failed_errors):
        assert message.startswith(f"{source}: ") and "대표 사유(" in message
        assert "KrairportParseError: " in message and expected in message and "upstream error" not in message
    assert any(item.startswith(f"{source}: ") and "KrairportParseError" in item for item in result["errors"])


def test_live_blocked_runs_keep_marker_and_never_call_kac_twice(export_client):
    from app.services.collection import KrairportPublicDataClient, UPSTREAM_RATE_LIMIT_MARKER
    class LiveFixture(Fixture, KrairportPublicDataClient):
        pass
    c = export_client
    client = LiveFixture()
    collector = service(c, client)
    assert collector.client_mode == "live"
    async def previous_failure(s):
        now = now_utc()
        s.add(CollectionRun(started_at=now, finished_at=now, status="partial_success", trigger="dagster_airport",
                            error_message=f"kac_parking API error 99: {UPSTREAM_RATE_LIMIT_MARKER}"))
    _run(c, previous_failure)
    for _ in range(2):
        result = _run(c, lambda s: collector.collect(s))
        assert result["status"] == "partial_success"
        assert UPSTREAM_RATE_LIMIT_MARKER in " ".join(result["errors"])
        async def blocked(s):
            return (await collector.get_upstream_rate_limit_state(s)).is_blocked
        assert _run(c, blocked)
    assert client.calls == 0


@pytest.mark.parametrize("format", ["%Y%m%d%H%M%S", "%Y-%m-%d %H:%M:%S"])
def test_current_uses_canonical_seconds_while_legacy_history_stays_unchanged(export_client, format):
    c = export_client
    client = Fixture()
    client.timestamp_variant = format
    collector = service(c, client)
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "success", result
    async def clocks(s):
        current = list((await s.scalars(select(ParkingCurrent.observed_at).where(
            ParkingCurrent.source == "incheon_parking"))).all())
        history = list((await s.scalars(select(ParkingSnapshot.observed_at).where(
            ParkingSnapshot.collection_run_id == result["collection_run_id"],
            ParkingSnapshot.source == "incheon_parking"))).all())
        return current, history
    current, history = _run(c, clocks)
    assert len(current) == len(history) == 2
    assert all(value.second == 20 for value in current)
    assert all(value.second == 0 for value in history)
    page = c.get(PATH, headers=HEADERS)
    assert page.status_code == 200, page.text
    from datetime import datetime
    assert all(datetime.fromisoformat(item["observed_at"]).second == 20
               for item in page.json()["items"] if item["source"] == "incheon_parking")


@pytest.mark.parametrize("variant", ["zero_capacity", "unmapped_airport"])
def test_strict_current_rejection_still_stores_flag_off_history(export_client, variant):
    """엄격 검증은 current 승격에만 건다 — 거절된 원천의 이번 이력은 SDK가 해석한 행만큼 남는다."""
    from app.services.parking_records import parse_parking_history_rows, source_items
    c = export_client
    settings = c.app.state.settings
    client = Fixture()
    client.moment -= timedelta(minutes=10)  # 두 번째 수집의 이력이 중복 skip되지 않게 관측시각을 나눈다.
    collector = service(c, client)
    assert _run(c, lambda s: collector.collect(s))["status"] == "success"
    async def head_generation(s):
        head = await s.get(ReferenceExportState, (KIND, parking_scope(settings, "kac_parking")))
        return head.generation
    before = _run(c, head_generation)
    client.moment += timedelta(minutes=10)
    client.kac_row_variant = variant
    client.bad_rows = 3  # 격리 상한(20%)을 넘겨 원천 전체 거부 경로를 본다.
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success", result
    assert client.calls == 3  # 엄격 거절 재시도만 있고 이력용 추가 호출은 없다.
    assert _run(c, head_generation) == before
    page = c.get(PATH, headers=HEADERS)
    assert page.status_code == 200 and page.json()["total_count"] == 12
    assert page.json()["meta"]["source_status"] == "stale"
    expected = len(parse_parking_history_rows("kac_parking", source_items(client.last_kac_body),
                                              allowed_airport_codes=settings.supported_airport_codes))
    async def stored(s):
        return await s.scalar(select(func.count()).select_from(ParkingSnapshot).where(
            ParkingSnapshot.collection_run_id == result["collection_run_id"],
            ParkingSnapshot.source == "kac_parking"))
    assert expected > 0 and _run(c, stored) == expected


def test_history_only_store_failure_does_not_abort_failure_marking(export_client):
    """거절 원천의 이력 전용 저장이 실패해도 수집은 이어지고 그 원천의 실패 기록은 남는다."""
    c = export_client
    settings = c.app.state.settings
    client = Fixture()
    client.moment -= timedelta(minutes=10)
    collector = service(c, client)
    assert _run(c, lambda s: collector.collect(s))["status"] == "success"
    client.moment += timedelta(minutes=10)
    client.kac_row_variant = "zero_capacity"
    client.bad_rows = 3
    original = collector._store_observations
    async def failing_history_only(session, run_id, rows, *, lot_ids=None):
        if lot_ids is None:
            raise RuntimeError("history store boom")
        return await original(session, run_id, rows, lot_ids=lot_ids)
    collector._store_observations = failing_history_only
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success", result
    async def state(s):
        head = await s.get(ReferenceExportState, (KIND, parking_scope(settings, "kac_parking")))
        stored = await s.scalar(select(func.count()).select_from(ParkingSnapshot).where(
            ParkingSnapshot.collection_run_id == result["collection_run_id"],
            ParkingSnapshot.source == "kac_parking"))
        return head.last_error, stored
    assert _run(c, state) == ("source_failed", 0)


@pytest.mark.parametrize("variant", ["timestamp", "zero_capacity", "unmapped_airport"])
def test_single_bad_row_is_isolated_and_membership_is_preserved(export_client, variant):
    """KAC 한 행(10%)의 결함은 그 행만 격리한다. 정상 행은 승격하고, 격리 행이 가리키는 주차장은 직전 current 그대로
    유지한다. 용량 0(폐쇄)과 다른 공항으로 바뀐 행은 같은 주차장으로 볼 수 없어 넘기지 않는다(식별자 기준)."""
    c = export_client
    settings = c.app.state.settings
    client = Fixture()
    client.moment -= timedelta(minutes=10)
    collector = service(c, client)
    assert _run(c, lambda s: collector.collect(s))["status"] == "success"
    async def head(s):
        state = await s.get(ReferenceExportState, (KIND, parking_scope(settings, "kac_parking")))
        return state.generation, state.last_error, sorted(state.member_ids)
    before_generation, _, before_members = _run(c, head)
    client.moment += timedelta(minutes=10)
    if variant == "timestamp":
        client.bad_source, client.bad_kind = "kac_parking", "timestamp"
    else:
        client.kac_row_variant = variant
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success", result
    assert result["isolated_rows"] == 1
    assert client.calls == 2  # 결정적 행 결함은 재호출하지 않는다.
    assert any("isolated invalid rows (received_rows=10, parsed_rows=9, invalid_rows=1)" in item
               for item in result["errors"])
    generation, last_error, members = _run(c, head)
    assert generation != before_generation and last_error is None
    carried = variant == "timestamp"
    if carried:
        assert members == before_members  # 격리된 주차장도 membership에서 빠지지 않는다.
    else:
        assert len(members) == len(before_members) - 1 and set(members) < set(before_members)
    page = c.get(PATH, headers=HEADERS)
    assert page.status_code == 200 and page.json()["total_count"] == (12 if carried else 11)
    assert page.json()["meta"]["source_status"] == "ok"
    async def history(s):
        return await s.scalar(select(func.count()).select_from(ParkingSnapshot).where(
            ParkingSnapshot.collection_run_id == result["collection_run_id"],
            ParkingSnapshot.source == "kac_parking"))
    # 이력은 SDK가 해석한 행을 행 단위로 남긴다. 용량 0 행은 유효한 관측이라 남고, 깨진 시각 행(예전에는 수집 시각으로
    # 채웠다)과 미매핑 공항 행은 빠진다.
    assert _run(c, history) == (10 if variant == "zero_capacity" else 9)


def test_isolated_row_is_not_carried_when_previous_value_is_old(export_client):
    """직전 current가 유지 상한(1시간)보다 오래됐으면 격리된 주차장을 오래된 값으로 남기지 않는다."""
    c = export_client
    client = Fixture()
    client.moment -= timedelta(hours=2)
    collector = service(c, client)
    assert _run(c, lambda s: collector.collect(s))["status"] == "success"
    client.moment += timedelta(hours=2)
    client.bad_source, client.bad_kind = "kac_parking", "timestamp"
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success" and result["isolated_rows"] == 1
    assert c.get(PATH, headers=HEADERS).json()["total_count"] == 11


def test_isolation_does_not_hide_real_disappearance(export_client):
    """실제로 사라진 주차장은 넘기지 않고, 격리 행이 가리키는 주차장만 넘긴다(건수가 아니라 식별자 기준)."""
    c = export_client
    client = Fixture()
    collector = service(c, client)
    assert _run(c, lambda s: collector.collect(s))["status"] == "success"
    client.subset = 9  # 1개 소멸
    client.bad_source, client.bad_kind = "kac_parking", "timestamp"  # + 1개 격리(식별 가능)
    result = _run(c, lambda s: collector.collect(s))
    assert result["status"] == "partial_success" and result["isolated_rows"] == 1
    # 12 - 소멸 1 = 11: 격리 주차장은 유지, 사라진 주차장은 빠진다(옛 건수 기준은 둘 다 뺐다).
    assert c.get(PATH, headers=HEADERS).json()["total_count"] == 11


def test_unparsable_incheon_row_is_still_carried_by_its_lot_identity(export_client):
    """사후 리뷰 P2: 시각이 깨져 기존 parser가 행 전체를 해석하지 못해도 주차장(floor)은 식별되므로 직전 값을 넘긴다."""
    from app.services.parking_records import parking_row_identity, reported_capacity_is_zero

    assert parking_row_identity({"floor": "T1 단기주차장", "datetm": "upstream error"}, kac=False) == ("ICN", "icn-t1-단기주차장")
    assert parking_row_identity({"aprKor": "미매핑공항", "aprEng": "UNMAPPED"}, kac=True) is None
    assert reported_capacity_is_zero({"parkingFullSpace": "0"}, kac=True)
    assert not reported_capacity_is_zero({"parkingFullSpace": "-"}, kac=True)
    assert not reported_capacity_is_zero({"parkingarea": "N/A"}, kac=False)


@pytest.mark.parametrize("broken,expected_failed", [
    (set(), 0),
    ({"incheon_parking"}, 1),
    ({"kac_parking", "incheon_parking"}, 2),
])
def test_result_counts_failed_parking_sources_apart_from_history_progress(export_client, broken, expected_failed):
    """주차 원천이 전부 실패한 실행을 Dagster가 부분 성공과 가르도록 시도·실패 원천 수를 결과에 싣는다.

    KAC는 격리 상한을 넘는 응답(거절 원천의 이력 전용 저장은 남는다 — `snapshot_count>0`), 인천은 호출 예외로
    실패시킨다. 이력 저장·요금은 원천 성공으로 세지 않는다(소유자 결정 2026-11-24: 전량 실패는 실패).
    """
    class Broken(Fixture):
        async def fetch_incheon_parking(self):
            if "incheon_parking" in broken:
                raise RuntimeError("fixture incheon outage")
            return await super().fetch_incheon_parking()

    c = export_client
    client = Broken()
    client.moment -= timedelta(minutes=10)
    collector = service(c, client)
    if "kac_parking" in broken:
        client.kac_row_variant, client.bad_rows = "zero_capacity", 3  # 격리 상한(20%)을 넘겨 원천 전체 거부
    result = _run(c, lambda s: collector.collect(s))
    assert result["parking_sources_total"] == 2
    assert result["parking_sources_failed"] == expected_failed
    assert result["status"] == ("partial_success" if broken else "success"), result
    if "kac_parking" in broken:
        # 거절된 KAC 원천도 이력은 남는다 — 이 진척 때문에 예전 판정은 전량 실패를 부분 성공으로 보았다.
        assert result["snapshot_count"] > 0


def test_legacy_path_counts_parking_sources_by_response(export_client):
    """플래그 OFF 경로(`forest_map_current_enabled=False`)도 시도·실패 원천 수를 싣는다(성공 = 응답 수신)."""
    class Broken(Fixture):
        broken: set[str] = set()

        async def fetch_kac_parking(self):
            if "kac_parking" in self.broken:
                raise RuntimeError("fixture kac outage")
            return await super().fetch_kac_parking()

        async def fetch_incheon_parking(self):
            if "incheon_parking" in self.broken:
                raise RuntimeError("fixture incheon outage")
            return await super().fetch_incheon_parking()

    c = export_client
    client = Broken()
    collector = service(c, client)
    collector.settings.forest_map_current_enabled = False
    try:
        for broken, failed in ((set(), 0), ({"incheon_parking"}, 1), ({"kac_parking", "incheon_parking"}, 2)):
            client.broken = broken
            client.moment += timedelta(minutes=10)
            result = _run(c, lambda s: collector.collect(s))
            assert (result["parking_sources_total"], result["parking_sources_failed"]) == (2, failed), result
    finally:
        collector.settings.forest_map_current_enabled = True


def test_quota_deferred_kac_is_not_an_attempted_source(export_client):
    """이미 걸린 KAC 호출 한도(마감 시각이 있는 유예)로 부르지 않은 KAC는 시도에서 뺀다 — 한도 유예는 장애가 아니다.
    남은 원천(인천)이 실패하면 그것만으로 전량 실패다."""
    from app.services.collection import KrairportPublicDataClient, UPSTREAM_RATE_LIMIT_MARKER

    class LiveFixture(Fixture, KrairportPublicDataClient):
        fail_incheon = False

        async def fetch_incheon_parking(self):
            if self.fail_incheon:
                raise RuntimeError("fixture incheon outage")
            return await super().fetch_incheon_parking()

    c = export_client
    client = LiveFixture()
    collector = service(c, client)

    async def previous_failure(s):
        now = now_utc()
        s.add(CollectionRun(started_at=now, finished_at=now, status="partial_success", trigger="dagster_airport",
                            error_message=f"kac_parking API error 99: {UPSTREAM_RATE_LIMIT_MARKER}"))
    _run(c, previous_failure)
    result = _run(c, lambda s: collector.collect(s))
    assert client.calls == 0
    assert (result["parking_sources_total"], result["parking_sources_failed"]) == (1, 0), result
    client.fail_incheon = True
    result = _run(c, lambda s: collector.collect(s))
    assert (result["parking_sources_total"], result["parking_sources_failed"]) == (1, 1), result
