"""이관 전 Map 합성 ID와 주유소 응답 필드를 함께 고정한다."""

from types import SimpleNamespace

import pytest
from kortravelcommon.feature.markers import FUEL_STATION
from pydantic import ValidationError

from app.forest_dto import StateAddress
from app.forest_records import station


def test_legacy_id():
    assert FUEL_STATION.feature_id("A0000001") == "f_global_p_a4bf259baa088cf8"


def test_marker_projections_keep_public_fields():
    row = SimpleNamespace(
        id=1, source_station_id=" A0000001 ", name="시험", longitude=127, latitude=37)
    value = station(row)
    assert FUEL_STATION.matches("A0000001", value)
    assert (value["marker_icon"], value["marker_color"]) == ("fuel", "P-08")
    assert "source_type" not in value
    row.source_station_id = " "
    with pytest.raises(ValueError):
        station(row)
    with pytest.raises(ValidationError):
        StateAddress(raw={})
