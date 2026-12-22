"""0054: 고속도로 관측 유일 키를 시간 우선 `(source, observed_at, identity_key)`로 바꾸고 `observed_at` 단독 인덱스를 지운다."""
import asyncio
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from app.models import HighwayTrafficSnapshot
from sqlalchemy import select, tuple_

from test_hot_scan_indexes import _offline_sql, _postgres_sql

REVISION = "0054_highway_uq_time_first"
PREVIOUS = "0053_hot_scan_indexes"
TABLE = "highway_traffic_snapshots"
TIME_FIRST = "UNIQUE (source, observed_at, identity_key)"
IDENTITY_FIRST = "UNIQUE (source, identity_key, observed_at)"


def test_model_declares_the_time_first_unique_key_and_no_observed_only_index():
    table = HighwayTrafficSnapshot.__table__
    unique = next(c for c in table.constraints if c.name == "uq_highway_traffic_snapshot")
    assert [column.name for column in unique.columns] == ["source", "observed_at", "identity_key"]
    assert "ix_highway_traffic_observed" not in {index.name for index in table.indexes}


def _outside(statements):
    commit = statements.index("COMMIT")
    begin = statements.index("BEGIN", commit)
    return statements[commit - 1], statements[commit + 1:begin], statements[begin + 1]


def test_offline_upgrade_builds_the_key_concurrently_swaps_it_atomically_and_guards_the_version():
    statements = _offline_sql(PREVIOUS, REVISION)
    rename, outside, guard = _outside(statements)
    assert rename.startswith("DO $$") and "NOT indisvalid" in rename
    assert "RENAME TO uq_highway_traffic_snapshot_tf_invalid" in rename
    # 38 GB 표를 읽는 CREATE에는 문장 상한을 두지 않는다(잠금 대기 상한만).
    assert outside[:2] == ["SET lock_timeout = '60s'", "SET statement_timeout = 0"]
    assert outside[-2:] == ["RESET statement_timeout", "RESET lock_timeout"]
    body = outside[2:-2]
    assert body[0] == "DROP INDEX CONCURRENTLY IF EXISTS uq_highway_traffic_snapshot_tf_invalid"
    assert body[1] == ("CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS uq_highway_traffic_snapshot_tf "
                       "ON highway_traffic_snapshots (source, observed_at, identity_key)")
    swap = body[2]
    assert swap.startswith("DO $$") and f"'{TIME_FIRST}'" in swap
    assert swap.index("DROP CONSTRAINT IF EXISTS uq_highway_traffic_snapshot;") < swap.index(
        "ADD CONSTRAINT uq_highway_traffic_snapshot UNIQUE USING INDEX uq_highway_traffic_snapshot_tf")
    assert body[3:] == ["DROP INDEX CONCURRENTLY IF EXISTS uq_highway_traffic_snapshot_tf",
                        "DROP INDEX CONCURRENTLY IF EXISTS ix_highway_traffic_observed"]
    assert guard.startswith("DO $$") and "RAISE EXCEPTION" in guard and f"'{TIME_FIRST}'" in guard
    assert statements[statements.index(guard) + 1] == (
        f"UPDATE alembic_version SET version_num='{REVISION}' WHERE alembic_version.version_num = '{PREVIOUS}'")


def test_offline_downgrade_restores_the_identity_first_key_and_the_observed_index():
    statements = _offline_sql(REVISION, PREVIOUS, "downgrade")
    assert ("CREATE UNIQUE INDEX CONCURRENTLY IF NOT EXISTS uq_highway_traffic_snapshot_if "
            "ON highway_traffic_snapshots (source, identity_key, observed_at)") in statements
    assert "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_highway_traffic_observed ON highway_traffic_snapshots (observed_at)" \
        in statements
    assert any(s.startswith("DO $$") and f"'{IDENTITY_FIRST}'" in s and "USING INDEX uq_highway_traffic_snapshot_if" in s
               for s in statements)


def test_existing_row_lookup_binds_every_unique_column():
    """수집의 기존 행 조회는 세 열 모두 등호라 열 순서와 상관없이 유일 인덱스로 찾는다."""
    observed = datetime(2026, 12, 1, tzinfo=UTC)
    rendered = _postgres_sql(select(HighwayTrafficSnapshot.id).where(
        HighwayTrafficSnapshot.source == "krex_traffic_flow",
        tuple_(HighwayTrafficSnapshot.identity_key, HighwayTrafficSnapshot.observed_at).in_([("a", observed)]),
    ))
    assert "highway_traffic_snapshots.source = " in rendered
    assert "(highway_traffic_snapshots.identity_key, highway_traffic_snapshots.observed_at) IN" in rendered


def _executable(statements):
    """오프라인 스크립트에서 transaction 경계와 버전 갱신을 뺀 문장(시험 DB에 직접 실행)."""
    return [s for s in statements if s not in ("BEGIN", "COMMIT") and not s.startswith("UPDATE alembic_version")]


def test_postgres_offline_scripts_swap_both_ways_and_rerun_is_a_no_op(client):
    """실제 PostgreSQL: head는 시간 우선 키이고 단독 시간 인덱스가 없다. 오프라인 downgrade·upgrade 문장을 그대로 실행하면
    제약이 같은 이름으로 오가고(중복 행은 계속 거부), upgrade를 다시 실행해도 제약 인덱스가 바뀌지 않는다. 기존 행 조회는
    유일 인덱스를 쓴다."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL에서 CONCURRENTLY 스크립트를 실행한다")
    observed = datetime(2026, 12, 1, tzinfo=UTC)
    definition = sa.text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'uq_highway_traffic_snapshot' "
                         "AND conrelid = 'highway_traffic_snapshots'::regclass")
    index_oid = sa.text("SELECT conindid FROM pg_constraint WHERE conname = 'uq_highway_traffic_snapshot' "
                        "AND conrelid = 'highway_traffic_snapshots'::regclass")
    observed_index = sa.text("SELECT pg_catalog.to_regclass('ix_highway_traffic_observed') IS NOT NULL")
    down = _executable(_offline_sql(REVISION, PREVIOUS, "downgrade"))
    up = _executable(_offline_sql(PREVIOUS, REVISION))

    async def run():
        async with engine.begin() as connection:
            await connection.execute(sa.insert(HighwayTrafficSnapshot), [
                {"source": "krex_traffic_flow", "identity_key": f"k{i}", "observed_at": observed + timedelta(minutes=5 * j),
                 "collected_at": observed} for i in range(2000) for j in range(3)])
        connection = await engine.connect()
        connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
        try:
            if await connection.scalar(sa.text(
                    "SELECT relkind = 'p' FROM pg_class WHERE oid = 'highway_traffic_snapshots'::regclass")):
                pytest.skip("0056 뒤 head는 분할 표다(0054 스크립트는 분할 전 표에만 돈다)")
            await connection.exec_driver_sql("SET lock_timeout = '10s'")
            assert await connection.scalar(definition) == TIME_FIRST
            assert await connection.scalar(observed_index) is False
            for statement in down:
                await connection.exec_driver_sql(statement)
            assert await connection.scalar(definition) == IDENTITY_FIRST
            assert await connection.scalar(observed_index) is True
            for statement in up:
                await connection.exec_driver_sql(statement)
            assert await connection.scalar(definition) == TIME_FIRST
            assert await connection.scalar(observed_index) is False
            swapped = await connection.scalar(index_oid)
            for statement in up:
                await connection.exec_driver_sql(statement)
            assert await connection.scalar(index_oid) == swapped
            assert await connection.scalar(sa.text(
                "SELECT count(*) FROM pg_class WHERE relname LIKE 'uq_highway_traffic_snapshot\\_%'")) == 0
            with pytest.raises(sa.exc.IntegrityError):
                await connection.execute(sa.insert(HighwayTrafficSnapshot).values(
                    source="krex_traffic_flow", identity_key="k1", observed_at=observed, collected_at=observed))
            await connection.exec_driver_sql("ANALYZE highway_traffic_snapshots")
            await connection.exec_driver_sql("SET enable_seqscan = off")
            plan = "\n".join(row[0] for row in (await connection.exec_driver_sql(
                "EXPLAIN SELECT id FROM highway_traffic_snapshots WHERE source = 'krex_traffic_flow' "
                "AND (identity_key, observed_at) IN (('k1', '2026-12-01T00:00:00Z'), ('k2', '2026-12-01T00:00:00Z'))"
            )).all())
            await connection.exec_driver_sql("RESET enable_seqscan")
            assert "uq_highway_traffic_snapshot" in plan, plan
        finally:
            await connection.close()
    asyncio.run(run())


def _migration():
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "_m0054", Path(__file__).parents[1] / "alembic" / "versions" / "0054_highway_uq_time_first.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_postgres_swap_waits_briefly_and_retries_while_a_reader_holds_the_table(client):
    """제약 교체는 한 번에 5초만 기다린다. 다른 transaction이 표를 쥐고 있으면 그 시도만 되돌리고 다시 해 결국 바꾼다."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL 잠금")
    migration = _migration()
    definition = sa.text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'uq_highway_traffic_snapshot' "
                         "AND conrelid = 'highway_traffic_snapshots'::regclass")

    async def run():
        import time

        holder = await engine.connect()
        connection = await (await engine.connect()).execution_options(isolation_level="AUTOCOMMIT")
        try:
            if await connection.scalar(sa.text(
                    "SELECT relkind = 'p' FROM pg_class WHERE oid = 'highway_traffic_snapshots'::regclass")):
                pytest.skip("0056 뒤 head는 분할 표다")
            assert await connection.scalar(definition) == TIME_FIRST
            await connection.exec_driver_sql(
                "CREATE UNIQUE INDEX uq_retry_probe ON highway_traffic_snapshots (source, identity_key, observed_at)")
            await holder.begin()
            await holder.exec_driver_sql("LOCK TABLE highway_traffic_snapshots IN ACCESS SHARE MODE")

            async def release():
                await asyncio.sleep(7)
                await holder.rollback()

            started = time.monotonic()
            releaser = asyncio.create_task(release())
            await connection.exec_driver_sql(migration._swap_sql("uq_retry_probe", migration.IDENTITY_FIRST))
            await releaser
            assert time.monotonic() - started >= 5
            assert await connection.scalar(definition) == IDENTITY_FIRST
            await connection.exec_driver_sql(
                "CREATE UNIQUE INDEX uq_retry_back ON highway_traffic_snapshots (source, observed_at, identity_key)")
            await connection.exec_driver_sql(migration._swap_sql("uq_retry_back", migration.TIME_FIRST))
            assert await connection.scalar(definition) == TIME_FIRST
        finally:
            await connection.exec_driver_sql("DROP INDEX IF EXISTS uq_retry_probe")
            await connection.close()
            await holder.close()
    asyncio.run(run())
