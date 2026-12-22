"""예외 경로 로그의 키 가림(적대 리뷰 LOW, 2026-10-05).

route가 예외를 내면 traceback이 `str(exc)` 원문을 싣는다.
원문에는 serviceKey가 들어갈 수 있다(httpx 오류의 URL 등). route 예외는 Starlette
ServerErrorMiddleware가 다시 던지고 uvicorn이 `uvicorn.error` logger로 남긴다 — 그래서 검사는
그 logger에 실제로 남는 글자를 본다.
"""

from __future__ import annotations

import logging

import pytest

from app.core.config import Settings
from app.main import create_app

_SECRET_KEY = "RAW+KEY/abc=="
_LEAKY = f"401 for url 'https://apis.data.go.kr/x?serviceKey=RAW%2BKEY%2Fabc%3D%3D&a=1' key={_SECRET_KEY}"


def _secret_free(text: str) -> bool:
    return "RAW+KEY" not in text and "RAW%2BKEY" not in text


def _settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'crash.sqlite3'}",
        enable_scheduler=False,
        data_go_kr_service_key=_SECRET_KEY,
    )


def test_uncaught_route_exception_log_is_redacted(tmp_path, caplog) -> None:
    """route 예외가 uvicorn 앞까지 다시 던져지는 것을 확인하고,
    uvicorn이 남기는 그대로 남긴다."""
    from fastapi.testclient import TestClient

    settings = _settings(tmp_path)
    app = create_app(settings)

    @app.get("/__leak_probe")
    async def leak_probe() -> None:
        raise RuntimeError(_LEAKY)

    with TestClient(app) as client:
        with pytest.raises(RuntimeError) as exc_info:
            client.get("/__leak_probe")

    # uvicorn(protocols/http/*_impl.py)의 `self.logger.error("Exception in ASGI application\n", exc_info=exc)`와 같다.
    uvicorn_logger = logging.getLogger("uvicorn.error")
    with caplog.at_level(logging.ERROR, logger="uvicorn.error"):
        uvicorn_logger.error("Exception in ASGI application\n", exc_info=exc_info.value)

    text = caplog.text
    assert "Exception in ASGI application" in text and "RuntimeError" in text, text
    assert "serviceKey=<redacted>" in text, text
    assert _secret_free(text), text
