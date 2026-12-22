"""현재 상태 직접 조회의 인증 경계와 저장 장소 호환 회귀."""

from datetime import timedelta
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from test_forest_valkey import Memory
from test_service_exports import HEADERS, OPINET_SOURCE, _run, _seed_fuel_station, _set_state, export_client  # noqa: F401

from app.core.time_utils import now_utc
from app.main import _log_target
from app.services.forest_valkey import Store
from app.forest_index import Index
from app.forest_records import coordinate

ROOT = "/v1/service/forest"
FUEL = ROOT + "/fuel-stations"
KEY = "f_global_p_a4bf259baa088cf8"


def test_read_gate_before_body_and_status(export_client):
    client = export_client
    assert client.post(FUEL + "/near-batch", content=b"{").status_code == 404
    assert client.get(ROOT + "/rest-areas").status_code == 404
    assert _log_target(FUEL + "/abc/price-history?cursor=test") == ROOT + "/{resource}"
    result = client.get(ROOT + "/status", headers=HEADERS).json()["data"]
    assert len(result["datasets"]) == 1
    assert not any(dataset["loaded"] for dataset in result["datasets"])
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
