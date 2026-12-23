"""경로와 경계 도형을 WKB로 저장하고 GeoJSON으로 돌려준다. 좌표는 배정밀도 그대로다.

GPX 원천은 한 번에 약 390만 점이라 GeoJSON으로 저장하면 몇 배가 된다. WKB는 kor-travel-map이 쓰는 shapely의 결과와 바이트까지
같다(작은 엔디언, 2차원, WGS84 경도·위도). 구간이 하나면 LineString, 여럿이면 MultiLineString이다. 구간을 잇지 않는다.

경계는 Polygon이나 MultiPolygon이다. 만드는 쪽(`app/services/national_park_routes.py`)이 shapely로 같은 모양의 WKB를 만든다. 읽을 때는
shapely가 필요 없다.
"""

from __future__ import annotations

import struct
from collections.abc import Callable, Sequence
from typing import Any

from app.services.source_feature_identity import haversine_meters

Line = Sequence[tuple[float, float]]
_LINE, _POLYGON, _MULTI_LINE, _MULTI_POLYGON = 2, 3, 5, 6


def in_korea(longitude: float, latitude: float) -> bool:
    """우리나라를 넉넉히 감싸는 사각형 안인가. 위도와 경도가 바뀌거나 자릿수가 틀린 값을 거른다."""
    return 123 <= longitude <= 133 and 32 <= latitude <= 39.5


def _line_wkb(line: Line) -> bytes:
    return struct.pack("<BII", 1, _LINE, len(line)) + struct.pack(f"<{2 * len(line)}d", *(value for point in line for value in point))


def encode_lines(lines: Sequence[Line]) -> bytes:
    if not lines:
        raise ValueError("구간이 없습니다")
    if len(lines) == 1:
        return _line_wkb(lines[0])
    return struct.pack("<BII", 1, _MULTI_LINE, len(lines)) + b"".join(map(_line_wkb, lines))


def _read_line(data: bytes, offset: int) -> tuple[list[tuple[float, float]], int]:
    order, kind, count = struct.unpack_from("<BII", data, offset)
    if (order, kind) != (1, _LINE):
        raise ValueError("지원하지 않는 도형입니다")
    start, end = offset + 9, offset + 9 + 16 * count
    return list(struct.iter_unpack("<2d", data[start:end])), end


def _read_polygon(data: bytes, offset: int) -> tuple[list[list[tuple[float, float]]], int]:
    order, kind, rings = struct.unpack_from("<BII", data, offset)
    if (order, kind) != (1, _POLYGON):
        raise ValueError("지원하지 않는 도형입니다")
    offset, polygon = offset + 9, []
    for _ in range(rings):
        start = offset + 4
        offset = start + 16 * struct.unpack_from("<I", data, offset)[0]
        polygon.append(list(struct.iter_unpack("<2d", data[start:offset])))
    return polygon, offset


def to_geojson(data: bytes) -> dict[str, Any]:
    kind = struct.unpack_from("<I", data, 1)[0]
    if kind == _LINE:
        return {"type": "LineString", "coordinates": _read_line(data, 0)[0]}
    if kind == _POLYGON:
        return {"type": "Polygon", "coordinates": _read_polygon(data, 0)[0]}
    if kind not in (_MULTI_LINE, _MULTI_POLYGON):
        raise ValueError("지원하지 않는 도형입니다")
    read: Callable[[bytes, int], tuple[list, int]] = _read_line if kind == _MULTI_LINE else _read_polygon
    offset, parts = 9, []
    for _ in range(struct.unpack_from("<I", data, 5)[0]):
        part, offset = read(data, offset)
        parts.append(part)
    return {"type": "MultiLineString" if kind == _MULTI_LINE else "MultiPolygon", "coordinates": parts}


def length_meters(lines: Sequence[Line]) -> float:
    """구간별 길이의 합(m). 지구를 구로 본 근사값이다. 끊긴 구간 사이는 더하지 않는다."""
    return sum(haversine_meters((a[1], a[0]), (b[1], b[0])) for line in lines for a, b in zip(line, line[1:], strict=False))
