"""장소에 덧붙이는 명단, 사진, 같은 곳의 Map 번호: 파일의 모양, 넣기, 내보내기, 관리 조회."""

from __future__ import annotations

import json
from collections import Counter
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.core.time_utils import now_utc
from app.main import create_app
from app.models import PlaceId, PlaceList, PlaceListItem, PlaceMapTwin, PlacePhoto, SourceFeature
from app.services.place_extras import PlaceExtrasError, apply_file, photo_attribution, read_file
from app.services.place_ids import forest_place_id, move_place_ids
from test_service_places import HEADERS, PARKS, PATH, TOKEN, feature, run, seed

BBOX = "124,33,131,39"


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
    path = tmp_path / "extras.json"
    path.write_text(json.dumps({
        "lists": [{"key": f"korean-tourism-100:{year}", "title": f"{year} 한국관광 100선", "provider": "korea-tourism-organization",
                   "source_name": "한국관광공사", "source_url": "https://example.test/", "places": places or [[str(place), "명단의 이름"]]}
                  for year in ("2023-2024", "2025-2026")],
        "photos": [{"place_id": str(place), "url": f"https://example.test/{number}.jpg", "title": "숲", "photographer": "한국관광공사 김지호",
                    "month": "201211", "location": "경상남도 남해"} for number in range(photos)],
        "map_twins": {str(place): [str(twin) for twin in twins]} if twins else {}}), encoding="utf-8")
    return path


def test_the_repository_file_is_complete():
    """2026-12-23 운영 Map에서 옮긴 명단 9개 46항목 36곳, 사진 33장."""
    rows = read_file()
    assert (len(rows[PlaceList]), len(rows[PlaceListItem]), len(rows[PlacePhoto])) == (9, 46, 33)
    assert len({row["place_id"] for row in rows[PlaceListItem]}) == 36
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
    for path in (write(tmp_path, place, places=[[str(uuid4()), "없는 곳"]]), write(tmp_path, place, twins=[place])):
        with pytest.raises(PlaceExtrasError):
            run(client, lambda session, path=path: apply_file(session, path))

    async def count(session):
        return [await session.scalar(select(func.count()).select_from(table)) for table in (PlaceListItem, PlacePhoto, PlaceId)]
    assert run(client, count) == [2, 1, 2]


def test_admin_reads_the_lists(client, place, tmp_path):
    assert client.get("/v1/forest/place-lists").json() == {"lists": []}
    run(client, lambda session: apply_file(session, write(tmp_path, place)))
    lists = client.get("/v1/forest/place-lists").json()["lists"]
    assert [row["title"] for row in lists] == ["2023-2024 한국관광 100선", "2025-2026 한국관광 100선"]
    assert lists[0]["items"] == [{"place_id": str(place), "name": "명단의 이름", "place_name": "국립수목원", "dataset_title": "국립공원 화장실",
                                  "address": "경기도 포천시", "retired": False}]


@pytest.mark.parametrize("value, text", [(None, "한국관광공사"), ("김영호", "한국관광공사 (김영호)"), ("한국관광공사", "한국관광공사")])
def test_photo_attribution(value, text):
    assert photo_attribution(value) == text
