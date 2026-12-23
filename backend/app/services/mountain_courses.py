"""한국등산·트레킹지원센터 숲길 GPX 여섯 자료 → 코스 원천 항목.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/travel_content.py`의 `mountain_route`. 원천 식별자와 원본 dict는
Map과 같다. 내려받기와 GPX 읽기는 `python-krmount-api`가 맡는다. 공개 파일이라 서비스키가 필요 없다. 포털이 지금 내려주는
파일을 먼저 물어보고 그 파일을 받는다. 파일 ID와 해시를 실행 기록에 남겨 어느 판을 저장했는지 알 수 있게 한다.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from hashlib import sha256

import httpx
from krmount import MountClient, Track, iter_gpx

from app.services.collection_failures import SourceFileError
from app.services.elevation import elevation_profile
from app.services.provider_transport import ProviderTransport
from app.services.source_feature_identity import make_payload_hash
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import encode_lines, in_korea, length_meters

#: 받을 자료 번호. 라이브러리에 자료가 늘어도 자동으로 받지 않는다.
COURSE_SUBSETS = {
    "15098177": "100대 명산",
    "15098179": "오감만족 숲길",
    "15098180": "백두대간 종주길",
    "15098181": "9정맥 종주길",
    "15108080": "국가숲길",
    "15108086": "전국 주요 봉우리",
}
#: 포털의 자료 설명이 밝힌 기준일. 자료마다 다르다. 설명에서 확인하지 못한 두 종주길은 비운다.
COURSE_DATES = {"15098177": "2022-01-12", "15098179": "2022-01-12", "15108080": "2026-10-14", "15108086": "2022-11-16"}
#: 산 이름과 대표 코스를 정하는 유일한 자료.
TOP_100_SUBSET = "15098177"


async def fetch_courses(context: FetchContext, *, transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    subset = str(context.subset)

    async def download() -> Fetched:
        async with MountClient(transport=ProviderTransport(transport)) as client:
            try:
                file = await client.current_file(subset)
                content = await client.download(subset, file=file)
            except ValueError as exc:
                # 라이브러리의 고정 문구다(파일 정보 오류, ZIP이 아님, 크기 초과). 응답 본문은 들어 있지 않다.
                raise SourceFileError(f"{subset}: {exc}") from exc
        return Fetched(content, {"file_id": file.file_id, "file_title": file.title,
                                 "sha256": sha256(content).hexdigest(), "bytes": len(content)})

    return await context.retry(download)


def _course(subset: str, track: Track) -> SourceFeatureRecord | str:
    """코스 하나를 만들거나 뺀 이유를 돌려준다. 끊어진 구간은 잇지 않는다."""
    lines = [line for segment in track.segments if len(set(line := [(point.lon, point.lat) for point in segment])) >= 2]
    if not lines:
        return "too_few_points"
    if any(not in_korea(lon, lat) for line in lines for lon, lat in line):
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
            "reference_date": COURSE_DATES.get(subset),
            "part_count": len(lines), "point_count": sum(map(len, lines)), "length_meters": round(length_meters(lines), 1),
            "elevation_min": min(elevations, default=None), "elevation_max": max(elevations, default=None),
            **elevation_profile([[(point.lon, point.lat, point.ele) for point in segment] for segment in track.segments]),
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
    return Selection(records=tuple(records), received=len(records) + sum(excluded.values()), excluded=dict(excluded),
                     # 폴더 구성이 달라 산 이름을 알 수 없는 코스. 저장은 하고 산길 목록에는 넣지 않는다.
                     cleared={"no_mountain_name": sum(record.attributes["mountain_name"] is None for record in records)}
                     if context.subset == TOP_100_SUBSET else {})
