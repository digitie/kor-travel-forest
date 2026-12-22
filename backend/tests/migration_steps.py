"""한 connection의 transaction 안에서 Alembic을 정해진 revision까지 올리거나 내리는 시험 도구."""
import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.config import Config
from alembic.runtime.environment import EnvironmentContext
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

#: 0073은 표를 지우고 되돌리지 않는다. 그 이전 revision으로 내리는 시험은 여기까지만 올린 임시 DB에서 돈다.
LAST_REVERSIBLE = "0072_mobility"


@pytest.fixture
def reversible_database_url(test_settings):
    """`LAST_REVERSIBLE`까지 올린 빈 임시 DB의 URL. 시험이 끝나면 지운다."""
    if not test_settings.database_url.startswith("postgresql"):
        pytest.skip("PostgreSQL 전용 마이그레이션 검증")
    name = "migration_" + uuid4().hex
    url = make_url(test_settings.database_url).set(database=name).render_as_string(hide_password=False)

    async def admin(statement):
        engine = create_async_engine(test_settings.database_url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                await connection.execute(text(statement))
        finally:
            await engine.dispose()

    asyncio.run(admin(f'CREATE DATABASE "{name}"'))
    try:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", LAST_REVERSIBLE],
                       cwd=Path(__file__).parents[1], env={**os.environ, "DATABASE_URL": url}, check=True, timeout=120)
        yield url
    finally:
        asyncio.run(admin(f'DROP DATABASE "{name}" WITH (FORCE)'))


def _step(connection, direction, target):
    """실제 Alembic step/version 갱신을 호출한 connection의 transaction 안에서 수행한다."""
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    script = ScriptDirectory.from_config(config)
    planner = script._downgrade_revs if direction == "downgrade" else script._upgrade_revs
    with EnvironmentContext(config, script, fn=lambda revision, _: planner(target, revision),
                            destination_rev=target) as context:
        context.configure(connection=connection, transactional_ddl=True, transaction_per_migration=False)
        context.run_migrations()


def _engine(url):
    return create_async_engine(url, poolclass=NullPool,
                              connect_args={"command_timeout": 15})
