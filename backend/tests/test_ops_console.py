# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""공용 운영 콘솔 관측 기록(OPS-CONSOLE-ADOPT, `app/core/ops_console.py`·migration 0064).

PostgreSQL 통합 시험은 `TEST_DATABASE_URL` + `KOR_TRAVEL_FOREST_TEST_DATABASE=1`(CI backend job)에서만 돈다 — 스키마는
CI가 `alembic upgrade head`로 만든다.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import logging
import os
import re
import shutil
import subprocess
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from collections.abc import AsyncIterator, Iterator
from typing import Any
from unittest.mock import AsyncMock, MagicMock, Mock

import asyncpg
import httpcore
import httpx
import pytest
from fastapi.testclient import TestClient
from kric.exceptions import KricNetworkError
from kric.files import KricFileClient, KricFileDownload
from sqlalchemy import text

from app.core import ops_console
from app.core.config import Settings
from app.main import create_app

BACKEND = Path(__file__).resolve().parents[1]
MIGRATION = BACKEND / "alembic/versions/0064_ops_console.py"
TOKEN = "a" * 40


def _migration() -> Any:
    spec = importlib.util.spec_from_file_location("ops_console_0064", MIGRATION)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_revision_0064_stays_frozen() -> None:
    module = _migration()
    digest = hashlib.sha256("\0".join(module.FROZEN_STATEMENTS).encode()).hexdigest()
    assert digest == "9d970e91218e32872f67889525185db1df3a66004b7fd1986a13090800c6505f"
    assert module.SCHEMA == ops_console.SCHEMA == "ops_console"
    assert ops_console.LEDGER.namespace_key == 0x4B545452


def test_revision_0067_stays_frozen() -> None:
    path = BACKEND / "alembic/versions/0067_ops_console_store_patch.py"
    spec = importlib.util.spec_from_file_location("ops_console_0067", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.down_revision == "0066_highway_incident_identity"
    upgrade_digest = hashlib.sha256("\0".join(module.UPGRADE_SQL).encode()).hexdigest()
    downgrade_digest = hashlib.sha256("\0".join(module.DOWNGRADE_SQL).encode()).hexdigest()
    assert upgrade_digest == "edd7d17a08813ae1c44b3e870f09a8ea64d6c6b9ef1d3d7422d312bd67fd897f"
    assert downgrade_digest == "766bad46a99a28afc7c1eae563e197e364ce47bef00ad1354dbe3e502e70610b"


def test_revision_0070_freezes_common_170_store_patch() -> None:
    """0070은 py-v1.7.0의 `store_patch_sql`을 그대로 얼린다(설치된 Common과 어긋나면 이관을 다시 만든다)."""
    from kortravelcommon.ops.store import store_patch_sql

    path = BACKEND / "alembic/versions/0070_ops_console_store_parity.py"
    spec = importlib.util.spec_from_file_location("ops_console_0070", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert module.down_revision == "0069_admin_settings"
    assert module.UPGRADE_SQL == tuple(store_patch_sql(ops_console.LEDGER))
    # downgrade는 공용 `store_patch_downgrade_sql`(common #254)이다 — `op.execute(str)`가 bind로 읽을 표식이 없어야 한다.
    from kortravelcommon.ops.store import store_patch_downgrade_sql

    assert not hasattr(module, "DOWNGRADE_SQL")
    for statement in (*module.UPGRADE_SQL, *store_patch_downgrade_sql(ops_console.LEDGER)):
        assert not re.search(r"(?<![:\w]):[A-Za-z_]", statement), statement[:120]


def test_frozen_statements_have_no_bind_markers() -> None:
    """`op.execute(str)`는 SQLAlchemy `text()`라 `:name`을 bind로 읽는다. 얼린 문장에 그런 표식이 없어야 한다."""
    for statement in _migration().FROZEN_STATEMENTS:
        assert not re.search(r"(?<![:\w]):[A-Za-z_]", statement), statement[:120]


# 스키마 한정(`ops_console.`·f-string `{SCHEMA}.`·따옴표 식별자)이든 search_path 기대의 맨 이름이든 원장 표 이름을 잡는다.
_LEDGER = r"""[\w"{}.]*?\bops_event(?:_pending|_txmark|_watermark)?\b"""
_DIRECT_WRITE = re.compile(
    r"(?:INSERT\s+INTO\s+" + _LEDGER + r"|UPDATE\s+" + _LEDGER + r"|DELETE\s+FROM\s+" + _LEDGER
    + r"|TRUNCATE\s+(?:TABLE\s+)?" + _LEDGER + r"|COPY\s+" + _LEDGER
    + r"""|nextval\(|setval\(|DISABLE\s+TRIGGER|SET\s+CONSTRAINTS|Table\(\s*["']ops_event)""",
    re.IGNORECASE,
)


def test_app_code_never_writes_the_ledger_directly() -> None:
    """DB 역할이 하나(소유자 = runtime)라 권한이 원장 직접 쓰기를 막지 못한다 — 코드 규칙을 grep으로 지킨다(§5.7)."""
    # The database owner may rotate ledger_id after a restore. Allow exactly the
    # one maintenance statement while keeping the guard active in that file too.
    restore_path = BACKEND / "app/db/ops_console_restore.py"
    reset = "UPDATE ops_console.ops_event_watermark SET ledger_id = gen_random_uuid() WHERE id = 1"
    offenders = []
    for path in (BACKEND / "app").rglob("*.py"):
        contents = path.read_text(encoding="utf-8")
        if path == restore_path:
            contents = contents.replace(f'"{reset}"', "", 1)
        offenders.extend(
            f"{path.relative_to(BACKEND)}:{match.group(0)}"
            for match in _DIRECT_WRITE.finditer(contents)
        )
    assert offenders == []
    # 대조군: 패턴이 실제로 잡는다.
    for sample in ("INSERT INTO ops_console.ops_event (seq) VALUES (1)", "SET CONSTRAINTS ALL IMMEDIATE",
                   "delete from ops_console.ops_event_watermark", "SELECT nextval('ops_console.ops_event_seq')",
                   'INSERT INTO {SCHEMA}.ops_event (seq)', 'insert into "ops_console"."ops_event_pending" values (1)',
                   "UPDATE ops_event SET seq = 1", "ALTER TABLE x DISABLE TRIGGER ALL", "SELECT setval('s', 1)",
                   "Table('ops_event', metadata)"):
        assert _DIRECT_WRITE.search(sample), sample


@pytest.mark.parametrize(("url", "target"), [
    ("https://apis.data.go.kr/B551177/StatusOfParking/getTrackingParking?serviceKey=x", "data.go.kr"),
    ("https://openapi.kric.go.kr/openapi/convenientInfo/stationTimetable?serviceKey=x", "kric"),
    ("https://data.ex.co.kr/openapi/restinfo/restBestfoodList?key=x", "krex"),
    ("https://www.opinet.co.kr/api/avgAllPrice.do?code=x", "opinet"),
    ("http://openapi.airport.co.kr/service/rest/AirportParking/airportparkingRT", "krairport"),
    ("https://api.vworld.kr/req/address", "vworld"),
    ("https://dapi.kakao.com/v2/local/search/keyword.json", "kakao"),
    ("https://example.invalid/x", "example.invalid"),
    ("not a url", "unknown"),
])
def test_target_by_host(url: str, target: str) -> None:
    assert ops_console.target_for(url) == target


def test_scrub_removes_configured_secrets_and_sql_parameters(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ops_console, "_secret_values", ("SECRET-KEY-123456",))
    message = ("call failed https://x/?a=SECRET-KEY-123456 [SQL: SELECT 1] [parameters: ('서울 강남구',)]\n"
               "(Background on this error at: https://sqlalche.me/e/20/f405)")
    cleaned = ops_console.scrub(message)
    assert "SECRET-KEY-123456" not in cleaned and "서울" not in cleaned
    assert "[parameters: [REDACTED]]" in cleaned and "Background on this error" in cleaned
    settings = Settings(_env_file=None, database_url="sqlite+aiosqlite:///:memory:",
                        data_go_kr_service_key="short", kric_service_key="PROVIDER key/123")
    assert set(ops_console.configured_secrets(settings)) == {
        "PROVIDER key/123", "PROVIDER%20key%2F123", "PROVIDER%2520key%252F123", "PROVIDER+key%2F123",
    }


class _FakePool:
    """`AsyncHTTPTransport._pool` 대역 — 네트워크 없이 기본 transport의 훅을 지난다."""

    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail

    async def handle_async_request(self, request: httpcore.Request) -> httpcore.Response:
        if self.fail:
            raise httpcore.ConnectError("refused")
        return httpcore.Response(200, headers=[(b"content-length", b"2")], content=b"ok")

    async def aclose(self) -> None:
        return None

    async def __aenter__(self) -> _FakePool:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


def test_http_hook_records_provider_calls_only_while_active(monkeypatch: pytest.MonkeyPatch) -> None:
    records: list[dict[str, Any]] = []
    monkeypatch.setattr(ops_console.call_sink, "submit", records.append)
    monkeypatch.setattr(ops_console, "_secret_values", ("PROVIDERKEY99",))
    ops_console.install_http_call_log()
    try:
        async def call(fail: bool = False) -> None:
            transport = httpx.AsyncHTTPTransport()
            transport._pool = _FakePool(fail=fail)  # type: ignore[assignment]
            async with httpx.AsyncClient(transport=transport) as client:
                await client.get("https://apis.data.go.kr/B551177/StatusOfParking/get?serviceKey=PROVIDERKEY99&x=1")

        asyncio.run(call())  # 기록 sink가 닫혀 있다 → 기록 없음(daemon·sensor·CLI)
        assert records == []
        monkeypatch.setattr(ops_console, "_engine", object())
        asyncio.run(call())
        with pytest.raises(httpx.ConnectError):
            asyncio.run(call(fail=True))
    finally:
        ops_console.uninstall_http_call_log()
    ok, failed = records
    assert ok["target"] == "data.go.kr" and ok["status"] == 200 and ok["bytes_in"] == 2
    assert ok["operation"] == "/B551177/StatusOfParking/get"
    assert "PROVIDERKEY99" not in ok["url"] and "x=[REDACTED:pii]" in ok["url"]
    assert failed["status"] is None and failed["error_class"] == "httpx.ConnectError"


def test_kric_download_records_body_duration_and_partial_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    records: list[dict[str, Any]] = []
    clock = [100.0]
    monkeypatch.setattr(ops_console, "time", SimpleNamespace(time=lambda: 1_800_000_000,
                                                            monotonic=lambda: clock[0]))
    monkeypatch.setattr(ops_console.call_sink, "submit", records.append)
    monkeypatch.setattr(ops_console, "_engine", object())

    class Pool(_FakePool):
        async def handle_async_request(self, request: httpcore.Request) -> httpcore.Response:
            async def body() -> AsyncIterator[bytes]:
                before = len(records)
                clock[0] += 0.25
                yield b"first"
                assert len(records) == before
                clock[0] += 0.5
                if self.fail:
                    raise httpcore.ReadTimeout("body")
                yield b"second"

            clock[0] += 0.125
            return httpcore.Response(200, headers=[(b"content-length", b"11")], content=body())

    async def call(fail: bool) -> KricFileDownload:
        transport = httpx.AsyncHTTPTransport()
        transport._pool = Pool(fail=fail)  # type: ignore[assignment]
        async with httpx.AsyncClient(transport=transport) as client:
            return await KricFileClient(client=client).download_dataset(dataset_id=1)

    ops_console.install_http_call_log()
    try:
        assert asyncio.run(call(False)).content == b"firstsecond"
        with pytest.raises(KricNetworkError) as failure:
            asyncio.run(call(True))
        assert isinstance(failure.value.__cause__, httpx.ReadTimeout)
    finally:
        ops_console.uninstall_http_call_log()

    ok, failed = records
    assert (ok["target"], ok["status"], ok["bytes_in"], ok["duration_ms"]) == ("kric", 200, 11, 875)
    assert (failed["status"], failed["bytes_in"], failed["duration_ms"]) == (None, 5, 875)
    assert failed["error_class"] == "httpx.ReadTimeout"


@pytest.mark.parametrize("fail", [False, True])
def test_sync_call_hook_records_stream_once_on_close_or_error(monkeypatch: pytest.MonkeyPatch, fail: bool) -> None:
    records: list[dict[str, Any]] = []
    monkeypatch.setattr(ops_console.call_sink, "submit", records.append)
    monkeypatch.setattr(ops_console, "_engine", object())

    class Stream(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            yield b"a"
            if fail:
                raise httpx.ReadTimeout("body")
            yield b"b"

    def respond(_transport: httpx.HTTPTransport, _request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, stream=Stream())

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    ops_console.install_http_call_log()
    try:
        with httpx.Client() as client, client.stream("GET", "https://kric.go.kr/download") as response:
            assert records == []
            body = response.iter_raw()
            assert next(body) == b"a"
            if fail:
                with pytest.raises(httpx.ReadTimeout):
                    next(body)
            else:
                response.close()  # 소비자가 나머지 본문을 읽지 않아도 받은 양만 기록한다.
    finally:
        ops_console.uninstall_http_call_log()

    record, = records
    assert record["bytes_in"] == 1
    assert (record["status"], record["error_class"]) == (
        (None, "httpx.ReadTimeout") if fail else (200, None)
    )


def test_http_hook_never_breaks_the_call(monkeypatch: pytest.MonkeyPatch) -> None:
    """기록 생성이 실패해도 업무 호출은 그대로 끝난다."""
    def boom(_record: dict[str, Any]) -> None:
        raise RuntimeError("sink down")

    monkeypatch.setattr(ops_console.call_sink, "submit", boom)
    monkeypatch.setattr(ops_console, "_engine", object())
    ops_console.install_http_call_log()
    try:
        async def call() -> int:
            transport = httpx.AsyncHTTPTransport()
            transport._pool = _FakePool()  # type: ignore[assignment]
            async with httpx.AsyncClient(transport=transport) as client:
                return (await client.get("https://data.ex.co.kr/x")).status_code

        assert asyncio.run(call()) == 200
    finally:
        ops_console.uninstall_http_call_log()


def test_raw_response_reference_only_for_dagster_calls() -> None:
    assert ops_console.raw_response_scope({"run_id": None}) is None
    scope = ops_console.raw_response_scope({"run_id": "r1", "started_at": "a", "ended_at": "b"})
    assert scope == {"orchestrator_run_id": "r1", "received_from": "a", "received_until": "b", "slack_seconds": 120}


def _settings(tmp_path: Path, **overrides: Any) -> Settings:
    return Settings(_env_file=None, database_url=f"sqlite+aiosqlite:///{tmp_path / 't.sqlite3'}",
                    seed_sample_data=False, enable_scheduler=False, forest_admin_write_token=TOKEN, **overrides)


def test_every_response_has_server_request_id_and_only_admin_bff_ids_are_trusted(tmp_path: Path) -> None:
    rid = "3f2b8c1e-9a4d-4b7e-8c2f-1a2b3c4d5e6f"
    with TestClient(create_app(_settings(tmp_path))) as client:
        plain = client.get("/health")
        assert re.fullmatch(r"[0-9a-f-]{36}", plain.headers["x-request-id"])
        spoofed = client.get("/health", headers={"x-request-id": rid})
        assert spoofed.headers["x-request-id"] != rid
        wrong = client.get("/health", headers={"x-request-id": rid, "x-forest-admin-token": "b" * 40})
        assert wrong.headers["x-request-id"] != rid
        trusted = client.get("/health", headers={"x-request-id": rid, "x-forest-admin-token": TOKEN})
        assert trusted.headers["x-request-id"] == rid
        invalid = client.get("/health", headers={"x-request-id": "not-a-uuid", "x-forest-admin-token": TOKEN})
        assert invalid.headers["x-request-id"] != "not-a-uuid"


def test_unhandled_error_response_still_carries_request_id(tmp_path: Path) -> None:
    app = create_app(_settings(tmp_path))

    @app.get("/boom-ops-test")
    async def boom() -> None:
        raise RuntimeError("x")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom-ops-test")
    assert response.status_code == 500 and response.headers.get("x-request-id")


def test_request_log_status_for_disconnect_and_error(monkeypatch: pytest.MonkeyPatch) -> None:
    records: list[dict[str, Any]] = []

    class Sink:
        def submit(self, record: dict[str, Any]) -> None:
            records.append(record)

    monkeypatch.setattr(ops_console, "_engine", object())

    async def disconnected(scope: Any, receive: Any, send: Any) -> None:
        return None  # 응답 없이 끝남(클라이언트가 끊음)

    async def broken(scope: Any, receive: Any, send: Any) -> None:
        raise RuntimeError("x")

    async def broken_after_headers(scope: Any, receive: Any, send: Any) -> None:
        await send({"type": "http.response.start", "status": 200})
        await send({"type": "http.response.body", "body": b"a", "more_body": True})
        raise RuntimeError("x")

    async def send(message: Any) -> None:
        pass

    async def run(app: Any) -> None:
        middleware = ops_console.ForestRequestLogMiddleware(app, sink=Sink(), client_key=b"k" * 32,
                                                               sample_rate=0.0, roll=lambda: 1.0)
        await middleware({"type": "http", "method": "GET", "path": "/x", "client": ("1.2.3.4", 1)}, None, send)

    asyncio.run(run(disconnected))
    with pytest.raises(RuntimeError):
        asyncio.run(run(broken))
    with pytest.raises(RuntimeError):
        asyncio.run(run(broken_after_headers))
    assert [r["status"] for r in records] == [499, 500, 500]
    assert records[-1]["bytes_out"] == 1
    assert records[0]["client"] and "1.2.3.4" not in records[0]["client"]


# --- 보존 정리 -------------------------------------------------------------------------------


@pytest.mark.parametrize("fail", [False, True])
async def test_retention_order_budget_and_partial_failure(monkeypatch, fail):
    calls = []
    engine = Mock()

    async def ledger(db, schema, *, keep, batch, budget_seconds):
        calls.append(("ops_event", db, schema, keep, batch, budget_seconds))
        if fail:
            raise RuntimeError
        return 99, 3

    async def ordinary(db, table, column, keep, *, batch, budget_seconds):
        calls.append((table, db, column, keep, batch, budget_seconds))
        if fail and table == "ops_console.ops_request_log":
            raise RuntimeError
        return 2

    async def done(db, keep, batch, budget_seconds):
        calls.append(("done", db, "created_at", keep, batch, budget_seconds))
        return 1

    monkeypatch.setattr(ops_console, "purge_ledger", ledger)
    monkeypatch.setattr(ops_console, "purge_older_than", ordinary)
    monkeypatch.setattr(ops_console, "_purge_done_actions", done)
    totals = await ops_console.purge_once(engine, batch=7, budget_seconds=0.5)
    assert calls == [
        ("ops_event", engine, "ops_console", timedelta(hours=24), 7, 0.5),
        ("ops_console.ops_log", engine, "at", timedelta(days=14), 7, 0.5),
        ("ops_console.ops_request_log", engine, "at", timedelta(days=7), 7, 0.5),
        ("ops_console.ops_call_log", engine, "started_at", timedelta(days=30), 7, 0.5),
        ("done", engine, "created_at", timedelta(days=400), 7, 0.5),
        ("ops_console.ops_run_summary", engine, "recorded_at", timedelta(days=90), 7, 0.5),
        ("ops_console.ops_failure_occurrence", engine, "at", timedelta(days=90), 7, 0.5),
        ("ops_console.ops_alert_delivery", engine, "created_at", timedelta(days=90), 7, 0.5),
        ("ops_console.ops_failure_signature", engine, "last_seen_at", timedelta(days=180), 7, 0.5),
    ]
    expected = dict.fromkeys(ops_console.RETENTION, 2)
    expected.update(ops_event=3, ops_action=1)
    if fail:
        del expected["ops_event"], expected["ops_request_log"]
    assert totals == expected


async def test_done_actions_repeat_only_until_budget_expires(monkeypatch):
    engine = MagicMock()
    execute = AsyncMock(return_value=SimpleNamespace(rowcount=2))
    engine.begin.return_value.__aenter__.return_value.execute = execute
    clock = SimpleNamespace(monotonic=Mock(side_effect=[0, 0.1, 0.5]))
    monkeypatch.setattr(ops_console, "time", clock)
    keep = timedelta(days=400)
    assert await ops_console._purge_done_actions(engine, keep, 2, 0.5) == 4
    assert execute.await_count == 2
    for entry in execute.await_args_list:
        statement, params = entry.args
        # 임대가 만료된 진행 행도 확정하거나 지우지 않는다.
        assert str(statement).endswith(
            "WHERE state = 'done' AND created_at < now() - make_interval(secs => :k) ORDER BY id LIMIT :b))"
        )
        assert params == {"k": keep.total_seconds(), "b": 2}


async def test_retention_cancel_stops_following_jobs(monkeypatch):
    monkeypatch.setattr(ops_console, "purge_ledger", AsyncMock(side_effect=asyncio.CancelledError))
    ordinary, done = AsyncMock(), AsyncMock()
    monkeypatch.setattr(ops_console, "purge_older_than", ordinary)
    monkeypatch.setattr(ops_console, "_purge_done_actions", done)
    with pytest.raises(asyncio.CancelledError):
        await ops_console.purge_once(Mock())
    ordinary.assert_not_awaited()
    done.assert_not_awaited()


async def test_stop_before_first_interval_skips_retention(monkeypatch):
    purge = AsyncMock()
    monkeypatch.setattr(ops_console, "purge_once", purge)
    stop = asyncio.Event()
    task = asyncio.create_task(ops_console._purge_loop(Mock(), stop, 60))
    await asyncio.sleep(0)
    stop.set()
    await asyncio.wait_for(task, timeout=1)
    purge.assert_not_awaited()


# --- PostgreSQL 통합 -------------------------------------------------------------------------

PG_URL = os.getenv("TEST_DATABASE_URL", "")
needs_pg = pytest.mark.skipif(
    not (PG_URL.startswith(("postgres", "postgresql")) and os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") == "1"),
    reason="PostgreSQL 통합 시험(TEST_DATABASE_URL)",
)


@needs_pg
def test_postgres_unhandled_error_is_correlated_with_request_id() -> None:
    settings = Settings(_env_file=None, database_url=PG_URL, ops_telemetry_enabled=True, ops_purge_interval_seconds=0,
                        ops_request_log_sample_rate=0.0, slow_request_threshold_ms=0,
                        seed_sample_data=False, enable_scheduler=False)
    app = create_app(settings)

    @app.get("/boom-ops-pg-test")
    async def boom() -> None:
        raise RuntimeError("private content")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/boom-ops-pg-test")
    assert response.status_code == 500
    request_id = response.headers["x-request-id"]

    async def read_records() -> tuple[list[str], int | None]:
        engine = ops_console.telemetry_engine(PG_URL)
        try:
            async with engine.connect() as conn:
                params = {"request_id": request_id}
                logs = (await conn.scalars(text(
                    "SELECT message FROM ops_console.ops_log "
                    "WHERE request_id = :request_id AND logger = 'app.main' AND level = 'ERROR'"), params)).all()
                status = await conn.scalar(text(
                    "SELECT status FROM ops_console.ops_request_log WHERE request_id = :request_id"), params)
                return list(logs), status
        finally:
            await engine.dispose()

    logs, status = asyncio.run(read_records())
    assert logs == ["처리되지 않은 요청 오류 (RuntimeError)"]
    assert status == 500


@needs_pg
def test_postgres_telemetry_round_trip() -> None:
    """요청 로그·system 로그(+원장 `log.tail`)·호출 로그가 가린 채 남고, 보존 삭제는 만료 행만 지운다."""
    settings = Settings(_env_file=None, database_url=PG_URL, ops_telemetry_enabled=True, ops_purge_interval_seconds=0,
                        ops_request_log_sample_rate=1.0, forest_admin_write_token=TOKEN,
                        data_go_kr_service_key="PG-PROVIDER-KEY-1")
    marker = f"ops-console-test-{os.getpid()}"

    async def scenario() -> dict[str, Any]:
        engine = ops_console.telemetry_engine(PG_URL)
        try:
            async with engine.begin() as conn:
                before = await conn.scalar(text("SELECT coalesce(max(seq), 0) FROM ops_console.ops_event"))
            async with ops_console.api_lifespan(settings):
                transport = httpx.AsyncHTTPTransport()
                transport._pool = _FakePool()  # type: ignore[assignment]
                async with httpx.AsyncClient(transport=transport) as client:
                    await client.get(f"https://apis.data.go.kr/{marker}?serviceKey=PG-PROVIDER-KEY-1")
                logging.getLogger("app.services.test").warning("%s failed serviceKey=PG-PROVIDER-KEY-1", marker)
                ops_console.request_sink.submit({
                    "request_log_id": f"r_{marker}", "request_id": "-", "at": "2026-12-12T00:00:00+09:00",
                    "method": "POST", "route": "/v1/x", "status": 201, "duration_ms": 3, "actor": None,
                    "client": None, "bytes_out": 0, "error_code": None,
                })
            async with engine.begin() as conn:
                call = (await conn.execute(text(
                    "SELECT target, url, status FROM ops_console.ops_call_log WHERE operation = :op"),
                    {"op": f"/{marker}"})).mappings().one()
                log = (await conn.execute(text(
                    "SELECT level, message FROM ops_console.ops_log WHERE message LIKE :m"),
                    {"m": f"{marker}%"})).mappings().one()
                tail = await conn.scalar(text(
                    "SELECT count(*) FROM ops_console.ops_event WHERE topic = 'log.tail' AND seq > :s"), {"s": before})
                request = await conn.scalar(text(
                    "SELECT status FROM ops_console.ops_request_log WHERE request_log_id = :i"), {"i": f"r_{marker}"})
                await conn.execute(text(
                    "INSERT INTO ops_console.ops_call_log (call_id, direction, target, method, url, duration_ms, "
                    "started_at, ended_at) VALUES ('c_old_' || :m, 'outbound', 't', 'GET', 'u', 0, "
                    "now() - interval '31 days', now() - interval '31 days')"), {"m": marker})
            totals = await ops_console.purge_once(engine)
            async with engine.begin() as conn:
                old_left = await conn.scalar(text(
                    "SELECT count(*) FROM ops_console.ops_call_log WHERE call_id = 'c_old_' || :m"), {"m": marker})
                new_left = await conn.scalar(text(
                    "SELECT count(*) FROM ops_console.ops_call_log WHERE operation = :op"), {"op": f"/{marker}"})
            return {"call": dict(call), "log": dict(log), "tail": tail, "request": request, "totals": totals,
                    "old_left": old_left, "new_left": new_left}
        finally:
            ops_console.uninstall_http_call_log()
            await engine.dispose()

    result = asyncio.run(scenario())
    assert result["call"]["target"] == "data.go.kr" and result["call"]["status"] == 200
    assert "PG-PROVIDER-KEY-1" not in result["call"]["url"]
    assert result["log"]["level"] == "WARNING" and "PG-PROVIDER-KEY-1" not in result["log"]["message"]
    assert result["tail"] >= 1
    assert result["request"] == 201
    assert result["totals"]["ops_call_log"] >= 1 and result["old_left"] == 0 and result["new_left"] == 1


def test_call_url_and_operation_redaction(monkeypatch: pytest.MonkeyPatch) -> None:
    """경로의 Telegram bot token, 사용자 위치·검색어 query, 인코딩된 설정 키를 남기지 않는다(리뷰 반영)."""
    raw_key = "abc+DEF/ghi==KEY123"
    monkeypatch.setattr(ops_console, "_secret_values",
                        ops_console.configured_secrets(Settings(_env_file=None, data_go_kr_service_key=raw_key)))
    assert ops_console.operation_for("https://api.telegram.org/bot123456:ABCdef_ghi/sendMessage") == \
        "/bot[REDACTED]/sendMessage"
    url = ops_console.redact_call_url(
        "https://dapi.kakao.com/v2/local/geo/coord2address.json?x=127.123456&y=37.654321&input_coord=WGS84")
    assert "127.123456" not in url and "37.654321" not in url and "input_coord=WGS84" in url
    assert "강남" not in ops_console.redact_call_url("https://api.vworld.kr/req/search?query=강남역&type=place")
    encoded = "https://apis.data.go.kr/x/" + "abc%2BDEF%2Fghi%3D%3DKEY123" + "/json"
    assert "abc%2BDEF" not in ops_console.redact_call_url(encoded)
    assert "abc%2BDEF" not in (ops_console.operation_for(encoded) or "")


def test_db_password_is_a_configured_secret() -> None:
    secrets = ops_console.configured_secrets(Settings(
        _env_file=None, database_url="postgresql+asyncpg://u:VeryS3cretPassw0rd@db:5432/x"))
    assert "VeryS3cretPassw0rd" in secrets


def test_public_4xx_requests_are_sampled_but_admin_and_5xx_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    records: list[dict[str, Any]] = []

    class Sink:
        def submit(self, record: dict[str, Any]) -> None:
            records.append(record)

    monkeypatch.setattr(ops_console, "_engine", object())

    def respond(status: int) -> Any:
        async def app(scope: Any, receive: Any, send: Any) -> None:
            await send({"type": "http.response.start", "status": status, "headers": []})
            await send({"type": "http.response.body", "body": b""})
        return app

    async def run(status: int, admin: bool) -> None:
        middleware = ops_console.ForestRequestLogMiddleware(
            respond(status), sink=Sink(), client_key=b"k" * 32, sample_rate=0.1, roll=lambda: 0.5,
            privileged=lambda scope: admin)

        async def send(_message: Any) -> None:
            return None

        await middleware({"type": "http", "method": "GET", "path": "/x"}, None, send)

    for status, admin in ((404, False), (404, True), (500, False), (422, False)):
        asyncio.run(run(status, admin))
    assert [r["status"] for r in records] == [404, 500]


def test_log_handler_rate_limit_counts_dropped_lines() -> None:
    handler = ops_console.ForestOpsLogHandler()
    handler._tokens = 1.0
    handler.RATE_PER_SECOND = 0.0
    assert handler._allow() and not handler._allow() and handler.rate_dropped == 1
    record = logging.LogRecord("app.x", logging.WARNING, __file__, 1, "next", None, None)
    assert handler.build_record(record)["detail"] == {"dropped_since_last": 1}


def test_forest_log_discards_driver_diagnostics_and_location_values() -> None:
    error = asyncpg.InvalidTextRepresentationError("invalid input syntax: private value")
    failure = logging.LogRecord(
        "app.database", logging.ERROR, "test", 1, "failed %s", (error,),
        (type(error), error, None),
    )
    handler = ops_console.ForestOpsLogHandler()
    assert "InvalidTextRepresentationError" in handler.build_record(failure)["message"]
    assert "private value" not in handler.build_record(failure)["message"]
    location = "https://dapi.kakao.com/v2/local/geo/coord2address.json?x=127.123&y=37.123"
    warning = logging.LogRecord("app.reverse_geocode", logging.WARNING, "test", 1, "%s", (location,), None)
    warning.ops_detail = {"endpoint": location}
    sanitized = handler.build_record(warning)
    assert "127.123" not in str(sanitized) and "37.123" not in str(sanitized)


def test_gzip_decode_error_is_not_an_http_success(monkeypatch: pytest.MonkeyPatch) -> None:
    class InvalidGzip(httpx.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            yield b"not a gzip response"

    def respond(_transport: httpx.HTTPTransport, _request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, headers={"Content-Encoding": "gzip"}, stream=InvalidGzip())

    records: list[dict[str, Any]] = []
    monkeypatch.setattr(ops_console.call_sink, "submit", records.append)
    monkeypatch.setattr(ops_console, "_engine", object())
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", respond)
    ops_console.install_http_call_log()
    try:
        with httpx.Client() as client, pytest.raises(httpx.DecodingError):
            client.get("https://example.test/compressed")
    finally:
        ops_console.uninstall_http_call_log()
    row, = records
    assert (row["status"], row["error_class"]) == (None, "httpx.DecodingError")


@needs_pg
def test_real_archive_must_match_running_schema(tmp_path: Path) -> None:
    from app.db.session import ALEMBIC_HEAD
    from app.services.backup_restore import _postgres_command_database, _require_restore_revision

    if not shutil.which("pg_dump") or not shutil.which("pg_restore"):
        pytest.skip("pg_dump and pg_restore required")
    db_url, env = _postgres_command_database(PG_URL)
    archive = tmp_path / "test.dump"
    subprocess.run(
        ["pg_dump", "--format=custom", "--table=public.alembic_version",
         f"--file={archive}", "--dbname", db_url],
        env=env, check=True, timeout=20, capture_output=True,
    )
    _require_restore_revision(archive, ALEMBIC_HEAD, 10)
    with pytest.raises(ValueError, match="DB 리비전"):
        _require_restore_revision(archive, "0063_parking_series_from_slots", 10)
