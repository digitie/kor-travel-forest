"""세대별 내부 조회. 같은 RR 스냅샷에서 색인 입력과 선택된 상세를 읽는다."""

import asyncio
from time import monotonic

from sqlalchemy import select

from app import service_exports as se
from app import forest_records as records
from app.core.time_utils import now_utc, serialize_utc
from app.models import InputRevision as Revision
from app.forest_index import Index

FUEL, INCIDENTS = "fuel_stations", "highway_incidents"
SOURCES = {
    FUEL: se.OPINET_SOURCE,
    INCIDENTS: se.INCIDENT_SOURCE,
}
MAX_AGE = {FUEL: 172800, INCIDENTS: 1800}
INPUTS = {
    FUEL: ("fuel_stations", "fuel_latest_prices"),
    INCIDENTS: ("highway_incidents", "highway_incident_snapshots"),
}
MAX_ROWS = 30000


class Missing(Exception):
    """최초 성공 전."""


class Cache:
    def __init__(self):
        self.entries = {}
        self.locks = {k: asyncio.Lock() for k in (FUEL, INCIDENTS)}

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
        return self.times[k], tuple(self.versions.get("places." + table) for table in INPUTS[k])

    async def index(self, k):
        if self.times[k] is None:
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
        if source is None:
            return None
        age = max(0, int((now_utc() - source).total_seconds()))
        return dict(
            dataset="forest." + k,
            generation=index.generation,
            source_collected_at=source,
            loaded_at=index.loaded,
            age_seconds=age,
            max_age_seconds=MAX_AGE[k],
            stale=age > MAX_AGE[k],
            item_count=len(index.keys),
        )

    async def status(self):
        result = []
        for k in SOURCES:
            fresh = error = None
            try:
                index = await self.index(k)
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
        return dict(items=items, truncated=truncated, freshness=self.freshness(k, index)), cursor

    async def detail(self, k, key):
        index = await self.index(k)
        if key not in index.by_id:
            return None
        item = dict(index.by_id[key])
        if k == FUEL:
            (item,) = await records.hydrate(self.session, [item])
        return dict(item=item, freshness=self.freshness(k, index))
