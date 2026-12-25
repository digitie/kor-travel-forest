"""관리자 경로 인증 회귀 테스트 (2026-10-02 공개 백업 노출 사고, ADR-012).

모든 /v1/admin/* 경로는 `x-forest-admin-token`이
설정된 관리자 토큰과 일치할 때만 열린다. 불일치는 경로 존재를 숨기는 404이고, 백업 서비스
함수는 호출되지 않아야 한다(복원 업로드는 본문을 저장하기 전에 거부).
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

TOKEN = "t" * 40

PROTECTED_REQUESTS = [
    ("GET", "/v1/admin/backups"),
    ("GET", "/v1/admin/backups/"),
    ("POST", "/v1/admin/backups"),
    ("POST", "/v1/admin/backups/"),
    ("GET", "/v1/admin/backups/kor-travel-forest-20261002T000000Z.dump"),
    ("GET", "/v1/admin/back%75ps"),
    ("GET", "/v1/admin/back%75ps/kor-travel-forest-20261002T000000Z.dump"),
    ("GET", "/v1/admin%2Fbackups"),
    ("GET", "/v1/admin/./backups"),
    ("GET", "/v1/forest/../admin/backups"),
    ("GET", "/v1/ADMIN/BACKUPS"),
    ("POST", "/v1/admin/backups/restore"),
    ("GET", "/v1/admin/unknown"),
    ("GET", "/v1/ops/capabilities"),
    ("GET", "/v1/ops/live/events"),
    ("GET", "/v1/OPS/capabilities"),
    # DB 세션을 여는 경로도 미들웨어가 먼저 404로 닫는다.
    ("GET", "/v1/admin/settings"),
    ("GET", "/v1/ADMIN/settings/"),
    ("GET", "/v1/forest/source-features/krmount_points"),
    ("GET", "/v1/forest/source-features/unknown"),
    ("GET", "/v1/FOREST/source-features/krmount_points"),
    ("GET", "/v1/forest/source-features/krmount_courses/1/geometry"),
    ("GET", "/v1/forest/place-lists"),
    ("GET", "/v1/forest/place-lists/"),
]


def _client(tmp_path: Path, token: str | None) -> TestClient:
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    (backup_dir / "kor-travel-forest-20261002T000000Z.dump").write_bytes(b"PGDMP-secret-data")
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.sqlite3'}",
        enable_scheduler=False,
        data_go_kr_service_key=None,
        cors_origins_csv="http://localhost:3000",
        backup_dir=str(backup_dir),
        forest_admin_write_token=token,
    )
    return TestClient(create_app(settings))


def _send(client: TestClient, method: str, path: str, headers: dict[str, str]):
    if path.endswith("/restore"):
        return client.post(
            path, headers=headers,
            files={"file": ("restore.dump", b"PGDMP-attacker", "application/octet-stream")},
        )
    return client.request(method, path, headers=headers, follow_redirects=False)


@pytest.fixture(scope="module")
def guarded_client(tmp_path_factory: pytest.TempPathFactory):
    with _client(tmp_path_factory.mktemp("guarded"), TOKEN) as client:
        yield client


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"x-forest-admin-token": ""},
        {"x-forest-admin-token": "wrong"},
        {"x-forest-admin-token": TOKEN[:-1]},
        {"x-forest-admin-token": TOKEN + "x"},
        {"x-forest-admin-token": ("é" * 40).encode("latin-1")},
        {"authorization": f"Bearer {TOKEN}"},
    ],
    ids=["missing", "empty", "wrong", "prefix", "longer", "non-ascii", "bearer-only"],
)
@pytest.mark.parametrize(("method", "path"), PROTECTED_REQUESTS)
def test_admin_routes_hide_without_valid_token(guarded_client: TestClient, method: str, path: str, headers) -> None:
    create = AsyncMock()
    restore = AsyncMock()
    save = AsyncMock()
    listing = AsyncMock(return_value=[])
    with patch("app.main.create_backup", create), patch("app.main.restore_backup", restore), \
            patch("app.main.save_uploaded_backup", save), patch("app.main.list_backups", listing):
        response = _send(guarded_client, method, path, headers)

    assert response.status_code == 404, response.text
    assert b"PGDMP" not in response.content
    for fake in (create, restore, save, listing):
        fake.assert_not_called()


@pytest.mark.parametrize("configured", [None, "", "short-token"])
def test_admin_routes_closed_when_token_unset_or_weak(tmp_path: Path, configured) -> None:
    create = AsyncMock()
    with patch("app.main.create_backup", create), _client(tmp_path, configured) as client:
        statuses = {
            (method, path): _send(client, method, path, {"x-forest-admin-token": configured or ""}).status_code
            for method, path in PROTECTED_REQUESTS
        }

    assert set(statuses.values()) == {404}, statuses
    create.assert_not_called()


@pytest.mark.parametrize("path", ["/v1/forest/source-features/krmount_points", "/v1/forest/place-lists"])
def test_stored_lists_need_the_viewer_role(tmp_path: Path, path: str) -> None:
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'roles.sqlite3'}", enable_scheduler=False,
                        forest_admin_write_token=TOKEN, forest_admin_roles_required=True)
    headers = {"x-forest-admin-token": TOKEN}
    with TestClient(create_app(settings)) as client:
        assert client.get(path, headers=headers).status_code == 403
        assert client.get(path, headers={**headers, "x-forest-admin-roles": "?"}).status_code == 403
        assert client.get(path, headers={**headers, "x-forest-admin-roles": "viewer"}).status_code == 200


def test_admin_backups_work_with_valid_token(tmp_path: Path) -> None:
    headers = {"x-forest-admin-token": TOKEN}
    with _client(tmp_path, TOKEN) as client:
        listing = client.get("/v1/admin/backups", headers=headers)
        download = client.get("/v1/admin/backups/kor-travel-forest-20261002T000000Z.dump", headers=headers)

    assert listing.status_code == 200
    assert [item["filename"] for item in listing.json()["items"]] == ["kor-travel-forest-20261002T000000Z.dump"]
    assert download.status_code == 200
    assert download.content == b"PGDMP-secret-data"


def test_admin_settings_work_with_valid_token(tmp_path: Path) -> None:
    headers = {"x-forest-admin-token": TOKEN}
    with _client(tmp_path, TOKEN) as client:
        response = client.get("/v1/admin/settings", headers=headers)

    assert response.status_code == 200


def test_admin_request_never_opens_a_db_session(guarded_client: TestClient) -> None:
    """미들웨어가 라우트 의존성(get_db)보다 먼저 닫는다 — 무인증 요청은 DB 세션을 열지 않는다."""
    real_factory = guarded_client.app.state.session_factory
    opened = MagicMock(side_effect=AssertionError("get_db entered without a valid admin token"))
    guarded_client.app.state.session_factory = opened
    try:
        response = guarded_client.get("/v1/admin/settings")
    finally:
        guarded_client.app.state.session_factory = real_factory

    assert response.status_code == 404
    opened.assert_not_called()
