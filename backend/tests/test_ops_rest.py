# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Forest REST와 동작의 인증, 범위, 멱등·복구 계약."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from graphql import parse, validate as validate_graphql
from kortravelcommon import dagster_webserver
from kortravelcommon.ops.actions import dagster_submission_key
from kortravelcommon.ops.dagster_bridge import DagsterUnavailable
from kortravelcommon.ops.models import OpsActionRequest, OpsActionTarget
from sqlalchemy import text

from app.core import ops_console
from app.core.config import Settings
from app.core.ops_actions import TIERS, OpsError, ForestActions, run_disabled, validate
from app.core.ops_dagster import DOCUMENTS, REPOSITORY, SUBMISSION_TAG, OpsDagster
from app.main import create_app

LOCATION = "kor-travel-forest"
TOKEN = "v" * 40
PG_URL = os.getenv("TEST_DATABASE_URL", "")
needs_pg = pytest.mark.skipif(not PG_URL.startswith("postgres") or os.getenv("KOR_TRAVEL_FOREST_TEST_DATABASE") != "1",
                             reason="PostgreSQL 운영 콘솔 통합 시험")


def test_dagster_registry_matches_shared_server_schema() -> None:
    schema = dagster_webserver.create_schema().graphql_schema
    for name, document in DOCUMENTS.items():
        parsed = parse(document)
        assert parsed.definitions[0].name.value == name
        assert validate_graphql(schema, parsed) == [], name


def test_confirmations_and_action_specific_params() -> None:
    run = str(uuid4())
    body = OpsActionRequest(action="run.force_terminate", target=OpsActionTarget(kind="run", id=run),
                         reason="필요한 운영 확인", confirm_text="wrong")
    with pytest.raises(OpsError, match="CONFIRM_TEXT_MISMATCH"):
        validate(body, str(uuid4()))
    confirmed = body.model_copy(update={"confirm_text": run[:8]})
    assert validate(confirmed, str(uuid4())).target.id == run
    assert run_disabled(body.action, {"status": "STARTED", "hasTerminatePermission": True}) == "RUN_NOT_CANCELING"
    assert run_disabled(body.action, {"status": "CANCELING", "hasTerminatePermission": True}) is None
    invalid = OpsActionRequest(action="failure.mute", target=OpsActionTarget(kind="signature", id="something"),
                            reason="필요한 운영 확인", params={"hours": True})
    with pytest.raises(OpsError, match="BAD_PARAMS"):
        validate(invalid, str(uuid4()))


def settings(db_url: str) -> Settings:
    return Settings(_env_file=None, database_url=db_url, enable_scheduler=False,
                    ops_telemetry_enabled=True, ops_purge_interval_seconds=0, forest_admin_write_token=TOKEN)


def test_rest_behind_existing_admin_boundary_and_openapi(tmp_path: Path) -> None:
    app = create_app(settings(f"sqlite+aiosqlite:///{tmp_path / 'ops.db'}"))
    paths = app.openapi()["paths"]
    assert "/v1/ops/actions/{action_id}/recover" in paths
    assert "/v1/ops/dagster/runs/{run_id}/events" in paths
    with TestClient(app) as client:
        assert client.get("/v1/ops/dagster/catalog").status_code == 404
        assert client.get("/v1/ops/capabilities", headers={"X-Forest-Admin-Token": TOKEN}).json()["data"]["actions"] == []
        response = client.get("/v1/ops/dagster/catalog", headers={"X-Forest-Admin-Token": TOKEN})
        assert response.status_code == 404 and response.json()["code"] == "OPS_UNAVAILABLE"


def origin(location: str = LOCATION) -> dict[str, str]:
    return {"repositoryLocationName": location, "repositoryName": REPOSITORY}


def admin(actor: str = "operator") -> dict[str, str]:
    return {"X-Forest-Admin-Token": TOKEN, "X-Forest-Admin-Actor": actor}


class FakeDagster:
    def __init__(self) -> None:
        self.run_id = str(uuid4())
        self.outside = str(uuid4())
        self.reserved = None
        self.submissions: list[dict[str, Any]] = []
        self.unknown_first = True
        self.toggles = 0

    def run(self, run_id: str, *, location: str = LOCATION, status: str = "SUCCESS", tags=None):
        return {"__typename": "Run", "runId": run_id, "repositoryOrigin": origin(location),
                "jobName": "recreation_forest_collection_job", "status": status, "startTime": 1800000000,
                "endTime": 1800000001, "tags": tags or [], "stepStats": []}

    async def send(self, client: OpsDagster, operation: str, variables: dict[str, Any]) -> dict[str, Any]:
        if operation == "KtOpsForestHostVersion":
            return {"version": "1.13.35"}
        if operation == "KtOpsForestCatalog":
            assert variables["selector"] == origin()
            return {"repositoryOrError": {"__typename": "Repository", "name": REPOSITORY,
                                         "location": {"name": LOCATION},
                                         "jobs": [{"name": "recreation_forest_collection_job", "hasLaunchExecutionPermission": True}],
                                         "schedules": [{"name": "daily", "pipelineName": "recreation_forest_collection_job",
                                                        "defaultStatus": "STOPPED",
                                                        "scheduleState": {"status": "DECLARED_IN_CODE", "hasStartPermission": True}}],
                                         "sensors": [], "assetNodes": []}}
        if operation == "KtOpsForestRunDetail":
            run_id = variables["runId"]
            return {"runOrError": self.run(run_id, location="another-code-location" if run_id == self.outside else LOCATION)}
        if operation == "KtOpsForestRuns":
            assert {"key": ".dagster/repository", "value": f"{REPOSITORY}@{LOCATION}"} in variables["filter"]["tags"]
            tags = variables["filter"]["tags"]
            if any(tag["key"] == SUBMISSION_TAG for tag in tags):
                rows = [self.reserved] if self.reserved else []
            elif "statuses" in variables["filter"]:
                rows = []
            else:
                rows = [self.run(self.outside, location="another-code-location"), self.run(self.run_id)]
            return {"runsOrError": {"__typename": "Runs", "results": rows}}
        if operation == "KtOpsForestLaunch":
            self.submissions.append(variables)
            if self.unknown_first:
                self.unknown_first = False
                raise DagsterUnavailable("test timeout")
            self.reserved = self.run(self.run_id, status="QUEUED", tags=variables["params"]["executionMetadata"]["tags"])
            return {"result": {"__typename": "IdempotentLaunchRunSuccess", "run": self.reserved}}
        if operation == "KtOpsForestStopSchedule":
            raise AssertionError("already stopped")
        if operation == "KtOpsForestStartSchedule":
            self.toggles += 1
            return {"result": {"__typename": "UnauthorizedError"}}
        raise AssertionError(operation)


async def insert_unfinished(action_id: str, lease_seconds: int, request_id: str) -> None:
    engine = ops_console.ops_engine(PG_URL, application_name="forest-ops-action-test")
    try:
        async with engine.begin() as connection:
            await connection.execute(text(
                "INSERT INTO ops_console.ops_action (actor, action_id, action, tier, target_kind, target_id, params, "
                "dry_run, request_fingerprint, state, lease_until, attempt_token, request_id) VALUES ('stopped-admin', "
                "CAST(:id AS uuid), 'failure.ack', :tier, 'signature', 'sig', '{}', false, 'unused', 'in_progress', "
                "now() + make_interval(secs => :lease), gen_random_uuid(), :rid)"),
                {"id": action_id, "tier": TIERS["failure.ack"], "lease": lease_seconds, "rid": request_id})
    finally:
        await engine.dispose()


@needs_pg
def test_action_status_resolves_existing_launch_without_resubmitting(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDagster()

    async def execute(client, operation, variables):
        return await fake.send(client, operation, variables)

    monkeypatch.setattr(OpsDagster, "execute", execute)
    action = str(uuid4())
    header = {**admin(), "Idempotency-Key": action}
    body = {
        "action": "job.launch",
        "target": {"kind": "job", "id": "recreation_forest_collection_job"},
        "reason": "수집 범위를 확인했습니다",
    }
    prefix = "/v1/ops/actions"
    with TestClient(create_app(settings(PG_URL))) as client:
        first = client.post(prefix, headers=header, json=body)
        assert first.status_code == 202 and first.json()["data"]["result"] == "unknown"
        tags = fake.submissions[0]["params"]["executionMetadata"]["tags"]
        fake.reserved = fake.run(fake.run_id, status="QUEUED", tags=tags)
        request_id = str(uuid4())
        read = client.get(f"{prefix}/{action}", headers={**admin(), "X-Request-ID": request_id})
        assert read.status_code == 202 and read.json()["data"]["result"] == "accepted"
        replay = client.post(prefix, headers=header, json=body)
        assert replay.headers["Idempotency-Replayed"] == "true"
        assert replay.json()["data"]["result"] == "accepted"
        assert len(fake.submissions) == 1
        other = admin("different")
        seen = client.get(f"{prefix}/{action}", headers={**other, "X-Forest-Admin-Roles": "admin"})
        assert seen.status_code == 200
        shown = seen.json()["data"]
        assert (shown["result"], shown["read_only"]) == ("accepted", True) and isinstance(shown["effect"], dict)
        hidden = client.get(f"{prefix}/{action}", headers={**other, "X-Forest-Admin-Roles": "operator"})
        assert (hidden.status_code, hidden.json()["code"]) == (404, "ACTION_NOT_FOUND")
        assert client.post(f"{prefix}/{action}/recover", headers=other, json={}).status_code == 404
        recent = {role: client.get("/v1/ops/overview", headers={**other, "X-Forest-Admin-Roles": role}).json()["data"]
                  for role in ("admin", "operator")}
        assert action in [row["action_id"] for row in recent["admin"]["recent_actions"]]
        assert (recent["operator"]["recent_actions"], recent["operator"]["recent_actions_scope"]) == ([], "own")
        # 결과를 적지 못하고 끊긴 동작. 처리할 시간이 지나기 전에는 처리 중이고, 지나면 결과를 모르는 것이다.
        for lease, result, code in ((60, None, "IDEMPOTENCY_IN_PROGRESS"), (-1, "unknown", None)):
            lost, lost_request = str(uuid4()), str(uuid4())
            asyncio.run(insert_unfinished(lost, lease, lost_request))
            state = client.get(f"{prefix}/{lost}", headers=other).json()["data"]
            assert (state["result"], state["reason_code"]) == ("unknown", code)
            overview = client.get("/v1/ops/overview", headers=other).json()["data"]
            assert [row["result"] for row in overview["recent_actions"] if row["action_id"] == lost] == [result]
            logs = client.get("/v1/ops/logs", params={"source": "audit", "request_id": lost_request}, headers=other).json()["data"]
            assert [row["message"] for row in logs["items"]] == [f"failure.ack sig {result or '-'}"]
            console = client.get("/v1/ops/logs/console", params={"source": "audit", "page_size": 200}, headers=other)
            assert [row["message"] for row in console.json()["data"]["items"] if row.get("request_id") == lost_request] == [f"failure.ack sig {result or '-'}"]
            timeline = client.get(f"/v1/ops/timeline/{lost_request}", headers=other).json()["data"]
            assert f"failure.ack {result or 'in_progress'}" in [row["summary"] for row in timeline["items"]]

    async def read_audit():
        engine = ops_console.ops_engine(PG_URL, application_name="forest-ops-action-test")
        try:
            async with engine.connect() as connection:
                return (await connection.execute(
                    text("SELECT attempt, resolved_by, resolved_request_id FROM ops_console.ops_action "
                         "WHERE action_id = CAST(:action AS uuid)"),
                    {"action": action},
                )).one()
        finally:
            await engine.dispose()

    assert asyncio.run(read_audit()) == (1, "requery", request_id)


@pytest.mark.asyncio
async def test_named_registry_rejects_foreign_origin(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDagster()
    async def execute(client, name, variables):
        return await fake.send(client, name, variables)
    monkeypatch.setattr(OpsDagster, "execute", execute)
    dagster = OpsDagster(LOCATION, "http://127.0.0.1:1/graphql")
    assert await dagster.run(fake.outside) is None
    runs, received = await dagster.runs(limit=20)
    assert [r["runId"] for r in runs] == [fake.run_id] and received == 2
    assert (await dagster.catalog())["name"] == REPOSITORY


@pytest.mark.asyncio
async def test_scope_before_projection_preserves_raw_page_boundary() -> None:
    fake = FakeDagster()
    dagster = OpsDagster(LOCATION, "http://127.0.0.1:1/graphql")
    other = fake.run(fake.outside, tags=dagster.run_filter()["tags"])
    other["repositoryOrigin"]["repositoryName"] = "elsewhere"
    local = fake.run(fake.run_id)
    rows = [other, local, fake.run("bad-id"), None]
    dagster.execute = AsyncMock(return_value={"runsOrError": {"__typename": "Runs", "results": rows}})
    assert await dagster.runs(limit=4) == ([local], 4)
    assert await dagster.run_page(page_size=1, cursor=None) == ([], fake.outside)
    assert rows[0] is other and len(rows) == 4
    with pytest.raises(DagsterUnavailable, match="CURSOR"):
        await dagster.run_page(page_size=1, cursor=fake.outside)


@pytest.mark.asyncio
async def test_run_id_and_event_origin_must_still_match_after_lookup() -> None:
    fake = FakeDagster()
    dagster = OpsDagster(LOCATION, "http://127.0.0.1:1/graphql")
    run_id = fake.run_id
    node = fake.run(run_id)
    good = {"__typename": "LogMessageEvent", "runId": run_id, "message": "ok", "level": "INFO"}
    connection = {"__typename": "EventConnection", "cursor": "next", "hasMore": True, "events": [good]}

    def page(row):
        return {"runsOrError": {"__typename": "Runs", "results": [{**row, "eventConnection": connection}]}}

    dagster.execute = AsyncMock(side_effect=[
        {"runOrError": fake.run(fake.outside)},
        {"runOrError": node}, page(fake.run(fake.outside)),
        {"runOrError": node}, page({**node, "repositoryOrigin": {**origin(), "repositoryName": "other"}}),
        {"runOrError": node}, page(node),
    ])
    for _ in range(3):
        assert await dagster.events(run_id, None, 2) is None
    assert await dagster.events(run_id, None, 2) == connection
    for invalid in ({**good, "runId": fake.outside}, {k: v for k, v in good.items() if k != "runId"}):
        connection["events"] = [good, invalid]
        dagster.execute = AsyncMock(side_effect=[{"runOrError": node}, page(node)])
        with pytest.raises(DagsterUnavailable, match="RUN_EVENTS_UNAVAILABLE"):
            await dagster.events(run_id, None, 2)


@needs_pg
def test_action_store_replay_conflict_ownership_and_unknown_recovery(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDagster()
    async def execute(client, name, variables):
        return await fake.send(client, name, variables)
    monkeypatch.setattr(OpsDagster, "execute", execute)
    config = settings(PG_URL)
    action = str(uuid4())
    header = {**admin(), "Idempotency-Key": action, "X-Request-ID": str(uuid4())}
    body = {"action": "job.launch", "target": {"kind": "job", "id": "recreation_forest_collection_job"},
            "reason": "수집 범위를 확인했습니다"}
    with TestClient(create_app(config), raise_server_exceptions=True) as client:
        assertion = client.get("/v1/ops/capabilities", headers=admin())
        assert "job.launch" in assertion.json()["data"]["actions"]
        first = client.post("/v1/ops/actions", headers=header, json=body)
        assert first.status_code == 202 and first.json()["data"]["result"] == "unknown", first.text
        url = f"/v1/ops/actions/{action}"
        other = admin("different")
        seen = client.get(url, headers=other)
        assert seen.status_code == 200 and seen.json()["data"]["read_only"] is True
        assert client.get(url, headers={**other, "X-Forest-Admin-Roles": "operator"}).status_code == 404
        assert client.post("/v1/ops/actions", headers={**admin("different"), "Idempotency-Key": action},
                           json=body).status_code == 404
        conflict = client.post("/v1/ops/actions", headers=header, json={**body, "reason": "다른 사유를 입력했습니다"})
        assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_KEY_MISMATCH"
        assert client.post(url + "/recover", headers=admin(), json={}).status_code == 422
        restored = client.post(url + "/recover", headers=admin(), json={"reason": body["reason"]})
        assert restored.status_code == 202 and restored.json()["data"]["result"] == "accepted", restored.text
        replay = client.post("/v1/ops/actions", headers=header, json=body)
        assert replay.status_code == 202 and replay.headers["Idempotency-Replayed"] == "true"
        assert fake.submissions[0] == fake.submissions[1]
        assert fake.submissions[0]["requestId"] == dagster_submission_key(
            LOCATION, restored_actor(config), action)
        correlation = {t["key"]: t["value"] for t in fake.submissions[0]["params"]["executionMetadata"]["tags"]}
        assert correlation["kortravel/request_id"] == header["X-Request-ID"]
        assert correlation["kortravel/action_id"] == action

        for verb, expected in (("stop", "unchanged"), ("start", "blocked")):
            result = client.post("/v1/ops/actions", headers={**admin(), "Idempotency-Key": str(uuid4())},
                                 json={"action": f"schedule.{verb}", "target": {"kind": "schedule", "id": "daily"}})
            assert (result.json().get("data") or result.json())["result"] == expected, result.text
        assert fake.toggles == 1
        assert client.get(f"/v1/ops/dagster/runs/{fake.outside}", headers=admin()).status_code == 404
        payload = client.get("/v1/ops/dagster/runs", headers=admin()).json()
        assert [row["run_id"] for row in payload["data"]["items"]] == [fake.run_id]
        assert payload["meta"]["ledger_id"]


def restored_actor(config: Settings) -> str:
    from app.core.ops_live import subject_for
    return subject_for(config, "operator")


@needs_pg
def test_ops_receipts_logs_timeline_and_cursor_binding() -> None:
    marker = str(uuid4())

    async def seed():
        engine = ops_console.telemetry_engine(PG_URL)
        try:
            async with engine.begin() as conn:
                await conn.execute(text(
                    "INSERT INTO ops_console.ops_log(log_id, at, level, logger, message, request_id) "
                    "VALUES (:id,now(),'ERROR','tests','one',:rid), "
                    "(:second,now(),'WARNING','tests','two',:rid)"),
                    {"id": f"l_{marker}", "second": f"l_{marker}_2", "rid": marker})
                await conn.execute(text(
                    "INSERT INTO ops_console.ops_call_log "
                    "(call_id,direction,target,method,url,status,duration_ms,started_at,ended_at,request_id) "
                    "VALUES (:id,'outbound','ops-test','GET','https://apis.data.go.kr/file?x=123',NULL,3,now(),now(),:rid)"),
                    {"id": f"c_{marker}", "rid": marker})
        finally:
            await engine.dispose()

    asyncio.run(seed())
    with TestClient(create_app(settings(PG_URL))) as client:
        page = client.get("/v1/ops/logs", params={"request_id": marker, "page_size": 1}, headers=admin()).json()
        cursor = page["meta"]["page"]["next_cursor"]
        assert cursor
        next_page = client.get("/v1/ops/logs", params={"request_id": marker, "page_size": 1, "cursor": cursor},
                               headers=admin()).json()
        assert next_page["data"]["items"][0]["log_id"] != page["data"]["items"][0]["log_id"]
        wrong = client.get("/v1/ops/logs", params={"request_id": str(uuid4()), "cursor": cursor}, headers=admin())
        assert wrong.status_code == 422 and wrong.json()["code"] == "CURSOR_TAMPERED"
        detail = client.get(f"/v1/ops/calls/c_{marker}", headers=admin()).json()["data"]
        assert detail["raw_responses"] == [] and "x=123" not in detail["url"]
        outbound = client.get("/v1/ops/calls/outbound", headers=admin()).json()["data"]
        assert outbound["window_from"] < outbound["window_to"]
        assert any(row["target"] == "ops-test" for row in outbound["items"])
        listed = client.get("/v1/ops/calls/outbound/list", params={"target": "ops-test"}, headers=admin())
        assert listed.status_code == 200
        call = next(row for row in listed.json()["data"]["items"] if row["call_id"] == f"c_{marker}")
        assert "x=123" not in call["url"]
        assert client.get("/v1/ops/calls/outbound/list").status_code == 404
        timeline = client.get(f"/v1/ops/timeline/{marker}", headers=admin()).json()["data"]["items"]
        assert {"log", "call"} <= {item["kind"] for item in timeline}


@needs_pg
def test_home_collection_diagnostics_are_authenticated_scoped_and_bounded(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDagster()
    active = str(uuid4())
    canary = "test-private-unlabelled"
    invocation_counts: list[tuple[str, int | None]] = []

    async def send(client, operation, variables):
        invocation_counts.append((operation, variables.get("limit")))
        if operation == "KtOpsForestRuns" and variables["filter"].get("statuses"):
            return {"runsOrError": {"__typename": "Runs", "results": [
                fake.run(active, status="STARTED", tags=[
                    {"key": "dagster/max_runtime", "value": "14400"},
                    {"key": "unrelated/tag", "value": canary},
                ]),
                fake.run(fake.outside, location="other", status="STARTED"),
            ]}}
        if operation == "KtOpsForestRunEvents":
            run_id = variables["filter"]["runIds"][0]
            return {"runsOrError": {"__typename": "Runs", "results": [{
                **fake.run(run_id, location="other" if run_id == fake.outside else LOCATION),
                "eventConnection": {"__typename": "EventConnection", "hasMore": False, "events": [
                    {"__typename": "ExecutionStepFailureEvent", "runId": run_id, "eventType": "STEP_FAILURE",
                     "message": "Collection failed",
                     "timestamp": "1800000000000", "stepKey": "collect_recreation_forest", "level": "ERROR",
                     "failureMetadata": {"metadataEntries": [
                         {"label": "error_code", "text": "SOURCE_SCHEMA_DRIFT"},
                         {"label": "retired", "intValue": 5},
                         {"label": "raw_payload", "text": canary},
                         {"label": "stage", "text": canary},
                         {"label": "changed", "floatValue": -1},
                     ]}},
                ]},
            }]}}
        return await fake.send(client, operation, variables)

    monkeypatch.setattr(OpsDagster, "execute", send)
    with TestClient(create_app(settings(PG_URL))) as client:
        path = "/v1/ops/dagster/diagnostics"
        assert client.get(path).status_code == 404
        assert not invocation_counts
        response = client.get(path, headers=admin())
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert [row["run_id"] for row in data["recent_runs"]] == [fake.run_id]
        assert [row["run_id"] for row in data["active_runs"]] == [active]
        assert data["active_runs"][0]["max_runtime_ms"] == 14_400_000
        assert data["schedules"][0]["status"] == "STOPPED"
        assert not data["active_limit_reached"]
        assert ("KtOpsForestRuns", 30) in invocation_counts and ("KtOpsForestRuns", 1000) in invocation_counts
        assert canary not in response.text
        events = f"/v1/ops/dagster/runs/{fake.run_id}/events"
        assert client.get(events).status_code == 404
        detail = client.get(events, headers=admin(), params={"errors_only": "true"})
        assert detail.status_code == 200, detail.text
        item = detail.json()["data"]["items"][0]
        assert item["event_kind"] == "ExecutionStepFailureEvent"
        assert item["diagnostics"] == [{"label": "error_code", "text": "SOURCE_SCHEMA_DRIFT"},
                                        {"label": "retired", "intValue": 5}]
        assert canary not in detail.text
        assert client.get(f"/v1/ops/dagster/runs/{fake.outside}/events", headers=admin()).status_code == 404


@pytest.mark.asyncio
async def test_dispatch_never_mutates_foreign_runs_and_requires_success_typename(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeDagster()

    async def execute(client, name, variables):
        return await fake.send(client, name, variables)

    monkeypatch.setattr(OpsDagster, "execute", execute)
    dagster = OpsDagster(LOCATION, "http://127.0.0.1:1/graphql")
    actions = ForestActions(None, dagster, key=b"x" * 32)
    target = OpsActionTarget(kind="run", id=fake.outside)
    with pytest.raises(OpsError, match="RUN_NOT_FOUND"):
        await actions.dispatch(OpsActionRequest(action="run.cancel", target=target), "actor", str(uuid4()), None)
    schedule = OpsActionTarget(kind="schedule", id="daily")
    decision = await actions.dispatch(OpsActionRequest(action="schedule.stop", target=schedule), "actor", str(uuid4()), None)
    assert decision.result == "unchanged" and fake.toggles == 0
    decision = await actions.dispatch(OpsActionRequest(action="schedule.start", target=schedule), "actor", str(uuid4()), None)
    assert (decision.result, decision.reason_code) == ("blocked", "DAGSTER_REJECTED")
    assert fake.toggles == 1


@pytest.mark.asyncio
async def test_shared_code_gets_the_whole_body_and_reload_may_take_30_seconds(monkeypatch: pytest.MonkeyPatch) -> None:
    """코드 위치를 다시 읽는 동안에는 답이 오지 않는다. httpx의 기본 5초로 끊으면 저장한 주기가 실패로 보인다."""
    body = {"data": {"reload": None}, "errors": [{"message": "내부 주소"}]}
    timeouts = []

    def answer(request: httpx.Request) -> httpx.Response:
        timeouts.append(request.extensions["timeout"])
        return httpx.Response(200, json=body)

    real = httpx.AsyncClient
    monkeypatch.setattr("app.core.ops_dagster.httpx.AsyncClient",
                        lambda **kwargs: real(transport=httpx.MockTransport(answer), **kwargs))
    dagster = OpsDagster(LOCATION, "http://127.0.0.1:1/graphql")
    assert await dagster.common("mutation OpsReloadLocation { x }", {}) == body
    assert timeouts[0]["read"] == 30 and timeouts[0]["connect"] == 5
    with pytest.raises(DagsterUnavailable, match="GRAPHQL_ERROR"):
        await dagster.execute(next(iter(DOCUMENTS)), {})


@pytest.mark.asyncio
async def test_a_run_waiting_for_external_work_blocks_a_second_launch(monkeypatch: pytest.MonkeyPatch) -> None:
    from dagster_graphql.schema.pipelines.status import GrapheneRunStatus

    from app.core.ops_actions import ForestActions
    from app.core.ops_dagster import UNFINISHED

    fake = FakeDagster()

    async def execute(client, operation, variables):
        wanted = variables.get("filter", {}).get("statuses")
        if operation == "KtOpsForestRuns" and wanted:
            assert set(wanted) == UNFINISHED
            return {"runsOrError": {"__typename": "Runs", "results": [fake.run(fake.run_id, status="SUSPENDED")]}}
        return await fake.send(client, operation, variables)

    monkeypatch.setattr(OpsDagster, "execute", execute)
    actions = ForestActions(None, OpsDagster(LOCATION, "http://127.0.0.1:1/graphql"), key=b"k" * 32)
    decision = await actions.launch("recreation_forest_collection_job", "operator", str(uuid4()), None)
    assert (decision.result, decision.reason_code) == ("blocked", "JOB_ALREADY_ACTIVE") and not fake.submissions
    # 조회 조건에 넣는 상태를 고정한 Dagster가 모두 알아야 한다. 모르는 것이 하나라도 있으면 조회가 거절된다.
    assert {status.name for status in GrapheneRunStatus._meta.enum} >= UNFINISHED


@pytest.mark.asyncio
@pytest.mark.parametrize("version, supported", [
    ("1.13.24", False), ("1.13.34", False), ("1.13.35", True), ("1.14.0", True),
])
async def test_suspended_filter_follows_host_without_mutating_request(monkeypatch, version, supported):
    from app.core.ops_dagster import UNFINISHED

    fake = FakeDagster()
    dagster = OpsDagster(LOCATION, "http://127.0.0.1:1/graphql")
    requested = sorted(UNFINISHED)
    queries = []

    async def execute(operation, variables):
        if operation == "KtOpsForestHostVersion":
            return {"version": version}
        queries.append(variables)
        return await fake.send(dagster, operation, variables)

    monkeypatch.setattr(dagster, "execute", execute)
    await dagster.runs(limit=2, pipelineName="job", statuses=requested)
    assert requested == sorted(UNFINISHED)
    expected = UNFINISHED if supported else UNFINISHED - {"SUSPENDED"}
    assert queries == [{"filter": dagster.run_filter(pipelineName="job", statuses=sorted(expected)),
                        "cursor": None, "limit": 2}]
    assert await dagster.run_page(page_size=2, cursor=None, statuses=["SUSPENDED"]) == ([], None)
    if supported:
        assert queries[1]["filter"]["statuses"] == ["SUSPENDED"]
    else:
        assert len(queries) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("version", [None, "1.13", "1.13.35rc1", 11335])
async def test_unknown_host_does_not_clear_duplicate_launch_guard(monkeypatch, version):
    from app.core.ops_dagster import UNFINISHED

    dagster = OpsDagster(LOCATION, "http://127.0.0.1:1/graphql")
    execute = AsyncMock(return_value={"version": version})
    monkeypatch.setattr(dagster, "execute", execute)
    with pytest.raises(DagsterUnavailable, match="HOST_VERSION_UNAVAILABLE"):
        await dagster.runs(limit=2, pipelineName="job", statuses=sorted(UNFINISHED))
    execute.assert_awaited_once_with("KtOpsForestHostVersion", {})
