"""고속도로와 오피넷 교통·유가 데이터의 수집 및 PostgreSQL 저장."""

from __future__ import annotations

from kortravelcommon.snapshot_shrink import check_snapshot_shrink
from kortravelcommon.pg_errors import original_sqlstate

from app.services.fuel_statistics import cleanup_fuel_statistics, try_publish_fuel_statistics

import asyncio
import hashlib
import json
import logging
import re
import time
import traceback
from collections.abc import Awaitable, Callable, Iterable, Iterator, Mapping
from contextlib import AsyncExitStack
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import islice
from pathlib import Path
from statistics import median
from typing import Any, Literal, Protocol, TypedDict, TypeVar

from krex import (
    Incident, KrexClient, KrexParseError, KrexPartialParseError, KrexQuotaExceededError, KrexTimeoutError, TrafficFlow,
)
from opinet import OpinetCheckpointBusyError
from opinet.experimental import (
    BrowserStation,
    OpinetBrowserCollector,
    OpinetBrowserSnapshot,
)
from sqlalchemy import JSON, Integer, and_, bindparam, cast, func, literal_column, or_, select, text, update
from sqlalchemy import insert as core_insert
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.services import runtime_settings
from app.core.time_utils import now_utc, serialize_utc
from app.models import (
    COLLECTION_RUN_RUNNING,
    CollectionRun,
    FuelLatestPrice,
    FuelPriceSnapshot,
    FuelStation,
    HighwayIncident,
    HighwayIncidentSnapshot,
    HighwayTrafficCurrentState,
    HighwayTrafficSnapshot,
    RawApiResponse,
    ForestCollectionState,
)
from app.services.collection import KAC_QUOTA_SOURCE
from app.services.schema_drift import drift_label, is_schema_drift_error
from app.services.highway_retention import storable_range
from app.services.traffic_current import fetch_snapshots_by_key
from app.services.traffic_statistics import (
    DATABASE_FAILURE_REASONS,  # noqa: F401 — 호환 재수출(definitions·시험이 이 모듈에서 읽는다)
    TRAFFIC_STATISTICS_ADVISORY_LOCK_KEY,  # noqa: F401 — 호환 재수출
    TRAFFIC_STATISTICS_LOCK_WAIT,  # noqa: F401 — 호환 재수출
    TRAFFIC_STATISTICS_REPAIR_SKIP_AFTER,
    TRAFFIC_STATISTICS_REPAIR_STATE,
    ReconcileResult,
    RepairOutcome,
    database_failure_reason as _database_failure_reason,
    five_minute_bucket as _five_minute_bucket,
    reconcile_traffic_statistics,
    repair_traffic_statistics,
    try_lock_traffic_statistics,
    wait_for_traffic_statistics_lock,
)

logger = logging.getLogger(__name__)

TRAFFIC_SOURCE = "krex_traffic_flow"
INCIDENT_SOURCE = "krex_traffic_incident"
OPINET_SOURCE = "opinet_browser"
# 정기 수집은 약 8시간 간격이다. 세 번 연속 성공하지 못하면 최신 유가를 오래됐다고 표시한다.
FUEL_STALE_AFTER = timedelta(hours=24)
KREX_PAGE_SIZE = 1000
KREX_MAX_PAGES = 100
KREX_MAX_FILTER_VALUES = 20
FOREST_COLLECTION_ADVISORY_LOCK_KEY = 420040
# 소통 5분 통계 잠금(`TRAFFIC_STATISTICS_ADVISORY_LOCK_KEY` 420042)·대기 상한·재대조 구현은 `services/traffic_statistics.py`에
# 있다(원천 안 bucket·창 재대조·장기 복구·수동 재대조가 함께 쓴다). 이 모듈의 이름은 호환을 위해 그대로 내보낸다.
FOREST_TRIGGER_PREFIX = "forest_"
HIGHWAY_FETCH_TIMEOUT_SECONDS = 120
# 직전 동일 scope 성공 집합의 25% 미만은 완결 증거를 재확인한다.
HIGHWAY_MAX_DROP_RATIO = 0.75
# 돌발은 직전 승인 집합의 60% 미만이면 재확인한다. 같은 작은 집합의 재조회는 한 tick의 증거 하나다.
INCIDENT_MAX_DROP_RATIO = 0.4
INCIDENT_SHRINK_MIN_DROP_ROWS = 20
INCIDENT_SHRINK_BASELINE_SAMPLES = 5
INCIDENT_SHRINK_BASELINE_MAX_AGE = timedelta(hours=1)
INCIDENT_SHRINK_CONFIRMATIONS = 3
INCIDENT_ENDPOINT = "python-krex-api:traffic.incident"
INCIDENT_HELD = "held"
# 소통 급감 거부의 탈출구: 소통이 이 시간 넘게 성공하지 못했으면 급감도 한 번 재조회해 두 완결 응답이 같은 건수면 받는다.
# 실제로 줄어든 집합(VDS 철거·좁은 필터의 구간 감소)이 영구 실패로 갇히지 않게 한다. 2026-12-10 KREX의 1~3행 응답은
# 최장 약 2시간이었다.
TRAFFIC_SHRINK_GUARD_MAX_STALE = timedelta(hours=6)
#: 실시간 소통(0405) 응답에서 격리하고 유효 행만 저장할 수 있는 무효 행의 최대 비율.
#: 무효 행은 제공기관의 행 단위 계약 위반(예: 2026-11-09~15 방향 코드 결측)이고 같은 응답을 다시 받아도
#: 같다(재호출하지 않는다). 전국 약 8,251행(2026-11-24 운영) 중 몇 행 때문에 나머지 전체를 버리면 5분 소통이
#: 통째로 끊긴다(odroid 14일 830 run 실패). 반대로 큰 비율은 응답 계약 자체가 바뀐 신호라 일부만 공개하지
#: 않고 실패로 둔다. 5%(약 410행)는 행 단위 결함과 계약 변경을 가르는 보수적인 경계다.
HIGHWAY_MAX_INVALID_RATIO = 0.05
#: 무효 행으로 이번 집합에서 빠진 직전 current 구간을 유지하는 최대 관측 나이. 한 주기의 행 결함으로 지도
#: 구간이 깜박이지 않게 하되, 계속 무효인 구간을 오래된 값으로 남기지 않는다(관측시각은 원래 값 그대로다).
CURRENT_CARRY_FORWARD_MAX_AGE = timedelta(hours=1)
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
#: 정기 tick이 띄운 고속도로 run의 성공 뒤 다음 예정 = 그 run의 **tick 시각**(`dagster/scheduled_execution_time`) + 주기 −
#: 이 여유. 5분 schedule의 run은 tick보다 큐·기동 지연만큼 늦게 시작하고 그 지연은 run마다 달라서, 시작 + 5분을 쓰면 다음 run의
#: 지연이 조금만 짧아도 "아직 이르다"로 건너뛰었다(운영 14일 498건 `skipped`, 실효 주기 약 9분 — 감사 §2.5 P1 #11). tick 시각은
#: 흔들리지 않으므로 여유는 시계 오차만 덮으면 된다. 다음 정기 실행은 여전히 다음 tick이라 호출 빈도는 늘지 않는다. tick이 없는
#: 실행(수동·in-process scheduler·관리자 재시도)은 예전대로 시작 + 주기다.
HIGHWAY_TICK_SLACK = timedelta(seconds=30)
#: 유가 스냅샷 upsert 한 문장에 싣는 행 수. bind 파라미터 상한(PostgreSQL·SQLite 32,767)과 수집 엔진의
#: 문장당 `command_timeout`(60초) 안에 들도록 정한다. 주유소 41열 x 500 = 20,500개, 유가 9열 x 2,000 = 18,000개.
FUEL_STATION_UPSERT_BATCH = 500
FUEL_PRICE_UPSERT_BATCH = 2_000
#: 기존 소통 관측 조회와 ORM flush의 일시 보유량을 제한한다. pair 400개는 SQLite 999 bind 안에도 든다.
TRAFFIC_SNAPSHOT_BATCH = 400
#: 돌발 상황 저장의 묶음 크기(identity 수). 운영 응답은 실행당 약 100~390건이라 보통 한 묶음이다.
INCIDENT_BATCH = 1_000
#: 관측 이력 분할의 끝이 수집 시각에서 이보다 가까우면 분할 유지(`highway_retention_job`, 7일치 미리 만듦)가 실패한 것으로 본다.
PARTITION_HORIZON_MARGIN = timedelta(days=1)
#: 소통 5분 통계의 최근 창. 원천 commit 뒤 별도 transaction이 매 실행 이 창 전체를 원본 정본과 차이 기반으로 재대조한다
#: (WLH-06). 원천 transaction은 이번 저장이 바꾼 bucket만 맞춘다 — 원본과 그 통계는 함께 commit된다. 이 창보다 오래된 구간은
#: 장기 복구(`repair_traffic_statistics`)가 하루 한 바퀴씩 과거로 걸어가며 재대조한다.
TRAFFIC_STATISTICS_RECENT_WINDOW = timedelta(hours=2)
#: 5분 통계 집계(`reconcile_traffic_statistics`)의 입력 열. 기존 관측에서 이 값이 바뀌면 그 bucket을 다시 만든다.
TRAFFIC_STATISTICS_INPUT_FIELDS = ("route_no", "direction", "speed", "free_flow_speed")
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
CollectionScope = Literal["all", "highway", "fuel"]

T = TypeVar("T")


async def fuel_read_model_freshness(
    session: AsyncSession, *, at: datetime | None = None,
) -> tuple[bool, ForestCollectionState | None]:
    """최신 유가가 오래됐는지와 그 근거인 오피넷 수집 상태를 돌려준다.

    `fuel_latest_prices`는 원본과 같은 트랜잭션에서 갱신되므로 원본과 어긋나지
    않는다(0022). 남은 위험은 수집 자체가 멈추거나 실패하는 것뿐이라 그것만 본다.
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


def highway_scope_key(settings: Settings, source: str) -> str:
    """수집과 export가 같은 원천 필터 범위를 사용한다."""
    if source == INCIDENT_SOURCE:
        return "incidents:all:v1"
    filters = [sorted(settings.forest_route_nos), sorted(settings.forest_conzone_ids)]
    return hashlib.sha256(json.dumps(filters, separators=(",", ":")).encode()).hexdigest()


class IncidentShrinkStreak(TypedDict):
    scheduled_tick: str | None
    candidate_count: int | None
    confirmations: int


@dataclass(frozen=True, slots=True)
class HighwayPayload:
    traffic: tuple[TrafficFlow, ...] | Exception | None
    incidents: tuple[Incident, ...] | Exception | None
    # 완결된 total_count와 실제 페이지 수가 일치한 source만 넣는다.
    complete_sources: tuple[str, ...] = ()
    # 무효 행을 격리하고 유효 행만 받은 source: (source, received_rows, invalid_rows).
    isolated: tuple[tuple[str, int, int], ...] = ()
    incident_envelopes: tuple[dict[str, Any], ...] = ()
    # None은 정상 처리, bool은 작은 비어 있지 않은 재조회와 tick 확인 자격이다.
    incident_confirmation: bool | None = None


#: `TrafficStoreReport.seconds`의 단계 이름. run 요약 키는 `traffic_<단계>_seconds`다.
TRAFFIC_STORE_STEPS = (
    "raw_response",        # 응답 원본(`raw_api_responses`) 저장
    "history",             # 관측 이력(`highway_traffic_snapshots`) INSERT·정정 UPDATE(반복 관측은 쓰지 않는다, 0058)
    "current_upsert",      # `highway_traffic_current` 승격
    "touched_statistics",  # 원천 transaction 안: 이번 저장이 바꾼 bucket의 5분 통계(통계 잠금 대기 포함)
    "commit",              # 성공 표시 + 원천 commit
    "statistics",          # commit 뒤 별도 transaction: 최근 창 차이 기반 재대조
)
#: 최근 창 재대조가 어긋남을 찾았다는 경고의 임계(바꾼 행 수). 원천 transaction이 자기 bucket을 함께 맞추므로 정상 실행의
#: 창 재대조는 0행을 바꾼다. 0보다 크면 이전 실패·수동 수정·버그로 통계가 원본과 달랐다는 뜻이다(실패가 아닌 경고 신호).
TRAFFIC_STATISTICS_DRIFT_WARNING_ROWS = 1


@dataclass(slots=True)
class TrafficStoreReport:
    """소통 source 저장 한 번의 행 분류와 단계별 시간(초). run 요약·Dagster metadata·로그에 싣는다(WLH-06).

    `rebuild_from`은 저장 전에 한 번 정한 최근 창의 시작이다. 집계·로그에서 원천 transaction의 창 밖 bucket과
    commit 뒤 재대조 창이 같은 경계를 쓰게 한다. 단계는 `begin`으로 열고 다음 `begin`·`end`가 닫는다. 실패하면
    `fail`이 진행 중이던 단계의 시간까지 남긴다(시간 초과·취소로 끝난 실행도 어디서 시간을 썼는지 보이게).
    """

    rebuild_from: datetime
    inserted: int = 0
    changed: int = 0
    unchanged: int = 0
    #: 관측 이력에 넣지 않은 관측 수(`highway_retention.storable_range`). `expired`는 보존 정리가 지운 분할보다 오래된 관측(원천에서
    #: 보존 기간보다 오래 멈춘 센서 — 예상된 일), `out_of_range`는 미리 만든 분할보다 먼 미래 관측(분할 유지 실패나 원천 시각 오류)이다.
    #: 미래 관측 하나(원천 시각 오류)는 그 행만 빼고 센다. 분할 끝이 수집 시각에서 `PARTITION_HORIZON_MARGIN`보다 가까우면(분할 유지
    #: job 실패) `partition_horizon_short`가 켜진다 — 그때는 current 갱신을 건너뛰어 마지막 정상 집합을 지키고 실행을 부분 성공으로 남긴다.
    expired: int = 0
    out_of_range: int = 0
    partition_horizon_short: bool = False
    #: 새로 넣었거나 통계 입력값이 바뀐 관측의 5분 bucket 시작. 값이 같은 반복 관측은 넣지 않는다.
    affected_buckets: set[datetime] = field(default_factory=set)
    #: 원천 transaction에서 다시 만든 bucket 수와 그중 최근 창보다 오래된 bucket 수(과거 관측의 값 정정과 처음 보는
    #: 오래된 관측 — 예: 센서가 멈춘 구간의 관측이 처음 들어온 실행).
    touched_buckets: int = 0
    out_of_window_buckets: int = 0
    seconds: dict[str, float] = field(default_factory=dict)
    current_step: str | None = None
    step_started: float = 0.0
    #: 원천 transaction 결과. None은 아직 저장 전, False는 rollback·취소다.
    source_committed: bool | None = None
    failed_step: str | None = None
    failure_reason: str | None = None
    #: 원천 transaction 안에서 바뀐 bucket의 통계를 맞추며 실제로 쓴 통계 행(추가·수정·삭제) 수.
    touched_statistics_rows: int = 0
    #: commit 뒤 최근 창 재대조 결과. None은 시도하지 않음(원천 미확정·PostgreSQL 아님)이다.
    statistics_refreshed: bool | None = None
    statistics_deferred_reason: str | None = None
    #: 최근 창 재대조가 바꾼·그대로 둔 행 수. 원천이 자기 bucket을 이미 맞췄으므로 바꾼 행은 곧 어긋남이다.
    statistics_result: ReconcileResult | None = None
    #: 최근 창보다 오래된 구간의 장기 어긋남 복구 결과(`repair_traffic_statistics`). None은 시도하지 않음.
    repair: RepairOutcome | None = None

    def begin(self, step: str) -> None:
        self.end()
        self.current_step, self.step_started = step, time.monotonic()

    def end(self) -> None:
        if self.current_step is not None:
            self.seconds[self.current_step] = (
                self.seconds.get(self.current_step, 0.0) + time.monotonic() - self.step_started
            )
            self.current_step = None

    def fail(self, error: BaseException) -> None:
        self.failed_step = self.current_step
        self.end()
        self.source_committed = False
        self.failure_reason = _database_failure_reason(error)

    def describe(self, fetch_seconds: float | None) -> str:
        """로그 한 줄의 공통 부분(행 분류·bucket·단계별 시간). 원문·SQL·키는 넣지 않는다."""
        steps = " ".join(f"{step}={self.seconds[step]:.3f}s" for step in TRAFFIC_STORE_STEPS if step in self.seconds)
        return (f"inserted={self.inserted} changed={self.changed} unchanged={self.unchanged} "
                f"expired={self.expired} out_of_range={self.out_of_range} "
                f"touched_buckets={self.touched_buckets} out_of_window_buckets={self.out_of_window_buckets} "
                f"fetch={fetch_seconds or 0.0:.3f}s {steps}")

    def summary(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "traffic_inserted_rows": self.inserted,
            "traffic_changed_rows": self.changed,
            "traffic_unchanged_rows": self.unchanged,
            "traffic_expired_rows": self.expired,
            "traffic_out_of_range_rows": self.out_of_range,
            "traffic_touched_buckets": self.touched_buckets,
            "traffic_out_of_window_buckets": self.out_of_window_buckets,
            **{f"traffic_{step}_seconds": round(self.seconds[step], 3)
               for step in TRAFFIC_STORE_STEPS if step in self.seconds},
        }
        if self.source_committed is not None:
            result["traffic_source_committed"] = self.source_committed
        if self.failed_step is not None:
            result["traffic_failed_step"] = self.failed_step
        if self.failure_reason is not None:
            result["traffic_store_failure_reason"] = self.failure_reason
        if self.statistics_refreshed is not None:
            result["traffic_statistics_refreshed"] = self.statistics_refreshed
        if self.statistics_deferred_reason is not None:
            result["traffic_statistics_deferred_reason"] = self.statistics_deferred_reason
        if self.source_committed:
            result["traffic_touched_statistics_rows"] = self.touched_statistics_rows
        if self.statistics_result is not None:
            window = self.statistics_result
            result.update({
                "traffic_statistics_inserted_rows": window.inserted,
                "traffic_statistics_updated_rows": window.updated,
                "traffic_statistics_deleted_rows": window.deleted,
                "traffic_statistics_unchanged_rows": window.unchanged,
                "traffic_statistics_drift_rows": window.changed,
            })
        if self.repair is not None:
            result.update(self.repair.summary())
        return result


def _traffic_statistics_window_start(current: datetime) -> datetime:
    """최근 창(`TRAFFIC_STATISTICS_RECENT_WINDOW`)의 시작 bucket."""
    return _five_minute_bucket(current) - TRAFFIC_STATISTICS_RECENT_WINDOW


class ForestProvider(Protocol):
    mode: str
    enabled_sources: tuple[str, ...]

    async def collect_highway(self, *, sources: tuple[str, ...] = (TRAFFIC_SOURCE, INCIDENT_SOURCE)) -> HighwayPayload:
        """고속도로 소통·돌발 정보를 조회한다."""

    async def collect_fuel(self) -> OpinetBrowserSnapshot | None:
        """오피넷 공개 화면을 조회한다."""

    def next_fuel_interval(self) -> timedelta:
        """다음 오피넷 브라우저 수집까지의 지연을 반환한다."""

    async def aclose(self) -> None:
        """내부 HTTP/브라우저 자원을 닫는다."""


class DisabledForestProvider:
    mode = "disabled"
    enabled_sources: tuple[str, ...] = ()

    async def collect_highway(self, *, sources: tuple[str, ...] = (TRAFFIC_SOURCE, INCIDENT_SOURCE)) -> HighwayPayload:
        return HighwayPayload(traffic=(), incidents=())

    async def collect_fuel(self) -> OpinetBrowserSnapshot | None:
        return None

    def next_fuel_interval(self) -> timedelta:
        return timedelta(hours=12)

    async def aclose(self) -> None:
        return None


class FixtureForestProvider:
    """네트워크 키가 없는 로컬 테스트용 provider."""

    mode = "sample"
    enabled_sources: tuple[str, ...] = (TRAFFIC_SOURCE, INCIDENT_SOURCE)

    async def collect_highway(self, *, sources: tuple[str, ...] = (TRAFFIC_SOURCE, INCIDENT_SOURCE)) -> HighwayPayload:
        return HighwayPayload(traffic=(), incidents=())

    async def collect_fuel(self) -> OpinetBrowserSnapshot | None:
        return None

    def next_fuel_interval(self) -> timedelta:
        return timedelta(hours=10)

    async def aclose(self) -> None:
        return None


class LiveForestProvider:
    """`python-krex-api`와 최신 `python-opinet-api`를 이용하는 provider."""

    mode = "live"

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.krex = KrexClient(
            ex_api_key=settings.kex_ex_api_key,
            go_api_key=settings.data_go_kr_service_key,
            timeout=settings.api_timeout_seconds,
        )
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
        sources: list[str] = [TRAFFIC_SOURCE, INCIDENT_SOURCE]
        if self.opinet is not None:
            sources.append(OPINET_SOURCE)
        self.enabled_sources = tuple(sources)

    async def collect_highway(self, *, sources: tuple[str, ...] = (TRAFFIC_SOURCE, INCIDENT_SOURCE)) -> HighwayPayload:
        route_nos = self.settings.forest_route_nos
        conzone_ids = self.settings.forest_conzone_ids
        if len(route_nos) > KREX_MAX_FILTER_VALUES or len(conzone_ids) > KREX_MAX_FILTER_VALUES:
            raise ValueError(
                "FOREST_ROUTE_NOS_CSV and FOREST_CONZONE_IDS_CSV each allow at most "
                f"{KREX_MAX_FILTER_VALUES} values"
            )

        complete_sources: set[str] = set()
        isolated: list[tuple[str, int, int]] = []
        incident_envelopes: list[dict[str, Any]] = []

        async def fetch_incidents():
            started = time.monotonic()
            pages: list[dict[str, int]] = []
            try:
                return await _collect_krex_pages(
                    lambda page_no: self.krex.traffic.incident(
                        num_of_rows=KREX_PAGE_SIZE, page_no=page_no,
                    ), "traffic.incident",
                    on_complete=lambda _count: complete_sources.add(INCIDENT_SOURCE),
                    on_page=lambda page: pages.append(_incident_page_evidence(page)),
                )
            finally:
                incident_envelopes.append({
                    "page_count": len(pages), "pages": pages,
                    "duration_ms": min(round((time.monotonic() - started) * 1000), 2**31 - 1),
                })

        async def fetch(source: str):
            if source not in sources:
                return None
            try:
                async with asyncio.timeout(HIGHWAY_FETCH_TIMEOUT_SECONDS):
                    if source == TRAFFIC_SOURCE:
                        # 0405는 서버 페이지/필터가 없다. 전체 응답 한 번만 읽는다.
                        try:
                            page = await self.krex.traffic.flow_all()
                        except KrexPartialParseError as exc:
                            # SDK가 완결 목록(count 일치)을 확인한 뒤 일부 행만 거부했다. 비율 안이면 유효 행만
                            # 쓰고 건수를 남긴다(부분 성공). 넘으면 지금처럼 원천 실패다.
                            if not highway_invalid_rows_acceptable(exc.received_rows, exc.invalid_rows):
                                raise
                            isolated.append((source, exc.received_rows, exc.invalid_rows))
                            complete_sources.add(source)
                            items = exc.items
                        else:
                            total_count = getattr(page, "total_count", None)
                            if total_count is not None and total_count != len(page.items):
                                raise KrexParseError("traffic.flow returned an incomplete total_count")
                            raw = getattr(page, "raw", None)
                            if (isinstance(raw, Mapping) and ("count" in raw or "totalCount" in raw)
                                    and getattr(page, "total_count", None) == len(page.items)):
                                complete_sources.add(source)
                            items = page.items
                        return tuple(
                            item for item in items
                            if (not route_nos or item.route_no in route_nos)
                            and (not conzone_ids or item.conzone_id in conzone_ids)
                        )
                    return await fetch_incidents()
            except Exception as exc:
                return exc

        # 한 소스의 timeout/quota가 이미 조회한 다른 소스를 버리지 않는다.
        traffic, incidents = await asyncio.gather(fetch(TRAFFIC_SOURCE), fetch(INCIDENT_SOURCE))
        return HighwayPayload(traffic=traffic, incidents=incidents,
                              complete_sources=tuple(sorted(complete_sources)),
                              isolated=() if isinstance(traffic, Exception) else tuple(isolated),
                              incident_envelopes=tuple(incident_envelopes))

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

    async def aclose(self) -> None:
        await self.krex.aclose()


def highway_invalid_rows_acceptable(received_rows: int, invalid_rows: int) -> bool:
    """무효 행을 격리하고 나머지를 저장해도 되는가(`HIGHWAY_MAX_INVALID_RATIO`)."""
    return 0 < invalid_rows < received_rows and invalid_rows <= received_rows * HIGHWAY_MAX_INVALID_RATIO


_ISOLATED_LINE = re.compile(
    r"^(?P<source>[a-z0-9_]+): isolated invalid rows \(received_rows=\d+, parsed_rows=\d+, invalid_rows=(?P<invalid>\d+)\)$"
)


def parse_isolated_rows(message: str | None) -> tuple[dict[str, int], bool]:
    """실행 오류 문장에서 원천별 격리 행 수와 "격리 말고 다른 오류가 있는가"를 읽는다.

    수집 서비스는 격리 기록(`isolated_rows_message`)을 다른 오류와 같은 `CollectionRun.error_message`에 줄 단위로
    남긴다. 운영 상태 화면은 격리만 있는 부분 성공을 실패와 구분해 "부분 성공(격리 N건)"으로 보인다.
    """
    isolated: dict[str, int] = {}
    other = False
    for line in (message or "").splitlines():
        line = line.strip()
        if not line:
            continue
        match = _ISOLATED_LINE.match(line)
        if match is None:
            other = True
            continue
        isolated[match["source"]] = isolated.get(match["source"], 0) + int(match["invalid"])
    return isolated, other


#: 재조회해도 같은 SDK 파싱 오류의 문장 앞머리(`_transient_parse_error`). 문장 분류는 옛 SDK 호환으로만 남긴다.
DETERMINISTIC_PARSE_PREFIXES = ("failed to parse response record",)
#: 재조회해도 같은 SDK 파싱 오류의 `code`(python-krex-api#23의 행 형식 변경).
DETERMINISTIC_PARSE_CODES = frozenset({"SCHEMA_DRIFT"})
#: 형식 변경이어도 한 번 다시 보는 `code`. 봉투(`count`·목록) 이상은 이 엔드포인트가 비정상 빈 페이지를 가끔 주던
#: 증상과 구분할 수 없어(2026-11 돌발 0건 사고) 재조회 한 번을 남긴다.
RETRYABLE_DRIFT_CODES = frozenset({"ENVELOPE_DRIFT"})


def _public_error_marker(message: str | None) -> str | None:
    """공개 collector-status의 안정된 오류 표지. 격리만 있는 부분 성공은 `rows_isolated`다."""
    if not message:
        return None
    isolated, other = parse_isolated_rows(message)
    return "rows_isolated" if isolated and not other else "collection_failed"


def isolated_rows_message(source: str, received_rows: int, invalid_rows: int) -> str:
    """격리 기록 한 줄. 행 값은 싣지 않고 건수만 싣는다(Dagster metadata가 건수를 읽는다)."""
    return (f"{source}: isolated invalid rows (received_rows={received_rows}, "
            f"parsed_rows={received_rows - invalid_rows}, invalid_rows={invalid_rows})")


def build_forest_provider(settings: Settings) -> ForestProvider:
    if not settings.forest_collection_enabled:
        return DisabledForestProvider()
    if (
        runtime_settings.sample_clients_allowed(settings)
        and not settings.kex_ex_api_key
        and not settings.data_go_kr_service_key
    ):
        return FixtureForestProvider()
    return LiveForestProvider(settings)


class ForestCollectionService:
    """수집 실행을 직렬화하고 provider 결과를 정규화해 저장한다."""

    def __init__(self, settings: Settings, provider: ForestProvider | None = None) -> None:
        self.settings = settings
        self.provider = provider or build_forest_provider(settings)
        self.operation_locks = {"highway": asyncio.Lock(), "fuel": asyncio.Lock()}
        #: 진행 중인 `collect`의 정기 tick 시각(`collect(scheduled_at=…)`). None이면 시작 기준 예약.

    @property
    def client_mode(self) -> str:
        return self.provider.mode

    @property
    def enabled_sources(self) -> list[str]:
        return list(self.provider.enabled_sources)

    @property
    def enabled(self) -> bool:
        return self.provider.mode != "disabled"

    async def close(self) -> None:
        await self.provider.aclose()

    async def collect(
        self,
        session: AsyncSession,
        trigger: str = "forest_scheduler",
        *,
        scope: CollectionScope = "all",
        retry_failed_fuel: bool = False,
        scheduled_at: datetime | None = None,
    ) -> dict[str, Any]:
        """`retry_failed_fuel`은 직전 유가 시도가 **실패**로 끝났을 때만 그 시도의 예약을 앞당긴다.

        `scheduled_at`은 정기 schedule tick 시각이다. 고속도로 성공의 다음 예정을 그 tick 기준으로 잡는다(`HIGHWAY_TICK_SLACK`).

        Dagster의 일시 오류 재시도(op RetryPolicy)와 관리자 "재시도"(`kortravel/admin-retry-of`)가 쓴다.
        직전 시도가 성공했거나 아직 시작 전이면 아무것도 바꾸지 않는다(정기 예약·호출 예산 유지).
        브라우저 수집은 체크포인트에서 이어 하므로 재시도는 남은 지역만 요청한다.
        """
        if scope not in ("all", "highway", "fuel"):
            raise ValueError("알 수 없는 교통정보 수집 범위")
        groups = ("highway", "fuel") if scope == "all" else (scope,)
        async with AsyncExitStack() as stack:
            # 전체 수집도 같은 순서로 잠가 교착과 작업별 중복 실행을 막는다.
            for group in groups:
                await stack.enter_async_context(self.operation_locks[group])
                await self._acquire_database_lock(session, group)
            normalized_trigger = (
                trigger if trigger.startswith(FOREST_TRIGGER_PREFIX) else f"{FOREST_TRIGGER_PREFIX}{trigger}"
            )
            return await self._collect_unlocked(
                session, normalized_trigger, scope, retry_failed_fuel=retry_failed_fuel,
                scheduled_at=serialize_utc(scheduled_at) if scheduled_at is not None else None,
            )

    @staticmethod
    async def _acquire_database_lock(session: AsyncSession, group: str) -> None:
        """다중 backend process가 scheduler를 중복 실행하지 않도록 잠근다."""
        bind = session.get_bind()
        if bind.dialect.name == "postgresql":
            await session.execute(
                text("SELECT pg_advisory_xact_lock(:lock_key)"),
                {"lock_key": FOREST_COLLECTION_ADVISORY_LOCK_KEY + (group == "fuel")},
            )

    async def _collect_unlocked(
        self, session: AsyncSession, trigger: str, scope: CollectionScope, *, retry_failed_fuel: bool = False,
        scheduled_at: datetime | None = None,
    ) -> dict[str, Any]:
        started_at = now_utc()
        incident_tick = scheduled_at
        if incident_tick is None and trigger == "forest_highway_scheduler":
            incident_tick = started_at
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
        traffic_count = 0
        incident_count = 0
        fuel_station_count = 0
        fuel_price_count = 0
        # 이번 실행이 유가 통계를 새로 발행했는가(None=발행 시도 없음). op metadata로 실패를 보이게 한다.
        fuel_statistics_published: bool | None = None
        # 이번 실행의 이전 통계 세대 정리 결과(None=정리 시도 없음). 실패·예산 소진을 metadata로 보이게 한다.
        fuel_statistics_cleanup: dict[str, Any] | None = None
        collected_source = False
        isolated_row_count = 0
        incident_hold: dict[str, Any] | None = None
        prior_incident_start: datetime | None = None

        if not self.enabled:
            run.status = "skipped"
            run.finished_at = now_utc()
            await session.commit()
            summary = self._summary(
                run,
                client_mode=self.client_mode,
                raw_count=0,
                traffic_count=0,
                incident_count=0,
                fuel_station_count=0,
                fuel_price_count=0,
                errors=[],
            )
            if scope == "fuel":
                summary.update(fuel_ready=False, next_fuel_due_at=None, last_fuel_success_at=None,
                               errors=["OpiNet browser collection is unavailable (provider=disabled)."])
            return summary

        due_highway_sources = []
        if scope != "fuel":
            for source in (TRAFFIC_SOURCE, INCIDENT_SOURCE):
                if source in self.provider.enabled_sources and await self._source_is_due(session, source):
                    due_highway_sources.append(source)
        highway_sources = tuple(due_highway_sources)
        highway_due = bool(highway_sources)
        fuel_enabled = scope != "highway" and OPINET_SOURCE in self.provider.enabled_sources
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
        highway_baselines: dict[str, int | None] = {}
        highway_released: frozenset[str] = frozenset()
        claimed_sources = []
        if highway_due:
            claimed_sources.extend(highway_sources)
        if fuel_due:
            claimed_sources.append(OPINET_SOURCE)
        fuel_claim_fields = ("last_started_at", "last_success_at", "next_due_at", "last_error", "updated_at")
        fuel_claim_before: dict[str, Any] | None = None
        fuel_claim_after: tuple[Any, ...] | None = None

        def fuel_state_version(state: ForestCollectionState) -> tuple[Any, ...]:
            values = (getattr(state, name) for name in fuel_claim_fields)
            return tuple(serialize_utc(value) if isinstance(value, datetime) else value for value in values)

        for source in claimed_sources:
            if source == OPINET_SOURCE and not fuel_storage_only:
                previous = await session.scalar(select(ForestCollectionState).where(
                    ForestCollectionState.source == source).execution_options(populate_existing=True))
                if previous is not None:
                    fuel_claim_before = {name: getattr(previous, name) for name in fuel_claim_fields}
            state = await self._get_or_create_state(session, source)
            if source == INCIDENT_SOURCE:
                prior_incident_start = state.last_started_at
            if source == OPINET_SOURCE and fuel_storage_only:
                # 이미 완료된 브라우저 결과의 저장만 재개한다. 외부 요청 예약은 유지한다.
                if state.last_started_at is None:
                    state.last_started_at = started_at
                    state.next_due_at = (started_at + self.provider.next_fuel_interval()
                                         - FUEL_NEXT_DUE_START_SLACK)
                continue
            await self._mark_source_started(session, source)
            # 외부 요청 전에 예약을 확정한다. 재시작/취소도 provider 호출 예산을 되돌리지 않는다.
            reservation = (
                self.provider.next_fuel_interval() if source == OPINET_SOURCE
                else timedelta(seconds=(FUEL_FETCH_TIMEOUT_SECONDS if fuel_due else 0) + 2 * HIGHWAY_FETCH_TIMEOUT_SECONDS + 900)
            )
            # 완료 checkpoint를 다른 실행이 먼저 저장해도 같은 정규 예약을 보존한다.
            # in-process는 이 tick 여유를 되돌려 실제 최소 수집 간격을 지킨다.
            if source == OPINET_SOURCE and fuel_retry and state.next_due_at is not None:
                # 재시도는 원래 정기 예약(다음 tick)을 그대로 둔다. 미래 시각이므로 다른 실행은 여전히 건너뛴다.
                fuel_claim_after = fuel_state_version(state)
                continue
            state.next_due_at = serialize_utc(state.last_started_at) + reservation
            if source == OPINET_SOURCE:
                state.next_due_at -= FUEL_NEXT_DUE_START_SLACK
                fuel_claim_after = fuel_state_version(state)
        await session.commit()
        run_id = run.id

        # 이 구간에서는 DB 트랜잭션/connection/advisory lock을 유지하지 않는다.
        # 다른 프로세스는 짧은 claim transaction에서 next_due_at 예약을 보고 건너뛴다.
        highway_result: HighwayPayload | Exception | None = None
        fuel_result: OpinetBrowserSnapshot | Exception | None = None
        persisted_sources: set[str] = set()

        async def restore_unused_fuel_claim() -> None:
            # pending 확인과 실제 작성자 잠금 획득 사이의 경합은 외부 요청이 아니다.
            # 아직 우리 claim 그대로일 때만 되돌려 다른 실행의 성공·오류·예약은 보존한다.
            await self._acquire_database_lock(session, "fuel")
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

        # 고속도로 저장 단계 계측(WLH-06): 조회 시간과 소통 source의 행 분류·단계별 시간.
        highway_fetch_seconds: float | None = None
        traffic_report: TrafficStoreReport | None = None
        try:
            if highway_due:
                highway_fetch_started = time.monotonic()
                fetch_limit = asyncio.timeout(2 * HIGHWAY_FETCH_TIMEOUT_SECONDS)
                try:
                    async with fetch_limit:
                        highway_result = await self.provider.collect_highway(sources=highway_sources)
                except (KrexTimeoutError, TimeoutError) as exc:
                    # provider 전체가 먼저 실패해도 같은 재확인 절차를 쓴다. 바깥 안전 상한까지 쓴 경우는 끝낸다.
                    highway_result = exc if fetch_limit.expired() else HighwayPayload(
                        traffic=exc if TRAFFIC_SOURCE in highway_sources else None,
                        incidents=exc if INCIDENT_SOURCE in highway_sources else None,
                    )
                except Exception as exc:
                    highway_result = exc
                if isinstance(highway_result, HighwayPayload):
                    # 최초 조회가 실패해도 재조회 결과를 마지막 승인 집합과 비교한다.
                    for source in highway_sources:
                        highway_baselines[source] = await self._highway_success_count(session, source)
                    if TRAFFIC_SOURCE in highway_baselines and await self._traffic_shrink_releasable(session):
                        highway_released = frozenset({TRAFFIC_SOURCE})
                    if highway_baselines:
                        await session.commit()  # 재확인 HTTP 동안 DB 연결을 잡지 않는다.
                highway_result = await self._confirm_highway_payload(
                    highway_result, highway_sources, highway_baselines, released=highway_released,
                )
                highway_fetch_seconds = time.monotonic() - highway_fetch_started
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
                    persisted_sources.add(OPINET_SOURCE)
                    await restore_unused_fuel_claim()
                except Exception as exc:
                    fuel_result = exc
                logger.info(
                    "fuel browser collection %s run_id=%s elapsed=%.0fs timeout=%ss",
                    "busy" if fuel_checkpoint_busy else "failed" if isinstance(fuel_result, Exception) else "finished",
                    run_id, time.monotonic() - fuel_started, FUEL_FETCH_TIMEOUT_SECONDS,
                )

            if highway_due:
                for source, payload_field, store in (
                    (TRAFFIC_SOURCE, "traffic", self._store_traffic),
                    (INCIDENT_SOURCE, "incidents", self._store_incidents),
                ):
                    if source not in highway_sources:
                        continue
                    result = (highway_result if isinstance(highway_result, Exception)
                              else getattr(highway_result, payload_field, None))
                    isolation = next((entry for entry in getattr(highway_result, "isolated", ())
                                      if entry[0] == source), None)
                    store_options: dict[str, Any] = (
                        {"carry_forward_limit": isolation[2]} if isolation is not None else {}
                    )
                    report = None
                    if source == TRAFFIC_SOURCE:
                        # 최근 창의 시작은 저장 전에 한 번 정한다(창 밖 bucket 분류와 commit 뒤 재대조가 같은 경계).
                        report = TrafficStoreReport(rebuild_from=_traffic_statistics_window_start(now_utc()))
                        store_options["report"] = report
                    items = None
                    incident_evidence: dict[str, Any] | None = None
                    held_summary = None
                    try:
                        if report is not None:
                            report.begin("raw_response")
                        if source == INCIDENT_SOURCE and isinstance(highway_result, HighwayPayload):
                            incident_evidence = {
                                "envelopes": highway_result.incident_envelopes,
                                "scope_key": self._highway_scope_key(source),
                            }
                            if isinstance(result, tuple):
                                incident_evidence["item_count"] = len(result)
                            if isinstance(result, tuple) and highway_result.incident_confirmation is not None:
                                streak = await self._incident_shrink_streak(
                                    session, prior_incident_start, incident_tick, len(result),
                                    confirmed=highway_result.incident_confirmation,
                                )
                                incident_evidence.update(streak)
                                if streak["confirmations"] < INCIDENT_SHRINK_CONFIRMATIONS:
                                    held_summary = {
                                        "item_count": len(result), "baseline": highway_baselines[source],
                                        "confirmations": streak["confirmations"],
                                    }
                        items = await self._collect_highway_source(
                            session, run_id, errors, source, result,
                            incident_evidence=incident_evidence, held=held_summary is not None,
                        )
                        if held_summary is not None:
                            state = await self._get_or_create_state(session, source)
                            state.next_due_at = self._highway_next_due(state.last_started_at or started_at, scheduled_at)
                            state.updated_at = now_utc()
                        count = await store(session, run_id, items, **store_options) if items is not None else 0
                        if report is not None and items is not None:
                            # 이번 저장이 바꾼 bucket(새 관측·통계 입력값 정정)의 5분 통계는 원본과 함께 확정한다 —
                            # 성공 표시가 보이는 시점에 그 원본의 통계도 보인다. 최근 두 시간 창 전체의 재대조는
                            # commit 뒤 별도 transaction이다(WLH-06).
                            await self._rebuild_touched_traffic_buckets(session, report)
                        if report is not None:
                            report.begin("commit")
                        if items is not None:
                            # 성공 표시는 저장을 모두 끝낸 뒤 commit 직전에 한다(상태 행 잠금을 짧게 쥔다). 2026-11 운영의
                            # 상태 쓰기 lock_timeout은 0045 문장 trigger가 모든 수집기의 상태 쓰기를 한 revision 행에 줄
                            # 세운 탓이었고 0048이 상태 표에서 그 trigger를 뺐다.
                            await self._mark_source_success(
                                session, source, now_utc(), keep_success_at=source == INCIDENT_SOURCE,
                                scheduled_at=scheduled_at,
                            )
                        await session.commit()
                        if held_summary is not None:
                            incident_hold = held_summary
                            logger.warning("kept last incident set run_id=%s %s", run_id, incident_hold)
                        if report is not None:
                            report.end()
                            if items is not None:
                                report.source_committed = True
                                traffic_report = report
                                # 원천 단계 시간은 commit 직후 바로 남긴다(뒤의 재대조가 끊겨도 보이게).
                                logger.info("highway traffic source committed run_id=%s %s",
                                            run_id, report.describe(highway_fetch_seconds))
                    except asyncio.CancelledError as exc:
                        if report is not None and report.source_committed is None:
                            report.fail(exc)
                            logger.warning("highway traffic source cancelled run_id=%s failed_step=%s %s",
                                           run_id, report.failed_step, report.describe(highway_fetch_seconds))
                        raise
                    except Exception as exc:
                        if report is not None:
                            # 문장 시간 초과 등으로 rollback된 저장도 어느 단계에서 얼마를 썼는지 run 요약에 남긴다.
                            report.fail(exc)
                            traffic_report = report
                            logger.warning(
                                "highway traffic source rolled back run_id=%s reason=%s failed_step=%s %s",
                                run_id, report.failure_reason, report.failed_step,
                                report.describe(highway_fetch_seconds),
                            )
                        # 해당 소스만 되돌린다. 앞선 소스의 데이터·성공 상태는 이미 확정됐다.
                        await session.rollback()
                        await self._collect_highway_source(
                            session, run_id, errors, source, exc, incident_evidence=incident_evidence,
                        )
                        await session.commit()
                        items = None
                    persisted_sources.add(source)
                    if items is not None and report is not None and report.out_of_range and report.partition_horizon_short:
                        # 분할 유지 job 실패로 관측을 넣지 못했다. 격리와 같이 부분 성공으로 남긴다(원천 시각 오류 몇 행은 세기만).
                        errors.append(isolated_rows_message(source, len(items), report.out_of_range))
                        isolated_row_count += report.out_of_range
                    if items is not None:
                        if isolation is not None:
                            # 원천은 성공(유효 행 저장)이고 실행은 부분 성공이다. 건수만 남긴다.
                            errors.append(isolated_rows_message(*isolation))
                            isolated_row_count += isolation[2]
                        collected_source = True
                        raw_count += 1
                        if source == TRAFFIC_SOURCE:
                            traffic_count += count
                        else:
                            incident_count += count
                if traffic_report is not None and traffic_report.source_committed:
                    # 소통·돌발 원천을 모두 확정한 뒤에 한다 — 재대조가 돌발 저장을 늦추지 않는다. 원천 상태
                    # (`last_success_at`·`next_due_at`)는 이미 commit됐고 이 단계의 결과로 바꾸지 않는다.
                    traffic_report.begin("statistics")
                    refreshed, deferred_reason, window = await self._refresh_recent_traffic_statistics(
                        session, traffic_report.rebuild_from,
                    )
                    traffic_report.end()
                    if refreshed is None:
                        traffic_report.seconds.pop("statistics", None)
                    else:
                        traffic_report.statistics_refreshed = refreshed
                        traffic_report.statistics_deferred_reason = deferred_reason
                        traffic_report.statistics_result = window
                        counts = (f"inserted={window.inserted} updated={window.updated} deleted={window.deleted} "
                                  f"unchanged={window.unchanged}" if window is not None else "inserted=- updated=- "
                                  "deleted=- unchanged=-")
                        logger.info(
                            "highway traffic statistics reconcile run_id=%s refreshed=%s reason=%s %s seconds=%.3f",
                            run_id, refreshed, deferred_reason or "-", counts, traffic_report.seconds["statistics"],
                        )
                        if window is not None and window.changed >= TRAFFIC_STATISTICS_DRIFT_WARNING_ROWS:
                            # 원천 transaction이 자기 bucket을 함께 맞추므로 정상이면 0이다. 고쳤으니 실패는 아니다.
                            # 사용자에게 보이는 경고는 op(`_warn_traffic_statistics_drift`) 한 곳이 남긴다 — 이 logger는
                            # Dagster event log로 넘어가므로 여기서도 WARNING이면 같은 일이 두 번 경고된다.
                            logger.info(
                                "highway traffic statistics drift repaired run_id=%s window_from=%s inserted=%s "
                                "updated=%s deleted=%s; statistics differed from the stored observations",
                                run_id, traffic_report.rebuild_from.isoformat(), window.inserted, window.updated,
                                window.deleted,
                            )
                    # 최근 창보다 오래된 구간의 장기 어긋남 복구 한 조각(낮은 우선순위, 예산·try-lock).
                    repair = await self._repair_old_traffic_statistics(session, traffic_report, started_at)
                    if repair is not None:
                        traffic_report.repair = repair
                        # 어긋남·실패 경고는 op 한 곳에서 남긴다(위와 같은 이유). 할 일이 없던 실행은 DEBUG다.
                        logger.log(
                            logging.DEBUG if repair.status == "idle" else logging.INFO,
                            "highway traffic statistics repair run_id=%s status=%s reason=%s chunks=%s range=%s..%s "
                            "inserted=%s updated=%s deleted=%s unchanged=%s cursor=%s sweep_complete=%s "
                            "budget_exhausted=%s busy_skips=%s seconds=%.3f",
                            run_id, repair.status, repair.reason or "-", repair.chunks,
                            repair.range_start.isoformat() if repair.range_start else "-",
                            repair.range_end.isoformat() if repair.range_end else "-",
                            repair.totals.inserted, repair.totals.updated, repair.totals.deleted,
                            repair.totals.unchanged, repair.cursor.isoformat() if repair.cursor else "-",
                            repair.sweep_complete, repair.budget_exhausted, repair.busy_skips, repair.seconds,
                        )

            if fuel_due:
                store_started = time.monotonic()
                error_mark = len(errors)
                checkpoint_to_ack = None
                for attempt in range(1, FUEL_STORE_ATTEMPTS + 1):
                    try:
                        # 완료 checkpoint를 동시에 읽은 실행도 저장은 직렬화한다. 잠금
                        # 획득 뒤 최신 source 시각을 다시 읽어 오래된 재생이 최신 값을 되돌리지 않는다.
                        await self._acquire_database_lock(session, "fuel")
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
                        await self._acquire_database_lock(session, "fuel")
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
                persisted_sources.add(OPINET_SOURCE)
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
            elif raw_count == 0 and traffic_count == 0 and incident_count == 0 and fuel_station_count == 0:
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
                for source in claimed_sources:
                    if source in persisted_sources:
                        continue
                    if source == OPINET_SOURCE:
                        await self._acquire_database_lock(session, "fuel")
                        if await fuel_checkpoint_was_superseded():
                            continue
                    state = await self._get_or_create_state(session, source)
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
            "forest collection finished run_id=%s status=%s mode=%s traffic=%s incidents=%s stations=%s prices=%s errors=%s",
            run.id,
            run.status,
            self.client_mode,
            traffic_count,
            incident_count,
            fuel_station_count,
            fuel_price_count,
            len(errors),
        )
        summary = self._summary(
            run,
            client_mode=self.client_mode,
            raw_count=raw_count,
            traffic_count=traffic_count,
            incident_count=incident_count,
            fuel_station_count=fuel_station_count,
            fuel_price_count=fuel_price_count,
            errors=errors,
        )
        if incident_hold is not None:
            summary["incident_shrink_hold"] = incident_hold
            summary["raw_response_count"] += 1
            if run.status == "skipped":
                summary["skip_reason"] = "incident_shrink_hold"
        if isolated_row_count:
            summary["isolated_rows"] = isolated_row_count
        if highway_fetch_seconds is not None:
            summary["highway_fetch_seconds"] = round(highway_fetch_seconds, 3)
        if traffic_report is not None:
            summary.update(traffic_report.summary())
        if scope == "fuel":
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

    def _highway_scope_key(self, source: str) -> str:
        return highway_scope_key(self.settings, source)

    async def _traffic_shrink_releasable(self, session: AsyncSession) -> bool:
        """소통이 `TRAFFIC_SHRINK_GUARD_MAX_STALE` 넘게 성공하지 못했는가. 그러면 급감도 두 완결 응답이 같은 건수면 받는다."""
        last_success = await session.scalar(select(ForestCollectionState.last_success_at).where(
            ForestCollectionState.source == TRAFFIC_SOURCE))
        return last_success is not None and now_utc() - serialize_utc(last_success) > TRAFFIC_SHRINK_GUARD_MAX_STALE

    async def _highway_success_count(self, session: AsyncSession, source: str) -> int | None:
        if source == TRAFFIC_SOURCE:
            # 소통은 마지막으로 받아들인 current 집합의 구성원 수가 기준이다. 거부한 급감 응답이 다음 기준이 되지 않는다.
            # current가 꺼진 배포(state 없음)는 아래 원본 건수로 넘어가 최신 원본 JSON을 한 번 읽는다.
            member_count = await session.scalar(select(HighwayTrafficCurrentState.member_count).where(
                HighwayTrafficCurrentState.source == source,
                HighwayTrafficCurrentState.scope_key == self._highway_scope_key(source),
            ))
            if isinstance(member_count, int) and member_count > 0:
                return member_count
        incident = source == INCIDENT_SOURCE
        latest = select(
            RawApiResponse.id, RawApiResponse.body_text, RawApiResponse.received_at,
            RawApiResponse.request_params_json,
        ).where(
            RawApiResponse.source == source, RawApiResponse.status_code == 200,
            RawApiResponse.parse_status == "received",
        )
        if incident:
            # 보류 영수증과 같은 순서. 다른 원천이 쌓여도 source·endpoint 인덱스에서 바로 찾는다.
            latest = latest.where(RawApiResponse.endpoint == INCIDENT_ENDPOINT).order_by(RawApiResponse.received_at.desc())
        latest = latest.order_by(RawApiResponse.id.desc()).limit(INCIDENT_SHRINK_BASELINE_SAMPLES if incident else 1).subquery()
        body = latest.c.body_text
        meta = latest.c.request_params_json
        if session.bind.dialect.name == "postgresql":
            document = cast(body, JSON)
            scope = func.json_extract_path_text(document, "_collection_guard", "scope_key")
            count = func.coalesce(
                cast(func.json_extract_path_text(document, "_collection_guard", "item_count"), Integer),
                func.json_array_length(func.json_extract_path(document, "items")),
            )
            if incident:
                scope = func.coalesce(func.json_extract_path_text(cast(meta, JSON), "incident_guard", "scope_key"), scope)
                count = func.coalesce(
                    cast(func.json_extract_path_text(cast(meta, JSON), "incident_guard", "item_count"), Integer), count,
                )
        else:
            scope = func.json_extract(body, "$._collection_guard.scope_key")
            count = func.coalesce(func.json_extract(body, "$._collection_guard.item_count"),
                                  func.json_array_length(body, "$.items"))
            if incident:
                scope = func.coalesce(func.json_extract(meta, "$.incident_guard.scope_key"), scope)
                count = func.coalesce(func.json_extract(meta, "$.incident_guard.item_count"), count)
        rows = (await session.execute(select(scope, count, latest.c.received_at, meta)
                                      .select_from(latest).order_by(latest.c.received_at.desc(), latest.c.id.desc()))).all()
        if not rows:
            return None

        expected_scope = self._highway_scope_key(source)
        newest_scope, newest_count, _, _ = rows[0]
        if not incident:
            return newest_count if newest_scope == expected_scope and isinstance(newest_count, int) and newest_count >= 0 else None
        cutoff = now_utc() - INCIDENT_SHRINK_BASELINE_MAX_AGE
        counts = []
        for saved_scope, saved_count, received_at, saved_meta in rows:
            if saved_scope not in (None, expected_scope) or not isinstance(saved_count, int) or saved_count < 0:
                break
            if counts and serialize_utc(received_at) < cutoff:
                break
            counts.append(saved_count)
            # 승인된 실제 급감은 이전의 큰 집합으로부터 새 기준 구간을 시작한다.
            if (saved_meta or {}).get("incident_guard", {}).get("confirmations") == INCIDENT_SHRINK_CONFIRMATIONS:
                break
        return int(median(counts)) if counts else None

    async def _incident_shrink_streak(
        self, session: AsyncSession, prior_start: datetime | None, scheduled_at: datetime | None,
        count: int, *, confirmed: bool,
    ) -> IncidentShrinkStreak:
        """직전 시도의 보류 영수증만 이어받고 정기 tick마다 최대 한 번 센다."""
        row = (await session.execute(select(
            RawApiResponse.parse_status, RawApiResponse.received_at, RawApiResponse.request_params_json,
        ).where(
            RawApiResponse.source == INCIDENT_SOURCE, RawApiResponse.endpoint == INCIDENT_ENDPOINT,
        ).order_by(RawApiResponse.received_at.desc(), RawApiResponse.id.desc()).limit(1))).one_or_none()
        previous = {}
        if (row is not None and row.parse_status == INCIDENT_HELD and prior_start is not None
                and serialize_utc(row.received_at) >= serialize_utc(prior_start)):
            previous = (row.request_params_json or {}).get("incident_guard", {})
        last_tick = previous.get("scheduled_tick")
        previous_count = previous.get("candidate_count")
        confirmations = previous.get("confirmations", 0)
        if scheduled_at is not None:
            tick = scheduled_at.isoformat(timespec="microseconds")
            if last_tick is None or tick > last_tick:
                last_tick = tick
                if previous_count != count or not confirmed:
                    confirmations = 0
                confirmations += int(confirmed)
                previous_count = count
        return {"scheduled_tick": last_tick, "candidate_count": previous_count, "confirmations": confirmations}

    @staticmethod
    def _highway_result_suspicious(result: tuple, baseline: int | None, source: str = TRAFFIC_SOURCE) -> bool:
        if not result or baseline is None:
            return not result
        count = _highway_guard_count(source, result)
        if check_snapshot_shrink(baseline, count, min_previous=1, max_drop_ratio=HIGHWAY_MAX_DROP_RATIO).below_floor:
            return True
        return (
            source == INCIDENT_SOURCE
            and baseline - count >= INCIDENT_SHRINK_MIN_DROP_ROWS
            and check_snapshot_shrink(baseline, count, min_previous=1, max_drop_ratio=INCIDENT_MAX_DROP_RATIO).below_floor
        )

    @staticmethod
    def _transient_parse_error(result: Any) -> bool:
        """다시 조회할 만한 파싱 오류인가.

        행 단위 결정적 실패(`KrexPartialParseError`)와 모든 행의 해석 실패(SDK `failed to parse response record` — 행
        스키마가 바뀐 결정적 원인)는 아니다. 잘린 JSON·게이트웨이 본문·목록/건수 누락 같은 나머지는 한 번 다시 본다.

        형식 변경은 문장이 아니라 `code`·속성·계층으로 가른다. `code=ENVELOPE_DRIFT`(봉투 이상)는 한 번 다시 본다.
        `code=SCHEMA_DRIFT`, 그 밖의 `*SchemaDriftError`, `retryable=False`는 재호출하지 않는다(같은 응답이라 호출만 버린다).
        """
        if not isinstance(result, KrexParseError) or isinstance(result, KrexPartialParseError):
            return False
        # `code`·`retryable`은 SDK 예외의 선택 속성이다(옛 SDK에는 `retryable`이 없다). 없으면 문장 분류로 판정한다.
        code = getattr(result, "code", None)
        if code in RETRYABLE_DRIFT_CODES:
            return True
        if (code in DETERMINISTIC_PARSE_CODES or is_schema_drift_error(result)
                or getattr(result, "retryable", None) is False):
            return False
        return not str(result).startswith(DETERMINISTIC_PARSE_PREFIXES)

    @staticmethod
    def _empty_incident_set(source: str, result: Any) -> bool:
        """전국 돌발·공사 활성 집합의 0건은 상류 이상이다 — 완결 증거(total_count=0)가 있어도 성공으로 받지 않는다.

        2026-11 운영: KREX 실시간 문자정보가 `count=0`·빈 목록을 정상 응답으로 돌려준 수집이 성공으로 기록돼
        `/v1/service/exports/highway-incidents/active`가 0건 집합을 37회 냈다(직전 167~351건). 소비자(Map)는 그것을
        전량 해소로 읽는다. 한 번 다시 조회하고, 그래도 비면 실패로 남겨 마지막 성공 집합을 유지하고 export는 503이다.
        """
        return source == INCIDENT_SOURCE and isinstance(result, tuple) and not result

    async def _confirm_highway_payload(
        self, payload: HighwayPayload | Exception, sources: tuple[str, ...],
        baselines: dict[str, int | None], *, released: frozenset[str] = frozenset(),
    ) -> HighwayPayload | Exception:
        if isinstance(payload, Exception):
            return payload
        fields = {TRAFFIC_SOURCE: "traffic", INCIDENT_SOURCE: "incidents"}
        # 행 단위 계약 위반(`KrexPartialParseError`: SDK가 완결 목록을 확인한 뒤 일부 행을 거부)은 같은 응답을 다시
        # 받아도 같다 — 재호출하지 않는다. 그 밖의 `KrexParseError`(잘린 JSON·HTML 게이트웨이 본문·목록/건수 누락)는
        # 큰 응답(0405 약 8,251행)의 일시적 전송 문제일 수 있어 빈/급감 집합처럼 한 번 다시 조회한다.
        suspicious = tuple(
            source for source in sources
            if isinstance(result := getattr(payload, fields[source]), (KrexTimeoutError, TimeoutError))
            or self._transient_parse_error(result)
            or (isinstance(result, tuple) and self._highway_result_suspicious(result, baselines.get(source), source))
        )
        if not suspicious:
            return payload
        # 재확인도 provider의 source 격리·기존 상한 안에서 한 번만 한다.
        # 호출 동안 DB transaction/connection은 앞선 claim commit으로 반환돼 있다.
        try:
            # source별 timeout이 gather 결과로 돌아오게 최초조회와 같은 여유를 둔다.
            async with asyncio.timeout(2 * HIGHWAY_FETCH_TIMEOUT_SECONDS):
                retried = await self.provider.collect_highway(sources=suspicious)
        except Exception as exc:
            retried = exc
        updates: dict[str, Any] = {}
        if INCIDENT_SOURCE in suspicious and isinstance(retried, HighwayPayload):
            updates["incident_envelopes"] = payload.incident_envelopes + retried.incident_envelopes
        isolated = [entry for entry in payload.isolated if entry[0] not in suspicious]
        for source in suspicious:
            field = fields[source]
            first = getattr(payload, field)
            result = retried if isinstance(retried, Exception) else getattr(retried, field)
            if (isinstance(result, Exception) and isinstance(first, KrexParseError)
                    and not isinstance(result, KrexQuotaExceededError)):
                # 재조회도 실패하면 첫 파싱 오류를 근거로 남긴다(재조회의 시간 초과 등이 원인을 덮지 않게).
                # 쿼터 초과는 호출 유예를 걸어야 하므로 그대로 둔다.
                result = first
            if not isinstance(retried, Exception):
                # 재조회 응답에서 무효 행을 격리했으면 그 기록을 이어받는다(첫 응답의 격리 기록은 버린다).
                isolated.extend(entry for entry in retried.isolated if entry[0] == source)
            if isinstance(result, tuple):
                recovered = not self._highway_result_suspicious(result, baselines.get(source), source)
                # 빈200의 반복만으로 완결로 인정하지 않는다. 두 응답 모두 명시한 total_count를
                # 전체 페이지와 대조했고 같은 개수일 때만 정상 소멸/급감을 수용한다.
                confirmed = (isinstance(first, tuple) and not isinstance(retried, Exception)
                             and source in payload.complete_sources
                             and source in retried.complete_sources and len(first) == len(result)
                             and not self._empty_incident_set(source, result)
                             # 소통 VDS 망은 한 주기에 대부분 사라지지 않는다. KREX는 같은 1행 응답을 45분간 반복했다.
                             # 기준이 없거나(첫 실행) 소통이 6시간 넘게 실패했으면(탈출구) 두 완결 응답의 같은 건수로 받는다.
                             and (source != TRAFFIC_SOURCE or baselines.get(source) is None
                                  or (source in released and _highway_guard_count(source, first)
                                      == _highway_guard_count(source, result))))
                if self._empty_incident_set(source, result):
                    # 완결 증거가 두 번 있어도 받지 않는다. 문구를 따로 두어 빈도를 셀 수 있게 한다.
                    result = ValueError(
                        f"{source}: empty incident set after one re-fetch (complete={source in payload.complete_sources}); "
                        "keeping last successful set"
                    )
                elif source == INCIDENT_SOURCE and not recovered and not self._empty_incident_set(source, first):
                    updates["incident_confirmation"] = confirmed and {
                        _incident_identity(item) for item in first
                    } == {_incident_identity(item) for item in result}
                elif not recovered and not confirmed and source == TRAFFIC_SOURCE and baselines.get(source) is not None:
                    result = ValueError(
                        f"{source}: flow set shrank to {_highway_guard_count(source, result)} rows "
                        f"from {baselines.get(source)} after one re-fetch; "
                        "keeping last successful set"
                    )
                elif not recovered and not confirmed:
                    result = ValueError(
                        f"{source}: unconfirmed empty or reduced response; keeping last successful set"
                    )
            updates[field] = result
        return replace(payload, **updates, isolated=tuple(isolated))

    async def _collect_highway_source(
        self,
        session: AsyncSession,
        collection_run_id: int,
        errors: list[str],
        source: str,
        result: tuple | Exception | None,
        *,
        incident_evidence: dict[str, Any] | None = None,
        held: bool = False,
    ) -> tuple | None:
        endpoint = "python-krex-api:traffic.flow" if source == TRAFFIC_SOURCE else INCIDENT_ENDPOINT
        evidence = {"incident_guard": incident_evidence} if incident_evidence is not None else None
        if result is None:
            result = ValueError("고속도로 provider 결과가 없습니다")
        if isinstance(result, Exception):
            message = _safe_error(result, self.settings)
            errors.append(message)
            await self._store_error_response(
                session,
                collection_run_id=collection_run_id,
                source=source,
                endpoint=endpoint,
                message=message,
                request_params=evidence,
            )
            await self._mark_source_failure(
                session, source, message,
                delay_seconds=(self.settings.forest_quota_backoff_seconds
                               if isinstance(result, KrexQuotaExceededError) else None),
            )
            return None
        # 저장 예외는 provider 실패와 구분해 바깥의 durable 실패 처리로 전달한다.
        await self._store_raw_response(
            session, collection_run_id=collection_run_id, source=source, endpoint=endpoint,
            body={"items": [_provider_json(item) for item in result], "_collection_guard": {
                "scope_key": self._highway_scope_key(source), "item_count": _highway_guard_count(source, result),
            }},
            request_params=evidence,
            parse_status=INCIDENT_HELD if held else "received",
        )
        # 보류한 원본은 승인 집합에 반영하지 않는다. 성공 표시는 저장 직후 호출자가 한다.
        return None if held else result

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

    async def _store_traffic(
        self,
        session: AsyncSession,
        collection_run_id: int,
        items: tuple[TrafficFlow, ...],
        *,
        carry_forward_limit: int = 0,
        report: TrafficStoreReport | None = None,
    ) -> int:
        """`carry_forward_limit`은 이번 응답에서 격리한 무효 행 수다(`traffic_current` 유지 상한).

        `report`에는 행 분류(새 관측·값 정정·값이 같은 반복 관측), 통계를 다시 만들 bucket, 단계별 시간을 쌓는다.
        """
        stored = 0
        collected_at = now_utc()
        if report is None:
            report = TrafficStoreReport(rebuild_from=_traffic_statistics_window_start(collected_at))
        report.begin("history")
        seen_keys: set[tuple[str, datetime]] = set()
        #: 새로 넣었거나 값 정정한 관측. current는 관측 시각이 같아도 이 구성원을 다시 읽는다.
        changed_keys: set[tuple[str, datetime]] = set()
        # 관측 이력은 하루 범위 분할 표다(0056). 보존 정리가 지운 분할보다 오래되었거나 미리 만든 분할보다 먼 관측은 넣을 분할이
        # 없다 — 넣지 않고 세기만 한다(원본은 응답 본문에 남는다, `highway_retention.storable_range`).
        lower, upper = await storable_range(await session.connection())
        report.partition_horizon_short = upper is not None and upper < collected_at + PARTITION_HORIZON_MARGIN
        snapshot = HighwayTrafficSnapshot
        value_columns = (snapshot.route_no, snapshot.route_name, snapshot.conzone_id, snapshot.conzone_name,
                         snapshot.direction, snapshot.speed, snapshot.free_flow_speed, snapshot.congestion_level)
        for chunk in _chunked(items, TRAFFIC_SNAPSHOT_BATCH):
            batch: list[tuple[TrafficFlow, str | None, datetime, str]] = []
            for item in chunk:
                direction = _enum_value(item.direction)
                observed_at = _parse_provider_datetime(item.updated_at, self.settings.app_timezone) or collected_at
                if lower is not None and observed_at < lower:
                    report.expired += 1
                    continue
                if upper is not None and observed_at >= upper:
                    report.out_of_range += 1
                    continue
                identity_key = _traffic_identity(item, direction)
                dedupe_key = (identity_key, observed_at)
                if dedupe_key in seen_keys:
                    continue
                seen_keys.add(dedupe_key)
                batch.append((item, direction, observed_at, identity_key))
            if not batch:
                continue
            # SQLite는 저장된 UTC 시각의 tzinfo를 돌려주지 않는다. provider 입력의
            # KST 기본값과 구분해 UTC로 정규화해야 같은 관측을 새 행으로 오인하지 않는다.
            # 행은 유일 키 `(source, observed_at, identity_key)`로 찾고 고친다. 분할 부모에는 id 인덱스가 없다(0056).
            existing_by_key = {
                (row.identity_key, serialize_utc(row.observed_at)): row
                for row in await fetch_snapshots_by_key(
                    session,
                    (snapshot.identity_key, snapshot.observed_at, *value_columns),
                    source=TRAFFIC_SOURCE,
                    pairs=[(identity_key, observed_at) for _, _, observed_at, identity_key in batch],
                )
            }
            unchanged_keys: list[tuple[str, datetime]] = []
            corrections: list[dict[str, Any]] = []
            for item, direction, observed_at, identity_key in batch:
                values = {
                    "route_no": item.route_no,
                    "route_name": item.route_name,
                    "conzone_id": item.conzone_id,
                    "conzone_name": item.conzone_name,
                    "direction": direction,
                    "speed": item.speed,
                    "free_flow_speed": item.free_flow_speed,
                    "congestion_level": _enum_value(item.congestion_level),
                }
                # 항목 원본은 이 실행의 `raw_api_responses` 응답 본문(`items`)에 이미 있다. 관측 행마다 다시 두지 않는다(0055).
                existing = existing_by_key.get((identity_key, observed_at))
                if existing is not None:
                    if all(getattr(existing, name) == value for name, value in values.items()):
                        # KREX는 멈춘 구간의 같은 관측을 매 주기 그대로 돌려준다. 값이 같으면 이력 행을 전혀 쓰지 않고
                        # 세기만 한다(0058). 통계 입력도 그대로라 그 bucket은 다시 만들지 않는다. 원천이 저장하지 않는 필드만
                        # 바꾼 응답도 여기로 온다(원본은 응답 본문에 있다).
                        unchanged_keys.append((identity_key, observed_at))
                        continue
                    # KREX가 같은 관측 시각의 값을 정정했다. 행을 하나 더 만들지는 않고 값·수집 시각·실행을 정정한 것으로
                    # 바꾼다(이력 행의 `collected_at` = 처음 저장 또는 값 정정 시각). current도 이 구성원을 다시 읽는다.
                    if any(getattr(existing, name) != values[name] for name in TRAFFIC_STATISTICS_INPUT_FIELDS):
                        report.affected_buckets.add(_five_minute_bucket(observed_at))
                    changed_keys.add((identity_key, observed_at))
                    corrections.append({"key_observed_at": observed_at, "key_identity": identity_key,
                                        **{f"value_{name}": value for name, value in values.items()}})
                    report.changed += 1
                    continue
                session.add(
                    HighwayTrafficSnapshot(
                        collection_run_id=collection_run_id,
                        source=TRAFFIC_SOURCE,
                        identity_key=identity_key,
                        observed_at=observed_at,
                        collected_at=collected_at,
                        **values,
                    )
                )
                # 같은 관측 시각으로 다시 넣은 관측(보존 정리로 이력 행이 지워진 뒤 등)도 current가 다시 읽게 한다.
                changed_keys.add((identity_key, observed_at))
                report.affected_buckets.add(_five_minute_bucket(observed_at))
                stored += 1
            if corrections:
                # 값 정정은 batch당 한 executemany(Core UPDATE, 유일 키 조건)로 보낸다.
                table = snapshot.__table__
                await (await session.connection()).execute(
                    update(table)
                    .where(table.c.source == TRAFFIC_SOURCE, table.c.observed_at == bindparam("key_observed_at"),
                           table.c.identity_key == bindparam("key_identity"))
                    .values(collection_run_id=collection_run_id, collected_at=collected_at,
                            **{name.removeprefix("value_"): bindparam(name)
                               for name in corrections[0] if name.startswith("value_")}),
                    corrections,
                )
            # 값이 같은 반복 관측은 관측 이력에 쓰지 않는다(0058). 예전에는 매 주기 그 행들의 `collection_run_id`·`collected_at`을
            # 바꿨다 — 원천이 멈춘 주기마다 8천여 행 UPDATE(운영 행당 약 1.2 KB WAL, HOT 0.03%)였고 이를 읽는 곳이 없다. 이력 행의
            # `collected_at`은 그 관측을 처음 저장(또는 값 정정)한 시각, `collection_run_id`는 그 실행이다. 마지막 확인은 current
            # 집합 상태(`highway_traffic_current_states.confirmed_at`)가 가진다.
            report.unchanged += len(unchanged_keys)
            await session.flush()
            existing_by_key.clear()
        await session.flush()
        report.inserted += stored
        report.end()
        if self.settings.forest_map_current_enabled and not (report.out_of_range and report.partition_horizon_short):
            # 분할 유지 실패로 지금 관측을 넣을 분할이 곧 없어지면 이번 집합은 불완전하다 — current는 마지막 정상 집합을 그대로
            # 둔다. 분할이 충분한데 먼 미래 관측이 몇 개 오면(원천 시각 오류) 그 행만 빼고 갱신한다.
            from app.services.traffic_current import update_traffic_current

            report.begin("current_upsert")
            await update_traffic_current(
                session, source=TRAFFIC_SOURCE, scope_key=self._highway_scope_key(TRAFFIC_SOURCE),
                collection_run_id=collection_run_id, pairs=seen_keys, changed=changed_keys, confirmed_at=collected_at,
                carry_forward_limit=carry_forward_limit, carry_forward_max_age=CURRENT_CARRY_FORWARD_MAX_AGE,
            )
            report.end()
        return stored

    async def _rebuild_touched_traffic_buckets(self, session: AsyncSession, report: TrafficStoreReport) -> None:
        """원천 transaction 안: 이번 저장이 바꾼 bucket의 5분 통계만 좁게 맞춘다(WLH-06).

        대상은 새로 넣은 관측과 통계 입력값(`TRAFFIC_STATISTICS_INPUT_FIELDS`)이 바뀐 관측의 bucket이다. 값이 같은
        반복 관측(센서가 멈춘 구간이 매 주기 돌려주는 오래된 관측)은 넣지 않는다 — 예전에는 응답 전체로 과거 bucket을
        모아 매 실행 결과가 같은 재집계를 반복했다. 이 bucket은 원본과 같은 transaction에서 commit되므로, commit 뒤
        재대조가 실패하거나 프로세스가 그 사이에 끝나도 이번 원본의 통계는 이미 맞다. 이어진 bucket은 한 범위로 묶는다.
        창 재대조·장기 복구와 같은 차이 기반 재대조(`reconcile_traffic_statistics`)라 바뀌지 않은 그룹은 쓰지 않는다.

        bucket을 쓰기 전에 통계 잠금(`TRAFFIC_STATISTICS_ADVISORY_LOCK_KEY`)을 기다려 잡는다. 앞 실행의 창 재대조나 장기
        복구 구간이 아직 돌고 있으면 그 commit까지 기다리고(상한 `TRAFFIC_STATISTICS_LOCK_WAIT`), 같은 bucket의 unique
        충돌로 원천 전체가 rollback되지 않게 한다. 잠금은 이 transaction의 commit까지(성공 표시 포함) 짧게만 쥔다.
        """
        bind = session.get_bind()
        if bind.dialect.name != "postgresql":
            return
        report.begin("touched_statistics")
        buckets = sorted(report.affected_buckets)
        if buckets:
            await self._wait_for_traffic_statistics_lock(session)
        step = timedelta(minutes=5)
        ranges: list[list[datetime]] = []
        for bucket_start in buckets:
            if ranges and ranges[-1][1] == bucket_start:
                ranges[-1][1] = bucket_start + step
            else:
                ranges.append([bucket_start, bucket_start + step])
        for range_start, range_end in ranges:
            result = await self._rebuild_traffic_statistics_range(session, range_start, range_end)
            report.touched_statistics_rows += result.changed
        report.touched_buckets = len(buckets)
        report.out_of_window_buckets = sum(1 for bucket in buckets if bucket < report.rebuild_from)
        report.end()

    @staticmethod
    async def _wait_for_traffic_statistics_lock(session: AsyncSession) -> None:
        """원천 transaction이 통계 잠금을 기다려 잡는다. 이 대기만 수집 기본 `lock_timeout`보다 길게 둔다."""
        await wait_for_traffic_statistics_lock(session)

    async def _refresh_recent_traffic_statistics(
        self,
        session: AsyncSession,
        rebuild_from: datetime,
    ) -> tuple[bool | None, str | None, ReconcileResult | None]:
        """원천 commit 뒤 별도 transaction으로 최근 창의 5분 통계를 원본 정본과 차이 기반으로 재대조한다(WLH-06).

        이번 원본이 바꾼 bucket은 이미 원천 transaction에서 맞췄다(`_rebuild_touched_traffic_buckets`). 이 단계는 최근
        두 시간이 원본의 재계산과 같다는 보장을 유지하는 멱등 재대조다 — 정본에 없는 행만 넣고, 값이 다른 행만 고치고,
        정본에 없는 통계 행만 지운다. 그래서 어긋남이 없으면 0행을 바꾸고(바뀌지 않은 행은 다시 쓰지 않는다), 바꾼 행 수가
        곧 어긋남이다(경고 신호, 실패 아님). 실패(문장 시간 초과·잠금 대기 등)는 이미 확정한 원본·current·성공 상태를
        되돌리지 않고 (False, 원인 코드, None)과 한 줄 경고로 남기며, 다음 실행의 같은 단계가 그 창을 다시 맞춘다. 원천 상태
        행은 이 결과로 바꾸지 않는다. 다른 transaction이 통계 잠금을 쥐고 있으면 기다리지 않고 (False, "busy", None)으로
        미룬다. PostgreSQL이 아니면(5분 집계 표를 쓰지 않는다) (None, None, None)이다.
        """
        bind = session.get_bind()
        if bind.dialect.name != "postgresql":
            return None, None, None
        try:
            if not await try_lock_traffic_statistics(session):
                await session.rollback()
                logger.warning(
                    "highway traffic statistics reconcile deferred reason=busy rebuild_from=%s; another transaction "
                    "holds the statistics lock and the next collection reconciles the recent window",
                    rebuild_from.isoformat(),
                )
                return False, "busy", None
            # 낮은 우선순위의 독립 transaction이다. 병렬 집계를 끄고(A55 코어를 더 쓰지 않고 합 순서도 매번 같게) 맞춘다.
            await session.execute(text("SELECT set_config('max_parallel_workers_per_gather', '0', true)"))
            result = await self._rebuild_traffic_statistics_range(session, rebuild_from)
            await session.commit()
        except Exception as exc:
            await session.rollback()
            reason = _database_failure_reason(exc)
            logger.warning(
                "highway traffic statistics reconcile deferred reason=%s rebuild_from=%s cause=%s; stored traffic, "
                "its touched buckets and source state are kept and the next collection reconciles the recent window",
                reason, rebuild_from.isoformat(), _safe_error(exc, self.settings)[:300],
            )
            return False, reason, None
        return True, None, result

    @staticmethod
    async def _rebuild_traffic_statistics_range(
        session: AsyncSession,
        rebuild_from: datetime,
        rebuild_until: datetime | None = None,
    ) -> ReconcileResult:
        """`[rebuild_from, rebuild_until)`의 5분 통계를 원본 정본과 같게 맞춘다(차이 기반, `reconcile_traffic_statistics`)."""
        return await reconcile_traffic_statistics(session, rebuild_from, rebuild_until)

    async def _repair_old_traffic_statistics(
        self,
        session: AsyncSession,
        report: TrafficStoreReport,
        run_started_at: datetime,
    ) -> RepairOutcome | None:
        """최근 창보다 오래된 구간의 장기 어긋남 복구 한 조각(고속도로 실행 끝, 최근 창 재대조 뒤).

        정기 고속도로 실행은 job별 동시 실행 1(5분 실시간 수집 `realtime_collection_job`)·run group(parking) 상한 1로 직렬화되므로, 같은 실행 안의 이 조각은 다른
        통계 쓰기와 겹치지 않는다(겹치면 try-lock으로 양보). 낮은 우선순위라 최근 창 재대조가 실패·지연한 실행(DB 부하
        신호)이나 이미 오래 걸린 실행(`TRAFFIC_STATISTICS_REPAIR_SKIP_AFTER`)에서는 건너뛴다. 실패·양보는 원천·통계 결과를
        바꾸지 않고 다음 실행이 같은 구간부터 이어 한다. 지평이 0이거나 PostgreSQL이 아니면 None이다.
        """
        horizon_hours = self.settings.forest_traffic_statistics_repair_horizon_hours
        if horizon_hours <= 0 or session.get_bind().dialect.name != "postgresql":
            return None
        if report.statistics_refreshed is not True:
            return RepairOutcome(status="deferred", reason="window_deferred")
        if now_utc() - serialize_utc(run_started_at) >= TRAFFIC_STATISTICS_REPAIR_SKIP_AFTER:
            return RepairOutcome(status="deferred", reason="run_budget")
        try:
            return await repair_traffic_statistics(
                session, window_start=report.rebuild_from, horizon=timedelta(hours=horizon_hours),
            )
        except Exception as exc:  # noqa: BLE001 — 구간 밖의 예기치 못한 오류도 수집 결과를 바꾸지 않는다.
            await session.rollback()
            return RepairOutcome(status="failed", reason=_database_failure_reason(exc))

    async def _store_incidents(
        self,
        session: AsyncSession,
        collection_run_id: int,
        items: tuple[Incident, ...],
    ) -> int:
        """돌발 상황 응답을 집합 단위로 저장하고 새로 넣은 상태 이력 행 수를 돌려준다(ADR-020).

        - 사건 identity는 발생 일시·노선·방향·유형 코드다(`_incident_identity`). KREX `seriesNM`은 응답 안 순번이라 쓰지 않는다.
        - 같은 identity가 응답에 두 번 오면(운영 하루 52,351항목 중 13번 — 원천의 중복 행) 상태를 정렬해 가장 앞의 것 하나만
          본다. 응답 순서가 바뀌어도 같은 항목을 골라 두 상태를 번갈아 기록하지 않는다.
        - 사건 행(`highway_incidents`)의 최신 상태와 같으면 상태 행은 건드리지 않고 사건 행의 `last_seen_at`만 이번 수집
          시각으로 올린다(내리지는 않는다). 지도 TTL·service export 활성 집합이 이 시각으로 사건을 고른다.
        - 상태가 다르면 `observed_at = collected_at`인 새 상태 행을 넣고, 바로 앞 상태 행의 `collected_at`을 그 상태를
          마지막으로 본 시각(사건 행의 이전 `last_seen_at`)으로 확정한 뒤 사건 행이 새 상태 행을 가리키게 한다.
        - 처음 보는 identity는 상태 행과 사건 행을 함께 만든다.

        최신 상태 조회·재관측 갱신·새 행 삽입을 각각 묶음 문장 하나(identity 수가 많으면 `INCIDENT_BATCH`씩)로 보낸다.
        """
        collected_at = now_utc()
        chosen: dict[str, tuple[str, Incident]] = {}
        for item in items:
            identity_key = _incident_identity(item)
            order = repr(_incident_state(item))
            current = chosen.get(identity_key)
            if current is None or order < current[0]:
                chosen[identity_key] = (order, item)
        snapshots = HighwayIncidentSnapshot.__table__
        incidents = HighwayIncident.__table__
        stored = 0
        for chunk in _chunked(((key, item) for key, (_, item) in chosen.items()), INCIDENT_BATCH):
            identities = [identity_key for identity_key, _ in chunk]
            latest_rows = {
                row.identity_key: row
                for row in await session.execute(
                    select(incidents.c.identity_key, incidents.c.last_seen_at, *_incident_state_columns(snapshots))
                    .join(snapshots, snapshots.c.id == incidents.c.latest_snapshot_id)
                    .where(incidents.c.source == INCIDENT_SOURCE, incidents.c.identity_key.in_(identities))
                )
            }
            reconfirmed: list[str] = []
            changed: list[tuple[str, Incident, Any]] = []
            for identity_key, item in chunk:
                latest = latest_rows.get(identity_key)
                if latest is not None and _incident_state_from_row(latest) == _incident_state(item):
                    if serialize_utc(latest.last_seen_at) < collected_at:
                        reconfirmed.append(identity_key)
                    continue
                changed.append((identity_key, item, latest))
            if reconfirmed:
                await session.execute(
                    update(incidents)
                    .where(incidents.c.source == INCIDENT_SOURCE, incidents.c.identity_key.in_(reconfirmed))
                    .values(last_seen_at=collected_at),
                )
            if not changed:
                continue
            inserted = {
                row.identity_key: row.id
                for row in await session.execute(
                    core_insert(snapshots).returning(snapshots.c.id, snapshots.c.identity_key),
                    [_incident_snapshot_values(collection_run_id, identity_key, item, collected_at)
                     for identity_key, item, _ in changed],
                )
            }
            stored += len(inserted)
            superseded = [
                {"snapshot_id": latest.id, "last_seen": latest.last_seen_at}
                for _, _, latest in changed if latest is not None
            ]
            if superseded:
                # 앞 상태 행은 이제 이력이다 — 그 상태를 마지막으로 본 시각을 남긴다(보존 정리·이력 조회가 쓴다).
                await session.execute(
                    update(snapshots).where(snapshots.c.id == bindparam("snapshot_id"))
                    .values(collected_at=bindparam("last_seen")),
                    superseded,
                )
                await session.execute(
                    update(incidents)
                    .where(incidents.c.source == INCIDENT_SOURCE, incidents.c.identity_key == bindparam("key"))
                    .values(latest_snapshot_id=bindparam("snapshot"), last_seen_at=collected_at),
                    [{"key": identity_key, "snapshot": inserted[identity_key]}
                     for identity_key, _, latest in changed if latest is not None],
                )
            created = [
                {"source": INCIDENT_SOURCE, "identity_key": identity_key, "route_no": item.route_no,
                 "latest_snapshot_id": inserted[identity_key], "first_seen_at": collected_at, "last_seen_at": collected_at}
                for identity_key, item, latest in changed if latest is None
            ]
            if created:
                await session.execute(core_insert(incidents), created)
        # 이번 수집이 재관측한 사건은 모두 last_seen_at이 이 값이다. 상태의 성공 시각을 같은 값으로
        # 맞춰 service export가 "마지막 성공 수집의 활성 집합"을 정확히 고르게 한다(ADR-013).
        state = await self._get_or_create_state(session, INCIDENT_SOURCE)
        state.last_success_at = collected_at
        await session.flush()
        return stored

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
        확정돼야 읽는 쪽이 반쪽 스냅샷을 보지 않는다(0022). 문장 하나는 bind 파라미터 상한과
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
                # 실행 id로 전후 개수를 세지 않는다 — 그 조회 때문에만 있던 `collection_run_id` 인덱스를 0059에서 지웠다.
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

    async def _source_is_due(self, session: AsyncSession, source: str) -> bool:
        state = await session.scalar(select(ForestCollectionState).where(
            ForestCollectionState.source == source
        ))
        return state is None or state.next_due_at is None or now_utc() >= serialize_utc(state.next_due_at)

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
        state = await self._get_or_create_state(session, OPINET_SOURCE)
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
        state = await self._get_or_create_state(session, OPINET_SOURCE)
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
        state = await self._get_or_create_state(session, source)
        state.last_started_at = now_utc()
        state.updated_at = now_utc()
        await session.flush()

    async def _mark_source_success(
        self,
        session: AsyncSession,
        source: str,
        completed_at: datetime,
        *,
        keep_success_at: bool = False,
        scheduled_at: datetime | None = None,
    ) -> None:
        """`keep_success_at`은 저장 단계가 이미 맞춘 성공 시각(돌발: 관측 `collected_at`, ADR-013)을 보존한다."""
        state = await self._get_or_create_state(session, source)
        if not keep_success_at or state.last_success_at is None:
            state.last_success_at = completed_at
        state.next_due_at = self._highway_next_due(state.last_started_at or completed_at, scheduled_at)
        state.last_error = None
        state.updated_at = now_utc()
        await session.flush()

    async def _mark_source_failure(
        self,
        session: AsyncSession,
        source: str,
        message: str,
        *,
        delay_seconds: int | None = None,
    ) -> None:
        state = await self._get_or_create_state(session, source)
        delay = delay_seconds or self.settings.forest_collect_interval_seconds
        # 실패는 실패 시각부터 잰다(성공의 tick 기준과 다르다). 실패 뒤 다음 tick 하나를 건너뛰는 것이 결정적 오류·장애의
        # 재호출을 늦추는 자연스러운 유예다.
        state.next_due_at = now_utc() + timedelta(seconds=delay)
        state.last_error = message
        state.updated_at = now_utc()
        await session.flush()

    async def _get_or_create_state(self, session: AsyncSession, source: str) -> ForestCollectionState:
        return await get_or_create_state(session, source)

    def _highway_next_due(self, started_at: datetime, scheduled_at: datetime | None = None) -> datetime:
        """고속도로 성공 뒤 다음 예정: 정기 tick이 띄운 실행이면 tick + 주기 − 시계 여유, 아니면 시작 + 주기."""
        interval = timedelta(seconds=self.settings.forest_collect_interval_seconds)
        if scheduled_at is not None:
            return scheduled_at + interval - HIGHWAY_TICK_SLACK
        return serialize_utc(started_at) + interval

    async def next_collection_delay(self, session: AsyncSession, scope: CollectionScope) -> float:
        """고정 tick과 DB 예정 시각의 미세한 차이 때문에 한 주기를 건너뛰지 않는다."""
        interval = self.settings.forest_collect_interval_seconds
        if scope == "fuel":
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == OPINET_SOURCE))
            due = self._effective_fuel_due_at(state)
            return float(interval) if due is None else max(1.0, (due - now_utc()).total_seconds())
        sources = (TRAFFIC_SOURCE, INCIDENT_SOURCE)
        due_dates = (await session.scalars(
            select(ForestCollectionState.next_due_at).where(
                ForestCollectionState.source.in_(sources)
            )
        )).all()
        if not due_dates or any(value is None for value in due_dates):
            return float(interval)
        remaining = min((serialize_utc(value) - now_utc()).total_seconds() for value in due_dates)
        return max(1.0, remaining)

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
                "error": _public_error_marker(run.error_message),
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
                # 공항 KAC 할당량 원장과 소통 통계 장기 복구 진행 원장은 같은 표에 두지만 교통 원천이 아니다.
                for item in states if item.source not in {KAC_QUOTA_SOURCE, TRAFFIC_STATISTICS_REPAIR_STATE}
            ],
        }

    @staticmethod
    def _summary(
        run: CollectionRun,
        *,
        client_mode: str,
        raw_count: int,
        traffic_count: int,
        incident_count: int,
        fuel_station_count: int,
        fuel_price_count: int,
        errors: list[str],
    ) -> dict[str, Any]:
        return {
            "collection_run_id": run.id,
            "status": run.status,
            "client_mode": client_mode,
            "raw_response_count": raw_count,
            "traffic_snapshot_count": traffic_count,
            "incident_snapshot_count": incident_count,
            "fuel_station_count": fuel_station_count,
            "fuel_price_count": fuel_price_count,
            "errors": errors,
        }


def _incident_page_evidence(page: Any) -> dict[str, int]:
    fields = {"provider_count": "total_count", "page_no": "page_no", "num_of_rows": "num_of_rows"}
    evidence = {"parsed_rows": len(page.items)}
    for name, attr in fields.items():
        value = getattr(page, attr, None)
        if type(value) is int and 0 <= value < 2**31:
            evidence[name] = value
    return evidence


async def _collect_krex_pages(
    fetch: Callable[[int], Awaitable[Any]],
    endpoint: str,
    *,
    on_complete: Callable[[int], None] | None = None,
    on_page: Callable[[Any], None] | None = None,
) -> tuple[T, ...]:
    """페이지 전체를 읽고 provider가 보고한 total_count와 대조한다."""
    items: list[T] = []
    expected_count: int | None = None
    page_no = 1
    while True:
        page = await fetch(page_no)
        page_items = tuple(page.items)
        if on_page is not None:
            on_page(page)
        if page.total_count is not None:
            if page.total_count < 0:
                raise RuntimeError(f"{endpoint} returned an invalid total_count")
            if expected_count is None:
                expected_count = page.total_count
            elif page.total_count != expected_count:
                raise RuntimeError(f"{endpoint} changed total_count while paging")
        if page_no > 100 or len(items) + len(page_items) > 50_000:
            raise RuntimeError(f"{endpoint} exceeded bounded pagination budget")
        items.extend(page_items)
        if expected_count is not None:
            if len(items) > expected_count:
                raise RuntimeError(f"{endpoint} returned more items than total_count")
            if len(items) >= expected_count:
                break
            if not page_items:
                raise RuntimeError(
                    f"{endpoint} pagination ended early: expected {expected_count}, received {len(items)}"
                )
        else:
            page_size = page.num_of_rows or KREX_PAGE_SIZE
            if not page_items or len(page_items) < page_size:
                break
        if page_no >= KREX_MAX_PAGES:
            raise RuntimeError(f"{endpoint} exceeded the {KREX_MAX_PAGES}-page safety limit")
        page_no += 1
    if expected_count is not None and on_complete is not None:
        on_complete(expected_count)
    return tuple(items)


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


def _highway_guard_count(source: str, items: tuple) -> int:
    """소통은 current와 같은 구간·방향별로 센다. 관측 시각이 달라도 구성원은 하나다."""
    if source == TRAFFIC_SOURCE:
        return len({_traffic_identity(item, _enum_value(item.direction)) for item in items})
    return len(items)


def _traffic_identity(item: TrafficFlow, direction: str | None) -> str:
    if item.vds_id:
        return f"vds:{item.vds_id}:{direction or ''}"
    if item.conzone_id:
        return f"conzone:{item.conzone_id}:{direction or ''}"
    key = "|".join((item.route_no or "", item.route_name or "", item.conzone_name or "", direction or ""))
    return f"flow:{hashlib.sha256(key.encode('utf-8')).hexdigest()}"


def _incident_identity(item: Incident) -> str:
    """돌발 사건 identity(ADR-020). KREX 0611 응답에는 사건 ID가 없다.

    `seriesNM`(`series_no`)은 응답 안 순번이라 쓰지 않는다 — 운영 하루 재생에서 같은 `series:N`의 연속 두 행 99.8%가 서로
    다른 사건이었다. 발생 일시(`accDate`·`accHour`)·노선 번호·방향·유형 코드는 한 사건 동안 바뀌지 않고, 이틀치 응답
    52,351항목에서 한 응답 안에 겹친 것은 원천의 중복 행 13번뿐이었다. 지점명·좌표·문구·처리 상태·정체 길이는 사건
    동안 바뀌는 상태다(예: 안개 구간 `다부터널(125K)-의성(157K)` → `…-남안동(179K)`). 이 계산은 라이브러리가 해석해 준
    `Incident` 필드만 조합한다(원천 키 해석은 python-krex-api 몫, ADR-004).

    발생 일시나 노선이 없으면 옛 대체 키(발생 일시·노선·지점·문구의 sha256)를 쓴다. 0066 migration의 SQL 식과 같아야 한다.
    """
    if item.occurred_date and item.occurred_time and item.route_no:
        return (f"acc:{item.occurred_date} {item.occurred_time}|{item.route_no}|{item.direction or ''}"
                f"|{item.incident_type_code or ''}")
    key = "|".join(
        (
            item.occurred_date or "",
            item.occurred_time or "",
            item.route_no or "",
            item.point_name or "",
            item.message or "",
        )
    )
    return f"incident:{hashlib.sha256(key.encode('utf-8')).hexdigest()}"


#: 사건 상태를 이루는 상태 행 열. 응답 안 순번(`series_no`)과 원본 JSON은 상태가 아니다.
INCIDENT_STATE_FIELDS = (
    "occurred_date", "occurred_time", "incident_type", "incident_type_code", "direction", "message", "point_name",
    "route_no", "route_name", "process_status", "process_status_code", "latitude", "longitude", "congestion_length",
)


def _incident_state_columns(table: Any) -> list[Any]:
    return [table.c.id, *(table.c[name] for name in INCIDENT_STATE_FIELDS)]


def _incident_state(item: Incident) -> tuple[Any, ...]:
    return tuple(getattr(item, name) for name in INCIDENT_STATE_FIELDS)


def _incident_state_from_row(row: Any) -> tuple[Any, ...]:
    return tuple(getattr(row, name) for name in INCIDENT_STATE_FIELDS)


def _incident_snapshot_values(
    collection_run_id: int, identity_key: str, item: Incident, collected_at: datetime,
) -> dict[str, Any]:
    return {
        "collection_run_id": collection_run_id,
        "source": INCIDENT_SOURCE,
        "identity_key": identity_key,
        "observed_at": collected_at,
        "collected_at": collected_at,
        **{name: getattr(item, name) for name in INCIDENT_STATE_FIELDS},
        "series_no": item.series_no,
        "raw_item_json": _provider_json(item),
    }


def _parse_provider_datetime(value: str | None, timezone_name: str) -> datetime | None:
    if not value:
        return None
    text = str(value).strip()
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        digits = re.sub(r"\D", "", text)
        parsed = None
        for length, fmt in ((14, "%Y%m%d%H%M%S"), (12, "%Y%m%d%H%M"), (8, "%Y%m%d")):
            if len(digits) >= length:
                try:
                    parsed = datetime.strptime(digits[:length], fmt)
                    break
                except ValueError:
                    continue
        if parsed is None:
            return None
    return serialize_utc(parsed, timezone_name)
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


def _provider_json(value: Any) -> dict[str, Any]:
    if hasattr(value, "model_dump"):
        return _plain_json(value.model_dump(mode="json"))
    if isinstance(value, Mapping):
        return _plain_json(value)
    return _plain_json(vars(value))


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
    for secret in (settings.kex_ex_api_key, settings.data_go_kr_service_key):
        if secret:
            message = message.replace(secret, "<redacted>")
    return " ".join(message.split())
