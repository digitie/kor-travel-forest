"""필드 채움률 품질 게이트(2026-12-02 공공 표준데이터 필드 이름 변경 사고 방어)."""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from datagokr.models import PublicRecreationForest
from kortravelcommon.field_completeness import CompletenessReport as CommonReport
from sqlalchemy import select

from app.core.config import Settings
from app.db.session import create_engine_and_session_factory, init_database
from app.models import CollectionRun, ForestCollectionState, SourceFeature
from app.services.field_completeness import (
    COLLAPSED_RATIO,
    DEGRADED_ERROR_CODE,
    DEGRADED_EVENT,
    REBASELINE_EVENT,
    CompletenessReport,
    FieldCompletenessDegradedError,
    acknowledged_fields,
    evaluate,
)
from app.services.source_feature_types import Fetched
from app.services.source_features import RECREATION_FORESTS, SourceFeatureCollectionService

SECRET = "rest-area-secret-key-0123456789"


# --- 순수 판정 규칙 -------------------------------------------------------------------------------------------------


def _rules(result) -> list[tuple[str, str]]:
    return [(item.field, item.rule) for item in result.degraded]


@pytest.mark.parametrize("checked_at", [
    datetime(2026, 12, 30),
    datetime(2026, 12, 30, 9, tzinfo=timezone(timedelta(hours=9))),
])
def test_report_preserves_storage_metadata_and_next_run(checked_at: datetime) -> None:
    counts = {"empty": (0, 0), "lost": (0, 5), "ack": (0, 5), "drop": (1, 5), "reset": (1, 5)}
    evaluation = evaluate(
        counts, {"empty": 0.9, "drop": 1.0, "reset": 1.0}, previous_streaks={"empty": 1, "reset": 2},
        max_drop=0.3, acknowledged={"ack"},
    )
    report = CompletenessReport("sample", counts, evaluation, 42, blocking=True)
    common = CommonReport("sample", counts, evaluation, 42)
    assert report.blocking
    assert report.summary() == common.summary() == {
        "field_completeness_status": "degraded",
        "field_completeness_degraded": ["lost:all_null", "drop:dropped"],
    }
    stored = json.loads(json.dumps(report.as_json(checked_at=checked_at)))
    assert stored == common.as_json(checked_at=datetime(2026, 12, 30, tzinfo=UTC)) == {
        "status": "degraded",
        "checked_at": "2026-12-30T00:00:00+00:00",
        "fields": {
            "empty": {"populated": 0, "total": 0, "ratio": 0.0},
            "lost": {"populated": 0, "total": 5, "ratio": 0.0},
            "ack": {"populated": 0, "total": 5, "ratio": 0.0},
            "drop": {"populated": 1, "total": 5, "ratio": 0.2},
            "reset": {"populated": 1, "total": 5, "ratio": 0.2},
        },
        "degraded": [
            {"field": "lost", "rule": "all_null", "ratio": 0.0, "baseline": None},
            {"field": "drop", "rule": "dropped", "ratio": 0.2, "baseline": 1.0},
        ],
        "baseline": {"empty": 0.9, "drop": 1.0, "reset": 0.2},
        "streaks": {"empty": 1, "drop": 1},
        "rebaselined": {"reset": {"from": 1.0, "to": 0.2}},
        "acknowledged": ["ack"],
        "baseline_run_id": 42,
    }
    following = evaluate(counts, stored["baseline"], previous_streaks=stored["streaks"],
                         max_drop=0.3, acknowledged={"ack"})
    assert following.baseline == stored["baseline"]
    assert following.streaks == {"empty": 1, "drop": 2}


def test_all_null_field_on_non_empty_batch_is_degraded_without_history() -> None:
    result = evaluate({"route_name": (0, 215), "latitude": (215, 215)}, None, max_drop=0.3)
    assert [(item.field, item.rule, item.baseline) for item in result.degraded] == [("route_name", "all_null", None)]
    # degraded 필드는 기준선에 들어가지 않고, 정상 필드만 기준선이 된다.
    assert result.baseline == {"latitude": 1.0}


def test_populated_field_collapsing_to_near_zero_is_degraded() -> None:
    result = evaluate({"direction": (1, 215)}, {"direction": 0.98}, max_drop=0.99)
    assert 1 / 215 <= COLLAPSED_RATIO
    assert _rules(result) == [("direction", "collapsed")]
    assert result.baseline == {"direction": 0.98}  # 떨어진 값으로 기준선을 바로 바꾸지 않는다
    assert result.streaks == {"direction": 1}


def test_ratio_drop_beyond_configured_amount_is_degraded() -> None:
    result = evaluate({"phone_number": (50, 100)}, {"phone_number": 0.9}, max_drop=0.3)
    assert [(item.field, item.rule, item.ratio, item.baseline) for item in result.degraded] == [
        ("phone_number", "dropped", 0.5, 0.9)]
    # 설정값 이하의 하락은 정상이고 새 기준선이 된다.
    result = evaluate({"phone_number": (65, 100)}, {"phone_number": 0.9}, max_drop=0.3)
    assert result.degraded == ()
    assert result.baseline == {"phone_number": 0.65}
    # 같은 하락도 더 엄격한 설정에서는 degraded다.
    assert _rules(evaluate({"phone_number": (65, 100)}, {"phone_number": 0.9}, max_drop=0.2)) == [
        ("phone_number", "dropped")]


def test_sparse_field_is_not_collapsed_and_empty_batch_is_not_judged() -> None:
    # 기준선이 50% 미만이던 필드가 0에 가깝게 떨어져도 하락 폭이 설정 이하면 정상이다(원래 듬성한 필드).
    result = evaluate({"english_name": (1, 200)}, {"english_name": 0.2}, max_drop=0.3)
    assert result.degraded == () and result.baseline == {"english_name": 0.005}
    result = evaluate({"route_name": (0, 0)}, {"route_name": 1.0}, max_drop=0.3, previous_streaks={"route_name": 1})
    assert result.degraded == () and result.baseline == {"route_name": 1.0} and result.streaks == {"route_name": 1}


def test_baseline_follows_after_consecutive_runs_at_the_new_level() -> None:
    """원천이 정당하게 바뀌면(같은 하락이 N번 연속) N번째 실행에서 기준선을 옮기고 degraded에서 뺀다."""
    baseline, streaks = {"phone_number": 0.9}, None
    rules = []
    for _ in range(4):
        result = evaluate({"phone_number": (40, 100)}, baseline, max_drop=0.3, previous_streaks=streaks,
                          rebaseline_runs=3)
        rules.append(_rules(result))
        baseline, streaks = result.baseline, result.streaks
        if result.rebaselined:
            assert result.rebaselined == {"phone_number": (0.9, 0.4)}
    assert rules == [[("phone_number", "dropped")], [("phone_number", "dropped")], [], []]
    assert baseline == {"phone_number": 0.4} and streaks == {}
    # 중간에 회복하면 연속 횟수가 0으로 돌아간다.
    result = evaluate({"phone_number": (90, 100)}, {"phone_number": 0.9}, max_drop=0.3,
                      previous_streaks={"phone_number": 2})
    assert result.degraded == () and result.streaks == {}


def test_all_null_never_rebaselines_but_can_be_acknowledged() -> None:
    streaks = None
    for _ in range(5):
        result = evaluate({"route_name": (0, 215)}, {"route_name": 1.0}, max_drop=0.3, previous_streaks=streaks,
                          rebaseline_runs=2)
        assert _rules(result) == [("route_name", "all_null")]
        streaks = result.streaks
    # 운영자 확인: 재기만 하고 판정하지 않는다(기준선도 그대로).
    result = evaluate({"route_name": (0, 215)}, {"route_name": 1.0}, max_drop=0.3,
                      acknowledged=frozenset({"route_name"}))
    assert result.degraded == () and result.acknowledged == ("route_name",) and result.baseline == {"route_name": 1.0}


def test_a_small_share_of_unmapped_codes_is_left_to_the_drop_threshold() -> None:
    """표에 없는 원천 코드(컬럼 null)는 결측으로 세지만 따로 degraded를 만들지 않는다.

    운영처럼 일부 행만 표 밖이면 첫 실행(이력 없음)은 판정이 없고, 이력이 있으면 기존 `dropped` 임계치가 판단한다.
    전부가 표 밖이면 `all_null` — 실제 형식 변경이라 맞는 판정이다.
    """
    counts = {"codes.direction": (583, 586), "codes.facility_class": (586, 586), "menus.season": (7290, 7293)}
    assert evaluate(counts, None, max_drop=0.3).degraded == ()
    later = evaluate(counts, {"codes.direction": 1.0, "codes.facility_class": 1.0, "menus.season": 1.0}, max_drop=0.3)
    assert later.degraded == () and later.baseline["codes.direction"] == 0.9949
    assert _rules(evaluate({"codes.direction": (0, 586)}, None, max_drop=0.3)) == [("codes.direction", "all_null")]


def test_run_error_message_keeps_the_gate_text_but_not_other_errors() -> None:
    from app.services.schema_drift import run_error_message

    blocked = FieldCompletenessDegradedError(f"some_source: field completeness degraded: route_name all_null 0% {SECRET}")
    message = run_error_message(blocked, secrets=(SECRET,))
    assert message.startswith("FieldCompletenessDegradedError: some_source: field completeness degraded: route_name")
    assert SECRET not in message
    assert run_error_message(RuntimeError(f"https://x/?serviceKey={SECRET}"), secrets=(SECRET,)) == "RuntimeError"


def test_acknowledged_setting_is_scoped_by_source(test_settings: Settings) -> None:
    settings = test_settings.model_copy(update={"collection_field_completeness_acknowledged_csv":
                                                " some_source:phone_number,krforest_recreation_forests:address ,bad"})
    assert acknowledged_fields(settings, "some_source") == frozenset({"phone_number"})
    assert acknowledged_fields(settings, "some_source_two") == frozenset()


# --- 자연휴양림 수집 통합 --------------------------------------------------------------------------------------------


SOURCE = RECREATION_FORESTS.key


def _settings(test_settings: Settings, **values: object) -> Settings:
    """공용 `test_settings`의 DB(기본 임시 SQLite, CI는 PostgreSQL)를 그대로 쓴다 — JSONB·timestamptz 경로도 시험한다."""
    return test_settings.model_copy(update={"data_go_kr_service_key": SECRET} | values)


def _forest(index: int, *, renamed: bool = False, phone: bool = True) -> PublicRecreationForest:
    """`renamed=True`는 사고 모양: 원천이 필드 이름을 바꿔 파서가 주소·전화·누리집을 None으로 준다."""
    return PublicRecreationForest.model_validate({
        "rcrfrst_nm": f"휴양림{index}", "ctprvn_nm": "경기도", "latitude": 37.0 + index / 1000, "longitude": 127.0,
        "rdnmadr": None if renamed else f"경기도 가평군 {index}", "homepage_url": None if renamed else "https://example.invalid",
        "telephone_number": "02-0000-0000" if phone and not renamed else None, "raw": {"RCRFRST_NM": f"휴양림{index}"},
    })


def _good(count: int = 10, *, phone: int | None = None) -> tuple[PublicRecreationForest, ...]:
    phone = count if phone is None else phone
    return tuple(_forest(index, phone=index < phone) for index in range(count))


def _incident(count: int = 10) -> tuple[PublicRecreationForest, ...]:
    return tuple(_forest(index, renamed=True) for index in range(count))


async def _collect_all(settings: Settings, batches) -> tuple[list[dict], list[CollectionRun], object]:
    engine, session_factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    queue = list(batches)

    async def fetch(_context):
        item = queue.pop(0)
        if isinstance(item, BaseException):
            raise item
        return Fetched(item)

    service = SourceFeatureCollectionService(settings, replace(RECREATION_FORESTS, fetch=fetch))
    results = []
    for _ in batches:
        async with session_factory() as session:
            try:
                results.append(await service.collect(session))
            except Exception as exc:  # noqa: BLE001 — 차단·스키마 변화 테스트가 예외를 따로 확인한다
                results.append({"raised": exc})
    async with session_factory() as session:
        runs = list((await session.scalars(select(CollectionRun).order_by(CollectionRun.id))).all())
    return results, runs, (engine, session_factory)


def test_incident_shape_on_first_run_is_degraded_but_still_stored(test_settings: Settings, caplog) -> None:
    """이력이 없어도(배포 첫날) 선언 필드 100% null은 degraded다 — 이번 사고를 첫날 잡았을 규칙."""
    settings = _settings(test_settings)

    async def run():
        results, runs, (engine, session_factory) = await _collect_all(settings, [_incident()])
        async with session_factory() as session:
            rows = (await session.scalars(select(SourceFeature))).all()
        await engine.dispose()
        return results, runs, rows

    with caplog.at_level(logging.WARNING, logger="app.services.field_completeness"):
        results, runs, rows = asyncio.run(run())
    result = results[0]
    assert result["status"] == "success"  # 기본은 export를 막지 않는다
    assert result["field_completeness_status"] == "degraded"
    assert set(result["field_completeness_degraded"]) == {
        "address:all_null", "phone_number:all_null", "homepage_url:all_null"}
    assert len(rows) == 10
    report = runs[0].field_completeness[SOURCE]
    assert report["status"] == "degraded"
    assert report["fields"]["address"] == {"populated": 0, "total": 10, "ratio": 0.0}
    assert report["fields"]["latitude"]["ratio"] == 1.0
    assert "address" not in report["baseline"] and report["baseline"]["latitude"] == 1.0
    assert any(DEGRADED_EVENT in record.getMessage() and "address all_null" in record.getMessage()
               for record in caplog.records)


def test_incident_after_healthy_history_is_degraded_and_recovery_keeps_baseline(test_settings: Settings) -> None:
    settings = _settings(test_settings)

    async def run():
        results, runs, (engine, _factory) = await _collect_all(settings, [_good(), _incident(), _good()])
        await engine.dispose()
        return results, runs

    results, runs = asyncio.run(run())
    assert [result["field_completeness_status"] for result in results] == ["ok", "degraded", "ok"]
    assert [run.status for run in runs] == ["success", "success", "success"]
    first, second, third = (run.field_completeness[SOURCE] for run in runs)
    assert first["baseline_run_id"] is None and first["baseline"]["address"] == 1.0
    assert second["baseline_run_id"] == runs[0].id
    # 직전 기준선이 채워져 있었어도 100% null은 all_null로 보고한다(규칙이 더 구체적이다).
    assert {item["field"]: (item["rule"], item["baseline"]) for item in second["degraded"]}["address"] == ("all_null", 1.0)
    # degraded 실행은 그 필드의 기준선을 바꾸지 않는다 → 회복 실행은 원래 기준선(1.0)과 비교된다.
    assert second["baseline"]["address"] == 1.0
    assert third["baseline_run_id"] == runs[1].id and third["degraded"] == []


def test_partial_drop_stays_degraded_until_it_recovers(test_settings: Settings) -> None:
    """채움률이 기준선보다 설정값 넘게 떨어진 상태가 이어지면 매 실행 degraded다(경보가 조용히 풀리지 않는다)."""
    settings = _settings(test_settings, collection_field_completeness_max_drop=0.3)

    async def run():
        results, _runs, (engine, _factory) = await _collect_all(
            settings, [_good(10), _good(10, phone=5), _good(10, phone=5), _good(10, phone=9)])
        await engine.dispose()
        return results

    results = asyncio.run(run())
    assert [result["field_completeness_status"] for result in results] == ["ok", "degraded", "degraded", "ok"]
    assert results[1]["field_completeness_degraded"] == ["phone_number:dropped"]


def test_blocking_mode_refuses_degraded_batch_and_keeps_previous_rows(test_settings: Settings) -> None:
    settings = _settings(test_settings, collection_field_completeness_blocking=True)
    healthy, broken = _good(1), _incident(1)

    async def run():
        results, runs, (engine, session_factory) = await _collect_all(settings, [healthy, broken])
        async with session_factory() as session:
            row = await session.scalar(select(SourceFeature))
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == SOURCE))
            snapshot = (row.address, row.last_seen_at, state.last_error, state.last_success_at)
        await engine.dispose()
        return results, runs, snapshot

    results, runs, (address, last_seen, last_error, last_success) = asyncio.run(run())
    assert results[0]["status"] == "success"
    raised = results[1]["raised"]
    assert isinstance(raised, FieldCompletenessDegradedError)
    assert str(raised).startswith(f"{SOURCE}: field completeness degraded") and "address all_null" in str(raised)
    assert [run.status for run in runs] == ["success", "failed"]
    # 실행 기록에 degraded 필드 목록이 남는다(#329 `run_error_message`의 허용 목록 `OWN_MESSAGE_ERRORS`).
    assert runs[1].error_message == last_error
    assert runs[1].error_message.startswith(f"FieldCompletenessDegradedError: {SOURCE}: field completeness degraded")
    assert "address all_null" in runs[1].error_message
    assert runs[1].field_completeness is None  # 되돌린 transaction의 보고서는 남지 않는다
    assert address == "경기도 가평군 0"  # 직전 성공 집합 유지
    assert last_seen == last_success


def test_schema_drift_exception_is_recorded_as_failed_run_and_reraised(test_settings: Settings) -> None:
    """provider 라이브러리의 스키마 변화 예외는 크래시가 아니라 실패 실행으로 남고 Dagster로 다시 던져진다.

    실행 기록의 문장은 #329 `run_error_message`가 정한다(drift는 가린 문장까지).
    """

    class ForestSchemaDriftError(Exception):  # 라이브러리 drift 예외의 대역(이름 관례)
        pass

    settings = _settings(test_settings)
    drift = ForestSchemaDriftError(f"list: expected fields missing (serviceKey={SECRET})")

    async def run():
        results, runs, (engine, session_factory) = await _collect_all(settings, [drift])
        async with session_factory() as session:
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == SOURCE))
            last_error = state.last_error
        await engine.dispose()
        return results, runs, last_error

    results, runs, last_error = asyncio.run(run())
    assert results[0]["raised"] is drift
    assert runs[0].status == "failed" and runs[0].finished_at is not None
    # #329 `run_error_message`: drift는 가린 문장까지 남긴다.
    assert runs[0].error_message == last_error
    assert runs[0].error_message.startswith("ForestSchemaDriftError: list: expected fields missing")
    assert SECRET not in runs[0].error_message


def test_provider_status_surfaces_degraded_completeness_without_flicker(test_settings: Settings) -> None:
    """운영 상태는 보고서가 있는 가장 최근 끝난 실행을 읽는다 — 그 뒤 실행 중·실패 실행이 표시를 지우지 않는다."""
    from datetime import UTC, datetime

    from app.services.provider_status import provider_status

    settings = _settings(test_settings)

    async def run():
        _results, _runs, (engine, session_factory) = await _collect_all(settings, [_good(), _incident()])
        snapshots = []
        for status in ("failed", "running"):
            async with session_factory() as session:
                session.add(CollectionRun(started_at=datetime.now(UTC), status=status, trigger=RECREATION_FORESTS.trigger))
                await session.commit()
            async with session_factory() as session:
                response = await provider_status(session, service_key_ready=True)
            snapshots.append({item.source: item for item in response.items})
        await engine.dispose()
        return snapshots

    for items in asyncio.run(run()):
        item = items[SOURCE]
        assert item.field_completeness_status == "degraded"
        assert "address:all_null" in item.degraded_fields


def test_rebaseline_is_logged_and_clears_the_alarm(test_settings: Settings, caplog) -> None:
    settings = _settings(test_settings, collection_field_completeness_rebaseline_runs=2)

    async def run():
        results, _runs, (engine, _factory) = await _collect_all(
            settings, [_good(10), _good(10, phone=5), _good(10, phone=5), _good(10, phone=5)])
        await engine.dispose()
        return results

    with caplog.at_level(logging.WARNING, logger="app.services.field_completeness"):
        results = asyncio.run(run())
    assert [result["field_completeness_status"] for result in results] == ["ok", "degraded", "ok", "ok"]
    assert any(REBASELINE_EVENT in record.getMessage() and "phone_number 100%->50%" in record.getMessage()
               for record in caplog.records)


# --- Dagster 경보 ----------------------------------------------------------------------------------------------------


class _Context:
    def __init__(self) -> None:
        self.errors: list[str] = []
        self.tags: dict[str, str] = {}
        self.run_id = "run-1"
        self.log = SimpleNamespace(error=self.errors.append, warning=lambda _line: None)
        self.instance = SimpleNamespace(add_run_tags=lambda _run, tags: self.tags.update(tags),
                                        get_run_by_id=lambda _run: SimpleNamespace(tags=dict(self.tags)))


def test_dagster_marks_degraded_run_with_alert_line_and_tag_not_partial() -> None:
    from app.dagster.definitions import FIELD_COMPLETENESS_TAG, _apply_field_completeness

    context = _Context()
    result = {"status": "success", "run_id": 7, "field_completeness_status": "degraded",
              "field_completeness_degraded": ["route_name:all_null"]}
    metadata = _apply_field_completeness(context, result, {"status": "success"})
    # 자료는 다 저장했다. 채움률 태그·오류 코드로만 구분한다.
    assert metadata == {"status": "success", "field_completeness_status": "degraded",
                        "field_completeness_degraded": "route_name:all_null", "error_code": DEGRADED_ERROR_CODE}
    assert json.loads(context.errors[0]) == {"event": DEGRADED_EVENT, "collection_run_id": 7,
                                             "fields": ["route_name:all_null"]}
    assert context.tags == {FIELD_COMPLETENESS_TAG: "degraded"}



def test_dagster_ok_completeness_is_metadata_only() -> None:
    from app.dagster.definitions import _apply_field_completeness

    context = _Context()
    result = {"status": "success", "field_completeness_status": "ok", "field_completeness_degraded": []}
    assert _apply_field_completeness(context, result, {}) == {"field_completeness_status": "ok"}
    assert context.errors == [] and context.tags == {}
    # 게이트를 쓰지 않는 결과(건너뜀 등)는 아무것도 남기지 않는다.
    assert _apply_field_completeness(context, {"status": "skipped"}, {}) == {}


def test_dagster_blocked_run_fails_with_fixed_error_code() -> None:
    from dagster import Failure

    from app.dagster.definitions import _field_completeness_blocked, _run_field_gated
    from app.services.field_completeness import BLOCKED_ERROR_CODE

    def blocked():
        raise FieldCompletenessDegradedError("some_source: field completeness degraded: route_name all_null 0%")

    with pytest.raises(Failure) as caught:
        _run_field_gated(blocked)
    failure = caught.value
    assert failure.metadata["error_code"].text == BLOCKED_ERROR_CODE
    assert "route_name all_null" in failure.description and failure.allow_retries is False
    assert failure.__suppress_context__ is True
    assert _run_field_gated(lambda: {"status": "success"}) == {"status": "success"}
    assert _field_completeness_blocked().metadata["error_code"].text == BLOCKED_ERROR_CODE


@pytest.mark.parametrize("value", [0.0, 1.5])
def test_max_drop_setting_is_bounded(value: float) -> None:
    with pytest.raises(ValueError):
        Settings(database_url="sqlite+aiosqlite:///:memory:", collection_field_completeness_max_drop=value)
