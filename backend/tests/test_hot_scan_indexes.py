"""0053: 실행 중 수집 실행 조회의 인덱스와 고속도로 스냅샷의 쓰지 않는 인덱스 정리."""
import asyncio
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from app.models import COLLECTION_RUN_RUNNING, CollectionRun
from app.services.forest_collection import fuel_runs_in_flight
from sqlalchemy import select
from alembic.config import Config
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory
from sqlalchemy.dialects import postgresql

REVISION = "0053_hot_scan_indexes"
PREVIOUS = "0052_run_field_completeness"
CREATED = {
    "ix_collection_runs_status_id": "collection_runs (status, id)",
    "ix_collection_runs_trigger_started": "collection_runs (trigger, started_at)",
}
DROPPED = ("ix_highway_traffic_conzone_observed", "ix_highway_traffic_route_observed")


def _offline_sql(start, end, direction="upgrade"):
    """env.py 오프라인 분기와 같은 설정으로 PostgreSQL SQL 스크립트를 문장 목록으로 만든다(test_fuel_statistics_history와 같다)."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    script = ScriptDirectory.from_config(config)
    buffer = io.StringIO()
    planner = script._upgrade_revs if direction == "upgrade" else script._downgrade_revs
    with EnvironmentContext(config, script, fn=lambda _rev, _context: planner(end, start), as_sql=True,
                            starting_rev=start, destination_rev=end) as context:
        context.configure(dialect_name="postgresql", output_buffer=buffer, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
    statements = []
    for part in buffer.getvalue().split(";\n"):
        statement = "\n".join(line for line in part.splitlines() if not line.startswith("--")).strip()
        if statement:
            statements.append(statement)
    return statements


def _postgres_sql(statement) -> str:
    return str(statement.compile(dialect=postgresql.asyncpg.dialect(), compile_kwargs={"render_postcompile": True}))


def test_running_status_is_a_sql_literal_not_a_bind_parameter():
    """generic plan에서도 `status = 'running'`의 선택도를 통계로 알도록 값이 SQL에 박힌다."""
    reconcile = select(CollectionRun.id).where(CollectionRun.id > 0, CollectionRun.status == COLLECTION_RUN_RUNNING)
    rendered = _postgres_sql(reconcile)
    assert "collection_runs.status = 'running'" in rendered, rendered
    in_flight = _postgres_sql(select(CollectionRun.id).where(fuel_runs_in_flight("forest_dagster_fuel")))
    assert "collection_runs.status = 'running'" in in_flight, in_flight


def test_offline_upgrade_creates_and_drops_concurrently_outside_the_transaction_and_guards_the_version():
    statements = _offline_sql(PREVIOUS, REVISION)
    commit = statements.index("COMMIT")
    begin = statements.index("BEGIN", commit)
    # transaction 안: 만들 인덱스의 invalid 잔재만 이름을 바꾼다.
    renames = statements[commit - 2:commit]
    for rename, name in zip(renames, CREATED):
        assert rename.startswith("DO $$") and "NOT indisvalid" in rename and f"RENAME TO {name}_invalid" in rename
    outside = statements[commit + 1:begin]
    assert outside[:2] == ["SET lock_timeout = '60s'", "SET statement_timeout = '300s'"]
    assert outside[-2:] == ["RESET statement_timeout", "RESET lock_timeout"]
    expected = []
    for name, definition in CREATED.items():
        expected += [f"DROP INDEX CONCURRENTLY IF EXISTS {name}_invalid",
                     f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {name} ON {definition}"]
    expected += [f"DROP INDEX CONCURRENTLY IF EXISTS {name}" for name in DROPPED]
    assert outside[2:-2] == expected
    # 다시 transaction 안: 만든 인덱스가 없거나 invalid이거나 지울 인덱스가 남았으면 버전을 올리지 않는다.
    guards = statements[begin + 1:begin + 1 + len(CREATED) + len(DROPPED)]
    assert all(guard.startswith("DO $$") and "RAISE EXCEPTION" in guard for guard in guards)
    for guard, name in zip(guards, [*CREATED, *DROPPED]):
        assert f"'{name}'" in guard
    assert statements[begin + 1 + len(guards)] == (
        f"UPDATE alembic_version SET version_num='{REVISION}' WHERE alembic_version.version_num = '{PREVIOUS}'")


def test_offline_downgrade_restores_the_dropped_indexes_concurrently():
    statements = _offline_sql(REVISION, PREVIOUS, "downgrade")
    for name in CREATED:
        assert f"DROP INDEX CONCURRENTLY IF EXISTS {name}" in statements
    assert ("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_highway_traffic_conzone_observed "
            "ON highway_traffic_snapshots (conzone_id, observed_at)") in statements
    assert ("CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_highway_traffic_route_observed "
            "ON highway_traffic_snapshots (route_no, observed_at)") in statements


def test_postgres_running_runs_use_the_status_index_even_with_a_generic_plan(client):
    """실제 PostgreSQL: head schema에 새 인덱스가 유효하게 있고 지운 인덱스는 없으며, prepared statement의 generic plan도
    실행 중 행을 `ix_collection_runs_status_id`로 읽는다(literal이 아니면 기본키를 끝까지 훑는다). 드문 trigger의 마지막 시작은
    `started_at`을 거꾸로 훑으며 다른 trigger를 거르지 않고 `ix_collection_runs_trigger_started` 한 항목을 읽는다."""
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("실제 PostgreSQL 계획을 본다")
    start = datetime(2026, 11, 1, tzinfo=UTC)

    async def run():
        async with engine.begin() as connection:
            names = list(CREATED) + list(DROPPED)
            rows = (await connection.execute(sa.text(
                "SELECT c.relname, i.indisvalid FROM pg_index i JOIN pg_class c ON c.oid = i.indexrelid "
                "WHERE c.relname = ANY(:names)"), {"names": names})).all()
            assert dict(rows) == {name: True for name in CREATED}
            await connection.execute(sa.insert(CollectionRun), [
                {"started_at": start + timedelta(minutes=i), "status": "running" if i == 2999 else "success",
                 "trigger": "dagster_maritime" if i in (10, 20, 30) else "dagster_airport" if i % 2
                 else "forest_dagster_highway", "orchestrator_run_id": f"r{i}"}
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
                "EXPLAIN SELECT started_at FROM collection_runs WHERE trigger = 'dagster_maritime' "
                "ORDER BY started_at DESC LIMIT 1")).all())
            assert "ix_collection_runs_trigger_started" in latest, latest
    asyncio.run(run())
