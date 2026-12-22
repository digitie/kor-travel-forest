"""당일 여객선 전량 교체와 KOMSA 보조 항로의 국소 결측."""

import asyncio
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from kric import (
    DataGoKrMaritimeClient,
    KricAuthError,
    KricInvalidParameterError,
    KricNetworkError,
    KricRateLimitError,
    KricServerError,
)
from sqlalchemy import select

from app.core import ops_console
from app.core.time_utils import now_utc, serialize_utc
from app.mobility import publish
from app.models import MobilityRecord
from app.services import mobility_collection as source

DAY = date(2026, 12, 21)


def _routes(count):
    return [
        {"lcns_seawy_cd": "L", "nvg_seawy_cd": str(i), "nvg_seawy_nm": f"항로{i}"}
        for i in range(count)
    ]


def _ship(i, day):
    return {
        "psnshp_cd": str(i),
        "psnshp_nm": f"선박{i}",
        "rlvt_ymd": day,
        "sail_tm": "1030",
        "lcns_seawy_cd": "L",
        "nvg_seawy_cd": str(i),
        "nvg_stts_cd": "01",
        "oport_cd": "P",
    }


def _provider(monkeypatch, routes, ships, *, schedule_error=None, split_routes=None):
    calls = []

    async def respond(self, request, **kwargs):
        params = request.url.params
        op = request.url.path.split("/")[-1]
        n, size = int(params["pageNo"]), int(params["numOfRows"])
        calls.append((op, n, size))
        if op == "get-ferry-route-info-v4":
            rows = [
                {**_ship(i, params["rlvtYmd"]), "portcl_cd": str(port)}
                for port, i in enumerate(ships)
            ]
        elif op == "get-oprt-rt-info-v3":
            rows = split_routes if size < 100 and split_routes is not None else routes
        else:
            assert op == "get-oprt-schd-info-v2"
            i = int(params["psnshpNm"].removeprefix("선박"))
            if schedule_error and i == ships[-1]:
                return httpx.Response(schedule_error, request=request, text="private")
            rows = [_ship(i, params["rlvtYmd"])]
        return httpx.Response(
            200,
            request=request,
            json={
                "response": {
                    "header": {"resultCode": "200"},
                    "body": {
                        "items": {"item": rows[(n - 1) * size : n * size]},
                        "totalCount": len(rows),
                        "pageNo": n,
                    },
                }
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    return calls


async def test_page_12_bad_route_retains_neighbors_and_all_statuses(
    monkeypatch, caplog
):
    routes = _routes(1827)
    del routes[1142]["nvg_seawy_cd"]
    # 같은 두 코드가 두 번 제공되면 기존처럼 연결하지 않는다.
    routes[1201] = routes[1200].copy()
    calls = _provider(monkeypatch, routes, [1, 1141, 1142, 1143, 1200, 1826])
    async with DataGoKrMaritimeClient("private") as client:
        items = await source.maritime(client, "ferry", DAY, None)
    assert [
        item["route"] and item["route"]["operating_route_code"] for item in items
    ] == [
        "1",
        "1141",
        None,
        "1143",
        None,
        "1826",
    ]
    assert all(item["schedule"]["vessel_code"] == item["vessel_code"] for item in items)
    route_calls = [(n, size) for op, n, size in calls if op == "get-oprt-rt-info-v3"]
    assert len(route_calls) == 19 + 4 + 5 + 5
    assert [(n, size) for n, size in route_calls if size == 1] == [
        (n, 1) for n in range(1141, 1146)
    ]
    assert "stage=route reason=missing_operating_code page=12 size=100" in caplog.text
    assert "omitted=1" in caplog.text and "unmatched status_rows=2" in caplog.text
    assert "private" not in caplog.text and "선박" not in caplog.text


@pytest.mark.parametrize(
    ("total", "bad"), [(5, 0), (25, 0), (105, 104), (125, 124), (200, 100), (200, 199)]
)
async def test_split_stops_at_known_end(monkeypatch, total, bad):
    routes = _routes(total)
    del routes[bad]["nvg_seawy_cd"]
    ships = [1, 177 if total == 200 else total - 2, bad]
    calls = _provider(monkeypatch, routes, ships)
    async with DataGoKrMaritimeClient("private") as client:
        items = await source.maritime(client, "ferry", DAY, None)
    assert [row["route"] and row["route"]["operating_route_code"] for row in items] == [
        str(ships[0]),
        str(ships[1]),
        None,
    ]
    assert all(row["schedule"] for row in items)
    assert all(
        (page - 1) * size < total
        for op, page, size in calls
        if op == "get-oprt-rt-info-v3"
    )


@pytest.mark.parametrize(
    ("initial", "changed"), [(250, 117), (250, 251), (101, 178), (101, None)]
)
def test_split_total_change_preserves_generation(
    client, monkeypatch, caplog, initial, changed
):
    factory = client.app.state.session_factory
    old = now_utc() - timedelta(days=2)
    routes = _routes(251)
    del routes[100]["nvg_seawy_cd"]
    calls = _provider(
        monkeypatch,
        routes[:initial],
        [1, 177],
        split_routes=routes[:changed] if changed else None,
    )

    if changed is None:
        original = httpx.AsyncClient.send

        async def missing_last_total(self, request, **kwargs):
            response = await original(self, request, **kwargs)
            if calls[-1] != ("get-oprt-rt-info-v3", 101, 1):
                return response
            payload = response.json()
            del payload["response"]["body"]["totalCount"]
            return httpx.Response(200, request=request, json=payload)

        monkeypatch.setattr(httpx.AsyncClient, "send", missing_last_total)

    async def run():
        async with factory.begin() as conn:
            await publish(conn, "ferry", [{"name": "old"}], old)
        with pytest.raises(KricServerError, match="totalCount"):
            await source.collect(factory, "ferry", "private")
        async with factory.begin() as conn:
            (row,) = (
                await conn.scalars(
                    select(MobilityRecord).where(MobilityRecord.dataset == "ferry")
                )
            ).all()
            assert row.payload == {"name": "old"}
            assert serialize_utc(row.collected_at) == serialize_utc(old)

    asyncio.run(run())
    assert not any(op == "get-oprt-schd-info-v2" for op, _, _ in calls)
    assert "stage=route reason=pagination" in caplog.text


@pytest.mark.parametrize(
    ("bad", "page", "size"),
    [
        (100, 102, 1),
        (0, 2, 100),
        (100, 3, 100),
        (100, 2, 100),
        (100, 5, 25),
        (100, 21, 5),
        (100, 101, 1),
        (0, 1, 100),
    ],
)
async def test_known_total_cannot_disappear_after_split(monkeypatch, bad, page, size):
    routes = _routes(250)
    del routes[bad]["nvg_seawy_cd"]
    calls = _provider(monkeypatch, routes, [1, 177])
    original = httpx.AsyncClient.send

    async def missing_total(self, request, **kwargs):
        response = await original(self, request, **kwargs)
        if calls[-1] != ("get-oprt-rt-info-v3", page, size):
            return response
        payload = response.json()
        del payload["response"]["body"]["totalCount"]
        return httpx.Response(200, request=request, json=payload)

    monkeypatch.setattr(httpx.AsyncClient, "send", missing_total)
    async with DataGoKrMaritimeClient("private") as client:
        with pytest.raises(KricServerError, match="totalCount"):
            await source.maritime(client, "ferry", DAY, None)
    assert calls[-1] == ("get-oprt-rt-info-v3", page, size)


@pytest.mark.parametrize(
    ("total", "missing"),
    [
        (0, ()),
        (1, (0,)),
        (5, (0, 1, 2, 3, 4)),
        (25, (0, 12, 24)),
        (100, (0, 49, 99)),
        (101, (100,)),
    ],
)
async def test_empty_or_missing_routes_keep_status_and_schedule(
    monkeypatch, total, missing
):
    routes = _routes(total)
    for index in missing:
        del routes[index]["nvg_seawy_cd"]
    calls = _provider(monkeypatch, routes, [0, 3])
    async with DataGoKrMaritimeClient("private") as client:
        items = await source.maritime(client, "ferry", DAY, None)
    assert len(items) == 2
    assert all(row["schedule"] for row in items)
    assert [row["route"] is not None for row in items] == [
        i < total and i not in missing for i in (0, 3)
    ]
    pages = [(p, n) for op, p, n in calls if op == "get-oprt-rt-info-v3"]
    assert 1 <= len(pages) <= 100
    assert all((p - 1) * n < total for p, n in pages) if total else pages == [(1, 100)]


@pytest.mark.parametrize(
    ("field", "value"),
    [("totalCount", 178), ("totalCount", None), ("pageNo", None), ("pageNo", 102)],
)
async def test_last_invalid_row_must_match_page_metadata(monkeypatch, field, value):
    routes = _routes(101)
    del routes[-1]["nvg_seawy_cd"]
    calls = _provider(monkeypatch, routes, [1, 100])
    original = httpx.AsyncClient.send

    async def changed(self, request, **kwargs):
        response = await original(self, request, **kwargs)
        if calls[-1] != ("get-oprt-rt-info-v3", 101, 1):
            return response
        payload = response.json()
        body = payload["response"]["body"]
        if value is None:
            del body[field]
        else:
            body[field] = value
        return httpx.Response(200, request=request, json=payload)

    monkeypatch.setattr(httpx.AsyncClient, "send", changed)
    async with DataGoKrMaritimeClient("private") as client:
        with pytest.raises(KricServerError, match=field):
            await source.maritime(client, "ferry", DAY, None)
    assert calls[-1] == ("get-oprt-rt-info-v3", 101, 1)
    assert len(calls) == 6  # 상태 1회와 항로 5회, 추가 재조회 없음


@pytest.mark.parametrize("field", ["lcns_seawy_cd", "nvg_seawy_nm"])
async def test_another_missing_field_is_fatal_even_inside_split(monkeypatch, field):
    routes = _routes(70)
    del routes[0]["nvg_seawy_cd"]
    del routes[19][field]
    calls = _provider(monkeypatch, routes, [2])
    async with DataGoKrMaritimeClient("private") as client:
        with pytest.raises(KricServerError):
            await source.maritime(client, "ferry", DAY, None)
    assert not any(op == "get-oprt-schd-info-v2" for op, _, _ in calls)


async def test_missing_route_does_not_expand_without_bound(monkeypatch):
    routes = _routes(100)
    for row in routes:
        del row["nvg_seawy_cd"]
    calls = _provider(monkeypatch, routes, [1])
    async with DataGoKrMaritimeClient("private") as client:
        with pytest.raises(ValueError, match="한도"):
            await source.maritime(client, "ferry", DAY, None)
    assert len(calls) == 101  # 상태 한 번과 항로 100회


def test_failed_second_ship_preserves_old_generation(client, monkeypatch, caplog):
    factory = client.app.state.session_factory
    old = now_utc() - timedelta(days=2)
    calls = _provider(monkeypatch, _routes(3), [1, 2], schedule_error=503)

    async def run():
        async with factory.begin() as conn:
            await publish(conn, "ferry", [{"name": "old"}], old)
        with pytest.raises(KricServerError):
            await source.collect(factory, "ferry", "private")
        async with factory.begin() as conn:
            (row,) = (
                await conn.scalars(
                    select(MobilityRecord).where(MobilityRecord.dataset == "ferry")
                )
            ).all()
            assert row.payload == {"name": "old"}
            assert serialize_utc(row.collected_at) == serialize_utc(old)

    asyncio.run(run())
    assert len(calls) == 5
    assert (
        "stage=schedule reason=http_transient page=1 size=100 vessel_index=2"
        in caplog.text
    )
    assert "retry=True" in caplog.text and "retry=False" in caplog.text
    assert "private" not in caplog.text


def _client():
    return SimpleNamespace(
        get_coastal_ferry_statuses=AsyncMock(),
        _komsa_payload=AsyncMock(),
        get_coastal_ferry_schedules=AsyncMock(),
    )


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (KricAuthError, "auth"),
        (KricRateLimitError, "quota"),
        (KricInvalidParameterError, "parameter"),
        (KricServerError, "server_unknown"),
    ],
)
async def test_no_retry_or_raw_error(error, reason, caplog):
    client = _client()
    exc = error("private https://invalid.test/?serviceKey=secret")
    client.get_coastal_ferry_statuses.side_effect = exc
    with pytest.raises(error) as caught:
        await source.maritime(client, "ferry", DAY, None)
    assert caught.value is exc
    client.get_coastal_ferry_statuses.assert_awaited_once()
    assert f"stage=status reason={reason}" in caplog.text
    assert "private" not in caplog.text and "secret" not in caplog.text


async def test_retry_checks_owner_first(monkeypatch):
    client = _client()
    client.get_coastal_ferry_statuses.side_effect = KricNetworkError()
    owner = Mock(side_effect=RuntimeError("owner"))
    monkeypatch.setattr(source.asyncio, "sleep", AsyncMock())
    with pytest.raises(RuntimeError, match="owner"):
        await source.maritime(client, "ferry", DAY, None, check_owner=owner)
    client.get_coastal_ferry_statuses.assert_awaited_once()


def test_vessel_query_redacted():
    url = ops_console.redact_call_url(
        "https://apis.data.go.kr/a?psnshpNm=private&serviceKey=hidden"
    )
    assert "private" not in url and "hidden" not in url


async def test_full_scale_one_query_per_vessel_and_page_local_retry(monkeypatch):
    routes = _routes(1827)
    del routes[1125]["nvg_seawy_cd"]
    calls = _provider(monkeypatch, routes, [i % 98 for i in range(2077)])
    original = httpx.AsyncClient.send
    attempts = []

    async def transient(self, request, **kwargs):
        if request.url.path.endswith("get-ferry-route-info-v4"):
            attempts.append(int(request.url.params["pageNo"]))
            if attempts == [1, 2]:
                return httpx.Response(502, request=request)
        return await original(self, request, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "send", transient)
    sleep = AsyncMock()
    monkeypatch.setattr(source.asyncio, "sleep", sleep)
    async with DataGoKrMaritimeClient("private") as client:
        items = await source.maritime(client, "ferry", DAY, None)
    assert attempts == [1, 2, *range(2, 22)]
    assert len(calls) == 21 + 33 + 98
    assert len(items) == 2077
    assert all(item["schedule"] and item["route"] for item in items)
    sleep.assert_awaited_once_with(2)


@pytest.mark.parametrize("wrong", ["date", "vessel", "empty"])
async def test_schedule_scope_mismatch_aborts(monkeypatch, wrong):
    _provider(monkeypatch, _routes(2), [1])
    async with DataGoKrMaritimeClient("private") as client:
        original = client.get_coastal_ferry_schedules

        async def other(**kwargs):
            if wrong == "empty":
                return []
            if wrong == "date":
                kwargs["schedule_date"] = DAY - timedelta(days=1)
            else:
                kwargs["vessel_name"] = "선박0"
            return await original(**kwargs)

        monkeypatch.setattr(client, "get_coastal_ferry_schedules", other)
        with pytest.raises(ValueError, match="여객선"):
            await source.maritime(client, "ferry", DAY, None)


def test_dagster_preserves_error_type_without_exception_message(
    monkeypatch, capsys, caplog
):
    from app.dagster import definitions as dag

    settings = SimpleNamespace(
        database_url="sqlite+aiosqlite:///:memory:", data_go_kr_service_key="private"
    )
    monkeypatch.setattr(dag, "_settings", lambda: settings)

    async def denied(*args, **kwargs):
        raise KricServerError("private https://invalid.test/?serviceKey=secret")

    monkeypatch.setattr(DataGoKrMaritimeClient, "get_coastal_ferry_statuses", denied)
    result = dag.MOBILITY_JOBS["ferry"].execute_in_process(raise_on_error=False)
    assert not result.success
    (failure,) = result.get_step_failure_events()
    metadata = failure.step_failure_data.user_failure_data.metadata
    assert metadata["error_type"].value == "kric.exceptions.KricServerError"
    logs = str(capsys.readouterr()) + caplog.text
    assert "stage=status reason=server_unknown" in logs
    assert "private" not in str(result.all_events) + logs
    assert "serviceKey=secret" not in str(result.all_events) + logs


@pytest.mark.parametrize("stage", ["status", "specs"])
@pytest.mark.parametrize("code", ["429", "22", "23", "117"])
async def test_specs_quota_stops_at_first_denial(monkeypatch, caplog, stage, code):
    calls = []

    async def respond(self, request, **kwargs):
        params = request.url.params
        status = request.url.path.endswith("/get-ferry-route-info-v4")
        if status:
            rows = [_ship(i, params["rlvtYmd"]) for i in (1, 1, 2, 3)]
        else:
            assert request.url.path.endswith("/get-psnshpspec-v3")
            rows = [{"psnshp_cd": "1", "psnshp_nm": "선박1"}]
        calls.append(params.get("psnshpNm"))
        if len(calls) == (1 if stage == "status" else 3):
            return httpx.Response(
                429 if code == "429" else 200,
                request=request,
                json={
                    "response": {"header": {"resultCode": code, "resultMsg": "private"}}
                },
            )
        return httpx.Response(
            200,
            request=request,
            json={
                "response": {
                    "header": {"resultCode": "200"},
                    "body": {
                        "items": {"item": rows},
                        "totalCount": len(rows),
                        "pageNo": 1,
                    },
                }
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", respond)
    factory = Mock()
    with pytest.raises(KricRateLimitError):
        await source.collect(factory, "specs", "private")
    factory.begin.assert_not_called()
    assert calls == ([None] if stage == "status" else [None, "선박1", "선박2"])
    assert f"KOMSA specs stage={stage} reason=quota" in caplog.text
    assert "retry=False" in caplog.text
    assert "private" not in caplog.text and "선박2" not in caplog.text
