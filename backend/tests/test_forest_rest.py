"""휴게소 읽기 모델의 식별·공개 범위·링크 회귀."""

import json
from datetime import UTC, datetime

import pytest
import test_rest_area_food as food
import test_service_exports as exports
from app.models import RestAreaFuelPrice
from app.schemas import (
    ExportRestArea,
    ExportRestAreaFood,
    ExportRestAreaFoodMenu,
    ExportRestAreaFuelPrice,
)
from app.services.rest_area_collection import (
    RestAreaCollectionService,
    rest_area_identity,
)
from app.forest_rest import _assemble, build_rest
from kortravelcommon.feature import make_feature_id
from sqlalchemy import update

export_client = exports.export_client
NOW = datetime(2026, 10, 10, tzinfo=UTC)


def test_rest_snapshot_real_projection(export_client):
    async def snapshot(session):
        result = await build_rest(
            session,
            [
                {
                    "feature_id": "station",
                    "name": "서울만남(부산)주유소",
                    "coord": {"lon": 126.8, "lat": 36.9},
                },
                {
                    "feature_id": "far",
                    "name": "서울만남(부산)주유소",
                    "coord": {"lon": 127, "lat": 36.9},
                },
                {"feature_id": "unknown", "name": "서울만남", "coord": None},
            ],
        )
        assert session.in_transaction()
        return result

    run = exports._run
    assert run(export_client, snapshot)["items"] == []
    settings = export_client.app.state.settings
    settings.rest_area_collection_enabled = True
    settings.data_go_kr_service_key = "test"
    settings.kex_ex_api_key = "test"
    fake = exports.FakeKrex(
        [exports._rest_area("서울만남(부산)")], [exports._fuel("A00001", 1700)]
    )
    service = RestAreaCollectionService(settings, client_factory=lambda **_: fake)
    run(export_client, service.collect_references)
    run(export_client, service.collect_fuel_prices)
    assert run(export_client, snapshot)["food"] == {}
    codes = food.FakeKrex(
        [
            food._code("000001", "서울만남(부산)휴게소"),
            food._code("000002", "서울만남(부산)주유소", cls="1"),
        ],
        [food._menu("000001", "1", "국밥", 8000, best=True)],
    )
    run(export_client, food._service(export_client, codes).collect_food)

    async def set_code(session):
        await session.execute(
            update(RestAreaFuelPrice).values(service_area_code2="000002")
        )

    run(export_client, set_code)
    data = run(export_client, snapshot)
    assert '"raw"' not in json.dumps(data, allow_nan=False)
    (item,) = data["items"]
    assert item["name"] == "서울만남휴게소(부산방향)"
    assert item["feature_id"] == make_feature_id(
        bjd_code=None,
        kind="place",
        category="06040101",
        source_type="kor-travel-transport:transport_rest_areas",
        source_natural_key="서울만남(부산)::서해안고속도로::목포방향",
    )
    assert list(data["aliases"].values()) == [item["feature_id"]]
    (price,) = item["fuel_prices"]
    assert price["gasoline_price"] == 1700
    assert price["kind"] == "price" and not {"marker_icon", "marker_color", "category"}.intersection(price)
    assert price["feature_id"] == make_feature_id(
        bjd_code=None,
        kind="price",
        category="06040101",
        source_type="kor-travel-transport:transport_rest_area_fuel_prices",
        source_natural_key="A00001",
    )
    assert data["join"]["matched"] == data["price_count"] == 1
    assert set(data["paired"]) == {"station"}
    menu = data["food"][item["feature_id"]]
    assert menu == data["paired"]["station"]["rest_area"]
    assert menu["featured"][0]["name"] == "국밥"


def _area(route="", lon=127):
    return ExportRestArea(
        source="test",
        name="중앙",
        natural_key=rest_area_identity("중앙", route, None),
        route_name=route,
        longitude=lon,
        latitude=36,
        first_seen_at=NOW,
        last_seen_at=NOW,
    )


def test_legacy_and_collision():
    current = _area("가")
    result = _assemble([_area(), current], [], [], [], None)
    assert len(result["items"]) == len(result["aliases"]) == 1
    result = _assemble([_area(), current, _area("나", 0)], [], [], [], None)
    assert len(result["items"]) == 2 and result["aliases"] == {}
    assert result["items"][1]["coord"] is None
    assert _assemble([current, current], [], [], [], None)["items"] == []
    with pytest.raises(ValueError, match="자연키"):
        _assemble([current.model_copy(update={"name": "다"})], [], [], [], None)


def test_route_conflict_and_price_ambiguity():
    foods = [
        ExportRestAreaFood(
            first_seen_at=NOW,
            last_seen_at=NOW,
            source="test",
            name="중앙휴게소",
            std_rest_code="a",
            facility_class="rest_area",
            route_code="1",
            menus=[],
        ),
        ExportRestAreaFood(
            first_seen_at=NOW,
            last_seen_at=NOW,
            source="test",
            name="중앙주유소",
            std_rest_code="b",
            facility_class="gas_station",
            route_code="2",
            menus=[],
        ),
    ]
    price = ExportRestAreaFuelPrice(
        source="test",
        service_area_code="one",
        service_area_code2=" b ",
        observed_at=NOW,
    )
    result = _assemble([_area()], [price], foods, [], NOW)
    assert result["items"][0]["fuel_prices"] == []
    assert result["join"]["ambiguous"] == 1 and result["join"]["reason"] == "no_matches"
    assert result["food"] == {}
    with pytest.raises(ValueError, match="표준 코드 중복"):
        _assemble([_area()], [price, price], foods, [], NOW)


def test_merged_food_filters_duplicates_and_removed_recommendations():
    menu = ExportRestAreaFoodMenu(seq="1", name="국밥", price=8000)
    area = ExportRestAreaFood(
        first_seen_at=NOW,
        last_seen_at=NOW,
        source="test",
        name="중앙휴게소",
        std_rest_code="a",
        facility_class="rest_area",
        menus=[menu],
        menu_recommendations=[{"name": "국밥", "matched": True}],
    )
    extra = ExportRestAreaFood(
        first_seen_at=NOW,
        last_seen_at=NOW,
        source="test",
        name="중앙휴게소",
        std_rest_code="c",
        menus=[menu],
        menu_recommendations=[{"name": "종료", "matched": True}],
    )
    (state,) = _assemble([_area()], [], [area, extra], [], NOW)["food"].values()
    assert state["link_method"] == "name_merged"
    assert state["menu_count"] == 1 and state["recommended_menus"] == ["국밥"]


async def test_saved_alias_keeps_recommendations_without_mutating_current_or_paired(monkeypatch):
    from unittest.mock import AsyncMock

    from app import forest_state as state
    from app.forest_index import Index
    from kortravelcommon.feature.markers import REST_AREA

    monkeypatch.setattr(state, "now_utc", lambda: NOW)

    def make(recommend):
        food = ExportRestAreaFood(
            first_seen_at=NOW, last_seen_at=NOW, source="test", name="중앙휴게소",
            std_rest_code="a", facility_class="rest_area",
            menus=[ExportRestAreaFoodMenu(seq="1", name="국밥", price=8000)],
            menu_recommendations=[{"name": "국밥", "matched": True}] if recommend else [],
        )
        data = _assemble([_area("가")], [], [food], [], NOW)
        (place,) = data.pop("items")
        assert REST_AREA.matches(place["natural_key"], place)
        (menu,) = data["food"].values()
        data["paired"]["station"] = {"rest_area": menu}
        return Index(state.REST, 1, [place], data)

    rest = make(True)
    ((alias, current),) = rest.extra["aliases"].items()
    fuel = Index(state.FUEL, 1, [{"feature_id": "station"}])
    snap = state.Snapshot(None, None, dict.fromkeys(state.SOURCES, NOW), {})
    snap.index = AsyncMock(side_effect=lambda k: fuel if k == state.FUEL else rest)
    monkeypatch.setattr(state.records, "hydrate", AsyncMock(side_effect=lambda session, rows: rows))
    old = await snap.detail(state.REST, alias)
    assert old["food"]["feature_id"] == old["item"]["feature_id"] == alias
    assert old["food"]["recommended_menus"] == ["국밥"]
    assert old["food"]["menu_recommendations"] == [{"name": "국밥", "matched": True}]
    canonical = await snap.detail(state.REST, current)
    paired = await snap.detail(state.FUEL, "station")
    assert paired["rest_area_food"]["rest_area"] == canonical["food"]
    assert canonical["food"]["feature_id"] == current != alias
    assert old["food_freshness"] == canonical["food_freshness"] == paired["food_freshness"]
    assert make(True).generation == rest.generation
    assert make(False).generation != rest.generation
