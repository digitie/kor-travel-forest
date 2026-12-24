"""두 자료에 함께 있는 휴양림: PinVi용 조회와 공개 지도가 대표 하나만 내고, 두 번호가 모두 열린다."""

from __future__ import annotations

from uuid import UUID

import pytest
from sqlalchemy import update

from app.core.time_utils import now_utc
from app.models import SourceFeature
from app.services.place_extras import apply_file
from app.services.place_ids import forest_place_id
from app.services.same_forests import SITES, STANDARD, repeated_forests
from test_place_extras import LISTS, write
from test_place_extras import client as client  # noqa: PLC0414 - fixture
from test_service_places import PATH, feature, run, seed

BBOX = {"bbox": "126,36,128,38"}
RESORT = {"category": "휴양림"}


def number(source: str, key: str) -> UUID:
    return forest_place_id(source, key)


@pytest.fixture
def forests(client):
    seed(client, feature(STANDARD, "흑석산", "흑석산자연휴양림", 37.0, 127.0, address="해남군 산골길 306", attributes_json={"capacity": "10"}),
         feature(SITES, "흑석산옛이름", "국립 흑석산자연휴양림(가학산)", 37.003, 127.0, address="해남군 산골길 306", phone_number="061-000-0000",
                 homepage_url="https://forest.example.test/", attributes_json=RESORT),
         feature(SITES, "국립만", "먼숲자연휴양림", 37.5, 127.5, attributes_json=RESORT),
         feature(SITES, "수목원", "흑석산수목원", 37.002, 127.0, attributes_json={"category": "수목원"}))
    return client


def names(response) -> list[str]:
    assert response.status_code == 200, response.text
    return sorted(row["name"] for row in response.json()["items"])


def test_lists_and_search_show_one_place(forests):
    assert names(forests.get(PATH, params=BBOX)) == ["먼숲자연휴양림", "흑석산수목원", "흑석산자연휴양림"]
    assert names(forests.get(f"{PATH}/search", params={"q": "흑석산"})) == ["흑석산수목원", "흑석산자연휴양림"]
    # 위치도에만 적힌 이름으로도 대표를 찾는다.
    assert names(forests.get(f"{PATH}/search", params={"q": "가학산"})) == ["흑석산자연휴양림"]
    # 표준데이터를 묻지 않았으면 대신 보일 것이 없으므로 위치도의 것을 그대로 준다.
    assert len(names(forests.get(PATH, params={**BBOX, "dataset": SITES}))) == 3


def test_the_shown_place_names_the_number_it_replaces(forests):
    """소비자의 명단이나 지도 자료가 위치도의 번호를 가리켜도 대표와 한 곳으로 합칠 수 있어야 한다."""
    hidden, shown = number(SITES, "흑석산옛이름"), number(STANDARD, "흑석산")
    answers = [forests.get(PATH, params=BBOX).json()["items"], forests.get(f"{PATH}/search", params={"q": "흑석산"}).json()["items"],
               [forests.get(f"{PATH}/{shown}").json()], [forests.get(f"{PATH}/batch", params={"id": str(shown)}).json()["items"][0]["place"]]]
    for places in answers:
        place, = (row for row in places if row["place_id"] == str(shown))
        assert place["map_place_ids"] == [str(hidden)]
    assert forests.get(f"{PATH}/{hidden}").json()["map_place_ids"] == []


def test_a_place_found_by_its_other_name_is_not_pushed_back(forests):
    # 주소에만 검색어가 든 짧은 이름보다 앞에 나온다. 하나만 받아도 빠지지 않는다.
    seed(forests, feature(SITES, "짧은", "숲", 36.5, 127.5, address="가학산길 1", attributes_json={"category": "수목원"}))
    first = forests.get(f"{PATH}/search", params={"q": "가학산", "limit": 1}).json()["items"]
    assert [row["name"] for row in first] == ["흑석산자연휴양림"]
    assert forests.get("/v1/public/search", params={"q": "가학산"}).json()["items"][0]["name"] == "흑석산자연휴양림"


def test_the_shown_place_carries_the_other_record(forests):
    shown = forests.get(f"{PATH}/{number(STANDARD, '흑석산')}").json()
    assert (shown["phone_number"], shown["homepage_url"], shown["address"]) == (
        "061-000-0000", "https://forest.example.test/", "해남군 산골길 306")
    assert "휴양림·수목원 위치도" in shown["attribution"] and "전국휴양림표준데이터" in shown["attribution"]
    assert shown["attributes"]["capacity"] == "10"
    assert [(row["place_id"], row["name"]) for row in shown["attributes"]["also_listed"]] == [
        (str(number(SITES, "흑석산옛이름")), "국립 흑석산자연휴양림(가학산)")]


def test_both_numbers_stay_open_and_saved_places_do_not_change(forests):
    """저장된 여행은 위치도의 번호를 쓴다. 이름, 위치, 번호가 그대로여야 한다."""
    asked = number(SITES, "흑석산옛이름")
    one, batch = forests.get(f"{PATH}/{asked}").json(), forests.get(f"{PATH}/batch", params={"id": str(asked)}).json()["items"][0]["place"]
    for place in (one, batch):
        assert (place["place_id"], place["name"], place["latitude"], place["retired_at"]) == (
            str(asked), "국립 흑석산자연휴양림(가학산)", 37.003, None)
        assert place["attributes"]["duplicate_of"]["place_id"] == str(number(STANDARD, "흑석산"))


def test_lists_and_photos_of_the_hidden_record_move_to_the_shown_place(forests, tmp_path):
    hidden, shown = number(SITES, "흑석산옛이름"), number(STANDARD, "흑석산")
    run(forests, lambda session: apply_file(session, write(tmp_path, hidden, twins=[UUID(int=7)])))
    rows = forests.get(PATH, params={**BBOX, "listed": True}).json()["items"]
    assert [row["place_id"] for row in rows] == [str(shown)]
    assert (len(rows[0]["lists"]), len(rows[0]["photos"]), rows[0]["map_place_ids"]) == (2, 1, [str(UUID(int=7)), str(hidden)])
    item, = forests.get(f"{PATH}/lists/{LISTS['2025-2026']}").json()["items"]
    assert (item["name"], item["place"]["place_id"], len(item["place"]["lists"])) == ("명단의 이름", str(shown), 2)


def test_the_other_record_comes_back_when_the_shown_place_closes(forests):
    assert "국립 흑석산자연휴양림(가학산)" not in names(forests.get(PATH, params=BBOX))
    run(forests, lambda session: session.execute(update(SourceFeature).where(
        SourceFeature.source == STANDARD).values(retired_at=now_utc(), changed_at=now_utc())))
    assert "국립 흑석산자연휴양림(가학산)" in names(forests.get(PATH, params=BBOX))


def test_the_nearest_match_is_shown():
    rows = [feature(STANDARD, "먼 곳", "용추자연휴양림", 37.006, 127.0), feature(STANDARD, "가까운 곳", "용추자연휴양림(함양)", 37.001, 127.0),
            feature(STANDARD, "같은 이름", "방화동자연휴양림", 36.0, 127.0), feature(STANDARD, "같은 자리", "방화동가족휴가촌", 36.0, 127.0),
            feature(STANDARD, "위치 없음", "위치없는휴양림", None, None),
            feature(SITES, "용추", "용추자연휴양림", 37.0, 127.0, attributes_json=RESORT),
            feature(SITES, "방화동", "방화동자연휴양림", 36.005, 127.0, attributes_json=RESORT),
            feature(SITES, "깨진 속성", "방화동자연휴양림", 36.0, 127.0, attributes_json=[])]
    assert repeated_forests(rows) == {"용추": "가까운 곳", "방화동": "같은 이름"}


def test_the_public_place_names_what_it_took_from_the_other_record(forests):
    body = forests.get(f"/v1/public/places/{number(STANDARD, '흑석산')}").json()
    facts = {fact["label"]: fact["value"] for fact in body["facts"]}
    assert (body["phone_number"], body["homepage_url"], facts["함께 쓴 자료"]) == (
        "061-000-0000", "https://forest.example.test/", "산림청 휴양림·수목원 위치도")
    found = forests.get("/v1/public/search", params={"q": "가학산"}).json()["items"]
    assert [place["name"] for place in found] == ["흑석산자연휴양림"]
