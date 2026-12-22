"""직접 교통 조회의 인증 경계와 저장 장소 호환 회귀."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from test_forest_valkey import Memory
from test_service_exports import (
    HEADERS,
    INCIDENT_SOURCE,
    OPINET_SOURCE,
    FakeKrex,
    IncidentProvider,
    RestAreaCollectionService,
    _fuel,
    _incident,
    _rest_area,
    _run,
    _seed_fuel_station,
    _set_state,
    export_client,
)

from app.core.time_utils import now_utc
from app.main import _ev_log_target
from app.services.forest_valkey import Store
from app.forest_index import Index
from app.forest_records import coordinate

ROOT = "/v1/service/forest"
FUEL = ROOT + "/fuel-stations"
KEY = "f_global_p_a4bf259baa088cf8"


def test_read_gate_before_body_and_status(export_client):
    client = export_client
    assert client.post(FUEL + "/near-batch", content=b"{").status_code == 404
    assert client.get(ROOT + "/airports").status_code == 404
    assert _ev_log_target(FUEL + "/abc/price-history?cursor=test") == ROOT + "/{resource}"
    result = client.get(ROOT + "/status", headers=HEADERS).json()["data"]
    assert len(result["datasets"]) == 6
    assert not result["datasets"][0]["loaded"]
    assert result["datasets"][-1]["freshness"]["item_count"] > 0
    unloaded = client.get(FUEL, headers=HEADERS)
    assert unloaded.status_code == 503 and unloaded.json()["code"] == "FOREST_STATE_NOT_LOADED"
    assert (
        client.post(FUEL + "/near-batch", headers=HEADERS, json={"points": [], "radius_m": 1000}).status_code
        == 422
    )
    invalid = client.get(FUEL + "?lat=35", headers=HEADERS)
    assert invalid.status_code == 422 and invalid.json()["code"] == "VALIDATION_ERROR"
    malformed = client.post(FUEL + "/near-batch", headers=HEADERS, content=b'{"lat":NaN}')
    assert malformed.status_code == 422 and "NaN" not in malformed.text


def test_airport_cursor_and_detail(export_client):
    path = ROOT + "/airports"
    first = export_client.get(path + "?limit=1", headers=HEADERS).json()
    cursor = first["meta"]["page"]["next_cursor"]
    assert cursor
    second = export_client.get(path, params={"cursor": cursor}, headers=HEADERS).json()["data"]
    item = first["data"]["items"][0]
    assert item not in second["items"]
    assert export_client.get(path + "/" + item["feature_id"], headers=HEADERS).json()["data"]["item"] == item
    assert export_client.get(path + "/missing", headers=HEADERS).json()["code"] == "NOT_FOUND"


def test_fuel_current_and_history(export_client):
    seen = now_utc() - timedelta(minutes=2)

    async def seed(session):
        await _seed_fuel_station(session, seen_at=seen)
        await _set_state(session, OPINET_SOURCE, last_success_at=seen)

    _run(export_client, seed)
    memory = Memory()
    export_client.app.state.forest_store = Store(memory, b"fixture")
    body = {"points": [{"lon": 127, "lat": 37.5}, {"lon": 127.001, "lat": 37.5}], "radius_m": 10050}
    response = export_client.post(FUEL + "/near-batch", headers=HEADERS, json=body)
    assert response.status_code == 200
    data = response.json()["data"]
    (item,) = data["items"]
    assert item["feature_id"] == KEY and item["distance_m"] == 0 and item["category"] == "06020000"
    assert item["prices"][0]["price"] == 1700 and "raw" not in item and "_id" not in item
    empty = export_client.get(
        FUEL + "?min_lon=126&max_lon=126.1&min_lat=37&max_lat=38", headers=HEADERS
    ).json()
    assert (
        empty["data"]["items"] == []
        and empty["data"]["freshness"]["generation"] == data["freshness"]["generation"]
    )
    path = FUEL + "/" + KEY
    assert export_client.get(path, headers=HEADERS).json()["data"]["item"]["natural_key"] == "A0000001"
    history = export_client.get(path + "/price-history?product_code=B027", headers=HEADERS).json()["data"]
    assert memory.calls >= 3 and len(memory.data) == 1
    assert not any(b"A0000001" in value or b"37.5" in value for value in memory.data.values())
    export_client.app.state.forest_store = None
    assert history["current_prices"] == item["prices"]
    assert history["history"]["items"][0]["price"] == 1700

    async def stale(session):
        await _set_state(session, OPINET_SOURCE, last_success_at=seen - timedelta(days=3))

    _run(export_client, stale)
    changed = export_client.get(FUEL, headers=HEADERS).json()["data"]["freshness"]
    assert changed["stale"] and changed["generation"] != data["freshness"]["generation"]


def test_incident_batch_and_detail(export_client):
    service = export_client.app.state.forest_collection_service
    provider = IncidentProvider()
    service.provider = provider
    provider.incidents = [_incident(1, "서울IC")]

    async def collect(session):
        await _set_state(session, INCIDENT_SOURCE, next_due_at=None)
        return await service.collect(session, scope="highway", trigger="export_test")

    assert _run(export_client, collect)["status"] == "success"
    path = ROOT + "/highway-incidents"
    (item,) = export_client.get(path, headers=HEADERS).json()["data"]["items"]
    assert item["natural_key"] == "2026.10.02::09:00:01::0010::부산방향::서울ic::03"
    assert export_client.get(path + "/" + item["feature_id"], headers=HEADERS).json()["data"]["item"] == item
    body = {"points": [item["coord"]] * 60, "radius_m": 50000}
    assert (
        len(export_client.post(path + "/near-batch", headers=HEADERS, json=body).json()["data"]["items"]) == 1
    )
    body["points"].append(item["coord"])
    assert export_client.post(path + "/near-batch", headers=HEADERS, json=body).status_code == 422


def test_partial_incident_identity_collision(export_client):
    from kortravelcommon.feature.markers import HIGHWAY_INCIDENT

    from app.services.forest_collection import _incident_identity
    from app.forest_records import incidents

    service = export_client.app.state.forest_collection_service
    provider = IncidentProvider()
    service.provider = provider
    path = ROOT + "/highway-incidents"
    first, second = [
        _incident(n, "서울IC").model_copy(update={
            "occurred_time": None, "latitude": 37.5, "message": f"{n}차로 작업",
        })
        for n in (1, 2)
    ]
    third = _incident(3, "수원IC")

    async def collect(session):
        await _set_state(session, INCIDENT_SOURCE, next_due_at=None)
        return await service.collect(session, scope="highway", trigger="export_test")

    def publish(*rows):
        provider.incidents = list(rows)
        assert _run(export_client, collect)["status"] == "success"
        response = export_client.get(path, headers=HEADERS)
        assert response.status_code == 200
        items = response.json()["data"]["items"]
        assert len(items) == len(rows)
        assert all(HIGHWAY_INCIDENT.matches(x["natural_key"], x) for x in items)
        return {x["message"]: x for x in items}

    old = publish(first, third)
    legacy = "f_global_n_611e651444f64179"
    assert old[first.message]["feature_id"] == legacy
    cursor = export_client.get(path + "?limit=1", headers=HEADERS).json()["meta"]["page"]["next_cursor"]
    assert cursor
    both = publish(first, second, third)
    assert both[third.message] == old[third.message]
    reversed_rows = [
        SimpleNamespace(**r.model_dump(), identity_key=_incident_identity(r)) for r in (third, second, first)
    ]
    for projected in incidents(reversed_rows):
        assert projected["feature_id"] == both[projected["message"]]["feature_id"]
    assert export_client.get(path, headers=HEADERS, params={"cursor": cursor}).status_code == 409
    assert export_client.get(path + "/" + legacy, headers=HEADERS).status_code == 404
    ids = set()
    for row in (first, second):
        item = both[row.message]
        ids.add(item["feature_id"])
        assert item["natural_key"].startswith("identity::")
        detail = export_client.get(path + "/" + item["feature_id"], headers=HEADERS)
        assert detail.json()["data"]["item"] == item
    body = {"points": [{"lon": 127, "lat": 37.5}], "radius_m": 1000}
    near = export_client.post(path + "/near-batch", headers=HEADERS, json=body).json()["data"]["items"]
    assert len(near) == len(ids) == 2 and {x["feature_id"] for x in near} == ids
    assert publish(third, second, first) == both
    assert publish(third, first) == old


def test_rest_alias_and_fuel_state(export_client):
    settings = export_client.app.state.settings
    settings.rest_area_collection_enabled = True
    settings.data_go_kr_service_key = settings.kex_ex_api_key = "fixture"
    fake = FakeKrex([_rest_area("행담도휴게소")], [_fuel("A00001", 1700)])
    service = RestAreaCollectionService(settings, client_factory=lambda **_: fake)
    _run(export_client, service.collect_references)
    _run(export_client, service.collect_fuel_prices)
    path = ROOT + "/rest-areas"
    data = export_client.get(path, headers=HEADERS).json()["data"]
    assert data["fuel_price_freshness"]["item_count"] == 1
    (item,) = data["items"]
    alias = "f_global_p_f5998b08d219fe47"
    assert item["feature_id"] != alias
    detail = export_client.get(path + "/" + alias, headers=HEADERS).json()["data"]
    assert detail["item"]["feature_id"] == alias and detail["food_freshness"] is None


def test_index_generation_and_bounds():
    rows = [dict(feature_id=k, coord=None) for k in ("a", "b")]
    _, _, cursor = Index("a", 1, rows).listing((1, None, None))
    for dataset, code in (("a", 409), ("b", 422)):
        with pytest.raises(HTTPException) as error:
            Index(dataset, 2, rows).listing((1, cursor, None))
        assert error.value.status_code == code
    with pytest.raises(ValueError):
        Index("a", 1, rows * 2)
    assert coordinate(SimpleNamespace(longitude=120, latitude=30)) == dict(lon=120, lat=30)
    for bad in (True, 119.999, float("nan"), "127"):
        assert coordinate(SimpleNamespace(longitude=bad, latitude=37)) is None
