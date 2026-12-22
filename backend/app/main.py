from __future__ import annotations

from app.services.fuel_regions import regional_fuel_prices

from app.services.fuel_statistics import (
    FUEL_HISTORY_MAX_RUNNING, FUEL_HISTORY_RETRY_AFTER_SECONDS, FuelHistoryRequestError, fuel_statistics_history, fuel_statistics_page, viewport_fuel_statistics,
    with_publication_status,
)

from app.schemas import AddressRefreshSummary

import asyncio
import hashlib
import json
import logging
import traceback
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import AsyncExitStack, aclosing, asynccontextmanager
from contextlib import suppress
from datetime import date, datetime, timedelta
from functools import wraps
from http import HTTPStatus
from types import SimpleNamespace
from typing import Any

from anyio import CapacityLimiter, WouldBlock

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, Response
from kortravelcommon.health import ProbeFailure, bounded_probe
from kortravelcommon.validation import safe_validation_errors
from kortravelcommon.web.security_headers import apply_security_headers
from pydantic_core import to_json
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import exists, func, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import admin_roles, ops_console, ops_live, ops_rest
from app.admin_settings_routes import build_admin_settings_router
from app.core.conditional import matches_export_etag
from app.core.config import Settings, get_settings
from app.core.read_timing import ReadTimingMiddleware
from app.core.export_guard import ExportTransientDbMiddleware
from app.core.problems import SERVICE_EXPORT_PATH_PREFIX, problem_body
from kortravelcommon.web.problems import ProblemException
from app.services.highway_incidents import MAP_INCIDENT_WINDOW, current_incidents, incident_history
from app.services.rest_area_collection import rest_area_hours
from app.services.place_map_reads import current_rest_area_conditions, place_queries, read_place_plans, place_sources
from app.services import runtime_settings
from app.core.time_utils import now_utc, serialize_utc
from app.db.ops_console_restore import reset_restored_ledger
from app.services.current_projection import active, effective_rows, fuel_rows, price_version
from app.services.forest_valkey import open_store
from app.db.session import ALEMBIC_HEAD, create_engine_and_session_factory, init_database
from app.service_exports import build_service_export_router
from app.service_forest import build_forest_router
from app.services.source_feature_routes import build_source_feature_router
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
from app.models import (
    ForestCollectionState,
    FuelStation,
    HighwayIncidentSnapshot,
    HighwayTrafficSnapshot,
    RestAreaReference,
)
from app.schemas import (
    BackupFile,
    BackupListResponse,
    BackupRestoreResponse,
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
    ProviderStatusResponse,
    ForestCollectorStatus,
    ForestPlaceMapItem,
    ForestPlaceMapCluster,
    ForestPlaceMapResponse,
    FuelStatisticsResponse,
    FuelStatisticsTrendResponse,
    ForestStatisticsResponse,
)
from app.services.fuel_map import FUEL_FACILITY_LABELS, fuel_map_items_statement
from app.services import place_map_cache
from app.core.read_timing import observe_page_build
from app.services.fuel_map_validation import validated_fuel_map_items, validated_place_map_items
from app.services.place_map_admission import PlaceMapGate, place_map_admission, run_in_thread_holding
from app.services.startup_warmup import run_startup_warmup
from app.services.provider_status import provider_status
from app.services.forest_map_clusters import (
    coordinate_cluster_select,
    viewport_cluster_grid_size,
)
from app.services.backup_restore import (
    backup_path_for_download,
    create_backup,
    list_backups,
    remove_backup,
    restore_backup,
    save_uploaded_backup,
)
from app.services.upstream_errors import sanitize_upstream_error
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


def _log_target(target: str) -> str:
    """로그에 남길 요청 대상. 내부 서비스 경로는 자원 식별자·질의를 남기지 않는다."""
    if target.partition("?")[0].startswith("/v1/service/forest/"):
        return "/v1/service/forest/{resource}"
    return target


def _redact_access_target(record: logging.LogRecord) -> bool:
    # Uvicorn의 h11·httptools는 접근 로그의 세 번째 인자로 경로와 질의를 함께 전달한다.
    args = record.args
    if not isinstance(args, tuple) or len(args) != 5 or not isinstance(args[2], str):
        return True
    target = _log_target(args[2])
    if target != args[2]:
        record.args = (*args[:2], target, *args[3:])
    return True


def _install_exception_log_redaction(settings: Settings) -> None:
    secrets_to_hide = tuple(
        secret
        for secret in (settings.data_go_kr_service_key, settings.kex_ex_api_key,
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

# 관리자 토큰 미들웨어가 닫는 경로 접두어. /v1/forest/admin/*은 관리자 BFF 전용 좌표 보정 경로다.
# /v1/ops/*는 공용 운영 콘솔(`app/core/ops_live.py`) — HTTP는 관리 BFF 전용이다. WS `/v1/ops/live`는 HTTP 미들웨어를
# 지나지 않고 `Origin` 허용 목록 + ticket으로 닫힌다(공개 gateway도 그 한 경로만 연다).
ADMIN_PATH_PREFIXES = ("/v1/admin", "/v1/forest/admin", ops_live.OPS_PREFIX)
ADMIN_NOT_FOUND_DETAIL = "사용할 수 없는 관리자 경로입니다."
ADMIN_FORBIDDEN_DETAIL = "이 작업을 할 수 있는 관리 역할이 없습니다."
MAX_FOREST_STATISTICS_CACHE_ENTRIES = 128
#: 관리자 설정의 키 교체로 다시 만든 서비스의 옛 인스턴스를 닫기 전 기다리는 시간(진행 중 요청 몫).
RETIRED_SERVICE_GRACE_SECONDS = 120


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
    logging.getLogger("uvicorn.access").addFilter(_redact_access_target)
    _install_exception_log_redaction(resolved_settings)
    engine, session_factory = create_engine_and_session_factory(resolved_settings.database_url)
    fuel_mcp_http = fuel_mcp_gate = None
    if resolved_settings.forest_fuel_mcp_enabled:
        from app.fuel_mcp import build_fuel_mcp
        _, fuel_mcp_http, fuel_mcp_gate = build_fuel_mcp(resolved_settings, session_factory)
    # 운영 콘솔 실시간 채널·Dagster 브리지(PR②). 설정이 없으면 live는 꺼진 채 경로만 있다(OpenAPI 고정).
    ops_runtime = ops_live.OpsRuntime(resolved_settings, fallback_engine=engine)
    ops_api = ops_rest.OpsRest(ops_runtime)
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
        was_withheld = runtime_settings.withheld(resolved_settings)
        changed = await runtime_settings.refresh(resolved_settings, session_factory, force=force)
        withheld_flipped = was_withheld != runtime_settings.withheld(resolved_settings)
        if not changed and not withheld_flipped:
            return
        _install_exception_log_redaction(resolved_settings)
        ops_console.remember_secrets(runtime_settings.secret_values(resolved_settings))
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
        # 백업·복원은 한 번에 하나만 돈다.
        app.state.maintenance_lock = asyncio.Lock()
        app.state.forest_collection_service = ForestCollectionService(resolved_settings)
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
        app.state.forest_scheduler_task = None
        app.state.fuel_scheduler_task = None

        if resolved_settings.enable_scheduler and resolved_settings.scheduler_mode == "in_process":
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
                # yield 전에는 기다리지 않는다(task만 만든다 — 포트 개방을 늦추지 않는다).
                if engine.dialect.name == "postgresql":
                    startup_warmup_task = asyncio.create_task(run_startup_warmup(engine))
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
            forest_tasks = (app.state.forest_scheduler_task, app.state.fuel_scheduler_task)
            for task in forest_tasks:
                if task is not None:
                    task.cancel()
            for task in forest_tasks:
                if task is None:
                    continue
                with suppress(asyncio.CancelledError):
                    await task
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
    # 12407과 같은 상한. 직접 API 호출도 같은 두 자리를 쓰며 DB 연결을 기다리는 줄을 만들지 않는다.
    app.state.nearby_fuel_limiter = CapacityLimiter(2)
    # 장기 유가 추이 동시 실행 수(PR #302). 기다리지 않고 넘치면 429 + Retry-After 2다. gateway(12401·12407) 상한과 같은 값이며
    # gateway를 지나지 않는 관리 BFF·공개 BFF가 한꺼번에 불러도 DB 풀을 이 경로가 다 쓰지 않는다.
    app.state.fuel_history_running = {lane: 0 for lane in FUEL_HISTORY_MAX_RUNNING}
    @app.exception_handler(HTTPException)
    async def problem_json_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        # RFC 7807 (ADR-005): every error response uses the same shape,
        # regardless of which route raised it. `detail` is kept so existing
        # clients reading `payload.detail` still work.
        # `code`는 CodedHTTPException에만 있는 가산 확장이다(ADR-013 개정 2026-11-24). 없으면 본문이 예전과 같다.
        # 공용 `ProblemException`(앱 `CodedHTTPException`·`secret_key_missing_problem()` 등)의 `code`를 싣는다.
        code = exc.code if isinstance(exc, ProblemException) else None
        if code is not None:
            # 503 사유가 응답 detail에만 있고 로그에는 status만 남던 문제(감사 T23-10).
            logger.warning("problem response status=%s code=%s path=%s detail=%s",
                           exc.status_code, code, _log_target(request.url.path), exc.detail)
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

    # 2026-10-02 사고(ADR-012): /v1/admin/backups*가 인증 없이 공개됐다.
    # 모든 /v1/admin/*·/v1/forest/admin/* 경로는 관리자 토큰을 요구한다.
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
        if path.lower().startswith(ADMIN_PATH_PREFIXES):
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
        retry_after_header = {
            "description": "다시 조회하기 전에 기다릴 초",
            "schema": {"type": "integer", "minimum": 0},
        }
        documented_errors = {
            ("/v1/forest/fuel/nearby", "post"): (400, 429),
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
            # 내부 서비스 export는 토큰·접속 주소가 맞지 않으면 경로를 숨기고(404), 근거 수집이
            # 이력 없음·실패·stale이면 503이다(ADR-013).
            ("/v1/service/exports/fuel-stations", "get"): (404, 503),
            ("/v1/service/exports/rest-areas", "get"): (404, 503),
            ("/v1/service/exports/rest-area-fuel-prices", "get"): (404, 503),
            ("/v1/service/exports/rest-area-food", "get"): (404, 503),
            ("/v1/service/exports/highway-incidents/active", "get"): (404, 503),
            # 일시 DB 불가(pool·접속·PG 기동 중)는 export 경로에서 503 TRANSIENT_DB다(ADR-013 개정 2026-11-24).
            ("/v1/service/exports/source-features/{dataset}", "get"): (404, 503),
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
                if (path.startswith(("/v1/admin/", "/v1/forest/admin/"))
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
                    "fuel-api(12407)의 /v1/forest/fuel/places도 같은 header를 주고 CORS Access-Control-Expose-Headers로 "
                    "노출한다. forest-api(12401)에는 CORS가 없어 다른 출처 브라우저는 읽을 수 없다."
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
            lambda: session.scalar(select(exists().where(
                ForestCollectionState.last_success_at.is_not(None))))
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
        )

    router = APIRouter()

    from app.services.address_refresh import address_summary

    @router.get("/forest/admin/address-refresh", response_model=AddressRefreshSummary,
                dependencies=[Depends(require_admin_token)])
    def address_refresh_summary() -> AddressRefreshSummary:
        # sync endpoint는 FastAPI threadpool에서 실행된다.
        return AddressRefreshSummary(**address_summary(resolved_settings))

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
        kind: str | None = Query(default=None, description="fuel_station, rest_area, highway_incident 중 하나. 돌발은 최근 24시간 최신 저장 관측"),
        kinds: str | None = Query(default=None, max_length=280, description="지도 종류를 쉼표로 구분해 한 요청으로 조회"),
        limit: int = Query(default=1000, ge=1, le=5000, description=(
            "반환할 최대 개수(backend 기본 1000, 최대 5000). 공개 gateway(forest-api 12401, fuel-api 12407)는 "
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
        supported = {"fuel_station", "rest_area", "highway_incident"}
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
                page_key = (stamp, selected_kind, requested_kinds, limit, zoom, include_sources, include_unlocated,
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
                    RestAreaReference: [RestAreaReference.name, RestAreaReference.route_name],
                    HighwayIncidentSnapshot: [HighwayIncidentSnapshot.point_name, HighwayIncidentSnapshot.route_no, HighwayIncidentSnapshot.route_name, HighwayIncidentSnapshot.message],
                }[model]
                conditions.append(or_(*(field.icontains(query.strip(), autoescape=True) for field in fields)))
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
                "rest_area": RestAreaReference,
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
                    "fuel_station": FuelStation,
                    "rest_area": RestAreaReference,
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
                requested_kinds, coordinate_conditions, read_at, per_kind_limit,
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
        visible_items = items[:limit]
        source_models = {"fuel_station": FuelStation, "rest_area": RestAreaReference, "highway_incident": HighwayIncidentSnapshot}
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

    @router.get("/admin/backups", response_model=BackupListResponse, dependencies=[Depends(require_admin_token)])
    async def admin_backups() -> BackupListResponse:
        items = await list_backups(resolved_settings.backup_dir)
        return BackupListResponse(
            items=[BackupFile(filename=item.filename, size_bytes=item.size_bytes, created_at=item.created_at) for item in items]
        )

    @router.post("/admin/backups", response_model=BackupFile, status_code=201, dependencies=[Depends(require_admin_token)])
    async def admin_create_backup(request: Request) -> BackupFile:
        async with request.app.state.maintenance_lock:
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
    ) -> BackupRestoreResponse:
        if not file.filename or not file.filename.lower().endswith(".dump"):
            raise HTTPException(status_code=400, detail=".dump 형식의 PostgreSQL 백업만 복원할 수 있습니다.")
        if resolved_settings.enable_scheduler:
            raise HTTPException(
                status_code=409,
                detail="수집 scheduler가 실행 중입니다. 5분 데이터 연속성을 위해 유지보수 창에서 scheduler를 중지한 뒤 복원하세요.",
            )
        async with request.app.state.maintenance_lock:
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

    # `/health` stays unversioned (kor-travel-map convention: health/version are
    # fixed, everything else is versioned). All other routes live under `/v1`
    # (ADR-005) -- a clean-cut, no legacy unprefixed alias.
    app.include_router(router, prefix="/v1")
    app.include_router(build_admin_settings_router(
        resolved_settings, get_db, require_admin_token,
        lambda: refresh_provider_keys_safely(app, force=True),
    ), prefix="/v1")
    app.include_router(build_source_feature_router(get_db), prefix="/v1")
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


app = create_app()
