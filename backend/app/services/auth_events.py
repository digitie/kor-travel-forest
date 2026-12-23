"""관리 화면 로그인 기록."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import now_utc
from app.models import AdminAuthEvent

AUTH_EVENT_PAGE_MAX = 200


async def record_auth_event(
    session: AsyncSession, *, event_type: str, outcome: str, username: str | None, reason: str | None,
    client: str | None, retention_days: int | None = None,
) -> AdminAuthEvent:
    at = now_utc()
    event = AdminAuthEvent(at=at, event_type=event_type, outcome=outcome, username=username or None,
                           reason=reason or None, client=client or None)
    session.add(event)
    if retention_days:
        # 보존 기간이 지난 기록은 쓰는 김에 지운다(`ix_admin_auth_events_at`). 별도 job 없이도 표가 끝없이 자라지 않는다.
        await session.execute(delete(AdminAuthEvent).where(AdminAuthEvent.at < at - timedelta(days=retention_days)))
    await session.commit()
    return event


async def list_auth_events(
    session: AsyncSession, *, limit: int, before_id: int | None,
) -> tuple[list[AdminAuthEvent], int | None]:
    """최신순(id 역순) 한 쪽과 다음 쪽 커서(`before_id`). 더 없으면 커서는 None이다."""
    query = select(AdminAuthEvent).order_by(AdminAuthEvent.id.desc()).limit(limit + 1)
    if before_id is not None:
        query = query.where(AdminAuthEvent.id < before_id)
    rows = list((await session.scalars(query)).all())
    more = len(rows) > limit
    rows = rows[:limit]
    return rows, (rows[-1].id if more and rows else None)
