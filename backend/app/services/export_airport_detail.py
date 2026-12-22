"""공항 상세 service export(ADR-013 내부 채널): 하루 출도착과 주차 현황·평소 대비·요일×시 패턴.

service export 토큰을 가진 서버 소비자(PinVi 직접 호출, Map)가 공항 IATA 코드 하나로 상세 시트를 채운다. 계산·원천 조회를
새로 만들지 않는다.

- 출도착: 공개 `/v1/flights/status`와 같은 `FlightStatusService`(공항·날짜별 캐시, 오늘 아닌 날짜는 30분, 호출 제한 보류 캐시,
  같은 공항·날짜 single-flight, `upstream_error` 60초 캐시 — 공개 경로와 공유)를 부른다. 이 export는 그 앞에 **실패 보류**
  (서비스 캐시 밖의 예상 밖 예외·대기 상한 이후 실패 뒤 `FLIGHT_FAILURE_HOLD_SECONDS` 동안 제공기관을 다시 부르지 않고 503 —
  그동안 공개 경로가 캐시를 채웠으면 캐시를 낸다)와 대기 상한(`FLIGHT_WAIT_SECONDS`, 넘으면 503, 조회는 끝까지 돌아 캐시를
  채운다)을 둔다.
- 주차: 공개 `/v1/parking/current`(`latest_parking_statuses`), `/v1/parking/outlook`(`parking_outlook`, 입차 시각 = 지금),
  `/v1/parking/analytics/by-weekday-hour`의 사전집계(`analytics_caches`, 없으면 null — 요청 경로에서 계산하지 않는다)를 한
  snapshot에서 읽는다.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections.abc import AsyncIterator, Callable
from datetime import date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from krairport import get_airport_or_none
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.export_guard import ExportDeadlineRoute
from app.core.problems import ProblemCode, RETRY_AFTER_SECONDS, coded_not_found, unavailable
from app.core.time_utils import now_utc, serialize_utc, to_seoul
from app.models import Airport
from app.schemas import (
    AirportFlightsExport, AirportParkingExport, ExportParkingLot, ExportParkingLotTypical, ExportParkingTotals,
    ExportParkingTypicalNow, ExportParkingWeekdayHour, ExportParkingWeekdayRow, FlightStatusItem, ParkingOutlookLot,
    ParkingStatus, ServiceExportMeta,
)
from app.services.analytics_cache import DEFAULT_WEEKDAY_HOUR_DAYS, METRIC_WEEKDAY_HOUR, load_cached_analytics
from app.services.export_price_history import _response, history_statement_deadline
from app.services.flight_status import FLIGHT_DATE_WINDOW_DAYS, FlightStatusService
from app.services.parking_outlook import parking_outlook
from app.services.parking_status import latest_parking_statuses

logger = logging.getLogger(__name__)

#: 출도착 export가 제공기관 응답을 기다리는 상한(초). 공개 경로의 제공기관 호출은 timeout 15초·여러 페이지라 더 걸릴 수
#: 있다. 넘으면 503 `FLIGHTS_UPSTREAM_UNAVAILABLE`(`Retry-After` 15)이고 조회는 계속돼 끝나면 캐시를 채운다.
FLIGHT_WAIT_SECONDS = 20
FLIGHT_PENDING_RETRY_AFTER_SECONDS = 15
#: 제공기관 실패(`upstream_error`·예외) 뒤 이 경로가 같은 공항·날짜로 제공기관을 다시 부르지 않는 시간(초).
FLIGHT_FAILURE_HOLD_SECONDS = RETRY_AFTER_SECONDS[ProblemCode.FLIGHTS_UPSTREAM_UNAVAILABLE]
#: 받을 수 있는 날짜(`FLIGHT_DATE_WINDOW_DAYS`, 오늘 KST ± 1일)는 공개 경로와 같이 `flight_status`에 둔다.
#: 출도착을 조회할 수 있는 제공기관(krairport `Provider`). KAC 공항은 한국공항공사 GW, ICN은 인천공항 API다.
FLIGHT_PROVIDERS = frozenset({"kac", "iiac"})

#: 주차 export 문장별 서버 상한(밀리초). 요일×시 사전집계가 없을 때의 14일 계산(공항 하나)을 덮는다.
PARKING_STATEMENT_TIMEOUT_MS = 10_000
PARKING_TIMEOUT_DETAIL = "공항 주차 상세 조회가 제시간에 끝나지 않았습니다. 잠시 후 다시 조회하세요."
#: 이보다 오래된 관측은 "지금"이 아니다 — 합계·평소 비교에서 빼고, 가장 늦은 관측이 넘으면 meta.source_status=stale.
PARKING_FRESH_FOR = timedelta(minutes=30)
#: 평소 값: 지난 4주 같은 요일·같은 시(`parking_outlook` 기본). 표본일이 이보다 적은 주차장은 비교하지 않는다.
TYPICAL_HISTORY_DAYS = 28
TYPICAL_MIN_SAMPLE_DAYS = 2
#: 현재 점유율과 평소 점유율 차이(%p)가 이 이상이면 busier, 이 이하(음수)면 quieter, 그 사이는 usual.
COMPARISON_THRESHOLD_POINTS = 10.0
COMPARISON_LABELS = {"busier": "평소보다 붐빔", "usual": "평소와 비슷", "quieter": "평소보다 여유"}

#: 404 problem의 가산 `code`. 인증 실패 404에는 code가 없다.
AIRPORT_NOT_FOUND = "AIRPORT_NOT_FOUND"
AIRPORT_FLIGHTS_UNSUPPORTED = "AIRPORT_FLIGHTS_UNSUPPORTED"
AIRPORT_NO_PARKING_DATA = "AIRPORT_NO_PARKING_DATA"
_NOT_FOUND_DETAILS = {
    AIRPORT_NOT_FOUND: "운영 중인 국내 공항 IATA 코드가 아닙니다.",
    AIRPORT_FLIGHTS_UNSUPPORTED: "이 공항의 출도착을 제공하는 제공기관이 없습니다.",
    AIRPORT_NO_PARKING_DATA: "이 공항의 저장된 주차 관측이 없습니다(has_parking_data=false).",
}

Comparison = Literal["busier", "usual", "quieter", "insufficient"]


class AirportDetailMissing(Exception):
    """이 공항으로는 낼 것이 없다(404 + code)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _iata(value: str) -> str:
    return value.upper()


def _flight_airport(iata: str) -> str | None:
    """출도착을 낼 수 없으면 404 code, 낼 수 있으면 None."""
    airport = get_airport_or_none(iata)
    if airport is None or not airport.active:
        return AIRPORT_NOT_FOUND
    provider = getattr(airport.provider, "value", airport.provider)
    return None if provider in FLIGHT_PROVIDERS else AIRPORT_FLIGHTS_UNSUPPORTED


class FlightHolds:
    """제공기관 실패 뒤 공항·날짜별 보류(이 export만). `upstream_error` 응답은 서비스가 60초 캐시하고, 이 보류는 서비스 밖에서
    난 예상 밖 예외·대기 상한 실패까지 덮는다.

    single-flight와 캐시는 `FlightStatusService`가 갖는다(공개 경로와 공유). 보류 중이라도 그동안 공개 경로가 캐시를 다시
    채웠으면 그 캐시를 낸다(`fetch_flights`가 보류보다 캐시를 먼저 본다).
    """

    def __init__(self) -> None:
        self._failed_until: dict[tuple[str, date], datetime] = {}

    def held_seconds(self, key: tuple[str, date]) -> int | None:
        until = self._failed_until.get(key)
        if until is None:
            return None
        remaining = (until - now_utc()).total_seconds()
        if remaining <= 0:
            self._failed_until.pop(key, None)
            return None
        return max(1, math.ceil(remaining))

    def hold(self, key: tuple[str, date]) -> None:
        now = now_utc()
        # 날짜 창(±1일)·공항 수가 작아 크지 않지만, 만료된 보류는 함께 지운다.
        for stale in [item for item, until in self._failed_until.items() if until <= now]:
            self._failed_until.pop(stale, None)
        self._failed_until[key] = now + timedelta(seconds=FLIGHT_FAILURE_HOLD_SECONDS)


async def fetch_flights(service: FlightStatusService, holds: FlightHolds, iata: str, local_date: date) -> dict[str, Any]:
    """캐시 → 보류 → 제공기관(공유 single-flight, 대기 상한) 순. 예상 밖 예외도 503으로 바꾼다(취소는 그대로 올린다)."""
    key = (iata, local_date)
    cached = service.peek(iata, local_date)
    if cached is not None:
        return cached
    held = holds.held_seconds(key)
    if held is not None:
        raise unavailable(ProblemCode.FLIGHTS_UPSTREAM_UNAVAILABLE,
                          "항공편 제공기관 조회가 최근 실패해 잠시 뒤 다시 조회합니다.", retry_after=held)
    waiting = asyncio.timeout(FLIGHT_WAIT_SECONDS)
    try:
        async with waiting:
            # 대기 상한으로 이 대기가 취소돼도 서비스의 조회는 끝까지 돌아 캐시를 채운다.
            payload = await service.get_status(iata, local_date)
    except TimeoutError as exc:
        if not waiting.expired():
            holds.hold(key)
            raise unavailable(ProblemCode.FLIGHTS_UPSTREAM_UNAVAILABLE, "항공편 제공기관의 응답을 확인하지 못했습니다.",
                              retry_after=FLIGHT_FAILURE_HOLD_SECONDS) from exc
        raise unavailable(ProblemCode.FLIGHTS_UPSTREAM_UNAVAILABLE,
                          "항공편 제공기관 응답을 기다리는 중입니다. 잠시 뒤 다시 조회하세요.",
                          retry_after=FLIGHT_PENDING_RETRY_AFTER_SECONDS) from exc
    except Exception as exc:  # noqa: BLE001 — CancelledError(BaseException)는 잡지 않는다.
        # 원문(키·URL)이 담길 수 있어 종류만 남긴다.
        logger.warning("flight export provider fetch failed type=%s airport=%s date=%s",
                       type(exc).__name__, iata, local_date.isoformat())
        holds.hold(key)
        raise unavailable(ProblemCode.FLIGHTS_UPSTREAM_UNAVAILABLE, "항공편 제공기관의 응답을 확인하지 못했습니다.",
                          retry_after=FLIGHT_FAILURE_HOLD_SECONDS) from exc
    if payload.get("status") == "upstream_error":
        holds.hold(key)
    return payload


def _flight_problem(payload: dict[str, Any], service: FlightStatusService, holds: FlightHolds,
                    key: tuple[str, date]) -> HTTPException:
    status = payload.get("status")
    if status in {"disabled", "config_error"}:
        return unavailable(ProblemCode.EXPORT_DISABLED, "항공편 조회가 운영 설정으로 꺼져 있거나 설정되지 않았습니다.")
    if status == "rate_limited":
        until = service.cached_until(*key)
        seconds = None if until is None else max(1, math.ceil((until - now_utc()).total_seconds()))
        return unavailable(ProblemCode.FLIGHTS_RATE_LIMITED, "항공편 제공기관 호출 제한으로 조회를 보류했습니다.",
                           retry_after=seconds)
    held = holds.held_seconds(key)
    if held is None:
        until = service.cached_until(*key)
        held = None if until is None else max(1, math.ceil((until - now_utc()).total_seconds()))
    return unavailable(ProblemCode.FLIGHTS_UPSTREAM_UNAVAILABLE, "항공편 제공기관의 응답을 확인하지 못했습니다.",
                       retry_after=held)


def _flights_page(payload: dict[str, Any], iata: str, local_date: date,
                  direction: Literal["departure", "arrival"] | None) -> AirportFlightsExport:
    items = [FlightStatusItem.model_validate(item) for item in payload.get("items", [])]
    if direction is not None:
        items = [item for item in items if item.direction == direction]
    return AirportFlightsExport(
        meta=ServiceExportMeta(generated_at=now_utc(), source_collected_at=serialize_utc(payload["generated_at"]),
                               source_status="ok", item_count=len(items)),
        airport_code=iata, local_date=local_date, direction=direction, source=str(payload.get("source")),
        status=payload["status"], items=items,
    )


def _ratio(occupied: float, total: float) -> float | None:
    return round(100 * occupied / total, 1) if total > 0 else None


def _classify(difference: float | None) -> Comparison:
    if difference is None:
        return "insufficient"
    if difference >= COMPARISON_THRESHOLD_POINTS:
        return "busier"
    if difference <= -COMPARISON_THRESHOLD_POINTS:
        return "quieter"
    return "usual"


def _typical(item: ParkingOutlookLot | None, total_spaces: int) -> ExportParkingLotTypical | None:
    """평소 점유율은 **지금의 총면**을 분모로 한다(일부 구역 폐쇄로 총면이 줄었을 때 평소를 더 한가하게 보는 치우침 방지).
    지금 총면이 0이면 표본 기간 최대 총면을 쓴다."""
    if item is None:
        return None
    base = total_spaces if total_spaces > 0 else item.maximum_capacity
    if base <= 0:
        return None
    return ExportParkingLotTypical(
        sample_days=item.sample_days, average_available_spaces=item.average_available_spaces,
        minimum_available_spaces=item.minimum_available_spaces, maximum_available_spaces=item.maximum_available_spaces,
        full_day_ratio=item.full_day_ratio, capacity=item.maximum_capacity,
        occupancy_ratio=round(100 * (1 - min(item.average_available_spaces, base) / base), 1),
    )


def build_parking_page(
    airport: Airport, statuses: list[ParkingStatus], outlook: list[ParkingOutlookLot], weekday: int, hour: int,
    patterns: list[dict[str, Any]] | None, now: datetime,
) -> AirportParkingExport:
    """현재 관측·평소(같은 요일·시) 요약·요일×시 패턴을 시트 하나의 응답으로 묶는다(계산 없음, 비교만)."""
    typical_by_lot = {item.parking_lot_id: item for item in outlook}
    lots: list[ExportParkingLot] = []
    fresh_rows: list[ParkingStatus] = []
    compared: list[tuple[ParkingStatus, ExportParkingLotTypical]] = []
    for status in statuses:
        observed_at = serialize_utc(status.observed_at)
        fresh = now - observed_at <= PARKING_FRESH_FOR
        typical = _typical(typical_by_lot.get(status.parking_lot_id), status.total_spaces)
        now_ratio = _ratio(status.occupied_spaces, status.total_spaces)
        comparable = (fresh and typical is not None and typical.sample_days >= TYPICAL_MIN_SAMPLE_DAYS
                      and now_ratio is not None)
        lots.append(ExportParkingLot(
            parking_lot_id=status.parking_lot_id, parking_lot_name=status.parking_lot_name, terminal=status.terminal,
            category=status.category, available_spaces=status.available_spaces, total_spaces=status.total_spaces,
            occupied_spaces=status.occupied_spaces, occupancy_ratio=now_ratio, status_level=status.status_level,
            congestion_label=status.congestion_label, observed_at=observed_at, fresh=fresh, typical=typical,
            comparison=_classify(now_ratio - typical.occupancy_ratio) if comparable else "insufficient",
        ))
        if fresh:
            fresh_rows.append(status)
        if comparable:
            compared.append((status, typical))
    total = sum(row.total_spaces for row in fresh_rows)
    totals = ExportParkingTotals(
        lot_count=len(fresh_rows),
        available_spaces=sum(row.available_spaces for row in fresh_rows) if fresh_rows else None,
        total_spaces=total if fresh_rows else None,
        occupancy_ratio=_ratio(sum(row.occupied_spaces for row in fresh_rows), total) if fresh_rows else None,
        observed_at=max(serialize_utc(row.observed_at) for row in fresh_rows) if fresh_rows else None,
    )
    now_ratio = typical_ratio = difference = None
    if compared:
        now_ratio = _ratio(sum(row.occupied_spaces for row, _ in compared), sum(row.total_spaces for row, _ in compared))
        # 주차장별 평소 값과 같은 분모(지금의 총면)다.
        capacity = sum(row.total_spaces for row, _ in compared)
        typical_available = sum(min(typical.average_available_spaces, row.total_spaces) for row, typical in compared)
        typical_ratio = _ratio(capacity - typical_available, capacity)
        if now_ratio is not None and typical_ratio is not None:
            difference = round(now_ratio - typical_ratio, 1)
    comparison = _classify(difference)
    rows = None if patterns is None else [ExportParkingWeekdayRow(
        weekday=pattern["weekday"], weekday_name=pattern["weekday_name"], observations=pattern["observations"],
        average_available_spaces=[bucket["average_available_spaces"] for bucket in pattern["hourly_buckets"]],
    ) for pattern in patterns]
    latest = max(serialize_utc(status.observed_at) for status in statuses)
    return AirportParkingExport(
        meta=ServiceExportMeta(generated_at=now_utc(), source_collected_at=latest,
                               source_status="stale" if now - latest > PARKING_FRESH_FOR else "ok",
                               item_count=len(lots)),
        airport_code=airport.code, airport_name=airport.name_ko, totals=totals, lots=lots,
        typical_now=ExportParkingTypicalNow(
            weekday=weekday, hour=hour, history_days=TYPICAL_HISTORY_DAYS, minimum_sample_days=TYPICAL_MIN_SAMPLE_DAYS,
            threshold_points=COMPARISON_THRESHOLD_POINTS, lot_count=len(compared), occupancy_ratio=now_ratio,
            typical_occupancy_ratio=typical_ratio, difference_points=difference, comparison=comparison,
            label=COMPARISON_LABELS.get(comparison),
        ),
        weekday_hour_available=rows is not None,
        weekday_hour=None if rows is None else ExportParkingWeekdayHour(history_days=DEFAULT_WEEKDAY_HOUR_DAYS, rows=rows),
    )


async def _weekday_hour_patterns(session: AsyncSession, airport: Airport) -> list[dict] | None:
    """대시보드 요일×시 히트맵의 사전집계(갱신 대기 중인 직전 값 최대 2시간 포함). 없으면 None.

    요청 경로에서 14일 원본을 Python으로 다시 계산하지 않는다 — 단일 uvicorn worker의 event loop를 수 초 막는다.
    사전집계는 공항 수집 뒤 정기 갱신(`refresh_default_analytics_cache`)이 채운다.
    """
    cached = await load_cached_analytics(
        session, metric=METRIC_WEEKDAY_HOUR, airport_code=airport.code, parking_lot_id=None,
        days=DEFAULT_WEEKDAY_HOUR_DAYS, refresh_grace=True,
    )
    return list(cached) if cached is not None else None


async def read_airport_parking(session: AsyncSession, iata: str) -> AirportParkingExport:
    if session.bind.dialect.name == "postgresql":
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        await session.execute(text(f"SET LOCAL statement_timeout = {int(PARKING_STATEMENT_TIMEOUT_MS)}"))
    airport = await session.scalar(select(Airport).where(Airport.code == iata))
    if airport is None:
        known = get_airport_or_none(iata)
        raise AirportDetailMissing(AIRPORT_NO_PARKING_DATA if known is not None and known.active else AIRPORT_NOT_FOUND)
    statuses = await latest_parking_statuses(session, airport.id)
    if not statuses:
        raise AirportDetailMissing(AIRPORT_NO_PARKING_DATA)
    now = now_utc()
    outlook = await parking_outlook(session, airport, now, TYPICAL_HISTORY_DAYS)
    patterns = await _weekday_hour_patterns(session, airport)
    local = to_seoul(now)
    return build_parking_page(airport, statuses, outlook.items, local.weekday(), local.hour, patterns, now)


def build_airport_detail_router(get_db: Callable[..., AsyncIterator[AsyncSession]]) -> APIRouter:
    # 상위 service router의 token/peer Depends를 그대로 상속한다.
    router = APIRouter(route_class=ExportDeadlineRoute)
    holds = FlightHolds()
    iata_path = Path(pattern=r"^[A-Za-z]{3}$", description="IATA 공항 코드(대소문자 무관). `/airports` export의 code")

    @router.get(
        "/airports/{iata}/flights", response_model=AirportFlightsExport,
        responses={200: {"headers": {
            "ETag": {"schema": {"type": "string"}, "description": "출도착 목록의 weak ETag(meta.generated_at 제외)"},
            "Content-Encoding": {"schema": {"type": "string"}, "description": "요청 시 gzip 지원"},
        }}, 304: {"description": "같은 출도착 목록"}, 404: {}, 422: {}, 503: {}},
    )
    async def airport_flights_export(
        request: Request,
        iata: str = iata_path,
        local_date: date | None = Query(default=None, description=(
            "한국(KST) 날짜 YYYY-MM-DD. 생략하면 오늘. 오늘 ±1일만 받는다(그 밖은 422)")),
        direction: Literal["departure", "arrival"] | None = Query(default=None, description="생략하면 전체"),
    ) -> Response:
        """공항 하루 출발·도착 편(공개 `/v1/flights/status`와 같은 제공기관 조회·같은 캐시·같은 item schema).

        제공기관 호출은 공항·날짜별 캐시(오늘 기본 5분, 다른 날짜 30분)를 공유하고, 동시 요청은 진행 중인 한 조회를 기다린다.
        응답이 큰 날(인천 하루 약 1천 편)도 한 응답이다(gzip). 페이지·`since`는 아직 없다. 404 problem의
        `code`: `AIRPORT_NOT_FOUND`(운영 중인 국내 공항이 아님), `AIRPORT_FLIGHTS_UNSUPPORTED`(출도착 제공기관 없음).
        503: `FLIGHTS_UPSTREAM_UNAVAILABLE`(제공기관 실패 — 실패 뒤 60초 동안은 다시 부르지 않는다 — 또는 20초 대기 초과),
        `FLIGHTS_RATE_LIMITED`(제공기관 호출 제한 보류), `EXPORT_DISABLED`(설정으로 꺼짐·키 없음). 모두 `Retry-After`가 있다.
        """
        code = _iata(iata)
        missing = _flight_airport(code)
        if missing is not None:
            return coded_not_found(request, missing, _NOT_FOUND_DETAILS[missing])
        today = to_seoul(now_utc()).date()
        day = local_date or today
        if abs((day - today).days) > FLIGHT_DATE_WINDOW_DAYS:
            raise HTTPException(422, "local_date는 오늘(KST) 앞뒤 하루 안이어야 합니다.")
        service: FlightStatusService = request.app.state.flight_status_service
        payload = await fetch_flights(service, holds, code, day)
        if payload.get("status") not in {"success", "sample"} or payload.get("error_message"):
            raise _flight_problem(payload, service, holds, (code, day))
        return _response(_flights_page(payload, code, day, direction), request, cursor_epoch=None,
                         cursor_revision=None)

    @router.get(
        "/airports/{iata}/parking", response_model=AirportParkingExport,
        responses={200: {"headers": {
            "ETag": {"schema": {"type": "string"}, "description": "주차 상세의 weak ETag(meta.generated_at 제외)"},
            "Content-Encoding": {"schema": {"type": "string"}, "description": "요청 시 gzip 지원"},
        }}, 304: {"description": "같은 주차 상세"}, 404: {}, 503: {}},
    )
    async def airport_parking_export(
        request: Request, iata: str = iata_path, session: AsyncSession = Depends(get_db),
    ) -> Response:
        """공항 주차 상세: 주차장별 현재 잔여·총면·관측 시각, 지금 시간대의 평소 대비, 요일×시 평균 잔여.

        `lots[]`는 공개 `/v1/parking/current`, `lots[].typical`은 `/v1/parking/outlook`(입차 시각 = 지금, 지난 28일),
        `weekday_hour`는 `/v1/parking/analytics/by-weekday-hour`(14일)의 사전집계다(없으면 null, `weekday_hour_available=false`). `typical_now`는 30분 이내 관측이고
        표본일이 2일 이상인 주차장만 합쳐 현재 점유율과 평소 점유율 차이(±10%p)로 busier·usual·quieter를 낸다(못 하면
        insufficient). 404 problem의 `code`: `AIRPORT_NOT_FOUND`, `AIRPORT_NO_PARKING_DATA`(`/airports` export의
        has_parking_data=false). 문장 상한(10초) 초과는 503 `EXPORT_QUERY_TIMEOUT`.
        """
        code = _iata(iata)
        try:
            async with history_statement_deadline(session, request, label="airport parking",
                                                  detail=PARKING_TIMEOUT_DETAIL):
                page = await read_airport_parking(session, code)
        except AirportDetailMissing as exc:
            await session.rollback()
            return coded_not_found(request, exc.code, _NOT_FOUND_DETAILS[exc.code])
        # gzip/JSON CPU 작업 중에는 DB 연결을 잡지 않는다.
        await session.rollback()
        return _response(page, request, cursor_epoch=None, cursor_revision=None)

    return router
