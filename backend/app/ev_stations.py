"""환경공단 충전소의 게시본 조회. 공개·관리·서비스가 같은 필드만 읽는다."""

import hashlib
import re
from types import SimpleNamespace
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from pydantic import ValidationError
from sqlalchemy import func, or_, select

from app.core.problems import ProblemCode, unavailable
from app.core.time_utils import serialize_utc
from app.models import MobilityRecord as Record
from app.schemas import EvCharger, EvGeneration, EvStation, EvStationDetail, EvStationPage
from app.services.current_projection import active, fingerprint, resolve
from app.services.ev_values import STATION_ID, summary, valid_stamp
from app.services.place_map_admission import place_map_admission

EV = Record.dataset == "ev"


def inconsistent():
    return unavailable(ProblemCode.EXPORT_SOURCE_INCONSISTENT, "충전소 게시 자료를 확인할 수 없습니다.")


def station(key, payload):
    """원장 전체나 충전기 원문은 전달하지 않는다. 집계도 공개한 충전기에서 다시 계산한다."""
    try:
        if not re.fullmatch(STATION_ID, key) or payload["provider_id"] != key:
            raise inconsistent()
        chargers = []
        seen = set()
        for c in payload["chargers"]:
            cid = c["id"]
            if not re.fullmatch(STATION_ID, cid) or cid in seen:
                raise inconsistent()
            seen.add(cid)
            stamp = valid_stamp(c.get("updated"))
            status = c.get("status") if stamp else None
            chargers.append(EvCharger(
                id=cid, kind=c.get("kind") or None, kw=c.get("kw"),
                status=status or None, updated=stamp or None,
            ).model_dump())
        if not chargers:
            raise inconsistent()
        return EvStation(**summary(dict(
            station_id=key, provider_id=key, name=payload["name"],
            address=payload.get("address"), operator=payload.get("operator"), hours=payload.get("hours"),
            latitude=payload.get("latitude"), longitude=payload.get("longitude"), chargers=chargers,
        )))
    except (AttributeError, KeyError, TypeError, ValidationError):
        raise inconsistent() from None


async def station_rows(session, query, head):
    """같은 스냅샷에서 고른 충전기만 복원한다. 좌표·주소·검색어는 저장소에 보내지 않는다."""
    store = active(session)
    if not store:
        return (await session.execute(query)).all()
    fields = ("provider_id", "name", "address", "operator", "hours", "latitude", "longitude")
    slim = query.with_only_columns(
        Record.ordinal, Record.match_key, fingerprint(session, Record.payload).label("version"),
        *(Record.payload[field].label(field) for field in fields),
    )
    rows = (await session.execute(slim)).mappings().all()

    async def load(missing):
        fresh, safe = {}, {}
        for ordinal, key, payload in await session.execute(select(
            Record.ordinal, Record.match_key, Record.payload,
        ).where(EV, Record.ordinal.in_(missing))):
            try:
                # 추가 원문 필드는 버리고 검증된 공개 충전기만 압축된 배열로 저장한다.
                item = station(key, payload)
            except HTTPException:
                # 다음 페이지 확인용 한 행은 원래처럼 렌더링할 때만 오류가 된다.
                fresh[ordinal] = None
                continue
            safe[ordinal] = fresh[ordinal] = [
                [c.id, c.kind, c.kw, c.status, c.updated] for c in item.chargers
            ]
        return fresh, safe

    values = await resolve(store, "ev_stations", (
        (r["ordinal"], [head.generation, r["match_key"], r["version"]]) for r in rows
    ), load)
    result = []
    for row in rows:
        chargers = values.get(row["ordinal"])
        if chargers is None:
            return (await session.execute(query)).all()
        payload = {k: row[k] for k in fields}
        payload["chargers"] = [
            dict(id=cid, kind=kind, kw=kw, status=status, updated=updated)
            for cid, kind, kw, status, updated in chargers
        ]
        result.append(SimpleNamespace(ordinal=row["ordinal"], match_key=row["match_key"], payload=payload))
    return result


async def full_time(session, payload, at):
    """구형 증분은 0번 시각만 바꿨다. 나머지 행이 증명하는 전량 시각만 복원한다."""
    if "full_collected_at" in payload:
        try:
            value = datetime.fromisoformat(payload["full_collected_at"])
        except (TypeError, ValueError):
            return None
        if value.tzinfo is None:
            return None
    else:
        value, last = (await session.execute(
            select(func.min(Record.collected_at), func.max(Record.collected_at)).where(EV, Record.ordinal > 0)
        )).one()
        if value is None or value != last:
            return None
    value = serialize_utc(value)
    return value if value <= serialize_utc(at) else None


async def require_unique(session, keys):
    # 페이지 밖에 있는 중복도 기존 (dataset, match_key) 인덱스로 확인한다.
    if not keys:
        return
    duplicate = select(Record.match_key).where(EV, Record.match_key.in_(keys)).group_by(
        Record.match_key
    ).having(func.count() > 1).limit(1)
    if await session.scalar(duplicate) is not None:
        raise inconsistent()


async def current(session):
    at = await session.scalar(select(Record.collected_at).where(EV, Record.ordinal == 0))
    if at is None:
        if await session.scalar(select(Record.ordinal).where(EV).limit(1)) is not None:
            raise inconsistent()
        raise unavailable(ProblemCode.EXPORT_NO_HISTORY, "아직 수집된 충전소 자료가 없습니다.")
    at = serialize_utc(at)
    return EvGeneration(collected_at=at, generation=hashlib.sha256(at.isoformat().encode()).hexdigest())


async def snapshot(session, expected):
    if session.bind.dialect.name == "postgresql":
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ", "postgresql_readonly": True})
    head = await current(session)
    if expected is not None and expected != head.generation:
        raise HTTPException(409, "충전소 자료가 갱신되었습니다. 첫 페이지부터 다시 조회하세요.")
    return head


def search(query, term, *, include_hours=False):
    if "\x00" in term:
        raise HTTPException(422, "검색어를 확인하세요.")
    # 비공개 원장 열이 검색 일치 여부로 노출되지 않게 한다.
    fields = [Record.match_key, *(Record.payload[k].as_string() for k in ("name", "address", "operator"))]
    if include_hours:
        fields.append(Record.payload["hours"].as_string())
    return query.where(or_(*(value.contains(term, autoescape=True) for value in fields)))


def ev_router(get_db):
    router = APIRouter(prefix="/ev/stations")
    generation_query = Query(None, pattern=r"^[0-9a-f]{64}$")

    @router.get("", response_model=EvStationPage)
    @place_map_admission
    async def ev_stations(
        request: Request,
        q: str = Query("", max_length=100),
        limit: int = Query(100, ge=1, le=1000),
        offset: int = Query(0, ge=0, le=10000000),
        generation: str | None = generation_query,
        min_longitude: float | None = Query(None, ge=-180, le=180),
        min_latitude: float | None = Query(None, ge=-90, le=90),
        max_longitude: float | None = Query(None, ge=-180, le=180),
        max_latitude: float | None = Query(None, ge=-90, le=90),
        session=Depends(get_db),
    ):
        """이름·주소·운영사·충전소 ID 검색. 지도 범위는 네 경계를 모두 지정한다."""
        query = select(Record.match_key, Record.payload).where(EV)
        bounds = (min_longitude, min_latitude, max_longitude, max_latitude)
        if any(v is not None for v in bounds):
            if (None in bounds or min_longitude > max_longitude or min_latitude > max_latitude):
                raise HTTPException(422, "지도 범위의 네 경계와 순서를 확인하세요.")
            query = query.where(
                Record.payload["longitude"].as_float().between(max(124, min_longitude), min(132, max_longitude)),
                Record.payload["latitude"].as_float().between(max(32, min_latitude), min(40, max_latitude)),
            )
        if term := q.strip():
            query = search(query, term)
        head = await snapshot(session, generation)
        rows = await station_rows(session, query.order_by(Record.ordinal).offset(offset).limit(limit + 1), head)
        await require_unique(session, [r.match_key for r in rows[:limit]])
        return EvStationPage(**head.model_dump(), items=[station(r.match_key, r.payload) for r in rows[:limit]], has_more=len(rows) > limit)

    @router.get("/{station_id}", response_model=EvStationDetail)
    async def ev_station(
        station_id: str = Path(pattern=STATION_ID),
        generation: str | None = generation_query,
        session=Depends(get_db),
    ):
        """선택한 세대의 충전소와 소속 충전기를 함께 조회한다."""
        head = await snapshot(session, generation)
        rows = await station_rows(session, select(Record.match_key, Record.payload).where(
            EV, Record.match_key == station_id,
        ).limit(2), head)
        if not rows:
            raise HTTPException(404, "충전소가 없습니다.")
        if len(rows) != 1:
            raise inconsistent()
        return EvStationDetail(**head.model_dump(), item=station(station_id, rows[0].payload))

    return router
