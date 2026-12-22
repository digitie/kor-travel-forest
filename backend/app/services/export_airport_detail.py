"""공항 상세 service export(ADR-013 내부 채널): 하루 출도착.

service export 토큰을 가진 서버 소비자(PinVi 직접 호출, Map)가 공항 IATA 코드 하나로 상세 시트를 채운다. 공개
`/v1/flights/status`와 같은 `FlightStatusService`(공항·날짜별 캐시, 오늘 아닌 날짜는 30분, 호출 제한 보류 캐시,
같은 공항·날짜 single-flight, `upstream_error` 60초 캐시 — 공개 경로와 공유)를 부른다. 이 export는 그 앞에 **실패 보류**
(서비스 캐시 밖의 예상 밖 예외·대기 상한 이후 실패 뒤 `FLIGHT_FAILURE_HOLD_SECONDS` 동안 제공기관을 다시 부르지 않고 503 —
그동안 공개 경로가 캐시를 채웠으면 캐시를 낸다)와 대기 상한(`FLIGHT_WAIT_SECONDS`, 넘으면 503, 조회는 끝까지 돌아 캐시를
채운다)을 둔다.
"""

from __future__ import annotations

import asyncio
import logging
import math
from datetime import date, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Path, Query, Request, Response
from krairport import get_airport_or_none

from app.core.export_guard import ExportDeadlineRoute
from app.core.problems import ProblemCode, RETRY_AFTER_SECONDS, coded_not_found, unavailable
from app.core.time_utils import now_utc, serialize_utc, to_seoul
from app.schemas import (
    AirportFlightsExport, FlightStatusItem, ServiceExportMeta,
)
from app.services.export_price_history import _response
from app.services.flight_status import FLIGHT_DATE_WINDOW_DAYS, FlightStatusService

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

#: 404 problem의 가산 `code`. 인증 실패 404에는 code가 없다.
AIRPORT_NOT_FOUND = "AIRPORT_NOT_FOUND"
AIRPORT_FLIGHTS_UNSUPPORTED = "AIRPORT_FLIGHTS_UNSUPPORTED"
_NOT_FOUND_DETAILS = {
    AIRPORT_NOT_FOUND: "운영 중인 국내 공항 IATA 코드가 아닙니다.",
    AIRPORT_FLIGHTS_UNSUPPORTED: "이 공항의 출도착을 제공하는 제공기관이 없습니다.",
}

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


def build_airport_detail_router() -> APIRouter:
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

    return router
