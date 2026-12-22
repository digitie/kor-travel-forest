import asyncio

import pytest

from app.services.fuel_boundary import selected_boundary


@pytest.mark.parametrize(("sido", "sigungu"), [("", ""), (" ", "0101"), ("01", ""), ("01", " ")])
def test_unselected_never_reads_stations_or_provider(sido, sigungu):
    assert asyncio.run(selected_boundary(None, "unused", sido, sigungu)) is None


def test_unconfigured_provider():
    assert asyncio.run(selected_boundary(None, None, "01", "0101")) is None
