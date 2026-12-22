"""`0001_initial` 하나로 만든 스키마: 모델과 같은지, 모델에 없는 성질이 있는지, 내렸다 다시 올릴 수 있는지."""
from __future__ import annotations

import asyncio
import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.db.session import ALEMBIC_HEAD
from app.models import Base

BACKEND = Path(__file__).parents[1]

COLUMNS = """SELECT c.relname, a.attname, format_type(a.atttypid, a.atttypmod), a.attnotnull, a.attidentity, a.attgenerated,
    CASE WHEN a.attgenerated <> '' THEN pg_get_expr(d.adbin, d.adrelid) END
  FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid LEFT JOIN pg_attrdef d ON d.adrelid = c.oid AND d.adnum = a.attnum
  WHERE c.relnamespace = CAST(:schema AS regnamespace) AND c.relkind IN ('r', 'p') AND a.attnum > 0 AND NOT a.attisdropped"""
INDEXES = """SELECT c.relname, regexp_replace(pg_get_indexdef(i.indexrelid), '(public|model)\\.', '', 'g')
  FROM pg_index i JOIN pg_class c ON c.oid = i.indrelid WHERE c.relnamespace = CAST(:schema AS regnamespace)"""
CONSTRAINTS = """SELECT c.relname, k.conname, regexp_replace(pg_get_constraintdef(k.oid), '(public|model)\\.', '', 'g')
  FROM pg_constraint k JOIN pg_class c ON c.oid = k.conrelid
  WHERE k.connamespace = CAST(:schema AS regnamespace) AND k.contype <> 'n'"""


def _alembic(url: str | None, *arguments: str) -> str:
    env = {**os.environ, **({"DATABASE_URL": url} if url else {})}
    result = subprocess.run([sys.executable, "-m", "alembic", *arguments], cwd=BACKEND, env=env, text=True,
                            capture_output=True, timeout=120, check=False)
    assert result.returncode == 0, result.stderr[-2000:]
    return result.stdout


@pytest.fixture(scope="module")
def empty_database_url():
    """빈 임시 DB. 시험이 끝나면 지운다."""
    url = os.getenv("TEST_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.skip("실제 PostgreSQL에서 스키마를 만든다")
    assert os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") == "1"
    name = "schema_" + uuid4().hex

    async def admin(statement):
        engine = create_async_engine(url, poolclass=NullPool, isolation_level="AUTOCOMMIT")
        try:
            async with engine.connect() as connection:
                await connection.execute(sa.text(statement))
        finally:
            await engine.dispose()

    asyncio.run(admin(f'CREATE DATABASE "{name}"'))
    try:
        yield make_url(url).set(database=name).render_as_string(hide_password=False)
    finally:
        asyncio.run(admin(f'DROP DATABASE "{name}" WITH (FORCE)'))


def _query(url, *statements, prepare=None):
    async def run():
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.begin() as connection:
                if prepare:
                    await prepare(connection)
                return [{tuple(row) for row in await connection.execute(sa.text(sql), parameters)}
                        for sql, parameters in statements]
        finally:
            await engine.dispose()
    return asyncio.run(run())


#: 확장이 만든 것을 뺀, 이 저장소가 만든 것 전부.
OWN_OBJECTS = """SELECT 'relation', c.relname::text FROM pg_class c WHERE c.relnamespace = 'public'::regnamespace
    AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = c.oid AND d.deptype = 'e')
  UNION ALL SELECT 'function', p.proname::text FROM pg_proc p WHERE p.pronamespace = 'public'::regnamespace
    AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
  UNION ALL SELECT 'schema', nspname::text FROM pg_namespace WHERE nspname = 'ops_console'"""


def test_upgrade_downgrade_to_empty_and_upgrade_again(empty_database_url):
    _alembic(empty_database_url, "upgrade", "head")
    first, = _query(empty_database_url, (OWN_OBJECTS, {}))
    assert ("relation", "source_features") in first and ("schema", "ops_console") in first
    _alembic(empty_database_url, "downgrade", "base")
    left, = _query(empty_database_url, (OWN_OBJECTS, {}))
    assert left == {("relation", "alembic_version"), ("relation", "alembic_version_pkc")}
    _alembic(empty_database_url, "upgrade", "head")
    again, version = _query(empty_database_url, (OWN_OBJECTS, {}), ("SELECT version_num FROM alembic_version", {}))
    assert again == first and version == {(ALEMBIC_HEAD,)}


def test_schema_equals_the_models_including_index_and_check_definitions(empty_database_url):
    """`alembic check`가 비교하지 않는 부분 인덱스 조건·INCLUDE·CHECK 식·계산 열까지 모델의 `create_all`과 같다."""
    # 분할 부모는 뺀다. ORM은 `id`를 식별자로 쓰지만 분할 표에는 `id` 기본키가 없다(`test_highway_traffic_partition.py`가 본다).
    tables = [table for table in Base.metadata.sorted_tables if table.name != "highway_traffic_snapshots"]
    _alembic(empty_database_url, "upgrade", "head")

    async def create_models(connection):
        await connection.execute(sa.text("DROP SCHEMA IF EXISTS model CASCADE"))
        await connection.execute(sa.text("CREATE SCHEMA model"))
        await connection.execute(sa.text("SET LOCAL search_path = model"))
        await connection.run_sync(lambda sync: Base.metadata.create_all(sync, tables=tables, checkfirst=False))
        await connection.execute(sa.text("SET LOCAL search_path = public"))

    results = _query(empty_database_url, *((sql, {"schema": schema}) for sql in (COLUMNS, INDEXES, CONSTRAINTS)
                                           for schema in ("public", "model")), prepare=create_models)
    names = {table.name for table in tables}
    for migrated, model in zip(results[::2], results[1::2]):
        migrated = {row for row in migrated if row[0] in names}
        assert migrated - model == set() and model - migrated == set()


def test_storage_options_that_models_do_not_declare(empty_database_url):
    """갱신이 잦은 표의 fillfactor와 큰 이력 표의 autovacuum 기준. 출처 표시용 실행 id에는 FK를 두지 않는다."""
    _alembic(empty_database_url, "upgrade", "head")
    options, sources = _query(
        empty_database_url,
        ("SELECT relname::text, array_to_string(reloptions, ',') FROM pg_class "
         "WHERE relnamespace = 'public'::regnamespace AND reloptions IS NOT NULL AND relkind = 'r'", {}),
        ("SELECT conrelid::regclass::text FROM pg_constraint WHERE contype = 'f' "
         "AND confrelid = 'public.collection_runs'::regclass", {}))
    assert options == {
        ("fuel_latest_prices", "fillfactor=50"),
        ("highway_traffic_current", "fillfactor=70"),
        ("fuel_price_snapshots", "autovacuum_vacuum_scale_factor=0.02,autovacuum_vacuum_insert_scale_factor=0.02,"
                                 "autovacuum_analyze_scale_factor=0.02"),
    }
    assert sources == {("raw_api_responses",)}


def test_offline_script_is_one_transaction():
    """운영자가 `alembic upgrade --sql`로 미리 볼 수 있다. 전부 한 transaction이라 중간에 실패하면 아무것도 남지 않는다."""
    url = os.getenv("TEST_DATABASE_URL", "")
    if not url.startswith("postgresql"):
        pytest.skip("PostgreSQL 스크립트를 만든다")
    script = _alembic(url, "upgrade", "head", "--sql")
    assert script.count("BEGIN;") == 1 and script.count("COMMIT;") == 1 and "CONCURRENTLY" not in script
    assert f"VALUES ('{ALEMBIC_HEAD}')" in script
