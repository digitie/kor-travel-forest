"""여행 UI용 읽기 계약: 누락/빈 응답 구분, 다중 선택, 제공자 호출 금지."""
import asyncio
import pytest
from datetime import timedelta
from unittest.mock import patch

from incident_fixtures import seed_incident_history

from app.core.time_utils import now_utc
from app.models import CollectionRun, FuelStation, HighwayIncidentSnapshot, RestAreaReference, ForestCollectionState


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


def test_place_sources_survive_response_limit_and_empty_bounds(client):
    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            for number, source in enumerate(["source_one", "source_two"]):
                session.add(FuelStation(source=source, identity_key=f"S{number}", name=f"출처 주유소{number}",
                    address="원천 주소", longitude=127, latitude=37, query_level="sigungu",
                    sido_value="11", sido_name="서울", sigungu_value="11000", sigungu_name="종로구",
                    source_kinds=[], first_seen_at=now, last_seen_at=now))
            await session.commit()
    asyncio.run(seed())
    for extra in ["limit=1", "min_longitude=129&max_longitude=130&min_latitude=35&max_latitude=36"]:
        response = client.get(f"/v1/forest/features/places?kind=fuel_station&{extra}")
        assert response.status_code == 200
        body = response.json()
        assert set(body["available_sources"]) == {"source_one", "source_two"}
        assert len(body["items"]) <= 1


def test_provider_status_shows_isolation_only_runs_as_partial_success(client):
    """무효 원천 행만 격리한 고속도로 부분 성공은 "부분 성공(격리 N건)"이고 같은 job의 다른 원천은 성공이다."""
    from app.services.forest_collection import isolated_rows_message

    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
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
    rows = {row["source"]: row for row in client.get("/v1/forest/providers").json()["items"]}
    assert rows["krex_traffic_flow"]["status"] == "partial_success"
    assert rows["krex_traffic_flow"]["isolated_rows"] == 3 and rows["krex_traffic_flow"]["error_code"] is None
    assert rows["krex_traffic_incident"]["job_isolated_rows"] == 3
    assert rows["krex_traffic_incident"]["status"] == "success" and rows["krex_traffic_incident"]["isolated_rows"] is None
