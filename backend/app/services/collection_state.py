"""원천별 수집 상태 행(`forest_collection_states`)."""

from __future__ import annotations

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import now_utc
from app.models import ForestCollectionState


async def get_or_create_state(session: AsyncSession, source: str) -> ForestCollectionState:
    state = await session.scalar(
        select(ForestCollectionState).where(ForestCollectionState.source == source)
    )
    if state is None:
        if session.bind.dialect.name == "postgresql":
            # 서로 다른 수집 작업의 첫 실행이 같은 상태 행을 동시에 만들어도
            # 원본 트랜잭션을 unique 충돌로 되돌리지 않는다.
            await session.execute(text(
                "INSERT INTO forest_collection_states (source, updated_at) "
                "VALUES (:source, :updated_at) ON CONFLICT (source) DO NOTHING"
            ), {"source": source, "updated_at": now_utc()})
            state = await session.scalar(select(ForestCollectionState).where(
                ForestCollectionState.source == source,
            ))
        else:
            state = ForestCollectionState(source=source, updated_at=now_utc())
            session.add(state)
            await session.flush()
    return state
