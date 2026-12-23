"""추천 명단, 관광사진, 같은 곳의 Map 번호를 저장소의 파일대로 맞춘다. 다시 실행해도 결과가 같다.

    python -m app.deploy.place_extras            # 결과만 보여 주고 되돌린다
    python -m app.deploy.place_extras --apply

가리키는 장소가 하나라도 없으면 멈춘다. 자료를 모두 수집하고 Map 번호를 이어받은 뒤에 실행한다.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys

from app.core.config import get_settings
from app.db.session import create_engine_and_session_factory
from app.services.place_extras import PlaceExtrasError, apply_file


async def run(apply: bool) -> dict[str, object]:
    engine, factory = create_engine_and_session_factory(get_settings().database_url)
    try:
        async with factory() as session:
            counts = await apply_file(session)
            await (session.commit() if apply else session.rollback())
            return {"applied": apply, **counts}
    except PlaceExtrasError as exc:
        raise SystemExit(str(exc)) from None
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="장소에 덧붙이는 명단과 사진을 맞춘다")
    parser.add_argument("--apply", action="store_true")
    print(json.dumps(asyncio.run(run(parser.parse_args(argv).apply)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
