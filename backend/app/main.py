from __future__ import annotations

import asyncio
import logging
import traceback
from collections.abc import AsyncIterator
from contextlib import aclosing, asynccontextmanager
from contextlib import suppress
from http import HTTPStatus

from fastapi import APIRouter, Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse
from kortravelcommon.health import ProbeFailure, bounded_probe
from kortravelcommon.validation import safe_validation_errors
from kortravelcommon.web.security_headers import apply_security_headers
from starlette.middleware.trustedhost import TrustedHostMiddleware
from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core import admin_roles, ops_console, ops_live, ops_rest
from app.admin_settings_routes import build_admin_settings_router
from app.core.config import Settings, get_settings
from app.core.log_redaction import install_request_log_redaction
from app.core.read_timing import ReadTimingMiddleware
from app.core.export_guard import ExportTransientDbMiddleware
from app.core.problems import SERVICE_EXPORT_PATH_PREFIX, problem_body
from kortravelcommon.web.problems import ProblemException
from app.services import runtime_settings
from app.db.ops_console_restore import reset_restored_ledger
from app.db.session import ALEMBIC_HEAD, create_engine_and_session_factory, init_database
from app.public_api import build_public_router
from app.service_exports import build_service_export_router
from app.service_places import build_service_place_router
from app.services.source_feature_routes import build_source_feature_router
from app.models import ForestCollectionState
from app.schemas import (
    BackupFile,
    BackupListResponse,
    BackupRestoreResponse,
    HealthResponse,
    ProviderStatusResponse,
)
from app.services.startup_warmup import run_startup_warmup
from app.services.provider_status import provider_status
from app.services.backup_restore import (
    backup_path_for_download,
    create_backup,
    list_backups,
    remove_backup,
    restore_backup,
    save_uploaded_backup,
)
from app.services.upstream_errors import sanitize_upstream_error

logger = logging.getLogger(__name__)


class _RedactExceptionLogFilter(logging.Filter):
    """예외 로그의 traceback에서 `str(exc)` 원문을 빼고 공용 sanitizer를 거친 글만 남긴다.

    route 예외(Starlette ServerErrorMiddleware가 다시 던져 uvicorn이 `uvicorn.error`로 남긴다)의 원문에는
    serviceKey가 들어갈 수 있다. 스택 프레임(파일·줄·소스)은 그대로 두고 예외 문장만 `sanitize_upstream_error`로 바꾼다. logger filter라 어떤 handler·formatter보다 먼저 적용된다.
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


#: 예외 traceback을 남기는 logger — 이 모듈과, uvicorn이 route 예외를 남기는 logger.
_REDACTED_EXCEPTION_LOGGERS = (__name__, "uvicorn.error")


def _install_exception_log_redaction(settings: Settings) -> None:
    secrets_to_hide = tuple(
        secret
        for secret in (settings.data_go_kr_service_key,
                       # 관리자 설정의 provider 키(env 원래 값 + DB 덮어쓰기 값).
                       *runtime_settings.secret_values(settings))
        if secret
    )
    for name in _REDACTED_EXCEPTION_LOGGERS:
        target = logging.getLogger(name)
        for existing in [item for item in target.filters if isinstance(item, _RedactExceptionLogFilter)]:
            target.removeFilter(existing)
        target.addFilter(_RedactExceptionLogFilter(secrets_to_hide))
    install_request_log_redaction(secrets_to_hide)


# 관리자 토큰 미들웨어가 닫는 경로 접두어.
# /v1/ops/*는 공용 운영 콘솔(`app/core/ops_live.py`) — HTTP는 관리 BFF 전용이다. WS `/v1/ops/live`는 HTTP 미들웨어를
# 지나지 않고 `Origin` 허용 목록 + ticket으로 닫힌다(공개 gateway도 그 한 경로만 연다).
ADMIN_PATH_PREFIXES = ("/v1/admin", ops_live.OPS_PREFIX)
ADMIN_NOT_FOUND_DETAIL = "사용할 수 없는 관리자 경로입니다."
ADMIN_FORBIDDEN_DETAIL = "이 작업을 할 수 있는 관리 역할이 없습니다."


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    _install_exception_log_redaction(resolved_settings)
    engine, session_factory = create_engine_and_session_factory(resolved_settings.database_url)
    # 운영 콘솔 실시간 채널·Dagster 브리지(PR②). 설정이 없으면 live는 꺼진 채 경로만 있다(OpenAPI 고정).
    ops_runtime = ops_live.OpsRuntime(resolved_settings, fallback_engine=engine)
    ops_api = ops_rest.OpsRest(ops_runtime)
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # 운영 콘솔 관측 기록(요청·호출·로그)을 가장 먼저 열고 가장 나중에 닫는다 — 기동·종료 중 경고도 남는다.
        # 실시간 hub·브리지는 그 안쪽 — 종료 때 앱보다 나중, 관측 기록보다 먼저 닫는다.
        # 셋이 함께 쓰는 engine은 가장 바깥에서 닫는다.
        async with (aclosing(ops_runtime), ops_console.api_lifespan(resolved_settings, ops_runtime.engine),
                    ops_live.ops_lifespan(ops_runtime), aclosing(ops_api), _app_lifespan(app)):
            yield

    async def refresh_provider_keys(app: FastAPI, *, force: bool) -> None:
        """관리자 설정의 provider 키 DB 값을 다시 읽어 `resolved_settings`에 제자리 적용한다(`runtime_settings`).

        모든 서비스가 같은 `Settings` 객체를 호출 때 읽으므로 키 교체는 재시작 없이 반영된다.
        """
        was_withheld = runtime_settings.withheld(resolved_settings)
        changed = await runtime_settings.refresh(resolved_settings, session_factory, force=force)
        withheld_flipped = was_withheld != runtime_settings.withheld(resolved_settings)
        if not changed and not withheld_flipped:
            return
        _install_exception_log_redaction(resolved_settings)
        ops_console.remember_secrets(runtime_settings.secret_values(resolved_settings))
        logger.info("provider_keys_applied changed=%s", ",".join(sorted(changed)))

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
        startup_warmup_task = None
        app.state.provider_key_task = asyncio.create_task(provider_key_refresh_loop(app))
        try:
            # yield 전에는 기다리지 않는다(task만 만든다 — 포트 개방을 늦추지 않는다).
            if engine.dialect.name == "postgresql":
                startup_warmup_task = asyncio.create_task(run_startup_warmup(engine))
            yield
        finally:
            app.state.provider_key_task.cancel()
            with suppress(asyncio.CancelledError):
                await app.state.provider_key_task
            if startup_warmup_task is not None:
                startup_warmup_task.cancel()
                with suppress(asyncio.CancelledError):
                    await startup_warmup_task
            await engine.dispose()

    app = FastAPI(
        title=resolved_settings.app_name,
        lifespan=lifespan,
        docs_url="/docs" if resolved_settings.enable_api_docs else None,
        redoc_url="/redoc" if resolved_settings.enable_api_docs else None,
        openapi_url="/openapi.json" if resolved_settings.enable_api_docs else None,
    )

    @app.exception_handler(HTTPException)
    async def problem_json_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
        # RFC 7807 (ADR-005): every error response uses the same shape,
        # regardless of which route raised it. `detail` is kept so existing
        # clients reading `payload.detail` still work.
        # `code`는 CodedHTTPException에만 있는 가산 확장이다(ADR-013 개정 2026-11-24). 없으면 본문이 예전과 같다.
        # 공용 `ProblemException`(앱 `CodedHTTPException`·`secret_key_missing_problem()` 등)의 `code`를 싣는다.
        code = exc.code if isinstance(exc, ProblemException) else None
        if code is not None:
            # 503 사유가 응답 detail에만 있고 로그에는 status만 남던 문제.
            logger.warning("problem response status=%s code=%s path=%s detail=%s",
                           exc.status_code, code, request.url.path, exc.detail)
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
                "detail": safe_validation_errors(exc.errors(), request=request),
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
    # 모든 /v1/admin/* 경로는 관리자 토큰을 요구한다.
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
                        "EXPORT_NO_HISTORY·EXPORT_BUSY·EXPORT_PREPARE_TIMEOUT·"
                        "TRANSIENT_DB이며 Retry-After(초) 헤더를 함께 준다."
                    ),
                },
            },
        }
        documented_errors = {
            ("/v1/admin/backups", "get"): (404,),
            ("/v1/admin/backups", "post"): (404, 503),
            ("/v1/admin/backups/{filename}", "get"): (400, 404),
            ("/v1/admin/backups/restore", "post"): (400, 404, 409, 503),
            ("/v1/admin/me", "get"): (404,),
            ("/v1/admin/settings", "get"): (404,),
            ("/v1/admin/settings", "patch"): (404, 503),
            ("/v1/admin/auth-events", "get"): (404,),
            ("/v1/admin/auth-events", "post"): (404,),
            # 내부 서비스 export는 토큰·접속 주소가 맞지 않으면 경로를 숨기고(404), 근거 수집이
            # 이력 없음·실패·stale이면 503이다(ADR-013).
            # 일시 DB 불가(pool·접속·PG 기동 중)는 export 경로에서 503 TRANSIENT_DB다(ADR-013 개정 2026-11-24).
            ("/v1/service/exports/source-features/{dataset}", "get"): (404, 503),
            **{(f"/v1/public/{path}", "get"): (429, 503) for path in (
                "map", "search", "sources", "places/{place_id}", "trails/{trail_id}")},
            ("/v1/service/exports/places", "get"): (404, 503),
            ("/v1/service/exports/places/search", "get"): (404, 503),
            ("/v1/service/exports/places/batch", "get"): (404, 503),
            ("/v1/service/exports/places/containing", "get"): (404, 503),
            ("/v1/service/exports/places/{place_id}", "get"): (404, 503),
        }
        for path, path_item in schema.get("paths", {}).items():
            for method, operation in path_item.items():
                if not isinstance(operation, dict) or "responses" not in operation:
                    continue
                codes = [code for code in operation["responses"] if str(code).startswith(("4", "5"))]
                codes.extend(str(code) for code in documented_errors.get((path, method), ()))
                if (path.startswith("/v1/admin/")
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
                    export_unavailable = code == "503" and path.startswith(SERVICE_EXPORT_PATH_PREFIX)
                    operation["responses"][code] = {
                        "description": "요청 검증 오류" if code == "422" else (
                            "현재 집합을 낼 수 없거나 잠시 준비할 수 없음. 선택 확장 code와 Retry-After를 본다"
                            if export_unavailable else "애플리케이션 오류"),
                        "content": {
                            "application/problem+json": {
                                "schema": {"$ref": "#/components/schemas/ProblemDetails"}
                            }
                        },
                    }
                    if export_unavailable:
                        operation["responses"][code]["headers"] = {"Retry-After": {
                            "schema": {"type": "integer", "minimum": 1},
                            "description": "다시 요청하기 전 기다릴 초. 본문 code가 있을 때 함께 준다.",
                        }}
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi

    def get_session_factory(request: Request) -> async_sessionmaker[AsyncSession]:
        return request.app.state.session_factory

    async def get_db(
        session_factory: async_sessionmaker[AsyncSession] = Depends(get_session_factory),
    ) -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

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

    @router.get("/forest/providers", response_model=ProviderStatusResponse)
    async def forest_providers(request: Request, session: AsyncSession = Depends(get_db)) -> ProviderStatusResponse:
        return await provider_status(session, request.app.state.settings)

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
                detail="Dagster 수집이 켜져 있습니다. 유지보수 창에서 수집을 멈추고 ENABLE_SCHEDULER=false로 다시 시작한 뒤 복원하세요.",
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
    # 공개 지도. 로그인 없이 읽는다. 공개 gateway는 이 경로만 넘긴다.
    app.include_router(build_public_router(get_db, get_session_factory), prefix="/v1")
    # 내부 서비스 일괄 export(ADR-013) — 서비스 토큰과 접속한 쪽의 주소(peer, 기본 loopback)로 닫힌다.
    app.include_router(build_service_export_router(resolved_settings, get_db), prefix="/v1")
    app.include_router(build_service_place_router(resolved_settings, get_db), prefix="/v1")
    # 공용 운영 콘솔 `{ops}`(capabilities·WS live·polling).
    app.include_router(ops_live.build_ops_router(
        ops_runtime, not_found_detail=ADMIN_NOT_FOUND_DETAIL,
        rest_capabilities=ops_rest.CAPABILITIES if ops_api.enabled else (),
        actions=tuple(ops_rest.TIERS) if ops_api.enabled else (),
    ), prefix=ops_live.OPS_PREFIX)
    app.include_router(ops_rest.build_router(ops_api, ops_runtime, not_found_detail=ADMIN_NOT_FOUND_DETAIL),
                       prefix=ops_live.OPS_PREFIX)

    return app


app = create_app()
