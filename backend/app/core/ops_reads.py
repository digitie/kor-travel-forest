"""운영 콘솔의 저장 레코드 조회. 정렬과 범위는 서버가 정한다."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from kortravelcommon.ops.cursor import CursorCodec, CursorTampered, query_fingerprint
from kortravelcommon.ops.events import read_live_position
from kortravelcommon.ops.log_query import read_log_rows
from kortravelcommon.ops.models import OpsPageMeta
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.ops_actions import OpsError
from app.core.ops_console import SCHEMA


@dataclass(frozen=True)
class ReadTable:
    table: str
    timestamp: str
    key: str
    columns: str
    search: str


# 호출 화면은 저장된 경로 템플릿·분류명만 쓴다. 과거 행에 남은 URL도 제외한다.
REQUEST_ROUTE = (
    "CASE WHEN route LIKE '/%' AND route NOT LIKE '//%' AND strpos(route, chr(92)) = 0 "
    "THEN split_part(split_part(route, '?', 1), '#', 1) ELSE '<unmatched>' END"
)
CALL_TARGET = "CASE WHEN target ~ '^[a-zA-Z0-9._:-]{1,200}$' THEN target ELSE 'unknown' END"
# 결과를 적지 못하고 처리할 시간이 지난 동작은 처리 중이 아니라 결과를 모르는 것이다.
SHOWN_RESULT_SQL = "coalesce(result, CASE WHEN lease_until < now() THEN 'unknown' END)"
INBOUND = ReadTable(
    "ops_request_log", "at", "request_log_id",
    f"request_log_id, request_id, at, method, {REQUEST_ROUTE} AS route, status, duration_ms, error_code",
    "",
)
REQUESTS = ReadTable(
    "ops_request_log", "at", "request_log_id",
    f"request_log_id, request_id, at, method, {REQUEST_ROUTE} AS route, status",
    f"concat_ws(' ', method, {REQUEST_ROUTE}, error_code)",
)
SYSTEM = ReadTable(
    "ops_log", "at", "log_id", "log_id, at, level, logger, event, message, request_id, run_id, actor, detail",
    "concat_ws(' ', logger, event, message)",
)
AUDIT = ReadTable(
    "ops_action", "created_at", "action_id",
    f"action_id::text AS action_id, created_at AS at, action, target_kind, target_id, {SHOWN_RESULT_SQL} AS result, "
    "coalesce(effect->>'actor_name', actor) AS actor, request_id, reason, reason_code",
    "concat_ws(' ', action, target_id, reason, reason_code)",
)
FAILURES = ReadTable(
    "ops_failure_signature", "last_seen_at", "signature",
    "signature, state, mute_until, job_keys, components, first_seen_at, last_seen_at, count_total, "
    "last_run_id, sample_message, ack_by, ack_at, ack_memo",
    "signature",
)
CALLS = ReadTable(
    "ops_call_log", "started_at", "call_id",
    f"call_id, direction, request_id, run_id, step_key, {CALL_TARGET} AS target, operation, method, "
    "'[REDACTED]' AS url, status, result_code, duration_ms, bytes_in, attempt, error_class, started_at, ended_at",
    "target",
)
LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


class OpsReads:
    def __init__(self, engine: AsyncEngine, cursor: CursorCodec) -> None:
        self.engine = engine
        self.cursor = cursor

    async def snapshot(self) -> dict[str, str]:
        async with self.engine.connect() as conn:
            conn = await conn.execution_options(isolation_level="REPEATABLE READ")
            async with conn.begin():
                seq, ledger_id = await read_live_position(conn, SCHEMA)
        return {"live_cursor": seq, "ledger_id": ledger_id}

    async def rows(self, sql: str, params: Mapping[str, Any] | None = None) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            return [dict(row) for row in (await conn.execute(text(sql), dict(params or {}))).mappings()]

    def decode(self, cursor: str | None, *, kind: str, fingerprint: str) -> Any:
        if cursor is None:
            return None
        try:
            return self.cursor.decode(cursor, kind=kind, fingerprint=fingerprint)
        except (CursorTampered, RecursionError) as exc:
            raise OpsError(422, "CURSOR_TAMPERED") from exc

    async def page(self, table: ReadTable, *, page_size: int, cursor: str | None,
                   filters: Mapping[str, Any], predicates: tuple[str, ...] = (),
                   params: Mapping[str, Any] | None = None) -> tuple[list[dict[str, Any]], OpsPageMeta]:
        # 식별자·SQL 절은 상수이고 사용자 입력은 바인딩한다. audit UUID도 문자열 정렬로 통일한다.
        order = f"{table.timestamp} DESC, {table.key}::text DESC"
        fp = query_fingerprint(order, filters)
        boundary = None
        after = self.decode(cursor, kind=table.table, fingerprint=fp)
        if after is not None:
            try:
                at = datetime.fromisoformat(after[0])
                identifier = after[1]
                if at.tzinfo is None or not isinstance(identifier, str):
                    raise ValueError
            except (ValueError, TypeError, IndexError, KeyError) as exc:
                raise OpsError(422, "CURSOR_TAMPERED") from exc
            boundary = (at, identifier)
        where = " AND ".join(predicates) if predicates else "TRUE"
        sql = (f"SELECT {table.columns}, {table.timestamp} AS cursor_at FROM {SCHEMA}.{table.table} "
               f"WHERE {where}")
        async with self.engine.connect() as conn:
            rows, more = await read_log_rows(
                conn, sql, params or {}, at_column=table.timestamp, key_column=f"{table.key}::text",
                after=boundary, page_size=page_size,
            )
        page = [dict(row._mapping) for row in rows]
        next_cursor = None
        if more:
            last = page[-1]
            # DB 마이크로초를 보존한다. 화면 표시의 밀리초로 정렬 키를 반올림하지 않는다.
            key = [last["cursor_at"].astimezone(UTC).isoformat(), str(last[table.key])]
            next_cursor = self.cursor.encode(kind=table.table, fingerprint=fp, key=key)
        for row in page:
            del row["cursor_at"]
        return page, OpsPageMeta(page_size=page_size, next_cursor=next_cursor)
