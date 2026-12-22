from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from app.services import mobility_collection as mobility
from app.services import rest_area_collection as rest
from app.services.reference_exports import reference_below_quarter
from app.services.forest_collection import (
    INCIDENT_SOURCE,
    ForestCollectionService,
)


@pytest.mark.parametrize(
    ("previous", "current", "below"),
    [(None, 0, False), (0, 0, False), (4, 1, False), (5, 1, True), (5, 2, False)],
)
def test_reference_quarter_boundary(previous, current, below):
    assert reference_below_quarter(previous, current) is below


@pytest.mark.parametrize(
    ("baseline", "count", "suspicious"),
    [
        (None, 0, True),
        (8, 1, True),
        (8, 2, False),
        (40, 21, False),
        (40, 20, True),
        (100, 60, False),
        (100, 59, True),
        (101, 60, True),
    ],
)
def test_incident_relative_and_absolute_thresholds(baseline, count, suspicious):
    result = ForestCollectionService._highway_result_suspicious(
        tuple(range(count)), baseline, INCIDENT_SOURCE
    )
    assert result is suspicious


async def test_food_minimum_order_and_error(test_settings, monkeypatch):
    service = rest.RestAreaCollectionService(test_settings)
    state = SimpleNamespace(last_success_at=rest.now_utc())
    monkeypatch.setattr(rest, "get_or_create_state", AsyncMock(return_value=state))
    release = AsyncMock(return_value=False)
    monkeypatch.setattr(service, "_first_refusal_released", release)
    session = SimpleNamespace(scalar=AsyncMock(side_effect=[49, 49, 50, 50, 51, 51]))
    await service._refuse_shrunk_food_set(session, 1, 1)
    await service._refuse_shrunk_food_set(session, 45, 40)
    release.assert_not_awaited()
    with pytest.raises(rest.ShrunkRestAreaFoodCollectionError) as error:
        await service._refuse_shrunk_food_set(session, 45, 40)
    assert (
        str(error.value)
        == f"{rest.REST_AREA_FOOD_SOURCE}: codes 45 < 90% of previous 51; menus 40 < 80% of previous 51"
    )
    release.assert_awaited_once()


def _page(number, ids, *, total=6, pages=2):
    items = [
        SimpleNamespace(raw={"prk_center_id": key, "value": number}) for key in ids
    ]
    return SimpleNamespace(
        page_no=number, total_count=total, total_pages=pages, items=items
    )


async def test_repeated_parking_keys_count_but_never_join(monkeypatch):
    monkeypatch.setattr(mobility, "PARKING_MAX_PAGES", 3)
    fetch = AsyncMock(
        side_effect=[
            _page(1, [" A ", "B", None], total=9, pages=3),
            _page(2, ["A", "B", ""], total=9, pages=3),
            _page(3, ["A", "C", " "], total=9, pages=3),
        ]
    )
    assert await mobility.parking_index(fetch) == {
        "A": None,
        "B": None,
        "C": {"prk_center_id": "C", "value": 3},
    }
    assert fetch.await_count == 3


@pytest.mark.parametrize(
    ("last", "message"),
    [
        (_page(1, ["A"], pages=3), "주차장 페이지 변경"),
        (_page(2, ["A"], pages=3, total=7), "주차장 페이지 변경"),
        (_page(2, ["A"]), "주차장 응답 누락"),
        (_page(2, ["A"], pages=3), "주차장 페이지 한도 초과"),
    ],
)
async def test_parking_page_error_priority(monkeypatch, last, message):
    monkeypatch.setattr(mobility, "PARKING_MAX_PAGES", 2)
    fetch = AsyncMock(side_effect=[_page(1, ["A"]), last])
    with pytest.raises(ValueError) as error:
        await mobility.parking_index(fetch)
    assert str(error.value) == message
    assert fetch.await_count == 2
