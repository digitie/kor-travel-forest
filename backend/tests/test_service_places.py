"""장소 번호와 PinVi용 조회: Map 번호 승계, 옛 번호와 은퇴한 장소 찾기, 범위·검색의 상한."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.time_utils import now_utc
from app.deploy.place_ids import read_places
from app.main import create_app
from app.models import PlaceId, SourceFeature
from app.services.place_ids import (
    DatasetNotCollectedError, ForestPlace, MapPlace, PlaceMoveError, assign_place_ids, forest_place_id, import_map_places, match_places,
    move_place_ids, rename_candidates)
from app.services.source_feature_types import Selection, SourceFeatureRecord
from app.services.source_features import DATASETS, replace_source_features
from app.services.source_geometry import encode_lines

TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"
HEADERS = {"X-Kor-Travel-Forest-Service-Token": TOKEN}
PATH = "/v1/service/exports/places"
PARKS, COURSES, AREAS = "knps_restrooms", "krmount_courses", "knps_protected_areas"


def feature(source: str, key: str, name: str, latitude: float | None, longitude: float | None, **values) -> SourceFeature:
    now = now_utc()
    return SourceFeature(**{
        "source": source, "source_entity_id": key, "name": name, "latitude": latitude, "longitude": longitude,
        "attributes_json": {}, "raw_item_json": {}, "raw_payload_hash": "0" * 32, "content_hash": "0" * 32, "revision": 1,
        "first_seen_at": now, "last_seen_at": now, "changed_at": now, **values})


def map_place(name: str, latitude: float | None, longitude: float | None, *, key="?", active=True, dataset=PARKS) -> MapPlace:
    return MapPlace(uuid4(), dataset, key, name, latitude, longitude, active)


@pytest.fixture
def client(test_settings):
    test_settings.forest_service_export_token = TOKEN
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000), headers=HEADERS) as value:
        yield value


def run(client: TestClient, action):
    async def wrapper():
        async with client.app.state.session_factory() as session:
            result = await action(session)
            await session.commit()
            return result
    return asyncio.run(wrapper())


def seed(client: TestClient, *rows: SourceFeature) -> None:
    async def action(session):
        session.add_all(rows)
        await session.flush()
        for source in {row.source for row in rows}:
            await assign_place_ids(session, source, now_utc())
    run(client, action)


def revisions(client) -> dict[str, int]:
    async def action(session):
        return dict((await session.execute(select(SourceFeature.source_entity_id, SourceFeature.revision))).all())
    return run(client, action)


def test_matching_prefers_the_source_number_then_the_name_nearby():
    candidates = [
        ForestPlace(1, "20102010001", "갑사화장실", 36.3659, 127.1862, True),
        ForestPlace(2, "100102010001", "입구화장실", 37.0, 128.0, True),
        ForestPlace(3, "100102010002", "입구화장실", 37.5, 128.5, True),
        ForestPlace(4, "100102010003", "쌍둥이", 35.0, 127.0, True),
        ForestPlace(5, "100102010004", "쌍둥이", 35.0001, 127.0, True),
        ForestPlace(6, "본부", "본부", None, None, True),
    ]
    places = [
        map_place("다른 이름", 36.3659, 127.1862, key="20102010001"),
        map_place("입구화장실", 37.5001, 128.5, key="1.00102E+11"),
        map_place("쌍둥이", 35.0, 127.0),
        map_place("본부", 36.0, 127.0),
        map_place("입구화장실", 36.0, 127.0),
        map_place("없는 곳", 36.0, 127.0),
        map_place("새 이름", 34.0, 126.5, key="20102010001"),
    ]
    assert [(match.feature_id, match.reason) for match in match_places(places, candidates)] == [
        (1, "source_id"), (3, "name"), (None, "ambiguous"), (6, "name"), (None, "not_found"), (None, "not_found"), (None, "moved")]


def test_map_numbers_are_inherited_once_and_old_numbers_still_resolve(client):
    seed(client, feature(PARKS, "1", "갑사화장실", 36.3659, 127.1862), feature(PARKS, "2", "신원사화장실", 36.3348, 127.1836))
    live, old, lost = map_place("갑사화장실", 36.3659, 127.1862), map_place("갑사화장실", 36.366, 127.1862, active=False), \
        map_place("사라진 곳", 36.0, 127.0)
    places = [old, lost, live]
    before = revisions(client)
    counts, unmatched = run(client, lambda session: import_map_places(session, places, now_utc()))
    assert counts == {PARKS: {"name": 2, "not_found": 1, "inherited": 1}}
    assert [row["feature_id"] for row in unmatched] == [str(lost.feature_id)]
    # 번호가 달라진 항목만 다시 읽게 한다.
    changed = revisions(client)
    assert changed == {**before, "1": before["1"] + 1, lost.source_entity_id: 1}
    again, _ = run(client, lambda session: import_map_places(session, places, now_utc()))
    assert revisions(client) == changed
    # 두 번째에는 남겨 둔 항목이 원천 식별자로 이어진다.
    assert again == {PARKS: {"name": 2, "source_id": 1, "already_linked": 3, "inherited": 0}}
    # 이을 곳이 없는 장소도 번호, 이름, 위치가 남는다. 목록에는 나오지 않는다.
    kept = client.get(f"{PATH}/{lost.feature_id}").json()
    assert (kept["place_id"], kept["name"], kept["latitude"]) == (str(lost.feature_id), "사라진 곳", 36.0) and kept["retired_at"]
    assert client.get(PATH, params={"bbox": "126.9,35.9,127.1,36.1"}).json()["items"] == []

    made = forest_place_id(PARKS, "1")
    for asked in (live.feature_id, old.feature_id, made):
        body = client.get(f"{PATH}/{asked}").json()
        assert body["place_id"] == str(live.feature_id) and body["name"] == "갑사화장실"
        assert set(body["aliases"]) == {str(old.feature_id), str(made)}
    assert client.get(f"{PATH}/{forest_place_id(PARKS, '2')}").json()["aliases"] == []
    # 다음 수집은 대표 번호를 되돌리지 않는다.
    assert run(client, lambda session: assign_place_ids(session, PARKS, now_utc())) == 0


SEGMENTED = {
    "knps_trails": {"국립공원관리번호": "7"},
    "krforest_mountain_trails": {"source_id": "7", "MNTN_NM": "가야산", "PMNTN_NM": "옛 구간"},
}


@pytest.mark.parametrize("dataset", [*SEGMENTED, COURSES])
def test_inheriting_again_with_unmatched_places_changes_nothing(client, dataset):
    """구간을 이은 자료에 짝이 없는 장소가 남아 있어도 다시 실행할 수 있다. 남긴 행에는 구간 정보가 없다."""
    seed(client, feature(dataset, "course", "옛 구간", 36.0, 127.0, raw_item_json={"segments": [SEGMENTED.get(dataset, {})]}))
    merged = map_place("가야산 옛 구간" if dataset == "krforest_mountain_trails" else "옛 구간", 36.0, 127.0, key="7", dataset=dataset)
    lost = [map_place(f"없어진 길 {index}", 34.0 + index, 126.5, key=f"gone-{index}", dataset=dataset) for index in range(2)]
    counts, first = run(client, lambda session: import_map_places(session, [merged, *lost], now_utc()))
    assert counts[dataset]["not_found"] == 2 and {row["feature_id"] for row in first} == {str(place.feature_id) for place in lost}

    async def stored(session):
        return [[tuple(row) for row in (await session.execute(select(*table.__table__.columns).order_by(table.__table__.c[key]))).all()]
                for table, key in ((SourceFeature, "id"), (PlaceId, "place_id"))]

    before = run(client, stored)
    again, unmatched = run(client, lambda session: import_map_places(session, [merged, *lost], now_utc() + timedelta(days=1)))
    assert run(client, stored) == before
    assert (again[dataset]["already_linked"], again[dataset]["inherited"], unmatched) == (3, 0, [])


@pytest.mark.parametrize(("dataset", "subset"), [("krforest_mountain_trails", None), (COURSES, "15098177")])
def test_an_unmatched_place_comes_back_with_its_number(client, dataset, subset):
    """원천에 같은 식별자가 다시 나타나면 남겨 둔 행을 되살린다. 자료가 나뉜 데이터셋도 같다."""
    def record(key, latitude):
        return SourceFeatureRecord(key, f"길 {key}", {"segments": []}, "0" * 32, latitude=latitude, longitude=127.0,
                                   geometry_wkb=encode_lines([[(127.0, latitude), (127.0, latitude + 0.01)]]))

    def collect(*records):
        return run(client, lambda session: replace_source_features(
            session, DATASETS[dataset], Selection(records, len(records)), now_utc(), max_absent_ratio=0.1, subset=subset))

    stays, back = record(f"{subset}:a", 36.0), record(f"{subset}:b", 37.0)
    collect(stays)
    lost = map_place(back.name, 37.0, 127.0, key=back.source_entity_id, dataset=dataset)
    run(client, lambda session: import_map_places(session, [lost], now_utc()))
    kept = client.get(f"{PATH}/{lost.feature_id}").json()
    assert kept["retired_at"] and kept["attributes"] == {}
    assert collect(stays)["changed"] == 0
    result = collect(stays, back)
    assert (result["added"], result["changed"], result["retired"]) == (0, 1, 0)
    shown = client.get(f"{PATH}/{lost.feature_id}").json()
    assert (shown["place_id"], shown["retired_at"], shown["subset"]) == (str(lost.feature_id), None, subset)
    assert collect(stays, back)["changed"] == 0


def test_numbers_are_not_imported_before_the_dataset_is_collected(client):
    with pytest.raises(DatasetNotCollectedError):
        run(client, lambda session: import_map_places(session, [map_place("갑사화장실", 36.3659, 127.1862)], now_utc()))


def test_a_retired_place_keeps_its_name_and_position(client):
    seed(client, feature(PARKS, "1", "갑사화장실", 36.3659, 127.1862))
    place_id = str(forest_place_id(PARKS, "1"))
    gone = now_utc() - timedelta(days=1)
    run(client, lambda session: session.execute(update(SourceFeature).values(retired_at=gone)))
    body = client.get(f"{PATH}/{place_id}").json()
    assert (body["name"], body["latitude"]) == ("갑사화장실", 36.3659) and body["retired_at"]
    unknown = str(uuid4())
    items = client.get(f"{PATH}/batch", params={"id": [unknown, place_id, unknown]}).json()["items"]
    assert [(item["requested_id"], bool(item["place"])) for item in items] == [(unknown, False), (place_id, True)]
    assert client.get(PATH, params={"bbox": "127,36,128,37"}).json() == {"items": [], "truncated": False}
    assert client.get(f"{PATH}/search", params={"q": "갑사"}).json()["items"] == []
    assert client.get(f"{PATH}/{unknown}").status_code == 404


def test_bounds_and_search_filter_sort_and_report_truncation(client):
    line = encode_lines([[(127.1, 36.1), (127.2, 36.2)]])
    seed(client,
         feature(PARKS, "1", "설악 화장실", 36.10, 127.10), feature(PARKS, "2", "큰설악 화장실", 36.11, 127.10),
         feature(PARKS, "3", "좌표 없는 설악", None, None), feature(PARKS, "4", "먼 곳", 38.0, 128.0),
         feature(COURSES, "15098177:1", "코스 1", 36.10, 127.10, subset="15098177", geometry_wkb=line,
                 attributes_json={"mountain_name": "설악산"}))
    inside = {"min_lon": 127, "min_lat": 36, "max_lon": 127.5, "max_lat": 36.5}
    names = lambda response: [item["name"] for item in response.json()["items"]]  # noqa: E731
    assert names(client.get(PATH, params=inside)) == ["설악 화장실", "큰설악 화장실", "코스 1"]
    assert names(client.get(PATH, params={**inside, "dataset": COURSES})) == ["코스 1"]
    cut = client.get(PATH, params={**inside, "limit": 2})
    assert names(cut) == ["설악 화장실", "큰설악 화장실"] and cut.json()["truncated"]
    assert names(client.get(f"{PATH}/search", params={"q": "설악"})) == ["설악 화장실", "큰설악 화장실", "좌표 없는 설악", "코스 1"]
    assert names(client.get(f"{PATH}/search", params={"q": "%설악"})) == []

    course = client.get(PATH, params={**inside, "dataset": COURSES}).json()["items"][0]
    assert course["kind"] == "route" and course["has_geometry"] and "geometry" not in course
    shape = client.get(f"{PATH}/{course['place_id']}", params={"geometry": True}).json()["geometry"]
    assert shape == {"type": "LineString", "coordinates": [[127.1, 36.1], [127.2, 36.2]]}
    assert client.get(f"{PATH}/{course['place_id']}").json()["geometry"] is None


@pytest.mark.parametrize("query", [
    "", "?min_lon=127&min_lat=36&max_lon=128", "?min_lon=nan&min_lat=36&max_lon=128&max_lat=37", "?min_lon=128&min_lat=36&max_lon=127&max_lat=37",
    "/containing?lat=36", "/containing?latitude=36", "/containing?lat=10&lon=127", "?bbox=1,2,3", "?bbox=a,b,c,d", "?bbox=128,36,127,37", "?bbox=0,0,1,1", "?bbox=nan,36,128,37",
    "?bbox=127,36,128,37&dataset=unknown", "?bbox=127,36,128,37&limit=501", "/search?q=가", "/search?q=%20%20가",
    "/batch", "/not-a-uuid", "/containing", "/containing?latitude=10&longitude=127", "/containing?latitude=nan&longitude=127", "/batch?" + "&".join(["id=6f0c3d0e-5b0f-5c53-9f55-1a7f2a1d7c11"] * 101)])
def test_bad_requests_are_refused(client, query):
    assert client.get(PATH + query).status_code == 422


def test_export_and_places_only_hold_one_primary_number(client):
    seed(client, feature(PARKS, "1", "갑사화장실", 36.3659, 127.1862))

    async def add_second(session):
        row = await session.scalar(select(SourceFeature.id))
        session.add(PlaceId(place_id=uuid4(), source_feature_id=row, origin="map", is_primary=True, created_at=now_utc()))
        await session.flush()
    with pytest.raises(Exception, match="(?i)unique"):
        run(client, add_second)


def test_import_file_is_checked_before_anything_is_written(tmp_path):
    row = {"feature_id": str(uuid4()), "dataset": PARKS, "source_entity_id": "1", "name": "가", "latitude": None,
           "longitude": None, "active": True}
    path = tmp_path / "map.jsonl"
    path.write_text(json.dumps(row), encoding="utf-8")
    assert read_places(path)[0].feature_id == UUID(row["feature_id"])
    for bad in ([row, row], [{**row, "dataset": "knps_trails_unknown"}]):
        path.write_text("\n".join(map(json.dumps, bad)), encoding="utf-8")
        with pytest.raises(SystemExit):
            read_places(path)


def box(west: float, south: float, east: float, north: float) -> bytes:
    import shapely

    return shapely.to_wkb(shapely.box(west, south, east, north), byte_order=1, output_dimension=2)


def test_areas_covering_a_point_come_smallest_first_and_follow_changes(client):
    seed(client,
         feature(AREAS, "park", "큰 국립공원", 36.5, 127.5, geometry_wkb=box(127, 36, 128, 37),
                 attributes_json={"area_kind": "national_park", "category_code": "01020101"}),
         feature(AREAS, "wet", "작은 습지", 36.15, 127.15, geometry_wkb=box(127.1, 36.1, 127.2, 36.2),
                 attributes_json={"area_kind": "protected_area", "category_code": "01020400"}),
         feature(AREAS, "gone", "없어진 곳", 36.5, 127.5, geometry_wkb=box(127, 36, 128, 37), retired_at=now_utc()))

    def names(latitude, longitude):
        response = client.get(f"{PATH}/containing", params={"lat": latitude, "lon": longitude})
        assert response.status_code == 200 and response.json()["truncated"] is False
        return [item["name"] for item in response.json()["items"]]
    assert names(36.15, 127.15) == ["작은 습지", "큰 국립공원"]
    assert names(36.2, 127.2) == ["작은 습지", "큰 국립공원"]  # 경계선 위
    assert names(36.5, 127.5) == ["큰 국립공원"] and names(35.0, 127.5) == []
    # 항목이 바뀌면 색인을 다시 만든다.
    run(client, lambda session: session.execute(update(SourceFeature).where(SourceFeature.source_entity_id == "wet").values(
        retired_at=now_utc(), changed_at=now_utc())))
    assert names(36.15, 127.15) == ["큰 국립공원"]


def test_numbers_of_a_renamed_place_move_to_the_new_one(client):
    long_ago, today = now_utc() - timedelta(days=60), now_utc()
    seed(client, feature(PARKS, "옛이름", "옛이름", 36.0, 127.0, first_seen_at=long_ago, retired_at=today),
         feature(PARKS, "새이름", "새이름", 36.0005, 127.0, first_seen_at=today),
         feature(PARKS, "원래 있던 곳", "원래 있던 곳", 36.0005, 127.0, first_seen_at=long_ago))
    old, new, other = (forest_place_id(PARKS, key) for key in ("옛이름", "새이름", "원래 있던 곳"))
    found = run(client, rename_candidates)
    assert [(item.old_id, item.new_id, item.distance_meters) for item in found] == [(old, new, 56)]
    for wrong in ((new, old), (other, new), (old, uuid4())):
        with pytest.raises(PlaceMoveError):
            run(client, lambda session, pair=wrong: move_place_ids(session, *pair))
    assert run(client, lambda session: move_place_ids(session, old, new)) == 1
    body = client.get(f"{PATH}/{old}").json()
    assert (body["place_id"], body["name"], body["retired_at"], body["aliases"]) == (str(new), "새이름", None, [str(old)])
    assert run(client, rename_candidates) == [] and run(client, lambda session: move_place_ids(session, old, new)) == 0
    # 은퇴한 옛 항목에는 번호를 다시 붙이지 않는다. 원천에 되살아나면 자기 번호를 도로 가져온다.
    assert run(client, lambda session: assign_place_ids(session, PARKS, today)) == 0
    assert client.get(f"{PATH}/{old}").json()["name"] == "새이름"

    async def revive(session):
        await session.execute(update(SourceFeature).where(SourceFeature.name == "옛이름").values(retired_at=None))
        return await assign_place_ids(session, PARKS, today)
    before = revisions(client)
    assert run(client, revive) == 0
    # 번호와 거기 붙은 명단, 사진을 돌려준 쪽도 달라졌다.
    assert revisions(client) == {**before, "옛이름": before["옛이름"] + 1, "새이름": before["새이름"] + 1}
    assert run(client, revive) == 0 and revisions(client)["새이름"] == before["새이름"] + 1
    assert client.get(f"{PATH}/{old}").json()["name"] == "옛이름" and client.get(f"{PATH}/{new}").json()["aliases"] == []


def test_place_numbers_never_change():
    """이미 알린 번호다. 이 값이 달라지면 저장된 여행이 다른 곳을 가리키거나 아무 곳도 가리키지 못한다. 시험을 고치지 말고 코드를 되돌린다."""
    assert {key: str(forest_place_id(*key)) for key in PUBLISHED_NUMBERS} == PUBLISHED_NUMBERS


PUBLISHED_NUMBERS = {
    ("krforest_recreation_forests", "가평설악자연휴양림::경기도"): "c849ac4f-48be-5fd2-a503-970da400cb3a",
    ("krforest_welfare", "국립산림치유원"): "b4c7c13f-9976-50dd-aa47-301c7b282b87",
    ("krmount_courses", "15098177:100대명산/북한산/북한산_0000000012.gpx#1"): "a473b924-e303-5d19-9a56-9b8af7476c90",
}


def test_old_and_new_position_names_give_the_same_answer_but_do_not_mix(client):
    box = {"min_lon": 126, "min_lat": 35, "max_lon": 129, "max_lat": 38}
    assert client.get(PATH, params=box).json() == client.get(PATH, params={"bbox": "126,35,129,38"}).json()
    point, old = {"lat": 36.2, "lon": 127.2}, {"latitude": 36.2, "longitude": 127.2}
    assert client.get(f"{PATH}/containing", params=point).json() == client.get(f"{PATH}/containing", params=old).json()
    for url, mixed in ((PATH, {**box, "bbox": "126,35,129,38"}), (f"{PATH}/containing", {**point, **old}),
                       (f"{PATH}/containing", {"lat": 36.2, "longitude": 127.2})):
        response = client.get(url, params=mixed)
        assert (response.status_code, response.json()["code"]) == (400, "HTTP_ERROR")
