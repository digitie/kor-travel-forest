"""보강 자료를 이미 있는 장소에 붙인다.

난이도, 통제 이력, 시설 설명처럼 그 자체로는 장소가 아닌 자료가 있다. 이런 자료로 새 장소를 만들면 지도에 같은 곳이 두 번 나온다. 그래서
항목은 `source_features`에 그대로 두되 장소 번호를 만들지 않고, 붙일 장소와의 짝만 `source_feature_supplements`에 적는다.

짝은 저장할 때마다 규칙(`Supplement.match`)으로 처음부터 다시 만든다. 보강 자료를 받았을 때와 붙일 곳의 자료를 받았을 때 모두 같은
transaction 안에서 맞춘다. 그래서 어느 쪽이 먼저 수집되든 결과가 같다. 이름이 비슷하다고 붙이지 않는다. 붙이지 못한 수는 실행 기록에 남는다.

짝이나 붙인 내용이 달라진 장소는 개정 번호를 올린다. 장소를 보관하는 쪽(PinVi)이 다시 읽게 하기 위해서다.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import delete, insert, select, text, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SourceFeature, SourceFeatureSupplement
from app.services.place_ids import touch
from app.services.source_feature_types import LinkRow, SourceDataset

_BATCH = 1000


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


async def relink(
    session: AsyncSession, key: str, now: datetime, datasets: Mapping[str, SourceDataset],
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
                               "places": len({target for _supplement, target in wanted}), "matches": dict(Counter(wanted.values()))}
    return report
