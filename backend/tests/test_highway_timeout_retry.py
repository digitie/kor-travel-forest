"""고속도로 원천별 시간 초과와 단 한 번의 재조회 예산."""

import asyncio
from dataclasses import replace
from unittest.mock import AsyncMock

import pytest
from krex import KrexAuthError, KrexQuotaExceededError, KrexTimeoutError
from sqlalchemy import select

from app.models import ForestCollectionState
from app.services.forest_collection import (
    INCIDENT_SOURCE, TRAFFIC_SOURCE, HighwayPayload, ForestCollectionService,
)
from test_forest_collection import FakeForestProvider, build_settings

BOTH = (TRAFFIC_SOURCE, INCIDENT_SOURCE)


@pytest.mark.parametrize("raised", [False, True])
def test_simultaneous_timeout_retries_once_and_commits_recovered_sources(client, raised):
    service = client.app.state.forest_collection_service
    provider = service.provider = FakeForestProvider()
    provider.enabled_sources = BOTH

    async def run():
        good = await provider.collect_highway()
        timeout = KrexTimeoutError("read timeout")
        first = timeout if raised else HighwayPayload(timeout, TimeoutError())
        provider.collect_highway = AsyncMock(side_effect=[first, good])
        async with client.app.state.session_factory() as session:
            summary = await service.collect(session, scope="highway")
            assert summary["status"] == "success"
            assert summary["traffic_snapshot_count"] == summary["incident_snapshot_count"] == 1
            states = (await session.scalars(select(ForestCollectionState).where(
                ForestCollectionState.source.in_(BOTH)))).all()
            assert len(states) == 2 and all(s.last_success_at and not s.last_error for s in states)
        assert [call.kwargs["sources"] for call in provider.collect_highway.await_args_list] == [BOTH, BOTH]

    client.portal.call(run)


async def test_timeout_retry_does_not_publish_six_flows_or_empty_incidents(tmp_path):
    provider = FakeForestProvider()
    service = ForestCollectionService(build_settings(tmp_path), provider)
    good = await provider.collect_highway()
    flows = tuple(good.traffic[0].model_copy(update={"conzone_id": str(i)}) for i in range(6))
    small = HighwayPayload(flows, (), complete_sources=BOTH)
    provider.collect_highway = AsyncMock(return_value=small)
    result = await service._confirm_highway_payload(
        HighwayPayload(KrexTimeoutError("flow"), KrexTimeoutError("incident")), BOTH,
        {TRAFFIC_SOURCE: 8356, INCIDENT_SOURCE: 350},
    )
    provider.collect_highway.assert_awaited_once_with(sources=BOTH)
    assert "shrank to 6 rows from 8356" in str(result.traffic)
    assert "empty incident set" in str(result.incidents)


async def test_timeout_retry_preserves_peer_and_quota_and_does_not_loop(tmp_path):
    provider = FakeForestProvider()
    service = ForestCollectionService(build_settings(tmp_path), provider)
    good = await provider.collect_highway()
    quota = KrexQuotaExceededError("quota")
    timeout = KrexTimeoutError("timeout")
    for peer in (good.traffic, KrexAuthError("auth"), quota):
        provider.collect_highway = AsyncMock(return_value=replace(good, incidents=quota))
        result = await service._confirm_highway_payload(HighwayPayload(peer, timeout), BOTH, {})
        provider.collect_highway.assert_awaited_once_with(sources=(INCIDENT_SOURCE,))
        assert result.traffic is peer and result.incidents is quota
    provider.collect_highway = AsyncMock(side_effect=TimeoutError())
    result = await service._confirm_highway_payload(HighwayPayload(timeout, timeout), BOTH, {})
    provider.collect_highway.assert_awaited_once_with(sources=BOTH)
    assert isinstance(result.traffic, Exception) and isinstance(result.incidents, Exception)


def test_outer_fetch_deadline_is_not_retried(client, monkeypatch):
    service = client.app.state.forest_collection_service
    provider = service.provider = FakeForestProvider()
    provider.enabled_sources = BOTH
    monkeypatch.setattr("app.services.forest_collection.HIGHWAY_FETCH_TIMEOUT_SECONDS", 0.02)

    async def stall(**kwargs):
        await asyncio.Event().wait()

    async def run():
        provider.collect_highway = AsyncMock(side_effect=stall)
        async with client.app.state.session_factory() as session:
            assert (await service.collect(session, scope="highway"))["status"] == "failed"
        provider.collect_highway.assert_awaited_once_with(sources=BOTH)

    client.portal.call(run)


def test_timeout_then_duplicate_vds_keeps_all_current_members(client):
    from app.models import HighwayTrafficCurrent, HighwayTrafficCurrentState

    service = client.app.state.forest_collection_service
    service.settings.forest_map_current_enabled = True
    provider = service.provider = FakeForestProvider()
    provider.enabled_sources = (TRAFFIC_SOURCE,)

    async def run():
        template = (await provider.collect_highway()).traffic[0]
        flows = tuple(template.model_copy(update={"vds_id": str(i)}) for i in range(40))
        full = HighwayPayload(flows, None, complete_sources=(TRAFFIC_SOURCE,))
        provider.collect_highway = AsyncMock(side_effect=[
            full, HighwayPayload(KrexTimeoutError("timeout"), None), replace(full, traffic=(flows[0],) * 40),
        ])
        async with client.app.state.session_factory() as session:
            assert (await service.collect(session, scope="highway"))["status"] == "success"
            keys = select(HighwayTrafficCurrent.identity_key)
            original = set(await session.scalars(keys))
            assert len(original) == 40
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == TRAFFIC_SOURCE))
            previous_success = state.last_success_at
            state.next_due_at = None
            await session.commit()
            result = await service.collect(session, scope="highway")
            assert set(await session.scalars(keys)) == original
            assert await session.scalar(select(HighwayTrafficCurrentState.member_count)) == 40
            assert result["status"] == "failed"
            await session.refresh(state)
            assert state.last_success_at == previous_success
            assert "flow set shrank to 1 rows from 40" in state.last_error
        assert provider.collect_highway.await_count == 3

    client.portal.call(run)


async def test_complete_duplicate_flows_are_rechecked_even_after_long_failure(tmp_path):
    provider = FakeForestProvider()
    service = ForestCollectionService(build_settings(tmp_path), provider)
    template = (await provider.collect_highway()).traffic[0]
    first = HighwayPayload((template,) * 40, None, complete_sources=(TRAFFIC_SOURCE,))
    # 행 수는 같아도 재조회에서 고유 구간 수가 1→2로 바뀌면 장기 실패 예외에 해당하지 않는다.
    other = template.model_copy(update={"conzone_id": "other"})
    provider.collect_highway = AsyncMock(return_value=replace(first, traffic=(template, other) * 20))
    result = await service._confirm_highway_payload(
        first, (TRAFFIC_SOURCE,), {TRAFFIC_SOURCE: 40}, released=frozenset({TRAFFIC_SOURCE}),
    )
    provider.collect_highway.assert_awaited_once_with(sources=(TRAFFIC_SOURCE,))
    assert "shrank to 2 rows from 40" in str(result.traffic)
