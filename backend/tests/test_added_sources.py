"""2027년에 더한 숲·산 보강 자료: 고르기, 이미 있는 장소에 붙이기, 저장과 내보내기.

행은 2027-01-02에 받은 공개 파일과 응답의 일부 열이다. 둘레길 정보(15158968)는 실제 응답을 보지 못해 명세로 만들었다.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
from collections import Counter
from dataclasses import replace
from datetime import UTC, date, datetime

import httpx
import pytest
from conftest import ADMIN_HEADERS
from fastapi.testclient import TestClient
from krforest.models import ForestSpatialFeature
from krforest.tables import TABLE_HEADERS
from krmount.records import parse_page
from sqlalchemy import func, select

from app.db.session import create_engine_and_session_factory, init_database
from app import service_places
from app.main import create_app
from app.models import PlaceId, SourceFeature, SourceFeatureSupplement
from app.services import added_places as added
from app.services import forest_supplements as forest
from app.services import park_supplements as park
from app.services.collection_failures import EmptySourceFeatureSetError, MissingServiceKeyError, ShrunkSourceFeatureSetError, SourceFileError, is_transient
from app.services.provider_files import fetch_knps_rows, fetch_knps_table, fetch_krforest_table
from app.services.source_feature_identity import sigungu_name_from_code
from app.services.source_feature_types import FetchContext, Fetched, LinkRow, SelectContext, Selection, SourceFeatureRecord, Supplement
from app.services.source_features import ADDED_DATASETS, DATASETS, SourceFeatureCollectionService
from app.services.source_geometry import to_geojson
from app.services.source_rows import Table, amount, match_by_name, number
from app.services.trail_points import PEAK_SUBSETS, AddedPoints, select_added_points

TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"
CONTROL = {
    "eventId": "hist-0001", "parkName": "주왕산", "recordType": "통제이력", "referenceYear": 2025, "displayName": "왕거암~가메봉삼거리",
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
        "park_name": "주왕산", "record_type": "통제이력", "reference_year": 2025, "reason": "산불예방", "category": "산불",
        "period_basis": "이력 통제월", "period_text": "11월~12월 (29일)"}
    assert control.operating_status is None
    assert "지금의 통제 여부가 아니다" in park.TRAIL_CONTROLS.caution
    course = one(park.select_visit_courses, table(COURSE))
    assert (course.attributes["distance_km"], course.attributes["duration_minutes"]) == (2.5, None)


def test_zero_counts_and_fees_are_values_not_unknowns():
    """`주차장 0개`와 `장애인 0원`이 모르는 값이 되면 안 된다. 높이와 해의 0은 원천이 모른다는 표시다."""
    assert (amount({"v": "0"}, "v"), amount({"v": 0}, "v"), amount({"v": ""}, "v"), amount({}, "v"), amount({"v": "-1"}, "v")) == (0, 0, None, None, None)
    assert (number({"v": "0"}, "v"), number({"v": 0}, "v"), number({"v": "1,200"}, "v")) == (None, None, 1200)
    overview = one(park.select_park_overviews, table({"parkId": "20", "parkName": "한라산", "year": 0, "scenicSites": 0, "parkingLots": 0, "trailSections": 7}))
    assert [overview.attributes[key] for key in ("visitor_year", "scenic_site_count", "parking_lot_count", "trail_section_count")] == [None, 0, 0, 7]
    unit = one(park.select_reservation_units, table({"국립공원명": "가야산", "시설명": "백운동 야영장", "상세유형": "하우스", "주중요금(원)": "0", "주말성수기요금(원)": ""}))
    assert (unit.attributes["units"][0]["weekday_fee"], unit.attributes["units"][0]["peak_fee"]) == (0, None)


@pytest.mark.parametrize(("kind", "year", "period", "timing", "at"), [
    ("통제이력", 2025, "11월~12월 (29일)", "past", "2025-11-01"), ("통제이력", 2027, "1월~2월", "current", "2027-01-01"),
    ("통제이력", 2026, "11월~2월", "current", "2026-11-01"), ("통제이력", 2026, "12~2월", "current", "2026-12-01"),
    ("통제이력", 2026, "11월 (30일)", "past", "2026-11-01"), ("통제계획", 2027, "3월~4월", "planned", "2027-03-01"),
    ("통제계획", 2026, "3월~4월", "past", "2026-03-01"), ("통제계획", 2027, "봄철", "unknown", "2027-01-01"),
    ("통제이력", 2014, "", "past", "2014-01-01"), ("통제이력", 2026, "", "unknown", "2026-01-01"), ("공지", 2026, "추후 안내", "unknown", "2026-01-01"),
    ("공지", 2026, "2026-08-31 · 적용 시작 2026-08-31 03:00", "past", "2026-08-31"), ("공지", 2026, "2026-12-20", "current", "2026-12-20"),
    ("공지", 2026, "2026-11-15 ~ 2027-01-02", "current", "2026-11-15"), ("공지", 2026, "2026-11-15 ~ 2027-01-01", "past", "2026-11-15"),
    ("공지", 2026, "2026-08-31 · 2026-09-05까지", "past", "2026-08-31"), ("공지", 2026, "12월까지", "past", "2027-01-01"),
    ("공지", 2026, "2026-12-30 09:00 ~ 2027-01-01 24:00", "past", "2026-12-30"), ("공지", 2026, "2026-12-30 ~ 2027-01-02 24:00", "current", "2026-12-30"),
    # 종료 뒤의 날짜가 끝이다. 띄어 쓴 날짜와 시각만 적은 끝도 읽는다.
    ("공지", 2026, "2026-12-20 · 적용 시작 2026-12-25 09:00 · 적용 종료 2027-01-20 18:00", "current", "2026-12-25"),
    ("공지", 2026, "2026-12-20 · 적용 시작 2026-12-25 09:00 · 적용 종료 2027-01-02 11:00", "past", "2026-12-25"),
    ("공지", 2027, "2027-01-01 · 적용 시작 2027-01-05 09:00 · 적용 종료 2027-01-20 18:00", "planned", "2027-01-05"),
    ("공지", 2026, "적용 종료 2027-01-20 18:00", "current", "2027-01-20"), ("공지", 2026, "2026-08-09 · 적용 종료 미정", "current", "2026-08-09"),
    ("공지", 2026, "2026-08-09 통제 종료", "past", "2026-08-10"),
    ("공지", 2027, "2027. 1. 5 ~ 2027. 1. 9", "planned", "2027-01-05"), ("공지", 2026, "2026. 12. 30. ~ 2027. 1. 2.", "current", "2026-12-30"),
    ("공지", 2026, "2026. 12. 1 ~ 2. 28", "current", "2026-12-01"), ("공지", 2026, "2026. 12. 1 ~ 2027. 1. 1까지", "past", "2026-12-01"),
    ("공지", 2026, "2026/12/30 - 2027/1/9", "current", "2026-12-30"), ("공지", 2026, "2026. 12. 20 · 2027. 1. 1까지", "past", "2026-12-20"),
    ("공지", 2026, "2026-08-31 09:00 ~ 18:00", "past", "2026-08-31"), ("공지", 2027, "2027-01-02 09:00 ~ 18:00", "current", "2027-01-02"),
    ("공지", 2027, "2027-01-02 09:00 ~ 11:30", "past", "2027-01-02"), ("공지", 2027, "2027-01-01 22:00 ~ 13:00", "current", "2027-01-01"),
    # 시각 범위 뒤의 "예정"은 끝을 바꾸지 않는다.
    ("공지", 2024, "2024-07-18 · 적용 시작 2024-07-19 00:00~06:00 예정", "past", "2024-07-19"),
    ("공지", 2027, "2027-01-01 · 적용 시작 2027-01-02 09:00~18:00 예정", "current", "2027-01-02"),
    ("공지", 2026, "2026-08-31 09:00 ~ 18:00 연장 예정", "current", "2026-08-31"),
    # 언제 풀렸는지 적지 않은 것은 오래됐어도 지난 것으로 짐작하지 않는다.
    ("공지", 2024, "2024-01-20 · 적용 시작 2024-01-20 14:00 · 적용 종료 해제 시", "current", "2024-01-20"),
    ("공지", 2022, "2022-12-22 · 적용 시작 2022-12-22 · 적용 종료 별도 공지 시", "current", "2022-12-22"),
    ("공지", 2026, "2026-08-31 09:00 ~ 18:00 (별도 안내 시까지)", "current", "2026-08-31"), ("공지", 2026, "2026-08-31 09:00 ~ 29:00", "current", "2026-08-31"),
    ("공지", 2026, "2026-12-01 ~ 2027-01-02 09:00 ~ 11:00", "current", "2026-12-01"), ("공지", 2026, "12. ~", "current", "2026-01-01"),
    # 끝에 해가 없으면 시작으로 정하고, 앞서면 다음 해다.
    ("공지", 2026, "2026-12-01 ~ 02-28", "current", "2026-12-01"), ("공지", 2025, "2025-12-01 ~ 02-28", "past", "2025-12-01"),
    ("공지", 2026, "2026-10-01 ~ 11-15", "past", "2026-10-01"), ("공지", 2026, "2026-10-01 ~ 11월", "past", "2026-10-01"),
    # 기간인데 끝이 없거나 읽지 못하면 지난 것으로 넘기지 않는다.
    ("공지", 2026, "2026-08-09 ~ 별도 안내 시까지", "current", "2026-08-09"), ("공지", 2026, "2026-08-09 · 별도 안내 시까지", "current", "2026-08-09"),
    ("공지", 2025, "별도 안내 시까지", "current", "2025-01-01"), ("공지", 2026, "2026-08-09 ~", "current", "2026-08-09"),
    ("공지", 2026, "2026-03-01 ~ 2026-02-30", "current", "2026-03-01"), ("공지", 2026, "2026-03-01 ~ 2026-02-01", "current", "2026-03-01"),
    ("공지", 2027, "2027-03-01 ~ 별도 안내 시까지", "planned", "2027-03-01"), ("통제이력", 2026, "2026-11-15 ~ 9999-12-31", "current", "2026-11-15"),
    # 이상한 값 하나로 상세 전체가 멈추지 않는다.
    ("공지", 2027, "2027-02-30", "unknown", "2027-01-01"), ("공지", 2026, "9999-12-31", "unknown", "2026-01-01"),
    ("통제이력", 202511, "11월~12월 (29일)", "current", "1970-01-01"), ("통제이력", 20255, "11월~12월", "current", "1970-01-01"),
    ("통제이력", 2025.5, "11월~12월", "current", "1970-01-01"), ("통제이력", 202511, "11월", "unknown", "1970-01-01"),
    ("통제이력", "2025", "", "unknown", "1970-01-01"), ("통제이력", None, "13월~14월", "current", "1970-01-01"), ("통제이력", 2100, "12월", "planned", "2100-12-01")])
def test_written_dates_only_decide_the_order(kind, year, period, timing, at):
    found = park.control_time({"record_type": kind, "reference_year": year, "period_text": period}, datetime(2027, 1, 2, 12))
    assert (found.timing, str(found.at.date())) == (timing, at) and found.order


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
        "가야산::폭포::용추 폭포::128.10000,35.80000", "가야산::폭포::용추 폭포::128.50000,35.80000", "가야산::폭포::칠성봉::경상남도 합천군"]
    assert [(item.attributes["duplicate_of"] or {}).get("source_entity_id") for item in found.records] == ["가::용추폭포", None, None]
    assert found.records[2].latitude is None


def test_one_more_place_of_the_same_name_keeps_the_older_numbers():
    """이름이 겹칠 때만 좌표나 주소를 붙이면, 같은 이름이 하나 늘 때 먼저 있던 곳의 번호까지 바뀐다."""
    def scenic(*rows):
        return [item.source_entity_id for item in added.select_scenic_resources(added.ScenicTable(table(*rows), ())).records]

    row = {"국립공원": "가야산", "자원분류": "폭포", "경관자원": "용추 폭포", "경도": "128.1", "위도": "35.8"}
    assert scenic(row, {**row, "경도": "128.5"})[:1] == scenic(row) == scenic({**row, "경도": "128.100001"})
    kid = {"시설명": "숲 유아숲체험원", "주소": "강원도 춘천시 1"}

    def forests(*rows):
        return [item.source_entity_id for item in added.select_kid_forests(table(*rows)).records]

    assert forests(kid, {**kid, "주소": "강원도 춘천시 2"})[:1] == forests(kid) == forests({**kid, "주소": "강원특별자치도 춘천시 1"})


def test_viewpoints_get_a_key_from_unbroken_columns():
    row = {"국립공원관리번호(ID_CD)": "2.01E+10", "공원사무소코드(PO_CD)": "201", "분류코드(CLASS_CD)": "690", "일련번호(SEQNO)": "1",
           "명칭_한글(KOR_NM)": "장군봉 조망점", "조망방위각(VIEW_AZ)": "62", "경도(LONGITUDE)": "127.2005634", "위도(LATITUDE)": "36.35206979"}
    found = one(added.select_viewpoints, table(row))
    assert found.source_entity_id == "201:690:1" and found.attributes["park_name"] == "계룡산" and found.attributes["view_azimuth"] == 62


VIEW_COLUMNS = ("OBJECTID", "ID_CD", "PO_CD", "CLASS_CD", "SEQNO", "명칭_한글(KOR_NM)", "ENG_NM", "조망길이(VIEW_LENG)", "조망방위각(VIEW_AZ)",
                "고도(ELEVATION)", "경도(LONGITUDE)", "위도(LATITUDE)", "SYMBOL_CD", "SCENE_ID")


def test_viewpoints_broken_over_two_lines_are_joined():
    """영어 이름 안에서 줄이 바뀐 행은 다음 행의 둘째 칸부터가 나머지다. 숫자가 이름인 장소를 만들지 않는다."""
    renamed = {"PO_CD": "공원사무소코드(PO_CD)", "CLASS_CD": "분류코드(CLASS_CD)", "SEQNO": "일련번호(SEQNO)"}

    def row(*values):
        return dict(zip((renamed.get(name, name) for name in VIEW_COLUMNS), (*values, *[""] * (len(VIEW_COLUMNS) - len(values))), strict=True))

    whole = row("293", "1", "1702", "690", "1", "16나한상 조망점", "x", "500", "62", "300", "126.7", "34.76", "S", "9")
    head, tail = row("294", "2", "1702", "690", "2", "미왕재 정상바위", "Miwangjae"), row("", "1000", "120", "560", "126.68", "34.75", "S", "10")
    found = added.select_viewpoints(table(whole, head, tail))
    assert [(item.name, item.latitude, item.attributes["view_azimuth"]) for item in found.records] == [("16나한상 조망점", 34.76, 62), ("미왕재 정상바위", 34.75, 120)]
    assert (found.received, found.excluded["joined"], found.excluded["broken_line"]) == (3, 1, 0)
    # 앞 조각이 없거나 이미 다 찬 행 뒤의 조각은 빼고 센다.
    found = added.select_viewpoints(table(tail, whole, tail))
    assert [item.name for item in found.records] == ["16나한상 조망점"] and found.excluded["broken_line"] == 2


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
        "서울특별시::숲 유아숲체험원::노원구 1", "서울특별시::숲 유아숲체험원::중구 2", "인천광역시::숲 유아숲체험원::3"]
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
            link_row(5, "c", "겨울철 산행 안내", park_name="주왕산", record_type="공지"), link_row(6, "c", "가~나", park_name="없는산", record_type="통제이력")]
    # 탐방로를 찾지 못한 통제는 국립공원에 붙인다. 어디에도 나오지 않으면 통제가 없는 길처럼 보인다.
    assert links(park.match_trails, rows, PARKS + TRAILS) == {
        (1, 10, "name"), (1, 11, "section"), (2, 12, "section"), (3, 1, "trail_unknown"), (4, 1, "trail_unknown"), (5, 1, "park")}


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
    # 괄호 속 설명이 한쪽에만 있으면 시도와 거리로 가르고, 양쪽이 다르면 붙이지 않는다.
    rows = [link_row(1, "s", "용추(함양)자연휴양림"), link_row(2, "s", "두타산(평창)자연휴양림")]
    places = [link_row(10, "a", "용추(가평) 자연휴양림"), link_row(11, "a", "두타산 자연휴양림")]
    assert links(match_by_name, rows, places) == {(2, 11, "name")}


def test_mountains_of_one_name_are_told_apart_by_their_place_in_brackets():
    names = ("백운산(광양)", "백운산(정선)", "백운산(포천)", "지리산", "지리산(통영)", "유달산 ")
    rows = [link_row(number, "t", name) for number, name in enumerate(names, 1)]
    courses = [link_row(number, "krmount_courses", "코스", key=f"15098177:{number}", mountain_name=name.replace(" ", ""))
               for number, name in enumerate(names, 11)]
    assert links(forest.match_top_mountains, rows, courses) == {(number, number + 10, "name") for number in range(1, 7)}


def info_row(number: int, name: str, address: str) -> LinkRow:
    return replace(link_row(number, "m", name), address=address)


def mountain_trail(number: int, name: str, code: str) -> LinkRow:
    return link_row(number, "krforest_mountain_trails", name, mountain_name=name, mountain_code=code)


def test_mountain_infos_need_the_same_town():
    """가덕산은 실제 사례다. 가평과 춘천에 걸친 산의 소개가 이름이 같은 태백의 산에 붙었다."""
    gadeok = info_row(1, "가덕산", "경기도 가평군 북면, 강원도 춘천시 서면")
    assert links(forest.match_mountain_infos, [gadeok], [mountain_trail(10, "가덕산", "421900101")]) == set()
    # 걸친 시군구 가운데 하나가 맞으면 붙인다. 강원과 전북은 옛 코드와 새 코드를 모두 읽는다.
    for code in ("418200101", "421100101", "511100101"):
        trails = [mountain_trail(10, "가덕산", code), mountain_trail(11, "가덕산", code), mountain_trail(12, "가덕산", "421900101")]
        assert links(forest.match_mountain_infos, [gadeok], trails) == {(1, 10, "name"), (1, 11, "name")}
    rows = [info_row(1, "가지산", "울산광역시, 경상남도 밀양시 산내면"), info_row(2, "가지산", "전라남도 장흥군 유치면"), info_row(3, "가마봉", "충청남도 공주시 반포면ㆍ계룡면"),
            info_row(4, "가칠봉", "강원도 인제군 기린면"), info_row(5, "모악산", "전라북도 완주군"), info_row(6, "북산", "경상북도"), info_row(7, "가리산", "강원도 홍천군"),
            info_row(8, "가야산", "전라남도 나주시"), info_row(9, "가야산", "전라남도 광양시"), info_row(10, "남산", "경상북도 경주시"), info_row(11, "남산", "경상북도 경주시")]
    trails = [mountain_trail(number, name, code) for number, name, code in (
        (20, "가지산", "482700101"), (21, "가지산", "468000101"), (22, "가마봉", "441500101"), (23, "가칠봉", "518100101"), (24, "모악산", "527100101"),
        (25, "북산", "471300101"), (26, "가리산", "427200101"), (27, "가리산", "427200202"), (28, "가야산", "461700101"), (29, "가야산", "462300101"),
        (30, "남산", "471300101"), (31, "가리산", "999990101"))]
    assert links(forest.match_mountain_infos, rows, trails) == {
        (1, 20, "name"), (2, 21, "name"), (3, 22, "name"), (4, 23, "name"), (5, 24, "name"), (8, 28, "name"), (9, 29, "name")}
    ulsan = [mountain_trail(40, "가지산", "317100101")]
    assert links(forest.match_mountain_infos, rows[:1], ulsan) == {(1, 40, "name")}
    assert links(forest.match_mountain_infos, rows[:1], [*ulsan, mountain_trail(41, "가지산", "311400101")]) == set()


def test_old_and_new_province_codes_name_the_same_town():
    assert [sigungu_name_from_code(code) for code in ("421900101", "51190", "45710", "52710", "50110", "41281", "43111", "11500", "99999", "", None)] == [
        "태백시", "태백시", "완주군", "완주군", "제주시", "고양시", "청주시", "강서구", None, None, None]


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
    assert (grade.attributes["max_section_average_slope_percent"], grade.attributes["min_width_m"], grade.attributes["section_count"]) == (21.5, 1.8, 3)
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


def krforest_page(rows) -> httpx.Response:
    items = "".join(f"<item><mntnid>{key}</mntnid><mntnnm>{name}</mntnnm></item>" for key, name in rows)
    return httpx.Response(200, text=(
        "<response><header><resultCode>00</resultCode></header><body>"
        f"<items>{items}</items><numOfRows>100</numOfRows><pageNo>1</pageNo><totalCount>{len(rows)}</totalCount></body></response>"))


def knps_page(rows) -> httpx.Response:
    return httpx.Response(200, json={"response": {"header": {"resultCode": "00", "resultMsg": "OK"}, "body": {
        "numOfRows": 1000, "pageNo": 1, "totalCount": len(rows), "items": {"item": [
            {**CONTROL, "parkId": "1", "eventId": key, "displayName": name} for key, name in rows]}}}})


@pytest.mark.parametrize("provider", ["krforest", "knps"])
def test_repeated_numbers_are_read_again_and_kept_when_they_stay(test_settings, provider):
    """한 행이 겹치고 다른 행이 빠지면 건수로는 알 수 없다. 다시 받아도 그대로면 원천이 겹쳐 쓰는 것이다."""
    settings = test_settings.model_copy(update={"data_go_kr_service_key": "k" * 20})
    source = {"krforest": "krforest_mountain_infos", "knps": "knps_trail_controls"}[provider]
    select_rows = {"krforest": forest.select_mountain_infos, "knps": park.select_trail_controls}[provider]

    def read(*answers):
        """답을 차례로 주고, 겹쳤다는 오류가 나면 수집의 재시도처럼 처음부터 다시 부른다."""
        left, tries, sizes = list(answers), 0, []

        async def again(call):
            nonlocal tries
            while True:
                tries += 1
                try:
                    return await call()
                except Exception as exc:  # noqa: BLE001
                    assert exc.failure_kind == "page_mismatch" and is_transient(exc)
                    if not left:
                        raise

        def answer(request):
            sizes.append(int(request.url.params["numOfRows"]))
            return (krforest_page if provider == "krforest" else knps_page)(left.pop(0))

        transport = httpx.MockTransport(answer)
        context = FetchContext(None, settings, source, None, again, asyncio.sleep)
        fetched = asyncio.run(forest.fetch_mountain_infos(context, transport=transport) if provider == "krforest"
                              else fetch_knps_rows(context, "trail_controls", transport=transport))
        # 산 정보는 순서를 지키지 않아 쪽이 적을수록 안전하다. 두 원천 모두 가장 큰 쪽으로 시작한다.
        assert sizes[0] == 1000
        # 늘 같은 자리에서 밀리는 것과 가르려고 다시 받을 때마다 쪽 크기를 바꾼다.
        assert all(before != after for before, after in zip(sizes, sizes[1:], strict=False))
        return fetched, tries

    good, slipped = [("1", "가"), ("2", "나")], [("1", "가"), ("1", "가")]
    fetched, tries = read(good)
    assert tries == 1 and len(fetched.items.rows) == 2 and fetched.provenance == {"source_rows": 2}
    # 쪽이 밀린 것이면 다시 받은 것이 온전하다.
    fetched, tries = read(slipped, good)
    assert tries == 2 and len(fetched.items.rows) == 2
    with pytest.raises(Exception, match="번호가 겹치는") as caught:
        read(slipped)
    assert caught.value.failure_kind == "page_mismatch"
    # 다시 받아도 그대로면 같은 행은 합치고, 다른 행은 번호를 갈라 모두 남긴다.
    twice = [("1", "가"), ("1", "가"), ("2", "나"), ("2", "다")]
    fetched, tries = read(twice, twice)
    assert tries == 2 and fetched.provenance == {"source_rows": 4, "repeated_same": 1, "repeated_different": 1}
    chosen = select_rows(fetched.items)
    assert sorted(item.name for item in chosen.records) == ["가", "나", "다"] and len({item.source_entity_id for item in chosen.records}) == 3
    assert not any("_variant" in item.raw for item in chosen.records)
    # 순서가 바뀌어도 번호는 같다.
    turned, _tries = read(twice[::-1], twice[::-1])
    assert {(item.source_entity_id, item.name) for item in select_rows(turned.items).records} == {
        (item.source_entity_id, item.name) for item in chosen.records}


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


def park_trails(*names, office="1001"):
    records = tuple(SourceFeatureRecord(f"길 {index}", name, {"n": name}, name, 36.0, 129.0, attributes={
        "park_office_code": office, "detail_sections": []}) for index, name in enumerate(names))
    return {"items": records, "select": lambda items, _context: Selection(items, len(items)), "completeness_fields": ()}


def test_lost_links_never_stop_new_controls(test_settings, run_db, caplog):
    """탐방로 20개 가운데 3개의 이름이 바뀐 뒤 전면 통제 공지가 온다. 사람이 풀 때까지 기다리면 안 된다."""
    names = [f"{number}쉼터 ~ {number}봉" for number in range(20)]
    renamed = [f"새 {name}" if index < 3 else name for index, name in enumerate(names)]
    controls = [{**CONTROL, "eventId": str(index), "displayName": name.replace(" ", "")} for index, name in enumerate(names)]
    courses = [{**COURSE, "courseId": str(index), "courseName": name} for index, name in enumerate(names)]
    notice = {**CONTROL, "eventId": "new", "recordType": "공지", "displayName": "호우로 전면 통제", "periodText": "2027-01-02"}

    async def body(session):
        async def matches(source):
            session.expire_all()
            return Counter((await session.scalars(select(SourceFeatureSupplement.match).join(
                SourceFeature, SourceFeature.id == SourceFeatureSupplement.supplement_id).where(SourceFeature.source == source))).all())

        await collect(session, test_settings, "knps_protected_areas", **places(("주왕산국립공원", {"area_kind": "national_park"})))
        await collect(session, test_settings, "knps_trails", **park_trails(*names))
        await collect(session, test_settings, "knps_visit_courses", table(*courses))
        await collect(session, test_settings, "knps_trail_controls", table(*controls))
        assert await matches("knps_trail_controls") == await matches("knps_visit_courses") == {"name": 20}
        with caplog.at_level("WARNING"):
            report = (await collect(session, test_settings, "knps_trails", **park_trails(*renamed)))["supplements"]
        # 통제는 이전 짝을 두지 않고 국립공원으로 내린다. 다른 자료는 이전 짝임을 적어 남긴다.
        assert await matches("knps_trail_controls") == {"name": 17, "trail_unknown": 3}
        assert await matches("knps_visit_courses") == {"name": 17, "kept": 3}
        assert report["knps_trail_controls"]["lost_links"] == report["knps_visit_courses"]["lost_links"] == 3
        assert "source_feature_links_lost source=knps_trail_controls collected=knps_trails links=20 lost=3 kept=False" in caplog.text
        # 새 공지가 바로 들어온다.
        stored = await collect(session, test_settings, "knps_trail_controls", table(*controls, notice))
        assert stored["status"] == "success" and ("호우로 전면 통제", "주왕산국립공원", "park") in await linked(session)
        # 남긴 짝은 탐방로를 다시 받아도 남고, 비교의 기준이 아니라서 코스를 받으면 막히지 않고 사라진다.
        await collect(session, test_settings, "knps_trails", **park_trails(*renamed))
        assert await matches("knps_visit_courses") == {"name": 17, "kept": 3}
        await collect(session, test_settings, "knps_visit_courses", table(*courses))
        assert await matches("knps_visit_courses") == {"name": 17, "park": 3}
        # 통제의 표기나 번호가 통째로 바뀌어도 저장하고 알린다.
        caplog.clear()
        with caplog.at_level("WARNING"):
            again = await collect(session, test_settings, "knps_trail_controls", table(
                *[{**row, "eventId": f"x-{row['eventId']}", "displayName": "모르는 길~끝"} for row in controls], notice))
        assert again["status"] == "success" and again["retired"] == 20 and "source_feature_items_lost source=knps_trail_controls" in caplog.text
        assert await matches("knps_trail_controls") == {"park": 1, "trail_unknown": 20}
        # 건수까지 절반 아래로 줄면 원천의 고장으로 본다. 있던 통제가 모두 사라져 "통제 없음"처럼 보이면 안 된다. 절반은 받는다.
        before = await linked(session)
        few = [{**notice, "eventId": f"few-{index}"} for index in range(11)]
        with pytest.raises(ShrunkSourceFeatureSetError, match="직전 21건인데 10건만"):
            await collect(session, test_settings, "knps_trail_controls", table(*few[:10]))
        await session.rollback()
        assert await linked(session) == before and await matches("knps_trail_controls") == {"park": 1, "trail_unknown": 20}
        await collect(session, test_settings, "knps_trail_controls", table(*few))
        # 정말 줄었으면 설정을 올려 한 번 받는다.
        with pytest.raises(ShrunkSourceFeatureSetError):
            await collect(session, test_settings, "knps_trail_controls", table(*few[:2]))
        await session.rollback()
        raised = test_settings.model_copy(update={"source_feature_max_absent_ratio": 0.9})
        await collect(session, raised, "knps_trail_controls", table(*few[:2]))
        assert await matches("knps_trail_controls") == {"park": 2}
        # 아무것도 오지 않은 것은 받은 것 자체가 이상한 것이라 거절한다.
        with pytest.raises(EmptySourceFeatureSetError):
            await collect(session, test_settings, "knps_trail_controls", table())
    run_db(body)


def test_other_supplements_are_refused_when_their_links_vanish(test_settings, run_db):
    names = [f"{number}쉼터 ~ {number}봉" for number in range(10)]
    courses = [{**COURSE, "courseId": str(index), "courseName": name} for index, name in enumerate(names)]

    async def body(session):
        await collect(session, test_settings, "knps_protected_areas", **places(("주왕산국립공원", {"area_kind": "national_park"})))
        await collect(session, test_settings, "knps_trails", **park_trails(*names))
        await collect(session, test_settings, "knps_visit_courses", table(*courses))
        before = await linked(session)
        # 국립공원에는 여전히 붙지만, 탐방로에 붙어 있던 것이 모두 떨어진다.
        wrong = table(*[{**row, "courseName": f"코스 {index}"} for index, row in enumerate(courses)])
        with pytest.raises(ShrunkSourceFeatureSetError, match="짝 10개 중 10개"):
            await collect(session, test_settings, "knps_visit_courses", wrong)
        await session.rollback()
        assert await linked(session) == before and len(before) == 10
        # 정말 바뀐 것이면 설정을 올려 한 번 받는다.
        raised = test_settings.model_copy(update={"source_feature_max_absent_ratio": 1.0})
        await collect(session, raised, "knps_visit_courses", wrong)
        assert {match for *_names, match in await linked(session)} == {"park"}
    run_db(body)


def test_place_data_is_stored_even_when_its_links_would_vanish(test_settings, run_db):
    """수목원 자료의 표기가 바뀌어 짝이 모두 사라질 상황이다. 장소는 저장하고 짝은 둔다."""
    names = [f"{number}수목원" for number in range(10)]

    async def body(session):
        await collect(session, test_settings, "krforest_arboretums", **places(*[(name, {}) for name in names]))
        items = tuple(SourceFeatureRecord(name, name, {"n": name}, name) for name in names)
        as_given = {"select": lambda found, _context: Selection(found, len(found)), "completeness_fields": ()}
        await collect(session, test_settings, "krforest_arboretum_details", items, **as_given)
        assert len(await linked(session)) == 10
        renamed = tuple(SourceFeatureRecord(name, f"{index}번 정원", {"n": name}, f"{index}번 정원", 36.0, 129.0) for index, name in enumerate(names))
        result = await collect(session, test_settings, "krforest_arboretums", renamed, **as_given)
        report = result["supplements"]["krforest_arboretum_details"]
        assert (report["attached"], report["lost_links"], report["matches"]) == (10, 10, {"kept": 10}) and len(await linked(session)) == 10
        # 이름이 돌아오면 `name`으로 바뀐다. 작은 변화는 그대로 반영한다.
        await collect(session, test_settings, "krforest_arboretums", (*renamed[:0], *[
            SourceFeatureRecord(name, name if index else "새 이름", {"n": name}, name if index else "새 이름", 36.0, 129.0) for index, name in enumerate(names)]),
            **as_given)
        assert Counter(match for *_names, match in await linked(session)) == {"name": 9, "kept": 1}
    run_db(body)


def test_many_past_controls_never_push_out_current_ones(test_settings, run_db, monkeypatch):
    monkeypatch.setattr(service_places, "MAX_SUPPLEMENTS", 7)
    monkeypatch.setattr(service_places, "now_utc", lambda: datetime(2027, 1, 2, 3, tzinfo=UTC))

    def control(key, name, kind, year, period):
        return {**CONTROL, "eventId": key, "displayName": name, "recordType": kind, "referenceYear": year, "periodText": period}

    rows = [control(f"old-{year}", f"없는 길~{year}", "통제이력", year, "11월~12월 (31일)") for year in range(2010, 2022)]
    rows += [control("open", "개방안내", "공지", 2026, "2026-08-31 · 적용 시작 2026-08-31 03:00"), control("close", "통제안내", "공지", 2026, "2026-08-30"),
             control("plan-2", "나중 계획~끝", "통제계획", 2027, "3월~4월"), control("plan-1", "먼저 계획~끝", "통제계획", 2027, "2월"),
             control("odd", "이상한 해", "공지", 202511, "9999-12-31"), control("now", "새 공지", "공지", 2026, "2026-12-30"), control("now-2", "겨울 통제~끝", "통제이력", 2027, "1월~2월")]

    async def body(session):
        await collect(session, test_settings, "knps_protected_areas", **places(("주왕산국립공원", {"area_kind": "national_park"})))
        await collect(session, test_settings, "knps_visit_courses", table(COURSE))
        await collect(session, test_settings, "knps_trail_controls", table(*rows))
        return await session.scalar(select(PlaceId.place_id))

    number = run_db(body)
    test_settings.forest_service_export_token = TOKEN
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000)) as client:
        detail = client.get(f"/v1/service/exports/places/{number}", headers={"X-Kor-Travel-Forest-Service-Token": TOKEN}).json()
    found = [(item["name"], item["timing"]) for item in detail["supplements"] if item["dataset"] == "knps_trail_controls"]
    assert found == [("겨울 통제~끝", "current"), ("새 공지", "current"), ("이상한 해", "unknown"), ("먼저 계획~끝", "planned"),
                     ("나중 계획~끝", "planned"), ("개방안내", "past")]
    assert [item["name"] for item in detail["supplements"] if item["dataset"] == "knps_visit_courses"] == ["주왕산 1코스"]
    assert (detail["supplements_total"], detail["supplements_truncated"], len(detail["supplements"])) == (20, True, 7)
    unknown = next(item for item in detail["supplements"] if item["name"] == "먼저 계획~끝")
    assert unknown["match"] == "trail_unknown"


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
        assert control["attribution"] == "국립공원공단 국립공원 탐방로 통제" and (detail["supplements_total"], detail["supplements_truncated"]) == (1, False)
        raw = get("/source-features/knps_trail_controls", limit=1).json()
        assert "지금의 통제 여부가 아니다" in raw["dataset"]["caution"] and control["timing"] == "past"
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


def test_an_oversized_trail_archive_stops_while_downloading(test_settings, monkeypatch):
    """표 파일은 라이브러리가, 도형 ZIP은 여기서 막는다. 끝까지 받아 메모리를 채우지 않는다."""
    sent = []

    async def chunks():
        for _ in range(100):
            sent.append(1000)
            yield b"PK" + b"x" * 998

    def answer(request: httpx.Request) -> httpx.Response:
        if "selectFileDataDownload" in request.url.path:
            return httpx.Response(200, json={"status": True, "atchFileId": "FILE_000000000000001", "dataSetFileDetailInfo": {
                "publicDataPk": request.url.params["publicDataPk"], "dataNm": "자료_20250421"}})
        return httpx.Response(200, content=chunks(), headers={"content-type": "application/octet-stream"})

    monkeypatch.setattr(added, "MAX_DOWNLOAD_BYTES", 5000)
    with pytest.raises(SourceFileError, match="5000바이트보다"):
        asyncio.run(added.fetch_barrier_free_trails(context_for(test_settings, "krforest_barrier_free_trails"), transport=httpx.MockTransport(answer)))
    assert sum(sent) < 10000


def test_table_files_are_read_through_the_portal(test_settings):
    headers = TABLE_HEADERS["15081674"]
    fetched = asyncio.run(fetch_krforest_table(context_for(test_settings, "krforest_kid_forests"), "15081674", transport=portal(
        csv_bytes(headers, ["숲", "서울특별시 노원구 1", "", "", "전화"]))))
    assert fetched.items.reference_date == "2025-04-21" and fetched.items.rows[0]["시설명"] == "숲" and fetched.items.today
    assert fetched.provenance["file_id"] == "FILE_000000000000001"
    assert callable(fetch_knps_table)
