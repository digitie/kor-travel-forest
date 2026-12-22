from __future__ import annotations

import asyncio
from datetime import timedelta

from app.core.time_utils import now_utc, serialize_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.models import (
    CollectionRun,
    HighwayTrafficCurrent,
    HighwayTrafficCurrentState,
    HighwayTrafficSnapshot,
)
from app.services import traffic_current
from app.services.traffic_current import fetch_snapshots_by_key, update_traffic_current
from app.services.forest_collection import TRAFFIC_SOURCE, ForestCollectionService
from sqlalchemy import event, select
from test_forest_collection import FakeForestProvider


def _execute(settings, function):
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run():
        await init_database(engine)
        try:
            await function(factory, engine)
        finally:
            await engine.dispose()

    asyncio.run(run())


async def _run(session, *, started_at=None):
    row = CollectionRun(
        started_at=started_at or now_utc(), status="running", trigger="test"
    )
    session.add(row)
    await session.flush()
    return row.id


def replace(item, **changes):
    return item.model_copy(update=changes)


async def _flow():
    return (await FakeForestProvider().collect_highway()).traffic[0]


async def _state(session, service):
    return await session.get(
        HighwayTrafficCurrentState,
        (TRAFFIC_SOURCE, service._highway_scope_key(TRAFFIC_SOURCE)),
    )


def test_default_off_keeps_existing_store_without_current(test_settings):
    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        async with factory() as session:
            run_id = await _run(session)
            assert await service._store_traffic(session, run_id, (await _flow(),)) == 1
            await session.commit()
            assert await session.scalar(select(HighwayTrafficCurrent)) is None
            assert await _state(session, service) is None

    assert not test_settings.forest_map_current_enabled
    _execute(test_settings, check)


def test_replay_correction_and_older_observation_keep_latest_without_new_history(
    test_settings,
):
    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        async with factory() as session:
            first = await _run(session)
            assert await service._store_traffic(session, first, (flow,)) == 1
            await session.commit()
            state = await _state(session, service)
            generation = state.generation
            current = await session.scalar(select(HighwayTrafficCurrent))
            point_id = current.snapshot_id
            await session.rollback()
            second = await _run(session)
            assert (
                await service._store_traffic(
                    session, second, (replace(flow, speed=45.0),)
                )
                == 0
            )
            await session.commit()
            await session.refresh(current)
            state = await _state(session, service)
            assert current.snapshot_id == point_id and current.speed == 45.0
            # current 표는 집합 그 자체다(행 세대 표지 없음, 0058). 세대는 집합 상태에만 있다.
            assert state.generation != generation and state.member_count == 1
            await session.rollback()
            third = await _run(session)
            older = replace(flow, updated_at="20200101000000", speed=1.0)
            assert await service._store_traffic(session, third, (older,)) == 1
            await session.commit()
            await session.refresh(current)
            state = await _state(session, service)
            assert current.snapshot_id == point_id and current.speed == 45.0
            assert state.member_count == 1
            assert len((await session.scalars(select(HighwayTrafficCurrent))).all()) == 1

    _execute(test_settings, check)


def test_multiple_times_same_identity_and_confirmed_empty_membership(test_settings):
    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        async with factory() as session:
            run_id = await _run(session)
            items = (replace(flow, updated_at="20200101000000", speed=1), flow, flow)
            assert await service._store_traffic(session, run_id, items) == 2
            await session.commit()
            rows = (await session.scalars(select(HighwayTrafficCurrent))).all()
            assert len(rows) == 1 and rows[0].speed == flow.speed
            previous = (await _state(session, service)).generation
            await session.rollback()
            run_id = await _run(session)
            assert await service._store_traffic(session, run_id, ()) == 0
            await session.commit()
            state = await _state(session, service)
            assert state.member_count == 0 and state.generation != previous
            # 확인된 빈 집합: current 표에서 구성원이 빠진다(0058 — 행 세대 표지 대신 집합 그 자체).
            assert await session.scalar(select(HighwayTrafficCurrent)) is None

    _execute(test_settings, check)


def test_late_old_run_cannot_change_approved_typed_current(test_settings):
    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        async with factory() as session:
            old = await _run(session, started_at=now_utc() - timedelta(hours=1))
            new = await _run(session)
            assert await service._store_traffic(session, new, (flow,)) == 1
            await session.commit()
            generation = (await _state(session, service)).generation
            await session.rollback()
            assert (
                await service._store_traffic(session, old, (replace(flow, speed=3.0),))
                == 0
            )
            await session.commit()
            current = await session.scalar(select(HighwayTrafficCurrent))
            history = await session.get(HighwayTrafficSnapshot, current.snapshot_id)
            assert history.speed == 3.0  # 기존 mutable history의 정정 정책은 유지한다.
            assert current.speed == flow.speed and (await _state(session, service)).generation == generation
            assert (await _state(session, service)).attempt_order == new

    _execute(test_settings, check)


def test_source_rollback_restores_history_pointer_and_head(test_settings):
    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        async with factory() as session:
            first = await _run(session)
            await service._store_traffic(session, first, (flow,))
            await session.commit()
            before = (await _state(session, service)).generation
            await session.rollback()
            next_id = await _run(session)
            await service._store_traffic(session, next_id, (replace(flow, speed=2.0),))
            await (
                session.rollback()
            )  # 뒤의 통계/commit/fence 실패와 같은 원자적 경계다.
            current = await session.scalar(select(HighwayTrafficCurrent))
            assert current.speed == flow.speed
            assert (await _state(session, service)).generation == before
            assert (
                await session.get(HighwayTrafficSnapshot, current.snapshot_id)
            ).speed == flow.speed

    _execute(test_settings, check)


def test_scope_filters_have_independent_membership(test_settings):
    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        async with factory() as session:
            run_id = await _run(session)
            await service._store_traffic(session, run_id, (flow,))
            first_scope = service._highway_scope_key(TRAFFIC_SOURCE)
            test_settings.forest_route_nos_csv = "001"
            await service._store_traffic(session, run_id, (flow,))
            second_scope = service._highway_scope_key(TRAFFIC_SOURCE)
            await session.commit()
            assert first_scope != second_scope
            assert (
                len((await session.scalars(select(HighwayTrafficCurrent))).all()) == 2
            )
            assert (
                len((await session.scalars(select(HighwayTrafficCurrentState))).all())
                == 2
            )

    _execute(test_settings, check)


def test_current_lookup_and_upsert_are_bounded_not_history_scans(test_settings):
    async def check(factory, engine):
        seen = []

        def record(_conn, _cursor, sql, _params, _context, _many):
            seen.append(sql)

        async with factory() as session:
            run_id = await _run(session)
            now = now_utc()
            await session.execute(
                HighwayTrafficSnapshot.__table__.insert(),
                [
                    {
                        "collection_run_id": run_id,
                        "source": TRAFFIC_SOURCE,
                        "identity_key": f"x-{i}",
                        "observed_at": now,
                        "collected_at": now,
                        "speed": 80.0,
                    }
                    for i in range(805)
                ],
            )
            event.listen(engine.sync_engine, "before_cursor_execute", record)
            try:
                assert await update_traffic_current(
                    session,
                    source=TRAFFIC_SOURCE,
                    scope_key="a" * 64,
                    collection_run_id=run_id,
                    pairs={(f"x-{i}", now) for i in range(805)},
                    confirmed_at=now,
                )
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", record)
            await session.commit()
            queries = [
                sql
                for sql in seen
                if sql.lstrip().upper().startswith("SELECT")
                and "highway_traffic_snapshots" in sql
            ]
            writes = [
                sql
                for sql in seen
                if sql.lstrip()
                .upper()
                .startswith("INSERT INTO HIGHWAY_TRAFFIC_CURRENT (")
            ]
            assert len(queries) == len(writes) == 3
            # 쌍 조회는 PostgreSQL에서 관측 시각 하나 + identity 배열(문장 모양이 쌍 수와 무관), SQLite에서 tuple IN이다(T5).
            key_filter = "= ANY (" if engine.dialect.name == "postgresql" else " IN ("
            assert all(key_filter in sql and "raw_item_json" not in sql for sql in queries)
            if engine.dialect.name == "postgresql":
                assert len(set(queries)) == 1
            assert (
                await session.get(
                    HighwayTrafficCurrentState, (TRAFFIC_SOURCE, "a" * 64)
                )
            ).member_count == 805

    _execute(test_settings, check)


def test_owned_bulk_pointer_cannot_commit_after_worker_lease_revoked(test_settings):
    import pytest
    from app.dagster.recovery import CollectionLeaseLost, owned_session_factory

    test_settings.forest_map_current_enabled = True

    async def check(factory, engine):
        owned = owned_session_factory(engine, "pointer-owner")
        service = ForestCollectionService(test_settings, FakeForestProvider())
        async with owned() as session:
            run_id = await _run(session)
            await session.commit()
            await service._store_traffic(session, run_id, (await _flow(),))
            session.info["collector_owner_lease"].revoked = True
            with pytest.raises(CollectionLeaseLost):
                await session.commit()
            await session.rollback()
        async with factory() as session:
            assert await session.scalar(select(HighwayTrafficCurrent)) is None
            assert await session.scalar(select(HighwayTrafficCurrentState)) is None
            assert await session.scalar(select(HighwayTrafficSnapshot)) is None

    _execute(test_settings, check)


def test_unconfirmed_empty_source_keeps_previous_current_and_success_clock(
    test_settings,
):
    from app.models import ForestCollectionState
    from app.services.forest_collection import HighwayPayload

    test_settings.forest_map_current_enabled = True
    test_settings.forest_collection_enabled = True

    async def check(factory, _engine):
        provider = FakeForestProvider()
        provider.enabled_sources = (TRAFFIC_SOURCE,)
        service = ForestCollectionService(test_settings, provider)
        async with factory() as session:
            await service.collect(session, trigger="test", scope="highway")
            before = (await _state(session, service)).generation
            state = await session.scalar(
                select(ForestCollectionState).where(
                    ForestCollectionState.source == TRAFFIC_SOURCE
                )
            )
            success = state.last_success_at
            state.next_due_at = now_utc() - timedelta(seconds=1)
            await session.commit()

        async def empty(**_kwargs):
            return HighwayPayload(traffic=())

        provider.collect_highway = empty
        async with factory() as session:
            result = await service.collect(session, trigger="test", scope="highway")
            assert result["status"] == "failed"
            assert (await _state(session, service)).generation == before
            state = await session.scalar(
                select(ForestCollectionState).where(
                    ForestCollectionState.source == TRAFFIC_SOURCE
                )
            )
            assert state.last_success_at == success and state.last_error
            assert (await session.scalar(select(HighwayTrafficCurrent))) is not None

    _execute(test_settings, check)


def test_history_retention_preserves_typed_members_and_stable_tie_order(test_settings):
    from sqlalchemy import delete

    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        async with factory() as session:
            run_id = await _run(session)
            await service._store_traffic(session, run_id, (flow,))
            await session.commit()
            current = await session.scalar(select(HighwayTrafficCurrent))
            old_id, generation = current.snapshot_id, (await _state(session, service)).generation
            await session.execute(
                delete(HighwayTrafficSnapshot).where(
                    HighwayTrafficSnapshot.id == old_id
                )
            )
            await session.commit()
            await session.refresh(current)
            # 관측 이력은 분할 표라 FK가 없다(0056): 보존 정리로 지운 행의 id가 출처 표시로 남는다.
            assert current.snapshot_id == old_id and current.snapshot_order == old_id
            assert current.speed == flow.speed
            state = await _state(session, service)
            assert state.generation == generation and state.member_count == 1
            await session.rollback()
            run_id = await _run(session)
            await service._store_traffic(session, run_id, (replace(flow, speed=45.0),))
            await session.commit()
            await session.refresh(current)
            assert current.snapshot_id is not None and current.speed == 45.0
            assert current.snapshot_order == current.snapshot_id

    _execute(test_settings, check)


def _kst_text(at):
    # FakeForestProvider와 달리 KST 벽시계로 적어 provider 해석(Asia/Seoul) 뒤 실제 나이가 맞게 한다.
    return (at + timedelta(hours=9)).strftime("%Y%m%d%H%M%S")


def test_isolated_rows_carry_previous_members_within_limit_and_age(test_settings):
    """무효 행 수 이하로 빠진 직전 구간만 값 그대로 새 세대에 남긴다. 더 많이 빠지면 실제 소멸로 본다."""
    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = replace(await _flow(), updated_at=_kst_text(now_utc() - timedelta(minutes=5)))
        flows = tuple(replace(flow, vds_id=f"v{index}") for index in range(3))
        async with factory() as session:
            run_id = await _run(session)
            assert await service._store_traffic(session, run_id, flows) == 3
            await session.commit()
            run_id = await _run(session)
            await service._store_traffic(session, run_id, flows[:2], carry_forward_limit=1)
            await session.commit()
            state = await _state(session, service)
            members = (await session.scalars(select(HighwayTrafficCurrent))).all()
            assert state.member_count == 3 and len(members) == 3
            # 빠진 한 구간만 넘겨 둔 표시가 붙는다(값·관측 시각 그대로).
            assert sorted(member.carried for member in members) == [False, False, True]
            run_id = await _run(session)
            await service._store_traffic(session, run_id, flows[:1], carry_forward_limit=1)
            await session.commit()
            state = await _state(session, service)
            await session.refresh(state)  # 같은 session의 identity map이 직전 세대 값을 들고 있다.
            assert state.member_count == 1

    _execute(test_settings, check)


def test_isolated_rows_do_not_carry_stale_members(test_settings):
    test_settings.forest_map_current_enabled = True

    async def check(factory, _engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        fresh = replace(flow, vds_id="fresh", updated_at=_kst_text(now_utc() - timedelta(minutes=5)))
        old = replace(flow, vds_id="old", updated_at=_kst_text(now_utc() - timedelta(hours=2)))
        async with factory() as session:
            run_id = await _run(session)
            await service._store_traffic(session, run_id, (fresh, old))
            await session.commit()
            run_id = await _run(session)
            await service._store_traffic(session, run_id, (fresh,), carry_forward_limit=1)
            await session.commit()
            assert (await _state(session, service)).member_count == 1

    _execute(test_settings, check)


def test_repeated_identical_set_writes_neither_history_nor_current_members(test_settings):
    """원천이 멈춰 같은 집합을 되풀이하면(0058) 관측 이력·current 구성원 행에 아무것도 쓰지 않고 집합 상태(세대·확인 시각)만
    바꾼다. 예전에는 이력 8천여 행의 확인 시각과 current 모든 행의 세대 표지(인덱스 열)를 매 주기 다시 썼다."""
    test_settings.forest_map_current_enabled = True

    async def check(factory, engine):
        service = ForestCollectionService(test_settings, FakeForestProvider())
        flow = await _flow()
        flows = tuple(replace(flow, vds_id=f"v{index}") for index in range(5))
        async with factory() as session:
            run_id = await _run(session)
            assert await service._store_traffic(session, run_id, flows) == 5
            await session.commit()
            before = await _state(session, service)
            generation, confirmed = before.generation, before.confirmed_at
            await session.rollback()
            writes: list[str] = []

            def capture(_connection, _cursor, statement, _parameters, _context, _executemany):
                head = statement.lstrip().upper()
                if head.startswith(("INSERT", "UPDATE", "DELETE")) and (
                        "HIGHWAY_TRAFFIC_SNAPSHOTS" in head or "HIGHWAY_TRAFFIC_CURRENT " in head
                        or "HIGHWAY_TRAFFIC_CURRENT(" in head):
                    writes.append(statement)

            run_id = await _run(session)
            event.listen(engine.sync_engine, "before_cursor_execute", capture)
            try:
                assert await service._store_traffic(session, run_id, flows) == 0
            finally:
                event.remove(engine.sync_engine, "before_cursor_execute", capture)
            await session.commit()
            assert writes == []
            state = await _state(session, service)
            await session.refresh(state)
            assert state.generation != generation and state.member_count == 5
            assert serialize_utc(state.confirmed_at) >= serialize_utc(confirmed)
            assert len((await session.scalars(select(HighwayTrafficCurrent))).all()) == 5

    _execute(test_settings, check)


def test_fetch_snapshots_by_key_dedupes_and_matches_exact_pairs(test_settings, monkeypatch):
    """같은 쌍이 여러 번 와도 행은 한 번, 쌍이 아닌 (identity, 시각) 조합은 고르지 않는다 — 시각 묶음·unnest 두 모양 모두(T5)."""

    async def check(factory, engine):
        async with factory() as session:
            run_id = await _run(session)
            base = now_utc().replace(microsecond=0) - timedelta(minutes=30)
            times = [base + timedelta(minutes=5 * step) for step in range(3)]
            await session.execute(HighwayTrafficSnapshot.__table__.insert(), [
                {"collection_run_id": run_id, "source": TRAFFIC_SOURCE, "identity_key": f"x-{i}",
                 "observed_at": observed_at, "collected_at": observed_at, "speed": 80.0}
                for i in range(4) for observed_at in times
            ])
            await session.commit()
            # x-0·x-1은 times[0], x-2는 times[1], x-3은 times[2] — 곱 조합(x-0@times[1] 등)은 있어도 고르면 안 된다.
            wanted = [("x-0", times[0]), ("x-1", times[0]), ("x-2", times[1]), ("x-3", times[2])]
            pairs = [*wanted, ("x-0", times[0]), ("x-2", times[1]), ("missing", times[0])]
            columns = (HighwayTrafficSnapshot.identity_key, HighwayTrafficSnapshot.observed_at)
            results = []
            for limit in (8, 1):  # 8: 관측 시각 묶음 3개 → 시각마다 범위 조회, 1: unnest 조인
                monkeypatch.setattr(traffic_current, "SNAPSHOT_KEY_TIME_GROUP_LIMIT", limit)
                rows = await fetch_snapshots_by_key(session, columns, source=TRAFFIC_SOURCE, pairs=pairs)
                results.append(sorted((row.identity_key, serialize_utc(row.observed_at)) for row in rows))
            assert await fetch_snapshots_by_key(session, columns, source=TRAFFIC_SOURCE, pairs=[]) == []
            return results

    results = []

    async def run(factory, engine):
        results.extend(await check(factory, engine))

    _execute(test_settings, run)
    assert results[0] == results[1]
    assert len(results[0]) == 4
    assert [identity for identity, _ in results[0]] == ["x-0", "x-1", "x-2", "x-3"]
