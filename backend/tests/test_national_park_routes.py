"""국립공원 탐방로와 경계: 구간을 코스로 잇기, 고르는 규칙, 면 고치기, 저장과 조회, Map 번호 잇기.

`fixtures/park_routes.json`은 2026-12-22에 받은 공개 파일의 일부 행이다. 큰 경계는 점을 솎았다.
"""

from __future__ import annotations

import asyncio
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest
import shapely
from fastapi.testclient import TestClient
from knps.models import KnpsGeoRecord
from shapely.geometry import LineString, Point, Polygon, shape

from app import service_exports
from app.core.time_utils import now_utc
from app.main import create_app
from app.services.collection_failures import SourceFileError
from app.services.national_park_routes import select_areas, select_trails
from app.services.place_ids import MapPlace, import_map_places
from app.services.route_course import CourseSegmentGeometry, assemble_course
from app.services.source_feature_types import Fetched
from app.services.source_features import DATASETS, SourceFeatureCollectionService
from app.services.source_geometry import to_geojson

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "park_routes.json").read_text(encoding="utf-8"))
SELECT = {"knps_trails": select_trails, "knps_protected_areas": select_areas}
TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"


def rows(key: str) -> list[KnpsGeoRecord]:
    return [KnpsGeoRecord.model_validate(row) for row in FIXTURE[key]]


def by_name(key: str, items=None) -> dict:
    return {row.name: row for row in SELECT[key](items or rows(key)).records}


def lines(*parts: list[tuple[float, float]], start_near=None):
    return assemble_course([CourseSegmentGeometry(str(index), (index, ""), LineString(part).wkt, None)
                            for index, part in enumerate(parts)], start_near=start_near)


@pytest.mark.parametrize("key", FIXTURE)
def test_received_rows_are_all_accounted_for_whatever_the_order(key):
    listed = rows(key)
    first, second = SELECT[key](listed), SELECT[key](listed[::-1])
    assert first.received == len(listed) == len(first.records) + sum(first.excluded.values())
    assert first.excluded == second.excluded
    assert {(row.source_entity_id, row.raw_payload_hash, row.geometry_wkb) for row in first.records} == {
        (row.source_entity_id, row.raw_payload_hash, row.geometry_wkb) for row in second.records}
    json.dumps([(row.raw, row.attributes) for row in first.records], allow_nan=False)


def test_segments_become_one_course_that_starts_at_the_named_place():
    courses = by_name("knps_trails")
    course = courses["가메봉삼거리 ~ 왕거암"]
    assert course.source_entity_id == "course::1001::가메봉삼거리 ~ 왕거암"
    facts = course.attributes
    assert (facts["segment_count"], facts["course_shape"], facts["part_count"]) == (2, "path", 1)
    assert (facts["begin_name"], facts["end_name"]) == ("가메봉삼거리", "왕거암")
    assert (facts["duration_minutes"], facts["return_minutes"], facts["closed_segment_count"]) == (70, 70, 2)
    line = to_geojson(course.geometry_wkb)
    assert line["type"] == "LineString" and line["coordinates"][0] == (course.longitude, course.latitude)
    # 원천 구간은 그대로 남는다.
    assert [segment["탐방코스(한글)"] for segment in course.raw["segments"]] == [course.name] * 2


def test_same_course_name_in_two_parks_stays_two_courses():
    links = [row for row in select_trails(rows("knps_trails")).records if row.name == "연결선"]
    assert {row.attributes["park_office_code"] for row in links} == {"1201", "1202"}


def test_branches_and_loops_are_told_apart():
    courses = by_name("knps_trails")
    assert courses["뱀사골야영장 ~ 와운길"].attributes["course_shape"] == "loop"
    network = courses["오봉능선 ~ 도봉주능선"]
    assert network.attributes["course_shape"] == "network"
    assert len(to_geojson(network.geometry_wkb)["coordinates"]) == network.attributes["part_count"] > 1
    assert network.attributes["main_length_meters"] < network.attributes["length_meters"]


def test_rows_without_a_course_are_left_out_with_a_reason():
    excluded = select_trails(rows("knps_trails")).excluded
    assert (excluded["unmatched"], excluded["unnamed"], excluded["no_line"]) == (1, 1, 0)


def test_mostly_unusable_trail_file_stops_the_collection():
    unnamed = [row.model_copy(update={"name": "비매칭코스", "source_id": str(index), "raw": {**row.raw, "탐방코스(한글)": "비매칭코스"}})
               for index, row in enumerate(rows("knps_trails") * 2)]
    with pytest.raises(SourceFileError):
        select_trails(rows("knps_trails") + unnamed)


def test_course_assembly_closes_small_gaps_trims_spurs_and_faces_the_start():
    a, b, c = (127.0, 37.0), (127.01, 37.0), (127.02, 37.0)
    course = lines([a, b], [(127.01005, 37.0), c], [b, (127.01, 37.0003)], start_near=[c])
    assert (course.shape, course.part_count, course.start_matches_hint) == ("path", 1, True)
    assert course.start == pytest.approx(c, abs=1e-3) and course.end == pytest.approx(a, abs=1e-3)
    broken = lines([a, b], [(127.05, 37.0), (127.06, 37.0)], start_near=[a])
    assert (broken.shape, broken.part_count) == ("network", 2)
    assert lines([a, b, (127.01, 37.01), a]).shape == "loop"


def test_only_travel_designations_are_kept_and_promoted_parks_are_national():
    areas = by_name("knps_protected_areas")
    assert set(areas) == {
        "월출산 국립공원", "팔공산 국립공원", "호구산 군립공원", "신불산 고산습지", "소매물도 등대섬", "무안 갯벌",
        "무제치늪 람사르 습지", "동백동산 람사르 습지"}
    promoted = areas["팔공산 국립공원"].attributes
    assert (promoted["area_kind"], promoted["designation"], promoted["designated_year"]) == ("national_park", "국립공원", 2023)
    assert areas["팔공산 국립공원"].raw["DESIG_ENG"] == "Provincial Park"
    assert {name: row.attributes["category_code"] for name, row in areas.items()} == {
        "월출산 국립공원": "01020101", "팔공산 국립공원": "01020101", "호구산 군립공원": "01020102", "신불산 고산습지": "01020200",
        "소매물도 등대섬": "01070300", "무안 갯벌": "01020300", "무제치늪 람사르 습지": "01020200", "동백동산 람사르 습지": "01020200"}
    assert areas["소매물도 등대섬"].attributes["designation_number"] == "18"
    assert areas["호구산 군립공원"].region_name == "경상남도"
    assert select_areas(rows("knps_protected_areas")).excluded["other_designation"] == 1


def test_area_point_is_inside_and_broken_outlines_are_repaired():
    template = rows("knps_protected_areas")[0]

    def area(polygon: Polygon):
        return select_areas([template.model_copy(update={"geom_wkt": polygon.wkt})]).records[0]

    # ㄷ자 모양은 한가운데가 면 밖이다.
    hook = area(Polygon([(127, 37), (127.1, 37), (127.1, 37.01), (127.01, 37.01), (127.01, 37.09), (127.1, 37.09), (127.1, 37.1), (127, 37.1)]))
    assert shapely.from_wkb(hook.geometry_wkb).contains(Point(hook.longitude, hook.latitude))
    # 가운데에서 꼬인 나비 모양은 두 면이 된다.
    bow = area(Polygon([(127, 37), (127.1, 37.1), (127.1, 37), (127, 37.1)]))
    assert to_geojson(bow.geometry_wkb)["type"] == "MultiPolygon" and shapely.from_wkb(bow.geometry_wkb).is_valid
    # 구멍은 그대로 둔다.
    ring = area(Polygon([(127, 37), (127.1, 37), (127.1, 37.1), (127, 37.1)], [[(127.04, 37.04), (127.06, 37.04), (127.06, 37.06), (127.04, 37.06)]]))
    assert len(to_geojson(ring.geometry_wkb)["coordinates"]) == 2


def test_geojson_reads_back_exactly_what_shapely_wrote():
    for key in FIXTURE:
        for row in SELECT[key](rows(key)).records:
            assert shape(to_geojson(row.geometry_wkb)).equals_exact(shapely.from_wkb(row.geometry_wkb), 0)


@pytest.mark.parametrize("key", FIXTURE)
def test_stored_shapes_and_inherited_numbers_are_served(test_settings, monkeypatch, key):
    async def fetch(_context):
        return Fetched(rows(key), {"file_rows": len(FIXTURE[key])})

    expected = SELECT[key](rows(key)).records
    segment = FIXTURE["knps_trails"][0]["raw"]
    old = {
        # 구간마다 장소이던 때의 번호. 코스의 출발점과 멀어도 번호와 이름으로 잇는다.
        "knps_trails": MapPlace(uuid4(), key, segment["국립공원관리번호"], segment["탐방코스(한글)"], 33.5, 126.5, False),
        "knps_protected_areas": MapPlace(uuid4(), "knps_park_boundaries", "row:1", "월출산 국립공원", 34.7, 126.6, False),
    }[key]

    async def body(app):
        async with app.state.session_factory() as session:
            service = SourceFeatureCollectionService(test_settings, replace(DATASETS[key], fetch=fetch))
            first, second = await service.collect(session), await service.collect(session)
            counts, unmatched = await import_map_places(session, [old], now_utc())
            await session.commit()
            return first, second, counts, unmatched

    test_settings.forest_service_export_token = TOKEN
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000),
                    headers={"X-Kor-Travel-Forest-Service-Token": TOKEN}) as client:
        first, second, counts, unmatched = asyncio.run(body(client.app))
        assert (first["added"], second["added"], second["changed"], second["retired"]) == (len(expected), 0, 0, 0)
        assert unmatched == [] and Counter(counts[key])["former_id" if key == "knps_trails" else "name"] == 1
        place = client.get(f"/v1/service/exports/places/{old.feature_id}?geometry=true").json()
        assert place["name"] == old.name and place["kind"] == DATASETS[key].kind
        assert place["category"] == ("01020103" if key == "knps_trails" else "01020101")
        assert place["geometry"]["type"] in ({"LineString", "MultiLineString"} if key == "knps_trails" else {"Polygon", "MultiPolygon"})
        page = client.get(f"/v1/service/exports/source-features/{key}").json()
        assert len(page["items"]) == len(expected) and not page["has_more"]
        # 도형이 크면 한 쪽을 나눈다. 이어 읽으면 빠지거나 겹치는 항목이 없다.
        monkeypatch.setattr(service_exports, "MAX_PAGE_GEOMETRY_BYTES", 1)
        seen, cursor = [], None
        while cursor or not seen:
            page = client.get(f"/v1/service/exports/source-features/{key}", params={"cursor": cursor} if cursor else {}).json()
            assert len(page["items"]) == 1
            seen += [item["source_entity_id"] for item in page["items"]]
            cursor = page["next_cursor"]
        assert sorted(seen) == sorted(row.source_entity_id for row in expected)
