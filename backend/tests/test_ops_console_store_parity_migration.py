"""0070(common 1.7.0 ops-store 패치)의 PostgreSQL 왕복: downgrade는 공용 `store_patch_downgrade_sql`(common #254)이다.

- downgrade → 0067(dev10) 모양: 운영자 확정 열·제약·대상 이력 색인이 없고 dev10 열(`resolved_by`·`resolved_request_id`)은 남는다.
- 다시 upgrade → 1.7.0 모양. downgrade는 운영자 확정 행이 있으면 SQLSTATE 55000으로 거절하고 아무것도 바꾸지 않는다.
모든 변경은 전용 시험 DB의 한 트랜잭션 안에서 하고 rollback한다.
"""

from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy.exc import DBAPIError

REVISION = "0070_ops_console_store_parity"


def _migration():
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    return ScriptDirectory.from_config(config).get_revision(REVISION).module


def _step(connection, action):
    with Operations.context(MigrationContext.configure(connection)):
        action()


async def _shape(connection) -> dict:
    columns = set((await connection.execute(sa.text(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = 'ops_console' AND table_name = 'ops_action'"))).scalars())
    indexes = set((await connection.execute(sa.text(
        "SELECT indexname FROM pg_indexes WHERE schemaname = 'ops_console' AND tablename = 'ops_action'"))).scalars())
    constraints = dict((await connection.execute(sa.text(
        "SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint "
        "WHERE conrelid = 'ops_console.ops_action'::regclass"))).all())
    guard = await connection.scalar(sa.text("SELECT prosrc FROM pg_proc WHERE oid = 'ops_console.ops_action_guard'::regproc"))
    return {"columns": columns, "indexes": indexes, "constraints": constraints, "guard": guard}


def _insert_operator_resolved(action_id: str) -> sa.TextClause:
    return sa.text(
        "INSERT INTO ops_console.ops_action (actor, action_id, action, target_kind, target_id, tier, "
        "request_fingerprint, state, result, resolved_by, resolution_actor, resolution_reason) VALUES "
        f"('pytest', '{action_id}', 'run.cancel', 'run', 'run-1', 1, 'fp', 'done', 'accepted', "
        "'operator', 'ops-admin', '운영자가 적용을 확인했다')"
    )


def test_0070_round_trip_uses_common_downgrade(client):
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL 0070 왕복 검증")
    migration = _migration()

    async def check():
        async with engine.connect() as connection:
            transaction = await connection.begin()
            try:
                current = await _shape(connection)
                assert {"resolution_actor", "resolution_reason"} <= current["columns"]
                assert "ops_action_target_idx" in current["indexes"]

                await connection.run_sync(_step, migration.downgrade)
                old = await _shape(connection)
                assert not {"resolution_actor", "resolution_reason"} & old["columns"]
                assert {"resolved_by", "resolved_request_id"} <= old["columns"]  # 0067(dev10) 열은 남는다
                assert "ops_action_target_idx" not in old["indexes"]
                assert "ops_action_operator_resolution" not in old["constraints"]
                assert old["constraints"]["ops_action_resolved_by_check"] == "CHECK ((resolved_by = 'requery'::text))"
                assert "resolution_actor" not in old["guard"]
                assert old["indexes"] == current["indexes"] - {"ops_action_target_idx"}

                await connection.run_sync(_step, migration.upgrade)
                again = await _shape(connection)
                assert again["columns"] == current["columns"] and again["indexes"] == current["indexes"]
                assert again["constraints"] == current["constraints"] and again["guard"] == current["guard"]

                # 운영자 확정 행이 있으면 감사 기록을 잃으므로 거절한다(55000) — 아무것도 바꾸지 않는다.
                await connection.execute(_insert_operator_resolved("018f6b2e-7c1a-7d3e-9a4b-2f1c0e5d8a90"))
                savepoint = await connection.begin_nested()
                with pytest.raises(DBAPIError) as refused:
                    await connection.run_sync(_step, migration.downgrade)
                await savepoint.rollback()
                assert getattr(refused.value.orig, "sqlstate", None) == "55000"
                assert (await _shape(connection))["columns"] == current["columns"]
            finally:
                await transaction.rollback()

    client.portal.call(check)
