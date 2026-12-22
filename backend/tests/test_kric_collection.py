from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from kric import StationCodeInfo, KricAuthError, KricNoDataError, KricRateLimitError, KricServerError
from sqlalchemy import func, select

from app.db.session import create_engine_and_session_factory, init_database
from app.models import CollectionRun, KricStationCode, KricStationMappingRegistry, KricTimetableSnapshot, KricTimetableAttempt, RailServiceDay, RailStationReference
from app.services.kric_collection import KricTimetableCollectionService, TRIGGER
from app.services.rail_timetable import stored_rail_timetables


def code(station="0312", name="테스트역", line="03"):
    return StationCodeInfo(rail_operator_code="S1", rail_operator_name="운영기관", line_code=line,
        line_name="3호선", station_code=station, station_name=name)


@pytest.mark.asyncio
async def test_next_hour_continues_missing_stations_without_repeating_daily_attempts(test_settings, monkeypatch):
    clock = [datetime(2026, 11, 1, 3, 0, 20, tzinfo=UTC)]
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: clock[0])
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled":True,"kric_service_key":"fake","kric_timetable_max_calls":2})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    fake = FakeClient()
    fetch = AsyncMock(return_value=((code(), code("0313", "다른역")), None))
    service = KricTimetableCollectionService(settings, code_fetcher=fetch, client_factory=lambda *a,**kw:fake, sleep=AsyncMock())
    async with factory() as session:
        await service.collect(session)
        first = {(row["station_code"],row["day_code"]) for row in fake.calls}
        clock[0] += timedelta(hours=1, seconds=-10)
        await service.collect(session)
        second = {(row["station_code"],row["day_code"]) for row in fake.calls[2:]}
        assert len(first)==2 and len(second)==2 and first.isdisjoint(second)
        assert await session.scalar(select(func.count()).select_from(KricTimetableSnapshot)) == 4
        fetch.assert_awaited_once()  # 코드 파일은 하루 한 번만 갱신한다.
    await engine.dispose()


def place(now, name="테스트역", operator="운영기관"):
    return RailStationReference(source="kric_public_file", identity_key=f"{operator}/{name}",
        rail_operator_name=operator, operating_line_name="3호선", station_name=name,
        first_seen_at=now, last_seen_at=now)


class FakeClient:
    def __init__(self, *args, **kwargs):
        self.calls = []
        self.fail_at = None
        self.wrong_identity = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        pass

    async def get_station_timetable(self, **params):
        self.calls.append(params)
        if self.fail_at == len(self.calls):
            raise RuntimeError("do-not-persist-test-secret")
        if self.wrong_identity:
            return [SimpleNamespace(rail_operator_code="OTHER", line_code="03", station_code="0312", day_code=params["day_code"])]
        return []


@pytest.mark.asyncio
async def test_explicit_no_data_continues_other_stations_and_preserves_last_good_table(test_settings):
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 9})
    fake = FakeClient()
    async def get(**params):
        fake.calls.append(params)
        if params["station_code"] == "0312":
            raise KricNoDataError("KRIC returned no data (03)")
        return []
    fake.get_station_timetable = get
    fake.get_subway_timetable = get
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(), code("0313", "다른역")), None)), client_factory=lambda *a, **kw: fake, sleep=AsyncMock())
    async with factory() as session:
        stations = await service._sync_codes(session, (code(), code("0313", "다른역")))
        old_time = datetime.now(UTC) - timedelta(hours=25)
        session.add(KricTimetableSnapshot(station_id=stations[0].id, day_code="8", collected_at=old_time,
            items_json=[{"departure_time": "090000", "train_number": "old"}]))
        await session.commit()
        result = await service.collect(session)
        assert result["status"] == "success"
        assert result["no_data_snapshot_count"] == 3
        assert result["stored_snapshot_count"] == 3
        assert result["attempted_snapshot_count"] == 6
        assert result["provider_call_count"] == 9
        assert result["failed_snapshot_count"] == 0
        table = await stored_rail_timetables(session, [], "8", station_codes=[stations[0]])
        assert table.items[0].collection_status == "no_data"
        assert table.items[0].last_attempt_at is not None
        assert table.items[0].items[0].train_number == "old"
        assert table.items[0].stale
        assert table.items[0].next_departure is None
        attempts = (await session.scalars(select(KricTimetableAttempt))).all()
        assert sorted(row.outcome for row in attempts) == ["no_data"] * 3 + ["stored"] * 3
    await engine.dispose()


@pytest.mark.asyncio
async def test_real_sdk_header_only_no_data_does_not_stop_the_batch(test_settings):
    """2026-12-03부터 KRIC 자료 없음은 body 없이 header만 온다. 실제 SDK를 거쳐도 실패가 아닌 자료 없음이다."""
    import httpx
    from kric import KricClient

    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake",
                                                "kric_timetable_max_calls": 12})
    requests: list[str] = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path.rsplit("/", 1)[-1])
        return httpx.Response(200, json={"header": {"resultCnt": 0, "resultCode": "03", "resultMsg": "데이터가 없습니다."}})

    def factory(key, **kwargs):
        return KricClient(key, client=httpx.AsyncClient(transport=httpx.MockTransport(respond)))

    engine, session_factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(), code("0313", "다른역")), None)),
        client_factory=factory, sleep=AsyncMock())
    async with session_factory() as session:
        result = await service.collect(session)
        assert result["status"] == "success"
        assert result["failed_snapshot_count"] == 0
        assert result["no_data_snapshot_count"] == 6
        assert set(requests) == {"stationTimetable", "subwayTimetable"}
        attempts = (await session.scalars(select(KricTimetableAttempt))).all()
        assert [row.outcome for row in attempts] == ["no_data"] * 6
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("budget", [1, 2])
async def test_alternate_timetable_fills_missing_station_with_actual_typed_times_within_budget(test_settings, budget):
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": budget})
    fake = FakeClient()
    async def primary(**params):
        fake.calls.append(params)
        raise KricNoDataError("03")
    async def alternate(**params):
        fake.calls.append(params)
        return [SimpleNamespace(rail_operator_code=params["rail_operator_code"], line_code=params["line_code"],
            station_code=params["station_code"], day_code=params["day_code"], arrival_time=None,
            departure_time="091500", train_number="actual")]
    fake.get_station_timetable, fake.get_subway_timetable = primary, alternate
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    sleep = AsyncMock()
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(),), None)), client_factory=lambda *a, **kw: fake, sleep=sleep)
    async with factory() as session:
        result = await service.collect(session)
        assert result["provider_call_count"] == budget and len(fake.calls) == budget
        assert result["stored_snapshot_count"] == result["alternate_stored_snapshot_count"] == budget - 1
        assert result["no_data_snapshot_count"] == result["alternate_deferred_snapshot_count"] == 2 - budget
        snapshot = await session.scalar(select(KricTimetableSnapshot))
        if budget == 2:
            assert snapshot.items_json[0]["departure_time"] == "091500"
            assert snapshot.items_json[0]["terminal_station_code"] is None
            assert snapshot.items_json[0]["provider_operation"] == "trainUseInfo/subwayTimetable"
            sleep.assert_awaited_once_with(5)
        else:
            assert snapshot is None
            sleep.assert_not_awaited()
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("errors,expected_status,expected_calls,stored", [
    ({2: KricServerError("private-provider-message")}, "partial", 3, 2),
    ({1: KricServerError("a"), 2: KricServerError("b"), 3: KricServerError("c")}, "failed", 3, 0),
])
async def test_station_server_failure_is_isolated_and_three_consecutive_failures_stop_batch(test_settings, errors, expected_status, expected_calls, stored):
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 6})
    fake = FakeClient()
    original = fake.get_station_timetable
    async def get(**params):
        if len(fake.calls) + 1 in errors:
            fake.calls.append(params)
            raise errors[len(fake.calls)]
        return await original(**params)
    fake.get_station_timetable = get
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(),), None)), client_factory=lambda *a, **kw: fake, sleep=AsyncMock())
    async with factory() as session:
        result = await service.collect(session)
        assert result["status"] == expected_status
        assert result["attempted_snapshot_count"] == expected_calls
        assert result["stored_snapshot_count"] == stored
        assert await session.scalar(select(func.count()).select_from(KricTimetableSnapshot)) == stored
        run = await session.scalar(select(CollectionRun).where(CollectionRun.trigger == TRIGGER))
        assert "private-provider" not in (run.error_message or "")
        assert (await service.collect(session))["status"] == "skipped"
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("failure", [KricAuthError("secret"), KricRateLimitError("secret")])
async def test_station_auth_and_quota_errors_stop_without_trying_another_station(test_settings, failure):
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake"})
    fake = FakeClient()
    async def get(**params):
        fake.calls.append(params)
        raise failure
    fake.get_station_timetable = get
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(),), None)), client_factory=lambda *a, **kw: fake, sleep=AsyncMock())
    async with factory() as session:
        with pytest.raises(RuntimeError):
            await service.collect(session)
        assert len(fake.calls) == 1
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("run_status", ["success", "failed", "running"])
async def test_hourly_batch_guard_includes_failed_and_abandoned_runs(test_settings, monkeypatch, run_status):
    now = datetime(2026, 9, 27, 3, 59, tzinfo=UTC)
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: now)
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake"})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    fetch = AsyncMock(return_value=((code(),), None))
    async with factory() as session:
        session.add(CollectionRun(trigger=TRIGGER, started_at=now - timedelta(minutes=59), status=run_status))
        await session.commit()
        result = await KricTimetableCollectionService(settings, code_fetcher=fetch).collect(session)
    assert result["status"] == "skipped"
    fetch.assert_not_awaited()
    await engine.dispose()


@pytest.mark.asyncio
async def test_budget_empty_success_mapping_and_no_request_on_second_run(test_settings):
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 2})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    fake, sleep = FakeClient(), AsyncMock()
    fetch = AsyncMock(return_value=((code(), code("0313", "다른역")), None))
    service = KricTimetableCollectionService(settings, code_fetcher=fetch, client_factory=lambda *a, **kw: fake, sleep=sleep)
    async with factory() as session:
        session.add_all([place(datetime.now(UTC)), place(datetime.now(UTC), "다른역", "다른기관")])
        await session.commit()
        result = await service.collect(session)
        assert result["stored_snapshot_count"] == 2
        assert result["deferred_snapshot_count"] == 4
        assert result["linked_station_count"] == 1
        assert await session.scalar(select(func.count()).select_from(KricTimetableSnapshot)) == 2
        assert all(row.items_json == [] for row in (await session.scalars(select(KricTimetableSnapshot))).all())
        assert (await service.collect(session))["status"] == "skipped"
    assert len(fake.calls) == 2
    sleep.assert_awaited_once_with(5)
    fetch.assert_awaited_once()
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("wrong_identity", [False, True])
async def test_failure_keeps_previous_success_and_blocks_retry(test_settings, wrong_identity):
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 3})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    fake = FakeClient()
    fake.fail_at = 2
    fake.wrong_identity = wrong_identity
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(),), None)), client_factory=lambda *a, **kw: fake, sleep=AsyncMock())
    async with factory() as session:
        with pytest.raises(RuntimeError) as raised:
            await service.collect(session)
        import traceback
        assert "do-not-persist-test-secret" not in "".join(traceback.format_exception(raised.value))
        assert await session.scalar(select(func.count()).select_from(KricTimetableSnapshot)) == (0 if wrong_identity else 1)
        run = await session.scalar(select(CollectionRun).where(CollectionRun.trigger == TRIGGER))
        assert run.status == "failed"
        assert "secret" not in run.error_message
        assert (await service.collect(session))["status"] == "skipped"
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("rows", [(), (code(), code()), (code(station=""),)])
async def test_bad_code_file_cannot_clear_existing_mapping(test_settings, rows):
    engine, factory = create_engine_and_session_factory(test_settings.database_url)
    await init_database(engine)
    async with factory() as session:
        service = KricTimetableCollectionService(test_settings)
        await service._sync_codes(session, (code(),))
        await session.commit()
        with pytest.raises(ValueError):
            await service._sync_codes(session, rows)
        assert (await session.scalar(select(KricStationCode))).active
    await engine.dispose()


@pytest.mark.asyncio
async def test_station_sync_persists_full_json_catalog_and_reapplies_manual_mapping(test_settings):
    engine, factory = create_engine_and_session_factory(test_settings.database_url)
    await init_database(engine)
    now = datetime.now(UTC)
    codes = (code("001", "서울역"), code("002", "새역", line="02"))
    async with factory() as session:
        exact = place(now, "서울역")
        manual_target = RailStationReference(source="kric_public_file", identity_key="manual/새역", rail_operator_name="다른운영사",
            operating_line_name="지선", station_number="999", station_name="환승역", first_seen_at=now, last_seen_at=now)
        session.add_all([exact, manual_target])
        await session.flush()
        service = KricTimetableCollectionService(test_settings)
        await service._sync_codes(session, codes)
        registry = await session.get(KricStationMappingRegistry, 1)
        assert registry is not None
        catalog_by_station = {row["station_code"]: row for row in registry.catalog_json}
        assert catalog_by_station["001"]["station_name"] == "서울역"
        assert catalog_by_station["002"]["station_name"] == "새역"
        assert {row["operator_code"] for row in registry.catalog_json} == {"S1"}
        assert {row["station_code"] for row in registry.automatic_mappings_json} == {"001"}
        registry.manual_mappings_json = [{"operator_code": "S1", "line_code": "02", "station_code": "002",
            "rail_station_identity_key": manual_target.identity_key, "note": "기관 자료 확인"}]
        await session.commit()

        rows = await service._sync_codes(session, codes)
        await session.commit()
        assert rows[0].rail_station_id == exact.id
        assert rows[1].rail_station_id == manual_target.id
        refreshed = await session.get(KricStationMappingRegistry, 1)
        assert refreshed is not None and refreshed.manual_mappings_json[0]["station_code"] == "002"
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("period,status,source,hour,stale,expected", [
    (None, "success", "kasi_holiday_info", 3, False, "calendar"),
    ("8", "success", "kasi_holiday_info", 3, False, "selected_period"),
    (None, "sample", "sample_holiday_info", 3, False, "calendar_unavailable"),
    (None, "upstream_error", "kasi_holiday_info", 3, False, "calendar_unavailable"),
    (None, "success", "kasi_holiday_info", 17, False, "overnight_unresolved"),
    (None, "success", "kasi_holiday_info", 3, True, "calendar"),
])
async def test_read_models_avoid_invented_next_train(test_settings, monkeypatch, period, status, source, hour, stale, expected):
    now = datetime(2026, 9, 27, hour, tzinfo=UTC)
    monkeypatch.setattr("app.services.rail_timetable.now_utc", lambda: now)
    engine, factory = create_engine_and_session_factory(test_settings.database_url)
    await init_database(engine)
    async with factory() as session:
        if status == "success" and source == "kasi_holiday_info":
            session.add(RailServiceDay(service_date=(now + timedelta(hours=9)).date(), day_code="9", verified_at=now))
        target = place(now)
        session.add(target)
        await session.flush()
        station = KricStationCode(operator_code="S1", line_code="03", station_code="0312", operator_name="운영기관", line_name="3호선", station_name="테스트역", rail_station_id=target.id, active=True, last_seen_at=now)
        session.add(station)
        await session.flush()
        session.add(KricTimetableSnapshot(station_id=station.id, day_code=period or "9", collected_at=now - timedelta(hours=49 if stale else 1), items_json=[
            {"departure_time": "000030", "train_number": "0001"},
            {"departure_time": "235960", "train_number": "bad"},
            {"departure_time": "140030", "train_number": "0012"},
        ]))
        await session.commit()
        result = await stored_rail_timetables(session, [target], period)
        assert result.basis == expected
        if expected in {"calendar_unavailable", "overnight_unresolved"}:
            assert result.items[0].status == "day_unresolved"
        next_train = result.items[0].next_departure
        if expected == "calendar" and not stale:
            assert next_train.train_number == "0012"
        else:
            assert next_train is None
        if period or expected == "calendar":
            assert result.items[0].items[0].departure_time == "000030"
            assert result.items[0].stale == stale
        summary = await stored_rail_timetables(session, [target], period, summary_only=True)
        assert summary.items[0].items == []
        assert summary.items[0].next_departure == result.items[0].next_departure
        assert summary.items[0].departure_count == result.items[0].departure_count
    await engine.dispose()


def test_rail_api_input_boundaries_and_missing_place(client):
    for ids in ["", "-1", "0", "a", "1,2,3,4,5,6", "١", "2147483648", "999999999999999999999999"]:
        assert client.get("/v1/forest/rail/timetables", params={"place_ids": ids}).status_code == 422
    assert client.get("/v1/forest/rail/timetables", params={"place_ids": "999999"}).status_code == 404
    assert client.get("/v1/forest/rail/timetables", params={"place_ids": "2147483647"}).status_code == 404
    assert client.get("/v1/forest/rail/timetables", params={"place_ids": "1", "day_code": "0"}).status_code == 422


def test_rail_marker_api_batch_boundaries(client):
    for ids in ["", "-1", "0", "a", "1,", "١", "2147483648", ",".join(["1"] * 301)]:
        assert client.get("/v1/forest/rail/departures", params={"place_ids": ids}).status_code == 422
    assert client.get("/v1/forest/rail/departures", params={"place_ids": "999999"}).status_code == 404
    assert client.get("/v1/forest/rail/departures", params={"place_ids": ",".join(["1"] * 300)}).status_code == 404


def test_rail_marker_api_strips_full_timetable_and_deduplicates(client, monkeypatch):
    from contextlib import asynccontextmanager
    from app.schemas import RailDepartureSummaryResponse, RailTimetableResponse, RailTimetableItem, RailDepartureItem
    now = datetime(2026, 9, 28, 3, tzinfo=UTC)
    target = place(now)
    target.id = 1
    class Session:
        async def scalars(self, statement):
            return SimpleNamespace(all=lambda: [target])
    @asynccontextmanager
    async def db():
        yield Session()
    monkeypatch.setattr(client.app.state, "session_factory", db)
    departure = RailDepartureItem(departure_time="140000")
    lookup = AsyncMock(return_value=RailTimetableResponse(generated_at=now, basis="calendar", day_code="8", items=[
        RailTimetableItem(place_id=1, station_name="역", status="stored", next_departure=departure, departure_count=2, items=[departure, departure]),
    ]))
    monkeypatch.setattr("app.main.stored_rail_timetables", lookup)
    response = client.get("/v1/forest/rail/departures", params={"place_ids": "1,1"})
    assert response.status_code == 200
    body = response.json()
    assert "items" not in body["items"][0]
    assert body["items"][0]["departure_count"] == 2
    assert body["items"][0]["next_departure"]["departure_time"] == "140000"
    RailDepartureSummaryResponse.model_validate(body)
    assert lookup.await_args.kwargs == {"summary_only": True, "allow_holiday_fallback": False}
    assert len(lookup.await_args.args[1]) == 1


def test_rail_marker_api_300_distinct_stations_uses_five_reads(client, monkeypatch):
    import asyncio
    from sqlalchemy import event

    now = datetime(2026, 9, 28, 3, tzinfo=UTC)
    monkeypatch.setattr("app.services.rail_timetable.now_utc", lambda: now)

    async def seed():
        async with client.app.state.session_factory() as session:
            targets = [place(now, f"대량검증역{i}") for i in range(300)]
            session.add_all(targets)
            await session.flush()
            codes = [KricStationCode(operator_code="S1", line_code="03", station_code=f"{i:04d}",
                operator_name="운영기관", line_name="3호선", station_name=target.station_name,
                rail_station_id=target.id, active=True, last_seen_at=now) for i, target in enumerate(targets)]
            session.add_all(codes)
            session.add(RailServiceDay(service_date=now.date(), day_code="8", verified_at=now))
            await session.flush()
            for i, station in enumerate(codes):
                session.add(KricTimetableSnapshot(station_id=station.id, day_code="8", collected_at=now,
                    items_json=[{"departure_time": "140000", "train_number": f"{j:04d}",
                        "terminal_station_code": f"{(i + 1) % 300:04d}"} for j in range(344)]))
            await session.commit()
            return [target.id for target in targets]

    ids = asyncio.run(seed())
    reads = []
    def count_reads(_conn, _cursor, statement, _params, _context, _many):
        if statement.lstrip().upper().startswith("SELECT"):
            reads.append(statement)
    event.listen(client.app.state.engine.sync_engine, "before_cursor_execute", count_reads)
    try:
        response = client.get("/v1/forest/rail/departures", params={"place_ids": ",".join(map(str, ids))})
    finally:
        event.remove(client.app.state.engine.sync_engine, "before_cursor_execute", count_reads)
    assert response.status_code == 200
    items = {row["place_id"]: row for row in response.json()["items"]}
    assert len(items) == 300
    assert len(reads) == 5  # 장소·달력·코드·스냅샷·최근 수집 결과 각각 한 번, 역별 조회 없음
    assert len(response.content) < 200_000
    for i, place_id in enumerate(ids):
        item = items[place_id]
        assert item["status"] == "stored"
        assert item["departure_count"] == 344
        assert "items" not in item
        assert item["next_departure"]["destination_name"] == f"대량검증역{(i + 1) % 300}"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,source", [("success", "kasi_holiday_info"), ("sample", "sample_holiday_info"), ("upstream_error", "kasi_holiday_info")])
async def test_verified_calendar_only_and_preservation(test_settings, monkeypatch, status, source):
    now = datetime(2026, 9, 28, 3, tzinfo=UTC)  # 월요일을 공휴일 표본으로 지정한다.
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: now)
    response = SimpleNamespace(status=status, source=source, items=[SimpleNamespace(local_date=now.date(), is_holiday=True)])
    lookup = AsyncMock(return_value=response)
    monkeypatch.setattr("app.services.kric_collection.HolidayService.get_holidays", lookup)
    settings = test_settings.model_copy(update={"data_go_kr_service_key": "fake"})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    old = now - timedelta(days=3)
    async with factory() as session:
        session.add(RailServiceDay(service_date=now.date(), day_code="9", verified_at=old))
        await session.commit()
        await KricTimetableCollectionService(settings)._sync_calendar(session)
        await session.commit()
        rows = (await session.scalars(select(RailServiceDay).order_by(RailServiceDay.service_date))).all()
        assert rows[0].day_code == "9"
        if status == "success":
            assert len(rows) == 32
            assert rows[1].day_code == "8"
            assert rows[5].day_code == "7"
            assert rows[6].day_code == "9"
        else:
            assert len(rows) == 1
            assert rows[0].verified_at.replace(tzinfo=UTC) == old
    await engine.dispose()


@pytest.mark.asyncio
async def test_daily_refresh_allows_one_batch_and_ambiguous_names_stay_unlinked(test_settings, monkeypatch):
    now = datetime(2026, 9, 27, 3, tzinfo=UTC)
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: now)
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 1})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    fake = FakeClient()
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(), code("different")), None)), client_factory=lambda *a, **kw: fake)
    async with factory() as session:
        session.add_all([place(now), CollectionRun(trigger=TRIGGER, started_at=now - timedelta(hours=48), status="failed")])
        await session.commit()
        result = await service.collect(session)
        assert result["status"] == "success"
        assert result["linked_station_count"] == 0
        assert len(fake.calls) == 1
    await engine.dispose()


@pytest.mark.asyncio
async def test_postgres_lease_survives_commits_and_releases(test_settings):
    engine, factory = create_engine_and_session_factory(test_settings.database_url)
    if engine.dialect.name != "postgresql":
        await engine.dispose()
        pytest.skip("PostgreSQL advisory lock 통합 검증")
    service = KricTimetableCollectionService(test_settings)
    async with factory() as first, factory() as second:
        async with service._lease(first) as acquired:
            assert acquired
            await first.commit()
            async with service._lease(second) as other:
                assert not other
        async with service._lease(second) as released:
            assert released
    await engine.dispose()


@pytest.mark.asyncio
async def test_incomplete_calendar_cannot_overwrite_saved_holiday(test_settings, monkeypatch):
    from kasi._http import KasiHttpResult
    now = datetime(2026, 9, 28, 3, tzinfo=UTC)
    old = now - timedelta(days=3)
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: now)
    # dateName이 빈 행: 실제 kasi holiday_month()가 KasiParseError로 그 달 전체를 거부해야 한다.
    row = {"dateKind": "01", "dateName": "", "isHoliday": "Y", "locdate": "20260928", "seq": 1}
    monkeypatch.setattr("kasi._http.KasiHttp.get_result", AsyncMock(return_value=KasiHttpResult(
        body={"items": {"item": row}, "pageNo": 1, "numOfRows": 50, "totalCount": 1},
        request={}, response={"status_code": 200},
    )))
    settings = test_settings.model_copy(update={"data_go_kr_service_key": "fake"})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    async with factory() as session:
        session.add(RailServiceDay(service_date=now.date(), day_code="9", verified_at=old))
        await session.commit()
        await KricTimetableCollectionService(settings)._sync_calendar(session)
        await session.commit()
        saved = await session.get(RailServiceDay, now.date())
        assert saved.day_code == "9"
        assert saved.verified_at.replace(tzinfo=UTC) == old
    await engine.dispose()


@pytest.mark.asyncio
@pytest.mark.parametrize("count,items", [
    (None, []), ("bad", []), (0.0, []), (False, []),
    (0, [{"locdate": "20260928", "dateName": "휴일", "isHoliday": "Y"}]),
])
async def test_actual_kasi_parser_cannot_turn_unverified_month_into_weekday(
    test_settings, monkeypatch, count, items,
):
    from kasi._http import KasiHttpResult
    now = datetime(2026, 9, 28, 3, tzinfo=UTC)
    old = now - timedelta(days=3)
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: now)
    body = {"items": {"item": items}, "pageNo": 1, "numOfRows": 50}
    if count is not None:
        body["totalCount"] = count
    # Page를 가짜로 만들지 않고 고정 provider의 _get_page/모델 변환을 그대로 통과한다.
    monkeypatch.setattr("kasi._http.KasiHttp.get_result", AsyncMock(return_value=KasiHttpResult(
        body=body, request={}, response={"status_code": 200},
    )))
    settings = test_settings.model_copy(update={"data_go_kr_service_key": "fake"})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    async with factory() as session:
        session.add(RailServiceDay(service_date=now.date(), day_code="9", verified_at=old))
        await session.commit()
        await KricTimetableCollectionService(settings)._sync_calendar(session)
        await session.commit()
        saved = await session.get(RailServiceDay, now.date())
        assert saved.day_code == "9"
        assert saved.verified_at.replace(tzinfo=UTC) == old
    await engine.dispose()


@pytest.mark.asyncio
async def test_wait_cannot_start_request_after_batch_deadline(test_settings, monkeypatch):
    start = datetime(2026, 9, 27, 3, tzinfo=UTC)
    clock = [start]
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: clock[0])
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake"})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    fake = FakeClient()
    original = fake.get_station_timetable
    async def fetch(**params):
        result = await original(**params)
        clock[0] = start + timedelta(hours=3, seconds=-1)
        return result
    async def sleep(seconds):
        clock[0] += timedelta(seconds=seconds)
    fake.get_station_timetable = fetch
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(),), None)), client_factory=lambda *a, **kw: fake, sleep=sleep)
    async with factory() as session:
        result = await service.collect(session)
        assert result["stored_snapshot_count"] == 1
        assert len(fake.calls) == 1
    await engine.dispose()


def test_provider_coverage_counts_active_codes_and_freshness(client):
    import asyncio
    async def seed():
        now = datetime.now(UTC)
        async with client.app.state.session_factory() as session:
            target = place(now)
            session.add(target)
            await session.flush()
            for index in range(3):
                station = KricStationCode(operator_code="S1", line_code="03", station_code=str(index), operator_name="운영기관", line_name="3호선", station_name=f"역{index}", rail_station_id=target.id if index == 0 else None, active=index < 2, last_seen_at=now)
                session.add(station)
                await session.flush()
                session.add(KricTimetableSnapshot(station_id=station.id, day_code="9", collected_at=now - timedelta(hours=49 if index == 1 else 1), items_json=[]))
            await session.commit()
    asyncio.run(seed())
    coverage = client.get("/v1/forest/providers").json()["kric_coverage"]
    assert coverage["station_count"] == 2
    assert coverage["linked_station_count"] == 1
    assert coverage["expected_snapshots"] == 6
    assert coverage["stored_snapshots"] == 2
    assert coverage["fresh_snapshots"] == 1
    assert coverage["oldest_collected_at"]


@pytest.mark.asyncio
@pytest.mark.parametrize("age,status", [(0.5, "throttled"), (2, "not_collected")])
async def test_skipped_kric_guard_is_visible_without_claiming_collection(test_settings, monkeypatch, age, status):
    from app.services.provider_status import provider_status
    now = datetime(2026, 9, 27, 4, 40, tzinfo=UTC)
    monkeypatch.setattr("app.services.provider_status.now_utc", lambda: now)
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake"})
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    async with factory() as session:
        session.add(CollectionRun(started_at=now - timedelta(hours=age), finished_at=now, trigger=TRIGGER, status="skipped"))
        await session.commit()
        response = await provider_status(session, settings)
        item = next(item for item in response.items if item.source == "kric_timetable")
        assert item.status == status
        assert item.last_success_at is None
        assert item.last_started_at is None
        assert item.next_due_at == ((now - timedelta(hours=age)).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
        assert item.error_code is None
    await engine.dispose()


@pytest.mark.asyncio
async def test_confirmed_no_data_station_waits_a_week_but_budget_deferred_one_returns_next_day(test_settings, monkeypatch):
    # 저장본이 없는 역·요일이 두 조회 모두 03이면 7일 동안 다시 묻지 않는다. 예산 때문에 대체 조회를
    # 못 한 역은 확정이 아니므로 다음 날 다시 묻는다(시간당 예산을 저장본 갱신에 돌려준다).
    clock = [datetime(2026, 12, 11, 1, 0, tzinfo=UTC)]
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: clock[0])
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 5})
    fake = FakeClient()
    async def no_data(**params):
        fake.calls.append(params)
        raise KricNoDataError("03")
    fake.get_station_timetable = fake.get_subway_timetable = no_data
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(),), None)), client_factory=lambda *a, **kw: fake, sleep=AsyncMock())
    async with factory() as session:
        await service.collect(session)  # 5회: 두 요일 확정(4회) + 마지막 요일은 1차 조회만 하고 예산 소진
        outcomes = {row.day_code: row.outcome for row in (await session.scalars(select(KricTimetableAttempt))).all()}
        assert sorted(outcomes.values()) == ["no_data", "no_data", "pending"]
        deferred_day = next(day for day, value in outcomes.items() if value == "pending")
        clock[0] += timedelta(hours=25)
        fake.calls.clear()
        await service.collect(session)
        assert {row["day_code"] for row in fake.calls} == {deferred_day}
        clock[0] += timedelta(days=6)  # 처음 확정한 두 요일만 7일이 지났다. 다음 날 확정한 요일은 아직 쉰다.
        fake.calls.clear()
        await service.collect(session)
        assert {row["day_code"] for row in fake.calls} == {"7", "8", "9"} - {deferred_day}
    await engine.dispose()


@pytest.mark.asyncio
async def test_no_data_for_station_with_previous_table_is_retried_next_day(test_settings, monkeypatch):
    # 예전 저장본이 있는 역의 03은 일시적일 수 있으므로 보류하지 않고 다음 날 다시 묻는다.
    clock = [datetime(2026, 12, 11, 1, 0, tzinfo=UTC)]
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: clock[0])
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 20})
    fake = FakeClient()
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(),), None)), client_factory=lambda *a, **kw: fake, sleep=AsyncMock())
    async with factory() as session:
        await service.collect(session)  # 빈 성공 응답도 저장본이다.
        assert await session.scalar(select(func.count()).select_from(KricTimetableSnapshot)) == 3
        async def no_data(**params):
            fake.calls.append(params)
            raise KricNoDataError("03")
        fake.get_station_timetable = fake.get_subway_timetable = no_data
        clock[0] += timedelta(hours=25)
        await service.collect(session)
        assert [row.outcome for row in (await session.scalars(select(KricTimetableAttempt))).all()] == ["no_data"] * 3
        clock[0] += timedelta(hours=25)
        fake.calls.clear()
        await service.collect(session)
        assert {row["day_code"] for row in fake.calls} == {"7", "8", "9"}
    await engine.dispose()


@pytest.mark.asyncio
async def test_week_old_no_data_recheck_waits_behind_expired_stored_tables(test_settings, monkeypatch):
    # 7일 보류가 끝난 "데이터 없음" 역은 저장본이 없어도 만료된 저장본 갱신보다 먼저 예산을 쓰지 않는다.
    clock = [datetime(2026, 12, 11, 1, 0, tzinfo=UTC)]
    monkeypatch.setattr("app.services.kric_collection.now_utc", lambda: clock[0])
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake", "kric_timetable_max_calls": 20})
    fake = FakeClient()
    async def timetable(**params):
        fake.calls.append(params)
        if params["station_code"] == "0313":
            raise KricNoDataError("03")
        return []
    fake.get_station_timetable = fake.get_subway_timetable = timetable
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = KricTimetableCollectionService(settings, code_fetcher=AsyncMock(return_value=((code(), code("0313", "빈역")), None)),
        client_factory=lambda *a, **kw: fake, sleep=AsyncMock())
    async with factory() as session:
        await service.collect(session)
        assert await session.scalar(select(func.count()).select_from(KricTimetableSnapshot)) == 3
        clock[0] += timedelta(days=8)
        fake.calls.clear()
        service.settings = settings.model_copy(update={"kric_timetable_max_calls": 3})
        await service.collect(session)
        assert [row["station_code"] for row in fake.calls] == ["0312"] * 3
    await engine.dispose()
