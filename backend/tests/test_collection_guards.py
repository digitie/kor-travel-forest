from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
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

