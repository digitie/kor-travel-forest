"""주차장 Map 현재 상태의 검증·작은 typed pointer. provider 파싱을 복제하지 않는다."""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass
from collections.abc import Sequence
from datetime import timedelta

from krairport import parse_parking_observation
from sqlalchemy import delete, select

from app.core.time_utils import now_utc, serialize_utc
from app.models import ParkingCurrent, ReferenceExportState
from app.services.parking_records import (
    PARKING_SOURCE_PROVIDERS, parking_record, parking_row_identity, reported_capacity_is_zero, source_items,
)
from app.services.reference_exports import promote_reference, reference_below_quarter

KIND = "parking-current"
#: 한 주차 원천 응답에서 격리하고 나머지로 current를 승격할 수 있는 무효 행의 최대 비율.
#: 2026-11-09~13 운영에서 IIAC 관측시각 표기(`.000`) 하나로 그 원천의 모든 행이 거부되고 run이 실패했다(835건).
#: 행 단위 결함(용량 0으로 닫힌 주차장, 미매핑 공항, 한 행의 깨진 시각)은 나머지 정상 주차장의 현재값을 막지
#: 않게 격리한다. 원천 행 수가 작아(KAC 약 25, IIAC 약 20) 비율이 크면 응답 계약 변경으로 보고 지금처럼
#: 원천 전체를 거부한다. 20%(5행 중 1행)는 한두 행 결함은 받고 계약 변경은 거부하는 경계다.
PARKING_MAX_INVALID_RATIO = 0.2
#: 무효 행으로 이번 집합에서 빠진 직전 current 주차장을 유지하는 최대 관측 나이(값·관측시각은 그대로).
#: 한 주기 결함으로 소비자(Map)가 주차장을 삭제로 읽지 않게 하되, 계속 무효인 주차장을 오래된 값으로 남기지 않는다.
PARKING_CARRY_FORWARD_MAX_AGE = timedelta(hours=1)


@dataclass(frozen=True, slots=True)
class ParkingPayload:
    """검증한 주차 원천 응답. `invalid_rows`는 격리한(current에서 뺀) 원천 행 수다."""

    history_rows: list
    current_rows: list
    received_rows: int
    invalid_rows: int
    #: 격리한 행 중 SDK가 주차장을 식별한 것의 `(airport_code, lot_id)`. 직전 current 값을 넘길 대상이다.
    #: 용량 0(폐쇄)으로 거부한 행과 식별할 수 없는 행은 넣지 않는다(넘기지 않는다).
    carry_identities: frozenset = frozenset()
    #: 격리한 행의 가장 흔한 사유(`<예외 이름>: <메시지>` — SDK 메시지는 키·규칙 이름뿐, 값 없음). 없으면 None.
    invalid_reason: str | None = None


def _reason_summary(reasons: Counter) -> str:
    """가장 흔한 격리 사유와 그 행 수. 거절 메시지·`parse_error`에 붙인다(값 없이 이름만)."""
    if not reasons:
        return ""
    reason, count = reasons.most_common(1)[0]
    return f"; 대표 사유({count}행): {reason}"


def parking_scope(settings, source):
    airports = ["ICN"] if source == "incheon_parking" else sorted(set(settings.supported_airport_codes) - {"ICN"})
    return hashlib.sha256((source + ":" + ",".join(airports)).encode()).hexdigest()


def parking_sources(settings):
    sources = []
    if set(settings.supported_airport_codes) - {"ICN"}:
        sources.append("kac_parking")
    if settings.enable_incheon_collection:
        sources.append("incheon_parking")
    return tuple(sources)


def validate_parking_payload(settings, source, response) -> ParkingPayload:
    """완결 receipt를 확인하고 행 단위로 검증한다. 무효 행은 격리하고 비율 초과만 원천 전체를 거부한다.

    집합 단위 결함(완결 증거 없음·건수 불일치·identity 중복·유효 행 0)은 지금처럼 전체 거부다. 행 단위 결함
    (SDK 엄격 해석 실패 — 필드 누락·미지 공항·깨진 시각·수치, 용량 0, 미래 시각)은 그 행만 current에서 빼고
    `invalid_rows`로 센다. 이력 행은 SDK가 해석한 행을 행 단위로 남긴다(용량 0·미래 시각 행도 이력에는 남는다.
    한 행의 해석 실패가 같은 원천의 다른 이력을 지우지 않는다).
    """
    proof = response.completion
    if not isinstance(proof, dict) or not proof.get("complete"):
        raise ValueError("주차장 원천 전체 수신 증거가 없습니다")
    raw_items = source_items(response.body_text)
    if not 0 < len(raw_items) <= 2000 or proof.get("item_count") != len(raw_items):
        raise ValueError("주차장 완결 집합 크기가 올바르지 않습니다")
    kac = source == "kac_parking"
    provider = PARKING_SOURCE_PROVIDERS[source]
    history_rows = []
    current_rows = []
    invalid = 0
    carry: set[tuple[str, str]] = set()
    reasons: Counter = Counter()
    for item in raw_items:
        parse_reason = None
        try:
            observation = parse_parking_observation(item, provider=provider)
        except Exception as exc:  # noqa: BLE001 — 한 원천 행의 해석 실패는 그 행에만 국한한다.
            observation = None
            # 예외 이름을 남겨 `KrairportSchemaDriftError`가 `SOURCE_SCHEMA_DRIFT`로 분류되게 한다.
            parse_reason = f"{type(exc).__name__}: {exc}"
        if observation is not None:
            # 이력은 저장 계약의 관측시각 정밀도(IIAC 분 단위), current는 SDK 정본(초 단위)이다.
            history_rows.append(parking_record(observation, source, history=True))
        try:
            if observation is None:
                raise ValueError(parse_reason or "주차장 원천 행을 해석하지 못했습니다")
            row = parking_record(observation, source, history=False)
            if (row.source != source or not row.lot_name or not row.lot_id
                    or row.total_spaces <= 0 or row.occupied_spaces < 0
                    or row.observed_at.tzinfo is None):
                raise ValueError("주차장 원천 필수값이 올바르지 않습니다")
            # 현재 API가 미래 시각을 성공으로 승인하지 않는다.
            if (serialize_utc(row.observed_at) - now_utc()).total_seconds() > 300:
                raise ValueError("주차장 관측시각이 미래입니다")
        except Exception as exc:  # noqa: BLE001 — SDK 정본 검증 오류 종류와 무관하게 그 행만 격리한다.
            invalid += 1
            reasons[parse_reason or str(exc)] += 1
            # 주차장은 알지만 이번 값이 무효다(깨진 시각·수치 등 — 행 전체를 해석하지 못해도 식별자는 안다).
            # 원천이 용량을 정확히 0으로 보고한 행은 폐쇄 신호라 넘기지 않는다(해석할 수 없는 용량 값은 폐쇄가 아니다).
            identity = parking_row_identity(item, kac=kac)
            if identity is not None and not reported_capacity_is_zero(item, kac=kac):
                carry.add(identity)
            continue
        current_rows.append(row)
    if not current_rows:
        raise ValueError(f"주차장 원천에 유효한 행이 없습니다(received_rows={len(raw_items)}, invalid_rows={invalid})"
                         + _reason_summary(reasons))
    if invalid > len(raw_items) * PARKING_MAX_INVALID_RATIO:
        raise ValueError(f"주차장 원천 무효 행 비율이 상한을 넘었습니다(received_rows={len(raw_items)}, "
                         f"parsed_rows={len(raw_items) - invalid}, invalid_rows={invalid})" + _reason_summary(reasons))
    identities = [(row.airport_code, row.lot_id) for row in current_rows]
    if len(set(identities)) != len(current_rows):
        raise ValueError("주차장 원천 identity가 중복됩니다")

    def selected(values):
        return [row for row in values if source == "incheon_parking" or row.airport_code in settings.supported_airport_codes]
    supported = settings.supported_airport_codes
    return ParkingPayload(history_rows=selected(history_rows), current_rows=selected(current_rows),
                          received_rows=len(raw_items), invalid_rows=invalid,
                          invalid_reason=_reason_summary(reasons).removeprefix("; ") or None,
                          carry_identities=frozenset(identity for identity in carry
                                                     if source == "incheon_parking" or identity[0] in supported))


async def store_parking_current(session, settings, *, source, run_id, observations: Sequence, proof, lot_ids,
                                carry_identities: frozenset = frozenset()):
    """`carry_identities`는 이번 원천 응답에서 격리한 행의 `(airport_code, lot_id)`다.

    current는 완결 집합 계약이다(빠진 주차장 = 소비자에서 삭제). 직전 head에 있었는데 이번 집합에 없는 주차장 중
    **격리한 행이 가리키는 주차장만**, 관측이 `PARKING_CARRY_FORWARD_MAX_AGE` 안인 직전 current 행을 값·관측시각
    그대로 새 세대에 넣는다. 응답에서 정말 사라진 주차장은 식별자가 맞지 않아 넘기지 않는다(건수로 맞추면 한 주차장의
    소멸과 다른 주차장의 무효 행이 겹칠 때 사라진 주차장을 최대 1시간 내보냈다).
    """
    scope = parking_scope(settings, source)
    old = await session.scalar(select(ReferenceExportState).where(
        ReferenceExportState.kind == KIND, ReferenceExportState.scope_key == scope,
    ).with_for_update())
    if old and old.attempt_order > run_id:
        raise ValueError("옛 주차 수집은 새 성공집합을 덮을 수 없습니다")
    if not observations or (old and reference_below_quarter(len(old.member_ids), len(observations))):
        raise ValueError("주차장 빈/급감 집합은 이전 성공을 보존합니다")
    now = now_utc()
    ids = []
    pending = []
    for value in observations:
        lot_id = lot_ids.get((value.airport_code, value.lot_id))
        if lot_id is None:
            raise ValueError("주차장 이력 저장과 current membership이 일치하지 않습니다")
        row = await session.get(ParkingCurrent, (source, scope, lot_id))
        if row is None:
            row = ParkingCurrent(source=source, scope_key=scope, parking_lot_id=lot_id, generation="pending")
            session.add(row)
        # 원천 replay의 이력 INSERT skip과 무관하게 membership을 확정한다. 늦은 값은 최신 값을 덮지 않는다.
        if row.observed_at is None or serialize_utc(value.observed_at) >= serialize_utc(row.observed_at):
            row.airport_code = value.airport_code
            row.lot_code = value.lot_id
            row.name = value.lot_name
            row.total_spaces = value.total_spaces
            row.occupied_spaces = value.occupied_spaces
            row.available_spaces = max(value.total_spaces - value.occupied_spaces, 0)
            row.observed_at = value.observed_at
            row.collected_at = now
        ids.append(lot_id)
        pending.append(row)
    if carry_identities and old is not None:
        present = set(ids)
        cutoff = now - PARKING_CARRY_FORWARD_MAX_AGE
        for lot_id in old.member_ids:
            if lot_id in present:
                continue
            row = await session.get(ParkingCurrent, (source, scope, lot_id))
            if (row is not None and row.generation == old.generation and row.observed_at is not None
                    and (row.airport_code, row.lot_code) in carry_identities
                    and serialize_utc(row.observed_at) >= cutoff):
                ids.append(lot_id)
                pending.append(row)
    await promote_reference(session, kind=KIND, scope=scope, run_id=run_id,
                            confirmed_at=min(now, *(serialize_utc(v.observed_at) for v in observations)),
                            member_ids=ids, proof={**proof, "source": source})
    await session.flush()
    head = await session.get(ReferenceExportState, (KIND, scope))
    head.last_attempt_at = now
    for row in pending:
        row.generation = head.generation
    # 신규 행도 같은 transaction에서 확정한다. 이전 cursor는 별도 immutable DTO를 읽는다.
    await session.flush()
    await session.execute(delete(ParkingCurrent).where(
        ParkingCurrent.source == source, ParkingCurrent.scope_key == scope,
        ParkingCurrent.generation != head.generation,
    ))
