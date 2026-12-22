"""선택형 일회 사전 적재. 수집·게시·서비스 기동과 분리한다."""

import argparse
import asyncio
from contextlib import aclosing

from sqlalchemy import select

from app import ev_stations
from app.core.config import get_settings
from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory
from app.models import FuelStation, MobilityRecord
from app.services.current_projection import FUEL_FIELDS, effective_rows, fuel_rows, price_version
from app.services.fuel_station_filters import OPINET
from app.services.forest_valkey import open_store

PAGE = 256


class Checked:
    """일반 조회와 달리 쓰기 거부나 불완전한 적재는 성공으로 세지 않는다."""

    def __init__(self, store):
        self.store = store
        self.key = store.key
        self.read = store.read

    @property
    def available(self):
        return self.store.available

    async def write(self, entries):
        await self.store.write(entries)
        if not self.available or await self.read(list(entries)) != entries:
            raise RuntimeError


async def warm(factory, store, dataset, release):
    cursor = total = 0
    generation = None
    for _ in range(600):
        async with factory() as session:
            session.info["forest_store"] = Checked(store)
            if dataset == "ev":
                head = await ev_stations.snapshot(session, generation)
                generation = head.generation
                m = MobilityRecord
                query = select(m.ordinal, m.match_key, m.payload).where(
                    ev_stations.EV, m.ordinal >= cursor,
                ).order_by(m.ordinal).limit(PAGE)
                rows = await ev_stations.station_rows(session, query, head)
                await ev_stations.require_unique(session, [r.match_key for r in rows])
                if any(r.ordinal != cursor + i for i, r in enumerate(rows)):
                    raise RuntimeError
                for row in rows:
                    ev_stations.station(row.match_key, row.payload)
                cursor += len(rows)
            else:
                if session.bind.dialect.name == "postgresql":
                    await session.connection(execution_options={
                        "isolation_level": "REPEATABLE READ", "postgresql_readonly": True,
                    })
                s = FuelStation
                at = now_utc()
                version = await price_version(session, at, release)
                if not version or (generation is not None and generation != version):
                    raise RuntimeError
                generation = version
                rows = await fuel_rows(session, select(s.id, *(getattr(s, f) for f in FUEL_FIELDS)).where(
                    s.source == OPINET, s.id > cursor,
                ).order_by(s.id).limit(PAGE))
                if rows:
                    cursor = rows[-1].id
                    await effective_rows(session, [r.id for r in rows], at, version)
            if not store.available:
                raise RuntimeError
            total += len(rows)
            if len(rows) < PAGE and total:
                return total
            if not rows:
                raise RuntimeError
        await asyncio.sleep(0.02)
    raise RuntimeError


async def run(dataset):
    settings = get_settings()
    store = open_store(settings)
    if store is None:
        raise RuntimeError
    async with aclosing(store), asyncio.timeout(240):
        engine, factory = create_engine_and_session_factory(settings.database_url, statement_timeout_seconds=10)
        try:
            if engine.dialect.name != "postgresql":
                raise RuntimeError
            return await warm(factory, store, dataset, settings.release_sha)
        finally:
            await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", choices=["ev", "fuel"])
    args = parser.parse_args()
    try:
        print("사전 적재 확인 행 수", asyncio.run(run(args.dataset)))
    except Exception:
        raise SystemExit("사전 적재 미완료") from None
