"""이어받기용으로 저장한 응답 페이지를 지운다."""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SourceFetchPage


async def forget_saved_pages(session: AsyncSession, source: str, *extra: Any) -> None:
    await session.execute(delete(SourceFetchPage).where(SourceFetchPage.source == source, *extra))
    await session.commit()
