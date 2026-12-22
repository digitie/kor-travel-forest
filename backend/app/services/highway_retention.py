"""고속도로 관측 이력 분할 유지와 보존 정리(0056).

`highway_traffic_snapshots`는 PostgreSQL에서 `observed_at` UTC 하루 범위 분할 표다. 매일 한 번(`highway_retention_job`):

1. 오늘부터 `premake_days`일치 하루 분할이 없으면 만든다. 빈 표를 `LIKE` 부모로 만든 뒤 `ATTACH PARTITION`으로 붙인다 —
   ATTACH는 부모에 SHARE UPDATE EXCLUSIVE만 잡아 수집 INSERT·공개 조회를 막지 않는다(`CREATE TABLE ... PARTITION OF`는 부모
   ACCESS EXCLUSIVE). 빈 표라 검증 읽기·인덱스 생성은 즉시 끝난다.
2. 상한이 보존 경계(`now - traffic_retention_days`) 이하인 분할을 `DETACH PARTITION ... CONCURRENTLY`로 뗀 뒤 지운다(파일 삭제 —
   WAL·VACUUM 비용 없이 디스크를 바로 돌려준다). 전환 전 기존 표(`*_legacy`, `MINVALUE`~전환 시각)도 같은 규칙으로 한 번에 빠진다.
   앞선 실행이 떼기 도중 끊겨 "detach pending"으로 남은 분할은 `FINALIZE`로 마저 뗀다. 떼었지만 DROP이 실패했거나 만든 뒤
   ATTACH가 실패해 부모에 없는 이름 모양 표(고아)는 실행 처음과 끝에 지운다. 전환 시각이 지난 기존 표는 autovacuum을 끈다.
3. 돌발은 마지막 확인이 `incident_retention_days`보다 오래된 사건 행(`highway_incidents.last_seen_at`)을 먼저 지우고, 그 다음
   마지막 확인(`collected_at`)이 그보다 오래된 상태 행 중 어떤 사건 행도 최신 상태로 가리키지 않는 행을 지운다 — 사건의 최신
   상태 행은 `collected_at`이 처음 본 시각에 머물러 있으므로(ADR-020) 사건 행이 남아 있는 동안 지우지 않는다. 고속도로 원본 응답
   (`raw_api_responses`의 `krex_traffic_flow`·`krex_traffic_incident`)은 받은 지 각 보존 기간이 지난 행을 작은 묶음으로 지운다.
   돌발 보존은 통계 API 최대 기간(90일)보다 길어야 한다(통계가 사건 행을 센다).

소통 원본을 지워도 5분 사전 집계(`highway_traffic_five_minute_statistics`)는 남는다. 통계 API의 시작 경계 5분 미만 구간만 원본을
읽으므로, 보존 기간보다 긴 `days`의 시작 경계는 다음 5분 경계부터 센다. 장기 어긋남 복구는 원본이 없는 구간을 재대조하지 않는다.

모든 DDL은 `lock_timeout`을 둔다. 잠금을 못 잡으면 그 분할만 건너뛰고(결과 `errors`) 다음 날 다시 한다. 수집과 같은 Dagster run
group(`highway`, 상한 1)이라 수집 INSERT와 겹치지 않는다.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from kortravelcommon.pg_errors import original_sqlstate
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc

PARENT = "highway_traffic_snapshots"
LEGACY = "highway_traffic_snapshots_legacy"
PARTITION_PREFIX = "highway_traffic_snapshots_p"
#: 이 저장소가 만들고 지우는 분할 이름. 이 모양이 아닌 분할은 건드리지 않는다.
PARTITION_NAME = re.compile(r"highway_traffic_snapshots_(?:legacy|p\d{8})")
DAY = timedelta(days=1)
#: 분할 DDL이 수집·조회 transaction을 기다리는 상한.
DDL_LOCK_TIMEOUT = "10s"
#: `DETACH ... CONCURRENTLY`는 그 분할을 볼 수 있는 transaction이 모두 끝나기를 기다린다(통계 조회 수 초).
DETACH_STATEMENT_TIMEOUT = "600s"
#: 원본 행 삭제 묶음. 원본 응답은 한 행이 수백 KB(TOAST)라 작게 지운다.
INCIDENT_DELETE_BATCH = 5_000
RAW_RESPONSE_DELETE_BATCH = 200
RAW_RESPONSE_SOURCES = {"krex_traffic_flow": "traffic", "krex_traffic_incident": "incident"}

_PARTITIONS_SQL = text(f"""
    SELECT c.relname AS name,
           substring(pg_get_expr(c.relpartbound, c.oid) FROM 'FROM \\(''([^'']+)''\\)')::timestamptz AS lower,
           substring(pg_get_expr(c.relpartbound, c.oid) FROM 'TO \\(''([^'']+)''\\)')::timestamptz AS upper,
           i.inhdetachpending AS detach_pending
    FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid
    WHERE i.inhparent = to_regclass('{PARENT}')
    ORDER BY upper
""")


@dataclass(frozen=True)
class Partition:
    name: str
    #: None = MINVALUE(전환 전 기존 표).
    lower: datetime | None
    upper: datetime
    detach_pending: bool


def utc_day(value: datetime) -> datetime:
    value = serialize_utc(value)
    return datetime(value.year, value.month, value.day, tzinfo=UTC)


def partition_name(day: datetime) -> str:
    return f"{PARTITION_PREFIX}{utc_day(day):%Y%m%d}"


async def storable_range(connection: AsyncConnection) -> tuple[datetime | None, datetime | None]:
    """수집이 관측 이력에 넣을 수 있는 `observed_at` 범위 [하한, 상한). None은 그쪽 끝이 열려 있다.

    분할 표면 지금 붙어 있는 분할이 덮는 범위다. 보존 정리가 지운 분할보다 오래된 관측(원천에서 오래 멈춘 센서)과 미리 만든 분할보다
    먼 미래 관측(원천 시각 오류)은 넣을 곳이 없어 INSERT가 실행 전체를 실패시킨다 — 수집은 이런 관측을 넣지 않고 세기만 한다
    (원본은 응답 본문에 남는다). 분할 표가 아니면(SQLite·0056 전) 제한이 없다. 분할 사이 빈 구간은 만들지 않으므로 끝만 본다.
    """
    if not await is_partitioned(connection):
        return None, None
    partitions = [p for p in await list_partitions(connection) if not p.detach_pending]
    if not partitions:
        return None, None
    lowers = [p.lower for p in partitions]
    return (None if None in lowers else min(p for p in lowers if p is not None)), max(p.upper for p in partitions)


async def is_partitioned(connection: AsyncConnection) -> bool:
    if connection.dialect.name != "postgresql":
        return False
    return await connection.scalar(text(f"SELECT relkind = 'p' FROM pg_class WHERE oid = to_regclass('{PARENT}')")) is True


async def list_partitions(connection: AsyncConnection) -> list[Partition]:
    rows = (await connection.execute(_PARTITIONS_SQL)).all()
    return [Partition(row.name, row.lower and serialize_utc(row.lower), serialize_utc(row.upper), bool(row.detach_pending))
            for row in rows if row.upper is not None]


def _covered(partitions: list[Partition], day: datetime) -> bool:
    return any((p.lower is None or p.lower <= day) and day < p.upper for p in partitions)


async def _autocommit(session: AsyncSession) -> AsyncConnection:
    connection = await session.bind.connect()  # type: ignore[union-attr]
    return await connection.execution_options(isolation_level="AUTOCOMMIT")


async def ensure_partitions(connection: AsyncConnection, *, now: datetime, premake_days: int) -> dict[str, Any]:
    """오늘(UTC)부터 `premake_days`일치 하루 분할을 채운다. 만든 분할 이름과 실패를 돌려준다."""
    created: list[str] = []
    errors: list[str] = []
    partitions = await list_partitions(connection)
    for offset in range(premake_days):
        day = utc_day(now) + offset * DAY
        if _covered(partitions, day):
            continue
        name = partition_name(day)
        try:
            await connection.exec_driver_sql(f"SET lock_timeout = '{DDL_LOCK_TIMEOUT}'")
            await connection.exec_driver_sql(f'CREATE TABLE IF NOT EXISTS "{name}" (LIKE {PARENT} INCLUDING DEFAULTS)')
            await connection.exec_driver_sql(
                f"ALTER TABLE {PARENT} ATTACH PARTITION \"{name}\" "
                f"FOR VALUES FROM ('{day.isoformat()}') TO ('{(day + DAY).isoformat()}')")
            created.append(name)
        except DBAPIError as exc:
            errors.append(f"{name}: {_reason(exc)}")
        finally:
            await connection.exec_driver_sql("RESET lock_timeout")
    return {"created_partitions": created, "partition_errors": errors}


async def drop_expired_partitions(connection: AsyncConnection, *, cutoff: datetime) -> dict[str, Any]:
    """상한이 `cutoff` 이하인 분할을 떼어 지운다. 이 저장소 이름 모양의 분할만 다룬다.

    떼기 뒤 DROP이 실패하면 그 표는 부모에서 빠져 있다 — 같은 실행 끝과 다음 실행 처음의 `drop_orphaned_partitions`가 지운다.
    """
    dropped: list[str] = []
    errors: list[str] = []
    for partition in await list_partitions(connection):
        if partition.upper > cutoff or not PARTITION_NAME.fullmatch(partition.name):
            continue
        mode = "FINALIZE" if partition.detach_pending else "CONCURRENTLY"
        try:
            await connection.exec_driver_sql(f"SET lock_timeout = '{DDL_LOCK_TIMEOUT}'")
            await connection.exec_driver_sql(f"SET statement_timeout = '{DETACH_STATEMENT_TIMEOUT}'")
            await connection.exec_driver_sql(f'ALTER TABLE {PARENT} DETACH PARTITION "{partition.name}" {mode}')
            await connection.exec_driver_sql(f'DROP TABLE "{partition.name}"')
            dropped.append(partition.name)
        except DBAPIError as exc:
            errors.append(f"{partition.name}: {_reason(exc)}")
        finally:
            await connection.exec_driver_sql("RESET statement_timeout")
            await connection.exec_driver_sql("RESET lock_timeout")
    return {"dropped_partitions": dropped, "partition_errors": errors}


async def drop_orphaned_partitions(connection: AsyncConnection) -> dict[str, Any]:
    """분할 이름 모양인데 부모에 붙어 있지 않은 표를 지운다.

    떼기(DETACH)는 됐지만 DROP이 실패했거나(잠금), 빈 분할을 만든 뒤 ATTACH가 실패하면 그 표는 `pg_inherits`에 없어 보존 정리가
    다시 보지 못한다. 지금 schema(`current_schema()`)의 이 저장소 이름 모양 표만 다룬다(분할 표 안에서 행을 옮기지 않는다).
    """
    rows = (await connection.execute(text(f"""
        SELECT c.relname FROM pg_class c
        WHERE c.relnamespace = (SELECT oid FROM pg_namespace WHERE nspname = current_schema())
          AND c.relkind = 'r' AND NOT c.relispartition
          AND c.relname ~ '^{PARENT}_(legacy|p[0-9]{{8}})$'
        ORDER BY c.relname
    """))).scalars().all()
    dropped: list[str] = []
    errors: list[str] = []
    for name in rows:
        try:
            await connection.exec_driver_sql(f"SET lock_timeout = '{DDL_LOCK_TIMEOUT}'")
            await connection.exec_driver_sql(f'DROP TABLE "{name}"')
            dropped.append(name)
        except DBAPIError as exc:
            errors.append(f"{name}: {_reason(exc)}")
        finally:
            await connection.exec_driver_sql("RESET lock_timeout")
    return {"dropped_partitions": dropped, "partition_errors": errors}


async def freeze_closed_legacy(connection: AsyncConnection, *, now: datetime) -> bool:
    """전환 시각이 지난 기존 표(쓰기가 거의 없는 38 GB)의 일반 autovacuum을 끈다. 끈 경우 True.

    전환 뒤 기존 표에는 원천에서 멈춘 구간의 반복 확인 UPDATE만 드물게 온다(인덱스 열을 바꾸지 않아 페이지에 빈 자리가 있으면 HOT이고,
    드물어 dead tuple도 적다). 그 몇 행 때문에 autovacuum이 38 GB를 다시 훑을 이유가 없다. `autovacuum_enabled=false`는 anti-wraparound
    vacuum은 막지 않는다 — 지금 xid 나이 약 3,500만이라 보존 정리가 전환 시각 + 보존 기간에 표를 통째로 지우기 전에 그 문턱
    (`autovacuum_freeze_max_age`)에 닿지 않는다.
    """
    legacy = [p for p in await list_partitions(connection) if p.name == LEGACY]
    if not legacy or legacy[0].upper > now:
        return False
    options = await connection.scalar(text(f"SELECT reloptions FROM pg_class WHERE oid = to_regclass('{LEGACY}')"))
    if options and "autovacuum_enabled=false" in options:
        return False
    await connection.exec_driver_sql(f"SET lock_timeout = '{DDL_LOCK_TIMEOUT}'")
    try:
        await connection.exec_driver_sql(f"ALTER TABLE {LEGACY} SET (autovacuum_enabled = false)")
    finally:
        await connection.exec_driver_sql("RESET lock_timeout")
    return True


async def _delete_batches(session: AsyncSession, statement: Any, params: dict[str, Any], *, deadline: float,
                          clock: Any) -> tuple[int, bool]:
    """한 묶음씩 지우고 commit한다. (지운 행 수, 다 지웠는가)."""
    deleted = 0
    while True:
        if clock() >= deadline:
            return deleted, False
        count = (await session.execute(statement, params)).rowcount or 0
        await session.commit()
        deleted += count
        if count == 0:
            return deleted, True


async def prune_highway_history(session: AsyncSession, settings: Settings, *, now: datetime | None = None,
                                budget_seconds: float = 1_800.0, clock: Any = None) -> dict[str, Any]:
    """분할 유지·소통 분할 정리·돌발과 원본 응답 행 정리. 결과는 Dagster metadata로 싣는다(원문·SQL 없음)."""
    import time

    clock = clock or time.monotonic
    deadline = clock() + budget_seconds
    now = serialize_utc(now or now_utc())
    traffic_cutoff = now - timedelta(days=settings.highway_traffic_retention_days)
    incident_cutoff = now - timedelta(days=settings.highway_incident_retention_days)
    result: dict[str, Any] = {
        "traffic_cutoff": traffic_cutoff.isoformat(), "incident_cutoff": incident_cutoff.isoformat(),
        "created_partitions": [], "dropped_partitions": [], "partition_errors": [], "partitioned": False,
    }
    if session.bind.dialect.name == "postgresql":  # type: ignore[union-attr]
        connection = await _autocommit(session)
        try:
            if await is_partitioned(connection):
                result["partitioned"] = True
                orphans = await drop_orphaned_partitions(connection)
                ensured = await ensure_partitions(connection, now=now, premake_days=settings.highway_partition_premake_days)
                dropped = await drop_expired_partitions(connection, cutoff=traffic_cutoff)
                again = await drop_orphaned_partitions(connection)
                result["created_partitions"] = ensured["created_partitions"]
                result["dropped_partitions"] = (orphans["dropped_partitions"] + dropped["dropped_partitions"]
                                                + again["dropped_partitions"])
                result["partition_errors"] = (orphans["partition_errors"] + ensured["partition_errors"]
                                              + dropped["partition_errors"] + again["partition_errors"])
                try:
                    result["legacy_autovacuum_disabled"] = await freeze_closed_legacy(connection, now=now)
                except DBAPIError as exc:
                    result["partition_errors"].append(f"{LEGACY} autovacuum: {_reason(exc)}")
                partitions = await list_partitions(connection)
                result["partition_count"] = len(partitions)
                result["partition_horizon"] = max(p.upper for p in partitions).isoformat() if partitions else None
        finally:
            await connection.close()
    expired, expired_done = await _delete_batches(session, text(
        "DELETE FROM highway_incidents WHERE (source, identity_key) IN (SELECT source, identity_key "
        "FROM highway_incidents WHERE last_seen_at < :cutoff ORDER BY last_seen_at LIMIT :batch)"),
        {"cutoff": incident_cutoff, "batch": INCIDENT_DELETE_BATCH}, deadline=deadline, clock=clock)
    incidents, incidents_done = (0, False) if not expired_done else await _delete_batches(session, text(
        "DELETE FROM highway_incident_snapshots WHERE id IN (SELECT s.id FROM highway_incident_snapshots s "
        "WHERE s.collected_at < :cutoff AND NOT EXISTS (SELECT 1 FROM highway_incidents r "
        "WHERE r.latest_snapshot_id = s.id) ORDER BY s.collected_at LIMIT :batch)"),
        {"cutoff": incident_cutoff, "batch": INCIDENT_DELETE_BATCH}, deadline=deadline, clock=clock)
    result["deleted_incidents"] = expired
    result["deleted_incident_snapshots"] = incidents
    complete = incidents_done
    raw_deleted = 0
    for source, kind in RAW_RESPONSE_SOURCES.items():
        cutoff = traffic_cutoff if kind == "traffic" else incident_cutoff
        count, done = await _delete_batches(session, text(
            "DELETE FROM raw_api_responses WHERE id IN (SELECT id FROM raw_api_responses "
            "WHERE source = :source AND received_at < :cutoff ORDER BY id LIMIT :batch)"),
            {"source": source, "cutoff": cutoff, "batch": RAW_RESPONSE_DELETE_BATCH}, deadline=deadline, clock=clock)
        raw_deleted += count
        complete = complete and done
    result["deleted_raw_responses"] = raw_deleted
    result["complete"] = complete and not result["partition_errors"]
    return result


def _reason(exc: DBAPIError) -> str:
    """오류 종류와 SQLSTATE만(원문·SQL 없이)."""
    code = original_sqlstate(exc, pgcode=True)
    return f"{type(getattr(exc, 'orig', exc)).__name__}{f' {code}' if code else ''}"
