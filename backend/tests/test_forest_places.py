"""수목원·산림복지·국립공원 시설 수집: 식별자, 원천 값의 흠, 받기 실패의 분류, 저장.

`fixtures/forest_places.json`은 2026-12-22에 받은 공개 파일의 일부 행이다.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import httpx
import pytest
from knps.records import normalize_place_record
from knps.models import KnpsPlaceRecord
from krforest.catalog import FOREST_GO_FILE_DOWNLOAD_HISTORY_URL, FOREST_GO_FILE_DOWNLOAD_POPUP_URL
from krforest.exceptions import ForestApiError
from krforest.models import ForestSpatialPoint
from krforest.parser import parse_forest_welfare_institution
from sqlalchemy import select

from app.db.session import create_engine_and_session_factory, init_database
from app.models import ForestCollectionState, PlaceId, SourceFeature
from app.services.collection_failures import (
    PROVIDER_UNAVAILABLE, ChangedSourceFeatureSetError, IncompleteSourceCollectionError, ShrunkSourceFeatureSetError, SourceFileError,
    failure_code, is_transient)
from app.services.forest_places import select_arboretums, select_welfare
from app.services.national_parks import facility_id, select_facilities, select_geosites, select_shelters
from app.services.place_ids import forest_place_id
from app.services.provider_files import fetch_knps, fetch_krforest, sido_of
from app.services.schema_drift import SOURCE_SCHEMA_DRIFT
from app.services.source_feature_identity import make_payload_hash
from app.services.source_feature_types import FetchContext, Fetched, Selection, SourceFeatureRecord
from app.services.source_features import DATASETS, SourceFeatureCollectionService

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "forest_places.json").read_text(encoding="utf-8"))
FACILITIES = ("knps_visitor_centers", "knps_restrooms", "knps_campgrounds")


def rows(key: str) -> list:
    raw = FIXTURE[key]
    if key == "krforest_arboretums":
        return [ForestSpatialPoint.model_validate(row) for row in raw]
    if key == "krforest_welfare":
        return [parse_forest_welfare_institution(row) for row in raw]
    if key == "knps_shelters":
        return [KnpsPlaceRecord.model_validate(row) for row in raw]
    return [normalize_place_record("geosites" if key == "knps_geosites" else key, row) for row in raw]


SELECT = {
    "krforest_arboretums": select_arboretums, "krforest_welfare": select_welfare, "knps_shelters": select_shelters,
    "knps_geosites": select_geosites, **dict.fromkeys(FACILITIES, select_facilities)}


def test_dataset_constants_match_map():
    """Map 분류 코드와 데이터셋 이름. PinVi가 분류로 아이콘을 고른다."""
    assert {key: (spec.provider, spec.entity_type, spec.kind, spec.category)
            for key, spec in DATASETS.items() if key in FIXTURE} == {
        "krforest_arboretums": ("python-krforest-api", "arboretum", "place", "01030000"),
        "krforest_welfare": ("python-krforest-api", "forest_welfare", "place", "01000000"),
        "knps_visitor_centers": ("python-knps-api", "knps_facility", "place", "01060101"),
        "knps_restrooms": ("python-knps-api", "knps_facility", "place", "05060000"),
        "knps_campgrounds": ("python-knps-api", "knps_facility", "place", "03060100"),
        "knps_shelters": ("python-knps-api", "knps_facility", "place", "03080100"),
        "knps_geosites": ("python-knps-api", "geosite", "place", "01000000")}
    assert all(len(spec.trigger) <= 30 and len(spec.key) <= 40 for spec in DATASETS.values())


@pytest.mark.parametrize("key", FIXTURE)
def test_every_row_is_kept_whatever_the_order(key):
    listed = rows(key)
    selection = SELECT[key](listed)
    assert len(selection.records) == selection.received == len(FIXTURE[key])
    assert {row.source_entity_id for row in SELECT[key](listed[::-1]).records} == {
        row.source_entity_id for row in selection.records}
    json.dumps([row.raw for row in selection.records], allow_nan=False)


@pytest.mark.parametrize("key", FACILITIES)
def test_rounded_facility_numbers_are_restored(key):
    listed = rows(key)
    published = [row.source_id for row in listed]
    restored = [row.source_entity_id for row in select_facilities(listed).records]
    assert len(set(published)) < len(published) and len(set(restored)) == len(restored)
    for before, after in zip(published, restored, strict=True):
        rounded = "E" in before.upper() or before.endswith("0000")
        assert after != before if rounded else after == before
        if rounded:
            # 반올림한 값과 되살린 값은 앞자리가 같다.
            assert float(before) == pytest.approx(float(after), rel=0.01)


def test_facility_number_rules():
    codes = {"PO_CD": "1001", "CLASS_CD": "201", "SEQNO": "7"}
    assert facility_id({**codes, "ID_CD": "1.00102E+11"}) == "100102010007"
    assert facility_id({**codes, "ID_CD": "100000000000"}) == "100102010007"
    assert facility_id({**codes, "ID_CD": None}) == "100102010007"
    # 원천의 온전한 번호가 옆 열과 달라도 원천 번호를 쓴다(2026-12-22 야영장 1행).
    assert facility_id({"PO_CD": "103", "CLASS_CD": "303", "SEQNO": "1", "ID_CD": "10303030003"}) == "10303030003"
    with pytest.raises(SourceFileError):
        facility_id({**codes, "SEQNO": None, "ID_CD": "1.00102E+11"})


def test_natural_keys_do_not_follow_row_numbers():
    """행 번호와 행 해시가 바뀌어도 같은 장소다."""
    before = {row.source_entity_id for row in select_geosites(rows("knps_geosites")).records}
    shifted = [row.model_copy(update={"source_id": str(index), "raw": {**row.raw, "연번": str(index)}})
               for index, row in enumerate(rows("knps_geosites"), 100)]
    assert {row.source_entity_id for row in select_geosites(shifted).records} == before
    assert "백령·대청::분바위와 월띠" in before
    shelters = select_shelters([row.model_copy(update={"source_id": "shp:other"}) for row in rows("knps_shelters")]).records
    assert "지리산경남::장터목대피소" in {row.source_entity_id for row in shelters}


def test_doubtful_values_are_left_out():
    welfare = {row.name: row for row in select_welfare(rows("krforest_welfare")).records}
    head, memorial = welfare["한국산림복지진흥원"], welfare["국립하늘숲추모원"]
    assert (head.latitude, head.region_name) == (None, "대전광역시") and head.address
    assert memorial.address is None and memorial.latitude and memorial.region_name == "경기도"
    swapped = next(row for row in select_geosites(rows("knps_geosites")).records if row.name == "분바위와 월띠")
    assert swapped.latitude is None and swapped.raw["위도"] == "124.7661"
    toilets = select_facilities(rows("knps_restrooms")).records
    assert {row.operating_status for row in toilets} == {None, "사용 중지"}
    assert sido_of("경남 함양군 마천면") == "경상남도" and sido_of("울릉군 울릉읍") is None and sido_of(None) is None


def test_arboretum_file_also_holds_recreation_forests():
    selected = {row.name: row for row in select_arboretums(rows("krforest_arboretums")).records}
    assert {selected[name].attributes["category"] for name in ("국립수목원", "강씨봉자연휴양림")} == {"수목원", "휴양림"}
    # 주소가 시군부터 시작하면 행정 코드로 시도를 찾는다.
    assert selected["강씨봉자연휴양림"].region_name == "경기도"
    assert selected["국립수목원"].source_entity_id == "국립수목원::41650250"


async def _never_sleep(_seconds):
    pytest.fail("이 시험은 기다리지 않는다")


def context(source: str) -> FetchContext:
    async def once(call):
        return await call()
    return FetchContext(session=None, settings=None, source=source, subset=None, retry=once, sleep=_never_sleep)


async def test_forest_download_passes_its_two_html_steps_and_rejects_a_broken_file():
    html, asked = b"<!DOCTYPE html><html></html>", []

    def answer(request: httpx.Request) -> httpx.Response:
        url = str(request.url.copy_with(query=None))
        asked.append(url)
        if url in (FOREST_GO_FILE_DOWNLOAD_POPUP_URL, FOREST_GO_FILE_DOWNLOAD_HISTORY_URL):
            return httpx.Response(200, content=html)
        return httpx.Response(200, content=b"not a zip")

    with pytest.raises(SourceFileError) as caught:
        await fetch_krforest(context("krforest_arboretums"), lambda client: client.travel.recreation_forest_arboretums(),
                             transport=httpx.MockTransport(answer))
    assert {FOREST_GO_FILE_DOWNLOAD_POPUP_URL, FOREST_GO_FILE_DOWNLOAD_HISTORY_URL} < set(asked)
    assert failure_code(caught.value) == SOURCE_SCHEMA_DRIFT and not is_transient(caught.value)
    assert "not a zip" not in str(caught.value)


async def test_maintenance_page_instead_of_the_file_is_retryable():
    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>maintenance</html>")

    for source, fetch, call in (
        ("krforest_arboretums", fetch_krforest, lambda client: client.travel.recreation_forest_arboretums()),
        ("knps_restrooms", fetch_knps, lambda client: client.files.read_place_records("knps_restrooms")),
    ):
        with pytest.raises(Exception) as caught:
            await fetch(context(source), call, transport=httpx.MockTransport(answer))
        assert is_transient(caught.value) and failure_code(caught.value) == PROVIDER_UNAVAILABLE


async def test_renamed_columns_stop_the_collection():
    content = "이름,주소\n가,나\n".encode("cp949")
    with pytest.raises(Exception) as caught:
        await fetch_knps(context("knps_restrooms"), lambda client: client.files.read_place_records("knps_restrooms"),
                         transport=httpx.MockTransport(lambda _request: httpx.Response(200, content=content)))
    assert not isinstance(caught.value, ForestApiError) and failure_code(caught.value) == SOURCE_SCHEMA_DRIFT


@pytest.mark.parametrize("key", FIXTURE)
def test_collection_stores_each_dataset_and_numbers_the_places(test_settings, key):
    async def fetch(_context):
        return Fetched(rows(key), {"file_rows": len(FIXTURE[key])})

    async def body():
        engine, factory = create_engine_and_session_factory(test_settings.database_url)
        try:
            await init_database(engine)
            async with factory() as session:
                service = SourceFeatureCollectionService(test_settings, replace(DATASETS[key], fetch=fetch))
                first = await service.collect(session)
                second = await service.collect(session)
                stored = (await session.scalars(select(SourceFeature))).all()
                numbers = (await session.scalars(select(PlaceId))).all()
                state = await session.scalar(select(ForestCollectionState))
                return first, second, stored, numbers, state
        finally:
            await engine.dispose()

    first, second, stored, numbers, state = asyncio.run(body())
    assert (first["added"], second["added"], second["changed"], second["retired"]) == (len(FIXTURE[key]), 0, 0, 0)
    assert first["file_rows"] == len(stored) == len(numbers)
    assert {row.place_id for row in numbers} == {forest_place_id(key, row.source_entity_id) for row in stored}
    assert all(row.is_primary and row.origin == "forest" for row in numbers) and state.last_error is None


def collect(session, settings, key, listed):
    async def fetch(_context):
        return Fetched(listed)
    return SourceFeatureCollectionService(settings, replace(DATASETS[key], fetch=fetch)).collect(session)


async def snapshot(session) -> dict[str, tuple]:
    session.expire_all()
    return {row.source_entity_id: (row.name, row.latitude, row.longitude, row.retired_at, row.revision)
            for row in await session.scalars(select(SourceFeature))}


@pytest.fixture
def run_db(test_settings):
    def run(body):
        async def main():
            engine, factory = create_engine_and_session_factory(test_settings.database_url)
            try:
                await init_database(engine)
                async with factory() as session:
                    return await body(session)
            finally:
                await engine.dispose()
        return asyncio.run(main())
    return run


def center(number: int, name: str, latitude: float | None, longitude: float | None = 127.0) -> SourceFeatureRecord:
    raw = {"number": number, "name": name, "latitude": latitude}
    return SourceFeatureRecord(source_entity_id=str(number), name=name, latitude=latitude, longitude=longitude if latitude else None,
                               raw=raw, raw_payload_hash=make_payload_hash(raw))


def collect_records(session, settings, key, records, **changes):
    async def fetch(_context):
        return Fetched(records)
    spec = replace(DATASETS[key], fetch=fetch, select=lambda items, _context: Selection(tuple(items), len(items)), **changes)
    return SourceFeatureCollectionService(settings, spec).collect(session)


CENTERS = "knps_visitor_centers"


def test_renumbered_source_is_refused(test_settings, run_db):
    """맨 앞 하나가 빠져 번호가 밀리면 같은 번호가 다른 곳을 가리킨다. 이미 알린 장소 번호를 지킨다."""
    names = [f"{word}탐방안내소" for word in ("가", "나", "다", "라", "마", "바")]
    before = [center(index, name, 35.0 + index * 0.1) for index, name in enumerate(names)]
    shifted = [center(index, name, 35.0 + (index + 1) * 0.1) for index, name in enumerate(names[1:])]

    async def body(session):
        await collect_records(session, test_settings, CENTERS, before)
        kept = await snapshot(session)
        with pytest.raises(ChangedSourceFeatureSetError) as caught:
            await collect_records(session, test_settings, CENTERS, shifted)
        assert failure_code(caught.value) == "SOURCE_FEATURE_CHANGE_REFUSED" and await snapshot(session) == kept
        state = await session.scalar(select(ForestCollectionState))
        assert "다른 장소" in state.last_error and state.last_error_code == "SOURCE_FEATURE_CHANGE_REFUSED"
        # 이름만 바뀌거나, 위치만 고치거나, 가까이서 둘 다 바뀐 것은 받는다.
        fine = [center(0, "새이름", 35.0), center(1, names[1], 36.5), center(2, "다른이름", 35.201), *before[3:]]
        assert (await collect_records(session, test_settings, CENTERS, fine))["changed"] == 3
    run_db(body)


@pytest.mark.parametrize(("key", "names"), [
    ("knps_restrooms", ["간이화장실"] * 8),
    ("knps_campgrounds", ["야영장"] * 8),
    (CENTERS, [f"{index}번 탐방안내소" for index in range(8)]),
])
def test_shifted_numbers_are_refused_even_when_places_look_alike(test_settings, run_db, key, names):
    """하나를 빼고 번호를 당겼다. 이름이 모두 같거나 2km 안에 모여 있어 이름과 거리만으로는 드러나지 않는다."""
    before = [center(index, name, 35.0 + index * 0.005) for index, name in enumerate(names)]
    shifted = [center(index, name, 35.0 + (index + 1) * 0.005) for index, name in enumerate(names[1:])]

    async def body(session):
        await collect_records(session, test_settings, key, before)
        kept = await snapshot(session)
        with pytest.raises(ChangedSourceFeatureSetError, match=r"식별자 7개\(0, 1, 2 등\)가"):
            await collect_records(session, test_settings, key, shifted)
        assert await snapshot(session) == kept
        with pytest.raises(ChangedSourceFeatureSetError, match=r"식별자 1개\(3\)가"):  # 하나만 물려받아도 거절한다.
            await collect_records(session, test_settings, key, [*before[:3], center(3, names[4], 35.02), *before[5:]])
        # 빈 자리로 옮긴 것은 위치를 고친 것이다.
        assert (await collect_records(session, test_settings, key, [center(0, names[0], 35.0025), *before[1:]]))["changed"] == 1
    run_db(body)


def test_a_corrected_position_may_be_where_another_place_was(test_settings, run_db):
    """이름이 다른 시설이 있던 자리로 좌표를 고친 것은 번호가 밀린 것이 아니다."""
    async def body(session):
        listed = [center(index, f"{index}번 탐방안내소", 35.0 + index * 0.005) for index in range(4)]
        await collect_records(session, test_settings, CENTERS, listed)
        corrected = [center(0, "0번 탐방안내소", 35.005), *listed[1:]]
        assert (await collect_records(session, test_settings, CENTERS, corrected))["changed"] == 1
    run_db(body)


def test_places_side_by_side_may_trade_numbers(test_settings, run_db):
    """50m 안에서는 번호가 바뀌어도 같은 곳을 가리킨다."""
    async def body(session):
        near = [center(index, "간이화장실", latitude) for index, latitude in enumerate((35.0, 35.0003, 35.1))]
        await collect_records(session, test_settings, "knps_restrooms", near)
        traded = [center(0, "간이화장실", 35.0003), center(1, "간이화장실", 35.0), near[2]]
        assert (await collect_records(session, test_settings, "knps_restrooms", traded))["changed"] == 2
    run_db(body)


def test_a_single_item_is_never_lost_without_a_reason(test_settings, run_db):
    """작은 집합에 두는 여유가 전부를 잃게 하지 않는다."""
    async def body(session):
        await collect_records(session, test_settings, CENTERS, [center(1, "하나", 35.0)])
        kept = await snapshot(session)
        with pytest.raises(ShrunkSourceFeatureSetError, match="1건 중 1건이 .*, 1\\)"):
            await collect_records(session, test_settings, CENTERS, [center(2, "둘", 36.0)])
        with pytest.raises(ChangedSourceFeatureSetError, match="1건 중 1건이 비었습니다.*, 1\\)"):
            await collect_records(session, test_settings, CENTERS, [center(1, "하나", None), center(2, "둘", 36.0)])
        assert await snapshot(session) == kept
    run_db(body)


def test_every_refused_subset_is_reported_at_once(test_settings, run_db):
    """자료 번호가 여럿이면 첫 거절에서 멈추지 않는다. 문제를 한 번에 본다."""
    answers = {subset: [center(index, f"{index}번", 35.0 + index) for index in range(3)] for subset in ("가", "나", "다")}

    async def fetch(context):
        return Fetched(answers[context.subset])

    async def body(session):
        spec = replace(DATASETS[CENTERS], fetch=fetch, subsets={subset: subset for subset in answers},
                       select=lambda items, context: Selection(tuple(
                           replace(row, source_entity_id=f"{context.subset}{row.source_entity_id}") for row in items), len(items)))
        service = SourceFeatureCollectionService(test_settings, spec)
        await service.collect(session)
        kept = await snapshot(session)
        answers["가"], answers["나"] = [], [center(9, "딴 곳", 37.0)]
        answers["다"] = [center(0, "1번", 36.0), center(1, "0번", 35.0), center(2, "2번", 37.0)]
        with pytest.raises(IncompleteSourceCollectionError) as caught:
            await service.collect(session)
        assert set(caught.value.failures) == {"가", "나", "다"} and await snapshot(session) == kept
        state = await session.scalar(select(ForestCollectionState))
        assert "저장할 항목이 없습니다" in state.last_error and "이유 없이 사라졌습니다" in state.last_error
        assert "다른 장소를 가리킵니다" in state.last_error
    run_db(body)


def test_a_retired_number_is_not_reused_for_another_place(test_settings, run_db):
    async def body(session):
        first = [center(index, f"{index}번", 35.0 + index) for index in range(3)]
        await collect_records(session, test_settings, CENTERS, first)
        await collect_records(session, test_settings, CENTERS, first[1:])
        with pytest.raises(ChangedSourceFeatureSetError):
            await collect_records(session, test_settings, CENTERS, [center(0, "딴 곳", 37.9), *first[1:]])
    run_db(body)


@pytest.mark.parametrize("lost", [30, 5])
def test_lost_positions_are_refused_whatever_the_settings(test_settings, run_db, lost):
    assert not test_settings.collection_field_completeness_blocking
    listed = [center(index, f"{index}번", 35.0 + index * 0.05) for index in range(30)]
    blank = [center(index, f"{index}번", None if index < lost else 35.0 + index * 0.05) for index in range(30)]

    async def body(session):
        await collect_records(session, test_settings, CENTERS, listed)
        kept = await snapshot(session)
        with pytest.raises(ChangedSourceFeatureSetError):
            await collect_records(session, test_settings, CENTERS, blank)
        assert await snapshot(session) == kept
        few = [center(index, f"{index}번", None if index < 2 else 35.0 + index * 0.05) for index in range(30)]
        assert (await collect_records(session, test_settings, CENTERS, few))["changed"] == 2
    run_db(body)


def test_first_collection_without_any_position_or_shape_is_refused(test_settings, run_db):
    async def body(session):
        with pytest.raises(ChangedSourceFeatureSetError):
            await collect_records(session, test_settings, CENTERS, [center(1, "하나", None)])
        with pytest.raises(ChangedSourceFeatureSetError):  # 위치는 있고 도형이 없다.
            await collect_records(session, test_settings, "knps_trails", [center(1, "하나", 36.0)])
        assert await snapshot(session) == {}
    run_db(body)


def test_small_sets_are_also_protected_from_partial_files(test_settings, run_db):
    located = next(row for row in rows("krforest_welfare") if row.latitude is not None)
    listed = [located.model_copy(update={"name": f"{index}번 기관"}) for index in range(16)]

    async def body(session):
        await collect(session, test_settings, "krforest_welfare", listed)
        for part in (listed[:1], listed[:13]):
            with pytest.raises(ShrunkSourceFeatureSetError):
                await collect(session, test_settings, "krforest_welfare", part)
        assert (await collect(session, test_settings, "krforest_welfare", listed[:14]))["retired"] == 2
    run_db(body)


def test_public_identity_rules_are_fixed():
    """장소 번호의 입력이다. 바뀌면 번호가 모두 새로 생긴다."""
    assert [row.source_entity_id for row in select_welfare(rows("krforest_welfare")).records][:2] == ["한국산림복지진흥원", "국립산림치유원"]
    assert {key: spec.reference_date for key, spec in DATASETS.items() if spec.reference_date} == {
        "krforest_arboretums": "2019-12-24", "knps_visitor_centers": "2014-12-19", "knps_restrooms": "2014-12-19",
        "knps_campgrounds": "2014-12-19", "knps_shelters": "2023-09-28", "knps_geosites": "2024-09-23", "knps_trails": "2017-09-28",
        "knps_protected_areas": "2016-12-31", "krforest_mountain_trails": "2016-12-31", "krforest_dulle_trails": "2012-10-10"}
    # 이용허락범위가 적혀 있지 않은 자료라 포털, 제공기관, 자료 이름을 모두 적는다.
    assert DATASETS["krforest_recreation_forests"].attribution == "공공데이터포털(자치단체 제공) 전국휴양림표준데이터"
    assert {key: (spec.attribution, spec.source_url) for key, spec in DATASETS.items() if key in FIXTURE} == {
        "krforest_arboretums": ("산림청 휴양림·수목원 위치도", "https://www.forest.go.kr/kfsweb/kfi/kfs/trail/huyang.do?mn=NKFS_06_08_02"),
        "krforest_welfare": ("한국산림복지진흥원 소속기관 현황", PORTAL.format("15061976")),
        "knps_visitor_centers": ("국립공원공단 국립공원 탐방안내소", PORTAL.format("15003445")),
        "knps_shelters": ("국립공원공단 국립공원 대피소", PORTAL.format("2982556")),
        "knps_campgrounds": ("국립공원공단 국립공원 야영장", PORTAL.format("15003469")),
        "knps_restrooms": ("국립공원공단 국립공원 화장실", PORTAL.format("15003468")),
        "knps_geosites": ("국립공원공단 국가지질공원 지질명소", PORTAL.format("15137890"))}


PORTAL = "https://www.data.go.kr/data/{}/fileData.do"
