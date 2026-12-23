"""국립공원 탐방로 구간 → 탐방 코스, 한국보호지역 → 국립공원과 보호지역 경계.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/knps.py`. 원천 식별자와 고르는 규칙은 Map과 같다.

**탐방로.** 원천의 한 행은 코스가 아니라 구간이다. 같은 공원사무소의 같은 탐방코스 구간을 모두 이어 코스 하나로 만든다. 식별자는
`course::사무소코드::탐방코스 이름`이다. 구간의 원본은 코스의 `raw.segments`에 그대로 남긴다. 좌표는 출발점이다. 출발점을 원천의 시작점
번호로 정하지 못하면 코스 이름의 `A ~ B`를 출발과 도착으로 쓰지 않는다. 엉뚱한 곳에 이름이 붙지 않게 하기 위해서다.

**경계.** 국립공원 경계의 정본은 한국보호지역 자료의 국립공원 행이다. 이름이 비슷한 `공원경계버퍼` 자료는 3km 바깥까지 넓힌 면이라 쓰지
않는다. 여행과 관련된 지정만 저장하고 상수원, 야생생물, 특정도서 같은 지정은 뺀다.

도형 계산에 쓰는 shapely와 pyproj는 함수 안에서 부른다. 조회만 하는 백엔드가 함께 올리지 않게 하기 위해서다.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from math import isfinite
from typing import TYPE_CHECKING, Any

from knps.models import KnpsGeoRecord

from app.services.collection_failures import SourceFileError
from app.services.provider_files import fetch_knps
from app.services.source_feature_identity import make_payload_hash, normalize_korean_text, sido_name_from_code
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import in_korea

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry

#: 코스로 이은 구간이 전체의 이 비율보다 적으면 원천 모양이 바뀐 것으로 본다.
MIN_JOINED_SEGMENT_RATIO = 0.5

NATIONAL_PARK_CATEGORY = "01020101"
_NATURE, _LOCAL_PARK, _RIVER_LAKE, _COAST, _CAVE, _HERITAGE = "01020000", "01020102", "01020200", "01020300", "01020400", "01070300"
#: 저장하는 지정 종류(`DESIG_ENG`) → Map 분류 코드(육상, 연안과 해상). 국립공원은 따로 다룬다.
PROTECTED_AREA_CATEGORIES = {
    "provincial park": (_LOCAL_PARK, _LOCAL_PARK),
    "county park": (_LOCAL_PARK, _LOCAL_PARK),
    "scenic site": (_HERITAGE, _HERITAGE),
    "natural monument": (_CAVE, _CAVE),
    "wetland protected area": (_RIVER_LAKE, _COAST),
    "wetland protected area - tidal flat": (_RIVER_LAKE, _COAST),
    "ramsar site, wetland of international importance": (_RIVER_LAKE, _COAST),
    "ecosystem and landscape conservation area": (_NATURE, _COAST),
}
_LOCAL_PARKS = {"provincial park": "도립공원", "county park": "군립공원"}
#: 자료(2016년) 뒤에 국립공원이 된 곳. `WDPA_PID` → 승격일. 원천에 반영되면 지운다.
PROMOTED_NATIONAL_PARKS = {"555571373": "2023-12-31"}  # 팔공산
#: 람사르 습지는 원천에 한글 이름이 없다. 같은 곳이 습지보호지역으로도 들어 있어 이름 뒤에 `람사르 습지`를 붙여 구별한다.
_RAMSAR_NAMES = {
    "Moojechineup": "무제치늪", "Mulyeongari-oreum": "물영아리오름", "Upo Wetland": "우포늪",
    "The High Moor, Yongneup of Mt. Daeam": "대암산 용늪", "Suncheon Bay": "순천만", "Jangdo Island High Moor": "장도",
    "Dongbaekdongsan": "동백동산", "Ungok Wetland": "운곡", "Jeungdo Tidal Flat": "증도 갯벌", "Du-ung Wetland": "두웅",
    "Muan Tidal Flat": "무안 갯벌",
}
#: 이름에 붙은 지정 번호. 예: `소매물도 등대섬 (명승 제18호)`. 그 뒤에 이름이 되풀이된 행도 있어 뒤를 모두 뗀다.
_DESIGNATION_NUMBER = re.compile(r"\s*\((?:명승|천연기념물)\s*제\s*([\d-]+)\s*호\).*$")


async def fetch_trails(context: FetchContext) -> Fetched:
    return await fetch_knps(context, lambda client: client.files.read_geo_records("knps_trails"))


async def fetch_areas(context: FetchContext) -> Fetched:
    return await fetch_knps(context, lambda client: client.files.read_geo_records("knps_protected_areas"))


# 탐방로 --------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class _Segment:
    source_id: str
    serial: int
    wkt: str
    distance: float | None
    raw: Mapping[str, str | None]

    @property
    def order(self) -> tuple[int, str]:
        return self.serial, self.source_id

    def text(self, key: str) -> str | None:
        return normalize_korean_text(self.raw.get(key))

    def number(self, key: str) -> float | None:
        return _number(self.raw.get(key))


def _number(value: str | None) -> float | None:
    try:
        number = float(value or "")
    except ValueError:
        return None
    return number if isfinite(number) and number >= 0 else None


def _unmatched(*names: str | None) -> bool:
    """원천이 어느 코스에도 넣지 못한 구간의 자리표시 이름(`비매칭코스`, `Nonmatching Course`)인가."""
    joined = "".join((name or "").casefold().replace("-", "").replace(" ", "") for name in names)
    return any(mark in joined for mark in ("비매칭", "미매칭", "nonmatching", "unmatched"))


def _total(segments: Sequence[_Segment], key: str) -> int | None:
    """모든 구간에 값이 있을 때만 더한다. 하나라도 비면 모자란 합이 된다."""
    values = [segment.number(key) for segment in segments]
    return round(sum(value for value in values if value is not None)) if values and None not in values else None


def _terminals(name: str, details: Sequence[str]) -> tuple[str | None, str | None]:
    """`A ~ B` 모양의 코스 이름에서 출발과 도착을 읽는다. 없으면 하나뿐인 상세구간을 본다."""
    for text in (name, *(details if len(details) == 1 else ())):
        places = [part.strip() for part in text.split("~") if part.strip()]
        if len(places) >= 2:
            return places[0], places[-1]
    return None, None


def _texts(segments: Iterable[_Segment], key: str) -> list[str]:
    return sorted({text for segment in segments if (text := segment.text(key))})


def _trail_course(office: str, name: str, segments: list[_Segment]) -> SourceFeatureRecord | None:
    import shapely

    from app.services.route_course import (
        CourseSegmentGeometry, assemble_course, geodesic_length_m, geometry_contradicts_source)

    shapes = {segment.source_id: shapely.from_wkt(segment.wkt) for segment in segments}
    arrivals = {node for segment in segments if (node := segment.text("종점_ID"))}
    # 들어오는 구간이 없는 시작점이 출발 후보다. 원천의 구간 선은 시작점에서 종점 쪽으로 그려져 있다.
    starts = [shapely.get_coordinates(shapes[segment.source_id])[0] for segment in segments
              if (node := segment.text("시작점_ID")) and node not in arrivals
              and not geometry_contradicts_source(geodesic_length_m(shapes[segment.source_id]), segment.distance)]
    course = assemble_course(
        [CourseSegmentGeometry(segment.source_id, segment.order, segment.wkt, segment.distance) for segment in segments],
        start_near=[(float(x), float(y)) for x, y in starts] or None)
    if course is None:
        return None
    drawn = [segment for segment in segments if segment.source_id not in course.excluded_segment_ids]
    details = _texts(segments, "상세구간")
    begin, end = _terminals(name, details) if course.start_matches_hint else (None, None)
    minutes = _total(drawn, "가는시간(분)")
    raw = {"course_key": f"course::{office}::{name}",
           "segments": [{"source_id": segment.source_id, **segment.raw} for segment in segments]}
    longitude, latitude = course.start
    return SourceFeatureRecord(
        source_entity_id=raw["course_key"], name=name, latitude=latitude, longitude=longitude,
        attributes={
            "park_office_code": office, "begin_name": begin, "end_name": end, "length_meters": round(course.length_m, 1),
            "main_length_meters": round(course.main_length_m, 1), "course_shape": course.shape, "part_count": course.part_count,
            "duration_minutes": minutes or None, "return_minutes": _total(drawn, "오는시간(분)") or None,
            "detail_sections": details, "segment_count": len(segments), "excluded_segment_count": len(course.excluded_segment_ids),
            # 통제 정보는 자료 기준일(2017년)의 것이다. 지금의 통제 여부로 쓰지 않는다.
            "closed_segment_count": sum(segment.text("탐방로 통제여부") == "1" for segment in segments),
            "control_notes": _texts(segments, "통제구간 설명"),
        },
        raw=raw, raw_payload_hash=make_payload_hash(raw),
        geometry_wkb=shapely.to_wkb(shapely.from_wkt(course.wkt), byte_order=1, output_dimension=2))


def select_trails(items: Iterable[KnpsGeoRecord], _context: SelectContext | None = None) -> Selection:
    """받은 수의 단위는 구간이다. `joined`는 다른 구간과 한 코스로 이어져 줄어든 수다."""
    listed = list(items)
    excluded: Counter[str] = Counter(joined=0, unmatched=0, unnamed=0, duplicate_key=0, no_line=0)
    groups: dict[tuple[str, str], dict[str, _Segment]] = {}
    seen: set[str] = set()
    for item in listed:
        name = normalize_korean_text(item.raw.get("탐방코스(한글)") or item.name)
        if _unmatched(name, item.name_en):
            excluded["unmatched"] += 1
        elif name is None:
            excluded["unnamed"] += 1
        elif item.source_id in seen:
            excluded["duplicate_key"] += 1
        else:
            seen.add(item.source_id)
            office = normalize_korean_text(item.raw.get("공원사무소코드"))
            if office is None:
                raise SourceFileError("knps_trails: 공원사무소코드 열이 비었습니다")
            groups.setdefault((office, name), {})[item.source_id] = _Segment(
                item.source_id, int(_number(item.raw.get("일련번호")) or 0), item.geom_wkt,
                _number(item.raw.get("지리정보시스템 상 거리(m)")), item.raw)
    records = []
    for (office, name), group in sorted(groups.items()):
        record = _trail_course(office, name, sorted(group.values(), key=lambda segment: segment.order))
        if record is None or not (record.longitude and record.latitude and in_korea(record.longitude, record.latitude)):
            excluded["no_line"] += len(group)
        else:
            records.append(record)
            excluded["joined"] += len(group) - 1
    if len(records) + excluded["joined"] < len(listed) * MIN_JOINED_SEGMENT_RATIO:
        raise SourceFileError(f"knps_trails: 구간 {len(listed)}개 가운데 코스로 이은 것이 절반보다 적습니다")
    return Selection(tuple(records), len(listed), dict(excluded))


# 경계 ----------------------------------------------------------------------------------------------------------------


def _polygonal(shape: BaseGeometry) -> BaseGeometry | None:
    """겹치거나 되접힌 경계를 고치고 면만 남긴다. 그대로 두면 "이 장소가 면 안인가"의 답이 틀린다."""
    import shapely
    from shapely.geometry import MultiPolygon

    if not shape.is_valid:
        # `structure`는 바깥 선을 합친 뒤 안쪽 선을 뺀다. 기본 방식은 두 번 덮인 곳을 구멍으로 만든다.
        shape = shapely.make_valid(shape, method="structure", keep_collapsed=False)
    parts = [part for part in shapely.get_parts(shapely.get_parts(shape)) if part.geom_type == "Polygon" and not part.is_empty]
    return None if not parts else parts[0] if len(parts) == 1 else MultiPolygon(parts)


def _is_national_park(item: KnpsGeoRecord, designation: str) -> bool:
    return designation == "national park" or item.source_id in PROMOTED_NATIONAL_PARKS


def _korean_name(item: KnpsGeoRecord, designation: str, national_park: bool) -> str | None:
    name = normalize_korean_text(item.raw.get("ORIG_NAME") or item.name)
    if name is None:
        return None
    if national_park:
        base = name.removesuffix("도립공원").strip() if item.source_id in PROMOTED_NATIONAL_PARKS else name
        return base if "국립공원" in base else f"{base} 국립공원"
    if name in _RAMSAR_NAMES:
        return f"{_RAMSAR_NAMES[name]} 람사르 습지"
    if (park := _LOCAL_PARKS.get(designation)) and "공원" not in name:
        return f"{name} {park}"
    return _DESIGNATION_NUMBER.sub("", name)


def _designation(raw: Mapping[str, str | None]) -> str | None:
    """원천의 지정 이름. `시_도생태경관보전지역`처럼 적힌 것을 읽기 좋게 고친다."""
    name = normalize_korean_text(raw.get("DESIG"))
    if name and name.startswith("Ramsar"):
        return "람사르 습지"
    return name and name.replace("시_도", "시·도 ").replace("습지보호지역-갯벌", "습지보호지역(갯벌)")


def _region(value: str | None) -> str | None:
    """`KR-42` 같은 시도 코드. 여러 시도에 걸친 곳은 비운다."""
    code = (value or "").strip()
    return sido_name_from_code(code.removeprefix("KR-")) if ";" not in code else None


def select_areas(items: Iterable[KnpsGeoRecord], _context: SelectContext | None = None) -> Selection:
    import shapely
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    listed = list(items)
    records: dict[str, SourceFeatureRecord] = {}
    excluded: Counter[str] = Counter(other_designation=0, unnamed=0, no_area=0, duplicate_key=0)
    for item in listed:
        raw = dict(item.raw)
        designation = " ".join((raw.get("DESIG_ENG") or "").split()).casefold()
        national_park = _is_national_park(item, designation)
        categories = (NATIONAL_PARK_CATEGORY,) * 2 if national_park else PROTECTED_AREA_CATEGORIES.get(designation)
        if categories is None:
            excluded["other_designation"] += 1
            continue
        if (name := _korean_name(item, designation, national_park)) is None:
            excluded["unnamed"] += 1
            continue
        if item.source_id in records:
            excluded["duplicate_key"] += 1
            continue
        shape = _polygonal(shapely.from_wkt(item.geom_wkt))
        # 표시할 점은 면 안에 있어야 한다. 한가운데가 바깥이면 안쪽의 다른 점을 쓴다.
        point = None if shape is None else shape.centroid if shape.contains(shape.centroid) else shape.representative_point()
        if shape is None or point is None or not in_korea(point.x, point.y):
            excluded["no_area"] += 1
            continue
        marine = (_number(raw.get("MARINE")) or 0) > 0
        year = _number(raw.get("STATUS_YR"))
        number = _DESIGNATION_NUMBER.search(normalize_korean_text(raw.get("ORIG_NAME")) or "")
        records[item.source_id] = SourceFeatureRecord(
            source_entity_id=item.source_id, name=name, latitude=point.y, longitude=point.x, region_name=_region(raw.get("SUB_LOC")),
            attributes={
                "area_kind": "national_park" if national_park else "protected_area", "category_code": categories[marine],
                "designation": "국립공원" if national_park else _designation(raw),
                "designation_number": number.group(1) if number else None,
                "designated_year": int(PROMOTED_NATIONAL_PARKS.get(item.source_id, "")[:4] or year or 0) or None, "is_marine": marine,
                "area_square_meters": round(abs(geod.geometry_area_perimeter(shape)[0])),
            },
            raw=raw, raw_payload_hash=make_payload_hash(raw),
            geometry_wkb=shapely.to_wkb(shape, byte_order=1, output_dimension=2))
    return Selection(tuple(records.values()), len(listed), dict(excluded))
