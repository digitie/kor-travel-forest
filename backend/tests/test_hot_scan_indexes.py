"""실행 중 수집 실행 조회의 인덱스와, 만들지 않기로 한 고속도로 스냅샷 인덱스."""
import asyncio
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from app.models import COLLECTION_RUN_RUNNING, CollectionRun
from app.services.forest_collection import fuel_runs_in_flight
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

PRESENT = ("ix_collection_runs_status_id", "ix_collection_runs_trigger_started")
ABSENT = ("ix_highway_traffic_conzone_observed", "ix_highway_traffic_route_observed")


def _postgres_sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.asyncpg.dialect(), compile_kwargs={"render_postcompile": True}))


def test_running_status_is_a_sql_literal_not_a_bind_parameter():
    """generic plan에서도 `status = 'running'`의 선택도를 통계로 알도록 값이 SQL에 박힌다."""
    reconcile = select(CollectionRun.id).where(CollectionRun.id > 0, CollectionRun.status == COLLECTION_RUN_RUNNING)
    rendered = _postgres_sql(reconcile)
    assert "collection_runs.status = 'running'" in rendered, rendered
    in_flight = _postgres_sql(select(CollectionRun.id).where(fuel_runs_in_flight("forest_dagster_fuel")))
    assert "collection_runs.status = 'running'" in in_flight, in_flight


def test_postgres_running_runs_use_the_status_index_even_with_a_generic_plan(client):
    """실제 PostgreSQL: 두 인덱스가 유효하게 있고 쓰지 않는 인덱스는 없으며, prepared statement의 generic plan도
    실행 중 행을 `ix_collection_runs_status_id`로 읽는다(literal이 아니면 기본키를 끝까지 훑는다). 드문 trigger의 마지막 시작은
    `started_at`을 거꾸로 훑으며 다른 trigger를 거르지 않고 `ix_collection_runs_trigger_started` 한 항목을 읽는다."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL 계획을 본다")
    start = datetime(2026, 11, 1, tzinfo=UTC)

    async def run():
        async with engine.begin() as connection:
            names = list(PRESENT) + list(ABSENT)
            rows = (await connection.execute(sa.text(
                "SELECT c.relname, i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = ANY(:names)"), {"names": names})).all()
            assert dict(rows) == {name: True for name in PRESENT}
            await connection.execute(sa.insert(CollectionRun), [
                {"started_at": start + timedelta(minutes=i), "status": "running" if i == 2999 else "success",
                 "trigger": "dagster_forest_points" if i in (10, 20, 30) else "dagster_forest" if i % 2
                 else "forest_dagster_fuel", "orchestrator_run_id": f"r{i}"}
                for i in range(3000)
            ])
            await connection.exec_driver_sql("ANALYZE collection_runs")
            await connection.exec_driver_sql("SET LOCAL plan_cache_mode = force_generic_plan")
            await connection.exec_driver_sql(
                "PREPARE hot_scan_reconcile(int, int) AS SELECT id FROM collection_runs WHERE id > $1 "
                "AND status = 'running' AND orchestrator_run_id IS NOT NULL ORDER BY id LIMIT $2")
            plan = "\n".join(row[0] for row in (await connection.exec_driver_sql(
                "EXPLAIN EXECUTE hot_scan_reconcile(0, 100)")).all())
            await connection.exec_driver_sql("DEALLOCATE hot_scan_reconcile")
            assert "ix_collection_runs_status_id" in plan, plan
            latest = "\n".join(row[0] for row in (await connection.exec_driver_sql(
                "EXPLAIN SELECT started_at FROM collection_runs WHERE trigger = 'dagster_forest_points' "
                "ORDER BY started_at DESC LIMIT 1")).all())
            assert "ix_collection_runs_trigger_started" in latest, latest
    asyncio.run(run())
