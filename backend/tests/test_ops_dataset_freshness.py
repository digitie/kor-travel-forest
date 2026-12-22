"""운영 콘솔 데이터셋 신선도: 공용 `sync_freshness.freshness_state`로 옮긴 뒤에도 옛 앱 판정과 같은 상태인지."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core import ops_rest


class _Reads:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def rows(self, _sql: str) -> list[dict[str, Any]]:
        return self._rows


def _rest(rows: list[dict[str, Any]]) -> ops_rest.OpsRest:
    rest = object.__new__(ops_rest.OpsRest)
    rest.engine = None
    rest.reads = _Reads(rows)  # type: ignore[assignment]
    return rest


def _row(source: str, *, success: datetime | None, due: datetime | None, failed: bool = False) -> dict[str, Any]:
    return {"source": source, "last_started_at": success, "last_success_at": success, "next_due_at": due, "failed": failed}


@pytest.mark.asyncio
async def test_dataset_states_match_previous_app_rules() -> None:
    now = datetime.now(UTC)
    rows = [
        _row("failed_source", success=now - timedelta(minutes=1), due=now + timedelta(hours=1), failed=True),
        _row("never_succeeded", success=None, due=None),
        _row("overdue", success=now - timedelta(hours=2), due=now - timedelta(minutes=5)),
        _row("fresh_source", success=now - timedelta(minutes=1), due=now + timedelta(minutes=4)),
    ]
    result = await _rest(rows).datasets()
    assert {item.dataset_key: item.state for item in result.items} == {
        "failed_source": "failing",  # 실패는 SLA 없이 곧바로 failing(failing_after_failures=1)
        "never_succeeded": "unknown",
        "overdue": "due",
        "fresh_source": "fresh",
    }
