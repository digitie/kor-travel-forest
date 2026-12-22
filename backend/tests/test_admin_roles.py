"""관리 역할(viewer·operator·admin) 판정 매트릭스.

토큰 판정이 먼저다(틀리면 404). 토큰이 맞으면 `x-forest-admin-roles`로 경로별 최소 역할을 본다(모자라면 403).
운영(`FOREST_ADMIN_ROLES_REQUIRED=true`)에서는 헤더 누락도 403이고, 형식이 틀린 헤더는 어디서나 403이다.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core import admin_roles, ops_live
from app.core.config import Settings
from app.core.ops_actions import ADMIN_ACTIONS
from app.main import create_app

TOKEN = "r" * 40


def _client(tmp_path: Path, *, required: bool) -> TestClient:
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir(exist_ok=True)
    return TestClient(create_app(Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'roles.sqlite3'}",
        seed_sample_data=False, enable_scheduler=False, data_go_kr_service_key=None,
        use_sample_client_when_no_key=True, airport_codes_csv="GMP", backup_dir=str(backup_dir),
        forest_admin_write_token=TOKEN, forest_admin_roles_required=required, ops_telemetry_enabled=False,
        manual_collect_enabled=False,
    )))


def _headers(roles: str | None) -> dict[str, str]:
    headers = {"x-forest-admin-token": TOKEN, "x-forest-admin-actor": "ops-admin"}
    if roles is not None:
        headers[admin_roles.ROLES_HEADER] = roles
    return headers


# --- 규칙(단위) ------------------------------------------------------------------------------------


@pytest.mark.parametrize("method, path, expected", [
    ("GET", "/v1/admin/settings", "viewer"),
    ("GET", "/v1/admin/auth-events", "viewer"),
    ("GET", "/v1/admin/backups", "viewer"),
    ("GET", "/v1/admin/backups/", "viewer"),
    ("GET", "/v1/admin/backups/kor-travel-forest-20261217T000000Z.dump", "admin"),
    ("GET", "/v1/ops/runs", "viewer"),
    ("GET", "/v1/forest/admin/rail-station-mappings", "viewer"),
    ("PATCH", "/v1/admin/settings", "admin"),
    ("POST", "/v1/admin/backups/restore", "admin"),
    ("POST", "/v1/admin/backups", "operator"),
    ("POST", "/v1/admin/collect", "operator"),
    ("POST", "/v1/forest/admin/place-locations", "operator"),
    ("POST", "/v1/forest/admin/rail-station-mappings/automatic", "operator"),
    ("POST", "/v1/ops/actions", "operator"),
    ("POST", "/v1/ops/actions/0190f0e0-0000-7000-8000-000000000000/recover", "operator"),
    ("POST", "/v1/admin/auth-events", None),
    ("POST", "/v1/admin/unknown", "admin"),
    ("DELETE", "/v1/admin/settings", "admin"),
    ("PUT", "/v1/ops/anything", "admin"),
])
def test_required_role_table(method: str, path: str, expected: str | None) -> None:
    assert admin_roles.required_role(method, path) == expected


def test_parse_roles_and_hierarchy() -> None:
    assert admin_roles.request_roles(None, required=True) is None
    assert admin_roles.request_roles(None, required=False) == frozenset({"admin"})
    for invalid in ("", " , ", "root", "viewer,root", "x" * 300):
        assert admin_roles.request_roles(invalid, required=False) is None, invalid
    assert admin_roles.request_roles(" Viewer , operator ", required=True) == frozenset({"viewer", "operator"})
    # common 1.7.0 이름·동작: 세션 env는 없으면 admin, 헤더는 없으면 빈 집합, 빈 값은 역할 없음.
    assert admin_roles.roles_env_name("FOREST_") == "FOREST_ADMIN_SESSION_ROLES"
    assert admin_roles.parse_session_roles(None) == frozenset({"admin"})
    assert admin_roles.parse_session_roles("") == frozenset()
    assert admin_roles.parse_roles_header(None) == frozenset()
    with pytest.raises(ValueError):
        admin_roles.parse_roles_header("viewer,root", allowed=admin_roles.BASELINE_ROLES)
    assert admin_roles.role_labels({"admin", "viewer"}) == [{"key": "viewer", "label": "조회자"},
                                                           {"key": "admin", "label": "관리자"}]
    assert admin_roles.has_role(frozenset({"admin"}), "viewer")
    assert admin_roles.has_role(frozenset({"operator"}), "operator")
    assert not admin_roles.has_role(frozenset({"operator"}), "admin")
    assert not admin_roles.has_role(frozenset({"viewer"}), "operator")
    assert not admin_roles.has_role(frozenset(), "viewer")


def test_ops_actions_follow_roles() -> None:
    settings = Settings(database_url="sqlite+aiosqlite://")
    scopes = frozenset({ops_live.SCOPE_READ, ops_live.SCOPE_LOGS, ops_live.SCOPE_METRICS})

    def actions(roles: set[str]) -> frozenset[str]:
        return ops_live.action_access(settings, ops_live.AdminPrincipal("sub", scopes, frozenset(roles))).actions

    assert actions({"viewer"}) == frozenset()
    assert actions({"operator"}) == frozenset(ADMIN_ACTIONS) - {"run.force_terminate"}
    assert actions({"admin"}) == frozenset(ADMIN_ACTIONS)
    # 역할 필드를 주지 않은 기존 생성은 예전 단일 관리자다.
    assert ops_live.action_access(settings, ops_live.AdminPrincipal("sub", scopes)).actions == frozenset(ADMIN_ACTIONS)
    # 동작별 권한 부여(grants)는 역할 안에서만 좁힌다.
    granted = Settings(database_url="sqlite+aiosqlite://",
                       forest_ops_action_grants={"sub": frozenset({"run.force_terminate", "job.launch"})})
    principal = ops_live.AdminPrincipal("sub", scopes, frozenset({"operator"}))
    assert ops_live.action_access(granted, principal).actions == frozenset({"job.launch"})


# --- API 매트릭스 -----------------------------------------------------------------------------------

BACKUP_FILE = "kor-travel-forest-20261217T000000Z.dump"


def _request(client: TestClient, method: str, path: str, roles: str | None):
    body = {"provider_keys": {}} if path == "/v1/admin/settings" and method == "PATCH" else None
    if path.endswith("/restore"):
        return client.post(path, headers=_headers(roles),
                           files={"file": ("restore.dump", b"PGDMP", "application/octet-stream")})
    return client.request(method, path, headers=_headers(roles), json=body)


MATRIX = [
    # (method, path, 허용되는 최소 역할)
    ("GET", "/v1/admin/me", "viewer"),
    ("GET", "/v1/admin/settings", "viewer"),
    ("GET", "/v1/admin/auth-events", "viewer"),
    ("GET", "/v1/admin/backups", "viewer"),
    ("GET", f"/v1/admin/backups/{BACKUP_FILE}", "admin"),
    ("GET", "/v1/forest/admin/address-refresh", "viewer"),
    ("PATCH", "/v1/admin/settings", "admin"),
    ("POST", "/v1/admin/collect", "operator"),
    ("POST", "/v1/admin/backups/restore", "admin"),
    ("POST", "/v1/forest/admin/place-locations", "operator"),
    ("POST", "/v1/ops/actions", "operator"),
]


@pytest.fixture(scope="module")
def required_client(tmp_path_factory: pytest.TempPathFactory):
    with _client(tmp_path_factory.mktemp("roles-required"), required=True) as client:
        yield client


@pytest.mark.parametrize("method, path, minimum", MATRIX)
@pytest.mark.parametrize("role", ["viewer", "operator", "admin"])
def test_guard_matrix(required_client: TestClient, method: str, path: str, minimum: str, role: str) -> None:
    response = _request(required_client, method, path, role)
    if admin_roles.has_role(frozenset({role}), minimum):  # type: ignore[arg-type]
        # 역할 판정은 통과했다(뒤의 본문 검증·업무 결과는 이 시험의 관심이 아니다).
        assert response.status_code != 403, (role, method, path, response.text)
    else:
        assert response.status_code == 403, (role, method, path, response.text)
        assert response.json()["code"] == "ADMIN_ROLE_REQUIRED"


@pytest.mark.parametrize("method, path, _minimum", MATRIX)
def test_missing_or_invalid_roles_fail_closed_in_production(
    required_client: TestClient, method: str, path: str, _minimum: str,
) -> None:
    for roles in (None, "", "root", "viewer,superuser"):
        response = _request(required_client, method, path, roles)
        assert response.status_code == 403, (roles, method, path)
    # 토큰이 틀리면 역할과 무관하게 경로를 숨긴다(404).
    response = required_client.request(method, path, headers={"x-forest-admin-token": "z" * 40,
                                                               admin_roles.ROLES_HEADER: "admin"})
    assert response.status_code == 404


def test_login_event_recording_needs_only_token(required_client: TestClient) -> None:
    response = required_client.post("/v1/admin/auth-events", headers=_headers(None),
                                    json={"type": "login", "outcome": "failure", "reason": "invalid_credentials"})
    assert response.status_code == 201, response.text


def test_admin_identity(required_client: TestClient) -> None:
    response = required_client.get("/v1/admin/me", headers=_headers("operator,viewer"))
    assert response.status_code == 200
    assert response.json() == {"actor": "ops-admin", "roles": [{"key": "viewer", "label": "조회자"},
                                                               {"key": "operator", "label": "운영자"}]}


def test_without_production_flag_missing_header_is_legacy_admin(tmp_path: Path) -> None:
    with _client(tmp_path, required=False) as client:
        assert client.get("/v1/admin/me", headers=_headers(None)).json()["roles"] == [{"key": "admin", "label": "관리자"}]
        assert client.patch("/v1/admin/settings", headers=_headers(None), json={}).status_code == 200
        # 형식이 틀린 헤더는 강제 여부와 무관하게 403이다.
        assert client.patch("/v1/admin/settings", headers=_headers("root"), json={}).status_code == 403
        assert client.patch("/v1/admin/settings", headers=_headers("viewer"), json={}).status_code == 403


def test_database_check(required_client: TestClient) -> None:
    path = "/v1/admin/api-checks/"
    assert required_client.post(path + "database", headers=_headers("operator")).status_code == 403
    assert required_client.post(path + "Database", headers=_headers("admin")).status_code == 404
    result = required_client.post(path + "database", headers=_headers("admin")).json()
    assert result == {"id": "database", "status": "ok", "elapsed_ms": result["elapsed_ms"]}
    assert result["elapsed_ms"] >= 0
