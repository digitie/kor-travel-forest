"""관리자 자원 화면의 접근 경계와 Common 원천 조회를 외부 접속 없이 검증한다."""

import asyncio
import json
import time
from unittest.mock import AsyncMock
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient
from kortravelcommon.ops import resource_snapshot
from kortravelcommon.ops.context import writing_var
from kortravelcommon.ops.models import OpsDatabase

from app.core import ops_live, ops_resources
from app.core.config import Settings
from app.main import create_app

PATH = "/v1/ops/resources"
CAPS = "/v1/ops/capabilities"
ADMIN = {"X-Forest-Admin-Token": "a" * 40}


def settings(**overrides):
    return Settings(
        _env_file=None, database_url="postgresql+asyncpg://db.invalid/forest",
        ops_telemetry_enabled=True, ops_bridge_enabled=False, kt_ops_live_allowed_origins="",
        forest_admin_write_token=ADMIN["X-Forest-Admin-Token"], **overrides,
    )


def test_admin_read_and_metrics_required_before_any_source(monkeypatch):
    read = AsyncMock()
    monkeypatch.setattr(ops_resources.ResourceReader, "read", read)
    # lifespan을 시작하지 않아 실제 원장·수집기와 연결하지 않는다.
    app = create_app(settings())
    client = TestClient(app)
    assert set(app.openapi()["paths"][PATH]) == {"get"}
    assert client.get(PATH).status_code == 404
    assert client.get(PATH, headers={"X-Forest-Admin-Token": "wrong"}).status_code == 404
    assert client.get(PATH + "?query=private", headers=ADMIN).status_code == 422
    assert client.post(PATH, headers=ADMIN).status_code == 405
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({ops_live.SCOPE_READ}))
    assert "resources" not in client.get(CAPS, headers=ADMIN).json()["data"]["capabilities"]
    denied = client.get(PATH, headers=ADMIN)
    assert denied.status_code == 403 and denied.json()["code"] == "METRICS_SCOPE_REQUIRED"
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({ops_live.SCOPE_METRICS}))
    assert client.get(PATH, headers=ADMIN).status_code == 404
    read.assert_not_awaited()


def test_disabled_rest_hides_resources_and_timeouts_do_not_leak(monkeypatch):
    read = AsyncMock(side_effect=TimeoutError("private"))
    monkeypatch.setattr(ops_resources.ResourceReader, "read", read)
    disabled = settings().model_copy(update={"ops_telemetry_enabled": False})
    client = TestClient(create_app(disabled))
    assert "resources" not in client.get(CAPS, headers=ADMIN).json()["data"]["capabilities"]
    assert client.get(PATH, headers=ADMIN).status_code == 404
    read.assert_not_awaited()
    response = TestClient(create_app(settings())).get(PATH, headers=ADMIN)
    assert response.status_code == 503 and response.json()["code"] == "RESOURCES_TIMEOUT"
    assert response.headers["cache-control"] == "no-store" and "private" not in response.text


def test_no_prometheus_preserves_database_and_queue_with_per_request_meta(monkeypatch):
    monkeypatch.delenv("KT_OPS_PROMETHEUS_URL", raising=False)
    db = AsyncMock(return_value=OpsDatabase(long_transactions=[], lock_waits=0, dead_tuple_top=[], size_bytes=123))
    monkeypatch.setattr(resource_snapshot, "read_database", db)
    requests = []

    async def send(self, request):
        requests.append(request)
        return httpx.Response(200, json={"data": {
            "instance": {"concurrencyLimits": [], "runQueueConfig": {"maxConcurrentRuns": 8}},
            "queued": {"count": 0}, "active": {"count": 1},
        }})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    client = TestClient(create_app(settings(ops_dagster_graphql_url="http://scheduler.invalid:11002/graphql")))
    assert "resources" in client.get(CAPS, headers=ADMIN).json()["data"]["capabilities"]
    response = client.get(PATH, headers={**ADMIN, "Cookie": "test=private", "Authorization": "Bearer private"})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["data"]["hosts"] is None and body["data"]["valkey"] is None
    assert body["data"]["db"]["lock_waits"] == 0
    assert body["data"]["run_queue"]["queued"] == 0
    assert body["data"]["run_queue"]["counts_scope"] == "instance"
    sources = {s["name"]: s for s in body["meta"]["sources"]}
    assert sources["prometheus"]["reason"] == "NOT_CONFIGURED"
    assert sources["postgres"]["status"] == sources["dagster"]["status"] == "ok"
    again = client.get(PATH, headers=ADMIN).json()
    assert again["meta"]["request_id"] != body["meta"]["request_id"]
    assert again["data"] == body["data"]
    assert again["meta"]["generated_at"] == body["meta"]["generated_at"]
    db.assert_awaited_once()
    assert [str(req.url) for req in requests] == ["http://scheduler.invalid:11002/graphql"]
    assert json.loads(requests[0].content)["operationName"] == "KtOpsResources"
    assert not {"cookie", "authorization", "x-forest-admin-token"}.intersection(requests[0].headers)


def test_fixed_odroid_targets_and_isolated_failures(monkeypatch):
    monkeypatch.setenv("KT_OPS_PROMETHEUS_URL", "http://metrics.invalid")
    monkeypatch.setattr(resource_snapshot, "read_database", AsyncMock(side_effect=RuntimeError("private")))
    requests = []

    async def send(self, request):
        requests.append(request)
        now = time.time()
        samples = [{"metric": {"host": host, "field": "sample"}, "value": [now, str(now)]}
                   for host in ("odroid", "n150")]
        return httpx.Response(200, json={"status": "success", "data": {"resultType": "vector", "result": samples}})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", send)
    client = TestClient(create_app(settings(ops_dagster_graphql_url="http://scheduler.invalid/graphql?private")))
    response = client.get(PATH, headers=ADMIN)
    assert response.status_code == 200
    assert "private" not in response.text and ".invalid" not in response.text
    assert [str(req.url) for req in requests] == ["http://metrics.invalid/api/v1/query"]
    assert len(requests[0].content) < 16 * 1024  # 게이트웨이는 URL 인코딩한 폼 전체 크기를 제한한다.
    query = parse_qs(requests[0].content.decode())["query"][0]
    assert "container_network_" not in query
    data = response.json()["data"]
    assert data["db"] is None and data["run_queue"] is None
    hosts = {h["host"]: h for h in data["hosts"]}
    assert hosts["odroid"]["psi"] is None and hosts["n150"]["psi"] is not None
    assert [d["mount"] for d in hosts["odroid"]["disks"]] == ["/", "/mnt/media"]
    assert [d["mount"] for d in hosts["n150"]["disks"]] == ["/"]
    assert len(data["containers"]) == 10
    assert all(c["host"] == "odroid" and c["shared_network"] and c["name"] in query for c in data["containers"])
    assert {c["name"] for c in data["containers"]} == {
        "kor-travel-forest-backend-1", "kor-travel-forest-dagster-code-server-1",
        "kor-travel-forest-frontend-1", "kor-travel-forest-forest-api-gateway-1",
        "kor-travel-forest-forest-admin-web-1", "kor-travel-forest-fuel-fuel-api-gateway-1",
        "kor-travel-forest-fuel-fuel-web-1", "kor-travel-shared-postgres",
        "kor-travel-dagster-daemon", "kor-travel-dagster-webserver",
    }
    assert {s["name"]: s["status"] for s in response.json()["meta"]["sources"]} == {
        "prometheus": "stale", "dagster": "unavailable", "postgres": "unavailable",
    }


@pytest.mark.asyncio
async def test_coalesces_reads_and_releases_lock_after_cancel(monkeypatch):
    started = asyncio.Event()

    async def blocked(*args, **kwargs):
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(resource_snapshot, "read_resources", blocked)
    reader = ops_resources.ResourceReader(object(), settings())
    task = asyncio.create_task(reader.read())
    await asyncio.wait_for(started.wait(), timeout=2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    async def refresh(*args, **kwargs):
        assert writing_var.get()
        await asyncio.sleep(0)
        return None, []

    read = AsyncMock(side_effect=refresh)
    monkeypatch.setattr(resource_snapshot, "read_resources", read)
    await asyncio.gather(reader.read(), reader.read())
    read.assert_awaited_once()
    reader._expires = 0
    await reader.read()
    assert read.await_count == 2 and not writing_var.get()
