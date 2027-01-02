"""2027년에 더한 숲·산 보강 자료: 고르기, 이미 있는 장소에 붙이기, 저장과 내보내기.

행은 2027-01-02에 받은 공개 파일과 응답의 일부 열이다. 둘레길 정보(15158968)와 봉우리(15097953)는 실제 응답을 보지 못해 명세로 만들었다.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
from dataclasses import replace
from datetime import date

import httpx
import pytest
from conftest import ADMIN_HEADERS
from fastapi.testclient import TestClient
from krforest.models import ForestSpatialFeature
from krforest.tables import TABLE_HEADERS
from krmount.records import parse_page
from sqlalchemy import func, select

from app.db.session import create_engine_and_session_factory, init_database
from app.main import create_app
from app.models import PlaceId, SourceFeature, SourceFeatureSupplement
from app.services import added_places as added
from app.services import forest_supplements as forest
from app.services import park_supplements as park
from app.services.collection_failures import MissingServiceKeyError
from app.services.provider_files import fetch_knps_table, fetch_krforest_rows, fetch_krforest_table
from app.services.source_feature_types import FetchContext, Fetched, LinkRow, SelectContext, Selection, SourceFeatureRecord, Supplement
from app.services.source_features import ADDED_DATASETS, DATASETS, SourceFeatureCollectionService
from app.services.source_geometry import to_geojson
from app.services.source_rows import Table, match_by_name
from app.services.trail_points import PEAK_SUBSETS, AddedPoints, select_added_points

TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"
CONTROL = {
    "eventId": "hist-0001", "parkName": "주왕산", "recordType": "이력", "referenceYear": 2025, "displayName": "왕거암~가메봉삼거리",
    "displayReason": "산불예방", "eventCategory": "산불", "periodBasis": "이력 통제월", "periodText": "11월~12월 (29일)"}
COURSE = {"courseId": "c-1", "parkName": "주왕산", "courseName": "주왕산 1코스", "difficulty": "보통", "distanceKm": "2.5", "durationMinutes": 0}


def one(select_rows, table, context=None) -> SourceFeatureRecord:
    (found,) = select_rows(table, context or SelectContext(None)).records
    return found


def table(*rows, reference_date="2025-01-01", **values) -> Table:
    return Table(tuple(rows), reference_date, **values)


def link_row(number: int, source: str, name: str, *, key: str | None = None, region=None, at=(None, None), **attributes) -> LinkRow:
    return LinkRow(number, source, key or str(number), name, *at, region, None, attributes)


def links(match, rows, places) -> set[tuple[int, int, str]]:
    return {(link.supplement_id, link.target_id, link.match) for link in match(rows, places)}


# 고르기 --------------------------------------------------------------------------------------------------------------


def test_control_periods_stay_as_written():
    """통제 기간은 글 그대로다. 지금 열렸는지로 읽히는 값을 만들지 않는다."""
    found = park.select_trail_controls(table(CONTROL, {**CONTROL, "displayName": " "}, CONTROL))
    (control,) = found.records
    assert found.excluded == {"unnamed": 1, "duplicate_key": 1}
    assert control.attributes == {
        "park_name": "주왕산", "record_type": "이력", "reference_year": 2025, "reason": "산불예방", "category": "산불",
        "period_basis": "이력 통제월", "period_text": "11월~12월 (29일)"}
    assert control.operating_status is None
    assert "지금의 통제 여부가 아니다" in park.TRAIL_CONTROLS.caution
    course = one(park.select_visit_courses, table(COURSE))
    assert (course.attributes["distance_km"], course.attributes["duration_minutes"]) == (2.5, None)


def test_reservation_units_become_one_facility():
    row = {"국립공원명": "가야산", "시설명": "백운동 야영장", "상세유형": "하우스(4인)", "기준인원": "4", "주중요금(원)": "55000",
           "주말성수기요금(원)": "70000", "이용조건": "화로대 필수", "주소": "경북 성주군 수륜면"}
    found = park.select_reservation_units(table(row, {**row, "시설번호": "A2"}, {**row, "상세유형": "자동차야영지"}))
    (facility,) = found.records
    assert found.received == 3 and found.excluded["joined"] == 2
    assert facility.source_entity_id == "가야산::백운동 야영장" and facility.region_name == "경상북도"
    assert [(unit["type"], unit["count"]) for unit in facility.attributes["units"]] == [("하우스(4인)", 2), ("자동차야영지", 1)]
    assert facility.attributes["conditions"] == ["화로대 필수"] and facility.attributes["reference_date"] == "2025-01-01"


def test_recreation_forest_files_share_one_number_and_hide_past_policies():
    rows = [{"기관아이디": "0101", "기관명": "유명산 자연휴양림", "정책구분": "추첨정책", "정책유형": kind, "요청일자": "2026-12-04~2026-12-08",
             "사용일자": used, "위도": "37.593195", "경도": "127.49145051"} for kind, used in (
                 ("지난달", "2026-12-01~2026-12-31"), ("이번 달", "2027-01-01~2027-01-31"), ("모름", "미정"))]
    policy = one(forest.select_recreation_details, table(*rows, today=date(2027, 1, 2)), SelectContext(forest.POLICIES))
    assert policy.source_entity_id == "15064416:0101" and policy.latitude == 37.593195
    assert [(item["name"], item["use_to"]) for item in policy.attributes["policies"]] == [("이번 달", "2027-01-31")]
    facility = one(forest.select_recreation_details, table(
        {"기관아이디": "101", "기관명": "유명산 자연휴양림", "상품구분": "숙박", "상품명": "고라니", "상품위치경도": "37.59", "상품위치위도": "127.48",
         "주소": "(12473) 경기 가평군 설악면", "비수기주중단가": "98000"}, reference_date="2023-05-24"), SelectContext(forest.FACILITIES))
    assert facility.source_entity_id == "15064419:0101" and facility.latitude is None
    assert facility.address == "경기 가평군 설악면" and facility.region_name == "경기도"
    assert facility.attributes["reference_date"] == "2023-05-24" and facility.attributes["facilities"][0]["off_season_weekday_fee"] == 98000
    intro = one(forest.select_recreation_details, table(
        {"기관코드": "101", "기관명": "유명산 자연휴양림", "기관설명": "숲속 쉼터", "기관주소": "(12473 )경기 가평군"}), SelectContext(forest.INTRODUCTIONS))
    assert intro.source_entity_id == "15064415:0101" and intro.address == "경기 가평군"


def test_mountain_texts_lose_their_markup():
    top = one(forest.select_top_mountains, table({
        "명산_이름": "가리산", "명산_소재지": "강원도 홍천군", "명산_높이": "1050.9", "난이도": "난이도 : -", "산_개요": "&#91;비경&#93; 산이다",
        "산행코스": "&lt;table&gt;&lt;tr&gt;&lt;td&gt;1코스&lt;/td&gt;&lt;/tr&gt;&lt;tr&gt;&lt;td&gt;2코스&lt;/td&gt;&lt;/tr&gt;&lt;/table&gt;",
        "Y좌표": "37.874149", "X좌표": "127.960749"}))
    assert top.attributes["courses_text"] == "1코스\n2코스" and top.attributes["overview"] == "[비경] 산이다"
    assert (top.latitude, top.region_name) == (37.874149, "강원특별자치도") and not any("difficult" in key for key in top.attributes)
    info = one(forest.select_mountain_infos, table({
        "mntnid": "1", "mntnnm": "가덕산", "mntninfohght": "858", "mntninfopoflc": "경기도 가평군 북면, 강원도 춘천시 서면", "mntninfodscrt": "&amp;nbsp;"}))
    assert info.attributes["regions"] == ["경기도", "강원특별자치도"] and info.attributes["introduction"] is None


def test_scenic_resources_leave_out_temples_and_known_geosites():
    row = {"국립공원": "가야산", "자원분류": "폭포", "경관자원": "용추 폭포", "100대경관": "Y", "자원주소": "경상남도 합천군", "경도": "128.1", "위도": "35.8"}
    known = (added.KnownPlace("knps_geosites", "가::용추폭포", "용추폭포", 35.8001, 128.1), added.KnownPlace("knps_geosites", "나", "용추폭포", 36.9, 128.1))
    found = added.select_scenic_resources(added.ScenicTable(
        table(row, {**row, "경도": "128.5"}, {**row, "자원분류": "사찰"}, {**row, "경관자원": "칠성봉", "위도": "0"}), known))
    assert found.excluded["temple"] == 1 and found.received == 4
    assert [item.source_entity_id for item in found.records] == [
        "가야산::폭포::용추 폭포::128.1,35.8", "가야산::폭포::용추 폭포::128.5,35.8", "가야산::폭포::칠성봉"]
    assert [(item.attributes["duplicate_of"] or {}).get("source_entity_id") for item in found.records] == ["가::용추폭포", None, None]
    assert found.records[2].latitude is None


def test_viewpoints_get_a_key_from_unbroken_columns():
    row = {"국립공원관리번호(ID_CD)": "2.01E+10", "공원사무소코드(PO_CD)": "201", "분류코드(CLASS_CD)": "690", "일련번호(SEQNO)": "1",
           "명칭_한글(KOR_NM)": "장군봉 조망점", "조망방위각(VIEW_AZ)": "62", "경도(LONGITUDE)": "127.2005634", "위도(LATITUDE)": "36.35206979"}
    found = one(added.select_viewpoints, table(row))
    assert found.source_entity_id == "201:690:1" and found.attributes["park_name"] == "계룡산" and found.attributes["view_azimuth"] == 62


def trail_line(name: str, number: int, *points, region="강원") -> ForestSpatialFeature:
    return ForestSpatialFeature(
        dataset_id="15163314", dataset_name="무장애", source_file="a.shp", layer_name="a", source_id=f"a:{number}", name=name,
        geometry_type="LineString", geometry={"type": "LineString", "coordinates": [list(point) for point in points]}, raw={"시도": region})


def test_barrier_free_trail_gathers_its_lines_and_its_work():
    work = {"사업명": "평창군 남산 무장애나눔길 조성", "주소": "평창군 평창읍", "위도(도)": "37.3632", "경도(도)": "128.3977", "조성길이(m)": "1000",
            "조성연도": "2016", "관리기관": "평창군청"}
    lines = (trail_line("남산 무장애나눔길", 2, (128.398, 37.364), (128.399, 37.364)),
             trail_line("남산 무장애나눔길", 1, (128.397, 37.363), (128.398, 37.363)),
             trail_line("남산 무장애나눔길", 3, (127.0, 37.0), (127.001, 37.0), region="경기"),
             trail_line("점 하나", 4, (127.0, 37.0), (127.0, 37.0)))
    found = added.select_barrier_free_trails(added.BarrierFreeTrails(lines, table(work), "2026-09-01"))
    near, far = found.records
    assert found.excluded == {"unnamed": 0, "no_line": 1, "joined": 1}
    assert near.source_entity_id == "강원특별자치도::남산 무장애나눔길" and far.source_entity_id.startswith("경기도::")
    assert to_geojson(near.geometry_wkb)["type"] == "MultiLineString" and (near.longitude, near.latitude) == (128.397, 37.363)
    assert near.attributes["manager"] == "평창군청" and near.address == "평창군 평창읍" and far.attributes["manager"] is None


def test_garden_borrows_its_position_only_from_the_same_town():
    garden = {"정원번호(ID)": "P1", "정원명": "홍송원", "정원주소": "강원특별자치도 홍천군 서면", "정원구분": "민간정원"}
    visit = {"정원명": "홍송원(弘松園)", "시도": "강원", "시군구": "홍천군", "전체주소": "홍천군 서면 한치골길 262", "위도": "37.65", "경도": "127.68",
             "입장료여부": "N", "전화번호": "033-000-0000", "데이터기준일자": "2022-11-02"}
    found = one(added.select_gardens, table(garden, others=(table(visit),)))
    assert (found.latitude, found.attributes["coordinate_source"], found.attributes["visiting"]["reference_date"]) == (37.65, "15109947", "2022-11-02")
    other = one(added.select_gardens, table(garden, others=(table({**visit, "전체주소": "평창군 서면", "시군구": "평창군"}),)))
    assert other.latitude is None and other.attributes["visiting"] is None and other.phone_number is None


def test_address_only_places_keep_their_numbers():
    row = {"시설명": "숲 유아숲체험원", "주소": "서울특별시 노원구 1"}
    found = added.select_kid_forests(table(row, {**row, "주소": "서울특별시 중구 2"}, {**row, "주소": "인천광역시 3"}))
    assert [item.source_entity_id for item in found.records] == [
        "서울특별시::숲 유아숲체험원::서울특별시 노원구 1", "서울특별시::숲 유아숲체험원::서울특별시 중구 2", "인천광역시::숲 유아숲체험원"]
    renowned = one(added.select_renowned_forests, table({"명품숲 명": "가리산 잣나무숲", "개소": "강원 홍천군 화촌면", "면적(ha)": "3776"}))
    assert renowned.region_name == "강원특별자치도" and renowned.latitude is None
    tour = one(added.select_ecotour_places, table({"인덱스 키": "32", "제목": "삽슬봉", "첫번째 좌표": "38.26", "두번째 좌표": "127.26"}))
    assert (tour.latitude, tour.longitude) == (38.26, 127.26)


def test_added_trail_points_name_the_same_point_of_the_older_source():
    body = json.dumps({"header": {"resultCode": "0"}, "body": {"pageNo": 1, "totalCount": 2, "items": {"item": [
        {"lot": 128.6, "frtrlId": "5383010002", "crtrDt": "2027-01-02 06:22:10", "aslAltide": 530.09, "plcNm": "약수터", "poiId": poi,
         "frtrlNm": "가라산", "explnCn": "", "lat": 34.7, "plcTypeCd": "SPRING"} for poi in ("0000084988", "0000084989")]}}}).encode()
    same = {"dataset": "krmount_points", "source_entity_id": "15097947:0000084988:x", "name": "약수터"}
    first, second = select_added_points(AddedPoints(list(parse_page(body, 1)[0]), {"0000084988": same}), SelectContext("15125108")).records
    assert first.attributes == {"trail_id": "5383010002", "trail_name": "가라산", "place_type_code": "SPRING", "description": None,
                                "altitude": 530.09, "duplicate_of": same}
    assert second.attributes["duplicate_of"] is None


def peaks(*rows, known=None):
    items = [{"frtrlId": trail, "orgnPlaceTpeCd": "PEAK", "orgnPlaceTpeNm": "봉우리", "crtrDt": "2027-01-02 02:22:10", "dscrtCn": None, "poiId": poi,
              "frtrlNm": mountain, "placeNm": name, "lat": lat, "lot": lot, "aslAltide": altitude}
             for poi, trail, mountain, name, lat, lot, altitude in rows]
    body = json.dumps({"header": {"resultCode": "0", "resultMsg": "NORMAL_SERVICE"}, "body": {
        "numOfRows": 100, "pageNo": 1, "totalCount": len(items), "items": {"item": items}}}).encode()
    found = select_added_points(AddedPoints(list(parse_page(body, 1)[0]), known or {}), SelectContext(*PEAK_SUBSETS))
    return {record.source_entity_id.split(":")[1]: record for record in found.records}


GOLD, GUEM = ("0000000014", "금오산"), ("0000000015", "금정산")


def test_repeated_surveys_of_one_peak_point_to_one_and_keep_every_number():
    """실제 응답(2027-01-02)의 값이다. 같은 봉우리가 조사마다 새 번호로 온다."""
    found = peaks(
        ("0000004279", *GOLD, "금오산 현월봉", 36.091648, 128.300079, 975.44), ("0000004280", *GOLD, "금오산 현월봉", 36.09182, 128.300217, 983.321),
        ("0000004953", *GOLD, "현월봉", 36.091862, 128.299957, 981.372), ("0000004970", *GOLD, "현월봉 정상", 36.091846, 128.300095, 976.098),
        ("0000004274", *GOLD, "금오산 황금봉", 36.102818, 128.344757, 293.822), ("0000004283", *GOLD, "황금봉", 36.103302, 128.344803, 311.213),
        ("0000005172", *GUEM, "갑오봉", 35.295647, 129.060226, 0.0), ("0000007205", *GUEM, "갑오봉", 35.295628, 129.060226, 744.0),
        ("0000007007", *GUEM, "철계단봉", 35.301567, 129.053848, 748.0), ("0000007195", *GUEM, "철계다봉", 35.301567, 129.053848, 748.0))
    target = {poi: (record.attributes["duplicate_of"] or {}).get("source_entity_id", "").split(":")[1:2] for poi, record in found.items()}
    assert len(found) == 10 and target == {
        "0000004279": [], "0000004280": ["0000004279"], "0000004953": ["0000004279"], "0000004970": ["0000004279"], "0000004274": [],
        "0000004283": ["0000004274"],
        # 높이 0은 재지 않은 것이라 대표로 쓰지 않는다. 이름이 다르면 자리가 같아도 묶지 않는다.
        "0000005172": ["0000007205"], "0000007205": [], "0000007007": [], "0000007195": []}
    assert found["0000005172"].attributes["altitude"] is None and found["0000007205"].attributes["place_type_code"] == "PEAK"


def test_same_name_far_away_or_on_another_mountain_is_another_peak():
    found = peaks(("1", *GOLD, "장군봉", 36.0, 128.0, 500.0), ("2", *GOLD, "장군봉", 36.001, 128.0, 500.0), ("3", *GUEM, "장군봉", 36.0, 128.0, 500.0),
                  ("4", *GOLD, "금오산", 36.0, 128.0, 500.0), ("5", *GOLD, "정상", 36.0, 128.0, 500.0))
    assert [record.attributes["duplicate_of"] for record in found.values()] == [None] * 5


def test_repeated_peaks_follow_the_older_source():
    older = {"dataset": "krmount_points", "source_entity_id": "15097947:2:x", "name": "고당봉"}
    found = peaks(("1", *GUEM, "고당봉", 35.280174, 129.050659, 817.0), ("2", *GUEM, "금정산 고당봉", 35.28019, 129.050705, 821.383), known={"2": older})
    assert [record.attributes["duplicate_of"] for record in found.values()] == [older, older]


# 붙이기 --------------------------------------------------------------------------------------------------------------


PARKS = [link_row(1, park.AREAS, "주왕산국립공원", area_kind="national_park"), link_row(2, park.AREAS, "주왕산 습지", area_kind="wetland")]
TRAILS = [
    link_row(10, park.TRAILS, "가메봉삼거리 ~ 왕거암", park_office_code="1001", detail_sections=[]),
    link_row(11, park.TRAILS, "상의 ~ 가메봉삼거리 ~ 왕거암(미조성)", park_office_code="1001", detail_sections=[]),
    link_row(12, park.TRAILS, "주왕산", park_office_code="1001", detail_sections=["A~B~C"]),
    link_row(13, park.TRAILS, "가메봉삼거리 ~ 왕거암", park_office_code="401", detail_sections=[])]


def test_controls_attach_only_to_the_same_path_in_the_same_park():
    rows = [link_row(1, "c", "왕거암~가메봉삼거리", park_name="주왕산", record_type="이력"), link_row(2, "c", "B~C", park_name="주왕산", record_type="계획"),
            link_row(3, "c", "상의~왕거암", park_name="주왕산", record_type="이력"), link_row(4, "c", "왕거암", park_name="주왕산", record_type="이력"),
            link_row(5, "c", "겨울철 산행 안내", park_name="주왕산", record_type="공지")]
    assert links(park.match_trails, rows, PARKS + TRAILS) == {(1, 10, "name"), (1, 11, "section"), (2, 12, "section"), (5, 1, "park")}


def test_visit_course_falls_back_to_the_park():
    rows = [link_row(1, "v", "주왕산코스", park_name="주왕산"), link_row(2, "v", "절골 1코스", park_name="주왕산"), link_row(3, "v", "없는 산", park_name="없는산")]
    assert links(park.match_visit_courses, rows, PARKS + TRAILS) == {(1, 12, "name"), (2, 1, "park")}


def test_facilities_need_one_candidate_on_both_sides():
    camp = {"facility_type": "야영장", "park_name": "지리산"}
    rows = [link_row(1, "s", "백무동", **camp), link_row(2, "s", "달궁자동차1", **camp), link_row(3, "s", "장터목", **{**camp, "facility_type": "대피소"}),
            link_row(4, "s", "내원", **camp), link_row(5, "s", "뱀사골", park_name="지리산", facility_type="탐방지원센터"),
            link_row(6, "s", "백운동", facility_type="야영장", park_name="가야산")]
    places = [link_row(10, park.CAMPGROUNDS, "백무동야영장", park_office_code="101", facility_type="야영장"),
              link_row(11, park.CAMPGROUNDS, "달궁1야영장", park_office_code="102", facility_type="자동차야영장"),
              link_row(12, park.SHELTERS, "장터목대피소", park_office_name="지리산경남", facility_type="대피소"),
              link_row(13, park.CAMPGROUNDS, "내원야영장", park_office_code="101", facility_type="야영장"),
              link_row(14, park.CAMPGROUNDS, "내원자동차야영장", park_office_code="101", facility_type="자동차야영장"),
              link_row(15, park.CENTERS, "뱀사골탐방안내소", park_office_code="101", facility_type="탐방안내소"),
              link_row(16, park.CAMPGROUNDS, "백운동야영장", park_office_code="101", facility_type="야영장")]
    assert links(park.match_facilities, rows, places) == {(1, 10, "name"), (2, 11, "name"), (3, 12, "name"), (4, 13, "name")}


def test_names_need_the_same_region_and_a_near_position():
    rows = [link_row(1, "s", "유명산 자연휴양림", region="경기도"), link_row(2, "s", "대관령자연휴양림", region="경기도"),
            link_row(3, "s", "한밭수목원", at=(36.36, 127.38)), link_row(4, "s", "두 곳")]
    places = [link_row(10, "a", "국립유명산자연휴양림", region="경기도"), link_row(11, "b", "유명산자연휴양림"),
              link_row(12, "a", "대관령자연휴양림", region="강원특별자치도"), link_row(13, "a", "한밭수목원", at=(37.36, 127.38)),
              link_row(14, "a", "두 곳"), link_row(15, "a", "두곳")]
    assert links(match_by_name, rows, places) == {(1, 10, "name"), (1, 11, "name")}


def test_same_mountain_name_in_one_region_is_not_guessed():
    def trail(number, name, code, region):
        return link_row(number, "krforest_mountain_trails", name, region=region, mountain_name=name, mountain_code=code)

    rows = [link_row(1, "m", "가덕산", regions=["경기도", "강원특별자치도"]), link_row(2, "m", "가야산", regions=["전남광주통합특별시"]),
            link_row(3, "m", "가야산", regions=["전남광주통합특별시"]), link_row(4, "m", "가산", regions=["경상북도"])]
    places = [trail(10, "가덕산", "4182", "경기도"), trail(11, "가덕산", "4182", "경기도"), trail(12, "가야산", "4617", "전남광주통합특별시"),
              trail(13, "가산", "4785", "경상북도"), trail(14, "가산", "4711", "경상북도")]
    assert links(forest.match_mountain_infos, rows, places) == {(1, 10, "name"), (1, 11, "name")}
    top = [link_row(20, "krmount_courses", "a", key="15098177:a", mountain_name="가덕산"), link_row(21, "krmount_courses", "b", key="15098179:b", mountain_name="가덕산")]
    assert links(forest.match_top_mountains, rows[:1], top) == {(1, 20, "name")}


def test_national_trail_names_written_two_ways_meet():
    places = [link_row(number, "krmount_courses", name, key=f"15108080:{number}") for number, name in enumerate((
        "9900000002_내포문화숲길_03.백제부흥군길_04-01", "9900000002_내포문화숲길_03.백제부흥군길_04", "9900000002_내포문화숲길_02.내포천주교순례길_01",
        "9900000006_지리산둘레길_16.가탄-송정", "9900000006_지리산둘레길_07.성심원-어천-운리", "9900000003_대관령숲길_10.제왕산등산로",
        "9900000003_대관령숲길_10.제왕산등산로"), 10)]
    rows = [link_row(1, "g", "백제부흥군길_4_1코스", trail_name="내포문화숲길"), link_row(2, "g", "천주교순례길_1코스", trail_name="내포문화숲길"),
            link_row(3, "g", "가탄_송정", trail_name="지리산둘레길"), link_row(4, "g", "제왕산등산로", trail_name="대관령숲길"),
            link_row(5, "g", "원효깨달음길_1코스", trail_name="내포문화숲길")]
    assert links(forest.match_trail_grades, rows, places) == {(1, 10, "name"), (2, 12, "name"), (3, 13, "name"), (4, 15, "name"), (4, 16, "name")}
    sections = [link_row(6, "d", "송정~가탄"), link_row(7, "d", "성심원~운리"), link_row(8, "d", "성심원~덕산")]
    assert links(forest.match_dulle_sections, sections, places) == {(6, 13, "name"), (7, 14, "name")}


def test_trail_grade_rows_become_one_route():
    row = {"숲길명": "지리산둘레길", "노선명": "가탄_송정", "구간거리(m)": "500", "숲길이용등급(오르막길)": "4", "숲길이용등급(내리막길)": "3",
           "평균경사도(퍼센트)": "21.5", "노면폭(m)": "1.8"}
    grade = one(forest.select_trail_grades, table(row, {**row, "숲길이용등급(오르막길)": "2"}, {**row, "노면폭(m)": ""}))
    assert grade.attributes["uphill_grade_meters"] == {"2": 500, "4": 1000} and grade.attributes["length_meters"] == 1500
    assert (grade.attributes["max_slope_percent"], grade.attributes["min_width_m"], grade.attributes["section_count"]) == (21.5, 1.8, 3)
    section = one(forest.select_dulle_sections, table({"dullegilid": "7", "dullegilsections": "가탄", "dullegilsectione": "송정", "dullegiltime": "6시간"}))
    assert section.name == "가탄~송정" and section.attributes["duration_text"] == "6시간"


def test_supplement_must_have_a_rule():
    with pytest.raises(ValueError):
        replace(DATASETS["knps_trail_controls"], supplement=None)
    with pytest.raises(ValueError):
        replace(DATASETS["knps_trails"], supplement=Supplement((), match_by_name))


# 받기 ----------------------------------------------------------------------------------------------------------------


def context_for(settings, source: str, subset: str | None = None) -> FetchContext:
    async def once(call):
        return await call()

    return FetchContext(None, settings, source, subset, once, asyncio.sleep)


def portal(content: bytes) -> httpx.MockTransport:
    """포털의 파일 정보와 내려받기."""
    def answer(request: httpx.Request) -> httpx.Response:
        if "selectFileDataDownload" in request.url.path:
            return httpx.Response(200, json={"status": True, "atchFileId": "FILE_000000000000001", "dataSetFileDetailInfo": {
                "publicDataPk": request.url.params["publicDataPk"], "dataNm": "자료_20250421"}})
        return httpx.Response(200, content=content, headers={"content-type": "application/octet-stream"})

    return httpx.MockTransport(answer)


def csv_bytes(headers, *rows) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer).writerows([headers, *rows])
    return buffer.getvalue().encode("cp949")


def test_paged_rows_with_a_repeated_number_are_not_trusted(test_settings):
    """한 행이 겹치고 다른 행이 빠지면 건수로는 알 수 없다."""
    def page(*numbers: str) -> httpx.MockTransport:
        items = "".join(f"<item><mntnid>{number}</mntnid><mntnnm>산</mntnnm></item>" for number in numbers)
        return httpx.MockTransport(lambda _request: httpx.Response(200, text=(
            "<response><header><resultCode>00</resultCode></header><body>"
            f"<items>{items}</items><numOfRows>100</numOfRows><pageNo>1</pageNo><totalCount>2</totalCount></body></response>")))

    settings = test_settings.model_copy(update={"data_go_kr_service_key": "k" * 20})

    async def read(transport):
        return await fetch_krforest_rows(context_for(settings, "krforest_mountain_infos"), "mountain_information", "mntnid", transport=transport)

    assert len(asyncio.run(read(page("1", "2"))).items.rows) == 2
    with pytest.raises(Exception) as caught:
        asyncio.run(read(page("1", "1")))
    assert caught.value.failure_kind == "page_mismatch"


@pytest.mark.parametrize("dataset", [dataset for dataset in ADDED_DATASETS if dataset.needs_service_key], ids=lambda dataset: dataset.key)
def test_open_api_is_not_called_without_a_key(test_settings, dataset):
    assert test_settings.data_go_kr_service_key is None
    with pytest.raises(MissingServiceKeyError):
        asyncio.run(dataset.fetch(context_for(test_settings, dataset.key, next(iter(dataset.subsets), None))))


# 저장과 내보내기 -----------------------------------------------------------------------------------------------------


def give(items):
    async def fetch(_context):
        return Fetched(items)
    return fetch


async def collect(session, settings, key, items, **changes):
    return await SourceFeatureCollectionService(settings, replace(DATASETS[key], fetch=give(items), **changes)).collect(session)


def places(*names_and_attributes):
    """붙일 곳이 될 장소를 그대로 저장하게 한다."""
    records = tuple(SourceFeatureRecord(name, name, {"n": name}, name, 36.0, 129.0, attributes=attributes) for name, attributes in names_and_attributes)
    return {"items": records, "select": lambda items, _context: Selection(items, len(items)), "completeness_fields": ()}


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


async def linked(session) -> set[tuple[str, str, str]]:
    session.expire_all()
    names = {row.id: row.name for row in await session.scalars(select(SourceFeature))}
    return {(names[row.supplement_id], names[row.target_id], row.match) for row in await session.scalars(select(SourceFeatureSupplement))}


TRAIL = ("가메봉삼거리 ~ 왕거암", {"park_office_code": "1001", "detail_sections": []})
LONGER = ("상의 ~ 가메봉삼거리 ~ 왕거암", {"park_office_code": "1001", "detail_sections": []})


def test_links_follow_whichever_side_is_collected_last(test_settings, run_db):
    async def body(session):
        async def revisions():
            session.expire_all()
            return {row.name: row.revision for row in await session.scalars(select(SourceFeature).where(SourceFeature.source == "knps_trails"))}

        first = await collect(session, test_settings, "knps_trail_controls", table(CONTROL))
        assert first["supplements"] == {"knps_trail_controls": {"attached": 0, "unattached": 1, "places": 0, "matches": {}}}
        await collect(session, test_settings, "knps_trails", **places(TRAIL))
        assert await linked(session) == {(CONTROL["displayName"], TRAIL[0], "name")}
        await collect(session, test_settings, "knps_trails", **places(TRAIL, LONGER))
        assert len(await linked(session)) == 2
        before = await revisions()
        # 같은 것을 다시 받으면 장소를 건드리지 않는다. 붙인 내용이 바뀌면 장소의 개정 번호가 오른다.
        await collect(session, test_settings, "knps_trail_controls", table(CONTROL))
        assert await revisions() == before
        await collect(session, test_settings, "knps_trail_controls", table({**CONTROL, "periodText": "3월"}))
        assert await revisions() == {name: number + 1 for name, number in before.items()}
        # 보강 자료는 장소 번호를 만들지 않는다.
        assert await session.scalar(select(func.count()).select_from(PlaceId)) == 2
    run_db(body)


def test_place_detail_carries_its_supplements(test_settings, run_db):
    async def body(session):
        await collect(session, test_settings, "knps_trails", **places(TRAIL))
        await collect(session, test_settings, "knps_trail_controls", table(CONTROL))
        await collect(session, test_settings, "krforest_kid_forests", table({"시설명": "숲 유아숲체험원", "주소": "서울특별시 노원구 1"}))
        return await session.scalar(select(PlaceId.place_id).join(SourceFeature).where(SourceFeature.source == "knps_trails"))

    number = run_db(body)
    test_settings.forest_service_export_token = TOKEN
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000)) as client:
        headers = {"X-Kor-Travel-Forest-Service-Token": TOKEN}

        def get(path, **params):
            return client.get(f"/v1/service/exports{path}", headers=headers, params=params)

        detail = get(f"/places/{number}").json()
        (control,) = detail["supplements"]
        assert (control["dataset"], control["match"], control["reference_date"]) == ("knps_trail_controls", "name", None)
        assert control["attributes"]["period_text"] == "11월~12월 (29일)" and "지금의 통제 여부가 아니다" in control["caution"]
        assert control["collected_at"] and control["collected_at"][:4] >= "2026"
        assert control["attribution"] == "국립공원공단 국립공원 탐방로 통제" and detail["supplements_truncated"] is False
        # 새 장소는 이름을 대야 나온다. 보강 자료는 장소가 아니다.
        assert get("/places/search", q="유아숲").json()["items"] == []
        assert len(get("/places/search", q="유아숲", dataset="krforest_kid_forests").json()["items"]) == 1
        assert get("/places/search", q="왕거암", dataset="knps_trail_controls").status_code == 422
        listed = client.get("/v1/forest/source-features/knps_trail_controls", headers=ADMIN_HEADERS).json()
        assert listed["total"] == 1


def test_new_schedules_are_monthly_except_daily_controls():
    daily = [dataset.key for dataset in ADDED_DATASETS if dataset.interval.days == 1]
    assert daily == ["knps_trail_controls"] and DATASETS[daily[0]].cron == "5 3 * * *"
    assert all(dataset.interval.days == 31 for dataset in ADDED_DATASETS if dataset.key not in daily)


def test_every_added_dataset_is_documented():
    from pathlib import Path

    document = (Path(__file__).parents[2] / "docs" / "architecture" / "added-sources.md").read_text(encoding="utf-8")
    for dataset in ADDED_DATASETS:
        assert f"`{dataset.key}`" in document and (dataset.supplement or not dataset.listed)
        numbers = dataset.subsets or {dataset.source_url.split("/")[4]: ""}
        assert all(number in document for number in numbers), dataset.key


def test_table_files_are_read_through_the_portal(test_settings):
    headers = TABLE_HEADERS["15081674"]
    fetched = asyncio.run(fetch_krforest_table(context_for(test_settings, "krforest_kid_forests"), "15081674", transport=portal(
        csv_bytes(headers, ["숲", "서울특별시 노원구 1", "", "", "전화"]))))
    assert fetched.items.reference_date == "2025-04-21" and fetched.items.rows[0]["시설명"] == "숲" and fetched.items.today
    assert fetched.provenance["file_id"] == "FILE_000000000000001"
    assert callable(fetch_knps_table)
