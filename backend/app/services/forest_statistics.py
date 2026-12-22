"""유가 통계(`GET /v1/forest/statistics`)의 집계.

운영 PostgreSQL에서 한 번의 캐시 미적중이 읽는 양을 조회 기간(`days`)에 비례하지 않게 한다. `collected_at`은 수집 실행마다 한
값이고(한 실행의 행은 모두 같은 시각) 유가 원본은 오피넷 저장 한 곳에서만, 성공 시각(`forest_collection_states.last_success_at` =
그 실행의 `collected_at`)과 같은 transaction에서 바뀐다. 그래서 "세대"(성공 시각 + 원본 최대 id)가 같으면 수집 시각별 부분 집계는
변하지 않는다. 세대 안에서 수집 시각마다 부분 집계(건수·합·최소·최대·최신 관측)를 한 번만 만들고, 주유소 수(`count(DISTINCT)`)는
유종·주유소별 마지막 수집 시각으로 센다(마지막 수집 시각 >= cutoff ⇔ 창 안에 가격 행이 있다). 결과는 단일 문장과 같다. 부분 집계
문장은 수집 시각 등호(최대 3개)만 써서 기간이 길어도 `ix_fuel_prices_statistics_priced` 범위 탐색에 머문다(단일 문장은 기간이 늘면
수 GB 표 전체 순차 스캔 + `count(DISTINCT)` 외부 정렬로 바뀐다).

SQLite(단위 시험)는 `array_agg`가 없어 단일 문장을 그대로 쓴다.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    FuelPriceSnapshot,
    ForestCollectionState,
)
from app.services.forest_collection import OPINET_SOURCE

logger = logging.getLogger(__name__)

#: 유가 부분 집계 한 문장이 다루는 수집 시각 수. 하루 3회 수집 기준 하루치다.
FUEL_COLLECTIONS_PER_QUERY = 3
#: observations, price_sum, minimum_price, maximum_price, latest_observed_at
FuelValues = tuple[int, Decimal, Decimal, Decimal, datetime | None]


@dataclass(slots=True)
class _FuelGeneration:
    key: tuple[Any, ...]
    #: 이 시각 이상인 모든 수집 시각의 부분 집계가 있다. None이면 아직 아무것도 없다.
    covered_from: datetime | None = None
    partials: dict[datetime, dict[str, FuelValues]] = field(default_factory=dict)
    #: 유종 → 주유소 → 가격 행의 마지막 수집 시각(덮은 범위 안).
    station_latest: dict[str, dict[int, datetime]] = field(default_factory=dict)


class ForestStatisticsPartials:
    """프로세스 안 유가 부분 집계. API는 단일 프로세스·단일 event loop다(uvicorn worker 1개). 읽기는 한 번에 하나만 돈다."""

    def __init__(self) -> None:
        self.fuel: _FuelGeneration | None = None
        self.lock = asyncio.Lock()


def _is_postgresql(session: AsyncSession) -> bool:
    return session.get_bind().dialect.name == "postgresql"


# ---------------------------------------------------------------- 교통


# ---------------------------------------------------------------- 돌발


# ---------------------------------------------------------------- 유가


def _direct_fuel_query(cutoff: datetime) -> Any:
    return (
        select(
            FuelPriceSnapshot.product_code,
            func.count(func.distinct(FuelPriceSnapshot.fuel_station_id)).label("stations"),
            func.count().label("observations"),
            func.avg(FuelPriceSnapshot.price).label("average_price"),
            func.min(FuelPriceSnapshot.price).label("minimum_price"),
            func.max(FuelPriceSnapshot.price).label("maximum_price"),
            func.max(FuelPriceSnapshot.observed_at).label("latest_observed_at"),
            func.max(FuelPriceSnapshot.collected_at).label("latest_collected_at"),
        )
        .where(FuelPriceSnapshot.collected_at >= cutoff, FuelPriceSnapshot.price.is_not(None))
        .group_by(FuelPriceSnapshot.product_code)
        .order_by(FuelPriceSnapshot.product_code)
    )


async def _fuel_generation_key(session: AsyncSession) -> tuple[Any, ...]:
    """유가 원본이 바뀌면 반드시 달라지는 값.

    저장 경로(`_store_fuel_snapshot` + `_mark_fuel_success`)는 원본과 같은 transaction에서 `last_success_at`을 그 실행의
    `collected_at`(실행마다 다르다)으로 바꾼다. 같은 snapshot의 저장 재시도는 같은 값을 다시 쓰고, 오래된 재생은
    `fuel_checkpoint_was_superseded`가 막는다. `updated_at`은 쓰지 않는다 — 수집 시작·실패·회수도 바꿔 데이터 변화 없이
    부분 집계를 버리게 된다. 상태 행 밖의 쓰기(새 행)는 최대 id가 잡는다.
    """
    last_success_at = await session.scalar(
        select(ForestCollectionState.last_success_at).where(ForestCollectionState.source == OPINET_SOURCE)
    )
    max_id = await session.scalar(select(func.max(FuelPriceSnapshot.id)))
    return (last_success_at, max_id)


_COLLECTED_AT_STEP = (
    "SELECT f.collected_at FROM fuel_price_snapshots f WHERE f.price IS NOT NULL AND f.collected_at {op} {bound}"
    "{upper} ORDER BY f.collected_at LIMIT 1"
)


async def _collected_at_values(session: AsyncSession, lower: datetime, upper: datetime | None) -> list[datetime]:
    """`[lower, upper)`의 서로 다른 수집 시각. 부분 인덱스를 한 칸씩 건너뛰어 읽는다(행 수가 아니라 수집 횟수에 비례)."""
    upper_sql = " AND f.collected_at < :upper" if upper is not None else ""
    first = _COLLECTED_AT_STEP.format(op=">=", bound=":lower", upper=upper_sql)
    step = _COLLECTED_AT_STEP.format(op=">", bound="v.collected_at", upper=upper_sql)
    statement = text(
        f"WITH RECURSIVE v(collected_at) AS (({first}) UNION ALL "
        f"SELECT ({step}) FROM v WHERE v.collected_at IS NOT NULL) "
        "SELECT collected_at FROM v WHERE collected_at IS NOT NULL"
    )
    parameters: dict[str, Any] = {"lower": lower}
    if upper is not None:
        parameters["upper"] = upper
    return list((await session.execute(statement, parameters)).scalars())


async def _load_fuel_partials(session: AsyncSession, generation: _FuelGeneration, values: Sequence[datetime]) -> None:
    table = FuelPriceSnapshot
    rows = (
        await session.execute(
            select(
                table.collected_at,
                table.product_code,
                func.count().label("observations"),
                func.sum(table.price).label("price_sum"),
                func.min(table.price).label("minimum_price"),
                func.max(table.price).label("maximum_price"),
                func.max(table.observed_at).label("latest_observed_at"),
                func.array_agg(table.fuel_station_id).label("stations"),
            )
            .where(table.price.is_not(None), table.collected_at.in_(list(values)))
            .group_by(table.collected_at, table.product_code)
        )
    ).all()
    loaded: dict[datetime, dict[str, FuelValues]] = {value: {} for value in values}
    for row in rows:
        loaded.setdefault(row.collected_at, {})[row.product_code] = (
            int(row.observations), Decimal(row.price_sum), Decimal(row.minimum_price), Decimal(row.maximum_price),
            row.latest_observed_at,
        )
        latest = generation.station_latest.setdefault(row.product_code, {})
        for station_id in row.stations:
            previous = latest.get(station_id)
            if previous is None or row.collected_at > previous:
                latest[station_id] = row.collected_at
    generation.partials.update(loaded)


def _fold_fuel(generation: _FuelGeneration, cutoff: datetime) -> list[SimpleNamespace]:
    """부분 집계를 접는다. `average_price`는 아직 (합, 건수)이고 `_numeric_averages`가 나눈다."""
    totals: dict[str, list[Any]] = {}
    for collected_at, by_product in generation.partials.items():
        if collected_at < cutoff:
            continue
        for product_code, (observations, price_sum, minimum, maximum, latest_observed) in by_product.items():
            current = totals.get(product_code)
            if current is None:
                totals[product_code] = [observations, price_sum, minimum, maximum, latest_observed, collected_at]
                continue
            current[0] += observations
            current[1] += price_sum
            current[2] = min(current[2], minimum)
            current[3] = max(current[3], maximum)
            if latest_observed is not None and (current[4] is None or latest_observed > current[4]):
                current[4] = latest_observed
            current[5] = max(current[5], collected_at)
    rows = []
    for product_code in sorted(totals):
        observations, price_sum, minimum, maximum, latest_observed, latest_collected = totals[product_code]
        stations = sum(1 for value in generation.station_latest.get(product_code, {}).values() if value >= cutoff)
        rows.append(SimpleNamespace(
            product_code=product_code,
            stations=stations,
            observations=observations,
            average_price=(price_sum, observations),
            minimum_price=minimum,
            maximum_price=maximum,
            latest_observed_at=latest_observed,
            latest_collected_at=latest_collected,
        ))
    return rows


async def fuel_price_statistics_rows(
    session: AsyncSession,
    partials: ForestStatisticsPartials | None,
    *,
    cutoff: datetime,
) -> list[Any]:
    if partials is None or not _is_postgresql(session):
        return list((await session.execute(_direct_fuel_query(cutoff))).all())
    rows = await _fuel_rows_chunked(session, partials, cutoff)
    if rows is not None:
        return await _numeric_averages(session, rows)
    # 연달아 commit과 겹치면 한 문장(한 snapshot)으로 직접 계산한다.
    return list((await session.execute(_direct_fuel_query(cutoff))).all())


async def _numeric_averages(session: AsyncSession, rows: list[SimpleNamespace]) -> list[SimpleNamespace]:
    """옛 `avg(price)`(PostgreSQL `numeric_avg` = 합 / 건수의 `numeric` 나눗셈)와 같은 자리·반올림으로 나눈다."""
    if not rows:
        return rows
    quotients = list((await session.execute(
        text("SELECT CAST(s AS numeric) / CAST(n AS numeric) FROM unnest(CAST(:sums AS numeric[]), "
             "CAST(:counts AS bigint[])) WITH ORDINALITY AS t(s, n, i) ORDER BY i"),
        {"sums": [row.average_price[0] for row in rows], "counts": [row.average_price[1] for row in rows]},
    )).scalars())
    for row, quotient in zip(rows, quotients, strict=True):
        row.average_price = quotient
    return rows


async def _fuel_rows_chunked(
    session: AsyncSession, partials: ForestStatisticsPartials, cutoff: datetime,
) -> list[SimpleNamespace] | None:
    """유가 부분 집계를 한 묶음(수집 시각 ≤3개)씩 잠금 안에서 읽는다.

    묶음마다 세대 키를 다시 읽는다. 앞 묶음을 읽는 사이 commit이 있었으면 다음 회차의 키 확인이 세대를 바꿔 다시
    읽는다(마지막 회차는 키를 읽은 뒤 빈 수집 시각이 없을 때만 접는다). 잠금을 묶음마다 놓아 긴 기간의 적재 중에도
    짧은 요청이 끼어들어 자기 수집 시각만 읽는다. 세대가 연달아 바뀌면(수집 commit 경합) None — 호출자가 직접 계산한다.
    """
    resets = 0
    started = time.monotonic()
    loaded = 0
    while True:
        async with partials.lock:
            key = await _fuel_generation_key(session)
            generation = partials.fuel
            if generation is None or generation.key != key:
                if generation is not None and loaded:
                    resets += 1
                    if resets > 2:
                        return None
                generation = partials.fuel = _FuelGeneration(key=key)
            if generation.covered_from is not None and cutoff >= generation.covered_from:
                rows = _fold_fuel(generation, cutoff)
                break
            # 시한 초과로 끊긴 앞 요청·다른 요청이 이미 읽은 수집 시각은 건너뛴다(같은 세대 안에서는 값이 같다).
            values = [value for value in await _collected_at_values(session, cutoff, generation.covered_from)
                      if value not in generation.partials]
            if not values:
                generation.covered_from = cutoff
                rows = _fold_fuel(generation, cutoff)
                break
            # 최근 수집 시각부터 읽어 짧은 기간의 요청이 먼저 쓸 수 있게 한다.
            chunk = sorted(values, reverse=True)[:FUEL_COLLECTIONS_PER_QUERY]
            await _load_fuel_partials(session, generation, chunk)
            loaded += len(chunk)
    if loaded:
        logger.info("forest statistics fuel load collections=%d seconds=%.2f", loaded, time.monotonic() - started)
    return rows
