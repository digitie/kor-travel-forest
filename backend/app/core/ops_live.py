# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""공용 운영 콘솔 `{ops}` = `/v1/ops` — capabilities·실시간 채널(WS·polling)·브리지 수명(OPS-CONSOLE-ADOPT PR②).

정본: kor-travel-common `docs/architecture/ops-console.md` §4.1(경로)·§4.2(envelope)·§5(WS)·§10.1(scope), ADR-022.
프리미티브는 common `kortravelcommon.ops.live`(`LiveHub`·`build_live_router`)가 갖고, 여기는 forest 몫만 둔다.

- **인증(REST·polling)**: 관리 BFF가 이미 쓰는 `x-forest-admin-token`. `/v1/ops`는 `app.main`의 관리자 경로 미들웨어
  (`ADMIN_PATH_PREFIXES`)에도 들어 있어 토큰 없는 요청은 다른 관리자 경로처럼 404다. 라우트 의존성이 같은 판정을 한 번
  더 한다(정본). 주체는 BFF가 싣는 `x-forest-admin-actor`(세션 사용자 이름의 해시)의 **HMAC**(`u_…`)이고 원문 이름은 남기지
  않는다(§10 — ticket payload는 base64라 proxy 로그에 보일 수 있다). 관리자 역할이 하나라 scope는 `ops:read`·`ops:logs`·
  `ops:metrics` 셋 다.
- **WS `/v1/ops/live`**: 브라우저가 API origin에 직접 붙는다(설계 Q1 — 공개 gateway 12401의 `location = /v1/ops/live`만
  열린다). HTTP 미들웨어(관리자 토큰 판정 포함)는 WebSocket scope를 지나치므로 경계는 `Origin` 허용 목록
  (`KT_OPS_LIVE_ALLOWED_ORIGINS`, accept 전 HTTP 403)과 BFF가 발급한 30초 1회용 ticket(`Sec-WebSocket-Protocol`)이다.
  ticket은 API가 발급하지 않는다(`issue_tickets=False` — 세션이 BFF에 있다).
- **ticket 키**: 전용 비밀 `KT_OPS_LIVE_TICKET_SECRET`(32바이트 이상, 쉼표 = 교체 목록). `<…>` 자리표시자·관리자 토큰과
  같은 값은 거부한다(ticket은 브라우저에 보이므로 서명 키가 관리자 쓰기 경계 비밀과 엮이면 안 된다 — 관리자 토큰에서
  파생하지도 않는다). 비밀 또는 허용 origin이 없으면 실시간 채널이 꺼진다: capabilities에 `live`가 없고 live 경로는 404,
  WS는 403. 경로는 설정과 무관하게 늘 있다(OpenAPI가 환경마다 달라지지 않게).
- **topic**: 실제로 내는 것만 — `log.tail`(PR① `OpsLogHandler`), 브리지가 켜졌으면 `dagster.run`·`dagster.step`·
  `dagster.run_log`(휘발)·`failure.signature`.
- **원장 교체 감시**: 원장이 바뀌면 Common tailer와 hub가 `bye{1012, ledger_reset}`을 보낸다.
- **engine**: 기록 저장·hub·ticket claim·재전송·tailer·브리지 쓰기·운영 조회가 함께 쓰는 작은 전용 pool(`OPS_POOL_SIZE`+`OPS_MAX_OVERFLOW`, 2+2). 업무 pool과 따로다.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
import secrets as _secrets
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import unquote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from kortravelcommon.ops.action_handler import ActionAccess
from kortravelcommon.ops.capabilities import build_ops_capabilities
from kortravelcommon.ops.context import actor_var
from kortravelcommon.ops.events import read_live_position
from kortravelcommon.ops.live import DEFAULT_TOPICS, LiveHub, LiveLimits, Principal, TopicSpec, build_live_router
from kortravelcommon.ops.models import OpsCapabilities, OpsEnvelope, to_kst_iso
from kortravelcommon.ops.request_id import current_request_id
from kortravelcommon.origins import normalize_origin as normalize_configured_origin

from app.core import admin_roles, ops_console
from app.core.ops_actions import ADMIN_ACTIONS

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncEngine

    from app.core.config import Settings
    from app.core.ops_bridge import OpsBridge

OPS_PREFIX = "/v1/ops"
SCOPE_READ = "ops:read"
SCOPE_LOGS = "ops:logs"
SCOPE_METRICS = "ops:metrics"
#: 로그인한 계정은 권한과 관계없이 셋 다 갖는다. 관리자와 운영자를 가르는 것은 `AdminPrincipal.roles`다.
_FULL_ADMIN_SCOPES = frozenset({SCOPE_READ, SCOPE_LOGS, SCOPE_METRICS})
ADMIN_SCOPES = _FULL_ADMIN_SCOPES
ADMIN_TOKEN_HEADER = "x-forest-admin-token"
ACTOR_HEADER = "x-forest-admin-actor"
#: 바꾼 기록에 보일 계정 이름(URL 인코딩). 주체 헤더는 해시라 이름을 알 수 없다. 권한 판단에는 쓰지 않는다.
ACTOR_NAME_HEADER = "x-forest-admin-actor-name"
#: 주체 헤더가 없을 때(BFF가 아직 싣지 않는 경로)의 이름 — HMAC을 거치므로 원문으로 남지 않는다.
DEFAULT_ACTOR = "forest-admin"
MAX_ACTOR_CHARS = 200
MIN_TICKET_KEY_BYTES = 32
#: PR①이 내는 원장 topic(`ops_log`와 같은 transaction의 `log.tail`).
#: 공용 `action` topic은 내지 않는다. 구독하는 화면이 없다.
TELEMETRY_TOPICS = ("log.tail",)
#: 브리지가 켜졌을 때만 내는 topic.
BRIDGE_TOPICS = ("dagster.run", "dagster.step", "dagster.run_log", "failure.signature")
#: API 프로세스의 운영 콘솔 전용 pool. 기록 저장, 실시간 채널, 브리지, 운영 조회가 함께 쓴다. 관리자 한두 명이 보는
#: 화면이라 최대 4개면 된다. 브리지 leader 세션 하나는 따로 연다(접속 예산: docs/runbooks/deployment.md).
OPS_POOL_SIZE = 2
OPS_MAX_OVERFLOW = 2
LIVE_LIMITS = LiveLimits(replay_concurrency=2)
#: 복원으로 원장이 바뀌었는지(ledger_id) 보는 주기 — 열린 연결이 있을 때만 읽는다.

_log = logging.getLogger("app.ops_live")


# --- 설정 판정 ---------------------------------------------------------------------------------


def ticket_keys(settings: Settings) -> tuple[bytes, ...]:
    """검증 키 목록(첫째가 BFF의 서명 키). 하나라도 규칙에 어긋나면 빈 목록 — 실시간 채널을 열지 않는다(fail closed)."""
    raw = settings.kt_ops_live_ticket_secret or ""
    keys = tuple(part.strip().encode("utf-8") for part in raw.split(",") if part.strip())
    admin = (settings.forest_admin_write_token or "").strip().encode("utf-8")
    if (
        not keys
        or any(len(key) < MIN_TICKET_KEY_BYTES for key in keys)
        # `.env.prod.example` 자리표시자(`<…>`)를 그대로 복사한 배포는 공개된 값으로 서명하게 된다.
        or any(key.startswith(b"<") or key.endswith(b">") for key in keys)
        # 관리자 토큰과 같은 값이면 키 분리가 무너진다(ticket은 브라우저에 보인다).
        or (admin and admin in keys)
    ):
        return ()
    return keys


def normalize_origin(raw: str) -> str | None:
    """개발 BFF의 기존 루프백 표기만 HTTP로 허용한다. 요청 Origin은 정확히 대조한다."""
    origin = normalize_configured_origin(raw, http="loopback")
    # IPv6 정규화로 기존 HTTP 허용 목록에 없던 확장 표기가 추가되지 않게 한다.
    if origin and origin.startswith("http://[") and not raw.strip(" ").lower().startswith("http://[::1]"):
        return None
    return origin


def allowed_origins(settings: Settings) -> frozenset[str]:
    kept: set[str] = set()
    for raw in settings.kt_ops_live_allowed_origins.split(","):
        if not raw.strip():
            continue
        origin = normalize_origin(raw)
        if origin is None:
            _log.warning("운영 콘솔 실시간 채널 허용 origin 하나를 버렸다(형식·scheme 불가)")
        else:
            kept.add(origin)
    return frozenset(kept)


def live_enabled(settings: Settings) -> bool:
    """원장이 있고(PostgreSQL + 관측 기록) ticket 키·허용 origin이 모두 있을 때만 실시간 채널을 연다."""
    return ops_console.enabled_for(settings) and bool(ticket_keys(settings)) and bool(allowed_origins(settings))


def bridge_enabled(settings: Settings) -> bool:
    return ops_console.enabled_for(settings) and settings.ops_bridge_enabled


def produced_topics(settings: Settings) -> tuple[TopicSpec, ...]:
    names = set(TELEMETRY_TOPICS) | (set(BRIDGE_TOPICS) if bridge_enabled(settings) else set())
    return tuple(spec for spec in DEFAULT_TOPICS if spec.name in names)


def _subject_key(settings: Settings) -> bytes:
    # 요청 로그 client 키(PR①)처럼 운영 DB 접속 문자열의 비공개 자격증명에서 용도별로 파생한다(새 비밀을 두지 않는다).
    return hmac.new(str(settings.database_url).encode("utf-8"), b"kor-travel-forest/ops-console/subject/v1",
                    hashlib.sha256).digest()


def subject_for(settings: Settings, actor: str) -> str:
    """주체 = 관리자 이름의 HMAC(불투명 id, 설계 §10). 원문 이름은 `actor`·ticket·요청 로그에 남지 않는다.

    동작 기록에는 화면에 보일 계정 이름을 따로 남긴다(`AdminPrincipal.name`).
    """
    return "u_" + hmac.new(_subject_key(settings), actor.encode("utf-8"), hashlib.sha256).hexdigest()[:24]


def actor_from(request: Request) -> str:
    raw = request.headers.get(ACTOR_HEADER, "").strip()
    if not raw or len(raw) > MAX_ACTOR_CHARS or not raw.isprintable():
        return DEFAULT_ACTOR
    return raw


def actor_name_from(request: Request) -> str | None:
    raw = request.headers.get(ACTOR_NAME_HEADER, "").strip()
    name = unquote(raw) if len(raw) <= MAX_ACTOR_CHARS * 9 else ""  # 한글 한 글자가 아홉 자로 늘어난다
    return name if name and len(name) <= MAX_ACTOR_CHARS and name.isprintable() else None


# --- 런타임 ------------------------------------------------------------------------------------


class OpsRuntime:
    """프로세스당 하나: 원장 tailer를 가진 `LiveHub`, 원장 교체 감시, Dagster 브리지.

    실시간 채널이 꺼져도 hub는 만든다(라우트가 OpenAPI에 늘 있게) — 그때 hub는 허용 origin이 없어 WS를 accept 전에 거절하고,
    live 경로는 인증 의존성이 404로 닫으므로 DB에 닿지 않는다. 그 경우에만 업무 engine을 hub 자리에 둔다(쓰이지 않는다).
    """

    def __init__(self, settings: Settings, *, fallback_engine: AsyncEngine) -> None:
        self.settings = settings
        self.live = live_enabled(settings)
        self.bridge_wanted = bridge_enabled(settings)
        self.topics = produced_topics(settings)
        self.engine: AsyncEngine | None = (
            ops_console.ops_engine(str(settings.database_url), application_name="kor-travel-forest-ops",
                                   pool_size=OPS_POOL_SIZE, max_overflow=OPS_MAX_OVERFLOW)
            if self.live or self.bridge_wanted or ops_console.enabled_for(settings) else None
        )
        keys = ticket_keys(settings)
        self.hub = LiveHub(
            self.engine if self.engine is not None and self.live else fallback_engine,
            ops_console.SCHEMA,
            audience=f"{settings.kt_ops_app}-ops-live",
            # 꺼진 hub도 키가 필요하다 — 쓰이지 않는 무작위 키(origin 거절이 먼저다).
            ticket_keys=list(keys) if self.live else [_secrets.token_bytes(32)],
            allowed_origins=allowed_origins(settings) if self.live else frozenset(),
            topics=self.topics,
            limits=LIVE_LIMITS,
        )
        self.bridge: OpsBridge | None = None
        #: 저장한 수집 주기를 다시 반영하는 함수. 브리지 leader가 부른다.
        self.reconcile_schedules: Callable[[], Awaitable[None]] | None = None

    def capabilities(self) -> list[str]:
        return ["live"] if self.live else []

    def topic_names(self) -> list[str]:
        return sorted(self.hub.topics) if self.live else []

    async def start(self) -> None:
        if self.bridge_wanted and self.engine is not None:
            # 브리지 설정 오류(Dagster URL 등)가 API 기동을 막지 않는다 — 브리지만 끄고 경고한다.
            try:
                from app.core.ops_bridge import OpsBridge

                self.bridge = OpsBridge(self.settings, engine=self.engine, hub=self.hub if self.live else None,
                                        reconcile=self.reconcile_schedules)
                self.bridge.start()
            except Exception as exc:  # noqa: BLE001 - 브리지 실패가 API를 멈추지 않는다
                _log.warning("운영 콘솔 Dagster 브리지를 켜지 못했다(%s) — 브리지 없이 기동한다", type(exc).__name__)
                self.bridge = None
                self.topics = tuple(spec for spec in self.topics if spec.name not in BRIDGE_TOPICS)
                for topic in BRIDGE_TOPICS:
                    self.hub.topics.pop(topic, None)

    async def stop(self) -> None:
        if self.bridge is not None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.bridge.stop(), timeout=7)
            self.bridge = None
        if self.live:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.hub.shutdown(), timeout=5)

    async def aclose(self) -> None:
        """함께 쓰는 engine을 닫는다. 기록 저장까지 끝난 뒤 마지막에 부른다."""
        if self.engine is not None:
            await self.engine.dispose()


@contextlib.asynccontextmanager
async def ops_lifespan(runtime: OpsRuntime) -> AsyncIterator[None]:
    await runtime.start()
    try:
        yield
    finally:
        await runtime.stop()


# --- 라우터 ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class AdminPrincipal(Principal):
    """관리 BFF 토큰을 확인한 주체. 일반 읽기·live 주체에 관리자 권한을 추론하지 않는다.

    `roles`는 BFF가 실은 세션 역할(`admin_roles`)이다. 동작 허용은 역할별 최소 역할(`OPS_ACTION_ROLES`)로 줄인다.
    """

    roles: frozenset[str] = admin_roles.LEGACY_ROLES
    #: 바꾼 기록에 보일 계정 이름(`ACTOR_NAME_HEADER`). 권한 판단에는 쓰지 않는다.
    name: str | None = field(default=None, compare=False)


def action_access(settings: Settings, caller: Principal) -> ActionAccess:
    grants = settings.forest_ops_action_grants
    actions: frozenset[str] = frozenset()
    all_actors = False
    if isinstance(caller, AdminPrincipal):
        all_actors = admin_roles.has_role(caller.roles, admin_roles.ADMIN)
        by_role = frozenset(
            name for name in ADMIN_ACTIONS
            if admin_roles.has_role(caller.roles, admin_roles.OPS_ACTION_ROLES.get(name, "admin"))
        )
        if grants is not None:
            actions = by_role.intersection(grants.get(caller.sub, ()))
        elif _FULL_ADMIN_SCOPES <= caller.scopes:
            actions = by_role
    return ActionAccess(caller.sub, caller.scopes, actions, actor_name=getattr(caller, "name", None),
                        all_actors=all_actors)


def principal_dependency(runtime: OpsRuntime, *, not_found_detail: str) -> Callable[..., Awaitable[Principal]]:
    settings = runtime.settings

    async def ops_principal(request: Request) -> Principal:
        """`{ops}` REST·polling 공통 인증 — 관리자 토큰(관리 BFF) → `Principal`.

        실패는 다른 관리자 경로와 같은 404(경로 존재를 숨긴다). 실시간 채널이 꺼졌으면 live 경로도 404다 — 제공하지 않는
        capability의 경로는 없는 것으로 보인다(설계 §4.1).
        """
        if not runtime.live and request.url.path.startswith(f"{OPS_PREFIX}/live"):
            raise HTTPException(status_code=404, detail=not_found_detail)
        if not ops_console.admin_token_matches(settings.forest_admin_write_token,
                                               request.headers.get(ADMIN_TOKEN_HEADER)):
            raise HTTPException(status_code=404, detail=not_found_detail)
        sub = subject_for(settings, actor_from(request))
        request.state.actor = sub
        actor_var.set(sub)
        # 형식이 틀린 역할 헤더는 미들웨어가 먼저 403으로 닫는다. 여기서는 동작 없음(빈 역할)으로 둔다.
        roles = admin_roles.request_roles(request.headers.get(admin_roles.ROLES_HEADER),
                                        required=settings.forest_admin_roles_required)
        return AdminPrincipal(sub=sub, scopes=ADMIN_SCOPES, roles=roles or frozenset(), name=actor_name_from(request))

    return ops_principal


def build_ops_router(runtime: OpsRuntime, *, not_found_detail: str,
                     rest_capabilities: tuple[str, ...] = (), actions: tuple[str, ...] = ()) -> APIRouter:
    """`{ops}` 라우터(capabilities + 실시간 채널). `app.include_router(..., prefix=OPS_PREFIX)`로 붙인다."""
    principal = principal_dependency(runtime, not_found_detail=not_found_detail)
    router = APIRouter(tags=["ops"])

    @router.get(
        "/capabilities",
        summary="운영 콘솔 제공 화면·topic·동작",
        response_model=OpsEnvelope[OpsCapabilities],
        responses={404: {"description": "관리자 토큰이 없거나 맞지 않음(경로를 숨긴다)"}},
    )
    async def ops_capabilities(request: Request, _principal: Principal = Depends(principal)) -> JSONResponse:  # noqa: B008
        started = time.monotonic()
        meta: dict[str, Any] = {
            "request_id": current_request_id() or getattr(request.state, "request_id", None) or "-",
            "generated_at": to_kst_iso(datetime.now(UTC)),
        }
        if runtime.live and runtime.engine is not None:
            # 실시간 구독의 시작점(§4.2 `live_cursor`·§5.3 `ledger_id`) — 같은 연결에서 읽는다.
            try:
                async with runtime.engine.connect() as conn:
                    conn = await conn.execution_options(isolation_level="REPEATABLE READ")
                    async with conn.begin():
                        cursor, ledger_id = await read_live_position(conn, ops_console.SCHEMA)
                meta.update(live_cursor=cursor, ledger_id=ledger_id)
            except Exception as exc:  # noqa: BLE001 - 원장 조회 실패가 capabilities를 막지 않는다
                _log.warning("운영 콘솔 live_cursor 조회 실패(%s)", type(exc).__name__)
        meta["duration_ms"] = int((time.monotonic() - started) * 1000)
        offered = build_ops_capabilities(
            action_access(runtime.settings, _principal),
            capabilities=(*runtime.capabilities(), *rest_capabilities),
            topics=(runtime.hub.topics[name] for name in runtime.topic_names()),
            actions=actions,
            live_enabled=runtime.live,
        )
        return JSONResponse({"data": offered.model_dump(), "meta": meta}, headers={"Cache-Control": "no-store"})

    @router.get("/live/session", include_in_schema=False)
    async def live_session(caller: Principal = Depends(principal)) -> JSONResponse:
        return JSONResponse({"sub": caller.sub, "scopes": sorted(caller.scopes), "aud": runtime.hub.audience},
                            headers={"Cache-Control": "no-store"})

    router.include_router(build_live_router(runtime.hub, authenticate=principal, issue_tickets=False))
    return router
