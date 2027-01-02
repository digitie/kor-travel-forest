"""표 파일과 목록 API의 행을 원천 항목으로 바꾸고, 이름으로 이미 있는 장소를 찾는 공통 처리.

받기와 읽기는 라이브러리가 맡는다. 여기서는 읽은 행의 값을 다듬고 고르기만 한다.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from app.services.source_feature_identity import haversine_meters, make_payload_hash, normalize_korean_text
from app.services.source_feature_types import Link, LinkRow, Selection, SourceFeatureRecord
from app.services.source_geometry import in_korea

#: 이름이 같아도 이보다 멀면 다른 곳이다. 수목원과 휴양림은 대표점을 잡는 자리가 자료마다 달라 넉넉히 둔다.
SAME_FACILITY_M = 5000.0


@dataclass(frozen=True, slots=True)
class Table:
    """파일 하나의 행과 제공기관이 파일에 적은 기준일."""

    rows: tuple[Mapping[str, Any], ...]
    reference_date: str | None = None
    #: 함께 읽은 자료. 파일마다 하나씩이다.
    others: tuple[Table, ...] = ()
    #: 받은 날(한국 시각). 지난 기간을 빼는 자료만 쓴다.
    today: date | None = None


def text(row: Mapping[str, Any], key: str) -> str | None:
    value = row.get(key)
    return normalize_korean_text(str(value)) if value is not None else None


def number(row: Mapping[str, Any], key: str) -> float | int | None:
    """0보다 큰 수. 원천은 모르는 값을 0으로 적는다."""
    try:
        value = float(str(row.get(key) or "").replace(",", ""))
    except ValueError:
        return None
    return None if not 0 < value < 1e12 else int(value) if value.is_integer() else value


def position(latitude: Any, longitude: Any) -> dict[str, float]:
    """우리나라 안의 좌표만 쓴다. 바뀐 열이나 틀린 값은 비운다."""
    try:
        lat, lon = float(latitude), float(longitude)
    except (TypeError, ValueError):
        return {}
    return {"latitude": lat, "longitude": lon} if in_korea(lon, lat) else {}


def record(row: Mapping[str, Any] | Sequence[Mapping[str, Any]], key: str | None, name: str | None, attributes: dict[str, Any],
           **values: Any) -> SourceFeatureRecord | None:
    """번호나 이름이 없으면 항목을 만들지 않는다. 행 여러 개를 모은 항목은 행을 모두 `rows`에 남긴다."""
    if key is None or name is None:
        return None
    raw = dict(row) if isinstance(row, Mapping) else {"rows": [dict(part) for part in row]}
    return SourceFeatureRecord(source_entity_id=key, name=name, attributes=attributes, raw=raw,
                               raw_payload_hash=make_payload_hash(raw), **values)


def select_rows(rows: Iterable[Mapping[str, Any]], build: Callable[[Mapping[str, Any]], SourceFeatureRecord | None]) -> Selection:
    """행마다 항목 하나. 번호나 이름이 빈 행과, 같은 번호가 다시 나온 행은 뺀다."""
    return select_groups(((row,) for row in rows), lambda group: build(group[0]))


def select_groups(
    groups: Iterable[Sequence[Mapping[str, Any]]], build: Callable[[Sequence[Mapping[str, Any]]], SourceFeatureRecord | None],
) -> Selection:
    """행 묶음마다 항목 하나. 한 항목으로 합친 행은 `joined`로 센다."""
    records: dict[str, SourceFeatureRecord] = {}
    excluded: Counter[str] = Counter(unnamed=0, duplicate_key=0)
    received = joined = 0
    for group in groups:
        received += len(group)
        found = build(group)
        reason = "unnamed" if found is None else "duplicate_key" if found.source_entity_id in records else None
        if reason:
            excluded[reason] += len(group)
            continue
        joined += len(group) - 1
        records[found.source_entity_id] = found
    return Selection(tuple(records.values()), received, {**excluded, **({"joined": joined} if joined else {})})


def grouped(rows: Iterable[Mapping[str, Any]], *keys: str) -> list[list[Mapping[str, Any]]]:
    """앞의 열이 모두 같은 행끼리. 처음 나온 순서를 지킨다."""
    found: dict[tuple[str | None, ...], list[Mapping[str, Any]]] = defaultdict(list)
    for row in rows:
        found[tuple(text(row, key) for key in keys)].append(row)
    return list(found.values())


# 이름으로 찾기 -------------------------------------------------------------------------------------------------------


def plain_name(name: str | None) -> str:
    """띄어쓰기, 괄호 속 설명, 앞의 `국립`을 뺀 이름."""
    return re.sub(r"\s|[·ㆍ]|\([^)]*\)|^국립", "", normalize_korean_text(name) or "")


def _apart(row: LinkRow, place: LinkRow, limit_m: float) -> bool:
    if None in (row.latitude, row.longitude, place.latitude, place.longitude):
        return False
    return haversine_meters((row.latitude, row.longitude), (place.latitude, place.longitude)) > limit_m


def match_by_name(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    """이름이 같은 장소. 시도가 다르거나 멀면 다른 곳이다. 한 자료 안에 후보가 둘 이상이면 붙이지 않는다."""
    named: dict[tuple[str, str], list[LinkRow]] = defaultdict(list)
    for place in places:
        named[place.source, plain_name(place.name)].append(place)
    sources = sorted({place.source for place in places})
    for row in rows:
        for source in sources:
            found = [place for place in named.get((source, plain_name(row.name)), ())
                     if not (row.region_name and place.region_name and row.region_name != place.region_name)
                     and not _apart(row, place, SAME_FACILITY_M)]
            if len(found) == 1:
                yield Link(row.id, found[0].id, "name")
