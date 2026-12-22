"""0055: 고속도로 관측 행의 항목 원본(`raw_item_json`)을 지운다. 원본은 실행마다 `raw_api_responses` 응답 본문에 남는다."""
import asyncio
import json
from datetime import timedelta

import pytest
import sqlalchemy as sa
from app.core.time_utils import now_utc
from app.models import HighwayTrafficSnapshot, RawApiResponse
from app.services.forest_collection import TRAFFIC_SOURCE, ForestCollectionService
from sqlalchemy import select
from test_hot_scan_indexes import _offline_sql
from test_traffic_current import _execute, _flow, replace
from test_traffic_statistics_split import ScriptedTrafficProvider, _iso

REVISION = "0055_highway_drop_raw_item"
PREVIOUS = "0054_highway_uq_time_first"


def test_model_has_no_item_raw_column():
    assert "raw_item_json" not in HighwayTrafficSnapshot.__table__.c


def test_offline_upgrade_drops_the_column_with_short_lock_waits_and_retries():
    statements = _offline_sql(PREVIOUS, REVISION)
    drop = next(s for s in statements if "DROP COLUMN IF EXISTS raw_item_json" in s)
    assert drop.startswith("DO $$") and "set_config('lock_timeout', '5s', true)" in drop
    assert "EXCEPTION WHEN lock_not_available" in drop and "pg_sleep(5)" in drop and "attempt >= 24" in drop
    # 표를 다시 쓰지 않는 카탈로그 변경이라 transaction 밖으로 나가지 않는다.
    assert "COMMIT" not in statements[:statements.index(drop)]
    back = " ".join(_offline_sql(REVISION, PREVIOUS, "downgrade"))
    assert "ALTER TABLE highway_traffic_snapshots ADD COLUMN IF NOT EXISTS raw_item_json JSONB" in back


def test_collection_keeps_every_item_raw_in_the_run_response_body(test_settings):
    """관측 행에는 원본이 없고, 같은 실행의 원본 응답 본문(`items`)에 저장한 관측마다 원천 항목이 그대로 있다."""
    test_settings.forest_collection_enabled = True

    async def check(factory, engine):
        provider = ScriptedTrafficProvider()
        service = ForestCollectionService(test_settings, provider)
        base = await _flow()
        now = now_utc()
        provider.items = tuple(
            replace(base, conzone_id=f"z{index}", updated_at=_iso(now - timedelta(minutes=2)), speed=float(40 + index),
                    raw={"conzoneId": f"z{index}", "extra": index})
            for index in range(3)
        )
        async with factory() as session:
            result = await service.collect(session, trigger="test", scope="highway")
        assert result["status"] == "success"
        async with factory() as session:
            rows = (await session.scalars(select(HighwayTrafficSnapshot))).all()
            assert {row.conzone_id for row in rows} == {"z0", "z1", "z2"}
            run_ids = {row.collection_run_id for row in rows}
            assert len(run_ids) == 1
            bodies = (await session.scalars(select(RawApiResponse.body_text).where(
                RawApiResponse.collection_run_id == run_ids.pop(), RawApiResponse.source == TRAFFIC_SOURCE))).all()
            assert len(bodies) == 1
            items = {item["conzone_id"]: item for item in json.loads(bodies[0])["items"]}
            assert set(items) == {"z0", "z1", "z2"}
            assert all(items[f"z{index}"]["raw"] == {"conzoneId": f"z{index}", "extra": index} for index in range(3))
        if engine.dialect.name == "postgresql":
            async with engine.connect() as connection:
                assert await connection.scalar(sa.text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_name = 'highway_traffic_snapshots' "
                    "AND column_name = 'raw_item_json'")) == 0

    _execute(test_settings, check)


def test_postgres_downgrade_restores_an_empty_column_and_upgrade_drops_it_again(client):
    """실제 PostgreSQL: 단계 migration으로 되돌리면 빈 JSONB 열이 생기고, 다시 올리면 없어진다(둘 다 카탈로그 변경)."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL 카탈로그를 본다")
    column = sa.text("SELECT data_type FROM information_schema.columns WHERE table_name = 'highway_traffic_snapshots' "
                     "AND column_name = 'raw_item_json'")

    async def run():
        connection = await engine.connect()
        connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
        try:
            await connection.exec_driver_sql("SET lock_timeout = '10s'")
            assert await connection.scalar(column) is None
            for statement in _offline_sql(REVISION, PREVIOUS, "downgrade"):
                if statement not in ("BEGIN", "COMMIT") and not statement.startswith("UPDATE alembic_version"):
                    await connection.exec_driver_sql(statement)
            assert await connection.scalar(column) == "jsonb"
            for statement in _offline_sql(PREVIOUS, REVISION):
                if statement not in ("BEGIN", "COMMIT") and not statement.startswith("UPDATE alembic_version"):
                    await connection.exec_driver_sql(statement)
            assert await connection.scalar(column) is None
        finally:
            await connection.close()
    asyncio.run(run())
