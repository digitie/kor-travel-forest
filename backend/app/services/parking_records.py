"""python-krairport-api가 해석한 주차 현황·요금을 forest 저장 도메인으로 옮긴다.

원천 필드(`parkingFullSpace`, `floor`, `chardesc` …)는 여기서 읽지 않는다 — 해석·공항 식별·명칭 정규화·
종류 분류·요금 설명 해석은 모두 SDK(`parse_parking_observation`, `parse_iiac_parking_fees`,
`parse_kac_parking_fee`, `ParkingFee`)가 하고, 누락·형식 변경은 `KrairportParseError`로 올라온다.
이 모듈은 저장 계약만 갖는다: DB 주차장 식별자(`ParkingLot.source_lot_id`), 이력 관측시각 정밀도,
혼잡률, 요금 규칙 행 모양(`ParkingFeeRule`·`raw_item_json`).
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from krairport import (
    IiacParkingFee,
    KrairportParseError,
    KrairportUnknownAirportError,
    ParkingFee,
    ParkingLotRef,
    ParkingObservation,
    Provider,
    parse_parking_capacity,
    parse_parking_lot,
    parse_parking_observation,
)

from app.core.time_utils import now_utc, to_utc

#: 주차 원천 → SDK provider.
PARKING_SOURCE_PROVIDERS = {"kac_parking": "kac", "incheon_parking": "iiac"}

#: KAC 공식 명칭(SDK `canonical_parking_name`) → DB `ParkingLot.source_lot_id`. 표에 없는 주차장은 명칭 slug다.
#: 저장 식별자이므로 바꾸면 같은 주차장의 이력이 둘로 갈린다.
KAC_LOT_SOURCE_IDS = {
    "CJU": {
        "P1 주차장": "cju-p1",
        "P2 장기주차장": "cju-p2",
        "화물터미널주차장": "cju-cargo",
    },
    "GMP": {
        "국내선 제1주차장": "gmp-domestic-1",
        "국내선 제2주차장": "gmp-domestic-2",
        "국제선 지하주차장": "gmp-international-underground",
        "국제선 주차빌딩": "gmp-international-building",
        "화물청사주차장": "gmp-cargo",
    },
    "PUS": {
        "P1 여객주차장": "pus-p1",
        "P2 여객주차장": "pus-p2",
        "P3 여객(화물)주차장": "pus-p3",
    },
}


@dataclass(slots=True)
class ParsedParkingObservation:
    source: str
    airport_code: str
    airport_name_ko: str
    airport_name_en: str | None
    lot_id: str
    lot_name: str
    terminal: str | None
    category: str | None
    observed_at: datetime
    occupied_spaces: int
    total_spaces: int
    congestion_label: str | None
    congestion_ratio: float | None
    raw_item: dict[str, Any]


@dataclass(slots=True)
class ParsedFeeRule:
    airport_code: str
    airport_name: str
    parking_lot_name: str | None
    vehicle_size: str
    day_type: str
    free_minutes: int
    basic_minutes: int
    basic_fee: int
    unit_minutes: int
    unit_fee: int
    daily_max_fee: int
    source_updated_at: datetime
    raw_item: dict[str, Any]


def _slug_lot_id(prefix: str, name: str) -> str:
    normalized = "".join(char.lower() if char.isalnum() else "-" for char in name)
    return f"{prefix}-{normalized}".strip("-")


def lot_source_id(lot: ParkingLotRef) -> str:
    """SDK 주차장 식별 → DB `ParkingLot.source_lot_id`."""
    if lot.provider is Provider.KAC:
        name = lot.canonical_parking_name
        return KAC_LOT_SOURCE_IDS.get(lot.airport_code, {}).get(name, _slug_lot_id(lot.airport_code.lower(), name))
    return _slug_lot_id("icn", lot.parking_name)


def parking_record(observation: ParkingObservation, source: str, *, history: bool) -> ParsedParkingObservation:
    """SDK 관측 한 행 → 저장 행. `history=True`면 이력 계약의 관측시각 정밀도를 쓴다.

    이력(`ParkingSnapshot`)은 KAC는 초 단위, IIAC는 분 단위로 쌓여 왔다(같은 관측의 재수집이 unique
    `(lot, observed_at, source)`로 걸러지는 단위). Map current는 SDK 정본(초 단위)을 그대로 쓴다.
    """
    lot = observation.lot
    kac = lot.provider is Provider.KAC
    observed_at = to_utc(observation.observed_at)
    if history and not kac:
        observed_at = observed_at.replace(second=0, microsecond=0)
    total, occupied = observation.total_spaces, observation.occupied_spaces
    return ParsedParkingObservation(
        source=source,
        airport_code=lot.airport_code,
        airport_name_ko=lot.airport_name_korean,
        airport_name_en=lot.airport_name_english,
        lot_id=lot_source_id(lot),
        lot_name=lot.canonical_parking_name,
        terminal=lot.terminal,
        category=lot.category,
        observed_at=observed_at,
        occupied_spaces=occupied,
        total_spaces=total,
        congestion_label=None,
        # KAC만 점유율을 저장해 왔다(IIAC 이력은 NULL). 원천 값이 아니라 저장 시 계산값이다.
        congestion_ratio=round(occupied / total * 100, 1) if kac and total > 0 else None,
        raw_item=dict(observation.raw),
    )


def source_items(body_text: str) -> list[dict[str, Any]]:
    """`SourceResponse.body_text`(SDK가 꺼낸 원천 항목의 JSON 배열) → 항목 목록."""
    items = json.loads(body_text)
    if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
        raise ValueError("주차 원천 본문이 항목 목록이 아닙니다")
    return items


def _allowed(row: ParsedParkingObservation, allowed_airport_codes: Iterable[str] | None) -> bool:
    if allowed_airport_codes is None:
        return True
    return row.airport_code in {code.upper() for code in allowed_airport_codes}


def parse_parking_rows(
    source: str, items: Sequence[dict[str, Any]], *, allowed_airport_codes: Iterable[str] | None = None,
) -> list[ParsedParkingObservation]:
    """원천 응답을 이력 행으로 엄격히 옮긴다. 수집 대상 행이 하나라도 해석되지 않으면 `KrairportParseError`다.

    `allowed_airport_codes`가 있으면 수치·시각을 보기 전에 주차장 식별(`parse_parking_lot`)로 공항부터 거른다 —
    수집하지 않는 공항(SDK가 모르는 공항 `KrairportUnknownAirportError` 포함)의 깨진 행이 원천 전체를 실패시키지
    않는다. 공항 이름 키 누락 같은 식별 실패는 형식 변경이라 그대로 올린다.
    """
    provider = PARKING_SOURCE_PROVIDERS[source]
    allowed = {code.upper() for code in allowed_airport_codes} if allowed_airport_codes is not None else None
    rows = []
    for item in items:
        if allowed is not None:
            try:
                lot = parse_parking_lot(item, provider=provider)
            except KrairportUnknownAirportError:
                continue
            if lot.airport_code not in allowed:
                continue
        rows.append(parking_record(parse_parking_observation(item, provider=provider), source, history=True))
    return rows


def parse_parking_history_rows(
    source: str, items: Sequence[dict[str, Any]], *, allowed_airport_codes: Iterable[str] | None = None,
) -> list[ParsedParkingObservation]:
    """current 승격이 거절된 응답에서 이력만 남길 때 쓴다. SDK가 해석한 행만 남기고 나머지 행은 뺀다(값을 채우지 않는다)."""
    provider = PARKING_SOURCE_PROVIDERS[source]
    allowed = list(allowed_airport_codes) if allowed_airport_codes is not None else None
    rows = []
    for item in items:
        try:
            observation = parse_parking_observation(item, provider=provider)
        except KrairportParseError:
            continue
        row = parking_record(observation, source, history=True)
        if _allowed(row, allowed):
            rows.append(row)
    return rows


def parking_row_identity(item: Any, *, kac: bool) -> tuple[str, str] | None:
    """원천 행 하나의 주차장 식별자 `(airport_code, lot_id)`. 수치·시각은 보지 않는다.

    수치·시각이 깨져 행 전체 해석이 실패한 행도 주차장은 알 수 있다(격리 행의 current 넘김, `parking_exports`).
    SDK가 주차장을 식별하지 못하면(미지 공항·명칭 누락 등) None이다.
    """
    try:
        return _identity(parse_parking_lot(item, provider="kac" if kac else "iiac"))
    except KrairportParseError:
        return None


def _identity(lot: ParkingLotRef) -> tuple[str, str]:
    return lot.airport_code, lot_source_id(lot)


def reported_capacity_is_zero(item: Any, *, kac: bool) -> bool:
    """원천이 용량을 정확히 0으로 보고했는가(폐쇄 신호). 해석할 수 없는 값('-', 'N/A')은 0이 아니다."""
    try:
        return parse_parking_capacity(item, provider="kac" if kac else "iiac") == 0
    except KrairportParseError:
        return False


# --- 요금 ---------------------------------------------------------------------------------


def kac_fee_rules(items: Sequence[ParkingFee], airport_code: str) -> list[ParsedFeeRule]:
    """SDK의 KAC 요금표를 저장 규칙으로 옮긴다. 차종·요일 조합의 값이 하나라도 없으면 그 조합은 만들지 않는다."""
    rules: list[ParsedFeeRule] = []
    observed_at = now_utc()  # KAC 요금 원천에는 갱신 시각이 없다 — 수신 시각이다.
    for item in items:
        if item.airport_code != airport_code:
            raise ValueError("요금표 공항이 요청 공항과 다릅니다.")
        for vehicle in ("small", "large"):
            for day_type, holiday in (("weekday", ""), ("holiday", "holiday_")):
                values = {name: getattr(item, f"{vehicle}_{holiday}{name}") for name in (
                    "free_minutes", "basic_minutes", "basic_fee", "unit_minutes", "unit_fee", "daily_max_fee",
                )}
                if any(value is None for value in values.values()):
                    continue
                if values["basic_minutes"] <= 0 or values["unit_minutes"] <= 0:
                    raise ValueError("요금표의 기본·추가 단위시간이 올바르지 않습니다.")
                rules.append(ParsedFeeRule(
                    airport_code=airport_code, airport_name=item.airport_name or airport_code,
                    parking_lot_name=item.parking_name, vehicle_size=vehicle, day_type=day_type,
                    source_updated_at=observed_at, raw_item=dict(item.raw), **values,
                ))
    if items and not rules:
        raise ValueError("완전한 주차요금 규칙을 제공받지 못했습니다.")
    return rules


def incheon_fee_rules(fees: Sequence[IiacParkingFee]) -> list[ParsedFeeRule]:
    """SDK의 인천 요금표 → 저장 규칙. 표 하나가 적용 주차장마다 평일·휴일 소형차 규칙이 된다.

    원천 표는 소형차만이고 평일·휴일을 나누지 않는다 — 대형차 규칙은 만들지 않는다(같은 금액 복제 금지).
    `raw_item_json`의 `fee_id`는 요금 선택(`fee_rules.select_fee_rules`)이 주차장별 규칙을 가리는 표지다.
    """
    rules: list[ParsedFeeRule] = []
    for fee in fees:
        raw_item = {
            "fee_id": fee.charge_id,
            "max_id": fee.daily_max_charge_id,
            "fee_items": [dict(item) for item in fee.raw_charge_items],
            "max_items": [dict(item) for item in fee.raw_daily_max_items],
        }
        for lot_prefix in fee.parking_names:
            for day_type in ("weekday", "holiday"):
                rules.append(ParsedFeeRule(
                    airport_code="ICN", airport_name="인천국제공항", parking_lot_name=lot_prefix,
                    vehicle_size="small", day_type=day_type, free_minutes=0,
                    basic_minutes=fee.basic_minutes, basic_fee=fee.basic_fee,
                    unit_minutes=fee.unit_minutes, unit_fee=fee.unit_fee, daily_max_fee=fee.daily_max_fee,
                    source_updated_at=to_utc(fee.updated_at), raw_item=raw_item,
                ))
    return rules
