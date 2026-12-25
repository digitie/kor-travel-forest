# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Forest 운영 동작의 권한·확인·멱등 실행·복구."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from typing import Any

from kortravelcommon.dagster_ops import RunControlError
from kortravelcommon.ops.action_handler import ActionAccess, ActionDecision
from kortravelcommon.ops.action_store import ActionRecord, ActionStore, params_need_operator
from kortravelcommon.ops.actions import (
    DEFAULT_ACTION_TIERS,
    check_confirmation,
    dagster_submission_key,
    force_terminate_phrase,
    request_fingerprint,
    result_http_status,
    run_tags,
)
from kortravelcommon.ops.collection_console import COLLECTION_ACTIONS, CollectionConsole
from kortravelcommon.ops.dagster_actions import DAGSTER_TARGETS, validate_dagster_action
from kortravelcommon.ops.dagster_bridge import DagsterUnavailable
from kortravelcommon.ops.events import emit_event
from kortravelcommon.ops.failure_actions import FAILURE_TARGETS, validate_failure_alias
from kortravelcommon.ops.models import OpsActionRequest, OpsActionTarget, OpsAllowedAction
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.ops_console import LEDGER, scrub
from app.core.ops_dagster import (
    ACTIVE, LAUNCHABLE, UNFINISHED, SOURCE_RUN_TAG, SUBMISSION_TAG, TERMINAL, OpsDagster, instigator_state,
    instigator_status, reexecution_possible, tags_for, uuid_text, valid_name,
)

# 공용 동작이 추가되어도 Forest 실행기와 관리자 권한은 자동으로 늘어나지 않는다.
ADMIN_ACTIONS = (
    "job.launch", "run.cancel", "run.force_terminate", "run.reexecute",
    "schedule.start", "schedule.stop", "sensor.start", "sensor.stop",
    "failure.ack", "failure.mute", "failure.unmute", *COLLECTION_ACTIONS,
)
TIERS = {name: DEFAULT_ACTION_TIERS[name] for name in ADMIN_ACTIONS}
TARGETS = {
    "job.launch": "job",
    **{name: kind for name, kind in DAGSTER_TARGETS.items() if name in ADMIN_ACTIONS},
    **COLLECTION_ACTIONS,
    **{name: "signature" for name in FAILURE_TARGETS if name in ADMIN_ACTIONS},
}
INSTIGATION = {
    "schedule.start": ("KtOpsForestStartSchedule", "ScheduleStateResult"),
    "schedule.stop": ("KtOpsForestStopSchedule", "ScheduleStateResult"),
    "sensor.start": ("KtOpsForestStartSensor", "Sensor"),
    "sensor.stop": ("KtOpsForestStopSensor", "StopSensorMutationResult"),
}
WRITE_REJECTIONS = {"UnauthorizedError", "ConflictingExecutionParamsError", "InvalidSubsetError",
                    "RunConfigValidationInvalid", "PipelineNotFoundError", "PartitionKeysNotFoundError",
                    "ScheduleNotFoundError", "SensorNotFoundError", "RunNotFoundError", "TerminateRunFailure"}
ACTION_TIMEOUT = 40


class OpsError(Exception):
    def __init__(self, status: int, code: str, *, action_id: str | None = None,
                 result: str | None = None, headers: dict[str, str] | None = None) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.action_id = action_id
        self.result = result
        self.headers = headers or {}


@dataclass(frozen=True)
class Decision:
    result: str
    reason_code: str | None = None
    effect: dict[str, Any] | None = None
    asynchronous: bool = False


def run_actions(access: ActionAccess, node: dict[str, Any], run_id: str) -> list[OpsAllowedAction]:
    # Forest는 실행할 수 없는 동작도 비활성 사유와 함께 보여 준다.
    items = []
    for name in access.visible(("run.cancel", "run.force_terminate", "run.reexecute")):
        for item in access.allowed(name, run_disabled(name, node)):
            if name == "run.force_terminate":
                item = item.model_copy(update={"confirm_phrase": force_terminate_phrase(run_id)})
            items.append(item)
    return items


def failure_actions(access: ActionAccess, state: str) -> list[OpsAllowedAction]:
    # 확인과 음소거는 별도 열이다. 해결된 서명도 음소거 해제는 허용한다.
    return [
        item for name in FAILURE_TARGETS
        for item in access.allowed(
            name, "SIGNATURE_RESOLVED" if state == "resolved" and name != "failure.unmute" else None,
        )
    ]


def run_disabled(action: str, node: dict[str, Any]) -> str | None:
    status = node.get("status")
    if action == "run.reexecute":
        return None if reexecution_possible(node) else "REEXECUTION_UNAVAILABLE"
    if action == "run.force_terminate" and status != "CANCELING":
        return "RUN_NOT_CANCELING"
    if action == "run.cancel" and status not in UNFINISHED - {"CANCELING"}:
        return "RUN_NOT_ACTIVE"
    # Dagster canTerminate is false for CANCELING; the separate immediate policy can still terminate it.
    if node.get("hasTerminatePermission") is not True or (action == "run.cancel" and node.get("canTerminate") is not True):
        return "TERMINATION_UNAVAILABLE"
    return None


def instigator_disabled(action: str, item: dict[str, Any]) -> str | None:
    kind, verb = action.split(".")
    status = instigator_status(kind, item)
    if status == ("RUNNING" if verb == "start" else "STOPPED"):
        return "ALREADY_IN_STATE"
    state = instigator_state(kind, item)
    if status == "UNKNOWN" or state.get("hasStartPermission" if verb == "start" else "hasStopPermission") is not True:
        return "INSTIGATION_UNAVAILABLE"
    if verb == "stop" and not state.get("id"):
        return "INSTIGATION_UNAVAILABLE"
    return None


def validate(request: OpsActionRequest, action_id: str) -> OpsActionRequest:
    def reject(code: str) -> None:
        raise OpsError(422, code, result="rejected", action_id=action_id)

    if TARGETS.get(request.action) != request.target.kind:
        reject("BAD_ACTION_TARGET")
    target = request.target.id
    if request.target.kind == "run":
        target = uuid_text(target)
        if not target:
            reject("BAD_TARGET")
    elif request.target.kind in {"job", "schedule", "sensor"} and not valid_name(target):
        reject("BAD_TARGET")
    elif not target or len(target) > 200 or not target.isprintable():
        reject("BAD_TARGET")
    if request.reason is not None and (len(request.reason) > 500 or not request.reason.isprintable()):
        reject("BAD_REASON")
    confirmation = check_confirmation(TIERS[request.action], reason=request.reason, confirm_text=request.confirm_text,
                                      confirm_phrase=force_terminate_phrase(target), dry_run=request.dry_run)
    if confirmation:
        reject(confirmation)
    normalized = request.model_copy(update={"target": OpsActionTarget(kind=request.target.kind, id=target)})
    if request.action in FAILURE_TARGETS:
        if error := validate_failure_alias(normalized, expected_kind="signature"):
            reject(error)
    elif request.action in DAGSTER_TARGETS:
        if error := validate_dagster_action(normalized):
            reject(error)
    elif request.params and request.action not in COLLECTION_ACTIONS:  # 수집 주기는 수집 화면이 따로 검사한다.
        reject("BAD_PARAMS")
    return normalized


def named(decision: Decision, actor_name: str | None) -> Decision:
    """누가 했는지 화면에 보일 계정 이름을 결과에 붙인다. `actor`는 이름을 알 수 없는 값이다."""
    return replace(decision, effect={**(decision.effect or {}), "actor_name": actor_name}) if actor_name else decision


def collection_decision(found: ActionDecision) -> Decision:
    if found.result == "rejected":
        raise OpsError(found.rejected_status, found.code or "ACTION_REJECTED", result="rejected")
    return Decision(found.result, found.code, found.effect, found.asynchronous)


class ForestActions:
    #: 수집 화면. 이 객체의 원장을 받아 만들므로 `OpsRest`가 나중에 넣는다.
    collections: CollectionConsole

    def __init__(self, engine: AsyncEngine, dagster: OpsDagster, *, key: bytes) -> None:
        self.engine = engine
        self.dagster = dagster
        self.store = ActionStore(engine, LEDGER, fingerprint_key=key)
        self.key = key
        self.begin_slot = asyncio.Lock()

    async def begin(self, actor: str, action_id: str, request: OpsActionRequest, request_id: str | None,
                    actor_name: str | None = None):
        body = request.model_dump(mode="json")
        # 설정 비밀 가림을 추가하되 서로 다른 원문은 같은 요청으로 취급하지 않는다.
        body["forest_digest"] = hmac.new(self.key, request_fingerprint(body).encode("ascii"),
                                            hashlib.sha256).hexdigest()
        if request.reason is not None:
            body["reason"] = scrub(request.reason)
        if isinstance(request.params.get("memo"), str):
            body["params"]["memo"] = scrub(request.params["memo"])
        # common의 (actor, action_id) 제약에 더해 다른 actor의 동일 UUID를 숨긴다.
        # pg advisory lock은 begin의 짧은 저장 구간에만 잡으며 외부 호출에는 걸치지 않는다.
        async with self.begin_slot, self.engine.begin() as conn:
            locked = await conn.scalar(text(
                "SELECT pg_try_advisory_xact_lock(hashtextextended('forest/ops/action/' || :id, 0))"),
                {"id": action_id})
            if not locked:
                raise OpsError(409, "IDEMPOTENCY_IN_PROGRESS", action_id=action_id, result="blocked")
            # ops-action: 같은 번호를 다른 계정이 썼는지만 본다. 내용은 돌려주지 않는다.
            foreign = await conn.scalar(text(
                "SELECT 1 FROM ops_console.ops_action WHERE action_id = CAST(:id AS uuid) AND actor <> :actor LIMIT 1"),
                {"id": action_id, "actor": actor})
            if foreign:
                raise OpsError(404, "ACTION_NOT_FOUND", result="rejected")
            return await self.store.begin(actor=actor, action_id=action_id, body=body, tier=TIERS[request.action],
                                          request_id=request_id, actor_name=actor_name)

    async def dispatch(self, req: OpsActionRequest, actor: str, action_id: str, request_id: str | None,
                       actor_name: str | None = None) -> Decision:
        if req.action.startswith("failure."):
            return await self.failure(req, actor_name or actor)
        if req.action in COLLECTION_ACTIONS:
            # 권한은 라우터가 이미 확인했다. 여기서는 누가 바꿨는지만 넘긴다.
            caller = ActionAccess(actor, frozenset(), frozenset(), actor_name=actor_name, all_actors=False)
            return collection_decision(await self.collections.execute(caller, req))
        if req.action in INSTIGATION:
            return await self.instigation(req)
        if req.action == "job.launch":
            return await self.launch(req.target.id, actor, action_id, request_id)
        run_id = req.target.id
        run = await self.dagster.run(run_id)
        if run is None:
            raise OpsError(404, "RUN_NOT_FOUND", result="rejected")
        if req.action == "run.reexecute":
            if prior := await self.replacement(run_id):
                if prior["status"] != "NOT_STARTED":
                    return self.run_decision(prior, "unchanged")
            if disabled := run_disabled(req.action, run):
                return Decision("blocked", disabled)
            try:
                new_id = await self.dagster.reexecute(run_id, run_tags(
                    action_id=action_id, actor=actor, request_id=request_id))
            except RunControlError as exc:
                if exc.code == "run_not_found":
                    raise OpsError(404, "RUN_NOT_FOUND", result="rejected") from exc
                if prior := await self.replacement(run_id):
                    return self.run_decision(prior, "unchanged" if tags_for(prior).get("kortravel/action_id") != action_id
                                             else "accepted")
                return Decision("blocked", "REEXECUTION_UNAVAILABLE") if exc.code == "action_unavailable" else Decision(
                    "unknown", "DAGSTER_UNKNOWN")
            observed = await self.dagster.run(new_id)
            if observed and tags_for(observed).get(SOURCE_RUN_TAG) == run_id:
                return self.run_decision(observed, "accepted")
            return Decision("unknown", "DAGSTER_UNKNOWN")
        if run.get("status") in TERMINAL or (req.action == "run.cancel" and run.get("status") == "CANCELING"):
            return Decision("unchanged", effect={"run_id": run_id})
        if disabled := run_disabled(req.action, run):
            return Decision("blocked", disabled)
        operation = "KtOpsForestCancel" if req.action == "run.cancel" else "KtOpsForestForceTerminate"
        result = (await self.dagster.execute(operation, {"runId": run_id})).get("result") or {}
        if result.get("__typename") == "TerminateRunSuccess" and (result.get("run") or {}).get("runId") == run_id:
            return Decision("accepted", effect={"run_id": run_id}, asynchronous=True)
        return self.mutation_failure(result)

    @staticmethod
    def mutation_failure(result: dict[str, Any]) -> Decision:
        return (Decision("blocked", "DAGSTER_REJECTED") if result.get("__typename") in WRITE_REJECTIONS
                else Decision("unknown", "DAGSTER_UNKNOWN"))

    @staticmethod
    def run_decision(run: dict[str, Any], result: str) -> Decision:
        effect = {"run_id": run["runId"]}
        if run["status"] == "NOT_STARTED":
            return Decision("unknown", "DAGSTER_RESERVATION_PENDING", effect)
        return Decision(result, effect=effect, asynchronous=result == "accepted")

    async def replacement(self, run_id: str) -> dict[str, Any] | None:
        rows, _ = await self.dagster.runs(limit=2, tags=[{"key": SOURCE_RUN_TAG, "value": run_id}])
        matches = [r for r in rows if tags_for(r).get(SOURCE_RUN_TAG) == run_id]
        if len(matches) > 1:
            raise DagsterUnavailable("REEXECUTION_AMBIGUOUS")
        return matches[0] if matches else None

    async def launch_match(self, job: str, actor: str, action_id: str) -> dict[str, Any] | None:
        key = dagster_submission_key(self.dagster.location, actor, action_id)
        rows, _ = await self.dagster.runs(limit=2, pipelineName=job, tags=[{"key": SUBMISSION_TAG, "value": key}])
        matches = [r for r in rows if r.get("jobName") == job and all(
            tags_for(r).get(k) == v for k, v in {SUBMISSION_TAG: key,
                                                "kortravel/actor": actor, "kortravel/action_id": action_id}.items())]
        if len(matches) > 1:
            raise DagsterUnavailable("LAUNCH_AMBIGUOUS")
        return matches[0] if matches else None

    async def launch(self, job: str, actor: str, action_id: str, request_id: str | None) -> Decision:
        if job not in LAUNCHABLE:
            return Decision("blocked", "JOB_LAUNCH_UNAVAILABLE")
        prior = await self.launch_match(job, actor, action_id)
        if prior and prior["status"] != "NOT_STARTED":
            return self.run_decision(prior, "accepted")
        repo = await self.dagster.catalog()
        permitted = any(j.get("name") == job and j.get("hasLaunchExecutionPermission") is True
                        for j in repo.get("jobs", []))
        if not permitted:
            return self.run_decision(prior, "accepted") if prior else Decision("blocked", "JOB_LAUNCH_UNAVAILABLE")
        rows, _ = await self.dagster.runs(limit=2, pipelineName=job, statuses=sorted(ACTIVE))
        if any(r.get("jobName") == job and (prior is None or r["runId"] != prior["runId"]) for r in rows):
            return self.run_decision(prior, "accepted") if prior else Decision("blocked", "JOB_ALREADY_ACTIVE")
        key = dagster_submission_key(self.dagster.location, actor, action_id)
        tags = {"dagster/code_location": self.dagster.location, SUBMISSION_TAG: key,
                **run_tags(action_id=action_id, actor=actor, request_id=request_id)}
        result = (await self.dagster.execute("KtOpsForestLaunch", {
            "requestId": key,
            "params": {
                "selector": {**self.dagster.selector, "pipelineName": job},
                "runConfigData": {},
                "executionMetadata": {"tags": [{"key": k, "value": v} for k, v in tags.items()]},
            },
        })).get("result") or {}
        node = result.get("run") or {}
        if (result.get("__typename") == "IdempotentLaunchRunSuccess" and uuid_text(node.get("runId"))
                and node.get("jobName") == job and self.dagster.owns(node)):
            return self.run_decision(node, "accepted")
        return self.run_decision(prior, "accepted") if prior else self.mutation_failure(result)

    async def instigation(self, req: OpsActionRequest) -> Decision:
        kind, verb = req.action.split(".")
        item = await self.get_instigator(kind, req.target.id)
        if item is None:
            raise OpsError(404, "INSTIGATOR_NOT_FOUND", result="rejected")
        disabled = instigator_disabled(req.action, item)
        if disabled == "ALREADY_IN_STATE":
            return Decision("unchanged")
        if disabled:
            return Decision("blocked", disabled)
        operation, success = INSTIGATION[req.action]
        variables = ({"selector": {**self.dagster.selector, f"{kind}Name": req.target.id}} if verb == "start"
                     else {"id": instigator_state(kind, item)["id"]})
        result = (await self.dagster.execute(operation, variables)).get("result") or {}
        return Decision("accepted") if result.get("__typename") == success else self.mutation_failure(result)

    async def get_instigator(self, kind: str, target: str) -> dict[str, Any] | None:
        repo = await self.dagster.catalog()
        return next((row for row in repo.get(f"{kind}s", []) if row.get("name") == target), None)

    async def failure(self, req: OpsActionRequest, ack_by: str) -> Decision:
        signature = req.target.id
        verb = req.action.partition(".")[2]
        async with self.engine.begin() as conn:
            row = (await conn.execute(text(
                "SELECT state, mute_until FROM ops_console.ops_failure_signature WHERE signature = :s FOR UPDATE"),
                {"s": signature})).first()
            if row is None:
                raise OpsError(404, "SIGNATURE_NOT_FOUND", result="rejected")
            state, mute_until = row
            if state == "resolved" and verb != "unmute":
                return Decision("blocked", "SIGNATURE_RESOLVED")
            if verb == "ack":
                if state == "acked":
                    return Decision("unchanged")
                memo = req.params.get("memo")
                await conn.execute(text(
                    "UPDATE ops_console.ops_failure_signature SET state = 'acked', ack_by = :actor, "
                    "ack_at = now(), ack_memo = :memo WHERE signature = :s"),
                    {"actor": ack_by, "memo": scrub(memo)[:500] if memo else None, "s": signature})
                state = "acked"
            elif verb == "mute":
                if mute_until and mute_until > datetime.now(UTC):
                    return Decision("unchanged")
                await conn.execute(text(
                    "UPDATE ops_console.ops_failure_signature SET mute_until = :until WHERE signature = :s"),
                    {"until": datetime.now(UTC) + timedelta(hours=req.params.get("hours", 24)), "s": signature})
                state = "muted"
            else:
                if not mute_until or mute_until <= datetime.now(UTC):
                    return Decision("unchanged")
                await conn.execute(text("UPDATE ops_console.ops_failure_signature SET mute_until = NULL "
                                        "WHERE signature = :s"), {"s": signature})
            await emit_event(conn, LEDGER.schema, topic="failure.signature", key=signature,
                             kind=f"signature.{verb}", data={"signature": signature, "state": state})
        return Decision("accepted")

    async def observed(self, record: ActionRecord, actor_name: str | None = None) -> Decision | None:
        # 자기 요청만 다시 확인하므로 지금 이름이 그때 이름이다.
        found = await self._observe(record)
        return named(found, actor_name) if found else None

    async def _observe(self, record: ActionRecord) -> Decision | None:
        try:
            if record.action in COLLECTION_ACTIONS:
                found = await self.collections.observe(record)
                return collection_decision(found) if found else None
            if record.action == "job.launch":
                run = await self.launch_match(record.target_id, record.actor, record.action_id)
                return self.run_decision(run, "accepted") if run else None
            if record.action == "run.reexecute":
                run = await self.replacement(record.target_id)
                if not run:
                    return None
                same = tags_for(run).get("kortravel/action_id") == record.action_id
                return self.run_decision(run, "accepted" if same else "unchanged")
            if record.action in INSTIGATION:
                kind, verb = record.action.split(".")
                item = await self.get_instigator(kind, record.target_id)
                if item and instigator_status(kind, item) == ("RUNNING" if verb == "start" else "STOPPED"):
                    return Decision("unchanged")
            if record.action in {"run.cancel", "run.force_terminate"}:
                run = await self.dagster.run(record.target_id)
                if run and (run["status"] == "CANCELED" or
                            (run["status"] == "CANCELING" and record.action == "run.cancel")):
                    return Decision("unchanged", effect={"run_id": record.target_id})
        except DagsterUnavailable:
            pass
        return None

    async def finalize(self, *, actor: str, action_id: str, token: str, req: OpsActionRequest,
                       request_id: str | None, observed: Decision | None = None,
                       actor_name: str | None = None) -> ActionRecord:
        try:
            async with asyncio.timeout(ACTION_TIMEOUT):
                decision = observed or await self.dispatch(req, actor, action_id, request_id, actor_name)
        except OpsError as exc:
            await self.store.complete(actor=actor, action_id=action_id, token=token,
                                      result="rejected", http_status=exc.status)
            raise OpsError(exc.status, exc.code, result="rejected", action_id=action_id) from exc
        except (DagsterUnavailable, TimeoutError):
            decision = Decision("unknown", "DAGSTER_UNAVAILABLE")
        decision = named(decision, actor_name)
        try:
            return await self.store.complete(
                actor=actor, action_id=action_id, token=token, result=decision.result,
                http_status=result_http_status(decision.result, asynchronous=decision.asynchronous),
                effect=decision.effect, reason_code=decision.reason_code,
            )
        except LookupError:
            # 만료된 시도와 recover가 경합하면 그 시도의 답을 다시 저장하지 않는다.
            raise OpsError(409, "IDEMPOTENCY_IN_PROGRESS", result="blocked", action_id=action_id) from None


def can_resend(record: ActionRecord) -> bool:
    return record.action in {"job.launch", "run.reexecute"} and not params_need_operator(record)
