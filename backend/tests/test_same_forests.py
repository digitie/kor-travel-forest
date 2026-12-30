"""같은 휴양림: PinVi용 조회와 공개 지도가 대표 하나만 내고, 숨긴 번호도 모두 열린다."""

from __future__ import annotations

import logging
from types import SimpleNamespace
from uuid import UUID

from conftest import MAP_HEADERS
import pytest
from sqlalchemy import update

from app.core.time_utils import now_utc
from app.models import SourceFeature
from app.services.place_extras import apply_file
from app.services.place_ids import forest_place_id
from app.services import same_forests
from app.services.same_forests import SITES, STANDARD, repeated_forests, repeated_standard
from test_place_extras import LISTS, write
from test_place_extras import client as places_client  # noqa: F401 - fixture
from app.service_exports import SERVICE_TOKEN_HEADER
from test_service_places import PATH, feature, run, seed

BBOX = {"bbox": "126,36,128,38"}
RESORT = {"category": "휴양림"}


@pytest.fixture
def client(places_client):
    def credentials(request):
        if request.url.path.startswith("/v1/public/"):
            request.headers.pop(SERVICE_TOKEN_HEADER, None)
            request.headers.update(MAP_HEADERS)

    places_client.event_hooks["request"].append(credentials)
    return places_client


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


def standard(key: str, name: str, latitude: float, day: str, area: float | None = 1000.0, page: str | None = "https://book.example.test/7", **values):
    return feature(STANDARD, key, name, latitude, 127.0, homepage_url=page,
                   attributes_json={"reference_date": day, "area_as_published": area}, **values)


@pytest.fixture
def chain(client):
    """위치도의 것은 옛 기록과 이어지고, 옛 기록은 새 기록과 이어진다."""
    seed(client, standard("새것", "가온산 자연휴양림", 37.0, "2026-11-01", phone_number="041-000-0001"),
         standard("옛것", "가온산자연휴양림(나루)", 37.004, "2026-06-30", phone_number="041-000-0002"),
         feature(SITES, "위치도", "옛가온자연휴양림", 37.0043, 127.0, address="나루군 가온길 9", attributes_json=RESORT))
    return client


def test_records_of_one_forest_meet_in_the_newest(chain):
    shown, old, site = number(STANDARD, "새것"), number(STANDARD, "옛것"), number(SITES, "위치도")
    listed = chain.get(PATH, params=BBOX).json()["items"]
    assert [row["place_id"] for row in listed] == [str(shown)]
    # 소비자는 이 번호들로 저장된 장소와 대표를 잇는다.
    assert listed[0]["map_place_ids"] == [str(old), str(site)]
    assert [(row["place_id"], row["reference_date"]) for row in listed[0]["attributes"]["also_listed"]][0] == (str(old), "2026-06-30")
    for word in ("가온산", "나루", "옛가온", "나루군"):
        assert [row["place_id"] for row in chain.get(f"{PATH}/search", params={"q": word}).json()["items"]] == [str(shown)]
        assert [row["id"] for row in chain.get("/v1/public/search", params={"q": word}).json()["items"]] == [str(shown)]
    # 표준데이터만 물어도 한 번이다.
    assert len(names(chain.get(PATH, params={**BBOX, "dataset": STANDARD}))) == 1
    for key, name in ((old, "가온산자연휴양림(나루)"), (site, "옛가온자연휴양림")):
        place = chain.get(f"{PATH}/{key}").json()
        assert (place["place_id"], place["name"], place["attributes"]["duplicate_of"]["place_id"]) == (str(key), name, str(shown))


def test_lists_that_name_any_hidden_record_show_the_newest(chain, tmp_path):
    run(chain, lambda session: apply_file(session, write(tmp_path, number(SITES, "위치도"), twins=[UUID(int=7)])))
    row, = chain.get(PATH, params={**BBOX, "listed": True}).json()["items"]
    assert (row["place_id"], len(row["lists"])) == (str(number(STANDARD, "새것")), 2)


def test_an_old_record_that_left_the_source_still_leads_to_the_newest(chain, tmp_path):
    """원천이 옛 기록을 지워도 그 번호로 저장한 여행, 옛 번호의 명단, 옛 기록으로만 이어지던 위치도의 것이 대표를 떠나지 않는다."""
    shown, old, site = number(STANDARD, "새것"), number(STANDARD, "옛것"), number(SITES, "위치도")
    run(chain, lambda session: apply_file(session, write(tmp_path, old, twins=[])))

    def leave(session):
        return session.execute(update(SourceFeature).where(SourceFeature.source_entity_id == "옛것").values(retired_at=now_utc()))

    assert len(chain.get(PATH, params=BBOX).json()["items"]) == 1
    run(chain, leave)
    for params in (BBOX, {**BBOX, "listed": True}):
        row, = chain.get(PATH, params=params).json()["items"]
        assert (row["place_id"], len(row["lists"]), row["map_place_ids"]) == (str(shown), 2, [str(old), str(site)])
        assert [bool(other["retired_at"]) for other in row["attributes"]["also_listed"]] == [True, False]
    item, = chain.get(f"{PATH}/lists/{LISTS['2025-2026']}").json()["items"]
    assert item["place"]["place_id"] == str(shown)
    place = chain.get(f"{PATH}/{old}").json()
    assert place["retired_at"] and place["attributes"]["duplicate_of"]["place_id"] == str(shown)
    found = chain.get("/v1/public/search", params={"q": "가온"}).json()["items"]
    assert [row["id"] for row in found] == [str(shown)]


def test_records_come_back_when_the_newest_leaves(chain):
    run(chain, lambda session: session.execute(update(SourceFeature).where(SourceFeature.source_entity_id == "새것").values(retired_at=now_utc())))
    row, = chain.get(PATH, params=BBOX).json()["items"]
    assert (row["place_id"], row["map_place_ids"]) == (
        str(number(STANDARD, "옛것")), [str(number(STANDARD, "새것")), str(number(SITES, "위치도"))])


@pytest.mark.parametrize("left, stays", (("가", "나"), ("나", "가")))
def test_a_renamed_record_with_the_same_date_leads_to_the_one_that_stays(client, left, stays):
    """이름만 바뀌어 다시 등록되면 기준일이 같다. 식별자 순서와 상관없이 원천에 남은 쪽으로 잇는다."""
    seed(client, standard(left, "가온산자연휴양림(나루)", 37.001, "2026-11-01", retired_at=now_utc()),
         standard(stays, "가온산자연휴양림", 37.0, "2026-11-01"))
    row, = client.get(PATH, params=BBOX).json()["items"]
    assert (row["place_id"], row["map_place_ids"]) == (str(number(STANDARD, stays)), [str(number(STANDARD, left))])


def test_values_of_a_record_that_left_the_source_are_not_borrowed(client):
    seed(client, standard("새것", "가온산자연휴양림", 37.0, "2026-11-01"),
         standard("옛것", "가온산자연휴양림(나루)", 37.001, "2026-06-30", phone_number="041-000-0002", retired_at=now_utc()))
    shown = number(STANDARD, "새것")
    assert client.get(f"{PATH}/{shown}").json()["phone_number"] is None
    assert client.get(f"/v1/public/places/{shown}").json()["phone_number"] is None


def test_values_from_the_same_dataset_do_not_add_a_source(client):
    seed(client, standard("새것", "가온산자연휴양림", 37.0, "2026-11-01", page=None, phone_number="041-000-0001"),
         standard("옛것", "가온산자연휴양림(나루)", 37.001, "2026-06-30", phone_number="041-000-0001"))
    place = client.get(f"{PATH}/{number(STANDARD, '새것')}").json()
    assert (place["homepage_url"], place["attribution"].count("전국휴양림표준데이터")) == ("https://book.example.test/7", 1)
    body = client.get(f"/v1/public/places/{number(STANDARD, '새것')}").json()
    assert body["homepage_url"] == "https://book.example.test/7" and "함께 쓴 자료" not in {fact["label"] for fact in body["facts"]}


@pytest.mark.parametrize("other", [
    standard("다른 곳", "국립가온산자연휴양림", 37.08, "2026-06-30", 9000.0, None, phone_number="041-000-0009"),  # 이름만 같다
    standard("다른 곳", "가온산가족마을", 37.0, "2026-06-30", 250.0),  # 같은 자리, 같은 예약 페이지, 다른 면적
    standard("다른 곳", "가온산자연휴양림", 37.02, "2026-06-30"),  # 1km 밖
    standard("다른 곳", "마루산자연휴양림", 37.0, "2026-06-30"),  # 이름이 다르다
    standard("다른 곳", "가온산자연휴양림", 37.0, "2026-06-30", None),  # 면적을 모른다
    standard("다른 곳", "가온산자연휴양림", 37.0, "2026-06-30", page="https://book.example.test/8"),
    standard("다른 곳", "가온산자연휴양림", 37.0, "2026-06-30", page=None),
    standard("다른 곳", "자연휴양림", 37.0, "2026-06-30"),
], ids=["이름만", "면적", "거리", "이름", "면적 없음", "예약 페이지", "견줄 값 없음", "이름 핵심 없음"])
def test_places_that_only_look_alike_stay_apart(other):
    assert repeated_standard([standard("하나", "가온산자연휴양림", 37.0, "2026-11-01"), other]) == {}


def test_one_pair_can_be_taken_out(monkeypatch):
    def row(key: str, day: str) -> SimpleNamespace:
        return SimpleNamespace(source=STANDARD, source_entity_id=key, place_id=number(STANDARD, key), name=f"{key[0]}산자연휴양림", latitude=37.0,
                               longitude=127.0, phone_number="1", homepage_url=None, retired_at=None, attributes_json={"reference_date": day, "area_as_published": 1.0})

    rows = [row("가1", "2026-01-01"), row("가2", "2026-02-01"), row("나1", "2026-01-01"), row("나2", "2026-02-01")]
    assert repeated_standard(rows) == {"가1": "가2", "나1": "나2"}
    monkeypatch.setattr(same_forests, "KEEP_APART", frozenset({frozenset(str(number(STANDARD, key)) for key in ("가1", "가2"))}))
    assert repeated_standard(rows) == {"나1": "나2"}


def test_newly_matched_places_are_logged(client, caplog, monkeypatch):
    monkeypatch.setattr(same_forests, "_logged", None)  # 막 뜬 프로세스

    def messages() -> list[str]:
        return [record.getMessage() for record in caplog.records if record.name == same_forests.__name__]

    def line(old: str, new: str) -> str:
        return f"{number(STANDARD, old)}→{number(STANDARD, new)}"

    seed(client, standard("새것", "가온산자연휴양림", 37.0, "2026-11-01"), standard("옛것", "가온산자연휴양림(나루)", 37.001, "2026-06-30"))
    with caplog.at_level(logging.WARNING, logger=same_forests.__name__):
        client.get(PATH, params=BBOX)
        client.get("/v1/public/search", params={"q": "가온"})
        message, = messages()  # 공개 지도가 같은 것을 읽어도 한 번이다.
        assert "1곳" in message and line("옛것", "새것") in message and "가온" not in message
        caplog.clear()
        seed(client, standard("새 둘", "마루산자연휴양림", 36.5, "2026-11-01"), standard("옛 둘", "마루산자연휴양림(나루)", 36.501, "2026-06-30"))
        client.get(PATH, params=BBOX)
        client.get(PATH, params=BBOX)
    message, = messages()
    assert "새로 합친 휴양림 1곳" in message and line("옛 둘", "새 둘") in message


def test_both_answers_fill_from_the_same_record(client):
    # 위치도의 항목이 먼저 저장됐어도 표준데이터의 옛 기록 값이 앞선다.
    seed(client, feature(SITES, "위치도", "가온산자연휴양림", 37.001, 127.0, phone_number="041-000-0009", attributes_json=RESORT))
    seed(client, standard("옛것", "가온산자연휴양림(나루)", 37.001, "2026-06-30", phone_number="041-000-0002"),
         standard("새것", "가온산자연휴양림", 37.0, "2026-11-01"))
    shown = number(STANDARD, "새것")
    assert client.get(f"{PATH}/{shown}").json()["phone_number"] == "041-000-0002"
    assert client.get(f"/v1/public/places/{shown}").json()["phone_number"] == "041-000-0002"
