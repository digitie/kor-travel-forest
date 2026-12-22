"""실행 중 수집 실행 조회의 인덱스."""
import asyncio
from datetime import UTC, datetime, timedelta

import pytest
import sqlalchemy as sa
from app.models import COLLECTION_RUN_RUNNING, CollectionRun
from sqlalchemy import select
from sqlalchemy.dialects import postgresql

INDEX = "ix_collection_runs_status_id"


def _postgres_sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.asyncpg.dialect(), compile_kwargs={"render_postcompile": True}))


def test_running_status_is_a_sql_literal_not_a_bind_parameter():
    """generic plan에서도 `status = 'running'`의 선택도를 통계로 알도록 값이 SQL에 박힌다."""
    reconcile = select(CollectionRun.id).where(CollectionRun.id > 0, CollectionRun.status == COLLECTION_RUN_RUNNING)
    rendered = _postgres_sql(reconcile)
    assert "collection_runs.status = 'running'" in rendered, rendered


def test_postgres_running_runs_use_the_status_index_even_with_a_generic_plan(client):
    """실제 PostgreSQL: prepared statement의 generic plan도 실행 중 행을 `ix_collection_runs_status_id`로 읽는다
    (literal이 아니면 기본키를 끝까지 훑는다)."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL 계획을 본다")
    start = datetime(2026, 11, 1, tzinfo=UTC)

    async def run():
        async with engine.begin() as connection:
            await connection.execute(sa.insert(CollectionRun), [
                {"started_at": start + timedelta(minutes=i), "status": "running" if i == 2999 else "success",
                 "trigger": "dagster_trail_point" if i % 2 else "dagster_mountain_course", "orchestrator_run_id": f"r{i}"}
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
            assert INDEX in plan, plan

    asyncio.run(run())
