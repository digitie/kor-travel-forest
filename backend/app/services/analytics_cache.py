from __future__ import annotations

import hashlib
import json
import logging
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from typing import Any, NamedTuple

from sqlalchemy import BigInteger, Date, Integer, Text, case, cast, extract, func, literal, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.config import Settings
from app.core.time_utils import ensure_tz, now_utc, serialize_utc
from app.models import Airport, AnalyticsCache, ParkingLot, ParkingSnapshot
from app.services import analytics_rollup
from app.services.analytics import (
    SpecialDayHourAggregate,
    build_threshold_insights,
    build_time_series,
    build_weekday_hour_patterns,
    detect_threshold_events,
)

METRIC_TIMESERIES = "timeseries"
METRIC_WEEKDAY_HOUR = "weekday_hour"
METRIC_THRESHOLD_EVENTS = "threshold_events"
METRIC_THRESHOLD_INSIGHTS = "threshold_insights"

DEFAULT_TIMESERIES_DAYS = 7
DEFAULT_TIMESERIES_INTERVAL_MINUTES = 10
DEFAULT_TIMESERIES_FUTURE_HOURS = 0
DEFAULT_WEEKDAY_HOUR_DAYS = 14
DEFAULT_THRESHOLD_EVENTS_DAYS = 14
DEFAULT_THRESHOLD_EVENTS_LIMIT = 20
DEFAULT_THRESHOLD_INSIGHTS_DAYS = 21
DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES = 10
logger = logging.getLogger(__name__)
# 5분 수집 두 주기를 넘긴 파생 결과는 원본으로 다시 계산한다.
MAX_ANALYTICS_CACHE_AGE = timedelta(minutes=10)
#: 대시보드 묶음은 엄격한 재사용 조건(생성 10분 이내·그 뒤 같은 범위 새 적재 없음)을 못 채워도 직전 사전집계를 낸다 —
#: 수집 직후 갱신 전에 요청이 원본 계산(운영 ICN 25~30초, 같은 프로세스의 다른 공항 요청까지 막음)으로 떨어지지 않게 한다.
#: 공항 수집은 행을 넣을 때 `collected_at`을 찍고 실행 끝(보통 4~9분, 상한 `JOB_MAX_RUNTIME_SECONDS` 30분)에 commit하고,
#: 그 직후 같은 job이 기본 범위 사전집계를 다시 만든다(운영 ARM 약 5분, 2026-11-23 보고).
#: - 사전집계 뒤의 새 적재가 모두 `DASHBOARD_REFRESH_GRACE` 안이면 갱신 대기로 본다(수집 상한 30분 + 갱신 시간을 덮는다).
#:   그보다 오래된 새 적재가 있으면 갱신이 실패·중단된 것이라 원본에서 계산한다.
#: - 새 적재가 없으면(원천 장애로 적재 0건 등) 사전집계가 그대로 맞으므로 `DASHBOARD_STALE_CACHE_MAX_AGE`까지 낸다
#:   (기간 경계·시계열 미래 구간이 생성 시각 기준이라 상한을 둔다).
DASHBOARD_REFRESH_GRACE = timedelta(minutes=40)
DASHBOARD_STALE_CACHE_MAX_AGE = timedelta(hours=2)
#: 사전집계에 아직 반영되지 않은 가장 오래된 적재가 이보다 오래되면 갱신이 밀린 것으로 보고 경보한다
#: (ANALYTICS-REFRESH-ALERT-20261124). 정상 경로는 공항 job이 수집 commit 직후 갱신하므로 갱신이 끝나면 미반영 적재가 없다.
#: `DASHBOARD_REFRESH_GRACE`(40분)에 닿기 전에 알리려는 값이다(run 길이에 따라 갱신 1~4회 연속 실패에서 넘는다).
ANALYTICS_REFRESH_WARN_AFTER = timedelta(minutes=15)
#: 경보 상태(`AnalyticsRefreshHealth.status`).
ANALYTICS_REFRESH_ALERT_STATUSES = frozenset({"delayed", "stale", "missing"})


def _ranked_snapshot_values(conditions: list[Any], *, with_references: bool = False):
    query = select(
        ParkingSnapshot.id,
        ParkingSnapshot.airport_id,
        ParkingSnapshot.parking_lot_id,
        ParkingSnapshot.observed_at,
        ParkingSnapshot.occupied_spaces,
        ParkingSnapshot.total_spaces,
        ParkingSnapshot.available_spaces,
        func.row_number().over(
            partition_by=(ParkingSnapshot.parking_lot_id, ParkingSnapshot.observed_at),
            order_by=(
                case((func.substr(ParkingSnapshot.source, 1, 10) == "migration_", 1), else_=0),
                ParkingSnapshot.collected_at.desc(),
                ParkingSnapshot.id.desc(),
            ),
        ).label("rank"),
    ).select_from(ParkingSnapshot)
    if with_references:
        # 기존 joined loader처럼 유효한 기준정보와 결합한 뒤 중복을 제거한다.
        query = query.add_columns(
            ParkingLot.name.label("parking_lot_name"),
            Airport.code.label("airport_code"),
            Airport.name_ko.label("airport_name"),
        ).join(ParkingLot, ParkingLot.id == ParkingSnapshot.parking_lot_id).join(
            Airport, Airport.id == ParkingSnapshot.airport_id,
        )
    return query.where(*conditions).subquery()


class CompactSnapshot(NamedTuple):
    """분석 계산에 필요한 관측 값만 담는 읽기 전용 행.

    행마다 `Row._mapping`·`SimpleNamespace(**...)`를 만들면 공항 21일치(수만 행)에서
    그 변환이 분석 계산보다 비쌌다. 위치 기반 생성으로 같은 속성 이름·값을 유지한다.
    """

    id: int
    airport_id: int
    parking_lot_id: int
    observed_at: datetime
    occupied_spaces: int
    total_spaces: int
    available_spaces: int


async def load_compact_analytics_snapshots(
    session: AsyncSession, conditions: list[Any],
) -> list[CompactSnapshot]:
    """원본 JSON·ORM 객체 없이 동일 소스 우선순위의 계산용 값만 읽는다."""
    ranked = _ranked_snapshot_values(conditions)
    rows = (await session.execute(select(
        ranked.c.id, ranked.c.airport_id, ranked.c.parking_lot_id, ranked.c.observed_at,
        ranked.c.occupied_spaces, ranked.c.total_spaces, ranked.c.available_spaces,
    ).where(ranked.c.rank == 1).order_by(
        ranked.c.observed_at, ranked.c.parking_lot_id, ranked.c.id,
    ))).all()
    make = CompactSnapshot._make
    return [make(row) for row in rows]


async def aggregate_special_day_hours(
    session: AsyncSession, conditions: list[Any], tz_name: str,
) -> dict[tuple[date, int], SpecialDayHourAggregate]:
    """특수일 패턴의 시각별 표본을 PostgreSQL에서 요약한다.

    `special_day_hour_aggregates`와 같은 순서로 계산한다: 같은 소스 우선순위 중복 제거 →
    같은 관측 시각의 주차장 합계 → 현지 날짜·시별 개수/합/최소/최대. 원본 관측 수만큼의 행을
    API로 옮기지 않고 날짜×24행 이하만 받는다.
    """
    ranked = _ranked_snapshot_values(conditions)
    totals = select(
        ranked.c.observed_at,
        func.sum(ranked.c.available_spaces).label("total"),
    ).where(ranked.c.rank == 1).group_by(ranked.c.observed_at).subquery()
    # timestamptz를 설정 시간대의 현지 시각으로 바꾼다(`AT TIME ZONE`). 날짜·시는 안쪽에서
    # 한 번만 계산하고 바깥은 그 열로 묶는다.
    local_observed_at = func.timezone(cast(literal(tz_name), Text), totals.c.observed_at)
    local = select(
        cast(local_observed_at, Date).label("local_date"),
        cast(extract("hour", local_observed_at), Integer).label("local_hour"),
        totals.c.total,
    ).subquery()
    rows = (await session.execute(select(
        local.c.local_date, local.c.local_hour,
        func.count().label("observations"),
        cast(func.sum(local.c.total), BigInteger).label("total"),
        cast(func.min(local.c.total), BigInteger).label("minimum"),
        cast(func.max(local.c.total), BigInteger).label("maximum"),
    ).group_by(local.c.local_date, local.c.local_hour))).all()
    return {
        (row.local_date, row.local_hour): SpecialDayHourAggregate(
            int(row.observations), int(row.total), int(row.minimum), int(row.maximum),
        )
        for row in rows
    }


async def load_compact_analytics_rows(
    session: AsyncSession, conditions: list[Any],
) -> list[tuple[ParkingSnapshot, ParkingLot, Airport]]:
    ranked = _ranked_snapshot_values(conditions, with_references=True)
    rows = (await session.execute(select(
        ranked.c.id, ranked.c.airport_id, ranked.c.parking_lot_id, ranked.c.observed_at,
        ranked.c.occupied_spaces, ranked.c.total_spaces, ranked.c.available_spaces,
        ranked.c.parking_lot_name, ranked.c.airport_code, ranked.c.airport_name,
    ).where(ranked.c.rank == 1).order_by(
        ranked.c.observed_at, ranked.c.parking_lot_id, ranked.c.id,
    ))).all()
    return compact_rows_with_references(
        (CompactSnapshot._make(row[:7]), row[7], row[8], row[9]) for row in rows
    )


def compact_rows_with_references(
    values: Iterable[tuple[CompactSnapshot, str, str, str]],
) -> list[tuple[CompactSnapshot, SimpleNamespace, SimpleNamespace]]:
    """(관측, 주차장 이름, 공항 코드, 공항 이름)을 임계치 계산의 (관측, 주차장, 공항) 행으로 바꾼다.

    같은 주차장·공항은 같은 참조 객체를 공유한다(계산은 속성만 읽는다).
    """
    lots: dict[tuple[int, str], SimpleNamespace] = {}
    airports: dict[tuple[str, str], SimpleNamespace] = {}
    result = []
    for snapshot, lot_name, airport_code, airport_name in values:
        lot = lots.get((snapshot.parking_lot_id, lot_name))
        if lot is None:
            lot = lots[(snapshot.parking_lot_id, lot_name)] = SimpleNamespace(id=snapshot.parking_lot_id, name=lot_name)
        airport = airports.get((airport_code, airport_name))
        if airport is None:
            airport = airports[(airport_code, airport_name)] = SimpleNamespace(code=airport_code, name_ko=airport_name)
        result.append((snapshot, lot, airport))
    return result


def build_analytics_scope_key(airport_code: str | None, parking_lot_id: int | None) -> str:
    airport_part = (airport_code or "*").upper()
    lot_part = str(parking_lot_id) if parking_lot_id is not None else "*"
    return f"{airport_part}:{lot_part}"


def serialize_json_payload(value: Any) -> Any:
    if isinstance(value, datetime):
        return serialize_utc(value).isoformat()
    if isinstance(value, list):
        return [serialize_json_payload(item) for item in value]
    if isinstance(value, dict):
        return {key: serialize_json_payload(item) for key, item in value.items()}
    return value


async def load_cached_analytics(
    session: AsyncSession,
    *,
    metric: str,
    airport_code: str | None,
    parking_lot_id: int | None,
    days: int = 0,
    interval_minutes: int = 0,
    limit: int = 0,
    future_hours: int = 0,
    refresh_grace: bool = False,
    served: set[str] | None = None,
    generated: list[datetime] | None = None,
) -> Any | None:
    """재사용 조건을 채운 캐시 payload.

    `refresh_grace`면 엄격한 조건을 못 채울 때도 갱신 대기 중인 직전 사전집계를 낸다(`DASHBOARD_REFRESH_GRACE`).
    `served`를 주면 유예로 낸 경우 `"grace"`를 넣는다(운영 측정용 경로 표시).
    `generated`를 주면 낸 사전집계의 생성 시각을 덧붙인다(화면의 "기준 시각").

    저장한 payload에는 생성 시각이 없다 — 시계열·인사이트 응답의 `generated_at`은 행을 쓴 시각(`updated_at`)으로 채운다. 7일 시계열 행은
    항목도 저장하지 않아 그 시점의 10분 칸 표에서 만든다(`analytics_rollup.load_timeseries_items`). 고른 행과 칸 표 읽기 사이에 갱신이
    commit되면 행을 다시 고른다.
    """
    for _attempt in range(3):
        cached, grace = await _select_cached_row(
            session, metric=metric, airport_code=airport_code, parking_lot_id=parking_lot_id, days=days,
            interval_minutes=interval_minutes, limit=limit, future_hours=future_hours, refresh_grace=refresh_grace,
        )
        if cached is None:
            return None
        retry: list[bool] = []
        payload = await cached_payload(session, cached, retry=retry)
        if payload is None:
            if retry:
                continue  # 고른 행과 칸 표 읽기 사이에 갱신이 commit됐다.
            return None
        if grace and served is not None:
            served.add("grace")
        if generated is not None:
            generated.append(serialize_utc(cached.generated_at))
        return payload
    return None


async def cached_payload(session: AsyncSession, cached: AnalyticsCache, *, retry: list[bool] | None = None) -> Any | None:
    """사전집계 행이 응답으로 내는 payload. 칸 표가 그 행을 쓴 시점과 달라 시계열을 만들 수 없으면 None(그 사이 갱신이 commit된
    경우면 `retry`에 True를 넣는다).

    기준 시각은 행의 `updated_at`(갱신이 그 행을 쓴 생성 시각 — 예전 payload에 넣던 `generated_at`과 같은 값)이다. 갱신은
    `generated_at`·`updated_at`을 늘 같은 값으로 쓴다. 재사용·유예 판정은 `generated_at`으로 한다.
    """
    payload = cached.payload_json
    if cached.metric not in (METRIC_TIMESERIES, METRIC_THRESHOLD_INSIGHTS) or not isinstance(payload, dict):
        return payload
    written_at = serialize_utc(cached.updated_at)
    payload = {"generated_at": serialize_json_payload(written_at),
               **{key: value for key, value in payload.items() if key != "generated_at"}}
    if cached.metric == METRIC_TIMESERIES and "items" not in payload:
        items, newer_sync = await analytics_rollup.load_timeseries_items(
            session, airport_code=cached.airport_code, parking_lot_id=cached.parking_lot_id,
            generated_at=written_at, days=cached.days,
        )
        if items is None:
            if newer_sync and retry is not None:
                retry.append(True)
            return None
        # 시각은 UTC aware datetime 그대로 둔다(문자열로 바꿨다가 응답 모델이 다시 파싱하지 않게). 응답 JSON은 저장 payload와 같다.
        payload["items"] = items
    return payload


async def _select_cached_row(
    session: AsyncSession,
    *,
    metric: str,
    airport_code: str | None,
    parking_lot_id: int | None,
    days: int,
    interval_minutes: int,
    limit: int,
    future_hours: int,
    refresh_grace: bool,
) -> tuple[AnalyticsCache | None, bool]:
    checked_at = now_utc()
    newer_snapshots = select(1).select_from(ParkingSnapshot).where(
        ParkingSnapshot.collected_at > AnalyticsCache.generated_at,
    )
    if airport_code:
        newer_snapshots = newer_snapshots.where(ParkingSnapshot.airport_id == (
            select(Airport.id).where(Airport.code == airport_code.upper()).scalar_subquery()
        ))
    if parking_lot_id is not None:
        newer_snapshots = newer_snapshots.where(ParkingSnapshot.parking_lot_id == parking_lot_id)
    cached = await session.scalar(
        select(AnalyticsCache).where(
            AnalyticsCache.metric == metric,
            AnalyticsCache.scope_key == build_analytics_scope_key(airport_code, parking_lot_id),
            AnalyticsCache.days == days,
            AnalyticsCache.interval_minutes == interval_minutes,
            AnalyticsCache.limit == limit,
            AnalyticsCache.future_hours == future_hours,
            AnalyticsCache.generated_at >= checked_at - MAX_ANALYTICS_CACHE_AGE,
            AnalyticsCache.generated_at <= checked_at,
            # observed_at이 더 오래된 지연 관측도 새 적재면 무효화한다.
            ~newer_snapshots.correlate(AnalyticsCache).exists(),
        ).execution_options(populate_existing=True)
    )
    if cached is not None or not refresh_grace:
        return cached, False
    # 갱신 유예보다 오래된 새 적재가 있으면 갱신이 실패·중단된 것이다 — 직전 사전집계를 내지 않는다.
    overdue_snapshots = newer_snapshots.where(ParkingSnapshot.collected_at <= checked_at - DASHBOARD_REFRESH_GRACE)
    cached = await session.scalar(
        select(AnalyticsCache).where(
            AnalyticsCache.metric == metric,
            AnalyticsCache.scope_key == build_analytics_scope_key(airport_code, parking_lot_id),
            AnalyticsCache.days == days,
            AnalyticsCache.interval_minutes == interval_minutes,
            AnalyticsCache.limit == limit,
            AnalyticsCache.future_hours == future_hours,
            AnalyticsCache.generated_at >= checked_at - DASHBOARD_STALE_CACHE_MAX_AGE,
            AnalyticsCache.generated_at <= checked_at,
            ~overdue_snapshots.correlate(AnalyticsCache).exists(),
        ).execution_options(populate_existing=True)
    )
    return cached, cached is not None


async def snapshot_source_fingerprint(session: AsyncSession) -> tuple[int, ...]:
    """원본 관측 테이블의 commit 순서 지문(보이는 최대 id).

    수집기는 `collected_at`을 행 삽입 시각으로 찍고 실행 끝에 commit한다. 그 사이에 계산한 결과는
    `collected_at > 생성 시각` 검사로 무효화되지 않는다. 관측은 삽입 전용이고 수집기는 advisory lease로
    하나만 돌므로, commit 전 행의 id는 계산 때 보이던 최대 id보다 크고 commit 뒤 최대 id가 바뀐다.
    PostgreSQL 누적 통계(n_tup_ins)는 반영이 지연될 수 있어 쓰지 않는다.
    """
    return (int(await session.scalar(select(func.max(ParkingSnapshot.id))) or 0),)


async def analytics_generation_is_fresh(
    session: AsyncSession,
    *,
    airport_code: str | None,
    parking_lot_id: int | None,
    generated_at: datetime,
) -> bool:
    """`load_cached_analytics`와 같은 재사용 조건을 프로세스 안 계산 결과에 적용한다.

    생성(원본 첫 조회 전 시각) 뒤 10분 안이고, 그 뒤에 적재된 같은 범위 관측이 없어야 한다.
    """
    checked_at = now_utc()
    if not checked_at - MAX_ANALYTICS_CACHE_AGE <= generated_at <= checked_at:
        return False
    newer_snapshots = select(ParkingSnapshot.id).where(ParkingSnapshot.collected_at > generated_at)
    if airport_code:
        newer_snapshots = newer_snapshots.where(ParkingSnapshot.airport_id == (
            select(Airport.id).where(Airport.code == airport_code.upper()).scalar_subquery()
        ))
    if parking_lot_id is not None:
        newer_snapshots = newer_snapshots.where(ParkingSnapshot.parking_lot_id == parking_lot_id)
    return not await session.scalar(select(newer_snapshots.exists()))


def payload_digest(serialized_payload: Any) -> str:
    """정렬한 JSON 표현의 SHA-256. 같은 payload면 저장소(JSONB·SQLite JSON)와 무관하게 같은 값이다."""
    text_value = json.dumps(serialized_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text_value.encode("utf-8")).hexdigest()


async def store_cached_analytics(
    session: AsyncSession,
    *,
    metric: str,
    airport_code: str,
    parking_lot_id: int | None,
    days: int = 0,
    interval_minutes: int = 0,
    limit: int = 0,
    future_hours: int = 0,
    source_observed_at: datetime | None,
    payload: Any,
    generated_at: datetime | None = None,
    cache_rows: dict[tuple, AnalyticsCache] | None = None,
) -> None:
    """사전집계 한 행을 쓴다. payload가 직전과 같으면(digest 비교) 본문은 다시 쓰지 않고 생성 시각만 바꾼다."""
    generated_at = generated_at or now_utc()
    scope_key = build_analytics_scope_key(airport_code, parking_lot_id)
    identity = (metric, scope_key, days, interval_minutes, limit, future_hours)
    cached = cache_rows.get(identity) if cache_rows is not None else await session.scalar(
        select(AnalyticsCache).options(defer(AnalyticsCache.payload_json)).where(
            AnalyticsCache.metric == metric,
            AnalyticsCache.scope_key == scope_key,
            AnalyticsCache.days == days,
            AnalyticsCache.interval_minutes == interval_minutes,
            AnalyticsCache.limit == limit,
            AnalyticsCache.future_hours == future_hours,
        )
    )
    serialized_payload = serialize_json_payload(payload)
    digest = payload_digest(serialized_payload)
    if cached is None:
        cached = AnalyticsCache(
            metric=metric,
            scope_key=scope_key,
            airport_code=airport_code,
            parking_lot_id=parking_lot_id,
            days=days,
            interval_minutes=interval_minutes,
            limit=limit,
            future_hours=future_hours,
            generated_at=generated_at,
            source_observed_at=source_observed_at,
            payload_json=serialized_payload,
            payload_digest=digest,
            updated_at=generated_at,
        )
        session.add(cached)
        if cache_rows is not None:
            cache_rows[identity] = cached
        return

    cached.airport_code = airport_code
    cached.parking_lot_id = parking_lot_id
    cached.generated_at = generated_at
    cached.source_observed_at = source_observed_at
    if cached.payload_digest != digest:
        cached.payload_json = serialized_payload
        cached.payload_digest = digest
    cached.updated_at = generated_at


@dataclass(frozen=True, slots=True)
class AnalyticsRefreshHealth:
    """기본 범위 사전집계(대시보드 묶음)의 갱신 상태. DB 상태만으로 판정해 어느 프로세스에서 봐도 같다.

    - `ok`: 미반영 적재가 없거나 `ANALYTICS_REFRESH_WARN_AFTER` 안이다.
    - `delayed`: 미반영 적재가 경보 기준을 넘었다(갱신 실패·lock 경합 건너뜀이 이어짐). 대시보드는 아직 직전 사전집계를 낸다.
      미반영 적재의 `collected_at`은 수집 run 초반에 찍히므로, 느린 run(10분 이상)에서는 갱신 한 번 실패로도, 빠른 run(4~5분)에서는
      3~4번 연속 실패에서 이 상태가 된다.
    - `stale`: 대시보드가 이미 원본 계산(운영 ICN 25~30초)으로 떨어진 상태 — 미반영 적재가 `DASHBOARD_REFRESH_GRACE`를 넘었거나,
      사전집계 자체가 `DASHBOARD_STALE_CACHE_MAX_AGE`보다 오래됐다(새 적재가 없어도 공항 job은 정상 tick마다 갱신하므로 갱신이 멈춘 것이다).
    - `missing`: 관측은 있는데 기본 사전집계가 없고, 가장 오래된 관측이 경보 기준을 넘었다.
    - `empty`: 관측이 아직 없다.
    """

    status: str
    checked_at: datetime
    generated_at: datetime | None
    pending_since: datetime | None

    @property
    def alerting(self) -> bool:
        return self.status in ANALYTICS_REFRESH_ALERT_STATUSES

    @property
    def pending_seconds(self) -> int | None:
        if self.pending_since is None:
            return None
        return max(0, int((self.checked_at - self.pending_since).total_seconds()))

    @property
    def generated_age_seconds(self) -> int | None:
        if self.generated_at is None:
            return None
        return max(0, int((self.checked_at - self.generated_at).total_seconds()))

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "checked_at": self.checked_at.isoformat(),
            "generated_at": self.generated_at.isoformat() if self.generated_at else None,
            "pending_since": self.pending_since.isoformat() if self.pending_since else None,
            "pending_seconds": self.pending_seconds,
            "generated_age_seconds": self.generated_age_seconds,
        }


async def analytics_refresh_health(
    session: AsyncSession, settings: Settings, *, now: datetime | None = None,
) -> AnalyticsRefreshHealth:
    """공항 기본 시계열 사전집계 중 가장 오래된 생성 시각과, 그 뒤 적재된 가장 오래된 관측의 수집 시각으로 판정한다.

    대시보드 유예(`load_cached_analytics(refresh_grace=True)`)와 같은 술어(`collected_at > generated_at`)를 쓴다.
    """
    checked_at = serialize_utc(now or now_utc())
    if not await session.scalar(select(select(ParkingSnapshot.id).exists())):
        return AnalyticsRefreshHealth("empty", checked_at, None, None)
    # 갱신은 Airport 행이 있는 공항만 만든다. 설정에만 있는 코드의 옛 사전집계가 최솟값을 붙잡지 않게 실제 공항으로 좁힌다.
    codes = (await session.scalars(select(Airport.code).where(
        Airport.code.in_(settings.supported_airport_codes)))).all()
    scope_keys = [build_analytics_scope_key(code, None) for code in codes]
    generated_at = await session.scalar(select(func.min(AnalyticsCache.generated_at)).where(
        AnalyticsCache.metric == METRIC_TIMESERIES,
        AnalyticsCache.scope_key.in_(scope_keys),
        AnalyticsCache.days == DEFAULT_TIMESERIES_DAYS,
        AnalyticsCache.interval_minutes == DEFAULT_TIMESERIES_INTERVAL_MINUTES,
        AnalyticsCache.future_hours == DEFAULT_TIMESERIES_FUTURE_HOURS,
    ))
    if generated_at is None:
        # 첫 갱신이 아직 안 끝났을 수 있다(배포·초기 적재 직후). 가장 오래된 관측이 경보 기준을 넘겨야 `missing`이다.
        oldest = await session.scalar(select(func.min(ParkingSnapshot.collected_at)))
        pending = serialize_utc(oldest) if oldest is not None else None
        status = "missing" if pending is None or checked_at - pending >= ANALYTICS_REFRESH_WARN_AFTER else "ok"
        return AnalyticsRefreshHealth(status, checked_at, None, pending)
    generated_at = serialize_utc(generated_at)
    pending = await session.scalar(
        select(func.min(ParkingSnapshot.collected_at)).where(ParkingSnapshot.collected_at > generated_at)
    )
    pending_since = serialize_utc(pending) if pending is not None else None
    if checked_at - generated_at > DASHBOARD_STALE_CACHE_MAX_AGE:
        status = "stale"
    elif pending_since is None:
        status = "ok"
    elif checked_at - pending_since >= DASHBOARD_REFRESH_GRACE:
        status = "stale"
    elif checked_at - pending_since >= ANALYTICS_REFRESH_WARN_AFTER:
        status = "delayed"
    else:
        status = "ok"
    return AnalyticsRefreshHealth(status, checked_at, generated_at, pending_since)


async def refresh_default_analytics_cache(
    session: AsyncSession,
    settings: Settings,
    airport_codes: Iterable[str] | None = None,
    *,
    outcome: dict[str, Any] | None = None,
) -> int:
    """기본 범위 사전집계를 다시 만든다. `outcome`을 주면 lock 경합으로 건너뛴 사실을 `skipped`에 남긴다.

    원본 관측은 바뀐 범위만 누적 집계(`analytics_rollup`)에 반영하고, payload는 그 누적 집계에서 만든다. 시간대 오프셋이
    정시 단위가 아니면(누적 집계의 UTC 격자를 못 쓴다) 예전처럼 공항별 원본 21일로 계산한다.
    """
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        # CollectionService의 기존 전용 session lease와 같은 key다. 원본의 지연 commit과
        # 다른 refresh가 조회 중간에 끼지 않게 하며, 경합 시 직접 조회 fallback을 유지한다.
        acquired = await session.scalar(text(
            "SELECT pg_try_advisory_xact_lock(hashtext('kor_travel_forest:airport_collection'))"
        ))
        if not acquired:
            # 대시보드 갱신 유예(`DASHBOARD_REFRESH_GRACE`)가 이 갱신에 기댄다. 건너뛴 사실을 남긴다.
            logger.warning("default analytics cache refresh skipped: airport collection lock is busy")
            if outcome is not None:
                outcome["skipped"] = "lock_busy"
            return 0
    generated_at = now_utc()
    codes = [code.upper() for code in (airport_codes or settings.supported_airport_codes)]
    airports = (
        await session.execute(
            select(Airport)
            .where(Airport.code.in_(codes))
            .order_by(Airport.code)
        )
    ).scalars().all()

    use_rollup = analytics_rollup.rollup_supported(
        settings.app_timezone, generated_at - analytics_rollup.ROLLUP_RETENTION, generated_at + timedelta(days=1),
    )
    fallback = None if use_rollup else "timezone_unsupported"
    if use_rollup:
        try:
            sync = await _sync_rollups(session, generated_at)
        except analytics_rollup.RollupUntrusted as exc:
            fallback = "trigger_untrusted"
            logger.warning("parking analytics rollup untrusted, falling back to source recompute: %s", exc)
        except Exception as exc:  # noqa: BLE001 — 누적 집계 실패로 사전집계를 낡게 두지 않는다.
            # 예: 배포 뒤 첫 전체 재구성이 운영 문장 상한(60초)에 걸림. 표지는 savepoint와 함께 되돌아가 다음 갱신이 다시 한다.
            fallback = "sync_failed"
            logger.warning("parking analytics rollup sync failed, falling back to source recompute: %s",
                           type(exc).__name__, exc_info=True)
        else:
            if outcome is not None:
                outcome["rollup"] = sync.as_dict()
    if fallback is not None:
        use_rollup = False
        if outcome is not None:
            outcome["rollup_fallback"] = fallback
        postgres = session.bind is not None and session.bind.dialect.name == "postgresql"
        if fallback != "sync_failed" or not postgres:
            # 누적 집계를 못 쓰는 동안 표지가 끝없이 쌓이지 않게 하고, 다시 쓸 때는 처음부터 만든다. SQLite는 savepoint 없이
            # 실패해 꺼낸 표지가 되돌아가지 않으므로 같은 처리를 한다.
            await analytics_rollup.reset_rollup_markers(session)
    lots = await _load_analytics_lots(session)
    # 네 metric × 공항/주차장 scope의 반복 조회를 합친다. payload 본문은 읽지 않는다 — 같은 결과의 재기록은
    # `payload_digest`로 건너뛴다.
    cached_rows = (await session.scalars(select(AnalyticsCache).options(defer(AnalyticsCache.payload_json)).where(
        AnalyticsCache.airport_code.in_([airport.code for airport in airports]),
    ))).all()
    cache_rows = {(row.metric, row.scope_key, row.days, row.interval_minutes, row.limit, row.future_hours): row
                  for row in cached_rows}
    refreshed = 0
    for airport in airports:
        lot_ids = sorted(lot.id for lot in lots.values() if lot.airport_id == airport.id and lot.is_active)
        if use_rollup:
            parts = await analytics_rollup.build_airport_parts(
                session, airport=airport, scope_lot_ids=lot_ids, lots=lots, now=generated_at,
                tz_name=settings.app_timezone, weekday_days=DEFAULT_WEEKDAY_HOUR_DAYS, events_days=DEFAULT_THRESHOLD_EVENTS_DAYS,
                events_limit=DEFAULT_THRESHOLD_EVENTS_LIMIT, insights_days=DEFAULT_THRESHOLD_INSIGHTS_DAYS,
            )
            for parking_lot_id in [None, *lot_ids]:
                refreshed += await _store_scope_payloads(
                    session, airport, parking_lot_id,
                    timeseries=None,
                    weekday_hour=parts.weekday_hour[parking_lot_id],
                    threshold_events=parts.threshold_events[parking_lot_id],
                    threshold_insights=parts.threshold_insights[parking_lot_id],
                    generated_at=generated_at, cache_rows=cache_rows,
                )
            continue
        snapshots = await _load_snapshots(
            session, airport.id, None, DEFAULT_THRESHOLD_INSIGHTS_DAYS,
            buffer_minutes=DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
        )
        by_lot = defaultdict(list)
        for snapshot in snapshots:
            by_lot[snapshot.parking_lot_id].append(snapshot)
        for parking_lot_id in [None, *lot_ids]:
            refreshed += await _refresh_scope_from_snapshots(
                session, settings, airport, parking_lot_id,
                snapshots if parking_lot_id is None else by_lot[parking_lot_id], lots,
                generated_at=generated_at, cache_rows=cache_rows,
            )
    return refreshed


async def _sync_rollups(session: AsyncSession, generated_at: datetime) -> analytics_rollup.RollupSyncResult:
    """PostgreSQL에서는 savepoint 안에서 누적 집계를 맞춘다 — 실패하면 그 쓰기와 꺼낸 표지만 되돌리고 갱신은 원본 계산으로 이어 간다."""
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        async with session.begin_nested():
            return await analytics_rollup.sync_parking_analytics_rollups(session, now=generated_at)
    return await analytics_rollup.sync_parking_analytics_rollups(session, now=generated_at)


async def _refresh_scope_from_snapshots(
    session: AsyncSession,
    settings: Settings,
    airport: Airport,
    parking_lot_id: int | None,
    snapshots: list[ParkingSnapshot],
    lots: dict[int, ParkingLot],
    *,
    generated_at: datetime,
    cache_rows: dict[tuple, AnalyticsCache] | None = None,
) -> int:
    """원본 관측으로 네 metric을 전부 계산한다(누적 집계를 못 쓰는 시간대의 대체 경로이자 결과 동등성의 기준)."""
    time_series_snapshots = _snapshots_in_window(
        snapshots, DEFAULT_TIMESERIES_DAYS,
        buffer_minutes=DEFAULT_TIMESERIES_INTERVAL_MINUTES,
    )
    threshold_rows = [
        (snapshot, lots[snapshot.parking_lot_id], airport)
        for snapshot in _snapshots_in_window(snapshots, DEFAULT_THRESHOLD_EVENTS_DAYS)
        if snapshot.parking_lot_id in lots
    ]
    threshold_points = build_time_series(
        _snapshots_in_window(
            snapshots, DEFAULT_THRESHOLD_INSIGHTS_DAYS,
            buffer_minutes=DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
        ),
        days=DEFAULT_THRESHOLD_INSIGHTS_DAYS,
        interval_minutes=DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
        tz_name=settings.app_timezone,
    )
    return await _store_scope_payloads(
        session, airport, parking_lot_id,
        timeseries=build_time_series(
            time_series_snapshots,
            days=DEFAULT_TIMESERIES_DAYS,
            interval_minutes=DEFAULT_TIMESERIES_INTERVAL_MINUTES,
            future_hours=DEFAULT_TIMESERIES_FUTURE_HOURS,
            tz_name=settings.app_timezone,
        ),
        weekday_hour=build_weekday_hour_patterns(
            _snapshots_in_window(snapshots, DEFAULT_WEEKDAY_HOUR_DAYS), tz_name=settings.app_timezone,
        ),
        threshold_events=detect_threshold_events(threshold_rows, limit=DEFAULT_THRESHOLD_EVENTS_LIMIT),
        threshold_insights=build_threshold_insights(threshold_points, tz_name=settings.app_timezone),
        generated_at=generated_at, cache_rows=cache_rows,
    )


async def _store_scope_payloads(
    session: AsyncSession,
    airport: Airport,
    parking_lot_id: int | None,
    *,
    timeseries: list[dict[str, Any]] | None,
    weekday_hour: list[dict[str, Any]],
    threshold_events: list[dict[str, Any]],
    threshold_insights: dict[str, Any],
    generated_at: datetime,
    cache_rows: dict[tuple, AnalyticsCache] | None,
) -> int:
    """네 metric 행을 쓴다. payload에는 생성 시각을 넣지 않는다(읽을 때 행을 쓴 시각 `updated_at`으로 채운다 — 같은 결과면 본문 재기록을 건너뛴다).

    `timeseries`가 None이면(누적 집계 경로) 시계열 행은 범위 정보만 두고 읽는 쪽이 10분 칸 표에서 항목을 만든다.
    """
    source_observed_at = await _load_latest_observed_at(session, airport.id, parking_lot_id)
    common = dict(airport_code=airport.code, parking_lot_id=parking_lot_id, source_observed_at=source_observed_at,
                  generated_at=generated_at, cache_rows=cache_rows)
    await store_cached_analytics(
        session,
        metric=METRIC_TIMESERIES,
        days=DEFAULT_TIMESERIES_DAYS,
        interval_minutes=DEFAULT_TIMESERIES_INTERVAL_MINUTES,
        future_hours=DEFAULT_TIMESERIES_FUTURE_HOURS,
        payload={
            "airport_code": airport.code,
            "parking_lot_id": parking_lot_id,
            "days": DEFAULT_TIMESERIES_DAYS,
            "interval_minutes": DEFAULT_TIMESERIES_INTERVAL_MINUTES,
            "future_hours": DEFAULT_TIMESERIES_FUTURE_HOURS,
            **({"items": timeseries} if timeseries is not None else {}),
        },
        **common,
    )
    await store_cached_analytics(
        session, metric=METRIC_WEEKDAY_HOUR, days=DEFAULT_WEEKDAY_HOUR_DAYS, payload=weekday_hour, **common,
    )
    await store_cached_analytics(
        session,
        metric=METRIC_THRESHOLD_EVENTS,
        days=DEFAULT_THRESHOLD_EVENTS_DAYS,
        limit=DEFAULT_THRESHOLD_EVENTS_LIMIT,
        payload=[{**event, "crossed_at": serialize_utc(event["crossed_at"])} for event in threshold_events],
        **common,
    )
    await store_cached_analytics(
        session,
        metric=METRIC_THRESHOLD_INSIGHTS,
        days=DEFAULT_THRESHOLD_INSIGHTS_DAYS,
        interval_minutes=DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
        payload={
            "airport_code": airport.code,
            "parking_lot_id": parking_lot_id,
            "days": DEFAULT_THRESHOLD_INSIGHTS_DAYS,
            "interval_minutes": DEFAULT_THRESHOLD_INSIGHTS_INTERVAL_MINUTES,
            "weekday_items": threshold_insights["weekday_items"],
            "history_items": threshold_insights["history_items"],
        },
        **common,
    )
    return 4


async def _load_latest_observed_at(
    session: AsyncSession,
    airport_id: int,
    parking_lot_id: int | None,
) -> datetime | None:
    query = select(func.max(ParkingSnapshot.observed_at)).where(ParkingSnapshot.airport_id == airport_id)
    if parking_lot_id is not None:
        query = query.where(ParkingSnapshot.parking_lot_id == parking_lot_id)
    return await session.scalar(query)


async def _load_snapshots(
    session: AsyncSession,
    airport_id: int,
    parking_lot_id: int | None,
    days: int,
    buffer_minutes: int = 0,
) -> list[ParkingSnapshot]:
    cutoff = now_utc() - timedelta(days=days, minutes=buffer_minutes)
    conditions = [ParkingSnapshot.airport_id == airport_id, ParkingSnapshot.observed_at >= cutoff]
    if parking_lot_id is not None:
        conditions.append(ParkingSnapshot.parking_lot_id == parking_lot_id)
    return await load_compact_analytics_snapshots(session, conditions)


def _snapshots_in_window(
    snapshots: list[ParkingSnapshot], days: int, buffer_minutes: int = 0,
) -> list[ParkingSnapshot]:
    cutoff = now_utc() - timedelta(days=days, minutes=buffer_minutes)
    return [snapshot for snapshot in snapshots if ensure_tz(snapshot.observed_at, "UTC") >= cutoff]


async def _load_analytics_lots(session: AsyncSession) -> dict[int, ParkingLot]:
    rows = (await session.execute(select(
        ParkingLot.id, ParkingLot.airport_id, ParkingLot.name, ParkingLot.is_active,
    ))).all()
    return {row.id: SimpleNamespace(**row._mapping) for row in rows}
