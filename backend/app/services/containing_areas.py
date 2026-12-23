"""좌표를 덮는 국립공원과 보호지역을 찾는다.

경계는 WKB로 저장돼 있고 DB에는 공간 색인이 없다. 백여 개뿐이라 프로세스가 한 번 읽어 색인을 만들고, 항목이 바뀌면 다시 읽는다.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SourceFeature

AREA_DATASET = "knps_protected_areas"


@dataclass(frozen=True, slots=True)
class _Index:
    signature: tuple[Any, ...]
    #: 작은 면이 앞이다.
    ids: tuple[int, ...]
    tree: Any


def _build(signature: tuple[Any, ...], rows: Sequence[Any]) -> _Index:
    import shapely

    shapes = sorted(((shapely.from_wkb(row.geometry_wkb), row.id) for row in rows), key=lambda item: (item[0].area, item[1]))
    polygons = [shape for shape, _id in shapes]
    shapely.prepare(polygons)
    return _Index(signature, tuple(key for _shape, key in shapes), shapely.STRtree(polygons))


class ContainingAreas:
    def __init__(self) -> None:
        self._index: _Index | None = None
        self._lock = asyncio.Lock()

    async def find(self, session: AsyncSession, longitude: float, latitude: float) -> list[int]:
        """좌표를 덮는 항목의 id. 작은 면(가장 구체적인 구역)이 앞이다. 경계선 위도 안으로 본다."""
        from shapely.geometry import Point

        active = (SourceFeature.source == AREA_DATASET, SourceFeature.retired_at.is_(None), SourceFeature.geometry_wkb.is_not(None))
        signature = tuple((await session.execute(select(
            func.count(), func.max(SourceFeature.changed_at), func.sum(SourceFeature.id)).where(*active))).one())
        index = self._index
        if index is None or index.signature != signature:
            async with self._lock:
                index = self._index
                if index is None or index.signature != signature:
                    rows = (await session.execute(select(SourceFeature.id, SourceFeature.geometry_wkb).where(*active))).all()
                    index = self._index = await asyncio.to_thread(_build, signature, rows)
        return [index.ids[position] for position in sorted(index.tree.query(Point(longitude, latitude), predicate="covered_by"))]
