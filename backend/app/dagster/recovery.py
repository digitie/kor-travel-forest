"""수집 행의 Dagster 소유권·게시 fencing과 중단 기록 회수. 도메인 SQL은 앱이 소유한다."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from kortravelcommon.dagster_deadline import RunMetadataState, probe_run
from kortravelcommon.dagster_diagnostics import RecoveryObservation
from kortravelcommon.stall import StallClock
from sqlalchemy import event, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session

from app.core.time_utils import now_utc, serialize_utc
from app.models import COLLECTION_RUN_RUNNING, CollectionRun, ForestCollectionState
from app.services.collection_failures import RUN_WORKER_LOST
from app.services.source_features import DATASETS

OWNER: ContextVar[str | None] = ContextVar("forest_dagster_owner", default=None)


@dataclass
class OwnerLease:
    """동일 op의 새 session과 asyncio context에도 회수 사실을 유지한다."""

    run_id: str
    instance: Any = None
    revoked: bool = False


OWNER_LEASE: ContextVar[OwnerLease | None] = ContextVar("forest_dagster_lease", default=None)
MISSING_RUN_GRACE = timedelta(hours=5)  # 기존 4시간 실행 상한보다 길게 둔다.
PAGE_SIZE = 100
_SOURCE_BY_TRIGGER = {dataset.trigger: dataset.key for dataset in DATASETS.values()}
_RECOVERED_MESSAGE = "Dagster 실행 종료 또는 소유권 유실을 확인하여 수집 기록을 회수했습니다."

#: 회수 sensor 한 tick의 예산(초). Dagster sensor 평가 상한(기본 60초) 안에 경보 기록까지 끝나게 둔다.
RECOVERY_BUDGET_SECONDS = 45
#: 회수 sensor 전용 엔진의 문장 상한(초)이자 접속 상한. 예산이 끊은 뒤에도 남는 thread의 DB 문장이
#: 오래 돌지 않게 예산보다 짧게 둔다. 조회는 running 행 keyset 100행, 갱신은 PK 한 행이다.
RECOVERY_STATEMENT_TIMEOUT_SECONDS = 5
#: Dagster metadata(`get_run_by_id`) 한 건의 대기 상한(초). 기존 값과 같다.
METADATA_TIMEOUT_SECONDS = 10
#: 다음 단계를 시작하는 데 필요한 남은 예산(초). 가장 긴 단계는 한 행의 metadata 확인 + 새 session
#: 접속 + UPDATE + COMMIT이다(10 + 5 + 5 + 5). 이보다 적으면 위치를 저장하고 tick을 정상 종료한다
#: (다음 tick이 이어서 본다). 그래서 예산 초과(`DeadlineExceeded`)는 각 상한이 모두 걸릴 만큼 느린 경우에만 남는다.
STEP_RESERVE_SECONDS = METADATA_TIMEOUT_SECONDS + 3 * RECOVERY_STATEMENT_TIMEOUT_SECONDS
#: 예산 끝에 남겨 두는 정리 시간(초). 작업 전체(첫 접속의 dialect 초기화 문장, 빈 page 확인 포함)는
#: `asyncio.timeout`으로 `예산 - 이 값`에서 끊고, 엔진 dispose는 이 안에서 끝나게 상한을 둔다
#: (`app.dagster.definitions._reconcile_workers`). 그래서 콜백 thread는 느린 DB에서도 예산 안에 돌아온다.
CLEANUP_RESERVE_SECONDS = 5
#: 정체 경보의 안정적인 event 이름(로그 검색·런북 기준). 형식은 `format_stall_alert`가 정본이다.
STALL_EVENT = "forest_worker_recovery.stalled"



class CollectionLeaseLost(RuntimeError):
    """회수된 worker의 늦은 ORM/bulk 게시·완료 상태 덮어쓰기를 거절한다."""


@contextmanager
def collection_owner(run_id: str, instance=None):
    token = OWNER.set(run_id)
    lease = OWNER_LEASE.get()
    if lease is None or lease.run_id != run_id:
        lease = OwnerLease(run_id, instance)
    elif instance is not None:
        lease.instance = instance
    lease_token = OWNER_LEASE.set(lease)
    try:
        yield
    finally:
        OWNER_LEASE.reset(lease_token)
        OWNER.reset(token)


def ensure_collection_owner_active() -> None:
    """새 session/후속 op는 terminal owner를 다시 쓰지 않는다. 조회 장애는 예외로 전달한다."""
    lease = OWNER_LEASE.get()
    if lease is None:
        return
    if lease.revoked:
        raise CollectionLeaseLost("회수된 실행은 새 수집을 시작할 수 없습니다.")
    if lease.instance is not None:
        owner = probe_run(
            lambda: lease.instance.get_run_by_id(lease.run_id), timeout_seconds=10
        )
        if owner.terminal_or_none() is not False:
            lease.revoked = True
            raise CollectionLeaseLost("종료된 Dagster 실행은 새 수집을 시작할 수 없습니다.")


class CollectorSyncSession(Session):
    pass


class CollectorSession(AsyncSession):
    sync_session_class = CollectorSyncSession


def owned_session_factory(engine, owner: str):
    lease = OWNER_LEASE.get()
    if lease is None or lease.run_id != owner:
        lease = OwnerLease(owner)
    return async_sessionmaker(
        engine,
        class_=CollectorSession,
        expire_on_commit=False,
        info={"collector_owner": owner, "collector_owner_lease": lease},
    )


def _fence(session: CollectorSyncSession) -> None:
    lease = session.info["collector_owner_lease"]
    if lease.revoked:
        raise CollectionLeaseLost("회수된 실행의 게시를 거절합니다.")
    # SQLAlchemy bulk execute는 ORM flush를 우회한다. before_commit에서도 같은 잠금을 잡는다.
    fenced = session.info.setdefault("collector_fenced", set())
    for run_id in session.info.get("collector_runs", {}):
        if run_id in fenced:
            continue
        connection = session.connection()
        row = connection.execute(
            select(CollectionRun.status, CollectionRun.orchestrator_run_id)
            .where(CollectionRun.id == run_id)
            .with_for_update()
        ).first()
        if (
            row is None
            or row.status != "running"
            or row.orchestrator_run_id != session.info["collector_owner"]
        ):
            lease.revoked = True
            raise CollectionLeaseLost("수집 실행 소유권이 종료되어 게시를 거절합니다.")
        connection.execute(
            update(CollectionRun).where(CollectionRun.id == run_id).values(heartbeat_at=now_utc())
        )
        fenced.add(run_id)


@event.listens_for(CollectorSyncSession, "before_flush")
def _before_flush(session, _flush_context, _instances):
    pending = session.info.setdefault("collector_pending", [])
    for row in session.new:
        if isinstance(row, CollectionRun) and row not in pending:
            row.orchestrator_run_id = session.info["collector_owner"]
            row.heartbeat_at = now_utc()
            pending.append(row)
    _fence(session)


@event.listens_for(CollectorSyncSession, "after_flush_postexec")
def _capture_runs(session, _flush_context):
    for row in session.info.pop("collector_pending", []):
        if row.status == "running":
            session.info.setdefault("collector_runs", {})[row.id] = row
            # 신규 INSERT는 이 transaction이 소유하며 아직 다른 worker가 회수할 수 없다.
            session.info.setdefault("collector_fenced", set()).add(row.id)
            session.info.setdefault("collector_new_ids", set()).add(row.id)


@event.listens_for(CollectorSyncSession, "before_commit")
def _before_commit(session):
    _fence(session)


@event.listens_for(CollectorSyncSession, "after_commit")
def _after_commit(session):
    session.info["collector_runs"] = {
        key: row
        for key, row in session.info.get("collector_runs", {}).items()
        # rollback/expire로 상태를 모르면 DB fence를 유지한다. None은 종료의 증거가 아니다.
        if row.__dict__.get("status") in (None, "running")
    }
    session.info.pop("collector_fenced", None)
    session.info.pop("collector_new_ids", None)


@event.listens_for(CollectorSyncSession, "after_rollback")
def _after_rollback(session):
    for key in session.info.pop("collector_new_ids", set()):
        session.info.get("collector_runs", {}).pop(key, None)
    session.info.pop("collector_fenced", None)
    session.info.pop("collector_pending", None)


class RecoveryMetadataUnavailable(RuntimeError):
    """Dagster metadata 조회 장애. 소유권은 회수하지 않고 정체 시계에만 남긴다."""


class ScanPosition:
    """회수 keyset 위치. code-server 프로세스 안에서 tick 사이에 유지한다.

    sensor cursor는 common `reconciliation_sensor`의 정체 시계가 소유하므로 쓰지 않는다. 위치를 잃으면
    (재시작) 처음부터 다시 볼 뿐 행을 건너뛰지 않는다. 끝까지 보면 0으로 돌아가 앞쪽 행을 다시 본다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._value = 0

    def get(self) -> int:
        with self._lock:
            return self._value

    def set(self, value: int) -> None:
        with self._lock:
            self._value = value


def _has_budget(remaining: Callable[[], float] | None) -> bool:
    return remaining is None or remaining() > STEP_RESERVE_SECONDS


async def reconcile_collection_runs(
    session_factory,
    instance,
    *,
    page_size: int = PAGE_SIZE,
    position: ScanPosition | None = None,
    remaining: Callable[[], float] | None = None,
) -> int:
    """첫 생존 page 뒤의 terminal 행도 읽는다. metadata 장애는 사망으로 간주하지 않는다.

    `position`이 있으면 그 위치부터 보고, 예산(`remaining`)이 모자라면 마지막으로 끝낸 행 ID를 저장한
    채 정상 반환한다. 끝까지 보면 위치를 0으로 돌린다. metadata 장애는 회수하지 않고 그 행 직전 위치를
    저장한 뒤 `RecoveryMetadataUnavailable`로 알린다(정체 시계가 센다).
    """
    cursor = position.get() if position is not None else 0

    def save(value: int) -> None:
        if position is not None:
            position.set(value)

    def deferred() -> int:
        save(cursor)
        scan = RecoveryObservation(
            scan_started=scan_started, scan_complete=False, recovered_count=recovered,
        )
        logging.getLogger(__name__).info(
            "수집 회수 예산 소진 checked=%d recovered=%d", checked, recovered,
            extra={"recovery_scan": scan.scan_state},
        )
        return recovered

    checked = recovered = 0
    scan_started = False
    while True:
        if not _has_budget(remaining):
            return deferred()
        async with session_factory() as session:
            rows = (
                await session.execute(
                    select(
                        CollectionRun.id,
                        CollectionRun.trigger,
                        CollectionRun.orchestrator_run_id,
                        CollectionRun.heartbeat_at,
                        CollectionRun.started_at,
                    )
                    .where(
                        CollectionRun.id > cursor,
                        CollectionRun.status == COLLECTION_RUN_RUNNING,
                        CollectionRun.orchestrator_run_id.is_not(None),
                    )
                    .order_by(CollectionRun.id)
                    .limit(page_size)
                )
            ).all()
        # 첫 행을 처리하기 전에 예산이 끝나도 페이지 조회는 수행했다.
        scan_started = True
        if not rows:
            save(0)
            return recovered
        for row in rows:
            # 예산이 끊은 뒤 남은 thread는 metadata를 더 부르지 않는다(common 계약).
            if not _has_budget(remaining):
                return deferred()
            probe = probe_run(
                lambda owner=row.orchestrator_run_id: instance.get_run_by_id(owner),
                timeout_seconds=METADATA_TIMEOUT_SECONDS,
            )
            if probe.state is RunMetadataState.UNAVAILABLE:
                # 전체 tick을 멈춘다. per-row 반복 timeout도 만들지 않는다. 이 행부터 다시 본다.
                save(cursor)
                raise RecoveryMetadataUnavailable(
                    "Dagster metadata를 확인하지 못해 회수를 멈췄습니다."
                ) from probe.error
            now = now_utc()
            heartbeat = serialize_utc(row.heartbeat_at or row.started_at)
            missing_expired = (
                probe.state is RunMetadataState.MISSING and heartbeat <= now - MISSING_RUN_GRACE
            )
            if missing_expired or probe.state is RunMetadataState.TERMINAL:
                async with session_factory() as session:
                    statement = update(CollectionRun).where(
                        CollectionRun.id == row.id,
                        CollectionRun.status == "running",
                        CollectionRun.orchestrator_run_id == row.orchestrator_run_id,
                    )
                    if missing_expired:
                        statement = statement.where(CollectionRun.heartbeat_at == row.heartbeat_at)
                    result = await session.execute(
                        statement.values(
                            status="failed",
                            finished_at=now,
                            error_message=_RECOVERED_MESSAGE,
                        )
                    )
                    if result.rowcount and row.trigger in _SOURCE_BY_TRIGGER:
                        # 원천 상태도 같은 transaction에서 실패로 바꾼다. 그사이 더 새 실행이 시작했으면 그 결과를 따른다.
                        await session.execute(
                            update(ForestCollectionState).where(
                                ForestCollectionState.source == _SOURCE_BY_TRIGGER[row.trigger],
                                ForestCollectionState.last_started_at <= row.started_at,
                            ).values(last_error=_RECOVERED_MESSAGE, last_error_code=RUN_WORKER_LOST, updated_at=now)
                        )
                    await session.commit()
                    recovered += result.rowcount
            checked += 1
            cursor = row.id
        save(cursor)


def format_stall_alert(clock: StallClock, *, now: float) -> str:
    """정체 경보 한 줄. 원문 예외 message 없이 시계의 고정 필드(형식 이름·SQLSTATE)만 싣는다."""
    first = datetime.fromtimestamp(clock.first_failed_at, UTC).isoformat()
    return (
        f"{STALL_EVENT} key={clock.key} first_failed_at={first} "
        f"stalled_seconds={max(0, int(now - clock.first_failed_at))} "
        f"last_failure={clock.last_failure}"
    )
