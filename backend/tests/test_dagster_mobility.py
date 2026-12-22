"""신규 교통 스냅샷의 실제 Dagster 등록, 예약, op 실행 경계."""

import logging
from datetime import datetime
from types import SimpleNamespace
from typing import get_args
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from dagster import DagsterInstance, DagsterRunStatus, Definitions, build_schedule_context
from dagster._utils.schedules import schedule_execution_time_iterator

from app.dagster import definitions as dag
from app.mobility import Dataset
from test_common_recovery_adoption import origin

MONTHLY = ("parking", "parking-live", "shelters", "ev", "ferry", "specs")
KST = ZoneInfo("Asia/Seoul")


def test_mobility_inventory_and_calendar():
    defs = dag.definitions
    Definitions.validate_loadable(defs)
    names = {s.name for s in defs.schedules}
    assert len(defs.jobs) == 27
    assert len(names) == len(defs.schedules) == 24 + int("rest_area_menu_recommendations_job_schedule" in names)
    assert set(dag.MOBILITY_JOBS) == set(get_args(Dataset)) == {*MONTHLY, "forecast"}
    assert {n for n in names if n.startswith("mobility_")} == {
        job.name + "_schedule" for job in dag.MOBILITY_JOBS.values()
    }
    assert {s.name for s in defs.schedules if s.default_status.name == "STOPPED"} == {
        job.name + "_schedule" for job in dag.MOBILITY_JOBS.values()
    }
    for dataset, job in dag.MOBILITY_JOBS.items():
        assert job.name == f"mobility_{dataset.replace('-', '_')}_collection_job"
        assert job.tags["kortravelforest/run_group"] == "reference"
        assert job.tags["dagster/max_retries"] == "0"
        schedule = defs.get_schedule_def(job.name + "_schedule")
        assert schedule.job.name == job.name
        assert schedule.execution_timezone == "Asia/Seoul"
        assert schedule.default_status.name == "STOPPED"
        start = datetime(2028, 2, 1, tzinfo=KST)
        ticks = schedule_execution_time_iterator(start.timestamp(), schedule.cron_schedule, schedule.execution_timezone)
        if dataset == "forecast":
            assert schedule.cron_schedule == "0 7 * * *"
            assert [next(ticks) for _ in range(29)] == [datetime(2028, 2, day, 7, tzinfo=KST) for day in range(1, 30)]
        else:
            day = 5 + MONTHLY.index(dataset)
            assert [next(ticks) for _ in range(3)] == [datetime(2028, month, day, 2, 10, tzinfo=KST) for month in (2, 3, 4)]


@pytest.mark.parametrize("dataset", get_args(Dataset))
def test_mobility_op_uses_full_collect_once(monkeypatch, dataset):
    settings = SimpleNamespace(database_url="sqlite+aiosqlite:///:memory:", data_go_kr_service_key="fixture")
    monkeypatch.setattr(dag, "_base_settings", lambda: settings)
    refresh = Mock(return_value=settings)
    monkeypatch.setattr(dag.runtime_settings, "refresh_sync", refresh)
    collect = AsyncMock(return_value=19)
    monkeypatch.setattr(dag.mobility_collection, "collect", collect)
    result = dag.MOBILITY_JOBS[dataset].execute_in_process()
    assert result.output_for_node("collect_mobility_" + dataset.replace("-", "_")) == 19
    assert collect.await_count == 1
    _, actual, key = collect.await_args.args
    assert actual == dataset
    public = dataset in {"parking", "shelters"}
    assert key == (None if public else "fixture")
    assert refresh.call_count == int(not public)
    kwargs = collect.await_args.kwargs.copy()
    if dataset in ("ferry", "specs"):
        assert callable(kwargs.pop("maritime_log").warning)
    if dataset == "parking-live":
        assert callable(kwargs.pop("parking_log").warning)
    assert kwargs == {
        "forecast_today": dataset == "forecast", "check_owner": dag.ensure_collection_owner_active,
    }


@pytest.mark.parametrize("key", [None, "fixture-private"])
def test_mobility_failures_do_not_expose_provider_details(monkeypatch, capsys, caplog, key):
    settings = SimpleNamespace(database_url="sqlite+aiosqlite:///:memory:", data_go_kr_service_key=key)
    monkeypatch.setattr(dag, "_settings", lambda: settings)
    logger = logging.getLogger("httpx")
    caplog.set_level(logging.INFO, logger="httpx")
    before = list(logger.filters)

    async def fail(*args, **kwargs):
        logger.info("HTTP Request: GET %s", "https://example.invalid/?serviceKey=fixture-private")
        raise RuntimeError("fixture-private")

    collect = AsyncMock(side_effect=fail)
    monkeypatch.setattr(dag.mobility_collection, "collect", collect)
    result = dag.MOBILITY_JOBS["forecast"].execute_in_process(raise_on_error=False)
    assert not result.success
    assert collect.await_count == int(bool(key))
    assert logger.filters == before
    assert "fixture-private" not in str(result.all_events) + str(capsys.readouterr()) + caplog.text


def test_mobility_tick_coalesces_only_the_active_dataset():
    with DagsterInstance.local_temp() as instance:
        context = build_schedule_context(instance=instance)
        job = dag.MOBILITY_JOBS["forecast"]
        schedule = dag.definitions.get_schedule_def(job.name + "_schedule")
        assert len(schedule.evaluate_tick(context).run_requests) == 1
        instance.create_run_for_job(job, status=DagsterRunStatus.STARTED, tags=job.tags,
                                    remote_job_origin=origin(job.name))
        assert schedule.evaluate_tick(context).skip_message
        specs = dag.definitions.get_schedule_def("mobility_specs_collection_job_schedule")
        assert len(specs.evaluate_tick(context).run_requests) == 1


@pytest.mark.parametrize("terminal", [True, False])
async def test_deferred_fetch_cannot_overwrite_replacement(client, monkeypatch, terminal):
    import asyncio

    from sqlalchemy import select

    from app.core.time_utils import serialize_utc
    from app.dagster.recovery import CollectionLeaseLost, collection_owner
    from app.models import MobilityRecord

    started, resume = asyncio.Event(), asyncio.Event()
    source = dag.mobility_collection
    first = datetime(2026, 12, 21, 2, 10, tzinfo=KST).astimezone(ZoneInfo("UTC"))
    second = first.replace(minute=11)
    monkeypatch.setattr(source, "now_utc", Mock(side_effect=[first, second]))

    async def delayed(_client, _live, at):
        if at == first:
            started.set()
            await resume.wait()
            return [{"name": "A"}]
        return [{"name": "B"}]

    monkeypatch.setattr(source, "lots", delayed)
    factory = client.app.state.session_factory
    job = dag.MOBILITY_JOBS["parking"]
    with DagsterInstance.local_temp() as instance:
        run = instance.create_run_for_job(job, status=DagsterRunStatus.STARTED, tags=job.tags,
                                          remote_job_origin=origin(job.name))
        with collection_owner(run.run_id, instance):
            old = asyncio.create_task(dag._run_mobility("parking", client.app.state.settings, None))
        try:
            await asyncio.wait_for(started.wait(), 10)
            if terminal:
                instance.report_run_failed(run)
            # CLI와 정기 실행이 같은 DB 세대를 읽고 쓴다.
            assert await source.collect(factory, "parking") == 1
        finally:
            resume.set()
        with pytest.raises(CollectionLeaseLost if terminal else ValueError,
                           match="종료된" if terminal else "최근 세대"):
            await old
    async with factory() as session:
        stmt = select(MobilityRecord).where(MobilityRecord.dataset == "parking")
        row, = list(await session.scalars(stmt))
        assert row.payload == {"name": "B"}
        assert serialize_utc(row.collected_at) == second


async def test_owner_terminated_during_insert_rolls_back(client, monkeypatch):
    from sqlalchemy import select

    from app.dagster.recovery import CollectionLeaseLost, collection_owner
    from app.models import MobilityRecord

    source = dag.mobility_collection
    monkeypatch.setattr(source, "lots", AsyncMock(return_value=[{"name": "A"}]))
    with DagsterInstance.local_temp() as instance:
        job = dag.MOBILITY_JOBS["parking"]
        run = instance.create_run_for_job(job, status=DagsterRunStatus.STARTED, tags=job.tags,
                                          remote_job_origin=origin(job.name))
        publish = source.publish

        async def terminate_after_insert(*args):
            await publish(*args)
            instance.report_run_failed(run)

        monkeypatch.setattr(source, "publish", terminate_after_insert)
        with collection_owner(run.run_id, instance), pytest.raises(CollectionLeaseLost):
            await dag._run_mobility("parking", client.app.state.settings, None)
    async with client.app.state.session_factory() as session:
        assert await session.scalar(select(MobilityRecord).where(MobilityRecord.dataset == "parking")) is None


@pytest.mark.parametrize(("status", "count"), [(503, 6), (None, 6), (429, 3)])
def test_parking_live_sdk_exhaustion_in_dagster(monkeypatch, capsys, caplog, status, count):
    import httpx

    settings = SimpleNamespace(database_url="sqlite+aiosqlite:///:memory:", data_go_kr_service_key="fixture-private")
    monkeypatch.setattr(dag, "_settings", lambda: settings)
    calls = []

    async def send(self, request, **kwargs):
        calls.append(request.url)
        if status is None:
            raise httpx.ReadTimeout("fixture-private", request=request)
        return httpx.Response(status, request=request, text="fixture-private")

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    result = dag.MOBILITY_JOBS["parking-live"].execute_in_process(raise_on_error=False)
    assert not result.success
    assert len(calls) == count and len(set(calls)) == 1
    output = str(result.all_events) + str(capsys.readouterr()) + caplog.text
    assert "fixture-private" not in output
    assert "stage=facilities page=1 size=100 attempt=1" in output
    reason = "reason=network_exhausted status=-" if status is None else f"reason=http status={status}"
    assert f"{reason} retry=False" in output
    assert (f"{reason} retry=True" in output) == (count == 6)
    assert ("attempt=2" in output) == (count == 6)
