"""저장 로그 REST의 접근 경계, 실제 PostgreSQL 검색·페이지와 요청 상세 계약."""

from __future__ import annotations

import os
from contextlib import aclosing, asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.core import ops_console, ops_live, ops_log_console, ops_rest
from app.core.config import Settings
from app.core.ops_log_console import _display
from app.main import create_app

PG_URL = os.getenv("TEST_DATABASE_URL", "")
needs_pg = pytest.mark.skipif(
    not PG_URL.startswith("postgres") or os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") != "1",
    reason="격리 PostgreSQL 운영 콘솔 시험",
)
LOGS = "/v1/ops/logs/console"
TIMELINE = "/v1/ops/timeline/"
CALLS = "/v1/ops/calls"
ADMIN = {"X-Kor-Travel-Forest-Admin-Proxy-Secret": "v" * 40, "X-Kor-Travel-Forest-Actor": "operator",
         "X-Kor-Travel-Forest-Roles": "operator"}


def config(url: str) -> Settings:
    return Settings(_env_file=None, database_url=url, enable_scheduler=False,
                    ops_telemetry_enabled=True, ops_purge_interval_seconds=0,
                    forest_admin_write_token=ADMIN["X-Kor-Travel-Forest-Admin-Proxy-Secret"])


@pytest.fixture
async def api():
    # 공용 DB의 업무 표·수집기 없이 실제 REST와 인증 의존성만 구동한다.
    settings = config(PG_URL if os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") == "1" and
                      PG_URL.startswith("postgres") else "postgresql+asyncpg://localhost:1/isolated")
    engine = ops_console.telemetry_engine(settings.database_url)
    runtime = ops_live.OpsRuntime(settings, fallback_engine=engine)
    app = FastAPI()
    async with aclosing(ops_rest.OpsRest(runtime)) as rest:
        app.include_router(ops_live.build_ops_router(
            runtime, not_found_detail="missing", rest_capabilities=ops_rest.CAPABILITIES,
        ), prefix="/v1/ops")
        app.include_router(ops_rest.build_router(rest, runtime, not_found_detail="missing"), prefix="/v1/ops")
        try:
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver",
                                   headers=ADMIN) as client:
                yield client, engine, ops_live.subject_for(settings, "operator")
        finally:
            await runtime.stop()
            await runtime.aclose()
            await engine.dispose()


async def test_anonymous_and_disabled_console() -> None:
    app = create_app(config("sqlite+aiosqlite:///:memory:"))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as client:
        for url in (LOGS, TIMELINE + str(uuid4())):
            assert (await client.get(url)).status_code == 404
            assert (await client.get(url, headers=ADMIN)).status_code == 404


@pytest.mark.parametrize(("scope", "status"), [("ops:read", 403), ("ops:logs", 404)])
async def test_both_scopes_required_before_reads(api, monkeypatch, scope, status):
    client, _, _ = api
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({scope}))
    monkeypatch.setattr(ops_live.OpsRuntime, "topic_names", lambda self: ["action", "log.tail", "dagster.run_log"])
    caps = (await client.get("/v1/ops/capabilities")).json()["data"]
    assert "logs" not in caps["capabilities"]
    assert caps["topics"] == []
    for path in (LOGS, TIMELINE + str(uuid4()), "/v1/ops/logs", "/v1/ops/logs?source=request"):
        assert (await client.get(path)).status_code == status


async def test_reject_invalid_parameters_before_reads(api):
    client, _, _ = api
    for query in ("source=path", "source=all&source=system", "run_id=other", "actor=other",
                  "minutes=30", "page_size=201", "page_size=0", "q=%00", "q=%0A", "q=" + "a" * 121,
                  "cursor=forged", "min_level=TRACE", "path=log"):
        response = await client.get(LOGS + "?" + query)
        assert response.status_code == 422, query
        assert response.headers["cache-control"] == "no-store"
    assert (await client.get(TIMELINE + "bad-id")).status_code == 422


def test_read_side_redaction():
    for value in ("Bearer synthetic-value", "https://example.test/?x=synthetic-value",
                  "/test?key=synthetic-value", "postgresql://user:synthetic-value@host/db"):
        assert "synthetic-value" not in _display(value)


async def test_missing_storage_is_not_empty_success(api, monkeypatch):
    client, _, _ = api

    def unavailable(*args, **kwargs):
        raise SQLAlchemyError("internal-test-message")

    monkeypatch.setattr(AsyncEngine, "connect", unavailable)
    for url in (LOGS, LOGS + "?source=audit", TIMELINE + str(uuid4())):
        response = await client.get(url)
        assert response.status_code == 503
        assert response.json()["code"] == "LOG_STORE_UNAVAILABLE"
        assert "internal-test-message" not in response.text


async def seed(engine, actor, rid, at):
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (at, log_id, level, logger, event, message, request_id, run_id, detail)
            VALUES (:at, :id, :level, 'Example', 'event', :msg, :rid, :run, '{"private":"hidden-detail"}')
        """), [
            {"at": at, "id": "s_" + rid, "level": "WARNING", "msg": "TeSt%_문자 Bearer hidden-value",
             "rid": rid, "run": None},
            {"at": at, "id": "r_" + rid, "level": "CRITICAL", "msg": "testX문자",
             "rid": rid, "run": "job-" + rid},
            {"at": at - timedelta(minutes=20), "id": "old_" + rid, "level": "DEBUG",
             "msg": "old", "rid": rid, "run": ""},
        ])
        await conn.execute(text("""
            INSERT INTO ops_console.ops_request_log (request_log_id, request_id, at, method, route,
                                                     status, duration_ms, client)
            VALUES (:id, :rid, :at, 'GET', '/safe?key=hidden-route', 503, 7, 'hidden-client')
        """), {"id": "http_" + rid, "rid": rid, "at": at})
        await conn.execute(text("""
            INSERT INTO ops_console.ops_action (actor, action_id, action, target_kind, target_id, tier,
                                               reason, request_fingerprint, request_id, state, result, created_at)
            VALUES (:actor, :id, 'run.cancel', 'run', :target, 1, 'hidden-reason', 'private', :rid,
                    'done', 'accepted', :at)
        """), [{"actor": who, "id": uuid4(), "target": target, "rid": rid, "at": at}
               for who, target in ((actor, "own"), ("different", "hidden-other"))])
        await conn.execute(text("""
            INSERT INTO ops_console.ops_call_log (call_id, direction, target, method, url, status, duration_ms,
                                                  started_at, ended_at, request_id)
            VALUES (:id, 'outbound', 'public', 'GET', 'https://test/hidden-url', 200, 2, :at, :at, :rid)
        """), {"id": "c_" + rid, "rid": rid, "at": at})


@needs_pg
async def test_stored_logs_paging_search_and_actor_boundary(api):
    client, engine, actor = api
    rid = str(uuid4())
    at = datetime.now(UTC) - timedelta(seconds=3)
    await seed(engine, actor, rid, at)
    # 기존 실시간 목록은 단일 원천과 원장 재개 위치를 그대로 유지한다.
    old = (await client.get("/v1/ops/logs", params={"request_id": rid})).json()
    assert len(old["data"]["items"]) == 3 and old["meta"]["ledger_id"]
    assert (await client.get("/v1/ops/logs?source=all")).status_code == 422
    initial = (await client.get(LOGS)).json()
    assert initial["meta"]["page"]["page_size"] == 9
    assert len(initial["data"]["items"]) <= 9 and initial["data"]["first_cursor"]
    base = {"q": rid.upper(), "page_size": 2}
    first = await client.get(LOGS, params=base)
    assert first.status_code == 200
    body = first.json()
    assert "total" not in body["meta"]["page"] and "counts" not in body["data"]
    assert body["meta"]["page"]["page_size"] == 2
    assert "hidden-" not in first.text
    next_page = body["meta"]["page"]["next_cursor"]
    first_cursor = body["data"]["first_cursor"]
    assert rid not in next_page
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (at, log_id, level, logger, message, request_id)
            VALUES (now(), :id, 'INFO', 'test', 'inserted', :rid)
        """), {"id": "new_" + rid, "rid": rid})
    restored = (await client.get(LOGS, params={**base, "cursor": first_cursor})).json()
    assert restored["data"] == body["data"]
    items = body["data"]["items"][:]
    while next_page:
        result = await client.get(LOGS, params={**base, "cursor": next_page})
        assert "hidden-" not in result.text
        payload = result.json()
        items.extend(payload["data"]["items"])
        next_page = payload["meta"]["page"].get("next_cursor")
        assert len(items) <= 5
    assert [item["source"] for item in items] == ["system", "run", "request", "audit", "system"]
    assert len({item["log_id"] for item in items}) == 5
    assert all("actor" not in item and "detail" not in item for item in items)
    for other in ({"source": "system"}, {"minutes": 15}, {"q": ""}, {"min_level": "INFO"},
                  {"page_size": 3}, {"cursor": first_cursor + "x"}):
        result = await client.get(LOGS, params={**base, "cursor": first_cursor, **other})
        assert result.status_code == 422 and result.json()["code"] == "CURSOR_TAMPERED"
    assert (await client.get(LOGS, params={**base, "cursor": first_cursor},
                             headers={"X-Kor-Travel-Forest-Actor": "different"})).status_code == 422

    async def search(**filters):
        response = await client.get(LOGS, params={"q": rid, **filters})
        assert response.status_code == 200
        return response.json()["data"]["items"]

    assert await search(q="hidden-value") == []
    assert await search(q="' OR 1=1 --") == []
    assert await search(q="hidden-detail") == []
    assert await search(q="hidden-reason") == []
    assert len(await search(minutes=15)) == 5
    assert len(await search(minutes=1440)) == 6
    assert [item["level"] for item in await search(min_level="ERROR")] == ["CRITICAL", "ERROR"]
    assert len(await search(source="system")) == 3
    assert len(await search(source="request", min_level="ERROR")) == 1
    assert len(await search(source="audit")) == 1
    assert await search(source="audit", min_level="WARNING") == []
    assert [row["source"] for row in await search(q="JOB-" + rid)] == ["run"]
    assert any(row["log_id"] == "s_" + rid for row in await search(q="test%_문자"))


@needs_pg
async def test_timeline_refs_redaction_missing_and_partial(api, monkeypatch):
    client, engine, actor = api
    rid = str(uuid4())
    await seed(engine, actor, rid, datetime.now(UTC))
    empty = await client.get(TIMELINE + str(uuid4()))
    assert empty.status_code == 200 and empty.json()["data"]["items"] == []
    assert "http" not in empty.json()["data"]
    response = await client.get(TIMELINE + rid)
    assert response.status_code == 200 and "hidden-" not in response.text
    data = response.json()["data"]
    assert data["request_id"] == rid
    assert data["http"] == {"method": "GET", "route": "/safe", "status": 503, "duration_ms": 7}
    assert [r["ref"] for r in data["items"] if r["kind"] == "request"] == [rid]
    assert [r["kind"] for r in data["items"]].count("action") == 1
    assert {r["kind"] for r in data["items"]} == {"request", "log", "action", "call"}
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_request_log (request_log_id, request_id, at, method, route, status, duration_ms)
            VALUES (:id, :rid, now(), 'GET', '/another', 200, 2)
        """), {"id": "second_" + rid, "rid": rid})
    assert "http" not in (await client.get(TIMELINE + rid)).json()["data"]
    monkeypatch.setattr(ops_log_console, "_REQUEST", "SELECT * FROM ops_console.missing_requests")
    monkeypatch.setitem(ops_log_console._TIMELINE, "request", "SELECT * FROM ops_console.missing_requests")
    for path in (TIMELINE + rid, LOGS + "?q=" + rid + "&page_size=1"):
        result = await client.get(path)
        assert result.status_code == 200 and "hidden-" not in result.text
        payload = result.json()
        assert payload["data"]["items"] and "http" not in payload["data"]
        assert "next_cursor" not in payload["meta"].get("page", {})
        assert any(s["status"] == "unavailable" for s in payload["meta"]["sources"])


@needs_pg
async def test_timeline_200_and_201(api):
    client, engine, _ = api
    rid = str(uuid4())
    for count in (200, 201):
        async with engine.begin() as conn:
            await conn.execute(text("""
                INSERT INTO ops_console.ops_log (log_id, at, level, logger, message, request_id)
                SELECT :rid || n::text, now(), 'INFO', 'test', 'row', :rid
                FROM generate_series(CAST(:first AS integer), CAST(:last AS integer)) AS n
            """), {"rid": rid, "first": 1 if count == 200 else 201, "last": count})
        response = (await client.get(TIMELINE + rid)).json()
        assert len(response["data"]["items"]) == 200
        source = response["meta"]["sources"][0]
        if count == 200:
            assert source["status"] == "ok"
        else:
            assert source["status"] == "stale" and source["reason"] == "TIMELINE_TRUNCATED"


@needs_pg
async def test_masked_search_does_not_displace_displayed_hits(api):
    client, engine, _ = api
    needle = uuid4().hex
    at = datetime.now(UTC) - timedelta(seconds=3)
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (log_id, at, level, logger, message)
            VALUES (:id, :at, 'INFO', 'lookup', :message)
        """), [{"id": needle + str(i), "at": at - timedelta(microseconds=i),
                "message": ("Bearer " if i in (0, 1, 3) else "job ") + needle}
               for i in range(5)])
    params = {"q": needle, "page_size": 1}
    first = (await client.get(LOGS, params=params)).json()
    assert [item["log_id"] for item in first["data"]["items"]] == [needle + "2"]
    cursor = first["meta"]["page"]["next_cursor"]
    last = (await client.get(LOGS, params={**params, "cursor": cursor})).json()
    assert [item["log_id"] for item in last["data"]["items"]] == [needle + "4"]
    assert "next_cursor" not in last["meta"]["page"]


@needs_pg
async def test_search_limit_is_partial_not_an_exact_count(api, monkeypatch):
    client, engine, _ = api
    monkeypatch.setattr("app.core.ops_log_console._SEARCH_LIMIT", 2)
    needle = uuid4().hex
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (log_id, at, level, logger, message)
            VALUES (:id, now(), 'INFO', 'lookup', :message)
        """), [{"id": needle + str(i), "message": "Bearer " + needle} for i in range(3)])
    result = (await client.get(LOGS, params={"q": needle, "page_size": 1})).json()
    assert not result["data"]["items"]
    assert result["meta"]["sources"][0]["reason"] == "LOG_SEARCH_TRUNCATED"
    assert result["meta"]["page"] == {"page_size": 1}


@needs_pg
async def test_hidden_match_counts_do_not_change_page_or_source_status(api, monkeypatch):
    client, engine, _ = api
    monkeypatch.setattr("app.core.ops_log_console._SEARCH_LIMIT", 8)
    marker = uuid4().hex
    at = datetime.now(UTC) - timedelta(seconds=1)
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (log_id, at, level, logger, message, run_id)
            VALUES (:id, :at, 'CRITICAL', 'probe', :message, 'job')
        """), [
            {"id": marker + str(i), "at": at, "message": "Bearer " + marker + ".nine"
             + (".eight" if i < 8 else "") + (".seven" if i < 7 else "")}
            for i in range(9)
        ])
    for suffix in (".none", ".seven", ".eight", ".nine"):
        result = (await client.get(LOGS, params={
            "source": "run", "min_level": "CRITICAL", "q": suffix, "page_size": 1,
        })).json()
        assert result["data"]["items"] == []
        assert result["meta"]["page"] == {"page_size": 1}
        assert [(s["status"], s.get("reason")) for s in result["meta"]["sources"]] == [
            ("stale", "LOG_SEARCH_TRUNCATED")
        ]


@needs_pg
async def test_late_arrival_requires_refresh_from_first_page(api):
    client, engine, _ = api
    rid = str(uuid4())
    at = datetime.now(UTC) - timedelta(minutes=1)

    async def insert(offset):
        async with engine.begin() as conn:
            await conn.execute(text("""
                INSERT INTO ops_console.ops_log (log_id, at, level, logger, message, request_id)
                VALUES (:id, :at, 'INFO', 'probe', 'message', :rid)
            """), {"id": f"{rid}-{offset}", "at": at + timedelta(seconds=offset), "rid": rid})

    async def page(**kwargs):
        return (await client.get(LOGS, params={"page_size": 1, "q": rid, **kwargs})).json()

    await insert(1)
    await insert(2)
    first = await page()
    assert first["data"]["items"][0]["log_id"] == f"{rid}-2"
    await insert(3)  # 더 최근에 발생했지만 첫 페이지를 보낸 뒤 저장됐다.
    restored = await page(cursor=first["data"]["first_cursor"])
    assert restored["data"] == first["data"]
    second = await page(cursor=first["meta"]["page"]["next_cursor"])
    assert second["meta"]["generated_at"] == first["meta"]["generated_at"]
    assert second["data"]["items"][0]["log_id"] == f"{rid}-1"
    assert (await page())["data"]["items"][0]["log_id"] == f"{rid}-3"


@needs_pg
async def test_shared_cursor_separates_identical_source_keys_and_sanitizes_before_search(api):
    client, engine, _ = api
    rid = str(uuid4())
    async with engine.begin() as conn:
        await conn.execute(text("""
            INSERT INTO ops_console.ops_log (log_id, at, level, logger, message, request_id, run_id)
            VALUES (:rid, now(), 'INFO', 'test', :rid, 'invalid-request-id', 'Bearer hidden-run')
        """), {"rid": rid})
        await conn.execute(text("""
            INSERT INTO ops_console.ops_request_log (request_log_id, request_id, at, method, route, status, duration_ms)
            VALUES (:rid, :rid, now(), 'GET', '/safe', 200, 1)
        """), {"rid": rid})
    params = {"page_size": 1, "q": rid}
    first = (await client.get(LOGS, params=params)).json()
    hit = first["data"]["items"][0]
    assert hit["source"] == "run" and hit["log_id"] == rid
    assert "request_id" not in hit and "hidden-run" not in hit["run_id"]
    cursor = first["meta"]["page"]["next_cursor"]
    second = (await client.get(LOGS, params={**params, "cursor": cursor})).json()
    assert second["data"]["items"][0]["source"] == "request"
    assert "next_cursor" not in second["meta"]["page"]
    for term in ("hidden-run", "invalid-request-id"):
        assert (await client.get(LOGS, params={"q": term})).json()["data"]["items"] == []


async def test_call_filters_and_revoked_access_before_database_reads(api, monkeypatch):
    client, _, _ = api
    for path in ("/inbound?request_id=invalid", "/inbound?page_size=0", "/inbound?page_size=201",
                 "/inbound?page_size=5&page_size=5", "/outbound?hours=169", "/outbound?hours=0",
                 "/outbound/list?target=https://example.test", "/outbound/list?cursor=forged",
                 "/inbound?actor=other", "/outbound/list?page_size=201"):
        assert (await client.get(CALLS + path)).status_code == 422, path
    for scopes, status in (({"ops:read"}, 403), ({"ops:logs"}, 404)):
        monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset(scopes))
        caps = (await client.get("/v1/ops/capabilities")).json()["data"]["capabilities"]
        assert ("calls" in caps) == ("ops:read" in scopes)
        for path in ("/outbound/list", "/c_example"):
            assert (await client.get(CALLS + path)).status_code == status
    for path in ("/outbound", "/inbound"):
        denied = await client.get(CALLS + path)
        assert denied.status_code == 404 and denied.json()["code"] == "OPS_UNAVAILABLE"
    for path in (CALLS + "/outbound", CALLS + "/inbound", CALLS + "/c_example", LOGS,
                 "/v1/ops/logs?source=request", TIMELINE + str(uuid4())):
        revoked = await client.get(path, headers={"X-Kor-Travel-Forest-Admin-Proxy-Secret": "revoked"})
        assert revoked.status_code == 404 and "code" not in revoked.json()


@needs_pg
async def test_legacy_request_logs_search_only_public_route(api):
    client, engine, actor = api
    rid = str(uuid4())
    await seed(engine, actor, rid, datetime.now(UTC))
    async with engine.begin() as conn:
        await conn.execute(text("""
            UPDATE ops_console.ops_request_log
            SET actor = 'hidden-actor', route = '/safe?location=hidden-query#hidden-fragment'
            WHERE request_id = :rid
        """), {"rid": rid})
    params = {"source": "request", "request_id": rid}
    result = await client.get("/v1/ops/logs", params={**params, "q": "/safe"})
    [row] = result.json()["data"]["items"]
    assert row["message"] == "GET /safe 503" and not row.get("actor")
    for term in ("hidden-query", "hidden-fragment", "hidden-actor"):
        hidden = await client.get("/v1/ops/logs", params={**params, "q": term})
        assert hidden.json()["data"]["items"] == []


@needs_pg
async def test_call_explorer_projection_sources_and_scoped_cursors(api, monkeypatch):
    client, engine, actor = api
    rid = str(uuid4())
    await seed(engine, actor, rid, datetime.now(UTC) - timedelta(seconds=1))
    target = "provider-" + uuid4().hex
    async with engine.begin() as conn:
        await conn.execute(text("""
            UPDATE ops_console.ops_request_log SET actor = 'hidden-actor', bytes_out = 123 WHERE request_id = :rid
        """), {"rid": rid})
        await conn.execute(text("""
            INSERT INTO ops_console.ops_call_log
                (call_id, direction, target, method, operation, url, status, duration_ms, started_at, ended_at, request_id)
            VALUES (:id, :direction, :target, 'GET', '/route?where=hidden-query#hidden-fragment',
                    'https://example.test/hidden-url', :status, 4, now(), now(), :rid)
        """), [{"id": f"c_{i}_{rid}", "target": target, "status": status, "rid": rid, "direction": direction}
               for i, (status, direction) in enumerate([(200, "outbound"), (None, "outbound"), (503, "inbound")])])
    result = (await client.get(CALLS + "/outbound")).json()
    stats = next(item for item in result["data"]["items"] if item["target"] == target)
    assert stats["calls"] == 2 and stats["errors"] == 1 and stats["last_call_at"]
    assert result["meta"]["sources"][0]["name"] == "ops_call_log"
    detail = await client.get(CALLS + "/c_0_" + rid)
    assert "hidden-" not in detail.text and detail.json()["data"]["url"] == "[REDACTED]"
    missing = await client.get(CALLS + "/c_2_" + rid)
    assert missing.status_code == 404 and missing.json()["code"] == "CALL_NOT_FOUND"
    timeline = (await client.get(TIMELINE + rid)).json()["data"]["items"]
    assert {item["ref"] for item in timeline if item["kind"] == "call"} == {
        "c_" + rid, "c_0_" + rid, "c_1_" + rid,
    }

    path = CALLS + "/outbound/list"
    params = {"target": target, "page_size": 1}
    first = await client.get(path, params=params)
    assert "hidden-" not in first.text
    item = first.json()["data"]["items"][0]
    assert item["operation"] == "/route" and item["url"] == "[REDACTED]"
    params["cursor"] = first.json()["meta"]["page"]["next_cursor"]
    second = (await client.get(path, params=params)).json()
    assert second["data"]["items"][0]["call_id"] != item["call_id"]
    for change in ({"target": "other"}, {"page_size": 2}):
        assert (await client.get(path, params={**params, **change})).status_code == 422
    assert (await client.get(path, params=params, headers={"X-Kor-Travel-Forest-Actor": "other"})).status_code == 422
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:read"}))
    assert (await client.get(path, params=params)).status_code == 403
    denied = await client.get(CALLS + "/inbound", params={"request_id": rid})
    assert denied.status_code == 403 and denied.json()["code"] == "LOG_SCOPE_REQUIRED"

    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:read", "ops:logs"}))
    inbound = await client.get(CALLS + "/inbound", params={"request_id": rid})
    assert inbound.status_code == 200
    assert "hidden-" not in inbound.text
    [record] = inbound.json()["data"]["items"]
    assert record["route"] == "/safe" and not {"actor", "client", "bytes_out"} & record.keys()
    assert inbound.json()["meta"]["sources"][0]["name"] == "ops_request_log"


@pytest.mark.parametrize("size", [200, 201])
async def test_call_target_limit_has_lookahead_and_discloses_truncation(api, monkeypatch, size):
    client, _, _ = api

    async def targets(self, sql, params):
        assert "LIMIT 201" in sql and "direction = 'outbound'" in sql
        assert params["end"] - params["start"] == timedelta(hours=24)
        return [dict(target=str(i), calls=1, errors=0, client_errors=0, p95_ms=1) for i in range(size)]

    monkeypatch.setattr(ops_rest.OpsReads, "rows", targets)
    result = (await client.get(CALLS + "/outbound")).json()
    assert len(result["data"]["items"]) == 200
    [source] = result["meta"]["sources"]
    if size == 201:
        assert source["status"] == "stale" and source["reason"] == "CALL_TARGETS_TRUNCATED"
    else:
        assert source["status"] == "ok"


@needs_pg
async def test_call_receipts_hide_endpoint_and_body_and_limit_to_twenty(api):
    _, engine, _ = api
    run_id = str(uuid4())
    at = datetime.now(UTC)
    # 업무 표에는 시험 데이터가 남지 않도록 같은 세션에서 읽고 롤백한다.
    async with AsyncSession(engine) as session:
        await session.execute(text("""
            WITH run AS (
                INSERT INTO collection_runs (started_at, status, trigger, orchestrator_run_id)
                VALUES (:at, 'success', 'test', :rid) RETURNING id
            )
            INSERT INTO raw_api_responses
                (collection_run_id, source, endpoint, status_code, body_text, received_at, parse_status)
            SELECT id, 'test', 'https://example.test/hidden-endpoint', 200, 'hidden-body', :at, 'received'
            FROM run CROSS JOIN generate_series(1, 21)
        """), {"at": at, "rid": run_id})
        receipts = await ops_console.raw_responses_for_call(
            session, {"run_id": run_id, "started_at": at, "ended_at": at},
        )
        assert len(receipts) == 20
        assert all(row["endpoint"] == "[REDACTED]" and "body_text" not in row for row in receipts)


async def test_partial_query_keeps_actor_binding_and_scoped_cursor(monkeypatch):
    from kortravelcommon.ops.action_store import ACTION_VISIBLE_SQL
    from kortravelcommon.ops.cursor import CursorCodec

    from app.core.ops_actions import OpsError
    from app.core.ops_reads import OpsReads

    seen = []

    class Storage:
        @asynccontextmanager
        async def connect(self):
            yield self

        @asynccontextmanager
        async def stream(self, statement, params):
            seen.append(params["audit_actor"])
            assert ACTION_VISIBLE_SQL in str(statement)

            async def rows():
                for key in ("b", "a"):
                    yield SimpleNamespace(
                        at=params["anchor"], log_id=f"audit:{key}", source="audit",
                        level="INFO", event=None, logger=None, message="matching",
                        request_id=None, run_id=None,
                    )

            yield rows()

    monkeypatch.setattr(ops_log_console, "_SEARCH_LIMIT", 1)
    reads = OpsReads(Storage(), CursorCodec({"test": bytes(32)}, "test"))

    async def read(actor, cursor=None):
        return await ops_log_console.stored_logs(
            reads, app="forest", audit_actor=actor, source="audit", minutes=15,
            page_size=5, cursor=cursor, q="match", min_level=None,
        )

    data, page, anchor, sources = await read("one")
    assert [item.log_id for item in data.items] == ["b"]
    assert page.next_cursor is None and sources[0].reason == "LOG_SEARCH_TRUNCATED"
    with pytest.raises(OpsError, match="CURSOR_TAMPERED"):
        await read("other", data.first_cursor)
    _, _, replay_anchor, _ = await read("one", data.first_cursor)
    assert seen == ["one", "one"] and replay_anchor == anchor
