"""관리 화면 역할(viewer·operator·admin)과 관리자 경로별 최소 역할.

소유자 결정(2026-12-17), common ADR-024·`docs/standards/admin-console.md` AC-10~15.

기준 역할·위계·헤더 해석은 `kortravelcommon.admin_roles`(Python 1.7.0)를 그대로 다시 내보낸다. 이 모듈은 Forest 고유의
경로·동작별 최소 역할만 정한다(라우트 등급은 앱이 주입한다 — AC-12).

- 세션 역할: 관리 BFF env `FOREST_ADMIN_SESSION_ROLES`(`roles_env_name("FOREST_")`, 없으면 `admin`, 빈 값은 역할 없음).
- 전달: 관리 BFF가 `x-forest-admin-roles`(쉼표 구분)로 싣는다. OpenAPI M8.1 형식 그대로다 — AppId `Forest-Admin`의
  `roles_header_name("Forest-Admin")` = `X-Forest-Admin-Roles`, 행위자 `actor_header_name("Forest-Admin")` =
  `X-Forest-Admin-Actor`(HTTP 헤더 이름은 대소문자를 가리지 않는다). 토큰이 맞은 요청에서만 읽는다(AC-14).
- 운영(`FOREST_ADMIN_ROLES_REQUIRED=true`)에서는 헤더 누락·빈 값·형식 오류가 403이다(AC-15). 개발·시험에서는 누락만
  예전 단일 관리자(`admin`)로 본다.
"""

from __future__ import annotations

import re
from typing import Literal

from kortravelcommon.admin_roles import (  # noqa: F401 — 공용 API를 이 모듈 이름으로도 쓴다
    ADMIN,
    BASELINE_ROLES,
    OPERATOR,
    ROLE_LABELS,
    ROLES_ENV_SUFFIX,
    VIEWER,
    actor_header_name,
    expand_roles,
    has_role,
    parse_roles,
    parse_roles_header,
    parse_session_roles,
    role_labels,
    roles_env_name,
    roles_header_name,
)

# --- Forest 경로별 최소 역할 --------------------------------------------------------------------------

Role = Literal["viewer", "operator", "admin"]
ROLES_HEADER = roles_header_name("Forest-Admin").lower()  # x-forest-admin-roles
#: 개발·시험에서 헤더가 없을 때의 역할(예전 단일 관리자).
LEGACY_ROLES: frozenset[str] = frozenset({ADMIN})
_MAX_HEADER_CHARS = 200

#: 관리 BFF 시스템 호출(로그인 전 기록)이라 세션 역할이 없다 — 토큰만 본다.
_TOKEN_ONLY = {("POST", "/v1/admin/auth-events")}
#: 읽기지만 admin만: 백업 파일 내려받기(DB 전체 — 런타임 설정의 provider 키 포함).
_ADMIN_READS = (re.compile(r"^/v1/admin/backups/[^/]+$"),)
#: 쓰기별 최소 역할. 위에서부터 첫 일치. 없으면 admin.
_WRITES: tuple[tuple[str, re.Pattern[str], Role], ...] = (
    ("POST", re.compile(r"^/v1/admin/api-checks/[^/]+$"), "admin"),
    ("PATCH", re.compile(r"^/v1/admin/settings$"), "admin"),
    ("POST", re.compile(r"^/v1/admin/backups/restore$"), "admin"),
    ("POST", re.compile(r"^/v1/admin/backups$"), "operator"),
    ("POST", re.compile(r"^/v1/admin/collect$"), "operator"),
    # 좌표 보정·역 매핑 수동/자동 적용(운영 데이터 보정).
    ("POST", re.compile(r"^/v1/forest/admin/.+$"), "operator"),
    # 운영 콘솔 동작. 동작별 세부(강제 종료는 admin)는 `OPS_ACTION_ROLES`가 정한다.
    ("POST", re.compile(r"^/v1/ops/actions(/[^/]+/recover)?$"), "operator"),
)
#: 운영 콘솔 동작별 최소 역할. 표에 없는 동작은 admin이다.
OPS_ACTION_ROLES: dict[str, Role] = {
    "job.launch": "operator", "run.cancel": "operator", "run.reexecute": "operator",
    "schedule.start": "operator", "schedule.stop": "operator", "sensor.start": "operator", "sensor.stop": "operator",
    "failure.ack": "operator", "failure.mute": "operator", "failure.unmute": "operator",
    "run.force_terminate": "admin",
}


def normalize_path(path: str) -> str:
    return "/" + path.strip("/").lower() if path.strip("/") else "/"


def required_role(method: str, path: str) -> Role | None:
    """관리자 경로의 최소 역할. None이면 역할을 보지 않는다(토큰만)."""
    method = method.upper()
    path = normalize_path(path)
    if (method, path) in _TOKEN_ONLY:
        return None
    if method in {"GET", "HEAD", "OPTIONS"}:
        return "admin" if any(pattern.match(path) for pattern in _ADMIN_READS) else "viewer"
    for write_method, pattern, role in _WRITES:
        if method == write_method and pattern.match(path):
            return role
    return "admin"


def request_roles(raw: str | None, *, required: bool) -> frozenset[str] | None:
    """요청 헤더 → 역할 집합. None이면 403(형식 오류·허용 밖·과대 길이, 운영에서 누락)."""
    if raw is None and not required:
        return LEGACY_ROLES
    if raw is not None and len(raw) > _MAX_HEADER_CHARS:
        return None
    try:
        roles = parse_roles_header(raw, allowed=BASELINE_ROLES)
    except (TypeError, ValueError):
        return None
    return roles or None  # 역할 없음(누락·빈 값)은 어떤 관리 경로도 통과하지 못한다.
