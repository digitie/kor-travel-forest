"""공항 기준정보는 수집기 없이 기동 때 krairport 번들에서 맞춘다."""

import asyncio

from sqlalchemy import select, update

from app.models import Airport
from app.services.airports import ensure_airports


def test_ensure_airports_repairs_only_changed_rows(client):
    factory = client.app.state.session_factory

    async def rows():
        async with factory() as session:
            return {row.code: row for row in await session.scalars(select(Airport))}

    async def run():
        before = await rows()
        async with factory.begin() as session:
            await session.execute(update(Airport).where(Airport.code == "GMP").values(name_ko="옛 이름"))
        async with factory.begin() as session:
            await ensure_airports(session, ["GMP", "PUS", "YNY", "ZZZ"])
        return before, await rows()

    before, after = asyncio.run(run())
    assert set(after) == {*before, "YNY"}  # 번들에 없는 코드는 건너뛴다.
    assert (after["GMP"].id, after["GMP"].name_ko) == (before["GMP"].id, before["GMP"].name_ko)
    assert after["GMP"].updated_at > before["GMP"].updated_at
    assert after["PUS"].updated_at == before["PUS"].updated_at
