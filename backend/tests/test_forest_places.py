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
    PROVIDER_UNAVAILABLE, SourceFileError, failure_code, is_transient)
from app.services.forest_places import select_arboretums, select_welfare
from app.services.national_parks import facility_id, select_facilities, select_geosites, select_shelters
from app.services.place_ids import forest_place_id
from app.services.provider_files import fetch_knps, fetch_krforest, sido_of
from app.services.schema_drift import SOURCE_SCHEMA_DRIFT
from app.services.source_feature_types import FetchContext, Fetched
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
