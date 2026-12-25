# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""공용 운영 콘솔 REST. 관리 BFF 인증을 공용 live 라우터와 공유한다."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import re
import time
from collections import Counter, defaultdict
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Header, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from kortravelcommon.ops.action_handler import ActionAccess, shown_effect
from kortravelcommon.ops.action_store import ACTION_VISIBLE_SQL, REPLAY_HEADERS, ActionRecord
from kortravelcommon.ops.actions import action_problem, parse_idempotency_key, result_http_status
from kortravelcommon.ops.collection_console import COLLECTION_ACTIONS
from kortravelcommon.ops.cursor import CursorCodec, query_fingerprint
from kortravelcommon.ops.dagster_bridge import DagsterUnavailable
from kortravelcommon.ops.dagster_events import EventCursorError, matches_event, next_event_cursor
from kortravelcommon.ops.live import Principal, can_read_audit
from kortravelcommon.ops.models import (
    OpsActionOutcome,
    OpsActionRequest,
    OpsActionTarget,
    OpsCallRecord,
    OpsEnvelope,
    OpsMeta,
    OpsPageMeta,
    OpsProblem,
    OpsResources,
    OpsSourceStatus,
    to_kst_iso,
)
from kortravelcommon.ops.read_router import OpsReaders, build_ops_read_router
from kortravelcommon.ops.request_id import current_request_id, is_valid_request_id
from kortravelcommon.ops.resource_router import can_read_resources
from kortravelcommon.sync_freshness import FreshnessInputs, freshness_state
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import ops_console, ops_live
from app.core.ops_actions import (
    TARGETS, TIERS, Decision, OpsError, ForestActions, can_resend, failure_actions,
    instigator_disabled, run_actions, validate,
)
from app.core.ops_bridge import run_trigger
from app.core.ops_collections import build_collections
from app.core.ops_dagster import ACTIVE, LAUNCHABLE, UNFINISHED, OpsDagster, instigator_state, instigator_status, tags_for, uuid_text, valid_name
from app.core.ops_log_console import PERIODS, LogLevel, Source, stored_logs, stored_timeline
from app.core.ops_models import (
    ConsoleLogs,
    OpsAction, OpsDagsterDiagnostics, OpsCatalog, OpsCatalogJob, OpsCatalogLocation, OpsDataset, OpsDatasets,
    OpsFailureDetail, OpsFailureOccurrence, OpsFailureSignature, OpsFailures, OpsInbound, OpsInboundPage,
    OpsJobDetail, OpsJobStats, OpsLogLine, OpsLogRecord, OpsLogs, OpsOutboundPage, OpsOverview,
    OpsReceipt, OpsRunDetail, OpsRunEvents, OpsRunItem, OpsRuns, OpsSchedule, OpsSchedules,
    OpsStall, OpsStep, OpsTargetCalls, OpsTimeline,
)
from app.core.ops_reads import AUDIT, CALL_TARGET, CALLS, FAILURES, INBOUND, LEVELS, REQUESTS, SYSTEM, OpsReads
from app.core.ops_resources import ResourceReader
from app.core.ops_console import operation_for, raw_responses_for_call, scrub
from app.core.ops_collection_diagnostics import event_diagnostics
from app.services.source_features import DATASETS

CAPABILITIES = ("overview", "dagster", "failures", "datasets", "resources", "calls", "logs")
# 결과를 적지 못하고 처리할 시간이 지난 동작은 처리 중이 아니라 결과를 모르는 것이다.
SHOWN_RESULT_SQL = "coalesce(result, CASE WHEN lease_until < now() THEN 'unknown' END) AS result"
RunStatuses = Literal["QUEUED", "NOT_STARTED", "STARTING", "STARTED", "CANCELING", "SUCCESS", "FAILURE", "CANCELED", "MANAGED"]
PageSize = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(max_length=4096)]
RequestFilter = Annotated[str | None, Query(max_length=80)]
PROBLEM = {"content": {"application/problem+json": {}}, "model": OpsProblem}
READ_ERRORS = {403: PROBLEM, 404: PROBLEM, 422: PROBLEM, 503: PROBLEM}
ACTION_ERRORS = {409: PROBLEM, **READ_ERRORS}
STALE_SECONDS = 600
_RUN_COLUMNS = "run_id, job_key, status, started_at, ended_at, duration_ms, trigger_kind, trigger_name"


class RecoveryInput(BaseModel):
    reason: str | None = Field(None, max_length=500)
    confirm_text: str | None = Field(None, max_length=200)


class ActionState(OpsActionOutcome):
    observed: OpsActionOutcome | None = None
    actor_name: str | None = Field(None, description="남의 동작일 때 그 동작을 한 계정")
    read_only: bool = Field(False, description="남의 동작이라 읽기만 할 수 있는지")


class OpsCallsPage(BaseModel):
    items: list[OpsCallRecord]


class OpsCallDetail(OpsCallRecord):
    raw_responses: list[OpsReceipt] = Field(default_factory=list)


def _call_record(row: dict[str, Any]) -> dict[str, Any]:
    operation = row.get("operation")
    if operation:
        is_path = operation.startswith("/") and not operation.startswith("//") and "\\" not in operation
        row["operation"] = operation_for(operation) if is_path else None
    if not is_valid_request_id(row.get("request_id")):
        row["request_id"] = None
    return row


def _check_query(request: Request, allowed: set[str]) -> None:
    params = request.query_params
    if params.keys() - allowed or len(params.multi_items()) != len(params):
        raise OpsError(422, "BAD_FILTER")


class OpsRoute(APIRoute):
    def get_route_handler(self):
        original = super().get_route_handler()

        async def handle(request: Request):
            request.state.ops_started = time.monotonic()
            try:
                result = await original(request)
            except OpsError as exc:
                result = problem(request, exc)
            except DagsterUnavailable:
                result = problem(request, OpsError(503, "DAGSTER_UNAVAILABLE"))
            except RequestValidationError:
                # 검증 오류에 브라우저가 제출한 token·reason·memo 원문을 넣지 않는다.
                result = problem(request, OpsError(422, "INVALID_REQUEST",
                                                   result="rejected" if request.method == "POST" else None))
            result.headers["Cache-Control"] = "no-store"
            return result

        return handle


def problem(request: Request, error: OpsError) -> JSONResponse:
    title = HTTPStatus(error.status).phrase
    request.state.ops_error_code = error.code
    common = {"type": "about:blank", "title": title, "status": error.status, "code": error.code,
              "request_id": request_id(), "errors": []}
    body = common if error.result is None else action_problem(
        result=error.result, code=error.code, status=error.status, title=title,
        request_id=request_id(), action_id=error.action_id,
    )
    return JSONResponse(body, status_code=error.status, headers=error.headers, media_type="application/problem+json")


def request_id() -> str:
    return current_request_id() or "-"


def envelope(request: Request, data: Any, *, snapshot: dict[str, str] | None = None,
             page: OpsPageMeta | None = None, sources: list[OpsSourceStatus] | None = None,
             generated_at: datetime | None = None) -> dict[str, Any]:
    meta = OpsMeta(request_id=request_id(), duration_ms=int((time.monotonic() - request.state.ops_started) * 1000),
                   generated_at=generated_at or datetime.now(UTC), page=page, sources=sources, **(snapshot or {}))
    return {"data": data, "meta": meta}


def timestamp(value: Any, *, milliseconds: bool = False) -> datetime | None:
    if value is None:
        return None
    try:
        return datetime.fromtimestamp(float(value) / (1000 if milliseconds else 1), UTC)
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def iso(value: datetime | None) -> str | None:
    return to_kst_iso(value) if value is not None else None


def action_key(value: str | None, *, status: int = 422) -> str:
    try:
        return parse_idempotency_key(value)
    except ValueError as exc:
        raise OpsError(status, "IDEMPOTENCY_KEY_INVALID" if status == 422 else "ACTION_NOT_FOUND",
                       result="rejected") from exc


def action_outcome(record: ActionRecord, observed: Decision | None = None) -> OpsActionOutcome:
    return OpsActionOutcome(action_id=record.action_id, action=record.action,
                         target=OpsActionTarget(kind=record.target_kind, id=record.target_id),
                         result=observed.result if observed else record.result or "unknown",
                         effect=observed.effect if observed else shown_effect(record),
                         reason_code=observed.reason_code if observed else record.reason_code)


def action_response(request: Request, record: ActionRecord, *, replay: bool = False,
                    observed: Decision | None = None) -> JSONResponse:
    headers = REPLAY_HEADERS if replay else {}
    if record.result == "blocked":
        raise OpsError(409, record.reason_code or "ACTION_BLOCKED", action_id=record.action_id,
                       result="blocked", headers=headers)
    outcome = action_outcome(record)
    data = ActionState(**outcome.model_dump(), observed=action_outcome(record, observed) if observed else None)
    payload = envelope(request, data.model_dump(mode="json"))
    payload["meta"] = payload["meta"].model_dump(mode="json", exclude_none=True)
    return JSONResponse(payload, status_code=record.http_status or 202, headers=headers)


DatasetState = Literal["fresh", "due", "stale", "failing", "unknown"]
_DATASET_STATES: dict[str, DatasetState] = {
    "fresh": "fresh", "due": "due", "stale": "stale", "failing": "failing", "unknown": "unknown",
}


class OpsRest:
    def __init__(self, runtime: ops_live.OpsRuntime) -> None:
        self.enabled = ops_console.enabled_for(runtime.settings)
        self.app = runtime.settings.kt_ops_app
        db_url = str(runtime.settings.database_url)
        self.engine = runtime.engine if self.enabled else None
        self.resources = ResourceReader(self.engine, runtime.settings) if self.engine is not None else None
        self.dagster = OpsDagster(runtime.settings.ops_dagster_location, runtime.settings.ops_dagster_graphql_url)
        def key(purpose: str) -> bytes:
            return hmac.digest(db_url.encode(), f"kor-travel-forest/ops/{purpose}/v1".encode(), hashlib.sha256)
        self.reads = OpsReads(self.engine, CursorCodec({"k1": key("cursor")}, "k1")) if self.engine else None
        self.actions = ForestActions(self.engine, self.dagster, key=key("action-fingerprint")) if self.engine else None
        self.collections, applier = build_collections(
            runtime.settings, engine=lambda: self.engine, dagster=self.dagster, resources=self.resources,
            audit=self.actions.store if self.actions else None,
        )
        if self.actions is not None:
            self.actions.collections = self.collections
            runtime.reconcile_schedules = applier.reconcile

    async def aclose(self) -> None:
        await self.dagster.aclose()

    def job_key(self, name: str) -> str:
        return f"{self.dagster.location}:{name}"

    def job_name(self, key: str) -> str:
        loc, _, name = key.partition(":")
        if loc != self.dagster.location or not valid_name(name):
            raise OpsError(404, "JOB_NOT_FOUND")
        return name

    def run_item(self, row: dict[str, Any]) -> OpsRunItem:
        began, ended = timestamp(row.get("startTime")), timestamp(row.get("endTime"))
        tags = tags_for(row)
        kind, name = run_trigger(tags)
        duration = tags.get("dagster/max_runtime", "")
        return OpsRunItem(run_id=row["runId"], job_key=self.job_key(row["jobName"]), status=row["status"],
                          started_at=began, ended_at=ended,
                          duration_ms=max(0, int((ended - began).total_seconds() * 1000)) if began and ended else None,
                          trigger_kind=kind, trigger_name=scrub(name)[:200] if name else None,
                          max_runtime_ms=int(duration) * 1000 if re.fullmatch(r"[0-9]{1,7}", duration) and int(duration) else None,
                          field_completeness="degraded" if tags.get("kortravel/field-completeness") == "degraded" else None)

    async def catalog(self, access: ActionAccess, *, name: str | None = None) -> OpsCatalogLocation:
        repo = await self.dagster.catalog()
        jobs = {row["name"]: row for row in repo.get("jobs", []) if valid_name(row["name"])}
        if name is not None and name not in jobs:
            raise OpsError(404, "JOB_NOT_FOUND")
        names = sorted(jobs) if name is None else [name]
        keys = [self.job_key(name) for name in names]
        recent = defaultdict(list)
        for row in await self.reads.rows(
            f"SELECT {_RUN_COLUMNS} FROM (SELECT *, row_number() OVER "
            "(PARTITION BY job_key ORDER BY ended_at DESC NULLS LAST, run_id DESC) AS n "
            "FROM ops_console.ops_run_summary WHERE job_key = ANY(CAST(:keys AS text[]))) ranked "
            "WHERE n <= 20 ORDER BY job_key, n", {"keys": keys},
        ):
            recent[row["job_key"]].append(OpsRunItem(**row))
        stats = {row.pop("job_key"): OpsJobStats(**row) for row in await self.reads.rows(
            "SELECT job_key, count(*) AS runs, avg((status = 'SUCCESS')::int)::float AS success_rate, "
            "avg(duration_ms)::bigint AS avg_ms, "
            "percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)::bigint AS p95_ms "
            "FROM ops_console.ops_run_summary WHERE job_key = ANY(CAST(:keys AS text[])) "
            "AND ended_at > now() - interval '7 days' GROUP BY job_key", {"keys": keys},
        )}
        signatures = {row["job_key"]: row["n"] for row in await self.reads.rows(
            "SELECT key AS job_key, count(*) AS n FROM ops_console.ops_failure_signature "
            "CROSS JOIN LATERAL unnest(job_keys) AS jobs(key) "
            "WHERE state = 'open' AND key = ANY(CAST(:keys AS text[])) GROUP BY key", {"keys": keys},
        )}
        schedules = self.schedules(repo, access)
        items = []
        for name, key in zip(names, keys, strict=True):
            own = [item for item in schedules if item.job_key == key and item.kind == "schedule"]
            next_ticks = [item.next_tick_at for item in own if item.next_tick_at]
            items.append(OpsCatalogJob(
                job_key=key, name=name, last_runs=recent[key], stats_7d=stats.get(key, OpsJobStats(runs=0)),
                next_run_at=min(next_ticks) if next_ticks else None, schedule_names=[item.name for item in own],
                open_signatures=signatures.get(key, 0),
                allowed_actions=access.allowed("job.launch", None if name in LAUNCHABLE
                                         and jobs[name].get("hasLaunchExecutionPermission") is True
                                         else "JOB_LAUNCH_UNAVAILABLE"),
            ))
        return OpsCatalogLocation(name=self.dagster.location, load_status="LOADED", jobs=items,
                                  schedule_count=len(repo.get("schedules", [])), sensor_count=len(repo.get("sensors", [])),
                                  asset_count=len(repo.get("assetNodes", [])))

    def schedules(self, repo: dict[str, Any], access: ActionAccess) -> list[OpsSchedule]:
        result = []
        for kind in ("schedule", "sensor"):
            for item in repo.get(f"{kind}s", []):
                status = instigator_status(kind, item)
                upstream = instigator_state(kind, item)
                if kind == "schedule":
                    future = (item.get("futureTicks") or {}).get("results") or [{}]
                    next_at = timestamp(future[0].get("timestamp"))
                    job = item.get("pipelineName")
                else:
                    next_at = timestamp((upstream.get("nextTick") or {}).get("timestamp"))
                    job = (item.get("targets") or [{}])[0].get("pipelineName")
                tick = (upstream.get("ticks") or [{}])[0]
                base = item.get("defaultStatus")
                verbs = [f"{kind}.start", f"{kind}.stop"]
                result.append(OpsSchedule(
                    name=item["name"], kind=kind, job_key=self.job_key(job) if job else None, status=status,
                    code_location=self.dagster.location, repository=repo.get("name"),
                    default_status=base, cron=item.get("cronSchedule"), timezone=item.get("executionTimezone"),
                    flags={"override": bool(base and status != "UNKNOWN" and status != base),
                           "overdue": bool(status == "RUNNING" and next_at and
                                           (datetime.now(UTC) - next_at).total_seconds() > STALE_SECONDS)},
                    last_tick={"status": tick.get("status"), "at": iso(timestamp(tick.get("timestamp"))),
                               "run_id": (tick.get("runIds") or [None])[0]} if tick else None,
                    next_tick_at=next_at if status == "RUNNING" else None,
                    allowed_actions=[
                        entry for action in verbs
                        for entry in access.allowed(action, instigator_disabled(action, item))
                    ],
                ))
        return result

    async def failures(self, rows: list[dict[str, Any]], access: ActionAccess, *, logs: bool) -> list[OpsFailureSignature]:
        if not rows:
            return []
        keys = [row["signature"] for row in rows]
        counts, deliveries = await asyncio.gather(
            self.reads.rows("SELECT signature, count(*) AS n FROM ops_console.ops_failure_occurrence "
                            "WHERE signature = ANY(CAST(:keys AS text[])) AND at > now() - interval '24 hours' GROUP BY signature",
                            {"keys": keys}),
            self.reads.rows("SELECT DISTINCT ON (signature) signature, channel, status, error_code, sent_at "
                            "FROM ops_console.ops_alert_delivery WHERE signature = ANY(CAST(:keys AS text[])) "
                            "ORDER BY signature, delivery_id DESC", {"keys": keys}),
        )
        counts = {row["signature"]: row["n"] for row in counts}
        deliveries = {row.pop("signature"): row for row in deliveries}
        results = []
        for row in rows:
            signature = row["signature"]
            comp = row["components"] or {}
            delivery = deliveries.get(signature)
            if delivery:
                delivery["sent_at"] = iso(delivery["sent_at"])
            state = row["state"]
            if state != "resolved" and row["mute_until"] and row["mute_until"] > datetime.now(UTC):
                state = "muted"
            results.append(OpsFailureSignature(
                signature=signature, state=state, job_keys=row["job_keys"], first_seen_at=row["first_seen_at"],
                last_seen_at=row["last_seen_at"], last_run_id=row["last_run_id"], count_total=row["count_total"],
                count_24h=counts.get(signature, 0), reason=comp.get("failure_reason"),
                step_key=comp.get("step_key_normalized"), error_class=comp.get("root_error_class"), sqlstate=comp.get("sqlstate"),
                sample_message=scrub(row["sample_message"]) if logs and row["sample_message"] else None,
                ack={"by": row["ack_by"], "at": iso(row["ack_at"]), "memo": scrub(row["ack_memo"]) if logs and row["ack_memo"] else None}
                if logs and row["ack_at"] else None, mute_until=row["mute_until"], delivery=delivery,
                allowed_actions=failure_actions(access, state),
            ))
        return results

    async def datasets(self) -> OpsDatasets:
        states = await self.reads.rows(
            "SELECT source, last_started_at, last_success_at, last_error IS NOT NULL AS failed "
            "FROM forest_collection_states ORDER BY source")
        datasets = []
        now = datetime.now(UTC)
        for row in states:
            source = row["source"]
            # 공용 판정(common 1.8.1 `sync_freshness.freshness_state`): 마지막 시도 실패 → failing(SLA 없이 곧바로,
            # `failing_after_failures=1`), 성공 없음 → unknown, 그 밖 fresh.
            # disabled·never_run은 그 근거(`enabled`·`ever_attempted`)를 넘기지 않아 나오지 않는다 — 나오면 unknown.
            state: DatasetState = _DATASET_STATES.get(freshness_state(
                FreshnessInputs(last_success_at=row["last_success_at"], failed=bool(row["failed"])),
                now=now, failing_after_failures=1,
            ), "unknown")
            dataset = DATASETS.get(source)
            datasets.append(OpsDataset(
                dataset_key=source, label=dataset.title if dataset else source, state=state, flags={},
                policy={},
                actual={"last_success_at": iso(row["last_success_at"]), "last_attempt_at": iso(row["last_started_at"])},
            ))
        return OpsDatasets(items=datasets)


def build_router(rest: OpsRest, runtime: ops_live.OpsRuntime, *, not_found_detail: str) -> APIRouter:
    router = APIRouter(tags=["ops"], route_class=OpsRoute)
    authenticate = ops_live.principal_dependency(runtime, not_found_detail=not_found_detail)

    async def principal(auth: Principal = Depends(authenticate)) -> Principal:
        if not rest.enabled or ops_live.SCOPE_READ not in auth.scopes:
            raise OpsError(404, "OPS_UNAVAILABLE")
        return auth

    async def log_principal(auth: Principal = Depends(principal)) -> Principal:
        if ops_live.SCOPE_LOGS not in auth.scopes:
            raise OpsError(403, "LOG_SCOPE_REQUIRED")
        return auth

    def access_for(caller: Principal) -> ActionAccess:
        return ops_live.action_access(runtime.settings, caller)

    def checked(caller: Principal, record: ActionRecord | None) -> ActionRecord:
        if (record is None or TARGETS.get(record.action) != record.target_kind
                or not access_for(caller).can_read(record)):
            raise OpsError(404, "ACTION_NOT_FOUND", result="rejected")
        return record

    async def lookup(caller: Principal, action_id: str) -> ActionRecord:
        access = access_for(caller)
        names = frozenset(access.visible(TIERS))
        if not names:
            raise OpsError(404, "ACTION_NOT_FOUND", result="rejected")
        # 만료된 lease를 확정하기 전에 같은 원장 조회에서 동작 권한까지 검사한다.
        record = checked(caller, await rest.actions.store.get(caller.sub, action_id, allowed_actions=names))
        if record.result == "unknown" and record.tier != TIERS[record.action]:
            raise OpsError(409, "RECOVERY_NEEDS_OPERATOR", result="blocked", action_id=action_id)
        return record

    async def others_action(caller: Principal, action_id: str) -> ActionState | None:
        """다른 계정의 동작을 읽는다. 관리자만 볼 수 있고, 결과를 확인하거나 확정하지 않는다."""
        access = access_for(caller)
        names = access.visible(TIERS)
        if not access.all_actors or not can_read_audit(caller.scopes) or not names:
            return None
        # ops-action: 위에서 관리자만 통과시켰다.
        rows = await rest.reads.rows(
            f"SELECT action, target_kind, target_id, {SHOWN_RESULT_SQL}, effect, reason_code, "
            "coalesce(effect->>'actor_name', actor) AS actor_name FROM ops_console.ops_action "
            "WHERE action_id = CAST(:action_id AS uuid) AND actor <> :self "
            "AND action = ANY(CAST(:names AS text[])) LIMIT 2",
            {"action_id": action_id, "self": caller.sub, "names": names},
        )
        # 번호는 계정마다 따로 센다. 두 계정이 같은 번호를 썼으면 어느 것인지 정할 수 없다.
        if len(rows) != 1 or TARGETS.get(rows[0]["action"]) != rows[0]["target_kind"]:
            return None
        row = rows[0]
        code = row["reason_code"] if row["result"] else "IDEMPOTENCY_IN_PROGRESS"
        effect = json.loads(row["effect"]) if isinstance(row["effect"], str) else row["effect"]
        return ActionState(action_id=action_id, action=row["action"],
                           target=OpsActionTarget(kind=row["target_kind"], id=row["target_id"]),
                           result=row["result"] or "unknown", effect=effect if set(effect or ()) - {"actor_name"} else None, reason_code=code,
                           actor_name=row["actor_name"], read_only=True)

    action_responses = {202: {"model": OpsEnvelope[ActionState]}, **ACTION_ERRORS}

    @router.post("/actions", response_model=OpsEnvelope[ActionState], responses=action_responses)
    async def submit(request: Request, body: OpsActionRequest, caller: Principal = Depends(principal),
                     key: Annotated[str | None, Header(alias="Idempotency-Key")] = None):
        action_id = action_key(key)
        if body.action in TIERS and not access_for(caller).permits(body.action):
            raise OpsError(403, "FORBIDDEN", result="rejected", action_id=action_id)
        body = validate(body, action_id)
        if body.action in COLLECTION_ACTIONS and (error := rest.collections.validate(body)):
            raise OpsError(422, error, result="rejected", action_id=action_id)
        begin = await rest.actions.begin(caller.sub, action_id, body, request_id(), access_for(caller).actor_name)
        if begin.kind == "replay":
            return action_response(request, checked(caller, begin.record), replay=True)
        if begin.kind in {"in_progress", "mismatch"}:
            checked(caller, begin.record)
            code = "IDEMPOTENCY_IN_PROGRESS" if begin.kind == "in_progress" else "IDEMPOTENCY_KEY_MISMATCH"
            raise OpsError(409, code, result="blocked", action_id=action_id)
        if not access_for(caller).permits(body.action):
            raise OpsError(403, "FORBIDDEN", result="rejected", action_id=action_id)
        record = await rest.actions.finalize(actor=caller.sub, action_id=action_id, token=begin.token,
                                             req=body, request_id=request_id(),
                                             actor_name=access_for(caller).actor_name)
        return action_response(request, checked(caller, record))

    @router.get("/actions/{action_id}", response_model=OpsEnvelope[ActionState], responses=action_responses)
    async def action_status(request: Request, action_id: str, caller: Principal = Depends(principal)):
        action_id = action_key(action_id, status=404)
        try:
            record = await lookup(caller, action_id)
        except OpsError as error:
            if error.code != "ACTION_NOT_FOUND" or (state := await others_action(caller, action_id)) is None:
                raise
            return envelope(request, state)
        if record.result == "unknown":
            observation = await rest.actions.observed(record, access_for(caller).actor_name)
            if observation is not None and observation.result in {"accepted", "unchanged", "blocked"}:
                checked(caller, record)
                resolved = await rest.actions.store.resolve_unknown(
                    caller.sub,
                    record.action_id,
                    result=observation.result,
                    http_status=result_http_status(observation.result, asynchronous=observation.asynchronous),
                    effect=observation.effect,
                    reason_code=observation.reason_code,
                    request_id=request_id(),
                )
                if resolved is None:
                    resolved = await lookup(caller, record.action_id)
                record = resolved
        return action_response(request, checked(caller, record))

    @router.post("/actions/{action_id}/recover", response_model=OpsEnvelope[ActionState], responses=action_responses)
    async def recover(request: Request, action_id: str, body: RecoveryInput, caller: Principal = Depends(principal)):
        action_id = action_key(action_id, status=404)
        record = await lookup(caller, action_id)
        if record.state == "in_progress":
            raise OpsError(409, "IDEMPOTENCY_IN_PROGRESS", result="blocked", action_id=action_id)
        if record.result != "unknown":
            return action_response(request, record, replay=True)
        retry = validate(OpsActionRequest(action=record.action,
                                        target=OpsActionTarget(kind=record.target_kind, id=record.target_id),
                                        reason=body.reason, confirm_text=body.confirm_text, params=record.params,
                                        dry_run=record.dry_run), action_id)
        observed = await rest.actions.observed(record, access_for(caller).actor_name)
        checked(caller, record)
        if observed is None or observed.result == "unknown":
            if not can_resend(record):
                raise OpsError(409, "RECOVERY_NEEDS_OPERATOR", result="blocked", action_id=action_id)
            observed = None
        token = await rest.actions.store.reopen_for_recover(caller.sub, action_id, request_id=request_id())
        if token is None:
            raise OpsError(409, "IDEMPOTENCY_IN_PROGRESS", result="blocked", action_id=action_id)
        checked(caller, record)
        outcome = await rest.actions.finalize(actor=caller.sub, action_id=action_id, token=token, req=retry,
                                              request_id=record.request_id, observed=observed,
                                              actor_name=access_for(caller).actor_name)
        return action_response(request, checked(caller, outcome))

    async def collection_reader(auth: Principal = Depends(authenticate)) -> ActionAccess | None:
        return access_for(auth) if rest.enabled and ops_live.SCOPE_READ in auth.scopes else None

    router.include_router(build_ops_read_router(
        OpsReaders(**rest.collections.readers()), authenticate=collection_reader,
        request_id=lambda _request: request_id(), denied_status=404,
    ))

    @router.get("/resources", response_model=OpsEnvelope[OpsResources], responses=READ_ERRORS)
    async def resources(request: Request, caller: Principal = Depends(principal)):
        if not can_read_resources(caller.scopes):
            raise OpsError(403, "METRICS_SCOPE_REQUIRED")
        if request.url.query:
            raise OpsError(422, "INVALID_REQUEST")
        if rest.resources is None:
            raise OpsError(404, "OPS_UNAVAILABLE")
        try:
            data, sources, generated_at = await rest.resources.read()
        except TimeoutError as exc:
            raise OpsError(503, "RESOURCES_TIMEOUT") from exc
        return envelope(request, data, sources=sources, generated_at=generated_at)

    async def recent_actions(caller: Principal) -> list[dict[str, Any]]:
        access = access_for(caller)
        names = access.visible(TIERS)
        if not can_read_audit(caller.scopes) or not names:
            return []
        return await rest.reads.rows(
            f"SELECT action_id::text, action, target_kind, target_id, {SHOWN_RESULT_SQL}, "
            "coalesce(effect->>'actor_name', actor) AS actor, created_at AS at "
            f"FROM ops_console.ops_action WHERE {ACTION_VISIBLE_SQL} AND action = ANY(CAST(:names AS text[])) "
            "ORDER BY created_at DESC LIMIT 10",
            {"audit_actor": access.audit_actor, "names": names},
        )

    @router.get("/overview", response_model=OpsEnvelope[OpsOverview], responses=READ_ERRORS)
    async def overview(request: Request, caller: Principal = Depends(principal)):
        audit = can_read_audit(caller.scopes) and bool(access_for(caller).visible(TIERS))
        snap = await rest.reads.snapshot()
        datasets, totals, actions = await asyncio.gather(
            rest.datasets(), rest.reads.rows("SELECT count(*) n FROM ops_console.ops_failure_signature "
                                            "WHERE state = 'open' AND (mute_until IS NULL OR mute_until < now())"),
            recent_actions(caller),
        )
        running = stalled = None
        source = OpsSourceStatus(name="dagster", status="ok", checked_at=datetime.now(UTC))
        try:
            rows, count = await rest.dagster.runs(limit=500, statuses=sorted(ACTIVE))
            if count < 500:
                running = len(rows)
                stalled = sum(1 for row in rows if (updated := timestamp(row.get("updateTime")))
                              and (datetime.now(UTC) - updated).total_seconds() > STALE_SECONDS)
        except DagsterUnavailable:
            source = OpsSourceStatus(name="dagster", status="unavailable", reason="DAGSTER_UNAVAILABLE",
                                  checked_at=datetime.now(UTC))
        return envelope(request, OpsOverview(
            provided=["open_signatures", "running_runs", "stalled_runs", "stale_datasets",
                      *(["recent_actions"] if audit else [])],
            running_runs=running, stalled_runs=stalled, open_signatures=totals[0]["n"],
            stale_datasets=sum(row.state in {"stale", "failing"} for row in datasets.items),
            recent_actions=[OpsAction(**row) for row in actions],
            recent_actions_scope="all" if access_for(caller).all_actors else "own",
        ), snapshot=snap, sources=[source])

    @router.get("/dagster/catalog", response_model=OpsEnvelope[OpsCatalog], responses=READ_ERRORS)
    async def catalog(request: Request, _caller: Principal = Depends(principal)):
        snap = await rest.reads.snapshot()
        return envelope(request, OpsCatalog(locations=[await rest.catalog(access_for(_caller))]), snapshot=snap)

    @router.get("/dagster/diagnostics", response_model=OpsEnvelope[OpsDagsterDiagnostics], responses=READ_ERRORS)
    async def dagster_diagnostics(request: Request, _caller: Principal = Depends(principal)):
        active_limit = 1000
        (recent, _), (active, received), repository = await asyncio.gather(
            rest.dagster.runs(limit=30),
            rest.dagster.runs(limit=active_limit, statuses=sorted(ACTIVE)),
            rest.dagster.catalog(),
        )
        return envelope(request, OpsDagsterDiagnostics(
            recent_runs=[rest.run_item(row) for row in recent],
            active_runs=[rest.run_item(row) for row in active],
            active_limit_reached=received >= active_limit,
            schedules=[item for item in rest.schedules(repository, access_for(_caller)) if item.kind == "schedule"],
        ))

    @router.get("/dagster/jobs/{job_key}", response_model=OpsEnvelope[OpsJobDetail], responses=READ_ERRORS)
    async def job(request: Request, job_key: str, _caller: Principal = Depends(principal)):
        name = rest.job_name(job_key)
        snap = await rest.reads.snapshot()
        location = await rest.catalog(access_for(_caller), name=name)
        triggers, signatures = await asyncio.gather(
            rest.reads.rows("SELECT trigger_kind AS key, count(*) AS n FROM ops_console.ops_run_summary "
                            "WHERE job_key = :key AND ended_at > now() - interval '30 days' GROUP BY trigger_kind",
                            {"key": job_key}),
            rest.reads.rows("SELECT signature AS key, count(*) AS n FROM ops_console.ops_failure_occurrence "
                            "WHERE job_key = :key AND at > now() - interval '30 days' GROUP BY signature",
                            {"key": job_key}),
        )
        return envelope(request, OpsJobDetail(job=location.jobs[0], recent_runs=location.jobs[0].last_runs,
                                              trigger_counts_30d={r["key"]: r["n"] for r in triggers},
                                              signature_counts_30d={r["key"]: r["n"] for r in signatures}), snapshot=snap)

    @router.get("/dagster/runs", response_model=OpsEnvelope[OpsRuns], responses=READ_ERRORS)
    async def runs(request: Request, _caller: Principal = Depends(principal), job_key: str | None = None,
                   status: RunStatuses | None = None, signature: Annotated[str | None, Query(max_length=200)] = None,
                   started_from: datetime | None = None, started_to: datetime | None = None,
                   cursor: Cursor = None, page_size: PageSize = 50):
        if ((started_from and started_from.tzinfo is None) or (started_to and started_to.tzinfo is None)
                or (started_from and started_to and started_from >= started_to)):
            raise OpsError(422, "BAD_DATE_RANGE")
        fp = query_fingerprint("dagster_runs", {"job": job_key, "status": status, "signature": signature,
                                              "from": iso(started_from), "to": iso(started_to)})
        after = rest.reads.decode(cursor, kind="ops.runs", fingerprint=fp)
        snap = await rest.reads.snapshot()
        name = rest.job_name(job_key) if job_key else None
        if signature is not None:
            filters = ["signature = :signature"]
            params = {"signature": signature, "max_rows": page_size + 1}
            for value, sql, param in (
                (job_key, "job_key = :job", "job"), (status, "status = :status", "status"),
                (started_from, "started_at >= :began", "began"), (started_to, "started_at < :until", "until"),
                (after, "run_id < :after", "after"),
            ):
                if value is not None:
                    filters.append(sql)
                    params[param] = value
            rows = await rest.reads.rows(f"SELECT {_RUN_COLUMNS} FROM ops_console.ops_run_summary "
                                         f"WHERE {' AND '.join(filters)} ORDER BY run_id DESC LIMIT :max_rows", params)
            items = [OpsRunItem(**row) for row in rows[:page_size]]
            next_key = items[-1].run_id if len(rows) > page_size else None
        else:
            upstream = {}
            if name:
                upstream["pipelineName"] = name
            if status:
                upstream["statuses"] = [status]
            if started_to:
                upstream["createdBefore"] = started_to.timestamp()
            window, next_key = await rest.dagster.run_page(page_size=page_size, cursor=after, **upstream)
            items = []
            for row in window:
                started = timestamp(row.get("startTime"))
                if started_from and (started is None or started < started_from):
                    continue
                if started_to and (started is None or started >= started_to):
                    continue
                items.append(rest.run_item(row))
        next_cursor = rest.reads.cursor.encode(kind="ops.runs", fingerprint=fp, key=next_key) if next_key else None
        return envelope(request, OpsRuns(items=items), snapshot=snap,
                        page=OpsPageMeta(page_size=page_size, next_cursor=next_cursor))

    async def owned_run(run_id: str) -> dict[str, Any]:
        identifier = uuid_text(run_id)
        row = await rest.dagster.run(identifier) if identifier else None
        if row is None:
            raise OpsError(404, "RUN_NOT_FOUND")
        return row

    @router.get("/dagster/runs/{run_id}", response_model=OpsEnvelope[OpsRunDetail], responses=READ_ERRORS)
    async def run_detail(request: Request, run_id: str, _caller: Principal = Depends(principal)):
        snap = await rest.reads.snapshot()
        node = await owned_run(run_id)
        run_id = node["runId"]
        summary = await rest.reads.rows(
            "SELECT o.signature, s.sample_message, s.components, "
            "(SELECT count(*) FROM ops_console.ops_failure_occurrence WHERE signature = o.signature "
            "AND at > now() - interval '30 days') AS n FROM ops_console.ops_failure_occurrence o "
            "JOIN ops_console.ops_failure_signature s USING (signature) WHERE o.run_id = :id", {"id": run_id},
        )
        failure = summary[0] if summary else {}
        visible_tags = {name: scrub(value)[:200] for name, value in tags_for(node).items()
                        if name in {"dagster/schedule_name", "dagster/sensor_name", "dagster/failure_reason",
                                    "kortravel/request_id"}}
        return envelope(request, OpsRunDetail(
            run=rest.run_item(node), tags=visible_tags, parent_run_id=uuid_text(node.get("parentRunId")),
            steps=[OpsStep(step_key=row["stepKey"], status=row.get("status") or "IN_PROGRESS",
                           started_at=timestamp(row.get("startTime")), ended_at=timestamp(row.get("endTime")),
                           attempts=len(row.get("attempts") or [])) for row in (node.get("stepStats") or [])[:1000]],
            signature=failure.get("signature"), failure_reason=(failure.get("components") or {}).get("failure_reason"),
            failure_message=scrub(failure["sample_message"]) if failure.get("sample_message")
            and ops_live.SCOPE_LOGS in _caller.scopes else None,
            same_signature_count_30d=failure.get("n"),
            allowed_actions=run_actions(access_for(_caller), node, run_id),
        ), snapshot=snap)

    @router.get("/dagster/runs/{run_id}/stall", response_model=OpsEnvelope[OpsStall], responses=READ_ERRORS)
    async def run_stall(request: Request, run_id: str, _caller: Principal = Depends(principal)):
        snap = await rest.reads.snapshot()
        row = await owned_run(run_id)
        updated = timestamp(row.get("updateTime"))
        active = row.get("status") in UNFINISHED
        observed_ms = max(0, int((datetime.now(UTC) - updated).total_seconds() * 1000)) if updated else None
        stalled = active and observed_ms > STALE_SECONDS * 1000 if observed_ms is not None else None
        return envelope(request, OpsStall(
            run_id=row["runId"], stalled=stalled if active else False, observed_ms=observed_ms,
            reason="NO_RECENT_DAGSTER_UPDATE" if stalled else None, last_update_at=updated,
        ), snapshot=snap)

    async def read_events(
        run_id: str, cursor: str | None, page_size: int, min_level: str | None,
        step_key: str | None = None, errors_only: bool = False,
    ) -> tuple[list[tuple[int, OpsLogLine]], str | None]:
        run_id = uuid_text(run_id)
        if not run_id:
            raise OpsError(404, "RUN_NOT_FOUND")
        fp = query_fingerprint("dagster_events", {"run": run_id, "level": min_level, "step": step_key,
                                                 "errors": errors_only})
        after = rest.reads.decode(cursor, kind="ops.events", fingerprint=fp)
        node = await rest.dagster.events(run_id, after, page_size)
        if node is None:
            raise OpsError(404, "RUN_NOT_FOUND")
        try:
            next_key = next_event_cursor(after=after, has_more=node.get("hasMore"), cursor=node.get("cursor"))
        except EventCursorError as exc:
            raise DagsterUnavailable("RUN_EVENTS_CURSOR_UNAVAILABLE") from exc
        allowed = LEVELS[LEVELS.index(min_level):] if min_level in LEVELS else LEVELS
        steps = (step_key,) if step_key else ()
        result = []
        # 같은 밀리초에 여러 건이 있어도 필터 변경으로 원본 행 번호가 바뀌지 않게 한다.
        for index, row in enumerate(node["events"]):
            level = row["level"]
            if not matches_event(level=level, allowed_levels=allowed, step=row.get("stepKey"),
                                 steps=steps, errors_only=errors_only):
                continue
            line = OpsLogLine(at=timestamp(row.get("timestamp"), milliseconds=True), level=level,
                              step_key=row.get("stepKey"), event_type=row.get("eventType"),
                              event_kind=row["__typename"], diagnostics=event_diagnostics(row),
                              message=scrub(row["message"])[:2048])
            result.append((index, line))
        token = rest.reads.cursor.encode(kind="ops.events", fingerprint=fp, key=next_key) if next_key else None
        # 공용 코덱의 ops.events 검증 한도를 넘는 위치는 다음 요청에서 사용할 수 없다.
        if token and len(token) > 2048:
            raise DagsterUnavailable("RUN_EVENTS_CURSOR_UNAVAILABLE")
        return result, token

    @router.get("/dagster/runs/{run_id}/events", response_model=OpsEnvelope[OpsRunEvents], responses=READ_ERRORS)
    async def events(request: Request, run_id: str, _caller: Principal = Depends(log_principal), cursor: Cursor = None,
                     page_size: PageSize = 100, min_level: LogLevel | None = None,
                     step_key: Annotated[str | None, Query(max_length=200)] = None, errors_only: bool = False):
        snap = await rest.reads.snapshot()
        indexed, next_cursor = await read_events(run_id, cursor, page_size, min_level, step_key, errors_only)
        rows = [row for _, row in indexed]
        return envelope(request, OpsRunEvents(items=rows, step_counts=dict(Counter(row.step_key or "-" for row in rows)),
                                              error_counts=dict(Counter(row.step_key or "-" for row in rows
                                                                        if row.level in {"ERROR", "CRITICAL"}))),
                        snapshot=snap, page=OpsPageMeta(page_size=page_size, next_cursor=next_cursor))

    @router.get("/dagster/schedules", response_model=OpsEnvelope[OpsSchedules], responses=READ_ERRORS)
    async def schedules(request: Request, _caller: Principal = Depends(principal)):
        snap = await rest.reads.snapshot()
        return envelope(request, OpsSchedules(items=rest.schedules(await rest.dagster.catalog(), access_for(_caller))), snapshot=snap)

    @router.get("/failures", response_model=OpsEnvelope[OpsFailures], responses=READ_ERRORS)
    async def failures(request: Request, caller: Principal = Depends(principal), cursor: Cursor = None,
                       page_size: PageSize = 50, include_canceled: bool = False,
                       state: Literal["open", "acked", "muted", "resolved"] | None = None):
        snap = await rest.reads.snapshot()
        predicates = () if include_canceled else ("signature NOT LIKE 'CANCELED:%'",)
        if state:
            predicates += ("CASE WHEN state <> 'resolved' AND mute_until > now() THEN 'muted' ELSE state END = :state",)
        rows, page = await rest.reads.page(FAILURES, page_size=page_size, cursor=cursor,
                                           filters={"canceled": include_canceled, "state": state},
                                           predicates=predicates, params={"state": state})
        items = await rest.failures(rows, access_for(caller), logs=ops_live.SCOPE_LOGS in caller.scopes)
        return envelope(request, OpsFailures(items=items), snapshot=snap, page=page)

    @router.get("/failures/{signature}", response_model=OpsEnvelope[OpsFailureDetail], responses=READ_ERRORS)
    async def failure(request: Request, signature: str, caller: Principal = Depends(principal)):
        snap = await rest.reads.snapshot()
        rows = await rest.reads.rows(f"SELECT {FAILURES.columns} FROM ops_console.ops_failure_signature WHERE signature = :s",
                                    {"s": signature})
        if not rows:
            raise OpsError(404, "SIGNATURE_NOT_FOUND")
        items = await rest.reads.rows("SELECT run_id, job_key, at FROM ops_console.ops_failure_occurrence "
                                     "WHERE signature = :s ORDER BY at DESC, run_id DESC LIMIT 100", {"s": signature})
        details = await rest.failures(rows, access_for(caller), logs=ops_live.SCOPE_LOGS in caller.scopes)
        return envelope(request, OpsFailureDetail(signature=details[0], occurrences=[OpsFailureOccurrence(**row) for row in items]),
                        snapshot=snap)

    @router.get("/datasets", response_model=OpsEnvelope[OpsDatasets], responses=READ_ERRORS)
    async def datasets(request: Request, _caller: Principal = Depends(principal)):
        snap = await rest.reads.snapshot()
        return envelope(request, await rest.datasets(), snapshot=snap)

    @router.get("/calls/outbound", response_model=OpsEnvelope[OpsOutboundPage], responses=READ_ERRORS)
    async def outbound(request: Request, _caller: Principal = Depends(principal),
                       hours: Annotated[int, Query(ge=1, le=168)] = 24):
        _check_query(request, {"hours"})
        window_to = datetime.now(UTC)
        window_from = window_to - timedelta(hours=hours)
        rows = await rest.reads.rows(
            f"SELECT {CALL_TARGET} AS target, max(started_at) AS last_call_at, count(*) AS calls, "
            "count(*) FILTER (WHERE status IS NULL OR status >= 500) AS errors, "
            "count(*) FILTER (WHERE status BETWEEN 400 AND 499) AS client_errors, "
            "percentile_cont(0.95) WITHIN GROUP (ORDER BY duration_ms)::bigint AS p95_ms, "
            "max(started_at) FILTER (WHERE status IS NULL OR status >= 500) AS last_error_at "
            "FROM ops_console.ops_call_log WHERE direction = 'outbound' AND started_at >= :start AND started_at < :end "
            "GROUP BY 1 ORDER BY calls DESC, 1 LIMIT 201", {"start": window_from, "end": window_to})
        items = [OpsTargetCalls(**row, error_rate=row["errors"] / row["calls"]) for row in rows[:200]]
        truncated = len(rows) > 200
        source = OpsSourceStatus(name="ops_call_log", checked_at=window_to, status="stale" if truncated else "ok",
                                 reason="CALL_TARGETS_TRUNCATED" if truncated else None)
        return envelope(request, OpsOutboundPage(items=items, window_from=window_from, window_to=window_to),
                        sources=[source])

    @router.get("/calls/outbound/list", response_model=OpsEnvelope[OpsCallsPage], responses=READ_ERRORS)
    async def list_outbound(request: Request, caller: Principal = Depends(log_principal), cursor: Cursor = None,
                            page_size: PageSize = 50, target: Annotated[str | None, Query(max_length=200)] = None):
        _check_query(request, {"cursor", "page_size", "target"})
        if target is not None and not re.fullmatch(r"[a-zA-Z0-9._:-]+", target):
            raise OpsError(422, "BAD_FILTER")
        predicates = ("direction = 'outbound'",) + ((f"{CALL_TARGET} = :target",) if target else ())
        rows, page = await rest.reads.page(
            CALLS, page_size=page_size, cursor=cursor, predicates=predicates, params={"target": target},
            filters={"view": "outbound", "target": target, "actor": caller.sub, "page_size": page_size},
        )
        items = [OpsCallRecord(**_call_record(row)) for row in rows]
        return envelope(request, OpsCallsPage(items=items), page=page,
                        sources=[OpsSourceStatus(name="ops_call_log", checked_at=datetime.now(UTC), status="ok")])

    @router.get("/calls/inbound", response_model=OpsEnvelope[OpsInboundPage], responses=READ_ERRORS,
                response_model_exclude_unset=True)
    async def inbound(request: Request, caller: Principal = Depends(log_principal), cursor: Cursor = None,
                      page_size: PageSize = 50, request_id: RequestFilter = None):
        _check_query(request, {"cursor", "page_size", "request_id"})
        if request_id is not None and not is_valid_request_id(request_id):
            raise OpsError(422, "BAD_REQUEST_ID")
        predicates = ("request_id = :rid",) if request_id else ()
        rows, page = await rest.reads.page(
            INBOUND, page_size=page_size, cursor=cursor, predicates=predicates, params={"rid": request_id},
            filters={"view": "inbound", "rid": request_id, "actor": caller.sub, "page_size": page_size},
        )
        return envelope(request, OpsInboundPage(items=[OpsInbound(**row) for row in rows]), page=page,
                        sources=[OpsSourceStatus(name="ops_request_log", checked_at=datetime.now(UTC), status="ok")])

    @router.get("/calls/{call_id}", response_model=OpsEnvelope[OpsCallDetail], responses=READ_ERRORS)
    async def call_detail(request: Request, call_id: str, _caller: Principal = Depends(log_principal)):
        _check_query(request, set())
        rows = await rest.reads.rows(
            f"SELECT {CALLS.columns} FROM ops_console.ops_call_log WHERE direction = 'outbound' AND call_id = :id",
            {"id": call_id},
        )
        if not rows:
            raise OpsError(404, "CALL_NOT_FOUND")
        row = _call_record(rows[0])
        async with AsyncSession(rest.engine) as session:
            receipts = await raw_responses_for_call(session, row)
        return envelope(request, OpsCallDetail(**row, raw_responses=[OpsReceipt(**receipt) for receipt in receipts]))

    @router.get("/logs/console", response_model=OpsEnvelope[ConsoleLogs], responses=READ_ERRORS,
                response_model_exclude_none=True, response_model_exclude_unset=True,
                summary="저장 로그와 표본 요청·동작 기록 조회(다른 계정의 동작은 관리자만)")
    async def console_logs(request: Request, caller: Principal = Depends(log_principal),
                           source: Source = "all",
                           minutes: Annotated[int, Query(json_schema_extra={"enum": list(PERIODS)})] = 60,
                           q: Annotated[str | None, Query(max_length=120)] = None,
                           min_level: LogLevel | None = None,
                           cursor: Annotated[str | None, Query(max_length=5120)] = None, page_size: PageSize = 9):
        """커서는 최초 조회의 발생 시각 상한과 첫 행 및 페이지 경계를 고정한다.

        로그와 표본 요청에는 공통 저장 순번이 없어 이미 본 구간에 늦게 저장된 행은
        다음 페이지에 나오지 않으며 이전 페이지의 결과도 달라질 수 있다. 지연 저장분은
        커서 없이 첫 페이지부터 수동으로 새로고침해 확인한다.

        검색은 원천·기간·최소 수준에 맞는 최신 후보부터 표시용 가림 후 수행한다.
        한 페이지에서 후보 1만 건을 검사하고도 남으면 LOG_SEARCH_TRUNCATED로 알린다.
        """
        _check_query(request, {"source", "minutes", "q", "min_level", "cursor", "page_size"})
        data, page, anchor, sources = await stored_logs(
            rest.reads, app=rest.app, audit_actor=access_for(caller).audit_actor, source=source, minutes=minutes,
            page_size=page_size, q=q, min_level=min_level, cursor=cursor,
        )
        return envelope(request, data, page=page, generated_at=anchor, sources=sources)

    @router.get("/logs", response_model=OpsEnvelope[OpsLogs], responses=READ_ERRORS)
    async def logs(request: Request, caller: Principal = Depends(log_principal),
                   source: Literal["system", "request", "audit", "run"] = "system",
                   q: Annotated[str | None, Query(max_length=120)] = None, min_level: LogLevel | None = None,
                   request_id: RequestFilter = None, run_id: RequestFilter = None,
                   cursor: Cursor = None, page_size: PageSize = 50):
        snap = await rest.reads.snapshot()
        if source == "run":
            if not run_id or q or request_id:
                raise OpsError(422, "BAD_FILTER")
            rows, token = await read_events(run_id, cursor, page_size, min_level)
            items = [OpsLogRecord(log_id=f"{run_id}:{row.at.isoformat()}:{i}", source="run", at=row.at,
                                  app=rest.app, level=row.level, event=row.event_type, message=row.message,
                                  run_id=run_id, detail={"step_key": row.step_key})
                     for i, row in rows if row.at]
            return envelope(request, OpsLogs(items=items), snapshot=snap,
                            page=OpsPageMeta(page_size=page_size, next_cursor=token))
        table = {"system": SYSTEM, "request": REQUESTS, "audit": AUDIT}[source]
        predicates = []
        params: dict[str, Any] = {}
        if q:
            predicates.append(f"strpos(lower({table.search}), lower(:q)) > 0")
            params["q"] = q
        if request_id:
            predicates.append("request_id = :rid")
            params["rid"] = request_id
        if run_id:
            if source != "system":
                raise OpsError(422, "BAD_FILTER")
            predicates.append("run_id = :run")
            params["run"] = run_id
        if min_level:
            if source != "system":
                raise OpsError(422, "BAD_FILTER")
            predicates.append("level = ANY(CAST(:levels AS text[]))")
            params["levels"] = list(LEVELS[LEVELS.index(min_level):])
        audited = access_for(caller).audit_actor if source == "audit" else None
        if source == "audit":
            predicates.append(ACTION_VISIBLE_SQL)
            params["audit_actor"] = audited
        rows, page = await rest.reads.page(
            table, page_size=page_size, cursor=cursor, predicates=tuple(predicates), params=params,
            filters={"view": "logs", "q": q, "level": min_level, "rid": request_id, "run": run_id,
                     "actor": audited},
        )
        items = []
        for row in rows:
            if source == "system":
                items.append(OpsLogRecord(source=source, app=rest.app, **{**row, "message": scrub(row["message"])}))
            else:
                line = (f'{row["method"]} {row["route"]} {row["status"]}' if source == "request"
                        else f'{row["action"]} {row["target_id"]} {row["result"] or "-"}')
                items.append(OpsLogRecord(log_id=row[table.key], source=source, app=rest.app, at=row["at"],
                                          level="ERROR" if row.get("status", 0) >= 500 else "INFO", message=scrub(line),
                                          request_id=row["request_id"],
                                          actor=row["actor"] if source == "audit" else None,
                                          detail={"reason": scrub(row["reason"])} if source == "audit" and row["reason"] else {}))
        return envelope(request, OpsLogs(items=items), snapshot=snap, page=page)

    @router.get("/timeline/{request_id}", response_model=OpsEnvelope[OpsTimeline], responses=READ_ERRORS,
                response_model_exclude_none=True, summary="요청 ID별 저장 타임라인 조회")
    async def timeline(request: Request, request_id: str, caller: Principal = Depends(log_principal),
                       local_only: bool = False):
        if not is_valid_request_id(request_id):
            raise OpsError(422, "BAD_REQUEST_ID")
        data, sources = await stored_timeline(rest.reads, app=rest.app, audit_actor=access_for(caller).audit_actor, request_id=request_id)
        return envelope(request, data, sources=sources)

    return router
