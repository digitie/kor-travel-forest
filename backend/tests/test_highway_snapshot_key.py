"""고속도로 관측 유일 키는 시간 우선 `(source, observed_at, identity_key)`이고 `observed_at` 단독 인덱스는 없다."""
import asyncio
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from app.models import HighwayTrafficSnapshot
from sqlalchemy import select, tuple_

from test_hot_scan_indexes import _postgres_sql



def test_model_declares_the_time_first_unique_key_and_no_observed_only_index():
    table = HighwayTrafficSnapshot.__table__
    unique = next(c for c in table.constraints if c.name == "uq_highway_traffic_snapshot")
    assert [column.name for column in unique.columns] == ["source", "observed_at", "identity_key"]
    assert "ix_highway_traffic_observed" not in {index.name for index in table.indexes}


def test_existing_row_lookup_binds_every_unique_column():
    """수집의 기존 행 조회는 세 열 모두 등호라 열 순서와 상관없이 유일 인덱스로 찾는다."""
    observed = datetime(2026, 12, 1, tzinfo=UTC)
    rendered = _postgres_sql(select(HighwayTrafficSnapshot.id).where(
        HighwayTrafficSnapshot.source == "krex_traffic_flow",
        tuple_(HighwayTrafficSnapshot.identity_key, HighwayTrafficSnapshot.observed_at).in_([("a", observed)]),
    ))
    assert "highway_traffic_snapshots.source = " in rendered
    assert "(highway_traffic_snapshots.identity_key, highway_traffic_snapshots.observed_at) IN" in rendered


def test_postgres_key_is_time_first_and_serves_the_existing_row_lookup(client):
    """실제 PostgreSQL: 유일 키는 시간 우선이고 단독 시간 인덱스가 없다. 분할이 달라도 같은 이름의 키가 중복을 거부하고,
    기존 행 조회는 그 유일 인덱스를 쓴다."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL 계획을 본다")
    observed = datetime(2026, 12, 1, tzinfo=UTC)

    async def run():
        async with engine.begin() as connection:
            await connection.execute(sa.insert(HighwayTrafficSnapshot), [
                {"source": "krex_traffic_flow", "identity_key": f"k{i}", "observed_at": observed + timedelta(minutes=5 * j),
                 "collected_at": observed} for i in range(2000) for j in range(3)])
        async with engine.connect() as connection:
            assert await connection.scalar(sa.text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'uq_highway_traffic_snapshot' "
                "AND conrelid = 'highway_traffic_snapshots'::regclass")) == "UNIQUE (source, observed_at, identity_key)"
            assert await connection.scalar(sa.text("SELECT to_regclass('ix_highway_traffic_observed') IS NULL"))
            await connection.rollback()
            with pytest.raises(sa.exc.IntegrityError):
                await connection.execute(sa.insert(HighwayTrafficSnapshot).values(
                    source="krex_traffic_flow", identity_key="k1", observed_at=observed, collected_at=observed))
            await connection.rollback()
            await connection.exec_driver_sql("ANALYZE highway_traffic_snapshots")
            await connection.exec_driver_sql("SET LOCAL enable_seqscan = off")
            plan = "\n".join(row[0] for row in (await connection.exec_driver_sql(
                "EXPLAIN SELECT id FROM highway_traffic_snapshots WHERE source = 'krex_traffic_flow' "
                "AND (identity_key, observed_at) IN (('k1', '2026-12-01T00:00:00Z'), ('k2', '2026-12-01T00:00:00Z'))"
            )).all())
            await connection.rollback()
            # 관측 시각이 들어가는 첫 분할의 유일 인덱스다.
            assert "uq_highway_traffic_snapshot_legacy" in plan, plan
    asyncio.run(run())
