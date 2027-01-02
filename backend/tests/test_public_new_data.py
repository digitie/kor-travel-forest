"""공개 지도에 더한 자료. 많은 자료는 확대해야 나오고, 위치를 모르는 곳은 검색에만 있으며, 통제는 지금의 상태로 읽히지 않게 적는다."""

from __future__ import annotations

from datetime import date, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.time_utils import now_utc
from app.main import create_app
from app.models import AddressPosition, ForestCollectionState, PlaceId, SourceFeature, SourceFeatureSupplement
from app.services import public_catalog, public_details
from app.services.source_geometry import encode_lines
from conftest import MAP_HEADERS
from test_public_api import course, eventually, feature, run

AREAS, TRAILS, CONTROLS = "knps_protected_areas", "knps_trails", "knps_trail_controls"
GARDENS, KIDS, PEAKS, FACILITIES = "krforest_gardens", "krforest_kid_forests", "krmount_peaks", "krmount_trail_facilities"
AREA = "126.9,37.5,127.2,37.8"
LINE = [(127.0, 37.60), (127.01, 37.61), (127.02, 37.62)]
OVERVIEW = {"regions": ["서울", "경기"], "area_km2": 76.9, "designated_on": "1983-04-02", "annual_visitors": 1240000, "visitor_year": 2025,
            "peak_month": 10, "quiet_month": 1, "visitor_center_count": 3, "restroom_count": 28, "reference_date": "2025-12-31"}


def trail(key: str, name: str, **values) -> SourceFeature:
    return feature(TRAILS, key, name, 37.61, 127.01, geometry_wkb=encode_lines([LINE]), attributes_json={
        "park_office_code": "1501", "length_meters": 4200.0, "duration_minutes": 130, **values})


def control(key: str, name: str, **values) -> SourceFeature:
    return feature(CONTROLS, key, name, None, None, attributes_json={
        "park_name": "북한산", "record_type": "통제이력", "category": "통제", "reason": "산불예방", **values})


def peak(key: str, name: str, same: str | None, **values) -> SourceFeature:
    return feature(PEAKS, key, name, 37.66, 127.0, attributes_json={
        "trail_name": "북한산", "altitude": 850.2, "duplicate_of": {"dataset": "krmount_points", "source_entity_id": same} if same else None, **values})


def facility(key: str, name: str, code: str, **values) -> SourceFeature:
    return feature(FACILITIES, key, name, 37.605, 127.005, attributes_json={"place_type_code": code, "trail_name": "북한산", **values})


ROWS = [
    lambda: feature(AREAS, "p", "북한산 국립공원", 37.66, 127.0, attributes_json={
        "area_kind": "national_park", "designated_year": 1983, "area_square_meters": 80e6}),
    lambda: feature(AREAS, "w", "가람 습지보호지역", 37.66, 127.0, attributes_json={"area_kind": "wetland", "area_square_meters": 1e6}),
    lambda: trail("t1", "솔고개 ~ 가람봉"),
    lambda: trail("t2", "샘터골 ~ 가람재"),
    lambda: control("c1", "솔고개 ~ 가람봉", record_type="통제계획", reason="낙석 정비", period_text="2026-12-01 ~ 2027-02-28", reference_year=2026),
    lambda: control("c2", "솔고개 ~ 가람봉", reason="탐방로 정비", period_text="11월~12월 (29일)", reference_year=2014),
    lambda: control("c3", "폭설에 따른 안내", record_type="공지", reason="폭설", period_text="2026-12-30 · 적용 시작 2026-12-30 09:00", reference_year=2026),
    lambda: control("c4", "옛절터 ~ 물레골", period_text="2월~5월 (90일)", reference_year=2015),
    lambda: feature("knps_park_overviews", "o", "북한산", None, None, attributes_json=OVERVIEW),
    lambda: feature("knps_visit_courses", "v", "가람봉 코스", None, None, attributes_json={
        "difficulty": "어려움", "duration_minutes": 270, "distance_km": 8.4, "transport": "도보"}),
    lambda: feature("knps_trail_sections", "s", "솔고개 ~ 옛샘", None, None, attributes_json={
        "width_min_m": 1.2, "width_max_m": 2, "length_km": 1.8, "reference_date": "2025-12-31"}),
    lambda: feature(GARDENS, "g1", "등록 민간정원 제27호", None, None, address="경상남도 주요 시·군 수목/정원 등록지구 27번지", attributes_json={}),
    lambda: feature(GARDENS, "g2", "가람정원 등록", 37.62, 127.05, address="경기도 가평군 2", attributes_json={
        "fee_note": "성인 5,000원", "visiting": {"reference_date": "2022-11-03", "adult_fee": 8000, "fee_charged": True, "pets_allowed": False,
                                              "closed_days": "월요일,기타,1월1일"}}),
    lambda: feature(KIDS, "k1", "새솔 유아숲체험원", None, None, address="경기도 가평군 새솔로 14", attributes_json={
        "operating_period": "2025-03~2025-11", "how_to_join": "전화/방문"}),
    lambda: feature(KIDS, "k2", "가람 유아숲체험원", None, None, address="경기도 가평군 가람리 산12", attributes_json={}),
    lambda: feature("knps_scenic_resources", "n1", "가람폭포", 37.63, 127.03, attributes_json={"park_name": "북한산", "resource_type": "폭포"}),
    lambda: feature("knps_scenic_resources", "n5", "가람 폭포", 37.6302, 127.0301, attributes_json={"park_name": "북한산"}),
    lambda: feature("knps_scenic_resources", "n6", "가람폭포", 37.64, 127.03, attributes_json={"park_name": "북한산"}),
    lambda: feature("knps_scenic_resources", "n2", "지질명소와 같은 바위", 37.63, 127.03, attributes_json={
        "park_name": "북한산", "duplicate_of": {"dataset": "knps_geosites", "source_entity_id": "1"}}),
    lambda: peak("k1", "백운대", "same", description="해발 836m"),
    lambda: peak("k2", "백운대 정상", "same"),
    lambda: facility("f1", "솔고개 화장실", "TOILET"),
    lambda: facility("f2", "가람식당", "FOOD"),
    lambda: facility("f3", "알 수 없는 것", "INFO", description="안내판"),
    lambda: course(12, [(127.01, 37.60), (127.02, 37.65), (127.0101, 37.6001)]),
    lambda: course(8, [(128.5, 36.60), (128.52, 36.65)], mountain_name="계룡산"),
    lambda: feature(AREAS, "q", "계룡산 국립공원", 36.35, 127.2, attributes_json={
        "area_kind": "national_park", "designated_year": 1968, "area_square_meters": 65e6}),
    lambda: feature("krforest_top_mountains", "m", "북한산", None, None, attributes_json={
        "height_m": 836.5, "overview": "바위 능선이 이어진 산", "selection_reason": "경관이 뛰어남", "transport": "오래된 버스 편", "reference_date": "2024-08-31"}),
]
LINKS = [("c1", "t1", "name"), ("c2", "t1", "name"), ("c3", "p", "park"), ("c4", "p", "trail_unknown"), ("o", "p", "park"), ("v", "p", "park"),
         ("s", "t1", "name"), ("v", "t2", "name"), ("m", "15098177:12", "name")]


@pytest.fixture
def client(test_settings):
    with TestClient(create_app(test_settings), headers=MAP_HEADERS, client=("127.0.0.1", 50000)) as value:
        async def link(session):
            ids = {(row.source, row.source_entity_id): row.id for row in await session.scalars(select(SourceFeature))}
            by_key = {key: number for (source, key), number in ids.items() if source not in (KIDS, PEAKS)}
            session.add_all(SourceFeatureSupplement(supplement_id=by_key[item], target_id=by_key[target], match=match, created_at=now_utc())
                            for item, target, match in LINKS)
            session.add_all([
                AddressPosition(source_feature_id=ids[KIDS, "k1"], address="경기도 가평군 새솔로 14", method="road", result="found",
                                latitude=37.58, longitude=127.04, checked_at=now_utc()),
                AddressPosition(source_feature_id=ids[KIDS, "k2"], address="경기도 가평군 가람리 산12", result="mountain", checked_at=now_utc())])

        run(value, *[make() for make in ROWS], action=link)
        yield value


def on_map(client, zoom, *kinds):
    return client.get("/v1/public/map", params={"bbox": AREA, "zoom": zoom, **({"kinds": kinds} if kinds else {})}).json()


async def state_of(session, source):
    return await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == source))


def find(client, word, **params):
    return client.get("/v1/public/search", params={"q": word, **params}).json()["items"]


def detail(client, name):
    place = next(item for item in find(client, name, kinds=["trail", "forest", "park", "geosite", "restroom"]) if item["name"] == name)
    return client.get(f"/v1/public/places/{place['id']}").json()


def test_crowded_kinds_wait_for_the_zoom_and_say_so(client):
    far, near = on_map(client, 8), on_map(client, 11)
    assert {(item["label"], item["min_zoom"]) for item in far["hidden"]} == {("경관자원", 10.0), ("조망점", 10.0), ("봉우리", 11.0)}
    assert "scenery" not in {item["icon"] for item in far["items"]} and near["hidden"] == []
    shown = {item["name"]: item["caption"] for item in near["items"]}
    assert shown["가람폭포"] == "경관자원, 북한산 국립공원" and shown["백운대"] == "봉우리, 북한산, 836m"
    # 같은 봉우리와 지질명소와 같은 경관자원은 한 번만 나온다. 국립공원이 아닌 보호지역은 나오지 않는다.
    assert not {"백운대 정상", "지질명소와 같은 바위", "가람 습지보호지역"} & set(shown)
    assert sum(near["counts"].values()) == len(near["items"])
    # 같은 이름이 바로 옆에 다시 적힌 것은 하나만, 1km 떨어진 것은 따로 나온다.
    assert sorted((item["name"], item["latitude"]) for item in near["items"] if item["icon"] == "scenery") == [("가람폭포", 37.63), ("가람폭포", 37.64)]


def test_trail_facilities_come_out_only_up_close(client):
    assert {item["label"] for item in on_map(client, 12, "restroom")["hidden"]} == {"숲길 시설"}
    close = client.get("/v1/public/map", params={"bbox": "126.95,37.55,127.05,37.65", "zoom": 14, "kinds": "restroom"}).json()
    assert {item["name"]: item["caption"] for item in close["items"]} == {"솔고개 화장실": "화장실, 북한산", "알 수 없는 것": "숲길 시설, 북한산"}
    opened = client.get(f"/v1/public/places/{next(item['id'] for item in close['items'] if item['name'] == '알 수 없는 것')}").json()
    assert (opened["label"], opened["location_source"], opened["facts"]) == ("숲길 시설", "source", [
        {"label": "산길", "value": "북한산"}, {"label": "설명", "value": "안내판"}])


def test_trail_facilities_need_a_small_area_and_their_own_turn(client, monkeypatch):
    """넓은 범위는 읽지 않는다. 시설을 읽을 차례가 나지 않으면 시설이 나오는 지도만 503이다."""
    def ask(bbox, zoom):
        return client.get("/v1/public/map", params={"bbox": bbox, "zoom": zoom, "kinds": "restroom"})

    wide = ask("126.5,37.3,127.5,37.9", 14).json()
    assert [item["label"] for item in wide["hidden"]] == ["숲길 시설"] and wide["items"] == []

    async def busy(_session, _bbox):
        raise TimeoutError
    monkeypatch.setattr(public_catalog, "facilities_in", busy)
    assert ask("126.95,37.55,127.05,37.65", 14).status_code == 503
    assert ask("126.95,37.55,127.05,37.65", 12).status_code == 200


def test_hidden_facilities_and_areas_do_not_open_by_number(client):
    async def numbers(session):
        return list(await session.scalars(select(PlaceId.place_id).join(SourceFeature, SourceFeature.id == PlaceId.source_feature_id).where(
            SourceFeature.name.in_(["가람식당", "가람 습지보호지역", "지질명소와 같은 바위", "가람봉 코스"]))))

    found = run(client, action=numbers)
    assert len(found) >= 3
    assert {client.get(f"/v1/public/places/{number}").status_code for number in found} == {404}


def test_places_without_a_position_are_only_in_search(client):
    names = {item["name"] for item in on_map(client, 14)["items"]}
    assert "새솔 유아숲체험원" in names and not {"가람 유아숲체험원", "등록 민간정원 제27호", "솔고개 ~ 가람봉"} & names
    kids = {item["name"]: (item["longitude"], item["caption"]) for item in find(client, "유아숲")}
    assert kids == {"새솔 유아숲체험원": (127.04, "유아숲체험원, 경기도 가평군 새솔로 14"), "가람 유아숲체험원": (None, "유아숲체험원, 경기도 가평군 가람리 산12")}
    assert detail(client, "새솔 유아숲체험원")["location_source"] == "address"
    unknown = detail(client, "가람 유아숲체험원")
    assert (unknown["location_source"], unknown["longitude"], unknown["nearby_trails"]) == (None, None, [])


def test_gardens_without_a_real_address_come_last(client):
    assert [item["name"] for item in find(client, "등록")] == ["가람정원 등록", "등록 민간정원 제27호"]
    garden = detail(client, "등록 민간정원 제27호")
    assert (garden["address"], garden["location_source"]) == ("경상남도 주요 시·군 수목/정원 등록지구 27번지", None)


def test_a_new_position_is_picked_up(client, monkeypatch):
    monkeypatch.setattr(public_catalog, "CHECK_SECONDS", 0.0)

    async def move(session):
        row = await session.scalar(select(SourceFeature).where(SourceFeature.name == "새솔 유아숲체험원"))
        row.address = "경기도 가평군 새솔로 99"
        (await state_of(session, KIDS)).last_success_at = now_utc()

    find(client, "유아숲")
    run(client, action=move)
    # 주소가 바뀌면 옛 주소의 좌표를 쓰지 않는다.
    eventually(lambda: detail(client, "새솔 유아숲체험원")["location_source"], None)


def test_the_park_opens_its_trails_courses_and_controls(client):
    park = detail(client, "북한산 국립공원")
    assert park["facts"] == [{"label": "지역", "value": "서울, 경기"}, {"label": "면적", "value": "76.9km²"}, {"label": "지정", "value": "1983년 4월 2일"}]
    assert [section["key"] for section in park["sections"]] == ["courses", "overview"]
    assert park["sections"][0]["rows"] == [{"title": "가람봉 코스", "line": "어려움, 4시간 30분", "aside": "8.4km"}]
    assert [(item["name"], item["length_meters"], item["control_count"]) for item in park["trails"]] == [("샘터골 ~ 가람재", 4200, 0), ("솔고개 ~ 가람봉", 4200, 2)]
    assert (park["controls"]["total"], park["controls"]["park_only_count"], park["nearby_trails"]) == (2, None, [])
    assert {(item["name"], item["trail_unknown"]) for item in park["controls"]["items"]} == {("폭설에 따른 안내", False), ("옛절터 ~ 물레골", True)}


def test_the_trail_has_its_line_sections_and_controls(client):
    opened = detail(client, "솔고개 ~ 가람봉")
    assert opened["lines"] == [[[127.0, 37.6], [127.02, 37.62]]]
    assert opened["facts"] == [{"label": "길이", "value": "4.2km"}, {"label": "가는 시간", "value": "2시간 10분"}]
    assert opened["sections"][0]["rows"] == [{"title": "솔고개 ~ 옛샘", "line": "너비 1.2~2m", "aside": "1.8km"}]
    assert opened["park"]["name"] == "북한산 국립공원" and opened["park"]["control_count"] == 2
    lines = {item["line"] for item in opened["controls"]["items"]}
    assert lines == {"낙석 정비, 2026-12-01 ~ 2027-02-28", "2014년, 11월~12월 (29일), 탐방로 정비"}
    # 짝이 없는 탐방로는 빈 목록이다. 코스가 하나면 줄이 아니라 값으로 적는다.
    other = detail(client, "샘터골 ~ 가람재")
    assert other["controls"]["items"] == [] and other["controls"]["total"] == 0
    assert other["sections"][0]["facts"][0] == {"label": "코스", "value": "가람봉 코스"}


def test_controls_are_null_until_the_data_arrives(client, monkeypatch):
    monkeypatch.setattr(public_catalog, "CHECK_SECONDS", 0.0)

    async def forget(session):
        (await state_of(session, CONTROLS)).last_success_at = None

    run(client, action=forget)
    eventually(lambda: detail(client, "북한산 국립공원")["controls"], None)
    park = detail(client, "북한산 국립공원")
    assert {item["control_count"] for item in park["trails"]} == {None}


@pytest.mark.parametrize(("values", "line"), [
    ({"record_type": "공지", "category": "통제", "period_text": "2026-12-30"}, "공지, 2026-12-30 올림, 끝나는 날은 적혀 있지 않음"),
    ({"record_type": "공지", "category": "개방", "period_text": "2026-08-31 · 적용 시작 2026-08-31 03:00"},
     "개방 공지, 2026-08-31 올림, 2026-08-31 03:00부터, 끝나는 날은 적혀 있지 않음"),
    ({"record_type": "공지", "category": "통제", "period_text": "2022-09-03 · 적용 시작 2022-09-04 · 적용 종료 2022-09-07"},
     "공지, 2022-09-03 올림, 2022-09-04 ~ 2022-09-07"),
    ({"record_type": "통제이력", "reason": "호우", "period_text": None, "reference_year": 2020}, "2020년, 기간은 적혀 있지 않음, 호우"),
    ({"record_type": "통제계획", "period_text": "별도 안내 시까지"}, "별도 안내 시까지"),
])
def test_control_lines_keep_the_written_period(values, line):
    assert public_details.control_line(values) == line


def test_old_history_is_trimmed_but_never_the_rest(monkeypatch):
    monkeypatch.setattr(public_details, "MAX_CONTROLS", 2)
    plan = {"record_type": "통제계획", "period_text": "2027-03-02 ~ 2027-04-30", "reference_year": 2027}
    past = {"record_type": "통제이력", "period_text": "2월~5월 (90일)"}
    items = tuple(public_catalog.Attached(number, CONTROLS, None, f"길{number}", None, values, "name") for number, values in enumerate(
        [{**past, "reference_year": 2014}, {**past, "reference_year": 2020}, plan, plan, plan]))
    row = feature(TRAILS, "1", "길", 37.0, 127.0)
    row.id = 1
    catalog = public_catalog.Catalog(signature=(), attached={1: items}, last_success={CONTROLS: now_utc()})
    shown = public_details.controls_of(catalog, row, None, datetime(2027, 1, 2))
    assert ([item["timing"] for item in shown["items"]], shown["total"], shown["truncated"]) == (["planned"] * 3, 5, True)


def test_the_mountain_gets_its_introduction_and_only_a_nearby_park(client):
    mountain = client.get("/v1/public/trails/북한산").json()
    section = mountain["sections"][0]
    assert (section["title"], section["summary"], section["text"]) == ("북한산 소개", "높이 836m, 100대 명산", "바위 능선이 이어진 산")
    assert "버스" not in str(section) and mountain["park"]["name"] == "북한산 국립공원"
    # 이름이 같아도 멀리 있는 산은 국립공원의 산이 아니다.
    assert client.get("/v1/public/trails/계룡산").json()["park"] is None


def test_the_garden_shows_its_own_newer_fee(client):
    garden = detail(client, "가람정원 등록")
    assert {"label": "입장료", "value": "성인 5,000원"} in garden["facts"]
    guide = garden["sections"][0]
    assert guide["facts"] == [{"label": "쉬는 날", "value": "월요일, 1월1일"}, {"label": "반려동물", "value": "함께 갈 수 없음"}]
    assert guide["note"].startswith("2022년 자료입니다.") and guide["source"]["reference_date"] == "2022-11-03"


def attached(source, subset=None, **attributes):
    return public_catalog.Attached(1, source, subset, "이름", None, attributes, "name")


def test_rooms_are_grouped_and_closed_lotteries_are_left_out():
    room = {"area": "39m2", "type": "숙박", "peak_weekday_fee": 110000, "peak_weekend_fee": 110000, "off_season_weekday_fee": 60000}
    items = [
        attached("krforest_recreation_details", detail_type="introduction", introduction="숲속 쉼터", opening_hours="09:00~18:00"),
        attached("krforest_recreation_details", detail_type="reservation_policies", policies=[
            {"name": "2027년 02월 주말 추첨제", "use_from": "2027-02-01", "apply_from": "2027-01-04", "apply_to": "2027-01-08"}]),
        attached("krforest_recreation_details", detail_type="facilities", facilities=[
            {**room, "name": "가"}, {**room, "name": "나"}, {**room, "name": "회의실", "type": "부대시설"}])]
    items = [public_catalog.Attached(number, *list(vars_of(item))[1:]) for number, item in enumerate(items)]
    row, catalog = feature("krforest_recreation_forests", "1", "숲", 37.0, 127.0), public_catalog.Catalog(signature=())
    guide, units, about = public_details.place_sections(catalog, row, items, date(2027, 1, 8))
    assert {"label": "예약 기간", "value": "2월 이용분 주말 추첨은 1월 4일~1월 8일 신청"} in guide["facts"]
    assert units["rows"] == [{"title": "객실, 39m²", "line": "2곳, 비수기 주중 60,000원", "aside": "성수기 110,000원"}]
    assert about["text"] == "숲속 쉼터"
    later = public_details.place_sections(catalog, row, items, date(2027, 1, 9))
    assert later[0]["facts"] == [{"label": "운영 시간", "value": "09:00~18:00"}]


def vars_of(item):
    return (getattr(item, name) for name in item.__slots__)


def test_sources_are_listed_by_agency(client):
    items = client.get("/v1/public/sources").json()["items"]
    groups = [item["group"] for item in items]
    assert groups == sorted(groups, key=groups.index) and {"국립공원공단", "산림청과 산하 기관", "한국등산·트레킹지원센터"} <= set(groups)
    controls = next(item for item in items if item["title"] == "국립공원 탐방로 통제")
    assert controls["kinds"] == ["trail", "park"] and controls["collected_at"]
    assert not any("둘레길 구간" in item["title"] for item in items)


def test_pinvi_lists_stay_the_same():
    """새 장소는 `dataset`을 적지 않은 내부 조회에 나오지 않는다."""
    from app.service_places import _datasets

    assert not {GARDENS, KIDS, PEAKS, FACILITIES, "knps_scenic_resources", "knps_viewpoints"} & set(_datasets(None))
