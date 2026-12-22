"""장소 번호를 채우고 kor-travel-map의 번호를 이어받는다(ADR-023).

    python -m app.deploy.place_ids                     # 번호가 없는 항목에 forest 번호를 붙인다
    python -m app.deploy.place_ids <파일> [--apply]     # Map 번호를 이어받는다. --apply가 없으면 결과만 보여 주고 되돌린다

파일은 한 줄에 JSON 하나(`feature_id`, `dataset`, `source_entity_id`, `name`, `latitude`, `longitude`, `active`)이고 Map DB에서 읽기
전용으로 뽑는다. 쿼리는 `docs/design/2026-12-22-forest-public-map.md`에 있다. 다시 실행해도 결과가 같다.

출력은 데이터셋별 건수와 잇지 못한 장소의 번호와 이유다. 잇지 못한 장소는 이름과 위치를 은퇴한 항목으로 남긴다. 아직 수집하지 않은
데이터셋이 목록에 있으면 아무것도 바꾸지 않고 멈춘다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from uuid import UUID

from app.core.config import get_settings
from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory
from app.services.place_ids import MAP_DATASETS, MapPlace, assign_place_ids, import_map_places
from app.services.source_features import DATASETS


def read_places(path: Path) -> list[MapPlace]:
    """모르는 데이터셋이나 겹치는 번호가 있으면 아무것도 하지 않는다."""
    places: dict[UUID, MapPlace] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        row = json.loads(line)
        place = MapPlace(UUID(row.pop("feature_id")), **row)
        if MAP_DATASETS.get(place.dataset, place.dataset) not in DATASETS:
            raise SystemExit(f"{number}번째 줄: 모르는 데이터셋 {place.dataset}")
        if places.setdefault(place.feature_id, place) is not place:
            raise SystemExit(f"{number}번째 줄: 장소 번호가 겹칩니다")
    return list(places.values())


async def run(path: Path | None, apply: bool) -> dict[str, object]:
    engine, factory = create_engine_and_session_factory(get_settings().database_url)
    try:
        async with factory() as session:
            now = now_utc()
            if path is None:
                report: dict[str, object] = {key: await assign_place_ids(session, key, now) for key in DATASETS}
                await session.commit()
                return report
            counts, unmatched = await import_map_places(session, read_places(path), now)
            await (session.commit() if apply else session.rollback())
            return {"applied": apply, "datasets": counts, "unmatched": unmatched}
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="장소 번호를 채우거나 Map 번호를 이어받는다")
    parser.add_argument("path", nargs="?", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args(argv)
    if args.apply and args.path is None:
        parser.error("--apply는 파일과 함께 쓴다")
    print(json.dumps(asyncio.run(run(args.path, args.apply)), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
