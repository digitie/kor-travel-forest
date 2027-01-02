"""산림청 등산로와 둘레길, 산사태 예보: 잇기, 겹침, 고르기, 받기, 저장과 조회, Map 번호 잇기.

`fixtures/forest_trails.json`은 2026-12-22에 받은 공개 파일의 일부 행이다. 둘레길과 비교할 선은 점을 솎았다. 예보는 Map이 저장해 둔 원천 행이다.
"""

from __future__ import annotations

import asyncio
import io
import json
import zipfile
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
from conftest import ADMIN_HEADERS
import pytest
import shapefile
import shapely
from fastapi.testclient import TestClient
from krforest.catalog import file_dataset
from krforest.models import ForestSpatialFeature
from krforest.parser import parse_landslide_forecast_issue
from krforest.spatial import SPATIAL_FEATURE_SCHEMAS, forest_spatial_features
from shapely.geometry import shape
from sqlalchemy import func, select

from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.main import create_app
from app.models import CollectionRun, PlaceId, SourceFeature
from app.service_exports import SERVICE_TOKEN_HEADER, reference_stale_after
from app.services import forest_trails
from app.services.collection_failures import MissingServiceKeyError, SourceFileError, failure_code, rerun_delay
from app.services.forest_trails import ReferenceLine, TrailFile, select_dulle_trails, select_mountain_trails, to_segments
from app.services.landslide_forecasts import (
    KEPT_FOR, ForecastRows, check_readable, fetch_landslide_forecasts, select_landslide_forecasts)
from app.services.place_ids import MapPlace, import_map_places
from app.services.provider_status import provider_status
from app.services.source_feature_types import FetchContext, Fetched
from app.services.source_features import ADDED_DATASETS, DATASETS, SourceFeatureCollectionService

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "forest_trails.json").read_text(encoding="utf-8"))
SELECT = {"mountain_trails": select_mountain_trails, "dulle_trails": select_dulle_trails}
TOKEN = "forest-test-token-Zq7Lw2Xc9Rb4Tn6Vm1"


def trail_file(key: str, *, compared: bool = True, backwards: bool = False) -> TrailFile:
    items = [ForestSpatialFeature.model_validate(row) for row in FIXTURE[key]]
    references = [ReferenceLine(row["dataset"], row["source_entity_id"], row["name"], shapely.to_wkb(shape(row["geometry"])))
                  for row in FIXTURE["references"]]
    return TrailFile(tuple(to_segments(items[::-1] if backwards else items)), tuple(references) if compared else ())


def forecasts(*changes: dict, since: str = "2026-07-01") -> ForecastRows:
    rows = [{**FIXTURE["landslide_forecasts"][0], **change} for change in changes] or FIXTURE["landslide_forecasts"]
    return ForecastRows(tuple(parse_landslide_forecast_issue(row) for row in rows), datetime.fromisoformat(since).replace(tzinfo=UTC))


@pytest.mark.parametrize("key", SELECT)
def test_received_segments_are_all_accounted_for_whatever_the_order(key):
    first, second = SELECT[key](trail_file(key)), SELECT[key](trail_file(key, backwards=True))
    assert first.received == len(FIXTURE[key]) == len(first.records) + sum(first.excluded.values())
    assert [(row.source_entity_id, row.name, row.raw_payload_hash, row.geometry_wkb) for row in first.records] == [
        (row.source_entity_id, row.name, row.raw_payload_hash, row.geometry_wkb) for row in second.records]
    json.dumps([(row.raw, row.attributes) for row in first.records], allow_nan=False)


def test_mountain_segments_become_the_course_that_map_already_has():
    # 식별자와 이름은 Map 운영의 코스와 같아야 번호를 이어받는다.
    courses = {row.source_entity_id: row for row in select_mountain_trails(trail_file("mountain_trails")).records}
    course = courses["course::287101501::교동면읍내리-교동면고구리구간::54810"]
    assert (course.name, course.region_name) == ("화개산 교동면읍내리-교동면고구리구간", "인천광역시")
    facts = course.attributes
    assert (facts["mountain_name"], facts["segment_count"], facts["reference_date"]) == ("화개산", 8, "2016-12-31")
    assert facts["length_meters"] >= facts["main_length_meters"] > 0
    assert facts["difficulty"] == "easy" and sum(facts["difficulty_meters"].values()) > 0
    line = shapely.from_wkb(course.geometry_wkb)
    assert shapely.get_coordinates(line)[0].tolist() == [course.longitude, course.latitude]


def test_time_is_left_empty_when_one_segment_has_none():
    file = trail_file("mountain_trails")
    first = file.segments[0]
    changed = replace(file, segments=(replace(first, raw={**first.raw, "PMNTN_UPPL": None}), *file.segments[1:]))
    course = next(row for row in select_mountain_trails(changed).records if row.attributes["segment_count"] == 8)
    assert course.attributes["ascent_minutes"] is None and course.attributes["descent_minutes"] is not None


def test_a_line_that_another_source_already_has_points_to_it():
    course = next(row for row in select_mountain_trails(trail_file("mountain_trails")).records if row.name.startswith("곰배령"))
    assert course.attributes["duplicate_of"]["source_entity_id"] == "course::401::곰배골입구~곰배령~강선리"
    alone = select_mountain_trails(trail_file("mountain_trails", compared=False)).records
    assert [row.attributes["duplicate_of"] for row in alone] == [None, None]


def test_dulle_sections_get_a_readable_name_and_the_same_line_is_kept_once():
    selection = select_dulle_trails(trail_file("dulle_trails"))
    assert [row.name for row in selection.records] == ["지리산 둘레길 5"] and selection.excluded["duplicate_line"] == 1
    assert selection.records[0].attributes["duplicate_of"]["dataset"] == "krmount_courses"


def test_mostly_unnamed_mountain_file_stops_the_collection():
    file = trail_file("mountain_trails")
    unnamed = tuple(replace(row, source_id=f"x{index}", raw={**row.raw, "MNTN_CODE": None}) for index, row in enumerate(file.segments * 2))
    with pytest.raises(SourceFileError):
        select_mountain_trails(replace(file, segments=file.segments + unnamed))


def test_reading_a_few_mountains_at_a_time_gives_the_same_segments(monkeypatch):
    def shape_zip(code: str) -> bytes:
        shp, shx, dbf = io.BytesIO(), io.BytesIO(), io.BytesIO()
        with shapefile.Writer(shp=shp, shx=shx, dbf=dbf, shapeType=shapefile.POLYLINE, encoding="utf-8") as writer:
            row = FIXTURE["mountain_trails"][0]["raw"]
            for name in row:
                writer.field(name, "C", 80)
            writer.line([[(127.0, 37.0), (127.01, 37.01)]])
            writer.record(*[str(code if name == "MNTN_CODE" else value or "") for name, value in row.items()])
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            for suffix, data in (("shp", shp), ("shx", shx), ("dbf", dbf)):
                archive.writestr(f"PMNTN_{code}.{suffix}", data.getvalue())
            archive.writestr(f"PMNTN_{code}.cpg", "UTF-8")
        return buffer.getvalue()

    outer = io.BytesIO()
    with zipfile.ZipFile(outer, "w") as archive:
        for code in ("1", "2", "3"):
            archive.writestr(f"mountain/{code}.zip", shape_zip(code))
            archive.writestr(f"mountain/{code}_gpx.zip", b"not read")
    monkeypatch.setattr(forest_trails, "MOUNTAINS_PER_READ", 2)
    whole = to_segments(forest_spatial_features(
        outer.getvalue(), file_dataset("PBD0000041"), schema=SPATIAL_FEATURE_SCHEMAS["PBD0000041"]))
    assert forest_trails._read_mountain_trails(outer.getvalue(), "raise") == whole and len(whole) == 3
    with pytest.raises(SourceFileError):
        forest_trails._read_mountain_trails(b"no zip", "raise")


@pytest.mark.parametrize("released, since, kept", [
    ("2026-12-13 22:14:00", "2026-12-13T13:14:00", True),
    ("2026-12-13 22:14:00", "2026-12-13T13:14:01", False),
    # 해제 시각이 없으면 발령한 때부터 센다.
    (None, "2026-12-13T08:41:00", True),
    (None, "2026-12-13T08:41:01", False),
    # 발령한 지 오래됐어도 아직 끝나지 않았으면 남긴다.
    ("2027-01-31 00:00:00", "2027-01-20T00:00:00", True),
])
def test_forecast_is_kept_for_seven_days_after_it_ends(released, since, kept):
    selection = select_landslide_forecasts(forecasts({"lastFrcstRmvDt": released}, since=since))
    assert KEPT_FOR == timedelta(days=7)
    assert (len(selection.records), selection.excluded["ended_long_ago"]) == ((1, 0) if kept else (0, 1))


def test_a_forecast_time_of_24_is_midnight_of_the_next_day():
    """Python 3.14부터 읽는 표기다. 3.12에서는 읽지 못한 예보로 셌다."""
    attributes = select_landslide_forecasts(forecasts(
        {"frstFrcstIssuDt": "2026-08-01 24:00", "lastFrcstRmvDt": "2026-08-02 24:00:00"})).records[0].attributes
    assert attributes["issued_at"] == "2026-08-02T00:00:00+09:00"
    assert (attributes["ends_at"], attributes["is_end_assumed"]) == ("2026-08-03T00:00:00+09:00", False)


def test_the_end_of_a_forecast_is_never_guessed_silently():
    selection = select_landslide_forecasts(forecasts())
    assert selection.excluded["ended_long_ago"] == 1
    first = selection.records[0]
    # Map과 같은 식별자다.
    assert first.source_entity_id == "1::경상북도 울릉군::2026-12-13T17:41:00+09:00"
    assert (first.name, first.region_name, first.latitude) == ("경상북도 울릉군 산사태 주의보", "경상북도", None)
    assert first.attributes["ends_at"] == "2026-12-13T22:14:00+09:00" and not first.attributes["is_end_assumed"]
    ongoing = select_landslide_forecasts(forecasts({"lastFrcstRmvDt": None})).records[0].attributes
    assert ongoing["ends_at"] == "2026-12-15T17:41:00+09:00" and ongoing["is_end_assumed"]


def test_repeated_forecast_keeps_the_released_row():
    rows = ({"lastFrcstRmvDt": None}, {}, {"ocrnFrcstIssuInsttNm": " "}, {"frstFrcstIssuDt": None})
    for order in (rows, rows[::-1]):
        selection = select_landslide_forecasts(forecasts(*order))
        assert [row.attributes["is_end_assumed"] for row in selection.records] == [False]
        assert {key: count for key, count in selection.excluded.items() if count} == {"duplicate_key": 1, "no_institution": 1, "no_issued_at": 1}


def test_ended_forecasts_are_deleted_and_an_empty_result_is_a_success(test_settings):
    """7일이 지난 예보는 행과 번호가 함께 사라진다. 하나도 남지 않아도 성공이고 내보내기와 상태가 정상이다."""
    key = "krforest_landslide_forecast_issues"

    async def body(app):
        results = []
        async with app.state.session_factory() as session:
            for received in (forecasts(), forecasts(since="2026-12-01"), forecasts(since="2026-12-22"), forecasts(since="2026-12-22"), forecasts()):
                async def fetch(_context, items=received):
                    return Fetched(items, {})

                result = await SourceFeatureCollectionService(test_settings, replace(DATASETS[key], fetch=fetch)).collect(session)
                rows = await session.scalar(select(func.count()).select_from(SourceFeature).where(SourceFeature.source == key))
                numbers = await session.scalar(select(func.count()).select_from(PlaceId))
                await session.rollback()
                results.append((result["stored"], result["added"], result["retired"], rows, numbers))
                if not rows:
                    exported = client.get(f"/v1/service/exports/source-features/{key}?limit=1")
                    assert (exported.status_code, exported.json()["items"]) == (200, [])
            state = next(item for item in (await provider_status(session, service_key_ready=True)).items if item.source == key)
        return results, state

    test_settings.forest_service_export_token = TOKEN
    test_settings.data_go_kr_service_key = "k" * 20
    test_settings.collection_field_completeness_blocking = True
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000),
                    headers={"X-Kor-Travel-Forest-Service-Token": TOKEN}) as client:
        results, state = asyncio.run(body(client.app))
    assert results == [(2, 2, 0, 2, 2), (1, 0, 1, 1, 1), (0, 0, 1, 0, 0), (0, 0, 0, 0, 0), (2, 2, 0, 2, 2)]
    assert state.error_code is None and state.last_success_at is not None


def test_a_partial_history_never_deletes_forecasts(monkeypatch, test_settings):
    """이력은 늘기만 한다. 크게 모자란 응답을 믿으면 발효 중인 예보를 지운다."""
    def answer(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {"items": {"item": [FIXTURE["landslide_forecasts"][0]]}, "numOfRows": 1000, "pageNo": 1, "totalCount": 1}}})

    with pytest.raises(SourceFileError):
        asyncio.run(fetch_landslide_forecasts(_forecast_context(test_settings, "k" * 20), transport=httpx.MockTransport(answer)))


def _forecast_context(settings, key: str | None) -> FetchContext:
    return FetchContext(session=None, settings=SimpleNamespace(data_go_kr_service_key=key), source="krforest_landslide_forecast_issues",
                        subset=None, retry=lambda call: call(), sleep=asyncio.sleep)


@pytest.mark.parametrize("max_pages", [50, 1])
def test_every_forecast_page_is_read_or_the_collection_fails(monkeypatch, test_settings, max_pages):
    monkeypatch.setattr("app.services.landslide_forecasts.PAGE_SIZE", 2)
    monkeypatch.setattr("app.services.landslide_forecasts.MAX_PAGES", max_pages)
    monkeypatch.setattr("app.services.landslide_forecasts.MIN_SOURCE_ROWS", 3)
    asked = []

    def answer(request: httpx.Request) -> httpx.Response:
        number = int(request.url.params["pageNo"])
        asked.append(number)
        rows = [FIXTURE["landslide_forecasts"][number - 1]] * (3 - number)
        return httpx.Response(200, json={"response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {"items": {"item": rows}, "numOfRows": 2, "pageNo": number, "totalCount": 3}}})

    context = _forecast_context(test_settings, "k" * 20)
    call = fetch_landslide_forecasts(context, transport=httpx.MockTransport(answer))
    if max_pages > 1:
        fetched = asyncio.run(call)
        assert len(fetched.items.rows) == 3 and fetched.provenance == {
            "pages": 2, "source_rows": 3, "unreadable_past": 0, "no_institution_past": 0, "unreadable_recent": 0, "no_end": 0} and asked == [1, 2]
    else:
        with pytest.raises(SourceFileError):
            asyncio.run(call)


UNREADABLE = {"발령 시각": {"frstFrcstIssuDt": "26년 12월"}, "빈 발령 시각": {"frstFrcstIssuDt": None}, "기관": {"ocrnFrcstIssuInsttNm": " "},
              "종류": {"frcstIssuKindNm": None}, "해제 시각": {"lastFrcstRmvDt": "26년 12월"}}
LANDSLIDE = "krforest_landslide_forecast_issues"


@pytest.mark.parametrize("name", UNREADABLE)
def test_only_a_few_past_rows_may_be_unreadable(name):
    """지난 예보 몇 건은 원천의 실수로 본다. 넘으면 표기가 바뀐 것이다. 기관이 빈 행은 원천에 원래 1.5% 있다."""
    old = {"frstFrcstIssuDt": "2020-08-01 10:00:00", "lastFrcstRmvDt": "2020-08-02 10:00:00"}
    good, bad = (forecasts({**old, **row}).rows[0] for row in ({}, UNREADABLE[name]))
    allowed, key = (500, "no_institution_past") if name == "기관" else (10, "unreadable_past")
    counts = check_readable("예보", [good] * (10_000 - allowed) + [bad] * allowed)
    assert counts[key] == allowed and counts["unreadable_recent"] == 0
    with pytest.raises(SourceFileError, match=f"{name.removeprefix('빈 ')} {allowed + 1}건"):
        check_readable("예보", [good] * (9_999 - allowed) + [bad] * (allowed + 1))


def test_too_many_recent_unreadable_rows_mean_the_format_changed():
    good, bad = (forecasts(row).rows[0] for row in ({}, {"frstFrcstIssuDt": "26년 12월", "lastFrcstRmvDt": None}))
    assert check_readable("예보", [good] * 9_900 + [bad] * 100)["unreadable_recent"] == 100
    with pytest.raises(SourceFileError, match="발령 시각 101건"):
        check_readable("예보", [good] * 9_899 + [bad] * 101)


def test_the_usual_blank_institutions_do_not_stop_the_collection(monkeypatch, test_settings):
    """원천의 1.5%는 기관이 비어 있다. 끝난 지 7일이 지났으면 올해 것이어도 문제가 아니다. 아직 발효 중일 수 있으면 알린다."""
    history = [_issued("전라남도 구례군", hours=24 * 400 + index, **({"ocrnFrcstIssuInsttNm": ""} if index % 66 == 0 else {})) for index in range(1_000)]
    ended = _issued(" ", hours=24 * 30)
    going = _issued("강원특별자치도 가군", hours=1)
    first, second = _collect_forecasts(monkeypatch, test_settings, [
        [*history, ended, going], [*history, ended, going, _issued(" ", hours=2)]])
    assert first[0] is None and set(first[1]) == {"강원특별자치도 가군"}
    assert "1건을 읽지 못했습니다(기관 1건)" in second[0] and second[1] == first[1]


def test_a_row_is_past_only_when_its_own_times_say_so():
    since = datetime(2026, 12, 16, tzinfo=UTC)
    old, recent, broken = "2026-11-01 10:00:00", "2026-12-20 10:00:00", "26년 12월"
    for issued, end, past in [(old, old, True), (old, None, True), (old, recent, False), (recent, None, False), (broken, old, True),
                              (broken, None, False), (broken, recent, False), (old, broken, False), ("2025-11-01 10:00:00", broken, True)]:
        row = forecasts({"frstFrcstIssuDt": issued, "lastFrcstRmvDt": end, "ocrnFrcstIssuInsttNm": None}).rows[0]
        counts = check_readable("예보", [row] + [forecasts({}).rows[0]] * 2_000, since)
        assert counts["unreadable_recent"] == (0 if past else 1), (issued, end)


def test_a_renamed_end_field_fails_but_forecasts_without_an_end_do_not():
    ended, automatic = (forecasts(row).rows[0] for row in ({}, {"lastFrcstRmvDt": None}))
    assert check_readable("예보", [ended] * 6 + [automatic] * 4) == {
        "unreadable_past": 0, "no_institution_past": 0, "unreadable_recent": 0, "no_end": 4}
    with pytest.raises(SourceFileError, match="해제 시각이 없습니다"):
        check_readable("예보", [automatic] * 10)


UNREACHABLE = "원천에 닿지 않는다"


@contextmanager
def _forecast_app(monkeypatch, test_settings):
    """`collect(원천이 준 행)`은 실패 문구와 저장된 예보(기관 이름 → 속성)를 돌려준다."""
    monkeypatch.setattr("app.services.landslide_forecasts.MIN_SOURCE_ROWS", 1)
    test_settings.data_go_kr_service_key = "k" * 20
    test_settings.forest_service_export_token = TOKEN

    async def run_once(app, items):
        async def fetch(context):
            if items == UNREACHABLE:
                raise httpx.ConnectError("unreachable")
            return await fetch_landslide_forecasts(replace(context, settings=SimpleNamespace(data_go_kr_service_key="k" * 20)),
                transport=httpx.MockTransport(lambda _request: httpx.Response(200, json={"response": {
                    "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
                    "body": {"items": {"item": items}, "numOfRows": 1000, "pageNo": 1, "totalCount": len(items)}}})))

        async with app.state.session_factory() as session:
            error = None
            try:
                await SourceFeatureCollectionService(test_settings, replace(DATASETS[LANDSLIDE], fetch=fetch)).collect(session)
            except (SourceFileError, httpx.ConnectError) as exc:
                error = str(exc)
                if isinstance(exc, SourceFileError):
                    assert failure_code(exc) == "SOURCE_SCHEMA_DRIFT" and rerun_delay(exc) is None
            run = await session.scalar(select(CollectionRun).order_by(CollectionRun.id.desc()).limit(1))
            state = next(item for item in (await provider_status(session, service_key_ready=True)).items if item.source == LANDSLIDE)
            assert (run.status, state.status) == (("failed", "failed") if error else ("success", "success"))
            assert error in {None, "unreachable"} or error in run.error_message
            rows = (await session.scalars(select(SourceFeature).where(SourceFeature.source == LANDSLIDE))).all()
            assert await session.scalar(select(func.count()).select_from(PlaceId)) == len(rows)
            return error, {row.attributes_json["issuing_institution"]: row.attributes_json for row in rows}

    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000)) as client:
        yield client, lambda items: client.portal.call(run_once, client.app, items)


def _collect_forecasts(monkeypatch, test_settings, rounds: list[list[dict]]) -> list[tuple[str | None, dict[str, dict]]]:
    with _forecast_app(monkeypatch, test_settings) as (_client, collect):
        return [collect(items) for items in rounds]


def _issued(institution: str, *, hours: float, lasts: float | None = 24, **change) -> dict:
    """`hours`시간 전에 발령해 `lasts`시간 이어지는 예보."""
    start = now_utc().astimezone(timezone(timedelta(hours=9))) - timedelta(hours=hours)
    return {**FIXTURE["landslide_forecasts"][0], "ocrnFrcstIssuInsttNm": institution, "frstFrcstIssuDt": f"{start:%Y-%m-%d %H:%M:%S}",
            "lastFrcstRmvDt": None if lasts is None else f"{start + timedelta(hours=lasts):%Y-%m-%d %H:%M:%S}", **change}


@pytest.mark.parametrize("name", UNREADABLE)
def test_unreadable_recent_rows_keep_the_stored_forecasts_and_still_let_new_ones_in(monkeypatch, test_settings, name):
    towns = [f"강원특별자치도 시험{index}군" for index in range(5)]
    stored = [_issued(town, hours=2) for town in towns]
    broken = [{**row, **UNREADABLE[name]} for row in stored]
    new = _issued("경상북도 울릉군", hours=1)
    # 이력이 길어 다섯 건은 0.1%보다 훨씬 적다.
    history = [_issued("전라남도 구례군", hours=24 * 900 + index) for index in range(6_000)]
    first, second, third = _collect_forecasts(monkeypatch, test_settings, [stored, [*history, *broken, new], [*history, *stored, new]])
    assert first[0] is None and set(first[1]) == set(towns)
    assert f"5건을 읽지 못했습니다({name.removeprefix('빈 ')} 5건)" in second[0] and "시험" not in second[0]
    assert set(second[1]) == {*towns, "경상북도 울릉군"}
    # 해제 시각만 읽지 못했으면 저장해 둔 해제 시각을 지킨다.
    assert all(second[1][town] == first[1][town] for town in towns)
    assert third[0] is None and third[1] == second[1]


def test_stored_forecasts_leave_by_their_own_time_while_a_row_is_unreadable(monkeypatch, test_settings):
    week = 24 * 7
    going, renewed = _issued("강원특별자치도 가군", hours=5), _issued("강원특별자치도 나군", hours=week + 30, lasts=week + 60)
    unread = _issued("강원특별자치도 다군", hours=1, frcstIssuKindNm=None)
    first, second = _collect_forecasts(monkeypatch, test_settings, [
        [going, renewed],
        # 가군은 보이지 않고, 나군은 원천이 7일 전에 끝났다고 고쳤다.
        [_issued("강원특별자치도 나군", hours=week + 30, lasts=1), unread]])
    assert set(first[1]) == {"강원특별자치도 가군", "강원특별자치도 나군"}
    assert second[0] and set(second[1]) == {"강원특별자치도 가군"}
    late = now_utc() + timedelta(days=9)
    monkeypatch.setattr("app.services.landslide_forecasts.now_utc", lambda: late)
    later = _issued("강원특별자치도 다군", hours=1 - 24 * 9, frcstIssuKindNm=None)
    [(error, stored)] = _collect_forecasts(monkeypatch, test_settings, [[later]])
    assert error and stored == {}


def test_a_new_forecast_with_an_unreadable_end_is_shown_as_going_on(monkeypatch, test_settings):
    [(error, stored)] = _collect_forecasts(monkeypatch, test_settings, [[_issued("강원특별자치도 가군", hours=1, lastFrcstRmvDt="26년 12월")]])
    assert error and stored["강원특별자치도 가군"]["is_end_assumed"]


def test_an_unreadable_row_does_not_stop_the_export_but_a_dead_source_does(monkeypatch, test_settings):
    """못 읽는 행이 원천에 계속 남아 있어도 읽은 예보는 새것이다. 원천을 받지 못하거나 아무것도 바꾸지 않은 실행은 기한을 늘리지 않는다."""
    start, passed = datetime(2027, 1, 10, tzinfo=UTC), [timedelta()]
    for module in ("app.services.source_features", "app.service_exports"):
        monkeypatch.setattr(f"{module}.now_utc", lambda: start + passed[0])
    limit = reference_stale_after(LANDSLIDE, start)
    going, unread = _issued("강원특별자치도 가군", hours=1), _issued("강원특별자치도 다군", hours=1, frcstIssuKindNm=None)
    renamed = [_issued("전라남도 구례군", hours=24 * 900 + index, frcstIssuKindNm=None) for index in range(20)]

    with _forecast_app(monkeypatch, test_settings) as (client, collect):
        def exported():
            return client.get(f"/v1/service/exports/source-features/{LANDSLIDE}", headers={SERVICE_TOKEN_HEADER: TOKEN})

        def admin():
            return client.get(f"/v1/forest/source-features/{LANDSLIDE}", headers=ADMIN_HEADERS).json()

        def shown(response):
            assert response.status_code == 200, response.text
            state = response.json()["collection"]
            assert not state["failed"] and not state["stale"]
            return [item["name"] for item in response.json()["items"]], state

        assert exported().json()["code"] == "EXPORT_NO_HISTORY"
        # 첫 수집부터 못 읽는 행이 있어도 읽은 예보는 나간다.
        assert collect([going, unread])[0]
        names, state = shown(exported())
        assert len(names) == 1 and (state["last_success_at"], state["partially_unread"], state["last_attempt_failed"]) == (None, True, True)
        assert collect([going])[0] is None
        _names, state = shown(exported())
        assert state["last_applied_at"] == state["last_success_at"] and not state["partially_unread"]
        success = state["last_success_at"]
        # 못 읽는 행이 계속 남은 채 기한이 여러 번 지난다.
        for _round in range(4):
            passed[0] += limit * 0.9
            assert collect([going, unread])[0]
        names, state = shown(exported())
        assert len(names) == 1 and state["last_success_at"] == success and state["partially_unread"]
        assert state["last_applied_at"] > success
        page = admin()
        assert (page["last_success_at"], page["last_applied_at"], page["partially_unread"]) == (success, state["last_applied_at"], True)
        # 받지 못했거나 전체를 거절한 실행은 반영한 시각을 옮기지 않는다.
        passed[0] += limit * 0.6
        for items in (UNREACHABLE, [going, *renamed]):
            assert collect(items)[0]
            assert shown(exported())[1] == state
        passed[0] += limit * 0.6
        assert collect(UNREACHABLE)[0]
        response = exported()
        assert (response.status_code, response.json()["code"]) == (503, "EXPORT_SOURCE_NOT_CURRENT")
        # 두 시각의 표기가 함께 바뀌면 지난 예보인지조차 알 수 없다. 한 건도 읽지 못한 것을 새 자료로 보면 안 된다.
        reformatted = [{**_issued("전라남도 구례군", hours=24 * 900 + index), "frstFrcstIssuDt": "2026년 12월 23일 10시",
                        "lastFrcstRmvDt": "2026년 12월 23일 10시"} for index in range(200)]
        for days in (0, 1, 10, 30):
            passed[0] += timedelta(days=days)
            error, stored = collect(reformatted)
            assert "발령 시각 200건, 해제 시각 200건" in error and set(stored) == {"강원특별자치도 가군"}
            assert exported().status_code == 503
        # 원천이 고쳐지면 모두 돌아온다.
        assert collect([going])[0] is None
        _names, state = shown(exported())
        assert not state["partially_unread"] and not state["last_attempt_failed"] and state["last_success_at"] == state["last_applied_at"]


def test_forecasts_need_a_key(test_settings):
    with pytest.raises(MissingServiceKeyError):
        asyncio.run(fetch_landslide_forecasts(_forecast_context(test_settings, None)))


def test_overlapping_trail_is_hidden_from_lists_but_its_old_number_still_works(test_settings):
    segment = next(row for row in FIXTURE["mountain_trails"] if row["name"].startswith("곰배령"))
    old = [MapPlace(uuid4(), "krforest_mountain_trails", segment["source_id"], segment["name"], 38.0, 128.0, False),
           MapPlace(uuid4(), "krforest_dulle_trails", FIXTURE["dulle_trails"][0]["source_id"], "5", 35.3972, 127.6943, True)]
    fetched = {"krforest_mountain_trails": trail_file("mountain_trails"), "krforest_dulle_trails": trail_file("dulle_trails"),
               "krforest_landslide_forecast_issues": forecasts()}

    async def body(app):
        async with app.state.session_factory() as session:
            for key, items in fetched.items():
                async def fetch(_context, items=items):
                    return Fetched(items, {})

                service = SourceFeatureCollectionService(test_settings, replace(DATASETS[key], fetch=fetch))
                first, second = await service.collect(session), await service.collect(session)
                assert first["added"] and (second["added"], second["changed"], second["retired"]) == (0, 0, 0)
            counts, unmatched = await import_map_places(session, old, now_utc())
            await session.commit()
            return counts, unmatched

    test_settings.forest_service_export_token = TOKEN
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000),
                    headers={"X-Kor-Travel-Forest-Service-Token": TOKEN}) as client:
        counts, unmatched = asyncio.run(body(client.app))
        assert unmatched == [] and counts["krforest_mountain_trails"]["former_id"] == counts["krforest_dulle_trails"]["source_id"] == 1
        listed = client.get("/v1/service/exports/places?bbox=124,33,131,39").json()["items"]
        # 겹치는 길은 목록에서 빠지고, 예보는 좌표가 없다.
        assert [row["name"] for row in listed] == ["화개산 교동면읍내리-교동면고구리구간"]
        assert listed[0]["reference_date"] == "2016-12-31"
        assert client.get("/v1/service/exports/places/search?q=울릉군").json()["items"] == []
        named = client.get("/v1/service/exports/places/search?q=울릉군&dataset=krforest_landslide_forecast_issues").json()["items"]
        assert [row["kind"] for row in named] == ["notice"]
        for place in old:
            assert client.get(f"/v1/service/exports/places/{place.feature_id}").json()["attributes"]["duplicate_of"]


@pytest.mark.parametrize("key", ["krmount_points", "krforest_landslide_forecast_issues"])
def test_a_missing_key_fails_only_the_collections_that_need_it(test_settings, key):
    """키가 없어도 앱과 다른 수집은 그대로 돈다. 키가 필요한 수집을 실행하면 요청을 보내지 않고 키 오류로 끝난다."""
    async def body():
        engine, factory = create_engine_and_session_factory(test_settings.database_url)
        try:
            await init_database(engine)
            async with factory() as session:
                with pytest.raises(Exception) as caught:
                    await SourceFeatureCollectionService(test_settings, DATASETS[key]).collect(session)
                states = (await provider_status(session, service_key_ready=False)).items
                return caught.value, {item.source: (item.status, item.error_code) for item in states}
        finally:
            await engine.dispose()
    assert test_settings.data_go_kr_service_key is None
    error, states = asyncio.run(body())
    assert failure_code(error) == "PROVIDER_AUTH" and rerun_delay(error) is None
    needed = {name for name, spec in DATASETS.items() if spec.needs_service_key}
    assert needed == {"krmount_points", "krforest_landslide_forecast_issues"} | {
        dataset.key for dataset in ADDED_DATASETS if dataset.needs_service_key} and states[key] == ("disabled", "provider_auth")
    assert {status for name, (status, _code) in states.items() if name not in needed} == {"not_collected"}
