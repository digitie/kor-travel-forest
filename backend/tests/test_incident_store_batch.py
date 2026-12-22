"""돌발 사건과 상태 이력 저장의 묶음 처리 계약."""

import asyncio
from datetime import timedelta
from unittest.mock import patch

import pytest
from krex import Incident
from sqlalchemy import event, select

from app.core.time_utils import now_utc, serialize_utc
from app.models import CollectionRun, HighwayIncident, HighwayIncidentSnapshot
from app.services.forest_collection import ForestCollectionService


def _incident(number: int, *, status: str = "처리중", message: str = "공사 중") -> Incident:
    return Incident(
        series_no=number, incident_type="공사", process_status=status, route_no="0010",
        route_name="경부고속도로", latitude=37.5, longitude=127.25, occurred_date="20261211",
        occurred_time=f"09:{number // 60:02}:{number % 60:02}", incident_type_code="02",
        direction=None, message=message, point_name="시험 구간", process_status_code="01",
        congestion_length=None, raw={"seriesNM": str(number)},
    )


async def _new_run(session, at):
    run = CollectionRun(trigger="test", started_at=at, status="success")
    session.add(run)
    await session.flush()
    return run.id


async def _store(service, session, run_id, at, *items):
    with patch("app.services.forest_collection.now_utc", return_value=at):
        stored = await service._store_incidents(session, run_id, items)
    await session.commit()
    return stored


def test_reobservation_updates_only_incident_and_state_change_finalizes_history(client):
    first = now_utc() - timedelta(hours=3)
    seen_again = first + timedelta(minutes=5)
    changed = first + timedelta(minutes=10)
    statements = []

    def record(_conn, _cursor, statement, *_args):
        if statement.startswith(("UPDATE highway_", "INSERT INTO highway_")):
            statements.append(statement)

    async def run():
        service = client.app.state.forest_collection_service
        engine = client.app.state.engine.sync_engine
        async with client.app.state.session_factory() as session:
            run_id = await _new_run(session, first)
            item = _incident(1)
            assert await _store(service, session, run_id, first, item) == 1
            event.listen(engine, "before_cursor_execute", record)
            try:
                reordered = item.model_copy(update={"series_no": 94, "raw": {"seriesNM": "94"}})
                assert await _store(service, session, run_id, seen_again, reordered) == 0
            finally:
                event.remove(engine, "before_cursor_execute", record)
            assert len(statements) == 1 and statements[0].startswith("UPDATE highway_incidents ")
            assert await _store(service, session, run_id, changed, _incident(1, status="처리완료")) == 1

            snapshots = (await session.scalars(
                select(HighwayIncidentSnapshot).order_by(HighwayIncidentSnapshot.observed_at)
            )).all()
            assert [(row.process_status, serialize_utc(row.observed_at), serialize_utc(row.collected_at))
                    for row in snapshots] == [("처리중", first, seen_again), ("처리완료", changed, changed)]
            assert snapshots[0].series_no == 1
            incident = (await session.scalars(select(HighwayIncident))).one()
            assert incident.identity_key == snapshots[0].identity_key == snapshots[1].identity_key
            assert incident.latest_snapshot_id == snapshots[1].id
            assert serialize_utc(incident.first_seen_at) == first
            assert serialize_utc(incident.last_seen_at) == changed

    asyncio.run(run())


def test_batched_incident_store_statement_count_does_not_grow_with_items(client):
    first = now_utc() - timedelta(hours=3)
    statements = []

    def record(_conn, _cursor, statement, *_args):
        if "highway_incident" in statement:
            statements.append(statement)

    async def run():
        service = ForestCollectionService(client.app.state.settings)
        engine = client.app.state.engine.sync_engine
        async with client.app.state.session_factory() as session:
            run_id = await _new_run(session, first)
            assert await _store(service, session, run_id, first, *(_incident(n) for n in range(60))) == 60
            items = [_incident(n, status="처리완료" if n % 2 else "처리중") for n in range(80)]
            event.listen(engine, "before_cursor_execute", record)
            try:
                assert await _store(service, session, run_id, first + timedelta(minutes=5), *items) == 50
            finally:
                event.remove(engine, "before_cursor_execute", record)

    asyncio.run(run())
    # 조회, 재관측 갱신, 상태 삽입, 이전 상태 확정, 포인터 갱신, 사건 삽입.
    assert len(statements) == 6, statements


@pytest.mark.parametrize("reverse", [False, True])
def test_duplicate_source_states_choose_same_state_in_either_order(client, reverse):
    first = now_utc() - timedelta(hours=3)

    async def run():
        service = client.app.state.forest_collection_service
        async with client.app.state.session_factory() as session:
            run_id = await _new_run(session, first)
            duplicate = _incident(7, message="A").model_copy(update={"series_no": 88})
            items = [_incident(7, message="Z"), duplicate]
            if reverse:
                items.reverse()
            assert await _store(service, session, run_id, first, *items) == 1
            assert await _store(service, session, run_id, first + timedelta(minutes=5), *reversed(items)) == 0
            row = (await session.scalars(select(HighwayIncidentSnapshot))).one()
            assert (row.message, row.series_no) == ("A", 88)

    asyncio.run(run())
