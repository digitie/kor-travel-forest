"""원장이 선택한 현재 행만 읽는다. 검색 결과나 요청별 키는 만들지 않는다."""

from hashlib import sha256
from types import SimpleNamespace

from pydantic_core import from_json, to_json
from sqlalchemy import Text, cast, func, literal_column, select

from app.services.forest_valkey import MAX_ROWS


def active(session):
    store = getattr(session, "info", {}).get("forest_store")
    return store if store and store.available else None


def fingerprint(session, *columns):
    """시각이 같은 정정도 반영한다. 시험용 SQLite에는 내장 SHA 함수가 없다."""
    if session.bind.dialect.name == "postgresql":
        value = cast(func.json_build_array(*columns), Text)
        return func.encode(func.sha256(func.convert_to(value, literal_column("'UTF8'"))), "hex")
    return func.json_array(*columns)


async def resolve(store, dataset, identities, load):
    """행 키와 내용을 함께 묶는다. 미스는 현재 페이지의 기본키만 일괄 조회한다."""
    keys = {pk: store.key(dataset, to_json([pk, stamp])) for pk, stamp in identities}
    hits = await store.read(list(keys.values()))
    values = {}
    for pk, key in keys.items():
        if key in hits:
            try:
                values[pk] = from_json(hits[key])
            except ValueError:
                pass
    missing = keys.keys() - values.keys()
    if missing:
        fresh, cacheable = await load(missing)
        values.update(fresh)
        if store.available:
            await store.write({keys[pk]: to_json(value) for pk, value in cacheable.items()})
    return values


async def projected_rows(session, query, model, dataset, fields):
    """연락처·좌표·원문·날짜는 계속 SQL에서 읽는다. 게시본의 공개 문자열·불리언·정수만 공유한다."""
    store = active(session)
    if not store:
        return (await session.execute(query)).all()
    columns = [getattr(model, name) for name in fields]
    kept = [column for column in query.selected_columns if column.key not in fields]
    stamp = fingerprint(session, *columns)
    slim = query.with_only_columns(*kept, model.id.label("_pk"), stamp.label("_stamp"))
    rows = (await session.execute(slim)).mappings().all()
    if len(rows) > MAX_ROWS:
        return (await session.execute(query)).all()
    versions = {r["_pk"]: r["_stamp"] for r in rows}

    async def load(missing):
        records = await session.execute(select(model.id, stamp, *columns).where(model.id.in_(missing)))
        data = {pk: values for pk, digest, *values in records if versions[pk] == digest}
        return data, data

    values = await resolve(store, dataset, versions.items(), load)
    if len(values) != len(versions):
        # 관리자 READ COMMITTED에서 사이에 바뀐 행은 한 문장으로 다시 읽는다.
        return (await session.execute(query)).all()
    return [SimpleNamespace(**row, **dict(zip(fields, values[row["_pk"]], strict=True))) for row in rows]


FUEL_FIELDS = ("name", "brand_code", "brand_name", "is_self", "is_24h", "has_carwash", "has_maintenance", "has_cvs")


async def fuel_rows(session, query):
    from app.models import FuelStation

    return await projected_rows(session, query, FuelStation, "fuel_stations", FUEL_FIELDS)


async def ranked_rows(session, query, generation, product):
    """순위·개수·거리·실제 경계와 동률은 SQL 그대로, 공개 세대의 주유소별 표시 정보만 복원한다."""
    from app.models import FuelStatisticsPoint as Point
    from app.services.fuel_station_filters import OPINET, fixed_generation

    store = active(session)
    if not store:
        return (await session.execute(query)).mappings()
    c = query.selected_columns
    stamp = fingerprint(session, c.name, c.brand_name, c.price)
    slim = query.with_only_columns(
        *(col for col in c if col.key not in ("name", "brand_name", "price")), stamp.label("_stamp"),
    )
    rows = (await session.execute(slim)).mappings().all()
    versions = {r["station_key"]: [generation, product, r["_stamp"]] for r in rows if r["station_key"] is not None}

    async def load(missing):
        selected = select(Point.station_key, Point.name, Point.brand_name, Point.price).where(
            Point.source == OPINET, Point.generated_at == fixed_generation(generation),
            Point.product_code == product, Point.station_key.in_(missing),
        )
        values = {pk: (name, brand, float(price)) for pk, name, brand, price in await session.execute(selected)}
        return values, values

    values = await resolve(store, "fuel_points", versions.items(), load)
    if len(values) != len(versions):
        return (await session.execute(query)).mappings()
    result = []
    for row in rows:
        item = dict(row)
        item.pop("_stamp")
        if row["station_key"] is not None:
            item["name"], item["brand_name"], item["price"] = values[row["station_key"]]
        result.append(item)
    return result


async def price_version(session, at, release, proof=None):
    """가격 원장·수동 덮어쓰기의 트리거와 다음 만료 경계가 모두 증명된 경우만 쓴다."""
    from fastapi import HTTPException
    from sqlalchemy.exc import DBAPIError

    from app.services import place_map_cache

    if not active(session) or session.bind.dialect.name != "postgresql":
        return None
    if proof is None:
        try:
            async with session.begin_nested():
                proof = await place_map_cache.snapshot(session, at, release, False)
        except (HTTPException, DBAPIError):
            return None
    if proof is None:
        return None
    stamp, boundary = proof
    required = {"places.fuel_stations", "places.fuel_latest_prices", "places.fuel_refresh_prices"}
    versions = [v for v in stamp[4] if v[0] in required]
    if {v[0] for v in versions} != required:
        return None
    # 검색 조건·다른 수집 상태·엔진 참조는 포함하지 않는다.
    return sha256(to_json([*stamp[1:4], versions, boundary])).hexdigest()


async def effective_rows(session, station_ids, at, version):
    """시설 검색과 무관하게 주유소 하나의 모든 유종을 같은 시점으로 읽는다."""
    from datetime import datetime

    from app.core.time_utils import serialize_utc
    from app.services.fuel_refresh_prices import effective_fuel_prices

    store = active(session)
    if version is None or not store:
        prices = effective_fuel_prices(station_ids, at)
        return (await session.execute(select(prices).order_by(prices.c.fuel_station_id, prices.c.product_code))).all()

    async def load(missing):
        prices = effective_fuel_prices(missing, at)
        rows = await session.execute(select(prices).order_by(prices.c.fuel_station_id, prices.c.product_code))
        by_id = {pk: [] for pk in missing}
        for pk, code, value, updated, observed, collected in rows:
            by_id[pk].append([
                code, float(value) if value is not None else None,
                serialize_utc(updated).isoformat() if updated else None,
                serialize_utc(observed).isoformat(), serialize_utc(collected).isoformat(),
            ])
        return by_id, by_id

    values = await resolve(store, "fuel_effective", ((pk, version) for pk in station_ids), load)
    return [(pk, code, price, datetime.fromisoformat(updated) if updated else None,
             datetime.fromisoformat(observed), datetime.fromisoformat(collected))
            for pk in station_ids for code, price, updated, observed, collected in values[pk]]
