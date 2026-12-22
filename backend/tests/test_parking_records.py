"""python-krairport-api가 해석한 주차 현황·요금을 저장 도메인으로 옮기는 계약과, 해석 실패의 수집 기록."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest
from krairport import KrairportParseError, parse_iiac_parking_fees, parse_parking_observation
from sqlalchemy import func, select

from app.core.config import Settings
from app.models import CollectionRun, ParkingSnapshot, RawApiResponse
from app.services.collection import SAMPLE_INCHEON_FEE_ITEMS, CollectionService, FixturePublicDataClient
from app.services.parking_records import (
    incheon_fee_rules,
    parking_record,
    parse_parking_history_rows,
    parse_parking_rows,
    source_items,
)

KAC_ROW = {
    "aprEng": "GIMPO INTERNATIONAL AIRPORT", "aprKor": "김포국제공항", "parkingAirportCodeName": "국제선 지하",
    "parkingFullSpace": "599", "parkingGetdate": "2026-11-13", "parkingGettime": "20:32:03", "parkingIstay": "481",
}
IIAC_ROW = {"floor": "T1 단기주차장지하1층", "datetm": "20261113181605.000", "parkingarea": "520", "parking": "430"}


def test_kac_record_keeps_db_lot_identity_seconds_and_congestion_ratio() -> None:
    row = parking_record(parse_parking_observation(KAC_ROW, provider="kac"), "kac_parking", history=True)
    # SDK 공식 명칭 → 기존 DB source_lot_id(바뀌면 이력이 갈린다).
    assert (row.airport_code, row.lot_name, row.lot_id) == ("GMP", "국제선 지하주차장", "gmp-international-underground")
    assert (row.airport_name_ko, row.airport_name_en) == ("김포국제공항", "GIMPO INTERNATIONAL AIRPORT")
    assert row.observed_at == datetime(2026, 11, 13, 11, 32, 3, tzinfo=timezone.utc)
    assert (row.total_spaces, row.occupied_spaces, row.congestion_ratio) == (599, 481, 80.3)
    assert row.terminal is None and row.category is None and row.raw_item == KAC_ROW


def test_unlisted_kac_lot_uses_name_slug() -> None:
    row = parking_record(parse_parking_observation(
        {**KAC_ROW, "aprKor": "대구국제공항", "aprEng": "DAEGU INTERNATIONAL AIRPORT", "parkingAirportCodeName": "여객주차장"},
        provider="kac"), "kac_parking", history=True)
    assert row.lot_id == "tae-여객주차장"


def test_iiac_history_is_minute_precision_and_current_keeps_seconds() -> None:
    observation = parse_parking_observation(IIAC_ROW, provider="iiac")
    history = parking_record(observation, "incheon_parking", history=True)
    current = parking_record(observation, "incheon_parking", history=False)
    assert history.observed_at == datetime(2026, 11, 13, 9, 16, tzinfo=timezone.utc)
    assert current.observed_at == datetime(2026, 11, 13, 9, 16, 5, tzinfo=timezone.utc)
    assert (history.lot_id, history.terminal, history.category) == ("icn-t1-단기주차장지하1층", "T1", "short")
    assert history.congestion_ratio is None


def test_strict_rows_raise_but_history_rows_skip_unparsable() -> None:
    items = [KAC_ROW, {**KAC_ROW, "parkingAirportCodeName": "국내선 제1주차장", "parkingIstay": ""}]
    with pytest.raises(KrairportParseError):
        parse_parking_rows("kac_parking", items)
    assert [row.lot_id for row in parse_parking_history_rows("kac_parking", items)] == ["gmp-international-underground"]
    assert parse_parking_rows("kac_parking", items[:1], allowed_airport_codes=["PUS"]) == []
    with pytest.raises(ValueError, match="항목 목록"):
        source_items('{"response": {}}')


def test_incheon_fee_rules_keep_rule_shape_and_selection_marker() -> None:
    rules = incheon_fee_rules(parse_iiac_parking_fees(SAMPLE_INCHEON_FEE_ITEMS))
    # 표 3개 × 주차장 2개(T1/T2) × 평일·휴일, 소형만.
    assert len(rules) == 12 and {rule.vehicle_size for rule in rules} == {"small"}
    short = [rule for rule in rules if rule.parking_lot_name == "T1 단기주차장"]
    assert [rule.day_type for rule in short] == ["weekday", "holiday"]
    assert (short[0].basic_minutes, short[0].basic_fee, short[0].unit_minutes, short[0].unit_fee) == (30, 1200, 15, 600)
    assert short[0].daily_max_fee == 24000 and short[0].free_minutes == 0
    assert short[0].source_updated_at == datetime(2026, 5, 7, 21, 30, tzinfo=timezone.utc)
    # select_fee_rules가 주차장별 규칙을 가리는 표지(fee_id)와 원문 행을 그대로 남긴다.
    assert short[0].raw_item["fee_id"] == "FB00000001" and short[0].raw_item["max_id"] == "NF00000001"
    assert short[0].raw_item["fee_items"] == SAMPLE_INCHEON_FEE_ITEMS[:2]
    long_rule = next(rule for rule in rules if rule.parking_lot_name == "T2 장기주차장")
    assert (long_rule.basic_minutes, long_rule.basic_fee, long_rule.daily_max_fee) == (60, 1000, 9000)


def test_flag_off_parse_failure_is_a_failed_run_with_the_sdk_message(client) -> None:
    """누락 필드를 0으로 채우지 않는다 — SDK 해석 오류가 원문 행과 실행 오류에 같은 메시지로 남는다."""
    class BrokenKacClient(FixturePublicDataClient):
        async def fetch_kac_parking(self):
            response = await super().fetch_kac_parking()
            rows = json.loads(response.body_text)
            del rows[0]["parkingIstay"]
            response.body_text = json.dumps(rows, ensure_ascii=False)
            return response

    settings = Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=True, enable_scheduler=False,
                        enable_fee_collection=False, enable_incheon_collection=False,
                        enable_incheon_fee_collection=False, forest_map_current_enabled=False,
                        airport_codes_csv="GMP,PUS,CJU")

    async def collect():
        async with client.app.state.session_factory() as session:
            summary = await CollectionService(settings, client=BrokenKacClient()).collect(session, trigger="test")
        async with client.app.state.session_factory() as session:
            run = await session.get(CollectionRun, summary["collection_run_id"])
            raw = await session.scalar(select(RawApiResponse).where(
                RawApiResponse.collection_run_id == run.id, RawApiResponse.source == "kac_parking"))
            snapshots = await session.scalar(select(func.count()).select_from(ParkingSnapshot).where(
                ParkingSnapshot.collection_run_id == run.id))
            return summary, run, raw, snapshots

    summary, run, raw, snapshots = asyncio.run(collect())
    assert summary["status"] == "failed" and run.status == "failed"
    assert raw.parse_status == "failed"
    assert raw.parse_error.startswith("kac_parking: KrairportParseError: parking count")
    assert raw.parse_error in run.error_message
    assert snapshots == 0 and summary["parking_sources_failed"] == 1


# --- 리뷰 반영: 형식 변경 분류·조회 실패 라벨·범위 필터·요금 해석 실패 표면화 ---------------------------------


def _drift_error():
    from krairport._drift import check_schema_drift
    from krairport.providers._source_fields import IIAC_PARKING_FEE

    rows = [{"charid": "FB00000001", "chargeDesc": "x", "datetime": "202612020630"}]
    try:
        check_schema_drift(rows, IIAC_PARKING_FEE, "raise")
    except KrairportParseError as exc:
        return exc
    raise AssertionError("drift expected")


def test_source_error_message_lets_schema_drift_classifier_see_sdk_drift() -> None:
    from app.services.collection import source_error_message
    from app.services.schema_drift import mentions_schema_drift

    drift = _drift_error()
    assert type(drift).__name__ == "KrairportSchemaDriftError"
    assert mentions_schema_drift(source_error_message("incheon_fee", drift))
    assert source_error_message("incheon_fee", drift).startswith("incheon_fee: KrairportSchemaDriftError: ")
    assert not mentions_schema_drift(source_error_message("incheon_fee", KrairportParseError("parking count")))


def test_flag_off_range_filter_runs_before_strict_parsing() -> None:
    """수집하지 않는 공항(미지 공항 포함)의 깨진 행이 KAC 원천을 실패시키지 않는다. 공항 키 누락은 형식 변경이다."""
    items = [
        KAC_ROW,
        {**KAC_ROW, "aprKor": "대구국제공항", "aprEng": "DAEGU INTERNATIONAL AIRPORT", "parkingIstay": "오류"},
        {**KAC_ROW, "aprKor": "포항공항", "aprEng": "POHANG AIRPORT", "parkingGettime": ""},
    ]
    rows = parse_parking_rows("kac_parking", items, allowed_airport_codes=["GMP"])
    assert [row.airport_code for row in rows] == ["GMP"]
    with pytest.raises(KrairportParseError):
        parse_parking_rows("kac_parking", items, allowed_airport_codes=["GMP", "TAE"])
    with pytest.raises(KrairportParseError):
        parse_parking_rows("kac_parking", [{k: v for k, v in KAC_ROW.items() if k != "aprKor"}],
                           allowed_airport_codes=["GMP"])


def _fee_settings() -> Settings:
    return Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=True, enable_scheduler=False,
                    enable_fee_collection=False, enable_incheon_collection=False,
                    enable_incheon_fee_collection=True, forest_map_current_enabled=False,
                    airport_codes_csv="GMP,ICN")


def _collect(client, settings, provider):
    async def run():
        async with client.app.state.session_factory() as session:
            summary = await CollectionService(settings, client=provider).collect(session, trigger="test")
        async with client.app.state.session_factory() as session:
            raws = list((await session.scalars(select(RawApiResponse).where(
                RawApiResponse.collection_run_id == summary["collection_run_id"]))).all())
            run_row = await session.get(CollectionRun, summary["collection_run_id"])
            return summary, raws, run_row
    return asyncio.run(run())


def test_incheon_fee_drift_at_fetch_is_labelled_classified_and_counted(client) -> None:
    from app.dagster.definitions import _collection_failure_metadata
    from app.services.collection import INCHEON_FEE_ENDPOINT
    from app.services.schema_drift import SOURCE_SCHEMA_DRIFT, mentions_schema_drift

    class DriftFeeClient(FixturePublicDataClient):
        async def fetch_incheon_fee(self):
            raise _drift_error()

    settings = _fee_settings()
    first, raws, run_row = _collect(client, settings, DriftFeeClient())
    fee_raw = next(raw for raw in raws if raw.source == "incheon_fee")
    assert fee_raw.endpoint == INCHEON_FEE_ENDPOINT and fee_raw.parse_status == "failed"
    assert fee_raw.parse_error.startswith("incheon_fee: KrairportSchemaDriftError: ")
    assert mentions_schema_drift(run_row.error_message)
    assert first["status"] == "partial_success" and first["error_code"] == SOURCE_SCHEMA_DRIFT
    assert first["fee_parse_failures"] == ["incheon_fee"]
    assert first["incheon_fee_consecutive_parse_failures"] == 1
    assert _collection_failure_metadata(first, "airport")["error_code"] == SOURCE_SCHEMA_DRIFT
    second, _, _ = _collect(client, settings, DriftFeeClient())
    assert second["incheon_fee_consecutive_parse_failures"] == 2


def test_persistent_incheon_fee_parse_failure_is_not_a_silent_partial_success(client, caplog) -> None:
    from app.dagster.definitions import _collection_failure_metadata, _collection_output_metadata
    from app.services.collection import INCHEON_FEE_PERSISTENT_FAILURES, PARKING_FEE_PARSE_FAILED

    class NoMaxFeeClient(FixturePublicDataClient):
        async def fetch_incheon_fee(self):
            response = await super().fetch_incheon_fee()
            rows = [row for row in json.loads(response.body_text) if row["charid"] != "NF00000002"]
            response.body_text = json.dumps(rows, ensure_ascii=False)
            return response

    settings = _fee_settings()
    caplog.set_level("WARNING", logger="app.services.collection")
    for attempt in range(1, INCHEON_FEE_PERSISTENT_FAILURES + 1):
        summary, raws, _ = _collect(client, settings, NoMaxFeeClient())
        assert summary["incheon_fee_consecutive_parse_failures"] == attempt
    fee_raw = next(raw for raw in raws if raw.source == "incheon_fee")
    assert fee_raw.parse_error.startswith("incheon_fee: KrairportParseError: ")
    assert summary["error_code"] == PARKING_FEE_PARSE_FAILED
    assert _collection_failure_metadata(summary, "airport")["error_code"] == PARKING_FEE_PARSE_FAILED
    assert _collection_output_metadata(summary, "airport")["incheon_fee_consecutive_parse_failures"] == 3
    alerts = [record for record in caplog.records if "parking_fee_parse_failed" in record.getMessage()]
    assert alerts and alerts[-1].levelname == "ERROR" and alerts[0].levelname == "WARNING"


def test_fetch_failure_is_recorded_under_its_source_not_error_unknown(client) -> None:
    from app.services.collection import KAC_PARKING_ENDPOINT

    class FailingKacClient(FixturePublicDataClient):
        async def fetch_kac_parking(self):
            raise RuntimeError("upstream closed")

    settings = Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=True, enable_scheduler=False,
                        enable_fee_collection=False, enable_incheon_collection=False,
                        enable_incheon_fee_collection=False, forest_map_current_enabled=False,
                        airport_codes_csv="GMP")
    summary, raws, run_row = _collect(client, settings, FailingKacClient())
    assert [(raw.source, raw.endpoint, raw.parse_error) for raw in raws] == [
        ("kac_parking", KAC_PARKING_ENDPOINT, "kac_parking: RuntimeError: upstream closed")]
    assert summary["status"] == "failed" and run_row.error_message == "kac_parking: RuntimeError: upstream closed"
