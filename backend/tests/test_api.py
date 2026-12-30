from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from conftest import plain_problem
from app.core.config import Settings
from app.main import create_app


LIST_PATH = "/v1/forest/source-features/"
ADMIN_TOKEN = "a" * 40
ADMIN_HEADERS = {"x-forest-admin-token": ADMIN_TOKEN}


def build_client(tmp_path: Path, *, raise_server_exceptions: bool = True, **overrides) -> TestClient:
    settings = Settings(
        **{
            "forest_admin_write_token": ADMIN_TOKEN,
            "database_url": f"sqlite+aiosqlite:///{tmp_path / 'test.sqlite3'}",
            "enable_scheduler": False,
            "data_go_kr_service_key": None,
            "cors_origins_csv": "http://localhost:3000",
            **overrides,
        }
    )
    app = create_app(settings)
    return TestClient(app, raise_server_exceptions=raise_server_exceptions)


def test_health(client) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "release_sha": "unknown"}


def test_security_headers(client) -> None:
    response = client.get("/health", headers={"x-forwarded-proto": "https"})
    assert response.status_code == 200
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert response.headers["strict-transport-security"] == "max-age=31536000; includeSubDomains"


def test_api_docs_can_be_disabled(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_api_docs=False) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_openapi_declares_rfc7807_validation_errors(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_api_docs=True) as client:
        schema = client.get("/openapi.json").json()
        response = client.get(f"{LIST_PATH}krforest_recreation_forests", params={"limit": 0}, headers=ADMIN_HEADERS)

    validation_response = schema["paths"][LIST_PATH + "{dataset}"]["get"]["responses"]["422"]
    assert validation_response["content"]["application/problem+json"]["schema"] == {
        "$ref": "#/components/schemas/ProblemDetails"
    }
    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["status"] == 422
    restore_responses = schema["paths"]["/v1/admin/backups/restore"]["post"]["responses"]
    for code in ("400", "404", "409", "503"):
        assert restore_responses[code]["content"]["application/problem+json"]["schema"] == {
            "$ref": "#/components/schemas/ProblemDetails"
        }


def test_unhandled_exception_returns_sanitized_problem_json(tmp_path: Path) -> None:
    test_client = build_client(tmp_path, raise_server_exceptions=False)

    @test_client.app.get("/v1/test-unhandled-error")
    async def unhandled_error() -> None:
        raise RuntimeError("synthetic-secret exception-body SELECT private_column FROM private_table")

    with test_client as client:
        rejected = client.get("/v1/test-unhandled-error?key=synthetic-query-secret")
        assert rejected.status_code == 403 and "synthetic-query-secret" not in rejected.text
        response = client.get("/v1/test-unhandled-error?token=synthetic-query-secret")

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert plain_problem(response) == {
        "type": "about:blank",
        "title": "Internal Server Error",
        "status": 500,
        "detail": "서버 내부 오류가 발생했습니다.",
        "instance": "/v1/test-unhandled-error",
        "code": "INTERNAL_ERROR",
    }
    for private_value in ("synthetic-secret", "synthetic-query-secret", "exception-body", "SELECT"):
        assert private_value not in response.text


def test_forest_database_error_returns_sanitized_problem_json(tmp_path: Path) -> None:
    error = OperationalError(
        "SELECT private_column FROM source_features WHERE api_key = :key",
        {"key": "synthetic-db-secret"},
        RuntimeError("synthetic-driver-error postgresql://private-user:private-password@private-host"),
    )
    with build_client(tmp_path, raise_server_exceptions=False) as client:
        with patch("app.main.AsyncSession.execute", new=AsyncMock(side_effect=error)) as execute:
            response = client.get("/v1/forest/providers", headers=ADMIN_HEADERS)
            execute.assert_awaited_once()
        assert client.get("/v1/forest/providers", headers=ADMIN_HEADERS).status_code == 200

    assert response.status_code == 500
    assert response.headers["content-type"].startswith("application/problem+json")
    assert plain_problem(response) == {
        "type": "about:blank",
        "title": "Internal Server Error",
        "status": 500,
        "detail": "서버 내부 오류가 발생했습니다.",
        "instance": "/v1/forest/providers",
        "code": "INTERNAL_ERROR",
    }
    for private_value in (
        "SELECT", "private_column", "source_features", "synthetic-db-secret",
        "synthetic-driver-error", "private-password", "OperationalError", "RuntimeError",
    ):
        assert private_value not in response.text


def test_openapi_declares_rfc7807_internal_server_errors(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_api_docs=True) as client:
        schema = client.get("/openapi.json").json()

    for path_item in schema["paths"].values():
        for operation in path_item.values():
            if not isinstance(operation, dict) or "responses" not in operation:
                continue
            error_response = operation["responses"]["500"]
            assert error_response["content"] == {
                "application/problem+json": {
                    "schema": {"$ref": "#/components/schemas/ProblemDetails"}
                }
            }


def test_trusted_host_rejects_unexpected_hosts(tmp_path: Path) -> None:
    with build_client(tmp_path, trusted_hosts_csv="allowed.local") as client:
        rejected = client.get("/health", headers={"host": "unexpected.local"})
        accepted = client.get("/health", headers={"host": "allowed.local"})

    assert rejected.status_code == 400
    assert accepted.status_code == 200


def test_admin_restore_requires_a_scheduler_maintenance_window(tmp_path: Path) -> None:
    with build_client(tmp_path, enable_scheduler=True) as client:
        response = client.post(
            "/v1/admin/backups/restore",
            files={"file": ("restore.dump", b"dump", "application/octet-stream")},
            headers=ADMIN_HEADERS,
        )

    assert response.status_code == 409
    assert "ENABLE_SCHEDULER=false" in response.json()["detail"]
