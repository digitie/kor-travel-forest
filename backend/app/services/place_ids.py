"""밖에 알리는 장소 번호(`place_ids`)를 만들고, kor-travel-map의 장소 번호를 이어받는다(ADR-023).

- forest 번호는 데이터셋과 원천 식별자로 정해진다. DB를 새로 만들어도 같다.
- Map 번호는 한 번 가져온다. 저장된 여행이 가리키던 번호가 그대로 forest에서도 통한다.

Map 장소와 forest 항목은 원천 식별자로 잇는다. 식별자가 다르면 같은 데이터셋에서 이름이 같고 가까운 항목을 찾는다. 후보가 둘 이상이거나
없으면 잇지 않고 이유를 보고한다. 틀린 장소로 잇는 것보다 못 찾았다고 알리는 쪽이 낫다.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID, uuid5

from sqlalchemy import exists, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PlaceId, SourceFeature
from app.services.source_feature_identity import haversine_meters, normalize_korean_text

#: 바꾸면 forest가 만든 모든 장소 번호가 바뀐다.
PLACE_NAMESPACE = UUID("6f0c3d0e-5b0f-5c53-9f55-1a7f2a1d7c11")
#: 이름이 같은 항목을 같은 장소로 보는 최대 거리(m).
SAME_NAME_DISTANCE_M = 200.0
#: 원천 식별자가 같아도 이름이 다르고 이보다 멀면 잇지 않는다. 원천이 번호를 다시 매긴 것이다.
SAME_ID_DISTANCE_M = 2000.0
_BATCH = 1000


def forest_place_id(source: str, source_entity_id: str) -> UUID:
    return uuid5(PLACE_NAMESPACE, f"{source}|{source_entity_id}")


async def assign_place_ids(session: AsyncSession, source: str, now: datetime) -> int:
    """번호가 없는 항목에 forest 번호를 붙인다. 부른 쪽이 commit한다."""
    rows = (await session.execute(select(SourceFeature.id, SourceFeature.source_entity_id).where(
        SourceFeature.source == source, ~exists().where(PlaceId.source_feature_id == SourceFeature.id)))).all()
    for start in range(0, len(rows), _BATCH):
        await session.execute(insert(PlaceId), [
            {"place_id": forest_place_id(source, row.source_entity_id), "source_feature_id": row.id, "origin": "forest",
             "is_primary": True, "created_at": now} for row in rows[start:start + _BATCH]])
    return len(rows)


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


@dataclass(frozen=True, slots=True)
class Match:
    place: MapPlace
    #: 이은 항목. 없으면 `reason`이 이유다.
    feature_id: int | None
    #: source_id, name / ambiguous, moved, not_found
    reason: str


def _distance(a: MapPlace, b: ForestPlace) -> float | None:
    if a.latitude is None or a.longitude is None or b.latitude is None or b.longitude is None:
        return None
    return haversine_meters((a.latitude, a.longitude), (b.latitude, b.longitude))


def match_places(places: Iterable[MapPlace], candidates: Sequence[ForestPlace]) -> list[Match]:
    """한 데이터셋의 Map 장소를 forest 항목과 잇는다."""
    by_id = {row.source_entity_id: row for row in candidates}
    by_name: dict[str, list[ForestPlace]] = defaultdict(list)
    for row in candidates:
        by_name[normalize_korean_text(row.name) or ""].append(row)
    matches = []
    for place in places:
        same = by_id.get(place.source_entity_id)
        name = normalize_korean_text(place.name) or ""
        moved = same is not None and same.name != name and (_distance(place, same) or 0) > SAME_ID_DISTANCE_M
        if same is not None and not moved:
            matches.append(Match(place, same.id, "source_id"))
            continue
        named = by_name.get(name, [])
        near = [row for row in named if (gap := _distance(place, row)) is not None and gap <= SAME_NAME_DISTANCE_M]
        # 어느 한쪽에 좌표가 없으면 이름이 하나뿐일 때만 잇는다.
        found = near or [row for row in named if len(named) == 1 and _distance(place, row) is None]
        if len(found) == 1:
            matches.append(Match(place, found[0].id, "name"))
        else:
            matches.append(Match(place, None, "ambiguous" if found else "moved" if moved else "not_found"))
    return matches


async def import_map_places(
    session: AsyncSession, places: Sequence[MapPlace], now: datetime,
) -> tuple[dict[str, dict[str, int]], list[dict[str, str]]]:
    """Map 번호를 이어받는다. 다시 실행해도 결과가 같다. 부른 쪽이 commit한다.

    한 항목에 살아 있는 Map 장소가 하나면 그 번호가 대표가 된다. 여럿이면 번호가 가장 앞선 것을 고른다. 이미 다른 항목에 이어진 번호는
    바꾸지 않는다. 데이터셋별 건수와 잇지 못한 장소를 돌려준다.
    """
    unmatched: list[dict[str, str]] = []
    report: dict[str, Counter[str]] = defaultdict(Counter)
    grouped: dict[str, list[MapPlace]] = defaultdict(list)
    for place in places:
        grouped[place.dataset].append(place)
    for dataset, group in sorted(grouped.items()):
        await assign_place_ids(session, dataset, now)
        rows = (await session.execute(select(
            SourceFeature.id, SourceFeature.source_entity_id, SourceFeature.name, SourceFeature.latitude,
            SourceFeature.longitude, SourceFeature.retired_at.is_(None).label("active"),
        ).where(SourceFeature.source == dataset))).all()
        matches = match_places(group, [ForestPlace(*row) for row in rows])
        known = set((await session.scalars(select(PlaceId.place_id).where(PlaceId.origin == "map"))).all())
        inherited = {match.feature_id for match in matches if match.place.feature_id in known}
        chosen: dict[int, MapPlace] = {}
        added = []
        for match in sorted(matches, key=lambda item: (not item.place.active, item.place.feature_id)):
            report[dataset][match.reason] += 1
            if match.feature_id is None:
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
