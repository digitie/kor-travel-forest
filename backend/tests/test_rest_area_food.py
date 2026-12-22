"""휴게소 먹거리 수집(KREX 0615 코드 + 0502 메뉴)과 `/v1/service/exports/rest-area-food`."""

from __future__ import annotations

import asyncio
import unicodedata
from datetime import date, timedelta
from types import SimpleNamespace

import pytest
from app.core.time_utils import now_utc
from app.dagster.definitions import definitions
from app.services.rest_area_collection import (
    REST_AREA_FOOD_SOURCE,
    EmptyRestAreaCollectionError,
    RestAreaCollectionService,
)
from fastapi.testclient import TestClient
from krex import Direction, MenuSeason, RestAreaCode, RestAreaFoodMenu, ServiceAreaClass

import test_service_exports as exports
from test_service_exports import HEADERS, _run, _set_state

export_client = exports.export_client

PATH = "/v1/service/exports/rest-area-food"


def _code(code: str, name: str, *, cls: str = "0", direction: str = "1", route_name: str | None = None) -> RestAreaCode:
    return RestAreaCode(
        std_rest_code=code, name=name, facility_class=ServiceAreaClass(cls), direction=Direction(direction),
        route_code="0010", route_name=route_name, service_area_code=("A" if cls == "0" else "B") + code[1:],
        address="경기 어딘가", postal_code=None, phone_number="0310000000", head_office_code=None,
        head_office_name=None, branch_office_code=None, branch_office_name=None, raw={"svarCd": code, "svarNm": name},
    )


def _menu(code: str, seq: str, name: str, price: int | None, *, best: bool = False,
          season: MenuSeason | None = MenuSeason.ALL_YEAR, rest_name: str = "서울만남(부산)휴게소") -> RestAreaFoodMenu:
    return RestAreaFoodMenu(
        std_rest_code=code, rest_area_name=rest_name, rest_code="S" + code, seq=seq, food_name=name, price=price,
        description=None, ingredients=None, is_recommended=False, is_best=best, is_premium=False, season=season,
        app_listed=True, route_code="0010", route_name="경부선", address="서울 서초구", menu_updated_on=date(2025, 8, 28),
        source_updated_on=date(2026, 11, 27), raw={"stdRestCd": code, "seq": seq},
    )


class FakeKrex:
    def __init__(self, codes, menus) -> None:
        self.codes, self.menus = codes, menus
        self.restarea = self
        self.menu_pages: list[int] = []

    async def service_area_codes(self):
        return SimpleNamespace(items=tuple(self.codes), total_count=len(self.codes), num_of_rows=None)

    async def food_menus(self, *, num_of_rows: int, page_no: int):
        self.menu_pages.append(page_no)
        start = (page_no - 1) * num_of_rows
        chunk = self.menus[start:start + num_of_rows]
        return SimpleNamespace(items=tuple(chunk), total_count=len(self.menus), num_of_rows=num_of_rows)

    async def aclose(self) -> None:
        return None


def _service(client: TestClient, fake: FakeKrex) -> RestAreaCollectionService:
    settings = client.app.state.settings
    settings.rest_area_collection_enabled = True
    settings.kex_ex_api_key = "ex-key"
    return RestAreaCollectionService(settings, client_factory=lambda **_: fake)


def test_food_export_is_hidden_until_collected_then_serves_codes_with_menus(export_client: TestClient) -> None:
    settings = export_client.app.state.settings
    assert _run(export_client, RestAreaCollectionService(settings).collect_food)["status"] == "skipped"
    assert export_client.get(PATH, headers=HEADERS).status_code == 503

    menus = [_menu("000001", str(seq), f"메뉴{seq}", 1000 * seq, best=seq == 2) for seq in range(1, 101)]
    menus.append(_menu("000161", "1", "함양 국밥", 9000, rest_name="함양(대전)휴게소"))
    fake = FakeKrex([
        _code("000001", "서울만남(부산)휴게소"),
        _code("000002", "서울만남(부산)주유소", cls="1"),
        _code("000003", "죽전(서울)휴게소", direction="0", route_name="경부선"),
    ], menus)
    result = _run(export_client, _service(export_client, fake).collect_food)
    assert result["status"] == "success"
    assert fake.menu_pages == [1, 2]  # 99행 페이지 두 장
    assert result["stored"] == 4 + 101  # 0615 3 + 0502에만 있는 코드 1 + 메뉴 101
    assert (result["field_completeness_status"], result["field_completeness_degraded"]) == ("ok", [])  # 채움률 게이트

    payload = export_client.get(PATH, headers=HEADERS, params={"limit": 2}).json()
    assert payload["collection"]["source"] == REST_AREA_FOOD_SOURCE
    assert payload["has_more"] is True
    first = payload["items"][0]
    assert first["std_rest_code"] == "000001" and first["service_area_code"] == "A00001"
    assert first["facility_class"] == "rest_area" and first["direction"] == "down"
    assert first["route_name"] == "경부선"  # 0615가 비워 준 노선명을 메뉴 행에서 채운다
    assert [menu["seq"] for menu in first["menus"][:3]] == ["1", "2", "3"]  # 숫자 순
    assert first["menus"][1] == {
        "seq": "2", "name": "메뉴2", "price": 2000, "is_best": True, "is_premium": False, "is_recommended": False,
        "season": "all_year", "app_listed": True, "menu_updated_on": "2025-08-28",
    }
    assert payload["items"][1]["facility_class"] == "gas_station" and payload["items"][1]["menus"] == []
    rest = export_client.get(PATH, headers=HEADERS, params={"cursor": payload["next_cursor"]}).json()
    assert [item["std_rest_code"] for item in rest["items"]] == ["000003", "000161"]
    orphan = rest["items"][1]
    assert orphan["name"] == "함양(대전)휴게소" and orphan["facility_class"] is None
    assert [menu["name"] for menu in orphan["menus"]] == ["함양 국밥"]

    # 다음 수집에서 빠진 메뉴는 바로 사라진다(3일 여유 없음). 가격 변경은 덮어쓴다.
    fake.menus = [
        _menu("000001", "1", "메뉴1", 1500),
        *[_menu("000001", str(seq), f"메뉴{seq}", 1000 * seq) for seq in range(2, 100)],
        _menu("000003", "7", "호두과자", 5000),
        _menu("000161", "1", "함양 국밥", 9000, rest_name="함양(대전)휴게소"),
    ]
    _run(export_client, _service(export_client, fake).collect_food)
    items = {item["std_rest_code"]: item for item in export_client.get(PATH, headers=HEADERS).json()["items"]}
    seqs = [(menu["seq"], menu["price"]) for menu in items["000001"]["menus"]]
    assert seqs[0] == ("1", 1500)
    assert len(seqs) == 99
    assert "100" not in {seq for seq, _ in seqs}
    assert [menu["name"] for menu in items["000003"]["menus"]] == ["호두과자"]

    # 메뉴 전용 코드도 다음 수집이 보지 않으면 빠진다.
    fake.menus = fake.menus[:-1]
    _run(export_client, _service(export_client, fake).collect_food)
    assert "000161" not in {item["std_rest_code"] for item in export_client.get(PATH, headers=HEADERS).json()["items"]}


def test_food_export_filters_ranked_picks_by_current_direction(export_client: TestClient) -> None:
    from app.models import RestAreaMenuPick

    # 이름과 노선이 같은 양방향에서 국밥은 공통이고 우동은 상행에서만 판매한다.
    fake = FakeKrex([
        _code("000001", "함양휴게소", direction="1"),
        _code("000002", "함양휴게소", direction="0"),
    ], [
        _menu("000001", "1", "국밥", 9000),
        _menu("000001", "2", "비빔밥", 8000),
        _menu("000001", "3", "냉면", 7500),
        _menu("000001", "4", "라면", 5000).model_copy(update={"is_recommended": True}),
        _menu("000002", "1", "국밥", 9000),
        _menu("000002", "2", "우동", 7000),
        _menu("000001", "5", "칼국수", 8000),
    ])
    service = _service(export_client, fake)
    _run(export_client, service.collect_food)

    async def save_picks(session):
        now = now_utc()
        month = now.date().replace(day=1)
        session.add_all([
            RestAreaMenuPick(std_rest_code="000001", completed_month=month, claimed_at=now,
                             menus=["칼국수", "우동", None, 1, {"이름": "라면"}, "냉면", "냉면", "국밥", "비빔밥", "라면"]),
            RestAreaMenuPick(std_rest_code="000002", completed_month=month, claimed_at=now, menus=["우동"]),
        ])

    _run(export_client, save_picks)
    # 다음 수집에서 칼국수가 빠져도 저장된 월간 추천은 그대로 남는다.
    fake.menus.pop()
    _run(export_client, service.collect_food)
    response = export_client.get(PATH, headers=HEADERS)
    assert response.status_code == 200
    items = {item["std_rest_code"]: item for item in response.json()["items"]}
    down, up = items["000001"], items["000002"]
    assert down["name"] == up["name"] and (down["direction"], up["direction"]) == ("down", "up")
    assert down["recommended_menus"] == ["냉면", "국밥", "비빔밥"]
    assert up["recommended_menus"] == ["우동"]
    assert down["menu_recommendations"] == [
        {"name": name, "matched": True} for name in down["recommended_menus"]
    ]
    assert up["menu_recommendations"] == [{"name": "우동", "matched": True}]
    # 월간 추천에 들지 않은 라면에만 도로공사의 원본 추천 표시가 있다.
    assert [(m["name"], m["is_recommended"]) for m in down["menus"]] == [
        ("국밥", False), ("비빔밥", False), ("냉면", False), ("라면", True),
    ]


def test_food_export_separates_web_only_picks_and_rechecks_each_directions_sales(export_client: TestClient) -> None:
    from app.models import RestAreaMenuPick

    fake = FakeKrex([
        _code("000001", "함양(통영)휴게소", direction="1"),
        _code("000002", "함양(대전)휴게소", direction="0"),
    ], [
        _menu("000001", "1", "국밥", 9000),
        _menu("000001", "2", "비빔밥", 8000),
        _menu("000002", "1", "우동", 7000),
        _menu("000001", "3", "칼국수", 8000),
    ])
    service = _service(export_client, fake)
    _run(export_client, service.collect_food)
    web = {"name": "수제 호두과자", "matched": False}
    soup = {"name": "국밥", "matched": True}
    noodles = {"name": "칼국수", "matched": True}

    async def save_picks(session):
        now = now_utc()
        month = now.date().replace(day=1)
        session.add_all([
            RestAreaMenuPick(std_rest_code="000001", completed_month=month, claimed_at=now, menus=[
                {"name": "우동", "matched": True}, {"name": "비빔밥", "matched": "false"},
                {"name": None, "matched": False}, {"name": "", "matched": False},
                {"name": "비빔밥", "matched": 1}, {"name": "잘못된 값", "matched": False, "extra": 1},
                web, web, {"name": unicodedata.normalize("NFD", "국밥"), "matched": True},
                soup, noodles, "비빔밥",
            ]),
            RestAreaMenuPick(std_rest_code="000002", completed_month=month, claimed_at=now, menus=[
                {"name": "군밤", "matched": False},
            ]),
        ])

    _run(export_client, save_picks)

    def read():
        response = export_client.get(PATH, headers=HEADERS)
        assert response.status_code == 200
        return {item["std_rest_code"]: item for item in response.json()["items"]}

    items = read()
    assert items["000001"]["menu_recommendations"] == [web, soup, noodles]
    assert items["000001"]["recommended_menus"] == ["국밥", "칼국수"]
    assert items["000002"]["menu_recommendations"] == [{"name": "군밤", "matched": False}]
    assert items["000002"]["recommended_menus"] == []

    # 단종 메뉴를 미일치로 돌리지 않고, 나중에 공식 목록에 오른 음식도 임의로 승격하지 않는다.
    fake.menus[-1] = _menu("000001", "3", "수제 호두과자", 5000)
    _run(export_client, service.collect_food)
    down = read()["000001"]
    assert down["menu_recommendations"] == [soup, {"name": "비빔밥", "matched": True}]
    assert down["recommended_menus"] == ["국밥", "비빔밥"]


def test_food_export_keeps_zero_price_rows_but_never_recommends_them(export_client: TestClient) -> None:
    from app.models import RestAreaMenuPick

    fake = FakeKrex([_code("000001", "서울만남(부산)휴게소"), _code("000002", "죽전휴게소")], [
        _menu("000001", "1", "매장 안내", 0),
        _menu("000001", "2", "우동", 0),
        _menu("000001", "3", "우동", 6000),
        _menu("000001", "4", "국밥", None),
        _menu("000002", "1", "안내", 0),
    ])
    _run(export_client, _service(export_client, fake).collect_food)

    async def save_picks(session):
        now = now_utc()
        month = now.date().replace(day=1)
        session.add_all([
            RestAreaMenuPick(std_rest_code="000001", completed_month=month, claimed_at=now, menus=[
                "매장 안내", {"name": "매장 안내", "matched": True},
                {"name": unicodedata.normalize("NFD", "매장 안내"), "matched": False},
                "우동", {"name": "군밤", "matched": False}, "국밥",
            ]),
            RestAreaMenuPick(std_rest_code="000002", completed_month=month, claimed_at=now,
                             menus=["안내", {"name": "군밤", "matched": False}]),
        ])

    _run(export_client, save_picks)
    response = export_client.get(PATH, headers=HEADERS)
    assert response.status_code == 200
    items = {item["std_rest_code"]: item for item in response.json()["items"]}
    item = items["000001"]
    assert [menu["price"] for menu in item["menus"]] == [0, 0, 6000, None]
    assert item["menu_recommendations"] == [
        {"name": "우동", "matched": True}, {"name": "군밤", "matched": False},
        {"name": "국밥", "matched": True},
    ]
    assert item["recommended_menus"] == ["우동", "국밥"]
    assert items["000002"]["recommended_menus"] == items["000002"]["menu_recommendations"] == []


def test_food_export_empty_picks_for_missing_invalid_and_gas_station(export_client: TestClient) -> None:
    from app.models import RestAreaMenuPick

    fake = FakeKrex([
        _code("000001", "죽전휴게소"),
        _code("000002", "죽전주유소", cls="1"),
        _code("000003", "안성휴게소"),
        _code("000004", "천안휴게소"),
    ], [_menu(f"{code:06d}", "1", "우동", 7000) for code in range(1, 5)])
    _run(export_client, _service(export_client, fake).collect_food)

    async def save_picks(session):
        now = now_utc()
        month = now.date().replace(day=1)
        # 추천이 없는 코드, 주유소에 잘못 남은 추천, 배열이 아닌 값, 미완료 선점을 구분한다.
        session.add_all([
            RestAreaMenuPick(std_rest_code="000002", menus=["우동"], completed_month=month, claimed_at=now),
            RestAreaMenuPick(std_rest_code="000003", menus={"우동": True}, completed_month=month, claimed_at=now),
            RestAreaMenuPick(std_rest_code="000004", menus=["우동"], claim_month=month, claimed_at=now),
        ])

    _run(export_client, save_picks)
    response = export_client.get(PATH, headers=HEADERS)
    assert response.status_code == 200
    assert all(item["menu_recommendations"] == [] for item in response.json()["items"])
    assert {item["std_rest_code"]: item["recommended_menus"] for item in response.json()["items"]} == {
        "000001": [], "000002": [], "000003": [], "000004": [],
    }


@pytest.mark.parametrize("codes, menus", [
    ([], [_menu("000001", "1", "우동", 7000)]),
    ([_code("000001", "서울만남(부산)휴게소")], []),
])
def test_food_collection_with_an_empty_side_fails_and_keeps_the_last_set(export_client: TestClient, codes, menus) -> None:
    fake = FakeKrex([_code("000001", "서울만남(부산)휴게소")], [_menu("000001", "1", "우동", 7000)])
    service = _service(export_client, fake)
    _run(export_client, service.collect_food)
    fake.codes, fake.menus = codes, menus
    with pytest.raises(EmptyRestAreaCollectionError):
        _run(export_client, service.collect_food)
    served = export_client.get(PATH, headers=HEADERS).json()
    assert served["items"][0]["menus"][0]["name"] == "우동"
    assert served["collection"]["last_attempt_failed"] is True
    _run(export_client, lambda session: _set_state(
        session, REST_AREA_FOOD_SOURCE, last_success_at=now_utc() - timedelta(days=3, minutes=1)))
    assert export_client.get(PATH, headers=HEADERS).status_code == 503


def test_food_job_is_scheduled_daily() -> None:
    schedule = definitions.get_schedule_def("rest_area_food_collection_job_schedule")
    assert schedule.cron_schedule == "50 3 * * *"
    assert schedule.execution_timezone == "Asia/Seoul"
    assert schedule.default_status.name == "RUNNING"


# -- 페이지 수집·축소·버린 행 (리뷰 반영) ------------------------------------------------------------------------


def _page(rows, *, total, raw_len=None, size=99):
    raw = {"list": [{}] * (len(rows) if raw_len is None else raw_len)}
    return SimpleNamespace(items=tuple(rows), total_count=total, num_of_rows=size, raw=raw)


def test_food_pages_stop_at_count_on_a_multiple_of_99_without_an_extra_call() -> None:
    from app.services.rest_area_collection import _collect_food_pages

    calls: list[int] = []

    async def fetch(page_no: int):
        calls.append(page_no)
        return _page([page_no] * 99, total=198)

    items, invalid = asyncio.run(_collect_food_pages(fetch, "menus", max_pages=300))
    assert (len(items), invalid, calls) == (198, 0, [1, 2])


def test_food_pages_fail_on_a_changing_count_or_an_early_end() -> None:
    from app.services.rest_area_collection import _collect_food_pages

    async def changing(page_no: int):
        return _page([1] * 99, total=200 + page_no)

    with pytest.raises(RuntimeError, match="changed total_count"):
        asyncio.run(_collect_food_pages(changing, "menus", max_pages=300))

    async def short(page_no: int):
        return _page([1] * 99 if page_no == 1 else [], total=200)

    with pytest.raises(RuntimeError, match="ended early"):
        asyncio.run(_collect_food_pages(short, "menus", max_pages=300))


def test_0615_is_read_once_even_if_the_count_is_off() -> None:
    """0615는 페이지 인자를 무시한다 — 같은 583행을 다시 부르지 않고 한 번에 판정한다."""
    from app.services.rest_area_collection import _collect_food_pages

    calls: list[int] = []

    async def fetch(page_no: int):
        calls.append(page_no)
        return _page([1] * 3, total=4)

    with pytest.raises(RuntimeError, match="safety limit"):
        asyncio.run(_collect_food_pages(fetch, "codes", max_pages=1))
    assert calls == [1]


def test_a_few_unparseable_rows_are_dropped_but_many_fail() -> None:
    from app.services.rest_area_collection import InvalidRestAreaFoodRowsError, _collect_food_pages

    async def one_bad(page_no: int):
        return _page([1] * 98, total=99, raw_len=99, size=99) if page_no == 1 else _page([], total=99)

    # 99행 중 1행(1.01%)은 상한(1%) 위다. 200행 중 1행은 아래다.
    with pytest.raises(InvalidRestAreaFoodRowsError):
        asyncio.run(_collect_food_pages(one_bad, "menus", max_pages=300))

    async def rare_bad(page_no: int):
        return _page([1] * 99, total=200, raw_len=100, size=100) if page_no <= 2 else _page([], total=200)

    items, invalid = asyncio.run(_collect_food_pages(rare_bad, "menus", max_pages=300))
    assert (len(items), invalid) == (198, 2)


def test_a_shrunk_food_set_fails_and_keeps_the_last_set(export_client: TestClient) -> None:
    from app.services.rest_area_collection import ShrunkRestAreaFoodCollectionError

    menus = [_menu("000001", str(seq), f"메뉴{seq}", 1000) for seq in range(1, 61)]
    fake = FakeKrex([_code("000001", "서울만남(부산)휴게소")], menus)
    service = _service(export_client, fake)
    _run(export_client, service.collect_food)
    fake.menus = menus[:47]  # 78% < 80%
    with pytest.raises(ShrunkRestAreaFoodCollectionError):
        _run(export_client, service.collect_food)
    served = export_client.get(PATH, headers=HEADERS).json()
    assert len(served["items"][0]["menus"]) == 60
    fake.menus = menus[:48]  # 80%는 받는다
    _run(export_client, service.collect_food)
    assert len(export_client.get(PATH, headers=HEADERS).json()["items"][0]["menus"]) == 48


def test_the_shrink_guard_releases_36_hours_after_the_first_refusal(export_client: TestClient) -> None:
    """원천이 정당하게 줄면 처음 거부한 뒤 다음날 받는다 — 3일 stale(503)로 굳지 않는다. 해제 시계는 마지막 성공이
    아니라 첫 거부라서, 무관한 장애로 마지막 성공이 오래됐어도 처음 온 축소 배치는 먼저 거부한다."""
    from sqlalchemy import select, update

    from app.models import CollectionRun
    from app.services.rest_area_collection import ShrunkRestAreaFoodCollectionError

    menus = [_menu("000001", str(seq), f"메뉴{seq}", 1000) for seq in range(1, 61)]
    fake = FakeKrex([_code("000001", "서울만남(부산)휴게소")], menus)
    service = _service(export_client, fake)
    _run(export_client, service.collect_food)
    _run(export_client, lambda session: _set_state(
        session, REST_AREA_FOOD_SOURCE, last_success_at=now_utc() - timedelta(hours=37)))
    fake.menus = menus[:20]
    with pytest.raises(ShrunkRestAreaFoodCollectionError):
        _run(export_client, service.collect_food)

    async def first_refusal(session):
        message = await session.scalar(select(CollectionRun.error_message).where(CollectionRun.status == "failed"))
        await session.execute(update(CollectionRun).where(CollectionRun.status == "failed").values(
            started_at=now_utc() - timedelta(hours=37)))
        await session.commit()
        return message
    assert _run(export_client, first_refusal).startswith("ShrunkRestAreaFoodCollectionError: krex_rest_area_food: menus 20")
    _run(export_client, service.collect_food)
    assert len(export_client.get(PATH, headers=HEADERS).json()["items"][0]["menus"]) == 20


def test_unmapped_direction_code_is_kept_flagged_and_counted_without_failing(export_client: TestClient) -> None:
    """krex `Direction`의 방위값(E·W)은 상·하행 표에 없다. 수집은 계속하고 원천 코드를 남겨 센다."""
    from sqlalchemy import select

    from app.models import RestAreaCode as RestAreaCodeRow

    fake = FakeKrex([
        _code("000001", "서울만남(부산)휴게소"),
        _code("000002", "동해(강릉)휴게소", direction="E"),
        _code("000003", "동해(삼척)휴게소", direction="W"),
    ], [_menu("000001", "1", "우동", 7000), _menu("000002", "1", "감자전", 8000, season=None)])
    result = _run(export_client, _service(export_client, fake).collect_food)
    assert result["status"] == "success"
    assert result["unmapped_code_count"] == 2
    # 채움률 게이트는 일부 행의 표 밖 코드로 degraded를 만들지 않는다(첫 실행, all_null 아님).
    assert result["field_completeness_status"] == "ok"

    async def rows(session):
        return {row.std_rest_code: (row.direction, dict(row.raw_item_json or {}))
                for row in (await session.scalars(select(RestAreaCodeRow))).all()}
    stored = _run(export_client, rows)
    assert stored["000001"][0] == "down" and "_unmapped_codes" not in stored["000001"][1]
    assert stored["000002"][0] is None
    assert stored["000002"][1]["_unmapped_codes"] == {"direction": "E"}
    assert stored["000002"][1]["svarCd"] == "000002"  # 원천 raw는 그대로 둔다
    assert stored["000003"][1]["_unmapped_codes"] == {"direction": "W"}
    served = {item["std_rest_code"]: item for item in export_client.get(PATH, headers=HEADERS).json()["items"]}
    assert served["000002"]["direction"] is None and served["000002"]["menus"][0]["name"] == "감자전"


def test_export_filters_unverified_prices_sentences_and_opposite_across_pages(export_client: TestClient) -> None:
    from app.models import RestAreaMenuPick

    fake = FakeKrex([
        _code("000001", "함양(통영)휴게소", direction="1", route_name="통영대전선"),
        _code("000002", "함양(대전)휴게소", direction="0", route_name="통영대전선"),
    ], [
        _menu("000001", "1", "국밥", 8000), _menu("000002", "1", "우동", 7000),
        _menu("000002", "2", "국밥", 8000), _menu("000002", "3", "한우국밥", 9000),
        _menu("000001", "2", "수제 돈가스", 9000), _menu("000001", "3", "수제돈 가스", 9500),
        _menu("000001", "4", "매장 안내", 0),
    ])
    _run(export_client, _service(export_client, fake).collect_food)

    async def save(session):
        now = now_utc()
        names = ["수제비 8천원", "튀김우동 7,000원부터", "국밥이 맛있습니다",
                 "국밥 8,000", "서울 방향 휴게소에서 가장 잘 팔리는 메뉴",
                 "한우 국밥", unicodedata.normalize("NFD", "한 우국밥"), "수제돈가스", "매장안내",
                 unicodedata.normalize("NFD", "우동"), "사이다", "원조 수제비"]
        session.add(RestAreaMenuPick(std_rest_code="000001", completed_month=now.date().replace(day=1),
                                     claimed_at=now, menus=[{"name": n, "matched": False} for n in names] + [
                                         "수제돈가스", {"name": "수제돈가스", "matched": True}, "국밥",
                                     ]))
        session.add(RestAreaMenuPick(std_rest_code="000002", completed_month=now.date().replace(day=1),
                                     claimed_at=now, menus=["한우국밥"]))

    _run(export_client, save)
    for limit in (1, 2):
        response = export_client.get(PATH, params={"limit": limit}, headers=HEADERS)
        assert response.status_code == 200
        item = response.json()["items"][0]
        assert item["std_rest_code"] == "000001"
        assert item["menu_recommendations"] == [
            {"name": "사이다", "matched": False}, {"name": "원조 수제비", "matched": False},
            {"name": "국밥", "matched": True},
        ]
        assert item["recommended_menus"] == ["국밥"]
        assert [m["name"] for m in item["menus"]] == ["국밥", "수제 돈가스", "수제돈 가스", "매장 안내"]
        if limit == 2:
            assert response.json()["items"][1]["recommended_menus"] == ["한우국밥"]
