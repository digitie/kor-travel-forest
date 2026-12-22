from __future__ import annotations

import asyncio
import re
from logging.config import fileConfig

from alembic import context
from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from app.core.config import get_settings
from app.models import Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def include_object(_object, name: str, type_: str, _reflected: bool, _compare_to) -> bool:
    return True


#: 고속도로 관측 이력의 분할(0056). 분할 부모 `highway_traffic_snapshots`만 ORM 모델과 비교한다.
HIGHWAY_TRAFFIC_PARTITION = re.compile(r"highway_traffic_snapshots_(?:legacy|p\d{8})")


def include_name(name: str | None, type_: str, _parent_names) -> bool:
    return not (type_ == "table" and name is not None and HIGHWAY_TRAFFIC_PARTITION.fullmatch(name))


def normalized_database_url(value: str) -> str:
    if value.startswith("postgres://"):
        return "postgresql+asyncpg://" + value.removeprefix("postgres://")
    if value.startswith("postgresql://"):
        return "postgresql+asyncpg://" + value.removeprefix("postgresql://")
    return value


def run_migrations_offline() -> None:
    context.configure(
        url=normalized_database_url(get_settings().database_url),
        target_metadata=target_metadata,
        include_object=include_object,
        include_name=include_name,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    # 버전마다 따로 commit한다(그 버전의 `alembic_version` 갱신과 함께). 한 transaction으로 여러 버전을 올리면 뒤 버전이
    # 실패했을 때 앞 버전의 표지까지 되돌아가, 이미 autocommit 단계로 끝난 앞 버전(0059의 CLUSTER 등)을 다시 실행했다.
    context.configure(connection=connection, target_metadata=target_metadata, include_object=include_object,
                      include_name=include_name, transaction_per_migration=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    settings = get_settings()
    connectable = async_engine_from_config(
        {"sqlalchemy.url": normalized_database_url(settings.database_url)},
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await connectable.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
