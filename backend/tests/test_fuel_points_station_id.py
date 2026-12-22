"""`fuel_statistics_points.fuel_station_id`는 DB가 계산하는 열이다(0060). 쓰는 쪽이 넣지 않아도 오피넷 point에만 찬다."""
from __future__ import annotations

import asyncio
import importlib.util
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from app.models import FUEL_POINT_STATION_ID_SQL, FuelStatisticsPoint
from app.services.fuel_statistics import HIGHWAY, OPINET


def test_migration_and_model_share_the_generated_expression():
    path = Path(__file__).parents[1] / "alembic/versions/0060_fuel_points_station_id.py"
    spec = importlib.util.spec_from_file_location("fuel_points_station_id", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    assert migration.STATION_ID_SQL == FUEL_POINT_STATION_ID_SQL


def test_generated_station_id_is_only_for_numeric_opinet_keys(client):
    stamp = datetime(2026, 12, 12, tzinfo=timezone.utc)

    async def run():
        async with client.app.state.session_factory() as session:
            for source, key in ((OPINET, "4255"), (OPINET, "not-published"), (OPINET, "1234567890"), (HIGHWAY, "123")):
                session.add(FuelStatisticsPoint(source=source, station_key=key, product_code="B027", generated_at=stamp,
                                                name=key, price=1700))
            await session.commit()
            rows = (await session.execute(select(FuelStatisticsPoint.source, FuelStatisticsPoint.station_key,
                                                 FuelStatisticsPoint.fuel_station_id))).all()
            return {(row.source, row.station_key): row.fuel_station_id for row in rows}

    assert asyncio.run(run()) == {(OPINET, "4255"): 4255, (OPINET, "not-published"): None,
                                  (OPINET, "1234567890"): None, (HIGHWAY, "123"): None}
