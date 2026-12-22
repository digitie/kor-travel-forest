"""호출자의 같은 읽기 스냅샷에서 휴게소·도로공사 유가·먹거리를 조립한다."""

import asyncio
import re
from collections import Counter
from datetime import datetime

from kortravelcommon.feature.markers import REST_AREA, REST_AREA_FUEL_PRICE
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import service_exports as exports
from app import forest_dto as dto
from app import forest_rest_links as links
from app.core.time_utils import now_utc
from app.models import (
    RestAreaCode,
    RestAreaFoodMenu,
    RestAreaFuelPrice,
    RestAreaMenuPick,
    RestAreaReference,
)
from app.schemas import ExportRestArea, ExportRestAreaFood, ExportRestAreaFuelPrice
from app.services.rest_area_collection import (
    REST_AREA_FOOD_SOURCE,
    REST_AREA_FUEL_SOURCE,
    REST_AREA_SOURCE,
    rest_area_identity,
)
from app.services.rest_area_menu_store import MenuCandidate, opposite_codes
from app.forest_records import clean, coordinate, phone

_MIN_RATE = 0.5


async def _foods(session, collection) -> list[ExportRestAreaFood]:
    # 코드와 메뉴는 동시 갱신하므로 기준정보와 달리 마지막 성공분만 허용한다.
    since = collection.last_success_at
    if since is None:
        return []
    query = (
        select(*exports._REST_AREA_CODE_COLUMNS, RestAreaMenuPick.menus.label("picks"))
        .outerjoin(
            RestAreaMenuPick,
            (RestAreaMenuPick.std_rest_code == RestAreaCode.std_rest_code)
            & RestAreaMenuPick.completed_month.is_not(None),
        )
        .where(
            RestAreaCode.source == REST_AREA_FOOD_SOURCE,
            RestAreaCode.last_seen_at >= since,
        )
        .order_by(RestAreaCode.id)
    )
    codes = await exports.projected_rows(
        session,
        query,
        RestAreaCode,
        "rest_area_food",
        ("name", "facility_class", "direction", "route_name"),
    )
    if not codes:
        return []
    opposite = opposite_codes(
        MenuCandidate(row.std_rest_code, row.name, row.route_name, row.direction, ())
        for row in codes
        if row.facility_class in (None, "rest_area")
    )
    query = (
        select(*exports._REST_AREA_MENU_COLUMNS)
        .where(
            RestAreaFoodMenu.source == REST_AREA_FOOD_SOURCE,
            RestAreaFoodMenu.std_rest_code.in_([row.std_rest_code for row in codes]),
            RestAreaFoodMenu.last_seen_at >= since,
        )
        .order_by(
            RestAreaFoodMenu.std_rest_code,
            func.length(RestAreaFoodMenu.seq),
            RestAreaFoodMenu.seq,
        )
    )
    menus = await exports.projected_rows(
        session,
        query,
        RestAreaFoodMenu,
        "rest_area_menus",
        (
            "food_name",
            "price",
            "is_best",
            "is_premium",
            "is_recommended",
            "season",
            "app_listed",
        ),
    )
    return exports._rest_area_food_page(collection, codes, False, menus, opposite).items


async def build_rest(session: AsyncSession, stations: list[dict]) -> dict:
    """신선도와 트랜잭션은 호출자가 관리한다. 실패한 조회를 빈 결과로 바꾸지 않는다."""
    areas = await exports._state(session, REST_AREA_SOURCE)
    prices = await exports._state(session, REST_AREA_FUEL_SOURCE)
    food = await exports._state(session, REST_AREA_FOOD_SOURCE)
    query = (
        select(*exports._REST_AREA_COLUMNS)
        .where(RestAreaReference.source == REST_AREA_SOURCE)
        .order_by(RestAreaReference.id)
    )
    rows = await exports.projected_rows(
        session,
        exports._current_set(query, RestAreaReference.last_seen_at, areas),
        RestAreaReference,
        "rest_areas",
        (
            "name",
            "route_name",
            "direction",
            "has_gas_station",
            "has_lpg_station",
            "has_ev_charger",
        ),
    )
    query = (
        select(*exports._REST_AREA_FUEL_COLUMNS)
        .where(RestAreaFuelPrice.source == REST_AREA_FUEL_SOURCE)
        .order_by(RestAreaFuelPrice.id)
    )
    fuel = await exports.projected_rows(
        session,
        exports._current_set(query, RestAreaFuelPrice.last_seen_at, prices),
        RestAreaFuelPrice,
        "rest_area_fuel_prices",
        (
            "service_area_name",
            "route_name",
            "direction",
            "oil_company",
            "has_lpg",
            "gasoline_price",
            "diesel_price",
            "lpg_price",
        ),
    )
    collection = exports._reference_collection(REST_AREA_FOOD_SOURCE, food)
    return await asyncio.to_thread(
        _assemble,
        exports._rest_area_page(
            exports._reference_collection(REST_AREA_SOURCE, areas), rows, False, ()
        ).items,
        exports._rest_area_fuel_page(
            exports._reference_collection(REST_AREA_FUEL_SOURCE, prices), fuel, False
        ).items,
        await _foods(session, collection),
        stations,
        collection.last_success_at,
    )


def _display(name):
    name = clean(name) or name
    if "휴게소" in name:
        return name
    match = re.fullmatch(r"([^()]+)\(([^()]+)\)", name)
    if not match:
        return f"{name}휴게소"
    base, dest = (part.strip() for part in match.groups())
    return f"{base}휴게소({dest.removesuffix('방향')}방향)"


def _price(row: ExportRestAreaFuelPrice):
    key = row.service_area_code.strip()
    if not key:
        raise ValueError("휴게소 유가 코드 누락")
    return dto.RestAreaFuelPriceState(
        feature_id=REST_AREA_FUEL_PRICE.feature_id(key),
        service_area_code=key,
        service_area_name=clean(row.service_area_name) or row.service_area_name,
        std_rest_code=(row.service_area_code2 or "").strip() or None,
        route_code=(row.route_code or "").strip() or None,
        route_name=row.route_name,
        direction=row.direction,
        oil_company=row.oil_company,
        phone=phone(row.phone_number),
        address=clean(row.address),
        gasoline_price=row.gasoline_price,
        diesel_price=row.diesel_price,
        lpg_price=row.lpg_price,
        observed_at=row.observed_at,
    )


def _identity(areas):
    # 3일 창 안에서 이름만 있던 행은 새 키에 양보한다. 동명 다노선의 옛 ID는 연결하지 않는다.
    legacy = {}
    for row in areas:
        if row.natural_key != rest_area_identity(
            row.name, row.route_name, row.direction
        ):
            raise ValueError("휴게소 자연키 불일치")
        legacy[row.natural_key] = rest_area_identity(row.name, None, None)
    owners = Counter(old for key, old in legacy.items() if old != key)
    counts = Counter(row.natural_key for row in areas)
    kept = {
        row.natural_key: row
        for row in areas
        if counts[row.natural_key] == 1 and row.natural_key not in owners
    }
    aliases = {
        REST_AREA.feature_id(legacy[key]): REST_AREA.feature_id(key)
        for key in kept
        if key != legacy[key] and owners[legacy[key]] == 1
    }
    return kept, aliases


def _join(prices, fuel_links):
    if not prices:
        return None
    linked = {code for link in fuel_links.values() for code in link.station_codes}
    candidates = {
        code for link in fuel_links.values() for code in link.candidates
    } - linked
    matched = sum(p.std_rest_code in linked for p in prices)
    ambiguous = sum(p.std_rest_code in candidates for p in prices)
    rate = matched / len(prices)
    return dto.ForestJoinStatus(
        status="unavailable"
        if not matched
        else "degraded"
        if rate < _MIN_RATE
        else "ok",
        reason="no_matches"
        if not matched
        else "below_min_rate"
        if rate < _MIN_RATE
        else None,
        total=len(prices),
        matched=matched,
        ambiguous=ambiguous,
        unmatched=len(prices) - matched - ambiguous,
        rate=round(rate, 4),
        min_rate=_MIN_RATE,
        measured_at=now_utc(),
    ).model_dump(mode="json")


def _assemble(
    areas: list[ExportRestArea],
    fuel: list[ExportRestAreaFuelPrice],
    foods: list[ExportRestAreaFood],
    stations: list[dict],
    collected_at: datetime | None,
):
    kept, aliases = _identity(areas)
    names = [(key, row.name) for key, row in kept.items()]
    food_links = links.link_rest_areas(names, foods)
    fuel_links = links.link_rest_area_fuel(names, foods, food_links)
    prices = [_price(row) for row in fuel]
    by_code = {p.std_rest_code: p for p in prices if p.std_rest_code}
    if len(by_code) != sum(bool(p.std_rest_code) for p in prices):
        raise ValueError("휴게소 유가 표준 코드 중복")
    items = {}
    for key, row in kept.items():
        link = fuel_links[key]
        items[key] = dto.RestAreaOut(
            **REST_AREA.fields(key),
            name=_display(row.name),
            natural_key=key,
            route_name=row.route_name,
            direction=row.direction,
            coord=coordinate(row),
            address=dto.StateAddress(),
            phone=phone(row.phone_number),
            has_gas_station=row.has_gas_station,
            has_lpg_station=row.has_lpg_station,
            has_ev_charger=row.has_ev_charger,
            fuel_link=dto.RestAreaFuelLinkState(
                method=link.method,
                confidence=link.confidence,
                station_codes=list(link.station_codes),
                candidates=list(link.candidates),
            ),
            fuel_prices=[by_code[c] for c in link.station_codes if c in by_code],
        )
    food, paired = _pair(items, food_links, stations, collected_at)
    return {
        "items": [item.model_dump(mode="json") for item in items.values()],
        "aliases": aliases,
        "food": food,
        "paired": paired,
        "price_count": len(prices),
        "join": _join(prices, fuel_links),
    }


def _menu_item(item: links.MenuItem) -> dto.RestAreaMenuItemState:
    return dto.RestAreaMenuItemState(
        name=item.name, price=item.price, tags=list(item.tags), season=item.season
    )


def _pair(states, food_links, stations, collected_at):
    if collected_at is None:
        return {}, {}
    names = {station["feature_id"]: station["name"] for station in stations}
    out = []
    for key, link in sorted(food_links.items()):
        if (
            not link.linked
            or link.food is None
            or link.method not in ("name_exact", "name_merged")
        ):
            continue
        area = states[key]
        summary = links.summarize_menus(link.food.menus)
        if summary.menu_count == 0:
            continue
        out.append(
            dto.RestAreaFoodState(
                feature_id=area.feature_id,
                rest_area_name=area.name,
                natural_key=key,
                coord=area.coord,
                std_rest_code=link.food.std_rest_code,
                ex_name=link.food.name,
                route_code=link.food.route_code,
                route_name=link.food.route_name,
                direction_code=link.food.direction,
                link_method=link.method,
                link_confidence=link.confidence,
                menu_count=summary.menu_count,
                price_min=summary.price_min,
                price_median=summary.price_median,
                price_max=summary.price_max,
                menus=[_menu_item(item) for item in summary.menus],
                menu_recommendations=[
                    pick.model_dump() for pick in link.food.menu_recommendations
                ],
                recommended_menus=[
                    pick.name for pick in link.food.menu_recommendations if pick.matched
                ],
                featured=[_menu_item(item) for item in summary.featured],
                seasonal=[_menu_item(item) for item in summary.seasonal],
                menu_updated_on=summary.menu_updated_on,
                source_collected_at=collected_at,
            )
        )
    pairs = links.pair_stations(
        (
            links.StationPoint(
                station["feature_id"],
                station["name"],
                station["coord"]["lon"],
                station["coord"]["lat"],
            )
            for station in stations
            if station["coord"] is not None
        ),
        [
            links.RestAreaPoint(
                food.feature_id,
                food.rest_area_name,
                food.direction_code,
                food.coord.lon,
                food.coord.lat,
            )
            for food in out
            if food.coord is not None
        ],
    )
    by_area: dict[str, list[dto.RestAreaStationPairState]] = {}
    for station_id, pair in sorted(pairs.items()):
        by_area.setdefault(pair.key, []).append(
            dto.RestAreaStationPairState(
                feature_id=station_id,
                name=names[station_id],
                distance_m=round(pair.distance_m, 1),
                confidence=pair.confidence,
                method=pair.method,
                automatic=pair.automatic,
            )
        )
    food_by_id = {}
    paired = {}
    for food in out:
        food.stations.extend(by_area.get(food.feature_id, []))
        food_by_id[food.feature_id] = food.model_dump(mode="json")
        for pair in food.stations:
            if pair.automatic:
                paired[pair.feature_id] = dto.PairedRestAreaFood(
                    confidence=pair.confidence,
                    method=pair.method,
                    distance_m=pair.distance_m,
                    rest_area=food,
                ).model_dump(mode="json")
    return food_by_id, paired
