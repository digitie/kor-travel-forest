"""전기차 충전소 공개 조회와 Map 공급 계약. 외부 연결 없이 게시본으로 검증한다."""

import asyncio
from datetime import timedelta

import httpx
import pytest

from app.core.time_utils import now_utc
from app.mobility import publish
from app.models import MobilityRecord

PUBLIC = "/v1/forest/ev/stations"


def example(sid="A01", *, located=True):
    return dict(
        provider_id=sid, name="시청_" + sid, address="중앙로 100%", operator="공단", hours="24시간",
        latitude=37.5 if located else None, longitude=127.1 if located else None,
        raw={"key": "숨김"}, phone="숨김", note="숨김", available=99,
        chargers=[
            dict(id="01", kind="04", kw=100, status="2", updated="20261221160000", raw="숨김"),
            dict(id="02", kind=None, kw=None, status="2", updated="20261301000000", phone="숨김"),
        ],
    )


def save(client, *rows, at=None):
    async def run():
        async with client.app.state.session_factory.begin() as session:
            await publish(session, "ev", list(rows), at or now_utc())

    asyncio.run(run())


def test_ev_read_only_contract(client, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("조회 중 외부 호출")

    monkeypatch.setattr(httpx.AsyncClient, "send", forbidden)
    for path in (PUBLIC, PUBLIC + "/A01"):
        missing = client.get(path)
        assert missing.status_code == 503 and missing.json()["code"] == "EXPORT_NO_HISTORY"
    save(client, example(), example("B", located=False))
    page = client.get(PUBLIC, params={"limit": 1}).json()
    assert page["has_more"] and page["collected_at"].endswith("Z")
    item, = page["items"]
    assert item == dict(
        station_id="A01", provider_id="A01", name="시청_A01", address="중앙로 100%", operator="공단",
        hours="24시간", latitude=37.5, longitude=127.1, total=2, max_kw=100, available=1,
        chargers=[
            dict(id="01", kind="04", kw=100, status="2", updated="20261221160000"),
            dict(id="02", kind=None, kw=None, status=None, updated=None),
        ],
    )
    pin = {"generation": page["generation"]}
    assert client.get(PUBLIC + "/A01", params=pin).json() == dict(item=item, collected_at=page["collected_at"], **pin)
    assert client.get(PUBLIC + "/unknown").status_code == 404
    second = client.get(PUBLIC, params=dict(pin, offset=1)).json()
    assert not second["has_more"] and second["items"][0]["latitude"] is None
    for path in (PUBLIC, "/v1/forest/mobility/ev"):
        assert "숨김" not in client.get(path).text
        assert client.get(path, params={"q": "숨김"}).json()["items"] == []
        assert client.get(path, params={"q": "시청_A01"}).json()["items"][0]["provider_id"] == "A01"
    for q in ("공단", "중앙로", "100%", "시청_"):
        assert len(client.get(PUBLIC, params={"q": q}).json()["items"]) == 2
    for q in ("시청%", "시청__", "없는 이름"):
        assert client.get(PUBLIC, params={"q": q}).json()["items"] == []
    save(client, example("B"), example())
    for path in (PUBLIC, PUBLIC + "/A01"):
        assert client.get(path, params=pin).status_code == 409
    assert client.get(PUBLIC + "/A01").json()["item"] == item


def test_ev_bounds(client):
    save(client, example(), example("B", located=False), dict(example("C"), longitude=128))
    box = dict(min_longitude=127.1, min_latitude=37, max_longitude=127.9, max_latitude=37.5)
    assert [r["station_id"] for r in client.get(PUBLIC, params=box).json()["items"]] == ["A01"]
    assert not client.get(PUBLIC, params=dict(box, q="B")).json()["items"]
    for bad in (dict(min_longitude=125), dict(box, min_latitude=39), dict(box, max_longitude=181),
                dict(box, min_latitude="nan"), dict(q="a" * 101), dict(limit=1001), dict(offset=-1),
                dict(generation="bad"), dict(q="a\0b")):
        assert client.get(PUBLIC, params=bad).status_code == 422


def test_ev_missing_head_is_not_no_history(client):
    async def run():
        async with client.app.state.session_factory.begin() as session:
            session.add(MobilityRecord(dataset="ev", ordinal=1, collected_at=now_utc(), payload=example(), search_text=""))

    asyncio.run(run())
    response = client.get(PUBLIC)
    assert response.status_code == 503 and response.json()["code"] == "EXPORT_SOURCE_INCONSISTENT"


EXPORT = "/v1/service/exports/ev-stations"
HEADERS = {"X-Kor-Travel-Forest-Service-Token": "x" * 40}


@pytest.fixture
def map_client(test_settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    test_settings.forest_service_export_token = "x" * 40
    with TestClient(create_app(test_settings), client=("127.0.0.1", 50000)) as client:
        yield client


def test_ev_map_pages(map_client):
    """Map _iter_forest_export가 읽는 페이지·세대·자연키 계약."""
    client = map_client
    missing = client.get(EXPORT, headers=HEADERS)
    assert missing.status_code == 503 and missing.json()["code"] == "EXPORT_NO_HISTORY"
    assert missing.headers["Retry-After"]
    save(client, example(), example("B", located=False))
    first = client.get(EXPORT, params={"limit": 1}, headers=HEADERS)
    assert first.status_code == 200
    page = first.json()
    assert page["has_more"] is True and page["next_cursor"]
    assert page["collection"] == {
        "source": "keco_ev", "failed": False, "stale": False,
        "last_success_at": page["collected_at"], "full_collected_at": page["collected_at"],
    }
    public = client.get(PUBLIC).json()
    assert page["generation"] == public["generation"]
    assert page["items"] == [dict(public["items"][0], natural_key="A01", source="keco_ev")]
    cursor = {"cursor": page["next_cursor"]}
    second = client.get(EXPORT, params=cursor, headers=HEADERS).json()
    assert second["collection"] == page["collection"]
    assert second["items"] == [dict(public["items"][1], natural_key="B", source="keco_ev")]
    assert second["has_more"] is False and second["next_cursor"] is None
    for bad in ("", "1", "bogus", page["generation"] + ".2147483648", page["generation"] + ".3"):
        assert client.get(EXPORT, params={"cursor": bad}, headers=HEADERS).status_code == 422
    assert client.get(EXPORT, params={"limit": 1001}, headers=HEADERS).status_code == 422
    save(client, example("B"), example("A01"))
    assert client.get(EXPORT, params=cursor, headers=HEADERS).status_code == 409
    assert "숨김" not in client.get("/v1/service/exports/mobility/ev", headers=HEADERS).text


def test_ev_export_stale_and_gap(map_client):
    from sqlalchemy import delete

    client = map_client
    save(client, dict(example(), full_collected_at=(now_utc() - timedelta(days=94)).isoformat()))
    assert client.get(PUBLIC).status_code == 200
    stale = client.get(EXPORT, headers=HEADERS)
    assert stale.status_code == 503 and stale.json()["code"] == "EXPORT_SOURCE_NOT_CURRENT"
    save(client, example(), example("B"), example("C"))

    async def corrupt():
        async with client.app.state.session_factory.begin() as session:
            await session.execute(delete(MobilityRecord).where(
                MobilityRecord.dataset == "ev", MobilityRecord.ordinal == 1,
            ))

    asyncio.run(corrupt())
    gap = client.get(EXPORT, params={"limit": 1}, headers=HEADERS)
    assert gap.status_code == 503 and gap.json()["code"] == "EXPORT_SOURCE_INCONSISTENT"


@pytest.mark.parametrize("total", [2, 3])
def test_ev_refuses_incomplete_generation(client, monkeypatch, total):
    from app.services.mobility_collection import collect

    save(client, example())
    before = client.get(PUBLIC).json()

    async def response(self, url, params):
        page = params["pageNo"]
        return httpx.Response(200, request=httpx.Request("GET", url), text=f"""
            <response><resultCode>00</resultCode><pageNo>{page}</pageNo>
            <totalCount>{total if page == 1 else 2}</totalCount>
            <item><statId>S</statId><statNm>시청</statNm><chgerId>01</chgerId></item></response>""")

    monkeypatch.setattr(httpx.AsyncClient, "get", response)
    with pytest.raises(ValueError, match="중복" if total == 2 else "총건수"):
        asyncio.run(collect(client.app.state.session_factory, "ev", "fixture"))
    assert client.get(PUBLIC).json() == before


def test_ev_publication_through_export(map_client, monkeypatch):
    """전량과 상태 증분의 시각을 구분하고 잘못된 신규 원장은 게시하지 않는다."""
    from app.services.mobility_collection import collect

    client = map_client
    calls = []
    values = {"statId": "S01", "chgerId": "01", "chgerType": "02", "stat": "2", "statUpdDt": "20261221090000"}

    async def response(self, url, params):
        calls.append(url.rsplit("/", 1)[1])
        fields = "".join(f"<{k}>{v}</{k}>" for k, v in values.items())
        return httpx.Response(200, request=httpx.Request("GET", url), text=f"""
            <response><resultCode>00</resultCode><pageNo>1</pageNo><totalCount>1</totalCount>
            <item>{fields}<statNm>시청</statNm><useTime>야간</useTime><output>50</output>
            <busiCall>숨김</busiCall><raw>숨김</raw></item></response>""")

    monkeypatch.setattr(httpx.AsyncClient, "get", response)
    factory = client.app.state.session_factory
    assert asyncio.run(collect(factory, "ev", "fixture")) == 1
    first = client.get(EXPORT, headers=HEADERS)
    assert "숨김" not in first.text
    assert first.json()["items"][0]["available"] == 1
    assert client.get("/v1/forest/mobility/ev", params={"q": "야간"}).json()["items"]
    values.update(stat="3", statUpdDt="20261221090100")
    assert asyncio.run(collect(factory, "ev", "fixture", incremental=True)) == 1
    second = client.get(EXPORT, headers=HEADERS).json()
    assert second["generation"] != first.json()["generation"]
    assert second["collection"]["full_collected_at"] == first.json()["collected_at"]
    assert second["items"][0]["available"] == 0
    assert second["items"][0]["chargers"][0]["updated"] == values["statUpdDt"]
    assert calls == ["getChargerInfo", "getChargerStatus"]
    for key in ("statId", "chgerId", "stat", "chgerType"):
        with monkeypatch.context() as changes:
            changes.setitem(values, key, "잘못된/값")
            with pytest.raises(ValueError, match="충전기"):
                asyncio.run(collect(factory, "ev", "fixture"))
    with monkeypatch.context() as changes:
        changes.setitem(values, "stat", "잘못된 상태")
        with pytest.raises(ValueError, match="충전기 상태"):
            asyncio.run(collect(factory, "ev", "fixture", incremental=True))
    assert client.get(PUBLIC).json()["generation"] == second["generation"]


@pytest.mark.parametrize("size,changed", [(1, False), (1, True), (2, False), (2, True)])
def test_ev_legacy_delta_does_not_refresh_full_age(map_client, size, changed):
    from app.services.ev_collection import apply_delta

    client = map_client
    old = now_utc() - timedelta(days=95)
    save(client, *[example(str(i)) for i in range(size)], at=old)
    expected = "EXPORT_SOURCE_INCONSISTENT" if size == 1 else "EXPORT_SOURCE_NOT_CURRENT"
    assert client.get(EXPORT, headers=HEADERS).json()["code"] == expected
    delta = {"0": {"01": dict(status="3", updated="20261222160000")}} if changed else {}
    assert asyncio.run(apply_delta(client.app.state.session_factory, delta, now_utc())) == int(changed)
    assert client.get(PUBLIC).json()["items"][0]["available"] == int(not changed)
    old_export = client.get(EXPORT, headers=HEADERS)
    assert old_export.status_code == 503 and old_export.json()["code"] == expected

    async def head():
        async with client.app.state.session_factory() as session:
            return (await session.get(MobilityRecord, ("ev", 0))).payload

    assert asyncio.run(head()).get("full_collected_at") == (old.isoformat() if size > 1 else None)


def test_ev_legacy_already_updated_and_boundary(map_client, monkeypatch):
    from app.core.time_utils import serialize_utc
    from sqlalchemy import update

    client = map_client
    now = now_utc()
    at = now - timedelta(days=93)
    save(client, example(), example("B"), example("C"), at=at)

    async def change(ordinal):
        async with client.app.state.session_factory.begin() as session:
            await session.execute(update(MobilityRecord).where(
                MobilityRecord.dataset == "ev", MobilityRecord.ordinal == ordinal,
            ).values(collected_at=now))

    asyncio.run(change(0))
    monkeypatch.setattr("app.service_exports.now_utc", lambda: now)
    page = client.get(EXPORT, headers=HEADERS).json()
    assert page["collection"]["full_collected_at"] == serialize_utc(at).isoformat().replace("+00:00", "Z")
    monkeypatch.setattr("app.service_exports.now_utc", lambda: now + timedelta(microseconds=1))
    assert client.get(EXPORT, headers=HEADERS).json()["code"] == "EXPORT_SOURCE_NOT_CURRENT"
    asyncio.run(change(2))
    assert client.get(EXPORT, headers=HEADERS).json()["code"] == "EXPORT_SOURCE_INCONSISTENT"


def test_ev_duplicate_across_pages_and_missing_tail(map_client):
    client = map_client
    save(client, example(), example("B"), example())
    for path, headers in ((PUBLIC, {}), (PUBLIC + "/A01", {}), (EXPORT, HEADERS)):
        resp = client.get(path, params={"limit": 1}, headers=headers)
        assert resp.status_code == 503 and resp.json()["code"] == "EXPORT_SOURCE_INCONSISTENT"
    save(client, dict(example(), full_count=3, full_collected_at=now_utc().isoformat()), example("B"))
    page = client.get(EXPORT, params={"limit": 1}, headers=HEADERS).json()
    end = client.get(EXPORT, params={"cursor": page["next_cursor"]}, headers=HEADERS)
    assert end.status_code == 503 and end.json()["code"] == "EXPORT_SOURCE_INCONSISTENT"


def test_ev_invalid_delta_rolls_back_legacy_metadata(client):
    from app.services.ev_collection import apply_delta

    save(client, example(), example("B"))
    factory = client.app.state.session_factory
    before = client.get(PUBLIC).json()
    delta = {"A01": {"01": dict(updated="20261222160000", status="bad")}}
    with pytest.raises(ValueError, match="상태 코드"):
        asyncio.run(apply_delta(factory, delta, now_utc()))
    assert client.get(PUBLIC).json() == before

    async def check():
        async with factory() as session:
            row = await session.get(MobilityRecord, ("ev", 0))
            assert "full_collected_at" not in row.payload

    asyncio.run(check())


def test_shared_station_projection(map_client):
    from app.services.forest_valkey import Store
    from test_forest_valkey import Memory

    client = map_client
    memory = Memory()
    client.app.state.forest_store = Store(memory, b"fixture")
    save(client, example(), example("B", located=False))
    assert client.get(EXPORT).status_code != 200 and not memory.data
    params = dict(q="중앙로 100%", min_longitude=127.1, max_longitude=127.1, min_latitude=37.5, max_latitude=37.5)
    first = client.get(PUBLIC, params=params).json()
    item, = first["items"]
    assert len(memory.data) == 1
    raw = b"".join(memory.data) + b"".join(memory.data.values())
    for value in ("숨김", "중앙로", "A01", "127.1", "37.5"):
        assert value.encode() not in raw
    calls = memory.calls
    assert client.get(PUBLIC + "/A01").json()["item"] == item
    assert memory.calls == calls + 1
    page = client.get(EXPORT, headers=HEADERS).json()
    assert page["items"][0] == dict(item, natural_key="A01", source="keco_ev")
    assert len(memory.data) == 2
    for key in memory.data:
        memory.data[key] = b"invalid"
    assert client.get(PUBLIC, params=params).json() == first
    updated = example()
    updated["chargers"][0]["status"] = "3"
    save(client, updated)
    assert client.get(PUBLIC + "/A01", params={"generation": first["generation"]}).status_code == 409
    assert client.get(PUBLIC + "/A01").json()["item"]["available"] == 0
