"""내부 교통 조회용 최소 색인과 현재 페이지의 공개 필드."""

import json
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
from zoneinfo import ZoneInfo

from kortravelcommon.feature import GeoPoint
from kortravelcommon.feature.dto.notice import normalize_notice_type
from kortravelcommon.feature.markers import AIRPORT, FUEL_STATION, HIGHWAY_INCIDENT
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


def airport(row):
    code = row.code.strip().upper()
    return dict(
        **AIRPORT.fields(code),
        iata_code=code,
        icao_code=row.icao_code,
        coord=coordinate(row),
        address={},
        name=clean(row.name_korean) or row.name_english or code,
        name_english=row.name_english,
        municipality=clean(row.municipality),
    )


def occurrence(row):
    day = (row.occurred_date or "").strip()
    clock = (row.occurred_time or "").strip()
    for fmt in ("%Y.%m.%d", "%Y-%m-%d", "%Y%m%d"):
        for time in ("%H:%M:%S", "%H:%M", "%H%M%S"):
            try:
                return datetime.strptime(f"{day} {clock}", f"{fmt} {time}").replace(
                    tzinfo=ZoneInfo("Asia/Seoul")
                )
            except ValueError:
                continue
    return None


def _incident_key(row):
    parts = (
        row.occurred_date,
        row.occurred_time,
        row.route_no,
        row.direction,
        row.point_name,
        row.incident_type_code,
    )
    key = "::".join(v.strip().lower() for v in parts if v and v.strip())
    if not key:
        raw = se._incident_raw(se._loads(row.raw_item_json)) or {}
        encoded = json.dumps(raw, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)
        key = "raw::" + sha256(encoded.encode()).hexdigest()[:32]
    return key


def incidents(rows):
    """전체 활성 집합에서 옛 키가 모호한 사건만 원장의 안정된 식별자로 구분한다."""
    keys = [_incident_key(row) for row in rows]
    counts = Counter(keys)
    for row, key in zip(rows, keys, strict=True):
        if counts[key] > 1:
            # 순번·선택 범위에 의존하지 않고 원장 식별자 자체도 응답에 내보내지 않는다.
            key = "identity::" + sha256(row.identity_key.encode()).hexdigest()
        yield incident(row, key)


def incident(row, key=None):
    if key is None:
        key = _incident_key(row)
    route = (row.route_name or row.route_no or "").strip()
    kind = (row.incident_type or "").strip()
    try:
        notice = normalize_notice_type(kind)
    except ValueError:
        notice = "traffic"
    title = (
        f"[{route or '고속도로'}] {kind or '교통정보'}"
        if route or kind
        else ((row.point_name or "").strip() or (row.message or "").strip() or "고속도로 교통정보")[:80]
    )
    return dict(
        **HIGHWAY_INCIDENT.fields(key),
        natural_key=key,
        title=clean(title),
        notice_type=notice,
        occurred_at=occurrence(row),
        message=clean(row.message),
        coord=coordinate(row),
        **{
            k: getattr(row, k)
            for k in (
                "incident_type",
                "incident_type_code",
                "process_status",
                "process_status_code",
                "route_no",
                "route_name",
                "direction",
                "point_name",
                "congestion_length",
            )
        },
    )
