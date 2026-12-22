"""필드 채움률 품질 게이트(2026-12-02 휴게소 필드 이름 변경 사고 방어)."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date
from types import SimpleNamespace

import pytest
from krex import RestArea
from krex.exceptions import KrexParseError
from sqlalchemy import select

from app.core.config import Settings
from app.db.session import create_engine_and_session_factory, init_database
from app.models import CollectionRun, RestAreaReference, ForestCollectionState
from app.services.field_completeness import (
    COLLAPSED_RATIO,
    DEGRADED_ERROR_CODE,
    DEGRADED_EVENT,
    REBASELINE_EVENT,
    FieldCompletenessDegradedError,
    acknowledged_fields,
    evaluate,
)
from app.services.rest_area_collection import REST_AREA_SOURCE, RestAreaCollectionService

SECRET = "rest-area-secret-key-0123456789"


# --- 순수 판정 규칙 -------------------------------------------------------------------------------------------------


def _rules(result) -> list[tuple[str, str]]:
    return [(item.field, item.rule) for item in result.degraded]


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
    """표에 없는 휴게소 코드(#329: 컬럼 null + `_unmapped_codes`)는 결측으로 세지만 따로 degraded를 만들지 않는다.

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

    blocked = FieldCompletenessDegradedError(f"krex_rest_area: field completeness degraded: route_name all_null 0% {SECRET}")
    message = run_error_message(blocked, secrets=(SECRET,))
    assert message.startswith("FieldCompletenessDegradedError: krex_rest_area: field completeness degraded: route_name")
    assert SECRET not in message
    assert run_error_message(RuntimeError(f"https://x/?serviceKey={SECRET}"), secrets=(SECRET,)) == "RuntimeError"


def test_acknowledged_setting_is_scoped_by_source(test_settings: Settings) -> None:
    settings = test_settings.model_copy(update={"collection_field_completeness_acknowledged_csv":
                                                " krex_rest_area:phone_number,kric_public_file:road_address ,bad"})
    assert acknowledged_fields(settings, "krex_rest_area") == frozenset({"phone_number"})
    assert acknowledged_fields(settings, "krex_rest_area_fuel") == frozenset()


# --- 휴게소 기준정보 수집 통합 --------------------------------------------------------------------------------------


def _settings(test_settings: Settings, **values: object) -> Settings:
    """공용 `test_settings`의 DB(기본 임시 SQLite, CI는 PostgreSQL)를 그대로 쓴다 — JSONB·timestamptz 경로도 시험한다."""
    defaults: dict[str, object] = {
        "seed_sample_data": False,
        "rest_area_collection_enabled": True,
        "data_go_kr_service_key": SECRET,
    }
    return test_settings.model_copy(update=defaults | values)


def _area(index: int, *, renamed: bool = False, phone: bool = True) -> RestArea:
    """`renamed=True`는 사고 모양: 원천이 필드 이름을 바꿔 파서가 노선·방향·주유/LPG/전기충전 여부를 None으로 준다."""
    return RestArea(
        name=f"휴게소{index}",
        route_name=None if renamed else "경부선",
        direction=None if renamed else f"방향{index}",
        lat=37.0 + index / 1000,
        lon=127.0,
        has_gas_station=None if renamed else True,
        has_lpg_station=None if renamed else False,
        has_ev_charger=None if renamed else True,
        phone_number="02-0000-0000" if phone else None,
        reference_date=date(2026, 9, 1),
        raw={"entrpsNm": f"휴게소{index}"},
    )


def _client_factory(batches: list[tuple[RestArea, ...]] | list[BaseException]):
    """호출마다 다음 배치를 돌려주는(또는 예외를 던지는) 가짜 krex 클라이언트."""
    queue = list(batches)

    def factory(**_kwargs):
        async def list_all(**_params):
            item = queue.pop(0)
            if isinstance(item, BaseException):
                raise item
            return SimpleNamespace(items=item, total_count=len(item))

        async def close() -> None:
            return None

        return SimpleNamespace(restarea=SimpleNamespace(list_all=list_all), aclose=close)

    return factory


def _good(count: int = 10, *, phone: int | None = None) -> tuple[RestArea, ...]:
    phone = count if phone is None else phone
    return tuple(_area(index, phone=index < phone) for index in range(count))


def _incident(count: int = 10) -> tuple[RestArea, ...]:
    # 자연키(name::route::direction)가 바뀌어 새 행으로 들어온다 — 운영 사고와 같다(그날 배치의 행만 잰다).
    return tuple(_area(index, renamed=True) for index in range(count))


async def _collect_all(settings: Settings, batches) -> tuple[list[dict], list[CollectionRun], object]:
    engine, session_factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = RestAreaCollectionService(settings, client_factory=_client_factory(batches))
    results = []
    for _ in batches:
        async with session_factory() as session:
            try:
                results.append(await service.collect_references(session))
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
            rows = (await session.scalars(select(RestAreaReference))).all()
        await engine.dispose()
        return results, runs, rows

    with caplog.at_level(logging.WARNING, logger="app.services.field_completeness"):
        results, runs, rows = asyncio.run(run())
    result = results[0]
    assert result["status"] == "success"  # 기본은 export를 막지 않는다
    assert result["field_completeness_status"] == "degraded"
    assert set(result["field_completeness_degraded"]) == {
        "route_name:all_null", "direction:all_null", "has_gas_station:all_null", "has_lpg_station:all_null",
        "has_ev_charger:all_null"}
    assert len(rows) == 10
    report = runs[0].field_completeness[REST_AREA_SOURCE]
    assert report["status"] == "degraded"
    assert report["fields"]["route_name"] == {"populated": 0, "total": 10, "ratio": 0.0}
    assert report["fields"]["latitude"]["ratio"] == 1.0
    assert "route_name" not in report["baseline"] and report["baseline"]["latitude"] == 1.0
    assert any(DEGRADED_EVENT in record.getMessage() and "route_name all_null" in record.getMessage()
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
    first, second, third = (run.field_completeness[REST_AREA_SOURCE] for run in runs)
    assert first["baseline_run_id"] is None and first["baseline"]["route_name"] == 1.0
    assert second["baseline_run_id"] == runs[0].id
    # 직전 기준선이 채워져 있었어도 100% null은 all_null로 보고한다(규칙이 더 구체적이다).
    assert {item["field"]: (item["rule"], item["baseline"]) for item in second["degraded"]}["route_name"] == ("all_null", 1.0)
    # degraded 실행은 그 필드의 기준선을 바꾸지 않는다 → 회복 실행은 원래 기준선(1.0)과 비교된다.
    assert second["baseline"]["route_name"] == 1.0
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
    healthy = (_area(0),)
    # 같은 자연키로 노선·방향만 남기고 주유/LPG/전기충전 여부가 비는 배치(되돌려졌는지 같은 행으로 확인).
    broken = (RestArea(name="휴게소0", route_name="경부선", direction="방향0", lat=37.0, lon=127.0,
                       has_gas_station=None, has_lpg_station=None, has_ev_charger=None, phone_number="02-0000-0000",
                       reference_date=date(2026, 9, 1), raw={}),)

    async def run():
        results, runs, (engine, session_factory) = await _collect_all(settings, [healthy, broken])
        async with session_factory() as session:
            row = await session.scalar(select(RestAreaReference))
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == REST_AREA_SOURCE))
            snapshot = (row.has_gas_station, row.last_seen_at, state.last_error, state.last_success_at)
        await engine.dispose()
        return results, runs, snapshot

    results, runs, (has_gas, last_seen, last_error, last_success) = asyncio.run(run())
    assert results[0]["status"] == "success"
    raised = results[1]["raised"]
    assert isinstance(raised, FieldCompletenessDegradedError)
    assert str(raised).startswith("krex_rest_area: field completeness degraded") and "has_gas_station all_null" in str(raised)
    assert [run.status for run in runs] == ["success", "failed"]
    # 실행 기록에 degraded 필드 목록이 남는다(#329 `run_error_message`의 허용 목록 `OWN_MESSAGE_ERRORS`).
    assert runs[1].error_message == last_error
    assert runs[1].error_message.startswith("FieldCompletenessDegradedError: krex_rest_area: field completeness degraded")
    assert "has_gas_station all_null" in runs[1].error_message
    assert runs[1].field_completeness is None  # 되돌린 transaction의 보고서는 남지 않는다
    assert has_gas is True  # 직전 성공 집합 유지
    assert last_seen == last_success


def test_schema_drift_exception_is_recorded_as_failed_run_and_reraised(test_settings: Settings) -> None:
    """provider 라이브러리의 스키마 변화 예외는 크래시가 아니라 실패 실행으로 남고 Dagster로 다시 던져진다.

    실행 기록의 문장은 #329 `run_error_message`가 정한다(drift는 가린 문장까지).
    """

    class KrexSchemaDriftError(KrexParseError):  # 라이브러리에 들어올 예외의 모양(KrexError 하위)
        pass

    settings = _settings(test_settings)
    drift = KrexSchemaDriftError(f"restarea.list_all: expected fields missing (serviceKey={SECRET})",
                                 url=f"https://apis.data.go.kr/x?serviceKey={SECRET}")

    async def run():
        results, runs, (engine, session_factory) = await _collect_all(settings, [drift])
        async with session_factory() as session:
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == REST_AREA_SOURCE))
            last_error = state.last_error
        await engine.dispose()
        return results, runs, last_error

    results, runs, last_error = asyncio.run(run())
    assert results[0]["raised"] is drift
    assert runs[0].status == "failed" and runs[0].finished_at is not None
    # #329 `run_error_message`: drift는 가린 문장까지 남긴다.
    assert runs[0].error_message == last_error
    assert runs[0].error_message.startswith("KrexSchemaDriftError: restarea.list_all: expected fields missing")
    assert SECRET not in runs[0].error_message


def test_blocking_mode_keeps_previous_public_parking_set(test_settings: Settings) -> None:
    from datagokr.models import PublicParkingLot as ProviderParking

    from app.models import PublicParkingLot
    from app.services.public_parking_collection import SOURCE as PARKING_SOURCE, PublicParkingCollectionService

    def lot(**values):
        raw = {"prkplceNo": "A", "prkplceNm": "시청 주차장", "rdnmadr": "서울 중구 1", "prkplceSe": "공영",
               "prkplceType": "노외", "latitude": 37.5, "longitude": 127.0, "prkcmprt": 10, "operDay": "평일",
               "institutionNm": "중구청", "referenceDate": "2026-09-01", **values}
        return ProviderParking.model_validate({**raw, "raw": raw})

    def client_for(items):
        async def iterate(**_):
            yield SimpleNamespace(page_no=1, items=items, total_count=len(items), total_count_known=True)

        async def close():
            return None

        return lambda **_: SimpleNamespace(parking=SimpleNamespace(iter_file_pages=iterate), aclose=close)

    base = _settings(test_settings, public_parking_collection_enabled=True)
    blocking = base.model_copy(update={"collection_field_completeness_blocking": True})

    async def run():
        engine, session_factory = create_engine_and_session_factory(base.database_url)
        await init_database(engine)
        async with session_factory() as session:
            first = await PublicParkingCollectionService(base, client_factory=client_for([lot()])).collect(session)
        async with session_factory() as session:
            # 원천이 분류·관리기관 필드 이름을 바꾼 모양(값이 비어 들어옴).
            second = await PublicParkingCollectionService(blocking, client_factory=client_for(
                [lot(prkplceSe=None, institutionNm=None)])).collect(session)
        async with session_factory() as session:
            row = await session.scalar(select(PublicParkingLot).where(PublicParkingLot.source == PARKING_SOURCE))
            snapshot = (row.category, row.institution_name)
            runs = list((await session.scalars(select(CollectionRun).order_by(CollectionRun.id))).all())
        await engine.dispose()
        return first, second, snapshot, runs

    first, second, snapshot, runs = asyncio.run(run())
    assert first["status"] == "success" and first["field_completeness_status"] == "ok"
    assert second["status"] == "failed" and second["error_type"] == "FieldCompletenessDegradedError"
    assert snapshot == ("공영", "중구청")  # 직전 완료 집합 보존
    assert [run.status for run in runs] == ["success", "failed"]


def test_conditional_field_is_measured_only_where_the_condition_holds(test_settings: Settings) -> None:
    """휴게소 유가 `lpg_price`는 LPG를 파는(`has_lpg`) 행만 분모다 — LPG 미판매 행의 null은 결측이 아니다."""
    from datetime import UTC, datetime

    from app.services.field_completeness import measure_batch
    from app.services.rest_area_collection import REST_AREA_COMPLETENESS, REST_AREA_FUEL_SOURCE

    settings = _settings(test_settings, kex_ex_api_key="ex-key")
    stamp = datetime(2026, 12, 2, 3, tzinfo=UTC)

    def fuel(code: str, has_lpg: bool, lpg_price):
        return SimpleNamespace(service_area_code=code, service_area_code2="0001", service_area_name=code,
                               route_code="0010", route_name="경부선", direction="상행", oil_company="EX",
                               has_lpg=has_lpg, phone_number="02", address="서울", gasoline_price=1700,
                               diesel_price=1600, lpg_price=lpg_price, raw={})

    async def run():
        engine, session_factory = create_engine_and_session_factory(settings.database_url)
        await init_database(engine)
        async with session_factory() as session:
            await RestAreaCollectionService(settings)._store_fuel_prices(session, (
                fuel("A", True, 1000), fuel("B", True, None), fuel("C", False, None), fuel("D", False, None)), stamp)
            counts = await measure_batch(session, REST_AREA_COMPLETENESS[REST_AREA_FUEL_SOURCE], stamp)
            await session.rollback()
        await engine.dispose()
        return counts

    counts = asyncio.run(run())
    assert counts["lpg_price"] == (1, 2)  # LPG 판매 2곳 중 1곳만 가격
    assert counts["gasoline_price"] == (4, 4) and counts["route_code"] == (4, 4)
    assert counts["service_area_code2"] == (4, 4)


def test_provider_status_surfaces_degraded_completeness_without_flicker(test_settings: Settings) -> None:
    """운영 상태는 보고서가 있는 가장 최근 끝난 실행을 읽는다 — 그 뒤 실행 중·실패 실행이 표시를 지우지 않는다."""
    from datetime import UTC, datetime

    from app.services.provider_status import provider_status
    from app.services.rest_area_collection import REST_AREA_TRIGGER

    settings = _settings(test_settings)

    async def run():
        _results, _runs, (engine, session_factory) = await _collect_all(settings, [_good(), _incident()])
        snapshots = []
        for status in ("failed", "running"):
            async with session_factory() as session:
                session.add(CollectionRun(started_at=datetime.now(UTC), status=status, trigger=REST_AREA_TRIGGER))
                await session.commit()
            async with session_factory() as session:
                response = await provider_status(session, settings)
            snapshots.append({item.source: item for item in response.items})
        await engine.dispose()
        return snapshots

    for items in asyncio.run(run()):
        item = items[REST_AREA_SOURCE]
        assert item.field_completeness_status == "degraded"
        assert "route_name:all_null" in item.degraded_fields
        assert items["krex_rest_area_fuel"].field_completeness_status is None  # 수집 이력 없음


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
        self.outputs: list[dict] = []
        self.run_id = "run-1"
        self.log = SimpleNamespace(error=self.errors.append, warning=lambda _line: None)
        self.instance = SimpleNamespace(add_run_tags=lambda _run, tags: self.tags.update(tags),
                                        get_run_by_id=lambda _run: SimpleNamespace(tags=dict(self.tags)))

    def add_output_metadata(self, metadata: dict) -> None:
        self.outputs.append(metadata)


def test_dagster_marks_degraded_run_with_alert_line_and_tag_not_partial() -> None:
    from app.dagster.definitions import FIELD_COMPLETENESS_TAG, _apply_field_completeness, _emit_field_completeness

    context = _Context()
    result = {"status": "success", "run_id": 7, "field_completeness_status": "degraded",
              "field_completeness_degraded": ["route_name:all_null"]}
    assert _emit_field_completeness(context, result) is result
    # 자료는 다 저장했다 — "부분 완료"(collection_outcome=partial)가 아니라 채움률 태그·오류 코드로만 구분한다.
    assert context.outputs == [{"status": "success", "field_completeness_status": "degraded",
                                "field_completeness_degraded": "route_name:all_null",
                                "error_code": DEGRADED_ERROR_CODE}]
    assert json.loads(context.errors[0]) == {"event": DEGRADED_EVENT, "collection_run_id": 7,
                                             "fields": ["route_name:all_null"]}
    assert context.tags == {FIELD_COMPLETENESS_TAG: "degraded"}

    # 이미 다른 오류 코드가 있으면(통계 발행 지연) 그 코드를 유지한다.
    metadata = _apply_field_completeness(_Context(), result, {"collection_outcome": "partial",
                                                             "error_code": "DERIVED_CACHE_DEFERRED"})
    assert metadata["error_code"] == "DERIVED_CACHE_DEFERRED" and metadata["field_completeness_status"] == "degraded"
    assert metadata["collection_outcome"] == "partial"


def test_dagster_ok_completeness_is_metadata_only() -> None:
    from app.dagster.definitions import _emit_field_completeness

    context = _Context()
    _emit_field_completeness(context, {"status": "success", "field_completeness_status": "ok",
                                       "field_completeness_degraded": []})
    assert context.outputs == [{"status": "success", "field_completeness_status": "ok"}]
    assert context.errors == [] and context.tags == {}
    # 게이트를 쓰지 않는 결과(건너뜀 등)는 아무것도 남기지 않는다.
    context = _Context()
    _emit_field_completeness(context, {"status": "skipped"})
    assert context.outputs == []


def test_dagster_blocked_run_fails_with_fixed_error_code() -> None:
    from dagster import Failure

    from app.dagster.definitions import _field_completeness_blocked, _run_field_gated
    from app.services.field_completeness import BLOCKED_ERROR_CODE

    def blocked():
        raise FieldCompletenessDegradedError("krex_rest_area: field completeness degraded: route_name all_null 0%")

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
