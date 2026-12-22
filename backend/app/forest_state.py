"""세대별 내부 조회. 같은 RR 스냅샷에서 색인 입력과 선택된 상세를 읽는다."""

import asyncio
from time import monotonic

from sqlalchemy import select

from app import service_exports as se
from app import forest_records as records
from app.core.time_utils import now_utc, serialize_utc
from app.models import ReferenceExportInputRevision as Revision
from app.forest_index import Index
from app.forest_rest import build_rest

FUEL, REST, PRICES, FOOD, INCIDENTS, AIR = (
    "fuel_stations",
    "rest_areas",
    "rest_area_fuel_prices",
    "rest_area_food",
    "highway_incidents",
    "airports",
)
SOURCES = {
    FUEL: se.OPINET_SOURCE,
    REST: se.REST_AREA_SOURCE,
    PRICES: se.REST_AREA_FUEL_SOURCE,
    FOOD: se.REST_AREA_FOOD_SOURCE,
    INCIDENTS: se.INCIDENT_SOURCE,
    AIR: None,
}
MAX_AGE = {FUEL: 172800, REST: 691200, PRICES: 172800, FOOD: 691200, INCIDENTS: 1800, AIR: 691200}
INPUTS = {
    FUEL: ("fuel_stations", "fuel_latest_prices"),
    INCIDENTS: ("highway_incidents", "highway_incident_snapshots"),
    REST: (
        "rest_area_references",
        # 유가·메뉴에는 places 트리거가 없어 각 수집 성공 시각으로 구분한다.
    ),
}
MAX_ROWS = 30000


class Missing(Exception):
    """최초 성공 전."""


class Cache:
    def __init__(self):
        self.entries = {}
        self.locks = {k: asyncio.Lock() for k in (FUEL, REST, INCIDENTS, AIR)}

    async def current(self, session):
        state = se.ForestCollectionState
        times = {
            source: serialize_utc(t)
            for source, t in await session.execute(
                select(state.source, state.last_success_at).where(
                    state.source.in_(list(SOURCES.values())), state.last_success_at.is_not(None)
                )
            )
        }
        versions = {
            name: (epoch, revision)
            for name, epoch, revision in await session.execute(
                select(Revision.component, Revision.epoch, Revision.revision).where(
                    Revision.component.like("places.%")
                )
            )
        }
        return Snapshot(self, session, {k: times.get(v) for k, v in SOURCES.items()}, versions)


class Snapshot:
    def __init__(self, cache, session, times, versions):
        self.cache, self.session, self.times, self.versions = cache, session, times, versions

    def stamp(self, k):
        deps = (REST, PRICES, FOOD, FUEL) if k == REST else (k,)
        return tuple(
            (
                name,
                self.times[name],
                tuple(self.versions.get("places." + col) for col in INPUTS.get(name, ())),
            )
            for name in deps
        )

    async def index(self, k):
        if k != AIR and self.times[k] is None:
            raise Missing
        stamp = self.stamp(k)
        async with self.cache.locks[k]:
            entry = self.cache.entries.get(k)
            if entry and entry.stamp == stamp and monotonic() - entry.created < 300:
                return entry
            entry = await self.build(k, stamp)
            if not entry.keys or len(entry.keys) > MAX_ROWS:
                raise ValueError("교통 색인 크기 오류")
            self.cache.entries[k] = entry
            return entry

    async def build(self, k, stamp):
        if k == AIR:
            return Index(k, stamp, map(records.airport, se._airport_page(set()).items))
        if k == REST:
            stations = (await self.index(FUEL)).by_id.values() if self.times[FUEL] else ()
            result = await build_rest(self.session, list(stations))
            return Index(k, stamp, result.pop("items"), result)
        if k == FUEL:
            s = se.FuelStation
            stmt = (
                select(s.id, s.source_station_id, s.name, s.longitude, s.latitude)
                .where(
                    s.source == se.OPINET_SOURCE,
                    s.source_station_id.is_not(None),
                    s.last_seen_at >= self.times[k] - se.CURRENT_SET_WINDOW,
                )
                .order_by(s.id)
            )
        else:
            stmt = (
                se.current_incidents(se._INCIDENT_COLUMN_NAMES, since=self.times[k])
                .where(se.HighwayIncident.source == se.INCIDENT_SOURCE)
                .order_by(se.HighwayIncidentSnapshot.id)
            )
        rows = (await self.session.execute(stmt.limit(MAX_ROWS + 1))).all()
        if len(rows) > MAX_ROWS:
            raise ValueError("교통 색인 상한 초과")
        items = map(records.station, rows) if k == FUEL else records.incidents(rows)
        return await asyncio.to_thread(Index, k, stamp, items)

    def freshness(self, k, index):
        source = self.times[k]
        if k != AIR and source is None:
            return None
        age = max(0, int((now_utc() - (source or index.loaded)).total_seconds()))
        count = len(index.keys)
        if k == PRICES:
            count = index.extra["price_count"]
        if k == FOOD:
            count = len(index.extra["food"])
        return dict(
            dataset="forest." + k,
            generation=index.generation,
            source_collected_at=source,
            loaded_at=index.loaded,
            age_seconds=age,
            max_age_seconds=MAX_AGE[k],
            stale=age > MAX_AGE[k],
            item_count=count,
            join=index.extra["join"] if k == PRICES else None,
        )

    async def status(self):
        result = []
        for k in SOURCES:
            fresh = error = None
            try:
                index = await self.index(REST if k in (PRICES, FOOD) else k)
                fresh = self.freshness(k, index)
            except Missing:
                pass
            except (ValueError, KeyError, TypeError):
                error = "FOREST_STATE_UNAVAILABLE"
            result.append(
                dict(dataset="forest." + k, loaded=fresh is not None, freshness=fresh, error=error)
            )
        return dict(store="ok", datasets=result)

    async def page(self, k, selection):
        index = await self.index(k)
        selected, truncated, cursor = index.listing(selection)
        items = [dict(index.by_id[key], distance_m=d) for key, d in selected]
        if k == FUEL:
            items = await records.hydrate(self.session, items)
        data = dict(items=items, truncated=truncated, freshness=self.freshness(k, index))
        if k == REST:
            data["fuel_price_freshness"] = self.freshness(PRICES, index)
        return data, cursor

    async def detail(self, k, key, *, history=False):
        index = await self.index(k)
        current = index.extra.get("aliases", {}).get(key, key)
        if current not in index.by_id:
            return None
        item = dict(index.by_id[current], feature_id=key)
        if k == FUEL:
            (item,) = await records.hydrate(self.session, [item])
        data = dict(item=item, freshness=self.freshness(k, index))
        if k == REST:
            food = index.extra["food"].get(current)
            if food is not None and current != key:
                # 저장한 옛 ID와 메뉴 소속을 맞추되 정본과 짝 주유소의 데이터는 보존한다.
                food = dict(food, feature_id=key)
            data.update(
                fuel_price_freshness=self.freshness(PRICES, index),
                food=food,
                food_freshness=self.freshness(FOOD, index),
            )
        elif k == FUEL and not history and self.times[FOOD] and self.times[REST]:
            # 선택 정보의 형식 불일치가 주유소 본체를 막아서는 안 된다.
            try:
                rest = await self.index(REST)
            except (Missing, ValueError, KeyError, TypeError):
                return data
            data.update(
                rest_area_food=rest.extra["paired"].get(key), food_freshness=self.freshness(FOOD, rest)
            )
        return data
