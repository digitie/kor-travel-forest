"""관리자 설정 API: provider 키 상태·쓰기와 관리 화면 로그인 기록(`/v1/admin/settings`, `/v1/admin/auth-events`).

모든 경로는 `/v1/admin/*`라 `app.main`의 관리자 토큰 미들웨어가 먼저 닫고(토큰 미설정·32바이트 미만·불일치면 404 —
fail-closed), 역할(`app/core/admin_roles.py`)이 모자라면 403이다. 라우트 의존성(`require_admin_token`)이 같은 판정을 한
번 더 한다. 읽기는 viewer, 설정 쓰기는 admin, 로그인 기록 POST는 BFF 시스템 호출이라 토큰만 본다. 행위자(`updated_by`·감사 actor)는
토큰이 맞은 요청의 `X-Kor-Travel-Forest-Actor`(관리 BFF가 싣는 세션 사용자)만 믿는다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from kortravelcommon.admin_checks import CheckRegistry, CheckResult
from kortravelcommon.provider_keys import AsyncProviderKeys
from kortravelcommon.provider_keys.api import (
    PROVIDER_KEY_ERRORS,
    ProviderKeySettings,
    ProviderKeyUpdate,
    provider_key_problem,
    provider_key_settings,
)
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import admin_roles, ops_live
from app.core.config import Settings
from app.core.time_utils import serialize_utc
from app.models import AdminAuthEvent
from app.schemas import (
    AdminIdentity,
    AuthEventCreate,
    AuthEventPage,
    AuthEventRecord,
)
from app.services.auth_events import AUTH_EVENT_PAGE_MAX, list_auth_events, record_auth_event


def _actor(request: Request) -> str:
    """관리 BFF는 세션 사용자를 퍼센트 인코딩해 싣는다(한글 이름도 HTTP 헤더에 실을 수 있게). 표시용으로 되돌린다."""
    return unquote(ops_live.actor_from(request))[:ops_live.MAX_ACTOR_CHARS]


def _auth_event(event: AdminAuthEvent) -> AuthEventRecord:
    return AuthEventRecord(id=str(event.id), at=serialize_utc(event.at), type=event.event_type, outcome=event.outcome,
                           username=event.username, reason=event.reason, client=event.client)


def build_admin_settings_router(
    settings: Settings, get_db: Callable[..., Any], require_admin_token: Callable[..., None],
    keys: AsyncProviderKeys,
) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_admin_token)])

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

    @router.get("/admin/settings", response_model=ProviderKeySettings)
    async def get_admin_settings() -> ProviderKeySettings:
        try:
            return provider_key_settings(keys, await keys.statuses())
        except PROVIDER_KEY_ERRORS as exc:
            raise provider_key_problem(exc) from None

    @router.patch("/admin/settings", response_model=ProviderKeySettings)
    async def update_admin_settings(body: ProviderKeyUpdate, request: Request) -> ProviderKeySettings:
        try:
            return provider_key_settings(keys, await keys.save(body.provider_keys, actor=_actor(request)))
        except PROVIDER_KEY_ERRORS as exc:
            raise provider_key_problem(exc) from None

    @router.get("/admin/auth-events", response_model=AuthEventPage)
    async def list_admin_auth_events(
        limit: int = Query(default=50, ge=1, le=AUTH_EVENT_PAGE_MAX),
        before_id: int | None = Query(default=None, ge=1, description="이 id보다 오래된 기록부터(최신순 다음 쪽)"),
        session: AsyncSession = Depends(get_db),
    ) -> AuthEventPage:
        rows, next_before_id = await list_auth_events(session, limit=limit, before_id=before_id)
        return AuthEventPage(items=[_auth_event(row) for row in rows], next_before_id=next_before_id)

    @router.post("/admin/auth-events", response_model=AuthEventRecord, status_code=201)
    async def create_admin_auth_event(
        body: AuthEventCreate, session: AsyncSession = Depends(get_db),
    ) -> AuthEventRecord:
        event = await record_auth_event(
            session, event_type=body.type, outcome=body.outcome, username=body.username, reason=body.reason,
            client=body.client, retention_days=settings.admin_auth_event_retention_days,
        )
        return _auth_event(event)

    return router
