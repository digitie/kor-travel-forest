# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""운영 콘솔 live 인증 경계와 PostgreSQL 원장 연결을 확인한다."""

from __future__ import annotations

import asyncio
import json
import os
from base64 import urlsafe_b64encode
from pathlib import Path
from unittest.mock import Mock
from uuid import uuid4

import pytest
from fastapi import FastAPI
from kortravelcommon.ops.events import emit_event
from kortravelcommon.ops.ticket import issue_ticket
from sqlalchemy import text
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core import ops_console, ops_live
from app.core.config import Settings
from app.db.ops_console_restore import reset_restored_ledger
from app.main import create_app

ORIGIN = "https://forest-admin.test"
TOKEN = "a" * 40
KEY = "x" * 40
PG_URL = os.getenv("TEST_DATABASE_URL", "")


@pytest.mark.parametrize(("raw", "normalized"), [
    ("https://Forest-Admin.test:443/", ORIGIN),
    ("http://[::1]:3000", "http://[::1]:3000"),
    ("http://[0:0:0:0:0:0:0:1]:3000", None),
    ("http://LOCALHOST:80/", "http://localhost"),
    ("http://127.0.0.1:3000", "http://127.0.0.1:3000"),
    ("http://127.1", None),
    ("https://127.000.000.001", None),
    ("https://a..test", None),
    ("https://forest-admin.test?", None),
    ("https://forest-admin.test\n", None),
    ("https://@forest-admin.test", None),
    ("https://forest-admin.test/#", None),
    ("https://forest-admin.test:0", None),
    ("http://forest-admin.test", None),
    ("https://forest-admin.test/other", None),
    ("https://forest-admin.test\\@other.test", None),
    ("*", None),
    ("null", None),
])
def test_origin_normalization(raw: str, normalized: str | None) -> None:
    assert ops_live.normalize_origin(raw) == normalized


@pytest.mark.parametrize("secret", [TOKEN, "<" + KEY + ">", "short", KEY + ",short"])
def test_ticket_key_validation(secret: str) -> None:
    settings = Settings(_env_file=None, forest_admin_write_token=TOKEN, kt_ops_live_ticket_secret=secret)
    assert ops_live.ticket_keys(settings) == ()


def test_live_disabled_and_http_admin_boundary(tmp_path: Path) -> None:
    settings = Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}",
                        enable_scheduler=False, forest_admin_write_token=TOKEN,
                        kt_ops_live_ticket_secret=KEY, kt_ops_live_allowed_origins=ORIGIN)
    headers = {"X-Forest-Admin-Token": TOKEN}
    with TestClient(create_app(settings)) as client:
        assert client.get("/v1/ops/capabilities").status_code == 404
        assert client.get("/v1/ops/capabilities", headers=headers).json()["data"]["topics"] == []
        assert client.get("/v1/ops/live/events", headers=headers).status_code == 404
        assert client.post("/v1/ops/live/ticket", headers=headers).status_code == 404
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            "/v1/ops/live", headers={"Origin": ORIGIN},
        ):
            pytest.fail("disabled websocket accepted")


def test_live_order_and_registered_topics_survive_cursor_outage(monkeypatch):
    settings = Settings(_env_file=None, database_url="sqlite+aiosqlite:///:memory:",
                        forest_admin_write_token=TOKEN, forest_ops_action_grants={})
    runtime = ops_live.OpsRuntime(settings, fallback_engine=Mock())
    runtime.live = True
    runtime.engine = Mock()
    runtime.engine.connect.side_effect = TimeoutError
    runtime.hub.topics = {
        spec.name: spec for spec in ops_live.DEFAULT_TOPICS
        if spec.name in {"dagster.run", "log.tail", "action"}
    }
    app = FastAPI()
    app.include_router(ops_live.build_ops_router(
        runtime, not_found_detail="missing", rest_capabilities=("calls", "logs", "resources"),
        actions=("run.cancel",),
    ))
    with TestClient(app, headers={ops_live.ADMIN_TOKEN_HEADER: TOKEN}) as client:
        body = client.get("/capabilities").json()
        assert "live_cursor" not in body["meta"]
        assert body["data"] == {
            "ops_contract": 1, "capabilities": ["live", "calls", "logs", "resources"],
            "topics": ["action", "dagster.run", "log.tail"], "actions": [],
        }
        monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:read"}))
        assert client.get("/capabilities").json()["data"] == {
            "ops_contract": 1, "capabilities": ["live", "calls"], "topics": ["dagster.run"], "actions": [],
        }


@pytest.mark.skipif(not PG_URL.startswith("postgres") or os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") != "1",
                    reason="PostgreSQL 통합 시험(TEST_DATABASE_URL)")
def test_live_ticket_replay_polling_and_ledger_replacement() -> None:
    settings = Settings(_env_file=None, database_url=PG_URL, enable_scheduler=False,
                        ops_telemetry_enabled=True, ops_purge_interval_seconds=0, forest_admin_write_token=TOKEN,
                        kt_ops_live_ticket_secret=KEY, kt_ops_live_allowed_origins=ORIGIN)
    headers = {"X-Forest-Admin-Token": TOKEN}
    ticket = issue_ticket(KEY, aud="forest-ops-live", sub=ops_live.subject_for(settings, "test"),
                          scopes=["ops:logs", "ops:read"], origin=ORIGIN)
    protocols = ["kt-ops-live.v1", ticket]
    marker = uuid4().hex
    source = "ops-console-integration-probe"

    async def emit_and_replace(*, replace: bool) -> None:
        engine = ops_console.telemetry_engine(PG_URL)
        try:
            if replace:
                async with engine.begin() as conn:
                    # pg_restore --no-acl로 생략되는 PUBLIC 기본 함수 권한을 재현한다.
                    await conn.execute(text("GRANT EXECUTE ON FUNCTION "
                                            "ops_console.emit_event(text,text,text,jsonb,text,text) TO PUBLIC"))
                await reset_restored_ledger(engine)
                async with engine.connect() as conn:
                    assert not await conn.scalar(text("""
                        SELECT EXISTS (
                            SELECT FROM pg_proc p
                            CROSS JOIN LATERAL aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
                            WHERE p.oid = 'ops_console.emit_event(text,text,text,jsonb,text,text)'::regprocedure
                              AND a.grantee = 0
                              AND a.privilege_type = 'EXECUTE'
                        )
                    """))
            else:
                async with engine.begin() as conn:
                    await emit_event(conn, "ops_console", topic="log.tail", key=marker, kind="log.line",
                                     data={"log_id": marker, "source": source, "level": "WARNING", "message": "probe"})
        finally:
            await engine.dispose()

    with TestClient(create_app(settings)) as client:
        caps = client.get("/v1/ops/capabilities", headers=headers).json()
        assert caps["data"]["topics"] == ["log.tail"]
        # 동작 기록은 실시간으로 내지 않는다. 채널은 역할을 보지 않아 운영자가 다른 계정의 동작을 받게 된다.
        for role in ("operator", "admin,operator"):
            actions = urlsafe_b64encode(json.dumps([{"sub_id": "a", "topic": "action", "since": "0"}]).encode()).decode().rstrip("=")
            denied = client.get("/v1/ops/live/events", params={"subs": actions},
                                headers={**headers, "X-Forest-Admin-Roles": role})
            assert denied.status_code == 422, denied.text
        spec = {
            "sub_id": "logs",
            "topic": "log.tail",
            "filter": {"source": source},
            "since": caps["meta"]["live_cursor"],
        }
        with pytest.raises(WebSocketDisconnect), client.websocket_connect(
            "/v1/ops/live", headers={"Origin": "https://other.test"}, subprotocols=protocols,
        ):
            pytest.fail("unlisted origin accepted")
        with client.websocket_connect("/v1/ops/live", headers={"Origin": ORIGIN}, subprotocols=protocols) as ws:
            assert ws.accepted_subprotocol == protocols[0]
            hello = ws.receive_json()
            assert (hello["ledger_id"], hello["topics_allowed"]) == (caps["meta"]["ledger_id"], ["log.tail"])
            ws.send_json({"type": "subscribe", "id": "sub-action", "subs": [{"sub_id": "a", "topic": "action", "since": "0"}]})
            refused = ws.receive_json()
            assert refused["type"] != "subscribed", refused
            ws.send_json({"type": "subscribe", "id": "sub-logs", "subs": [spec]})
            assert ws.receive_json()["type"] == "subscribed"
            asyncio.run(emit_and_replace(replace=False))
            assert ws.receive_json()["key"] == marker
            subs = urlsafe_b64encode(json.dumps([spec]).encode()).decode().rstrip("=")
            polled = client.get("/v1/ops/live/events", params={"subs": subs}, headers=headers)
            assert polled.status_code == 200
            assert marker in polled.text
            asyncio.run(emit_and_replace(replace=True))
            bye = ws.receive_json()
            assert (bye["type"], bye["code"], bye["reason"]) == ("bye", 1012, "ledger_reset")
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 1012
        with client.websocket_connect("/v1/ops/live", headers={"Origin": ORIGIN}, subprotocols=protocols) as ws:
            with pytest.raises(WebSocketDisconnect) as closed:
                ws.receive_json()
            assert closed.value.code == 4401
