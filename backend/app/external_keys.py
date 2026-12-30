"""Forest의 외부 읽기 키. 자체 지도·관리 BFF·내보내기와 서로 자격을 빌려 쓰지 않는다."""

from collections.abc import Callable
from datetime import datetime, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Request
from kortravelcommon.callers import PUBLIC_READ
from kortravelcommon.external_keys.api import (
    PublicApiKeyIssue, PublicApiKeyIssued, PublicApiKeyItem, PublicApiKeyUpdate,
    PublicApiKeyUsageItem, issued_item, key_item, usage_items,
)
from kortravelcommon.external_keys.runtime import ApiKeyRejected, PublicApiKeys
from kortravelcommon.external_keys.store import (
    PublicApiKeyNotEditable, issue_public_api_key, list_public_api_keys,
    public_api_key_usage, revoke_public_api_key, update_public_api_key,
)
from kortravelcommon.ops.request_log import route_template
from kortravelcommon.service_tokens import ServiceKey, ServiceTokenRejected, require_usable_service_keys
from kortravelcommon.web.external_keys import ExternalReadPolicy, public_api_key_rejection
from kortravelcommon.web.service_tokens import check_service_token
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core.admin_headers import ROLES_HEADER
from app.core.config import Settings
from app.core.ops_live import actor_from
from app.core.time_utils import now_utc
from app.db.external_keys import TABLES
from app.models import RuntimeSettingAudit
from app.service_exports import SERVICE_TOKEN_HEADER, service_keys

POLICY = ExternalReadPolicy("forest", frozenset({
    "/v1/public/map", "/v1/public/search", "/v1/public/sources",
    "/v1/public/places/{place_id}", "/v1/public/trails/{trail_id}",
}))
MAP_HEADER = "X-Kor-Travel-Forest-Map-Token"
ADMIN_KEYS = "/v1/admin/public-api-keys"


def read_access(engine: AsyncEngine, settings: Settings):
    gateway = ServiceKey("forest-map", settings.forest_map_read_credential, settings.forest_map_read_credential_next,
                         actor="service:forest-map", scopes=["forest:map:read"])
    services = [*service_keys(settings), gateway]
    require_usable_service_keys(services)
    reserved = [ServiceKey("admin", settings.forest_admin_write_token, strict=False),
                ServiceKey("metrics", settings.forest_metrics_token, strict=False)]
    if any(gateway.sha256 & key.sha256 for key in reserved):
        raise ValueError("지도 읽기 토큰은 관리·계측 토큰과 달라야 합니다.")
    keys = PublicApiKeys(engine, TABLES, server_keys=[*services, *reserved])

    async def verify(request: Request) -> None:
        if (getattr(request.state, "admin_headers_present", False)
                or SERVICE_TOKEN_HEADER in request.headers or "authorization" in request.headers):
            raise HTTPException(403, "다른 서비스의 인증을 함께 쓸 수 없습니다.")
        if MAP_HEADER in request.headers:
            if request.method not in {"GET", "HEAD"} or route_template(request.scope) not in POLICY.paths:
                raise HTTPException(403, "지도 읽기 경로가 아닙니다.")
            if POLICY.presented(request):
                raise HTTPException(403, "지도 인증과 외부 키를 함께 쓸 수 없습니다.")
            try:
                check_service_token(request, [gateway], header=MAP_HEADER, scope="forest:map:read")
            except ServiceTokenRejected:
                raise HTTPException(401, "지도 인증을 확인할 수 없습니다.") from None
            return
        try:
            POLICY.check(request, keys)
        except ApiKeyRejected as exc:
            raise public_api_key_rejection(exc) from None
        request.state.external_read = True

    return keys, verify


def build_key_router(keys: PublicApiKeys, get_db: Callable, require_admin: Callable) -> APIRouter:
    async def admin(request: Request) -> None:
        require_admin(request)
        # 예전 단일 관리자 개발 환경에서도 발급·조회에는 명시적 역할을 요구한다.
        if ROLES_HEADER not in request.headers or SERVICE_TOKEN_HEADER in request.headers or "authorization" in request.headers:
            raise HTTPException(403, "관리자 역할이 필요합니다.")
        if request.app.state.engine.dialect.name != "postgresql":
            raise HTTPException(503, "외부 키는 PostgreSQL에서만 관리할 수 있습니다.")

    router = APIRouter(prefix=ADMIN_KEYS, dependencies=[Depends(admin)], tags=["admin"])

    async def save(db: AsyncSession, request: Request, action: str, key_id: str, changes: dict | None = None):
        db.add(RuntimeSettingAudit(at=now_utc(), actor=actor_from(request), action=f"public_key.{action}",
                                   payload={"id": key_id, "changes": changes or {}}))
        await db.commit()
        await keys.refresh()

    @router.get("")
    async def listing(db: AsyncSession = Depends(get_db)) -> list[PublicApiKeyItem]:
        return [key_item(row) for row in await list_public_api_keys(db, TABLES)]

    @router.post("", status_code=201)
    async def issue(request: Request, body: PublicApiKeyIssue, db: AsyncSession = Depends(get_db)) -> PublicApiKeyIssued:
        if body.scopes != [PUBLIC_READ]:
            raise HTTPException(422, "공개 읽기만 허용합니다.")
        try:
            issued = await issue_public_api_key(db, TABLES, created_by=actor_from(request), **body.model_dump())
        except ValueError:
            raise HTTPException(422, "이름·한도·만료일·사이트를 확인하세요.") from None
        result = issued_item(issued)
        await save(db, request, "issue", result.item.id)
        return result

    @router.patch("/{key_id}")
    async def change(request: Request, key_id: UUID, body: PublicApiKeyUpdate,
                     db: AsyncSession = Depends(get_db)) -> PublicApiKeyItem:
        try:
            changed = await update_public_api_key(db, TABLES, str(key_id), body.changes)
        except PublicApiKeyNotEditable:
            raise HTTPException(409, "폐기했거나 만료된 키입니다.") from None
        except ValueError:
            raise HTTPException(422, "한도·만료일·사이트를 확인하세요.") from None
        if changed is None:
            raise HTTPException(404, "키를 찾을 수 없습니다.")
        await save(db, request, "change", str(key_id), changed.changed)
        return key_item(changed.after)

    @router.delete("/{key_id}")
    async def revoke(request: Request, key_id: UUID, db: AsyncSession = Depends(get_db)) -> PublicApiKeyItem:
        row = await revoke_public_api_key(db, TABLES, str(key_id), revoked_by=actor_from(request))
        if row is None:
            raise HTTPException(404, "키를 찾을 수 없거나 이미 폐기했습니다.")
        await save(db, request, "revoke", str(key_id))
        return key_item(row)

    @router.get("/{key_id}/usage")
    async def usage(key_id: UUID, db: AsyncSession = Depends(get_db)) -> list[PublicApiKeyUsageItem]:
        since = datetime.now(ZoneInfo("Asia/Seoul")).date() - timedelta(days=29)
        return usage_items(await public_api_key_usage(db, TABLES, key_id=str(key_id), since=since))

    return router
