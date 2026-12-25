"""위치 query(규약 M6). 정본은 `min_lon,min_lat,max_lon,max_lat`와 `lat,lon`이고 옛 `bbox`와 `latitude,longitude`도 받는다."""

from __future__ import annotations

from typing import Annotated

from fastapi import HTTPException, Query

type Bounds = tuple[float, float, float, float]
_Number = Annotated[float | None, Query(allow_inf_nan=False)]
_OLD_BBOX = "옛 이름. `서,남,동,북`(WGS84)을 한 문자열로 적는다. 네 값과 함께 쓰지 않는다"


def bounds_query(
    min_lon: Annotated[float | None, Query(allow_inf_nan=False, description="범위의 서쪽 경도(WGS84). 네 값을 함께 보낸다")] = None,
    min_lat: _Number = None, max_lon: _Number = None, max_lat: _Number = None,
    bbox: Annotated[str | None, Query(max_length=100, description=_OLD_BBOX, deprecated=True)] = None,
) -> Bounds:
    """서, 남, 동, 북. 서쪽이 동쪽보다 작은지와 허용 범위는 부르는 쪽이 본다."""
    values = [min_lon, min_lat, max_lon, max_lat]
    given = [value for value in values if value is not None]
    if bbox is not None and given:
        raise HTTPException(400, "`bbox`와 `min_lon,min_lat,max_lon,max_lat`를 함께 보낼 수 없습니다.")
    if bbox is not None:
        try:
            west, south, east, north = (float(part) for part in bbox.split(","))
        except ValueError:
            raise HTTPException(422, "bbox는 `서,남,동,북` 네 숫자입니다.") from None
        return west, south, east, north
    if len(given) != 4:
        raise HTTPException(422, "`min_lon`, `min_lat`, `max_lon`, `max_lat` 네 값이 모두 필요합니다.")
    return given[0], given[1], given[2], given[3]


_Lat = Annotated[float | None, Query(ge=32, le=39.5, allow_inf_nan=False)]
_Lon = Annotated[float | None, Query(ge=123, le=133, allow_inf_nan=False)]
_OldLat = Annotated[float | None, Query(ge=32, le=39.5, allow_inf_nan=False, deprecated=True, description="옛 이름. `lat`을 쓴다")]
_OldLon = Annotated[float | None, Query(ge=123, le=133, allow_inf_nan=False, deprecated=True, description="옛 이름. `lon`을 쓴다")]


def point_query(lat: _Lat = None, lon: _Lon = None, latitude: _OldLat = None, longitude: _OldLon = None) -> tuple[float, float]:
    """위도, 경도."""
    new, old = (lat, lon), (latitude, longitude)
    if any(value is not None for value in new) and any(value is not None for value in old):
        raise HTTPException(400, "`lat,lon`과 `latitude,longitude`를 함께 보낼 수 없습니다.")
    y, x = old if new == (None, None) else new
    if y is None or x is None:
        raise HTTPException(422, "`lat`와 `lon`이 모두 필요합니다.")
    return y, x
