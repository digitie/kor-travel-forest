"""도시철도 역 시간표 service export: 철도역 export 키 → 저장 시간표(공개와 같은 계산), 행선지 묶음, 다음 열차, 일반철도 404."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete, select, update

from app.main import create_app
from app.models import (
    KricStationCode, KricTimetableAttempt, KricTimetableSnapshot, RailServiceDay, RailStationReference, ReferenceExportState,
)
from app.services.general_rail_reference import KRIC_GENERAL_SCOPE, KRIC_GENERAL_SOURCE
from app.services.rail_maritime_collection import KRIC_FILE_SOURCE
from test_service_exports import HEADERS, LOOPBACK_CLIENT, TOKEN, _run

#: 수요일 12:00 KST. 오늘 달력은 평일(8)이다.
NOW = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)
KEY = "서울교통공사|2호선|222|강남"
OTHER_KEY = "서울교통공사|2호선|223|역삼"
#: 저장돼 있지만 철도역 export의 승인 membership에는 없는 역(예: 직전 수집에서 빠진 역).
UNPUBLISHED_KEY = "서울교통공사|2호선|224|선릉"
GENERAL_KEY = KRIC_GENERAL_SOURCE + ":NAT010000"
PATH = "/v1/service/exports/rail-stations/{key}/timetable"
ITEMS = [
    {"departure_time": "110000", "train_number": "A1", "terminal_station_code": "0201"},
    {"departure_time": "121000", "train_number": "A2", "terminal_station_code": "0201"},
    {"departure_time": "123000", "train_number": "A3", "terminal_station_code": "0201"},
    {"departure_time": "124000", "train_number": "A4", "terminal_station_code": "0201"},
    {"departure_time": "130000", "train_number": "A5", "terminal_station_code": "0201"},
    {"departure_time": "120500", "train_number": "B1", "terminal_station_code": "0250"},
    {"departure_time": None, "arrival_time": "125000", "train_number": "C1", "terminal_station_code": "0222"},
]


def _url(key: str) -> str:
    return PATH.format(key=quote(key, safe=""))


@pytest.fixture
def rail_client(test_settings, monkeypatch):
    monkeypatch.setattr("app.services.rail_timetable.now_utc", lambda: NOW)
    monkeypatch.setattr("app.services.export_rail_timetable.now_utc", lambda: NOW)
    test_settings.forest_service_export_token = TOKEN
    test_settings.trusted_hosts_csv = "testserver,127.0.0.1"
    with TestClient(create_app(test_settings), client=LOOPBACK_CLIENT) as client:
        client.place_ids = _run(client, _seed)
        yield client


async def _seed(session, *, collected_at=NOW - timedelta(hours=1)):
    def place(source, key, name):
        return RailStationReference(source=source, identity_key=key, station_name=name, operating_line_name="2호선",
                                    rail_operator_name="서울교통공사", first_seen_at=NOW, last_seen_at=NOW)
    target, other, general, unpublished = (
        place(KRIC_FILE_SOURCE, KEY, "강남"), place(KRIC_FILE_SOURCE, OTHER_KEY, "역삼"),
        place(KRIC_GENERAL_SOURCE, GENERAL_KEY, "서울"), place(KRIC_FILE_SOURCE, UNPUBLISHED_KEY, "선릉"))
    session.add_all([target, other, general, unpublished])
    await session.flush()
    for scope, members in (("nationwide", [target.id, other.id]), (KRIC_GENERAL_SCOPE, [general.id])):
        session.add(ReferenceExportState(kind="rail-station", scope_key=scope, generation="g1", attempt_order=1,
                                         confirmed_at=NOW, member_ids=members, proof={"complete": True},
                                         last_attempt_at=NOW))

    def code(station_code, name, linked=None):
        return KricStationCode(operator_code="S1", line_code="02", station_code=station_code, operator_name="서울교통공사",
                               line_name="2호선", station_name=name, rail_station_id=linked, active=True, last_seen_at=NOW)
    station = code("0222", "강남", target.id)
    session.add_all([station, code("0201", "시청"), code("0250", "신도림"), code("0223", "역삼", other.id)])
    session.add(RailServiceDay(service_date=datetime(2026, 12, 2).date(), day_code="8", verified_at=NOW))
    session.add(RailServiceDay(service_date=datetime(2026, 12, 5).date(), day_code="7", verified_at=NOW))
    await session.flush()
    for day_code in ("8", "7"):
        session.add(KricTimetableSnapshot(station_id=station.id, day_code=day_code, collected_at=collected_at,
                                          items_json=ITEMS))
    return {"target": target.id, "other": other.id}


def test_timetable_groups_by_destination_with_next_departures(rail_client):
    response = rail_client.get(_url(KEY), headers=HEADERS)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["identity_key"] == KEY and body["station_name"] == "강남" and body["line_name"] == "2호선"
    assert (body["service_date"], body["day_code"], body["basis"], body["status"]) == ("2026-12-02", "8", "calendar", "stored")
    assert body["next_departures_available"] is True
    groups = {group["destination_name"]: group for group in body["groups"]}
    assert [group["destination_name"] for group in body["groups"]] == ["시청", "신도림", "강남"]
    city_hall = groups["시청"]
    assert [row["departure_time"] for row in city_hall["departures"]] == ["110000", "121000", "123000", "124000", "130000"]
    # 지금(12:00) 이후 최대 3개.
    assert [row["train_number"] for row in city_hall["next_departures"]] == ["A2", "A3", "A4"]
    assert (city_hall["first_time"], city_hall["last_time"], city_hall["arrival_only"]) == ("110000", "130000", False)
    assert [row["train_number"] for row in groups["신도림"]["next_departures"]] == ["B1"]
    arrival = groups["강남"]
    assert arrival["arrival_only"] is True and arrival["next_departures"] == [] and arrival["first_time"] == "125000"
    meta = body["meta"]
    assert meta["item_count"] == len(ITEMS) and meta["source_status"] == "ok"
    assert datetime.fromisoformat(meta["source_collected_at"]) == NOW - timedelta(hours=1)


def test_timetable_is_the_same_stored_timetable_as_the_public_route(rail_client):
    body = rail_client.get(_url(KEY), headers=HEADERS).json()
    public = rail_client.get("/v1/forest/rail/timetables",
                             params={"place_ids": rail_client.place_ids["target"]}).json()["items"][0]
    exported = sorted((row for group in body["groups"] for row in group["departures"]),
                      key=lambda row: row["train_number"])
    assert exported == sorted(public["items"], key=lambda row: row["train_number"])
    # 공개 요약의 다음 열차(행선지 무관 가장 이른 예정)는 export 행선지별 다음 열차 중 가장 이른 것과 같다.
    upcoming = [row for group in body["groups"] for row in group["next_departures"]]
    assert public["next_departure"] == min(upcoming, key=lambda row: row["departure_time"])
    assert public["next_departure"]["train_number"] == "B1"


def test_timetable_accepts_raw_pipe_and_percent_encoded_keys(rail_client):
    raw = rail_client.get(PATH.format(key=KEY), headers=HEADERS)
    encoded = rail_client.get(_url(KEY), headers=HEADERS)
    assert raw.status_code == encoded.status_code == 200
    assert raw.json()["groups"] == encoded.json()["groups"]


def test_timetable_direction_filter(rail_client):
    body = rail_client.get(_url(KEY), headers=HEADERS, params={"direction": "시청"}).json()
    assert [group["destination_name"] for group in body["groups"]] == ["시청"]
    assert body["meta"]["item_count"] == 5
    assert rail_client.get(_url(KEY), headers=HEADERS, params={"direction": "없는역"}).json()["groups"] == []


def test_timetable_future_date_uses_the_calendar_without_next_departures(rail_client):
    saturday = rail_client.get(_url(KEY), headers=HEADERS, params={"date": "2026-12-05"}).json()
    assert (saturday["day_code"], saturday["basis"], saturday["status"]) == ("7", "selected_period", "stored")
    assert saturday["next_departures_available"] is False
    assert all(group["next_departures"] == [] for group in saturday["groups"]) and saturday["groups"]
    # 달력에 없는 날짜는 다른 요일 시간표를 추정하지 않는다(200, 시간표 없음).
    unknown = rail_client.get(_url(KEY), headers=HEADERS, params={"date": "2026-12-20"})
    assert unknown.status_code == 200
    body = unknown.json()
    assert (body["day_code"], body["basis"], body["status"], body["groups"]) == (None, "calendar_unavailable",
                                                                                "day_unresolved", [])
    # 시간표가 없는 이유는 status가 말한다(원천 실패가 아니다).
    assert body["meta"]["source_status"] == "ok" and body["meta"]["item_count"] == 0
    for value in ("2026-12-01", "2027-01-03", "2026-13-01"):
        assert rail_client.get(_url(KEY), headers=HEADERS, params={"date": value}).status_code == 422


def test_timetable_station_without_snapshot_is_200_not_collected(rail_client):
    body = rail_client.get(_url(OTHER_KEY), headers=HEADERS).json()
    assert body["status"] == "not_collected" and body["groups"] == [] and body["next_departures_available"] is False
    assert body["meta"]["source_status"] == "ok" and body["meta"]["source_collected_at"] is None


def test_timetable_stale_snapshot_has_no_next_departures(rail_client):
    async def age(session):
        await session.execute(update(KricTimetableSnapshot).values(collected_at=NOW - timedelta(hours=49)))
    _run(rail_client, age)
    body = rail_client.get(_url(KEY), headers=HEADERS).json()
    assert body["stale"] is True and body["meta"]["source_status"] == "stale"
    assert body["next_departures_available"] is False and all(not group["next_departures"] for group in body["groups"])


def _not_found(response, code):
    assert response.status_code == 404
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.headers["cache-control"] == "private, no-cache"
    assert response.json()["code"] == code


def test_timetable_unknown_and_general_rail_keys(rail_client):
    _not_found(rail_client.get(_url("서울교통공사|2호선|999|없는역"), headers=HEADERS), "RAIL_STATION_NOT_FOUND")
    # 일반철도·KTX는 역 하나의 시간표가 없다(출발·도착역 쌍 조회뿐).
    _not_found(rail_client.get(_url(GENERAL_KEY), headers=HEADERS), "RAIL_STATION_TIMETABLE_UNSUPPORTED")
    _not_found(rail_client.get(_url(KRIC_GENERAL_SOURCE + ":NOPE"), headers=HEADERS), "RAIL_STATION_NOT_FOUND")
    # 저장돼 있어도 철도역 export의 승인 membership에 없는 역은 모르는 키다.
    _not_found(rail_client.get(_url(UNPUBLISHED_KEY), headers=HEADERS), "RAIL_STATION_NOT_FOUND")


def test_timetable_etag_and_auth(rail_client):
    first = rail_client.get(_url(KEY), headers=HEADERS)
    assert first.headers["etag"].startswith('W/"') and first.headers["cache-control"] == "private, no-cache"
    assert rail_client.get(_url(KEY), headers={**HEADERS, "If-None-Match": first.headers["etag"]}).status_code == 304
    zipped = rail_client.get(_url(KEY), headers={**HEADERS, "Accept-Encoding": "gzip"})
    assert zipped.headers["content-encoding"] == "gzip" and zipped.json()["groups"] == first.json()["groups"]
    assert rail_client.get(_url(KEY)).status_code == 404
    remote = TestClient(rail_client.app, client=("192.168.1.50", 40000))
    assert remote.get(_url(KEY), headers=HEADERS).status_code == 404


OPT_IN = {"allow_holiday_fallback": "true"}
#: 토요일 12:00 KST. 오늘 달력은 토요일(7)이다.
SATURDAY_NOW = datetime(2026, 12, 5, 3, 0, tzinfo=timezone.utc)


async def _saturday_state(session, *, saturday_outcome, holiday_snapshot=True, saturday_snapshot=False,
                          provider="kric", holiday_items=ITEMS[:2], now=SATURDAY_NOW):
    """강남 역의 토요일 저장본을 지우고 토요일 시도 결과·휴일 저장본을 원하는 모양으로 둔다."""
    station = await session.scalar(select(KricStationCode).where(KricStationCode.station_code == "0222"))
    if not saturday_snapshot:
        await session.execute(delete(KricTimetableSnapshot).where(KricTimetableSnapshot.station_id == station.id,
                                                                  KricTimetableSnapshot.day_code == "7"))
    if holiday_snapshot:
        session.add(KricTimetableSnapshot(station_id=station.id, day_code="9", collected_at=now - timedelta(hours=1),
                                          items_json=holiday_items))
        session.add(KricTimetableAttempt(station_id=station.id, day_code="9", attempted_at=now - timedelta(hours=1),
                                         outcome="stored"))
    if saturday_outcome is not None:
        session.add(KricTimetableAttempt(station_id=station.id, day_code="7", attempted_at=now - timedelta(hours=1),
                                         outcome=saturday_outcome, provider=provider))
    # 시드 달력은 수요일에 확인됐다 — 토요일 "지금"에 맞춰 48시간 안으로 다시 확인한 것으로 둔다.
    await session.execute(update(RailServiceDay).values(verified_at=now))


@pytest.fixture
def saturday_client(rail_client, monkeypatch):
    monkeypatch.setattr("app.services.rail_timetable.now_utc", lambda: SATURDAY_NOW)
    monkeypatch.setattr("app.services.export_rail_timetable.now_utc", lambda: SATURDAY_NOW)
    return rail_client


def test_export_never_leaks_holiday_times_to_legacy_consumers(saturday_client):
    _run(saturday_client, lambda session: _saturday_state(session, saturday_outcome="no_data"))
    opted_in = saturday_client.get(_url(KEY), headers=HEADERS, params=OPT_IN)
    assert opted_in.json()["groups"][0]["first_time"] == "110000"
    assert opted_in.json()["groups"][0]["last_time"] == "121000"
    for params in ({}, {"allow_holiday_fallback": "false"}):
        response = saturday_client.get(_url(KEY), params=params,
                                        headers={**HEADERS, "If-None-Match": opted_in.headers["etag"]})
        assert response.status_code == 200 and response.headers["etag"] != opted_in.headers["etag"]
        body = response.json()
        assert (body["day_code"], body["status"], body["collection_status"]) == ("7", "not_collected", "no_data")
        assert body["groups"] == [] and body["meta"]["item_count"] == 0
        assert body["meta"]["source_collected_at"] is None and body["collected_at"] is None
        assert body["served_day_code"] is None and body["day_fallback"] is None
        assert not body["next_departures_available"]


def test_public_routes_require_opt_in_before_returning_holiday_times(saturday_client):
    _run(saturday_client, lambda session: _saturday_state(session, saturday_outcome="no_data"))
    places = {"place_ids": saturday_client.place_ids["target"]}
    url = "/v1/forest/rail/timetables"
    code_id = saturday_client.get(url, params=places).json()["items"][0]["code_id"]
    coded = f"/v1/forest/rail/stations/{code_id}/timetable"
    for path, params in [(url, places), (coded, {}), ("/v1/forest/rail/departures", places)]:
        item = saturday_client.get(path, params=params).json()["items"][0]
        assert (item["status"], item["collection_status"], item["departure_count"]) == ("not_collected", "no_data", 0)
        assert item["day_fallback"] is None and item["served_day_code"] is None
        assert not item.get("items") and not item.get("upcoming_departures") and item["next_departure"] is None
        opted_in = saturday_client.get(path, params={**params, **OPT_IN}).json()["items"][0]
        assert (opted_in["served_day_code"], opted_in["day_fallback"]) == ("9", "saturday_uses_holiday")
        assert opted_in["departure_count"] == 2 and opted_in["next_departure"] is None


def test_saturday_without_provider_table_serves_the_holiday_timetable(saturday_client):
    _run(saturday_client, lambda session: _saturday_state(session, saturday_outcome="no_data"))
    body = saturday_client.get(_url(KEY), headers=HEADERS, params=OPT_IN).json()
    assert (body["day_code"], body["basis"], body["status"]) == ("7", "calendar", "stored")
    assert (body["served_day_code"], body["day_fallback"]) == ("9", "saturday_uses_holiday")
    assert body["collection_status"] == "stored" and body["next_departures_available"] is False
    assert sorted(row["train_number"] for group in body["groups"] for row in group["departures"]) == ["A1", "A2"]
    assert all(not group["next_departures"] for group in body["groups"])
    public = saturday_client.get("/v1/forest/rail/timetables",
                                 params={**OPT_IN, "place_ids": saturday_client.place_ids["target"]}).json()
    item = public["items"][0]
    assert public["day_code"] == "7" and item["status"] == "stored"
    assert (item["served_day_code"], item["day_fallback"]) == ("9", "saturday_uses_holiday")
    assert item["next_departure"] is None and item["upcoming_departures"] == [] and item["departure_count"] == 2


@pytest.mark.parametrize("outcome", [None, "pending", "error"])
def test_saturday_without_confirmed_no_data_stays_not_collected(saturday_client, outcome):
    _run(saturday_client, lambda session: _saturday_state(session, saturday_outcome=outcome))
    body = saturday_client.get(_url(KEY), headers=HEADERS, params=OPT_IN).json()
    assert (body["day_code"], body["status"], body["groups"]) == ("7", "not_collected", [])
    assert body["served_day_code"] is None and body["day_fallback"] is None
    assert body["next_departures_available"] is False


def test_saturday_no_data_without_holiday_snapshot_stays_not_collected(saturday_client):
    _run(saturday_client, lambda session: _saturday_state(session, saturday_outcome="no_data", holiday_snapshot=False))
    body = saturday_client.get(_url(KEY), headers=HEADERS, params=OPT_IN).json()
    assert (body["status"], body["collection_status"], body["day_fallback"]) == ("not_collected", "no_data", None)


@pytest.mark.parametrize("outcome", ["stored", "no_data"])
def test_saturday_table_wins_over_holiday_when_stored(saturday_client, outcome):
    _run(saturday_client, lambda session: _saturday_state(session, saturday_outcome=outcome, saturday_snapshot=True))
    body = saturday_client.get(_url(KEY), headers=HEADERS, params=OPT_IN).json()
    assert (body["status"], body["served_day_code"], body["day_fallback"]) == ("stored", "7", None)
    assert body["meta"]["item_count"] == len(ITEMS)


def test_weekday_reports_served_day_without_fallback(rail_client):
    body = rail_client.get(_url(KEY), headers=HEADERS).json()
    assert (body["day_code"], body["served_day_code"], body["day_fallback"]) == ("8", "8", None)


@pytest.mark.parametrize("options", [
    {"provider": "humetro"},
    {"holiday_items": []},
    {"holiday_items": [dict(ITEMS[0], provider_operation="humetro/stationtime")]},
])
def test_only_nonempty_kric_holiday_table_can_replace_kric_no_data(saturday_client, options):
    _run(saturday_client, lambda session: _saturday_state(session, saturday_outcome="no_data", **options))
    body = saturday_client.get(_url(KEY), headers=HEADERS, params=OPT_IN).json()
    assert (body["status"], body["served_day_code"], body["day_fallback"]) == ("not_collected", None, None)
    assert body["groups"] == [] and body["collection_status"] == "no_data"


def test_explicit_period_is_exact_but_future_calendar_saturday_can_use_holiday(rail_client):
    _run(rail_client, lambda session: _saturday_state(session, saturday_outcome="no_data", now=NOW))
    legacy = rail_client.get(_url(KEY), headers=HEADERS, params={"date": "2026-12-05"}).json()
    assert legacy["status"] == "not_collected" and legacy["groups"] == []
    future = rail_client.get(_url(KEY), headers=HEADERS, params={**OPT_IN, "date": "2026-12-05"}).json()
    assert (future["day_code"], future["served_day_code"], future["day_fallback"]) == ("7", "9", "saturday_uses_holiday")
    assert future["groups"] and not future["next_departures_available"]
    result = rail_client.get("/v1/forest/rail/timetables",
                             params={**OPT_IN, "place_ids": rail_client.place_ids["target"], "day_code": "7"}).json()
    item = result["items"][0]
    coded = rail_client.get(f"/v1/forest/rail/stations/{item['code_id']}/timetable", params={**OPT_IN, "day_code": "7"}).json()
    for response in (result, coded):
        row = response["items"][0]
        assert (response["day_code"], response["basis"]) == ("7", "selected_period")
        assert (row["status"], row["collection_status"], row["items"]) == ("not_collected", "no_data", [])
        assert row["served_day_code"] is None and row["day_fallback"] is None


def test_saturday_summary_keeps_station_and_source_metadata_separate(saturday_client):
    async def prepare(session):
        await _saturday_state(session, saturday_outcome="no_data")
        other = await session.scalar(select(KricStationCode).where(KricStationCode.station_code == "0223"))
        session.add(KricTimetableSnapshot(station_id=other.id, day_code="7", collected_at=SATURDAY_NOW, items_json=ITEMS))
        await session.execute(update(KricTimetableSnapshot).where(KricTimetableSnapshot.day_code == "9")
                              .values(collected_at=SATURDAY_NOW - timedelta(hours=25)))
        await session.execute(update(KricTimetableAttempt).where(KricTimetableAttempt.day_code == "9")
                              .values(outcome="error", attempted_at=SATURDAY_NOW))
    _run(saturday_client, prepare)
    ids = saturday_client.place_ids
    summary = saturday_client.get("/v1/forest/rail/departures",
                                  params={**OPT_IN, "place_ids": f"{ids['target']},{ids['other']}"}).json()
    rows = {row["place_id"]: row for row in summary["items"]}
    holiday, saturday = rows[ids["target"]], rows[ids["other"]]
    assert (holiday["served_day_code"], holiday["day_fallback"], holiday["stale"]) == ("9", "saturday_uses_holiday", True)
    assert holiday["collection_status"] == "error" and datetime.fromisoformat(holiday["last_attempt_at"]) == SATURDAY_NOW
    assert holiday["next_departure"] is None and holiday["departure_count"] == 2
    assert (saturday["served_day_code"], saturday["day_fallback"], saturday["stale"]) == ("7", None, False)
    assert saturday["next_departure"]["train_number"] == "B1"
