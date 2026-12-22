"""내부 현재 상태 조회용 최소 색인과 현재 페이지의 공개 필드."""

import unicodedata
from collections import defaultdict

from kortravelcommon.feature import GeoPoint
from kortravelcommon.feature.markers import FUEL_STATION
from sqlalchemy import select

from app import service_exports as se
from app.core.time_utils import serialize_utc
from app.services.current_projection import fuel_rows
from app.services.fuel_search import PRODUCT_NAMES

PRODUCTS = {
    "B027": "gasoline",
    "D047": "diesel",
    "B034": "premium_gasoline",
    "C004": "kerosene",
    "K015": "lpg",
}


def clean(value):
    return " ".join(unicodedata.normalize("NFKC", value or "").split()) or None


def coordinate(row):
    if row.longitude is None or row.latitude is None:
        return None
    try:
        p = GeoPoint(lon=row.longitude, lat=row.latitude)
    except (ValueError, TypeError):
        return None
    if p.in_bounds(west=120, south=30, east=135, north=45):
        return {"lon": p.lon, "lat": p.lat}
    return None


def station(row):
    key = row.source_station_id.strip()
    return dict(
        **FUEL_STATION.fields(key),
        name=clean(row.name) or row.name,
        natural_key=key,
        coord=coordinate(row),
        _id=row.id,
    )


def phone(value):
    text = (value or "").strip()
    digits = "".join(c for c in text if c.isdigit())
    prefix = 2 if digits.startswith("02") else 3
    if 7 <= len(digits) - prefix <= 8:
        return f"{digits[:prefix]}-{digits[prefix:-4]}-{digits[-4:]}"
    return text or None


def price(row):
    code = row.product_code.strip()
    return dict(
        product_code=code,
        product_key=PRODUCTS.get(code, code.lower()),
        product_name=PRODUCT_NAMES.get(code),
        price=row.price,
        provider_updated_at=serialize_utc(row.provider_updated_at) if row.provider_updated_at else None,
        collected_at=serialize_utc(row.collected_at),
    )


async def hydrate(session, selected):
    if not selected:
        return []
    ids = [item["_id"] for item in selected]
    rows = await fuel_rows(session, select(*se._FUEL_STATION_COLUMNS[:-1]).where(se.FuelStation.id.in_(ids)))
    stations = {r.id: r for r in rows}
    p = se.FuelLatestPrice
    prices = defaultdict(list)
    for row in await session.execute(
        select(*se._FUEL_PRICE_COLUMNS)
        .where(p.fuel_station_id.in_(ids))
        .order_by(p.fuel_station_id, p.product_code)
    ):
        prices[row.fuel_station_id].append(price(row))
    result = []
    for item in selected:
        row = stations[item.pop("_id")]
        group = prices[row.id]
        item.update(
            address={"road": clean(row.address)},
            phone=phone(row.phone),
            brand_code=row.brand_code,
            brand_name=row.brand_name,
            is_self=row.is_self,
            is_24h=row.is_24h,
            has_carwash=row.has_carwash,
            has_maintenance=row.has_maintenance,
            has_cvs=row.has_cvs,
            prices=group,
            source_last_seen_at=serialize_utc(row.last_seen_at),
            lpg_available=next((v["price"] is not None for v in group if v["product_code"] == "K015"), None),
        )
        result.append(item)
    return result
