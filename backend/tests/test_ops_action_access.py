# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Forest 동작의 현재 권한을 REST와 화면 안내에서 함께 검증한다."""

from dataclasses import replace
from datetime import UTC, datetime
from unittest.mock import AsyncMock, MagicMock, Mock, call
from uuid import uuid4

import pytest
from fastapi import FastAPI, Request
from httpx import ASGITransport, AsyncClient
from kortravelcommon.ops.action_store import ACTION_VISIBLE_SQL, ActionBegin, ActionRecord
from kortravelcommon.ops.cursor import CursorCodec
from kortravelcommon.ops.live import Principal
from kortravelcommon.ops.models import OpsActionRequest

from app.core import ops_actions, ops_console, ops_live, ops_rest
from app.core.config import Settings
from app.core.ops_reads import OpsReads

TOKEN = "t" * 40
ACTOR = "a" * 64  # 관리 화면 서버는 이름이 아니라 해시를 보낸다
BODY = {"action": "failure.ack", "target": {"kind": "signature", "id": "sig"}}


@pytest.fixture
async def api():
    settings = Settings(_env_file=None, database_url="sqlite+aiosqlite:///:memory:",
                        forest_admin_write_token=TOKEN, forest_ops_action_grants=None)
    runtime = ops_live.OpsRuntime(settings, fallback_engine=Mock())
    rest = ops_rest.OpsRest(runtime)
    rest.enabled = True
    rest.actions = AsyncMock()
    rest.reads = AsyncMock()
    rest.reads.snapshot.return_value = {}
    rest.reads.rows.return_value = []
    rest.dagster.catalog = AsyncMock(return_value={
        "jobs": [{"name": "recreation_forest_collection_job", "hasLaunchExecutionPermission": True},
                 {"name": "other", "hasLaunchExecutionPermission": True}],
        "schedules": [{"name": "daily", "scheduleState": {"status": "STOPPED", "hasStartPermission": True}}],
        "sensors": [{"name": "watch", "sensorState": {"status": "RUNNING"}}],
    })
    app = FastAPI()
    app.include_router(ops_live.build_ops_router(runtime, not_found_detail="missing",
                                                rest_capabilities=ops_rest.CAPABILITIES,
                                                actions=tuple(ops_actions.TIERS)))
    app.include_router(ops_rest.build_router(rest, runtime, not_found_detail="missing"))
    headers = {ops_live.SECRET_HEADER: TOKEN, ops_live.ACTOR_HEADER: ACTOR}
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test", headers=headers) as client:
        yield client, settings, ops_live.subject_for(settings, ACTOR), rest


def ledger(actor: str) -> ActionRecord:
    now = datetime.now(UTC)
    return ActionRecord(actor=actor, action_id=str(uuid4()), action="failure.ack", target_kind="signature",
                        target_id="sig", tier=0, reason=None, request_fingerprint="fp", request_id=None,
                        state="completed", result="accepted", http_status=200, effect=None, reason_code=None,
                        lease_until=None, created_at=now, updated_at=now, attempt=1, params={},
                        dry_run=False, recovered_request_id=None)


async def test_server_grants_filter_capabilities_catalog_and_switches(api, monkeypatch):
    client, settings, sub, rest = api
    assert (await client.get("/capabilities")).json()["data"]["actions"] == list(ops_actions.TIERS)
    assert not ops_live.action_access(settings, Principal(sub, ops_live.ADMIN_SCOPES)).actions
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:read"}))
    assert (await client.get("/capabilities")).json()["data"]["actions"] == []
    settings.forest_ops_action_grants = {sub: frozenset({"schedule.start", "job.launch", "location.reload"})}
    caps = (await client.get("/capabilities")).json()["data"]
    assert caps["actions"] == ["job.launch", "schedule.start"]
    jobs = (await client.get("/dagster/catalog")).json()["data"]["locations"][0]["jobs"]
    assert [row["allowed_actions"][0].get("disabled_reason") for row in jobs] == ["JOB_LAUNCH_UNAVAILABLE", None]
    switches = (await client.get("/dagster/schedules")).json()["data"]["items"]
    assert [[a["action"] for a in row["allowed_actions"]] for row in switches] == [["schedule.start"], []]
    settings.forest_ops_action_grants = {}
    assert (await client.get("/capabilities", headers={"x-forest-admin-actions": "job.launch"})).json()["data"]["actions"] == []
    jobs = (await client.get("/dagster/catalog")).json()["data"]["locations"][0]["jobs"]
    assert all(not row["allowed_actions"] for row in jobs)


async def test_capabilities_follow_current_scopes_registration_and_actor(api, monkeypatch):
    client, settings, sub, _ = api
    settings.forest_ops_action_grants = {sub: frozenset({"failure.ack"})}
    assert not ops_live.action_access(settings, Principal(sub, ops_live.ADMIN_SCOPES)).actions
    response = await client.get("/capabilities")
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["data"] == {
        "ops_contract": 1, "capabilities": list(ops_rest.CAPABILITIES), "topics": [], "actions": ["failure.ack"],
    }
    other = await client.get("/capabilities", headers={ops_live.ACTOR_HEADER: "other"})
    assert other.json()["data"]["actions"] == []
    for scope, allowed, denied in (("ops:logs", "logs", "resources"), ("ops:metrics", "resources", "logs")):
        monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:read", scope}))
        data = (await client.get("/capabilities")).json()["data"]
        assert data["capabilities"] == [k for k in ops_rest.CAPABILITIES if k != denied]
        assert allowed in data["capabilities"] and data["actions"] == ["failure.ack"]
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:logs", "ops:metrics"}))
    assert (await client.get("/capabilities")).json()["data"] == {
        "ops_contract": 1, "capabilities": [], "topics": [], "actions": [],
    }


@pytest.mark.parametrize(("sent", "name"), [
    ("admin", "admin"), ("%EA%B4%80%EB%A6%AC%EC%9E%90", "관리자"), ("%EA%B4%80" * 200, "관" * 200),
    (None, None), ("", None), ("%0A", None), ("admin%00", None), ("a" * 201, None), ("%61" * 601, None),
])
def test_only_a_short_printable_display_name_is_taken(sent, name):
    headers = [] if sent is None else [(ops_live.ACTOR_NAME_HEADER.encode(), sent.encode())]
    assert ops_live.actor_name_from(Request({"type": "http", "headers": headers})) == name


async def test_the_display_name_never_grants_anything(api):
    client, settings, sub, _ = api
    settings.forest_ops_action_grants = {sub: frozenset({"failure.ack"})}
    named = {ops_live.ACTOR_NAME_HEADER: ACTOR, ops_live.ACTOR_HEADER: "b" * 64}
    assert (await client.get("/capabilities", headers=named)).json()["data"]["actions"] == []
    named = {ops_live.ACTOR_NAME_HEADER: "other"}
    assert (await client.get("/capabilities", headers=named)).json()["data"]["actions"] == ["failure.ack"]


async def test_foreign_run_rejected_before_related_reads(api, monkeypatch):
    client, _, _, rest = api
    run_id = str(uuid4())
    path = f"/dagster/runs/{run_id}"
    rest.reads.decode = Mock(return_value=None)
    rest.dagster.execute = AsyncMock(return_value={"runOrError": {
        "__typename": "Run", "runId": run_id, "repositoryOrigin": {**rest.dagster.selector, "repositoryName": "other"},
        "tags": rest.dagster.run_filter()["tags"],
    }})
    for url in (path, path + "/stall", path + "/events", f"/logs?source=run&run_id={run_id}"):
        assert (await client.get(url)).status_code == 404
    assert rest.dagster.execute.await_args_list == [call("KtOpsForestRunDetail", {"runId": run_id})] * 4
    rest.reads.rows.assert_not_awaited()
    rest.dagster.execute.reset_mock()
    monkeypatch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:read"}))
    assert (await client.get(path + "/events")).status_code == 403
    rest.dagster.execute.assert_not_called()


@pytest.mark.parametrize("remaining", [frozenset(), frozenset({"failure.mute"})])
async def test_revocation_blocks_replay_lookup_and_recovery_before_lease_expiry(api, remaining):
    client, settings, sub, rest = api
    record = ledger(sub)
    url = "/actions/" + record.action_id
    headers = {"Idempotency-Key": record.action_id}
    rest.actions.begin.return_value = ActionBegin("replay", record)
    rest.actions.store.get.return_value = record
    assert (await client.post("/actions", headers=headers, json=BODY)).status_code == 200
    assert (await client.get(url)).status_code == 200
    settings.forest_ops_action_grants = {sub: remaining}
    rest.actions.reset_mock()
    rest.actions.store.get.return_value = replace(record, result="unknown")
    assert (await client.post("/actions", headers=headers, json=BODY)).status_code == 403
    assert (await client.get(url)).status_code == 404
    assert (await client.post(url + "/recover", json={})).status_code == 404
    expected = call.store.get(sub, record.action_id, allowed_actions=remaining)
    assert rest.actions.mock_calls == ([expected, expected] if remaining else [])
    # 관리자가 남의 동작을 찾는 조회도 남은 권한 안에서만 한다.
    assert [c.args[1]["names"] for c in rest.reads.rows.await_args_list] == ([list(remaining)] if remaining else [])


async def test_foreign_record_and_revocation_during_observation(api):
    client, settings, sub, rest = api
    record = replace(ledger(sub), result="unknown")
    url = "/actions/" + record.action_id
    rest.actions.store.get.return_value = replace(record, actor="other")
    assert (await client.get(url)).status_code == 404
    rest.actions.observed.assert_not_awaited()
    rest.actions.store.get.return_value = record

    async def revoke(_record, _actor_name=None):
        settings.forest_ops_action_grants = {}
        return ops_actions.Decision("unchanged")

    rest.actions.observed.side_effect = revoke
    assert (await client.get(url)).status_code == 404
    settings.forest_ops_action_grants = None
    assert (await client.post(url + "/recover", json={})).status_code == 404
    rest.actions.store.resolve_unknown.assert_not_awaited()
    rest.actions.store.reopen_for_recover.assert_not_awaited()
    rest.actions.finalize.assert_not_awaited()


@pytest.mark.parametrize("result", ["accepted", "blocked", "unknown", None])
async def test_admin_reads_others_action_but_never_settles_it(api, result):
    """관리자는 남의 동작을 읽기만 한다. 결과가 미확정이어도 확인하거나 확정하지 않는다."""
    client, _, sub, rest = api
    action_id = str(uuid4())
    rest.actions.store.get.return_value = None
    rest.reads.rows.return_value = [{
        "action": "failure.ack", "target_kind": "signature", "target_id": "sig", "result": result,
        "effect": '{"actor_name": "다른 관리자"}', "reason_code": None, "actor_name": "다른 관리자",
    }]
    response = await client.get("/actions/" + action_id)
    assert response.status_code == 200
    data = response.json()["data"]
    assert (data["action_id"], data["result"], data["actor_name"], data["read_only"]) == (
        action_id, result or "unknown", "다른 관리자", True)
    assert data["effect"] is None  # 이름만 있으면 결과가 없는 것과 같다.
    assert data["reason_code"] == (None if result else "IDEMPOTENCY_IN_PROGRESS")
    params = rest.reads.rows.await_args.args[1]
    assert (params["action_id"], params["self"]) == (action_id, sub)
    # 결과를 되돌리는 요청의 권한은 그대로다.
    assert (await client.post(f"/actions/{action_id}/recover", json={})).status_code == 404
    rest.reads.rows.assert_awaited_once()
    rest.actions.observed.assert_not_awaited()
    rest.actions.store.resolve_unknown.assert_not_awaited()
    rest.actions.store.reopen_for_recover.assert_not_awaited()


async def test_operator_gets_404_for_others_action_without_reading_it(api):
    client, _, _, rest = api
    client.headers["X-Kor-Travel-Forest-Roles"] = "operator"
    rest.actions.store.get.return_value = None
    response = await client.get("/actions/" + str(uuid4()))
    assert (response.status_code, response.json()["code"]) == (404, "ACTION_NOT_FOUND")
    rest.reads.rows.assert_not_awaited()


async def test_same_number_from_two_accounts_is_not_guessed(api):
    client, _, _, rest = api
    rest.actions.store.get.return_value = None
    rest.reads.rows.return_value = [{}, {}]
    assert (await client.get("/actions/" + str(uuid4()))).status_code == 404


async def test_failure_unknown_never_resends_and_explicit_null_memo_is_preserved(api):
    client, settings, sub, rest = api
    record = replace(ledger(sub), result="unknown", params={"memo": None})
    settings.forest_ops_action_grants = {sub: frozenset({"failure.ack"})}
    rest.actions.store.get.return_value = record
    rest.actions.observed.return_value = None
    response = await client.post("/actions/" + record.action_id + "/recover", json={})
    assert response.status_code == 409
    assert response.json()["code"] == "RECOVERY_NEEDS_OPERATOR"
    rest.actions.store.reopen_for_recover.assert_not_awaited()
    body = OpsActionRequest(**BODY, params=record.params)
    assert ops_actions.validate(body, record.action_id) == body


def test_common_validation_and_forest_disablement():
    actor = ops_live.AdminPrincipal("sub", frozenset({"ops:read"}))
    grants = {"failure.mute", "failure.unmute", "run.force_terminate"}
    settings = Settings(_env_file=None, forest_ops_action_grants={"sub": grants})
    access = ops_live.action_access(settings, actor)
    actions = ops_actions.failure_actions(access, "resolved")
    assert [(a.action, a.disabled_reason) for a in actions] == [
        ("failure.mute", "SIGNATURE_RESOLVED"), ("failure.unmute", None),
    ]
    assert all(not a.disabled_reason for a in ops_actions.failure_actions(access, "acked"))
    run = str(uuid4())
    [force] = ops_actions.run_actions(access, {"status": "STARTED"}, run)
    assert (force.disabled_reason, force.confirm_phrase) == ("RUN_NOT_CANCELING", run[:8])
    for name, target, params in [("failure.mute", BODY["target"], {"hours": True}),
                                 ("schedule.start", {"kind": "schedule", "id": "daily"}, {"bad": 1})]:
        with pytest.raises(ops_actions.OpsError, match="BAD_PARAMS"):
            ops_actions.validate(OpsActionRequest(action=name, target=target, params=params,
                                                  reason="운영 점검을 위해 실행"), str(uuid4()))


async def test_permitted_launch_requires_fresh_confirmation_before_reopening(api):
    client, settings, sub, rest = api
    record = replace(ledger(sub), action="job.launch", target_kind="job", target_id="recreation_forest_collection_job",
                     result="unknown", tier=2, request_id=str(uuid4()))
    settings.forest_ops_action_grants = {sub: frozenset({"job.launch"})}
    rest.actions.store.get.return_value = record
    rest.actions.observed.return_value = None
    rest.actions.store.reopen_for_recover.return_value = "new-token"
    rest.actions.finalize.return_value = replace(record, result="accepted", http_status=202)
    url = "/actions/" + record.action_id + "/recover"
    assert (await client.post(url, json={})).status_code == 422
    rest.actions.observed.assert_not_awaited()
    rest.actions.store.reopen_for_recover.assert_not_awaited()
    reason = "수집 범위를 확인했습니다"
    assert (await client.post(url, json={"reason": reason})).status_code == 202
    kwargs = rest.actions.finalize.await_args.kwargs
    assert kwargs["req"].reason == reason
    assert (kwargs["actor"], kwargs["token"], kwargs["request_id"]) == (sub, "new-token", record.request_id)


async def test_mismatch_hides_revoked_record_and_tier_drift_blocks_observation(api):
    client, settings, sub, rest = api
    record = replace(ledger(sub), result="unknown", tier=3)
    rest.actions.store.get.return_value = record
    assert (await client.get("/actions/" + record.action_id)).status_code == 409
    rest.actions.observed.assert_not_awaited()
    settings.forest_ops_action_grants = {sub: frozenset({"schedule.start"})}
    rest.actions.begin.return_value = ActionBegin("mismatch", record)
    response = await client.post("/actions", headers={"Idempotency-Key": record.action_id},
                                 json={"action": "schedule.start", "target": {"kind": "schedule", "id": "daily"}})
    assert response.status_code == 404
    rest.actions.finalize.assert_not_awaited()


@pytest.mark.parametrize("role", ["admin", "operator"])
async def test_overview_recent_history_follows_role_and_action_grants(api, role):
    """관리자는 모두의 동작을, 운영자는 자기 것만 본다."""
    client, settings, sub, rest = api
    client.headers["X-Kor-Travel-Forest-Roles"] = role
    settings.forest_ops_action_grants = {sub: frozenset({"failure.ack"})}
    rest.datasets = AsyncMock(return_value=ops_rest.OpsDatasets(items=[]))
    rest.dagster.runs = AsyncMock(return_value=([], 0))

    async def rows(sql, params=None):
        if "ops_action" in sql:
            assert ACTION_VISIBLE_SQL in sql and "action = ANY" in sql
            assert params == {"audit_actor": None if role == "admin" else sub, "names": ["failure.ack"]}
            return [{"action_id": str(uuid4()), "action": "failure.ack", "target_kind": "signature",
                     "target_id": "sig", "result": "accepted", "actor": sub, "at": datetime.now(UTC)}]
        return [{"n": 0}]

    rest.reads.rows.side_effect = rows
    data = (await client.get("/overview")).json()["data"]
    assert [row["action"] for row in data["recent_actions"]] == ["failure.ack"]
    assert data["recent_actions_scope"] == ("all" if role == "admin" else "own")
    settings.forest_ops_action_grants = {}
    data = (await client.get("/overview")).json()["data"]
    assert "recent_actions" not in data["provided"] and not data["recent_actions"]


@pytest.mark.parametrize(("verb", "params", "valid"), [
    ("ack", {}, True), ("ack", {"memo": None}, True), ("ack", {"memo": "가" * 500}, True),
    ("ack", {"memo": "가" * 501}, False), ("ack", {"memo": None, "extra": True}, False),
    ("mute", {}, True), ("mute", {"hours": 1}, True), ("mute", {"hours": 168}, True),
    ("mute", {"hours": 0}, False), ("mute", {"hours": 169}, False), ("mute", {"hours": True}, False),
    ("unmute", {}, True), ("unmute", {"memo": None}, False),
])
def test_failure_alias_preserves_forest_params(verb, params, valid):
    req = OpsActionRequest(action=f"failure.{verb}", target=BODY["target"], params=params, reason="운영 점검을 위해 실행")
    before = req.model_dump()
    if valid:
        assert ops_actions.validate(req, str(uuid4())).model_dump() == before
    else:
        with pytest.raises(ops_actions.OpsError, match="BAD_PARAMS"):
            ops_actions.validate(req, str(uuid4()))
    assert req.model_dump() == before


def test_failure_target_and_confirmation_precede_alias_validation():
    for kind, code in (("failure_signature", "BAD_ACTION_TARGET"), ("signature", "REASON_REQUIRED")):
        req = OpsActionRequest(action="failure.mute", target={"kind": kind, "id": "sig"}, params={"hours": -1})
        with pytest.raises(ops_actions.OpsError, match=code):
            ops_actions.validate(req, str(uuid4()))


async def test_failure_alias_keeps_distinct_original_digests_and_scrubs_ledger(monkeypatch):
    engine = MagicMock()
    engine.begin.return_value.__aenter__.return_value.scalar = AsyncMock(side_effect=[True, None] * 4)
    actions = ops_actions.ForestActions(engine, Mock(), key=b"k" * 32)
    actions.store = AsyncMock()
    monkeypatch.setattr(ops_console, "_secret_values", ("canary-a", "canary-b"))
    action_id = str(uuid4())
    for params in ({}, {"memo": None}, {"memo": "canary-a"}, {"memo": "canary-b"}):
        req = ops_actions.validate(OpsActionRequest(**BODY, params=params), action_id)
        await actions.begin(ACTOR, action_id, req, None, "시험 관리자")
    bodies = [entry.kwargs["body"] for entry in actions.store.begin.await_args_list]
    # 결과를 적기 전에 끊겨도 누가 했는지 남게 시작할 때 이름을 넘긴다.
    assert {entry.kwargs["actor_name"] for entry in actions.store.begin.await_args_list} == {"시험 관리자"}
    assert all(body["target"] == BODY["target"] for body in bodies)
    assert [body["params"] for body in bodies] == [{}, {"memo": None}, {"memo": "[REDACTED]"}, {"memo": "[REDACTED]"}]
    assert len({body["forest_digest"] for body in bodies}) == 4


@pytest.fixture
def event_page(api):
    client, _, _, rest = api
    reads = OpsReads(Mock(), CursorCodec({"a": b"k" * 32}, "a"))
    rest.reads.decode = reads.decode
    rest.reads.cursor = reads.cursor
    run_id = str(uuid4())
    run = {"__typename": "Run", "runId": run_id, "repositoryOrigin": rest.dagster.selector}
    page = {"__typename": "EventConnection", "hasMore": False, "events": []}

    def execute(name, variables):
        if name == "KtOpsForestRunDetail":
            assert variables == {"runId": run_id}
            return {"runOrError": run}
        assert name == "KtOpsForestRunEvents" and variables["filter"]["runIds"] == [run_id]
        return {"runsOrError": {"__typename": "Runs", "results": [{**run, "eventConnection": page}]}}

    rest.dagster.execute = AsyncMock(side_effect=execute)
    return client, rest.dagster, run_id, page


async def test_signed_event_cursor_advances_past_filtered_page_and_binds_query(event_page):
    client, dagster, run_id, page = event_page
    path = f"/dagster/runs/{run_id}/events"
    event = {"runId": run_id, "__typename": "ExecutionStepFailureEvent", "level": "WARNING", "stepKey": "step",
             "eventType": "STEP_FAILURE", "message": "a" * 2100, "timestamp": "1800000000000"}
    page.update(hasMore=True, cursor="position", events=[event, {**event, "level": "ERROR", "stepKey": "other"}])
    params = {"min_level": "INFO", "errors_only": True, "step_key": "step"}
    first = (await client.get(path, params=params)).json()
    assert first["data"]["items"] == []
    token = first["meta"]["page"]["next_cursor"]
    assert token and token != "position"
    params["cursor"] = token
    for change in ({"cursor": token + "x"}, {"min_level": "ERROR"}, {"step_key": "other"}, {"errors_only": False}):
        response = await client.get(path, params={**params, **change})
        assert response.status_code == 422 and response.json()["code"] == "CURSOR_TAMPERED"
    assert (await client.get(path.replace(run_id, str(uuid4())), params=params)).status_code == 422
    assert dagster.execute.await_count == 2
    assert (await client.get(path, params=params)).status_code == 503
    page.update(hasMore=False, events=[{**event, "level": level} for level in ("ERROR", "CRITICAL", "UNKNOWN")])
    final = (await client.get(path, params=params)).json()
    assert dagster.execute.await_args.args[1]["cursor"] == "position"
    assert final["meta"]["page"]["next_cursor"] is None
    assert final["data"]["error_counts"] == final["data"]["step_counts"] == {"step": 2}
    items = final["data"]["items"]
    assert [row["level"] for row in items] == ["ERROR", "CRITICAL"]
    assert all(row["event_kind"] == event["__typename"] and len(row["message"]) == 2048 for row in items)


async def test_event_pagination_rechecks_log_permission_and_run_owner(event_page, monkeypatch):
    client, dagster, run_id, page = event_page
    path = f"/dagster/runs/{run_id}/events"
    page.update(hasMore=True, cursor="next")
    token = (await client.get(path)).json()["meta"]["page"]["next_cursor"]
    assert token
    dagster.execute.reset_mock()
    with monkeypatch.context() as patch:
        patch.setattr(ops_live, "ADMIN_SCOPES", frozenset({"ops:read"}))
        assert (await client.get(path, params={"cursor": token})).status_code == 403
        dagster.execute.assert_not_awaited()
    dagster.execute.side_effect = None
    dagster.execute.return_value = {"runOrError": {
        "__typename": "Run", "runId": run_id, "repositoryOrigin": {**dagster.selector, "repositoryName": "other"},
    }}
    assert (await client.get(path, params={"cursor": token})).status_code == 404
    dagster.execute.assert_awaited_once_with("KtOpsForestRunDetail", {"runId": run_id})


async def test_event_filters_preserve_diagnostics_empty_steps_and_log_ordinals(event_page):
    client, _, run_id, page = event_page
    event = {"runId": run_id, "__typename": "LogMessageEvent", "timestamp": "1800000000000", "message": "ok",
             "metadataEntries": [{"label": "retired", "intValue": 5}]}
    page["events"] = [{**event, "level": level} for level in ("INFO", "ERROR", "CRITICAL")]
    path = f"/dagster/runs/{run_id}/events"
    data = (await client.get(path, params={"min_level": "CRITICAL", "errors_only": True})).json()["data"]
    assert data["step_counts"] == data["error_counts"] == {"-": 1}
    assert data["items"][0]["level"] == "CRITICAL" and data["items"][0]["diagnostics"] == event["metadataEntries"]
    logs = f"/logs?source=run&run_id={run_id}"
    ids = [row["log_id"] for row in (await client.get(logs)).json()["data"]["items"]]
    assert len(set(ids)) == 3
    assert [row["log_id"] for row in (await client.get(logs + "&min_level=ERROR")).json()["data"]["items"]] == ids[1:]


async def test_malformed_event_page_never_becomes_empty_success(event_page):
    client, _, run_id, page = event_page
    path = f"/dagster/runs/{run_id}/events"
    for update in (
        {}, {"hasMore": "false"}, {"hasMore": 1}, {"hasMore": True},
        *({"hasMore": True, "cursor": value} for value in ("", "  ", 5, None, "x" * 2000)),
        {"hasMore": False, "__typename": "PythonError"}, {"hasMore": False, "events": {}},
        {"hasMore": False, "events": [None]}, {"hasMore": False, "events": [{"message": "canary"}]},
    ):
        page.clear()
        page.update({"__typename": "EventConnection", "events": [], **update})
        response = await client.get(path)
        assert response.status_code == 503 and response.json()["code"] == "DAGSTER_UNAVAILABLE"
        assert response.headers["cache-control"] == "no-store" and "canary" not in response.text
