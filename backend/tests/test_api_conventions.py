"""운영 경로, 오류 본문, 인증 선언의 공통 모양."""
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from conftest import ADMIN_HEADERS, MAP_HEADERS


@pytest.mark.parametrize("path, headers, status", [
    ("/v1/none", {}, 404), ("/v1/forest/providers", ADMIN_HEADERS, 405), ("/v1/admin/me", {}, 404),
    ("/v1/admin/backups/bad", ADMIN_HEADERS, 400), ("/v1/public/search", MAP_HEADERS, 422)])
def test_every_error_carries_the_request_id(client, path, headers, status):
    response = client.request("POST" if status == 405 else "GET", path, headers=headers)
    body = response.json()
    assert response.status_code == status == body["status"]
    assert response.headers["content-type"].startswith("application/problem+json")
    assert body["request_id"] == response.headers["x-request-id"]
    assert bool(body["errors"]) is (status == 422)
    assert all(set(row) == {"field", "message"} and row["field"] for row in body["errors"])


def test_browsers_can_read_the_shared_headers(client):
    response = client.get("/version", headers={"origin": "http://localhost:3000"})
    assert response.headers["access-control-expose-headers"] == "ETag, Retry-After, X-Request-ID"
    assert response.headers["x-request-id"]


def test_unhandled_error_carries_the_request_id(test_settings):
    app = create_app(test_settings)

    @app.get("/v1/test-error")
    async def broken():
        raise RuntimeError("private")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/v1/test-error")
    assert response.json()["request_id"] == response.headers["x-request-id"]
    assert response.json()["code"] == "INTERNAL_ERROR"


def test_readiness_and_version(client):
    ready = client.get("/readyz")
    assert ready.status_code == 200 and ready.json()["ready"] is True
    assert client.get("/version").json() == {"service": "kor-travel-forest", "version": "0.1.0", "commit": "unknown"}
    for error, status in ((TimeoutError(), "timeout"), (OSError("private-host"), "unavailable")):
        with patch("app.main.AsyncSession.scalar", new=AsyncMock(side_effect=error)):
            down = client.get("/readyz")
        assert down.status_code == 503 and "private-host" not in down.text
        body = down.json()
        assert (body["status"], body["ready"], body["components"][0]["status"]) == ("degraded", False, status)


def test_declared_security_matches_what_is_enforced(client):
    schema = client.app.openapi()
    schemes = schema["components"]["securitySchemes"]
    assert "HTTPValidationError" not in str(schema)
    closed = 0
    for path, operations in schema["paths"].items():
        for method, operation in operations.items():
            if operation["security"]:
                (name,) = operation["security"][0]
                assert name in schemes
                url = path.replace("{feature_id}", "1").replace("{place_id}", "018f6b2e-7c1a-7d3e-9a4b-2f1c0e5d8a77").replace(
                    "{list_id}", "018f6b2e-7c1a-7d3e-9a4b-2f1c0e5d8a77").replace("{", "").replace("}", "")
                expected = 401 if path.startswith("/v1/public/") else 404
                assert client.request(method, url).status_code == expected, path
                closed += 1
            else:
                assert path in {"/health", "/readyz", "/version"}
    assert closed > 40
