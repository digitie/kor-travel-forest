"""서로 다른 수집기의 상태 쓰기가 서로를 기다리지 않는다.

수집기는 상태를 쓴 뒤 저장을 이어 가는 긴 transaction을 연다. 그동안 다른 수집기의 상태 UPDATE가 세션 `lock_timeout`에
걸리지 않아야 한다. 상태 표에는 다른 행을 잠그는 문장 trigger가 없다.
"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import text

from app.core.config import Settings
from app.db.session import create_engine_and_session_factory


@pytest.fixture
def pg(test_settings: Settings) -> Settings:
    if not test_settings.database_url.startswith("postgresql"):
        pytest.skip("실제 PostgreSQL 행 잠금")
    return test_settings


def test_other_collectors_state_write_does_not_wait_for_an_open_state_transaction(pg) -> None:
    async def run():
        engine, factory = create_engine_and_session_factory(pg.database_url, collector=True)
        try:
            async with factory() as setup:
                await setup.execute(text(
                    "INSERT INTO forest_collection_states (source, updated_at) VALUES "
                    "('krmount_points', now()), ('krforest_recreation_forests', now())"))
                await setup.commit()
            holder = factory()
            try:
                # 숲길 지점 저장 transaction: 상태를 쓴 뒤 저장을 마칠 때까지 commit하지 않는다.
                await holder.execute(text(
                    "UPDATE forest_collection_states SET last_success_at = now() WHERE source = 'krmount_points'"))
                async with factory() as other:
                    await other.execute(text("SET LOCAL lock_timeout = '200ms'"))
                    # 휴양림 결과 기록: 다른 source 행이라 기다리지 않는다.
                    await other.execute(text(
                        "UPDATE forest_collection_states SET updated_at = now() WHERE source = 'krforest_recreation_forests'"))
                    await other.execute(text(
                        "INSERT INTO forest_collection_states (source, updated_at) VALUES ('krmount_courses', now())"))
                    await other.commit()
            finally:
                await holder.rollback()
                await holder.close()
            async with factory() as check:
                triggers = await check.scalar(text(
                    "SELECT count(*) FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                    "WHERE c.relnamespace = 'public'::regnamespace AND NOT t.tgisinternal"))
        finally:
            await engine.dispose()
        return triggers

    assert asyncio.run(run()) == 0
