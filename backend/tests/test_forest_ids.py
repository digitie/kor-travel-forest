"""이관 전 Map 합성 ID와 실제 교통 응답 필드를 함께 고정한다."""

from types import SimpleNamespace

import pytest
from kortravelcommon.feature.markers import (
    AIRPORT,
    FUEL_STATION,
    HIGHWAY_INCIDENT,
    REST_AREA,
    REST_AREA_FUEL_PRICE,
)
from pydantic import ValidationError

from app.forest_dto import StateAddress
from app.forest_records import airport, incident, station


@pytest.mark.parametrize(("spec", "key", "expected"), [
    (FUEL_STATION, "A0000001", "f_global_p_a4bf259baa088cf8"),
    (AIRPORT, "ICN", "f_global_p_9647fb3d29d15e57"),
    (HIGHWAY_INCIDENT, "부산방향::03", "f_global_n_c213e48da10ab92d"),
    (REST_AREA, "행담도휴게소::::", "f_global_p_f5998b08d219fe47"),
    (REST_AREA_FUEL_PRICE, "A00001", "f_global_p_9d9d43dd8ebe095a"),
])
def test_legacy_ids(spec, key, expected):
    assert spec.feature_id(key) == expected


def test_marker_projections_keep_public_fields():
    row = SimpleNamespace(
        id=1, source_station_id=" A0000001 ", name="시험", longitude=127, latitude=37,
        code="icn", name_korean="인천", name_english="Incheon", icao_code=None, municipality=None,
        occurred_date=None, occurred_time=None, route_no=None, route_name=None, direction="부산방향",
        point_name=None, incident_type_code="03", incident_type=None, process_status=None,
        process_status_code=None, congestion_length=None, message=None,
    )
    for value, spec, key, icon, color in [
        (station(row), FUEL_STATION, "A0000001", "fuel", "P-08"),
        (airport(row), AIRPORT, "ICN", "airport", "P-10"),
        (incident(row), HIGHWAY_INCIDENT, "부산방향::03", "roadblock", "P-13"),
    ]:
        assert spec.matches(key, value)
        assert (value["marker_icon"], value["marker_color"]) == (icon, color)
        assert "source_type" not in value
    row.source_station_id = " "
    with pytest.raises(ValueError):
        station(row)
    with pytest.raises(ValidationError):
        StateAddress(raw={})
