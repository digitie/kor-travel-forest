"""여행 UI용 읽기 계약: 누락/빈 응답 구분, 다중 선택, 제공자 호출 금지."""
import asyncio
import pytest
from datetime import timedelta
from unittest.mock import patch

from incident_fixtures import seed_incident_history

from app.core.time_utils import now_utc, to_seoul
from app.models import BusTerminalReference, CollectionRun, FerryPort, FerryTimetableSnapshot, HighwayIncidentSnapshot, RestAreaReference, ForestCollectionState


def test_map_incidents_use_latest_saved_observation_and_rest_areas_remain_visible(client):
    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            incidents = []
            for identity, hours, longitude, status in [
                ("same", 2, 127, "처리중"), ("same", 1, 127.1, "처리완료"),
                ("old", 25, 127, "처리중"), ("unlocated", 1, None, "처리중"),
                ("moved", 2, 127, "처리중"), ("moved", 1, 129, "처리중"),
            ]:
                incidents.append(dict(source="krex_traffic_incident", identity_key=identity,
                    observed_at=now - timedelta(hours=hours), collected_at=now - timedelta(hours=hours),
                    route_no="0010", route_name="경부고속도로", point_name=identity,
                    incident_type="사고", process_status=status, message="차로 통제 정보",
                    longitude=longitude, latitude=37 if longitude is not None else None))
            await seed_incident_history(session, incidents)
            session.add(RestAreaReference(source="krex_rest_area", identity_key="rest-one", name="시험휴게소",
                route_name="경부고속도로", longitude=127, latitude=37, first_seen_at=now, last_seen_at=now))
            # 자연키가 바뀌기 전 옛 행(`이름::::`)은 표에 남아도 마지막 성공 수집에서 보지 않았으므로 지도에 겹쳐 나오지 않는다.
            session.add(RestAreaReference(source="krex_rest_area", identity_key="시험휴게소::::", name="시험휴게소",
                longitude=127, latitude=37, first_seen_at=now - timedelta(days=40), last_seen_at=now - timedelta(hours=6)))
            session.add(ForestCollectionState(source="krex_rest_area", last_started_at=now, last_success_at=now, updated_at=now))
            await session.commit()
    asyncio.run(seed())
    path = "/v1/forest/features/places"
    response = client.get(path, params={"kind": "highway_incident"})
    assert response.status_code == 200
    assert response.json()["total"] == 2
    assert {r["provider_id"] for r in response.json()["items"]} == {"same", "moved"}
    row = next(r for r in response.json()["items"] if r["provider_id"] == "same")
    assert row["line_names"] == ["0010 · 경부고속도로"]
    assert row["subtitle"] == "사고 · 처리완료"
    assert row["address"] == "차로 통제 정보"
    bounded = client.get(path, params={"kind": "highway_incident", "min_longitude": 126,
        "max_longitude": 128, "min_latitude": 36, "max_latitude": 38, "product_codes": "B034"}).json()
    assert bounded["total"] == 1  # 범위 안의 오래된 moved 행을 되살리지 않는다.
    clustered = client.get(path, params={"kinds": "highway_incident,rest_area", "zoom": 7,
        "min_longitude": 126, "max_longitude": 128, "min_latitude": 36, "max_latitude": 38}).json()
    assert clustered["clustered"] is True
    assert clustered["items"] == []
    assert clustered["kind_totals"] == {"highway_incident": 1, "rest_area": 1}
    assert sum(row["count"] for row in clustered["clusters"]) == 2
    assert client.get(path, params={"kind": "highway_incident", "include_unlocated": True}).json()["total"] == 3
    assert client.get(path, params={"kind": "highway_incident", "query": "0010", "limit": 1}).json()["truncated"] is True
    assert client.get(path, params={"kind": "highway_incident", "sources": "absent"}).json()["total"] == 0
    rest = client.get(path, params={"kind": "rest_area", "query": "경부"}).json()
    assert rest["total"] == 1
    assert rest["items"][0]["name"] == "시험휴게소"
    by_name = client.get(path, params={"kind": "rest_area", "query": "시험휴게소", "include_unlocated": True}).json()
    assert [(row["name"], row["line_names"]) for row in by_name["items"]] == [("시험휴게소", ["경부고속도로"])]
    assert by_name["total"] == 1


def test_unchanged_incident_reobservation_preserves_history_and_map_visibility(client):
    from sqlalchemy import select
    from krex import Incident
    from app.services.forest_collection import ForestCollectionService, INCIDENT_SOURCE

    old = now_utc() - timedelta(hours=25)
    recent = now_utc() - timedelta(minutes=1)
    item = Incident(series_no=123, incident_type="공사", process_status="처리중",
        route_no="0010", route_name="경부고속도로", latitude=37, longitude=127,
        occurred_date=old.strftime("%Y%m%d"), occurred_time="0900", incident_type_code="02",
        direction=None, message="공사 중", point_name="시험 구간", process_status_code="01",
        congestion_length=None, raw={})

    async def run():
        service = ForestCollectionService(client.app.state.settings)
        async with client.app.state.session_factory() as session:
            run = CollectionRun(trigger="test", started_at=old, status="success")
            session.add(run)
            await session.flush()
            with patch("app.services.forest_collection.now_utc", return_value=old):
                assert await service._store_incidents(session, run.id, (item,)) == 1
            await session.commit()
            with patch("app.services.forest_collection.now_utc", return_value=recent):
                assert await service._store_incidents(session, run.id, (item,)) == 0
            await session.commit()
            rows = (await session.scalars(select(HighwayIncidentSnapshot).where(
                HighwayIncidentSnapshot.source == INCIDENT_SOURCE))).all()
            assert len(rows) == 1
            from app.core.time_utils import serialize_utc
            assert serialize_utc(rows[0].observed_at) == old
            assert serialize_utc(rows[0].collected_at) == old
        await service.close()

    asyncio.run(run())
    response = client.get("/v1/forest/features/places", params={"kind": "highway_incident"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    from datetime import datetime
    assert datetime.fromisoformat(response.json()["items"][0]["updated_at"]) == recent
    history = client.get("/v1/forest/highways/incidents", params={"days": 2})
    assert history.status_code == 200
    assert datetime.fromisoformat(history.json()["items"][0]["collected_at"]) == recent


def test_forest_statistics_counts_incidents_seen_in_window_once(client):
    from datetime import datetime
    from sqlalchemy import update
    from app.models import HighwayIncident

    now = now_utc()
    first = now - timedelta(days=3)
    confirmed = now - timedelta(minutes=10)

    async def seed():
        async with client.app.state.session_factory() as session:
            await seed_incident_history(session, [
                dict(source="fixture", identity_key=key, route_no=route, message=message,
                     observed_at=at, collected_at=at)
                for key, route, message, at in (
                    ("ongoing", "0010", "첫 상태", first),
                    ("ongoing", "0010", "변경 상태", first + timedelta(hours=1)),
                    ("recent", "0010", "첫 상태", now - timedelta(hours=2)),
                    ("recent", "0010", "변경 상태", now - timedelta(hours=1)),
                    ("expired", "0010", "오래된 사건", first),
                    ("other-route", "0020", "다른 노선", now - timedelta(hours=1)),
                )
            ])
            await session.execute(update(HighwayIncident).where(
                HighwayIncident.identity_key == "ongoing",
            ).values(last_seen_at=confirmed))
            await session.commit()

    asyncio.run(seed())
    response = client.get("/v1/forest/statistics", params={"days": 1, "route_no": "0010"})
    assert response.status_code == 200
    row, = response.json()["incidents"]
    assert (row["route_no"], row["incidents"]) == ("0010", 2)
    assert datetime.fromisoformat(row["latest_observed_at"]) == confirmed


@pytest.mark.parametrize("params", [
    {"sources": ""}, {"sources": "a,,b"}, {"sources": "a, "},
    {"sources": ",".join(["a"] * 11)}, {"sources": "x" * 81},
    {"source": "a", "sources": "a,b"}, {"source": "", "sources": "a"},
    {"product_codes": ""}, {"product_codes": "B027,"},
    {"product_codes": ",".join(["B027"] * 6)}, {"product_codes": "x" * 21},
    {"product_code": "B027", "product_codes": "D047"},
])
def test_place_multi_filters_reject_ambiguous_or_unbounded_input(client, params):
    assert client.get("/v1/forest/features/places", params=params).status_code == 422


def test_stored_ferry_search_never_calls_provider_and_keeps_missing_distinct(client):
    today = to_seoul(now_utc()).date()

    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            for number in range(6):
                session.add(FerryPort(source="data_go_kr_maritime", port_id=f"P{number}", port_name=f"항구{number}", first_seen_at=now, last_seen_at=now))
            session.add_all([
                FerryTimetableSnapshot(source="data_go_kr_maritime", departure_port_id="P0", service_date=today, collected_at=now, items_json=[]),
                FerryTimetableSnapshot(source="data_go_kr_maritime", departure_port_id="P1", service_date=today, collected_at=now, items_json=[{"vessel_name": "테스트호", "departure_planned_time": "0900", "fare": "12000"}]),
            ])
            await session.commit()

    asyncio.run(seed())
    with patch("app.main.DataGoKrMaritimeClient", side_effect=AssertionError("저장 조회에서 provider 생성 금지")):
        for _ in range(3):
            response = client.get("/v1/forest/ports/timetables", params={"port_ids": "P0,P1,P2,P1", "date": today.isoformat()})
            assert response.status_code == 200
            body = response.json()
            assert body["missing_port_ids"] == ["P2"]
            rows = {item["port_id"]: item for item in body["items"]}
            assert rows["P0"]["items"] == []
            assert rows["P1"]["items"][0]["vessel_name"] == "테스트호"
            assert rows["P1"]["fetched_at"].endswith(("Z", "+00:00"))
        tomorrow = client.get("/v1/forest/ports/timetables", params={"port_ids": "P0", "date": (today + timedelta(days=9)).isoformat()})
        assert tomorrow.status_code == 200
        assert tomorrow.json()["missing_port_ids"] == ["P0"]
        for port_ids in [",,", "P0,P1,P2,P3,P4,P5", "x" * 121]:
            assert client.get("/v1/forest/ports/timetables", params={"port_ids": port_ids}).status_code == 422
        for offset in [-1, 10]:
            assert client.get("/v1/forest/ports/timetables", params={"port_ids": "P0", "date": (today + timedelta(days=offset)).isoformat()}).status_code == 422
        assert client.get("/v1/forest/ports/timetables?port_ids=unknown").status_code == 404
    assert client.get("/v1/forest/features/places?kind=ferry_port").json()["total"] == 0
    unlocated = client.get("/v1/forest/features/places?kind=ferry_port&include_unlocated=true").json()
    assert unlocated["total"] == 6
    assert all(row["latitude"] is None for row in unlocated["items"])
    assert client.get("/v1/forest/features/places?kind=ferry_port&include_unlocated=true&source=absent").json()["total"] == 0
    status = client.get("/v1/forest/providers")
    assert status.status_code == 200
    assert status.json()["ferry_expected_snapshots"] == 60
    assert status.json()["ferry_stored_snapshots"] == 2


def test_provider_status_does_not_confuse_enabled_or_shared_job_with_success(client):
    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            session.add(CollectionRun(trigger="dagster_airport", status="success", started_at=now, finished_at=now))
            session.add(CollectionRun(trigger="dagster_rail", status="failed", started_at=now, finished_at=now, error_message="secret-provider-key"))
            session.add(CollectionRun(trigger="forest_dagster_highway", status="partial_success", started_at=now, finished_at=now))
            session.add(ForestCollectionState(source="krex_traffic_flow", last_started_at=now, last_success_at=now, updated_at=now))
            session.add(ForestCollectionState(source="krex_traffic_incident", last_started_at=now, last_error="secret-failed", updated_at=now))
            await session.commit()
    asyncio.run(seed())
    client.app.state.settings.data_go_kr_service_key = "test-key"
    client.app.state.settings.rail_reference_collection_enabled = True
    client.app.state.settings.kex_ex_api_key = "test-key"
    client.app.state.settings.forest_collection_enabled = True
    response = client.get("/v1/forest/providers")
    assert response.status_code == 200
    rows = {row["source"]: row for row in response.json()["items"]}
    assert rows["kac_parking"]["status"] == "shared_job_success"
    assert rows["kric_public_file"]["status"] == "failed"
    assert rows["kric_public_file"]["error_code"] == "collection_failed"
    assert rows["kric_timetable"]["mode"] == "scheduled"
    assert rows["kric_timetable"]["enabled"] is False
    assert rows["bus_timetable"]["mode"] == "on_demand"
    assert rows["krex_traffic_flow"]["status"] == "success"
    assert rows["krex_traffic_flow"]["job_status"] == "partial_success"
    assert rows["krex_traffic_incident"]["status"] == "failed"
    # 최신 유가는 원본과 같은 트랜잭션에서 갱신돼 별도 읽기 모델 상태 행이 없다(0022).
    assert "fuel_latest_prices" not in rows
    assert "test-key" not in response.text
    assert "secret-provider-key" not in response.text


def test_bus_terminal_map_uses_only_verified_coordinates_and_preserves_code(client):
    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            session.add(BusTerminalReference(source="data_go_kr_tago", service_type="intercity",
                terminal_id="NAI2551901", terminal_name="강릉", city_name="강원도",
                longitude=128.8788, latitude=37.7546, location_source="vworld_place",
                first_seen_at=now, last_seen_at=now))
            session.add(BusTerminalReference(source="data_go_kr_tago", service_type="express",
                terminal_id="NAEK200", terminal_name="강릉", city_name=None,
                first_seen_at=now, last_seen_at=now))
            await session.commit()

    asyncio.run(seed())
    located = client.get("/v1/forest/features/places", params={"kind": "bus_terminal"})
    assert located.status_code == 200
    assert located.json()["total"] == 1
    assert located.json()["items"][0]["provider_id"] == "NAI2551901"
    assert located.json()["items"][0]["location_source"] == "vworld_place"
    all_rows = client.get("/v1/forest/features/places", params={
        "kind": "bus_terminal", "include_unlocated": True, "query": "강릉"})
    assert all_rows.status_code == 200
    assert {row["provider_id"] for row in all_rows.json()["items"]} == {"NAI2551901", "NAEK200"}
    assert client.get("/v1/forest/features/places", params={
        "kind": "bus_terminal", "min_longitude": 128, "max_longitude": 129,
        "min_latitude": 37, "max_latitude": 38}).json()["total"] == 1
    terminals = client.get("/v1/forest/bus/terminals?service_type=intercity").json()["items"]
    assert terminals[0]["longitude"] == 128.8788


def test_kakao_port_position_is_labeled_as_facility_not_unverified(client):
    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            session.add(FerryPort(source="data_go_kr_maritime", port_id="SEA22010",
                port_name="대천", longitude=126.5, latitude=36.3,
                location_source="kakao_place", first_seen_at=now, last_seen_at=now))
            await session.commit()

    asyncio.run(seed())
    places = client.get("/v1/forest/features/places", params={"kind": "ferry_port"}).json()
    assert places["total"] == 1
    assert places["items"][0]["location_source"] == "kakao_place"
    assert places["items"][0]["subtitle"] == "지도 시설 위치 · 승선 장소 확인 필요"


def test_same_name_ferry_ports_keep_distinct_codes_and_timetables(client):
    today = to_seoul(now_utc()).date()

    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            for code, vessel in [("SEA10070", "첫째호"), ("SEA96540", "둘째호")]:
                session.add(FerryPort(source="data_go_kr_maritime", port_id=code,
                    port_name="육도", first_seen_at=now, last_seen_at=now))
                session.add(FerryTimetableSnapshot(source="data_go_kr_maritime",
                    departure_port_id=code, service_date=today, collected_at=now,
                    items_json=[{"vessel_name": vessel, "departure_port_name": "육도"}]))
            await session.commit()

    asyncio.run(seed())
    with patch("app.main.DataGoKrMaritimeClient", side_effect=AssertionError("외부 호출 금지")):
        places = client.get("/v1/forest/features/places", params={
            "kind": "ferry_port", "include_unlocated": True, "query": "육도"}).json()
        assert {row["provider_id"] for row in places["items"]} == {"SEA10070", "SEA96540"}
        for code, vessel in [("SEA10070", "첫째호"), ("SEA96540", "둘째호")]:
            for path, params in [
                ("/v1/forest/ports/timetables", {"port_ids": code}),
                (f"/v1/forest/ports/{code}/timetable", {}),
            ]:
                response = client.get(path, params=params)
                assert response.status_code == 200
                row = response.json()["items"][0] if "port_ids" in params else response.json()
                assert (row["port_id"], row["port_name"]) == (code, "육도")
                assert row["items"][0]["vessel_name"] == vessel
        assert client.get("/v1/forest/ports/timetables?port_ids=육도").status_code == 404


def test_place_sources_survive_response_limit_and_empty_bounds(client):
    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            for number, source in enumerate(["source_one", "source_two"]):
                session.add(FerryPort(source=source, port_id=f"S{number}", port_name=f"출처항{number}", longitude=127, latitude=37, first_seen_at=now, last_seen_at=now))
            await session.commit()
    asyncio.run(seed())
    for extra in ["limit=1", "min_longitude=129&max_longitude=130&min_latitude=35&max_latitude=36"]:
        response = client.get(f"/v1/forest/features/places?kind=ferry_port&{extra}")
        assert response.status_code == 200
        body = response.json()
        assert set(body["available_sources"]) == {"source_one", "source_two"}
        assert len(body["items"]) <= 1
    airport = client.get("/v1/forest/features/places?kind=airport&query=GMP")
    assert airport.status_code == 200
    assert any(row["provider_id"] == "GMP" for row in airport.json()["items"])


@pytest.mark.parametrize("extra_error,airport_failed", [(None, False), ("kac_fee GMP: KrairportRateLimitError", True)])
def test_provider_status_shows_isolation_only_runs_as_partial_success(client, extra_error, airport_failed):
    """#263 후속: 무효 원천 행만 격리한 부분 성공은 공항·고속도로 모두 "부분 성공(격리 N건)"이다.

    격리가 늘 남는 행 하나 때문에 공동 job의 공항 원천이 계속 `collection_failed`로 보이지 않게 하고, 고속도로는
    원천 상태가 성공이어도 최근 실행의 격리 건수를 보인다. 격리 말고 다른 오류가 섞이면 공항은 지금처럼 실패다.
    """
    from app.services.forest_collection import isolated_rows_message

    airport_lines = [isolated_rows_message("kac_parking", 25, 1)] + ([extra_error] if extra_error else [])

    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            session.add(CollectionRun(trigger="dagster_airport", status="partial_success", started_at=now, finished_at=now,
                                      error_message="\n".join(airport_lines)))
            session.add(CollectionRun(trigger="forest_dagster_highway", status="partial_success", started_at=now,
                                      finished_at=now, error_message=isolated_rows_message("krex_traffic_flow", 8251, 3)))
            session.add(ForestCollectionState(source="krex_traffic_flow", last_started_at=now, last_success_at=now, updated_at=now))
            session.add(ForestCollectionState(source="krex_traffic_incident", last_started_at=now, last_success_at=now, updated_at=now))
            await session.commit()
    asyncio.run(seed())
    settings = client.app.state.settings
    settings.data_go_kr_service_key = "test-key"
    settings.kex_ex_api_key = "test-key"
    settings.forest_collection_enabled = True
    settings.enable_incheon_collection = True
    rows = {row["source"]: row for row in client.get("/v1/forest/providers").json()["items"]}
    if airport_failed:
        # 격리 말고 다른 오류(요금 429)가 섞이면 지금처럼 실패 표시다(상태는 job 상태 그대로, 오류 코드).
        assert rows["kac_parking"]["status"] == "shared_job_partial_success"
        assert rows["kac_parking"]["error_code"] == "collection_failed" and rows["kac_parking"]["isolated_rows"] is None
        assert rows["kac_parking"]["job_isolated_rows"] is None and rows["kac_parking"]["last_success_at"] is None
    else:
        assert rows["kac_parking"]["status"] == "shared_job_partial_success"
        assert rows["kac_parking"]["error_code"] is None and rows["kac_parking"]["isolated_rows"] == 1
        assert rows["kac_parking"]["job_isolated_rows"] == 1
        # 격리만 있는 실행은 정상 행을 저장했으므로 공동 job의 최근 성공 시각도 그 실행으로 앞선다.
        assert rows["kac_parking"]["last_success_at"] is not None
        assert rows["incheon_parking"]["status"] == "shared_job_success"
        assert rows["incheon_parking"]["isolated_rows"] is None
    assert rows["krex_traffic_flow"]["status"] == "partial_success"
    assert rows["krex_traffic_flow"]["isolated_rows"] == 3 and rows["krex_traffic_flow"]["error_code"] is None
    assert rows["krex_traffic_incident"]["job_isolated_rows"] == 3
    assert rows["krex_traffic_incident"]["status"] == "success" and rows["krex_traffic_incident"]["isolated_rows"] is None
