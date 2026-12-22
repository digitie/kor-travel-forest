from __future__ import annotations

from app.services.fuel_regions import regional_fuel_prices

from app.services.fuel_statistics import (
    FUEL_HISTORY_MAX_RUNNING, FUEL_HISTORY_RETRY_AFTER_SECONDS, FuelHistoryRequestError, fuel_statistics_history, fuel_statistics_page, viewport_fuel_statistics,
    with_publication_status,
)

from app.schemas import AddressRefreshSummary

import asyncio
import base64
import binascii
import hashlib
import hmac
import json
import logging
import secrets
import traceback
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import wraps
from http import HTTPStatus
from math import isfinite
from time import monotonic
from types import SimpleNamespace
from typing import Any, Literal
from zoneinfo import ZoneInfo

from anyio import CapacityLimiter, WouldBlock

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Path as ApiPath, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, Response
from kortravelcommon.health import ProbeFailure, bounded_probe
from kortravelcommon.validation import safe_validation_errors
from kortravelcommon.web.security_headers import apply_security_headers
from pydantic_core import to_json
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import DateTime, Integer, and_, bindparam, case, exists, func, or_, select, text as sql_text, true, union_all
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload
from datagokr import DataGoKrClient
from datagokr.exceptions import ApiErrorResponse
from kric import DataGoKrMaritimeClient, KricRateLimitError, parse_station_file_facilities
from krairport import get_airport_or_none

from app.core import admin_roles, ops_console, ops_live, ops_rest
from app.admin_settings_routes import build_admin_settings_router
from app.core.conditional import matches_export_etag
from app.core.config import Settings, get_settings
from app.core.read_timing import ReadTimingMiddleware
from app.core.export_guard import ExportTransientDbMiddleware
from app.core.problems import SERVICE_EXPORT_PATH_PREFIX, CodedHTTPException, problem_body
from kortravelcommon.web.problems import ProblemException
from app.services.highway_incidents import MAP_INCIDENT_WINDOW, current_incidents, incident_history
from app.services.rest_area_collection import rest_area_hours
from app.services.place_map_reads import current_rest_area_conditions, place_queries, read_place_plans, place_sources
from app.services import runtime_settings
from app.services.schema_drift import provider_secrets, run_error_message
from app.core.time_utils import align_to_interval, ensure_tz, now_utc, serialize_utc, to_seoul
from app.db.ops_console_restore import reset_restored_ledger
from app.services.current_projection import active, effective_rows, fuel_rows, price_version, projected_rows
from app.services.forest_valkey import open_store
from app.db.session import ALEMBIC_HEAD, create_engine_and_session_factory, init_database
from app.service_exports import build_service_export_router
from app.service_forest import build_forest_router
from app.general_rail_routes import build_general_rail_router
from app.ferry_reference_routes import build_ferry_reference_router
from app.highway_map_routes import build_highway_map_router
from app.services.fuel_price_history import build_fuel_price_history_router
from app.services.export_price_history import document_history_retry_after
from app.services.fuel_price_distribution import build_fuel_price_distribution_router, viewport_sigungu
from app.services.fuel_center_sigungu import center_sigungu
from app.services.fuel_viewport_ranking import public_fuel_page
from app.services.fuel_search import begin_fuel_search, nearby_fuel
from app.services.fuel_area_catalog import build_fuel_area_catalog_router
from app.services.fuel_station_filters import FuelStationFilters, fuel_station_filter_params, resolve_price_ceiling
from app.services.fuel_manual_refresh import build_fuel_manual_refresh_router
from app.services.fuel_refresh_prices import effective_fuel_prices, fuel_viewport_conditions, has_visible_fuel_product
from app.services.parking_history_cache import (
    BoundedHistoryResponse, ParkingHistoryReadCache, direct_fallback_is_heavy, render_direct_history,
)
from app.models import (
    Airport,
    BusTerminalReference,
    BusTimetableSnapshot,
    CollectionRun,
    FuelStation,
    FerryPort,
    FerryTimetableSnapshot,
    HighwayIncidentSnapshot,
    HighwayTrafficSnapshot,
    KricStationCode,
    KricStationMappingRegistry,
    ParkingLot,
    PublicParkingLot,
    ParkingSnapshot,
    RawApiResponse,
    RailStationReference,
    RestAreaReference,
)
from app.ev_stations import ev_router
from app.mobility import mobility_router
from app.public_parking_routes import build_public_parking_router, current_parking_conditions
from app.schemas import (
    AirportSummary,
    BackupFile,
    BackupListResponse,
    BackupRestoreResponse,
    BusTerminalItem,
    BusTerminalResponse,
    BusConnectionsResponse,
    BusTimetableItem,
    BusTimetableResponse,
    CollectionSummary,
    CollectionRunStatus,
    CollectorStatusResponse,
    DashboardAnalyticsResponse,
    DashboardBootstrapResponse,
    FeeCalculationRequest,
    FeeCalculationResponse,
    FerryOperationItem,
    FerryOperationResponse,
    FerryStoredTimetableResponse,
    FlightStatusResponse,
    FuelPriceStatistics,
    FuelRankedSearchResponse,
    FuelSearchResponse,
    PublicNearbyFuelRequest,
    PublicFuelPageResponse,
    PublicFuelRadiusRequest,
    PublicFuelViewportRequest,
    NearbyFuelQuery,
    FuelStationItem,
    FuelStationResponse,
    HealthResponse,
    HighwayIncidentItem,
    HighwayIncidentResponse,
    HighwayIncidentStatistics,
    HighwayTrafficItem,
    HighwayTrafficResponse,
    HighwayTrafficStatistics,
    HolidayItemSummary,
    HolidayPatternItem,
    HolidayPatternResponse,
    HolidaySummaryResponse,
    ManualPlaceLocationRequest,
    KricStationMappingCode,
    KricStationManualMapping,
    KricStationPlaceOption,
    KricStationMappingResponse,
    KricStationMappingSaveRequest,
    KricAutomaticMappingPreview,
    KricAutomaticMappingApplyRequest,
    KricAutomaticMappingApplyResponse,
    HourlyBucket,
    ParkingCurrentResponse,
    ParkingOutlookResponse,
    ParkingHistoryResponse,
    ParkingLotSummary,
    ProviderStatusResponse,
    ParkingTimeSeriesResponse,
    ThresholdEvent,
    ThresholdInsightsResponse,
    ThresholdDateHistoryItem,
    ThresholdWeekdayTime,
    TimeSeriesPoint,
    ForestCollectorStatus,
    ForestPlaceMapItem,
    ForestPlaceMapCluster,
    ForestPlaceMapResponse,
    FuelStatisticsResponse,
    FuelStatisticsTrendResponse,
    ForestStatisticsResponse,
    RailTimetableResponse,
    MetroStationCatalog,
    RailDepartureSummaryResponse,
    WeekdayBucket,
    WeekdayHourlyPattern,
)
from app.services.fuel_map import FUEL_FACILITY_LABELS, fuel_map_items_statement
from app.services import export_references, place_map_cache
from app.core.read_timing import observe_page_build
from app.services.fuel_map_validation import validated_fuel_map_items, validated_place_map_items
from app.services.place_map_admission import PlaceMapGate, place_map_admission, run_in_thread_holding
from app.services.rail_catalog import metro_station_catalog
from app.services.reference_export_preparation import warm_reference_revisions
from app.services.startup_warmup import run_startup_warmup
from app.services.analytics import (
    SpecialDayHourAggregate,
    build_special_day_patterns_from_aggregates,
    special_day_hour_aggregates,
    build_threshold_insights,
    build_hourly_buckets,
    build_time_series,
    build_weekday_buckets,
    build_weekday_hour_patterns,
    deduplicate_snapshots,
    detect_threshold_events,
)
from app.services.provider_status import provider_status
from app.services.rail_station_mapping import (
    AutomaticMappingConflict,
    AutomaticMappingInputError,
    apply_automatic_station_mappings,
    preview_automatic_station_mappings,
    catalog_digest,
    effective_station_mappings,
    lock_rail_station_reference_catalog,
    mapping_revision,
    load_kric_station_mapping,
    provider_key,
    reference_catalog_digest,
    station_catalog,
    validate_manual_mappings,
)
from app.services.bus_timetable_storage import save_bus_timetable, stored_bus_timetable
from app.services.rail_timetable import HOLIDAY_FALLBACK_DESCRIPTION, stored_rail_timetables
from app.services.parking_outlook import parking_outlook
from app.services.parking_status import latest_parking_statuses
from app.services.forest_map_clusters import (
    cluster_cell,
    coordinate_cluster_select,
    viewport_cluster_grid_size,
)
from app.services.analytics_cache import (
    DEFAULT_THRESHOLD_EVENTS_DAYS,
    DEFAULT_THRESHOLD_EVENTS_LIMIT,
    DEFAULT_THRESHOLD_INSIGHTS_DAYS,
    DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
    DEFAULT_TIMESERIES_DAYS,
    DEFAULT_TIMESERIES_FUTURE_HOURS,
    DEFAULT_TIMESERIES_INTERVAL_MINUTES,
    DEFAULT_WEEKDAY_HOUR_DAYS,
    METRIC_THRESHOLD_EVENTS,
    METRIC_THRESHOLD_INSIGHTS,
    METRIC_TIMESERIES,
    METRIC_WEEKDAY_HOUR,
    aggregate_special_day_hours,
    analytics_generation_is_fresh,
    snapshot_source_fingerprint,
    compact_rows_with_references,
    load_cached_analytics,
    load_compact_analytics_rows,
    load_compact_analytics_snapshots,
    refresh_default_analytics_cache,
)
from app.services.backup_restore import (
    backup_path_for_download,
    create_backup,
    list_backups,
    remove_backup,
    restore_backup,
    save_uploaded_backup,
)
from app.services.collection import AIRPORT_RUN_FILTER, CollectionService, is_upstream_rate_limit_error
from app.services.fee_rules import quote_parking_fee
from app.services.flight_status import FLIGHT_DATE_WINDOW_DAYS, FlightStatusService, sanitize_upstream_error
from app.services.holidays import (
    HolidayItem,
    HolidayService,
    WEEKDAY_LABELS as HOLIDAY_WEEKDAY_LABELS,
    collapse_holidays_by_date,
    format_holiday_sentence,
)
from app.services.sample_data import seed_sample_database
from app.services.forest_statistics import (
    ForestStatisticsPartials,
    fuel_price_statistics_rows,
    incident_statistics_rows,
    traffic_statistics_rows,
)
from app.services.forest_collection import CollectionScope, OPINET_SOURCE, ForestCollectionService, fuel_read_model_freshness

logger = logging.getLogger(__name__)
# 장소 지도 200 응답에 실제로 적용한 limit을 알리는 header(공개 gateway 상한 900에 묶였는지 확인용).
PLACES_LIMIT_APPLIED_HEADER = "X-Limit-Applied"


class _RedactExceptionLogFilter(logging.Filter):
    """예외 로그의 traceback에서 `str(exc)` 원문을 빼고 공용 sanitizer를 거친 글만 남긴다.

    scheduler tick 실패와 route 예외(Starlette ServerErrorMiddleware가 다시 던져 uvicorn이 `uvicorn.error`로
    남긴다)의 원문에는 serviceKey가 들어갈 수 있다. 스택 프레임(파일·줄·소스)은 그대로 두고 예외 문장만
    `sanitize_upstream_error`로 바꾼다. logger filter라 어떤 handler·formatter보다 먼저 적용된다.
    """

    def __init__(self, secrets_to_hide: tuple[str, ...]) -> None:
        super().__init__()
        self.secrets_to_hide = secrets_to_hide

    def _sanitize(self, error: BaseException) -> str:
        first = self.secrets_to_hide[0] if self.secrets_to_hide else None
        text = sanitize_upstream_error(error if isinstance(error, Exception) else str(error), first)
        for secret in self.secrets_to_hide[1:]:
            text = sanitize_upstream_error(text, secret)
        return text

    def filter(self, record: logging.LogRecord) -> bool:
        error = record.exc_info[1] if record.exc_info else None
        if error is None:
            return True
        chain: list[str] = []
        seen: set[int] = set()
        current: BaseException | None = error
        while current is not None and id(current) not in seen:
            seen.add(id(current))
            chain.append(f"{type(current).__qualname__}: {self._sanitize(current)}")
            current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
        frames = "".join(traceback.format_tb(error.__traceback__))
        record.exc_text = "Traceback (most recent call last):\n" + frames + "\n  from ".join(chain)
        record.exc_info = None
        return True


#: 예외 traceback을 남기는 logger — scheduler tick(이 모듈)과, uvicorn이 route 예외를 남기는 logger.
_REDACTED_EXCEPTION_LOGGERS = (__name__, "uvicorn.error")


def _ev_log_target(target: str) -> str:
    path = target.partition("?")[0].rstrip("/")
    stations = "/v1/forest/ev/stations"
    if path.startswith("/v1/service/forest/"):
        return "/v1/service/forest/{resource}"
    if path.startswith(stations + "/"):
        return stations + "/{station_id}"
    if path in (
        stations, "/v1/forest/mobility/ev", "/v1/service/exports/mobility/ev", "/v1/service/exports/ev-stations",
    ):
        return path
    return target


def _redact_ev_access_target(record: logging.LogRecord) -> bool:
    # Uvicorn의 h11·httptools는 접근 로그의 세 번째 인자로 경로와 질의를 함께 전달한다.
    args = record.args
    if not isinstance(args, tuple) or len(args) != 5 or not isinstance(args[2], str):
        return True
    target = _ev_log_target(args[2])
    if target != args[2]:
        record.args = (*args[:2], target, *args[3:])
    return True


def _install_exception_log_redaction(settings: Settings) -> None:
    secrets_to_hide = tuple(
        secret
        for secret in (settings.data_go_kr_service_key, settings.kric_service_key, settings.kex_ex_api_key,
                       settings.fuel_refresh_internal_token,
                       *(v.get_secret_value() for v in (settings.forest_valkey_url,
                                                        settings.forest_valkey_password) if v),
                       # 관리자 설정의 provider 키(env 원래 값 + DB 덮어쓰기 값).
                       *runtime_settings.secret_values(settings))
        if secret
    )
    for name in _REDACTED_EXCEPTION_LOGGERS:
        target = logging.getLogger(name)
        for existing in [item for item in target.filters if isinstance(item, _RedactExceptionLogFilter)]:
            target.removeFilter(existing)
        target.addFilter(_RedactExceptionLogFilter(secrets_to_hide))

# T-036: 과거 자료 조회의 명시적 start_date/end_date 범위 상한(일). 관측 데이터는
# 삭제 정책 없이 전체 보존되므로 상한이 없으면 임의로 큰 범위가 무거운 시계열
# 버킷 계산(interval_minutes=10 기준 1년이면 5만 버킷 이상)을 유발할 수 있다.
# 같은 엔드포인트의 상대(`days`, 최대 30일) 조회보다 3배 넓다 - 상대 조회는 기본
# 캐시를 계속 갱신하며 자주 호출되지만, 명시적 범위 조회는 캐시를 타지 않는
# 일회성 히스토리 조회라 더 넓은 상한을 허용해도 상시 부하로 이어지지 않는다
# (threshold_insights의 기존 90일 상한과 동일한 값).
MAX_TIMESERIES_RANGE_DAYS = 90
MAX_DASHBOARD_SOURCE_MEMO_ENTRIES = 128
# 대시보드 묶음이 캐시가 없을 때 한 번 읽는 원본 기간. 네 기본 분석 기간을 모두 덮는다.
DASHBOARD_SOURCE_WINDOW = max(
    timedelta(days=DEFAULT_THRESHOLD_EVENTS_DAYS),
    timedelta(days=DEFAULT_THRESHOLD_INSIGHTS_DAYS, minutes=DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES),
    timedelta(days=DEFAULT_WEEKDAY_HOUR_DAYS),
    timedelta(days=DEFAULT_TIMESERIES_DAYS, minutes=DEFAULT_TIMESERIES_INTERVAL_MINUTES),
)
# /v1/admin/* 중 관리자 토큰 없이 열린 경로(공개 대시보드 읽기 전용 상태). 나머지는 모두 토큰 필요.
PUBLIC_ADMIN_PATHS = frozenset({"/v1/admin/collector-status"})
# 관리자 토큰 미들웨어가 닫는 경로 접두어. /v1/forest/admin/*은 관리자 BFF 전용 좌표 보정 경로다.
# /v1/ops/*는 공용 운영 콘솔(`app/core/ops_live.py`) — HTTP는 관리 BFF 전용이다. WS `/v1/ops/live`는 HTTP 미들웨어를
# 지나지 않고 `Origin` 허용 목록 + ticket으로 닫힌다(공개 gateway도 그 한 경로만 연다).
ADMIN_PATH_PREFIXES = ("/v1/admin", "/v1/forest/admin", ops_live.OPS_PREFIX)
ADMIN_NOT_FOUND_DETAIL = "사용할 수 없는 관리자 경로입니다."
ADMIN_FORBIDDEN_DETAIL = "이 작업을 할 수 있는 관리 역할이 없습니다."
MAX_FOREST_STATISTICS_CACHE_ENTRIES = 128
#: 관리자 설정의 키 교체로 다시 만든 서비스의 옛 인스턴스를 닫기 전 기다리는 시간(진행 중 요청 몫).
RETIRED_SERVICE_GRACE_SECONDS = 120


@dataclass(frozen=True, slots=True)
class DashboardSourceMetrics:
    """대시보드 묶음의 원본 기반 네 분석(캐시가 없을 때 한 번에 계산한 값)."""

    threshold_events: list[ThresholdEvent]
    threshold_insights: ThresholdInsightsResponse
    weekday_hour_patterns: list[WeekdayHourlyPattern]
    time_series: ParkingTimeSeriesResponse
    #: 원본을 읽기 전 시각(memo 재사용 기준과 같다). 화면의 "분석 기준 시각"에 쓴다.
    generated_at: datetime


def cached_forest_statistics(handler):
    @wraps(handler)
    async def wrapped(
        request: Request,
        route_no: str | None = None,
        days: int = 7,
        session: AsyncSession | None = None,
    ) -> ForestStatisticsResponse:
        settings = request.app.state.settings
        semaphore = request.app.state.forest_statistics_miss_semaphore
        deadline = asyncio.get_running_loop().time() + settings.forest_statistics_timeout_seconds

        async def calculate() -> ForestStatisticsResponse:
            # asyncio.Semaphore는 값이 남아 있을 때 acquire가 suspend하지 않는다.
            # 따라서 이 admission check는 요청을 대기열에 쌓지 않고 포화 시 즉시 거절한다.
            if semaphore.locked():
                raise HTTPException(status_code=429, detail="교통 통계 집계가 혼잡합니다. 잠시 후 다시 시도하세요.")
            await semaphore.acquire()
            try:
                # 프록시가 포기한 뒤에도 집계가 계속 슬롯과 DB 연결을 점유하지 않게 한다.
                async with asyncio.timeout_at(deadline):
                    return await handler(request=request, route_no=route_no, days=days, session=session)
            except TimeoutError as exc:
                if session is not None:
                    await session.rollback()
                raise HTTPException(
                    status_code=504,
                    detail="교통 통계 조회 시간이 초과되었습니다. 조회 기간을 줄여 다시 시도하세요.",
                ) from exc
            finally:
                semaphore.release()

        if settings.forest_statistics_cache_seconds == 0:
            return await calculate()

        cache_key = (route_no.strip() if route_no else None, days)
        statistics_cache = request.app.state.forest_statistics_cache

        def get_cached() -> ForestStatisticsResponse | None:
            cached = statistics_cache.get(cache_key)
            if cached is None:
                return None
            cached_at, cached_response = cached
            if (now_utc() - cached_at).total_seconds() > settings.forest_statistics_cache_seconds:
                statistics_cache.pop(cache_key, None)
                return None
            statistics_cache.move_to_end(cache_key)
            return cached_response

        if cached_response := get_cached():
            return cached_response

        locks = request.app.state.forest_statistics_locks
        # 대기자가 남아 있는 lock을 제거하면 같은 키에 별도 집계가 시작될 수 있다.
        entry = locks.setdefault(cache_key, SimpleNamespace(lock=asyncio.Lock(), users=0))
        entry.users += 1
        try:
            async with asyncio.timeout_at(deadline):
                await entry.lock.acquire()
            try:
                if cached_response := get_cached():
                    return cached_response
                response = await calculate()
                statistics_cache[cache_key] = (now_utc(), response)
                statistics_cache.move_to_end(cache_key)
                while len(statistics_cache) > MAX_FOREST_STATISTICS_CACHE_ENTRIES:
                    statistics_cache.popitem(last=False)
                return response
            finally:
                entry.lock.release()
        except TimeoutError as exc:
            # 동일 키를 기다린 시간도 요청 제한에 포함하며 대기 실패를 캐시하지 않는다.
            raise HTTPException(status_code=504, detail="교통 통계 조회 시간이 초과되었습니다. 조회 기간을 줄여 다시 시도하세요.") from exc
        finally:
            entry.users -= 1
            if entry.users == 0:
                locks.pop(cache_key, None)

    return wrapped


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    logging.getLogger("uvicorn.access").addFilter(_redact_ev_access_target)
    _install_exception_log_redaction(resolved_settings)
    engine, session_factory = create_engine_and_session_factory(resolved_settings.database_url)
    fuel_mcp_http = fuel_mcp_gate = None
    if resolved_settings.forest_fuel_mcp_enabled:
        from app.fuel_mcp import build_fuel_mcp
        _, fuel_mcp_http, fuel_mcp_gate = build_fuel_mcp(resolved_settings, session_factory)
    history_read_cache = (
        ParkingHistoryReadCache(session_factory)
        if engine.dialect.name == "postgresql" and not resolved_settings.seed_sample_data else None
    )
    # 배포·프로세스 재시작 뒤에도 발급한 페이지 커서가 유효해야 한다. 운영 DB
    # 접속 문자열의 비공개 자격증명으로 도메인 분리된 서명 키를 파생한다.
    # 운영 콘솔 실시간 채널·Dagster 브리지(PR②). 설정이 없으면 live는 꺼진 채 경로만 있다(OpenAPI 고정).
    ops_runtime = ops_live.OpsRuntime(resolved_settings, fallback_engine=engine)
    ops_api = ops_rest.OpsRest(ops_runtime)
    history_cursor_secret = hmac.new(
        resolved_settings.database_url.encode(),
        b"kor-travel-forest/parking-history-cursor/v1", hashlib.sha256,
    ).digest()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # 운영 콘솔 관측 기록(요청·호출·로그)을 가장 먼저 열고 가장 나중에 닫는다 — 기동·종료 중 경고도 남는다.
        # 실시간 hub·브리지는 그 안쪽 — 종료 때 앱보다 나중, 관측 기록보다 먼저 닫는다.
        async with (ops_console.api_lifespan(resolved_settings), ops_live.ops_lifespan(ops_runtime),
                    aclosing(ops_api), _app_lifespan(app)):
            yield

    async def refresh_provider_keys(app: FastAPI, *, force: bool) -> None:
        """관리자 설정의 provider 키 DB 값을 다시 읽어 `resolved_settings`에 제자리 적용한다(`runtime_settings`).

        모든 서비스가 같은 `Settings` 객체를 호출 때 읽으므로 키 교체는 재시작 없이 반영된다. 공공데이터 키가 없다가
        생기거나(또는 그 반대) 하면 sample/실제 client를 생성 때 고르는 서비스만 다시 만든다.
        """
        had_public_key = bool(resolved_settings.data_go_kr_service_key)
        was_withheld = runtime_settings.withheld(resolved_settings)
        changed = await runtime_settings.refresh(resolved_settings, session_factory, force=force)
        withheld_flipped = was_withheld != runtime_settings.withheld(resolved_settings)
        if not changed and not withheld_flipped:
            return
        _install_exception_log_redaction(resolved_settings)
        ops_console.remember_secrets(runtime_settings.secret_values(resolved_settings))
        # 키가 생기거나 없어졌을 때, 그리고 "읽을 수 없음"이 풀리거나 생겼을 때(표본·실 client 선택이 바뀐다) 다시 만든다.
        if ((had_public_key != bool(resolved_settings.data_go_kr_service_key) or withheld_flipped)
                and hasattr(app.state, "holiday_service")):
            # 진행 중인 요청은 옛 서비스로 끝낸다. 옛 비행편 서비스는 유예 뒤 닫는다.
            retire_later(app, app.state.flight_status_service.aclose)
            app.state.collection_service = CollectionService(resolved_settings)
            app.state.flight_status_service = FlightStatusService(resolved_settings)
            app.state.holiday_service = HolidayService(resolved_settings)
        if ((changed & {"kex_ex_api_key", "data_go_kr_service_key"} or withheld_flipped)
                and hasattr(app.state, "forest_collection_service")):
            # 고속도로·유가 provider는 생성 때 키를 잡는다 — 새 키로 다시 만들고 옛 것은 유예 뒤 닫는다.
            retire_later(app, app.state.forest_collection_service.close)
            app.state.forest_collection_service = ForestCollectionService(resolved_settings)
        logger.info("provider_keys_applied changed=%s", ",".join(sorted(changed)))

    def retire_later(app: FastAPI, close: Callable[[], Awaitable[Any]]) -> None:
        """키 교체로 물러난 서비스를 진행 중 요청이 끝날 시간(`RETIRED_SERVICE_GRACE_SECONDS`) 뒤 닫는다."""
        async def close_after_grace() -> None:
            await asyncio.sleep(RETIRED_SERVICE_GRACE_SECONDS)
            with suppress(Exception):
                await close()

        if not hasattr(app.state, "retired_services"):
            app.state.retired_services = {}
        retired = app.state.retired_services
        task = asyncio.create_task(close_after_grace())
        retired[task] = close
        task.add_done_callback(lambda done: retired.pop(done, None))

    async def refresh_provider_keys_safely(app: FastAPI, *, force: bool) -> None:
        try:
            await refresh_provider_keys(app, force=force)
        except Exception as exc:  # noqa: BLE001 — 읽기 실패는 마지막 값을 유지한다.
            logger.warning("provider_key_refresh_failed error=%s", type(exc).__name__)
            # 한 번도 읽지 못했으면 env 키로 대신하지 않고 비운다(AC-16). 주기 확인이 성공하면 다시 채운다.
            runtime_settings.fail_closed(resolved_settings)

    async def provider_key_refresh_loop(app: FastAPI) -> None:
        while True:
            await asyncio.sleep(runtime_settings.REFRESH_TTL_SECONDS)
            await refresh_provider_keys_safely(app, force=True)

    @asynccontextmanager
    async def _app_lifespan(app: FastAPI) -> AsyncIterator[None]:
        await init_database(engine)
        # 서비스를 만들기 전에 관리자 설정의 provider 키를 적용한다(그 뒤로는 주기 확인·PATCH 직후 적용).
        await refresh_provider_keys_safely(app, force=True)
        app.state.engine = engine
        app.state.session_factory = session_factory
        app.state.settings = resolved_settings
        app.state.collection_service = CollectionService(resolved_settings)
        app.state.forest_collection_service = ForestCollectionService(resolved_settings)
        app.state.flight_status_service = FlightStatusService(resolved_settings)
        app.state.holiday_service = HolidayService(resolved_settings)
        app.state.ferry_timetable_cache: OrderedDict[
            tuple[str, date], tuple[datetime, FerryOperationResponse]
        ] = OrderedDict()
        app.state.ferry_timetable_lock = asyncio.Lock()
        app.state.ferry_timetable_rate_limited_until: datetime | None = None
        app.state.ferry_timetable_last_provider_call_at: datetime | None = None
        app.state.bus_timetable_cache: OrderedDict[
            tuple[str, str, str, date, str | None], tuple[datetime, BusTimetableResponse]
        ] = OrderedDict()
        app.state.bus_timetable_lock = asyncio.Lock()
        app.state.bus_timetable_rate_limited_until: datetime | None = None
        app.state.bus_timetable_last_provider_call_at: datetime | None = None
        app.state.forest_statistics_cache: OrderedDict[
            tuple[str | None, int], tuple[datetime, ForestStatisticsResponse]
        ] = OrderedDict()
        app.state.forest_statistics_locks: dict[tuple[str | None, int], asyncio.Lock] = {}
        # 미적중 집계가 기간에 비례해 읽지 않게 하는 부분 집계(app/services/forest_statistics.py).
        app.state.forest_statistics_partials = ForestStatisticsPartials()
        app.state.forest_statistics_miss_semaphore = asyncio.Semaphore(
            resolved_settings.forest_statistics_max_concurrent_misses
        )
        # 장소 지도: 입장 제한·대기 중 동일 요청 합치기·25초 시한·연결 끊김 취소(MUI-02·04, app/services/place_map_admission.py).
        app.state.place_map_gate = PlaceMapGate(
            max_running=resolved_settings.places_max_running,
            max_waiting=resolved_settings.places_max_waiting,
            deadline_seconds=resolved_settings.places_deadline_seconds,
            # 공개 listener가 관리 화면을 굶기지 않게 관리 몫을 남긴다(관리 판정: 관리자 토큰 + gateway 표지 없음).
            # 동시 1건 설정이면 남길 몫이 없다(설정 검증이 그 밖의 reserved >= max_running을 거절한다).
            admin_reserved=resolved_settings.places_admin_reserved_running if resolved_settings.places_max_running > 1 else 0,
            admin_max_waiting=resolved_settings.places_admin_max_waiting,
            admin_token=resolved_settings.forest_admin_write_token,
        )
        gate = app.state.place_map_gate
        # 실제로 적용된 몫을 남긴다. 관리 줄이 꺼져 있으면(토큰 없음·32자 미만) 남겨 둔 몫도 0이다.
        logger.info(
            "places_admission_configured max_running=%s public_max_running=%s admin_reserved=%s admin_lane=%s "
            "max_waiting=%s admin_max_waiting=%s deadline_s=%s",
            gate.max_running, gate.max_running - gate.admin_reserved, gate.admin_reserved,
            "enabled" if gate.admin_lane_enabled else "disabled", gate.max_waiting, gate.admin_max_waiting,
            gate.deadline_seconds,
        )
        app.state.scheduler_task = None
        app.state.forest_scheduler_task = None
        app.state.fuel_scheduler_task = None
        app.state.history_cache_task = None

        if (resolved_settings.seed_sample_data and app.state.collection_service.client_mode == "sample"
                and not runtime_settings.withheld(resolved_settings)):
            async with session_factory() as session:
                await seed_sample_database(session)
                await refresh_default_analytics_cache(session, resolved_settings)
                await session.commit()
        elif resolved_settings.seed_sample_data:
            logger.info("sample seeding skipped because client_mode=%s", app.state.collection_service.client_mode)

        def start_history_cache() -> None:
            # 전체 이력 조회가 느리거나 DB 읽기가 잠겨도 readiness를 막지 않는다.
            # 채우기 전에는 기존 직접 SQL 경로를 사용한다. 기동 warmup 뒤(최대 30초)에 시작한다.
            if history_read_cache is not None and app.state.history_cache_task is None:
                app.state.history_cache_task = asyncio.create_task(history_read_cache.run())

        if resolved_settings.enable_scheduler and resolved_settings.scheduler_mode == "in_process":
            logger.info(
                "scheduler enabled effective_interval_seconds=%s configured_interval_seconds=%s client_mode=%s sources=%s airports=%s",
                resolved_settings.effective_collect_interval_seconds,
                resolved_settings.collect_interval_seconds,
                app.state.collection_service.client_mode,
                ",".join(app.state.collection_service.enabled_sources),
                ",".join(resolved_settings.supported_airport_codes),
            )
            app.state.scheduler_task = asyncio.create_task(_run_scheduler(app))
            if app.state.forest_collection_service.enabled:
                app.state.forest_scheduler_task = asyncio.create_task(_run_forest_scheduler(app, "highway"))
                if OPINET_SOURCE in app.state.forest_collection_service.enabled_sources:
                    app.state.fuel_scheduler_task = asyncio.create_task(_run_forest_scheduler(app, "fuel"))
        elif resolved_settings.enable_scheduler:
            logger.info("in-process scheduler disabled; Dagster owns collection execution")

        startup_warmup_task = None
        app.state.provider_key_task = asyncio.create_task(provider_key_refresh_loop(app))
        try:
            async with AsyncExitStack() as stack:
                app.state.forest_store = open_store(resolved_settings)
                if app.state.forest_store is not None:
                    stack.push_async_callback(app.state.forest_store.aclose)
                if fuel_mcp_http is not None:
                    await stack.enter_async_context(fuel_mcp_http.router.lifespan_context(fuel_mcp_http))
                # yield 전에는 기다리지 않는다(task만 만든다 — 포트 개방을 늦추지 않는다). 풀 채우기 → 철도·여객선 지문 →
                # 주차 이력 캐시 순서다. 입력 revision은 RELEASE_SHA가 아니라 본문 코드 지문을 쓰므로(ADR-016) RELEASE_SHA
                # 없이 띄운 컨테이너도 데운다. 지문을 만들 수 없는 배포(소스 없음)만 건너뛴다.
                if engine.dialect.name == "postgresql":
                    reference_identity = (resolved_settings.forest_map_current_enabled
                                          and export_references.REFERENCE_PAYLOAD_FINGERPRINT is not None)
                    startup_warmup_task = asyncio.create_task(run_startup_warmup(
                        engine,
                        warm_references=(
                            (lambda: warm_reference_revisions(session_factory, settings=resolved_settings))
                            if reference_identity else None
                        ),
                        start_history_cache=start_history_cache if history_read_cache is not None else None,
                    ))
                yield
        finally:
            app.state.provider_key_task.cancel()
            with suppress(asyncio.CancelledError):
                await app.state.provider_key_task
            # 유예 중인 옛 서비스는 기다리지 않고 바로 닫는다.
            for task, close in list(getattr(app.state, "retired_services", {}).items()):
                task.cancel()
                with suppress(Exception):
                    await close()
            if startup_warmup_task is not None:
                startup_warmup_task.cancel()
                with suppress(asyncio.CancelledError):
                    await startup_warmup_task
            history_cache_task = app.state.history_cache_task
            if history_cache_task is not None:
                history_cache_task.cancel()
                with suppress(asyncio.CancelledError):
                    await history_cache_task
            scheduler_task = app.state.scheduler_task
            if scheduler_task is not None:
                scheduler_task.cancel()
                with suppress(asyncio.CancelledError):
                    await scheduler_task
            forest_tasks = (app.state.forest_scheduler_task, app.state.fuel_scheduler_task)
            for task in forest_tasks:
                if task is not None:
                    task.cancel()
            for task in forest_tasks:
                if task is None:
                    continue
                with suppress(asyncio.CancelledError):
                    await task
            # 기다리던 요청이 떠나도 이어 돌던 비행편 제공기관 조회(single-flight)를 끝낸다.
            await app.state.flight_status_service.aclose()
            await app.state.forest_collection_service.close()
            await engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        lifespan=lifespan,
        docs_url="/docs" if resolved_settings.enable_api_docs else None,
        redoc_url="/redoc" if resolved_settings.enable_api_docs else None,
        openapi_url="/openapi.json" if resolved_settings.enable_api_docs else None,
    )
    # 대량 marker JSON 변환은 두 건만 병행하고 event loop를 직접 막지 않는다.
    app.state.fuel_map_limiter = CapacityLimiter(2)
    # 12307과 같은 상한. 직접 API 호출도 같은 두 자리를 쓰며 DB 연결을 기다리는 줄을 만들지 않는다.
    app.state.nearby_fuel_limiter = CapacityLimiter(2)
    # 장기 유가 추이 동시 실행 수(PR #302). 기다리지 않고 넘치면 429 + Retry-After 2다. gateway(12301·12307) 상한과 같은 값이며
    # gateway를 지나지 않는 관리 BFF·공개 BFF가 한꺼번에 불러도 DB 풀을 이 경로가 다 쓰지 않는다.
    app.state.fuel_history_running = {lane: 0 for lane in FUEL_HISTORY_MAX_RUNNING}
    @app.exception_handler(HTTPException)
    async def problem_json_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        # RFC 7807 (ADR-005): every error response uses the same shape,
        # regardless of which route raised it. `detail` is kept so existing
        # clients reading `payload.detail` (frontend/src/lib/api.ts) still work.
        # `code`는 CodedHTTPException에만 있는 가산 확장이다(ADR-013 개정 2026-11-24). 없으면 본문이 예전과 같다.
        # 공용 `ProblemException`(앱 `CodedHTTPException`·`secret_key_missing_problem()` 등)의 `code`를 싣는다.
        code = exc.code if isinstance(exc, ProblemException) else None
        if code is not None:
            # 503 사유가 응답 detail에만 있고 로그에는 status만 남던 문제(감사 T23-10).
            logger.warning("problem response status=%s code=%s path=%s detail=%s",
                           exc.status_code, code, _ev_log_target(request.url.path), exc.detail)
        return JSONResponse(
            status_code=exc.status_code,
            content=problem_body(status=exc.status_code, title=HTTPStatus(exc.status_code).phrase,
                                 detail=exc.detail, instance=request.url.path, code=code),
            headers=exc.headers,
            media_type="application/problem+json",
        )

    @app.exception_handler(RequestValidationError)
    async def problem_json_validation_exception_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # FastAPI raises RequestValidationError separately from HTTPException
        # for bad query/body params, so it needs its own RFC 7807 handler
        # to keep the "every error response uses the same shape" contract.
        status_code = HTTPStatus.UNPROCESSABLE_ENTITY
        return JSONResponse(
            status_code=status_code,
            content={
                "type": "about:blank",
                "title": status_code.phrase,
                "status": int(status_code),
                # 위치 본문(유효하지 않은 NaN 포함)을 검증 오류 응답에 되돌려 보내지 않는다.
                "detail": ("위도, 경도, 유종을 JSON으로 지정하세요." if request.url.path == "/v1/forest/fuel/nearby"
                           else safe_validation_errors(exc.errors(), request=request)),
                "instance": request.url.path,
            },
            media_type="application/problem+json",
        )

    @app.exception_handler(Exception)
    async def problem_json_internal_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        # uvicorn의 traceback은 요청 context 밖에서 기록된다. 운영 로그에는 여기서
        # 요청 ID와 예외 형식을 연결한다. 원문은 SQL·DB 접속정보·인증키를 포함할 수 있다.
        if ops_console.active():
            logger.error("처리되지 않은 요청 오류 (%s)", type(exc).__qualname__)
        return JSONResponse(
            status_code=HTTPStatus.INTERNAL_SERVER_ERROR,
            content={
                "type": "about:blank",
                "title": HTTPStatus.INTERNAL_SERVER_ERROR.phrase,
                "status": int(HTTPStatus.INTERNAL_SERVER_ERROR),
                "detail": "서버 내부 오류가 발생했습니다.",
                "instance": request.url.path,
            },
            media_type="application/problem+json",
        )

    # 가장 먼저 등록해 가장 안쪽(라우팅 바로 바깥)에 둔다. export 경로에서만 응답 시작 전 일시 DB 오류를
    # 503 TRANSIENT_DB로 바꾸고, 다른 경로는 손대지 않는다(ADR-013 개정 2026-11-24, app/core/export_guard.py).
    app.add_middleware(ExportTransientDbMiddleware)
    if resolved_settings.trusted_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=resolved_settings.trusted_hosts)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type"],
    )

    # 2026-10-02 사고(ADR-012): /v1/admin/backups*가 인증 없이 공개됐다. collector-status(공개
    # 대시보드 읽기 전용)를 뺀 모든 /v1/admin/*·/v1/forest/admin/* 경로는 관리자 토큰을 요구한다.
    # 라우트 의존성이 정본이고, 이 미들웨어는 본문 검증(422)·복원 업로드 spool·DB 세션보다 먼저 같은
    # 판정으로 닫는다. scope path는 라우팅이 쓰는 것과 같은 디코드된 경로다.
    def admin_token_valid(request: Request) -> bool:
        return ops_console.admin_token_matches(
            resolved_settings.forest_admin_write_token, request.headers.get("x-forest-admin-token")
        )

    def admin_role_allowed(request: Request) -> bool:
        """토큰이 맞은 관리자 요청의 역할 판정(`app/core/admin_roles.py`). 판정한 역할은 `request.state.admin_roles`에 둔다."""
        path = request.scope.get("path", "")
        required = admin_roles.required_role(request.method, path)
        roles = admin_roles.request_roles(request.headers.get(admin_roles.ROLES_HEADER),
                                        required=resolved_settings.forest_admin_roles_required)
        request.state.admin_roles = roles or frozenset()
        return required is None or (roles is not None and admin_roles.has_role(roles, required))

    @app.middleware("http")
    async def guard_admin_routes(request: Request, call_next):
        path = request.scope.get("path", "")
        # 수집 전용 GET 하나만 라우트의 Bearer 인증으로 보낸다. 다른 경로·메서드는 기존 관리자 검사 유지.
        if (resolved_settings.prometheus_metrics_enabled and request.method == "GET"
                and path == f"{ops_live.OPS_PREFIX}/metrics" and "authorization" in request.headers):
            return await call_next(request)
        if path.lower().startswith(ADMIN_PATH_PREFIXES) and path.rstrip("/") not in PUBLIC_ADMIN_PATHS:
            if not admin_token_valid(request):
                return JSONResponse(
                    status_code=404,
                    content={
                        "type": "about:blank",
                        "title": HTTPStatus.NOT_FOUND.phrase,
                        "status": 404,
                        "detail": ADMIN_NOT_FOUND_DETAIL,
                        "instance": path,
                    },
                    media_type="application/problem+json",
                )
            # 역할 부족·역할 헤더 형식 오류(운영에서는 누락 포함)는 403이다 — 토큰이 맞은 BFF에는 경로가 이미 보인다.
            if not admin_role_allowed(request):
                return JSONResponse(
                    status_code=403,
                    content={
                        "type": "about:blank",
                        "title": HTTPStatus.FORBIDDEN.phrase,
                        "status": 403,
                        "detail": ADMIN_FORBIDDEN_DETAIL,
                        "instance": path,
                        "code": "ADMIN_ROLE_REQUIRED",
                    },
                    media_type="application/problem+json",
                )
        return await call_next(request)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        apply_security_headers(
            response,
            path=request.url.path,
            secure_transport=request.headers.get("x-forwarded-proto", request.url.scheme) == "https",
            csp=None,
            extra={"Permissions-Policy": "camera=(), microphone=(), geolocation=()"},
        )
        return response

    if resolved_settings.prometheus_metrics_enabled:
        from app.core.http_metrics import install_http_metrics

        install_http_metrics(app, ops_runtime, not_found_detail=ADMIN_NOT_FOUND_DETAIL)

    app.add_middleware(ReadTimingMiddleware, slow_threshold_ms=resolved_settings.slow_request_threshold_ms,
                       slow_export_threshold_ms=resolved_settings.slow_export_threshold_ms)
    # 마지막에 단다: 요청 로그는 사용자 미들웨어 중 가장 바깥, 요청 ID는 ServerErrorMiddleware보다 바깥(운영 콘솔 §9.1).
    ops_console.install_request_middleware(app, resolved_settings)

    def custom_openapi() -> dict:
        """Keep the committed schema aligned with the RFC 7807 error handlers."""
        if app.openapi_schema:
            return app.openapi_schema
        schema = get_openapi(
            title=app.title,
            version=app.version,
            description=app.description,
            routes=app.routes,
        )
        components = schema.setdefault("components", {}).setdefault("schemas", {})
        components["ProblemDetails"] = {
            "type": "object",
            "required": ["type", "title", "status", "detail", "instance"],
            "properties": {
                "type": {"type": "string", "format": "uri-reference"},
                "title": {"type": "string"},
                "status": {"type": "integer"},
                "detail": {
                    "description": "문제의 세부 내용 또는 검증 오류 목록",
                    "oneOf": [
                        {"type": "string"},
                        {"type": "array", "items": {}},
                        {"type": "object", "additionalProperties": True},
                    ],
                },
                "instance": {"type": "string"},
                "code": {
                    "type": "string",
                    "pattern": "^[A-Z][A-Z0-9_]*$",
                    "description": (
                        "가산 확장: 기계 판독 사유(UPPER_SNAKE, ADR-005·ADR-013 개정 2026-11-24). 없거나 모르는 값이면 "
                        "예전과 같은 뜻으로 다룬다. /v1/service/exports/* 503은 EXPORT_SOURCE_NOT_CURRENT·"
                        "EXPORT_NO_HISTORY·EXPORT_NO_PUBLISHED_STATISTICS·"
                        "EXPORT_INCIDENTS_NOT_CURRENT·EXPORT_EMPTY_SET·EXPORT_BUSY·"
                        "EXPORT_PREPARE_TIMEOUT·EXPORT_QUERY_TIMEOUT·EXPORT_DISABLED·EXPORT_SOURCE_INCONSISTENT·EXPORT_TOO_LARGE·"
                        "TRANSIENT_DB이며 Retry-After(초) 헤더를 함께 준다."
                    ),
                },
            },
        }
        # 장소 지도 입장 제한(app/services/place_map_admission.py)의 응답 설명. 둘 다 Retry-After를 준다.
        retry_after_errors = {
            ("/v1/forest/fuel/nearby", "post", "429"):
                "주변 유가 조회 동시 상한(2건)을 넘었다. Retry-After 2초 뒤 다시 요청한다.",
            ("/v1/forest/features/places", "get", "429"):
                "장소 지도 혼잡(입장 거절). 계산을 시작하지 않았으며 Retry-After 초 뒤 같은 조건으로 다시 조회할 수 있다.",
            ("/v1/forest/features/places", "get", "504"):
                "장소 지도 시한(기본 25초) 초과. 계산을 취소했다. 범위를 좁히거나 Retry-After 초 뒤 다시 조회한다.",
        }
        for code in ("429", "504"):
            retry_after_errors[("/v1/forest/ev/stations", "get", code)] = retry_after_errors[
                ("/v1/forest/features/places", "get", code)
            ]
        retry_after_header = {
            "description": "다시 조회하기 전에 기다릴 초",
            "schema": {"type": "integer", "minimum": 0},
        }
        documented_errors = {
            ("/v1/forest/fuel/nearby", "post"): (400, 429),
            ("/v1/parking/analytics/timeseries", "get"): (400,),
            ("/v1/holidays/summary", "get"): (400,),
            ("/v1/flights/status", "get"): (400,),
            ("/v1/fees/calculate", "post"): (404,),
            ("/v1/admin/collect", "post"): (404, 409, 429, 502),
            ("/v1/admin/backups", "get"): (404,),
            ("/v1/admin/backups", "post"): (404, 503),
            ("/v1/admin/backups/{filename}", "get"): (400, 404),
            ("/v1/admin/backups/restore", "post"): (400, 404, 409, 503),
            ("/v1/admin/me", "get"): (404,),
            ("/v1/admin/settings", "get"): (404,),
            ("/v1/admin/settings", "patch"): (404, 503),
            ("/v1/admin/auth-events", "get"): (404,),
            ("/v1/admin/auth-events", "post"): (404,),
            # 장소 지도는 혼잡(입장 거절)을 429, 25초 시한 초과를 504로 알린다(둘 다 Retry-After).
            ("/v1/forest/features/places", "get"): (429, 504),
            # 실시간 TAGO 시간표는 설정·참조 데이터·상류 provider 상태를 함께 반영한다.
            ("/v1/forest/bus/timetable", "get"): (404, 429, 502, 503),
            ("/v1/forest/rail/timetables", "get"): (404,),
            ("/v1/forest/rail/stations/{code_id}/timetable", "get"): (404,),
            ("/v1/forest/rail/departures", "get"): (404,),
            ("/v1/forest/admin/rail-station-mappings/automatic", "get"): (404, 409, 503),
            ("/v1/forest/admin/rail-station-mappings/automatic", "post"): (404, 409, 503),
            ("/v1/forest/ev/stations", "get"): (409, 429, 503, 504),
            ("/v1/forest/ev/stations/{station_id}", "get"): (404, 409, 503),
            # 내부 서비스 export는 토큰·접속 주소가 맞지 않으면 경로를 숨기고(404), 근거 수집이
            # 이력 없음·실패·stale이면 503이다(ADR-013).
            ("/v1/service/exports/ev-stations", "get"): (404, 409, 503),
            ("/v1/service/exports/fuel-stations", "get"): (404, 503),
            ("/v1/service/exports/rest-areas", "get"): (404, 503),
            ("/v1/service/exports/rest-area-fuel-prices", "get"): (404, 503),
            ("/v1/service/exports/rest-area-food", "get"): (404, 503),
            ("/v1/service/exports/highway-incidents/active", "get"): (404, 503),
            # 일시 DB 불가(pool·접속·PG 기동 중)는 export 경로에서 503 TRANSIENT_DB다(ADR-013 개정 2026-11-24).
            ("/v1/service/exports/airports", "get"): (404, 503),
            ("/v1/service/exports/parking-lots", "get"): (404, 503),
            ("/v1/service/exports/mobility/{dataset}", "get"): (404, 503),
        }
        components["ServiceExportProblemDetails"] = {
            "allOf": [{"$ref": "#/components/schemas/ProblemDetails"}, {
                # 가격 이력 503의 meta는 성공한 수집 이력이 없을 때만 있다. DB 문장 시간 상한 초과·일시 DB 불가
                # (TRANSIENT_DB)·handler 상한 초과 503에는 없다(ADR-013 개정 2026-11-24). 어느 쪽이든 code와 Retry-After가 있다.
                "type": "object", "properties": {
                    "meta": {"allOf": [{"$ref": "#/components/schemas/ServiceExportMeta"}], "description": (
                        "성공한 유가 수집 이력이 없어 낸 503(code=EXPORT_NO_HISTORY)에만 있다(source_status=failed, "
                        "item_count=0). DB 문장 시간 상한 초과(code=EXPORT_QUERY_TIMEOUT)·일시 DB 불가(code=TRANSIENT_DB)·"
                        "handler 상한 초과로 끝난 503에는 없고 Retry-After 헤더가 있다."
                    )},
                },
            }],
        }
        for path, path_item in schema.get("paths", {}).items():
            for method, operation in path_item.items():
                if not isinstance(operation, dict) or "responses" not in operation:
                    continue
                codes = [code for code in operation["responses"] if str(code).startswith(("4", "5"))]
                codes.extend(str(code) for code in documented_errors.get((path, method), ()))
                if (path.startswith(("/v1/admin/", "/v1/forest/admin/")) and path not in PUBLIC_ADMIN_PATHS
                        and admin_roles.required_role(method, path) is not None):
                    codes.append("403")  # 관리 역할 부족(`app/core/admin_roles.py`)
                codes.append("500")
                if path.startswith(ops_live.OPS_PREFIX + "/"):
                    # 공용 운영 오류는 problem+json, 토큰을 숨기는 404는 앱 ProblemDetails도 가능하다.
                    codes = ["404", "500"]
                    for status, response in operation["responses"].items():
                        content = response.get("content", {})
                        if "application/problem+json" not in content or "application/json" not in content:
                            continue
                        problem_content = content["application/problem+json"]
                        problem_content.setdefault("schema", content.pop("application/json")["schema"])
                        if status == "404":
                            problem_content["schema"] = {"anyOf": [
                                problem_content["schema"], {"$ref": "#/components/schemas/ProblemDetails"},
                            ]}
                            codes.remove("404")
                for code in codes:
                    problem_schema = "ServiceExportProblemDetails" if (
                        path == "/v1/service/exports/fuel-stations/{station_key}/price-history"
                        and code == "503"
                    ) else "ProblemDetails"
                    export_unavailable = code == "503" and path.startswith(SERVICE_EXPORT_PATH_PREFIX)
                    operation["responses"][code] = {
                        "description": "요청 검증 오류" if code == "422" else (
                            "현재 집합을 낼 수 없거나 잠시 준비할 수 없음. 선택 확장 code와 Retry-After를 본다"
                            if export_unavailable else "애플리케이션 오류"),
                        "content": {
                            "application/problem+json": {
                                "schema": {"$ref": f"#/components/schemas/{problem_schema}"}
                            }
                        },
                    }
                    if (path, method, code) in retry_after_errors:
                        operation["responses"][code]["description"] = retry_after_errors[(path, method, code)]
                        operation["responses"][code]["headers"] = {"Retry-After": retry_after_header}
                    if export_unavailable:
                        operation["responses"][code]["headers"] = {"Retry-After": {
                            "schema": {"type": "integer", "minimum": 1},
                            "description": "다시 요청하기 전 기다릴 초. 본문 code가 있을 때 함께 준다.",
                        }}
        places_ok = schema.get("paths", {}).get("/v1/forest/features/places", {}).get("get", {}).get("responses", {}).get("200")
        if places_ok is not None:
            places_ok.setdefault("headers", {})[PLACES_LIMIT_APPLIED_HEADER] = {
                "description": (
                    "이 응답의 장소 목록에 실제로 적용된 limit(합계 상한, 정수. 여러 종류면 종류마다 나눠 읽는다). "
                    "목록 응답(clustered=false)에만 있고 낮은 축척 요약(clustered=true)에는 없다. 공개 gateway는 limit을 "
                    "900으로 바꿔 전달하므로(생략=기본, 900 초과=상한) 요청한 값보다 작으면 상한에 묶인 것이다. "
                    "생략하면 기본값(gateway 900, backend 직접 1000)이다. 실제로 잘렸는지는 본문 truncated·kind_totals로 본다. "
                    "fuel-api(12307)의 /v1/forest/fuel/places도 같은 header를 주고 CORS Access-Control-Expose-Headers로 "
                    "노출한다. forest-api(12301)에는 CORS가 없어 다른 출처 브라우저는 읽을 수 없다."
                ),
                "schema": {"type": "integer", "minimum": 1, "maximum": 5000},
            }
        document_history_retry_after(schema)
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi

    def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
        return request.app.state.session_factory

    async def get_db(
        session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    ) -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            if app.state.forest_store is not None:
                session.info["forest_store"] = app.state.forest_store
            yield session

    def get_collection_service(request: Request) -> CollectionService:
        return request.app.state.collection_service

    def get_flight_status_service(request: Request) -> FlightStatusService:
        return request.app.state.flight_status_service

    def get_holiday_service(request: Request) -> HolidayService:
        return request.app.state.holiday_service

    def get_forest_collection_service(request: Request) -> ForestCollectionService:
        return request.app.state.forest_collection_service

    def require_admin_token(request: Request) -> None:
        if not admin_token_valid(request):
            raise HTTPException(status_code=404, detail=ADMIN_NOT_FOUND_DETAIL)
        if not admin_role_allowed(request):
            raise HTTPException(status_code=403, detail=ADMIN_FORBIDDEN_DETAIL)

    @app.get("/health", response_model=HealthResponse)
    async def health(session: AsyncSession = Depends(get_db)) -> HealthResponse:
        probe = await bounded_probe(
            lambda: session.scalar(select(exists().select_from(ParkingSnapshot)))
        )
        if isinstance(probe, ProbeFailure):
            # 기존 500 problem 응답을 유지하고 DB 원문은 전달하지 않는다.
            if ops_console.active():
                logger.error("처리되지 않은 요청 오류 (%s)", probe.error_type)
            raise HTTPException(
                status_code=HTTPStatus.INTERNAL_SERVER_ERROR, detail="서버 내부 오류가 발생했습니다."
            )
        return HealthResponse(
            status="ok",
            database="ready",
            seeded=bool(probe.value),
            release_sha=resolved_settings.release_sha,
            reference_payload_fingerprint=export_references.REFERENCE_PAYLOAD_FINGERPRINT,
            reference_artifacts="enabled" if export_references.REFERENCE_PAYLOAD_FINGERPRINT else "disabled",
        )

    router = APIRouter()

    from app.services.address_refresh import address_summary

    @router.get(
        "/forest/admin/rail-station-mappings",
        response_model=KricStationMappingResponse,
        dependencies=[Depends(require_admin_token)],
    )
    async def get_rail_station_mappings(session: AsyncSession = Depends(get_db)) -> KricStationMappingResponse:
        registry, codes, places, catalog_sha256, automatic, manual_raw, effective = await load_kric_station_mapping(session)
        catalog_keys = {provider_key(row) for row in codes}
        place_groups: dict[str, list[RailStationReference]] = {}
        for place in places:
            place_groups.setdefault(place.identity_key, []).append(place)
        visible_manual: list[dict[str, str]] = []
        for item in manual_raw:
            try:
                valid = validate_manual_mappings([item], catalog_keys)
            except (TypeError, ValueError):
                continue
            if valid and len(place_groups.get(valid[0]["rail_station_identity_key"], [])) == 1:
                visible_manual.extend(valid)
        auto_by_key = {
            (item["operator_code"], item["line_code"], item["station_code"]): item
            for item in automatic
        }
        place_by_identity = {place.identity_key: place for place in places}
        stations = []
        for row in codes:
            key = provider_key(row)
            linked = effective.get(key)
            method = "unmatched"
            target = linked[0] if linked else None
            if linked and linked[1] == "manual":
                method = "manual"
            elif linked:
                method = auto_by_key.get(key, {}).get("match_method", "exact_identity")
            linked_place = place_by_identity.get(target) if target else None
            stations.append(KricStationMappingCode(
                operator_code=row.operator_code,
                operator_name=row.operator_name,
                line_code=row.line_code,
                line_name=row.line_name,
                station_code=row.station_code,
                station_name=row.station_name,
                rail_station_id=linked_place.id if linked_place else None,
                rail_station_identity_key=target,
                match_method=method,
            ))
        response_manual = [
            KricStationManualMapping(**item) for item in sorted(
                visible_manual,
                key=lambda item: (item["operator_code"], item["line_code"], item["station_code"]),
            )
        ]
        return KricStationMappingResponse(
            revision=mapping_revision(
                catalog_sha256, automatic, manual_raw, reference_catalog_digest(places),
            ),
            catalog_sha256=catalog_sha256,
            catalog_updated_at=registry.catalog_updated_at if registry else None,
            mappings_updated_at=registry.mappings_updated_at if registry else None,
            station_count=len(codes),
            mapped_count=len(effective),
            automatic_mapped_count=sum(1 for value in effective.values() if value[1] == "automatic"),
            manual_mapped_count=sum(1 for value in effective.values() if value[1] == "manual"),
            unmatched_count=len(codes) - len(effective),
            stations=stations,
            places=[KricStationPlaceOption(
                id=place.id, identity_key=place.identity_key,
                operator_name=place.rail_operator_name, line_name=place.operating_line_name,
                station_number=place.station_number, station_name=place.station_name,
            ) for place in places],
            mappings=response_manual,
        )

    @router.post(
        "/forest/admin/rail-station-mappings",
        response_model=KricStationMappingResponse,
        dependencies=[Depends(require_admin_token)],
    )
    async def save_rail_station_mappings(
        payload: KricStationMappingSaveRequest,
        session: AsyncSession = Depends(get_db),
    ) -> KricStationMappingResponse:
        await lock_rail_station_reference_catalog(session)
        registry = await session.scalar(
            select(KricStationMappingRegistry)
            .where(KricStationMappingRegistry.id == 1)
            .with_for_update()
        )
        if registry is None:
            registry = KricStationMappingRegistry(
                id=1, catalog_json=[], automatic_mappings_json=[], manual_mappings_json=[], updated_at=now_utc(),
            )
            session.add(registry)
            await session.flush()
        registry, codes, places, catalog_sha256, automatic, manual_raw, _ = await load_kric_station_mapping(session)
        current_revision = mapping_revision(
            catalog_sha256, automatic, manual_raw, reference_catalog_digest(places),
        )
        if payload.expected_revision != current_revision:
            raise HTTPException(status_code=409, detail="역 코드나 매핑이 변경됐습니다. 새로고침 후 다시 저장해 주세요.")
        catalog_keys = {provider_key(row) for row in codes}
        try:
            mappings = validate_manual_mappings(
                [item.model_dump() for item in payload.mappings], catalog_keys,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        place_groups: dict[str, list[RailStationReference]] = {}
        for place in places:
            place_groups.setdefault(place.identity_key, []).append(place)
        if any(len(place_groups.get(item["rail_station_identity_key"], [])) != 1 for item in mappings):
            raise HTTPException(status_code=422, detail="현재 KRIC 기준정보에 없는 역입니다.")

        for row in codes:
            row.rail_station_id = None
        await session.flush()  # unique rail_station_id를 안전하게 재배치한다.
        effective = effective_station_mappings(codes, places, automatic, mappings)
        place_ids = {place.identity_key: place.id for place in places}
        for row in codes:
            key = provider_key(row)
            linked = effective.get(key)
            row.rail_station_id = place_ids.get(linked[0]) if linked else None
        registry.manual_mappings_json = mappings
        changed_at = now_utc()
        if not registry.catalog_json:
            registry.catalog_json = station_catalog(codes)
            registry.catalog_sha256 = catalog_digest(registry.catalog_json)
            registry.catalog_updated_at = changed_at
        if not registry.automatic_mappings_json:
            registry.automatic_mappings_json = automatic
        registry.mappings_updated_at = changed_at
        registry.updated_at = changed_at
        await session.commit()
        return await get_rail_station_mappings(session)

    @router.get(
        "/forest/admin/rail-station-mappings/automatic",
        response_model=KricAutomaticMappingPreview,
        dependencies=[Depends(require_admin_token)],
    )
    async def preview_automatic_rail_station_mappings(
        response: Response, session: AsyncSession = Depends(get_db),
    ) -> KricAutomaticMappingPreview:
        response.headers["Cache-Control"] = "no-store, private"
        try:
            return await preview_automatic_station_mappings(session)
        except (AutomaticMappingConflict, AutomaticMappingInputError) as exc:
            raise HTTPException(status_code=409 if isinstance(exc, AutomaticMappingConflict) else 503,
                detail=str(exc), headers={"Cache-Control": "no-store, private"}) from None

    @router.post(
        "/forest/admin/rail-station-mappings/automatic",
        response_model=KricAutomaticMappingApplyResponse,
        dependencies=[Depends(require_admin_token)],
    )
    async def apply_automatic_rail_station_mappings(
        payload: KricAutomaticMappingApplyRequest,
        response: Response, session: AsyncSession = Depends(get_db),
    ) -> KricAutomaticMappingApplyResponse:
        response.headers["Cache-Control"] = "no-store, private"
        try:
            return await apply_automatic_station_mappings(session, payload)
        except (AutomaticMappingConflict, AutomaticMappingInputError) as exc:
            raise HTTPException(status_code=409 if isinstance(exc, AutomaticMappingConflict) else 503,
                detail=str(exc), headers={"Cache-Control": "no-store, private"}) from None

    @router.get("/forest/admin/address-refresh", response_model=AddressRefreshSummary,
                dependencies=[Depends(require_admin_token)])
    def address_refresh_summary() -> AddressRefreshSummary:
        # sync endpoint는 FastAPI threadpool에서 실행된다.
        return AddressRefreshSummary(**address_summary(resolved_settings))

    @router.get("/forest/admin/place-locations/capability")
    async def manual_place_location_capability(request: Request) -> dict[str, str]:
        require_admin_token(request)
        return {"contract": "coordinate-write-v1"}

    @router.post("/forest/admin/place-locations", response_model=ForestPlaceMapItem)
    async def save_manual_place_location(
        payload: ManualPlaceLocationRequest,
        request: Request,
        session: AsyncSession = Depends(get_db),
    ) -> ForestPlaceMapItem:
        """공개 gateway에서 닫힌, 관리자 BFF 전용 좌표 보정 경로."""
        require_admin_token(request)
        model = FerryPort if payload.kind == "ferry_port" else BusTerminalReference
        row = await session.scalar(select(model).where(model.id == payload.id).with_for_update())
        official_source = "data_go_kr_maritime" if payload.kind == "ferry_port" else "data_go_kr_tago"
        if row is None or row.source != official_source:
            raise HTTPException(status_code=404, detail="공식 기준정보에서 해당 장소를 찾지 못했습니다.")
        provider_id = row.port_id if payload.kind == "ferry_port" else row.terminal_id
        if row.source != payload.source or provider_id != payload.provider_id:
            raise HTTPException(status_code=409, detail="기준정보가 변경됐습니다. 새로 조회한 뒤 다시 시도해 주세요.")
        current_name = (row.port_name if payload.kind == "ferry_port" else row.terminal_name) or provider_id
        current_city = None if payload.kind == "ferry_port" else row.city_name
        if (current_name, current_city) != (payload.expected_name, payload.expected_city_name):
            raise HTTPException(status_code=409, detail="장소 이름·지역이 변경됐습니다. 새로 조회한 뒤 다시 시도해 주세요.")
        visible_latitude, visible_longitude = row.latitude, row.longitude
        if (row.location_source == "data_go_kr_port_guideline" or
                visible_latitude is None or visible_longitude is None or
                not isfinite(visible_latitude) or not isfinite(visible_longitude) or
                not -90 <= visible_latitude <= 90 or not -180 <= visible_longitude <= 180):
            visible_latitude = visible_longitude = None
        if (visible_latitude, visible_longitude, row.location_source) != (
            payload.expected_latitude, payload.expected_longitude, payload.expected_location_source,
        ):
            raise HTTPException(status_code=409, detail="다른 좌표가 먼저 저장됐습니다. 새로 조회한 뒤 다시 시도해 주세요.")
        current_revision = ((row.raw_item_json or {}).get("_manual_location") or {}).get("revision") if row.location_source == "admin_manual" else None
        if current_revision != payload.expected_manual_revision:
            raise HTTPException(status_code=409, detail="보정 근거가 먼저 변경됐습니다. 새로 조회한 뒤 다시 시도해 주세요.")
        note = payload.note.strip()
        if len(note) < 5:
            raise HTTPException(status_code=422, detail="좌표 확인 근거를 5자 이상 적어 주세요.")
        previous = {"latitude": row.latitude, "longitude": row.longitude,
                    "location_source": row.location_source}
        changed_at = now_utc()
        revision = secrets.token_hex(16)
        row.latitude, row.longitude = payload.latitude, payload.longitude
        row.location_source = "admin_manual"
        if payload.kind == "ferry_port":
            row.location_point_count = 1
        row.raw_item_json = {**(row.raw_item_json or {}), "_manual_location": {
            "note": note, "updated_at": changed_at.isoformat(), "previous": previous,
            "revision": revision,
        }}
        await session.commit()
        return ForestPlaceMapItem(
            id=row.id, kind=payload.kind, source=row.source, provider_id=provider_id,
            name=current_name, city_name=current_city,
            longitude=row.longitude, latitude=row.latitude, location_source=row.location_source,
            manual_location_revision=revision,
            location_point_count=row.location_point_count if payload.kind == "ferry_port" else None,
            updated_at=serialize_utc(row.last_seen_at),
        )

    @router.get("/airports", response_model=list[AirportSummary])
    async def airports(session: AsyncSession = Depends(get_db)) -> list[AirportSummary]:
        result = await session.execute(
            select(Airport).options(selectinload(Airport.parking_lots)).order_by(Airport.code)
        )
        airports = result.scalars().all()
        payload: list[AirportSummary] = []
        for airport in airports:
            lots = sorted(airport.parking_lots, key=lambda parking_lot: parking_lot.name)
            payload.append(
                AirportSummary(
                    code=airport.code,
                    name_ko=airport.name_ko,
                    name_en=airport.name_en,
                    source=airport.source,
                    parking_lots=[
                        ParkingLotSummary(
                            id=lot.id,
                            source_lot_id=lot.source_lot_id,
                            legacy_source_lot_id=lot.legacy_source_lot_id,
                            name=lot.name,
                            terminal=lot.terminal,
                            category=lot.category,
                            is_active=lot.is_active,
                        )
                        for lot in lots
                    ],
                )
            )
        return payload

    @router.get("/forest/highways/traffic", response_model=HighwayTrafficResponse)
    async def forest_highway_traffic(
        route_no: str | None = Query(default=None),
        days: int = Query(default=1, ge=1, le=30),
        limit: int = Query(default=200, ge=1, le=1000),
        session: AsyncSession = Depends(get_db),
    ) -> HighwayTrafficResponse:
        cutoff = now_utc() - timedelta(days=days)
        query = select(HighwayTrafficSnapshot).where(HighwayTrafficSnapshot.observed_at >= cutoff)
        if route_no:
            query = query.where(HighwayTrafficSnapshot.route_no == route_no.strip())
        query = query.order_by(
            HighwayTrafficSnapshot.observed_at.desc(), HighwayTrafficSnapshot.id.desc()
        ).limit(limit)
        rows = (await session.execute(query)).scalars().all()
        return HighwayTrafficResponse(
            generated_at=now_utc(),
            days=days,
            route_no=route_no.strip() if route_no else None,
            items=[
                HighwayTrafficItem(
                    source=row.source,
                    identity_key=row.identity_key,
                    observed_at=serialize_utc(row.observed_at),
                    collected_at=serialize_utc(row.collected_at),
                    route_no=row.route_no,
                    route_name=row.route_name,
                    conzone_id=row.conzone_id,
                    conzone_name=row.conzone_name,
                    direction=row.direction,
                    speed=row.speed,
                    free_flow_speed=row.free_flow_speed,
                    congestion_level=row.congestion_level,
                )
                for row in rows
            ],
        )

    @router.get("/forest/highways/incidents", response_model=HighwayIncidentResponse)
    async def forest_highway_incidents(
        route_no: str | None = Query(default=None),
        days: int = Query(default=1, ge=1, le=30),
        limit: int = Query(default=200, ge=1, le=1000),
        session: AsyncSession = Depends(get_db),
    ) -> HighwayIncidentResponse:
        cutoff = now_utc() - timedelta(days=days)
        route_no = route_no.strip() if route_no else None
        query = incident_history(since=cutoff, route_no=route_no, limit=limit)
        rows = (await session.execute(query)).all()
        return HighwayIncidentResponse(
            generated_at=now_utc(),
            days=days,
            route_no=route_no,
            items=[
                HighwayIncidentItem(
                    source=row.source,
                    identity_key=row.identity_key,
                    observed_at=serialize_utc(row.observed_at),
                    collected_at=serialize_utc(row.last_seen_at or row.collected_at),
                    occurred_date=row.occurred_date,
                    occurred_time=row.occurred_time,
                    incident_type=row.incident_type,
                    incident_type_code=row.incident_type_code,
                    direction=row.direction,
                    message=row.message,
                    point_name=row.point_name,
                    route_no=row.route_no,
                    route_name=row.route_name,
                    process_status=row.process_status,
                    process_status_code=row.process_status_code,
                    latitude=row.latitude,
                    longitude=row.longitude,
                    congestion_length=row.congestion_length,
                    series_no=row.series_no,
                )
                for row in rows
            ],
        )

    @router.post("/forest/fuel/nearby", response_model=FuelRankedSearchResponse | PublicFuelPageResponse)
    async def forest_nearby_fuel(
        payload: PublicNearbyFuelRequest | PublicFuelRadiusRequest | PublicFuelViewportRequest,
        request: Request,
        response: Response,
        session: AsyncSession = Depends(get_db),
    ) -> FuelSearchResponse | PublicFuelPageResponse:
        """지정 유종을 가격, 지도 중심과의 반올림 전 직선거리, 주유소 키 순으로 정렬한다.
        좌표와 조건은 JSON 본문으로 받는다. search_area 생략 시 기존 10km 반경 상위 10곳을 반환한다.
        radius_5km는 반경 5km, viewport는 bounds 안을 검색한다. station_count는 필터 적용 후 전체 개수이며
        ranked_stations는 offset부터 최대 100곳이다.
        """
        if request.url.query:
            raise HTTPException(400, "검색 조건은 JSON 본문에 지정하세요.")
        limiter = request.app.state.nearby_fuel_limiter
        try:
            limiter.acquire_nowait()
        except WouldBlock:
            raise HTTPException(429, "주변 유가 조회가 혼잡합니다. 잠시 후 다시 시도하세요.",
                                headers={"Retry-After": "2"}) from None
        try:
            response.headers["Cache-Control"] = "no-store"
            async with session.begin():
                await begin_fuel_search(session)
                if isinstance(payload, (PublicFuelRadiusRequest, PublicFuelViewportRequest)):
                    return await public_fuel_page(session, payload)
                query = NearbyFuelQuery(latitude=payload.latitude, longitude=payload.longitude,
                                        product_codes=[payload.product_code], radius_m=10_000, limit_per_product=10)
                return await nearby_fuel(session, query, ranked=True)
        finally:
            limiter.release()

    @router.get("/forest/fuel/stations", response_model=FuelStationResponse)
    async def forest_fuel_stations(
        sido_value: str | None = Query(default=None, description="저장된 화면 검색 시도 문맥. 실제 소재지 필터가 아닙니다."),
        sigungu_value: str | None = Query(default=None, description="저장된 화면 검색 시군구 문맥. 실제 소재지 필터가 아닙니다."),
        product_code: str | None = Query(default=None),
        days: int = Query(default=2, ge=1, le=30),
        limit: int = Query(default=200, ge=1, le=1000),
        session: AsyncSession = Depends(get_db),
    ) -> FuelStationResponse:
        read_at = now_utc()
        cutoff = read_at - timedelta(days=days)
        if active(session) and session.bind.dialect.name == "postgresql" and not session.in_transaction():
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
        # 응답 전용 행에 ORM identity/state를 만들지 않고 원문 JSON도 읽지 않는다.
        query = select(*(column for column in FuelStation.__table__.columns
                         if column.name != "raw_item_json")).where(FuelStation.last_seen_at >= cutoff)
        if sido_value:
            query = query.where(FuelStation.sido_value == sido_value.strip())
        if sigungu_value:
            query = query.where(FuelStation.sigungu_value == sigungu_value.strip())
        query = query.order_by(FuelStation.last_seen_at.desc(), FuelStation.id.desc()).limit(limit)
        stations = await fuel_rows(session, query)
        station_ids = [station.id for station in stations]
        price_rows = []
        version = await price_version(session, read_at, resolved_settings.release_sha) if station_ids and not product_code else None
        if version:
            price_rows = [
                SimpleNamespace(fuel_station_id=pk, product_code=code, price=price, provider_updated_at=updated,
                                observed_at=observed, collected_at=collected)
                for pk, code, price, updated, observed, collected in await effective_rows(session, station_ids, read_at, version)
                if serialize_utc(collected) >= cutoff
            ]
        elif station_ids:
            prices = effective_fuel_prices(station_ids, read_at)
            price_query = select(prices).where(prices.c.collected_at >= cutoff)
            if product_code:
                price_query = price_query.where(prices.c.product_code == product_code.strip())
            price_query = price_query.order_by(prices.c.fuel_station_id, prices.c.product_code)
            price_rows = list((await session.execute(price_query)).all())

        prices_by_station: dict[int, list[dict[str, Any]]] = {}
        for row in price_rows:
            prices_by_station.setdefault(row.fuel_station_id, []).append(
                {
                    "product_code": row.product_code,
                    "price": float(row.price) if row.price is not None else None,
                    "provider_updated_at": serialize_utc(row.provider_updated_at) if row.provider_updated_at else None,
                    "observed_at": serialize_utc(row.observed_at),
                    "collected_at": serialize_utc(row.collected_at),
                }
            )

        items: list[FuelStationItem] = []
        for station in stations:
            prices = prices_by_station.get(station.id, [])
            items.append(
                FuelStationItem(
                    source=station.source,
                    identity_key=station.identity_key,
                    source_station_id=station.source_station_id,
                    name=station.name,
                    brand_code=station.brand_code,
                    brand_name=station.brand_name,
                    phone=station.phone,
                    address=station.address,
                    business_number=station.business_number,
                    cb_code=station.cb_code,
                    station_type=station.station_type,
                    query_level=station.query_level,
                    sido_value=station.sido_value,
                    sido_name=station.sido_name,
                    sigungu_value=station.sigungu_value,
                    sigungu_name=station.sigungu_name,
                    dong_value=station.dong_value,
                    dong_name=station.dong_name,
                    katec_x=station.katec_x,
                    katec_y=station.katec_y,
                    longitude=station.longitude,
                    latitude=station.latitude,
                    source_kinds=station.source_kinds or [],
                    is_illegal=station.is_illegal,
                    is_self=station.is_self,
                    is_24h=station.is_24h,
                    is_kpetro=station.is_kpetro,
                    is_electronic=station.is_electronic,
                    is_good=station.is_good,
                    is_good_strong=station.is_good_strong,
                    is_region_franchise=station.is_region_franchise,
                    has_carwash=station.has_carwash,
                    has_maintenance=station.has_maintenance,
                    has_cvs=station.has_cvs,
                    cs_yn=station.cs_yn,
                    discount_info=station.discount_info,
                    save_event_info=station.save_event_info,
                    representative_event_info=station.representative_event_info,
                    on_event_info=station.on_event_info,
                    other_business_info=station.other_business_info,
                    first_seen_at=serialize_utc(station.first_seen_at),
                    last_seen_at=serialize_utc(station.last_seen_at),
                    prices=prices,
                )
            )
        fuel_prices_stale, read_model = await fuel_read_model_freshness(session)
        return FuelStationResponse(
            generated_at=now_utc(),
            days=days,
            sido_value=sido_value.strip() if sido_value else None,
            sigungu_value=sigungu_value.strip() if sigungu_value else None,
            product_code=product_code.strip() if product_code else None,
            fuel_prices_stale=fuel_prices_stale,
            fuel_prices_last_refreshed_at=serialize_utc(read_model.last_success_at) if read_model and read_model.last_success_at else None,
            items=items,
        )

    @router.get("/forest/fuel/statistics", response_model=FuelStatisticsResponse)
    async def forest_fuel_statistics(
        scope: str = Query(default="nationwide", pattern="^(nationwide|sido|sigungu|highways|highway|highway_direction)$"),
        product_code: str = Query(default="B027", min_length=1, max_length=20, description="유종 코드. ALL은 같은 공개 세대의 모든 유종"),
        scope_key: str | None = Query(default=None, max_length=512),
        include_history: bool = Query(default=True, description=(
            "선택 범주의 30일 이력(history)을 포함. false면 history는 빈 목록이다(장기 추이 API를 따로 읽는 화면용)")),
        session: AsyncSession = Depends(get_db),
    ) -> dict:
        return await fuel_statistics_page(session, scope, product_code, scope_key, include_history)

    @router.get("/forest/fuel/statistics/history", response_model=FuelStatisticsTrendResponse,
                responses={304: {"description": "If-None-Match와 같은 ETag"}, 422: {},
                           429: {"description": "동시 조회 상한(공개 6·내부 2)을 넘었다. Retry-After 2초 뒤 다시 요청"}})
    async def forest_fuel_statistics_history(
        request: Request,
        scope: str = Query(default="nationwide", pattern="^(nationwide|sido|sigungu|highways|highway|highway_direction)$"),
        scope_key: str | None = Query(default=None, min_length=1, max_length=512, description=(
            "범주 키(통계 페이지의 items[].scope_key). nationwide·highways는 생략하면 all, 그 밖 범위는 필수")),
        product_code: str = Query(default="B027", pattern="^[A-Z][A-Z0-9]{0,19}$", description="유종 코드(대문자). ALL은 모든 유종"),
        from_day: date | None = Query(default=None, alias="from", description=(
            "KST 시작일(포함, 2000-01-01 이후). 생략하면 첫 기록일(끝에서 400개월 전까지)")),
        to_day: date | None = Query(default=None, alias="to", description="KST 종료일(포함). 생략하거나 늦으면 공개 세대 날짜"),
        bucket: str = Query(default="auto", pattern="^(auto|day|week|month)$", description=(
            "점 단위. auto는 실제 기록 범위가 유종당 400점 안에 드는 가장 작은 단위(day→week→month)")),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """수집 완료 시 저장한 일별 유가 요약의 장기 추이(평균·최저·최고·주유소 수).

        일별 기록은 영구 보존한다. 유종 하나의 점은 최대 400개(일 단위 약 13개월)이고, 지정한 bucket으로 그보다 많아지면
        422다. 주·월 버킷 평균은 그 버킷에 기록이 있는 날짜들의 일별 평균을 같은 비중으로 평균한 값이다(주유소 수 가중 아님).
        공개 통계 세대보다 새 날짜는 내지 않는다. 응답은 weak ETag와 `Cache-Control: private, no-cache`를 붙이고
        If-None-Match가 같으면 304다(공개 유가·관리 BFF는 no-store로 다시 쓰므로 304는 gateway 직접 호출에만 해당한다).
        """
        # 공개 gateway를 지난 요청(표지 public)과 그 밖(관리 BFF 등 loopback 직접 호출)을 따로 센다. 단일 worker라 전역 상한이다.
        lane = "public" if request.headers.get("x-forest-listener") is not None else "internal"
        running = request.app.state.fuel_history_running
        if running[lane] >= FUEL_HISTORY_MAX_RUNNING[lane]:
            raise HTTPException(429, "유가 추이 조회가 혼잡합니다. 잠시 후 다시 시도하세요.",
                                headers={"Retry-After": str(FUEL_HISTORY_RETRY_AFTER_SECONDS)})
        running[lane] += 1
        try:
            try:
                result = await fuel_statistics_history(session, scope, scope_key, product_code, from_day, to_day, bucket)
            except FuelHistoryRequestError as exc:
                raise HTTPException(422, str(exc)) from None
            await session.rollback()
            # 직렬화(최대 약 0.46MB)도 자리 안에서 한다(event loop CPU까지 상한에 넣는다).
            payload = FuelStatisticsTrendResponse.model_validate(result).model_dump(mode="json")
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
        finally:
            running[lane] -= 1
        etag = f'W/"{hashlib.sha256(body).hexdigest()[:32]}"'
        headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
        if matches_export_etag(request.headers.get("if-none-match"), etag):
            return Response(status_code=304, headers=headers)
        return Response(body, media_type="application/json", headers=headers)

    @router.get("/forest/features/places", response_model=ForestPlaceMapResponse)
    @place_map_admission
    async def forest_place_features(
        request: Request,
        kind: str | None = Query(default=None, description="fuel_station, rail_station, ferry_port, bus_terminal, airport, rest_area, highway_incident 중 하나. 돌발은 최근 24시간 최신 저장 관측"),
        kinds: str | None = Query(default=None, max_length=280, description="지도 종류를 쉼표로 구분해 한 요청으로 조회"),
        limit: int = Query(default=1000, ge=1, le=5000, description=(
            "반환할 최대 개수(backend 기본 1000, 최대 5000). 공개 gateway(forest-api 12301, fuel-api 12307)는 "
            "900을 넘지 않게 고정한다: 생략하면 900, 900 초과 정수는 900으로 낮추고(truncated로 확인), "
            "1~900 정수가 아니면 gateway가 422로 거절한다."
        )),
        zoom: int | None = Query(default=None, ge=0, le=22, description="실제 지도 축척. 주유소 단독은 0~9, 나머지는 0~11에서 지역·셀 요약을 반환"),
        include_sources: bool = Query(default=True, description="출처 필터 선택지를 포함. 반복 지도 조회에서는 false로 생략 가능"),
        include_fuel_statistics: bool = Query(default=False, description="현재 지도 범위 전체의 유종별 통계 포함"),
        include_viewport_sigungu: bool = Query(default=False, description="현재 지도 범위 안 주유소의 시군구 목록 포함(공개 유가 화면 전용, 추가 필드)"),
        include_unlocated: bool = Query(default=False, description="좌표 없는 기준정보도 검색 목록에 포함"),
        center_longitude: float | None = Query(default=None, ge=-180, le=180, description="지도 중심 경도. center_latitude와 함께 주면 fuel_center_sigungu 포함(공개 유가 화면 전용, 추가 필드)"),
        center_latitude: float | None = Query(default=None, ge=-90, le=90, description="지도 중심 위도. center_longitude와 함께 지정"),
        source: str | None = Query(default=None, max_length=80),
        sources: str | None = Query(default=None, max_length=809, description="쉼표로 구분한 출처 최대 10개. source와 동시 지정 불가"),
        query: str | None = Query(default=None, max_length=100),
        product_code: str | None = Query(default=None, max_length=20),
        product_codes: str | None = Query(default=None, max_length=104, description="쉼표로 구분한 유종 최대 5개. product_code와 동시 지정 불가"),
        min_longitude: float | None = Query(default=None, ge=-180, le=180),
        min_latitude: float | None = Query(default=None, ge=-90, le=90),
        max_longitude: float | None = Query(default=None, ge=-180, le=180),
        max_latitude: float | None = Query(default=None, ge=-90, le=90),
        station_filters: FuelStationFilters = Depends(fuel_station_filter_params),
        session: AsyncSession = Depends(get_db),
    ) -> ForestPlaceMapResponse:
        """저장된 장소만 지도 marker 계약으로 반환한다. provider 원문이나 비밀값은 노출하지 않는다."""
        selected_kind = kind.strip() if kind else None
        # 이 응답에 실제로 쓴 limit(합계 상한, 종류별로 나눠 읽는다). 공개 gateway가 생략·초과 값을 900으로 바꿔 query 끝에
        # 붙이므로 backend가 받은 값이 곧 적용 값이다. 클라이언트는 요청한 값과 비교해 상한에 묶였는지 안다.
        # 낮은 축척 요약(clustered=true)은 limit을 쓰지 않으므로 붙이지 않는다.
        applied_limit_headers = {PLACES_LIMIT_APPLIED_HEADER: str(limit)}
        supported = {"fuel_station", "rail_station", "ferry_port", "bus_terminal", "airport", "rest_area", "highway_incident", "public_parking_lot"}
        def filter_values(single: str | None, multiple: str | None, maximum: int, length: int) -> list[str]:
            if multiple is None:
                return [single] if single else []
            values = [value.strip() for value in multiple.split(",")]
            if single is not None or not 1 <= len(values) <= maximum or any(not value or len(value) > length for value in values):
                raise HTTPException(status_code=422, detail="필터 선택 개수와 값을 확인해 주세요. 단일·다중 조건은 함께 지정할 수 없습니다.")
            return list(dict.fromkeys(values))

        selected_sources = filter_values(source, sources, 10, 80)
        selected_products = filter_values(product_code, product_codes, 5, 20)
        if kind is not None and kinds is not None:
            raise HTTPException(status_code=422, detail="kind와 kinds는 함께 지정할 수 없습니다.")
        if selected_kind is not None and selected_kind not in supported:
            raise HTTPException(status_code=422, detail="지원하지 않는 교통 장소 종류입니다.")
        selected_kinds = filter_values(None, kinds, 8, 32)
        if any(value not in supported for value in selected_kinds):
            raise HTTPException(status_code=422, detail="지원하지 않는 교통 장소 종류입니다.")
        bounds = (min_longitude, min_latitude, max_longitude, max_latitude)
        if any(value is not None for value in bounds) and any(value is None for value in bounds):
            raise HTTPException(status_code=422, detail="지도 범위는 최소·최대 경도와 위도를 모두 지정해야 합니다.")
        if min_longitude is not None and (min_longitude >= max_longitude or min_latitude >= max_latitude):
            raise HTTPException(status_code=422, detail="지도 범위의 최소 좌표는 최대 좌표보다 작아야 합니다.")
        if zoom is not None and min_longitude is None:
            raise HTTPException(status_code=422, detail="축척별 지도 조회에는 지도 범위가 필요합니다.")
        if (center_longitude is None) != (center_latitude is None):
            raise HTTPException(status_code=422, detail="지도 중심은 경도와 위도를 함께 지정해야 합니다.")
        include_center = center_longitude is not None
        requested_kinds = tuple(sorted(selected_kinds)) if selected_kinds else (selected_kind,) if selected_kind else tuple(sorted(supported))
        if station_filters.active and requested_kinds != ("fuel_station",):
            raise HTTPException(status_code=422, detail="주유소 필터는 주유소만 조회할 때 사용할 수 있습니다.")
        # 전용 지도에서 장소와 가격을 나누어 읽어도 같은 게시본이어야 한다.
        share_fuel = requested_kinds == ("fuel_station",) and active(session) and not session.in_transaction()
        if share_fuel and session.bind.dialect.name == "postgresql":
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
        station_filters = await resolve_price_ceiling(
            session, station_filters, bounds if min_longitude is not None else None, selected_products,
            selected_sources, query)
        # 전용 유가 지도는 실제 10부터 가격을 공개한다. 혼합/다른 종류는 기존 경계다.
        detail_zoom = 10 if requested_kinds == ("fuel_station",) else 12
        read_at = now_utc()
        page_key = page_boundary = proof = None
        # 통계/클러스터는 각자의 기존 신선도 경로를 유지한다.
        if not include_fuel_statistics and not include_viewport_sigungu and not include_center and (zoom is None or zoom >= detail_zoom):
            proof = await place_map_cache.snapshot(
                session, read_at, resolved_settings.release_sha, "highway_incident" in requested_kinds,
                fuel="fuel_station" in requested_kinds,
            )
            if proof is not None:
                stamp, page_boundary = proof
                page_key = (stamp, place_map_cache.provider_key(get_airport_or_none),
                    selected_kind, requested_kinds, limit, zoom, include_sources, include_unlocated,
                    tuple(selected_sources), tuple(selected_products), query, bounds, station_filters.key())
                cached = place_map_cache.get(page_key, read_at)
                if cached is not None:
                    return Response(content=place_map_cache.response_bytes(cached, now_utc()),
                                    media_type="application/json", headers=applied_limit_headers)
        observe_page_build()
        fuel_statistics = []
        if include_fuel_statistics and "fuel_station" in requested_kinds and min_longitude is not None:
            fuel_statistics = await viewport_fuel_statistics(session, bounds, selected_sources, selected_products, query,
                                                             station_filters)
        sigungu_fields: dict[str, Any] = {}
        # 요청하지 않은 소비자(관리 지도 등)의 응답 바이트는 그대로 둔다.
        sigungu_exclude = set() if include_viewport_sigungu else {"fuel_viewport_sigungu", "fuel_viewport_sigungu_total"}
        if include_viewport_sigungu and "fuel_station" in requested_kinds and min_longitude is not None:
            visible_sigungu, visible_sigungu_total = await viewport_sigungu(
                session, bounds, selected_sources, selected_products, query, filters=station_filters)
            sigungu_fields = {"fuel_viewport_sigungu": visible_sigungu, "fuel_viewport_sigungu_total": visible_sigungu_total}
        # 지도 중심 시군구(가까운 주유소 근사)도 요청한 공개 유가 화면에만 싣는다.
        if not include_center or "fuel_station" not in requested_kinds:
            sigungu_exclude.add("fuel_center_sigungu")
        else:
            sigungu_fields["fuel_center_sigungu"] = await center_sigungu(session, center_longitude, center_latitude)
        # 전체 지도는 한 종류가 limit을 모두 소모하지 않도록 균등하게 읽는다. 프런트가
        # 수천 개의 DOM marker를 만들지 않게 하는 API 경계이기도 하다.
        per_kind_limit = (limit + len(requested_kinds) - 1) // len(requested_kinds)
        items: list[ForestPlaceMapItem | dict[str, Any]] = []
        validated_items_json = None
        validated_items_count = 0
        fuel_items_raw = None
        total = 0
        kind_totals: dict[str, int] = {}

        def coordinate_conditions(model) -> list[Any]:
            conditions = [] if include_unlocated else [
                model.latitude.between(-90, 90), model.longitude.between(-180, 180),
            ]
            if selected_sources:
                conditions.append(model.source.in_(selected_sources))
            if query and query.strip():
                fields = {
                    FuelStation: [FuelStation.name, FuelStation.brand_name, FuelStation.address],
                    RailStationReference: [RailStationReference.station_name, RailStationReference.operating_line_name, RailStationReference.road_address],
                    FerryPort: [FerryPort.port_name, FerryPort.port_id],
                    BusTerminalReference: [BusTerminalReference.terminal_name, BusTerminalReference.terminal_id, BusTerminalReference.city_name],
                    RestAreaReference: [RestAreaReference.name, RestAreaReference.route_name],
                    PublicParkingLot: [PublicParkingLot.name, PublicParkingLot.road_address, PublicParkingLot.land_address],
                    HighwayIncidentSnapshot: [HighwayIncidentSnapshot.point_name, HighwayIncidentSnapshot.route_no, HighwayIncidentSnapshot.route_name, HighwayIncidentSnapshot.message],
                }[model]
                conditions.append(or_(*(field.icontains(query.strip(), autoescape=True) for field in fields)))
            if model is PublicParkingLot:
                conditions.extend(current_parking_conditions())
            if model is RestAreaReference:
                conditions.extend(current_rest_area_conditions())
            if model is FuelStation and selected_products:
                # 유종 행은 가격 미제공(NULL)도 저장된다. 과거 가격 존재가 아니라
                # 상세 응답과 동일한 최신 행을 기준으로 실제 판매 가격을 확인한다.
                conditions.append(has_visible_fuel_product(selected_products, read_at))
            if model is FuelStation and station_filters.active:
                # 공개 화면 필터: 통계·지역 카드·시군구 칩과 같은 조건(app/services/fuel_station_filters.py).
                conditions.extend(station_filters.marker_conditions(read_at))
            if min_longitude is not None:
                conditions.extend(fuel_viewport_conditions(bounds) if model is FuelStation else (
                    model.longitude >= min_longitude,
                    model.longitude <= max_longitude,
                    model.latitude >= min_latitude,
                    model.latitude <= max_latitude,
                ))
            return conditions

        # 낮은 축척에서는 marker별 설명·가격 payload를 싣지 않고 좌표 셀별 개수만 반환한다.
        # map admin처럼 bbox를 기준으로 조회하되, 한 종류마다 별도 API를 호출하지 않도록
        # 선택한 종류의 집계를 한 SQL union으로 묶는다.
        if zoom is not None and zoom < detail_zoom and min_longitude is not None:
            # 지역 카드는 전체 지역 평균이다. 상호·주소·브랜드 검색은 실제 일치
            # 지점의 묶음을 남겨야 지역명과 다르더라도 검색·확대 경로가 유지된다.
            use_fuel_regions = not (query and query.strip())
            fuel_regions = await regional_fuel_prices(
                session, zoom=zoom, bounds=bounds, sources=selected_sources,
                products=selected_products, query=query, filters=station_filters,
            ) if "fuel_station" in requested_kinds and use_fuel_regions else []
            grid_size = viewport_cluster_grid_size(
                min_longitude=min_longitude,
                min_latitude=min_latitude,
                max_longitude=max_longitude,
                max_latitude=max_latitude,
                zoom=zoom,
            )
            cluster_cells: dict[tuple[int, int], dict[str, Any]] = {}

            def add_cluster(kind_name: str, cell: tuple[int, int], count: int, lon: float, lat: float) -> None:
                summary = cluster_cells.setdefault(
                    cell,
                    {"count": 0, "longitude_sum": 0.0, "latitude_sum": 0.0, "kind_counts": {}},
                )
                summary["count"] += count
                summary["longitude_sum"] += lon * count
                summary["latitude_sum"] += lat * count
                summary["kind_counts"][kind_name] = summary["kind_counts"].get(kind_name, 0) + count

            cluster_models = {
                "fuel_station": FuelStation,
                "rail_station": RailStationReference,
                "ferry_port": FerryPort,
                "bus_terminal": BusTerminalReference,
                "rest_area": RestAreaReference,
                "public_parking_lot": PublicParkingLot,
            }
            cluster_queries = []
            for requested_kind in requested_kinds:
                if requested_kind == "fuel_station" and use_fuel_regions:
                    kind_totals[requested_kind] = int(await session.scalar(
                        select(func.count()).select_from(FuelStation).where(*coordinate_conditions(FuelStation))
                    ) or 0)
                    continue
                model = cluster_models.get(requested_kind)
                if model is None:
                    continue
                conditions = coordinate_conditions(model)
                if model is FerryPort:
                    conditions.append(or_(FerryPort.location_source.is_(None), FerryPort.location_source != "data_go_kr_port_guideline"))
                cluster_queries.append(coordinate_cluster_select(
                    kind=requested_kind,
                    longitude=model.longitude,
                    latitude=model.latitude,
                    conditions=conditions,
                    grid_size=grid_size,
                ))

            if "highway_incident" in requested_kinds:
                observed_until = now_utc()
                incident_rows = current_incidents(
                    ("source", "identity_key", "point_name", "route_no", "route_name", "incident_type", "message",
                     "longitude", "latitude"),
                    since=observed_until - MAP_INCIDENT_WINDOW, until=observed_until,
                ).subquery()
                incident_conditions = [
                    incident_rows.c.latitude.between(-90, 90),
                    incident_rows.c.longitude.between(-180, 180),
                    incident_rows.c.longitude >= min_longitude,
                    incident_rows.c.longitude <= max_longitude,
                    incident_rows.c.latitude >= min_latitude,
                    incident_rows.c.latitude <= max_latitude,
                ]
                if selected_sources:
                    incident_conditions.append(incident_rows.c.source.in_(selected_sources))
                if query and query.strip():
                    incident_conditions.append(or_(*(
                        field.icontains(query.strip(), autoescape=True)
                        for field in (incident_rows.c.point_name, incident_rows.c.route_no, incident_rows.c.route_name, incident_rows.c.message)
                    )))
                cluster_queries.append(coordinate_cluster_select(
                    kind="highway_incident",
                    longitude=incident_rows.c.longitude,
                    latitude=incident_rows.c.latitude,
                    conditions=incident_conditions,
                    grid_size=grid_size,
                    from_clause=incident_rows,
                ))

            if cluster_queries:
                combined_clusters = cluster_queries[0] if len(cluster_queries) == 1 else union_all(*cluster_queries)
                rows = (await session.execute(combined_clusters)).all()
                for row in rows:
                    count = int(row.point_count)
                    kind_totals[row.kind] = kind_totals.get(row.kind, 0) + count
                    add_cluster(row.kind, (int(row.cell_x), int(row.cell_y)), count, float(row.longitude), float(row.latitude))

            # 공항 좌표는 krairport의 검증 번들에서 오므로 소수의 점만 같은 격자에 결합한다.
            if "airport" in requested_kinds:
                airports = (await session.scalars(select(Airport).order_by(Airport.code))).all()
                for airport in airports:
                    metadata = get_airport_or_none(airport.code)
                    coordinate = metadata.coordinate if metadata else None
                    if coordinate is None or (selected_sources and airport.source not in selected_sources):
                        continue
                    if query and query.strip().casefold() not in f"{airport.name_ko} {airport.name_en or ''} {airport.code}".casefold():
                        continue
                    if not (min_longitude <= coordinate.lon <= max_longitude and min_latitude <= coordinate.lat <= max_latitude):
                        continue
                    kind_totals["airport"] = kind_totals.get("airport", 0) + 1
                    add_cluster("airport", cluster_cell(coordinate.lon, coordinate.lat, grid_size), 1, coordinate.lon, coordinate.lat)

            for requested_kind in requested_kinds:
                kind_totals.setdefault(requested_kind, 0)
            cluster_items = [
                ForestPlaceMapCluster(
                    longitude=summary["longitude_sum"] / summary["count"],
                    latitude=summary["latitude_sum"] / summary["count"],
                    count=summary["count"],
                    kind_counts=summary["kind_counts"],
                )
                for summary in cluster_cells.values()
            ]
            cluster_items.sort(key=lambda item: (-item.count, item.longitude, item.latitude))
            total = sum(kind_totals.values())
            available_sources: set[str] = set()
            if include_sources:
                source_models = {
                    "fuel_station": FuelStation, "rail_station": RailStationReference,
                    "ferry_port": FerryPort, "bus_terminal": BusTerminalReference,
                    "airport": Airport, "rest_area": RestAreaReference,
                    "public_parking_lot": PublicParkingLot,
                    "highway_incident": HighwayIncidentSnapshot,
                }
                available_sources = await place_sources(session, requested_kinds, source_models)
            fuel_prices_stale = False
            fuel_prices_last_refreshed_at = None
            if "fuel_station" in requested_kinds:
                fuel_prices_stale, read_model = await fuel_read_model_freshness(session)
                fuel_prices_last_refreshed_at = (
                    serialize_utc(read_model.last_success_at) if read_model and read_model.last_success_at else None
                )
            result = ForestPlaceMapResponse(
                generated_at=now_utc(), kind=selected_kind, total=total, truncated=False,
                fuel_regions=fuel_regions, fuel_statistics=with_publication_status(fuel_statistics, fuel_prices_last_refreshed_at), clustered=True, kind_totals=kind_totals, clusters=cluster_items, items=[],
                available_sources=sorted(available_sources), fuel_prices_stale=fuel_prices_stale,
                fuel_prices_last_refreshed_at=fuel_prices_last_refreshed_at, **sigungu_fields,
            )
            return Response(content=result.model_dump_json(exclude=sigungu_exclude), media_type="application/json")

        prefetched = None
        if len(requested_kinds) > 1 and session.get_bind().dialect.name == "postgresql":
            prefetched = await read_place_plans(session, place_queries(
                requested_kinds, coordinate_conditions, include_unlocated,
                min_longitude is not None, read_at, per_kind_limit,
            ))

        async def count_places(kind_name, statement):
            return prefetched[kind_name][0] if prefetched is not None else int(await session.scalar(statement) or 0)

        async def rows_places(kind_name, statement, *, entities=False):
            if prefetched is not None:
                return prefetched[kind_name][1]
            result = await session.execute(statement)
            return result.scalars().all() if entities else result.all()

        if "fuel_station" in requested_kinds:
            conditions = coordinate_conditions(FuelStation)
            kind_totals["fuel_station"] = await count_places("fuel_station", select(func.count()).select_from(FuelStation).where(*conditions))
            total += kind_totals["fuel_station"]
            station_query = (
                select(
                    FuelStation.id, FuelStation.source, FuelStation.name,
                    FuelStation.longitude, FuelStation.latitude, FuelStation.address,
                    FuelStation.brand_name, FuelStation.brand_code, FuelStation.phone, FuelStation.is_self,
                    FuelStation.is_24h, FuelStation.has_carwash,
                    FuelStation.has_maintenance, FuelStation.has_cvs,
                    FuelStation.is_kpetro, FuelStation.is_electronic,
                    FuelStation.last_seen_at,
                ).where(*conditions)
                .order_by(FuelStation.last_seen_at.desc(), FuelStation.id.desc()).limit(per_kind_limit)
            )
            # 작은 단일 범위만 행 단위로 공유한다. 전국 대량 응답은 기존 DB 집계를 유지한다.
            single = requested_kinds == ("fuel_station",)
            shared = share_fuel and min(kind_totals["fuel_station"], per_kind_limit) <= 1000
            if single and not shared and session.get_bind().dialect.name == "postgresql":
                # PostgreSQL이 만든 항목 JSON의 검증은 아래에서 모든 SQL을 끝내고 연결을 반납한 뒤 한다.
                fuel_items_raw, validated_items_count = (await session.execute(
                    fuel_map_items_statement(station_query, read_at),
                )).one()
            else:
                stations = await fuel_rows(session, station_query) if shared else await rows_places("fuel_station", station_query)
                station_ids = [station.id for station in stations]
                latest: dict[int, list[Any]] = {}
                if station_ids:
                    version = await price_version(session, read_at, resolved_settings.release_sha, proof) if shared else None
                    rows = await effective_rows(session, station_ids, read_at, version)
                    # SQLAlchemy Row 필드 조회를 가격마다 반복하지 않고 한 번 풀어
                    # 현재 요청의 응답 투영을 만든다. 가격 조회·정렬·검증 경계는 유지한다.
                    for station_id, code, value, updated, observed, collected in rows:
                        latest.setdefault(station_id, []).append(dict(
                            product_code=code, price=value,
                            provider_updated_at=serialize_utc(updated) if updated else None,
                            observed_at=serialize_utc(observed), collected_at=serialize_utc(collected),
                        ))
                for station in stations:
                    prices = sorted(latest.get(station.id, []), key=lambda row: row["product_code"])
                    price = next((row for row in prices if row["product_code"] == "B027"), prices[0] if prices else None)
                    # 장소와 가격을 부모의 동일 중첩 validator에서 한 번만 구성한다.
                    items.append(dict(
                        id=station.id, kind="fuel_station", source=station.source, name=station.name,
                        longitude=station.longitude, latitude=station.latitude, subtitle=station.address,
                        brand_name=station.brand_name, brand_code=station.brand_code, latest_price=float(price["price"]) if price and price["price"] is not None else None,
                        price_product_code=price["product_code"] if price else None, address=station.address,
                        # 부모 모델의 C validator가 가격까지 한 번에 검증한다. 유종별 Python 모델 생성은 반복하지 않는다.
                        prices=prices,
                        phone=station.phone,
                        facilities=[label for field, label in FUEL_FACILITY_LABELS if getattr(station, field) is True],
                        is_kpetro=station.is_kpetro, is_electronic=station.is_electronic,
                        updated_at=serialize_utc(station.last_seen_at),
                    ))

                if shared and session.get_bind().dialect.name == "postgresql":
                    fuel_items_raw, validated_items_count = to_json(items).decode(), len(items)
                    items.clear()

        if "rail_station" in requested_kinds:
            conditions = coordinate_conditions(RailStationReference)
            kind_totals["rail_station"] = await count_places("rail_station", select(func.count()).select_from(RailStationReference).where(*conditions))
            total += kind_totals["rail_station"]
            rows = await rows_places("rail_station", select(RailStationReference).where(*conditions)
                .order_by(RailStationReference.last_seen_at.desc(), RailStationReference.id.desc()).limit(per_kind_limit), entities=True)
            for station in rows:
                items.append(dict(
                    id=station.id, kind="rail_station", source=station.source, name=station.station_name or "이름 없는 역",
                    longitude=station.longitude, latitude=station.latitude, subtitle=station.rail_operator_name,
                    line_names=[station.operating_line_name] if station.operating_line_name else [],
                    phone=station.station_phone_number, station_type=station.station_type,
                    facilities=list(parse_station_file_facilities(station.raw_item_json or {})),
                    address=station.road_address or station.lot_address, updated_at=serialize_utc(station.last_seen_at),
                ))
        if "ferry_port" in requested_kinds:
            conditions = coordinate_conditions(FerryPort)
            if not include_unlocated or min_longitude is not None:
                conditions.append(or_(FerryPort.location_source.is_(None), FerryPort.location_source != "data_go_kr_port_guideline"))
            kind_totals["ferry_port"] = await count_places("ferry_port", select(func.count()).select_from(FerryPort).where(*conditions))
            total += kind_totals["ferry_port"]
            rows = await rows_places("ferry_port", select(FerryPort).where(*conditions)
                .order_by(FerryPort.last_seen_at.desc(), FerryPort.id.desc()).limit(per_kind_limit), entities=True)
            for port in rows:
                items.append(dict(
                    id=port.id, kind="ferry_port", source=port.source, name=port.port_name or port.port_id,
                    provider_id=port.port_id,
                    longitude=None if port.location_source == "data_go_kr_port_guideline" else port.longitude,
                    latitude=None if port.location_source == "data_go_kr_port_guideline" else port.latitude,
                    subtitle=("관리자가 검증한 위치" if port.location_source == "admin_manual"
                              else "공식 기항지 위치" if port.location_source == "komsa_port_call"
                              else "지도 시설 위치 · 승선 장소 확인 필요" if port.location_source in ("vworld_place", "kakao_place")
                              else "위치 확인 필요"),
                    updated_at=serialize_utc(port.last_seen_at), location_source=port.location_source,
                    manual_location_revision=((port.raw_item_json or {}).get("_manual_location") or {}).get("revision") if port.location_source == "admin_manual" else None,
                    location_point_count=port.location_point_count,
                ))
        if "public_parking_lot" in requested_kinds:
            conditions = coordinate_conditions(PublicParkingLot)
            count = await count_places("public_parking_lot", select(func.count()).select_from(PublicParkingLot).where(*conditions))
            kind_totals["public_parking_lot"] = count
            total += count
            rows = await rows_places("public_parking_lot", select(
                PublicParkingLot.id, PublicParkingLot.source, PublicParkingLot.provider_id,
                PublicParkingLot.name, PublicParkingLot.longitude, PublicParkingLot.latitude,
                PublicParkingLot.road_address, PublicParkingLot.land_address, PublicParkingLot.phone,
                PublicParkingLot.capacity, PublicParkingLot.fee_info, PublicParkingLot.last_seen_at,
            ).where(*conditions).order_by(PublicParkingLot.id).limit(per_kind_limit))
            for row in rows:
                items.append(dict(
                    id=row.id, kind="public_parking_lot", source=row.source, provider_id=row.provider_id,
                    name=row.name, longitude=row.longitude, latitude=row.latitude,
                    subtitle=row.road_address or row.land_address, address=row.road_address or row.land_address,
                    phone=row.phone, parking_capacity=row.capacity, parking_fee_info=row.fee_info,
                    updated_at=serialize_utc(row.last_seen_at),
                ))
        if "rest_area" in requested_kinds:
            conditions = coordinate_conditions(RestAreaReference)
            kind_totals["rest_area"] = await count_places("rest_area", select(func.count()).select_from(RestAreaReference).where(*conditions))
            total += kind_totals["rest_area"]
            rows = await rows_places("rest_area", select(RestAreaReference).where(*conditions).order_by(RestAreaReference.name, RestAreaReference.id).limit(per_kind_limit), entities=True)
            for row in rows:
                items.append(dict(id=row.id, kind="rest_area", source=row.source, name=row.name,
                    longitude=row.longitude, latitude=row.latitude, subtitle=row.direction,
                    opening_hours=rest_area_hours(row.raw_item_json),
                    line_names=[row.route_name] if row.route_name else [], phone=row.phone_number,
                    facilities=[label for field, label in (("has_gas_station", "주유소"), ("has_lpg_station", "LPG 충전"), ("has_ev_charger", "전기차 충전")) if getattr(row, field) is True],
                    updated_at=serialize_utc(row.last_seen_at)))
        if "highway_incident" in requested_kinds:
            observed_until = read_at
            latest_incidents = current_incidents(
                ("id", "source", "identity_key", "point_name", "incident_type", "longitude", "latitude", "route_no",
                 "route_name", "process_status", "direction", "message", "collected_at", "observed_at"),
                since=observed_until - MAP_INCIDENT_WINDOW, until=observed_until,
            ).where(*coordinate_conditions(HighwayIncidentSnapshot))
            kind_totals["highway_incident"] = await count_places("highway_incident", select(func.count()).select_from(latest_incidents.subquery()))
            total += kind_totals["highway_incident"]
            rows = await rows_places("highway_incident", latest_incidents.order_by(HighwayIncidentSnapshot.observed_at.desc(), HighwayIncidentSnapshot.id.desc()).limit(per_kind_limit))
            for row in rows:
                route = " · ".join(value for value in [row.route_no, row.route_name] if value)
                items.append(dict(
                    id=row.id, kind="highway_incident", source=row.source, provider_id=row.identity_key,
                    name=row.point_name or row.incident_type or "도로 돌발", longitude=row.longitude, latitude=row.latitude,
                    line_names=[route] if route else [],
                    subtitle=" · ".join(value for value in [row.incident_type, row.process_status, row.direction] if value),
                    address=row.message, updated_at=serialize_utc(row.collected_at),
                ))
        if "bus_terminal" in requested_kinds:
            conditions = coordinate_conditions(BusTerminalReference)
            kind_totals["bus_terminal"] = await count_places("bus_terminal", select(func.count()).select_from(BusTerminalReference).where(*conditions))
            total += kind_totals["bus_terminal"]
            rows = await rows_places("bus_terminal", select(BusTerminalReference).where(*conditions)
                .order_by(BusTerminalReference.last_seen_at.desc(), BusTerminalReference.id.desc())
                .limit(per_kind_limit), entities=True)
            for terminal in rows:
                items.append(dict(
                    id=terminal.id, kind="bus_terminal", source=terminal.source,
                    provider_id=terminal.terminal_id, name=terminal.terminal_name or terminal.terminal_id,
                    city_name=terminal.city_name,
                    longitude=terminal.longitude, latitude=terminal.latitude,
                    subtitle=("고속버스" if terminal.service_type == "express" else "시외버스") +
                        (f" · {terminal.city_name}" if terminal.city_name else ""),
                    location_source=terminal.location_source, updated_at=serialize_utc(terminal.last_seen_at),
                    manual_location_revision=((terminal.raw_item_json or {}).get("_manual_location") or {}).get("revision") if terminal.location_source == "admin_manual" else None,
                ))
        if "airport" in requested_kinds:
            airports = await projected_rows(session, select(
                Airport.id, Airport.code, Airport.source, Airport.name_ko, Airport.name_en, Airport.updated_at,
            ).order_by(Airport.code), Airport, "airports", ("name_ko", "name_en"))
            airport_items = []
            for airport in airports:
                metadata = get_airport_or_none(airport.code)
                coordinate = metadata.coordinate if metadata else None
                if selected_sources and airport.source not in selected_sources:
                    continue
                if query and query.strip().casefold() not in f"{airport.name_ko} {airport.name_en or ''} {airport.code}".casefold():
                    continue
                if coordinate is None and (not include_unlocated or min_longitude is not None):
                    continue
                if min_longitude is not None and coordinate and not (min_longitude <= coordinate.lon <= max_longitude and min_latitude <= coordinate.lat <= max_latitude):
                    continue
                airport_items.append(dict(id=airport.id, kind="airport", source=airport.source,
                    provider_id=airport.code, name=airport.name_ko, longitude=coordinate.lon if coordinate else None,
                    latitude=coordinate.lat if coordinate else None, subtitle=airport.name_en,
                    location_source=metadata.source if metadata else None, updated_at=serialize_utc(airport.updated_at)))
            kind_totals["airport"] = len(airport_items)
            total += kind_totals["airport"]
            items.extend(airport_items[:per_kind_limit])
        visible_items = items[:limit]
        source_models = {"fuel_station": FuelStation, "rail_station": RailStationReference, "ferry_port": FerryPort, "bus_terminal": BusTerminalReference, "airport": Airport, "rest_area": RestAreaReference, "highway_incident": HighwayIncidentSnapshot, "public_parking_lot": PublicParkingLot}
        available_sources: set[str] = set()
        if include_sources:
            available_sources = await place_sources(session, requested_kinds, source_models)
        fuel_prices_stale = False
        fuel_prices_last_refreshed_at = None
        if "fuel_station" in requested_kinds:
            fuel_prices_stale, read_model = await fuel_read_model_freshness(session, at=read_at)
            fuel_prices_last_refreshed_at = (
                serialize_utc(read_model.last_success_at) if read_model and read_model.last_success_at else None
            )
        if fuel_items_raw is not None or prefetched is not None:
            # 모든 SQL이 끝났다. limiter 대기와 thread 검증 동안 풀 연결·transaction을 쥐지 않게 먼저
            # 반납한다(MUI-02). close는 읽은 객체를 만료시키지 않으며 이후 DB를 다시 읽지 않는다.
            await session.close()
            # 연결이 끊기거나 시한이 지나 취소돼도 검증 thread는 끝까지 돈다. limiter 토큰은 thread가 끝날 때
            # 반납해 끊김이 잦아도 동시 검증 수가 limiter 안에 머문다(run_in_thread_holding).
            limiter = request.app.state.fuel_map_limiter
            if fuel_items_raw is not None:
                validated_items_json, validated_count = await run_in_thread_holding(
                    limiter, validated_fuel_map_items, fuel_items_raw,
                )
                if validated_count != validated_items_count:
                    raise RuntimeError("유가 지도 JSON 항목 수가 조회 결과와 다릅니다.")
            else:
                # 현재 DB 행 전체로 만든 입력만 재사용한다. TTL 없이 가격·위치·원문 투영의
                # 변경을 즉시 검증하며, 매 요청 바뀌는 metadata는 캐시에 넣지 않는다.
                validated_items_json, validated_items_count = await run_in_thread_holding(
                    limiter, validated_place_map_items, to_json(visible_items),
                )
                if validated_items_count != len(visible_items):
                    raise RuntimeError("장소 지도 JSON 항목 수가 조회 결과와 다릅니다.")
        result = ForestPlaceMapResponse(
            generated_at=now_utc(), kind=selected_kind, total=total,
            fuel_statistics=with_publication_status(fuel_statistics, fuel_prices_last_refreshed_at), truncated=total > (validated_items_count if validated_items_json is not None else len(visible_items)), kind_totals=kind_totals,
            items=[] if validated_items_json is not None else visible_items, available_sources=sorted(available_sources),
            fuel_prices_stale=fuel_prices_stale, fuel_prices_last_refreshed_at=fuel_prices_last_refreshed_at,
            **sigungu_fields,
        )
        if validated_items_json is not None:
            # 항목은 같은 DTO의 완료 검증을 원문 바이트 일치 때만 재사용한다.
            # 총수/신선도/통계 metadata는 매 요청 현재 DB 상태로 따로 검증한다.
            metadata_json = result.model_dump_json(exclude={"items", "generated_at", *sigungu_exclude}).encode("utf-8")
            body = metadata_json[:-1] + b',"items":' + validated_items_json + b"}"
        else:
            body = result.model_dump_json(exclude={"generated_at", *sigungu_exclude}).encode("utf-8")
        if page_key is not None:
            place_map_cache.put(page_key, body, read_at, page_boundary,
                                fuel_prices_last_refreshed_at, fuel_prices_stale)
        return Response(content=place_map_cache.response_bytes(body, result.generated_at),
                        media_type="application/json", headers=applied_limit_headers)

    @router.get("/forest/rail/departures", response_model=RailDepartureSummaryResponse)
    async def forest_rail_departures(
        place_ids: str = Query(min_length=1, max_length=3300),
        allow_holiday_fallback: bool = Query(default=False, description=HOLIDAY_FALLBACK_DESCRIPTION),
        session: AsyncSession = Depends(get_db),
    ) -> RailDepartureSummaryResponse:
        """지도 표시 역의 다음 예정만 한 번에 읽는다. 전체 시간표·외부 요청은 없다."""
        parts = place_ids.split(",")
        if not 1 <= len(parts) <= 300 or any(not value.isascii() or not value.isdecimal() or len(value) > 10 for value in parts):
            raise HTTPException(status_code=422, detail="지도 역은 1~300곳을 선택해 주세요.")
        ids = list(dict.fromkeys(int(value) for value in parts))
        if any(not 1 <= value <= 2147483647 for value in ids):
            raise HTTPException(status_code=422, detail="유효한 역 식별자를 선택해 주세요.")
        places = (await session.scalars(select(RailStationReference).where(RailStationReference.id.in_(ids)))).all()
        if len(places) != len(ids):
            raise HTTPException(status_code=404, detail="저장되지 않은 역이 포함되어 있습니다.")
        result = await stored_rail_timetables(
            session, list(places), None, summary_only=True, allow_holiday_fallback=allow_holiday_fallback,
        )
        return RailDepartureSummaryResponse.model_validate(result.model_dump())

    @router.get("/forest/rail/stations", response_model=MetroStationCatalog)
    async def forest_metro_stations(session: AsyncSession = Depends(get_db)) -> MetroStationCatalog:
        """공식 코드·역명을 그대로 읽는다. 위치 파일 연결은 지도 좌표의 보조 정보일 뿐이다."""
        return await metro_station_catalog(session)

    @router.get("/forest/rail/stations/{code_id}/timetable", response_model=RailTimetableResponse)
    async def forest_coded_rail_timetable(
        code_id: int = ApiPath(ge=1, le=2147483647),
        day_code: Literal["7", "8", "9"] | None = None,
        allow_holiday_fallback: bool = Query(default=False, description=HOLIDAY_FALLBACK_DESCRIPTION),
        session: AsyncSession = Depends(get_db),
    ) -> RailTimetableResponse:
        code = await session.scalar(select(KricStationCode).where(
            KricStationCode.id == code_id, KricStationCode.active.is_(True),
        ))
        if code is None:
            raise HTTPException(status_code=404, detail="저장된 공식 역 코드가 없습니다.")
        return await stored_rail_timetables(
            session, [], day_code, station_codes=[code], allow_holiday_fallback=allow_holiday_fallback,
        )

    @router.get("/forest/rail/timetables", response_model=RailTimetableResponse)
    async def forest_rail_timetables(
        place_ids: str = Query(min_length=1, max_length=100),
        day_code: Literal["7", "8", "9"] | None = None,
        allow_holiday_fallback: bool = Query(default=False, description=HOLIDAY_FALLBACK_DESCRIPTION),
        session: AsyncSession = Depends(get_db),
    ) -> RailTimetableResponse:
        parts = place_ids.split(",")
        if not 1 <= len(parts) <= 5 or any(not value.isascii() or not value.isdecimal() or len(value) > 10 for value in parts):
            raise HTTPException(status_code=422, detail="역은 1~5곳을 선택해 주세요.")
        ids = list(dict.fromkeys(int(value) for value in parts))
        if any(not 1 <= value <= 2147483647 for value in ids):
            raise HTTPException(status_code=422, detail="유효한 역 식별자를 선택해 주세요.")
        places = (await session.scalars(select(RailStationReference).where(RailStationReference.id.in_(ids)))).all()
        if len(places) != len(ids):
            raise HTTPException(status_code=404, detail="저장되지 않은 역이 포함되어 있습니다.")
        return await stored_rail_timetables(
            session, list(places), day_code, allow_holiday_fallback=allow_holiday_fallback,
        )

    @router.get("/forest/ports/timetables", response_model=FerryStoredTimetableResponse)
    async def forest_stored_port_timetables(
        request: Request,
        port_ids: str = Query(min_length=1, max_length=700),
        service_date: date = Query(default_factory=lambda: to_seoul(now_utc()).date(), alias="date"),
        session: AsyncSession = Depends(get_db),
    ) -> FerryStoredTimetableResponse:
        """비교 검색은 저장 데이터만 읽는다. 미수집과 제공기관의 빈 시간표를 구분한다."""
        ids = list(dict.fromkeys(value.strip() for value in port_ids.split(",") if value.strip()))
        if not ids or len(ids) > 5 or any(len(value) > 120 for value in ids):
            raise HTTPException(status_code=422, detail="출발 항구는 1~5곳을 선택해 주세요.")
        today = to_seoul(now_utc()).date()
        if not today <= service_date < today + timedelta(days=request.app.state.settings.ferry_timetable_storage_days):
            raise HTTPException(status_code=422, detail="오늘부터 10일 보관 범위의 운항일을 선택해 주세요.")
        ports = (await session.scalars(select(FerryPort).where(FerryPort.port_id.in_(ids)))).all()
        if set(ids) - {port.port_id for port in ports}:
            raise HTTPException(status_code=404, detail="저장되지 않은 항구가 포함되어 있습니다.")
        port_names = {(port.source, port.port_id): port.port_name for port in ports}
        rows = (await session.scalars(select(FerryTimetableSnapshot).join(FerryPort,
            (FerryPort.port_id == FerryTimetableSnapshot.departure_port_id) & (FerryPort.source == FerryTimetableSnapshot.source))
            .where(FerryPort.port_id.in_(ids), FerryTimetableSnapshot.service_date == service_date))).all()
        return FerryStoredTimetableResponse(service_date=service_date,
            items=[FerryOperationResponse(port_id=row.departure_port_id, service_date=row.service_date,
                port_name=port_names[(row.source, row.departure_port_id)],
                fetched_at=serialize_utc(row.collected_at), items=[FerryOperationItem.model_validate(item) for item in row.items_json]) for row in rows],
            missing_port_ids=[port_id for port_id in ids if port_id not in {row.departure_port_id for row in rows}])

    @router.get("/forest/ports/{port_id}/timetable", response_model=FerryOperationResponse)
    async def forest_port_timetable(
        request: Request,
        port_id: str,
        service_date: date = Query(default_factory=lambda: to_seoul(now_utc()).date(), alias="date"),
        session: AsyncSession = Depends(get_db),
    ) -> FerryOperationResponse:
        """저장된 운항일 스냅샷을 반환하고, 누락된 경우만 provider에서 채운다."""
        settings: Settings = request.app.state.settings
        today = to_seoul(now_utc()).date()
        last_stored_date = today + timedelta(days=settings.ferry_timetable_storage_days - 1)
        if service_date < today or service_date > last_stored_date:
            raise HTTPException(
                status_code=422,
                detail=f"운항일은 오늘부터 {settings.ferry_timetable_storage_days}일 보관 범위 안에서만 조회할 수 있습니다.",
            )
        port = await session.scalar(select(FerryPort).where(FerryPort.port_id == port_id))
        if port is None:
            raise HTTPException(status_code=404, detail="저장된 항구를 찾을 수 없습니다.")
        snapshot = await session.scalar(
            select(FerryTimetableSnapshot).where(
                FerryTimetableSnapshot.source == port.source,
                FerryTimetableSnapshot.departure_port_id == port_id,
                FerryTimetableSnapshot.service_date == service_date,
            )
        )
        def snapshot_response(row: FerryTimetableSnapshot) -> FerryOperationResponse:
            collected_at = (
                row.collected_at.replace(tzinfo=UTC)
                if row.collected_at.tzinfo is None
                else row.collected_at
            )
            return FerryOperationResponse(
                port_id=port_id,
                port_name=port.port_name,
                service_date=service_date,
                fetched_at=collected_at,
                items=[FerryOperationItem.model_validate(item) for item in row.items_json],
            )
        if snapshot is not None:
            return snapshot_response(snapshot)
        if not settings.data_go_kr_service_key:
            raise HTTPException(status_code=503, detail="저장된 운항시간표가 없고 여객선 provider도 설정되지 않았습니다.")
        cache_key = (port_id, service_date)
        timetable_cache = request.app.state.ferry_timetable_cache

        def cached_response() -> FerryOperationResponse | None:
            checked_at = now_utc()
            expires_after = timedelta(seconds=settings.ferry_timetable_cache_seconds)
            for stale_key, (cached_at, _response) in list(timetable_cache.items()):
                if checked_at - cached_at >= expires_after:
                    timetable_cache.pop(stale_key, None)
            cached = timetable_cache.get(cache_key)
            if cached is None:
                return None
            timetable_cache.move_to_end(cache_key)
            return cached[1]

        cached = cached_response()
        if cached is not None:
            return cached
        rate_limited_until: datetime | None = request.app.state.ferry_timetable_rate_limited_until
        if rate_limited_until is not None and now_utc() < rate_limited_until:
            retry_after_seconds = max(1, int((rate_limited_until - now_utc()).total_seconds()))
            raise HTTPException(
                status_code=429,
                detail="여객선 실시간 provider의 호출 제한이 아직 해제되지 않았습니다.",
                headers={"Retry-After": str(retry_after_seconds)},
            )
        async with request.app.state.ferry_timetable_lock:
            cached = cached_response()
            if cached is not None:
                return cached
            rate_limited_until = request.app.state.ferry_timetable_rate_limited_until
            if rate_limited_until is not None and now_utc() < rate_limited_until:
                retry_after_seconds = max(1, int((rate_limited_until - now_utc()).total_seconds()))
                raise HTTPException(
                    status_code=429,
                    detail="여객선 실시간 provider의 호출 제한이 아직 해제되지 않았습니다.",
                    headers={"Retry-After": str(retry_after_seconds)},
                )
            last_provider_call_at: datetime | None = request.app.state.ferry_timetable_last_provider_call_at
            if last_provider_call_at is not None:
                next_allowed_at = last_provider_call_at + timedelta(seconds=settings.ferry_timetable_min_interval_seconds)
                if now_utc() < next_allowed_at:
                    retry_after_seconds = max(1, int((next_allowed_at - now_utc()).total_seconds()))
                    raise HTTPException(
                        status_code=429,
                        detail="여객선 실시간 provider 보호 간격이 적용 중입니다.",
                        headers={"Retry-After": str(retry_after_seconds)},
                    )
            request.app.state.ferry_timetable_last_provider_call_at = now_utc()
            try:
                async with DataGoKrMaritimeClient(settings.data_go_kr_service_key, timeout=settings.api_timeout_seconds) as maritime:
                    operations = await maritime.get_domestic_ship_operations(departure_port_id=port_id, departure_date=service_date)
            except KricRateLimitError as exc:
                blocked_until = now_utc() + timedelta(seconds=settings.upstream_rate_limit_backoff_seconds)
                request.app.state.ferry_timetable_rate_limited_until = blocked_until
                retry_after_seconds = max(1, int((blocked_until - now_utc()).total_seconds()))
                raise HTTPException(
                    status_code=429,
                    detail="여객선 실시간 provider의 호출 제한에 도달했습니다.",
                    headers={"Retry-After": str(retry_after_seconds)},
                ) from exc
            response = FerryOperationResponse(
                port_id=port_id, service_date=service_date, fetched_at=now_utc(),
                port_name=port.port_name,
                items=[FerryOperationItem(vessel_name=item.vessel_name, departure_port_name=item.departure_port_name, arrival_port_name=item.arrival_port_name, departure_planned_time=item.departure_planned_time, arrival_planned_time=item.arrival_planned_time, fare=item.fare) for item in operations],
            )
            try:
                session.add(
                    FerryTimetableSnapshot(
                        source=port.source,
                        departure_port_id=port_id,
                        service_date=service_date,
                        collected_at=response.fetched_at,
                        items_json=[item.model_dump(mode="json") for item in response.items],
                    )
                )
                await session.commit()
            except IntegrityError:
                await session.rollback()
                persisted = await session.scalar(
                    select(FerryTimetableSnapshot).where(
                        FerryTimetableSnapshot.source == port.source,
                        FerryTimetableSnapshot.departure_port_id == port_id,
                        FerryTimetableSnapshot.service_date == service_date,
                    )
                )
                if persisted is None:
                    raise
                return snapshot_response(persisted)
            timetable_cache[cache_key] = (now_utc(), response)
            timetable_cache.move_to_end(cache_key)
            while len(timetable_cache) > settings.ferry_timetable_cache_max_entries:
                timetable_cache.popitem(last=False)
            return response

    @router.get("/forest/bus/terminals", response_model=BusTerminalResponse)
    async def forest_bus_terminals(
        service_type: Literal["express", "intercity"] = Query(alias="service_type"),
        query: str | None = Query(default=None, max_length=100),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=1000),
        session: AsyncSession = Depends(get_db),
    ) -> BusTerminalResponse:
        """저장된 TAGO 터미널을 조회한다. 시간표 provider를 호출하지 않는다."""
        conditions = [
            BusTerminalReference.source == "data_go_kr_tago",
            BusTerminalReference.service_type == service_type,
        ]
        normalized_query = query.strip() if query else None
        if normalized_query:
            pattern = f"%{normalized_query}%"
            conditions.append(
                or_(
                    BusTerminalReference.terminal_name.ilike(pattern),
                    BusTerminalReference.city_name.ilike(pattern),
                    BusTerminalReference.terminal_id.ilike(pattern),
                )
            )
        total = int(
            await session.scalar(select(func.count()).select_from(BusTerminalReference).where(*conditions))
            or 0
        )
        rows = (
            await session.execute(
                select(BusTerminalReference)
                .where(*conditions)
                .order_by(BusTerminalReference.terminal_name.asc(), BusTerminalReference.id.asc())
                .offset(offset)
                .limit(limit)
            )
        ).scalars().all()
        next_offset = offset + len(rows) if total > offset + len(rows) else None
        return BusTerminalResponse(
            generated_at=now_utc(), service_type=service_type, query=normalized_query,
            offset=offset, limit=limit, total=total, next_offset=next_offset,
            items=[
                BusTerminalItem(
                    id=row.id, service_type=row.service_type, terminal_id=row.terminal_id,
                    terminal_name=row.terminal_name, city_name=row.city_name,
                    longitude=row.longitude, latitude=row.latitude, location_source=row.location_source,
                    updated_at=row.last_seen_at,
                )
                for row in rows
            ],
        )

    @router.get("/forest/bus/connections", response_model=BusConnectionsResponse)
    async def forest_bus_connections(
        service_type: Literal["express", "intercity"], terminal_id: str = Query(min_length=1, max_length=120),
        direction: Literal["departure", "arrival"] = "departure",
        service_date: date = Query(default_factory=lambda: to_seoul(now_utc()).date(), alias="date"),
        session: AsyncSession = Depends(get_db),
    ) -> BusConnectionsResponse:
        # TAGO 시간표의 양 끝이 확인된 정상 저장본만 연결 근거로 사용한다. 미조회 노선을
        # 미운행으로 판정하지 않으며 전국 완전한 노선 카탈로그라고 표시하지 않는다.
        anchor = BusTimetableSnapshot.departure_terminal_id if direction == "departure" else BusTimetableSnapshot.arrival_terminal_id
        rows = (await session.scalars(select(BusTimetableSnapshot).where(
            BusTimetableSnapshot.service_type == service_type, BusTimetableSnapshot.service_date == service_date,
            anchor == terminal_id,
        ).order_by(BusTimetableSnapshot.fetched_at.desc()).limit(2001))).all()
        connected = {row.arrival_terminal_id if direction == "departure" else row.departure_terminal_id
            for row in rows[:2000] if BusTimetableResponse.model_validate(row.response_json).items}
        terminals = (await session.scalars(select(BusTerminalReference).where(
            BusTerminalReference.source == "data_go_kr_tago", BusTerminalReference.service_type == service_type,
            BusTerminalReference.terminal_id.in_(connected),
        ).order_by(BusTerminalReference.terminal_name, BusTerminalReference.terminal_id))).all()
        return BusConnectionsResponse(service_type=service_type, terminal_id=terminal_id, direction=direction,
            service_date=service_date, truncated=len(rows) > 2000, items=[BusTerminalItem(
                id=row.id, service_type=row.service_type, terminal_id=row.terminal_id, terminal_name=row.terminal_name,
                city_name=row.city_name, longitude=row.longitude, latitude=row.latitude, location_source=row.location_source,
                updated_at=row.last_seen_at,
            ) for row in terminals])

    @router.get("/forest/bus/timetable", response_model=BusTimetableResponse)
    async def forest_bus_timetable(
        request: Request,
        service_type: Literal["express", "intercity"] = Query(alias="service_type"),
        departure_terminal_id: str = Query(min_length=1, max_length=120),
        arrival_terminal_id: str = Query(min_length=1, max_length=120),
        service_date: date = Query(default_factory=lambda: to_seoul(now_utc()).date(), alias="date"),
        bus_grade_id: str | None = Query(default=None, max_length=40),
        stored_only: bool = Query(default=False, description="저장본만 조회하고 제공기관을 호출하지 않음"),
        session: AsyncSession = Depends(get_db),
    ) -> BusTimetableResponse:
        """정상 응답을 DB에 저장하고 호출 보호 중에도 저장본을 제공한다."""
        settings: Settings = request.app.state.settings
        if departure_terminal_id == arrival_terminal_id:
            raise HTTPException(status_code=422, detail="출발과 도착 터미널은 달라야 합니다.")
        today = to_seoul(now_utc()).date()
        if service_type == "intercity" and service_date != today:
            raise HTTPException(status_code=422, detail="시외버스 시간표는 오늘(Asia/Seoul)만 제공합니다.")
        if bus_grade_id is not None and not bus_grade_id.strip():
            raise HTTPException(status_code=422, detail="버스 등급을 비워서 전달하지 마세요. 전체 등급은 조건을 생략해 주세요.")
        terminals = (
            await session.execute(
                select(BusTerminalReference.terminal_id).where(
                    BusTerminalReference.source == "data_go_kr_tago",
                    BusTerminalReference.service_type == service_type,
                    BusTerminalReference.terminal_id.in_([departure_terminal_id, arrival_terminal_id]),
                )
            )
        ).scalars().all()
        if {departure_terminal_id, arrival_terminal_id} - set(terminals):
            raise HTTPException(status_code=404, detail="저장된 해당 유형의 버스 터미널을 찾을 수 없습니다.")
        if service_type == "intercity" and bus_grade_id is not None:
            raise HTTPException(status_code=422, detail="시외버스 시간표는 등급 필터를 지원하지 않습니다.")
        cache_key = (service_type, departure_terminal_id, arrival_terminal_id, service_date, bus_grade_id)
        saved = await stored_bus_timetable(session, cache_key)
        await session.rollback()  # provider/lock 대기 동안 DB 연결을 붙잡지 않는다.
        if saved is not None:
            saved = saved.model_copy(update={"stored": True, "stale": now_utc() - saved.fetched_at >= timedelta(seconds=settings.bus_timetable_cache_seconds)})
            if stored_only or not saved.stale:
                return saved.model_copy(update={"refresh_status": "stored_only" if stored_only else None})
        if stored_only:
            raise HTTPException(status_code=404, detail="이 노선·운행일의 시간표가 아직 저장되지 않았습니다. 운행편이 없다는 뜻은 아닙니다.")
        if not settings.data_go_kr_service_key:
            if saved is not None:
                return saved.model_copy(update={"refresh_status": "not_configured"})
            raise HTTPException(status_code=503, detail="TAGO 버스 provider가 설정되지 않았습니다.")
        timetable_cache = request.app.state.bus_timetable_cache

        def cached_response() -> BusTimetableResponse | None:
            checked_at = now_utc()
            expires_after = timedelta(seconds=settings.bus_timetable_cache_seconds)
            for stale_key, (cached_at, _response) in list(timetable_cache.items()):
                if checked_at - cached_at >= expires_after:
                    timetable_cache.pop(stale_key, None)
            cached = timetable_cache.get(cache_key)
            if cached is None:
                return None
            timetable_cache.move_to_end(cache_key)
            return cached[1]

        cached = cached_response()
        if cached is not None:
            return cached
        rate_limited_until: datetime | None = request.app.state.bus_timetable_rate_limited_until
        if rate_limited_until is not None and now_utc() < rate_limited_until:
            if saved is not None:
                return saved.model_copy(update={"refresh_status": "rate_limited"})
            retry_after_seconds = max(1, int((rate_limited_until - now_utc()).total_seconds()))
            raise HTTPException(
                status_code=429,
                detail="TAGO 시간표 provider의 호출 제한이 아직 해제되지 않았습니다.",
                headers={"Retry-After": str(retry_after_seconds)},
            )
        async with request.app.state.bus_timetable_lock:
            cached = cached_response()
            if cached is not None:
                return cached
            rate_limited_until = request.app.state.bus_timetable_rate_limited_until
            if rate_limited_until is not None and now_utc() < rate_limited_until:
                if saved is not None:
                    return saved.model_copy(update={"refresh_status": "rate_limited"})
                retry_after_seconds = max(1, int((rate_limited_until - now_utc()).total_seconds()))
                raise HTTPException(
                    status_code=429,
                    detail="TAGO 시간표 provider의 호출 제한이 아직 해제되지 않았습니다.",
                    headers={"Retry-After": str(retry_after_seconds)},
                )
            last_call: datetime | None = request.app.state.bus_timetable_last_provider_call_at
            if last_call is not None:
                remaining = settings.bus_timetable_min_interval_seconds - (now_utc() - last_call).total_seconds()
                if remaining > 0:
                    if saved is not None:
                        return saved.model_copy(update={"refresh_status": "rate_limited"})
                    raise HTTPException(
                        status_code=429,
                        detail="TAGO 시간표 provider 보호 간격이 적용 중입니다.",
                        headers={"Retry-After": str(max(1, int(remaining)))},
                    )
            request.app.state.bus_timetable_last_provider_call_at = now_utc()
            try:
                async with DataGoKrClient(api_key=settings.data_go_kr_service_key, timeout=settings.api_timeout_seconds) as client:
                    provider = client.express_bus if service_type == "express" else client.intercity_bus
                    page = await provider.timetable_list(
                        departure_terminal_id=departure_terminal_id,
                        arrival_terminal_id=arrival_terminal_id,
                        departure_date=service_date,
                        bus_grade_id=bus_grade_id,
                        num_of_rows=100,
                    )
            except ApiErrorResponse as exc:
                if exc.code == "22":
                    blocked_until = now_utc() + timedelta(seconds=settings.upstream_rate_limit_backoff_seconds)
                    request.app.state.bus_timetable_rate_limited_until = blocked_until
                    if saved is not None:
                        return saved.model_copy(update={"refresh_status": "rate_limited"})
                    retry_after_seconds = max(1, int((blocked_until - now_utc()).total_seconds()))
                    raise HTTPException(
                        status_code=429,
                        detail="TAGO 시간표 provider의 호출 제한에 도달했습니다.",
                        headers={"Retry-After": str(retry_after_seconds)},
                    ) from exc
                logger.warning("TAGO timetable provider returned API error: %s", exc.code)
                if saved is not None:
                    return saved.model_copy(update={"refresh_status": "upstream_error"})
                raise HTTPException(status_code=502, detail="TAGO 시간표 provider 조회에 실패했습니다.") from exc
            except Exception as exc:
                # 요청 검증은 provider 호출 전에 끝난다. JSON/인코딩/모델 오류를
                # ValueError라는 이유로 사용자 오류(422)로 오인하지 않는다.
                # 형식 변경(`*SchemaDriftError`)만 사라진 필드를 알 수 있게 메시지까지, 그 밖은 이름만. 실패는 캐시하지 않는다.
                logger.warning("TAGO timetable provider failed: %s", run_error_message(exc, secrets=provider_secrets(settings)))
                if saved is not None:
                    return saved.model_copy(update={"refresh_status": "upstream_error"})
                raise HTTPException(status_code=502, detail="TAGO 시간표 provider 조회에 실패했습니다.") from None
            response = BusTimetableResponse(
                service_type=service_type, departure_terminal_id=departure_terminal_id,
                arrival_terminal_id=arrival_terminal_id, service_date=service_date, fetched_at=now_utc(),
                stored=True,
                total=getattr(page, "total_count", None),
                truncated=(getattr(page, "total_count", None) or 0) > len(page.items) or (getattr(page, "total_count", None) is None and len(page.items) >= 100),
                items=[
                    BusTimetableItem(
                        route_id=item.route_id, departure_terminal_name=item.dep_place_name,
                        arrival_terminal_name=item.arr_place_name,
                        departure_planned_time=item.dep_planned_time,
                        arrival_planned_time=item.arr_planned_time, grade_name=item.grade_name,
                        adult_fare=item.adult_charge,
                    )
                    for item in page.items
                ],
            )
            await save_bus_timetable(session, response, bus_grade_id)
            timetable_cache[cache_key] = (now_utc(), response)
            timetable_cache.move_to_end(cache_key)
            while len(timetable_cache) > settings.bus_timetable_cache_max_entries:
                timetable_cache.popitem(last=False)
            return response

    @router.get("/forest/providers", response_model=ProviderStatusResponse)
    async def forest_providers(request: Request, session: AsyncSession = Depends(get_db)) -> ProviderStatusResponse:
        return await provider_status(session, request.app.state.settings)

    @router.get("/forest/collector-status", response_model=ForestCollectorStatus)
    async def forest_collector_status(
        session: AsyncSession = Depends(get_db),
        service: ForestCollectionService = Depends(get_forest_collection_service),
    ) -> ForestCollectorStatus:
        status = await service.status(session)
        for key in ("last_fuel_success_at", "next_fuel_due_at"):
            if status[key] is not None:
                status[key] = serialize_utc(status[key])
        for item in status["sources"]:
            for key in ("last_started_at", "last_success_at", "next_due_at"):
                if item[key] is not None:
                    item[key] = serialize_utc(item[key])
            if item["last_error"] is not None:
                item["last_error"] = "collection_failed"
        for run in (*status["recent_runs"], *status["running_runs"]):
            for key in ("started_at", "finished_at"):
                if run[key] is not None:
                    run[key] = serialize_utc(run[key])
        if status["last_fuel_error"] is not None:
            status["last_fuel_error"] = "collection_failed"
        return ForestCollectorStatus(**status)

    @router.get("/forest/statistics", response_model=ForestStatisticsResponse)
    @cached_forest_statistics
    async def forest_statistics(
        request: Request,
        route_no: str | None = Query(default=None),
        days: int = Query(default=7, ge=1, le=90),
        session: AsyncSession = Depends(get_db),
    ) -> ForestStatisticsResponse:
        request_time = now_utc()
        cutoff = request_time - timedelta(days=days)
        normalized_route_no = route_no.strip() if route_no else None
        partials = request.app.state.forest_statistics_partials
        traffic_rows = await traffic_statistics_rows(
            session, partials, cutoff=cutoff, route_no=normalized_route_no, now=request_time,
        )
        incident_rows = await incident_statistics_rows(
            session, partials, cutoff=cutoff, route_no=normalized_route_no, now=request_time,
        )
        fuel_rows = await fuel_price_statistics_rows(session, partials, cutoff=cutoff)

        response = ForestStatisticsResponse(
            generated_at=now_utc(),
            days=days,
            route_no=normalized_route_no,
            traffic=[
                HighwayTrafficStatistics(
                    route_no=row.route_no,
                    direction=row.direction,
                    observations=int(row.observations),
                    average_speed=float(row.average_speed) if row.average_speed is not None else None,
                    minimum_speed=float(row.minimum_speed) if row.minimum_speed is not None else None,
                    maximum_speed=float(row.maximum_speed) if row.maximum_speed is not None else None,
                    average_free_flow_speed=(
                        float(row.average_free_flow_speed)
                        if row.average_free_flow_speed is not None
                        else None
                    ),
                    latest_observed_at=(
                        serialize_utc(row.latest_observed_at) if row.latest_observed_at else None
                    ),
                )
                for row in traffic_rows
            ],
            incidents=[
                HighwayIncidentStatistics(
                    route_no=row.route_no,
                    incidents=int(row.incidents),
                    latest_observed_at=(
                        serialize_utc(row.latest_observed_at) if row.latest_observed_at else None
                    ),
                )
                for row in incident_rows
            ],
            fuel_prices=[
                FuelPriceStatistics(
                    product_code=row.product_code,
                    stations=int(row.stations),
                    observations=int(row.observations),
                    average_price=float(row.average_price) if row.average_price is not None else None,
                    minimum_price=float(row.minimum_price) if row.minimum_price is not None else None,
                    maximum_price=float(row.maximum_price) if row.maximum_price is not None else None,
                    latest_observed_at=(
                        serialize_utc(row.latest_observed_at) if row.latest_observed_at else None
                    ),
                    latest_collected_at=(
                        serialize_utc(row.latest_collected_at) if row.latest_collected_at else None
                    ),
                )
                for row in fuel_rows
            ],
        )
        return response

    @router.get("/parking/current", response_model=ParkingCurrentResponse)
    async def parking_current(
        airport_code: str | None = Query(default=None),
        session: AsyncSession = Depends(get_db),
    ) -> ParkingCurrentResponse:
        airport_id: int | None = None
        if airport_code:
            airport_id = await session.scalar(select(Airport.id).where(Airport.code == airport_code.upper()))
            if airport_id is None:
                return ParkingCurrentResponse(generated_at=now_utc(), items=[])
        return ParkingCurrentResponse(generated_at=now_utc(), items=await latest_parking_statuses(session, airport_id))

    @router.get("/parking/outlook", response_model=ParkingOutlookResponse)
    async def parking_arrival_outlook(
        airport_code: str = Query(min_length=3, max_length=10),
        arrival_at: datetime | None = Query(default=None),
        days: int = Query(default=28, ge=7, le=60),
        session: AsyncSession = Depends(get_db),
    ) -> ParkingOutlookResponse:
        arrival = arrival_at or now_utc()
        if arrival.tzinfo is None or arrival.utcoffset() is None:
            raise HTTPException(status_code=422, detail="입차 예정 시각에 시간대를 포함해 주세요.")
        airport = await session.scalar(select(Airport).where(Airport.code == airport_code.upper()))
        if airport is None:
            raise HTTPException(status_code=404, detail="저장된 공항을 찾을 수 없습니다.")
        return await parking_outlook(session, airport, arrival, days)

    @router.get("/parking/history", response_model=ParkingHistoryResponse)
    async def parking_history(
        request: Request,
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        days: int = Query(default=3, ge=1, le=30),
        limit: int | None = Query(default=None, ge=1, le=1000),
        cursor: str | None = Query(default=None, max_length=200),
        session: AsyncSession = Depends(get_db),
    ) -> ParkingHistoryResponse:
        page_limit = limit or 1000
        request_time = now_utc()
        cutoff = request_time - timedelta(days=days)
        normalized_airport_code = airport_code.upper() if airport_code else None
        cursor_key: tuple[datetime, int] | None = None
        snapshot_max_id: int | None = None
        if cursor is not None:
            if limit is None:
                raise HTTPException(status_code=422, detail="커서 조회에는 limit이 필요합니다")
            try:
                decoded = base64.b64decode(cursor + "=" * (-len(cursor) % 4), altchars=b"-_", validate=True)
                value = json.loads(decoded)
                if (not isinstance(value, list) or len(value) != 8
                        or not isinstance(value[0], str) or not isinstance(value[1], str)
                        or type(value[2]) is not int or value[2] <= 0
                        or value[3] != normalized_airport_code or value[4] != parking_lot_id
                        or value[5] != days or type(value[6]) is not int or value[6] <= 0
                        or not isinstance(value[7], str)):
                    raise ValueError("invalid cursor payload")
                signed = json.dumps(value[:7], separators=(",", ":")).encode()
                expected = base64.urlsafe_b64encode(
                    hmac.new(history_cursor_secret, signed, hashlib.sha256).digest()[:16]
                ).decode().rstrip("=")
                if not hmac.compare_digest(expected, value[7]):
                    raise ValueError("invalid cursor signature")
                cutoff = datetime.fromisoformat(value[0].replace("Z", "+00:00"))
                cursor_time = datetime.fromisoformat(value[1].replace("Z", "+00:00"))
                if cutoff.tzinfo is None or cursor_time.tzinfo is None:
                    raise ValueError("cursor times must have timezones")
                if (cutoff < request_time - timedelta(days=days + 1)
                        or cutoff > request_time or cursor_time < cutoff):
                    raise ValueError("cursor time outside the permitted window")
                cursor_key = (cursor_time, value[2])
                snapshot_max_id = value[6]
            except (ValueError, UnicodeDecodeError, binascii.Error) as exc:
                raise HTTPException(status_code=422, detail="유효하지 않은 이력 커서입니다") from exc

        def next_cursor(observed_at: datetime, lot_id: int) -> str:
            payload = [
                cutoff.isoformat(), serialize_utc(observed_at).isoformat(), lot_id,
                normalized_airport_code, parking_lot_id, days, snapshot_max_id,
            ]
            signed = json.dumps(payload, separators=(",", ":")).encode()
            payload.append(base64.urlsafe_b64encode(
                hmac.new(history_cursor_secret, signed, hashlib.sha256).digest()[:16]
            ).decode().rstrip("="))
            raw = json.dumps(payload, separators=(",", ":"))
            return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")

        conditions = [ParkingSnapshot.observed_at >= cutoff]
        if limit is not None:
            if snapshot_max_id is None:
                snapshot_max_id = await session.scalar(select(func.max(ParkingSnapshot.id))) or 0
            conditions.append(ParkingSnapshot.id <= snapshot_max_id)
        if parking_lot_id:
            conditions.append(ParkingSnapshot.parking_lot_id == parking_lot_id)
        elif airport_code:
            if session.bind.dialect.name == "postgresql" and limit is None:
                # 캐시 적중/전송 슬롯 대기 중에는 DB 연결을 점유하지 않는다.
                # fallback SQL에서만 이 서브쿼리를 실행한다.
                conditions.append(ParkingSnapshot.airport_id == select(Airport.id).where(
                    Airport.code == normalized_airport_code
                ).scalar_subquery())
            else:
                airport = await session.scalar(select(Airport).where(Airport.code == normalized_airport_code))
                if airport is None:
                    return ParkingHistoryResponse(items=[])
                conditions.append(ParkingSnapshot.airport_id == airport.id)

        if session.bind.dialect.name == "postgresql":
            if limit is None:
                delivery_semaphore = history_read_cache.delivery_semaphore if history_read_cache else None
                if delivery_semaphore is not None:
                    await delivery_semaphore.acquire()
                abandoned = False
                try:
                    accept_encoding = request.headers.get("accept-encoding", "")
                    # 대기 중 캐시가 교체·만료될 수 있으므로 슬롯 획득 뒤에 다시 판정한다.
                    cached = history_read_cache.usable_snapshot(cutoff) if history_read_cache else None
                    if cached is None:
                        # 긴 공항·전체 범위의 직접 SQL은 프로세스에서 한 번에 하나만 실행한다. 기다리는
                        # 동안 캐시가 게시·재확인되면 바로 그 캐시로 응답한다. 주차장 하나·짧은 기간은
                        # 기존처럼 전송 슬롯 안에서 바로 돈다.
                        serial = history_read_cache is not None and direct_fallback_is_heavy(parking_lot_id, days)
                        if serial:
                            cached = await history_read_cache.acquire_direct_fallback(cutoff)
                        if cached is None:
                            try:
                                # 기다리는 동안 떠난 요청(프록시 헤더 대기 한도·닫힌 탭)은 전체 조회를 하지 않는다.
                                if serial and await request.is_disconnected():
                                    abandoned = True
                                else:
                                    # 기존 전체·오래된 순서 계약을 단일 DISTINCT ON으로 보존한다.
                                    body, headers = await render_direct_history(
                                        session, *conditions, accept_encoding=accept_encoding,
                                    )
                                    headers["X-Parking-History-Cache"] = "miss"
                            finally:
                                if serial:
                                    history_read_cache.release_direct_fallback()
                    if cached is not None:
                        checked_at = history_read_cache.validated_at_utc
                        body, headers = await history_read_cache.response_body(
                            cached, cutoff, normalized_airport_code, parking_lot_id, accept_encoding,
                        )
                        headers["X-Parking-History-Cache"] = "hit"
                        if checked_at is not None:
                            headers["X-Parking-History-Checked-At"] = serialize_utc(checked_at).isoformat()
                except BaseException:
                    if delivery_semaphore is not None:
                        delivery_semaphore.release()
                    raise
                if abandoned:
                    if delivery_semaphore is not None:
                        delivery_semaphore.release()
                    # 받을 클라이언트가 없다. 접근 로그에서 구분되게 nginx 관례의 499를 쓴다.
                    return Response(status_code=499)
                if delivery_semaphore is not None:
                    return BoundedHistoryResponse(
                        content=body, headers=headers, media_type="application/json",
                        delivery_semaphore=delivery_semaphore,
                    )
                return Response(content=body, headers=headers, media_type="application/json")
            # 먼저 인덱스 순서로 중복 없는 관측 키만 한 페이지 읽는다. 30일 전체
            # 이력을 window/sort한 뒤 JSON 수십 MB를 보내는 비용을 피한다.
            keys = select(
                ParkingSnapshot.observed_at.label("observed_at"),
                ParkingSnapshot.parking_lot_id.label("parking_lot_id"),
            ).where(*conditions)
            if cursor_key is not None:
                keys = keys.where(or_(
                    ParkingSnapshot.observed_at < cursor_key[0],
                    and_(ParkingSnapshot.observed_at == cursor_key[0],
                         ParkingSnapshot.parking_lot_id < cursor_key[1]),
                ))
            keys = (keys.distinct()
                    .order_by(ParkingSnapshot.observed_at.desc(), ParkingSnapshot.parking_lot_id.desc()))
            keys = keys.limit(page_limit + 1)
            keys = keys.cte("history_keys")
            latest = (select(
                ParkingSnapshot.airport_id.label("airport_id"),
                ParkingSnapshot.occupied_spaces.label("occupied_spaces"),
                ParkingSnapshot.total_spaces.label("total_spaces"),
                ParkingSnapshot.available_spaces.label("available_spaces"),
            ).where(
                ParkingSnapshot.observed_at == keys.c.observed_at,
                ParkingSnapshot.parking_lot_id == keys.c.parking_lot_id,
                ParkingSnapshot.id <= snapshot_max_id,
            ).order_by(
                case((func.left(ParkingSnapshot.source, 10) == "migration_", 1), else_=0),
                ParkingSnapshot.collected_at.desc(), ParkingSnapshot.id.desc(),
            ).limit(1).lateral())
            rows = (await session.execute(
                select(keys.c.observed_at, keys.c.parking_lot_id, Airport.code,
                       latest.c.occupied_spaces, latest.c.total_spaces, latest.c.available_spaces)
                .select_from(keys)
                .join(latest, true()).join(Airport, Airport.id == latest.c.airport_id)
                .order_by(keys.c.observed_at.desc(), keys.c.parking_lot_id.desc())
            )).all()
            has_more = len(rows) > page_limit
            rows = rows[:page_limit]
            items = [
                {"airport_code": row.code, "parking_lot_id": row.parking_lot_id,
                 "observed_at": serialize_utc(row.observed_at),
                 "occupied_spaces": row.occupied_spaces,
                 "total_spaces": row.total_spaces,
                 "available_spaces": row.available_spaces}
                for row in rows
            ]
            page_cursor = next_cursor(rows[-1].observed_at, rows[-1].parking_lot_id) if has_more else None
            return Response(content=to_json({"items": items, "next_cursor": page_cursor}), media_type="application/json")

        query = select(ParkingSnapshot).where(*conditions).order_by(ParkingSnapshot.observed_at.desc())
        snapshots = deduplicate_snapshots((await session.execute(query)).scalars().all())
        snapshots.sort(key=lambda row: (serialize_utc(row.observed_at), row.parking_lot_id), reverse=True)
        if cursor_key is not None:
            snapshots = [row for row in snapshots
                         if (serialize_utc(row.observed_at), row.parking_lot_id) < cursor_key]
        has_more = limit is not None and len(snapshots) > page_limit
        page = snapshots[:page_limit] if limit is not None else snapshots
        if limit is None:
            page.reverse()
        airport_codes = dict((await session.execute(select(Airport.id, Airport.code))).all())
        return ParkingHistoryResponse(
            items=[
                {
                    "airport_code": airport_codes[snapshot.airport_id],
                    "parking_lot_id": snapshot.parking_lot_id,
                    "observed_at": serialize_utc(snapshot.observed_at),
                    "occupied_spaces": snapshot.occupied_spaces,
                    "total_spaces": snapshot.total_spaces,
                    "available_spaces": snapshot.available_spaces,
                }
                for snapshot in page
            ],
            next_cursor=next_cursor(page[-1].observed_at, page[-1].parking_lot_id)
            if has_more else None,
        )

    @router.get("/parking/analytics/by-hour", response_model=list[HourlyBucket])
    async def parking_by_hour(
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        days: int = Query(default=14, ge=1, le=60),
        session: AsyncSession = Depends(get_db),
    ) -> list[HourlyBucket]:
        snapshots = await _load_snapshots(session, airport_code, parking_lot_id, days)
        return [HourlyBucket(**bucket) for bucket in build_hourly_buckets(snapshots)]

    @router.get("/parking/analytics/by-weekday", response_model=list[WeekdayBucket])
    async def parking_by_weekday(
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        days: int = Query(default=14, ge=1, le=60),
        session: AsyncSession = Depends(get_db),
    ) -> list[WeekdayBucket]:
        snapshots = await _load_snapshots(session, airport_code, parking_lot_id, days)
        return [WeekdayBucket(**bucket) for bucket in build_weekday_buckets(snapshots)]

    @router.get("/parking/analytics/by-weekday-hour", response_model=list[WeekdayHourlyPattern])
    async def parking_by_weekday_hour(
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        days: int = Query(default=14, ge=1, le=60),
        session: AsyncSession = Depends(get_db),
    ) -> list[WeekdayHourlyPattern]:
        if airport_code and days == DEFAULT_WEEKDAY_HOUR_DAYS:
            cached = await load_cached_analytics(
                session,
                metric=METRIC_WEEKDAY_HOUR,
                airport_code=airport_code,
                parking_lot_id=parking_lot_id,
                days=days,
            )
            if cached is not None:
                return [WeekdayHourlyPattern(**pattern) for pattern in cached]

        snapshots = await _load_snapshots(session, airport_code, parking_lot_id, days)
        return _weekday_hour_items(snapshots)

    @router.get(
        "/parking/analytics/timeseries",
        response_model=ParkingTimeSeriesResponse,
        description=(
            "상대 조회(`days`)와 명시적 범위 조회(`start_date`+`end_date`)는 상호배타적이다. "
            "start_date/end_date를 지정하면 days와 future_hours는 무시되고(future_hours=0으로 "
            "고정) airport_code 또는 parking_lot_id가 필요하며, 최대 90일까지 조회할 수 있다. "
            "범위 조회의 기본 간격은 10분이며, 긴 범위는 interval_minutes로 해상도를 선택할 수 있다."
        ),
    )
    async def parking_time_series(
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        days: int = Query(default=7, ge=1, le=30),
        interval_minutes: int = Query(default=DEFAULT_TIMESERIES_INTERVAL_MINUTES, ge=10, le=60,
            description="생략 시 상대·날짜 범위 모두 10분. 명시값은 그대로 적용한다."),
        future_hours: int = Query(default=0, ge=0, le=12),
        session: AsyncSession = Depends(get_db),
        start_date: str | None = Query(default=None, description="명시적 범위 조회 시작일(YYYY-MM-DD). end_date와 함께 지정한다. 지정 시 days/future_hours는 무시된다."),
        end_date: str | None = Query(default=None, description="명시적 범위 조회 종료일(YYYY-MM-DD). start_date와 함께 지정한다."),
    ) -> ParkingTimeSeriesResponse:
        # T-036: 명시적 과거 날짜범위 조회. days와 상호배타적이며 지정 시 이쪽이 우선한다.
        if start_date or end_date:
            if not (start_date and end_date):
                raise HTTPException(status_code=400, detail="start_date와 end_date는 함께 지정해야 합니다.")
            if not airport_code and not parking_lot_id:
                raise HTTPException(
                    status_code=400,
                    detail="start_date/end_date 조회는 airport_code 또는 parking_lot_id가 필요합니다.",
                )
            resolved_start = _parse_local_date_query(start_date, "start_date")
            resolved_end = _parse_local_date_query(end_date, "end_date")
            if resolved_end < resolved_start:
                raise HTTPException(status_code=400, detail="end_date는 start_date보다 빠를 수 없습니다.")
            span_days = (resolved_end - resolved_start).days + 1
            if span_days > MAX_TIMESERIES_RANGE_DAYS:
                raise HTTPException(
                    status_code=400,
                    detail=f"조회 기간은 최대 {MAX_TIMESERIES_RANGE_DAYS}일까지 가능합니다.",
                )
            # Anchor bucket placement on the *requested* end of range, not on whichever
            # snapshot happens to be latest - otherwise a trailing collection gap (a
            # maintenance-window restore, an upstream rate-limit block, or simply asking
            # for "today" before end of day) silently shifts the whole window backward
            # while start_date/end_date below keep claiming the originally-requested range.
            tz = ZoneInfo(resolved_settings.app_timezone)
            range_end_exclusive_local = datetime.combine(resolved_end, time.min, tzinfo=tz) + timedelta(days=1)
            anchor_at = range_end_exclusive_local - timedelta(minutes=interval_minutes)
            if session.bind.dialect.name == "postgresql":
                points = await _aggregate_timeseries_between_local_dates(
                    session, airport_code, parking_lot_id, resolved_start, resolved_end,
                    span_days, interval_minutes, anchor_at,
                )
            else:
                snapshots = await _load_timeseries_snapshots_between_local_dates(
                    session, airport_code, parking_lot_id, resolved_start, resolved_end
                )
                points = build_time_series(
                    snapshots, days=span_days, interval_minutes=interval_minutes,
                    future_hours=0, tz_name=resolved_settings.app_timezone,
                    anchor_at=anchor_at,
                )
            result = ParkingTimeSeriesResponse(
                generated_at=now_utc(),
                airport_code=airport_code.upper() if airport_code else None,
                parking_lot_id=parking_lot_id,
                days=span_days,
                interval_minutes=interval_minutes,
                future_hours=0,
                start_date=resolved_start.isoformat(),
                end_date=resolved_end.isoformat(),
                items=[TimeSeriesPoint(**point) for point in points],
            )
            return Response(content=result.model_dump_json(), media_type="application/json")

        if (
            airport_code
            and days == DEFAULT_TIMESERIES_DAYS
            and interval_minutes == DEFAULT_TIMESERIES_INTERVAL_MINUTES
            and future_hours == DEFAULT_TIMESERIES_FUTURE_HOURS
        ):
            cached = await load_cached_analytics(
                session,
                metric=METRIC_TIMESERIES,
                airport_code=airport_code,
                parking_lot_id=parking_lot_id,
                days=days,
                interval_minutes=interval_minutes,
                future_hours=future_hours,
            )
            if cached is not None:
                return ParkingTimeSeriesResponse(**cached)

        snapshots = await _load_timeseries_snapshots(
            session,
            airport_code,
            parking_lot_id,
            days,
            buffer_minutes=interval_minutes,
        )
        return _relative_time_series_response(
            snapshots, airport_code, parking_lot_id, days, interval_minutes, future_hours,
        )

    @router.get("/holidays/summary", response_model=HolidaySummaryResponse)
    async def holiday_summary(
        start_date: str | None = Query(default=None),
        end_date: str | None = Query(default=None),
        service: HolidayService = Depends(get_holiday_service),
    ) -> HolidaySummaryResponse:
        today = to_seoul(now_utc()).date()
        week_start = today - timedelta(days=today.weekday())
        resolved_start = _parse_local_date_query(start_date, "start_date") if start_date else week_start - timedelta(days=7)
        resolved_end = _parse_local_date_query(end_date, "end_date") if end_date else week_start + timedelta(days=20)
        if resolved_end < resolved_start:
            raise HTTPException(status_code=400, detail="end_date는 start_date보다 빠를 수 없습니다.")

        result = await service.get_holidays(resolved_start, resolved_end)
        collapsed_items = collapse_holidays_by_date(result.items)
        summary_items = [_build_holiday_summary_item(item.local_date, item.name) for item in collapsed_items]
        return HolidaySummaryResponse(
            generated_at=now_utc(),
            start_date=resolved_start.isoformat(),
            end_date=resolved_end.isoformat(),
            source=result.source,
            status=result.status,
            error_message=result.error_message,
            sentence=format_holiday_sentence(collapsed_items),
            items=summary_items,
        )

    @router.get("/parking/analytics/holiday-patterns", response_model=HolidayPatternResponse)
    async def holiday_patterns(
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        limit: int = Query(default=8, ge=1, le=16),
        session: AsyncSession = Depends(get_db),
        service: HolidayService = Depends(get_holiday_service),
    ) -> HolidayPatternResponse:
        today = to_seoul(now_utc()).date()
        lookback_days = max(90, limit * 14)
        holiday_result = await service.get_holidays(today - timedelta(days=lookback_days), today)
        holiday_items = collapse_holidays_by_date(holiday_result.items)
        special_days = _build_recent_special_days(today, holiday_items, limit)
        aggregates: dict[tuple[date, int], SpecialDayHourAggregate] = {}
        if special_days:
            local_dates = [local_date for local_date, _name, _day_type in special_days]
            aggregates = await _aggregate_special_day_hours(session, airport_code, parking_lot_id, local_dates, today)

        return HolidayPatternResponse(
            generated_at=now_utc(),
            airport_code=airport_code.upper() if airport_code else None,
            parking_lot_id=parking_lot_id,
            source=holiday_result.source,
            status=holiday_result.status,
            error_message=holiday_result.error_message,
            items=[
                HolidayPatternItem(**pattern)
                for pattern in build_special_day_patterns_from_aggregates(aggregates, special_days)
            ],
        )

    @router.get("/flights/status", response_model=FlightStatusResponse)
    async def flight_status(
        airport_code: str = Query(..., min_length=3, max_length=3),
        local_date: str | None = Query(default=None),
        service: FlightStatusService = Depends(get_flight_status_service),
    ) -> FlightStatusResponse:
        if local_date is None:
            query_date = to_seoul(now_utc()).date()
        else:
            try:
                query_date = date.fromisoformat(local_date)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail="local_date는 YYYY-MM-DD 형식이어야 합니다.") from exc
            # 공항 출도착 export와 같은 창(오늘 ±1일). 임의 날짜가 제공기관 호출·캐시를 늘리지 않게 한다.
            today = to_seoul(now_utc()).date()
            if abs((query_date - today).days) > FLIGHT_DATE_WINDOW_DAYS:
                raise HTTPException(status_code=400, detail="local_date는 오늘(KST) 앞뒤 하루 안이어야 합니다.")

        return FlightStatusResponse(**await service.get_status(airport_code, query_date))

    @router.get("/parking/analytics/threshold-events", response_model=list[ThresholdEvent])
    async def threshold_events(
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        days: int = Query(default=14, ge=1, le=60),
        limit: int = Query(default=20, ge=1, le=100),
        session: AsyncSession = Depends(get_db),
    ) -> list[ThresholdEvent]:
        if airport_code and days == DEFAULT_THRESHOLD_EVENTS_DAYS and limit == DEFAULT_THRESHOLD_EVENTS_LIMIT:
            cached = await load_cached_analytics(
                session,
                metric=METRIC_THRESHOLD_EVENTS,
                airport_code=airport_code,
                parking_lot_id=parking_lot_id,
                days=days,
                limit=limit,
            )
            if cached is not None:
                return [ThresholdEvent(**event) for event in cached]

        rows = await _load_snapshot_rows(session, airport_code, parking_lot_id, days)
        return _threshold_event_items(rows, limit)

    @router.get("/parking/analytics/threshold-insights", response_model=ThresholdInsightsResponse)
    async def threshold_insights(
        airport_code: str | None = Query(default=None),
        parking_lot_id: int | None = Query(default=None),
        days: int = Query(default=21, ge=3, le=90),
        interval_minutes: int = Query(default=10, ge=10, le=60),
        session: AsyncSession = Depends(get_db),
    ) -> ThresholdInsightsResponse:
        if (
            airport_code
            and days == DEFAULT_THRESHOLD_INSIGHTS_DAYS
            and interval_minutes == DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES
        ):
            cached = await load_cached_analytics(
                session,
                metric=METRIC_THRESHOLD_INSIGHTS,
                airport_code=airport_code,
                parking_lot_id=parking_lot_id,
                days=days,
                interval_minutes=interval_minutes,
            )
            if cached is not None:
                return ThresholdInsightsResponse(**cached)

        snapshots = await _load_snapshots(
            session,
            airport_code,
            parking_lot_id,
            days,
            buffer_minutes=interval_minutes,
        )
        return _threshold_insights_response(snapshots, airport_code, parking_lot_id, days, interval_minutes)

    # 각 분석 route의 원본 계산. 단독 route와 대시보드 묶음이 같은 함수로 같은 응답을 만든다.
    def _weekday_hour_items(snapshots: list[Any]) -> list[WeekdayHourlyPattern]:
        return [WeekdayHourlyPattern(**pattern) for pattern in build_weekday_hour_patterns(snapshots)]

    def _relative_time_series_response(
        snapshots: list[Any], airport_code: str | None, parking_lot_id: int | None,
        days: int, interval_minutes: int, future_hours: int,
    ) -> ParkingTimeSeriesResponse:
        return ParkingTimeSeriesResponse(
            generated_at=now_utc(),
            airport_code=airport_code.upper() if airport_code else None,
            parking_lot_id=parking_lot_id,
            days=days,
            interval_minutes=interval_minutes,
            future_hours=future_hours,
            items=[
                TimeSeriesPoint(**point)
                for point in build_time_series(
                    snapshots,
                    days=days,
                    interval_minutes=interval_minutes,
                    future_hours=future_hours,
                    tz_name=resolved_settings.app_timezone,
                )
            ],
        )

    def _threshold_event_items(rows: list[tuple[Any, Any, Any]], limit: int) -> list[ThresholdEvent]:
        return [
            ThresholdEvent(**{**event, "crossed_at": serialize_utc(event["crossed_at"])})
            for event in detect_threshold_events(rows, limit=limit)
        ]

    def _threshold_insights_response(
        snapshots: list[Any], airport_code: str | None, parking_lot_id: int | None,
        days: int, interval_minutes: int,
    ) -> ThresholdInsightsResponse:
        points = build_time_series(
            snapshots,
            days=days,
            interval_minutes=interval_minutes,
            tz_name=resolved_settings.app_timezone,
        )
        insights = build_threshold_insights(
            points,
            tz_name=resolved_settings.app_timezone,
        )
        return ThresholdInsightsResponse(
            generated_at=now_utc(),
            airport_code=airport_code.upper() if airport_code else None,
            parking_lot_id=parking_lot_id,
            days=days,
            interval_minutes=interval_minutes,
            weekday_items=[ThresholdWeekdayTime(**item) for item in insights["weekday_items"]],
            history_items=[
                ThresholdDateHistoryItem(
                    **{**item, "crossed_at": serialize_utc(item["crossed_at"])}
                )
                for item in insights["history_items"]
            ],
        )

    @router.post("/fees/calculate", response_model=FeeCalculationResponse)
    async def calculate_fees(
        payload: FeeCalculationRequest,
        session: AsyncSession = Depends(get_db),
        holiday_service: HolidayService = Depends(get_holiday_service),
    ) -> FeeCalculationResponse:
        airport = await session.scalar(select(Airport).where(Airport.code == payload.airport_code.upper()))
        if airport is None:
            raise HTTPException(status_code=404, detail="지원하지 않는 공항입니다.")

        lot = None
        if payload.parking_lot_id is not None:
            lot = await session.scalar(
                select(ParkingLot).where(
                    ParkingLot.id == payload.parking_lot_id,
                    ParkingLot.airport_id == airport.id,
                )
            )
            if lot is None:
                raise HTTPException(status_code=404, detail="해당 공항의 주차장을 찾지 못했습니다.")

        return await quote_parking_fee(session, airport, lot, payload, resolved_settings, holiday_service)

    @router.post("/admin/collect", response_model=CollectionSummary, dependencies=[Depends(require_admin_token)])
    async def admin_collect(
        session: AsyncSession = Depends(get_db),
        service: CollectionService = Depends(get_collection_service),
    ) -> CollectionSummary:
        if not resolved_settings.manual_collect_enabled:
            raise HTTPException(status_code=404, detail="수동 수집 endpoint가 비활성화되어 있습니다.")
        rate_limit_state = await service.get_upstream_rate_limit_state(session)
        can_collect_incheon = resolved_settings.enable_incheon_collection or resolved_settings.enable_incheon_fee_collection
        if rate_limit_state.is_blocked and rate_limit_state.blocked_until is not None and not can_collect_incheon:
            blocked_until_kst = to_seoul(rate_limit_state.blocked_until).strftime("%Y-%m-%d %H:%M:%S KST")
            raise HTTPException(
                status_code=429,
                detail=(
                    "공공데이터 API 요청 한도에 도달해 현재 수집을 잠시 멈췄습니다. "
                    f"{blocked_until_kst} 이후에 다시 시도해 주세요."
                ),
            )

        latest_snapshot = await _load_latest_snapshot_metadata(session)
        latest_collected_at = latest_snapshot["collected_at"]
        cooldown = timedelta(seconds=resolved_settings.manual_collect_min_interval_seconds)
        if latest_collected_at is not None:
            normalized_collected_at = serialize_utc(latest_collected_at)
            available_at = normalized_collected_at + cooldown
            if now_utc() < available_at:
                latest_collected_at_kst = to_seoul(normalized_collected_at).strftime("%Y-%m-%d %H:%M:%S KST")
                available_at_kst = to_seoul(available_at).strftime("%Y-%m-%d %H:%M:%S KST")
                raise HTTPException(
                    status_code=409,
                    detail=(
                        f"마지막 업데이트 시각이 {latest_collected_at_kst} 입니다. "
                        f"{resolved_settings.manual_collect_min_interval_seconds // 60}분이 지나지 않아 "
                        f"{available_at_kst} 이후에 다시 실행할 수 있습니다."
                    ),
                )
        summary = await service.collect(session, trigger="manual")
        if summary["snapshot_count"] > 0:
            await refresh_default_analytics_cache(session, resolved_settings)
            await session.commit()
        if summary["status"] == "failed":
            rate_limit_state = await service.get_upstream_rate_limit_state(session)
            if rate_limit_state.is_blocked and rate_limit_state.blocked_until is not None:
                blocked_until_kst = to_seoul(rate_limit_state.blocked_until).strftime("%Y-%m-%d %H:%M:%S KST")
                raise HTTPException(
                    status_code=429,
                    detail=(
                        "공공데이터 API 요청 한도에 도달해 현재 수집을 잠시 멈췄습니다. "
                        f"{blocked_until_kst} 이후에 다시 시도해 주세요."
                    ),
                )
            raise HTTPException(
                status_code=502,
                detail=summary["errors"][0] if summary["errors"] else "수집 실행에 실패했습니다.",
            )
        return CollectionSummary(**summary)

    @router.get("/admin/collector-status", response_model=CollectorStatusResponse)
    async def admin_collector_status(
        session: AsyncSession = Depends(get_db),
        service: CollectionService = Depends(get_collection_service),
    ) -> CollectorStatusResponse:
        recent_runs = await _load_collection_run_statuses(session, limit=5)
        last_run = recent_runs[0] if recent_runs else None
        latest_snapshot = await _load_latest_snapshot_metadata(session)
        latest_observed_at = latest_snapshot["observed_at"]
        latest_collected_at = latest_snapshot["collected_at"]
        earliest_observed_at = latest_snapshot["earliest_observed_at"]
        manual_collect_available_at = None
        manual_collect_blocked = False
        rate_limit_state = await service.get_upstream_rate_limit_state(session)

        if latest_collected_at is not None:
            manual_collect_available_at = serialize_utc(latest_collected_at) + timedelta(
                seconds=resolved_settings.manual_collect_min_interval_seconds
            )
            manual_collect_blocked = now_utc() < manual_collect_available_at

        return CollectorStatusResponse(
            scheduler_enabled=resolved_settings.enable_scheduler,
            collect_interval_seconds=resolved_settings.collect_interval_seconds,
            effective_collect_interval_seconds=resolved_settings.effective_collect_interval_seconds,
            scheduler_safety_buffer_seconds=resolved_settings.scheduler_safety_buffer_seconds,
            manual_collect_enabled=resolved_settings.manual_collect_enabled,
            manual_collect_min_interval_seconds=resolved_settings.manual_collect_min_interval_seconds,
            client_mode=service.client_mode,
            enabled_sources=service.enabled_sources,
            data_go_kr_service_key_configured=bool(resolved_settings.data_go_kr_service_key),
            supported_airport_codes=resolved_settings.supported_airport_codes,
            latest_snapshot_observed_at=serialize_utc(latest_observed_at) if latest_observed_at else None,
            latest_snapshot_collected_at=serialize_utc(latest_collected_at) if latest_collected_at else None,
            earliest_snapshot_observed_at=serialize_utc(earliest_observed_at) if earliest_observed_at else None,
            manual_collect_available_at=manual_collect_available_at,
            manual_collect_blocked=manual_collect_blocked,
            upstream_rate_limited=rate_limit_state.is_blocked,
            upstream_rate_limited_until=(
                serialize_utc(rate_limit_state.blocked_until) if rate_limit_state.blocked_until else None
            ),
            last_run=last_run,
            recent_runs=recent_runs,
        )

    @router.get("/admin/backups", response_model=BackupListResponse, dependencies=[Depends(require_admin_token)])
    async def admin_backups() -> BackupListResponse:
        items = await list_backups(resolved_settings.backup_dir)
        return BackupListResponse(
            items=[BackupFile(filename=item.filename, size_bytes=item.size_bytes, created_at=item.created_at) for item in items]
        )

    @router.post("/admin/backups", response_model=BackupFile, status_code=201, dependencies=[Depends(require_admin_token)])
    async def admin_create_backup(
        service: CollectionService = Depends(get_collection_service),
    ) -> BackupFile:
        async with service.operation_lock:
            try:
                item = await create_backup(
                    resolved_settings.backup_dir,
                    resolved_settings.database_url,
                    resolved_settings.backup_retention_count,
                    resolved_settings.backup_command_timeout_seconds,
                    resolved_settings.backup_storage_limit_bytes,
                )
            except (RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
        return BackupFile(filename=item.filename, size_bytes=item.size_bytes, created_at=item.created_at)

    @router.get("/admin/backups/{filename}", dependencies=[Depends(require_admin_token)])
    async def admin_download_backup(filename: str) -> FileResponse:
        try:
            path = backup_path_for_download(resolved_settings.backup_dir, filename)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if path.is_symlink() or not path.is_file():
            raise HTTPException(status_code=404, detail="백업 파일을 찾지 못했습니다.")
        return FileResponse(path, media_type="application/octet-stream", filename=filename)

    @router.post("/admin/backups/restore", response_model=BackupRestoreResponse, dependencies=[Depends(require_admin_token)])
    async def admin_restore_backup(
        request: Request,
        file: UploadFile = File(...),
        service: CollectionService = Depends(get_collection_service),
    ) -> BackupRestoreResponse:
        if not file.filename or not file.filename.lower().endswith(".dump"):
            raise HTTPException(status_code=400, detail=".dump 형식의 PostgreSQL 백업만 복원할 수 있습니다.")
        if resolved_settings.enable_scheduler:
            raise HTTPException(
                status_code=409,
                detail="수집 scheduler가 실행 중입니다. 5분 데이터 연속성을 위해 유지보수 창에서 scheduler를 중지한 뒤 복원하세요.",
            )
        async with service.operation_lock:
            uploaded = None
            try:
                pre_restore = await create_backup(
                    resolved_settings.backup_dir,
                    resolved_settings.database_url,
                    resolved_settings.backup_retention_count,
                    resolved_settings.backup_command_timeout_seconds,
                    resolved_settings.backup_storage_limit_bytes,
                )
                uploaded = await save_uploaded_backup(
                    file,
                    resolved_settings.backup_dir,
                    resolved_settings.backup_storage_limit_bytes,
                    protected_filenames={pre_restore.filename},
                    upload_timeout_seconds=resolved_settings.backup_upload_timeout_seconds,
                )
                restored = await restore_backup(
                    resolved_settings.backup_dir,
                    resolved_settings.database_url,
                    uploaded.filename,
                    resolved_settings.backup_command_timeout_seconds,
                    expected_revision=ALEMBIC_HEAD,
                )
                # 복원된 DB는 다른 세대다. 통계 부분 집계를 버린다(유가 세대 키가 우연히 같을 수 있다).
                request.app.state.forest_statistics_partials = ForestStatisticsPartials()
                request.app.state.forest_statistics_cache.clear()
                await reset_restored_ledger(engine)
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail="업로드한 백업 파일을 찾지 못했습니다.") from exc
            except (RuntimeError, ValueError) as exc:
                raise HTTPException(status_code=503, detail=str(exc)) from exc
            finally:
                if uploaded is not None:
                    await remove_backup(resolved_settings.backup_dir, uploaded.filename)
        return BackupRestoreResponse(
            status="restored",
            restored_from=BackupFile(
                filename=restored.filename,
                size_bytes=restored.size_bytes,
                created_at=restored.created_at,
            ),
            pre_restore_backup=BackupFile(
                filename=pre_restore.filename,
                size_bytes=pre_restore.size_bytes,
                created_at=pre_restore.created_at,
            ),
        )

    @router.get("/dashboard/bootstrap", response_model=DashboardBootstrapResponse)
    async def dashboard_bootstrap(
        airport_code: str | None = Query(default=None),
        session: AsyncSession = Depends(get_db),
        collection_service: CollectionService = Depends(get_collection_service),
        holiday_service: HolidayService = Depends(get_holiday_service),
    ) -> DashboardBootstrapResponse:
        """Return the first-paint payload in one request instead of four N+1 calls."""

        return DashboardBootstrapResponse(
            airports=await airports(session),
            current=await parking_current(airport_code, session),
            collector=await admin_collector_status(session, collection_service),
            holidays=await holiday_summary(None, None, holiday_service),
        )

    @router.get("/dashboard/analytics", response_model=DashboardAnalyticsResponse)
    async def dashboard_analytics(
        response: Response,
        airport_code: str = Query(..., min_length=3, max_length=3),
        parking_lot_id: int | None = Query(default=None),
        session: AsyncSession = Depends(get_db),
        holiday_service: HolidayService = Depends(get_holiday_service),
    ) -> DashboardAnalyticsResponse:
        """Return the database-backed analytics together; flight data stays isolated."""

        # 네 기본 분석은 단독 route와 같은 캐시를 먼저 쓴다. 캐시가 없거나 낡으면(수집 직후 갱신 전)
        # 각 분석이 원본을 따로 읽지 않고 `_dashboard_source_metrics`가 한 번 읽어 계산한다.
        # 수집 직후(사전집계 갱신 전)에도 원본 계산으로 떨어지지 않게 갱신 대기 중인 직전 사전집계를 생성 시각과 함께
        # 낸다(`DASHBOARD_REFRESH_GRACE`). 사전집계는 공항 수집 job이 수집 commit 직후 다시 만든다(미리 데우기).
        served: set[str] = set()
        generated: list[datetime] = []
        cached_events = await load_cached_analytics(
            session, metric=METRIC_THRESHOLD_EVENTS, airport_code=airport_code, parking_lot_id=parking_lot_id,
            days=DEFAULT_THRESHOLD_EVENTS_DAYS, limit=DEFAULT_THRESHOLD_EVENTS_LIMIT, refresh_grace=True, served=served, generated=generated,
        )
        cached_insights = await load_cached_analytics(
            session, metric=METRIC_THRESHOLD_INSIGHTS, airport_code=airport_code, parking_lot_id=parking_lot_id,
            days=DEFAULT_THRESHOLD_INSIGHTS_DAYS, interval_minutes=DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
            refresh_grace=True, served=served, generated=generated,
        )
        cached_weekday = await load_cached_analytics(
            session, metric=METRIC_WEEKDAY_HOUR, airport_code=airport_code, parking_lot_id=parking_lot_id,
            days=DEFAULT_WEEKDAY_HOUR_DAYS, refresh_grace=True, served=served, generated=generated,
        )
        cached_series = await load_cached_analytics(
            session, metric=METRIC_TIMESERIES, airport_code=airport_code, parking_lot_id=parking_lot_id,
            days=DEFAULT_TIMESERIES_DAYS, interval_minutes=DEFAULT_TIMESERIES_INTERVAL_MINUTES,
            future_hours=DEFAULT_TIMESERIES_FUTURE_HOURS, refresh_grace=True, served=served, generated=generated,
        )
        computed: DashboardSourceMetrics | None = None
        if None in (cached_events, cached_insights, cached_weekday, cached_series):
            computed = await _dashboard_source_metrics(session, airport_code, parking_lot_id)
        # 운영 측정에서 경로를 구분한다(사전집계·원본 계산/memo·섞임). 값 계약은 바뀌지 않는다.
        response.headers["X-Analytics-Source"] = (
            ("cache-grace" if "grace" in served else "cache") if computed is None
            else "source" if all(item is None for item in (cached_events, cached_insights, cached_weekday, cached_series))
            else "mixed")
        events = ([ThresholdEvent(**event) for event in cached_events]
                  if cached_events is not None else computed.threshold_events)
        insights = (ThresholdInsightsResponse(**cached_insights)
                    if cached_insights is not None else computed.threshold_insights)
        weekday = ([WeekdayHourlyPattern(**pattern) for pattern in cached_weekday]
                   if cached_weekday is not None else computed.weekday_hour_patterns)
        series = (ParkingTimeSeriesResponse(**cached_series)
                  if cached_series is not None else computed.time_series)
        # 화면의 "기준 시각": 낸 네 분석 중 가장 오래된 생성 시각. 사전집계를 유예로 내면 수집보다 늦을 수 있다
        # (갱신 실패 시 최대 `DASHBOARD_REFRESH_GRACE`, 새 적재가 없으면 `DASHBOARD_STALE_CACHE_MAX_AGE`).
        if computed is not None:
            generated.append(serialize_utc(computed.generated_at))
        analytics_generated_at = min(generated) if generated else None
        # 화면이 늦음을 서버 시계로 판정하게 나이를 함께 낸다(브라우저 시계가 틀려도 판정이 뒤집히지 않는다).
        analytics_age_seconds = (
            max(0, int((now_utc() - analytics_generated_at).total_seconds())) if analytics_generated_at else None
        )

        return DashboardAnalyticsResponse(
            threshold_events=events,
            threshold_insights=insights,
            weekday_hour_patterns=weekday,
            holiday_patterns=await holiday_patterns(
                airport_code,
                parking_lot_id,
                8,
                session,
                holiday_service,
            ),
            time_series=series,
            analytics_generated_at=analytics_generated_at,
            analytics_age_seconds=analytics_age_seconds,
        )

    # 단일 uvicorn 프로세스의 대시보드 원본 계산 결과. DB 캐시와 같은 재사용 조건(생성 10분 이내,
    # 이후 적재된 같은 범위 관측 없음)을 매 요청 확인한다. 수집 직후 DB 캐시가 다시 쓰이기 전에
    # 60초 주기 재조회·여러 이용자가 같은 범위를 반복 계산하지 않게 한다.
    dashboard_source_memo: OrderedDict[
        tuple[str, int | None], tuple[datetime, tuple[int, ...], DashboardSourceMetrics]
    ] = OrderedDict()
    dashboard_source_locks: dict[tuple[str, int | None], SimpleNamespace] = {}

    async def _dashboard_source_metrics(
        session: AsyncSession, airport_code: str, parking_lot_id: int | None,
    ) -> DashboardSourceMetrics:
        key = (airport_code.upper(), parking_lot_id)

        async def fresh_memo() -> DashboardSourceMetrics | None:
            memo = dashboard_source_memo.get(key)
            # 원본 읽기와 같은 범위로 무효화한다: 주차장을 주면 공항과 무관하게 그 주차장 관측을 읽는다.
            # 수집 commit 전에 찍힌 collected_at은 생성 시각보다 이를 수 있어 원본 지문도 같아야 한다.
            if memo is None or not await analytics_generation_is_fresh(
                session, airport_code=None if parking_lot_id else airport_code,
                parking_lot_id=parking_lot_id or None, generated_at=memo[0],
            ) or await snapshot_source_fingerprint(session) != memo[1]:
                return None
            dashboard_source_memo.move_to_end(key)
            return memo[2]

        if (memo := await fresh_memo()) is not None:
            return memo
        # 같은 범위의 동시 계산은 하나로 합친다. 대기자가 남은 lock은 지우지 않는다.
        entry = dashboard_source_locks.setdefault(key, SimpleNamespace(lock=asyncio.Lock(), users=0))
        entry.users += 1
        try:
            async with entry.lock:
                if (memo := await fresh_memo()) is not None:
                    return memo
                # 원본 첫 조회 전 시각이 재사용 기준이다(이후 적재분은 다음 요청에서 무효화).
                generated_at = now_utc()
                fingerprint = await snapshot_source_fingerprint(session)
                computed = await _compute_dashboard_source_metrics(
                    session, airport_code, parking_lot_id, generated_at,
                )
                dashboard_source_memo[key] = (generated_at, fingerprint, computed)
                dashboard_source_memo.move_to_end(key)
                while len(dashboard_source_memo) > MAX_DASHBOARD_SOURCE_MEMO_ENTRIES:
                    dashboard_source_memo.popitem(last=False)
                return computed
        finally:
            entry.users -= 1
            if entry.users == 0:
                dashboard_source_locks.pop(key, None)

    async def _compute_dashboard_source_metrics(
        session: AsyncSession, airport_code: str, parking_lot_id: int | None, now: datetime,
    ) -> DashboardSourceMetrics:
        """가장 긴 기간(21일+10분)을 한 번 읽고 각 route와 같은 기간으로 잘라 같은 계산 함수로 만든다.

        기간 경계는 각 route의 SQL 조건과 같은 `observed_at >= cutoff`다. 중복 제거는 같은 관측 시각
        단위라 먼저 넓게 읽고 잘라도 결과가 같다.
        """
        snapshots = await _load_snapshots_since(
            session, airport_code, parking_lot_id, now - DASHBOARD_SOURCE_WINDOW,
        )
        references = await _reference_maps(session)

        def window(days: int, minutes: int = 0) -> list[Any]:
            cutoff = now - timedelta(days=days, minutes=minutes)
            return [snapshot for snapshot in snapshots if ensure_tz(snapshot.observed_at, "UTC") >= cutoff]

        # 원본 읽기(DB)는 위에서 끝냈다. 계산(ICN 21일 수만 행)은 event loop 밖 thread에서 한다 — 계산 동안 같은
        # 프로세스의 다른 요청(다른 공항 대시보드, 현재값)이 통째로 막히지 않게 한다(운영 2026-11-24: ICN 계산 중 GMP도 504).
        return await asyncio.to_thread(lambda: DashboardSourceMetrics(
            threshold_events=_threshold_event_items(
                _attach_references(window(DEFAULT_THRESHOLD_EVENTS_DAYS), references),
                DEFAULT_THRESHOLD_EVENTS_LIMIT,
            ),
            threshold_insights=_threshold_insights_response(
                window(DEFAULT_THRESHOLD_INSIGHTS_DAYS, DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES),
                airport_code, parking_lot_id,
                DEFAULT_THRESHOLD_INSIGHTS_DAYS, DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
            ),
            weekday_hour_patterns=_weekday_hour_items(window(DEFAULT_WEEKDAY_HOUR_DAYS)),
            time_series=_relative_time_series_response(
                window(DEFAULT_TIMESERIES_DAYS, DEFAULT_TIMESERIES_INTERVAL_MINUTES),
                airport_code, parking_lot_id, DEFAULT_TIMESERIES_DAYS,
                DEFAULT_TIMESERIES_INTERVAL_MINUTES, DEFAULT_TIMESERIES_FUTURE_HOURS,
            ),
            generated_at=now,
        ))

    async def _reference_maps(session: AsyncSession) -> tuple[dict[int, str], dict[int, Any]]:
        lot_names = dict((await session.execute(select(ParkingLot.id, ParkingLot.name))).tuples().all())
        airports = {row.id: row for row in (await session.execute(
            select(Airport.id, Airport.code, Airport.name_ko))).all()}
        return lot_names, airports

    def _attach_references(snapshots: list[Any], references: tuple[dict[int, str], dict[int, Any]]) -> list[tuple[Any, Any, Any]]:
        lot_names, airports = references
        return compact_rows_with_references(
            (snapshot, lot_names[snapshot.parking_lot_id], airports[snapshot.airport_id].code,
             airports[snapshot.airport_id].name_ko)
            for snapshot in snapshots
            if snapshot.parking_lot_id in lot_names and snapshot.airport_id in airports
        )

    async def _load_snapshots(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        days: int,
        buffer_minutes: int = 0,
    ) -> list[ParkingSnapshot]:
        cutoff = now_utc() - timedelta(days=days, minutes=buffer_minutes)
        return await _load_snapshots_since(session, airport_code, parking_lot_id, cutoff)

    async def _load_snapshots_since(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        cutoff: datetime,
    ) -> list[ParkingSnapshot]:
        conditions = [ParkingSnapshot.observed_at >= cutoff]

        if parking_lot_id:
            conditions.append(ParkingSnapshot.parking_lot_id == parking_lot_id)
        elif airport_code:
            airport = await session.scalar(select(Airport).where(Airport.code == airport_code.upper()))
            if airport is None:
                return []
            conditions.append(ParkingSnapshot.airport_id == airport.id)

        return await load_compact_analytics_snapshots(session, conditions)

    async def _load_snapshots_between_local_dates(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        start_date: date,
        end_date: date,
    ) -> list[ParkingSnapshot]:
        tz = ZoneInfo(resolved_settings.app_timezone)
        start_at = datetime.combine(start_date, time.min, tzinfo=tz).astimezone(ZoneInfo("UTC"))
        end_at = (datetime.combine(end_date, time.min, tzinfo=tz) + timedelta(days=1)).astimezone(ZoneInfo("UTC"))
        query = select(ParkingSnapshot).where(
            ParkingSnapshot.observed_at >= start_at,
            ParkingSnapshot.observed_at < end_at,
        )

        if parking_lot_id:
            query = query.where(ParkingSnapshot.parking_lot_id == parking_lot_id)
        elif airport_code:
            airport = await session.scalar(select(Airport).where(Airport.code == airport_code.upper()))
            if airport is None:
                return []
            query = query.where(ParkingSnapshot.airport_id == airport.id)

        return deduplicate_snapshots((await session.execute(query)).scalars().all())

    async def _load_compact_timeseries_snapshots(
        session: AsyncSession,
        conditions: list[Any],
    ) -> list[ParkingSnapshot]:
        return await load_compact_analytics_snapshots(session, conditions)

    async def _load_timeseries_snapshots_between_local_dates(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        start_date: date,
        end_date: date,
    ) -> list[ParkingSnapshot]:
        tz = ZoneInfo(resolved_settings.app_timezone)
        start_at = datetime.combine(start_date, time.min, tzinfo=tz).astimezone(UTC)
        end_at = (datetime.combine(end_date, time.min, tzinfo=tz) + timedelta(days=1)).astimezone(UTC)
        conditions = [ParkingSnapshot.observed_at >= start_at, ParkingSnapshot.observed_at < end_at]
        if parking_lot_id:
            conditions.append(ParkingSnapshot.parking_lot_id == parking_lot_id)
        elif airport_code:
            airport = await session.scalar(select(Airport).where(Airport.code == airport_code.upper()))
            if airport is None:
                return []
            conditions.append(ParkingSnapshot.airport_id == airport.id)
        return await _load_compact_timeseries_snapshots(session, conditions)

    async def _aggregate_timeseries_between_local_dates(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        start_date: date,
        end_date: date,
        days: int,
        interval_minutes: int,
        anchor_at: datetime,
    ) -> list[dict[str, int | datetime]]:
        tz = ZoneInfo(resolved_settings.app_timezone)
        start_at = datetime.combine(start_date, time.min, tzinfo=tz).astimezone(UTC)
        end_at = (datetime.combine(end_date, time.min, tzinfo=tz) + timedelta(days=1)).astimezone(UTC)
        if parking_lot_id:
            scope_condition_sql = "p.parking_lot_id = :lot_id"
            lot_id = parking_lot_id
            scope_condition = ParkingSnapshot.parking_lot_id == parking_lot_id
        else:
            airport = await session.scalar(select(Airport).where(Airport.code == airport_code.upper()))
            if airport is None:
                return []
            scope_condition_sql = "p.airport_id = :airport_id"
            lot_id = None
            scope_condition = ParkingSnapshot.airport_id == airport.id
        has_snapshot = await session.scalar(select(ParkingSnapshot.id).where(
            scope_condition, ParkingSnapshot.observed_at >= start_at,
            ParkingSnapshot.observed_at < end_at,
        ).limit(1))
        if has_snapshot is None:
            return []
        bucket_count = max(1, days * 24 * 60 // interval_minutes)
        aligned = align_to_interval(anchor_at, interval_minutes, resolved_settings.app_timezone)
        bucket_start = aligned - timedelta(minutes=interval_minutes * (bucket_count - 1))
        # 날짜 범위의 원본을 한 번 훑어 관측을 해당 bucket에 배정한다. 버킷×주차장
        # LATERAL 반복 탐색은 90일·10분 요청에서 12,960번의 빈 구간까지 조회해
        # 느려진다. 정각 관측은 기존 양끝 포함 구간과 같도록 다음 버킷에도
        # 후보로 넣고, DISTINCT ON은 같은 버킷의 최신 관측·live 우선순위를 보존한다.
        statement = sql_text(f"""
            WITH scoped AS MATERIALIZED (
                SELECT p.parking_lot_id, p.observed_at, p.source,
                       p.collected_at, p.id, p.available_spaces,
                       p.occupied_spaces, p.total_spaces,
                       date_bin(:interval_minutes * interval '1 minute',
                                p.observed_at - interval '1 microsecond',
                                :bucket_start)
                         + :interval_minutes * interval '1 minute' AS bucket_at
                FROM parking_snapshots AS p
                WHERE {scope_condition_sql}
                  AND p.observed_at >= :start_at AND p.observed_at < :end_at
            ), chosen AS MATERIALIZED (
                SELECT DISTINCT ON (p.parking_lot_id, assigned.bucket_at)
                       p.parking_lot_id, assigned.bucket_at,
                       p.available_spaces, p.occupied_spaces, p.total_spaces
                FROM scoped AS p
                CROSS JOIN LATERAL (VALUES
                    (p.bucket_at),
                    (CASE WHEN p.observed_at = p.bucket_at
                          THEN p.bucket_at + :interval_minutes * interval '1 minute'
                          ELSE NULL END)
                ) AS assigned(bucket_at)
                WHERE assigned.bucket_at IS NOT NULL
                ORDER BY p.parking_lot_id, assigned.bucket_at, p.observed_at DESC,
                         CASE WHEN left(p.source, 10) = 'migration_' THEN 1 ELSE 0 END,
                         p.collected_at DESC, p.id DESC
            )
            SELECT b.bucket_at,
                   COALESCE(SUM(c.available_spaces), 0)::integer AS available_spaces,
                   COALESCE(SUM(c.occupied_spaces), 0)::integer AS occupied_spaces,
                   COALESCE(SUM(c.total_spaces), 0)::integer AS total_spaces,
                   COUNT(c.parking_lot_id)::integer AS lot_observations
            FROM (SELECT :bucket_start + n * :interval_minutes * interval '1 minute' AS bucket_at
                  FROM generate_series(0, :bucket_count - 1) AS n) AS b
            LEFT JOIN chosen AS c ON c.bucket_at = b.bucket_at
            GROUP BY b.bucket_at
            ORDER BY b.bucket_at
        """).bindparams(
            bindparam("bucket_start", type_=DateTime(timezone=True)),
            bindparam("start_at", type_=DateTime(timezone=True)),
            bindparam("end_at", type_=DateTime(timezone=True)),
            bindparam("interval_minutes", type_=Integer),
            bindparam("bucket_count", type_=Integer),
        )
        params = {"bucket_start": bucket_start, "start_at": start_at, "end_at": end_at,
                  "interval_minutes": interval_minutes, "bucket_count": bucket_count,
                  "lot_id": lot_id, "airport_id": airport.id if not parking_lot_id else None}
        rows = (await session.execute(statement, params)).mappings().all()
        return [dict(row) for row in rows]

    async def _load_timeseries_snapshots(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        days: int,
        buffer_minutes: int = 0,
    ) -> list[ParkingSnapshot]:
        conditions = [ParkingSnapshot.observed_at >= now_utc() - timedelta(days=days, minutes=buffer_minutes)]
        if parking_lot_id:
            conditions.append(ParkingSnapshot.parking_lot_id == parking_lot_id)
        elif airport_code:
            airport = await session.scalar(select(Airport).where(Airport.code == airport_code.upper()))
            if airport is None:
                return []
            conditions.append(ParkingSnapshot.airport_id == airport.id)
        return await _load_compact_timeseries_snapshots(session, conditions)

    # 지난 특수일의 시각별 요약은 거의 바뀌지 않는다. 대시보드 60초 재조회·여러 이용자가 같은 집계(운영 ARM ICN 수 초)를
    # 반복하지 않게 지난 날짜분만 짧게 보관하고, 오늘(현지, 주말·공휴일)은 매번 집계해 합친다.
    special_day_memo: OrderedDict[tuple[str | None, int | None, tuple[date, ...]], tuple[float, dict]] = OrderedDict()
    SPECIAL_DAY_MEMO_SECONDS = 300

    async def _aggregate_special_day_hours(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        local_dates: list[date],
        today: date,
    ) -> dict[tuple[date, int], SpecialDayHourAggregate]:
        # `today`는 호출자(holiday_patterns)가 특수일 목록을 만든 날짜다 — 따로 재면 자정 경계에서 어제가 지난 날짜로 보관될 수 있다.
        past_dates = [local_date for local_date in local_dates if local_date != today]
        result: dict[tuple[date, int], SpecialDayHourAggregate] = {}
        if past_dates:
            key = (airport_code.upper() if airport_code else None, parking_lot_id, tuple(past_dates))
            cached = special_day_memo.get(key)
            if cached is not None and monotonic() - cached[0] < SPECIAL_DAY_MEMO_SECONDS:
                special_day_memo.move_to_end(key)
                past = cached[1]
            else:
                past = await _aggregate_special_day_hours_uncached(session, airport_code, parking_lot_id, past_dates)
                special_day_memo[key] = (monotonic(), past)
                special_day_memo.move_to_end(key)
                while len(special_day_memo) > MAX_DASHBOARD_SOURCE_MEMO_ENTRIES:
                    special_day_memo.popitem(last=False)
            result.update(past)
        if today in local_dates:
            # (날짜, 시) 키라 지난 날짜분과 겹치지 않는다.
            result.update(await _aggregate_special_day_hours_uncached(session, airport_code, parking_lot_id, [today]))
        return result

    async def _aggregate_special_day_hours_uncached(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        local_dates: list[date],
    ) -> dict[tuple[date, int], SpecialDayHourAggregate]:
        """특수일 패턴의 시각별 표본 요약. PostgreSQL은 DB에서 집계해 날짜×24행만 받는다."""
        if session.bind.dialect.name == "postgresql":
            conditions = await _special_day_conditions(session, airport_code, parking_lot_id, local_dates)
            if conditions is None:
                return {}
            return await aggregate_special_day_hours(session, conditions, resolved_settings.app_timezone)
        snapshots = await _load_snapshots_on_local_dates(session, airport_code, parking_lot_id, local_dates)
        special_days = [(local_date, "", "") for local_date in local_dates]
        return special_day_hour_aggregates(snapshots, special_days, tz_name=resolved_settings.app_timezone)

    async def _special_day_conditions(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        local_dates: list[date],
    ) -> list[Any] | None:
        """특수일 현지 날짜 구간과 범위 조건. 범위 공항이 없으면 None이다."""
        if not local_dates:
            return None
        tz = ZoneInfo(resolved_settings.app_timezone)
        day_ranges = []
        for local_date in sorted(set(local_dates)):
            start_local = datetime.combine(local_date, time.min, tzinfo=tz)
            start_at = start_local.astimezone(UTC)
            end_at = (start_local + timedelta(days=1)).astimezone(UTC)
            day_ranges.append(and_(ParkingSnapshot.observed_at >= start_at, ParkingSnapshot.observed_at < end_at))
        conditions = [or_(*day_ranges)]
        if parking_lot_id:
            conditions.append(ParkingSnapshot.parking_lot_id == parking_lot_id)
        elif airport_code:
            airport = await session.scalar(select(Airport).where(Airport.code == airport_code.upper()))
            if airport is None:
                return None
            conditions.append(ParkingSnapshot.airport_id == airport.id)
        return conditions

    async def _load_snapshots_on_local_dates(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        local_dates: list[date],
    ) -> list[ParkingSnapshot]:
        """공휴일 패턴에 필요한 날짜만 읽어 날짜 사이의 수주치 관측 적재를 피한다."""
        conditions = await _special_day_conditions(session, airport_code, parking_lot_id, local_dates)
        if conditions is None:
            return []
        return await load_compact_analytics_snapshots(session, conditions)

    async def _load_snapshot_rows(
        session: AsyncSession,
        airport_code: str | None,
        parking_lot_id: int | None,
        days: int,
    ) -> list[tuple[ParkingSnapshot, ParkingLot, Airport]]:
        cutoff = now_utc() - timedelta(days=days)
        conditions = [ParkingSnapshot.observed_at >= cutoff]
        if parking_lot_id:
            conditions.append(ParkingSnapshot.parking_lot_id == parking_lot_id)
        elif airport_code:
            conditions.append(Airport.code == airport_code.upper())
        return await load_compact_analytics_rows(session, conditions)

    # `/health` stays unversioned (kor-travel-map convention: health/version are
    # fixed, everything else is versioned). All other routes live under `/v1`
    # (ADR-005) -- a clean-cut, no legacy unprefixed alias.
    app.include_router(router, prefix="/v1")
    app.include_router(build_admin_settings_router(
        resolved_settings, get_db, require_admin_token,
        lambda: refresh_provider_keys_safely(app, force=True),
    ), prefix="/v1")
    app.include_router(ev_router(get_db), prefix="/v1/forest")
    app.include_router(mobility_router(get_db), prefix="/v1/forest")
    app.include_router(build_public_parking_router(get_db), prefix="/v1")
    app.include_router(build_general_rail_router(get_db), prefix="/v1")
    app.include_router(build_ferry_reference_router(get_db), prefix="/v1")
    app.include_router(build_highway_map_router(), prefix="/v1")
    app.include_router(build_fuel_price_history_router(resolved_settings, get_db), prefix="/v1")
    app.include_router(build_fuel_price_distribution_router(get_db), prefix="/v1")
    app.include_router(build_fuel_area_catalog_router(get_db), prefix="/v1")
    app.include_router(build_fuel_manual_refresh_router(resolved_settings, get_session_factory), prefix="/v1")
    # 내부 서비스 일괄 export(ADR-013) — 서비스 토큰과 접속한 쪽의 주소(peer, 기본 loopback)로 닫힌다.
    app.include_router(build_service_export_router(resolved_settings, get_db), prefix="/v1")
    app.include_router(build_forest_router(resolved_settings, get_db), prefix="/v1")
    # 공용 운영 콘솔 `{ops}`(capabilities·WS live·polling). 마지막 fallback mount(/mcp)보다 앞에 둔다.
    app.include_router(ops_live.build_ops_router(
        ops_runtime, not_found_detail=ADMIN_NOT_FOUND_DETAIL,
        rest_capabilities=ops_rest.CAPABILITIES if ops_api.enabled else (),
        actions=tuple(ops_rest.TIERS) if ops_api.enabled else (),
    ), prefix=ops_live.OPS_PREFIX)
    app.include_router(ops_rest.build_router(ops_api, ops_runtime, not_found_detail=ADMIN_NOT_FOUND_DETAIL),
                       prefix=ops_live.OPS_PREFIX)

    if fuel_mcp_gate is not None:
        # 마지막 fallback mount의 실제 경로는 /mcp 하나다. API와 같은 process/port/lifespan.
        app.mount("/", fuel_mcp_gate)

    return app


def _parse_local_date_query(value: str, field_name: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"{field_name}는 YYYY-MM-DD 형식이어야 합니다.") from exc


def _build_holiday_summary_item(local_date: date, name: str) -> HolidayItemSummary:
    weekday = local_date.weekday()
    return HolidayItemSummary(
        local_date=local_date.isoformat(),
        name=name,
        weekday=weekday,
        weekday_name=HOLIDAY_WEEKDAY_LABELS[weekday],
    )


def _build_recent_special_days(
    today: date,
    holiday_items: list[HolidayItem],
    limit: int,
) -> list[tuple[date, str, str]]:
    holiday_names = {item.local_date: item.name for item in holiday_items}
    special_days: list[tuple[date, str, str]] = []
    cursor = today
    while len(special_days) < limit:
        if cursor in holiday_names:
            special_days.append((cursor, holiday_names[cursor], "holiday"))
        elif cursor.weekday() == 5:
            special_days.append((cursor, "토요일", "saturday"))
        elif cursor.weekday() == 6:
            special_days.append((cursor, "일요일", "sunday"))
        cursor -= timedelta(days=1)
    return special_days


async def _run_scheduler(app: FastAPI) -> None:
    session_factory: async_sessionmaker[AsyncSession] = app.state.session_factory
    service: CollectionService = app.state.collection_service
    settings: Settings = app.state.settings

    loop = asyncio.get_running_loop()
    next_deadline = loop.time()
    while True:
        async with session_factory() as session:
            try:
                summary = await service.collect(session, trigger="scheduler")
                logger.info(
                    "scheduler tick completed run_id=%s status=%s client_mode=%s raw=%s snapshots=%s fee_rules=%s",
                    summary["collection_run_id"],
                    summary["status"],
                    summary["client_mode"],
                    summary["raw_response_count"],
                    summary["snapshot_count"],
                    summary["fee_rule_count"],
                )
                if summary["snapshot_count"] > 0:
                    refreshed = await refresh_default_analytics_cache(session, settings)
                    await session.commit()
                    logger.info("analytics cache refreshed scopes=%s", refreshed)
            except Exception:
                await session.rollback()
                logger.exception("scheduler tick failed")
        next_deadline += settings.effective_collect_interval_seconds
        delay = next_deadline - loop.time()
        if delay < 0:
            logger.warning(
                "scheduler collection overran interval by %.1f seconds; starting next tick immediately",
                -delay,
            )
            next_deadline = loop.time()
            delay = 0
        await asyncio.sleep(delay)


async def _run_forest_scheduler(app: FastAPI, scope: CollectionScope = "highway") -> None:
    session_factory: async_sessionmaker[AsyncSession] = app.state.session_factory
    service: ForestCollectionService = app.state.forest_collection_service
    settings: Settings = app.state.settings

    while True:
        delay = float(settings.forest_collect_interval_seconds)
        async with session_factory() as session:
            try:
                summary = await service.collect(session, trigger=f"forest_{scope}_scheduler", scope=scope)
                logger.info(
                    "forest scheduler tick completed run_id=%s status=%s mode=%s traffic=%s incidents=%s stations=%s prices=%s",
                    summary["collection_run_id"],
                    summary["status"],
                    summary["client_mode"],
                    summary["traffic_snapshot_count"],
                    summary["incident_snapshot_count"],
                    summary["fuel_station_count"],
                    summary["fuel_price_count"],
                )
                delay = await service.next_collection_delay(session, scope)
                if scope == "fuel" and (summary["status"] in {"failed", "partial_success"}
                                        or summary.get("skip_reason") == "collector_busy"):
                    # 기존 예약은 보존하되 저장 실패·다른 작성자 대기를 1초마다 반복하지 않는다.
                    delay = max(delay, float(settings.forest_collect_interval_seconds))
            except Exception:
                await session.rollback()
                logger.exception("forest scheduler tick failed")
        await asyncio.sleep(delay)


def _public_run_error(message: str | None) -> str | None:
    """공개 collector-status에는 예외 원문(URL·키·SQL) 대신 안정된 오류 코드만 낸다.

    원문은 collection_runs.error_message와 수집 로그에만 남는다(/v1/forest/collector-status의
    "collection_failed"와 같은 규약).
    """
    if not message:
        return None
    if is_upstream_rate_limit_error(message):
        return "upstream_rate_limited"
    from app.services.forest_collection import _public_error_marker

    # 무효 원천 행만 격리한 부분 성공(유효 행 저장)은 `rows_isolated`로 실패와 구분한다.
    return _public_error_marker(message)


async def _load_collection_run_statuses(
    session: AsyncSession,
    limit: int = 5,
) -> list[CollectionRunStatus]:
    runs = (
        await session.execute(
            select(CollectionRun)
            .where(AIRPORT_RUN_FILTER)
            .order_by(CollectionRun.started_at.desc(), CollectionRun.id.desc())
            .limit(limit)
        )
    ).scalars().all()
    if not runs:
        return []

    run_ids = [run.id for run in runs]
    raw_counts = {
        collection_run_id: count
        for collection_run_id, count in (
            await session.execute(
                select(RawApiResponse.collection_run_id, func.count(RawApiResponse.id))
                .where(RawApiResponse.collection_run_id.in_(run_ids))
                .group_by(RawApiResponse.collection_run_id)
            )
        ).all()
    }
    snapshot_counts = {
        collection_run_id: count
        for collection_run_id, count in (
            await session.execute(
                select(ParkingSnapshot.collection_run_id, func.count(ParkingSnapshot.id))
                .where(ParkingSnapshot.collection_run_id.in_(run_ids))
                .group_by(ParkingSnapshot.collection_run_id)
            )
        ).all()
    }

    return [
        CollectionRunStatus(
            id=run.id,
            started_at=serialize_utc(run.started_at),
            finished_at=serialize_utc(run.finished_at) if run.finished_at else None,
            status=run.status,
            trigger=run.trigger,
            error_message=_public_run_error(run.error_message),
            raw_response_count=raw_counts.get(run.id, 0),
            snapshot_count=snapshot_counts.get(run.id, 0),
        )
        for run in runs
    ]


async def _load_latest_snapshot_metadata(session: AsyncSession) -> dict[str, object | None]:
    # Polled every 15s by every open tab (admin/collector-status) - one round trip for
    # all three aggregates instead of three, Postgres computes each via its own
    # min/max-over-index scan regardless.
    row = (
        await session.execute(
            select(
                func.max(ParkingSnapshot.observed_at),
                func.max(ParkingSnapshot.collected_at),
                func.min(ParkingSnapshot.observed_at),
            )
        )
    ).one()
    return {
        "observed_at": row[0],
        "collected_at": row[1],
        "earliest_observed_at": row[2],
    }


app = create_app()
