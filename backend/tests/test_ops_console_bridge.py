# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Forest 브리지의 명명 operation과 실제 PostgreSQL 콜백을 검증한다."""

from __future__ import annotations

import base64
import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, Mock

import httpx
import pytest
import pytest_asyncio
from kortravelcommon.ops.dagster_bridge import (
    OPERATIONS,
    BridgeRun,
    DagsterUnavailable,
    DeferBridgeRun,
)
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from app.core.config import Settings
from app.core.ops_bridge import (
    REPOSITORY,
    FOREST_OPERATIONS,
    FailureRecorder,
    OpsBridge,
    TelegramAlertSender,
    _sqlstate,
)
from app.core.ops_console import telemetry_engine

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from sqlalchemy.ext.asyncio import AsyncEngine

pytestmark = pytest.mark.asyncio
LOCATION = "kor-travel-forest"
_APP_FRAME = '  File "/workspace/app/loaders/x.py", line 9, in load'


@pytest_asyncio.fixture
async def engine() -> AsyncIterator[AsyncEngine]:
    dsn = os.getenv("TEST_DATABASE_URL", "")
    if not dsn.startswith("postgres") or os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") != "1":
        pytest.skip("PostgreSQL 통합 시험(TEST_DATABASE_URL)")
    eng = telemetry_engine(dsn)
    try:
        yield eng
    finally:
        await eng.dispose()


class FakeGraphQL:
    def __init__(self) -> None:
        self.runs: dict[str, dict[str, Any]] = {}

    async def execute(self, operation: str, variables: dict[str, Any]) -> dict[str, Any]:
        run = self.runs[variables["runId"]]
        run.setdefault("repositoryOrigin", {"repositoryLocationName": LOCATION, "repositoryName": REPOSITORY})
        if operation == "KtOpsForestRunTail":
            assert 0 < variables["limit"] <= 1000
            return {"logsForRun": {"__typename": "EventConnection",
                                   "events": run["eventConnection"]["events"]}}
        assert operation == "KtOpsForestRunFinished"
        return {"runOrError": {k: v for k, v in run.items() if k != "eventConnection"}}


def _failed_run(run_id: str, job: str, *, error_class: str = "ValueError") -> dict[str, Any]:
    now = time.time()
    return {
        "__typename": "Run", "runId": run_id, "jobName": job, "status": "FAILURE",
        "startTime": now - 30, "endTime": now, "parentRunId": None,
        "tags": [{"key": "dagster/schedule_name", "value": "nightly"},
                 {"key": "dagster/failure_reason", "value": "STEP_FAILURE"}],
        "eventConnection": {"events": [{
            "__typename": "ExecutionStepFailureEvent", "runId": run_id, "stepKey": "load_step[3]",
            "timestamp": str(int(now * 1000)), "message": "step failed",
            "error": {
                "className": "DagsterExecutionStepExecutionError",
                "message": "wrapper", "stack": [],
                "cause": {"className": error_class,
                          "message": f"bad row id=42 run={run_id} serviceKey=abc",
                          "stack": [_APP_FRAME],
                          "cause": None},
            },
        }]},
    }


def _ok_run(run_id: str, job: str) -> dict[str, Any]:
    now = time.time()
    return {"__typename": "Run", "runId": run_id, "jobName": job, "status": "SUCCESS",
            "startTime": now - 5, "endTime": now + 1, "parentRunId": None, "tags": [],
            "eventConnection": {"events": []}}


async def _finish(engine: AsyncEngine, recorder: FailureRecorder, fake: FakeGraphQL,
                  run: dict[str, Any]) -> None:
    bridge_run = BridgeRun(run["runId"], LOCATION, run["jobName"], run["status"],
                           run["endTime"], run["startTime"], run["endTime"])
    fake.runs[run["runId"]] = run
    payload = await recorder.prepare_finished(bridge_run, None)
    if payload is not None:
        async with engine.begin() as conn:
            await recorder(conn, replace(bridge_run, terminal_payload=payload))
    recorder.batch_committed()


async def test_failure_signature_lifecycle_and_alert_delivery(engine: AsyncEngine) -> None:
    job = f"t329_job_{uuid.uuid4().hex[:8]}"
    fake = FakeGraphQL()
    recorder = FailureRecorder(fake, telegram_enabled=True)  # type: ignore[arg-type]
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    await _finish(engine, recorder, fake, _failed_run(first, job))
    await _finish(engine, recorder, fake, _failed_run(first, job))  # 재처리 — 두 번 세지 않는다
    await _finish(engine, recorder, fake, _failed_run(second, job))  # 1시간 안 재발 — 경보 묶음
    async with engine.connect() as conn:
        sig = (await conn.execute(text(
            "SELECT signature, count_total, state, components, sample_message "
            "FROM ops_console.ops_failure_signature WHERE $1 = ANY(job_keys)".replace(
                "$1", "CAST(:job AS text)")), {"job": f"{LOCATION}:{job}"})).one()
        deliveries = (await conn.execute(text(
            "SELECT run_id, status FROM ops_console.ops_alert_delivery WHERE signature = :s"),
            {"s": sig[0]})).all()
        summary = (await conn.execute(text(
            "SELECT trigger_kind, trigger_name, signature, duration_ms FROM ops_console.ops_run_summary "
            "WHERE run_id = :r"), {"r": first})).one()
        events = (await conn.execute(text(
            "SELECT kind, data FROM ops_console.ops_event WHERE topic = 'failure.signature' AND key = :s "
            "ORDER BY seq"), {"s": sig[0]})).all()
    components = sig[3] if isinstance(sig[3], dict) else json.loads(sig[3])
    assert sig[0].startswith("v1:") and sig[1] == 2 and sig[2] == "open"
    assert components["root_error_class"] == "ValueError"  # Dagster wrapper를 벗긴다
    assert components["step_key_normalized"] == "load_step"
    assert components["app_frame"] == "app.loaders.x:load"
    assert "abc" not in (sig[4] or "")  # 표본 message도 가린다
    assert deliveries == [(first, "pending")]
    assert summary[0] == "schedule" and summary[1] == "nightly" and summary[2] == sig[0]
    assert [k for k, _ in events] == ["signature.created", "signature.recurred"]
    assert all("message" not in d and "sample_message" not in d for _, d in events)

    ok = str(uuid.uuid4())
    await _finish(engine, recorder, fake, _ok_run(ok, job))
    third = str(uuid.uuid4())
    await _finish(engine, recorder, fake, _failed_run(third, job))  # 해소 뒤 재발 → 다시 경보
    async with engine.connect() as conn:
        state = await conn.scalar(text(
            "SELECT state FROM ops_console.ops_failure_signature WHERE signature = :s"), {"s": sig[0]})
        runs = set((await conn.execute(text(
            "SELECT run_id FROM ops_console.ops_alert_delivery WHERE signature = :s"),
            {"s": sig[0]})).scalars())
    assert state == "open" and runs == {first, third}

    sent: list[dict[str, Any]] = []

    def telegram(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"ok": True})

    settings = Settings(kt_ops_telegram_bot_token="123:abc", kt_ops_telegram_chat_id="-1")
    sender = TelegramAlertSender(settings, transport=httpx.MockTransport(telegram))
    async with engine.begin() as conn:  # TTL을 지난 것처럼
        await conn.execute(text("UPDATE ops_console.ops_alert_delivery SET next_attempt_at = now() "
                                "WHERE signature = :s"), {"s": sig[0]})
    await sender.sweep(engine, limit=100)
    mine = [m["text"] for m in sent if sig[0] in m["text"]]  # 다른 시험의 남은 행도 함께 간다
    assert len(mine) == 2 and all(t.startswith(f"[forest] {job} · {sig[0]}") for t in mine)
    async with engine.connect() as conn:
        statuses = set((await conn.execute(text(
            "SELECT status FROM ops_console.ops_alert_delivery WHERE signature = :s"),
            {"s": sig[0]})).scalars())
    assert statuses == {"sent"}


async def test_infra_failures_get_a_fixed_signature_without_telegram(engine: AsyncEngine) -> None:
    job = f"t329_job_{uuid.uuid4().hex[:8]}"
    fake = FakeGraphQL()
    recorder = FailureRecorder(fake, telegram_enabled=True)  # type: ignore[arg-type]
    run = _failed_run(str(uuid.uuid4()), job)
    run["tags"] = [{"key": "dagster/failure_reason", "value": "UNEXPECTED_TERMINATION"}]
    run["eventConnection"] = {"events": []}
    await _finish(engine, recorder, fake, run)
    async with engine.connect() as conn:
        delivered = await conn.scalar(text(
            "SELECT status FROM ops_console.ops_alert_delivery WHERE signature = "
            "'infra:UNEXPECTED_TERMINATION' AND run_id = :r"), {"r": run["runId"]})
        signature = await conn.scalar(text(
            "SELECT signature FROM ops_console.ops_run_summary WHERE run_id = :r"), {"r": run["runId"]})
    # 경보 등급을 낮춘다 — 보내지 않고 suppressed로만 남긴다(§8).
    assert signature == "infra:UNEXPECTED_TERMINATION" and delivered in (None, "suppressed")


async def test_failed_delivery_waits_for_backoff(engine: AsyncEngine) -> None:
    job = f"t329_job_{uuid.uuid4().hex[:8]}"
    fake = FakeGraphQL()
    recorder = FailureRecorder(fake, telegram_enabled=True)  # type: ignore[arg-type]
    run = _failed_run(str(uuid.uuid4()), job, error_class=f"E{uuid.uuid4().hex[:6]}")
    await _finish(engine, recorder, fake, run)
    calls: list[int] = []

    def limited(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        return httpx.Response(429)

    settings = Settings(kt_ops_telegram_bot_token="123:abc", kt_ops_telegram_chat_id="-1")
    sender = TelegramAlertSender(settings, transport=httpx.MockTransport(limited))
    for _ in range(4):  # 연달아 sweep해도 backoff가 지나기 전에는 다시 보내지 않는다
        await sender.sweep(engine, limit=100)
    async with engine.connect() as conn:
        row = (await conn.execute(text(
            "SELECT status, attempts FROM ops_console.ops_alert_delivery WHERE run_id = :r"),
            {"r": run["runId"]})).one()
    assert row == ("failed", 1)


async def test_private_messages_are_not_stored_and_bad_runs_are_skipped(
    engine: AsyncEngine,
) -> None:
    job = f"t329_job_{uuid.uuid4().hex[:8]}"
    fake = FakeGraphQL()
    recorder = FailureRecorder(fake, telegram_enabled=False)  # type: ignore[arg-type]
    run = _failed_run(str(uuid.uuid4()), job, error_class=f"E{uuid.uuid4().hex[:6]}")
    cause = run["eventConnection"]["events"][0]["error"]["cause"]
    cause["message"] = '잘못된 값: "서울특별시 종로구 세종대로 209"'
    await _finish(engine, recorder, fake, run)
    async with engine.connect() as conn:
        sample = await conn.scalar(text(
            "SELECT s.sample_message FROM ops_console.ops_failure_signature s JOIN "
            "ops_console.ops_failure_occurrence o USING (signature) WHERE o.run_id = :r"),
            {"r": run["runId"]})
    assert sample is not None and "세종대로" not in sample

    broken = _failed_run(str(uuid.uuid4()), job)
    broken["startTime"] = "not-a-number"  # 이 run만 기록 실패 — 예외가 주기를 멈추지 않는다
    await _finish(engine, recorder, fake, broken)


async def test_dagster_outage_retries_the_cycle_then_records_without_facts(
    engine: AsyncEngine,
) -> None:
    class Down:
        async def execute(self, operation: str, variables: dict[str, Any]) -> dict[str, Any]:
            raise DagsterUnavailable("HTTP_502")

    recorder = FailureRecorder(Down(), telegram_enabled=False)  # type: ignore[arg-type]
    run_id = str(uuid.uuid4())
    run = BridgeRun(run_id, LOCATION, f"t329_job_{uuid.uuid4().hex[:8]}", "SUCCESS",
                    time.time(), time.time() - 1, time.time())
    for _ in range(2):  # 주기 전체를 되돌려 다음 주기가 다시 처리한다
        with pytest.raises(DagsterUnavailable):
            await recorder.prepare_finished(run, None)
    payload = await recorder.prepare_finished(run, None)
    assert payload == {"runOrError": None}
    async with engine.begin() as conn:  # 세 번째에는 사실 없이라도 기록하고 넘어간다
        await recorder(conn, replace(run, terminal_payload=payload))
    async with engine.connect() as conn:
        status = await conn.scalar(text(
            "SELECT status FROM ops_console.ops_run_summary WHERE run_id = :r"), {"r": run_id})
    assert status == "SUCCESS"


async def test_different_repository_origin_is_ignored(engine: AsyncEngine) -> None:
    fake = FakeGraphQL()
    recorder = FailureRecorder(fake, telegram_enabled=True)  # type: ignore[arg-type]
    run = _failed_run(str(uuid.uuid4()), "other_location")
    run["repositoryOrigin"] = {"repositoryLocationName": "outside"}
    await _finish(engine, recorder, fake, run)
    async with engine.connect() as conn:
        assert await conn.scalar(text(
            "SELECT run_id FROM ops_console.ops_run_summary WHERE run_id = :r"), {"r": run["runId"]}) is None


async def test_graphql_documents_match_dagster_schema() -> None:
    from dagster_graphql.schema import create_schema
    from graphql import parse, validate

    schema = create_schema().graphql_schema
    assert "KtOpsBridgeRunScope" in OPERATIONS
    for operation, document in {**OPERATIONS, **FOREST_OPERATIONS}.items():
        assert not validate(schema, parse(document)), operation
    assert _sqlstate({"className": "wrapper", "cause": {"className": "asyncpg.exceptions.QueryCanceledError"}}) == "57014"


@pytest.mark.parametrize("change", [
    {"runId": "other"}, {"runId": None}, {"jobName": "other"}, {"repositoryOrigin": None},
    {"__typename": "RunNotFoundError"},
    {"repositoryOrigin": {"repositoryLocationName": LOCATION}},
    {"repositoryOrigin": {"repositoryLocationName": LOCATION, "repositoryName": "other"}},
])
async def test_wrong_terminal_scope_never_loads_tail_or_records(change):
    run = BridgeRun("r", LOCATION, "job", "FAILURE", 3.0, 1.0, 2.0)
    node = {**_failed_run("r", "job"),
            "repositoryOrigin": {"repositoryLocationName": LOCATION, "repositoryName": REPOSITORY},
            **change}
    graphql = AsyncMock()
    graphql.execute.return_value = {"runOrError": node}
    recorder = FailureRecorder(graphql, telegram_enabled=True)
    for _ in range(4):
        assert await recorder.prepare_finished(run, None) is None
    assert [c.args[0] for c in graphql.execute.await_args_list] == ["KtOpsForestRunFinished"] * 4
    assert not recorder._retry_metadata and not recorder._unavailable


async def test_bridge_rechecks_persisted_run_using_registered_query(monkeypatch):
    settings = Settings(_env_file=None, ops_dagster_location="custom-location")
    engine = Mock(url="postgresql+asyncpg://localhost:1/isolated")
    ops = OpsBridge(settings, engine=engine)
    run = _ok_run("r", "job")
    run["repositoryOrigin"] = {"repositoryLocationName": settings.ops_dagster_location, "repositoryName": "other"}
    replies = iter([{"runsOrError": {"__typename": "Runs", "results": [run]}},
                    {"pipelineRunOrError": run}, {"pipelineRunOrError": run}])
    calls = []

    async def respond(request):
        payload = json.loads(request.content)
        calls.append(payload["operationName"])
        assert "repositoryName" in payload["query"]
        return httpx.Response(200, json={"data": next(replies)})

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            monkeypatch.setattr(ops.graphql, "_client", client)
            assert await ops.bridge._fetch_runs(0) == []
            assert not await ops.bridge._owns_stored_run("r", "custom-location:job")
            run["repositoryOrigin"]["repositoryName"] = REPOSITORY
            assert await ops.bridge._owns_stored_run("r", "custom-location:job")
        assert calls == ["KtOpsRunsUpdatedSince", "KtOpsBridgeRunScope", "KtOpsBridgeRunScope"]
    finally:
        await ops.stop()


async def test_tail_uses_dagster_page_bound_and_matching_cursor() -> None:
    run = BridgeRun("tail", LOCATION, "job", "SUCCESS", 3.0, 1.0, 2.0)
    final = base64.b64encode(b'{"type":"STORAGE_ID","value":3100}').decode()
    graphql = AsyncMock()
    graphql.execute.side_effect = [
        {"runOrError": {"__typename": "Run", "runId": run.run_id, "jobName": run.job_name,
                        "repositoryOrigin": {"repositoryLocationName": LOCATION, "repositoryName": REPOSITORY}}},
        {"logsForRun": {"__typename": "EventConnection", "events": [
            {"__typename": "RunSuccessEvent", "runId": run.run_id},
        ]}},
    ]
    result = await FailureRecorder(graphql, telegram_enabled=False).prepare_finished(run, final)
    assert result is not None
    operation, variables = graphql.execute.await_args.args
    assert operation == "KtOpsForestRunTail"
    assert 0 < variables["limit"] <= 1000
    cursor = json.loads(base64.b64decode(variables["afterCursor"]))
    assert cursor["value"] + variables["limit"] == 3100
    assert result["runOrError"]["eventConnection"]["events"] == [{"__typename": "RunSuccessEvent", "runId": run.run_id}]


@pytest.mark.parametrize("success_cycle", [None, 1, 3])
async def test_two_canceled_runs_retry_until_batch_commit(
    engine: AsyncEngine, monkeypatch: pytest.MonkeyPatch, success_cycle: int | None,
) -> None:
    first, second = str(uuid.uuid4()), str(uuid.uuid4())
    runs = {}
    for run_id in (first, second):
        run = _failed_run(run_id, f"job_{run_id[:8]}")
        run.update(status="CANCELED", updateTime=run["endTime"],
                   repositoryOrigin={"repositoryLocationName": LOCATION, "repositoryName": REPOSITORY})
        run["tags"].append({"key": "dagster/max_runtime", "value": "10"})
        runs[run_id] = {k: v for k, v in run.items() if k != "eventConnection"}

    async def execute(operation: str, variables: dict[str, Any]) -> dict[str, Any]:
        if operation == "KtOpsRunsUpdatedSince":
            return {"runsOrError": {"__typename": "Runs", "results": list(runs.values())}}
        if operation == "KtOpsRunEvents":
            return {"logsForRun": {"__typename": "EventConnection", "events": []}}
        run_id = variables["runId"]
        if operation == "KtOpsForestRunFinished":
            if run_id == first and cycle > (success_cycle or 1):
                raise DagsterUnavailable("HTTP_502")
            return {"runOrError": dict(runs[run_id])}
        assert operation == "KtOpsForestRunTail"
        if run_id == first and cycle == success_cycle:
            return {"logsForRun": {"__typename": "EventConnection", "events": [
                {"__typename": "RunFailureEvent", "runId": run_id, "message": "private event"},
            ]}}
        raise DagsterUnavailable("HTTP_500")

    ops = OpsBridge(Settings(), engine=engine)
    monkeypatch.setattr(ops.graphql, "execute", execute)
    try:
        for cycle in range(1, 6):
            if cycle < 5:
                with pytest.raises(DagsterUnavailable):
                    await ops._poll_once()
            else:
                assert await ops._poll_once() is not None
            async with engine.connect() as conn:
                rows = (await conn.execute(text(
                    "SELECT run_id, signature, trigger_name FROM ops_console.ops_run_summary "
                    "WHERE run_id IN (:a, :b)"), {"a": first, "b": second})).all()
            if cycle < 5:
                assert not rows
                assert "eventConnection" not in ops.recorder._retry_metadata[first]
        assert not ops.recorder._retry_metadata
        assert not ops.recorder._unavailable
        assert {row.run_id for row in rows} == {first, second}
        for row in rows:
            assert row.signature.startswith("CANCELED:max_runtime:")
            assert row.trigger_name == "nightly"
    finally:
        await ops.stop()


async def test_only_unavailability_uses_bounded_retry_and_cached_metadata():
    run = BridgeRun("retry", LOCATION, "job", "FAILURE", 3.0, 1.0, 2.0)
    node = {**_failed_run(run.run_id, run.job_name),
            "repositoryOrigin": {"repositoryLocationName": LOCATION, "repositoryName": REPOSITORY}}
    del node["eventConnection"]
    graphql = AsyncMock()
    graphql.execute.side_effect = [
        {"runOrError": node}, DagsterUnavailable("TAIL"),
        DagsterUnavailable("DETAIL"),
        {"runOrError": {**node, "jobName": "other"}},
        DagsterUnavailable("DETAIL"),
    ]
    recorder = FailureRecorder(graphql, telegram_enabled=False)
    for _ in range(2):
        with pytest.raises(DagsterUnavailable):
            await recorder.prepare_finished(run, None)
    # 한도에 도달해도 다른 작업의 상세를 캐시로 대체하지 않는다.
    assert await recorder.prepare_finished(run, None) is None
    assert await recorder.prepare_finished(run, None) == {"runOrError": node}
    recorder.batch_committed()
    assert not recorder._retry_metadata and not recorder._unavailable


@pytest.mark.parametrize("problem", [
    "repository", "missing_id", "job", "bad_time", "log_id", "log_missing", "log_not_found",
    "tail_id", "tail_missing", "tail_not_found", "tail_no_list",
])
async def test_mixed_poll_defers_only_unverified_run_then_retries_from_same_cursor(problem, monkeypatch):
    """실제 브리지·HTTP 어댑터·기록기를 거쳐 보류된 실행의 쓰기와 커서 전진을 검사한다."""
    engine = MagicMock(url="postgresql+asyncpg://localhost:1/isolated")
    ops = OpsBridge(Settings(_env_file=None, ops_dagster_location=LOCATION), engine=engine)
    ops.bridge.ensure_leader = AsyncMock(return_value=True)
    ops.bridge.epoch = 1
    ops.recorder.telegram_enabled = True
    hub = Mock()
    ops.bridge.hub = hub
    previous = ("retry", f"{LOCATION}:job", "STARTED", 10, "previous", False)
    done = ("good", f"{LOCATION}:job", "FAILURE", 30, "final", True)
    read = engine.connect.return_value.__aenter__.return_value
    db = engine.begin.return_value.__aenter__.return_value
    result = Mock(rowcount=1)
    result.first.return_value = None
    result.one.return_value = ("open", True)
    db.execute = AsyncMock(return_value=result)
    runs = {key: _failed_run(key, "job") for key in ("retry", "good")}
    for updated, node in zip((20, 30), runs.values(), strict=True):
        node.update(updateTime=updated, repositoryOrigin={
            "repositoryLocationName": LOCATION, "repositoryName": REPOSITORY,
        })
    calls = []

    def respond(request):
        payload = json.loads(request.content)
        op, variables = payload["operationName"], payload["variables"]
        run_id = variables.get("runId")
        calls.append((op, run_id, variables.get("afterCursor")))
        bad = cycle == 1 and run_id == "retry"
        if op == "KtOpsRunsUpdatedSince":
            data = {"runsOrError": {"__typename": "Runs", "results": list(runs.values())}}
        elif op == "KtOpsForestRunFinished":
            node = {k: v for k, v in runs[run_id].items() if k != "eventConnection"}
            if bad and problem == "repository":
                node["repositoryOrigin"] = {**node["repositoryOrigin"], "repositoryName": "other"}
            if bad and problem == "missing_id":
                del node["runId"]
            if bad and problem == "job":
                node["jobName"] = "other"
            if bad and problem == "bad_time":
                node["startTime"] = "not-a-number"
            data = {"runOrError": node}
        else:
            assert op in ("KtOpsRunEvents", "KtOpsForestRunTail")
            part = "log" if op == "KtOpsRunEvents" else "tail"
            events = [{**runs[run_id]["eventConnection"]["events"][0], "eventType": "STEP_FAILURE"}]
            if bad and problem.startswith(part):
                events.append({"runId": "outside"} if problem.endswith("_id") else {})
            data = {"logsForRun": {"__typename": "EventConnection", "events": events,
                                   "cursor": "final", "hasMore": False}}
            if bad and problem == f"{part}_not_found":
                data = {"logsForRun": {"__typename": "RunNotFoundError"}}
            if bad and problem == f"{part}_no_list":
                data["logsForRun"].pop("events")
        return httpx.Response(200, json={"data": data})

    def writes(fragment):
        return [args[1] for args, _ in db.execute.await_args_list if fragment in str(args[0])]

    try:
        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
            monkeypatch.setattr(ops.graphql, "_client", client)
            for cycle, expected in enumerate(("good", "retry"), start=1):
                known = [previous] if cycle == 1 else [previous, done]
                read.execute = AsyncMock(side_effect=[
                    Mock(scalar_one=lambda: 10), Mock(all=lambda: [previous]),
                    Mock(all=Mock(return_value=known)),
                ])
                db.execute.reset_mock()
                stats = await ops._poll_once()
                assert stats is not None and stats.run_ids == [expected]
                assert stats.finished == stats.run_events == stats.step_events == 1
                assert writes("UPDATE ops_console.ops_bridge_state")[0]["mu"] == (None if cycle == 1 else 30)
                [upserts] = writes("INSERT INTO ops_console.ops_bridge_run")
                assert [(u["run_id"], u["log_cursor"], u["finished"]) for u in upserts] == [(expected, "final", True)]
                batch, signature = writes(".emit_event(")
                assert [e["key"] for e in batch] == [expected, f"{expected}:load_step[3]"]
                payload = json.loads(signature["data"])
                assert payload["run_id"] == expected and payload["delivery"] == "pending"
                [summary] = writes("INSERT INTO ops_console.ops_run_summary")
                [alert] = writes("INSERT INTO ops_console.ops_alert_delivery")
                assert summary["run_id"] == alert["run"] == expected
                assert summary["signature"] == alert["signature"] == signature["key"]
                assert summary["kind"] == "schedule" and summary["name"] == "nightly"
                assert not ops.recorder._retry_metadata and not ops.recorder._unavailable
    finally:
        await ops.stop()

    assert [c.args[-1]["run_id"] for c in hub.publish_volatile.call_args_list] == ["good", "retry"]
    assert [c[2] for c in calls if c[:2] == ("KtOpsRunEvents", "retry")] == ["previous", "previous"]
    assert [c[2] for c in calls if c[:2] == ("KtOpsForestRunTail", "good")] == ["final"]
    assert calls.count(("KtOpsForestRunFinished", "good", None)) == 1
    assert calls.count(("KtOpsForestRunFinished", "retry", None)) == (1 if problem.startswith("log") else 2)
    assert calls.count(("KtOpsForestRunTail", "retry", "final")) == (2 if problem.startswith("tail") else 1)


@pytest.mark.parametrize("invalid", [{}, {"runId": "elsewhere"}, {"runId": None}, None])
async def test_unverified_failure_tail_never_consumes_unavailability_budget(invalid):
    run = BridgeRun("retry", LOCATION, "job", "FAILURE", 3.0, 1.0, 2.0)
    graphql = FakeGraphQL()
    graphql.runs["retry"] = _failed_run("retry", "job")
    graphql.runs["retry"]["eventConnection"]["events"].append(invalid)
    recorder = FailureRecorder(graphql, telegram_enabled=True)  # type: ignore[arg-type]
    for _ in range(4):
        with pytest.raises(DeferBridgeRun):
            await recorder.prepare_finished(run, "final")
    assert not recorder._unavailable


async def test_failed_summary_rolls_back_finished_and_alert_then_retries_once(monkeypatch):
    """경보 행을 예약한 뒤 요약 INSERT가 실패해도 완료·경보를 함께 되돌린다."""
    engine = MagicMock(url="postgresql+asyncpg://localhost:1/isolated")
    ops = OpsBridge(Settings(_env_file=None, ops_dagster_location=LOCATION), engine=engine)
    ops.bridge.ensure_leader = AsyncMock(return_value=True)
    ops.bridge.epoch = 1
    ops.recorder.telegram_enabled = True
    ops.bridge.hub = Mock()
    node = _failed_run("retry", "job")
    node.update(updateTime=20, repositoryOrigin={"repositoryLocationName": LOCATION, "repositoryName": REPOSITORY})
    previous = ("retry", f"{LOCATION}:job", "STARTED", 10, "previous", False)
    done = ("retry", f"{LOCATION}:job", "FAILURE", 20, "final", True)
    cursors = []
    committed = []
    attempted = []

    async def execute(op, variables):
        if op == "KtOpsRunsUpdatedSince":
            return {"runsOrError": {"__typename": "Runs", "results": [node]}}
        if op == "KtOpsForestRunFinished":
            return {"runOrError": {k: v for k, v in node.items() if k != "eventConnection"}}
        assert op in ("KtOpsRunEvents", "KtOpsForestRunTail")
        if op == "KtOpsRunEvents":
            cursors.append(variables["afterCursor"])
        return {"logsForRun": {"__typename": "EventConnection", "cursor": "final",
                               "events": node["eventConnection"]["events"]}}

    @asynccontextmanager
    async def transaction():
        staged = []
        attempted.append(staged)

        async def write(statement, params):
            sql = str(statement)
            if sql.startswith("INSERT INTO "):
                table = sql.split()[2].split(".")[-1]
                if table == "ops_run_summary" and len(attempted) == 1:
                    raise OperationalError("summary insert", {}, RuntimeError("fixture"))
                staged.append(table)
            row = Mock(rowcount=1)
            row.first.return_value = None
            row.one.return_value = ("open", True)
            return row

        yield MagicMock(execute=write)
        committed.extend(staged)

    monkeypatch.setattr(ops.graphql, "execute", execute)
    engine.begin.side_effect = transaction
    read = engine.connect.return_value.__aenter__.return_value

    def reads(after, opened, known):
        return (Mock(scalar_one=lambda: after), Mock(all=lambda: opened), Mock(all=lambda: known))

    read.execute = AsyncMock(side_effect=[
        *reads(10, [previous], [previous]), *reads(10, [previous], [previous]), *reads(20, [], [done]),
    ])
    try:
        with pytest.raises(OperationalError):
            await ops._poll_once()
        assert "ops_bridge_run" in attempted[0] and "ops_alert_delivery" in attempted[0]
        assert not committed and ops.recorder._retry_metadata
        ops.bridge.hub.publish_volatile.assert_not_called()
        retry = await ops._poll_once()
        overlap = await ops._poll_once()
        assert retry.finished == 1 and overlap.finished == 0
        assert cursors == ["previous", "previous"]
        assert committed.count("ops_bridge_run") == committed.count("ops_run_summary") == 1
        assert committed.count("ops_failure_occurrence") == committed.count("ops_alert_delivery") == 1
        assert not ops.recorder._retry_metadata
        ops.bridge.hub.publish_volatile.assert_called_once()
    finally:
        await ops.stop()
