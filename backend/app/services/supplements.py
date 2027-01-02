"""보강 자료를 이미 있는 장소에 붙인다.

난이도, 통제 이력, 시설 설명처럼 그 자체로는 장소가 아닌 자료가 있다. 이런 자료로 새 장소를 만들면 지도에 같은 곳이 두 번 나온다. 그래서
항목은 `source_features`에 그대로 두되 장소 번호를 만들지 않고, 붙일 장소와의 짝만 `source_feature_supplements`에 적는다.

짝은 저장할 때마다 규칙(`Supplement.match`)으로 처음부터 다시 만든다. 보강 자료를 받았을 때와 붙일 곳의 자료를 받았을 때 모두 같은
transaction 안에서 맞춘다. 그래서 어느 쪽이 먼저 수집되든 결과가 같다. 이름이 비슷하다고 붙이지 않는다. 붙이지 못한 수는 실행 기록에 남는다.

짝이 직전보다 크게 줄면 원천이나 붙일 곳의 표기가 바뀐 것으로 본다. 상한은 항목의 수와 같은 설정이다.

- 보강 자료를 받은 것이면 수집을 거절한다.
- 붙일 곳의 자료를 받은 것이면 그 자료는 저장하고, 떨어질 짝을 `kept`로 남긴다. 붙이는 자료 하나 때문에 장소 자료를 막지 않기 위해서다. `kept`는 다음 비교의
  기준이 아니며, 보강 자료를 다시 받으면 사라진다.
- `always_stored`인 자료(탐방로 통제)는 거절하지도 남기지도 않는다. 새로 맞춘 짝을 저장하고 `lost_links`와 로그로 알린다.

짝이나 붙인 내용이 달라진 장소는 개정 번호를 올린다. 장소를 보관하는 쪽(PinVi)이 다시 읽게 하기 위해서다.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, insert, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SourceFeature, SourceFeatureSupplement
from app.services.collection_failures import ShrunkSourceFeatureSetError, allowed_losses
from app.services.place_ids import touch
from app.services.source_feature_types import LinkRow, SourceDataset

logger = logging.getLogger(__name__)
_BATCH = 1000
#: 붙을 곳을 찾지 못해 국립공원 전체에 붙인 근거. 이것으로 바뀐 짝은 줄어든 것으로 본다.
PARK_WIDE = frozenset({"park", "trail_unknown"})
#: 지금 규칙으로는 붙지 않지만 남겨 둔 이전의 짝.
KEPT = "kept"


def linked_to(key: str, datasets: Mapping[str, SourceDataset]) -> list[SourceDataset]:
    """이 자료를 새로 받으면 짝을 다시 맞춰야 하는 보강 자료."""
    return [dataset for dataset in datasets.values()
            if dataset.supplement and (dataset.key == key or key in dataset.supplement.targets)]


async def lock_links(session: AsyncSession) -> None:
    """보강 자료와 붙일 곳의 자료를 동시에 바꾸면 서로의 행을 기다리다 멈춘다. 아무것도 바꾸기 전에 불러 차례를 정한다."""
    if session.bind.dialect.name == "postgresql":
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('kor_travel_forest:supplements'), 0)"))


def _batches(rows: Sequence[Any]) -> Iterator[Sequence[Any]]:
    return (rows[start:start + _BATCH] for start in range(0, len(rows), _BATCH))


async def _rows(session: AsyncSession, sources: Sequence[str]) -> list[LinkRow]:
    return [LinkRow(*row) for row in (await session.execute(select(
        SourceFeature.id, SourceFeature.source, SourceFeature.source_entity_id, SourceFeature.name, SourceFeature.latitude,
        SourceFeature.longitude, SourceFeature.region_name, SourceFeature.address, SourceFeature.attributes_json,
    ).where(SourceFeature.source.in_(sources), SourceFeature.retired_at.is_(None)).order_by(SourceFeature.id))).all()]


type Links = Mapping[tuple[int, int], str]


def _lost(before: Links, after: Links) -> tuple[int, int]:
    """직전 짝의 수와 줄어든 수. 다른 항목에 새로 생긴 짝으로 메우지 않는다. 항목 하나의 짝이 다른 장소로 옮겨 간 것은 줄어든 것이 아니다."""
    left, kept = Counter(supplement for supplement, _target in before), Counter(supplement for supplement, _target in after)
    return left.total(), (left - kept).total()


def _keep_lost(before: Links, wanted: Links) -> dict[tuple[int, int], str]:
    """짝이 줄어든 항목의 이전 짝을 `kept`로 더한다. 정확한 곳에 붙어 있던 항목은 국립공원으로 내리지 않는다."""
    had_by, now_by = _by_supplement(before), _by_supplement(wanted)
    kept = dict(wanted)
    for supplement, had in had_by.items():
        now = now_by.get(supplement, {})
        exact = _exact(had)
        if len(exact) > len(_exact(now)):
            had = exact
            for pair in now.keys() - _exact(now).keys():
                del kept[pair]
        elif len(had) <= len(now):
            continue
        kept.update(dict.fromkeys(had.keys() - now.keys(), KEPT))
    return kept


def _by_supplement(links: Links) -> dict[int, dict[tuple[int, int], str]]:
    found: dict[int, dict[tuple[int, int], str]] = defaultdict(dict)
    for pair, match in links.items():
        found[pair[0]][pair] = match
    return found


def _exact(links: Links) -> dict[tuple[int, int], str]:
    return {pair: match for pair, match in links.items() if match not in PARK_WIDE}


async def relink(
    session: AsyncSession, key: str, now: datetime, datasets: Mapping[str, SourceDataset], *, max_lost_ratio: float,
) -> dict[str, dict[str, Any]]:
    """`key`와 얽힌 보강 자료의 짝을 다시 만든다. 자료마다 붙인 항목 수, 붙이지 못한 항목 수, 근거별 짝의 수를 돌려준다.

    부른 쪽이 commit한다. 이번에 내용이 바뀐 항목은 `changed_at`이 `now`다.
    """
    report: dict[str, dict[str, Any]] = {}
    for dataset in linked_to(key, datasets):
        rule = dataset.supplement
        supplements, targets = await _rows(session, [dataset.key]), await _rows(session, rule.targets)
        wanted: dict[tuple[int, int], str] = {}
        for link in rule.match(supplements, targets):
            wanted.setdefault((link.supplement_id, link.target_id), link.match)
        table = SourceFeatureSupplement
        mine = select(SourceFeature.id).where(SourceFeature.source == dataset.key)
        stored = {(row.supplement_id, row.target_id): row.match for row in (await session.execute(select(
            table.supplement_id, table.target_id, table.match).where(table.supplement_id.in_(mine)))).all()}
        # 항목이나 장소가 은퇴해 없어진 짝은 항목의 축소 검사가 이미 본 것이다.
        alive, places = {row.id for row in supplements}, {row.id for row in targets}
        held = {pair: match for pair, match in stored.items() if pair[0] in alive and pair[1] in places}
        rated = {pair: match for pair, match in held.items() if match != KEPT}
        # 탐방로를 찾지 못한 것은 국립공원에라도 붙으므로, 탐방로에 붙어 있던 짝만으로도 잰다.
        counted = [_lost(_exact(rated), _exact(wanted)), _lost(rated, wanted)]
        had, lost = next((pair for pair in counted if pair[1] > allowed_losses(pair[0], max_lost_ratio)), (0, 0))
        if lost:
            if dataset.key == key and not rule.always_stored:
                raise ShrunkSourceFeatureSetError(
                    f"{dataset.key}: 붙어 있던 짝 {had}개 중 {lost}개가 사라집니다(상한 {max_lost_ratio:.0%}). 직전 집합을 유지합니다")
            logger.warning("source_feature_links_lost source=%s collected=%s links=%d lost=%d kept=%s",
                           dataset.key, key, had, lost, not rule.always_stored)
        if dataset.key != key and not rule.always_stored:
            # 앞서 남긴 짝은 보강 자료를 다시 받을 때까지 남긴다.
            earlier = {pair: match for pair, match in held.items() if match == KEPT}
            wanted = _keep_lost({**earlier, **(rated if lost else {})}, wanted)
        gone = [pair for pair, match in stored.items() if wanted.get(pair) != match]
        added = [pair for pair, match in wanted.items() if stored.get(pair) != match]
        for pairs in _batches(gone):
            await session.execute(delete(table).where(tuple_(table.supplement_id, table.target_id).in_(pairs)).execution_options(
                synchronize_session=False))
        for pairs in _batches(added):
            await session.execute(insert(table), [
                {"supplement_id": supplement, "target_id": target, "match": wanted[supplement, target], "created_at": now}
                for supplement, target in pairs])
        changed = set((await session.scalars(mine.where(SourceFeature.changed_at == now))).all())
        await touch(session, {target for _supplement, target in (*gone, *added)} | {
            target for supplement, target in wanted if supplement in changed}, now)
        attached = {supplement for supplement, _target in wanted}
        report[dataset.key] = {"attached": len(attached), "unattached": len(supplements) - len(attached),
                               "places": len({target for _supplement, target in wanted}), "matches": dict(Counter(wanted.values())),
                               **({"lost_links": lost} if lost else {})}
    return report
