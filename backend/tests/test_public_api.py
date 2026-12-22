"""공개 지도 API. 지도와 목록의 수가 같고, 내부 값이 나가지 않으며, 은퇴한 장소와 옛 번호를 열 수 있다."""

from __future__ import annotations

import asyncio
import gzip
import json
from collections import Counter
from datetime import timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app import public_api
from app.core.time_utils import now_utc
from app.main import create_app
from app.models import ForestCollectionState, SourceFeature
from app.services import public_catalog
from app.services.elevation import elevation_profile
from app.services.place_ids import MapPlace, assign_place_ids, forest_place_id, import_map_places
from app.services.source_geometry import encode_lines

FORESTS, SITES, CENTERS, COURSES = "krforest_recreation_forests", "krforest_arboretums", "knps_visitor_centers", "krmount_courses"
AREA = "126.9,37.5,127.2,37.8"


def feature(source: str, key: str, name: str, latitude: float, longitude: float, **values) -> SourceFeature:
    now = now_utc()
    return SourceFeature(**{
        "source": source, "source_entity_id": key, "name": name, "latitude": latitude, "longitude": longitude,
        "attributes_json": {}, "raw_item_json": {"secret": "원본"}, "raw_payload_hash": "0" * 32, "content_hash": "0" * 32, "revision": 1,
        "first_seen_at": now, "last_seen_at": now, "changed_at": now, **values})


def course(number: int, line: list[tuple[float, float]], *, subset="15098177", name=None, **attributes) -> SourceFeature:
    values = {"mountain_name": "북한산", "member": "100대명산/북한산/a.gpx", "length_meters": 5000.0 + number, "part_count": 1,
              "elevation_max": 736.4, "elevation_min": 100.0, "elevation_profile": [100, 736, 100], "ascent_meters": 640, "descent_meters": 640}
    return feature(COURSES, f"{subset}:{number}", name or f"북한산_{number:010d}", line[0][1], line[0][0], subset=subset,
                   geometry_wkb=encode_lines([line]), attributes_json={**values, **attributes})


ROWS = [
    lambda: feature(FORESTS, "1", "춘천숲자연휴양림", 37.60, 127.00, address="경기도 가평군 1", homepage_url="javascript:alert(1)", attributes_json={
        "entrance_fee": "일반1000원+청소년 600원", "accommodation_available": "Y", "capacity": "1200", "main_facilities": "숲속의집+야영장",
        "reference_date": "2026-11-10", "institution_name": "가평군"}),
    lambda: feature(SITES, "2", "국립춘천숲자연휴양림", 37.605, 127.00, attributes_json={"category": "휴양림"}),
    lambda: feature(SITES, "3", "먼숲자연휴양림", 37.70, 127.10, attributes_json={"category": "휴양림", "owner_type": "국립"}),
    lambda: feature(CENTERS, "4", "정릉탐방안내소", 37.6002, 127.0101, attributes_json={"facility_type": "탐방지원센터"}),
    lambda: feature("knps_restrooms", "5", "정릉화장실", 37.61, 127.02, attributes_json={"facility_type": "화장실"}),
    lambda: feature("krmount_points", "6", "내부 지점", 37.61, 127.02),
    lambda: course(12, [(127.01, 37.60), (127.02, 37.65), (127.0101, 37.6001)]),
    lambda: course(3, [(127.05, 37.62), (127.06, 37.66)]),
    lambda: course(1, [(127.15, 37.70), (127.16, 37.71)], subset="15108080", name="9900000001_DMZ펀치볼둘레길_01.먼멧재길",
                   mountain_name=None, member="9900000001_DMZ펀치볼둘레길/a.gpx"),
    lambda: course(9, [(127.15, 37.70), (127.16, 37.71)], subset="15108086", name="조각"),
]


@pytest.fixture
def client(test_settings):
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000)) as value:
        run(value, *[make() for make in ROWS])
        yield value


def run(client: TestClient, *rows: SourceFeature, action=None):
    async def wrapper():
        async with client.app.state.session_factory() as session:
            session.add_all(rows)
            session.add_all(ForestCollectionState(source=source, last_success_at=now_utc(), updated_at=now_utc())
                            for source in {row.source for row in rows})
            await session.flush()
            for source in {row.source for row in rows}:
                await assign_place_ids(session, source, now_utc())
            result = await action(session) if action else None
            await session.commit()
            return result
    return asyncio.run(wrapper())


def test_the_map_shows_exactly_what_the_list_counts(client):
    body = client.get("/v1/public/map", params={"bbox": AREA, "zoom": 9.7}).json()
    names = {item["name"]: item for item in body["items"]}
    # 두 자료에 함께 있는 휴양림은 하나만, 산길은 산마다 하나, 화장실과 내부 자료는 없다.
    assert set(names) == {"춘천숲자연휴양림", "먼숲자연휴양림", "정릉탐방안내소", "북한산", "DMZ펀치볼둘레길"}
    assert body["counts"] == Counter(item["kind"] for item in body["items"]) == {"forest": 2, "park": 1, "trail": 2}
    assert names["북한산"]["caption"] == "산길 2개, 5.0km~5.0km" and names["북한산"]["id"] == "북한산"
    grouped = Counter(item["cluster"] for item in body["items"] if item["cluster"] is not None)
    assert [cluster["count"] for cluster in body["clusters"]] == [grouped[index] for index in range(len(body["clusters"]))] != []
    far = client.get("/v1/public/map", params={"bbox": AREA, "zoom": 15}).json()
    assert far["clusters"] == [] and len(far["items"]) == 5
    only = client.get("/v1/public/map", params={"bbox": "120,30,140,45", "zoom": 6, "kinds": ["park", "restroom"]}).json()
    assert [item["name"] for item in only["items"]] == ["정릉탐방안내소"]
    assert "restroom" in client.get("/v1/public/map", params={"bbox": AREA, "zoom": 12, "kinds": "restroom"}).json()["counts"]


def test_crowded_maps_drop_grouped_items_but_keep_the_count(client, monkeypatch):
    monkeypatch.setattr(public_api, "MAX_ITEMS", 3)
    body = client.get("/v1/public/map", params={"bbox": AREA, "zoom": 9}).json()
    assert body["truncated"] and all(item["cluster"] is None for item in body["items"])
    assert sum(cluster["count"] for cluster in body["clusters"]) + len(body["items"]) == sum(body["counts"].values()) == 5


def test_clusters_do_not_depend_on_small_moves():
    places = [public_catalog.Place(str(i), "park", "", "", str(i), 127 + i * 0.011, 37 + (i % 7) * 0.013, "") for i in range(60)]
    sizes = [sorted(len(c.members) for c in public_catalog.clusters_of(places, zoom)) for zoom in (9.0, 9.3, 9.5)]
    assert sizes[0] == sizes[1] and sum(sizes[0]) <= 60
    members = [i for c in public_catalog.clusters_of(places, 8) for i in c.members]
    assert len(members) == len(set(members))


def test_mountains_keep_their_names_from_the_region_zoom():
    places = [public_catalog.Place(str(i), kind, "", "", str(i), 127 + i * 0.001, 37, "") for i, kind in enumerate(("trail", "forest", "park", "trail"))]
    nation, region = public_catalog.clusters_of(places, 8.9), public_catalog.clusters_of(places, public_catalog.TRAIL_MIN_ZOOM)
    assert [sorted(cluster.members) for cluster in nation] == [[0, 1, 2, 3]] and [sorted(cluster.members) for cluster in region] == [[1, 2]]


def test_place_detail_shows_only_public_values(client):
    response = client.get(f"/v1/public/places/{forest_place_id(FORESTS, '1')}")
    body = response.json()
    assert {fact["label"]: fact["value"] for fact in body["facts"]} == {
        "입장료": "일반 1,000원, 청소년 600원", "숙박": "가능, 하루 1,200명까지", "시설": "숲속의집, 야영장", "운영": "가평군"}
    assert body["homepage_url"] is None and body["source"]["reference_date"] == "2026-11-10"
    assert [near["name"] for near in body["nearby_trails"]] == ["북한산", "DMZ펀치볼둘레길"]
    assert "원본" not in response.text and "raw" not in response.text
    assert client.get(f"/v1/public/places/{forest_place_id(CENTERS, '4')}").json()["source"]["reference_date"] == "2014-12-19"
    assert client.get(f"/v1/public/places/{forest_place_id('krmount_points', '6')}").status_code == 404
    assert client.get(f"/v1/public/places/{uuid4()}").status_code == 404


def test_old_numbers_courses_and_retired_places_still_open(client):
    old = MapPlace(uuid4(), FORESTS, "?", "춘천숲자연휴양림", 37.60, 127.00, False)
    gone = MapPlace(uuid4(), FORESTS, "?", "사라진 휴양림", 36.0, 127.00, False)
    run(client, action=lambda session: import_map_places(session, [old, gone], now_utc()))
    assert client.get(f"/v1/public/places/{old.feature_id}").json()["name"] == "춘천숲자연휴양림"
    closed = client.get(f"/v1/public/places/{gone.feature_id}").json()
    assert (closed["name"], closed["latitude"], closed["nearby_trails"]) == ("사라진 휴양림", 36.0, []) and closed["retired_at"]
    linked = client.get(f"/v1/public/places/{forest_place_id(COURSES, '15098177:12')}").json()
    assert (linked["trail_id"], linked["kind"]) == ("북한산", "trail")


def test_trail_has_lines_profile_and_start(client):
    body = client.get("/v1/public/trails/북한산").json()
    third, twelfth = body["courses"]
    assert (third["label"], third["start_name"], third["is_loop"]) == ("3번 길", None, False)
    assert (twelfth["label"], twelfth["start_name"], twelfth["is_loop"], twelfth["highest_meters"]) == ("12번 길", "정릉탐방안내소", True, 736)
    assert twelfth["lines"] == [[[127.01, 37.6], [127.02, 37.65], [127.0101, 37.6001]]] and twelfth["profile"] == [100, 736, 100]
    assert [place["name"] for place in body["facilities"]] == ["정릉탐방안내소"]
    assert client.get("/v1/public/trails/DMZ펀치볼둘레길").json()["courses"][0]["label"] == "먼멧재길"
    assert client.get("/v1/public/trails/없는산").status_code == 404


def test_long_trails_are_simplified_until_they_fit(client, monkeypatch):
    monkeypatch.setattr(public_api, "MAX_TRAIL_BYTES", 10)
    assert len(client.get("/v1/public/trails/북한산").json()["courses"]) == 2


def test_search_ranks_names_before_addresses(client):
    names = lambda word: [item["name"] for item in client.get("/v1/public/search", params={"q": word}).json()["items"]]  # noqa: E731
    assert names("북한") == ["북한산"] and names("가평") == ["춘천숲자연휴양림"] and names("정릉") == ["정릉탐방안내소"]
    assert names("%%") == []


def test_unchanged_answers_are_not_sent_twice(client):
    path = "/v1/public/sources"
    first = client.get(path)
    assert first.headers["cache-control"].startswith("public") and first.headers["content-encoding"] == "gzip"
    again = client.get(path, headers={"If-None-Match": first.headers["etag"]})
    assert again.status_code == 304 and again.content == b""
    assert client.get(path, headers={"Accept-Encoding": "identity"}).json() == first.json()
    assert {item["title"] for item in first.json()["items"]} >= {"자연휴양림", "숲길 코스"}
    assert len(gzip.compress(json.dumps(first.json()).encode())) < 60_000


def test_a_new_collection_is_picked_up_and_a_failed_read_keeps_the_old_list(client, monkeypatch):
    names = lambda: {item["name"] for item in client.get("/v1/public/map", params={"bbox": AREA, "zoom": 15}).json()["items"]}  # noqa: E731
    assert "먼숲자연휴양림" in names()

    async def retire(session):
        await session.execute(update(SourceFeature).where(SourceFeature.name == "먼숲자연휴양림").values(retired_at=now_utc()))
        await session.execute(update(ForestCollectionState).values(last_success_at=now_utc() + timedelta(seconds=1)))
    run(client, action=retire)
    assert "먼숲자연휴양림" in names()  # 1분 안에는 다시 묻지 않는다.
    clock = public_catalog.monotonic()
    monkeypatch.setattr(public_catalog, "monotonic", lambda: clock + 61)
    with monkeypatch.context() as broken:
        async def fail(_session):
            raise OSError
        broken.setattr(public_catalog, "begin_snapshot", fail)
        assert "먼숲자연휴양림" in names()
    monkeypatch.setattr(public_catalog, "monotonic", lambda: clock + 122)
    assert "먼숲자연휴양림" not in names()


def test_no_list_or_too_many_requests_is_a_plain_answer(test_settings, monkeypatch):
    async def fail(_session):
        raise OSError("내부 주소")
    monkeypatch.setattr(public_catalog, "begin_snapshot", fail)
    with TestClient(create_app(test_settings)) as client:
        response = client.get("/v1/public/sources")
        assert (response.status_code, response.headers["retry-after"]) == (503, "10") and "내부" not in response.text
        monkeypatch.setattr(public_api, "MAX_RUNNING", 0)
        assert client.get("/v1/public/sources").status_code == 429


@pytest.mark.parametrize("query", ["map", "map?bbox=1,2,3&zoom=9", "map?bbox=nan,1,2,3&zoom=9", f"map?bbox={AREA}&zoom=99",
                                   f"map?bbox={AREA}&zoom=9&kinds=secret", "search?q=가", "search?q=%20%20가", "places/북한산"])
def test_bad_requests_are_refused(client, query):
    assert client.get(f"/v1/public/{query}").status_code == 422


def test_elevation_profile_ignores_gps_noise_and_gaps():
    climb = [(127.0, 37.0 + i * 0.0001, 100 + i + (3 if i % 2 else -3)) for i in range(400)]
    values = elevation_profile([climb[:200], climb[200:]])
    assert 370 <= values["ascent_meters"] <= 420 and values["descent_meters"] <= 10
    assert 8 < len(values["elevation_profile"]) <= 64
    assert elevation_profile([[(127.0, 37.0, None), (127.0, 37.1, None)]])["elevation_profile"] is None


@pytest.mark.parametrize(("value", "shown"), [
    ("https://www.foresttrip.go.kr/indvz/main.do?hmpgId=0192", True),
    ("http://forest700.or.kr:10462", True),
    (" https://숲.한국/길 ", True),
    ("http://https/forest700.or.kr:10462", False),
    ("https://a.kr:99999/", False),
    ("https://a.kr:port/", False),
    ("https://a.kr, https://b.kr", False),
    ("https://user@a.kr/", False),
    ("https://a.kr/<b>", False),
    ("https:///path", False),
    ("홈페이지없음", False),
    (None, False),
])
def test_only_usable_homepages_are_published(value, shown):
    assert public_api._homepage(value) == (value.strip() if shown else None)
