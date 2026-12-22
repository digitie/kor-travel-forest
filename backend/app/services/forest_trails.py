"""산림청 등산로(PBD0000041) 구간 → 등산 코스, 지리산 둘레길(PBD0000031) → 둘레길 구간.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/krforest.py`. 원천 식별자와 잇는 규칙은 Map과 같다.

**등산로.** 원천의 한 행은 길 하나가 아니라 갈림길에서 끊긴 구간이다. 같은 산(`MNTN_CODE`)의 같은 노선(`PMNTN_NM`)에서 서로 닿는
구간을 코스 하나로 잇는다. 원천에는 시작점도 고도도 없다. 그래서 산 전체 구간의 한가운데에서 가장 먼 끝을 출발점으로 잡는다. 시간은
오르막과 내리막 시간을 따로 더하고, 하나라도 비면 비워 둔다.

**둘레길.** 원천의 이름은 `1`부터 `26`까지 번호뿐이고 한글 열은 깨져 있다. 잇지 않고 받은 선을 그대로 쓴다.

두 자료 모두 다른 자료와 같은 길이 많다. 길이의 절반 이상이 다른 자료의 선에서 30m 안이면 `duplicate_of`에 상대를 적는다. 목록과 검색은
이 값이 있는 항목을 뺀다. 번호로 찾으면 나온다. 저장된 여행이 가리키는 길이 사라지면 안 되기 때문이다.
"""

from __future__ import annotations

import asyncio
import io
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from math import fsum, isfinite
from typing import TYPE_CHECKING, Any

from krforest import ForestClient
from krforest.catalog import file_dataset
from krforest.models import ForestSpatialFeature
from krforest.spatial import SPATIAL_FEATURE_SCHEMAS, forest_spatial_features
from sqlalchemy import select

from app.models import SourceFeature
from app.services.collection_failures import SourceFileError
from app.services.provider_files import fetch_krforest
from app.services.source_feature_identity import make_payload_hash, normalize_korean_text, sido_name_from_code
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import in_korea

if TYPE_CHECKING:
    from shapely.geometry.base import BaseGeometry

MOUNTAIN_TRAILS_FILE, DULLE_TRAILS_FILE = "PBD0000041", "PBD0000031"
_LINES = frozenset({"LineString", "MultiLineString"})
#: 등산로 파일에서 한 번에 읽는 산의 수. 파일 전체를 한꺼번에 읽으면 메모리를 1.6GB 쓴다.
MOUNTAINS_PER_READ = 200
#: 코스로 이은 구간이 전체의 이 비율보다 적으면 원천 모양이 바뀐 것으로 본다.
MIN_JOINED_SEGMENT_RATIO = 0.5
#: 다른 자료와 같은 길로 보는 거리(m)와 비율. Map의 국립공원 탐방로 겹침 규칙과 같다.
OVERLAP_DISTANCE_M = 30.0
MIN_OVERLAP_RATIO = 0.5

DIFFICULTIES = {"쉬움": "easy", "중간": "moderate", "어려움": "hard"}
_HARDNESS = ("easy", "moderate", "hard")


@dataclass(frozen=True, slots=True)
class ReferenceLine:
    """겹침을 볼 다른 자료의 길 하나."""

    dataset: str
    source_entity_id: str
    name: str
    geometry_wkb: bytes


@dataclass(frozen=True, slots=True)
class Segment:
    source_id: str
    #: 산과 노선을 이은 이름. Map이 예전에 구간마다 만든 장소의 이름이다.
    name: str | None
    geometry_wkb: bytes
    raw: Mapping[str, Any]

    def text(self, key: str) -> str | None:
        value = self.raw.get(key)
        return None if value is None else normalize_korean_text(str(value))

    def number(self, key: str) -> float | None:
        try:
            value = float(self.text(key) or "")
        except ValueError:
            return None
        return value if isfinite(value) and value >= 0 else None

    @property
    def order(self) -> tuple[int, str]:
        return int(self.number("PMNTN_SN") or 0), self.source_id

    @property
    def meters(self) -> float | None:
        kilometers = self.number("PMNTN_LT")
        return None if kilometers is None else kilometers * 1000


@dataclass(frozen=True, slots=True)
class TrailFile:
    segments: tuple[Segment, ...]
    references: tuple[ReferenceLine, ...] = ()


def to_segments(items: Iterable[ForestSpatialFeature]) -> list[Segment]:
    import shapely
    from shapely.geometry import shape

    return [Segment(item.source_id, normalize_korean_text(item.name),
                    shapely.to_wkb(shape(item.geometry), byte_order=1, output_dimension=2), item.raw) for item in items]


def _archives(data: bytes) -> Iterator[bytes]:
    """산마다 ZIP이 하나씩 든 파일을 산 몇 개씩 든 ZIP으로 나눈다. 안쪽 이름을 그대로 두어 원천 식별자가 바뀌지 않는다."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        names = [name for name in archive.namelist() if name.lower().endswith(".zip")
                 and not name.lower().removesuffix(".zip").endswith(("_geojson", "_gpx"))]
        for start in range(0, len(names), MOUNTAINS_PER_READ):
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as part:
                for name in names[start:start + MOUNTAINS_PER_READ]:
                    part.writestr(name, archive.read(name))
            yield buffer.getvalue()


def _read_mountain_trails(data: bytes, schema_drift: Any) -> list[Segment]:
    try:
        return [segment for part in _archives(data) for segment in to_segments(forest_spatial_features(
            part, file_dataset(MOUNTAIN_TRAILS_FILE), geometry_types=_LINES,
            schema=SPATIAL_FEATURE_SCHEMAS[MOUNTAIN_TRAILS_FILE], schema_drift=schema_drift))]
    except zipfile.BadZipFile as exc:
        raise SourceFileError(f"{MOUNTAIN_TRAILS_FILE}: ZIP을 읽지 못했습니다") from exc


async def _references(context: FetchContext, source: str, subset: str | None = None) -> tuple[ReferenceLine, ...]:
    rows = (await context.session.execute(select(
        SourceFeature.source, SourceFeature.source_entity_id, SourceFeature.name, SourceFeature.geometry_wkb,
    ).where(SourceFeature.source == source, SourceFeature.subset.is_not_distinct_from(subset),
            SourceFeature.retired_at.is_(None), SourceFeature.geometry_wkb.is_not(None),
            ).order_by(SourceFeature.source_entity_id))).all()
    await context.session.rollback()
    return tuple(ReferenceLine(*row) for row in rows)


async def _with_references(context: FetchContext, fetched: Fetched, source: str, subset: str | None = None) -> Fetched:
    references = await _references(context, source, subset)
    # 비교할 자료를 아직 받지 않았으면 겹침을 알 수 없다. 실행 기록의 수가 0이면 그 자료를 받은 뒤 다시 수집한다.
    return replace(fetched, items=TrailFile(tuple(fetched.items), references),
                   provenance={**fetched.provenance, "compared_lines": len(references)})


async def fetch_mountain_trails(context: FetchContext) -> Fetched:
    async def read(client: ForestClient) -> Sequence[Segment]:
        data = await client.files.download(MOUNTAIN_TRAILS_FILE)
        return await asyncio.to_thread(_read_mountain_trails, data, client.schema_drift)

    return await _with_references(context, await fetch_krforest(context, read), "knps_trails")


async def fetch_dulle_trails(context: FetchContext) -> Fetched:
    async def read(client: ForestClient) -> Sequence[Segment]:
        return to_segments(await client.travel.dulle_trail_features())

    return await _with_references(context, await fetch_krforest(context, read), "krmount_courses", "15108080")


# 겹침 ----------------------------------------------------------------------------------------------------------------


def overlap_finder(references: Sequence[ReferenceLine]) -> Callable[[BaseGeometry], dict[str, Any] | None]:
    """선 하나를 받아 가장 많이 겹치는 상대를 돌려주는 함수."""
    import shapely
    from pyproj import Transformer

    project = Transformer.from_crs(4326, 5179, always_xy=True).transform

    def meters(shape: BaseGeometry) -> BaseGeometry:
        return shapely.transform(shape, project, interleaved=False)

    zones = [meters(shapely.from_wkb(line.geometry_wkb)).buffer(OVERLAP_DISTANCE_M) for line in references]
    tree = shapely.STRtree(zones)

    def find(shape: BaseGeometry) -> dict[str, Any] | None:
        line = meters(shape)
        ratios = [(min(line.intersection(zones[index]).length / line.length, 1.0), references[index])
                  for index in tree.query(line, predicate="intersects")] if line.length else []
        ratio, best = min(ratios, key=lambda item: (-item[0], item[1].source_entity_id), default=(0.0, None))
        if best is None or ratio < MIN_OVERLAP_RATIO:
            return None
        return {"dataset": best.dataset, "source_entity_id": best.source_entity_id, "name": best.name,
                "overlap_ratio": round(ratio, 3)}

    return find


# 등산로 --------------------------------------------------------------------------------------------------------------


def _most_common(names: Iterable[str]) -> str:
    """가장 많이 쓴 표기. 같으면 가나다순으로 앞선 것이다."""
    return min(Counter(names).items(), key=lambda item: (-item[1], item[0]))[0]


def _sum_or_none(values: Sequence[float | None]) -> int | None:
    """모든 구간에 값이 있을 때만 더한다. 하나라도 비면 모자란 합이 된다."""
    return round(fsum(value for value in values if value is not None)) if values and None not in values else None


def _texts(segments: Iterable[Segment], key: str) -> list[str]:
    return sorted({text for segment in segments if (text := segment.text(key))})


def _mountain_course(
    key: str, name: str, mountain: str, segments: Sequence[Segment], course: Any, duplicate_of: dict[str, Any] | None,
) -> SourceFeatureRecord:
    import shapely

    drawn = [segment for segment in segments if segment.source_id not in course.excluded_segment_ids]
    meters_by_difficulty: Counter[str] = Counter()
    for segment in drawn:
        meters_by_difficulty[DIFFICULTIES.get(segment.text("PMNTN_DFFL") or "", "unknown")] += segment.meters or 0
    code = segments[0].text("MNTN_CODE") or ""
    raw = {"course_key": key, "segments": [{"source_id": segment.source_id, **segment.raw} for segment in segments]}
    longitude, latitude = course.start
    return SourceFeatureRecord(
        source_entity_id=key, name=name, latitude=latitude, longitude=longitude, region_name=sido_name_from_code(code[:2]),
        attributes={
            "mountain_code": code, "mountain_name": mountain, "segment_name": segments[0].text("PMNTN_NM"),
            "length_meters": round(course.length_m, 1), "main_length_meters": round(course.main_length_m, 1),
            "course_shape": course.shape, "part_count": course.part_count,
            "ascent_minutes": _sum_or_none([segment.number("PMNTN_UPPL") for segment in drawn]) or None,
            "descent_minutes": _sum_or_none([segment.number("PMNTN_GODN") for segment in drawn]) or None,
            # 가장 어려운 구간의 값이다. 구간마다 다르면 난이도별 길이를 함께 본다.
            "difficulty": next((level for level in reversed(_HARDNESS) if level in meters_by_difficulty), None),
            "difficulty_meters": {level: round(length) for level, length in sorted(meters_by_difficulty.items())},
            "surfaces": _texts(drawn, "PMNTN_MTRQ"), "risks": _texts(drawn, "PMNTN_RISK"), "main_points": _texts(drawn, "PMNTN_MAIN"),
            "reference_date": max(_texts(segments, "DATA_STDR_"), default=None),
            "segment_count": len(segments), "excluded_segment_count": len(course.excluded_segment_ids),
            "duplicate_of": duplicate_of,
        },
        raw=raw, raw_payload_hash=make_payload_hash(raw),
        geometry_wkb=shapely.to_wkb(shapely.from_wkt(course.wkt), byte_order=1, output_dimension=2))


def _usable(file: TrailFile, excluded: Counter[str], named: Callable[[Segment], bool]) -> list[Segment]:
    segments: dict[str, Segment] = {}
    for segment in file.segments:
        if not named(segment):
            excluded["unnamed"] += 1
        elif segment.source_id in segments:
            excluded["duplicate_key"] += 1
        else:
            segments[segment.source_id] = segment
    return list(segments.values())


def select_mountain_trails(file: TrailFile, _context: SelectContext | None = None) -> Selection:
    """받은 수의 단위는 구간이다. `joined`는 다른 구간과 한 코스로 이어져 줄어든 수다."""
    import shapely

    from app.services.route_course import CourseSegmentGeometry, assemble_course, connected_segment_groups

    excluded: Counter[str] = Counter(joined=0, unnamed=0, duplicate_key=0, no_line=0)
    routes: dict[tuple[str, str | None], list[Segment]] = defaultdict(list)
    mountains: dict[str, list[Segment]] = defaultdict(list)
    segments = _usable(file, excluded, lambda item: item.text("MNTN_CODE") is not None and bool(item.text("MNTN_NM") or item.name))
    # 받은 순서와 관계없이 같은 코스가 나오도록 원천 순번으로 늘어놓는다.
    for segment in sorted(segments, key=lambda item: item.order):
        code = segment.text("MNTN_CODE") or ""
        routes[code, segment.text("PMNTN_NM")].append(segment)
        mountains[code].append(segment)
    names, centers = {}, {}
    for code, members in mountains.items():
        names[code] = _most_common(member.text("MNTN_NM") or member.name or code for member in members)
        bounds = shapely.bounds(shapely.from_wkb([member.geometry_wkb for member in members]))
        centers[code] = (fsum((box[0] + box[2]) / 2 for box in bounds) / len(members),
                         fsum((box[1] + box[3]) / 2 for box in bounds) / len(members))
    find_overlap = overlap_finder(file.references)
    records: dict[str, SourceFeatureRecord] = {}
    for (code, route), members in sorted(routes.items(), key=lambda item: (item[0][0], item[0][1] or "")):
        by_id = {member.source_id: member for member in members}
        groups = connected_segment_groups([CourseSegmentGeometry(
            member.source_id, member.order, shapely.from_wkb(member.geometry_wkb).wkt, member.meters) for member in members])
        base = f"{names[code]} {route}" if route is not None and route != names[code] else f"{names[code]} 등산로"
        for number, group in enumerate(groups, 1):
            joined = [by_id[item.segment_id] for item in group]
            course = assemble_course(group, start_far_from=centers[code])
            if course is None or not in_korea(*course.start):
                excluded["no_line"] += len(joined)
                continue
            key = f"course::{code}::{route or '-'}::{joined[0].order[0]}"
            if key in records:
                key = f"{key}::{joined[0].source_id}"
            records[key] = _mountain_course(
                key, base if len(groups) == 1 else f"{base} {number}", names[code], joined, course,
                find_overlap(shapely.from_wkt(course.wkt)))
            excluded["joined"] += len(joined) - 1
    if len(records) + excluded["joined"] < len(file.segments) * MIN_JOINED_SEGMENT_RATIO:
        raise SourceFileError(f"{MOUNTAIN_TRAILS_FILE}: 구간 {len(file.segments)}개 가운데 코스로 이은 것이 절반보다 적습니다")
    return Selection(tuple(records.values()), len(file.segments), dict(excluded))


# 둘레길 --------------------------------------------------------------------------------------------------------------


def select_dulle_trails(file: TrailFile, _context: SelectContext | None = None) -> Selection:
    import shapely
    from pyproj import Geod

    geod = Geod(ellps="WGS84")
    find_overlap = overlap_finder(file.references)
    excluded: Counter[str] = Counter(unnamed=0, duplicate_key=0, duplicate_line=0, no_line=0)
    records: list[SourceFeatureRecord] = []
    drawn: set[bytes] = set()
    for segment in sorted(_usable(file, excluded, lambda item: item.name is not None),
                          key=lambda item: (len(item.name or ""), item.name, item.source_id)):
        line = shapely.from_wkb(segment.geometry_wkb)
        start = shapely.get_coordinates(line)[:1]
        if not len(start) or not in_korea(*start[0]):
            excluded["no_line"] += 1
            continue
        # 같은 선을 다른 번호로 한 번 더 담은 행이 있다. 번호가 앞선 것을 남긴다.
        if (same := shapely.to_wkb(shapely.normalize(line))) in drawn:
            excluded["duplicate_line"] += 1
            continue
        drawn.add(same)
        raw = {"source_id": segment.source_id, **segment.raw}
        records.append(SourceFeatureRecord(
            source_entity_id=segment.source_id, name=f"지리산 둘레길 {segment.name}",
            latitude=float(start[0][1]), longitude=float(start[0][0]),
            attributes={"section_number": segment.name, "length_meters": round(geod.geometry_length(line), 1),
                        "duplicate_of": find_overlap(line)},
            raw=raw, raw_payload_hash=make_payload_hash(raw), geometry_wkb=segment.geometry_wkb))
    return Selection(tuple(records), len(file.segments), dict(excluded))
