"""Owner-only ledger maintenance after a Forest database restore."""

from __future__ import annotations

import logging

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.ops_console import NAMESPACE_KEY

_log = logging.getLogger(__name__)


async def reset_restored_ledger(engine: AsyncEngine) -> None:
    """전체 DB 복원 뒤 원장 세대를 바꾸고 pg_restore --no-acl이 생략한 경계를 복구한다."""
    if engine.dialect.name != "postgresql":
        return
    try:
        async with engine.begin() as conn:
            await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
            if not await conn.scalar(text("SELECT to_regclass('ops_console.ops_event_watermark') IS NOT NULL")):
                return
            await conn.execute(text("SELECT pg_advisory_xact_lock(:namespace, 1)"), {"namespace": NAMESPACE_KEY})
            await conn.execute(text("REVOKE ALL ON SCHEMA ops_console FROM PUBLIC"))
            await conn.execute(text("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA ops_console FROM PUBLIC"))
            result = await conn.execute(text(
                "UPDATE ops_console.ops_event_watermark SET ledger_id = gen_random_uuid() WHERE id = 1"))
            if result.rowcount != 1:
                raise RuntimeError("원장 watermark 행이 없다")
    except Exception as exc:
        _log.error("복원 뒤 운영 원장 초기화 실패 (%s)", type(exc).__qualname__)
        raise RuntimeError("DB 복원은 완료됐으나 운영 콘솔 원장 초기화에 실패했습니다.") from exc
