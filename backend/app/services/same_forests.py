"""두 자료에 함께 있는 휴양림. 표준데이터의 것을 대표로 하나만 보여 준다.

산림청 위치도(`krforest_arboretums`)는 수목원과 휴양림을 함께 담고, 휴양림은 대부분 휴양림표준데이터(`krforest_recreation_forests`)에도 있다.
이름과 위치가 맞으면 목록과 검색에는 표준데이터만 내고, 위치도에만 있는 값은 그 장소에 더한다. 공개 지도와 PinVi용 조회가 이 규칙을 함께 쓴다.
표준데이터 안에도 같은 휴양림의 옛 기록이 남아 있을 때가 있다. 그때는 기준일이 새로운 것이 대표다.

저장된 자료와 번호는 바꾸지 않는다. 숨긴 번호로 물으면 그 기록의 내용이 그대로 나온다. 저장된 여행이 그 번호를 쓴다.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import PlaceId, SourceFeature
from app.services.source_feature_identity import haversine_meters

STANDARD, SITES = "krforest_recreation_forests", "krforest_arboretums"
logger = logging.getLogger(__name__)

SAME_FOREST_METERS, SAME_SPOT_METERS = 1000.0, 50.0
#: 이름이나 위치가 달라 위의 기준으로는 가려지지 않는 같은 휴양림. 위치도의 식별자 → 표준데이터의 식별자.
#: 두 자료의 주소와 전화번호를 하나씩 견줘 정했다. 비슷해 보인다고 더하지 않는다.
SAME_FORESTS = {
    "가학산자연휴양림::46820380": "흑석산자연휴양림::전남광주통합특별시",
    "남이자연휴양림::44710360": "금산산림문화타운::충청남도",
    "무주자연휴양림::45730320": "반딧불 자연휴양림::전북특별자치도",
    "주작산자연휴양림::46810350": "주작산자연휴양림::전남광주통합특별시",
    "태백고원자연휴양림::42190104": "태백고원자연휴양림::강원특별자치도",
}
#: 표준데이터 안의 규칙에는 맞지만 따로 두기로 한 두 곳의 장소 번호. 한 쌍을 빼려면 여기에 적는다.
KEEP_APART: frozenset[frozenset[str]] = frozenset()
_GENERIC = re.compile(r"[\s()]|국립|도립|군립|시립|자연|치유의숲|휴양림")


def _core(name: str) -> str:
    return _GENERIC.sub("", name)


def repeated_forests(rows: Iterable[Any]) -> dict[str, str]:
    """위치도의 식별자 → 대표로 보일 표준데이터의 식별자. 표준데이터에 없는 휴양림은 넣지 않는다.

    맞는 곳이 여럿이면 확인해 둔 것, 가까운 것, 이름이 같은 것 순서로 고른다.
    """
    rows = [row for row in rows if None not in (row.latitude, row.longitude)]
    standard = [(row, _core(row.name)) for row in rows if row.source == STANDARD]
    found: dict[str, str] = {}
    for row in rows:
        if row.source != SITES or (row.attributes_json or {}).get("category") != "휴양림":
            continue
        core, matches = _core(row.name), []
        for other, known in standard:
            confirmed = SAME_FORESTS.get(row.source_entity_id) == other.source_entity_id
            apart = haversine_meters((row.latitude, row.longitude), (other.latitude, other.longitude))
            if confirmed or apart <= SAME_SPOT_METERS or (
                    apart <= SAME_FOREST_METERS and core and known and (core in known or known in core)):
                matches.append((not confirmed, round(apart), core != known, other.source_entity_id))
        if matches:
            found[row.source_entity_id] = min(matches)[-1]
    return found


def repeated_standard(rows: Iterable[Any]) -> dict[str, str]:
    """표준데이터 안의 같은 휴양림. 옛 기록의 식별자 → 기준일이 가장 새로운 기록의 식별자.

    1km 안이고, 이름이 서로 들어 있고, 면적이 같고, 예약 페이지나 전화번호가 같아야 한다. 한 가지라도 비어 있으면 견주지 않는다.
    """
    def name(row: Any) -> str:
        return _core(re.sub(r"\(.*?\)", "", row.name))

    def age(row: Any) -> tuple[str, str]:
        return str(row.attributes_json.get("reference_date") or ""), row.source_entity_id

    rows = [row for row in rows if row.source == STANDARD and None not in (row.latitude, row.longitude)
            and isinstance(row.attributes_json, dict) and row.attributes_json.get("area_as_published") and name(row)]
    found: dict[str, str] = {}
    for row in rows:
        same = [other for other in rows if age(other) > age(row)
                and other.attributes_json["area_as_published"] == row.attributes_json["area_as_published"]
                and any(value and value == getattr(other, key) for key in ("homepage_url", "phone_number") if (value := getattr(row, key)))
                and (name(row) in name(other) or name(other) in name(row))
                and haversine_meters((row.latitude, row.longitude), (other.latitude, other.longitude)) <= SAME_FOREST_METERS
                and not (KEEP_APART and frozenset((str(row.place_id), str(other.place_id))) in KEEP_APART)]
        if same:
            found[row.source_entity_id] = max(same, key=age).source_entity_id
    return found


def hidden_forests(rows: Iterable[Any]) -> dict[tuple[str, str], str]:
    """목록에서 빼는 기록(자료, 식별자) → 대신 보일 표준데이터의 식별자. 대표가 다시 다른 기록에 합쳐지면 끝까지 따라간다."""
    rows = list(rows)
    older = repeated_standard(rows)

    def last(key: str) -> str:
        while key in older:  # 언제나 더 새로운 기록으로 가므로 돌지 않는다.
            key = older[key]
        return key

    return {**{(STANDARD, key): last(key) for key in older},
            **{(SITES, key): last(shown) for key, shown in repeated_forests(rows).items()}}


def other_name(name: str, repeated: Sequence[Any]) -> str | None:
    """숨긴 기록에 다르게 적힌 이름. 띄어쓰기, 괄호 안의 지역, 앞에 붙은 "국립"만 다르면 같은 이름이다."""
    def plain(value: str) -> str:
        return re.sub(r"\(.*?\)|\s", "", value).removeprefix("국립")

    names = {plain(row.name): row.name for row in repeated}
    names.pop(plain(name), None)
    return ", ".join(names.values()) or None


@dataclass(frozen=True)
class SameForests:
    #: 숨긴 항목 번호 → 대표 행.
    shown: dict[int, Any] = field(default_factory=dict)
    #: 대표의 항목 번호 → 숨긴 행들. 표준데이터의 옛 기록이 앞이다.
    repeated: dict[int, list[Any]] = field(default_factory=dict)

    def matching(self, word: str) -> tuple[list[int], list[int], list[int]]:
        """숨긴 기록의 값으로 찾은 대표: 이름이 검색어로 시작하는 것, 이름에 든 것, 이름이나 주소에 든 것. 옛 이름으로도 찾게 한다."""
        word = word.lower()

        def having(test: Callable[[Any], bool]) -> list[int]:
            return [number for number, rows in self.repeated.items() if any(map(test, rows))]

        return (having(lambda row: row.name.lower().startswith(word)), having(lambda row: word in row.name.lower()),
                having(lambda row: word in row.name.lower() or word in (row.address or "").lower()))


class SameForestIndex:
    """두 자료를 합쳐 사백 행이 안 된다. 프로세스가 한 번 짝지어 두고, 항목이 바뀌면 다시 읽는다."""

    def __init__(self) -> None:
        self._held: tuple[tuple[Any, ...], SameForests] | None = None
        self._lock = asyncio.Lock()

    async def get(self, session: AsyncSession) -> SameForests:
        active = (SourceFeature.source.in_((STANDARD, SITES)), SourceFeature.retired_at.is_(None))
        signature = tuple((await session.execute(select(
            func.count(), func.max(SourceFeature.changed_at), func.sum(SourceFeature.id)).where(*active))).one())
        held = self._held
        if held is None or held[0] != signature:
            async with self._lock:
                held = self._held
                if held is None or held[0] != signature:
                    rows = (await session.execute(select(
                        SourceFeature.id, PlaceId.place_id, SourceFeature.source, SourceFeature.source_entity_id, SourceFeature.name,
                        SourceFeature.latitude, SourceFeature.longitude, SourceFeature.address, SourceFeature.phone_number,
                        SourceFeature.homepage_url, SourceFeature.attributes_json,
                    ).join(PlaceId, PlaceId.source_feature_id == SourceFeature.id).where(
                        PlaceId.is_primary.is_(True), *active).order_by(SourceFeature.id))).all()
                    paired = _paired(rows)
                    _report(self._held[1] if self._held else None, paired)
                    held = self._held = signature, paired
        return held[1]


def _report(before: SameForests | None, now: SameForests) -> None:
    """수집 뒤에 새로 합쳐진 곳을 기록에 남긴다. 규칙이 엉뚱한 곳을 합쳤는지 사람이 볼 수 있게 한다."""
    standard = sum(row.source == STANDARD for rows in now.repeated.values() for row in rows)
    logger.info("같은 휴양림 %d곳을 대표로 합쳤습니다(표준데이터 안의 것 %d곳).", len(now.shown), standard)
    if before is None or not (added := now.shown.keys() - before.shown.keys()):
        return
    pairs = [f"{row.place_id}→{shown.place_id}" for shown in {other.id: other for other in now.shown.values()}.values()
             for row in now.repeated[shown.id] if row.id in added]
    logger.warning("같은 휴양림으로 새로 합친 곳이 %d곳 있습니다. 맞는지 확인하세요: %s", len(added), ", ".join(sorted(pairs)))


def _paired(rows: Sequence[Any]) -> SameForests:
    by_key = {(row.source, row.source_entity_id): row for row in rows}
    shown, repeated = {}, defaultdict(list)
    for key, standard in hidden_forests(rows).items():
        row, other = by_key[key], by_key[STANDARD, standard]
        shown[row.id] = other
        repeated[other.id].append(row)
    return SameForests(shown, dict(repeated))
