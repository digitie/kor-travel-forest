from __future__ import annotations

import asyncio
import logging
import re
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from krairport import AsyncTokenBucket, Flight, KrairportClient
from krairport.exceptions import KrairportError, KrairportRateLimitError

from kortravelcommon.web.timing_context import credit_load, detached_context, record_load_wait

from app.core.config import Settings
from app.services import runtime_settings
from app.core.time_utils import now_utc, serialize_utc, to_seoul

#: 공개 요청 경로의 인천 조회 SDK 재시도: 한 번(짧은 backoff)만, Retry-After는 3초까지만 기다린다(python-krairport-api #15).
PUBLIC_REQUEST_RETRIES = 1
PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS = 3.0
#: 출발·도착을 합한 SDK 조회 수 상한. 인천 하루(방향별 약 1,200행)는 1,000행 페이지로 4번이다.
#: KAC는 하루가 100행을 넘으면 총건수 확인 조회 1번 뒤 예정시각 구간으로 이어 읽는다(김포·제주 약 8번).
FLIGHT_STATUS_MAX_PAGES = 20
#: Retry-After가 있는 rate_limited 응답의 최소 캐시(초) — 방문자마다 다시 부르지 않게.
RATE_LIMITED_MIN_CACHE_SECONDS = 30
#: 공공데이터 GW 초당 제한(결과 코드 23)의 보류(초). 일일 호출량(22)처럼 `upstream_rate_limit_backoff_seconds`(1시간)
#: 붙잡지 않는다 — 몇 초 뒤면 풀리는 제한이다.
PER_SECOND_LIMIT_CACHE_SECONDS = 30
PER_SECOND_LIMIT_CODES = frozenset({"23"})
#: `upstream_error`(제공기관 실패·형식 변경 포함)의 짧은 캐시(초). 행 하나·키 이름 하나의 이탈이 방문마다 다시 부르는
#: 호출 폭주가 되지 않게 한다. 공항 출도착 export의 실패 보류(`FLIGHT_FAILURE_HOLD_SECONDS`)와 같은 값이다.
UPSTREAM_ERROR_CACHE_SECONDS = 60
#: 공항·날짜 캐시 상한(LRU). 공개 경로·export 모두 오늘 ±1일만 받으므로 공항 수 × 3이면 충분하다.
FLIGHT_STATUS_CACHE_MAX_ENTRIES = 128
#: 비행편 제공기관 호출 공유 한도: 프로세스 안 초당 호출 수와 동시에 도는 공항·날짜 조회 수.
FLIGHT_STATUS_MAX_RPS = 4.0
FLIGHT_STATUS_CONCURRENCY = 4
#: 비행편을 조회할 수 있는 날짜 창(오늘 KST ± 일). 공개 `/v1/flights/status`와 공항 출도착 export가 같이 쓴다.
FLIGHT_DATE_WINDOW_DAYS = 1
#: 한 공항·날짜 조회(인천은 GET 약 4번, 재시도 포함)의 전체 상한(초). 넘으면 `upstream_error`.
FLIGHT_STATUS_DEADLINE_SECONDS = 45
#: 오늘(KST)이 아닌 날짜 응답의 최소 캐시(초).
NON_TODAY_CACHE_SECONDS = 1800
SERVICE_KEY_PATTERN = re.compile(r"(serviceKey=)[^&'\"\s]+", re.IGNORECASE)
KAC_SOURCE = "kac_flight_status_gateway"
INCHEON_SOURCE = "incheon_flight_status"
SAMPLE_SOURCES = frozenset({"sample_flight_status", "sample_incheon_flight_status"})
#: 제공기관이 이름을 주지 않는 자기 공항 쪽 표시 이름. 인천 DeOdp는 상대 공항 이름만 준다(라이브러리는 코드만 채운다).
HOME_AIRPORT_LABELS = {"ICN": "인천"}
_KST = ZoneInfo("Asia/Seoul")
logger = logging.getLogger(__name__)

#: 키 없는 개발·시험용 예시(direction, 편명, 항공사, 출발지, 도착지, 예정 HHMM, 변경 HHMM, 상태, 노선). 실제 운항이 아니다.
_SAMPLE_FLIGHTS: dict[str, tuple[tuple[str, ...], ...]] = {
    "GMP": (
        ("departure", "KE1101", "대한항공", "김포", "제주", "0830", "0840", "출발", "국내"),
        ("arrival", "OZ8922", "아시아나항공", "제주", "김포", "1015", "1020", "도착", "국내"),
    ),
    "PUS": (
        ("departure", "BX8804", "에어부산", "김해", "김포", "0910", "0910", "출발", "국내"),
        ("arrival", "7C505", "제주항공", "제주", "김해", "1125", "1128", "도착", "국내"),
    ),
    "CJU": (
        ("departure", "LJ501", "진에어", "제주", "김포", "0745", "0745", "출발", "국내"),
        ("arrival", "KE1207", "대한항공", "김포", "제주", "1240", "1247", "도착", "국내"),
    ),
    "ICN": (
        ("departure", "KE901", "대한항공", "", "파리/샤를드골", "0930", "0945", "출발", "I"),
        ("arrival", "OZ202", "아시아나항공", "로스앤젤레스", "", "1120", "1128", "도착", "I"),
    ),
}


@dataclass(slots=True, frozen=True)
class FlightSourceResponse:
    """제공기관 하루 출도착. `flights`는 python-krairport-api가 해석·검증한 행 그대로다(공동운항 판매편 포함)."""

    source: str
    flights: tuple[Flight, ...]


class FlightStatusClient:
    async def fetch_status(self, airport_code: str, local_date: date) -> FlightSourceResponse:
        raise NotImplementedError


class FlightStatusUpstreamError(RuntimeError):
    pass


class FixtureFlightStatusClient(FlightStatusClient):
    async def fetch_status(self, airport_code: str, local_date: date) -> FlightSourceResponse:
        code = airport_code.upper()
        incheon = code == "ICN"
        rows = _SAMPLE_FLIGHTS.get(code, _SAMPLE_FLIGHTS["GMP"])
        return FlightSourceResponse(
            source="sample_incheon_flight_status" if incheon else "sample_flight_status",
            flights=tuple(_sample_flight(code, local_date, row, incheon=incheon) for row in rows),
        )


class KrairportFlightStatusClient(FlightStatusClient):
    """공항 하루 출도착 전체를 python-krairport-api `flight_status`로 읽는다(ADR-004).

    ICN은 IIAC 여객편 운항현황(DeOdp), 그 외는 KAC 출도착 GW다. 페이지·필드·시각·공동운항 관계의 해석과 검증은
    라이브러리 몫이고, 이 저장소는 화면·export용 표시 정규화(공동운항 묶음 포함)만 한다.
    """

    def __init__(self, settings: Settings) -> None:
        if not settings.data_go_kr_service_key:
            raise ValueError("공공데이터 서비스 키가 필요합니다.")
        self.settings = settings
        self._limiter: tuple[asyncio.AbstractEventLoop, AsyncTokenBucket] | None = None

    def _rate_limiter(self) -> AsyncTokenBucket:
        """조회마다 새 SDK client를 만들어도 초당 호출 한도는 프로세스(이벤트 루프)에서 하나를 나눠 쓴다."""
        loop = asyncio.get_running_loop()
        if self._limiter is None or self._limiter[0] is not loop:
            self._limiter = (loop, AsyncTokenBucket(FLIGHT_STATUS_MAX_RPS))
        return self._limiter[1]

    async def fetch_status(self, airport_code: str, local_date: date) -> FlightSourceResponse:
        code = airport_code.upper()
        incheon = code == "ICN"
        # 공개 HTTP 요청 안의 동기 조회다. 인천은 SDK(#15)의 backoff·Retry-After 대기(호출당 최대 약 90초)를 그대로 두면
        # 요청 하나가 수 분 걸린다 — 한 번만 짧게 다시 하고 긴 Retry-After는 기다리지 않는다(예외로 올려 rate_limited).
        # KAC GW는 엄격한 호출 상한을 위해 재시도하지 않는다.
        retry: dict[str, Any] = (
            {"retries": PUBLIC_REQUEST_RETRIES, "max_retry_after": PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS}
            if incheon else {"retries": 0}
        )
        async with KrairportClient(
            kac_service_key=self.settings.data_go_kr_service_key,
            iiac_service_key=self.settings.data_go_kr_service_key,
            timeout=self.settings.api_timeout_seconds,
            rate_limiter=self._rate_limiter(),
            **retry,
        ) as client:
            report = await client.flight_status_report(
                airport_code=code, searchday=local_date, max_pages=FLIGHT_STATUS_MAX_PAGES,
            )
        if report.dropped_rows or report.flagged_rows or report.orphan_codeshares or report.rereads:
            # 행 하나의 이탈은 라이브러리가 그 행만 버리고 센다(하루 전체를 실패로 만들지 않는다). 값은 남기지 않는다.
            logger.warning(
                "flight status row issues airport=%s date=%s dropped=%s flagged=%s orphan_codeshares=%d rereads=%d",
                code, local_date.isoformat(), report.dropped_rows, report.flagged_rows,
                report.orphan_codeshares, report.rereads,
            )
        return FlightSourceResponse(source=INCHEON_SOURCE if incheon else KAC_SOURCE, flights=tuple(report.flights))


class FlightStatusService:
    """공항·날짜별 비행편 조회. 공개 `/v1/flights/status`와 공항 출도착 service export가 같은 인스턴스를 쓴다.

    - 캐시(LRU, `FLIGHT_STATUS_CACHE_MAX_ENTRIES`): 성공·빈 결과·설정 오류는 `flight_status_cache_seconds`(오늘 아닌
      날짜는 최소 `NON_TODAY_CACHE_SECONDS`), `upstream_error`는 `UPSTREAM_ERROR_CACHE_SECONDS`, 호출 제한은 일일 쿼터(22)·
      알 수 없음이면 backoff 동안, 초당 제한(23)이면 `PER_SECOND_LIMIT_CACHE_SECONDS`(Retry-After가 있으면 그만큼, 최소 30초).
    - single-flight: 같은 공항·날짜의 동시 요청은 진행 중인 제공기관 조회 하나를 기다린다. 기다리던 요청이 끊기거나
      대기 상한으로 취소돼도 조회는 끝까지 돌아 캐시를 채운다(`asyncio.shield`). 앱 종료 때 `aclose`가 취소한다.
    - 공유 한도: 서로 다른 공항·날짜 조회는 동시에 `FLIGHT_STATUS_CONCURRENCY`개까지 돌고, 각 조회는
      `FLIGHT_STATUS_DEADLINE_SECONDS` 안에 끝나야 한다(초당 호출 수는 client의 공유 토큰 버킷).
    """

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = _build_client(settings)
        self._cache: OrderedDict[tuple[str, str], tuple[datetime, dict[str, Any]]] = OrderedDict()
        self._inflight: dict[tuple[str, str], asyncio.Task[dict[str, Any]]] = {}
        self._gate: tuple[asyncio.AbstractEventLoop, asyncio.Semaphore] | None = None

    def _semaphore(self) -> asyncio.Semaphore:
        loop = asyncio.get_running_loop()
        if self._gate is None or self._gate[0] is not loop:
            self._gate = (loop, asyncio.Semaphore(FLIGHT_STATUS_CONCURRENCY))
        return self._gate[1]

    def _store(self, key: tuple[str, str], expires_at: datetime, payload: dict[str, Any]) -> None:
        self._cache[key] = (expires_at, payload)
        self._cache.move_to_end(key)
        while len(self._cache) > FLIGHT_STATUS_CACHE_MAX_ENTRIES:
            self._cache.popitem(last=False)

    def peek(self, airport_code: str, local_date: date) -> dict[str, Any] | None:
        """만료되지 않은 캐시 응답(없으면 None). 제공기관을 부르지 않는다."""
        key = (airport_code.upper(), local_date.isoformat())
        cached = self._cache.get(key)
        if not cached:
            return None
        if cached[0] <= now_utc():
            self._cache.pop(key, None)
            return None
        self._cache.move_to_end(key)
        return cached[1]

    async def get_status(self, airport_code: str, local_date: date) -> dict[str, Any]:
        airport_code = airport_code.upper()
        cached = self.peek(airport_code, local_date)
        if cached is not None:
            return cached
        key = (airport_code, local_date.isoformat())
        task = self._inflight.get(key)
        loop = asyncio.get_running_loop()
        started = loop.time()
        if task is not None:
            try:
                return await asyncio.shield(task)
            finally:
                record_load_wait(loop.time() - started)

        # 공유 조회는 첫 요청의 읽기 마감·관측 문맥을 상속하지 않는다.
        context, load = detached_context()
        task = loop.create_task(self._refresh(airport_code, local_date), context=context)
        self._inflight[key] = task
        task.add_done_callback(partial(self._finished, key), context=context)
        try:
            return await asyncio.shield(task)
        finally:
            if load is not None:
                credit_load(load, loop.time() - started)

    def _finished(self, key: tuple[str, str], task: asyncio.Task[dict[str, Any]]) -> None:
        if self._inflight.get(key) is task:
            self._inflight.pop(key, None)
        if not task.cancelled():
            task.exception()  # 기다리는 요청이 없어도 예외를 회수한다(호출자는 shield로 같은 예외를 받는다).

    async def aclose(self) -> None:
        """앱 종료: 진행 중인 제공기관 조회를 취소하고 끝나기를 기다린다."""
        tasks = list(self._inflight.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def _refresh(self, airport_code: str, local_date: date) -> dict[str, Any]:
        cache_key = (airport_code, local_date.isoformat())
        current_time = now_utc()
        async with self._semaphore():
            payload = await self._fetch_status(airport_code, local_date)
        retry_after = payload.pop("_retry_after_seconds", None)
        limit_code = payload.pop("_rate_limit_code", None)
        status = payload.get("status")
        if status == "rate_limited":
            # Flight status is fetched on-demand per page view (no scheduler,
            # unlike CollectionService's DB-backed rate-limit tracking), so
            # without a longer backoff every visitor during a rate-limit
            # window would re-trigger another upstream call and keep
            # renewing it.
            backoff_seconds = self.settings.upstream_rate_limit_backoff_seconds
            if limit_code in PER_SECOND_LIMIT_CODES:
                backoff_seconds = min(backoff_seconds, PER_SECOND_LIMIT_CACHE_SECONDS)
            if retry_after is not None:
                # 공개 요청은 짧은 Retry-After도 기다리지 않는다(`PUBLIC_REQUEST_MAX_RETRY_AFTER_SECONDS`). 몇 초짜리 TPS
                # 제한 하나로 화면을 1시간 rate_limited로 두지 않게, 공급자가 요구한 시간만큼만(최소 30초) 캐시한다.
                backoff_seconds = min(backoff_seconds, max(int(retry_after) + 1, RATE_LIMITED_MIN_CACHE_SECONDS))
            expires_at = current_time + timedelta(seconds=max(backoff_seconds, 0))
            self._store(cache_key, expires_at, payload)
        elif status == "upstream_error":
            self._store(cache_key, current_time + timedelta(seconds=UPSTREAM_ERROR_CACHE_SECONDS), payload)
        else:
            seconds = max(self.settings.flight_status_cache_seconds, 0)
            if local_date != to_seoul(current_time).date():
                # 어제(끝난 날)·내일(계획)은 오늘보다 덜 바뀐다. 공유 data.go.kr 키의 호출량을 줄인다.
                seconds = max(seconds, NON_TODAY_CACHE_SECONDS)
            self._store(cache_key, current_time + timedelta(seconds=seconds), payload)
        return payload

    def cached_until(self, airport_code: str, local_date: date) -> datetime | None:
        """`get_status`가 이 공항·날짜 응답을 다시 쓰는 마지막 시각(캐시가 없으면 None). 호출 제한 보류의 남은 시간용."""
        cached = self._cache.get((airport_code.upper(), local_date.isoformat()))
        return cached[0] if cached else None

    async def _fetch_status(self, airport_code: str, local_date: date) -> dict[str, Any]:
        base_payload = {
            "generated_at": now_utc(),
            "airport_code": airport_code,
            "local_date": local_date.isoformat(),
            "source": KAC_SOURCE,
            "status": "success",
            "error_message": None,
            "items": [],
        }

        if not self.settings.enable_flight_status_markers:
            return {**base_payload, "source": "disabled", "status": "disabled"}

        if self.client is None:
            return {
                **base_payload,
                "status": "config_error",
                "error_message": "비행편 API 서비스 키가 설정되지 않았습니다.",
            }

        try:
            async with asyncio.timeout(FLIGHT_STATUS_DEADLINE_SECONDS):
                response = await self.client.fetch_status(airport_code, local_date)
            items = flight_status_items(response.flights)
        except (
            FlightStatusUpstreamError,
            httpx.HTTPError,
            ValueError,
            KrairportError,
            TimeoutError,
        ) as exc:
            # 라이브러리의 형식 변경(KrairportSchemaDriftError)·페이지 이탈(KrairportParseError 계열)·네트워크·인증 오류와
            # 전체 상한 초과는 모두 upstream_error다(짧게 캐시).
            # KrairportRateLimitError gets its own status (see get_status's
            # longer backoff cache) instead of the generic upstream_error,
            # which is never cached and would let every page view re-trigger
            # another rate-limited upstream call.
            status = "rate_limited" if isinstance(exc, KrairportRateLimitError) else "upstream_error"
            hint = getattr(exc, "retry_after", None) if isinstance(exc, KrairportRateLimitError) else None
            code = getattr(exc, "provider_code", None) if isinstance(exc, KrairportRateLimitError) else None
            return {
                **base_payload,
                # 내부 전용(응답 전에 get_status가 뺀다): 공급자가 요구한 대기만큼만 rate_limited를 캐시한다.
                "_retry_after_seconds": hint if isinstance(hint, (int, float)) and hint == hint and hint > 0 else None,
                "_rate_limit_code": code,
                "status": status,
                "error_message": _build_flight_api_error_message(
                    exc,
                    self.settings.data_go_kr_service_key,
                ),
            }

        return {
            **base_payload,
            "source": response.source,
            "status": "sample" if response.source in SAMPLE_SOURCES else "success",
            "error_message": None,
            "items": items,
        }


def flight_status_items(flights: tuple[Flight, ...]) -> list[dict[str, Any]]:
    """라이브러리 행을 화면·export 마커로 바꾼다: 같은 운항의 공동운항 판매편을 한 마커로 묶고 시각순으로 정렬한다.

    묶음 키는 (공항, 방향, 예정시각, 대표 운항편명)이다 — 대표 운항편명은 라이브러리가 검증해 준
    `master_flight_id`(없으면 자기 편명). 시각·노선이 같다는 이유만으로 다른 운항을 묶지 않는다.
    """
    grouped: dict[tuple[str, ...], list[dict[str, Any]]] = {}
    for flight in flights:
        if not flight.flight_id or flight.scheduled_at is None:
            raise FlightStatusUpstreamError("항공편 예정시각 또는 편명이 없습니다.")
        direction = str(flight.direction)
        home = HOME_AIRPORT_LABELS.get(flight.airport_code.upper())
        departing = direction == "departure"
        scheduled_at = serialize_utc(flight.scheduled_at)
        item = {
            "airport_code": flight.airport_code, "direction": direction,
            "flight_number": flight.flight_id, "airline": flight.airline_name,
            "scheduled_at": scheduled_at,
            "estimated_at": serialize_utc(flight.estimated_at) if flight.estimated_at else None,
            "marker_at": serialize_utc(flight.estimated_at or flight.scheduled_at),
            "origin_airport": _route_label(
                flight.departure_airport_name, flight.departure_airport_code, home if departing else None),
            "destination_airport": _route_label(
                flight.arrival_airport_name, flight.arrival_airport_code, None if departing else home),
            "status": flight.status_korean or flight.status_english,
            "line_type": flight.line_type,
        }
        identity = (flight.airport_code, direction, scheduled_at.isoformat(), flight.master_flight_id or flight.flight_id)
        grouped.setdefault(identity, []).append(item)

    items: list[dict[str, Any]] = []
    for identity, group in grouped.items():
        ordered = sorted(group, key=lambda flight: str(flight["flight_number"]))
        representative = next((flight for flight in ordered if flight["flight_number"] == identity[-1]), ordered[0])
        flight_numbers = _unique_text_values(ordered, "flight_number")
        airlines = _unique_text_values(ordered, "airline")
        items.append({
            **representative,
            "flight_number": " / ".join(flight_numbers),
            "codeshare_flight_numbers": flight_numbers,
            "airline": " / ".join(airlines) if airlines else None,
        })
    items.sort(key=lambda flight: (flight["marker_at"], flight["flight_number"]))
    return items


def _route_label(name: str | None, code: str | None, home_label: str | None) -> str:
    return name or home_label or code or "-"


def _sample_flight(code: str, local_date: date, row: tuple[str, ...], *, incheon: bool) -> Flight:
    direction, flight_id, airline, origin, destination, scheduled, estimated, status, line_type = row
    departing = direction == "departure"
    return Flight(
        provider="iiac" if incheon else "kac", airport_code=code, flight_id=flight_id, flight_unique_id=None,
        direction=direction, airline_name=airline, airline_code=None,
        departure_airport_code=code if departing else None, arrival_airport_code=None if departing else code,
        departure_airport_name=origin or None, arrival_airport_name=destination or None,
        scheduled_at=_sample_time(local_date, scheduled), estimated_at=_sample_time(local_date, estimated),
        status_korean=status, status_english=None, terminal=None, gate=None, codeshare=None, line_type=line_type,
    )


def _sample_time(local_date: date, hhmm: str) -> datetime:
    return datetime.combine(local_date, time(int(hhmm[:2]), int(hhmm[2:])), _KST)


def _build_client(settings: Settings) -> FlightStatusClient | None:
    if settings.data_go_kr_service_key:
        return KrairportFlightStatusClient(settings)
    if runtime_settings.sample_clients_allowed(settings):
        return FixtureFlightStatusClient()
    return None


def _build_flight_api_error_message(exc: Exception, service_key: str | None) -> str:
    if isinstance(exc, TimeoutError):
        return f"비행편 API 응답을 읽지 못했습니다: {FLIGHT_STATUS_DEADLINE_SECONDS}초 안에 끝나지 않았습니다"
    sanitized_error = sanitize_upstream_error(exc, service_key)
    return f"비행편 API 응답을 읽지 못했습니다: {sanitized_error}"


def sanitize_upstream_error(error: Exception | str, service_key: str | None) -> str:
    """제공기관 오류를 키 없이 한 줄로. 비행편 외에 주차·유가 수집도 쓴다(`collection.py` 등)."""
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        body = sanitize_upstream_error(response.text, service_key) if response is not None else ""
        if body:
            return f"HTTP {response.status_code}: {body}"
        if response is not None:
            return f"HTTP {response.status_code}"

    message = str(error).strip() or error.__class__.__name__
    if service_key:
        message = message.replace(service_key, "<redacted>")
    message = SERVICE_KEY_PATTERN.sub(r"\1<redacted>", message)
    return " ".join(message.split())


def _unique_text_values(items: list[dict[str, Any]], key: str) -> list[str]:
    values: list[str] = []
    seen: set[str] = set()
    for item in items:
        value = str(item.get(key) or "").strip()
        if not value or value in seen:
            continue
        seen.add(value)
        values.append(value)
    return values
