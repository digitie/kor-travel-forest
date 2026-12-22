"""운영 콘솔 데이터셋 신선도: 공용 `sync_freshness.freshness_state`로 옮긴 뒤에도 옛 앱 판정과 같은 상태인지."""

from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from app.core import ops_rest
from app.services.forest_collection import OPINET_SOURCE


class _Reads:
    def __init__(self, rows: list[dict[str, Any]]) -> None:
        self._rows = rows

    async def rows(self, _sql: str) -> list[dict[str, Any]]:
        return self._rows


def _rest(rows: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch, *, fuel_stale: bool) -> ops_rest.OpsRest:
    rest = object.__new__(ops_rest.OpsRest)
    rest.engine = None
    rest.reads = _Reads(rows)  # type: ignore[assignment]

    @asynccontextmanager
    async def _session(_engine: object):
        yield object()

    async def _fuel(_session: object) -> tuple[bool, None]:
        return fuel_stale, None

    monkeypatch.setattr(ops_rest, "AsyncSession", _session)
    monkeypatch.setattr(ops_rest, "fuel_read_model_freshness", _fuel)
    return rest


def _row(source: str, *, success: datetime | None, due: datetime | None, failed: bool = False) -> dict[str, Any]:
    return {"source": source, "last_started_at": success, "last_success_at": success, "next_due_at": due, "failed": failed}


@pytest.mark.asyncio
async def test_dataset_states_match_previous_app_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    rows = [
        _row("failed_source", success=now - timedelta(minutes=1), due=now + timedelta(hours=1), failed=True),
        _row("never_succeeded", success=None, due=None),
        _row("overdue", success=now - timedelta(hours=2), due=now - timedelta(minutes=5)),
        _row("fresh_source", success=now - timedelta(minutes=1), due=now + timedelta(minutes=4)),
        _row(OPINET_SOURCE, success=now - timedelta(minutes=1), due=now + timedelta(minutes=4)),
    ]
    result = await _rest(rows, monkeypatch, fuel_stale=True).datasets()
    assert {item.dataset_key: item.state for item in result.items} == {
        "failed_source": "failing",  # 실패는 SLA 없이 곧바로 failing(failing_after_failures=1)
        "never_succeeded": "unknown",
        "overdue": "due",
        "fresh_source": "fresh",
        OPINET_SOURCE: "stale",  # 유가 읽기 모델 만료는 fresh·due 위에 덧씌운다
    }


@pytest.mark.asyncio
async def test_failed_fuel_stays_failing_even_when_read_model_is_stale(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(UTC)
    rows = [_row(OPINET_SOURCE, success=now - timedelta(days=2), due=now - timedelta(hours=1), failed=True)]
    result = await _rest(rows, monkeypatch, fuel_stale=True).datasets()
    assert [item.state for item in result.items] == ["failing"]
