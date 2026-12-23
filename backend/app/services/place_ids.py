"""밖에 알리는 장소 번호(`place_ids`)를 만들고, kor-travel-map의 장소 번호를 이어받는다(ADR-023).

- forest 번호는 데이터셋과 원천 식별자로 정해진다. DB를 새로 만들어도 같다.
- Map 번호는 한 번 가져온다. 저장된 여행이 가리키던 번호가 그대로 forest에서도 통한다.

Map 장소와 forest 항목은 원천 식별자로 잇는다. 식별자가 다르면 같은 데이터셋에서 이름이 같고 가까운 항목을 찾는다. 후보가 둘 이상이거나
없으면 잇지 않고 이유를 보고한다. 틀린 장소로 잇는 것보다 못 찾았다고 알리는 쪽이 낫다. 잇지 못한 장소는 Map에 있던 이름과 위치 그대로
은퇴한 항목으로 만들어 둔다. 저장된 여행에 든 곳이 Map과 함께 사라지지 않게 하기 위해서다.

탐방로와 등산로는 Map이 예전에 구간마다 장소를 만들었다. 저장된 여행에 그 번호가 남아 있으므로, 구간의 원천 번호와 이름이 모두 맞는
코스로 잇는다.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import exists, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import now_utc
from app.models import PlaceId, SourceFeature
from app.services.source_feature_identity import haversine_meters, make_payload_hash, normalize_korean_text

#: 바꾸면 forest가 만든 모든 장소 번호가 바뀐다.
PLACE_NAMESPACE = UUID("6f0c3d0e-5b0f-5c53-9f55-1a7f2a1d7c11")
#: 이름이 같은 항목을 같은 장소로 보는 최대 거리(m).
SAME_NAME_DISTANCE_M = 200.0
#: 데이터셋마다 다른 거리(m). 경계와 긴 길의 대표점은 잡는 방법에 따라 크게 달라진다.
SAME_NAME_DISTANCES_M = {"knps_protected_areas": 100_000.0, "krforest_dulle_trails": 30_000.0}
#: Map에만 있던 데이터셋 → 같은 장소를 담은 데이터셋.
MAP_DATASETS = {"knps_park_boundaries": "knps_protected_areas"}
#: 원천 식별자가 같아도 이름이 다르고 이보다 멀면 다른 장소다. 원천이 번호를 다시 매긴 것이다. 수집도 이 기준으로 거절한다.
SAME_ID_DISTANCE_M = 2000.0
_BATCH = 1000


def forest_place_id(source: str, source_entity_id: str) -> UUID:
    return uuid5(PLACE_NAMESPACE, f"{source}|{source_entity_id}")


async def _touch(session: AsyncSession, feature_ids: Iterable[int], now: datetime) -> None:
    """번호나 번호에 붙은 것이 달라진 항목이다. 장소를 보관하는 쪽이 다시 읽게 한다."""
    ids = sorted(set(feature_ids))
    for start in range(0, len(ids), _BATCH):
        await session.execute(update(SourceFeature).where(SourceFeature.id.in_(ids[start:start + _BATCH])).values(
            revision=SourceFeature.revision + 1, changed_at=now).execution_options(synchronize_session=False))


async def assign_place_ids(session: AsyncSession, source: str, now: datetime) -> int:
    """번호가 없는 항목에 forest 번호를 붙인다. 부른 쪽이 commit한다.

    이름이 바뀐 장소로 번호를 옮긴(`move_place_ids`) 옛 항목이 되살아나면 그 항목의 forest 번호를 도로 가져온다. 번호를 옮긴 채 은퇴해 있는
    동안은 그대로 둔다.
    """
    rows = (await session.execute(select(SourceFeature.id, SourceFeature.source_entity_id, SourceFeature.retired_at).where(
        SourceFeature.source == source, ~exists().where(PlaceId.source_feature_id == SourceFeature.id)))).all()
    numbers = {forest_place_id(source, row.source_entity_id): row for row in rows}
    asked = list(numbers)
    moved = {row.place_id: row.source_feature_id for start in range(0, len(asked), _BATCH) for row in (await session.execute(
        select(PlaceId.place_id, PlaceId.source_feature_id).where(PlaceId.place_id.in_(asked[start:start + _BATCH])))).all()}
    for number, holder in moved.items():
        if numbers[number].retired_at is None:
            await _touch(session, [holder, numbers[number].id], now)
            await session.execute(update(PlaceId).where(PlaceId.place_id == number).values(
                source_feature_id=numbers[number].id, is_primary=True).execution_options(synchronize_session=False))
    rows = [row for number, row in numbers.items() if number not in moved]
    for start in range(0, len(rows), _BATCH):
        await session.execute(insert(PlaceId), [
            {"place_id": forest_place_id(source, row.source_entity_id), "source_feature_id": row.id, "origin": "forest",
             "is_primary": True, "created_at": now} for row in rows[start:start + _BATCH]])
    return len(rows)


class PlaceMoveError(ValueError):
    """옮길 수 없는 번호다. 아무것도 바꾸지 않았다."""


@dataclass(frozen=True, slots=True)
class Rename:
    """사라진 항목과, 이름만 바뀐 같은 곳으로 보이는 새 항목."""

    dataset: str
    old_id: UUID
    old_name: str
    new_id: UUID
    new_name: str
    distance_meters: int


async def rename_candidates(session: AsyncSession) -> list[Rename]:
    """이름이 바뀌어 번호가 끊긴 것으로 보이는 장소. 사람이 보고 하나씩 옮긴다.

    원천이 번호를 주지 않는 자료는 이름으로 식별자를 만든다. 이름이 바뀌면 옛 항목은 은퇴하고 새 항목이 생긴다. 은퇴할 무렵 200m 안에 새로
    생긴 항목을 찾는다. 확신할 수 없으므로 자동으로 옮기지 않는다.
    """
    rows = (await session.execute(select(
        SourceFeature.source, SourceFeature.name, SourceFeature.latitude, SourceFeature.longitude, SourceFeature.first_seen_at,
        SourceFeature.retired_at, PlaceId.place_id,
    ).join(PlaceId, PlaceId.source_feature_id == SourceFeature.id).where(
        PlaceId.is_primary.is_(True), SourceFeature.latitude.is_not(None)).order_by(SourceFeature.id))).all()
    gone, alive = [row for row in rows if row.retired_at], defaultdict(list)
    for row in rows:
        if row.retired_at is None:
            alive[row.source].append(row)
    found = []
    for old in gone:
        for new in alive[old.source]:
            if new.first_seen_at < old.retired_at - timedelta(days=1):
                continue
            meters = haversine_meters((old.latitude, old.longitude), (new.latitude, new.longitude))
            if meters <= SAME_NAME_DISTANCE_M:
                found.append(Rename(old.source, old.place_id, old.name, new.place_id, new.name, round(meters)))
    return found


async def move_place_ids(session: AsyncSession, old_id: UUID, new_id: UUID) -> int:
    """사라진 장소의 번호를 모두 새 장소의 옛 번호로 옮긴다. 저장된 여행의 번호가 새 장소를 가리킨다. 부른 쪽이 commit한다."""
    rows = {row.place_id: row for row in (await session.execute(select(
        PlaceId.place_id, SourceFeature.id, SourceFeature.source, SourceFeature.retired_at,
    ).join(SourceFeature, SourceFeature.id == PlaceId.source_feature_id).where(PlaceId.place_id.in_([old_id, new_id])))).all()}
    if old_id not in rows or new_id not in rows:
        raise PlaceMoveError("모르는 장소 번호입니다")
    old, new = rows[old_id], rows[new_id]
    if old.id == new.id:
        return 0
    if old.source != new.source or old.retired_at is None or new.retired_at is not None:
        raise PlaceMoveError("같은 데이터셋의 사라진 장소에서 지금 있는 장소로만 옮깁니다")
    moved = await session.execute(update(PlaceId).where(PlaceId.source_feature_id == old.id).values(
        source_feature_id=new.id, is_primary=False).execution_options(synchronize_session=False))
    # 번호에 붙은 추천 명단과 사진도 함께 옮겨 온다.
    await _touch(session, [old.id, new.id], now_utc())
    return moved.rowcount


@dataclass(frozen=True, slots=True)
class MapPlace:
    """Map에서 읽은 장소 하나."""

    feature_id: UUID
    dataset: str
    source_entity_id: str
    name: str
    latitude: float | None
    longitude: float | None
    active: bool


@dataclass(frozen=True, slots=True)
class ForestPlace:
    id: int
    source_entity_id: str
    name: str
    latitude: float | None
    longitude: float | None
    active: bool
    #: 이 항목으로 합쳐진 구간의 원천 번호 → 그 구간이 장소였을 때의 이름. 여러 항목이 같은 번호를 가질 수 있어 이름도 함께 본다.
    former_ids: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Match:
    place: MapPlace
    #: 이은 항목. 없으면 `reason`이 이유다.
    feature_id: int | None
    #: source_id, former_id, name / ambiguous, moved, not_found
    reason: str


def name_key(name: str) -> str:
    """띄어쓰기, 가운뎃점, 끝의 `일원`은 같은 이름의 다른 표기다."""
    return re.sub(r"[\s·ㆍ]|(?:및)?\s*일원$", "", normalize_korean_text(name) or "")


def _distance(a: MapPlace, b: ForestPlace) -> float | None:
    if a.latitude is None or a.longitude is None or b.latitude is None or b.longitude is None:
        return None
    return haversine_meters((a.latitude, a.longitude), (b.latitude, b.longitude))


def former_ids(dataset: str, name: str, raw: Mapping[str, Any]) -> dict[str, str]:
    """이 항목으로 합쳐진 구간. 짝이 없어 `_kept`로 남긴 행에는 구간이 없다."""
    segments = raw.get("segments", ())
    if dataset == "knps_trails":
        return {number: name for segment in segments if (number := segment.get("국립공원관리번호"))}
    if dataset == "krforest_mountain_trails":
        # 구간의 이름은 `산 노선`이고, 노선이 없거나 산과 같으면 산 이름뿐이었다.
        return {segment["source_id"]: " ".join(dict.fromkeys(filter(None, (segment.get("MNTN_NM"), segment.get("PMNTN_NM")))))
                for segment in segments}
    return {}


def match_places(
    places: Iterable[MapPlace], candidates: Sequence[ForestPlace], same_name_distance: float = SAME_NAME_DISTANCE_M,
) -> list[Match]:
    """한 데이터셋의 Map 장소를 forest 항목과 잇는다."""
    by_id = {row.source_entity_id: row for row in candidates}
    by_name: dict[str, list[ForestPlace]] = defaultdict(list)
    by_former: dict[tuple[str, str], list[ForestPlace]] = defaultdict(list)
    for row in candidates:
        by_name[name_key(row.name)].append(row)
        for number, former in row.former_ids.items():
            by_former[number, name_key(former)].append(row)
    matches = []
    for place in places:
        same = by_id.get(place.source_entity_id)
        name = name_key(place.name)
        moved = same is not None and name_key(same.name) != name and (
            _distance(place, same) or 0) > max(SAME_ID_DISTANCE_M, same_name_distance)
        if same is not None and not moved:
            matches.append(Match(place, same.id, "source_id"))
            continue
        named = by_name.get(name, [])
        merged = by_former.get((place.source_entity_id, name), [])
        if len(merged) == 1:
            matches.append(Match(place, merged[0].id, "former_id"))
            continue
        near = [row for row in named if (gap := _distance(place, row)) is not None and gap <= same_name_distance]
        # 어느 한쪽에 좌표가 없으면 이름이 하나뿐일 때만 잇는다.
        found = near or [row for row in named if len(named) == 1 and _distance(place, row) is None]
        if len(found) == 1:
            matches.append(Match(place, found[0].id, "name"))
        else:
            matches.append(Match(place, None, "ambiguous" if found else "moved" if moved else "not_found"))
    return matches


class DatasetNotCollectedError(ValueError):
    """아직 수집하지 않은 데이터셋이다. 지금 이으면 모든 장소가 사라진 것으로 남는다."""


def _kept(place: MapPlace, dataset: str, taken: set[str], now: datetime) -> SourceFeature:
    """forest에 없는 Map 장소를 은퇴한 항목으로 만든다. 원천에 같은 식별자가 다시 나타나면 수집이 이 행을 되살린다."""
    key = place.source_entity_id if place.source_entity_id not in taken else f"map::{place.feature_id}"
    taken.add(key)
    raw = {"map_feature_id": str(place.feature_id), "map_dataset": place.dataset}
    return SourceFeature(
        source=dataset, source_entity_id=key, name=place.name, latitude=place.latitude, longitude=place.longitude,
        attributes_json={}, raw_item_json=raw, raw_payload_hash=make_payload_hash(raw), content_hash=make_payload_hash([raw, place.name]),
        revision=1, first_seen_at=now, last_seen_at=now, changed_at=now, retired_at=now)


async def import_map_places(
    session: AsyncSession, places: Sequence[MapPlace], now: datetime,
) -> tuple[dict[str, dict[str, int]], list[dict[str, str]]]:
    """Map 번호를 이어받는다. 다시 실행해도 결과가 같다. 부른 쪽이 commit한다.

    한 항목에 살아 있는 Map 장소가 하나면 그 번호가 대표가 된다. 여럿이면 번호가 가장 앞선 것을 고른다. 이미 다른 항목에 이어진 번호는
    바꾸지 않는다. 데이터셋별 건수와 잇지 못해 은퇴한 항목으로 남긴 장소를 돌려준다.
    """
    unmatched: list[dict[str, str]] = []
    report: dict[str, Counter[str]] = defaultdict(Counter)
    grouped: dict[str, list[MapPlace]] = defaultdict(list)
    for place in places:
        grouped[MAP_DATASETS.get(place.dataset, place.dataset)].append(place)
    for dataset, group in sorted(grouped.items()):
        await assign_place_ids(session, dataset, now)
        rows = (await session.execute(select(
            SourceFeature.id, SourceFeature.source_entity_id, SourceFeature.name, SourceFeature.latitude,
            SourceFeature.longitude, SourceFeature.retired_at.is_(None).label("active"), SourceFeature.raw_item_json,
        ).where(SourceFeature.source == dataset))).all()
        if not any(row.active for row in rows):
            raise DatasetNotCollectedError(f"{dataset}: 먼저 수집한 뒤 번호를 잇습니다")
        matches = match_places(
            group, [ForestPlace(*row[:-1], former_ids(dataset, row.name, row.raw_item_json)) for row in rows],
            SAME_NAME_DISTANCES_M.get(dataset, SAME_NAME_DISTANCE_M))
        known = set((await session.scalars(select(PlaceId.place_id).where(PlaceId.origin == "map"))).all())
        inherited = {match.feature_id for match in matches if match.place.feature_id in known}
        chosen: dict[int, MapPlace] = {}
        added, kept = [], []
        taken = {row.source_entity_id for row in rows}
        for match in sorted(matches, key=lambda item: (not item.place.active, item.place.feature_id)):
            report[dataset][match.reason] += 1
            if match.feature_id is None:
                if match.place.feature_id not in known:
                    kept.append((match.place.feature_id, _kept(match.place, dataset, taken, now)))
                unmatched.append({"dataset": dataset, "feature_id": str(match.place.feature_id), "name": match.place.name,
                                  "reason": match.reason})
                continue
            if match.place.feature_id in known:
                report[dataset]["already_linked"] += 1
                continue
            added.append({"place_id": match.place.feature_id, "source_feature_id": match.feature_id, "origin": "map",
                          "is_primary": False, "created_at": now})
            if match.place.active and match.feature_id not in inherited:
                chosen.setdefault(match.feature_id, match.place)
        await _touch(session, (row["source_feature_id"] for row in added), now)
        session.add_all(row for _place_id, row in kept)
        await session.flush()
        added += [{"place_id": place_id, "source_feature_id": row.id, "origin": "map", "is_primary": True, "created_at": now}
                  for place_id, row in kept]
        for start in range(0, len(added), _BATCH):
            await session.execute(insert(PlaceId), added[start:start + _BATCH])
        ids, primary = list(chosen), [place.feature_id for place in chosen.values()]
        for start in range(0, len(ids), _BATCH):
            await session.execute(update(PlaceId).where(PlaceId.source_feature_id.in_(ids[start:start + _BATCH])).values(
                is_primary=False).execution_options(synchronize_session=False))
            await session.execute(update(PlaceId).where(PlaceId.place_id.in_(primary[start:start + _BATCH])).values(
                is_primary=True).execution_options(synchronize_session=False))
        report[dataset]["inherited"] += len(chosen)
    return {dataset: dict(counts) for dataset, counts in report.items()}, unmatched
