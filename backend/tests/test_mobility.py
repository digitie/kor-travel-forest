import asyncio
import os
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select

from app.core.time_utils import now_utc, serialize_utc
from app.mobility import attach, publish
from app.models import EvDailyBudget
from app.services.ev_collection import reserve
from app.services.mobility_collection import collect, lots, maritime


def test_ev_budget_and_delta(client, monkeypatch):
    factory = client.app.state.session_factory
    calls = []

    async def response(self, url, params):
        calls.append(url)
        status = "3" if "period" in params else "2"
        return httpx.Response(
            200,
            request=httpx.Request("GET", url),
            text=f"""
        <response><resultCode>00</resultCode><pageNo>1</pageNo><totalCount>1</totalCount>
        <item><statId>S</statId><statNm>시청</statNm><chgerId>01</chgerId><stat>{status}</stat>
        <output>100</output><statUpdDt>20261220130000</statUpdDt></item></response>""",
        )

    monkeypatch.setattr(httpx.AsyncClient, "get", response)

    async def run():
        assert await collect(factory, "ev", "fixture") == 1
        assert await collect(factory, "ev", "fixture", incremental=True) == 1
        async with factory.begin() as session:
            counter = await session.scalar(select(EvDailyBudget))
            assert counter.calls == 2
            counter.calls = 900
        with pytest.raises(RuntimeError):
            await reserve(factory)
        with pytest.raises(RuntimeError, match="예산 소진"):
            await collect(factory, "ev", "fixture", incremental=True)

    asyncio.run(run())
    assert len(calls) == 2
    item = client.get("/v1/forest/mobility/ev?q=시청").json()["items"][0]
    assert item["available"] == 0 and item["max_kw"] == 100 and item["total"] == 1


def test_mobility_export_boundary(test_settings):
    from fastapi.testclient import TestClient

    from app.main import create_app

    settings = test_settings.model_copy(
        update={"forest_service_export_token": "x" * 40}
    )
    with TestClient(create_app(settings), client=("127.0.0.1", 50000)) as client:
        path = "/v1/service/exports/mobility/shelters"
        headers = {"x-kor-travel-forest-service-token": "x" * 40}
        assert client.get(path).status_code == 404
        assert client.get(path, headers=headers).status_code == 503

        async def run():
            async with client.app.state.session_factory.begin() as session:
                await publish(
                    session,
                    "shelters",
                    [{"name": "쉼터", "direction": x} for x in ("상", "하")],
                    now_utc(),
                )

        asyncio.run(run())
        assert client.get(path + "?limit=1", headers=headers).json()["has_more"]
        assert (
            client.get(path + "?offset=1", headers=headers).json()["items"][0][
                "direction"
            ]
            == "하"
        )


async def test_linked_parking():
    def method(**row):
        return AsyncMock(
            return_value=SimpleNamespace(
                total_pages=1,
                total_count=1,
                page_no=1,
                items=[SimpleNamespace(raw=row)],
            )
        )

    api = SimpleNamespace(
        facilities=method(prk_center_id="1", prk_plce_nm="청사"),
        operations=method(prk_center_id="1", opertn_bs_free_time="15"),
        realtime=method(prk_center_id="2", pkfc_Available_ParkingLots_total="0"),
    )
    (row,) = await lots(SimpleNamespace(parking_info=api), True, now_utc())
    assert row["free_minutes"] == 15 and row["available_spaces"] is None


def test_ambiguous_and_missing_codes_never_join():
    rows = [{"code": "A"}, {"code": None}, {"code": "C"}]
    attach(rows, [*(row.copy() for row in rows), rows[0]], ["code"], "spec")
    assert (
        rows[0]["spec"] is None
        and rows[1]["spec"] is None
        and rows[2]["spec"] == {"code": "C"}
    )


@pytest.mark.parametrize(
    "dataset",
    ["shelters", "parking", "ev", "parking-live", "ferry", "forecast", "specs"],
)
def test_live_collection_and_api(client, dataset):
    if os.getenv("FOREST_MOBILITY_LIVE") != "1":
        pytest.skip("실측 선택 필요")
    key = os.getenv("DATA_GO_KR_SERVICE_KEY")
    if dataset not in ("shelters", "parking") and not key:
        pytest.skip("서비스 키 없음")

    async def run():
        try:
            return await collect(client.app.state.session_factory, dataset, key)
        except Exception as exc:  # noqa: BLE001 - 외부 오류에서 키와 응답 원문을 노출하지 않는다.
            pytest.fail(type(exc).__name__, pytrace=False)

    assert asyncio.run(run()) > 0
    result = client.get("/v1/forest/mobility/" + dataset + "?limit=1").json()
    assert len(result["items"]) == 1 and "raw" not in result["items"][0]


async def test_maritime_code_join_and_basic_forecast():
    from dataclasses import dataclass

    from kric import KricAuthError

    today = now_utc().date()

    @dataclass
    class Sailing:
        licensed_route_code: str = "01"
        operating_route_code: str = "02"
        forecast_date: str = (today + timedelta(days=1)).strftime("%Y%m%d")
        schedule_date: str = today.strftime("%Y%m%d")
        departure_time: str = "0940"
        vessel_code: str = "V"
        vessel_name: str = "바다"
        raw: str = "비공개"

    api = SimpleNamespace(
        get_coastal_ferry_statuses=AsyncMock(return_value=[Sailing()]),
        _komsa_payload=AsyncMock(return_value={
            "body": {
                "items": {"item": [{"lcns_seawy_cd": "01", "nvg_seawy_cd": "02", "nvg_seawy_nm": "항로"}]},
                "totalCount": 1,
            },
        }),
        get_coastal_ferry_schedules=AsyncMock(
            return_value=[Sailing(vessel_code="other"), Sailing()]
        ),
        get_coastal_ferry_forecasts=AsyncMock(
            side_effect=[KricAuthError("denied"), [Sailing()]]
        ),
    )
    (row,) = await maritime(api, "ferry", today, None)
    assert (
        row["schedule"]["vessel_code"] == "V"
        and row["route"]["licensed_route_code"] == "01"
    )
    assert "raw" not in str(row)
    assert len(await maritime(api, "forecast", today, None)) == 1
    assert not api.get_coastal_ferry_forecasts.call_args.kwargs["detailed"]


async def test_scoped_specs_preview_keeps_snapshot(client, monkeypatch):
    from dataclasses import dataclass
    from unittest.mock import MagicMock

    from app.models import MobilityRecord

    @dataclass
    class Vessel:
        vessel_name: str = "A"

    factory = client.app.state.session_factory
    original = [{"vessel_name": name} for name in ("A", "B")]
    async with factory.begin() as session:
        await publish(session, "specs", original, now_utc())
    api = SimpleNamespace(get_coastal_ferry_specs=AsyncMock(return_value=[Vessel()]))
    sdk = MagicMock()
    sdk.return_value.__aenter__.return_value = api
    monkeypatch.setattr("kric.DataGoKrMaritimeClient", sdk)
    assert await collect(factory, "specs", "fixture", vessel="A") == 1
    assert api.get_coastal_ferry_specs.call_args.kwargs["vessel_name"] == "A"
    async with factory() as session:
        stmt = select(MobilityRecord.payload).where(MobilityRecord.dataset == "specs")
        assert (
            list(await session.scalars(stmt.order_by(MobilityRecord.ordinal)))
            == original
        )


@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("conflict", [False, True])
@pytest.mark.parametrize("incremental", [False, True])
async def test_ev_status_order(client, monkeypatch, reverse, conflict, incremental):
    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    station = {
        "provider_id": "S",
        "chargers": [{"id": "1", "updated": "20261220120000", "status": "2", "kw": 50}],
    }
    async with factory.begin() as session:
        await publish(session, "ev", [station], now_utc())
    rows = [("20261220121000", "3"), ("20261220120500", "2"), ("20261320121500", "2")]
    if conflict:
        rows.append(("20261220121000", "2"))

    async def fetch(*args):
        for stamp, status in reversed(rows) if reverse else rows:
            yield {
                "statId": "S",
                "chgerId": "1",
                "statUpdDt": stamp,
                "stat": status,
                "statNm": "충전소",
            }

    monkeypatch.setattr("app.services.ev_collection.fetch", fetch)
    assert await collect(factory, "ev", "fixture", incremental=incremental) == 1
    async with factory() as session:
        item = await session.scalar(
            select(MobilityRecord.payload).where(MobilityRecord.dataset == "ev")
        )
        assert item["available"] == 0
        assert item["chargers"][0]["updated"] == "20261220121000"
        assert item["chargers"][0]["status"] == (None if conflict else "3")


async def test_short_forecast_page_preserves_entire_snapshot(client, monkeypatch):
    from kric import KricServerError

    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    original = [{"vessel_name": name} for name in ("A", "B")]
    async with factory.begin() as session:
        await publish(session, "forecast", original, now_utc())

    async def partial_response(self, request, **kwargs):
        return httpx.Response(
            200,
            request=request,
            json={
                "header": {"resultCode": "SC000"},
                "body": {
                    "totalCount": 2,
                    "dataList": [
                        {"ilja": "20261221", "chtm": "0730", "ygcd": "001", "ygnm": "A"}
                    ],
                },
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", partial_response)
    with pytest.raises(KricServerError):
        await collect(factory, "forecast", "fixture")
    async with factory() as session:
        stmt = select(MobilityRecord.payload).where(
            MobilityRecord.dataset == "forecast"
        )
        assert (
            list(await session.scalars(stmt.order_by(MobilityRecord.ordinal)))
            == original
        )


@pytest.mark.parametrize(
    "first,second,size,replay,expected",
    [
        (200, 0, 0, False, None),
        (200, 101, 1, False, None),
        (102, None, 1, False, None),
        (101, None, 1, False, None),
        (200, None, 100, False, None),
        (101, 200, 100, False, None),
        (102, "102", 2, False, 102),
        (200, 200, 100, False, 200),
        (200, 200, 100, True, None),
        (100, None, None, False, 100),
        (None, None, 1, False, 101),
    ],
)
async def test_forecast_page_totals(client, monkeypatch, first, second, size, replay, expected):
    from kric import KricServerError

    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    original = [{"vessel_name": name} for name in ("A", "B")]
    at = datetime(2026, 12, 20, tzinfo=UTC)
    async with factory.begin() as session:
        await publish(session, "forecast", original, at - timedelta(days=1))

    monkeypatch.setattr("app.services.mobility_collection.now_utc", lambda: at)
    calls = []

    async def response(self, request, **kwargs):
        page = int(request.url.params["pageNo"])
        calls.append(page)
        total, count = [(first, 100), (second, size)][page - 1]
        echoed_page = 1 if replay else page
        body = {"pageNo": echoed_page}
        if total is not None:
            body["totalCount"] = total
        if count:
            body["dataList"] = [
                {"ilja": "20261221", "chtm": "0730", "ygcd": f"{echoed_page}-{i}", "ygnm": f"{echoed_page}-{i}"}
                for i in range(count)
            ]
        return httpx.Response(
            200,
            request=request,
            json={"header": {"resultCode": "SC000" if count else "SC001"}, "body": body},
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", response)
    if expected is None:
        with pytest.raises(KricServerError):
            await collect(factory, "forecast", "fixture")
    else:
        assert await collect(factory, "forecast", "fixture") == expected
    assert calls == ([1] if first == 100 else [1, 2]) * (2 if expected else 1)
    async with factory() as session:
        stmt = select(MobilityRecord.payload).where(MobilityRecord.dataset == "forecast")
        saved = list(await session.scalars(stmt.order_by(MobilityRecord.ordinal)))
        if expected is None:
            assert saved == original
        else:
            assert len(saved) == expected


async def test_morning_forecast_uses_kst_sailing_day_and_both_feeds(client, monkeypatch):
    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    # 한국 시각 1월 1일 07:00
    monkeypatch.setattr("app.services.mobility_collection.now_utc", lambda: datetime(2026, 12, 31, 22, tzinfo=UTC))
    calls = []
    mismatch = False

    async def respond(self, request, **kwargs):
        assert request.url.params["ilja"] == "20270101"
        calls.append(request.url.path)
        common = dict(ilja="20270101", chtm="0730", ygcd="001", ygnm="A")
        if "forecastnew" in request.url.path:
            rows = [dict(common, uhcd="1", hrgb="1"), dict(common, uhcd="2")]
        else:
            rows = [dict(common, chtm="730"), dict(common, uhcd="1"), dict(common, chtm="1200")]
            if mismatch:
                rows[-1]["ilja"] = "20261231"
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"}, "body": {"totalCount": len(rows), "dataList": rows}
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    assert await collect(factory, "forecast", "fixture", forecast_today=True) == 3
    assert calls == ["/B554035/tmr-forecastnew/get_tmr_forecastnew", "/B554035/tmr-forecast/get_tmr-forecast"]
    mismatch = True
    with pytest.raises(ValueError, match="예보 대상일"):
        await collect(factory, "forecast", "fixture", forecast_today=True)
    async with factory() as session:
        stmt = select(MobilityRecord.payload).where(MobilityRecord.dataset == "forecast")
        saved = list(await session.scalars(stmt.order_by(MobilityRecord.ordinal)))
    assert [r["departure_time"] for r in saved] == ["0730", "0730", "1200"]
    assert saved[0]["route_category_code"] == "1"
    assert all(r["forecast_date"] == "20270101" for r in saved)


async def test_three_parking_feeds_and_full_ship_specs_via_sdk(monkeypatch):
    from contextlib import asynccontextmanager

    from app.services import mobility_collection

    called = []
    saved = {}

    @asynccontextmanager
    async def begin():
        yield None

    async def save(session, dataset, items, at):
        saved[dataset] = items

    async def respond(self, request, **kwargs):
        assert request.url.scheme == "https" and request.url.host == "apis.data.go.kr"
        operation = request.url.path.split("/")[-1]
        called.append(operation)
        if operation.startswith("Prk"):
            fields = {
                "PrkSttusInfo": {"prk_plce_nm": "청사"},
                "PrkOprInfo": {"opertn_bs_free_time": "15"},
                "PrkRealtimeInfo": {"pkfc_ParkingLots_total": 50, "pkfc_Available_ParkingLots_total": 0},
            }
            kind = operation.removesuffix("_v1")
            return httpx.Response(200, request=request, json={"response": {
                "resultCode": "00", "pageNo": 1, "numOfRows": 100, "totalCount": 1,
                kind: {"Prk": {"prk_center_id": "001", **fields[kind]}},
            }})
        ship = dict(psnshp_cd="001", psnshp_nm="바다")
        if operation == "get-ferry-route-info-v4":
            day = request.url.params["rlvtYmd"]
            rows = [dict(ship, rlvt_ymd=day, sail_tm=t, nvg_stts_cd="01", lcns_seawy_cd="1", nvg_seawy_cd="2")
                    for t in ("0700", "1700")]
        else:
            assert request.url.params["psnshpNm"] == "바다"
            rows = [dict(ship, pasngr_pscp_cnt="200", vsl_no="excluded")]
        return httpx.Response(200, request=request, json={"response": {
            "header": {"resultCode": "200"},
            "body": {"items": {"item": rows}, "totalCount": len(rows), "pageNo": 1},
        }})

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    monkeypatch.setattr(mobility_collection, "publish", save)
    for dataset in ("parking-live", "specs"):
        assert await collect(SimpleNamespace(begin=begin), dataset, "fixture") == 1
    assert called == ["PrkSttusInfo_v1", "PrkOprInfo_v1", "PrkRealtimeInfo_v1",
                      "get-ferry-route-info-v4", "get-psnshpspec-v3"]
    lot, = saved["parking-live"]
    assert (lot["capacity"], lot["available_spaces"], lot["free_minutes"]) == (50, 0, 15)
    spec, = saved["specs"]
    assert spec["passenger_capacity"] == "200"
    assert "excluded" not in str(saved)


async def test_daily_forecast_two_seven_page_feeds_make_one_snapshot(monkeypatch):
    """실측과 같은 페이지 수와 건수만 사용한다. 공급자 원문은 시험에 넣지 않는다."""
    from kric import DataGoKrMaritimeClient

    calls = {True: [], False: []}

    async def respond(self, request, **kwargs):
        detailed = "forecastnew" in request.url.path
        page = int(request.url.params["pageNo"])
        calls[detailed].append(page)
        start = (page - 1) * 100
        rows = [
            dict(ilja="20261221", chtm="0710", ygcd=str(i), ygnm="시험", hrgb="1" if detailed else None)
            for i in range(start, min(start + 100, 687))
        ]
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"},
            "body": {"totalCount": 687, "pageNo": page, "dataList": rows},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    async with DataGoKrMaritimeClient("fixture") as client:
        rows = await maritime(client, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
    assert calls[True] == calls[False] == list(range(1, 8))
    assert len(rows) == len({row["vessel_code"] for row in rows}) == 687
    assert all(row["route_category_code"] == "1" for row in rows)


@pytest.mark.parametrize("denied_detail", [True, False])
async def test_late_forecast_denial_preserves_previous_snapshot(client, monkeypatch, denied_detail):
    from kric import KricAuthError

    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    original = [{"vessel_name": "기존"}]
    previous = now_utc() - timedelta(days=1)
    async with factory.begin() as session:
        await publish(session, "forecast", original, previous)
    calls = []

    async def respond(self, request, **kwargs):
        detailed = "forecastnew" in request.url.path
        page = int(request.url.params["pageNo"])
        calls.append((detailed, page))
        if detailed == denied_detail and page == 2:
            return httpx.Response(403, request=request)
        total = 101 if detailed == denied_detail else 1
        rows = [
            dict(ilja=request.url.params["ilja"], chtm="0710", ygcd=str(i), ygnm="시험")
            for i in range(min(total, 100))
        ]
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"},
            "body": {"totalCount": total, "pageNo": page, "dataList": rows},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    with pytest.raises(KricAuthError):
        await collect(factory, "forecast", "fixture", forecast_today=True)
    assert calls == ([(True, 1), (True, 2)] if denied_detail else [(True, 1), (False, 1), (False, 2)])
    async with factory() as session:
        saved = list(await session.scalars(select(MobilityRecord).where(MobilityRecord.dataset == "forecast")))
        assert [row.payload for row in saved] == original
        assert serialize_utc(saved[0].collected_at) == previous


async def test_basic_only_routes_with_missing_codes_remain_distinct(monkeypatch):
    from app.services import mobility_collection

    common = dict(vessel_code="A", departure_time="0700", forecast_date="20261221")
    basic = [
        dict(common, licensed_route_code="1"),
        dict(common, operating_route_code="2"),
        dict(common, operating_route_name="서쪽"),
        dict(common, operating_route_name="동쪽"),
    ]
    monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=[[], [*basic, basic[1]]]))
    api = SimpleNamespace(get_coastal_ferry_forecasts=AsyncMock())
    assert await maritime(api, "forecast", datetime(2026, 12, 20).date(), None) == basic


async def test_ev_generation_fences_equal_and_out_of_order_writes(client):
    from app.models import MobilityRecord
    from app.services.ev_collection import apply_delta

    factory = client.app.state.session_factory
    at = now_utc()
    station = {"provider_id": "S", "chargers": []}
    async with factory.begin() as session:
        await publish(session, "ev", [station], at)
    with pytest.raises(ValueError, match="최근 세대"):
        await apply_delta(factory, {}, at - timedelta(seconds=1))
    newer = at + timedelta(seconds=1)
    assert await apply_delta(factory, {}, newer) == 0
    for start in (at, newer):
        with pytest.raises(ValueError, match="최근 세대"):
            async with factory.begin() as session:
                await publish(session, "ev", [{"provider_id": "old"}], start)
    async with factory() as session:
        row = await session.get(MobilityRecord, ("ev", 0))
        assert row.payload == station and serialize_utc(row.collected_at) == newer


async def test_postgres_empty_dataset_publication_lock(client):
    from sqlalchemy import text

    factory = client.app.state.session_factory
    async with factory.begin() as writer:
        if writer.get_bind().dialect.name != "postgresql":
            pytest.skip("PostgreSQL 트랜잭션 잠금")
        at = now_utc()
        await publish(writer, "shelters", [{"name": "B"}], at)
        async with factory.begin() as other:
            probe = text("SELECT pg_try_advisory_xact_lock(hashtext('kor_travel_forest:mobility'), hashtext(:dataset))")
            assert not await other.scalar(probe, {"dataset": "shelters"})
            assert await other.scalar(probe, {"dataset": "parking"})
    with pytest.raises(ValueError, match="최근 세대"):
        async with factory.begin() as older:
            await publish(older, "shelters", [{"name": "A"}], at - timedelta(seconds=1))


@pytest.mark.parametrize("code_field,name_field", [("mhcd", "mhcdnm"), ("uhcd", "uhcdnm")])
@pytest.mark.parametrize(
    "detail_code,basic_code,basic_name,expected",
    [
        ("01", None, "서쪽", 1),
        (None, "01", "서쪽", 1),
        ("01", "02", "서쪽", 2),
        ("01", None, "동쪽", 2),
        (None, "01", "동쪽", 2),
        ("01", "01", "이전 이름", 1),
    ],
)
async def test_forecast_matches_like_route_fields_across_sdk_feeds(
    monkeypatch, code_field, name_field, detail_code, basic_code, basic_name, expected
):
    from kric import DataGoKrMaritimeClient

    async def respond(self, request, **kwargs):
        detailed = "forecastnew" in request.url.path
        row = dict(ilja="20261221", chtm="0700", ygcd="V", ygnm="시험")
        row[name_field] = "서쪽" if detailed else basic_name
        code = detail_code if detailed else basic_code
        if code is not None:
            row[code_field] = code
        if detailed:
            row["hrgb"] = "1"
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"},
            "body": {"totalCount": 1, "pageNo": 1, "dataList": [row]},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    async with DataGoKrMaritimeClient("fixture") as client:
        rows = await maritime(client, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
    assert len(rows) == expected
    assert rows[0]["route_category_code"] == "1"
    if expected == 2:
        assert rows[1]["route_category_code"] is None


@pytest.mark.parametrize("code,name", [("mhcd", "mhcdnm"), ("uhcd", "uhcdnm")])
@pytest.mark.parametrize("reverse", [False, True])
@pytest.mark.parametrize("swap", [False, True])
@pytest.mark.parametrize("case", ["same_name", "blank", "exact", "exact_then_name"])
async def test_forecast_pairing_is_unique_and_order_independent(monkeypatch, code, name, reverse, swap, case):
    from kric import DataGoKrMaritimeClient

    coded = [{code: "01", name: "서쪽"}, {code: "02", name: "서쪽"}]
    partial = [{name: "서쪽"}]
    if case == "blank":
        coded[1][name] = "동쪽"
        partial = [{}]
    if case in {"exact", "exact_then_name"}:
        exact = {code: "01", name: "구 명칭"}
        partial = [exact] if case == "exact" else [*partial, exact]
    if reverse:
        coded.reverse()
        partial.reverse()

    async def respond(self, request, **kwargs):
        detailed = "forecastnew" in request.url.path
        routes = coded if detailed == swap else partial
        rows = [dict(ilja="20261221", chtm="0700", ygcd="V", ygnm="시험", **route) for route in routes]
        if detailed:
            for row in rows:
                row["hrgb"] = "1"
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"},
            "body": {"totalCount": len(rows), "pageNo": 1, "dataList": rows},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    async with DataGoKrMaritimeClient("fixture") as client:
        result = maritime(client, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
        if case in {"same_name", "blank"}:
            with pytest.raises(ValueError, match="예보 항로"):
                await result
            return
        rows = await result
    field = "licensed_route_code" if code == "mhcd" else "operating_route_code"
    assert sorted(r[field] for r in rows) == ["01", "02"]
    assert next(r for r in rows if r[field] == "01")["route_category_code"] == "1"
    if case == "exact_then_name":
        assert all(r["route_category_code"] == "1" for r in rows)


async def test_ambiguous_forecast_does_not_publish_partial_result(client, monkeypatch):
    from app.models import MobilityRecord
    from app.services import mobility_collection

    factory = client.app.state.session_factory
    before = now_utc() - timedelta(days=1)
    original = [{"vessel_name": "기존"}]
    async with factory.begin() as session:
        await publish(session, "forecast", original, before)
    common = dict(vessel_code="V", departure_time="0700", forecast_date="20261221", operating_route_name="서쪽")
    detail = [dict(common, vessel_code="X"), common]
    basic = [dict(common, operating_route_code=code) for code in ("01", "02")]
    monkeypatch.setattr(mobility_collection, "now_utc", lambda: datetime(2026, 12, 20, 22, tzinfo=UTC))
    monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=[detail, basic]))
    with pytest.raises(ValueError, match="예보 항로"):
        await collect(factory, "forecast", "fixture", forecast_today=True)
    async with factory() as session:
        saved = list(await session.scalars(select(MobilityRecord).where(MobilityRecord.dataset == "forecast")))
        assert [row.payload for row in saved] == original
        assert serialize_utc(saved[0].collected_at) == before


@pytest.mark.parametrize("prefix,kind", [("mh", "licensed"), ("uh", "operating")])
@pytest.mark.parametrize("coded_detail", [False, True])
async def test_forecast_code_aliases_are_order_independent(client, monkeypatch, prefix, kind, coded_detail):
    from kric import DataGoKrMaritimeClient

    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    before = datetime(2026, 12, 20, 21, tzinfo=UTC)
    original = [{"vessel_name": "기존"}]
    async with factory.begin() as session:
        await publish(session, "forecast", original, before)
    monkeypatch.setattr("app.services.mobility_collection.now_utc", lambda: before + timedelta(hours=1))
    feeds = {}

    async def respond(self, request, **kwargs):
        detailed = "forecastnew" in request.url.path
        rows = [dict(ilja="20261221", chtm="0700", ygcd="V", ygnm="시험", **item) for item in feeds[detailed]]
        if detailed:
            for row in rows:
                row["hrgb"] = "1"
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"},
            "body": {"totalCount": len(rows), "pageNo": 1, "dataList": rows},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    async with DataGoKrMaritimeClient("fixture") as api:
        code, name = prefix + "cd", prefix + "cdnm"
        aliases = [{code: "02", name: "West"}, {code: "02", name: "East"}]
        for order in (aliases, aliases[::-1]):
            feeds[coded_detail] = [{code: "01", name: "West"}, *order]
            feeds[not coded_detail] = [{name: "West"}]
            with pytest.raises(ValueError, match="예보 항로"):
                await collect(factory, "forecast", "fixture", forecast_today=True)
            async with factory() as session:
                stmt = select(MobilityRecord).where(MobilityRecord.dataset == "forecast")
                saved = list(await session.scalars(stmt))
                assert [r.payload for r in saved] == original
                assert serialize_utc(saved[0].collected_at) == before

            # 코드 01을 먼저 확정하면 West의 남은 후보는 02 하나다.
            feeds[not coded_detail].append({code: "01", name: "이전 이름"})
            day = datetime(2026, 12, 21).date()
            rows = await maritime(api, "forecast", day, None, forecast_today=True)
            assert sorted(r[f"{kind}_route_code"] for r in rows) == ["01", "02"]
            assert all(r["route_category_code"] == "1" for r in rows)

            feeds[coded_detail] = order
            feeds[not coded_detail] = [{name: "West"}]
            row, = await maritime(api, "forecast", day, None, forecast_today=True)
            assert row[f"{kind}_route_code"] == "02"
            assert row[f"{kind}_route_name"] == "West"


@pytest.mark.parametrize("swap", [False, True])
async def test_forecast_alias_pairs_cannot_be_combined_across_rows(monkeypatch, swap):
    from app.services import mobility_collection

    sailing = dict(vessel_code="V", departure_time="0700", forecast_date="20261221")
    coded = dict(sailing, licensed_route_code="01", operating_route_code="02")
    aliases = [
        dict(coded, licensed_route_name="A", operating_route_name="West"),
        dict(coded, licensed_route_name="B", operating_route_name="East"),
    ]
    other = [dict(sailing, licensed_route_name="A", operating_route_name="East")]
    api = SimpleNamespace(get_coastal_ferry_forecasts=AsyncMock())
    for order in (aliases, aliases[::-1]):
        feeds = [other, order] if swap else [order, other]
        monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=feeds))
        rows = await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
        assert len(rows) == 2
        assert other[0] in rows


@pytest.mark.parametrize("detailed", [True, False])
async def test_conflicting_forecast_pages_preserve_snapshot(client, monkeypatch, detailed):
    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    before = datetime(2026, 12, 20, 21, tzinfo=UTC)
    original = {"vessel_name": "기존"}
    async with factory.begin() as session:
        await publish(session, "forecast", [original], before)
    monkeypatch.setattr("app.services.mobility_collection.now_utc", lambda: before + timedelta(hours=1))
    sailing = dict(ilja="20261221", chtm="0700", ygcd="V", ygnm="시험")
    filler = [dict(sailing, ygcd=str(i)) for i in range(99)]
    calls = []
    feeds = {}

    async def respond(self, request, **kwargs):
        source = "forecastnew" in request.url.path
        page = int(request.url.params["pageNo"])
        calls.append((source, page))
        rows = feeds[source]
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"},
            "body": {"totalCount": len(rows), "pageNo": page, "dataList": rows[(page - 1) * 100:page * 100]},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    for code, name in (("mhcd", "mhcdnm"), ("uhcd", "uhcdnm")):
        west = {**sailing, code: "02", name: "West"}
        feeds[not detailed] = [{**sailing, name: "West"}]
        operating = dict(west, uhyn="Y", cancelyn="N")
        cancelled = dict(west, uhyn="N", cancelyn="Y")
        port_a = dict(operating, chjc="A")
        port_b = dict(operating, chjc="B")
        for pair in ((operating, cancelled), (cancelled, operating), (port_a, port_b), (port_b, port_a)):
            feeds[detailed] = [*filler, *pair, {**operating, name: "East"}]
            calls.clear()
            with pytest.raises(ValueError, match="예보 운항"):
                await collect(factory, "forecast", "fixture", forecast_today=True)
            assert (detailed, 2) in calls
            async with factory() as session:
                stmt = select(MobilityRecord).where(MobilityRecord.dataset == "forecast")
                row, = list(await session.scalars(stmt))
                assert row.payload == original and serialize_utc(row.collected_at) == before

    feeds[detailed] = [*filler, cancelled, cancelled]
    assert await collect(factory, "forecast", "fixture", forecast_today=True) == 100
    async with factory() as session:
        stmt = select(MobilityRecord.payload).where(MobilityRecord.dataset == "forecast")
        row, = [r for r in await session.scalars(stmt) if r["vessel_code"] == "V"]
        assert row["operation_flag"] == "N" and row["cancellation_flag"] == "Y"


@pytest.mark.parametrize("swap", [False, True])
async def test_forecast_disjoint_identifiers_do_not_invent_route(monkeypatch, swap):
    from kric import DataGoKrMaritimeClient

    async def respond(self, request, **kwargs):
        detail = "forecastnew" in request.url.path
        fields = {"mhcd": "01"} if detail == swap else {"uhcd": "02"}
        rows = [dict(ilja="20261221", chtm="0700", ygcd="V", ygnm="시험", **fields),
                dict(ilja="20261221", chtm="0700", ygcd="X", ygnm="시험")]
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"}, "body": {"totalCount": 2, "dataList": rows},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    async with DataGoKrMaritimeClient("fixture") as api:
        rows = await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
    assert len(rows) == 3
    assert {(r["licensed_route_code"], r["operating_route_code"]) for r in rows if r["vessel_code"] == "V"} == {
        ("01", None), (None, "02")
    }
    assert sum(r["vessel_code"] == "X" for r in rows) == 1


@pytest.mark.parametrize("exact", [False, True])
@pytest.mark.parametrize("swap", [False, True])
async def test_forecast_status_conflict_across_feeds_and_aliases(monkeypatch, exact, swap):
    from app.services import mobility_collection

    common = dict(vessel_code="V", departure_time="0700", forecast_date="20261221", operating_route_name="West")
    operating = dict(common, operating_route_code="02", operation_flag="Y")
    cancelled = dict(common, cancellation_flag="Y")
    if exact:
        cancelled["operating_route_code"] = "02"
    alias = dict(operating, operating_route_name="East", operation_flag="N")
    api = SimpleNamespace(get_coastal_ferry_forecasts=AsyncMock())
    for feeds in (
        [[operating], [cancelled]],
        [[dict(operating, operation_flag=None, operation_type_name="정상 운항")],
         [dict(cancelled, cancellation_flag=None, operation_type_name="운항 취소")]],
        [[operating, alias], []],
        [[dict(operating, cancellation_flag="Y")], []],
        [[dict(operating, operation_type_name="결항")], []],
    ):
        monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=feeds[::-1] if swap else feeds))
        with pytest.raises(ValueError, match="예보 운항"):
            await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)


@pytest.mark.parametrize("reverse", [False, True])
async def test_forecast_preserves_detail_status_without_mixing_optional_fields(monkeypatch, reverse):
    from app.services import mobility_collection

    common = dict(vessel_code="V", departure_time="0700", forecast_date="20261221", operating_route_code="02")
    detail = [
        dict(common, operation_type_name="결항", cancellation_flag="Y", direction_code="1"),
        dict(common, operation_type_name="결항", operation_flag="N", direction_code="1"),
    ]
    basic = [dict(common, operation_type_name="운항 취소", cancellation_flag="Y", review_flag="N")]
    feeds = [detail[::-1] if reverse else detail, basic]
    monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=feeds))
    api = SimpleNamespace(get_coastal_ferry_forecasts=AsyncMock())
    row, = await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
    assert row["operation_type_name"] == "결항" and row["direction_code"] == "1"
    assert row["operation_flag"] == "N" and row["cancellation_flag"] == "Y"
    assert not row.get("review_flag")


@pytest.mark.parametrize("prefix", ["mh", "uh"])
@pytest.mark.parametrize("exact", [True, False])
async def test_forecast_auxiliary_only_pages_keep_basic_decision(monkeypatch, prefix, exact):
    from kric import DataGoKrMaritimeClient

    sailing = dict(ilja="20261221", chtm="0700", ygcd="V", ygnm="시험")
    route = {**sailing, prefix + "cdnm": "West"}
    coded = {**route, prefix + "cd": "02"}
    basic = dict(coded if exact else route, uhyn="N", cancelyn="Y", uhgbnm="결항", jbcd="01")
    filler = [dict(sailing, ygcd=str(i)) for i in range(99)]
    detail = []

    async def respond(self, request, **kwargs):
        rows = detail if "forecastnew" in request.url.path else [basic]
        page = int(request.url.params["pageNo"])
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"},
            "body": {"totalCount": len(rows), "pageNo": page, "dataList": rows[(page - 1) * 100:page * 100]},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    async with DataGoKrMaritimeClient("fixture") as api:
        for flag, field in (("examyn", "review_flag"), ("wdyn", "delay_flag")):
            first = {**coded, flag: "N", "chjc": "A", "tjsu": "03"}
            second = dict(coded, chjcnm="출항지", uhbh="1", hrgb="2")
            for pair in ([first], [first, second], [second, first]):
                detail[:] = [*filler, *pair]
                rows = await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
                row, = [r for r in rows if r["vessel_code"] == "V"]
                assert row["operation_flag"] == "N" and row["cancellation_flag"] == "Y"
                assert row["operation_type_name"] == "결항" and row[field] == "N"
                assert row["departure_port_code"] == "A" and row["branch_code"] == "01"
                assert row["control_reason_code"] == "03"
                if len(pair) == 2:
                    assert row["departure_port_name"] == "출항지"
                    assert row["direction_code"] == "1" and row["route_category_code"] == "2"


async def test_forecast_conflicting_evidence_across_aliases_and_feeds(monkeypatch):
    from app.services import mobility_collection

    common = dict(vessel_code="V", departure_time="0700", forecast_date="20261221",
                  licensed_route_code="02", licensed_route_name="West")
    api = SimpleNamespace(get_coastal_ferry_forecasts=AsyncMock())
    identifiers = ("departure_port_code", "branch_code", "direction_code", "route_category_code")
    identifiers += ("departure_port_name", "branch_name")
    for field in (*identifiers, "operation_type_code", "control_reason_code", "non_operation_reason_code",
                  "delay_reason_code", "port_name"):
        first = {**common, field: "1"}
        second = {**common, field: "2", "licensed_route_name": "East"}
        for a, b in ((first, second), (second, first)):
            cases = [[[a, common, b], []], [[], [a, common, b]]]
            if field in identifiers:
                cases.append([[a], [b]])
            for feeds in cases:
                monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=feeds))
                with pytest.raises(ValueError, match="예보 운항"):
                    await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)


@pytest.mark.parametrize("decision", ["operation_flag", "non_operation_flag", "cancellation_flag"])
async def test_forecast_explicit_decision_outweighs_incomplete_indicators(monkeypatch, decision):
    from app.services import mobility_collection

    common = dict(vessel_code="V", departure_time="0700", forecast_date="20261221",
                  licensed_route_code="02", licensed_route_name="West", departure_port_code="A")
    explicit = {**common, decision: "y", "departure_port_name": "출항지"}
    partial = dict(common, review_flag="N", operation_type_code="01", control_reason_name="기타")
    alias = dict(common, licensed_route_name="East", departure_port_name="다른 표기", delay_flag="N")
    api = SimpleNamespace(get_coastal_ferry_forecasts=AsyncMock())
    for duplicates in ([partial, alias], [alias, partial]):
        for feeds in ([duplicates, [explicit]], [[explicit], duplicates]):
            monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=feeds))
            row, = await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
            assert row[decision] == "Y"
            if feeds[0] is duplicates:
                assert row["review_flag"] == row["delay_flag"] == "N"
                assert row["control_reason_name"] == "기타"
                assert row["departure_port_name"] == "다른 표기"
            else:
                assert not row.get("review_flag") and row["departure_port_name"] == "출항지"


async def test_forecast_decision_pairs_require_a_witness(client, monkeypatch):
    from app.models import MobilityRecord

    factory = client.app.state.session_factory
    at = datetime(2026, 12, 20, 22, tzinfo=UTC)
    monkeypatch.setattr("app.services.mobility_collection.now_utc", lambda: at)
    feeds = {True: [], False: []}
    expected = {}
    fields = {"uhgb": "operation_type", "tjsu": "control_reason",
              "busu": "non_operation_reason", "wdsu": "delay_reason"}

    async def respond(self, request, **kwargs):
        rows = feeds["forecastnew" in request.url.path]
        return httpx.Response(200, request=request, json={
            "header": {"resultCode": "SC000"}, "body": {"totalCount": len(rows), "dataList": rows},
        })

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    for detail_decides, basic_decides in ((False, True), (False, False), (True, False), (True, True)):
        for exact in (True, False):
            for preferred, other, result in (
                (("02", None), ("01", "old"), ("02", None)),
                (("01", None), ("01", "old"), ("01", "old")),
                ((None, "new"), ("01", "old"), (None, "new")),
                ((None, "old"), ("01", "old"), ("01", "old")),
                ((None, "new"), ("01", None), (None, "new")),
                (("02", None), (None, "old"), ("02", None)),
                (("02", "new"), ("01", "old"), ("02", "new")),
            ):
                vessel = str(100 + len(expected))
                common = dict(ilja="20261221", chtm="0700", ygcd=vessel, ygnm="시험", mhcdnm="West")
                detail = dict(common, mhcd="02", examyn="N")
                basic = dict(common, mhcd="02") if exact else common
                if detail_decides:
                    detail["cancelyn"] = "Y"
                if basic_decides:
                    basic["cancelyn"] = "Y"
                chosen = basic if basic_decides and not detail_decides else detail
                for row in (detail, basic):
                    code, label = preferred if row is chosen else other
                    for key in fields:
                        if code:
                            row[key] = code
                        if label:
                            row[key + "nm"] = label
                feeds[True].append(detail)
                feeds[False].append(basic)
                expected[vessel] = (result, "Y" if detail_decides or basic_decides else None)

    assert await collect(factory, "forecast", "fixture", forecast_today=True) == len(expected)
    stmt = select(MobilityRecord).where(MobilityRecord.dataset == "forecast")
    async with factory() as session:
        saved = {r.payload["vessel_code"]: r.payload for r in await session.scalars(stmt)}
    assert saved.keys() == expected.keys()
    for vessel, row in saved.items():
        pair, cancellation = expected[vessel]
        assert row["cancellation_flag"] == cancellation
        for kind in fields.values():
            assert (row[kind + "_code"], row[kind + "_name"]) == pair

    at += timedelta(minutes=1)
    duplicate = dict(ilja="20261221", chtm="0700", ygcd="V", ygnm="시험", mhcd="02")
    for detailed in (False, True):
        for key in fields:
            first = dict(duplicate, **{key: "01"})
            second = dict(duplicate, **{key + "nm": "orphan"})
            for order in ([first, second], [second, first]):
                feeds[detailed], feeds[not detailed] = order, [duplicate]
                with pytest.raises(ValueError, match="예보 운항"):
                    await collect(factory, "forecast", "fixture", forecast_today=True)
    async with factory() as session:
        rows = list(await session.scalars(stmt))
        assert {r.payload["vessel_code"]: r.payload for r in rows} == saved
        assert all(serialize_utc(r.collected_at) == at - timedelta(minutes=1) for r in rows)


async def test_forecast_complete_duplicate_confirms_split_status_in_any_order(monkeypatch):
    from itertools import permutations

    from app.services import mobility_collection

    common = dict(vessel_code="V", departure_time="0700", forecast_date="20261221", licensed_route_code="02")
    code = dict(common, control_reason_code="01", cancellation_flag="Y")
    name = dict(common, control_reason_name="시험", review_flag="N")
    complete = dict(common, control_reason_code="01", control_reason_name="시험")
    api = SimpleNamespace(get_coastal_ferry_forecasts=AsyncMock())
    for order in permutations((code, name, complete)):
        monkeypatch.setattr(mobility_collection, "pages", AsyncMock(side_effect=[order, []]))
        row, = await maritime(api, "forecast", datetime(2026, 12, 21).date(), None, forecast_today=True)
        assert (row["control_reason_code"], row["control_reason_name"]) == ("01", "시험")
        assert (row["cancellation_flag"], row["review_flag"]) == ("Y", "N")
