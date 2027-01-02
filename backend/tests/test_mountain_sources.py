"""숲길 코스와 숲길 지점 수집: Map과 같은 식별자, 대표 코스 유지, 자료별 교체, 504 뒤 이어받기, 내보내기.

`fixtures/mountain_sources.json`의 `map`은 kor-travel-map `d2e269f3e`의 변환 코드가 같은 GPX와 같은 행에서 만든 값이다. 이 값이
달라지면 Map의 `feature_id`가 바뀐다. GPX는 실제 공개 파일의 앞부분 점만 남긴 것이고, `시험/`은 만든 경계 사례다.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import zipfile
from dataclasses import replace
from pathlib import Path

import httpx
from conftest import ADMIN_HEADERS
import pytest
from fastapi.testclient import TestClient
from kortravelcommon.feature.ids import make_feature_id
from krmount.records import parse_page
from sqlalchemy import func, select

from app.db.session import create_engine_and_session_factory, init_database
from app.main import create_app
from app.models import CollectionRun, ForestCollectionState, SourceFeature, SourceFetchPage
from app.services import trail_points
from app.services.collection_failures import IncompleteSourceCollectionError
from app.services.mountain_courses import COURSE_SUBSETS, select_courses
from app.services.source_feature_identity import make_payload_hash
from app.services.source_feature_types import Fetched, SelectContext
from app.services.source_features import MOUNTAIN_COURSES, TRAIL_POINTS, SourceFeatureCollectionService
from app.services.source_geometry import encode_lines, length_meters, to_geojson
from app.services.trail_points import fetch_points, select_points

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "mountain_sources.json").read_text(encoding="utf-8"))
FILES, ROWS = FIXTURE["courses"]["files"], FIXTURE["points"]["rows"]
TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"
HEADERS = {"X-Kor-Travel-Forest-Service-Token": TOKEN}
KEY = "test-service-key"


def archive(files: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as output:
        for member, text in files.items():
            output.writestr(member, text)
    return buffer.getvalue()


def payload(rows: list[dict], page: int = 1, total: int | None = None) -> bytes:
    return json.dumps({"response": {"header": {"resultCode": "0"}, "body": {
        "pageNo": page, "totalCount": len(rows) if total is None else total, "items": {"item": rows}}}}).encode()


def assert_same_as_map(spec, records, expected_rows):
    records = {row.source_entity_id: row for row in records}
    assert records.keys() == {row["key"] for row in expected_rows}
    for expected in expected_rows:
        record = records[expected["key"]]
        assert (record.name, record.longitude, record.latitude) == (expected["name"], expected["lon"], expected["lat"])
        assert record.raw_payload_hash == expected["hash"]
        key = "|".join((spec.provider, spec.key, spec.entity_type, record.source_entity_id, record.raw_payload_hash))
        assert "sr_" + hashlib.sha1(key.encode()).hexdigest()[:20] == expected["srk"]
        assert make_feature_id(bjd_code=None, kind=spec.kind, category=spec.category, source_type=f"{spec.provider}:{spec.key}",
                               source_natural_key=record.source_entity_id) == expected["feature_id"]


@pytest.mark.parametrize("subset", FILES)
def test_course_identity_matches_map(subset):
    selection = select_courses(archive(FILES[subset]), SelectContext(subset))
    expected = FIXTURE["courses"]["map"][subset]
    assert_same_as_map(MOUNTAIN_COURSES, selection.records, expected)
    by_key = {row["key"]: row for row in expected}
    for record in selection.records:
        assert record.raw == by_key[record.source_entity_id]["raw"]
        assert record.attributes["length_meters"] == pytest.approx(by_key[record.source_entity_id]["dist"], rel=0.01, abs=0.2)


@pytest.mark.parametrize("subset", ROWS)
def test_point_identity_matches_map(subset):
    records, _total = parse_page(payload(ROWS[subset]), 1)
    assert_same_as_map(TRAIL_POINTS, select_points(records, SelectContext(subset)).records, FIXTURE["points"]["map"][subset])


def test_dataset_constants_match_map():
    assert [(spec.key, spec.provider, spec.entity_type, spec.kind, spec.category) for spec in (MOUNTAIN_COURSES, TRAIL_POINTS)] == [
        ("krmount_courses", "python-krmount-api", "mount_course", "route", "01080500"),
        ("krmount_points", "python-krmount-api", "trail_poi", "place", "01000000")]
    assert set(TRAIL_POINTS.subsets) == {"15097947", "15098010"}
    assert set(COURSE_SUBSETS) == {"15098177", "15098179", "15098180", "15098181", "15108080", "15108086"}


def test_broken_segments_stay_apart():
    """끊어진 구간을 잇지 않고, 한 점뿐인 코스와 나라 밖 코스는 이유를 세고 뺀다."""
    selection = select_courses(archive(FILES["15098181"]), SelectContext("15098181"))
    assert selection.excluded == {"too_few_points": 1, "outside_korea": 1} and selection.received == 4
    mixed = next(row for row in selection.records if row.name == "구간섞임")
    lines = [[(128.1, 37.1), (128.2, 37.2)], [(128.4, 37.4), (128.5, 37.5)]]
    assert to_geojson(mixed.geometry_wkb) == {"type": "MultiLineString", "coordinates": lines}
    assert mixed.attributes["length_meters"] == round(length_meters(lines[:1]) + length_meters(lines[1:]), 1)
    assert to_geojson(encode_lines(lines[:1])) == {"type": "LineString", "coordinates": lines[0]}


def test_courses_without_a_mountain_are_counted_and_dated():
    member = next(iter(FILES["15098177"]))
    files = {**FILES["15098177"], f"100대명산/덧붙임/더깊은곳/{member.rsplit('/', 1)[1]}": FILES["15098177"][member]}
    selection = select_courses(archive(files), SelectContext("15098177"))
    assert selection.cleared == {"no_mountain_name": 1} and len(selection.records) == selection.received
    assert {row.attributes["reference_date"] for row in selection.records} == {"2022-01-12"}


def test_representative_course_survives_reordering():
    files = FILES["15098177"]

    def chosen(members, previous=frozenset()):
        rows = select_courses(archive({member: files[member] for member in members}), SelectContext("15098177", previous)).records
        return {row.attributes["mountain_name"]: row.source_entity_id for row in rows if row.attributes["is_representative"]}

    first = chosen(files)
    assert first.keys() == {"가리산", "금정산"} and chosen(reversed(files)) == first
    other = next(f"15098177:{member}#1" for member in files if "가리산" in member and f"15098177:{member}#1" != first["가리산"])
    kept = chosen(files, frozenset({other}))
    assert kept == {**first, "가리산": other}
    # 직전 대표가 사라지면 남은 코스에서 다시 고른다.
    assert chosen([member for member in files if member not in other], frozenset({other})) == first
    assert not any(row.attributes["is_representative"]
                   for row in select_courses(archive(FILES["15098179"]), SelectContext("15098179")).records)


def test_point_exclusions_and_volatile_timestamp():
    base = ROWS["15097947"][0]
    rows = [base, {**base, "crtrDt": "2027-01-01 00:00:00"}, {**ROWS["15097947"][1], "lat": None},
            {**ROWS["15097947"][2], "placeNm": None, "frtrlNm": None}]
    selection = select_points(parse_page(payload(rows), 1)[0], SelectContext("15097947"))
    assert selection.excluded == {"missing_name": 1, "missing_coordinates": 1, "outside_korea": 0, "duplicate_key": 1}
    assert "crtrDt" in selection.records[0].raw["record"] and "crtrDt" not in selection.records[0].stable_raw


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


def courses(settings, files=FILES):
    async def fetch(context):
        content = files[context.subset]
        if isinstance(content, Exception):
            raise content
        return Fetched(archive(content))
    subsets = {subset: COURSE_SUBSETS[subset] for subset in FILES}
    return SourceFeatureCollectionService(settings, replace(MOUNTAIN_COURSES, fetch=fetch, subsets=subsets))


def test_one_failed_file_changes_nothing(test_settings, run_db):
    async def body(session):
        first = await courses(test_settings).collect(session)
        assert (first["stored"], first["added"]) == (8, 8) and first["subsets"]["15098181"]["excluded"]["outside_korea"] == 1
        state = await session.scalar(select(ForestCollectionState))
        success = state.last_success_at
        representatives = select(SourceFeature.source_entity_id).where(
            SourceFeature.attributes_json["is_representative"].as_boolean().is_(True))
        before = set((await session.scalars(representatives)).all())

        without_one = {**FILES, "15098177": dict(list(FILES["15098177"].items())[1:]), "15098179": httpx.ConnectError("https://x/?k=secret")}
        with pytest.raises(IncompleteSourceCollectionError, match="15098179"):
            await courses(test_settings, without_one).collect(session)
        rows = (await session.scalars(select(SourceFeature).where(SourceFeature.retired_at.is_(None)))).all()
        assert {subset: sum(row.subset == subset for row in rows) for subset in FILES} == {
            "15098177": 4, "15098179": 2, "15098181": 2}
        run = (await session.scalars(select(CollectionRun).order_by(CollectionRun.id.desc()))).first()
        assert run.status == "failed" and "secret" not in run.error_message
        await session.refresh(state)
        assert state.last_success_at == success and "15098179" in state.last_error

        again = await courses(test_settings, dict(reversed(FILES.items()))).collect(session)
        assert (again["added"], again["changed"], again["retired"]) == (0, 0, 0)
        assert len(set((await session.scalars(representatives)).all())) == len(before) == 2
    run_db(body)


class Provider(httpx.AsyncBaseTransport):
    """페이지 응답을 흉내 낸다. `broken`에 든 페이지는 정해진 횟수만큼 504를 낸다."""

    def __init__(self, rows, broken=None, short=None):
        self.rows, self.broken, self.short, self.calls = rows, dict(broken or {}), dict(short or {}), []

    async def handle_async_request(self, request):
        page, size = int(request.url.params["pageNo"]), int(request.url.params["numOfRows"])
        self.calls.append(page)
        if self.broken.get(page, 0) > 0:
            self.broken[page] -= 1
            return httpx.Response(504, text=f"key={KEY}")
        rows = self.rows[(page - 1) * size:page * size]
        if self.short.get(page, 0) > 0:
            self.short[page] -= 1
            rows = rows[:1]
        return httpx.Response(200, content=payload(rows, page, len(self.rows)))


def points(settings, provider, waits=None):
    async def sleep(seconds):
        if waits is not None:
            waits.append(seconds)
    settings.data_go_kr_service_key = KEY
    dataset = replace(TRAIL_POINTS, subsets={"15098010": "오감만족 숲길"}, fetch=lambda context: fetch_points(context, transport=provider))
    return SourceFeatureCollectionService(settings, dataset, sleep=sleep)


def many(count):
    return [{**ROWS["15098010"][0], "poiId": f"{index:010d}"} for index in range(count)]


def test_gateway_timeout_resumes_from_the_failed_page(test_settings, run_db, monkeypatch, caplog):
    monkeypatch.setattr(trail_points, "PAGE_SIZE", 10)
    caplog.set_level("INFO")

    async def body(session):
        waits = []
        # 3페이지가 계속 504면 실패로 끝나고, 받은 두 페이지는 남는다.
        down = Provider(many(35), {3: 99})
        with pytest.raises(trail_points.TrailPointPageError, match="15098010 3페이지: HTTP 504"):
            await points(test_settings, down, waits).collect(session)
        assert down.calls == [1, 2, *[3] * trail_points.PAGE_RETRY_POLICY.max_attempts]
        assert len(waits) == trail_points.PAGE_RETRY_POLICY.max_attempts - 1 and waits[-1] > waits[0]
        assert await session.scalar(select(func.count()).select_from(SourceFetchPage)) == 2
        assert await session.scalar(select(func.count()).select_from(SourceFeature)) == 0

        # 다음 실행은 실패한 페이지부터 받는다. 잠깐의 504는 그 자리에서 넘긴다.
        up = Provider(many(35), {4: 1})
        result = await points(test_settings, up).collect(session)
        assert up.calls == [3, 4, 4] and (result["received"], result["stored"]) == (35, 35)
        assert await session.scalar(select(func.count()).select_from(SourceFetchPage)) == 0
        run = (await session.scalars(select(CollectionRun).order_by(CollectionRun.id))).first()
        assert run.status == "failed" and KEY not in run.error_message
        # 다 받은 뒤의 다음 실행은 처음부터 새로 받는다.
        fresh = Provider(many(35))
        assert (await points(test_settings, fresh).collect(session))["changed"] == 0 and fresh.calls == [1, 2, 3, 4]
    run_db(body)
    assert "page=3 result=504 attempt=6" in caplog.text and KEY not in caplog.text


def test_short_page_is_asked_again_and_never_stored(test_settings, run_db, monkeypatch):
    """원천이 100행을 물어도 한 행만 줄 때가 있다. 그 쪽만 다시 부르고, 끝내 안 오면 앞의 자료를 그대로 둔다."""
    monkeypatch.setattr(trail_points, "PAGE_SIZE", 10)

    async def body(session):
        flaky = Provider(many(35), short={1: 1, 4: 2})
        assert (await points(test_settings, flaky).collect(session))["stored"] == 35
        assert flaky.calls == [1, 1, 2, 3, 4, 4, 4]
        with pytest.raises(trail_points.TrailPointPageError, match="2페이지: 10행이어야 하는 쪽이 1행만"):
            await points(test_settings, Provider(many(20), short={2: 99})).collect(session)
        assert await session.scalar(select(func.count()).select_from(SourceFetchPage)) == 1
        assert await session.scalar(select(func.count()).select_from(SourceFeature).where(SourceFeature.retired_at.is_(None))) == 35
    run_db(body)


def test_changed_total_discards_saved_pages(test_settings, run_db, monkeypatch):
    monkeypatch.setattr(trail_points, "PAGE_SIZE", 10)

    async def body(session):
        with pytest.raises(trail_points.TrailPointPageError):
            await points(test_settings, Provider(many(25), {2: 99})).collect(session)
        # 이어받는 사이 전체 건수가 바뀌면 두 시점의 페이지를 섞지 않고 처음부터 다시 받는다.
        changed = Provider(many(45))
        assert (await points(test_settings, changed).collect(session))["stored"] == 45
        assert changed.calls == [2, 1, 2, 3, 4, 5]
    run_db(body)


def test_rejected_request_is_not_retried(test_settings, run_db):
    class Denied(httpx.AsyncBaseTransport):
        calls = 0

        async def handle_async_request(self, request):
            self.calls += 1
            return httpx.Response(403)

    async def body(session):
        denied = Denied()
        with pytest.raises(trail_points.TrailPointPageError, match="HTTP 403"):
            await points(test_settings, denied).collect(session)
        assert denied.calls == 1
    run_db(body)


def test_export_and_admin_geometry(test_settings):
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50123)) as client:
        async def collect():
            async with client.app.state.session_factory() as session:
                await courses(test_settings).collect(session)
        asyncio.run(collect())
        export = client.get("/v1/service/exports/source-features/krmount_courses", headers=HEADERS).json()
        assert export["dataset"]["subsets"] == COURSE_SUBSETS and len(export["items"]) == 8
        mixed = next(item for item in export["items"] if item["name"] == "구간섞임")
        assert mixed["subset"] == "15098181" and mixed["geometry"]["type"] == "MultiLineString"
        for item in export["items"]:
            lines = item["geometry"]["coordinates"]
            lines = [lines] if item["geometry"]["type"] == "LineString" else lines
            # 받는 쪽이 도형을 되만들면 원본의 도형 해시가 그대로 나와야 한다.
            assert make_payload_hash(encode_lines(lines).hex().upper()) == item["raw"]["geometry_hash"]

        path = "/v1/forest/source-features/krmount_courses"
        listed = client.get(path, headers=ADMIN_HEADERS, params={"subset": "15098177"}).json()
        assert listed["total"] == 4 and listed["subsets"]["15098177"] == "100대 명산"
        assert "geometry" not in listed["items"][0]
        assert client.get(path, headers=ADMIN_HEADERS, params={"q": "가리산/"}).json()["total"] == 2
        feature = listed["items"][0]["id"]
        assert client.get(f"{path}/{feature}/geometry", headers=ADMIN_HEADERS).json()["type"] == "LineString"
        assert client.get(f"/v1/forest/source-features/krmount_points/{feature}/geometry", headers=ADMIN_HEADERS).status_code == 404
