"""원천 형식 변경(schema drift)을 조용한 None·빈 결과로 넘기지 않는 회귀(2026-12-02 휴게소 필드 개명 사고)."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import quote

import pytest
from kric import (HumetroSchemaError, HumetroTimetableEntry, HumetroTimetablePage, StationCodeInfo,
                  StationTimetableEntry, SubwayTimetableEntry)
from krex.codes import Direction, ServiceAreaClass
from sqlalchemy import select, update

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.models import BusTerminalReference, CollectionRun, KricTimetableAttempt, KricTimetableSnapshot, RawApiResponse
from app.services.kric_collection import SCHEMA_DRIFT_STATUS, KricTimetableCollectionService, aware, kric_timetable_items
from app.services.place_locations import (FAILED_TARGET_BACKOFF_SLACK, PlaceLocationCollectionService, _target_failure,
                                          check_vworld_geocode_drift)
from app.services.rest_area_collection import _DIRECTIONS, _FACILITY_CLASSES, _code_label
from app.services.schema_drift import (
    SOURCE_SCHEMA_DRIFT,
    SOURCE_WIDE_DRIFT_PREFIX,
    SourceSchemaDriftError,
    check_schema_drift,
    classified_error_name,
    is_schema_drift_error,
    is_source_wide_drift_record,
    mentions_schema_drift,
    run_error_message,
)
from test_service_exports import export_client  # noqa: F401 — fixture 재사용

FIELDS = {"route_name": ("routeNm", "roadRouteNm"), "direction": ("directionContent",)}
SECRET = "k/ey+1=="  # URL 인코딩 형태가 원문과 달라지는 키


class KrexSchemaDriftError(Exception):  # 라이브러리 drift 예외의 대역(이름 관례)
    pass


class HumetroSchemaDriftError(HumetroSchemaError):  # python-kric-api drift 예외의 대역
    pass


def test_missing_key_in_every_row_is_drift_but_empty_value_and_sparse_key_are_not() -> None:
    check_schema_drift("src", "ep", [], FIELDS)  # 행이 없으면 볼 것이 없다.
    # 키는 있는데 값이 비었다 — 정상 None이다.
    check_schema_drift("src", "ep", [{"routeNm": "", "directionContent": None}], FIELDS)
    # 일부 행에만 없다 — 희소 필드다.
    check_schema_drift("src", "ep", [{"routeNm": "경부선"}, {"roadRouteNm": "x", "directionContent": "상행"}], FIELDS)
    with pytest.raises(SourceSchemaDriftError) as caught:
        check_schema_drift("krex", "restarea", [{"roadRouteNm": "경부선", "roadRouteDrc": "서울-비밀값"}], FIELDS,
                           known=("svarCd",))
    error = caught.value
    assert error.missing == {"direction": ("directionContent",)}
    assert error.unexpected == ("roadRouteDrc",)
    message = str(error)
    assert "direction(directionContent)" in message and "roadRouteDrc" in message and "restarea" in message
    assert "비밀값" not in message and "경부선" not in message  # 값은 싣지 않는다.


def test_unexpected_key_list_is_bounded() -> None:
    row = {f"k{index:02d}": 1 for index in range(30)}
    with pytest.raises(SourceSchemaDriftError) as caught:
        check_schema_drift("src", "ep", [row], {"name": ("name",)})
    assert len(caught.value.unexpected) == 10


def test_run_error_message_keeps_drift_detail_only_and_masks_every_key_form() -> None:
    encoded = quote(SECRET, safe="")
    error = KrexSchemaDriftError(f"restarea missing routeNm raw={SECRET} enc={encoded} "
                                 f"url=https://x/api?serviceKey=other-key&a=1")
    assert is_schema_drift_error(error)
    text = run_error_message(error, secrets=(SECRET, None))
    assert text.startswith("KrexSchemaDriftError: restarea missing routeNm")
    assert SECRET not in text and encoded not in text and "other-key" not in text
    assert run_error_message(ValueError(f"https://x?serviceKey={SECRET}")) == "ValueError"
    assert len(run_error_message(SourceSchemaDriftError("s", "e" * 1000, {"a": ("a",)}, ()))) == 500
    # code만 있는 라이브러리 예외도 drift다(python-krex-api#23 `code`).
    coded = ValueError("rows lost conzoneId")
    coded.code = "SCHEMA_DRIFT"  # type: ignore[attr-defined]
    assert is_schema_drift_error(coded)
    assert run_error_message(coded).startswith("ValueError[SCHEMA_DRIFT]: ")
    assert mentions_schema_drift(run_error_message(coded)) and not mentions_schema_drift("ValueError: x")


def test_rest_area_code_mapping_keeps_codes_outside_its_table_as_flags() -> None:
    unmapped: dict[str, str] = {}
    assert _code_label(_DIRECTIONS, Direction.UP, "direction", unmapped) == "up"
    assert _code_label(_FACILITY_CLASSES, ServiceAreaClass.GAS_STATION, "facility_class", unmapped) == "gas_station"
    assert _code_label(_DIRECTIONS, None, "direction", unmapped) is None
    assert unmapped == {}
    # krex Direction은 다른 엔드포인트와 공유해 방위값도 가진다. 컬럼은 비우되 원천 코드를 흔적으로 남긴다.
    assert _code_label(_DIRECTIONS, Direction.EAST, "direction", unmapped) is None
    assert unmapped == {"direction": "E"}


def test_vworld_geocode_drift_is_checked_only_on_ok_response() -> None:
    ok = {"status": "OK", "refined": {"text": "t", "structure": {
        "level1": "a", "level2": "b", "level4L": "c", "level5": "1"}},
        "result": {"crs": "EPSG:4326", "point": {"x": "127", "y": "37"}}}
    check_vworld_geocode_drift(ok)
    check_vworld_geocode_drift({"status": "NOT_FOUND"})
    renamed = {**ok, "refined": {"text": "t", "structure": {
        "level1": "a", "level2": "b", "roadName": "c", "level5": "1"}}}
    with pytest.raises(SourceSchemaDriftError, match="level4L"):
        check_vworld_geocode_drift(renamed)


# ---- VWorld 좌표 보강: 대상 하나의 drift는 그 대상의 실패, 두 곳이면 원천 전체 -------------------------------

def _search_item(query: str, *, drifted: bool) -> dict:
    title_key = "name" if drifted else "title"  # 형식 변경: `title` → `name`
    return {title_key: query, "category": "도로시설 > 버스터미널/정류장 > 시외버스터미널",
            "point": {"x": "128.8", "y": "37.7"}, "address": {"parcel": "강원특별자치도 강릉시"}}


def _vworld(drifted_queries: set[str], *, library_error: bool = False):
    class Client:
        calls: list[str] = []

        def __init__(self, **_kwargs) -> None:
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def search_place(self, query: str, *, size: int):
            Client.calls.append(query)
            if query in drifted_queries and library_error:
                raise KrexSchemaDriftError("search(place) items: title(title) 키 없음")
            item = _search_item(query, drifted=query in drifted_queries)
            return {"response": {"status": "OK", "record": {"total": "1"}, "result": {"items": [item]}}}
    return Client


def _bus(terminal_id: str, name: str) -> BusTerminalReference:
    now = now_utc()
    return BusTerminalReference(source="data_go_kr_tago", service_type="intercity", terminal_id=terminal_id,
                                terminal_name=name, city_name="강원도", first_seen_at=now, last_seen_at=now,
                                raw_item_json={})


def _place_settings(tmp_path: Path, name: str) -> Settings:
    return Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / name}", seed_sample_data=False,
                    place_location_collection_enabled=True, vworld_api_key="test-key")


@pytest.fixture
def no_place_sleep(monkeypatch):
    async def no_sleep(_seconds: float) -> None:
        return None
    monkeypatch.setattr("app.services.place_locations.asyncio.sleep", no_sleep)


def test_one_drifting_target_does_not_stop_the_other_targets(tmp_path: Path, no_place_sleep) -> None:
    """예: 세종 주소 하나의 특이 응답. 그 대상만 실패로 남고 뒤 대상은 계속 저장된다(하루 실행 전체를 멈추지 않는다)."""
    settings = _place_settings(tmp_path, "one.sqlite3")
    engine, factory = create_engine_and_session_factory(settings.database_url)
    client = _vworld({"강릉시외버스터미널"})

    async def run() -> None:
        await init_database(engine)
        async with factory() as session:
            session.add_all([_bus("B1", "강릉"), _bus("B2", "동해"), _bus("B3", "속초")])
            await session.commit()
            result = await PlaceLocationCollectionService(settings, client_factory=client).collect(session)
            assert result["status"] == "partial_success"
            assert result["schema_drift_targets"] == 1 and result["provider_failed"] == 1
            assert result["bus_locations"] == 2  # 뒤 대상은 저장
            receipts = (await session.scalars(select(RawApiResponse).where(
                RawApiResponse.parse_status == "failed"))).all()
            assert len(receipts) == 1 and "title(title)" in receipts[0].parse_error
            # 같은 대상의 반복 drift는 대상 실패로 센다(매일 다시 부르지 않게).
            assert _target_failure(receipts[0].parse_status, receipts[0].parse_error) is True
        await engine.dispose()

    asyncio.run(run())


def test_drift_on_two_targets_fails_the_run_and_spares_their_backoff(tmp_path: Path, no_place_sleep) -> None:
    settings = _place_settings(tmp_path, "two.sqlite3")
    engine, factory = create_engine_and_session_factory(settings.database_url)
    client = _vworld({"강릉시외버스터미널", "동해시외버스터미널"}, library_error=True)

    async def run() -> None:
        await init_database(engine)
        async with factory() as session:
            session.add_all([_bus("B1", "강릉"), _bus("B2", "동해"), _bus("B3", "속초")])
            await session.commit()
            with pytest.raises(KrexSchemaDriftError):
                await PlaceLocationCollectionService(settings, client_factory=client).collect(session)
        drifted = {"강릉시외버스터미널", "동해시외버스터미널"}
        assert drifted <= set(client.calls) and client.calls[-1] in drifted  # 두 번째 drift에서 멈춘다
        async with factory() as session:
            run_row = await session.scalar(select(CollectionRun))
            assert run_row.status == "failed" and "title(title)" in run_row.error_message
            receipts = (await session.scalars(select(RawApiResponse))).all()
            assert len(receipts) == 2
            assert all(is_source_wide_drift_record(row.parse_error) for row in receipts)
            assert all(_target_failure(row.parse_status, row.parse_error) is None for row in receipts)
        await engine.dispose()

    asyncio.run(run())


def test_source_wide_drift_does_not_push_a_target_into_long_backoff(tmp_path: Path) -> None:
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'backoff.sqlite3'}", seed_sample_data=False)
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def receipts(session, endpoint: str, error: str) -> RawApiResponse:
        now = now_utc()
        rows = [RawApiResponse(source="vworld_place", endpoint=endpoint, request_params_json={}, status_code=0,
                               body_text="null", received_at=now - timedelta(days=3 - index),
                               parse_status="failed", parse_error=error) for index in range(3)]
        session.add_all(rows)
        await session.commit()
        return rows[-1]

    async def run() -> None:
        await init_database(engine)
        async with factory() as session:
            wide = await receipts(session, "vworld:port:P1", SOURCE_WIDE_DRIFT_PREFIX + "KrexSchemaDriftError: x")
            single = await receipts(session, "vworld:port:P2", "SourceSchemaDriftError: getcoord level2 없음")
            assert await PlaceLocationCollectionService._retry_after(session, "vworld:port:P1", wide) == (
                timedelta(days=1) - FAILED_TARGET_BACKOFF_SLACK)
            assert await PlaceLocationCollectionService._retry_after(session, "vworld:port:P2", single) == (
                timedelta(days=4) - FAILED_TARGET_BACKOFF_SLACK)
        await engine.dispose()

    asyncio.run(run())


# ---- KRIC·HUmetro 시간표 -----------------------------------------------------------------------------------------

def test_kric_items_map_real_sdk_rows_and_name_a_renamed_field() -> None:
    station = StationTimetableEntry("S1", "03", "0312", "8", "평일", None, "091500", "0310", "0399", "1001")
    subway = SubwayTimetableEntry("S1", "03", "0312", "8", "평일", "091000", "091500", "1002")
    assert kric_timetable_items([station], "convenientInfo/stationTimetable")[0] == {
        "arrival_time": None, "departure_time": "091500", "origin_station_code": "0310",
        "terminal_station_code": "0399", "train_number": "1001", "provider_operation": "convenientInfo/stationTimetable"}
    assert kric_timetable_items([subway], "trainUseInfo/subwayTimetable")[0]["terminal_station_code"] is None

    @dataclass
    class Renamed:  # SDK가 `terminal_station_code`를 `terminal_code`로 바꾼 행
        arrival_time: str | None
        departure_time: str
        origin_station_code: str
        terminal_code: str
        train_number: str

    with pytest.raises(SourceSchemaDriftError, match="terminal_station_code"):
        kric_timetable_items([Renamed(None, "091500", "0310", "0399", "1")], "convenientInfo/stationTimetable")


class _Kric:
    def __init__(self, *, renamed: bool = False) -> None:
        self.calls: list[dict] = []
        self.renamed = renamed

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get_station_timetable(self, **params):
        self.calls.append(params)
        if self.renamed:
            return [SimpleNamespace(rail_operator_code=params["rail_operator_code"], line_code=params["line_code"],
                station_code=params["station_code"], day_code=params["day_code"], arrival_time=None,
                departure_time="091500", origin_station_code="0310", terminal_code="0399", train_number="1")]
        return [StationTimetableEntry(params["rail_operator_code"], params["line_code"], params["station_code"],
                                      params["day_code"], "평일", None, "091500", "0310", "0399", "1001")]


class _Humetro:
    def __init__(self, *, drift: bool) -> None:
        self.calls = 0
        self.drift = drift

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get_station_page_for_kric(self, *, line_code, station_code, direction=None):
        self.calls += 1
        if self.drift:
            raise HumetroSchemaDriftError("stationtime 표: 출발시각 열 없음")
        chosen = direction or "0"
        rows = tuple(HumetroTimetableEntry("BS", line_code, station_code, "동매", day, "09:03", "09:03", "다대포", "195",
                                           chosen) for day in ("7", "8", "9"))
        return HumetroTimetablePage(line_code, station_code, "동매", chosen, ("0",), rows, "a" * 64,
                                    source_station_code=station_code)


def _kric_service(settings, kric, humetro, codes):
    service = KricTimetableCollectionService(settings, client_factory=lambda *a, **kw: kric,
                                             humetro_client_factory=lambda **kw: humetro,
                                             code_fetcher=AsyncMock(return_value=(codes, None)), sleep=AsyncMock())
    service._sync_calendar = AsyncMock()
    return service


KRIC_CODE = StationCodeInfo(rail_operator_code="S1", rail_operator_name="운영기관", line_code="03",
                            line_name="3호선", station_code="0312", station_name="테스트역")
HUMETRO_CODE = StationCodeInfo(rail_operator_code="BS", rail_operator_name="부산교통공사", line_code="1",
                               line_name="1호선", station_code="100", station_name="동매")


@pytest.mark.asyncio
async def test_humetro_drift_blocks_only_humetro_and_kric_keeps_collecting(test_settings) -> None:
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake",
                                                "kric_timetable_max_calls": 10})
    kric, humetro = _Kric(), _Humetro(drift=True)
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = _kric_service(settings, kric, humetro, (HUMETRO_CODE, KRIC_CODE))
    async with factory() as session:
        result = await service.collect(session)
        assert result["status"] == "failed" and result["error_code"] == SOURCE_SCHEMA_DRIFT
        assert result["schema_drift_providers"] == ["humetro"]
        assert result["stored_snapshot_count"] == 3 and len(kric.calls) == 3  # KRIC 역은 3요일 모두 저장
        assert humetro.calls == 1
        run_row = await session.scalar(select(CollectionRun))
        assert "HumetroSchemaDriftError" in run_row.error_message and "출발시각" in run_row.error_message
        attempts = (await session.scalars(select(KricTimetableAttempt).where(
            KricTimetableAttempt.provider == "humetro"))).all()
        # pending·방금 시각으로 묶이지 않는다(막힘이 풀리면 바로 대상).
        assert attempts and all(row.outcome == "error" for row in attempts)
        assert all(now_utc() - aware(row.attempted_at) >= timedelta(hours=23) for row in attempts)

        # 다음 실행(한 시간 뒤): HUmetro는 24시간 막혀 부르지 않는다.
        await session.execute(update(CollectionRun).values(started_at=now_utc() - timedelta(hours=2)))
        await session.commit()
        await service.collect(session)
        assert humetro.calls == 1

        # 막힘이 풀리면(24시간 뒤) 묶인 역·요일이 바로 다시 대상이다.
        await session.execute(update(RawApiResponse).where(RawApiResponse.parse_status == SCHEMA_DRIFT_STATUS)
                              .values(received_at=now_utc() - timedelta(hours=25)))
        await session.execute(update(CollectionRun).values(started_at=now_utc() - timedelta(hours=26)))
        await session.commit()
        humetro.drift = False
        await service.collect(session)
        assert humetro.calls == 2
    await engine.dispose()


@pytest.mark.asyncio
async def test_kric_field_rename_is_recorded_with_the_field_name(test_settings) -> None:
    settings = test_settings.model_copy(update={"kric_timetable_collection_enabled": True, "kric_service_key": "fake",
                                                "kric_timetable_max_calls": 3})
    kric = _Kric(renamed=True)
    engine, factory = create_engine_and_session_factory(settings.database_url)
    await init_database(engine)
    service = _kric_service(settings, kric, _Humetro(drift=False), (KRIC_CODE,))
    async with factory() as session:
        result = await service.collect(session)
        assert result["status"] == "failed" and result["schema_drift_providers"] == ["kric"]
        assert len(kric.calls) == 1  # 첫 drift 뒤 KRIC는 이번 실행에서 막힌다
        assert await session.scalar(select(KricTimetableSnapshot)) is None
        run_row = await session.scalar(select(CollectionRun))
        assert "SourceSchemaDriftError" in run_row.error_message and "terminal_station_code" in run_row.error_message
    await engine.dispose()


# ---- KOMSA 항구 좌표 보충 -------------------------------------------------------------------------------------

def test_komsa_drift_is_counted_without_failing_the_maritime_refresh(tmp_path: Path) -> None:
    from kric import DomesticFerryPort

    from app.services.rail_maritime_collection import RailMaritimeCollectionService
    from test_rail_maritime_collection import _MaritimeClient

    class Client(_MaritimeClient):
        async def iter_ports(self, **kwargs):
            yield DomesticFerryPort(port_id="SEA10100", port_name="인천", raw={})

        async def get_port_calls(self, **_kwargs):
            raise KrexSchemaDriftError(f"port call 응답: lat(lat) 없음 serviceKey={SECRET}")

    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'komsa.sqlite3'}", seed_sample_data=False,
                        maritime_reference_collection_enabled=True, port_guideline_collection_enabled=False,
                        data_go_kr_service_key=SECRET)
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        service = RailMaritimeCollectionService(settings, maritime_client_factory=lambda *a, **kw: Client())
        async with factory() as session:
            result = await service.collect_maritime_reference(session)
            assert result["status"] == "partial_success"
            assert result["port_count"] == 1 and result["port_location_drift"] == 1
            receipt = await session.scalar(select(RawApiResponse).where(RawApiResponse.source == "komsa_port_call"))
            assert "lat(lat)" in receipt.parse_error and SECRET not in receipt.parse_error
        await engine.dispose()

    asyncio.run(run())


# ---- 예외 분류 -------------------------------------------------------------------------------------------------

def test_provider_error_subclass_is_classified_by_isinstance_not_exact_name() -> None:
    from kric import KricRateLimitError
    from vworld import VworldAuthError, VworldRateLimitError

    class VworldKeyExpiredError(VworldAuthError):
        pass

    class KricDailyQuotaError(KricRateLimitError):
        pass

    bases = (VworldAuthError, VworldRateLimitError)
    assert classified_error_name(VworldKeyExpiredError("x"), bases) == "VworldAuthError"
    assert classified_error_name(KricDailyQuotaError("x"), (KricRateLimitError,)) == "KricRateLimitError"
    assert classified_error_name(ValueError("x"), bases) is None


def test_krex_retry_classification_uses_code_and_keeps_one_envelope_retry() -> None:
    from krex import KrexParseError

    from app.services.forest_collection import ForestCollectionService

    transient = ForestCollectionService._transient_parse_error

    class KrexSchemaDriftError(KrexParseError):  # python-krex-api#23과 같은 계층·속성의 대역
        retryable = False

    # 행 형식 변경은 결정적이다(문장 앞머리와 무관).
    assert not transient(KrexParseError("traffic.flow list rows lost conzoneId", code="SCHEMA_DRIFT"))
    assert not transient(KrexSchemaDriftError("traffic.flow: 사라진 필드 conzone_id(conzoneId)", code="SCHEMA_DRIFT"))
    flagged = KrexParseError("whatever")
    flagged.retryable = False
    assert not transient(flagged)
    # 봉투 이상은 비정상 빈 페이지와 구분할 수 없어 한 번 다시 본다(drift 하위 클래스·retryable=False여도).
    assert transient(KrexParseError("traffic.flow envelope has no list", code="ENVELOPE_DRIFT"))
    assert transient(KrexSchemaDriftError("traffic.flow envelope has no count", code="ENVELOPE_DRIFT"))
    # 옛 문장 분류는 그대로.
    assert not transient(KrexParseError("failed to parse response record: 'conzoneId'"))
    assert transient(KrexParseError("JSON parse failure"))


@pytest.mark.parametrize("make_error, expected", [
    (lambda SchemaError: type("SchemaDriftError", (SchemaError,), {})("terminal_name(trmnlNm) 없음"),
     "VADAHUB_SCHEMA_CHANGED"),
    (lambda _SchemaError: ValueError("검증 실패"), "VADAHUB_SCHEMA_CHANGED"),
    (lambda _SchemaError: __import__("json").JSONDecodeError("truncated", "{", 1), "VADAHUB_SOURCE_FAILED"),
    (lambda _SchemaError: UnicodeDecodeError("utf-8", b"\xff", 0, 1, "bad byte"), "VADAHUB_SOURCE_FAILED"),
])
def test_vadahub_schema_classification(tmp_path: Path, make_error, expected) -> None:
    from vadahub import SchemaError

    from app.models import FerryReferenceSnapshot
    from app.schemas import FerryReferenceData, FerryReferenceRow
    from app.services.vadahub_collection import SOURCES, VadaHubCollectionService

    error = make_error(SchemaError)
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'ferry.sqlite'}",
                        vadahub_collection_enabled=True, vadahub_archive_directory=str(tmp_path / "archive"))
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def fetch(key):
        if key == "official_terminals":
            raise error
        return FerryReferenceData(dataset=key, title=SOURCES[key][0], source="vadahub:test",
            source_url="https://vadahub.go.kr/renew/spaceData/index.do", source_version="2019-12-10",
            source_sha256="a" * 64, collected_at=now_utc(),
            items=[FerryReferenceRow(record_id="001", kind="route", departure="목포", arrival="제주")])

    async def run() -> None:
        await init_database(engine)
        try:
            async with factory() as session:
                result = await VadaHubCollectionService(settings, fetcher=fetch).collect(session)
                detail = result["failure_details"][0]
                assert (detail["dataset"], detail["error_code"]) == ("official_terminals", expected)
                snapshot = await session.get(FerryReferenceSnapshot, "official_terminals")
                assert snapshot.last_error == type(error).__name__  # 공개 응답에는 이름만
                run_row = await session.scalar(select(CollectionRun).order_by(CollectionRun.id.desc()))
                assert run_row.status == "partial_success"
                assert ("terminal_name(trmnlNm)" in run_row.error_message) is (type(error).__name__ == "SchemaDriftError")
        finally:
            await engine.dispose()

    asyncio.run(run())


def test_dagster_failure_metadata_marks_schema_drift() -> None:
    from app.dagster.definitions import _redacted_failure

    drift = _redacted_failure(KrexSchemaDriftError("traffic.flow conzoneId 없음"))
    assert drift.metadata["error_code"].value == SOURCE_SCHEMA_DRIFT
    # 사슬을 끊고 다시 던진 예외도 문장으로 알아본다.
    wrapped = _redacted_failure(RuntimeError("KRIC collection failed: KricSchemaDriftError"))
    assert wrapped.metadata["error_code"].value == SOURCE_SCHEMA_DRIFT
    assert "error_code" not in _redacted_failure(RuntimeError("boom")).metadata


# ---- 실행 기록 가림(종단) ---------------------------------------------------------------------------------------

def test_rest_area_run_and_state_record_drift_with_keys_masked(export_client) -> None:
    from app.models import ForestCollectionState
    from app.services.rest_area_collection import REST_AREA_FOOD_SOURCE
    from test_rest_area_food import FakeKrex, _service
    from test_service_exports import _run

    class Drifted(FakeKrex):
        async def service_area_codes(self):
            raise KrexSchemaDriftError(f"0615 svarNm 없음 key={SECRET} enc={quote(SECRET, safe='')} "
                                       f"url=https://x?serviceKey={quote(SECRET, safe='')}")

    service = _service(export_client, Drifted([], []))
    service.settings.kex_ex_api_key = SECRET
    with pytest.raises(KrexSchemaDriftError):
        _run(export_client, service.collect_food)

    async def read(session):
        run_row = await session.scalar(select(CollectionRun).order_by(CollectionRun.id.desc()))
        state = await session.scalar(select(ForestCollectionState).where(
            ForestCollectionState.source == REST_AREA_FOOD_SOURCE))
        return run_row.error_message, state.last_error
    for text in _run(export_client, read):
        assert text.startswith("KrexSchemaDriftError: 0615 svarNm 없음")
        assert SECRET not in text and quote(SECRET, safe="") not in text


def test_public_parking_run_and_state_record_drift_with_keys_masked(client) -> None:
    from app.models import ForestCollectionState
    from app.services.public_parking_collection import SOURCE, PublicParkingCollectionService

    settings = client.app.state.settings.model_copy(update={
        "public_parking_collection_enabled": True, "data_go_kr_service_key": SECRET})

    async def iterate(**_):
        raise KrexSchemaDriftError(f"parking file: prkplceNo 없음 {SECRET} {quote(SECRET, safe='')}")
        yield  # pragma: no cover

    async def close():
        pass

    factory = lambda **_: SimpleNamespace(parking=SimpleNamespace(iter_file_pages=iterate), aclose=close)  # noqa: E731

    async def collect():
        async with client.app.state.session_factory() as session:
            result = await PublicParkingCollectionService(settings, client_factory=factory).collect(session)
            assert result["status"] == "failed"
            run_row = await session.scalar(select(CollectionRun).order_by(CollectionRun.id.desc()))
            state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == SOURCE))
            for text in (run_row.error_message, state.last_error):
                assert "prkplceNo" in text and SECRET not in text and quote(SECRET, safe="") not in text
    asyncio.run(collect())
