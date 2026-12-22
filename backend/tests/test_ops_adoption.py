"""운영 콘솔 최신 평가 조회의 비용과 상태 범위."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from app.core.ops_dagster import ACTIVE, DOCUMENTS, TERMINAL
from app.core.ops_models import TimelineHttp
from app.dagster import definitions as dag
from app.db.session import collector_application_name
from kortravelcommon.ops.context import request_id_var, run_id_var, step_key_var
from kortravelcommon.ops.log_models import OpsTimelineHttp
from pydantic import ValidationError


def test_catalog_limits_both_tick_queries_without_hiding_any_state() -> None:
    document = DOCUMENTS["KtOpsForestCatalog"]
    assert document.count("ticks(") == 2
    assert document.count("ticks(limit: 1, statuses: [STARTED, SKIPPED, SUCCESS, FAILURE])") == 2
    assert "afterTimestamp" not in document


def test_http_contract_keeps_local_schema_name_and_rejects_extra_fields():
    assert issubclass(TimelineHttp, OpsTimelineHttp)
    assert TimelineHttp.model_json_schema()["title"] == "TimelineHttp"
    with pytest.raises(ValidationError):
        TimelineHttp(method="GET", route="/", status=200, duration_ms=1, raw_query="unexpected")


@pytest.mark.parametrize("dataset", list(dag.MOBILITY_CRONS))
@pytest.mark.parametrize("error", [None, RuntimeError, asyncio.CancelledError])
async def test_mobility_run_scope(monkeypatch, dataset, error):
    ids = ("12345678-12ab-4444-8888-111111111111", "step", "12345678-12ab-4444-8888-222222222222")
    monkeypatch.setattr(dag, "_ops_correlation", lambda: ids)
    engine = AsyncMock()
    seen = []

    def create(url, *, collector):
        assert collector
        seen.append(collector_application_name())
        return engine, object()

    async def collect(*args, **kwargs):
        assert (run_id_var.get(), step_key_var.get(), request_id_var.get()) == ids
        if error:
            raise error()
        return 19

    monkeypatch.setattr(dag, "create_engine_and_session_factory", create)
    monkeypatch.setattr(dag.mobility_collection, "collect", collect)
    settings = SimpleNamespace(database_url="offline", ops_telemetry_enabled=False)
    before = (run_id_var.get(), step_key_var.get(), request_id_var.get())
    if error:
        with pytest.raises(error):
            await dag._run_mobility(dataset, settings, None)
    else:
        assert await dag._run_mobility(dataset, settings, None) == 19
    assert seen == ["dagster-run:12345678"]
    engine.dispose.assert_awaited_once()
    assert (run_id_var.get(), step_key_var.get(), request_id_var.get()) == before


async def test_mobility_call_records_are_redacted_and_single(monkeypatch):
    ops = dag.ops_console
    engine = AsyncMock()
    settings = SimpleNamespace(database_url="postgresql://offline", ops_telemetry_enabled=True)
    monkeypatch.setattr(ops, "_engine", engine)
    monkeypatch.setattr(dag, "_ops_correlation", lambda: ("a1234567", "step", "request"))
    monkeypatch.setattr(dag, "create_engine_and_session_factory", lambda *a, **kw: (engine, object()))
    records = []
    monkeypatch.setattr(ops.call_sink, "submit", records.append)

    async def collect(*args, **kwargs):
        request = httpx.Request("GET", "https://apis.data.go.kr/a?serviceKey=mock-private")
        call = ops._CallObservation(request)
        call.finish(httpx.ReadTimeout("mock-private"))
        call.finish()
        return 0

    monkeypatch.setattr(dag.mobility_collection, "collect", collect)
    assert await dag._run_mobility("ferry", settings, None) == 0
    record, = records
    assert "mock-private" not in str(record)
    assert record["error_class"] == "httpx.ReadTimeout"
    assert (record["run_id"], record["step_key"], record["request_id"]) == ("a1234567", "step", "request")


def test_canceling_stays_active_and_managed_is_neither():
    assert ACTIVE == {"QUEUED", "NOT_STARTED", "STARTING", "STARTED", "CANCELING"}
    assert TERMINAL == {"SUCCESS", "FAILURE", "CANCELED"}
    assert "MANAGED" not in ACTIVE | TERMINAL
