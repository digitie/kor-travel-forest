"""원천별 완성본만 공개한다. 외부 호출은 수집 프로세스에 한정한다."""

import hashlib
from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy import delete, false, insert, select, text, update

from app.core.export_guard import ExportDeadlineRoute
from app.core.problems import ProblemCode, unavailable
from app.core.time_utils import now_utc, serialize_utc
from app.ev_stations import search as ev_search, station as ev_station
from app.models import MobilityRecord as Record

Dataset = Literal["parking", "parking-live", "shelters", "ev", "ferry", "forecast", "specs"]


def attach(rows, extra, keys, label):
    index = {}
    for item in extra:
        key = tuple(item.get(k) for k in keys)
        if all(key):
            index[key] = None if key in index else item
    for row in rows:
        row[label] = index.get(tuple(row.get(k) for k in keys))


def match_key(name, address):
    if name and address:
        return hashlib.sha256(f"{name.strip()}\n{address.strip()}".encode()).hexdigest()


async def lock_generation(session, dataset, at):
    """게시 트랜잭션 안에서만 잠근 뒤 0번 행의 세대(수집 시작 시각)를 확인한다."""
    if session.get_bind().dialect.name == "postgresql":
        # 빈 원장에는 잠글 행이 없다. 잠금을 얻은 다음 별도 READ COMMITTED 문장으로 최신 세대를 읽는다.
        await session.execute(
            text("SELECT pg_advisory_xact_lock(hashtext('kor_travel_forest:mobility'), hashtext(:dataset))"),
            {"dataset": dataset},
        )
    else:
        # SQLite는 변경 행 없이 쓰기 트랜잭션을 먼저 시작해 판정과 교체 사이의 경합을 막는다.
        await session.execute(update(Record).where(false()).values(collected_at=at))
    current = await session.scalar(
        select(Record.collected_at).where(Record.dataset == dataset, Record.ordinal == 0)
    )
    if current is not None and serialize_utc(current) >= serialize_utc(at):
        raise ValueError("이미 같거나 더 최근 세대의 교통 자료가 있습니다.")
    return current


async def publish(session, dataset, items, at):
    if not items:
        raise ValueError("빈 수집 결과")
    await lock_generation(session, dataset, at)
    await session.execute(delete(Record).where(Record.dataset == dataset))
    for start in range(0, len(items), 500):
        batch = []
        for i, item in enumerate(items[start : start + 500], start):
            batch.append(
                dict(
                    dataset=dataset,
                    ordinal=i,
                    collected_at=at,
                    payload=item,
                    match_key=item["provider_id"]
                    if dataset == "ev"
                    else match_key(item.get("name"), item.get("address")),
                    search_text=" ".join(v for v in item.values() if isinstance(v, str)),
                )
            )
        await session.execute(insert(Record.__table__), batch)


def visible(row):
    if row.dataset == "ev":
        return ev_station(row.match_key, row.payload).model_dump(exclude={"station_id"})
    item = row.payload.copy()
    if row.dataset == "parking-live" and now_utc() - serialize_utc(row.collected_at) > timedelta(minutes=10):
        item.update(available_spaces=None, availability_collected_at=None)
    return item


def mobility_router(get_db, *, export=False):
    router = APIRouter(route_class=ExportDeadlineRoute) if export else APIRouter()

    @router.get("/mobility/{dataset}")
    async def page(
        dataset: Dataset,
        limit: int = Query(100, ge=1, le=1000),
        offset: int = Query(0, ge=0, le=10000000),
        q: str = Query("", max_length=100),
        session=Depends(get_db),
    ):
        if session.bind.dialect.name == "postgresql":
            await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        at = await session.scalar(
            select(Record.collected_at).where(Record.dataset == dataset, Record.ordinal == 0)
        )
        if at is None:
            raise unavailable(ProblemCode.EXPORT_NO_HISTORY, "아직 수집된 자료가 없습니다.")
        stmt = select(Record).where(Record.dataset == dataset)
        if dataset == "ev" and q.strip():
            stmt = ev_search(stmt, q.strip(), include_hours=True)
        elif q.strip():
            stmt = stmt.where(Record.search_text.contains(q.strip(), autoescape=True))
        rows = (await session.scalars(stmt.order_by(Record.ordinal).offset(offset).limit(limit + 1))).all()
        items = [visible(r) for r in rows[:limit]]
        if dataset == "ferry" and items:
            specs = await session.scalars(select(Record.payload).where(Record.dataset == "specs"))
            attach(items, specs, ["vessel_code"], "spec")
        return dict(items=items, collected_at=serialize_utc(at), has_more=len(rows) > limit)

    return router
