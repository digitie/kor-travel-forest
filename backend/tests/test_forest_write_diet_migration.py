"""0059 잠금 계약: 단계마다 따로 commit하고, 마지막 표 다시 쓰기(CLUSTER)는 `fuel_price_snapshots`만 잠근다."""

from __future__ import annotations

import asyncio
import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy.exc import DBAPIError

NAME = "0059_forest_write_diet"


def _migration():
    spec = importlib.util.spec_from_file_location("_m0059", Path(__file__).parents[1] / "alembic" / "versions" / f"{NAME}.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_offline_upgrade_commits_each_lock_step_and_rewrites_last():
    from test_hot_scan_indexes import _offline_sql

    sql = _offline_sql("0058_highway_current_set", NAME)
    joined = " ;; ".join(sql)
    # 단계 하나 = 문장 하나. 잠금을 쥔 채 다음 표로 넘어가는 다중 문장 블록이 없다.
    for statement in sql:
        assert statement.count("ALTER TABLE") <= 1 and statement.count("DROP INDEX") <= 1, statement
        assert not ("CLUSTER" in statement and "ALTER TABLE" in statement), statement
    assert "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_raw_api_responses_source_endpoint_received" in joined
    assert "DROP INDEX CONCURRENTLY IF EXISTS ix_fuel_prices_latest_lookup" in joined
    assert "SET lock_timeout = '5s'" in joined
    cluster = joined.index("CLUSTER fuel_price_snapshots USING fuel_price_snapshots_pkey")
    assert joined.index("DROP COLUMN IF EXISTS raw_item_json") < cluster < joined.index("ANALYZE fuel_price_snapshots")
    assert joined.index("DROP CONSTRAINT IF EXISTS fuel_price_snapshots_collection_run_id_fkey") < cluster
    assert cluster < joined.index("UPDATE alembic_version")
    # autocommit 블록: 앞의 alembic transaction을 commit한 뒤 단계를 낸다.
    assert joined.index("COMMIT") < joined.index("SET lock_timeout = '5s'")


def test_offline_downgrade_restores_foreign_keys_without_validation_and_indexes_concurrently():
    from test_hot_scan_indexes import _offline_sql

    joined = " ;; ".join(_offline_sql(NAME, "0058_highway_current_set", direction="downgrade"))
    assert joined.count("NOT VALID") == 3
    assert "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_fuel_prices_latest_lookup" in joined
    assert "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_raw_api_responses_source ON" in joined


def test_retrying_statement_survives_lock_timeout_and_deadlock(monkeypatch):
    migration = _migration()
    calls: list[str] = []

    def failing(code):
        orig = SimpleNamespace(sqlstate=code)
        return DBAPIError("stmt", {}, orig)

    outcomes = [failing("55P03"), failing("40P01"), None]

    def execute(statement):
        calls.append(statement)
        outcome = outcomes.pop(0)
        if outcome is not None:
            raise outcome

    monkeypatch.setattr(migration, "op", SimpleNamespace(execute=execute, get_context=lambda: SimpleNamespace(as_sql=False)))
    monkeypatch.setattr(migration, "RETRY_SLEEP", 0)
    migration._execute_retrying("ALTER TABLE x")
    assert calls == ["ALTER TABLE x"] * 3

    outcomes[:] = [failing("23505")]
    with pytest.raises(DBAPIError):
        migration._execute_retrying("ALTER TABLE y")


def test_postgres_cluster_step_locks_only_the_price_history(client):
    """실제 PostgreSQL: CLUSTER가 commit 전이어도 수집기·관리 목록·공개 유가 지도가 쓰는 표는 1초 안에 읽고 쓸 수 있다."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL 잠금 시험")
    migration = _migration()

    async def run():
        holder = await engine.connect()
        other = await engine.connect()
        try:
            transaction = await holder.begin()
            await holder.exec_driver_sql(migration.REWRITE[0])
            await other.exec_driver_sql("SET lock_timeout = '1s'")
            await other.exec_driver_sql(
                "INSERT INTO collection_runs (trigger, started_at, status) VALUES ('lock-test', now(), 'running')")
            await other.exec_driver_sql(
                "UPDATE collection_runs SET heartbeat_at = now() WHERE trigger = 'lock-test'")
            await other.exec_driver_sql(
                "INSERT INTO raw_api_responses (source, endpoint, status_code, body_text, received_at, parse_status) "
                "VALUES ('lock-test', 'e', 200, '', now(), 'parsed')")
            for table in ("fuel_latest_prices", "fuel_stations", "highway_incident_snapshots",
                          "highway_traffic_five_minute_statistics"):
                await other.exec_driver_sql(f"SELECT count(*) FROM {table}")
            await other.commit()
            # 다시 쓰는 표 자체는 정말 잠겨 있다(시험이 잠금을 쥔 채 확인했다는 증거).
            with pytest.raises(sa.exc.DBAPIError, match="lock timeout"):
                await other.exec_driver_sql("SELECT count(*) FROM fuel_price_snapshots")
            await other.rollback()
            await transaction.rollback()
        finally:
            await other.close()
            await holder.close()

    asyncio.run(run())
