"""0056: 고속도로 관측 이력 하루 범위 분할·보존 정리(`app.services.highway_retention`, `highway_retention_job`)."""
from __future__ import annotations

import asyncio
import importlib.util
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from dagster import DagsterInstance
from sqlalchemy import select, update

from incident_fixtures import seed_incident_history

from app.core.time_utils import now_utc
from app.dagster import definitions as module
from app.models import (
    HighwayIncident, HighwayIncidentSnapshot,
    HighwayTrafficCurrent,
    HighwayTrafficCurrentState,
    HighwayTrafficSnapshot,
    RawApiResponse,
)
from app.services import highway_retention as retention
from app.services.forest_collection import TRAFFIC_SOURCE, ForestCollectionService
from test_traffic_current import _execute, _flow, replace
from test_traffic_statistics_split import ScriptedTrafficProvider, _iso, _make_due

DAY = timedelta(days=1)


def test_model_declares_range_partitioning_without_foreign_keys_to_or_from_the_history():
    table = HighwayTrafficSnapshot.__table__
    assert table.dialect_options["postgresql"]["partition_by"] == "RANGE (observed_at)"
    assert not table.foreign_keys and not HighwayTrafficCurrent.__table__.c.snapshot_id.foreign_keys
    assert {index.name for index in table.indexes} == {
        "ix_highway_traffic_statistics_observed", "ix_highway_traffic_statistics_route_observed"}


def test_alembic_compares_only_the_partitioned_parent():
    spec = importlib.util.spec_from_file_location("_env_probe", Path(__file__).parents[1] / "alembic" / "env.py")
    source = spec.loader.get_source("_env_probe")
    namespace: dict = {}
    # env.py는 import 시 migration을 실행하므로 판정 함수만 떼어 평가한다.
    start = source.index("HIGHWAY_TRAFFIC_PARTITION")
    exec("import re\n" + source[start:source.index("def normalized_database_url")], namespace)
    include = namespace["include_name"]
    for name in ("highway_traffic_snapshots_legacy", "highway_traffic_snapshots_p20261205"):
        assert include(name, "table", {}) is False
    for name in ("highway_traffic_snapshots", "highway_traffic_current", "highway_traffic_snapshots_px"):
        assert include(name, "table", {}) is True
    assert include("highway_traffic_snapshots_p20261205", "index", {}) is True


def test_partition_names_and_days_are_utc():
    kst = datetime(2026, 12, 5, 8, 59, tzinfo=UTC).astimezone(__import__("zoneinfo").ZoneInfo("Asia/Seoul"))
    assert retention.utc_day(kst) == datetime(2026, 12, 5, tzinfo=UTC)
    assert retention.partition_name(kst) == "highway_traffic_snapshots_p20261205"
    assert retention.PARTITION_NAME.fullmatch("highway_traffic_snapshots_legacy")
    assert not retention.PARTITION_NAME.fullmatch("highway_traffic_snapshots_p2026120")


def test_settings_keep_history_longer_than_the_api_windows(test_settings):
    assert test_settings.highway_traffic_retention_days == 35 and test_settings.highway_incident_retention_days == 100
    field = type(test_settings).model_fields
    # 공개 소통 이력 최대 30일, 통계(돌발 원본을 읽는다) 최대 90일보다 짧게 둘 수 없다.
    assert any(getattr(m, "ge", None) == 31 for m in field["highway_traffic_retention_days"].metadata)
    assert any(getattr(m, "ge", None) == 91 for m in field["highway_incident_retention_days"].metadata)


def _require_postgres(engine) -> None:
    if engine.dialect.name != "postgresql":
        pytest.skip("분할은 PostgreSQL에만 있다")


def test_postgres_head_schema_attaches_the_legacy_table_and_premade_days(client):
    engine = client.app.state.engine
    _require_postgres(engine)

    async def run():
        async with engine.connect() as connection:
            assert await retention.is_partitioned(connection)
            partitions = await retention.list_partitions(connection)
            legacy = [p for p in partitions if p.name == retention.LEGACY]
            assert len(legacy) == 1 and legacy[0].lower is None
            days = [p for p in partitions if p.name != retention.LEGACY]
            assert len(days) >= 7 and days[0].lower == legacy[0].upper
            assert all(b.lower == a.upper and b.upper - b.lower == DAY for a, b in zip(days, days[1:]))
            assert await connection.scalar(sa.text(
                "SELECT pg_get_serial_sequence('highway_traffic_snapshots', 'id')")) == "public.highway_traffic_snapshots_id_seq"
            assert await connection.scalar(sa.text(
                "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = 'uq_highway_traffic_snapshot' "
                "AND conrelid = 'highway_traffic_snapshots'::regclass")) == "UNIQUE (source, observed_at, identity_key)"
            assert await connection.scalar(sa.text(
                "SELECT count(*) FROM pg_constraint WHERE contype = 'f' AND (conrelid = 'highway_traffic_snapshots'::regclass "
                "OR confrelid = 'highway_traffic_snapshots'::regclass OR confrelid = 'highway_traffic_snapshots_legacy'::regclass)"
            )) == 0
            lower, upper = await retention.storable_range(connection)
            assert lower is None and upper == days[-1].upper
    asyncio.run(run())


def test_postgres_partition_maintenance_creates_ahead_and_drops_expired_days(client):
    """별도 schema의 같은 모양 분할 표(search_path)로: 빠진 하루 분할을 붙이고, 보존 경계 이하의 분할(MINVALUE 기존 표 포함)만
    떼어 지운다. 이름 모양이 다른 분할은 건드리지 않는다."""
    engine = client.app.state.engine
    _require_postgres(engine)
    day0 = datetime(2099, 1, 10, tzinfo=UTC)

    async def run():
        connection = await engine.connect()
        connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
        try:
            await connection.exec_driver_sql("DROP SCHEMA IF EXISTS hwret CASCADE")
            await connection.exec_driver_sql("CREATE SCHEMA hwret")
            await connection.exec_driver_sql("SET search_path = hwret")
            await connection.exec_driver_sql(
                "CREATE TABLE highway_traffic_snapshots (LIKE public.highway_traffic_snapshots INCLUDING DEFAULTS) "
                "PARTITION BY RANGE (observed_at)")
            await connection.exec_driver_sql(
                "ALTER TABLE highway_traffic_snapshots ADD CONSTRAINT uq UNIQUE (source, observed_at, identity_key)")
            await connection.exec_driver_sql(
                "CREATE TABLE highway_traffic_snapshots_legacy PARTITION OF highway_traffic_snapshots "
                "FOR VALUES FROM (MINVALUE) TO ('2099-01-09T00:00:00+00:00')")
            await connection.exec_driver_sql(
                "CREATE TABLE other_partition PARTITION OF highway_traffic_snapshots "
                "FOR VALUES FROM ('2099-01-09T00:00:00+00:00') TO ('2099-01-10T00:00:00+00:00')")
            ensured = await retention.ensure_partitions(connection, now=day0 + timedelta(hours=5), premake_days=3)
            assert ensured == {"created_partitions": ["highway_traffic_snapshots_p20990110", "highway_traffic_snapshots_p20990111",
                                                      "highway_traffic_snapshots_p20990112"], "partition_errors": []}
            again = await retention.ensure_partitions(connection, now=day0, premake_days=3)
            assert again["created_partitions"] == [] and again["partition_errors"] == []
            await connection.exec_driver_sql(
                "INSERT INTO highway_traffic_snapshots (source, identity_key, observed_at, collected_at) VALUES "
                "('s', 'a', '2098-12-01T00:00:00Z', now()), ('s', 'a', '2099-01-10T01:00:00Z', now()), "
                "('s', 'a', '2099-01-11T01:00:00Z', now())")
            # 인덱스는 부모 정의대로 새 분할에도 붙는다.
            assert await connection.scalar(sa.text(
                "SELECT count(*) FROM pg_index WHERE indrelid = 'hwret.highway_traffic_snapshots_p20990111'::regclass "
                "AND indisunique")) == 1
            # 전환 시각이 지난 기존 표는 autovacuum을 끈다(한 번만).
            assert await retention.freeze_closed_legacy(connection, now=day0 - 2 * DAY) is False
            assert await retention.freeze_closed_legacy(connection, now=day0) is True
            assert await retention.freeze_closed_legacy(connection, now=day0) is False
            assert "autovacuum_enabled=false" in await connection.scalar(sa.text(
                "SELECT array_to_string(reloptions, ',') FROM pg_class WHERE oid = 'hwret.highway_traffic_snapshots_legacy'::regclass"))
            # 떼었지만 지우지 못한 표·붙이지 못한 빈 표(부모에 없는 이름 모양 표)는 지운다. 다른 이름은 건드리지 않는다.
            await connection.exec_driver_sql(
                "CREATE TABLE highway_traffic_snapshots_p20990120 (LIKE highway_traffic_snapshots INCLUDING DEFAULTS)")
            await connection.exec_driver_sql(
                "CREATE TABLE highway_traffic_snapshots_scratch (LIKE highway_traffic_snapshots INCLUDING DEFAULTS)")
            assert await retention.drop_orphaned_partitions(connection) == {
                "dropped_partitions": ["highway_traffic_snapshots_p20990120"], "partition_errors": []}
            assert await connection.scalar(sa.text("SELECT to_regclass('hwret.highway_traffic_snapshots_scratch')")) is not None
            dropped = await retention.drop_expired_partitions(connection, cutoff=day0 + DAY)
            assert dropped == {"dropped_partitions": ["highway_traffic_snapshots_legacy", "highway_traffic_snapshots_p20990110"],
                               "partition_errors": []}
            names = [p.name for p in await retention.list_partitions(connection)]
            assert names == ["other_partition", "highway_traffic_snapshots_p20990111", "highway_traffic_snapshots_p20990112"]
            assert await connection.scalar(sa.text("SELECT count(*) FROM highway_traffic_snapshots")) == 1
            assert await connection.scalar(sa.text("SELECT to_regclass('hwret.highway_traffic_snapshots_legacy')")) is None
            lower, upper = await retention.storable_range(connection)
            assert lower == datetime(2099, 1, 9, tzinfo=UTC) and upper == datetime(2099, 1, 13, tzinfo=UTC)
        finally:
            await connection.exec_driver_sql("RESET search_path")
            await connection.exec_driver_sql("DROP SCHEMA IF EXISTS hwret CASCADE")
            await connection.close()
    asyncio.run(run())


@pytest.mark.parametrize("horizon_short", [False, True])
def test_collection_skips_observations_outside_the_attached_partitions(test_settings, monkeypatch, horizon_short):
    """분할 범위 밖(미리 만든 분할보다 먼 미래) 관측은 넣지 않고 센다(원본 응답 본문에는 남는다).

    분할이 충분하면(원천 시각 오류 몇 행) 그 행만 빼고 current를 갱신하고 실행은 성공이다. 분할 끝이 수집 시각에 가까우면(분할 유지
    실패) current는 마지막 정상 집합을 그대로 두고 실행은 부분 성공이다. 분할 표가 아니면(SQLite) 제한이 없다."""
    from app.services import forest_collection

    test_settings.forest_collection_enabled = True
    test_settings.forest_map_current_enabled = True
    if horizon_short:
        monkeypatch.setattr(forest_collection, "PARTITION_HORIZON_MARGIN", timedelta(days=3650))

    async def check(factory, engine):
        provider = ScriptedTrafficProvider()
        service = ForestCollectionService(test_settings, provider)
        base = await _flow()
        now = now_utc()
        live = replace(base, conzone_id="live", updated_at=_iso(now - timedelta(minutes=2)), speed=80.0)
        provider.items = (live,)
        async with factory() as session:
            assert (await service.collect(session, trigger="test", scope="highway"))["status"] in {
                "success", "partial_success"}
            generation = (await session.scalar(select(HighwayTrafficCurrentState))).generation
            await _make_due(session)
        provider.items = (
            replace(live, updated_at=_iso(now - timedelta(minutes=1)), speed=81.0),
            replace(base, conzone_id="far-future", updated_at=_iso(now + timedelta(days=365)), speed=50.0),
        )
        async with factory() as session:
            result = await service.collect(session, trigger="test", scope="highway")
        partitioned = engine.dialect.name == "postgresql"
        assert result["traffic_out_of_range_rows"] == (1 if partitioned else 0)
        assert result["traffic_expired_rows"] == 0
        async with factory() as session:
            stored = set((await session.scalars(select(HighwayTrafficSnapshot.conzone_id))).all())
            assert stored == ({"live"} if partitioned else {"live", "far-future"})
            body = await session.scalar(select(RawApiResponse.body_text).where(RawApiResponse.source == TRAFFIC_SOURCE)
                                        .order_by(RawApiResponse.id.desc()).limit(1))
            assert "far-future" in body
            current = {row.conzone_id: row for row in (await session.scalars(select(HighwayTrafficCurrent))).all()}
            state = await session.scalar(select(HighwayTrafficCurrentState))
        if partitioned and horizon_short:
            assert result["status"] == "partial_success" and result["isolated_rows"] == 1, result
            assert state.generation == generation and set(current) == {"live"} and current["live"].speed == 80.0
        elif partitioned:
            assert result["status"] == "success", result
            assert set(current) == {"live"} and current["live"].speed == 81.0 and state.generation != generation
        else:
            assert result["status"] == "success"

    _execute(test_settings, check)


def test_collection_updates_rows_by_the_natural_key_not_by_id(test_settings):
    """분할 부모에는 id 인덱스가 없다: 반복 관측 확인과 값 정정 UPDATE는 유일 키(source·observed_at·identity_key)로 찾는다."""
    test_settings.forest_collection_enabled = True

    async def check(factory, engine):
        provider = ScriptedTrafficProvider()
        service = ForestCollectionService(test_settings, provider)
        base = await _flow()
        observed = _iso(now_utc() - timedelta(minutes=2))
        provider.items = (replace(base, conzone_id="a", updated_at=observed, speed=80.0),
                          replace(base, conzone_id="b", updated_at=observed, speed=70.0))
        async with factory() as session:
            assert (await service.collect(session, trigger="test", scope="highway"))["status"] == "success"
        updates: list[str] = []

        def capture(_connection, _cursor, statement, _parameters, _context, _executemany):
            if statement.lstrip().upper().startswith("UPDATE HIGHWAY_TRAFFIC_SNAPSHOTS"):
                updates.append(statement)

        provider.items = (provider.items[0], replace(provider.items[1], speed=45.0))
        async with factory() as session:
            await _make_due(session)
        sa.event.listen(engine.sync_engine, "before_cursor_execute", capture)
        try:
            async with factory() as session:
                second = await service.collect(session, trigger="test", scope="highway")
        finally:
            sa.event.remove(engine.sync_engine, "before_cursor_execute", capture)
        assert second["status"] == "success"
        assert (second["traffic_changed_rows"], second["traffic_unchanged_rows"]) == (1, 1)
        # 반복 관측은 쓰지 않는다(0058). 값 정정 한 행만 유일 키 조건으로 UPDATE한다.
        assert len(updates) == 1
        for statement in updates:
            where = statement.split("WHERE", 1)[1]
            assert not re.search(r"highway_traffic_snapshots\.id(?!entity)", where), where
            assert "highway_traffic_snapshots.source" in where and "observed_at" in where and "identity_key" in where

    _execute(test_settings, check)


def test_prune_deletes_old_incidents_and_highway_raw_responses_in_batches(test_settings, monkeypatch):
    """돌발은 마지막 확인(collected_at)이 보존 기간보다 오래된 행만, 원본 응답은 고속도로 원천의 오래된 행만 지운다."""
    monkeypatch.setattr(retention, "RAW_RESPONSE_DELETE_BATCH", 2)
    monkeypatch.setattr(retention, "INCIDENT_DELETE_BATCH", 2)
    now = now_utc()

    async def check(factory, engine):
        old_traffic = now - timedelta(days=test_settings.highway_traffic_retention_days + 1)
        old_incident = now - timedelta(days=test_settings.highway_incident_retention_days + 1)
        async with factory() as session:
            await seed_incident_history(session, [
                dict(source="krex_traffic_incident", identity_key=key, observed_at=old_incident,
                     collected_at=old_incident)
                for key in ("old0", "old1", "old2", "ongoing")
            ])
            # 상태 행이 오래돼도 사건 행에서 재관측한 최신 상태 포인터는 남긴다.
            await session.execute(update(HighwayIncident).where(
                HighwayIncident.identity_key == "ongoing",
            ).values(last_seen_at=now))
            session.add_all([
                *[RawApiResponse(source=source, endpoint="e", status_code=200, body_text="{}", received_at=received,
                                 parse_status="received")
                  for source, received in (("krex_traffic_flow", old_traffic), ("krex_traffic_flow", old_traffic),
                                           ("krex_traffic_flow", old_traffic), ("krex_traffic_flow", now),
                                           ("krex_traffic_incident", old_traffic), ("krex_traffic_incident", old_incident),
                                           ("fixture_other", old_incident))],
            ])
            await session.commit()
            result = await retention.prune_highway_history(session, test_settings, now=now)
            assert result["deleted_incidents"] == result["deleted_incident_snapshots"] == 3
            assert result["deleted_raw_responses"] == 4 and result["complete"] is True
            assert (await session.scalars(select(HighwayIncident.identity_key))).all() == ["ongoing"]
            assert set((await session.scalars(select(HighwayIncidentSnapshot.identity_key))).all()) == {"ongoing"}
            remaining = sorted((await session.execute(select(RawApiResponse.source, RawApiResponse.received_at))).all())
            assert [source for source, _ in remaining] == ["fixture_other", "krex_traffic_flow", "krex_traffic_incident"]
            # 예산이 없으면 지우지 않고 미완료로 돌려준다(다음 날 이어 한다).
            ticks = iter([0.0, 10.0, 10.0, 10.0, 10.0])
            partial = await retention.prune_highway_history(session, test_settings, now=now, budget_seconds=1.0,
                                                            clock=lambda: next(ticks, 10.0))
            assert partial["complete"] is False and partial["deleted_raw_responses"] == 0

    _execute(test_settings, check)


def test_retention_job_runs_daily_in_the_realtime_group_and_fails_when_the_partition_horizon_is_short(monkeypatch):
    tags = module.definitions.get_job_def("highway_retention_job").tags
    assert tags["kortravelforest/run_group"] == module.REALTIME_RUN_GROUP == "realtime" and tags["dagster/priority"] == "0"
    assert int(tags["dagster/max_runtime"]) == 900 > module.HIGHWAY_RETENTION_BUDGET_SECONDS
    schedule = module.definitions.get_schedule_def("highway_retention_job_schedule")
    assert schedule.cron_schedule == "20 4 * * *" and schedule.execution_timezone == "Asia/Seoul"
    assert schedule.default_status.name == "RUNNING"

    def outcome(horizon_days: float, *, complete: bool = True):
        async def fake_run(_settings, action, *_args, **_kwargs):
            assert action is module.prune_highway_history
            return {"traffic_cutoff": "x", "incident_cutoff": "y", "partitioned": True, "partition_count": 9,
                    "partition_horizon": (datetime.now(UTC) + timedelta(days=horizon_days)).isoformat(),
                    "created_partitions": ["p1"], "dropped_partitions": [], "partition_errors": [] if complete else ["p: x"],
                    "deleted_incidents": 0, "deleted_incident_snapshots": 0, "deleted_raw_responses": 0, "complete": complete}

        monkeypatch.setattr(module, "_settings", lambda: None)
        monkeypatch.setattr(module, "_run_with_session", fake_run)
        with DagsterInstance.ephemeral() as instance:
            result = module.highway_retention_job.execute_in_process(instance=instance, raise_on_error=False)
            tag = instance.get_run_by_id(result.run_id).tags.get("kortravel/collection-outcome")
        return result.success, tag

    assert outcome(7) == (True, None)
    assert outcome(7, complete=False) == (True, "partial")
    assert outcome(1)[0] is False


def _migration(name: str = "0057_highway_partition_cutover"):
    spec = importlib.util.spec_from_file_location(f"_m{name[:4]}", Path(__file__).parents[1] / "alembic" / "versions" / f"{name}.py")
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_offline_bound_validates_without_a_statement_bound_and_waits_on_locks_briefly():
    from test_hot_scan_indexes import _offline_sql

    sql = " ;; ".join(_offline_sql("0055_highway_drop_raw_item", "0056_highway_partition_bound"))
    bound = _migration("0056_highway_partition_bound")
    add, validate = (sql.index(marker) for marker in ("NOT VALID'", "VALIDATE CONSTRAINT ck_highway_traffic_snapshots_legacy_bound"))
    assert sql.index("COMMIT") < sql.index("SET statement_timeout = 0") < add < validate < sql.index("UPDATE alembic_version")
    assert "set_config('lock_timeout', '5s', true)" in bound.ADD_BOUND and "lock_not_available" in bound.ADD_BOUND
    assert "interval '4 days'" in bound.ADD_BOUND
    assert "ATTACH" not in sql


def test_offline_cutover_drops_foreign_keys_first_then_cuts_over_within_a_short_statement():
    from test_hot_scan_indexes import _offline_sql

    sql = " ;; ".join(_offline_sql("0056_highway_partition_bound", "0057_highway_partition_cutover"))
    migration = _migration()
    fks = sql.index("DROP CONSTRAINT IF EXISTS highway_traffic_snapshots_collection_run_id_fkey")
    index = sql.index("DROP INDEX CONCURRENTLY IF EXISTS ix_highway_traffic_collection_run_id")
    cutover = sql.index("ATTACH PARTITION")
    assert fks < index < sql.index("SET statement_timeout = '30s'") < sql.index("SET lock_timeout = '5s'") < cutover
    assert cutover < sql.index("UPDATE alembic_version")
    # FK 삭제는 문장(transaction)마다 하나 — 첫 FK의 잠금을 둘째의 재시도 동안 쥐지 않는다.
    assert len(migration.DROP_FOREIGN_KEYS) == 2
    assert all("lock_not_available" in statement and statement.count("DROP CONSTRAINT") == 1
               for statement in migration.DROP_FOREIGN_KEYS)
    current = sql.index("DROP CONSTRAINT IF EXISTS highway_traffic_current_snapshot_id_fkey")
    assert current < sql.index(" ;; ", current) < fks
    # 전환 문장은 FK를 지우지 않고(앞 단계), 기존 표 인덱스 정의·FK 0을 확인한 뒤에만 이름을 바꾼다.
    assert "DROP CONSTRAINT" not in migration.CUTOVER
    assert migration.CUTOVER.index("정의가 기대와 다르다") < migration.CUTOVER.index("RENAME TO highway_traffic_snapshots_legacy")
    assert migration.CUTOVER.index("FK가 남았다") < migration.CUTOVER.index("RENAME TO highway_traffic_snapshots_legacy")
    assert "NOT VALID" in migration.MERGE_BACK and "CREATE INDEX ix_highway_traffic_collection_run_id" not in migration.MERGE_BACK
    assert "%" not in migration.REBOUND + migration.CUTOVER + migration.MERGE_BACK


def test_postgres_downgrade_merges_every_partition_back_and_upgrade_reattaches(client):
    """실제 PostgreSQL: downgrade는 하루 분할의 행까지 일반 표 하나로 모으고 FK를 되살린다. 같은 SQL로 다시 올리면 분할 표다."""
    engine = client.app.state.engine
    _require_postgres(engine)
    migration = _migration()

    async def run():
        connection = await engine.connect()
        connection = await connection.execution_options(isolation_level="AUTOCOMMIT")
        try:
            await connection.exec_driver_sql("SET lock_timeout = '10s'")
            first_day = [p for p in await retention.list_partitions(connection) if p.name != retention.LEGACY][0]
            await connection.execute(sa.insert(HighwayTrafficSnapshot), [
                {"source": "s", "identity_key": "old", "observed_at": datetime(2026, 1, 1, tzinfo=UTC),
                 "collected_at": datetime(2026, 1, 1, tzinfo=UTC)},
                {"source": "s", "identity_key": "new", "observed_at": first_day.lower + timedelta(hours=1),
                 "collected_at": first_day.lower}])
            await connection.exec_driver_sql(migration.MERGE_BACK)
            assert not await retention.is_partitioned(connection)
            assert set((await connection.scalars(select(HighwayTrafficSnapshot.identity_key))).all()) >= {"old", "new"}
            assert await connection.scalar(sa.text(
                "SELECT count(*) FROM pg_constraint WHERE contype = 'f' AND (conrelid = 'highway_traffic_snapshots'::regclass "
                "OR confrelid = 'highway_traffic_snapshots'::regclass)")) == 2
            assert await connection.scalar(sa.text(
                r"SELECT count(*) FROM pg_class WHERE relname ~ '^highway_traffic_snapshots_(legacy|p\d{8})$'")) == 0
            await connection.exec_driver_sql("DROP INDEX IF EXISTS ix_highway_traffic_collection_run_id")
            bound = _migration("0056_highway_partition_bound")
            await connection.exec_driver_sql(bound.ADD_BOUND)
            await connection.exec_driver_sql(bound.VALIDATE_BOUND)
            # downgrade가 되살린 FK가 남아 있으면 전환은 이름을 바꾸기 전에 멈춘다.
            with pytest.raises(sa.exc.DBAPIError, match="FK"):
                await connection.exec_driver_sql(migration.CUTOVER)
            assert not await retention.is_partitioned(connection)
            for statement in (*migration.DROP_FOREIGN_KEYS, migration.CUTOVER):
                await connection.exec_driver_sql(statement)
            assert await retention.is_partitioned(connection)
            partitions = await retention.list_partitions(connection)
            assert partitions[0].name == retention.LEGACY and partitions[0].upper > first_day.lower
            assert len(partitions) == 1 + migration.PREMAKE_DAYS
            assert set((await connection.scalars(select(HighwayTrafficSnapshot.identity_key))).all()) >= {"old", "new"}
        finally:
            await connection.close()
    asyncio.run(run())
