"""기준정보의 유한 source membership. 호출자의 저장 transaction과 fence를 유지한다."""

from __future__ import annotations

from datetime import datetime
from uuid import uuid4

from kortravelcommon.snapshot_shrink import check_snapshot_shrink
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CollectionRun, ReferenceExportState

MAX_REFERENCE_MEMBERS = 10000


def reference_below_quarter(previous: int | None, current: int) -> bool:
    """기준정보의 25% 유지 기준만 판정한다. 빈 응답과 재확인 정책은 원천별로 다르다."""
    return check_snapshot_shrink(previous, current, min_previous=1, max_drop_ratio=0.75).below_floor


async def promote_reference(
    session: AsyncSession, *, kind: str, scope: str, run_id: int,
    confirmed_at: datetime, member_ids: list[int], proof: dict,
) -> None:
    if (not member_ids or len(member_ids) > MAX_REFERENCE_MEMBERS
            or len(set(member_ids)) != len(member_ids) or not proof.get("complete")):
        raise ValueError("완결된 nonempty reference membership만 승인합니다")
    run = await session.get(CollectionRun, run_id)
    if run is None or run.status != "running":
        raise ValueError("진행 중인 원천 transaction이 아닙니다")
    state = await session.scalar(select(ReferenceExportState).where(
        ReferenceExportState.kind == kind, ReferenceExportState.scope_key == scope,
    ).with_for_update())
    if state is not None and state.attempt_order > run_id:
        raise ValueError("이전 수집 worker는 새 성공집합을 덮을 수 없습니다")
    if state is None:
        state = ReferenceExportState(kind=kind, scope_key=scope)
        session.add(state)
    state.generation = str(uuid4())
    state.attempt_order = run_id
    state.confirmed_at = confirmed_at
    state.last_attempt_at = confirmed_at
    state.last_error = None
    state.member_ids = sorted(member_ids)
    state.proof = proof


async def mark_reference_failure(session: AsyncSession, *, kind: str, run_id: int, error: str, scope: str | None = None) -> None:
    """옛 실패가 새 성공을 stale로 덮지 못하게 DB 문장의 조건으로 순서를 검증한다."""
    from app.core.time_utils import now_utc
    condition = [ReferenceExportState.kind == kind, ReferenceExportState.attempt_order <= run_id]
    if scope is not None:
        condition.append(ReferenceExportState.scope_key == scope)
    await session.execute(update(ReferenceExportState).where(*condition).values(last_error=error, last_attempt_at=now_utc()).execution_options(synchronize_session=False))
