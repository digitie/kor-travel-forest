# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""공용 운영 콘솔(kor-travel-common ops console) 관측 기록 배선 — OPS-CONSOLE-ADOPT.

정본: kor-travel-common `docs/architecture/ops-console.md` §9(요청 ID·저장 레코드·호출 로그)·§10(가림)·§11(보존),
ADR-023. 표는 migration `0064_ops_console`(common DDL 생성기 출력을 얼린 것)이 만든다.

- **요청 ID**: common `RequestIdMiddleware`를 Starlette `ServerErrorMiddleware` 바깥에 둔다(처리되지 않은 예외의 500에도
  `X-Request-ID`). 수신 `X-Request-ID`는 관리자 토큰이 맞는 요청(관리 BFF)만 믿는다 — 공개 gateway·브라우저가 고른 값으로
  타임라인을 섞지 못한다(§9.1).
- **요청 로그**(`ops_request_log`): common `RequestLogMiddleware` 규칙(오류·1초 이상·쓰기 전부, GET 10%) + 응답 없이 끝난
  요청(클라이언트가 끊음)은 499.
- **system 로그**(`ops_log` + 원장 `log.tail`): common `OpsLogHandler`(기본 WARNING 이상)를 root와 `uvicorn.error`에 단다.
  SQLAlchemy `[parameters: …]`와 설정된 원천 키 문자열을 한 번 더 지운다.
- **호출 로그**(`ops_call_log`): provider 라이브러리(`python-kric-api`·`python-krex-api`·`python-opinet-api`·
  `python-datagokr-api`·`python-krairport-api`·`python-kasi-api`·`python-vworld-api`·`python-places-api`)는
  httpx client를 각자 만든다. 라이브러리마다 client 주입 방식이 달라(ADR-004 — 라이브러리 기능을 backend에 다시 만들지 않는다)
  프로세스 안 httpx 기본 transport(`AsyncHTTPTransport`·`HTTPTransport`) 한 곳에 기록 훅을 건다. 기록 sink를 연
  프로세스(API lifespan, Dagster run worker의 op 실행 구간)에서만 기록하고, 그 밖(daemon·sensor·CLI)은 원래 함수 그대로다.
  target은 요청 host에서 정한다. 본문 읽기와 닫기까지 걸린 시간·받은 바이트를 센다. 본문은 저장하지 않는다 — 원천 응답 본문 보관은 계속 `raw_api_responses`가 맡는다.
  **`raw_api_responses` 참조**: Dagster run의 호출 기록은 `run_id`(= `collection_runs.orchestrator_run_id`)와 시각으로
  그 run의 `raw_api_responses`(`collection_run_id`)를 찾는다(`raw_response_scope`). 두 표 사이에 FK는 없다 — 호출 로그는
  손실 허용 큐로 쓰이고 30일 뒤 지워진다.
  브라우저 수집(OpiNet 브라우저·VADAHub·ITS 공개 지도 — Playwright)은 httpx가 아니라 기록되지 않는다(알려진 공백).
- **보존**: API lifespan의 1시간 주기 loop가 원장 24시간(seq 기준 `purge_ledger`)·`ops_log` 14일·요청 로그 7일·호출 로그
  30일·`ops_action` 400일(완료 행만)을 지운다. 표마다 실패를 격리한다.

DB 역할은 하나(`kor_travel_forest_app` = 소유자 = runtime)라 원장 표 직접 쓰기 금지는 코드 규칙이다 — 이 모듈과 앱은
`emit_event`/common writer로만 원장에 쓴다(`tests/test_ops_console.py`의 grep이 지킨다). PostgreSQL에서만 켠다(SQLite 개발 DB는
표가 없다).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import logging
import re
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable, Iterator, Mapping
from contextvars import copy_context
from datetime import datetime, timedelta
from functools import partial
from typing import Any
from urllib.parse import parse_qsl, quote, quote_plus, unquote, unquote_plus, urlsplit, urlunsplit

import asyncpg
import httpx
from kortravelcommon.auth import constant_time_equal
from kortravelcommon.ops.calllog import QueueCallSink, build_call_record
from kortravelcommon.ops.context import actor_var, bind_call_context, request_id_var, writing_var
from kortravelcommon.ops.events import LedgerConfig, purge_ledger
from kortravelcommon.ops.log_handler import OpsLogHandler, ops_log_writer
from kortravelcommon.ops.purge import purge_older_than, run_purge_jobs, wait_and_purge
from kortravelcommon.ops.redaction import redact_text
from kortravelcommon.ops.request_id import RequestIdMiddleware
from kortravelcommon.ops.request_log import request_log_writer, should_record
from kortravelcommon.ops.store import call_log_writer
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import StatementError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, create_async_engine

APP_NAME = "forest"
SCHEMA = "ops_console"
#: 원장·브리지 advisory 키의 앱 네임스페이스(int4). 0x4B545452 = 'KTTR'. migration 0064와 같은 값(시험이 대조).
NAMESPACE_KEY = 0x4B545452
LEDGER = LedgerConfig(namespace_key=NAMESPACE_KEY, schema=SCHEMA)

#: 표: (시각 열, 보존) — common 설계 §11 기본값. 원장(`ops_event`)은 seq 기준 24시간(`purge_ledger`).
RETENTION: dict[str, tuple[str, timedelta]] = {
    "ops_log": ("at", timedelta(days=14)),
    "ops_request_log": ("at", timedelta(days=7)),
    "ops_call_log": ("started_at", timedelta(days=30)),
    "ops_action": ("created_at", timedelta(days=400)),
    # Dagster 브리지 산출(migration 0065). 서명은 마지막 발생 뒤 180일 — 지우면 남은 발생·전달 행도 CASCADE로 함께 간다.
    # 서명을 맨 뒤에 둔다(그 전에 90일 지난 자식 행을 먼저 지워 CASCADE 묶음을 작게).
    "ops_run_summary": ("recorded_at", timedelta(days=90)),
    "ops_failure_occurrence": ("at", timedelta(days=90)),
    "ops_alert_delivery": ("created_at", timedelta(days=90)),
    "ops_failure_signature": ("last_seen_at", timedelta(days=180)),
}
LEDGER_KEEP = timedelta(hours=24)

#: 요청 host(끝 일치) → 호출 로그 target. 모르는 host는 host 그대로(키·경로는 담지 않는다). 순서가 우선순위다.
HOST_TARGETS: tuple[tuple[str, str], ...] = (
    ("apis.data.go.kr", "data.go.kr"),
    ("api.data.go.kr", "data.go.kr"),
    ("api.odcloud.kr", "data.go.kr"),
    ("data.go.kr", "data.go.kr"),
    ("openapi.kric.go.kr", "kric"),
    ("data.kric.go.kr", "kric"),
    ("kric.go.kr", "kric"),
    ("korail.com", "korail"),
    ("humetro.busan.kr", "humetro"),
    ("data.ex.co.kr", "krex"),
    ("ex.co.kr", "krex"),
    ("opinet.co.kr", "opinet"),
    ("airport.co.kr", "krairport"),
    ("airport.kr", "incheon-airport"),
    ("its.go.kr", "krits"),
    ("vworld.kr", "vworld"),
    ("dapi.kakao.com", "kakao"),
    ("vadahub.go.kr", "vadahub"),
    ("telegram.org", "telegram"),
)

#: 호출 기록의 `operation`(경로) 상한. 경로에 키가 들어가는 원천은 없지만(키는 query·header) 길이는 묶는다.
OPERATION_MAX_CHARS = 160

_log = logging.getLogger("app.ops_console")

# 이 프로세스가 기록을 쓰는 engine(API: lifespan이 연 작은 engine, run worker: run_telemetry가 연 작은 engine).
_engine: AsyncEngine | None = None
# 설정에서 가져온 원천 키·토큰 문자열(호출 URL·로그 message에서 한 번 더 지운다 — common 규칙 뒤 backstop).
_secret_values: tuple[str, ...] = ()
# 설정 host → target(geo·RustFS·Dagster처럼 배포마다 다른 host).
_configured_targets: dict[str, str] = {}


def enabled_for(settings: Any) -> bool:
    """이 설정에서 관측 기록을 켜는가 — PostgreSQL + `OPS_TELEMETRY_ENABLED`."""
    url = str(getattr(settings, "database_url", "") or "")
    return bool(getattr(settings, "ops_telemetry_enabled", False)) and url.startswith(("postgres", "postgresql"))


def active() -> bool:
    """이 프로세스에서 지금 기록하는가(sink가 열려 있는가)."""
    return _engine is not None


# --- 가림 backstop ---------------------------------------------------------------------------

# SQLAlchemy 오류 문장의 bind 값 덩어리(`[parameters: (...)]`). 닫는 `]`에 기대지 않는다(값 안의 `]`) — 다음 안내 줄이나 끝까지.
_SQL_PARAMETERS = re.compile(r"\[parameters: .*?(?=\(Background on this error|\Z)", re.DOTALL)
#: 지울 만한 길이의 비밀만 쓴다(짧은 값은 평범한 문자열과 겹친다).
_MIN_SECRET_CHARS = 8


def _secret_variants(value: str) -> set[str]:
    """비밀 한 값의 원문·URL 인코딩(1·2회, `+` 공백 포함)·디코딩 형태(`dagster.definitions._secret_forms`와 같은 범위)."""
    forms = {value, quote(value, safe=""), quote(quote(value, safe=""), safe=""), quote_plus(value), unquote(value),
             unquote_plus(value)}
    return {form for form in forms if len(form) >= _MIN_SECRET_CHARS}


def configured_secrets(settings: Any) -> tuple[str, ...]:
    names = (
        "data_go_kr_service_key", "public_parking_service_key", "kric_service_key", "kex_ex_api_key",
        "vworld_api_key", "kakao_rest_api_key", "forest_admin_write_token", "forest_service_export_token",
        "fuel_refresh_internal_token", "rustfs_secret_access_key", "rustfs_access_key_id",
        "forest_fuel_mcp_vworld_browser_key",
    )
    raw = {str(getattr(settings, name, None) or "").strip() for name in names}
    raw.add(str(getattr(settings, "kt_ops_telegram_bot_token", None) or "").strip())
    for name in ("openai_api_key", "forest_metrics_token"):
        secret = getattr(settings, name, None)
        if secret is not None and hasattr(secret, "get_secret_value"):
            raw.add(secret.get_secret_value().strip())
    raw.update(part.strip() for part in str(getattr(settings, "kt_ops_live_ticket_secret", None) or "").split(","))
    try:  # DB 비밀번호(예외 문장의 DSN)
        password = make_url(str(getattr(settings, "database_url", "") or "")).password
    except Exception:  # noqa: BLE001 - 형식이 아니면 건너뛴다
        password = None
    if password:
        raw.add(str(password))
    values: set[str] = set()
    for value in raw:
        if len(value) >= _MIN_SECRET_CHARS:
            values |= _secret_variants(value)
    return tuple(sorted(values, key=len, reverse=True))


def remember_secrets(values: Iterable[str | None]) -> None:
    """기동 뒤 생긴 비밀(관리자 설정의 provider 키 DB 값)을 가림 목록에 더한다. 이미 있던 값은 빼지 않는다."""
    global _secret_values
    added: set[str] = set()
    for value in values:
        value = (value or "").strip()
        if len(value) >= _MIN_SECRET_CHARS:
            added |= _secret_variants(value)
    if added - set(_secret_values):
        _secret_values = tuple(sorted(set(_secret_values) | added, key=len, reverse=True))


def scrub(value: str) -> str:
    """설정된 원천 키(인코딩 형태 포함)·DB 비밀번호·SQLAlchemy bind 값을 지운다(common 가림 뒤 한 번 더)."""
    for secret in _secret_values:
        if secret in value:
            value = value.replace(secret, "[REDACTED]")
    return _SQL_PARAMETERS.sub("[parameters: [REDACTED]]\n", value)


def _scrub_value(value: Any) -> Any:
    if isinstance(value, str):
        return scrub(_LOG_URL.sub(lambda match: redact_call_url(match[0]), value))
    if isinstance(value, dict):
        return {key: _scrub_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_scrub_value(item) for item in value]
    return value


#: 호출 URL에서 값을 지우는 query 이름(소문자). 공개 요청이 넘긴 사용자 위치·검색어가 원천 호출에 실린다(유가 MCP의
#: 역주소 `coord2address?x=&y=`, VWorld `point=` 등) — 30일 호출 로그에 사용자 위치를 남기지 않는다(§10 PII).
LOCATION_QUERY_PARAMS = frozenset({
    "x", "y", "lat", "lon", "lng", "latitude", "longitude", "point", "coords", "coord", "q", "query", "keyword",
    "address", "addr", "bbox", "radius", "psnshpnm",
})


def redact_call_url(url: str) -> str:
    """호출 URL: common 가림 + 위치·검색어 query 값 제거 + 설정 비밀 backstop."""
    try:
        parts = urlsplit(url)
        if parts.query:
            pairs = parse_qsl(parts.query, keep_blank_values=True)
            if any(key.lower() in LOCATION_QUERY_PARAMS for key, _ in pairs):
                query = "&".join(
                    f"{quote(key, safe='')}=" + ("[REDACTED:pii]" if key.lower() in LOCATION_QUERY_PARAMS
                                                 else quote(value, safe=":,"))
                    for key, value in pairs
                )
                url = urlunsplit((parts.scheme, parts.netloc, parts.path, query, parts.fragment))
    except ValueError:
        return "[REDACTED]"
    return scrub(redact_text(url))


_LOG_URL = re.compile(r"https?://[^\s<>\'\"\\]+", re.IGNORECASE)
_SQL_DIAGNOSTICS = re.compile(
    r"\[(?:SQL|parameters):|^\s*(?:DETAIL|HINT|CONTEXT|STATEMENT|QUERY):",
    re.IGNORECASE | re.MULTILINE,
)


def _log_database_error(record: logging.LogRecord) -> BaseException | None:
    args = record.args.values() if isinstance(record.args, Mapping) else record.args or ()
    queue = [arg for arg in args if isinstance(arg, BaseException)]
    if record.exc_info and record.exc_info[1] is not None:
        queue.append(record.exc_info[1])
    visited: set[int] = set()
    while queue:
        error = queue.pop()
        if id(error) in visited:
            continue
        visited.add(id(error))
        if isinstance(error, (StatementError, asyncpg.PostgresError)):
            return error
        queue.extend(cause for cause in (error.__cause__, error.__context__) if cause is not None)
    return None


# --- 기록 sink -------------------------------------------------------------------------------


def _require_engine() -> AsyncEngine:
    if _engine is None:
        raise RuntimeError("ops console 기록 engine이 없다")
    return _engine


async def _write_calls(records: list[dict[str, Any]]) -> None:
    await call_log_writer(_require_engine(), LEDGER)(records)


async def _write_requests(records: list[dict[str, Any]]) -> None:
    await request_log_writer(_require_engine(), LEDGER)(records)


async def _write_logs(records: list[dict[str, Any]]) -> None:
    await ops_log_writer(_require_engine(), LEDGER)(records)


class _Sink(QueueCallSink):
    """common `QueueCallSink` — 다른 이벤트 루프(Dagster op마다 `asyncio.run`)에서 시작한 task는 기다리지 않고 닫는다."""

    async def close(self, *, timeout: float) -> None:
        try:
            current: asyncio.AbstractEventLoop | None = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if self._loop is not None and self._loop is not current:
            self._task = None
        await self.stop(timeout=timeout)


class ForestOpsLogHandler(OpsLogHandler):
    """common `OpsLogHandler` + 설정된 원천 키(인코딩 형태)·DB 비밀번호·SQLAlchemy bind 값 제거 + 초당 상한.

    - 가림은 common이 2 KiB로 자르기 **전에** 한다(잘린 비밀 앞부분이 남지 않게): 예외 문장까지 합친 message를 먼저 지운 뒤
      common `build_record`에 넘긴다.
    - `sqlalchemy.engine` 로그(bind 값을 다른 모양으로 싣는다)는 남기지 않는다.
    - 초당 `RATE_PER_SECOND`(묶음 `BURST`)를 넘는 줄은 버리고 센다 — 공개 요청이 만드는 경고(잘못된 HTTP 요청 등)가
      `ops_log`·원장 `log.tail`·관리자 브라우저를 무한히 채우지 못한다. 버린 수는 다음 통과 줄의 `detail.dropped_since_last`.
    """

    RATE_PER_SECOND = 20.0
    BURST = 200.0

    def __init__(self, level: int = logging.WARNING) -> None:
        super().__init__(level)
        self._tokens = self.BURST
        self._refilled = time.monotonic()
        self.rate_dropped = 0
        self._dropped_since_last = 0

    def _allow(self) -> bool:
        now = time.monotonic()
        self._tokens = min(self.BURST, self._tokens + (now - self._refilled) * self.RATE_PER_SECOND)
        self._refilled = now
        if self._tokens >= 1:
            self._tokens -= 1
            return True
        self.rate_dropped += 1
        self._dropped_since_last += 1
        return False

    def emit(self, record: logging.LogRecord) -> None:
        if record.name.startswith("sqlalchemy.engine") or not self._allow():
            return
        super().emit(record)

    def build_record(self, record: logging.LogRecord) -> dict[str, Any]:
        database_error = _log_database_error(record)
        if database_error is not None:
            message = f"Database operation failed ({type(database_error).__name__})"
        else:
            try:
                message = record.getMessage()
            except Exception:  # noqa: BLE001
                message = str(record.msg)
            if record.exc_info and record.exc_info[1] is not None:
                exc = record.exc_info[1]
                message = f"{message} | {type(exc).__module__}.{type(exc).__qualname__}: {exc}"
        diagnostics = _SQL_DIAGNOSTICS.search(message) is not None
        clean = logging.makeLogRecord(record.__dict__)
        if database_error is not None or diagnostics:
            clean.ops_detail = {}
        if diagnostics:
            message = "Database operation failed (SQL diagnostic)"
        clean.msg = scrub(_LOG_URL.sub(lambda match: redact_call_url(match[0]), message))
        clean.args, clean.exc_info, clean.exc_text = None, None, None
        clean.ops_detail = _scrub_value(getattr(clean, "ops_detail", {}))
        built = super().build_record(clean)
        built["message"] = scrub(built["message"])
        detail = _scrub_value(built.get("detail") or {})
        if self._dropped_since_last:
            detail = {**detail, "dropped_since_last": self._dropped_since_last}
            self._dropped_since_last = 0
        built["detail"] = detail
        return built


call_sink = _Sink(_write_calls)
request_sink = _Sink(_write_requests)
log_handler = ForestOpsLogHandler(level=logging.WARNING)


# --- 아웃바운드 호출(httpx 기본 transport 훅) -------------------------------------------------


def _host_of(url: Any) -> str:
    try:
        return (urlsplit(str(url)).hostname or "").lower()
    except ValueError:
        return ""


def target_for(url: Any) -> str:
    """요청 URL의 host → 호출 로그 target(분류 이름). 키·경로·query는 담지 않는다."""
    host = _host_of(url)
    if not host:
        return "unknown"
    configured = _configured_targets.get(host)
    if configured:
        return configured
    for suffix, name in HOST_TARGETS:
        if host == suffix or host.endswith("." + suffix):
            return name
    return host[:200]


def operation_for(url: Any) -> str | None:
    """경로(query 없음)를 묶음 단위로 쓴다 — data.go.kr처럼 한 host가 여러 원천을 내는 곳을 화면이 가른다."""
    try:
        path = urlsplit(str(url)).path or ""
    except ValueError:
        return None
    # common 가림(텔레그램 `/bot<token>` 경로 등) + 설정 비밀 backstop. 자른 뒤 한 번 더(잘린 비밀 조각 대비 아님 — 원문 자체를 지운 뒤 자른다).
    path = scrub(redact_text(path))
    return path[:OPERATION_MAX_CHARS] or None


class _CallObservation:
    """본문을 보관하지 않고 forest 호출 한 건의 수신 바이트와 시간을 잰다."""

    def __init__(self, request: httpx.Request) -> None:
        self.request = request
        self.started_at = time.time()
        self.started = time.monotonic()
        self.context = copy_context()
        self.bytes_in = 0
        self.status: int | None = None
        self.finished = False
        self.decoding = False

    def finish(self, error: BaseException | None = None) -> None:
        if self.finished:
            return
        self.finished = True
        try:
            if active():
                self.context.run(self._submit, error)
        except Exception:  # noqa: BLE001 - 관측 실패 격리
            _log.debug("호출 기록 실패", exc_info=True)

    def _submit(self, error: BaseException | None) -> None:
        url = str(self.request.url)
        elapsed = time.monotonic() - self.started
        record = build_call_record(
            target=target_for(url), method=self.request.method, url=redact_call_url(url),
            started=self.started_at, ended=self.started_at + elapsed,
            status=self.status if error is None else None,
            bytes_in=self.bytes_in if self.status is not None else None,
            error=error, operation=operation_for(url),
        )
        record["url"] = scrub(record["url"])  # common이 다시 가린 값에도 backstop
        call_sink.submit(record)


class _AsyncObservedStream(httpx.AsyncByteStream):
    def __init__(self, stream: httpx.AsyncByteStream, call: _CallObservation) -> None:
        self.stream = stream
        self.call = call

    async def __aiter__(self) -> AsyncIterator[bytes]:
        try:
            async for chunk in self.stream:
                self.call.bytes_in += len(chunk)
                yield chunk
        except GeneratorExit:
            raise  # 본문을 일찍 그만 읽은 경우에도 aclose에서 기록한다.
        except BaseException as exc:
            self.call.finish(exc)
            raise

    async def aclose(self) -> None:
        try:
            await self.stream.aclose()
        except BaseException as exc:
            self.call.finish(exc)
            raise
        else:
            if not self.call.decoding:
                self.call.finish()


class _ObservedStream(httpx.SyncByteStream):
    def __init__(self, stream: httpx.SyncByteStream, call: _CallObservation) -> None:
        self.stream = stream
        self.call = call

    def __iter__(self) -> Iterator[bytes]:
        try:
            for chunk in self.stream:
                self.call.bytes_in += len(chunk)
                yield chunk
        except GeneratorExit:
            raise  # 본문을 일찍 그만 읽은 경우에도 close에서 기록한다.
        except BaseException as exc:
            self.call.finish(exc)
            raise

    def close(self) -> None:
        try:
            self.stream.close()
        except BaseException as exc:
            self.call.finish(exc)
            raise
        else:
            if not self.call.decoding:
                self.call.finish()


_ORIGINAL_ASYNC: Callable[..., Awaitable[httpx.Response]] | None = None
_ORIGINAL_SYNC: Callable[..., httpx.Response] | None = None
_ORIGINAL_ITER_BYTES = httpx.Response.iter_bytes
_ORIGINAL_AITER_BYTES = httpx.Response.aiter_bytes
_CALL_EXTENSION = "kt_forest_ops_call"


def _observed_bytes(response: httpx.Response, chunk_size: int | None = None) -> Iterator[bytes]:
    call = response.extensions.get(_CALL_EXTENSION)
    if not isinstance(call, _CallObservation) or call.finished:
        yield from _ORIGINAL_ITER_BYTES(response, chunk_size)
        return
    call.decoding = True
    try:
        yield from _ORIGINAL_ITER_BYTES(response, chunk_size)
    except BaseException as error:
        call.finish(error)
        raise
    else:
        call.finish()
    finally:
        call.decoding = False


async def _observed_async_bytes(
    response: httpx.Response, chunk_size: int | None = None,
) -> AsyncIterator[bytes]:
    call = response.extensions.get(_CALL_EXTENSION)
    tracked = isinstance(call, _CallObservation) and not call.finished
    if tracked:
        call.decoding = True
    try:
        async for chunk in _ORIGINAL_AITER_BYTES(response, chunk_size):
            yield chunk
    except BaseException as error:
        if tracked:
            call.finish(error)
        raise
    else:
        if tracked:
            call.finish()
    finally:
        if tracked:
            call.decoding = False


def install_http_call_log() -> None:
    """httpx 기본 transport 두 종에 기록 훅을 건다(멱등). 기록은 `active()`일 때만 한다."""
    global _ORIGINAL_ASYNC, _ORIGINAL_SYNC
    httpx.Response.iter_bytes = _observed_bytes  # type: ignore[method-assign]
    httpx.Response.aiter_bytes = _observed_async_bytes  # type: ignore[method-assign]
    if _ORIGINAL_ASYNC is None:
        original_async = httpx.AsyncHTTPTransport.handle_async_request
        _ORIGINAL_ASYNC = original_async

        async def handle_async_request(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
            if not active() or writing_var.get():
                return await original_async(self, request)
            call = _CallObservation(request)
            try:
                response = await original_async(self, request)
            except BaseException as exc:
                call.finish(exc)
                raise
            call.status = response.status_code
            if isinstance(response.stream, httpx.AsyncByteStream):
                response.extensions[_CALL_EXTENSION] = call
                response.stream = _AsyncObservedStream(response.stream, call)
            else:
                call.finish()
            return response

        httpx.AsyncHTTPTransport.handle_async_request = handle_async_request  # type: ignore[method-assign]
    if _ORIGINAL_SYNC is None:
        original_sync = httpx.HTTPTransport.handle_request
        _ORIGINAL_SYNC = original_sync

        def handle_request(self: httpx.HTTPTransport, request: httpx.Request) -> httpx.Response:
            if not active() or writing_var.get():
                return original_sync(self, request)
            call = _CallObservation(request)
            try:
                response = original_sync(self, request)
            except BaseException as exc:
                call.finish(exc)
                raise
            call.status = response.status_code
            if isinstance(response.stream, httpx.SyncByteStream):
                response.extensions[_CALL_EXTENSION] = call
                response.stream = _ObservedStream(response.stream, call)
            else:
                call.finish()
            return response

        httpx.HTTPTransport.handle_request = handle_request  # type: ignore[method-assign]


def uninstall_http_call_log() -> None:
    """시험용: 원래 함수로 되돌린다."""
    global _ORIGINAL_ASYNC, _ORIGINAL_SYNC
    httpx.Response.iter_bytes = _ORIGINAL_ITER_BYTES  # type: ignore[method-assign]
    httpx.Response.aiter_bytes = _ORIGINAL_AITER_BYTES  # type: ignore[method-assign]
    if _ORIGINAL_ASYNC is not None:
        httpx.AsyncHTTPTransport.handle_async_request = _ORIGINAL_ASYNC  # type: ignore[method-assign]
        _ORIGINAL_ASYNC = None
    if _ORIGINAL_SYNC is not None:
        httpx.HTTPTransport.handle_request = _ORIGINAL_SYNC  # type: ignore[method-assign]
        _ORIGINAL_SYNC = None


def raw_response_scope(call: dict[str, Any]) -> dict[str, Any] | None:
    """호출 기록 → 그 호출이 남긴 `raw_api_responses`를 찾는 조건(참조, FK 없음).

    Dagster run의 호출만 참조가 있다: `run_id` = `collection_runs.orchestrator_run_id`, `received_at`이 호출 시작 뒤 ~
    끝 + 여유 안. API 프로세스의 호출(실시간 시간표 조회 등)은 원천 응답을 저장하지 않으므로 None이다.
    """
    run_id = call.get("run_id")
    if not run_id:
        return None
    return {
        "orchestrator_run_id": run_id,
        "received_from": call.get("started_at"),
        "received_until": call.get("ended_at"),
        "slack_seconds": 120,
    }


RAW_RESPONSES_FOR_CALL_SQL = text(
    "SELECT r.id, r.source, '[REDACTED]' AS endpoint, r.status_code, r.received_at, r.parse_status "
    "FROM raw_api_responses r JOIN collection_runs c ON c.id = r.collection_run_id "
    "WHERE c.orchestrator_run_id = :orchestrator_run_id "
    "AND r.received_at >= CAST(:received_from AS timestamptz) "
    "AND r.received_at <= CAST(:received_until AS timestamptz) + make_interval(secs => :slack_seconds) "
    "ORDER BY r.received_at, r.id LIMIT 20"
)


async def raw_responses_for_call(session: AsyncSession, call: dict[str, Any]) -> list[dict[str, Any]]:
    """호출 기록이 가리키는 원천 응답 영수증(본문 없이 식별 열만). 참조가 없으면 빈 목록."""
    scope = raw_response_scope(call)
    if scope is None:
        return []
    rows = (await session.execute(RAW_RESPONSES_FOR_CALL_SQL, scope)).mappings().all()
    return [dict(row) for row in rows]


# --- 인바운드 요청 ---------------------------------------------------------------------------


def admin_token_matches(configured: str | None, provided: str | None) -> bool:
    """관리자 토큰 판정(`app.main` 관리자 경로와 같은 규칙: UTF-8 32바이트 이상 + 상수시간 비교)."""
    expected = (configured or "").encode("utf-8")
    return len(expected) >= 32 and constant_time_equal((provided or "").encode("utf-8"), expected)


def trust_request_id(settings: Any) -> Callable[[dict[str, Any]], bool]:
    """수신 `X-Request-ID`는 관리자 토큰이 맞는 요청(관리 BFF)에서만 믿는다(§9.1 타임라인 오염 방지)."""

    def trusted(scope: dict[str, Any]) -> bool:
        for name, value in scope.get("headers") or []:
            if name.lower() == b"x-forest-admin-token":
                return admin_token_matches(settings.forest_admin_write_token, value.decode("latin-1"))
        return False

    return trusted


def request_client_key(settings: Any) -> bytes:
    """요청 로그 client HMAC 키(§10 — IP 해시가 아니라 앱 비밀 키의 HMAC). 새 비밀을 두지 않는다.

    주차 이력 cursor 서명 키(`app.main`)처럼 운영 DB 접속 문자열의 비공개 자격증명에서 용도별로 파생한다. 재시작해도 같고,
    DB 비밀번호를 바꾸면 함께 바뀐다.
    """
    return hmac.new(str(settings.database_url).encode("utf-8"),
                    b"kor-travel-forest/ops-console/request-client/v1", hashlib.sha256).digest()


class ForestRequestLogMiddleware:
    """common `RequestLogMiddleware`와 같은 표본·모양 + 응답 없이 정상 반환(클라이언트가 끊음)은 499, 예외는 500."""

    def __init__(self, app: Any, *, sink: Any, client_key: bytes, sample_rate: float = 0.1, slow_ms: int = 1000,
                 roll: Callable[[], float] | None = None,
                 privileged: Callable[[dict[str, Any]], bool] | None = None) -> None:
        import random

        if len(client_key) < 32:
            raise ValueError("client_key는 32바이트 이상이어야 한다.")
        if not 0.0 <= sample_rate <= 1.0:
            raise ValueError("sample_rate는 0~1이다.")
        self.app = app
        self.sink = sink
        self.client_key = client_key
        self.sample_rate = sample_rate
        self.slow_ms = slow_ms
        self.roll = roll or random.random
        #: 관리 BFF 요청인가. 아니면(공개) 4xx도 표본만 남긴다 — 익명 404·422 폭주가 표를 무한히 채우지 않게.
        self.privileged = privileged or (lambda _scope: False)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or not active():
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        wall = time.time()
        status: int | None = None
        bytes_out = 0

        async def capture(message: dict[str, Any]) -> None:
            nonlocal status, bytes_out
            if message.get("type") == "http.response.start":
                status = int(message.get("status", 500))
            elif message.get("type") == "http.response.body":
                bytes_out += len(message.get("body") or b"")
            await send(message)

        failed = False
        try:
            await self.app(scope, receive, capture)
        except BaseException:
            failed = True
            raise
        finally:
            try:
                final = 500 if failed else (status if status is not None else 499)
                self._record(scope, final, bytes_out, started, wall)
            except Exception:  # noqa: BLE001 - 기록 실패가 응답을 바꾸지 않는다
                _log.debug("요청 기록 실패", exc_info=True)

    def _record(self, scope: dict[str, Any], status: int, bytes_out: int, started: float, wall: float) -> None:
        import uuid
        from datetime import timezone

        duration_ms = int((time.monotonic() - started) * 1000)
        method = str(scope.get("method", "GET")).upper()
        if 400 <= status < 499 and duration_ms < self.slow_ms and not self.privileged(scope):
            if self.roll() >= self.sample_rate:
                return
        elif not should_record(method, status, duration_ms, sample_rate=self.sample_rate, slow_ms=self.slow_ms,
                               roll=self.roll()):
            return
        route = scope.get("route")
        state = scope.get("state") or {}
        client = scope.get("client")
        actor = state.get("actor") or actor_var.get()
        error_code = state.get("ops_error_code")
        self.sink.submit({
            "request_log_id": "r_" + uuid.uuid4().hex,
            "request_id": state.get("request_id") or request_id_var.get() or "-",
            "at": datetime.fromtimestamp(wall, timezone(timedelta(hours=9), "KST")).isoformat(timespec="milliseconds"),
            "method": method,
            "route": getattr(route, "path", None) or "<unmatched>",
            "status": status,
            "duration_ms": duration_ms,
            "actor": None if actor is None else str(actor)[:200],
            "client": (hmac.new(self.client_key, str(client[0]).encode("utf-8"), hashlib.sha256).hexdigest()[:32]
                       if client else None),
            "bytes_out": bytes_out,
            "error_code": error_code if isinstance(error_code, str) and re.fullmatch(r"[A-Z][A-Z0-9_]{0,63}",
                                                                                   error_code) else None,
        })


def install_request_middleware(app: Any, settings: Any) -> None:
    """요청 로그(안쪽)와 요청 ID(가장 바깥, `ServerErrorMiddleware`보다 바깥)를 단다. 관측이 꺼져도 요청 ID는 단다."""
    if enabled_for(settings):
        app.add_middleware(ForestRequestLogMiddleware, sink=request_sink, client_key=request_client_key(settings),
                           sample_rate=float(settings.ops_request_log_sample_rate),
                           privileged=trust_request_id(settings))
    original = app.build_middleware_stack
    trusted = trust_request_id(settings)

    def build_middleware_stack() -> Any:
        return RequestIdMiddleware(original(), trust_incoming=trusted)

    app.build_middleware_stack = build_middleware_stack


# --- 보존 ------------------------------------------------------------------------------------


async def _purge_done_actions(engine: AsyncEngine, keep: timedelta, batch: int, budget_seconds: float) -> int:
    # 감사 행은 완료(`done`)만 지운다 — 진행 중 행은 guard trigger가 거부해 batch 전체가 실패한다.
    sql = text(
        f"DELETE FROM {SCHEMA}.ops_action WHERE id = ANY(ARRAY(SELECT id FROM {SCHEMA}.ops_action "  # noqa: S608
        "WHERE state = 'done' AND created_at < now() - make_interval(secs => :k) ORDER BY id LIMIT :b))"
    )
    deadline = time.monotonic() + budget_seconds
    total = 0
    while True:
        async with engine.begin() as conn:
            deleted = (await conn.execute(sql, {"k": keep.total_seconds(), "b": batch})).rowcount or 0
        total += deleted
        if deleted < batch or time.monotonic() >= deadline:
            return total


async def purge_once(engine: AsyncEngine, *, batch: int = 5000, budget_seconds: float = 30.0) -> dict[str, int]:
    """보존 기간이 지난 관측 행을 지운다(§11). 표마다 따로 실패한다 — 한 표의 실패가 다른 표를 막지 않는다."""

    async def ledger() -> int:
        _, deleted = await purge_ledger(engine, SCHEMA, keep=LEDGER_KEEP, batch=batch, budget_seconds=budget_seconds)
        return deleted

    async def purge_table(table: str) -> int:
        column, keep = RETENTION[table]
        if table == "ops_action":
            # 임대 만료 여부와 무관하게 진행 중인 동작은 보존한다.
            return await _purge_done_actions(engine, keep, batch, budget_seconds)
        return await purge_older_than(engine, f"{SCHEMA}.{table}", column, keep, batch=batch,
                                      budget_seconds=budget_seconds)

    totals, failed = await run_purge_jobs(
        ("ops_event", ledger), [(name, partial(purge_table, name)) for name in RETENTION],
    )
    if failed:
        _log.warning("ops console 보존 삭제 일부 실패: %s", ",".join(failed))
    return totals


async def _purge_loop(engine: AsyncEngine, stop: asyncio.Event, interval: float) -> None:
    async def cycle() -> None:
        totals = await purge_once(engine)
        if any(totals.values()):
            _log.info("ops console 보존 삭제 %s", totals)

    def on_error(exc: Exception) -> None:
        _log.warning("ops console 보존 삭제 실패(%s)", type(exc).__name__)

    await wait_and_purge(stop, interval, cycle, on_error)


# --- 수명 ------------------------------------------------------------------------------------

#: 종료 때 남은 기록을 비우는 전체 상한(초). DB가 응답하지 않으면 남은 기록을 버린다(손실 허용 관측).
STOP_BUDGET_SECONDS = 5.0
#: root에 다른 handler가 없을 때 붙이는 stderr handler. 우리 handler가 root에 붙으면 Python `lastResort`가 꺼져
#: 지금까지 docker logs로 가던 WARNING 이상이 사라진다(geo 리뷰 교훈) — 같은 모양으로 명시해 둔다.
_stderr_fallback: logging.Handler | None = None
_LOG_TARGETS = ("", "uvicorn.error")


def _configure(settings: Any) -> None:
    global _secret_values, _configured_targets
    _secret_values = configured_secrets(settings)
    targets: dict[str, str] = {}
    for attr, name in (("rustfs_endpoint_url", "rustfs"),):
        host = _host_of(getattr(settings, attr, None) or "")
        if host:
            targets[host] = name
    _configured_targets = targets


def _start_writers(engine: AsyncEngine, settings: Any) -> None:
    global _engine, _stderr_fallback
    _configure(settings)
    _engine = engine
    install_http_call_log()
    log_handler.setLevel(logging.getLevelName(str(settings.ops_log_level).upper()))
    root = logging.getLogger()
    if not root.handlers and _stderr_fallback is None:
        _stderr_fallback = logging.StreamHandler()
        _stderr_fallback.setLevel(logging.WARNING)
        root.addHandler(_stderr_fallback)
    for name in _LOG_TARGETS:
        target = logging.getLogger(name)
        if log_handler not in target.handlers:
            target.addHandler(log_handler)
    if log_handler.sink is None:
        log_handler.start(_write_logs)
    call_sink.start()
    request_sink.start()


async def _stop_writers() -> None:
    global _engine, _stderr_fallback
    for name in _LOG_TARGETS:
        logging.getLogger(name).removeHandler(log_handler)
    if _stderr_fallback is not None:
        logging.getLogger().removeHandler(_stderr_fallback)
        _stderr_fallback = None
    sink = log_handler.sink
    try:
        # 세 sink를 함께 기다린다 — 시간이 다 되면 gather 취소가 셋 모두에 닿는다.
        await asyncio.wait_for(
            asyncio.gather(
                *(() if sink is None else (sink.stop(timeout=STOP_BUDGET_SECONDS),)),
                call_sink.close(timeout=STOP_BUDGET_SECONDS), request_sink.close(timeout=STOP_BUDGET_SECONDS),
                return_exceptions=True,
            ),
            timeout=STOP_BUDGET_SECONDS,
        )
    except TimeoutError:
        pass  # 남은 기록은 버린다(손실 허용 관측)
    finally:
        log_handler.sink = None
        _engine = None


def asyncpg_url(database_url: str) -> str:
    if database_url.startswith("postgres://"):
        return "postgresql+asyncpg://" + database_url.removeprefix("postgres://")
    if database_url.startswith("postgresql://"):
        return "postgresql+asyncpg://" + database_url.removeprefix("postgresql://")
    return database_url


def ops_engine(database_url: str, *, application_name: str, pool_size: int = 1, max_overflow: int = 1,
               server_settings: dict[str, str] | None = None) -> AsyncEngine:
    """운영 콘솔 전용 작은 engine — 업무 pool을 쓰지 않고, 연결·문장·잠금 대기에 상한을 둔다."""
    return create_async_engine(
        asyncpg_url(database_url),
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_pre_ping=True,
        pool_timeout=5,
        pool_recycle=1800,
        hide_parameters=True,
        connect_args={
            "timeout": 5,
            "command_timeout": 30,
            "server_settings": {"statement_timeout": "30s", "lock_timeout": "2s", "jit": "off",
                                "application_name": application_name, **(server_settings or {})},
        },
    )


def telemetry_engine(database_url: str) -> AsyncEngine:
    """관측 기록 전용 작은 engine(1+1)."""
    return ops_engine(database_url, application_name="kor-travel-forest-ops")


@contextlib.asynccontextmanager
async def api_lifespan(settings: Any) -> AsyncIterator[None]:
    """API 프로세스: 세 큐와 보존 삭제 loop의 수명. 관측이 꺼졌으면 아무것도 하지 않는다."""
    if not enabled_for(settings):
        yield
        return
    engine = telemetry_engine(str(settings.database_url))
    _start_writers(engine, settings)
    stop = asyncio.Event()
    interval = float(settings.ops_purge_interval_seconds)
    purge_task = (asyncio.create_task(_purge_loop(engine, stop, interval), name="kt-forest-ops-purge")
                  if interval > 0 else None)
    try:
        yield
    finally:
        stop.set()
        if purge_task is not None:
            purge_task.cancel()
            await asyncio.gather(purge_task, return_exceptions=True)
        try:
            await _stop_writers()
        finally:
            await engine.dispose()


@contextlib.asynccontextmanager
async def run_telemetry(settings: Any, *, run_id: str | None, step_key: str | None,
                        request_id: str | None = None) -> AsyncIterator[None]:
    """Dagster run worker: op 실행(한 `asyncio.run`) 동안 호출·로그 기록을 열고 상관 키(`run_id`·`step_key`)를 단다.

    이미 열려 있으면(같은 프로세스 안 중첩) 상관 키만 단다. 종료 때 남은 기록을 비운다(상한 `STOP_BUDGET_SECONDS`).
    `request_id`는 run tag `kortravel/request_id`(그 run을 띄운 관리 동작의 요청 ID, §13.1-8)다 — 호출·로그 기록이 그 요청
    타임라인에 붙는다.
    """
    if not enabled_for(settings) or active():
        with bind_call_context(run_id=run_id, step_key=step_key, request_id=request_id):
            yield
        return
    engine = telemetry_engine(str(settings.database_url))
    _start_writers(engine, settings)
    try:
        with bind_call_context(run_id=run_id, step_key=step_key, request_id=request_id):
            yield
    finally:
        try:
            await _stop_writers()
        finally:
            await engine.dispose()


def iter_ledger_tables() -> Iterable[str]:
    """원장 표(직접 쓰기 금지 grep 대상)."""
    return ("ops_event", "ops_event_pending", "ops_event_txmark", "ops_event_watermark", "ops_event_seq")
