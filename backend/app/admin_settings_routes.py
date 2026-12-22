"""관리자 설정 API: provider 키 상태·쓰기와 관리 화면 로그인 기록(`/v1/admin/settings`, `/v1/admin/auth-events`).

모든 경로는 `/v1/admin/*`라 `app.main`의 관리자 토큰 미들웨어가 먼저 닫고(토큰 미설정·32바이트 미만·불일치면 404 —
fail-closed), 역할(`app/core/admin_roles.py`)이 모자라면 403이다. 라우트 의존성(`require_admin_token`)이 같은 판정을 한
번 더 한다. 읽기는 viewer, 설정 쓰기는 admin, 로그인 기록 POST는 BFF 시스템 호출이라 토큰만 본다. 행위자(`updated_by`·감사 actor)는
토큰이 맞은 요청의 `x-forest-admin-actor`(관리 BFF가 싣는 세션 사용자)만 믿는다.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from kortravelcommon.admin_checks import CheckRegistry, CheckResult
from kortravelcommon.secrets import SecretKeyMissing, secret_key_missing_problem
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import admin_roles, ops_live
from app.core.config import Settings
from app.core.time_utils import serialize_utc
from app.models import AdminAuthEvent
from app.schemas import (
    AdminIdentity,
    AdminSettingsResponse,
    AdminSettingsUpdate,
    AuthEventCreate,
    AuthEventPage,
    AuthEventRecord,
    ProviderKeySetting,
    SecretStatus,
)
from app.services import runtime_settings


def _actor(request: Request) -> str:
    """관리 BFF는 세션 사용자를 퍼센트 인코딩해 싣는다(한글 이름도 HTTP 헤더에 실을 수 있게). 표시용으로 되돌린다."""
    return unquote(ops_live.actor_from(request))[:ops_live.MAX_ACTOR_CHARS]


def _auth_event(event: AdminAuthEvent) -> AuthEventRecord:
    return AuthEventRecord(id=str(event.id), at=serialize_utc(event.at), type=event.event_type, outcome=event.outcome,
                           username=event.username, reason=event.reason, client=event.client)


def build_admin_settings_router(
    settings: Settings, get_db: Callable[..., Any], require_admin_token: Callable[..., None],
    refresh_provider_keys: Callable[[], Awaitable[None]],
) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_admin_token)])

    async def settings_response(session: AsyncSession, *, after_write: bool = False) -> AdminSettingsResponse:
        if not after_write and not runtime_settings.loaded(settings):
            # 이 프로세스가 아직 저장값을 읽지 못했다 — 키는 비어 있다(env로 대신하지 않음). 상태가 "정상"으로 보이지 않게
            # 한 번 더 읽어 보고, 그래도 못 읽으면 상태 대신 503이다.
            await refresh_provider_keys()
            if not runtime_settings.loaded(settings):
                raise HTTPException(status_code=503, detail="제공기관 키 설정을 아직 읽지 못했습니다. 잠시 뒤 다시 시도하세요.")
        statuses = await runtime_settings.provider_key_statuses(session, settings)
        writable = runtime_settings.cipher(settings) is not None
        return AdminSettingsResponse(writable=writable, provider_keys=[
            ProviderKeySetting(
                key=item.key.name, label=item.key.label, env_var=item.key.env_var, source=item.source,
                status=SecretStatus(**item.status.to_dict()),
                updated_at=item.updated_at, updated_by=item.updated_by,
            )
            for item in statuses
        ])

    @router.post("/admin/api-checks/{check_id}")
    async def run_admin_check(
        check_id: str,
        session: AsyncSession = Depends(get_db),
    ) -> CheckResult:
        """서버에서 허용한 읽기 전용 점검만 실행한다."""

        async def database() -> bool:
            return await session.scalar(text("SELECT 1")) == 1

        try:
            return await CheckRegistry({"database": database}).run(check_id)
        except KeyError:
            raise HTTPException(status_code=404, detail="등록되지 않은 점검입니다.") from None

    @router.get("/admin/me", response_model=AdminIdentity)
    async def get_admin_identity(request: Request) -> AdminIdentity:
        """토큰·역할 판정을 지난 요청의 행위자와 역할(관리 미들웨어가 `request.state.admin_roles`에 둔다)."""
        return AdminIdentity(actor=_actor(request),
                             roles=admin_roles.role_labels(getattr(request.state, "admin_roles", frozenset())))

    @router.get("/admin/settings", response_model=AdminSettingsResponse)
    async def get_admin_settings(session: AsyncSession = Depends(get_db)) -> AdminSettingsResponse:
        return await settings_response(session)

    @router.patch("/admin/settings", response_model=AdminSettingsResponse)
    async def update_admin_settings(
        body: AdminSettingsUpdate, request: Request, session: AsyncSession = Depends(get_db),
    ) -> AdminSettingsResponse:
        try:
            writes, clear = runtime_settings.normalize_update(body.provider_keys, body.clear_provider_keys)
        except runtime_settings.InvalidSettingsUpdate as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        try:
            await runtime_settings.update_provider_keys(
                session, secret_cipher=runtime_settings.cipher(settings), writes=writes, clear=clear,
                actor=_actor(request),
            )
        except SecretKeyMissing:
            await session.rollback()
            # 공용 계약(AC-16): key가 없으면 비밀값 쓰기는 503 `SECRET_KEY_MISSING`(읽기·상태는 그대로).
            raise secret_key_missing_problem(
                f"암호화 key({runtime_settings.CREDENTIAL_KEY_ENV})가 설정되지 않아 제공기관 키를 저장할 수 없습니다.",
            ) from None
        # 이 프로세스는 바로 적용한다. 다른 API 프로세스·Dagster는 다음 확인(최대 REFRESH_TTL_SECONDS)에 적용한다.
        await refresh_provider_keys()
        # 저장은 이미 커밋됐다 — 뒤이은 확인이 실패해도 저장 실패(503)로 보이지 않게 상태를 그대로 돌려준다.
        return await settings_response(session, after_write=True)

    @router.get("/admin/auth-events", response_model=AuthEventPage)
    async def list_admin_auth_events(
        limit: int = Query(default=50, ge=1, le=runtime_settings.AUTH_EVENT_PAGE_MAX),
        before_id: int | None = Query(default=None, ge=1, description="이 id보다 오래된 기록부터(최신순 다음 쪽)"),
        session: AsyncSession = Depends(get_db),
    ) -> AuthEventPage:
        rows, next_before_id = await runtime_settings.list_auth_events(session, limit=limit, before_id=before_id)
        return AuthEventPage(items=[_auth_event(row) for row in rows], next_before_id=next_before_id)

    @router.post("/admin/auth-events", response_model=AuthEventRecord, status_code=201)
    async def create_admin_auth_event(
        body: AuthEventCreate, session: AsyncSession = Depends(get_db),
    ) -> AuthEventRecord:
        event = await runtime_settings.record_auth_event(
            session, event_type=body.type, outcome=body.outcome, username=body.username, reason=body.reason,
            client=body.client, retention_days=settings.admin_auth_event_retention_days,
        )
        return _auth_event(event)

    return router
