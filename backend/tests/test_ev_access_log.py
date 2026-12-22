"""두 Uvicorn HTTP 구현이 응답 시점에 남기는 접근 로그를 소켓 없이 검사한다."""

import asyncio
import io
import logging
from unittest.mock import Mock

import h11
import pytest
from uvicorn.logging import AccessFormatter
from uvicorn.protocols.http import h11_impl, httptools_impl
from uvicorn.protocols.http.flow_control import FlowControl

LIST = "/v1/forest/ev/stations"


@pytest.mark.parametrize("protocol", [h11_impl, httptools_impl])
@pytest.mark.parametrize("status", [200, 422, 503])
@pytest.mark.parametrize(("path", "expected"), [
    (LIST, LIST),
    (LIST + "/SAMPLE_01", LIST + "/{station_id}"),
    (LIST + "/서울/", LIST + "/{station_id}"),
    ("/v1/forest/mobility/ev", "/v1/forest/mobility/ev"),
    ("/v1/service/exports/mobility/ev", "/v1/service/exports/mobility/ev"),
    ("/v1/service/exports/ev-stations", "/v1/service/exports/ev-stations"),
    ("/v1/forest/mobility/events", None),
    (LIST + "-other", None),
])
def test_ev_access_log(protocol, status, path, expected, monkeypatch):
    query = b"q=sentinel%EC%84%9C%EC%9A%B8&min_longitude=127.001234"
    scope = dict(path=path, query_string=query, client=("127.0.0.1", 1234), method="GET",
                 http_version="1.1", headers=[])
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    handler.setFormatter(AccessFormatter('%(client_addr)s "%(request_line)s" %(status_code)s', use_colors=False))
    logger = logging.getLogger("uvicorn.access")
    monkeypatch.setattr(logger, "handlers", [handler])
    monkeypatch.setattr(logger, "propagate", False)
    old_level = logger.level
    logger.setLevel(logging.INFO)
    try:
        options = (dict(conn=h11.Connection(h11.SERVER)) if protocol is h11_impl
                   else dict(expect_100_continue=False, keep_alive=True))
        transport = Mock()
        cycle = protocol.RequestResponseCycle(
            scope=scope, transport=transport, flow=FlowControl(transport), logger=logging.getLogger("uvicorn.error"),
            access_logger=logger, access_log=True, default_headers=[], message_event=asyncio.Event(),
            on_response=Mock(), **options,
        )
        asyncio.run(cycle.send({"type": "http.response.start", "status": status, "headers": []}))
    finally:
        logger.setLevel(old_level)
    line = output.getvalue()
    target = expected or path + "?" + query.decode()
    assert f'127.0.0.1:1234 "GET {target} HTTP/1.1" {status}' in line
    if expected:
        assert not any(value in line for value in ("sentinel", "127.001234", "SAMPLE_01", "서울", "%EC", "?"))
    assert scope["path"] == path and scope["query_string"] == query


def test_ev_problem_log_does_not_repeat_detail_id(client, caplog):
    path = LIST + "/SAMPLE_01"
    with caplog.at_level(logging.WARNING, logger="app.main"):
        response = client.get(path)
    assert response.status_code == 503
    assert response.json()["instance"] == path
    warnings = [r.getMessage() for r in caplog.records if "problem response" in r.getMessage()]
    assert any("EXPORT_NO_HISTORY" in line and LIST + "/{station_id}" in line for line in warnings)
    assert all("SAMPLE_01" not in line for line in warnings)
