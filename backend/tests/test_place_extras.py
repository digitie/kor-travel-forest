"""장소에 덧붙이는 명단, 사진, 같은 곳의 Map 번호: 파일의 모양, 넣기, 내보내기, 관리 조회."""

from __future__ import annotations

import json
from collections import Counter
from uuid import UUID, uuid4, uuid5

from conftest import ADMIN_HEADERS
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from app.core.time_utils import now_utc
from app.main import create_app
from app.models import PlaceId, PlaceList, PlaceListItem, PlaceMapTwin, PlacePhoto, SourceFeature
from app.services.place_extras import PlaceExtrasError, apply_file, photo_attribution, read_file
from app.services.place_ids import forest_place_id, move_place_ids
from test_service_places import HEADERS, PARKS, PATH, TOKEN, feature, run, seed

BBOX = "124,33,131,39"
LISTS = {year: UUID(int=int(year[:4])) for year in ("2023-2024", "2025-2026")}


@pytest.fixture
def client(test_settings):
    test_settings.forest_service_export_token = TOKEN
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000), headers=HEADERS) as value:
        yield value


@pytest.fixture
def place(client) -> UUID:
    seed(client, feature(PARKS, "1", "국립수목원", 37.75, 127.16, address="경기도 포천시"), feature(PARKS, "2", "다른 수목원", 37.7, 127.1))
    return forest_place_id(PARKS, "1")


def write(tmp_path, place: UUID, *, twins=(), places=None, photos=1):
    """`places`는 `[번호, 이름, 순서]`다. 항목 번호는 명단마다 다르게 만든다."""
    path = tmp_path / "extras.json"
    path.write_text(json.dumps({
        "lists": [{"key": f"korean-tourism-100:{year}", "title": f"{year} 한국관광 100선", "provider": "korea-tourism-organization",
                   "source_name": "한국관광공사", "source_url": "https://example.test/", "id": str(LISTS[year]), "item_summary": f"{year} 공식 선정지",
                   "places": [[*row, str(uuid5(LISTS[year], row[0]))] for row in places or [[str(place), "명단의 이름", 7]]]}
                  for year in LISTS],
        "photos": [{"place_id": str(place), "url": f"https://example.test/{number}.jpg", "title": "숲", "photographer": "한국관광공사 김지호",
                    "month": "201211", "location": "경상남도 남해"} for number in range(photos)],
        "map_twins": {str(place): [str(twin) for twin in twins]} if twins else {}}), encoding="utf-8")
    return path


def test_the_repository_file_is_complete():
    """2026-12-23 운영 Map에서 옮긴 명단 9개 46항목 36곳, 사진 33장."""
    rows = read_file()
    assert (len(rows[PlaceList]), len(rows[PlaceListItem]), len(rows[PlacePhoto])) == (9, 46, 33)
    assert len({row["place_id"] for row in rows[PlaceListItem]}) == 36
    # Map과 같은 번호와 순서. Map에서 지운 뒤에는 다시 얻을 수 없다.
    assert len({row["list_id"] for row in rows[PlaceList]}) == 9 and len({row["item_id"] for row in rows[PlaceListItem]}) == 46
    assert all(row["item_summary"] for row in rows[PlaceList])
    orders = [(row["list_key"], row["position"]) for row in rows[PlaceListItem]]
    assert orders == sorted(orders) and min(position for _key, position in orders) >= 1
    assert ("arboretum-garden-stamp-tour:2026", 5, "국립수목원", UUID("53f50aca-8edb-486a-a231-6f5f07eb5075")) in {
        (row["list_key"], row["position"], row["name"], row["item_id"]) for row in rows[PlaceListItem]}
    assert {row["provider"] for row in rows[PlaceList]} == {
        "korea-arboreta-and-gardens-institute", "korea-heritage-agency", "korea-tourism-organization"}
    assert all(row["url"].startswith("https://") for row in rows[PlacePhoto])
    pairs = Counter((row["map_place_id"], row["place_id"]) for row in rows[PlaceMapTwin])
    assert pairs and max(pairs.values()) == 1
    # Map에 남는 장소가 숲·산 장소와 섞이지 않았다.
    assert not {twin for twin, _place in pairs} & {row["place_id"] for table in rows for row in rows[table] if "place_id" in row}


def test_lists_photos_and_twins_come_with_the_place(client, place, tmp_path):
    twins = sorted((uuid4(), uuid4()))
    before = client.get(f"{PATH}/{place}").json()
    assert (before["lists"], before["photos"], before["map_place_ids"]) == ([], [], [])
    for _ in range(2):  # 다시 넣어도 같다.
        run(client, lambda session: apply_file(session, write(tmp_path, place, twins=twins, photos=2)))
    want = {"lists": [{"key": f"korean-tourism-100:{year}", "title": f"{year} 한국관광 100선", "provider": "korea-tourism-organization",
                       "source_name": "한국관광공사", "source_url": "https://example.test/"}
                      for year in ("2023-2024", "2025-2026")], "map_place_ids": [str(twin) for twin in twins]}
    inside = {row["name"]: row for row in client.get(PATH, params={"bbox": BBOX}).json()["items"]}
    answers = [client.get(f"{PATH}/{place}").json(), client.get(f"{PATH}/batch", params={"id": str(place)}).json()["items"][0]["place"],
               client.get(f"{PATH}/search", params={"q": "국립수목원"}).json()["items"][0], inside["국립수목원"]]
    for answer in answers:
        assert {key: answer[key] for key in want} == want
        assert [photo["url"] for photo in answer["photos"]] == ["https://example.test/0.jpg", "https://example.test/1.jpg"]
        assert (answer["photos"][0]["attribution"], answer["photos"][0]["license"]) == ("한국관광공사 (김지호)", "공공누리 제1유형")
    assert inside["다른 수목원"]["lists"] == []
    listed = client.get(PATH, params={"bbox": BBOX, "listed": True}).json()["items"]
    assert [row["name"] for row in listed] == ["국립수목원"]
    # 달라진 장소만 revision과 changed_at이 오른다. 같은 파일을 다시 넣으면 그대로다.
    assert answers[0]["revision"] == before["revision"] + 1 and answers[0]["changed_at"] > before["changed_at"]
    assert inside["다른 수목원"]["revision"] == before["revision"]
    # 파일에서 뺀 것은 DB에서도 빠진다.
    run(client, lambda session: apply_file(session, write(tmp_path, place, photos=0)))
    after = client.get(f"{PATH}/{place}").json()
    assert (after["photos"], after["map_place_ids"], len(after["lists"])) == ([], [], 2)
    assert after["revision"] == before["revision"] + 2


def test_extras_follow_a_number_that_moved_to_the_renamed_place(client, place, tmp_path):
    run(client, lambda session: apply_file(session, write(tmp_path, place)))
    seed(client, feature(PARKS, "9", "국립수목원 새 이름", 37.75, 127.16))

    async def rename(session):
        old = await session.scalar(select(SourceFeature).where(SourceFeature.source_entity_id == "1"))
        old.retired_at = now_utc()
        await session.flush()
        await move_place_ids(session, place, forest_place_id(PARKS, "9"))
    run(client, rename)
    assert run(client, lambda session: apply_file(session, write(tmp_path, place)))["retired_places"] == []
    answer = client.get(f"{PATH}/{place}").json()
    assert (answer["name"], len(answer["lists"]), len(answer["photos"])) == ("국립수목원 새 이름", 2, 1)
    assert answer["revision"] == 2


def test_extras_of_a_retired_place_are_reported(client, place, tmp_path):
    async def retire(session):
        (await session.scalar(select(SourceFeature).where(SourceFeature.source_entity_id == "1"))).retired_at = now_utc()
    run(client, retire)
    result = run(client, lambda session: apply_file(session, write(tmp_path, place)))
    assert (result["retired_places"], result["changed_places"], result["place_photos"]) == ([str(place)], 1, 1)


def test_an_unknown_place_changes_nothing(client, place, tmp_path):
    run(client, lambda session: apply_file(session, write(tmp_path, place)))
    for path in (write(tmp_path, place, places=[[str(uuid4()), "없는 곳", 1]]), write(tmp_path, place, twins=[place])):
        with pytest.raises(PlaceExtrasError):
            run(client, lambda session, path=path: apply_file(session, path))

    async def count(session):
        return [await session.scalar(select(func.count()).select_from(table)) for table in (PlaceListItem, PlacePhoto, PlaceId)]
    assert run(client, count) == [2, 1, 2]


def test_one_list_comes_in_its_own_order_with_retired_places(client, place, tmp_path):
    path, other = f"{PATH}/lists/{LISTS['2025-2026']}", forest_place_id(PARKS, "2")
    # 명단을 넣기 전에는 "그런 명단이 없다"가 아니라 "아직 모른다"다.
    early = client.get(path)
    assert (early.status_code, early.json()["code"], "retry-after" in early.headers) == (503, "PLACE_LISTS_NOT_LOADED", True)
    places = [[str(place), "둘째", 40], [str(other), "첫째", 3]]
    run(client, lambda session: apply_file(session, write(tmp_path, place, places=places)))

    async def retire(session):
        (await session.scalar(select(SourceFeature).where(SourceFeature.source_entity_id == "1"))).retired_at = now_utc()
    run(client, retire)
    answer = client.get(path).json()
    assert {key: answer[key] for key in ("list_id", "key", "title", "item_summary")} == {
        "list_id": str(LISTS["2025-2026"]), "key": "korean-tourism-100:2025-2026", "title": "2025-2026 한국관광 100선",
        "item_summary": "2025-2026 공식 선정지"}
    assert [(row["position"], row["name"], row["place"]["name"], row["place"]["retired_at"] is None) for row in answer["items"]] == [
        (3, "첫째", "다른 수목원", True), (40, "둘째", "국립수목원", False)]
    assert answer["items"][1]["item_id"] == str(uuid5(LISTS["2025-2026"], str(place)))
    only_in_detail = {"aliases", "geometry", "supplements", "supplements_total", "supplements_truncated"}
    detail = client.get(f"{PATH}/{other}").json()
    assert answer["items"][0]["place"] == {key: value for key, value in detail.items() if key not in only_in_detail}
    # 토큰이 틀렸거나 조회가 꺼진 404의 `code`는 없는 경로와 같다. 소비자는 이것으로 둘을 가른다.
    unknown = client.get(f"{PATH}/lists/{uuid4()}")
    assert (unknown.status_code, unknown.json()["code"]) == (404, "PLACE_LIST_NOT_FOUND")
    refused = client.get(path, headers={next(iter(HEADERS)): "wrong"})
    assert refused.status_code == 404 and refused.json()["code"] == "ROUTE_NOT_FOUND"


def test_lists_filled_before_their_numbers_existed_are_not_ready(client, place, tmp_path):
    """`0004`를 올리고 명단을 다시 넣기 전이다."""
    run(client, lambda session: apply_file(session, write(tmp_path, place)))

    async def forget(session):
        await session.execute(update(PlaceList).values(list_id=None))
    run(client, forget)
    assert client.get(f"{PATH}/lists/{LISTS['2025-2026']}").status_code == 503


def test_admin_reads_the_lists(client, place, tmp_path):
    assert client.get("/v1/forest/place-lists", headers=ADMIN_HEADERS).json() == {"lists": []}
    run(client, lambda session: apply_file(session, write(tmp_path, place)))
    lists = client.get("/v1/forest/place-lists", headers=ADMIN_HEADERS).json()["lists"]
    assert [row["title"] for row in lists] == ["2023-2024 한국관광 100선", "2025-2026 한국관광 100선"]
    assert lists[0]["items"] == [{"place_id": str(place), "name": "명단의 이름", "place_name": "국립수목원", "dataset_title": "국립공원 화장실",
                                  "address": "경기도 포천시", "retired": False}]


@pytest.mark.parametrize("value, text", [(None, "한국관광공사"), ("김영호", "한국관광공사 (김영호)"), ("한국관광공사", "한국관광공사")])
def test_photo_attribution(value, text):
    assert photo_attribution(value) == text
