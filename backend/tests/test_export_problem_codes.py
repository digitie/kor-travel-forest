"""`/v1/service/exports/*` 503의 가산 `code`·`Retry-After` 계약과 DB 일시 오류 분류(ADR-013).

계약 전문은 `docs/architecture/service-exports.md`의 "503 응답" 절이다.
"""

# ruff: noqa: F811

from __future__ import annotations

import asyncio
import socket
import ssl
import threading
import traceback
from datetime import timedelta
from types import SimpleNamespace
from uuid import uuid4

from conftest import plain_problem
import pytest
from conftest import ADMIN_HEADERS
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.exc import TimeoutError as PoolTimeoutError

from app import service_exports
from app.core import problems
from app.core.problems import (
    CodedHTTPException,
    DatabaseConnectError,
    DatabaseConnectTimeout,
    ProblemCode,
    is_transient_db_error,
    source_retry_after_seconds,
)
from app.core.time_utils import now_utc
from app.db import session as db_session
from app.db.session import create_engine_and_session_factory
from app.main import create_app
from test_service_exports import (  # noqa: F401
    EXPORT_PATH,
    HEADERS,
    LOOPBACK_CLIENT,
    SOURCE,
    TOKEN,
    _run,
    _set_state,
    export_client,
)


class _PgError(Exception):
    """asyncpg 오류처럼 `sqlstate`를 갖는 원래 driver 예외."""

    def __init__(self, message: str, sqlstate: str) -> None:
        super().__init__(message)
        self.sqlstate = sqlstate


def _db_error(sqlstate: str, *, cls=DBAPIError) -> DBAPIError:
    return cls("SELECT private_column FROM private_table", {"key": "synthetic-db-secret"},
               _PgError("synthetic driver text postgresql://private-user:private-password@host", sqlstate))


def _problem(response) -> tuple[str | None, str | None]:
    return response.json().get("code"), response.headers.get("retry-after")


# ---------------------------------------------------------------------------
# 순수 helper


def _state(now, *, started=None, success=None, error=None, updated=None):
    return SimpleNamespace(last_started_at=started, last_success_at=success, last_error=error,
                           updated_at=updated if updated is not None else (started or now))


def test_source_retry_after_hint_follows_collection_state() -> None:
    now = now_utc()
    run = timedelta(hours=2)
    hour = timedelta(hours=1)
    assert source_retry_after_seconds(None, run, now=now) == 1800
    # 진행 중이 아니면 1800이다. 다음 실행 시각은 Dagster 일정이 정한다.
    assert source_retry_after_seconds(_state(now, success=now - 30 * hour), run, now=now) == 1800
    # 진행 중인 run은 시작 + 예상 수행 시간으로 계산한다.
    started = now - timedelta(minutes=110)
    in_flight = _state(now, started=started, success=now - 30 * hour, error="previous failure", updated=started + timedelta(seconds=1))
    assert source_retry_after_seconds(in_flight, run, now=now) == 600
    # 예상 수행 시간을 넘긴 진행 중 run은 5분 뒤 다시 본다.
    overrun = _state(now, started=now - timedelta(hours=3), success=now - 30 * hour)
    assert source_retry_after_seconds(overrun, run, now=now) == 300
    # 시작 뒤 실패가 기록됐으면 진행 중이 아니다.
    failed = _state(now, started=now - hour, success=now - 30 * hour, error="provider failed", updated=now - timedelta(minutes=10))
    assert source_retry_after_seconds(failed, run, now=now) == 1800
    # 시작 기록이 예상 수행 시간의 3배보다 오래됐으면(죽은 run) 진행 중으로 보지 않는다.
    dead = _state(now, started=now - 7 * hour, success=now - 30 * hour)
    assert source_retry_after_seconds(dead, run, now=now) == 1800


def test_coded_exception_sets_integer_retry_after_and_defaults() -> None:
    exc = CodedHTTPException(503, "x", code=ProblemCode.EXPORT_BUSY)
    assert exc.headers == {"Retry-After": "10"} and exc.code == "EXPORT_BUSY" and exc.retry_after == 10
    assert problems.unavailable(ProblemCode.EXPORT_SOURCE_NOT_CURRENT, "x", retry_after=0).headers["Retry-After"] == "1"
    # 모든 code는 UPPER_SNAKE이고 기본 Retry-After가 있다(공통 표준 M3).
    for code in ProblemCode:
        assert code.value.isupper() and " " not in code.value
        assert problems.RETRY_AFTER_SECONDS[code] >= 1
    assert problems.problem_body(status=503, title="t", detail="d", instance="/i") == {
        "type": "about:blank", "title": "t", "status": 503, "detail": "d", "instance": "/i",
    }


@pytest.mark.parametrize(("error", "transient"), [
    (PoolTimeoutError("QueuePool limit of size 5 overflow 5 reached"), True),
    (DatabaseConnectError("refused"), True),
    (DatabaseConnectTimeout("timeout"), True),
    (_db_error("57P03"), True),   # cannot_connect_now(PG 기동 중)
    (_db_error("53300"), True),   # too_many_connections
    (_db_error("57P01"), True),   # admin_shutdown(PG 재시작)
    (_db_error("08006"), True),   # connection_failure
    (_db_error("08003", cls=OperationalError), True),
    (DBAPIError("SELECT 1", {}, RuntimeError("closed"), connection_invalidated=True), True),
    (_db_error("08P01"), False),  # protocol_violation: 결정적이라 다시 불러도 같다
    (DBAPIError("SELECT 1", {}, _PgError("protocol", "08P01"), connection_invalidated=True), False),
    (_db_error("57014"), False),  # statement timeout은 export snapshot 안에서만 따로 바꾼다
    (_db_error("55P03"), False),
    (_db_error("23505"), False),
    (_db_error("42601"), False),
    # 공용 web.db_errors: SQLSTATE 없는 OperationalError(접속 거부·끊김)는 일시 장애(503)다(예전에는 500).
    (OperationalError("SELECT 1", {}, RuntimeError("no sqlstate")), True),
    # 인증·접속 규칙·없는 DB처럼 기다려도 같은 접속 실패는 그대로 500이다.
    (OperationalError("SELECT 1", {}, RuntimeError('password authentication failed for user "x"')), False),
    (OperationalError("SELECT 1", {}, RuntimeError('database "x" does not exist')), False),
    (RuntimeError("other"), False),
    (ConnectionRefusedError("not from the DB engine"), False),
])
def test_transient_db_classification(error, transient) -> None:
    assert is_transient_db_error(error) is transient


def test_transient_classification_ignores_implicit_context() -> None:
    """처리 중 새로 난 예외(`__context__`)의 SQLSTATE는 분류를 바꾸지 않는다(공용판, 예전에는 `__context__`까지 봤다)."""
    try:
        try:
            raise _PgError("server closed the connection", "08006")
        except _PgError:
            raise DBAPIError("SELECT 1", {}, RuntimeError("no sqlstate")) from None
    except DBAPIError as error:
        assert error.__context__ is not None
        assert problems.database_sqlstate(error) is None
        assert is_transient_db_error(error) is False
    adapter = RuntimeError("adapter error")  # SQLAlchemy asyncpg adapter처럼 driver 예외를 __cause__로 잇는다.
    adapter.__cause__ = _PgError("server closed the connection", "08006")
    explicit = DBAPIError("SELECT 1", {}, adapter)
    assert problems.database_sqlstate(explicit) == "08006" and is_transient_db_error(explicit) is True


def test_connect_errors_keep_their_builtin_bases() -> None:
    # 기존 `except OSError`·`except TimeoutError` 처리가 그대로 잡는다.
    assert issubclass(DatabaseConnectError, ConnectionError)
    assert issubclass(DatabaseConnectTimeout, TimeoutError) and issubclass(DatabaseConnectTimeout, OSError)


# ---------------------------------------------------------------------------
# app handler: export 경로만 503 TRANSIENT_DB, 그 밖은 예전처럼 500


_ERRORS = {
    "pool": lambda: PoolTimeoutError("QueuePool limit reached, connection timed out, timeout 10.00 synthetic-db-secret"),
    "connect": lambda: DatabaseConnectError("데이터베이스에 접속하지 못했습니다."),
    "connect_timeout": lambda: DatabaseConnectTimeout("데이터베이스 접속 시간이 초과됐습니다."),
    "starting": lambda: _db_error("57P03"),
    "too_many": lambda: _db_error("53300", cls=OperationalError),
    "shutdown": lambda: _db_error("57P01"),
    "link": lambda: _db_error("08006"),
    "syntax": lambda: _db_error("42601"),
    "protocol": lambda: _db_error("08P01"),
    "unique": lambda: _db_error("23505"),
    "runtime": lambda: RuntimeError("synthetic-secret SELECT private_column"),
}
_TRANSIENT = {"pool", "connect", "connect_timeout", "starting", "too_many", "shutdown", "link"}


@pytest.fixture
def raising_client(test_settings):
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    app = create_app(test_settings)

    @app.get("/v1/service/exports/__synthetic-error")
    async def export_error(kind: str) -> None:
        raise _ERRORS[kind]()

    @app.get("/v1/forest/__synthetic-error")
    async def public_error(kind: str) -> None:
        raise _ERRORS[kind]()

    with TestClient(app, client=LOOPBACK_CLIENT, raise_server_exceptions=False) as client:
        yield client


@pytest.mark.parametrize("kind", sorted(_ERRORS))
def test_transient_db_errors_are_503_only_on_export_routes(raising_client, kind) -> None:
    export = raising_client.get("/v1/service/exports/__synthetic-error", params={"kind": kind})
    public = raising_client.get("/v1/forest/__synthetic-error", params={"kind": kind})
    for response in (export, public):
        assert response.headers["content-type"].startswith("application/problem+json")
        for private in ("synthetic-db-secret", "private_column", "private-password", "SELECT", "QueuePool"):
            assert private not in response.text
    # 공개·관리 경로는 일시 DB 오류도 예전과 같은 500 본문이다.
    assert public.status_code == 500 and "retry-after" not in public.headers
    assert plain_problem(public) == {"type": "about:blank", "title": "Internal Server Error", "status": 500,
                             "detail": "서버 내부 오류가 발생했습니다.", "instance": "/v1/forest/__synthetic-error", "code": "INTERNAL_ERROR"}
    if kind in _TRANSIENT:
        assert export.status_code == 503
        assert plain_problem(export) == {
            "type": "about:blank", "title": "Service Unavailable", "status": 503,
            "detail": problems.TRANSIENT_DB_DETAIL, "instance": "/v1/service/exports/__synthetic-error",
            "code": "TRANSIENT_DB",
        }
        assert export.headers["retry-after"] == "15"
    else:
        assert export.status_code == 500 and export.json()["code"] == "INTERNAL_ERROR" and "retry-after" not in export.headers


def test_non_export_database_errors_keep_their_original_exception(test_settings) -> None:
    """export가 아닌 경로·stream은 DB 예외 handler를 거치지 않는다 — 서버 로그의 예외 종류가 예전과 같다.

    앱 전체에 DB 예외 handler를 등록하면 Starlette가 이미 시작된 stream에서 원래 예외 대신
    `RuntimeError("Caught handled exception, but response already started.")`를 올린다(적대적 리뷰 P2-6).
    """
    from fastapi.responses import StreamingResponse

    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    app = create_app(test_settings)

    @app.get("/v1/forest/__synthetic-db-error")
    async def public_error() -> None:
        raise _ERRORS["pool"]()

    @app.get("/v1/forest/__synthetic-db-stream")
    async def public_stream() -> StreamingResponse:
        async def body():
            yield b"{"
            raise _ERRORS["link"]()
        return StreamingResponse(body(), media_type="application/json")

    @app.get("/v1/service/exports/__synthetic-db-stream")
    async def export_stream() -> StreamingResponse:
        async def body():
            yield b"{"
            raise _ERRORS["link"]()
        return StreamingResponse(body(), media_type="application/json")

    with TestClient(app, client=LOOPBACK_CLIENT) as client:
        with pytest.raises(PoolTimeoutError):
            client.get("/v1/forest/__synthetic-db-error")
        with pytest.raises(DBAPIError):
            client.get("/v1/forest/__synthetic-db-stream")
        # 응답이 이미 시작된 export stream은 503으로 바꿀 수 없으므로 원래 예외 그대로 올린다.
        with pytest.raises(DBAPIError):
            client.get("/v1/service/exports/__synthetic-db-stream", headers=HEADERS)


def test_export_outage_is_logged_as_error_once_per_window(raising_client, caplog, monkeypatch) -> None:
    from kortravelcommon.web import transient_db

    from app.core import export_guard
    clock = [1e12]  # 앞선 시험의 창과 겹치지 않게 먼 시각에서 시작한다.
    monkeypatch.setattr(transient_db, "monotonic", lambda: clock[0])
    with caplog.at_level("WARNING", logger="app.core.export_guard"):
        for _ in range(3):
            raising_client.get("/v1/service/exports/__synthetic-error", params={"kind": "connect"})
    records = [r for r in caplog.records if r.name == "app.core.export_guard"]
    assert [r.levelname for r in records] == ["ERROR", "WARNING", "WARNING"]
    message = records[0].getMessage()
    assert "mapped to 503" in message and "type=DatabaseConnectError" in message
    clock[0] += export_guard.OUTAGE_LOG_WINDOW_SECONDS
    with caplog.at_level("WARNING", logger="app.core.export_guard"):
        raising_client.get("/v1/service/exports/__synthetic-error", params={"kind": "link"})
    last = [r for r in caplog.records if r.name == "app.core.export_guard"][-1]
    assert last.levelname == "ERROR" and "repeated_in_previous_window=2" in last.getMessage()
    assert "cause=_PgError" in last.getMessage() and "sqlstate=08006" in last.getMessage()


def test_plain_http_exception_gets_only_the_shared_code(raising_client) -> None:
    response = raising_client.get(EXPORT_PATH)  # 토큰 없음 → 404로 경로를 숨긴다
    assert response.status_code == 404
    assert plain_problem(response)["code"] == "ROUTE_NOT_FOUND"
    assert "retry-after" not in response.headers


@pytest.fixture
def refused_database_url():
    # 고정 포트는 방화벽이 응답 없이 차단할 수 있다. 임시 포트를 점유하되 listen하지 않는다.
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        yield f"postgresql+asyncpg://u:p@127.0.0.1:{reserved.getsockname()[1]}/unreachable"


def test_unreachable_database_is_503_transient_on_export_and_500_elsewhere(export_client, refused_database_url) -> None:
    """실제 asyncpg 접속 거부: export는 503 TRANSIENT_DB, 다른 조회는 500, /health는 DB와 상관없이 200."""
    engine, factory = create_engine_and_session_factory(refused_database_url)
    original = export_client.app.state.session_factory
    export_client.app.state.session_factory = factory
    lenient = TestClient(export_client.app, client=LOOPBACK_CLIENT, raise_server_exceptions=False)
    try:
        exported = export_client.get(EXPORT_PATH, headers=HEADERS)
        health, read = lenient.get("/health"), lenient.get("/v1/forest/providers", headers=ADMIN_HEADERS)
    finally:
        export_client.app.state.session_factory = original
        asyncio.run(engine.dispose())
    assert exported.status_code == 503, exported.text
    assert _problem(exported) == ("TRANSIENT_DB", "15")
    assert "127.0.0.1" not in exported.text and "unreachable" not in exported.text
    assert health.status_code == 200
    assert read.status_code == 500 and read.json()["code"] == "INTERNAL_ERROR"


# ---------------------------------------------------------------------------
# DB 엔진 옵션


@pytest.mark.parametrize("collector", [False, True], ids=["api", "collector"])
async def test_database_errors_do_not_carry_query_values(test_settings, collector) -> None:
    values = {"word": "찾는 말", "latitude": 37.123456}
    engine, factory = create_engine_and_session_factory(test_settings.database_url, collector=collector)
    try:
        async with factory() as session:
            with pytest.raises(DBAPIError) as raised:
                await session.execute(text("SELECT 1 FROM no_such_table WHERE name = :word AND latitude = :latitude"), values)
    finally:
        await engine.dispose()
    message = "".join(traceback.format_exception(raised.value))
    assert "no_such_table" in message
    assert not [value for value in values.values() if str(value) in message]


def test_api_engine_bounds_connect_and_pool_wait_and_names_connections(monkeypatch) -> None:
    captured: dict[str, dict] = {}

    def fake_engine(url, **options):
        captured["options"] = options
        return SimpleNamespace(sync_engine=None)

    monkeypatch.setattr(db_session, "create_async_engine", fake_engine)
    monkeypatch.delenv("KOR_TRAVEL_FOREST_TEST_DATABASE", raising=False)
    db_session.create_engine_and_session_factory("postgresql://u:p@db/x")
    api = captured["options"]
    assert api["pool_timeout"] == 10 and api["connect_args"]["timeout"] == 10
    assert api["connect_args"]["server_settings"] == {
        "statement_timeout": "120s", "application_name": "kor-travel-forest-api", "jit": "off",
    }
    db_session.create_engine_and_session_factory("postgresql://u:p@db/x", collector=True)
    collector = captured["options"]
    assert "pool_timeout" not in collector
    assert collector["connect_args"]["server_settings"]["application_name"] == "kor-travel-forest-collector"
    # 세션 advisory lease 연결은 run 내내 idle in transaction이다 — 어느 엔진에도 이 백스톱을 두지 않는다.
    for options in (api, collector):
        settings = options["connect_args"]["server_settings"]
        assert "idle_in_transaction_session_timeout" not in settings and "transaction_timeout" not in settings
    assert "lock_timeout" not in api["connect_args"]["server_settings"]


def test_api_engine_marks_connect_failures_and_collector_keeps_raw_errors(monkeypatch) -> None:
    async def scenario():
        api, _ = create_engine_and_session_factory("postgresql+asyncpg://u:p@127.0.0.1:1/x")
        collector, _ = create_engine_and_session_factory("postgresql+asyncpg://u:p@127.0.0.1:1/x", collector=True)
        try:
            with pytest.raises(DatabaseConnectError) as refused:
                async with api.connect():
                    pass
            assert isinstance(refused.value.__cause__, OSError)
            with pytest.raises(OSError) as raw:
                async with collector.connect():
                    pass
            assert not isinstance(raw.value, DatabaseConnectError)

            def timing_out(*_args, **_kwargs):
                raise TimeoutError()
            monkeypatch.setattr(api.sync_engine.dialect, "connect", timing_out)
            with pytest.raises(DatabaseConnectTimeout):
                async with api.connect():
                    pass

            # 주소·인증서 설정 문제는 기다려도 풀리지 않으므로 TRANSIENT_DB로 표시하지 않는다.
            for error in (socket.gaierror(-2, "Name or service not known"),
                          ssl.SSLCertVerificationError(1, "certificate verify failed")):
                def failing(*_args, _error=error, **_kwargs):
                    raise _error
                monkeypatch.setattr(api.sync_engine.dialect, "connect", failing)
                with pytest.raises(type(error)) as raw:
                    async with api.connect():
                        pass
                assert not isinstance(raw.value, DatabaseConnectError) and not is_transient_db_error(raw.value)
        finally:
            await api.dispose()
            await collector.dispose()
    asyncio.run(scenario())


# ---------------------------------------------------------------------------
# 원천 항목 내보내기


def test_stale_retry_after_follows_the_collection_state(export_client) -> None:
    from app.service_exports import reference_stale_after
    stale_at = now_utc() - reference_stale_after(SOURCE) - timedelta(minutes=5)
    _run(export_client, lambda s: _set_state(s, SOURCE, last_success_at=stale_at))
    response = export_client.get(EXPORT_PATH, headers=HEADERS)
    assert response.status_code == 503 and response.json()["code"] == "EXPORT_SOURCE_NOT_CURRENT"
    assert response.headers["retry-after"] == "1800"
    # 진행 중인 수집(시작 2분 전)은 시작 + 10분까지 약 8분이다.
    started = now_utc() - timedelta(minutes=2)
    _run(export_client, lambda s: _set_state(s, SOURCE, last_started_at=started, updated_at=started))
    assert abs(int(export_client.get(EXPORT_PATH, headers=HEADERS).headers["retry-after"]) - 480) <= 5


# ---------------------------------------------------------------------------
# 실제 PostgreSQL driver: pool 대기 초과·도중 끊긴 연결·접속 수 초과


def _require_postgres(client):
    if client.app.state.engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL driver 회귀")


def test_postgres_pool_timeout_is_transient_503(export_client) -> None:
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    c = export_client
    _require_postgres(c)
    engine = create_async_engine(c.app.state.settings.database_url, pool_size=1, max_overflow=0, pool_timeout=0.5)
    original = c.app.state.session_factory

    async def checkout():
        connection = engine.connect()
        await connection.start()
        return connection

    factory = async_sessionmaker(**{**original.kw, "bind": engine})
    held = c.portal.call(checkout)
    try:
        c.app.state.session_factory = factory
        response = c.get(EXPORT_PATH, headers=HEADERS)
    finally:
        c.app.state.session_factory = original
        c.portal.call(held.close)
        c.portal.call(engine.dispose)
    assert response.status_code == 503, response.text
    assert _problem(response) == ("TRANSIENT_DB", "15")


def test_postgres_connection_terminated_mid_query_is_transient_503(export_client, monkeypatch) -> None:
    from sqlalchemy import text
    c = export_client
    _require_postgres(c)

    async def slow(session, *_args, **_kwargs):
        await session.execute(text("SELECT pg_sleep(15) /* terminate-me */"))

    monkeypatch.setattr(service_exports, "_state", slow)
    terminated, failure = [], []

    def terminate() -> None:
        async def run():
            engine, factory = create_engine_and_session_factory(c.app.state.settings.database_url)
            try:
                async with factory() as session:
                    for _ in range(200):
                        pid = await session.scalar(text(
                            "SELECT pid FROM pg_stat_activity WHERE query LIKE '%terminate-me%' "
                            "AND pid <> pg_backend_pid() AND state = 'active' LIMIT 1"))
                        if pid is not None:
                            terminated.append(await session.scalar(text("SELECT pg_terminate_backend(:pid)"),
                                                                   {"pid": pid}))
                            return
                        # pg_stat_activity는 transaction 안에서 처음 읽은 순간으로 고정된다 — 매번 transaction을 끝낸다.
                        await session.rollback()
                        await asyncio.sleep(0.05)
            finally:
                await engine.dispose()
        try:
            asyncio.run(run())
        except BaseException as exc:  # pragma: no cover - 진단용
            failure.append(exc)

    thread = threading.Thread(target=terminate, daemon=True)
    thread.start()
    response = c.get(EXPORT_PATH, headers=HEADERS)
    thread.join(15)
    assert not failure and terminated == [True]
    assert response.status_code == 503, response.text
    assert _problem(response) == ("TRANSIENT_DB", "15")


def test_postgres_too_many_connections_for_role_is_transient_503(export_client) -> None:
    from sqlalchemy import text
    from sqlalchemy.engine import make_url
    c = export_client
    _require_postgres(c)
    role = f"ktt_conn_limit_{uuid4().hex[:12]}"

    async def admin(statement):
        async with c.app.state.session_factory() as session:
            await session.execute(text(statement))
            await session.commit()

    try:
        asyncio.run(admin(f"CREATE ROLE {role} LOGIN PASSWORD 'limit-test' CONNECTION LIMIT 0"))
    except DBAPIError as exc:  # pragma: no cover - 권한 없는 DB
        pytest.skip(f"CREATE ROLE 권한 없음: {type(exc.orig).__name__}")
    url = make_url(c.app.state.settings.database_url).set(username=role, password="limit-test")
    engine, factory = create_engine_and_session_factory(url.render_as_string(hide_password=False))
    original = c.app.state.session_factory
    c.app.state.session_factory = factory
    try:
        response = c.get(EXPORT_PATH, headers=HEADERS)
    finally:
        c.app.state.session_factory = original
        asyncio.run(engine.dispose())
        asyncio.run(admin(f"DROP ROLE {role}"))
    assert response.status_code == 503, response.text
    assert _problem(response) == ("TRANSIENT_DB", "15")


# ---------------------------------------------------------------------------
# OpenAPI 계약


def test_openapi_declares_code_and_export_retry_after(tmp_path) -> None:
    from app.core.config import Settings
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'openapi.sqlite3'}",
                        data_go_kr_service_key=None, enable_api_docs=True)
    schema = create_app(settings).openapi()
    problem = schema["components"]["schemas"]["ProblemDetails"]
    assert {"code", "request_id", "errors"} <= set(problem["required"])
    assert problem["properties"]["code"]["pattern"] == "^[A-Z][A-Z0-9_]*$"
    export_paths = [path for path in schema["paths"] if path.startswith("/v1/service/exports/")]
    assert export_paths
    for path in export_paths:
        responses = schema["paths"][path]["get"]["responses"]
        assert "503" in responses, path
        assert responses["503"]["headers"]["Retry-After"]["schema"]["type"] == "integer"
    # 다른 경로의 503은 Retry-After를 약속하지 않는다.
    backups = schema["paths"]["/v1/admin/backups"]["post"]["responses"]["503"]
    assert "headers" not in backups


# ---------------------------------------------------------------------------
# 실행 중 확인: export 경로의 모든 503은 code와 Retry-After를 싣는다(정규식 대신 실제 응답, 적대적 리뷰 P1)


def test_every_export_503_carries_a_code_at_runtime(export_client, refused_database_url) -> None:
    import re

    c = export_client
    routes = sorted(path for path, item in c.app.openapi()["paths"].items()
                    if path.startswith("/v1/service/exports/") and "get" in item)
    # DB를 읽는 데까지 가는 요청.
    targets = {
        "/v1/service/exports/places": "/v1/service/exports/places?bbox=126,37,127,38",
        "/v1/service/exports/places/batch": f"/v1/service/exports/places/batch?id={uuid4()}",
        "/v1/service/exports/places/containing": "/v1/service/exports/places/containing?latitude=37.6&longitude=127",
        "/v1/service/exports/places/lists/{list_id}": f"/v1/service/exports/places/lists/{uuid4()}",
        "/v1/service/exports/places/search": "/v1/service/exports/places/search?q=%EB%B6%81%ED%95%9C%EC%82%B0",
        "/v1/service/exports/places/{place_id}": f"/v1/service/exports/places/{uuid4()}",
        "/v1/service/exports/source-features/{dataset}": EXPORT_PATH,
    }
    assert routes == list(targets)
    lenient = TestClient(c.app, client=LOOPBACK_CLIENT, raise_server_exceptions=False)
    seen: dict[str, set[str]] = {}

    def call(path):
        response = lenient.get(targets[path], headers=HEADERS)
        if response.status_code == 503:
            body = response.json()
            assert re.fullmatch(r"[A-Z][A-Z0-9_]*", str(body.get("code"))), (path, body)
            assert int(response.headers["retry-after"]) >= 1, path
            assert body["status"] == 503 and body["instance"].startswith("/v1/service/exports/")
            seen.setdefault(path, set()).add(body["code"])
        return response

    # 1) 빈 DB.
    for path in routes:
        call(path)
    assert "EXPORT_NO_HISTORY" in seen["/v1/service/exports/source-features/{dataset}"]
    # 2) DB에 닿지 못함(실제 asyncpg 접속 거부).
    engine, factory = create_engine_and_session_factory(refused_database_url)
    original = c.app.state.session_factory
    c.app.state.session_factory = factory
    try:
        for path in routes:
            call(path)
    finally:
        c.app.state.session_factory = original
        asyncio.run(engine.dispose())
    # DB를 읽는 export는 모두 한 번 이상 503을 냈고(그래서 위 검사를 실제로 거쳤고) 그 code는 모두 있었다.
    assert not set(routes) - set(seen), sorted(set(routes) - set(seen))
    assert all("TRANSIENT_DB" in codes for path, codes in seen.items()), seen
