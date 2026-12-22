"""공용 예약 처리기와 Forest 발송기의 응답 계약을 함께 확인한다."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from app.core.config import Settings
from app.core.ops_bridge import TelegramAlertSender


@pytest.mark.asyncio
async def test_rejected_telegram_body_finishes_claim_as_failed() -> None:
    engine = MagicMock()
    connection = engine.begin.return_value.__aenter__.return_value
    row = {
        "delivery_id": 5, "attempts": 1, "signature": "v1:abc", "run_id": "r1",
        "job_keys": ["forest:sync"], "components": {}, "count_total": 2,
    }
    connection.execute = AsyncMock(
        side_effect=[None, SimpleNamespace(mappings=lambda: [row]), None, SimpleNamespace(rowcount=1)]
    )

    def telegram(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.telegram.org"
        assert engine.begin.return_value.__aexit__.await_count == 1
        return httpx.Response(200, json={"ok": False})

    bot = "123:abc"
    sender = TelegramAlertSender(
        Settings(kt_ops_telegram_bot_token=bot, kt_ops_telegram_chat_id="-1"),
        transport=httpx.MockTransport(telegram),
    )
    assert await sender.sweep(engine) == 0
    assert connection.execute.await_args.args[1] == {
        "id": 5, "attempt": 2, "maximum": 5, "status": "failed", "error": "TELEGRAM_ERROR",
    }
