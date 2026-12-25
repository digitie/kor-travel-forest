"""요청 비용 관측의 회귀 계약."""
import logging
import re

from conftest import ADMIN_HEADERS
import pytest
from app.core import read_timing
from starlette.responses import Response


def test_timing_counts_sql_and_uses_only_template(client):
    response = client.get("/v1/forest/source-features/krforest_recreation_forests", headers=ADMIN_HEADERS)
    assert response.status_code == 200
    timing = response.headers["server-timing"]
    assert re.search(r'sql_count;desc="[1-9][0-9]*"', timing)
    assert "cpu;dur=" in timing and "sql;dur=" in timing
    assert client.get("/metrics").status_code == 404


@pytest.mark.anyio
async def test_slow_route_log_never_contains_path_or_query(caplog, monkeypatch):
    ticks = iter([0, 0.1, 1.2])
    monkeypatch.setattr(read_timing._timing, "perf_counter", lambda: next(ticks))
    async def endpoint(scope, receive, send):
        scope["route"] = type("Route", (), {"path": "/items/{item_id}"})()
        await Response("ok")(scope, receive, send)
    async def receive():
        return {"type": "http.request", "body": b""}
    messages = []
    async def send(message):
        messages.append(message)
    with caplog.at_level(logging.INFO, logger=read_timing.LOGGER_NAME):
        await read_timing.ReadTimingMiddleware(endpoint)({"type": "http", "path": "/items/secret-id",
            "query_string": b"api_key=secret-key&longitude=127"}, receive, send)
    assert "route=/items/{item_id}" in caplog.text and "duration_ms=1200.000" in caplog.text
    assert "sql_count=0" in caplog.text and "cpu_ms=" in caplog.text
    assert "secret" not in caplog.text and "longitude" not in caplog.text
    assert read_timing._current.get() is None
