"""합성 자격으로 외부 키·지도·관리·내보내기 사이의 경계를 확인한다."""

import logging

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.admin_headers import ACTOR_HEADER, ROLES_HEADER, SECRET_HEADER
from app.external_keys import ADMIN_KEYS, MAP_HEADER, POLICY
from app.main import create_app
from app.service_exports import SERVICE_TOKEN_HEADER
from conftest import ADMIN_HEADERS, MAP_HEADERS, MAP_TOKEN

ADMIN = {**ADMIN_HEADERS, ROLES_HEADER: "admin", ACTOR_HEADER: "test-admin"}
DATA = "/v1/public/sources"
SITE = "https://forest.example.test"
ISSUE = {"label": "시험", "per_minute": 6, "per_day": 20}


def test_only_explicit_data_routes(client):
    assert {path for path in client.app.openapi()["paths"] if path.startswith("/v1/public/")} == POLICY.paths
    for path in POLICY.paths:
        path = path.replace("{place_id}", "1").replace("{trail_id}", "2")
        for method in ("GET", "HEAD"):
            assert client.request(method, path, headers={"X-Forwarded-For": "127.0.0.1"}).status_code == 401
    assert client.get(DATA, headers={MAP_HEADER: "wrong"}).status_code == 401
    assert client.get(DATA, headers=ADMIN).status_code == 403
    assert client.get(DATA, headers={**MAP_HEADERS, POLICY.header: ""}).status_code == 403
    assert client.get(DATA, headers={**MAP_HEADERS, SERVICE_TOKEN_HEADER: "bad"}).status_code == 403
    assert client.get(DATA, headers={**MAP_HEADERS, SECRET_HEADER: "conflict", **ADMIN_HEADERS}).status_code == 403
    assert client.get("/v1/forest/providers").status_code == 404
    assert client.get(ADMIN_KEYS, headers=ADMIN_HEADERS).status_code == 403
    for role in ("viewer", "operator"):
        headers = {**ADMIN, ROLES_HEADER: role}
        assert client.get(ADMIN_KEYS, headers=headers).status_code == 403
        assert client.post(ADMIN_KEYS, headers=headers, json=ISSUE).status_code == 403
    for path in (ADMIN_KEYS, "/v1/forest/providers", "/v1/service/exports/places", "/v1/ops/metrics"):
        for headers in (MAP_HEADERS, {POLICY.header: "bad"}, {**ADMIN, POLICY.header: ""}):
            assert client.get(path, headers=headers).status_code == 403
    assert client.get(DATA + "/?key=invalid", follow_redirects=False).status_code == 403


def test_token_rotation_and_collision(test_settings):
    fresh = "next-" + MAP_TOKEN
    settings = test_settings.model_copy(update={"forest_map_read_credential_next": fresh})
    with TestClient(create_app(settings)) as client:
        for token in (MAP_TOKEN, fresh):
            assert client.get(DATA, headers={MAP_HEADER: token}).status_code in (200, 503)
        assert client.get(DATA, headers=[(MAP_HEADER, MAP_TOKEN), (MAP_HEADER, fresh)]).status_code == 401
    settings.forest_service_export_token = fresh
    with pytest.raises(ValueError):
        create_app(settings)


@pytest.fixture
def pg(client):
    if client.app.state.engine.dialect.name != "postgresql":
        pytest.skip("외부 키 저장소는 PostgreSQL 전용")
    return client


def issue(client, **values):
    response = client.post(ADMIN_KEYS, headers=ADMIN, json={**ISSUE, **values})
    assert response.status_code == 201
    assert "no-store" in response.headers["cache-control"]
    body = response.json()
    return body["item"]["id"], body["api_key"]


def test_browser_sites_header_and_redaction(pg, caplog):
    assert pg.post(ADMIN_KEYS, headers=ADMIN, json={**ISSUE, "scopes": ["public:write"]}).status_code == 422
    key_id, key = issue(pg, sites=[SITE])
    path = f"{ADMIN_KEYS}/{key_id}"
    with caplog.at_level(logging.INFO, logger="httpx"):
        for origin in ("", SITE + ".other.test"):
            assert pg.get(DATA, params={"key": key}, headers={"Origin": origin}).status_code == 403
        for headers in ({"Origin": SITE}, {"Referer": SITE + "/map"}):
            r = pg.get(DATA, params={"key": key}, headers=headers)
            assert r.status_code == 200
            assert "no-store" in r.headers["cache-control"]
        assert pg.head(DATA, headers={POLICY.header: key, "Origin": SITE}).status_code == 200
        assert pg.get(DATA, params=[("key", key), ("key", key)], headers={"Origin": SITE}).status_code == 401
        assert pg.get(DATA, params={"key": key}, headers={POLICY.header: key, "Origin": SITE}).status_code == 401
        assert pg.get(DATA, params={"key": key}, headers={**MAP_HEADERS, "Origin": SITE}).status_code == 403
        assert pg.patch(path, headers=ADMIN, json={"sites": ["https://other.example.test"]}).status_code == 200
        assert pg.get(DATA, params={"key": key}, headers={"Origin": SITE}).status_code == 403
    assert key not in caplog.text
    assert key not in pg.get(ADMIN_KEYS, headers=ADMIN).text


def test_server_limits_usage_audit_and_revocation(pg):
    key_id, key = issue(pg, per_day=1)
    path = f"{ADMIN_KEYS}/{key_id}"
    headers = {POLICY.header: key}
    assert pg.get(DATA, params={"key": key}, headers={"Origin": SITE}).status_code == 403
    assert pg.get(DATA, headers={**headers, SERVICE_TOKEN_HEADER: "invalid"}).status_code == 403
    assert pg.post(DATA, headers=headers).status_code == 405
    assert pg.get(DATA, headers=headers).status_code == 200
    limited = pg.get(DATA, headers=headers)
    assert limited.status_code == 429 and int(limited.headers["retry-after"]) > 0
    assert pg.patch(path, headers=ADMIN, json={"per_day": 2}).status_code == 200
    assert pg.get(DATA, headers=headers).status_code == 200
    assert pg.portal.call(pg.app.state.public_api_keys.flush)
    row, = pg.get(path + "/usage", headers=ADMIN).json()
    assert (row["operation"], row["requests"], row["limited"]) == (DATA, 2, 1)
    assert pg.delete(path, headers=ADMIN).status_code == 200
    assert pg.get(DATA, headers=headers).status_code == 401
    assert pg.patch(path, headers=ADMIN, json={"per_day": 4}).status_code == 409
    assert pg.delete(path, headers=ADMIN).status_code == 404
    assert key not in pg.get(ADMIN_KEYS, headers=ADMIN).text

    async def audit():
        async with pg.app.state.engine.connect() as conn:
            return (await conn.execute(text("SELECT action, payload FROM runtime_setting_audits ORDER BY id"))).all()

    rows = pg.portal.call(audit)
    assert [row.action for row in rows] == ["public_key.issue", "public_key.change", "public_key.revoke"]
    assert key not in str(rows)


def test_minute_expiry_and_no_mixed_fallback(pg, monkeypatch):
    from datetime import UTC, datetime, timedelta

    store = pg.app.state.public_api_keys
    now = datetime.now(UTC).replace(second=5, microsecond=0).timestamp()
    monkeypatch.setattr(store, "_clock", lambda: now)
    key_id, key = issue(pg, per_minute=1, expires_at=(datetime.now(UTC) + timedelta(hours=1)).isoformat())
    headers = {POLICY.header: key}
    for other in ({"Authorization": "Bearer invalid"}, MAP_HEADERS, ADMIN_HEADERS, {SERVICE_TOKEN_HEADER: ""}):
        assert pg.get(DATA, headers={**headers, **other}).status_code == 403
    assert pg.get(DATA, headers=[(POLICY.header, key), (POLICY.header, key)]).status_code == 401
    assert pg.get(DATA, headers={MAP_HEADER: key}).status_code == 401
    assert pg.get(DATA, headers={POLICY.header: MAP_TOKEN}).status_code == 401
    assert pg.get(DATA, headers=headers).status_code == 200
    limited = pg.head(DATA, headers=headers)
    assert limited.status_code == 429 and 1 <= int(limited.headers["retry-after"]) <= 60
    then = (datetime.now(UTC) + timedelta(hours=2)).timestamp()
    monkeypatch.setattr(store, "_clock", lambda: then)
    response = pg.get(DATA, headers=headers)
    assert response.status_code == 401 and response.json()["code"] == "API_KEY_EXPIRED"
    assert pg.delete(f"{ADMIN_KEYS}/{key_id}", headers=ADMIN).status_code == 200


def test_query_never_appears_in_access_logs(client):
    for name in ("key", "%6bey"):
        record = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                                   ("local", "GET", DATA + f"?{name}=canary-only&limit=1", "1.1", 200), None)
        assert logging.getLogger("uvicorn.access").filter(record)
        assert "canary-only" not in record.getMessage()
        assert "limit=1" in record.getMessage()
