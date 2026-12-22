"""오피넷 유가의 수집과 PostgreSQL 저장."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
import traceback
from collections.abc import Iterable, Iterator, Mapping
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import islice
from pathlib import Path
from typing import Any, Protocol, TypeVar

from kortravelcommon.pg_errors import original_sqlstate
from opinet import OpinetCheckpointBusyError
from opinet.experimental import (
    BrowserStation,
    OpinetBrowserCollector,
    OpinetBrowserSnapshot,
)
from sqlalchemy import and_, func, literal_column, or_, select, text
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc
from app.models import (
    COLLECTION_RUN_RUNNING,
    CollectionRun,
    ForestCollectionState,
    FuelLatestPrice,
    FuelPriceSnapshot,
    FuelStation,
    RawApiResponse,
)
from app.services.fuel_statistics import cleanup_fuel_statistics, try_publish_fuel_statistics
from app.services.schema_drift import drift_label, is_schema_drift_error

logger = logging.getLogger(__name__)

OPINET_SOURCE = "opinet_browser"
# 정기 수집은 약 8시간 간격이다. 세 번 연속 성공하지 못하면 최신 유가를 오래됐다고 표시한다.
FUEL_STALE_AFTER = timedelta(hours=24)
#: 유가 수집의 claim·저장을 프로세스 사이에서 직렬화하는 transaction advisory lock.
FUEL_COLLECTION_ADVISORY_LOCK_KEY = 420041
FOREST_TRIGGER_PREFIX = "forest_"
#: 유가 브라우저 수집(Playwright로 오피넷 화면 조회)의 상한. odroid(ARM, CPU 포화)에서 성공한 수집이
#: 5,946~6,371초 걸리고 옛 상한 7,200초 근처에서 시간 초과가 반복돼(2026-10-23 소유자 결정) 3.5시간으로
#: 올린다. 저장·정리 여유를 두고 job 전체 상한(`definitions.MAX_RUNTIME_SECONDS - 60` = 14,340초)과
#: Dagster run 상한(14,400초) 안에 들어야 한다 — `test_fuel_fetch_timeout_fits_inside_job_budget`이 지킨다.
FUEL_FETCH_TIMEOUT_SECONDS = 12_600
#: 성공한 유가 수집의 다음 예정은 수집 **시작** + 주기(8시간)에서 이만큼 당긴다. 정기 schedule은 8시간 정각마다
#: tick하고 run의 실제 시작은 tick보다 큐·기동 지연만큼 늦는데, 그 지연은 run마다 다르다. 시작 + 8시간을 그대로
#: 쓰면 다음 run의 지연이 조금만 짧아도 다음 tick이 "아직 이르다"로 건너뛰어 실제 주기가 16시간이 된다
#: (2026-10-23 소유자 결정, ADR-013 개정). 당기는 폭은 지연의 흔들림만 덮는 크기라, Dagster 정기 실행은 여전히
#: 8시간 tick마다다(KST 00·08·16시, 하루 3 tick). tick 없이 예정 시각까지 자는 in-process scheduler는 이 폭을
#: 되돌려 기다린다(`next_collection_delay`) — 그렇지 않으면 7시간 45분마다 돈다.
FUEL_NEXT_DUE_START_SLACK = timedelta(minutes=15)
#: 유가 스냅샷 upsert 한 문장에 싣는 행 수. bind 파라미터 상한(PostgreSQL·SQLite 32,767)과 수집 엔진의
#: 문장당 `command_timeout`(60초) 안에 들도록 정한다. 주유소 41열 x 500 = 20,500개, 유가 9열 x 2,000 = 18,000개.
FUEL_STATION_UPSERT_BATCH = 500
FUEL_PRICE_UPSERT_BATCH = 2_000
#: 유가 스냅샷 저장 시도 횟수. 일시적 DB 오류(`_is_transient_database_error`)에만 한 번 더 저장한다.
FUEL_STORE_ATTEMPTS = 2
#: Dagster 유가 op가 저장하는 `CollectionRun.trigger`(op의 `dagster_fuel`에 이 서비스가 접두를 붙인다).
DAGSTER_FUEL_TRIGGER = f"{FOREST_TRIGGER_PREFIX}dagster_fuel"
#: 결과(성공·실패)를 남기지 못하고 끝난 유가 시도에 회수 sensor가 남기는 `last_error`(2026-11-24 감사 G1-F5). 실행이 op
#: 밖에서 죽으면(code-server·run worker 재시작, SIGKILL, 배포의 `--no-drain`) 실패 기록이 불리지 않는다. 관리자 화면은 이
#: 문장으로 `collection_lost`를 구분한다(`provider_status`). 문장은 고정이다 — 비교는 같음으로 한다.
LOST_FUEL_ATTEMPT_ERROR = "실행 소실: 유가 수집 실행이 결과를 기록하지 못하고 끝났습니다(회수 sensor 기록)."
#: claim(`last_started_at`)이 그 실행의 시작(`CollectionRun.started_at`)보다 늦을 수 있는 최대 폭. 둘은 같은 transaction에서
#: 유가 advisory lock을 쥔 채 몇 초 안에 정해진다(체크포인트 확인·예약 조회). 이보다 먼 Dagster 유가 실행은 그 claim의
#: 주인이 아니다(in-process·수동 실행의 claim) — 소실로 판단하지 않는다.
FUEL_CLAIM_MAX_DELAY = timedelta(minutes=15)
#: "진행 중인 유가 실행" 판정이 보는 시작 시각 범위. 유가 실행 상한(4시간)·회수 grace(5시간)보다 넉넉하다. 이보다 오래된
#: running 행은 회수가 닫지 못한 매달린 행이라 진행 중으로 세지 않는다(started_at 색인으로 범위를 좁힌다).
FUEL_IN_FLIGHT_WINDOW = timedelta(hours=24)
T = TypeVar("T")


async def fuel_read_model_freshness(
    session: AsyncSession, *, at: datetime | None = None,
) -> tuple[bool, ForestCollectionState | None]:
    """최신 유가가 오래됐는지와 그 근거인 오피넷 수집 상태를 돌려준다.

    `fuel_latest_prices`는 원본과 같은 트랜잭션에서 갱신되므로 원본과 어긋나지
    않는다. 남은 위험은 수집 자체가 멈추거나 실패하는 것뿐이라 그것만 본다.
    저장된 가격이 하나도 없으면 오래된 가격도 없으므로 stale이 아니다.
    """
    state = await session.scalar(select(ForestCollectionState).where(
        ForestCollectionState.source == OPINET_SOURCE,
    ))
    has_prices = await session.scalar(select(FuelLatestPrice.fuel_station_id).limit(1)) is not None
    if not has_prices:
        return False, state
    stale = (
        state is None
        or state.last_success_at is None
        or state.last_error is not None
        or (at or now_utc()) - serialize_utc(state.last_success_at) > FUEL_STALE_AFTER
    )
    return stale, state


async def get_or_create_state(session: AsyncSession, source: str) -> ForestCollectionState:
    state = await session.scalar(
        select(ForestCollectionState).where(ForestCollectionState.source == source)
    )
    if state is None:
        if session.bind.dialect.name == "postgresql":
            # 서로 다른 수집 작업의 첫 실행이 같은 상태 행을 동시에 만들어도
            # 원본 트랜잭션을 unique 충돌로 되돌리지 않는다.
            await session.execute(text(
                "INSERT INTO forest_collection_states (source, updated_at) "
                "VALUES (:source, :updated_at) ON CONFLICT (source) DO NOTHING"
            ), {"source": source, "updated_at": now_utc()})
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == source,
            ))
        else:
            state = ForestCollectionState(source=source, updated_at=now_utc())
            session.add(state)
            await session.flush()
    return state


async def upsert_latest_fuel_prices(
    session: AsyncSession, *, collected_at: datetime | None = None,
) -> None:
    """원본 유가 행에서 주유소·유종별 최신 행을 `fuel_latest_prices`에 반영한다.

    `collected_at`을 주면 그 수집 배치가 쓴 행만 읽는다(수집 경로). 생략하면 전 이력을
    다시 읽는다(테스트 시드·수동 복구). 기존 행보다 오래된 원본은 덮어쓰지 않는다 —
    순서 기준은 MV 시절과 같은 `(collected_at, id)`다.
    """
    ranked = select(
        FuelPriceSnapshot.fuel_station_id, FuelPriceSnapshot.product_code,
        FuelPriceSnapshot.id.label("snapshot_id"), FuelPriceSnapshot.price,
        FuelPriceSnapshot.provider_updated_at, FuelPriceSnapshot.observed_at,
        FuelPriceSnapshot.collected_at,
        func.row_number().over(
            partition_by=(FuelPriceSnapshot.fuel_station_id, FuelPriceSnapshot.product_code),
            order_by=(FuelPriceSnapshot.collected_at.desc(), FuelPriceSnapshot.id.desc()),
        ).label("rank"),
    )
    if collected_at is not None:
        ranked = ranked.where(FuelPriceSnapshot.collected_at == collected_at)
    ranked_subquery = ranked.subquery()
    columns = ("fuel_station_id", "product_code", "snapshot_id", "price",
               "provider_updated_at", "observed_at", "collected_at")
    source_rows = select(*(ranked_subquery.c[name] for name in columns)).where(ranked_subquery.c.rank == 1)
    insert = postgresql_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
    statement = insert(FuelLatestPrice).from_select(list(columns), source_rows)
    await session.execute(_latest_fuel_price_upsert(statement))


def _latest_fuel_price_upsert(statement: Any) -> Any:
    """원본의 (수집 시각, id) 순서를 보존하는 최신 유가 upsert."""
    table = FuelLatestPrice.__table__
    return statement.on_conflict_do_update(
        index_elements=["fuel_station_id", "product_code"],
        set_={name: statement.excluded[name] for name in (
            "snapshot_id", "price", "provider_updated_at", "observed_at", "collected_at",
        )},
        where=or_(
            statement.excluded.collected_at > table.c.collected_at,
            and_(
                statement.excluded.collected_at == table.c.collected_at,
                statement.excluded.snapshot_id >= table.c.snapshot_id,
            ),
        ),
    )

class ForestProvider(Protocol):
    mode: str
    enabled_sources: tuple[str, ...]

    async def collect_fuel(self) -> OpinetBrowserSnapshot | None:
        """오피넷 공개 화면을 조회한다."""

    def next_fuel_interval(self) -> timedelta:
        """다음 오피넷 브라우저 수집까지의 지연을 반환한다."""


class DisabledForestProvider:
    mode = "disabled"
    enabled_sources: tuple[str, ...] = ()

    async def collect_fuel(self) -> OpinetBrowserSnapshot | None:
        return None

    def next_fuel_interval(self) -> timedelta:
        return timedelta(hours=12)


class LiveForestProvider:
    """`python-opinet-api`의 브라우저 수집기를 쓰는 provider. API 키는 쓰지 않는다."""

    mode = "live"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.opinet = (
            OpinetBrowserCollector(
                query_level=settings.opinet_query_level,
                browser_channel=settings.opinet_browser_channel or None,
                timeout_ms=settings.opinet_browser_timeout_ms,
                checkpoint_path=settings.opinet_checkpoint_path or None,
            )
            if settings.opinet_browser_enabled
            else None
        )
        self.enabled_sources: tuple[str, ...] = (OPINET_SOURCE,) if self.opinet is not None else ()

    async def collect_fuel(self) -> OpinetBrowserSnapshot | None:
        if self.opinet is None:
            return None
        return await self.opinet.collect_once()

    async def pending_fuel_snapshot(self) -> OpinetBrowserSnapshot | None:
        return await self.opinet.pending_snapshot() if self.opinet is not None else None

    def acknowledge_fuel_snapshot(self, snapshot: OpinetBrowserSnapshot) -> None:
        if self.opinet is not None:
            self.opinet.acknowledge_snapshot(snapshot)

    def next_fuel_interval(self) -> timedelta:
        if self.opinet is None:
            return timedelta(hours=12)
        return self.opinet.throttle.sample_run_interval(self.opinet.rng)


def build_forest_provider(settings: Settings) -> ForestProvider:
    return LiveForestProvider(settings) if settings.forest_collection_enabled else DisabledForestProvider()


class ForestCollectionService:
    """유가 수집 실행을 직렬화하고 provider 결과를 정규화해 저장한다."""

    def __init__(self, settings: Settings, provider: ForestProvider | None = None) -> None:
        self.settings = settings
        self.provider = provider or build_forest_provider(settings)
        self.operation_lock = asyncio.Lock()

    @property
    def client_mode(self) -> str:
        return self.provider.mode

    @property
    def enabled_sources(self) -> list[str]:
        return list(self.provider.enabled_sources)

    @property
    def enabled(self) -> bool:
        return self.provider.mode != "disabled"

    async def collect(
        self,
        session: AsyncSession,
        trigger: str = "forest_scheduler",
        *,
        retry_failed_fuel: bool = False,
    ) -> dict[str, Any]:
        """`retry_failed_fuel`은 직전 유가 시도가 **실패**로 끝났을 때만 그 시도의 예약을 앞당긴다.

        Dagster의 일시 오류 재시도(op RetryPolicy)와 관리자 "재시도"(`kortravel/admin-retry-of`)가 쓴다.
        직전 시도가 성공했거나 아직 시작 전이면 아무것도 바꾸지 않는다(정기 예약·호출 예산 유지).
        브라우저 수집은 체크포인트에서 이어 하므로 재시도는 남은 지역만 요청한다.
        """
        async with self.operation_lock:
            await self._acquire_database_lock(session)
            normalized_trigger = (
                trigger if trigger.startswith(FOREST_TRIGGER_PREFIX) else f"{FOREST_TRIGGER_PREFIX}{trigger}"
            )
            return await self._collect_unlocked(session, normalized_trigger, retry_failed_fuel=retry_failed_fuel)

    @staticmethod
    async def _acquire_database_lock(session: AsyncSession) -> None:
        """다중 backend process가 scheduler를 중복 실행하지 않도록 잠근다."""
        if session.get_bind().dialect.name == "postgresql":
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:lock_key)"), {"lock_key": FUEL_COLLECTION_ADVISORY_LOCK_KEY},
            )

    async def _collect_unlocked(
        self, session: AsyncSession, trigger: str, *, retry_failed_fuel: bool = False,
    ) -> dict[str, Any]:
        started_at = now_utc()
        run = CollectionRun(
            started_at=started_at,
            finished_at=None,
            status="running",
            trigger=trigger,
            error_message=None,
        )
        session.add(run)
        await session.flush()

        errors: list[str] = []
        raw_count = 0
        fuel_station_count = 0
        fuel_price_count = 0
        # 이번 실행이 유가 통계를 새로 발행했는가(None=발행 시도 없음). op metadata로 실패를 보이게 한다.
        fuel_statistics_published: bool | None = None
        # 이번 실행의 이전 통계 세대 정리 결과(None=정리 시도 없음). 실패·예산 소진을 metadata로 보이게 한다.
        fuel_statistics_cleanup: dict[str, Any] | None = None
        collected_source = False

        if not self.enabled:
            run.status = "skipped"
            run.finished_at = now_utc()
            await session.commit()
            summary = self._summary(
                run,
                client_mode=self.client_mode,
                raw_count=0,
                fuel_station_count=0,
                fuel_price_count=0,
                errors=[],
            )
            summary.update(fuel_ready=False, next_fuel_due_at=None, last_fuel_success_at=None,
                           errors=["OpiNet browser collection is unavailable (provider=disabled)."])
            return summary

        fuel_enabled = OPINET_SOURCE in self.provider.enabled_sources
        pending_fuel = None
        pending_fuel_error = None
        fuel_checkpoint_busy = False
        if fuel_enabled and (pending := getattr(self.provider, "pending_fuel_snapshot", None)) is not None:
            try:
                pending_fuel = await pending()
            except OpinetCheckpointBusyError:
                # 다른 작성자의 정상 수집 중에는 source 오류·성공·예약을 바꾸지 않는다.
                fuel_checkpoint_busy = True
            except Exception as exc:
                # 로컬 체크포인트의 잠금·손상·파일 오류도 원장과 source 상태에 남긴다.
                pending_fuel_error = exc
        fuel_storage_only = pending_fuel is not None or pending_fuel_error is not None
        # 실패한 시도의 재시도는 정기 예약을 앞당겨 실행하되 예약 자체(다음 정기 tick)는 옮기지 않는다.
        # 옮기면 재시도 시각 + 8시간이 다음 정기 tick을 지나쳐 한 주기를 건너뛴다.
        fuel_retry = False
        if fuel_enabled and not fuel_checkpoint_busy and not fuel_storage_only:
            regular_due = await self._fuel_is_due(session)
            fuel_retry = not regular_due and retry_failed_fuel and await self._fuel_last_attempt_failed(
                session, exclude_run_id=run.id)
        else:
            regular_due = False
        fuel_due = fuel_enabled and not fuel_checkpoint_busy and (fuel_storage_only or regular_due or fuel_retry)
        fuel_claim_fields = ("last_started_at", "last_success_at", "next_due_at", "last_error", "updated_at")
        fuel_claim_before: dict[str, Any] | None = None
        fuel_claim_after: tuple[Any, ...] | None = None

        def fuel_state_version(state: ForestCollectionState) -> tuple[Any, ...]:
            values = (getattr(state, name) for name in fuel_claim_fields)
            return tuple(serialize_utc(value) if isinstance(value, datetime) else value for value in values)

        if fuel_due:
            if not fuel_storage_only:
                previous = await session.scalar(select(ForestCollectionState).where(
                    ForestCollectionState.source == OPINET_SOURCE).execution_options(populate_existing=True))
                if previous is not None:
                    fuel_claim_before = {name: getattr(previous, name) for name in fuel_claim_fields}
            state = await get_or_create_state(session, OPINET_SOURCE)
            if fuel_storage_only:
                # 이미 완료된 브라우저 결과의 저장만 재개한다. 외부 요청 예약은 유지한다.
                if state.last_started_at is None:
                    state.last_started_at = started_at
                    state.next_due_at = started_at + self.provider.next_fuel_interval() - FUEL_NEXT_DUE_START_SLACK
            else:
                await self._mark_source_started(session, OPINET_SOURCE)
                # 재시도는 원래 정기 예약(다음 tick)을 그대로 둔다. 미래 시각이므로 다른 실행은 여전히 건너뛴다.
                if not (fuel_retry and state.next_due_at is not None):
                    # 외부 요청 전에 예약을 확정한다. 재시작/취소도 provider 호출 예산을 되돌리지 않는다.
                    # in-process는 이 tick 여유를 되돌려 실제 최소 수집 간격을 지킨다.
                    state.next_due_at = (serialize_utc(state.last_started_at) + self.provider.next_fuel_interval()
                                         - FUEL_NEXT_DUE_START_SLACK)
                fuel_claim_after = fuel_state_version(state)
        await session.commit()
        run_id = run.id

        # 이 구간에서는 DB 트랜잭션/connection/advisory lock을 유지하지 않는다.
        # 다른 프로세스는 짧은 claim transaction에서 next_due_at 예약을 보고 건너뛴다.
        fuel_result: OpinetBrowserSnapshot | Exception | None = None
        fuel_outcome_recorded = False

        async def restore_unused_fuel_claim() -> None:
            # pending 확인과 실제 작성자 잠금 획득 사이의 경합은 외부 요청이 아니다.
            # 아직 우리 claim 그대로일 때만 되돌려 다른 실행의 성공·오류·예약은 보존한다.
            await self._acquire_database_lock(session)
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE).execution_options(populate_existing=True))
            if state is not None and fuel_state_version(state) == fuel_claim_after:
                if fuel_claim_before is None:
                    await session.delete(state)
                else:
                    for name, value in fuel_claim_before.items():
                        setattr(state, name, value)
            await session.commit()

        async def fuel_checkpoint_was_superseded() -> bool:
            # 저장 잠금 안에서만 호출한다. state ORM identity cache에 의존하지 않는다.
            row = (await session.execute(select(
                ForestCollectionState.last_success_at, ForestCollectionState.updated_at,
                ForestCollectionState.last_error,
            ).where(ForestCollectionState.source == OPINET_SOURCE))).one_or_none()
            if row is None or row.last_success_at is None:
                return False
            candidate = fuel_result if isinstance(fuel_result, OpinetBrowserSnapshot) else pending_fuel
            if candidate is not None:
                return serialize_utc(row.last_success_at) >= serialize_utc(candidate.collected_at)
            return row.last_error is None and (
                serialize_utc(row.last_success_at) >= started_at
                or (fuel_storage_only and serialize_utc(row.updated_at) > started_at)
            )

        try:
            if fuel_due:
                fuel_started = time.monotonic()
                logger.info("fuel browser collection started run_id=%s timeout=%ss", run_id, FUEL_FETCH_TIMEOUT_SECONDS)
                try:
                    if pending_fuel_error is not None:
                        fuel_result = pending_fuel_error
                    elif pending_fuel is not None:
                        fuel_result = pending_fuel
                        logger.info("fuel completed checkpoint resumed without browser requests run_id=%s", run_id)
                    else:
                        async with asyncio.timeout(FUEL_FETCH_TIMEOUT_SECONDS):
                            fuel_result = await self.provider.collect_fuel()
                except OpinetCheckpointBusyError:
                    fuel_checkpoint_busy = True
                    fuel_due = False
                    fuel_outcome_recorded = True
                    await restore_unused_fuel_claim()
                except Exception as exc:
                    fuel_result = exc
                logger.info(
                    "fuel browser collection %s run_id=%s elapsed=%.0fs timeout=%ss",
                    "busy" if fuel_checkpoint_busy else "failed" if isinstance(fuel_result, Exception) else "finished",
                    run_id, time.monotonic() - fuel_started, FUEL_FETCH_TIMEOUT_SECONDS,
                )

            if fuel_due:
                store_started = time.monotonic()
                error_mark = len(errors)
                checkpoint_to_ack = None
                for attempt in range(1, FUEL_STORE_ATTEMPTS + 1):
                    try:
                        # 완료 checkpoint를 동시에 읽은 실행도 저장은 직렬화한다. 잠금
                        # 획득 뒤 최신 source 시각을 다시 읽어 오래된 재생이 최신 값을 되돌리지 않는다.
                        await self._acquire_database_lock(session)
                        if await fuel_checkpoint_was_superseded():
                            checkpoint_to_ack = fuel_result if isinstance(fuel_result, OpinetBrowserSnapshot) else None
                            snapshot = None
                            await session.commit()
                            logger.info("fuel checkpoint already committed or superseded run_id=%s; no data rewritten", run_id)
                            break
                        snapshot = await self._collect_fuel(session, run_id, errors, fuel_result,
                                                            preserve_due=fuel_storage_only or fuel_retry)
                        if snapshot is not None:
                            fuel_station_count, fuel_price_count = await self._store_fuel_snapshot(
                                session, run_id, snapshot,
                            )
                            await self._mark_fuel_success(session, snapshot.collected_at, preserve_due=fuel_storage_only or fuel_retry)
                        await session.commit()
                        checkpoint_to_ack = snapshot
                        break
                    except Exception as exc:
                        await session.rollback()
                        # 브라우저 수집(odroid 실측 약 1.7시간 — 2026-10-23 성공 5,946~6,371초, 정기 하루 3회)은 이미 메모리에 있다. 저장 단계의 일시적
                        # DB 시간 초과·연결 끊김 한 번으로 그것을 버리지 않고, 공급자를 다시 부르지 않은 채
                        # 저장만 한 번 더 한다. 같은 오류가 반복되거나 다른 종류의 오류면 실패로 기록한다.
                        if attempt < FUEL_STORE_ATTEMPTS and _is_transient_database_error(exc):
                            logger.warning(
                                "fuel snapshot store attempt %s hit a transient database error; retrying once: %s",
                                attempt, _safe_error(exc, self.settings),
                            )
                            del errors[error_mark:]
                            continue
                        await self._acquire_database_lock(session)
                        if await fuel_checkpoint_was_superseded():
                            checkpoint_to_ack = fuel_result if isinstance(fuel_result, OpinetBrowserSnapshot) else None
                            snapshot = None
                            del errors[error_mark:]
                            await session.commit()
                            break
                        await self._collect_fuel(session, run_id, errors, exc, preserve_due=fuel_storage_only or fuel_retry)
                        await session.commit()
                        snapshot = None
                        fuel_station_count = fuel_price_count = 0
                        break
                fuel_outcome_recorded = True
                logger.info(
                    "fuel snapshot store %s run_id=%s stations=%s prices=%s elapsed=%.0fs",
                    "finished" if snapshot is not None else "skipped",
                    run_id, fuel_station_count, fuel_price_count, time.monotonic() - store_started,
                )
                if checkpoint_to_ack is not None:
                    acknowledge = getattr(self.provider, "acknowledge_fuel_snapshot", None)
                    if acknowledge is not None:
                        try:
                            acknowledge(checkpoint_to_ack)
                        except Exception as exc:
                            # 원본 commit 이후의 파일 실패는 이미 확정한 성공을 취소하지 않는다.
                            logger.warning("fuel checkpoint acknowledgement failed: %s", _safe_error(exc, self.settings))
                if snapshot is not None:
                    # 원본·최신 가격·성공 상태는 이미 원자적으로 확정됐다.
                    # 통계 실패는 이 성공을 취소하거나 비싼 브라우저 재수집을 유발하지 않는다.
                    fuel_statistics_published = await try_publish_fuel_statistics(
                        session, OPINET_SOURCE, snapshot.collected_at,
                    )
                    await session.commit()
                    fuel_statistics_cleanup = (await cleanup_fuel_statistics(session, OPINET_SOURCE)).metadata()
                    collected_source = True
                    raw_count += 1
            # rollback은 ORM 객체를 만료시키므로 async get으로 명시적으로 다시 읽는다.
            run = await session.get(CollectionRun, run_id)
            if not errors and not collected_source and raw_count == 0:
                run.status = "skipped"
            elif not errors:
                run.status = "success"
            elif raw_count == 0 and fuel_station_count == 0:
                run.status = "failed"
            else:
                run.status = "partial_success"
            run.finished_at = now_utc()
            run.error_message = "\n".join(errors) if errors else None
            await session.commit()
        except (Exception, asyncio.CancelledError) as exc:
            message = "collection cancelled" if isinstance(exc, asyncio.CancelledError) else _safe_error(exc, self.settings)
            try:
                await session.rollback()
                failed_run = await session.get(CollectionRun, run_id)
                failed_run.status = "failed"
                failed_run.finished_at = now_utc()
                failed_run.error_message = message
                # 자기 실행의 종료는 source 잠금과 독립적이다. source 게시가 계속 막혀도
                # in-process 실행까지 running으로 남기지 않는다.
                await session.commit()
                if fuel_due and not fuel_outcome_recorded:
                    await self._acquire_database_lock(session)
                    if not await fuel_checkpoint_was_superseded():
                        state = await get_or_create_state(session, OPINET_SOURCE)
                        state.last_error = message
                        state.updated_at = now_utc()
                await session.commit()
            except Exception as recording_error:
                try:
                    await session.rollback()
                except Exception:
                    logger.warning("forest failure state rollback failed run_id=%s", run_id)
                logger.warning("forest failure state publication failed run_id=%s: %s",
                               run_id, _safe_error(recording_error, self.settings))
                # 후행 DB 오류가 원래 취소를 일반 실패로 바꿔 scheduler 종료를 막지 않는다.
                raise exc from recording_error
            raise

        logger.info(
            "forest collection finished run_id=%s status=%s mode=%s stations=%s prices=%s errors=%s",
            run.id,
            run.status,
            self.client_mode,
            fuel_station_count,
            fuel_price_count,
            len(errors),
        )
        summary = self._summary(
            run,
            client_mode=self.client_mode,
            raw_count=raw_count,
            fuel_station_count=fuel_station_count,
            fuel_price_count=fuel_price_count,
            errors=errors,
        )
        state = (await session.scalar(select(ForestCollectionState).where(
            ForestCollectionState.source == OPINET_SOURCE).execution_options(populate_existing=True))
                 if fuel_enabled else None)
        summary.update({
            "fuel_ready": (state is not None and state.last_success_at is not None and state.last_error is None
                           and now_utc() - serialize_utc(state.last_success_at) <= FUEL_STALE_AFTER),
            "next_fuel_due_at": serialize_utc(state.next_due_at).isoformat() if state and state.next_due_at else None,
            "last_fuel_success_at": serialize_utc(state.last_success_at).isoformat() if state and state.last_success_at else None,
            "fuel_statistics_published": fuel_statistics_published,
            **(fuel_statistics_cleanup or {}),
        })
        if not fuel_enabled:
            summary["errors"] = [f"OpiNet browser collection is unavailable (provider={self.client_mode})."]
        elif run.status == "skipped" and state is not None and state.last_error:
            summary["errors"] = [state.last_error]
        if fuel_checkpoint_busy:
            summary["skip_reason"] = "collector_busy"
            if not summary["errors"]:
                summary["errors"] = ["OpiNet browser collection is already in progress."]
        return summary
    async def _collect_fuel(
        self,
        session: AsyncSession,
        collection_run_id: int,
        errors: list[str],
        result: OpinetBrowserSnapshot | Exception | None,
        *, preserve_due: bool = False,
    ) -> OpinetBrowserSnapshot | None:
        try:
            if isinstance(result, Exception):
                raise result
            snapshot = result
            if snapshot is None:
                raise ValueError("python-opinet-api returned no browser snapshot")
            if not snapshot.regions or not snapshot.stations:
                raise ValueError(
                    "python-opinet-api returned an empty browser snapshot; refusing to mark fuel data fresh"
                )
            if not any(price.price is not None and price.price > 0
                       for station in snapshot.stations for price in station.prices):
                raise ValueError("python-opinet-api returned no usable fuel prices")
        except Exception as exc:
            message = _safe_error(exc, self.settings)
            errors.append(message)
            await self._mark_fuel_failure(session, message, preserve_due=preserve_due)
            await self._store_error_response(
                session,
                collection_run_id=collection_run_id,
                source=OPINET_SOURCE,
                endpoint="python-opinet-api:OpinetBrowserCollector",
                message=message,
            )
            return None

        # DB 예외는 provider 오류 처리와 구분해 소스 transaction 복구 단계로 전달한다.
        await self._store_raw_response(
            session, collection_run_id=collection_run_id, source=OPINET_SOURCE,
            endpoint=snapshot.source_url,
            body={
                "collected_at": serialize_utc(snapshot.collected_at).isoformat(),
                "region_count": len(snapshot.regions),
                "station_count": len(snapshot.stations),
            },
        )
        return snapshot

    async def _store_raw_response(
        self,
        session: AsyncSession,
        *,
        collection_run_id: int,
        source: str,
        endpoint: str,
        body: Mapping[str, Any],
        request_params: dict[str, Any] | None = None,
        parse_status: str = "received",
    ) -> None:
        session.add(
            RawApiResponse(
                collection_run_id=collection_run_id,
                source=source,
                endpoint=endpoint,
                request_params_json=request_params,
                status_code=200,
                body_text=json.dumps(body, ensure_ascii=False, default=str),
                received_at=now_utc(),
                parse_status=parse_status,
                parse_error=None,
            )
        )
        await session.flush()

    async def _store_error_response(
        self,
        session: AsyncSession,
        *,
        collection_run_id: int,
        source: str,
        endpoint: str,
        message: str,
        request_params: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            RawApiResponse(
                collection_run_id=collection_run_id,
                source=source,
                endpoint=endpoint,
                request_params_json=request_params,
                status_code=0,
                body_text="",
                received_at=now_utc(),
                parse_status="failed",
                parse_error=message,
            )
        )
        await session.flush()
    async def _store_fuel_snapshot(
        self,
        session: AsyncSession,
        collection_run_id: int,
        snapshot: OpinetBrowserSnapshot,
    ) -> tuple[int, int]:
        """오피넷 스냅샷을 집합 단위 upsert로 저장하고 (새 주유소 수, 새 유가 행 수)를 돌려준다.

        불변식(통합 교통 통계 부분 집계, `app/services/forest_statistics.py`): `fuel_price_snapshots`를 바꾸는 쓰기는
        같은 transaction에서 오피넷 상태 `last_success_at`을 새 수집 시각으로 바꾸거나(`_mark_fuel_success`) 새 id를 만든다.
        다른 경로가 유가 원본을 고치거나 지우면 그 캐시의 세대 키도 함께 바꿔야 한다.

        행마다 select→update/insert 하던 옛 구현(운영 크기 스냅샷당 DB 호출 실측 142,621번, 운영에서 14~16분)을
        `INSERT … ON CONFLICT … DO UPDATE` 묶음으로 바꿨다. 의미는 옛 구현과 같다.

        - 주유소 키는 `(source, identity_key)`. 기존 행은 `_station_values` 열(`last_seen_at` 포함)만
          갱신하고 `first_seen_at`은 두며, 이번 스냅샷에 없는 주유소는 건드리지 않는다.
        - 유가 키는 `(fuel_station_id, source, product_code, observed_at)`. 기존 행은 `price`,
          `provider_updated_at`, `collected_at`만 갱신하고 `collection_run_id`는 둔다.
        - 같은 키가 한 스냅샷에 두 번 오면 마지막 값이 이기고 순서(새 id 배정)는 처음 위치를 따른다.
          한 문장 안에 같은 키가 두 번 있으면 PostgreSQL ON CONFLICT가 거부하므로 미리 합친다.
        - 반환 개수는 옛 구현처럼 이번 호출이 **새로 만든** 행 수다. 갱신은 `collection_run_id`·주유소 수를
          바꾸지 않으므로 같은 트랜잭션 안의 전후 개수 차이가 곧 삽입 수다.

        트랜잭션은 나누지 않는다. `fuel_latest_prices`와 수집 성공 상태가 원본과 같은 트랜잭션에서
        확정돼야 읽는 쪽이 반쪽 스냅샷을 보지 않는다. 문장 하나는 bind 파라미터 상한과
        수집 엔진의 문장당 `command_timeout`(60초) 안에 들도록 묶음 크기를 제한한다.
        """
        collected_at = serialize_utc(snapshot.collected_at, self.settings.app_timezone)
        insert = postgresql_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
        station_table = FuelStation.__table__
        price_table = FuelPriceSnapshot.__table__

        station_rows: dict[str, dict[str, Any]] = {}
        station_prices: list[tuple[str, BrowserStation]] = []
        for item in snapshot.stations:
            identity_key = _station_identity(item)
            station_rows[identity_key] = {
                "source": OPINET_SOURCE,
                "identity_key": identity_key,
                "first_seen_at": collected_at,
                **_station_values(item, collected_at),
            }
            station_prices.append((identity_key, item))

        stations_before = await self._count_opinet_stations(session)
        station_ids: dict[str, int] = {}
        if station_rows:
            station_statement = insert(station_table)
            station_statement = station_statement.on_conflict_do_update(
                index_elements=["source", "identity_key"],
                set_={
                    name: station_statement.excluded[name]
                    for name in next(iter(station_rows.values()))
                    if name not in ("source", "identity_key", "first_seen_at")
                },
            ).returning(station_table.c.identity_key, station_table.c.id)
            for chunk in _chunked(station_rows.values(), FUEL_STATION_UPSERT_BATCH):
                result = await session.execute(
                    station_statement.execution_options(insertmanyvalues_page_size=len(chunk)), chunk,
                )
                station_ids.update((identity_key, station_id) for identity_key, station_id in result.all())
                del result, chunk
        # 가격 행을 만들기 전에 주유소 저장용 원본 복사본을 해제한다.
        # 재시도에 필요한 snapshot과 station_prices는 그대로 보존한다.
        station_rows.clear()
        station_count = await self._count_opinet_stations(session) - stations_before

        price_rows: dict[tuple[int, str, datetime], dict[str, Any]] = {}
        for identity_key, item in station_prices:
            station_id = station_ids[identity_key]
            for price in item.prices:
                provider_updated_at = (
                    serialize_utc(price.updated_at, self.settings.app_timezone)
                    if price.updated_at is not None
                    else None
                )
                observed_at = provider_updated_at or collected_at
                product_code = _enum_value(price.product_code) or "unknown"
                price_rows[(station_id, product_code, observed_at)] = {
                    "collection_run_id": collection_run_id,
                    "fuel_station_id": station_id,
                    "source": OPINET_SOURCE,
                    "product_code": product_code,
                    "price": _decimal_or_none(price.price),
                    "provider_updated_at": provider_updated_at,
                    "observed_at": observed_at,
                    "collected_at": collected_at,
                }

        postgresql = session.bind.dialect.name == "postgresql"
        prices_before = 0 if postgresql else await self._count_run_fuel_prices(session, collection_run_id)
        inserted_prices = 0
        if price_rows:
            price_statement = insert(price_table)
            price_statement = price_statement.on_conflict_do_update(
                index_elements=["fuel_station_id", "source", "product_code", "observed_at"],
                set_={
                    name: price_statement.excluded[name]
                    for name in ("price", "provider_updated_at", "collected_at")
                },
            ).returning(
                price_table.c.id.label("snapshot_id"), price_table.c.fuel_station_id,
                price_table.c.product_code, price_table.c.price, price_table.c.provider_updated_at,
                price_table.c.observed_at, price_table.c.collected_at,
                # PostgreSQL: 이 문장이 새로 넣은 행은 xmax가 0이고 ON CONFLICT로 갱신한 행은 이 transaction id다. 예전처럼
                # 실행 id로 전후 개수를 세지 않는다 — 그 조회 때문에만 있던 `collection_run_id` 인덱스는 두지 않는다.
                *((literal_column("xmax = 0").label("inserted"),) if postgresql else ()),
            )
            for chunk in _chunked(price_rows.values(), FUEL_PRICE_UPSERT_BATCH):
                result = await session.execute(
                    price_statement.execution_options(insertmanyvalues_page_size=len(chunk)), chunk,
                )
                # 방금 쓴 원본 id를 그대로 사용한다. 전체 이력을 재검색·정렬하지 않으며
                # 기존 행의 재확인·정정도 실제 원본 id로 갱신한다.
                latest_rows: dict[tuple[int, str], dict[str, Any]] = {}
                for row in result.mappings():
                    if postgresql:
                        row = dict(row)
                        inserted_prices += bool(row.pop("inserted"))
                    key = (row["fuel_station_id"], row["product_code"])
                    previous = latest_rows.get(key)
                    if previous is None or row["snapshot_id"] > previous["snapshot_id"]:
                        latest_rows[key] = dict(row)
                await session.execute(
                    _latest_fuel_price_upsert(insert(FuelLatestPrice.__table__).values(list(latest_rows.values())))
                )
        if postgresql:
            price_count = inserted_prices
        else:
            price_count = await self._count_run_fuel_prices(session, collection_run_id) - prices_before
        return station_count, price_count

    @staticmethod
    async def _count_opinet_stations(session: AsyncSession) -> int:
        return int(await session.scalar(
            select(func.count()).select_from(FuelStation).where(FuelStation.source == OPINET_SOURCE)
        ) or 0)

    @staticmethod
    async def _count_run_fuel_prices(session: AsyncSession, collection_run_id: int) -> int:
        return int(await session.scalar(
            select(func.count()).select_from(FuelPriceSnapshot).where(
                FuelPriceSnapshot.collection_run_id == collection_run_id,
                FuelPriceSnapshot.source == OPINET_SOURCE,
            )
        ) or 0)
    async def _fuel_is_due(self, session: AsyncSession) -> bool:
        state = await session.scalar(
            select(ForestCollectionState).where(ForestCollectionState.source == OPINET_SOURCE)
        )
        next_due_at = self._effective_fuel_due_at(state)
        return next_due_at is None or now_utc() >= next_due_at

    async def _fuel_last_attempt_failed(self, session: AsyncSession, *, exclude_run_id: int | None = None) -> bool:
        """실패가 기록됐거나, 결과를 잃은 claim이면(주인 실행이 failed로 닫힘 — `lost_fuel_claim_owner`) 실패다.

        후자는 회수 sensor가 `LOST_FUEL_ATTEMPT_ERROR`를 남기기 전(다음 tick)에도 관리자 재시도가 그 시도를 실패로 보게 한다.
        """
        state = await session.scalar(
            select(ForestCollectionState).where(ForestCollectionState.source == OPINET_SOURCE)
        )
        if _fuel_last_attempt_failed(state):
            return True
        return await lost_fuel_claim_owner(session, state, exclude_run_id=exclude_run_id) is not None

    def _effective_fuel_due_at(self, state: ForestCollectionState | None) -> datetime | None:
        """수집 진입과 대기는 같은 예정 시각을 사용한다. 성공 예약의 tick 여유만 되돌린다."""
        if state is None or state.next_due_at is None:
            return None
        due = serialize_utc(state.next_due_at)
        if (self.settings.scheduler_mode == "in_process" and state.last_started_at is not None
                and due == (serialize_utc(state.last_started_at) + self.provider.next_fuel_interval()
                            - FUEL_NEXT_DUE_START_SLACK)):
            due += FUEL_NEXT_DUE_START_SLACK
        return due

    async def _mark_fuel_success(self, session: AsyncSession, collected_at: datetime, *, preserve_due: bool = False) -> None:
        """다음 예정은 수집 완료가 아니라 이번 수집의 **시작**(`last_started_at`)에서 잰다.

        완료 + 8시간은 수집이 1~2시간 걸리는 동안 다음 8시간 tick을 늘 건너뛰게 해 실제 주기가 16시간이었다.
        실패 경로도 claim 때 확정한 시작 기준 예약을 보존한다.
        """
        state = await get_or_create_state(session, OPINET_SOURCE)
        if state.last_started_at is None:  # claim(`_mark_source_started`)을 거치지 않은 호출은 버그다.
            raise RuntimeError("fuel success recorded without a claimed start")
        state.last_success_at = collected_at
        if not preserve_due:
            state.next_due_at = (serialize_utc(state.last_started_at) + self.provider.next_fuel_interval()
                                 - FUEL_NEXT_DUE_START_SLACK)
        state.last_error = None
        state.updated_at = now_utc()
        await session.flush()

    async def _mark_fuel_failure(self, session: AsyncSession, message: str, *, preserve_due: bool = False) -> None:
        state = await get_or_create_state(session, OPINET_SOURCE)
        # 비싼 수집·저장 뒤 실패한 시각에서 8시간을 다시 더하면 다음 정기 tick까지
        # 건너뛴다. 외부 조회 전에 확정한 예약은 실패·재시작에도 늘리지 않는다.
        if not preserve_due and state.last_started_at is not None:
            state.next_due_at = (serialize_utc(state.last_started_at) + self.provider.next_fuel_interval()
                                 - FUEL_NEXT_DUE_START_SLACK)
        elif state.next_due_at is None:
            state.next_due_at = serialize_utc(state.last_started_at or now_utc()) + self.provider.next_fuel_interval()
        state.last_error = message
        state.updated_at = now_utc()
        await session.flush()

    async def _mark_source_started(self, session: AsyncSession, source: str) -> None:
        state = await get_or_create_state(session, source)
        state.last_started_at = now_utc()
        state.updated_at = now_utc()
        await session.flush()
    async def next_collection_delay(self, session: AsyncSession) -> float:
        """고정 tick과 DB 예정 시각의 미세한 차이 때문에 한 주기를 건너뛰지 않는다."""
        state = await session.scalar(select(ForestCollectionState).where(
            ForestCollectionState.source == OPINET_SOURCE))
        due = self._effective_fuel_due_at(state)
        if due is None:
            return float(self.settings.forest_collect_interval_seconds)
        return max(1.0, (due - now_utc()).total_seconds())

    async def status(self, session: AsyncSession) -> dict[str, Any]:
        fuel_prices_stale, _read_model = await fuel_read_model_freshness(session)
        states = (
            await session.execute(
                select(ForestCollectionState).order_by(ForestCollectionState.source)
            )
        ).scalars().all()
        fuel_state = next((item for item in states if item.source == OPINET_SOURCE), None)
        recent_runs = (await session.scalars(
            select(CollectionRun)
            .where(
                CollectionRun.trigger.startswith(FOREST_TRIGGER_PREFIX, autoescape=True),
                CollectionRun.status != "skipped",
            )
            .order_by(CollectionRun.started_at.desc(), CollectionRun.id.desc())
            .limit(10)
        )).all()
        last_run = recent_runs[0] if recent_runs else None
        def public_run(run: CollectionRun) -> dict[str, Any]:
            return {
                "id": run.id,
                "started_at": run.started_at,
                "finished_at": run.finished_at,
                "status": run.status,
                "trigger": run.trigger,
                # The public endpoint deliberately exposes only a stable error marker.
                "error": "collection_failed" if run.error_message else None,
            }

        running_condition = (
            CollectionRun.trigger.startswith(FOREST_TRIGGER_PREFIX, autoescape=True),
            CollectionRun.status == COLLECTION_RUN_RUNNING,
        )
        running_result = (await session.execute(
            select(CollectionRun, func.count().over().label("total_runs")).where(*running_condition)
            .order_by(CollectionRun.started_at, CollectionRun.id).limit(100)
        )).all()
        running_run_count = int(running_result[0].total_runs) if running_result else 0
        running_rows = [row[0] for row in running_result]
        run_items = [public_run(run) for run in recent_runs]
        return {
            "scheduler_enabled": self.settings.enable_scheduler and self.enabled,
            "collection_enabled": self.enabled,
            "collect_interval_seconds": self.settings.forest_collect_interval_seconds,
            "client_mode": self.client_mode,
            "enabled_sources": self.enabled_sources,
            "fuel_prices_stale": fuel_prices_stale,
            "last_fuel_success_at": fuel_state.last_success_at if fuel_state is not None else None,
            "next_fuel_due_at": fuel_state.next_due_at if fuel_state is not None else None,
            "last_fuel_error": fuel_state.last_error if fuel_state is not None else None,
            "last_run": run_items[0] if last_run is not None else None,
            "recent_runs": run_items,
            "running_run_count": running_run_count,
            "running_runs": [public_run(run) for run in running_rows],
            "sources": [
                {
                    "source": item.source,
                    "last_started_at": item.last_started_at,
                    "last_success_at": item.last_success_at,
                    "next_due_at": item.next_due_at,
                    "last_error": item.last_error,
                }
                for item in states
            ],
        }

    @staticmethod
    def _summary(
        run: CollectionRun,
        *,
        client_mode: str,
        raw_count: int,
        fuel_station_count: int,
        fuel_price_count: int,
        errors: list[str],
    ) -> dict[str, Any]:
        return {
            "collection_run_id": run.id,
            "status": run.status,
            "client_mode": client_mode,
            "raw_response_count": raw_count,
            "fuel_station_count": fuel_station_count,
            "fuel_price_count": fuel_price_count,
            "errors": errors,
        }

def _chunked(rows: Iterable[T], size: int) -> Iterator[list[T]]:
    if size <= 0:
        raise ValueError("chunk size must be positive")
    iterator = iter(rows)
    while chunk := list(islice(iterator, size)):
        yield chunk


def _station_identity(item: BrowserStation) -> str:
    if item.station_id:
        return f"station:{item.station_id}"
    fallback = "|".join(
        (
            item.region.sido_value,
            item.region.sigungu_value,
            item.name,
            str(item.katec_x),
            str(item.katec_y),
        )
    )
    return f"fallback:{hashlib.sha256(fallback.encode('utf-8')).hexdigest()}"


def _station_values(item: BrowserStation, seen_at: datetime) -> dict[str, Any]:
    return {
        "source_station_id": item.station_id,
        "name": item.name,
        "brand_code": item.brand_code,
        "brand_name": item.brand_name,
        "phone": item.phone,
        "address": item.address,
        "business_number": item.business_number,
        "cb_code": item.cb_code,
        "station_type": _enum_value(item.station_type),
        "query_level": item.query_level,
        "sido_value": item.region.sido_value,
        "sido_name": item.region.sido_name,
        "sigungu_value": item.region.sigungu_value,
        "sigungu_name": item.region.sigungu_name,
        "dong_value": item.region.dong_value,
        "dong_name": item.region.dong_name,
        "katec_x": item.katec_x,
        "katec_y": item.katec_y,
        "longitude": item.lon,
        "latitude": item.lat,
        "source_kinds": list(item.source_kinds),
        "is_illegal": item.is_illegal,
        "is_self": item.is_self,
        "is_24h": item.is_24h,
        "is_kpetro": item.is_kpetro,
        "is_electronic": item.is_electronic,
        "is_good": item.is_good,
        "is_good_strong": item.is_good_strong,
        "is_region_franchise": item.is_region_franchise,
        "has_carwash": item.has_carwash,
        "has_maintenance": item.has_maintenance,
        "has_cvs": item.has_cvs,
        "cs_yn": item.cs_yn,
        "discount_info": item.discount_info,
        "save_event_info": item.save_event_info,
        "representative_event_info": item.representative_event_info,
        "on_event_info": item.on_event_info,
        "other_business_info": item.other_business_info,
        "last_seen_at": seen_at,
        "raw_item_json": _plain_json(item.raw),
    }

def _enum_value(value: Any) -> str | None:
    if value is None:
        return None
    return str(getattr(value, "value", value))


def _decimal_or_none(value: float | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None


def _plain_json(value: Any) -> Any:
    value_type = type(value)
    if (
        value_type is str or value_type is int or value_type is float
        or value_type is bool or value is None
    ):
        return value
    if isinstance(value, Mapping):
        return {str(key): _plain_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_plain_json(item) for item in value]
    if isinstance(value, datetime):
        return serialize_utc(value).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return getattr(value, "value", value)


def _fuel_last_attempt_failed(state: ForestCollectionState | None) -> bool:
    """마지막 유가 시도가 실패로 끝났는가(재시도가 예약을 앞당겨도 되는 유일한 경우).

    claim은 `last_started_at`만 바꾸고 성공은 `last_error=None`과 `last_success_at`을 함께 쓴다. 그래서 오류가 남아
    있고 마지막 성공이 마지막 시작보다 앞서면 마지막 시도는 실패다. 진행 중인 수집은 checkpoint 작성자 잠금과
    Dagster의 같은 job 단일 실행이 따로 막는다.
    """
    if state is None or state.last_error is None or state.last_started_at is None:
        return False
    return state.last_success_at is None or serialize_utc(state.last_success_at) < serialize_utc(state.last_started_at)


def _claim_without_outcome(state: ForestCollectionState | None) -> bool:
    """claim(`last_started_at`) 뒤에 성공도 실패도 기록되지 않았는가(오류 없음, 마지막 성공이 claim보다 이름)."""
    return (
        state is not None and state.last_started_at is not None and state.last_error is None
        and (state.last_success_at is None
             or serialize_utc(state.last_success_at) < serialize_utc(state.last_started_at))
    )


def fuel_runs_in_flight(trigger: str, *, now: datetime | None = None, exclude_run_id: int | None = None):
    """진행 중(running)인 그 trigger의 유가 실행을 찾는 조건(`FUEL_IN_FLIGHT_WINDOW` 안에서 시작한 행)."""
    conditions = [
        CollectionRun.trigger == trigger,
        CollectionRun.status == COLLECTION_RUN_RUNNING,
        CollectionRun.started_at >= (now or now_utc()) - FUEL_IN_FLIGHT_WINDOW,
    ]
    if exclude_run_id is not None:
        conditions.append(CollectionRun.id != exclude_run_id)
    return and_(*conditions)


async def fuel_claim_owner(session: AsyncSession, claimed_at: datetime):
    """claim의 주인 — claim 직전 `FUEL_CLAIM_MAX_DELAY` 안에 시작한 마지막 Dagster 유가 실행(id·status·Dagster run ID).

    유가 claim은 실행 행 INSERT와 같은 transaction에서 유가 advisory lock을 쥔 채 하므로 주인이 하나로 정해진다.
    `claimed_at`은 DB 값 그대로 넘긴다(SQLite는 tz 없는 값을 돌려준다).
    """
    return (await session.execute(
        select(CollectionRun.id, CollectionRun.status, CollectionRun.orchestrator_run_id)
        .where(
            CollectionRun.trigger == DAGSTER_FUEL_TRIGGER,
            CollectionRun.started_at <= claimed_at,
            CollectionRun.started_at >= claimed_at - FUEL_CLAIM_MAX_DELAY,
        )
        .order_by(CollectionRun.started_at.desc(), CollectionRun.id.desc())
        .limit(1)
    )).first()


async def lost_fuel_claim_owner(
    session: AsyncSession, state: ForestCollectionState | None, *, exclude_run_id: int | None = None,
):
    """결과를 잃은 유가 claim의 주인 실행(없으면 None).

    claim에 결과가 없고(`_claim_without_outcome`), 그 주인 Dagster 실행이 `failed`로 닫혔으며(회수가 닫았거나 실패 기록
    commit 전에 끝남), 진행 중인 Dagster 유가 실행이 없을 때다. 정상 종료(success·skipped·partial_success)한 실행은 결과를
    상태 행에 먼저 commit하므로 주인이 failed가 아니면 소실이 아니다 — 성공 시각(체크포인트 완료)이 claim보다 이른 경우를
    오인하지 않는다. `exclude_run_id`는 지금 막 시작한 자기 실행(관리자 재시도)이다.

    회수 sensor의 소실 기록(`app.dagster.recovery.record_lost_fuel_attempt`)과 관리자 재시도의 실패 판정이 같이 쓴다.
    그래서 회수가 run 행을 닫은 직후, sensor가 `실행 소실`을 남기기 전에 누른 재시도도 건너뛰지 않는다.
    """
    if not _claim_without_outcome(state):
        return None
    owner = await fuel_claim_owner(session, state.last_started_at)
    if owner is None or owner.status != "failed":
        return None
    running = await session.scalar(
        select(CollectionRun.id).where(fuel_runs_in_flight(DAGSTER_FUEL_TRIGGER, exclude_run_id=exclude_run_id)).limit(1)
    )
    return owner if running is None else None


def _is_transient_database_error(error: BaseException) -> bool:
    """저장 단계에서 한 번 더 시도할 만한 DB 오류인가.

    수집 엔진은 asyncpg `command_timeout`/연결 `timeout`을 쓰는데, 둘 다 넘으면 SQLAlchemy가 번역하지 않은
    내장 `TimeoutError`(메시지 없음)가 그대로 올라온다(2026-10-12 운영 이미지에서 재현). 연결이 끊긴 경우는
    SQLAlchemy가 `connection_invalidated`로 표시한다. 제약 위반 같은 결정적 오류는 다시 해도 같으므로 제외한다.
    """
    if isinstance(error, (TimeoutError, ConnectionError)):
        return True
    if not isinstance(error, DBAPIError):
        return False
    # asyncpg의 서버 statement_timeout은 내장 TimeoutError가 아닌 SQLSTATE 57014다.
    # lock_timeout·직렬화 실패·교착도 같은 스냅샷으로 제한된 저장 재시도가 가능하다.
    return bool(error.connection_invalidated) or original_sqlstate(error) in {
        "57014", "55P03", "40001", "40P01",
    }


#: `app` 패키지 디렉터리. 우리 코드 frame을 경로 모양이 아니라 실제 위치로 가린다.
_APP_PACKAGE_DIR = Path(__file__).resolve().parents[1]


def _app_relative(filename: str) -> str | None:
    try:
        return Path(filename).resolve().relative_to(_APP_PACKAGE_DIR.parent).as_posix()
    except (OSError, ValueError):
        return None


def _frame_label(frame: traceback.FrameSummary) -> str:
    path = _app_relative(frame.filename)
    if path is None:
        normalized = frame.filename.replace("\\", "/")
        path = (normalized.rsplit("site-packages/", 1)[1] if "site-packages/" in normalized
                else normalized.rsplit("/", 1)[-1])
    return f"{path}:{frame.lineno} in {frame.name}"


def _is_app_frame(frame: traceback.FrameSummary) -> bool:
    path = _app_relative(frame.filename)
    return path is not None and path.startswith(f"{_APP_PACKAGE_DIR.name}/")


def _error_origin(error: BaseException) -> str:
    """메시지가 빈 예외의 발생 위치 — 가장 안쪽 frame과, 그것이 아니면 가장 안쪽 우리 코드(`app` 패키지) frame.

    파일·줄·함수 이름만 담는다(값·URL·인자는 담지 않는다).
    """
    frames = traceback.extract_tb(error.__traceback__)
    if not frames:
        return ""
    origin = f" at {_frame_label(frames[-1])}"
    app_frames = [frame for frame in frames if _is_app_frame(frame)]
    if app_frames and app_frames[-1] is not frames[-1]:
        origin += f" (from {_frame_label(app_frames[-1])})"
    return origin


def _safe_error(error: Exception, settings: Settings) -> str:
    # 메시지가 빈 예외(예: asyncpg 시간 초과의 내장 TimeoutError)는 종류 이름만으로는 어디서 났는지 알 수 없다
    # (2026-10-07·10-10 유가 실패가 "TimeoutError" 한 단어만 남겼다). 발생 위치를 붙인다.
    message = str(error).strip() or f"{error.__class__.__name__}{_error_origin(error)}"
    if is_schema_drift_error(error):
        # 실패 분류(`SOURCE_SCHEMA_DRIFT`)가 문장만 보므로 예외 이름을 붙인다.
        message = f"{drift_label(error)}: {message}"
    if settings.data_go_kr_service_key:
        message = message.replace(settings.data_go_kr_service_key, "<redacted>")
    return " ".join(message.split())
