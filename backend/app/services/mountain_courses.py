"""한국등산·트레킹지원센터 숲길 GPX 여섯 자료 → 코스 원천 항목.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/travel_content.py`의 `mountain_route`. 원천 식별자와 원본 dict는
Map과 같다. 내려받기와 GPX 읽기는 `python-krmount-api`가 맡는다. 공개 파일이라 서비스키가 필요 없다.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace

from krmount import MountClient, Track, iter_gpx

from app.services.source_feature_identity import make_payload_hash
from app.services.source_feature_types import FetchContext, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import encode_lines, length_meters

#: 받을 자료 번호. 라이브러리에 자료가 늘어도 자동으로 받지 않는다.
COURSE_SUBSETS = {
    "15098177": "100대 명산",
    "15098179": "오감만족 숲길",
    "15098180": "백두대간 종주길",
    "15098181": "9정맥 종주길",
    "15108080": "국가숲길",
    "15108086": "전국 주요 봉우리",
}
#: 산 이름과 대표 코스를 정하는 유일한 자료.
TOP_100_SUBSET = "15098177"


async def fetch_courses(context: FetchContext) -> bytes:
    async def download() -> bytes:
        async with MountClient() as client:
            return await client.download(str(context.subset))

    return await context.retry(download)


def _course(subset: str, track: Track) -> SourceFeatureRecord | str:
    """코스 하나를 만들거나 뺀 이유를 돌려준다. 끊어진 구간은 잇지 않는다."""
    lines = [line for segment in track.segments if len(set(line := [(point.lon, point.lat) for point in segment])) >= 2]
    if not lines:
        return "too_few_points"
    if any(not (123 <= lon <= 133 and 32 <= lat <= 39.5) for line in lines for lon, lat in line):
        return "outside_korea"
    geometry = encode_lines(lines)
    mountain = track.mountain_name if subset == TOP_100_SUBSET else None
    elevations = [point.ele for segment in track.segments for point in segment if point.ele is not None]
    raw = {
        "dataset_id": subset, "member": track.member, "name": track.name, "mountain_name": mountain,
        "part_count": len(lines), "geometry_hash": make_payload_hash(geometry.hex().upper()),
    }
    longitude, latitude = lines[0][0]
    return SourceFeatureRecord(
        source_entity_id=f"{subset}:{track.source_id}",
        name=track.name,
        # 좌표는 코스의 시작점이다. 봉우리 위치가 아니다.
        latitude=latitude, longitude=longitude,
        attributes={
            "member": track.member, "mountain_name": mountain, "is_representative": False,
            "part_count": len(lines), "point_count": sum(map(len, lines)), "length_meters": round(length_meters(lines), 1),
            "elevation_min": min(elevations, default=None), "elevation_max": max(elevations, default=None),
        },
        raw=raw, raw_payload_hash=make_payload_hash(raw), geometry_wkb=geometry,
    )


def _with_representatives(records: list[SourceFeatureRecord], previous: frozenset[str]) -> list[SourceFeatureRecord]:
    """산마다 대표 코스 하나를 정한다. 직전 대표가 남아 있으면 그대로 둔다.

    처음 고르거나 직전 대표가 사라졌을 때는 식별자가 가장 앞선 코스를 고른다. 파일 안의 순서는 보지 않는다.
    """
    by_mountain: dict[str, list[str]] = {}
    for record in records:
        if mountain := record.attributes["mountain_name"]:
            by_mountain.setdefault(mountain, []).append(record.source_entity_id)
    chosen = {min((key for key in keys if key in previous), default=min(keys)) for keys in by_mountain.values()}
    return [replace(record, attributes={**record.attributes, "is_representative": True})
            if record.source_entity_id in chosen else record for record in records]


def select_courses(archive: bytes, context: SelectContext) -> Selection:
    records: list[SourceFeatureRecord] = []
    excluded: Counter[str] = Counter(too_few_points=0, outside_korea=0)
    for track in iter_gpx(archive):
        course = _course(str(context.subset), track)
        if isinstance(course, str):
            excluded[course] += 1
        else:
            records.append(course)
    if context.subset == TOP_100_SUBSET:
        records = _with_representatives(records, context.representatives)
    return Selection(records=tuple(records), received=len(records) + sum(excluded.values()), excluded=dict(excluded))
