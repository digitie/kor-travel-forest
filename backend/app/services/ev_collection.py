"""환경공단 충전기 원장과 최근 10분 상태 반영."""

import re
from xml.etree import ElementTree

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.time_utils import SEOUL_TZ, now_utc
from app.ev_stations import full_time
from app.mobility import lock_generation
from app.models import EvDailyBudget, MobilityRecord
from app.services.ev_values import CHARGER_KIND, CHARGER_STATUS, STATION_ID, summary, valid_stamp
from app.services.mobility_collection import coordinate, number


async def reserve(factory):
    day = now_utc().astimezone(SEOUL_TZ).date()
    async with factory.begin() as session:
        insert = pg_insert if session.bind.dialect.name == "postgresql" else sqlite_insert
        stmt = (
            insert(EvDailyBudget)
            .values(day=day, calls=1)
            .on_conflict_do_update(
                index_elements=["day"],
                set_={"calls": EvDailyBudget.calls + 1},
                where=EvDailyBudget.calls < 900,
            )
        )
        if await session.scalar(stmt.returning(EvDailyBudget.calls)) is None:
            raise RuntimeError("전기차 일일 수집 예산 소진")


async def fetch(factory, client, key, incremental):
    endpoint = "getChargerStatus" if incremental else "getChargerInfo"
    params = {"serviceKey": key, "numOfRows": 9999}
    if incremental:
        params["period"] = 10
    count = 0
    expected = None
    seen = set()
    for page in range(1, 901):
        await reserve(factory)
        response = await client.get(
            f"https://apis.data.go.kr/B552584/EvCharger/{endpoint}", params={**params, "pageNo": page}
        )
        response.raise_for_status()
        root = ElementTree.fromstring(response.content)
        if root.findtext(".//resultCode") != "00" or int(root.findtext(".//pageNo")) != page:
            raise ValueError("충전기 응답 오류")
        total = int(root.findtext(".//totalCount"))
        if expected is not None and total != expected:
            raise ValueError("충전기 응답 총건수 변경")
        expected = total
        items = root.findall(".//item")
        for item in items:
            row = {c.tag: (c.text or "").strip() for c in item}
            if not incremental:
                pair = row.get("statId"), row.get("chgerId")
                if pair in seen:
                    raise ValueError("전량 응답 충전기 중복")
                seen.add(pair)
            yield row
        count += len(items)
        if count == total:
            return
        if not items or count > total:
            break
    raise ValueError("충전기 응답 누락")


def merge_status(charger, stamp, status):
    if status and not re.fullmatch(CHARGER_STATUS, status):
        raise ValueError("충전기 상태 코드 오류")
    previous = valid_stamp(charger.get("updated"))
    if not stamp or stamp < previous:
        return False
    if stamp == previous:
        if charger["status"] == status or charger["status"] is None:
            return False
        # 같은 시각에 상태가 충돌하면 다음 관측까지 대기 대수에서 제외한다.
        status = None
    charger.update(updated=stamp, status=status)
    return True


async def stations(factory, key, incremental, at):
    indexed = {}
    async with httpx.AsyncClient(timeout=60) as client:
        async for row in fetch(factory, client, key, incremental):
            sid, cid = row["statId"], row["chgerId"]
            if not incremental and row.get("delYn") == "Y":
                continue
            if not re.fullmatch(STATION_ID, sid) or not re.fullmatch(STATION_ID, cid):
                raise ValueError("충전기 식별자 오류")
            if incremental:
                stamp = valid_stamp(row.get("statUpdDt"))
                if stamp:
                    merge_status(indexed.setdefault(sid, {}).setdefault(cid, {}), stamp, row["stat"])
                continue
            if row.get("chgerType") and not re.fullmatch(CHARGER_KIND, row["chgerType"]):
                raise ValueError("충전기 종류 코드 오류")
            station = indexed.setdefault(
                sid,
                dict(
                    provider_id=sid,
                    name=row["statNm"],
                    address=row.get("addr"),
                    latitude=coordinate(row.get("lat"), 32, 40),
                    longitude=coordinate(row.get("lng"), 124, 132),
                    operator=row.get("busiNm"),
                    hours=row.get("useTime"),
                    chargers={},
                ),
            )
            charger = station["chargers"].setdefault(
                cid,
                dict(id=cid, kind=row.get("chgerType"), kw=number(row.get("output")), status=None, updated=None),
            )
            stamp = valid_stamp(row.get("statUpdDt"))
            if merge_status(charger, stamp, row.get("stat")) and charger["status"] is not None:
                charger.update(kind=row.get("chgerType"), kw=number(row.get("output")))
    if incremental:
        return await apply_delta(factory, indexed, at)
    for station in indexed.values():
        station["chargers"] = list(station["chargers"].values())
    items = [summary(s) for s in indexed.values()]
    if items:
        items[0].update(full_collected_at=at.isoformat(), full_count=len(items))
    return items


async def apply_delta(factory, indexed, at):
    changed = 0
    async with factory.begin() as session:
        condition = MobilityRecord.dataset == "ev"
        if await lock_generation(session, "ev", at) is None:
            raise ValueError("충전기 원장 필요")
        head = await session.get(MobilityRecord, ("ev", 0), with_for_update=True)
        if "full_collected_at" not in head.payload:
            full_at = await full_time(session, head.payload, head.collected_at)
            if full_at is not None:
                head.payload = dict(head.payload, full_collected_at=full_at.isoformat())
        keys = list(indexed)
        for start in range(0, len(keys), 500):
            stmt = select(MobilityRecord).where(
                condition, MobilityRecord.match_key.in_(keys[start : start + 500])
            )
            for record in await session.scalars(stmt.with_for_update()):
                station = record.payload.copy()
                chargers = [dict(c) for c in station["chargers"]]
                for charger in chargers:
                    row = indexed[record.match_key].get(charger["id"])
                    if row and merge_status(charger, row["updated"], row["status"]):
                        changed += 1
                station["chargers"] = chargers
                record.payload = summary(station)
        head.collected_at = at
    return changed
