# SPDX-License-Identifier: GPL-3.0-or-later
# REST payloads adapted from kor-travel-geo PR #673 (Youn-sok Choi).
"""Forest `{ops}` REST 응답 모델(OPS-CONSOLE-ADOPT, common ops-console §4.4~§4.8a).

envelope·동작·실시간 모델의 정본은 common `kortravelcommon.ops.models`이고, 화면별 payload는
설계 §4의 모양을 따라 앱이 정한다(§12). 시각은 common `Instant`(`+09:00` ISO 8601, M7), 지속
시간은 정수 `*_ms`.
"""

from __future__ import annotations

from typing import Any, Literal

from kortravelcommon.ops.log_models import OpsTimelineHttp
from kortravelcommon.ops.models import Instant, OpsAllowedAction, TimelineKind
from pydantic import BaseModel, ConfigDict, Field


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OpsRunItem(_Model):
    run_id: str
    job_key: str
    status: str
    started_at: Instant | None = None
    ended_at: Instant | None = None
    duration_ms: int | None = None
    trigger_kind: str | None = None
    trigger_name: str | None = None
    max_runtime_ms: int | None = None
    field_completeness: Literal["degraded"] | None = None


class OpsJobStats(_Model):
    runs: int
    success_rate: float | None = None
    avg_ms: int | None = None
    p95_ms: int | None = None


class OpsCatalogJob(_Model):
    job_key: str
    name: str
    last_runs: list[OpsRunItem]
    stats_7d: OpsJobStats
    next_run_at: Instant | None = None
    schedule_names: list[str]
    open_signatures: int
    allowed_actions: list[OpsAllowedAction] = Field(default_factory=list)


class OpsCatalogLocation(_Model):
    name: str
    load_status: str
    jobs: list[OpsCatalogJob]
    schedule_count: int
    sensor_count: int
    asset_count: int


class OpsCatalog(_Model):
    locations: list[OpsCatalogLocation]
    dagster_url: str | None = None


class OpsJobDetail(_Model):
    job: OpsCatalogJob
    trigger_counts_30d: dict[str, int]
    signature_counts_30d: dict[str, int]
    recent_runs: list[OpsRunItem]
    resource_usage_provided: bool = False


class OpsRuns(_Model):
    items: list[OpsRunItem]


class OpsStep(_Model):
    step_key: str
    status: str
    started_at: Instant | None = None
    ended_at: Instant | None = None
    attempts: int = 0


class OpsRunDetail(_Model):
    run: OpsRunItem
    tags: dict[str, str]
    parent_run_id: str | None = None
    steps: list[OpsStep]
    signature: str | None = None
    failure_reason: str | None = None
    failure_message: str | None = Field(
        default=None, description="가린 대표 message(ops:logs scope일 때만)"
    )
    same_signature_count_30d: int | None = None
    allowed_actions: list[OpsAllowedAction]
    dagster_run_url: str | None = None


class OpsLogLine(_Model):
    at: Instant | None = None
    level: str
    step_key: str | None = None
    event_type: str | None = None
    event_kind: str | None = None
    diagnostics: list[dict[str, str | int | float | bool]] = Field(default_factory=list)
    message: str


class OpsRunEvents(_Model):
    items: list[OpsLogLine]
    step_counts: dict[str, int] = Field(description="이 쪽의 step별 줄 수(step 묶음 표시용)")
    error_counts: dict[str, int] = Field(description="이 쪽의 step별 ERROR 이상 줄 수")


class OpsSchedule(_Model):
    name: str
    kind: Literal["schedule", "sensor"]
    job_key: str | None = None
    status: str
    default_status: str | None = None
    code_location: str | None = None
    repository: str | None = None
    cron: str | None = None
    timezone: str | None = None
    flags: dict[str, bool]
    last_tick: dict[str, Any] | None = None
    next_tick_at: Instant | None = None
    allowed_actions: list[OpsAllowedAction]


class OpsSchedules(_Model):
    items: list[OpsSchedule]


class OpsDagsterDiagnostics(_Model):
    recent_runs: list[OpsRunItem]
    active_runs: list[OpsRunItem]
    active_limit_reached: bool
    schedules: list[OpsSchedule]


class OpsFailureSignature(_Model):
    signature: str
    state: Literal["open", "acked", "muted", "resolved"]
    job_keys: list[str]
    reason: str | None = None
    step_key: str | None = None
    error_class: str | None = None
    sqlstate: str | None = None
    first_seen_at: Instant
    last_seen_at: Instant
    count_24h: int
    count_total: int
    last_run_id: str
    sample_message: str | None = None
    ack: dict[str, Any] | None = None
    mute_until: Instant | None = None
    delivery: dict[str, Any] | None = None
    allowed_actions: list[OpsAllowedAction]


class OpsFailures(_Model):
    items: list[OpsFailureSignature]


class OpsFailureOccurrence(_Model):
    run_id: str
    job_key: str
    at: Instant


class OpsFailureDetail(_Model):
    signature: OpsFailureSignature
    occurrences: list[OpsFailureOccurrence]


class OpsDataset(_Model):
    dataset_key: str
    label: str
    state: Literal["fresh", "due", "stale", "failing", "unknown"]
    flags: dict[str, bool]
    policy: dict[str, Any]
    actual: dict[str, Any]
    consecutive_failures: int | None = None
    allowed_actions: list[OpsAllowedAction] = Field(default_factory=list)


class OpsDatasets(_Model):
    items: list[OpsDataset]


class OpsAction(_Model):
    action_id: str | None = Field(default=None, description="동작 번호. 상세를 여는 데 쓴다")
    action: str
    target_kind: str
    target_id: str
    result: str | None
    actor: str
    at: Instant


class OpsOverview(_Model):
    open_signatures: int
    provided: list[str]
    running_runs: int | None
    stalled_runs: int | None
    stale_datasets: int
    recent_actions: list[OpsAction]
    recent_actions_scope: Literal["all", "own"] = Field(description="모두의 동작인지 자기 동작만인지")


class OpsInbound(_Model):
    request_log_id: str
    request_id: str
    at: Instant
    method: str
    route: str
    status: int
    duration_ms: int
    actor: str | None = None
    bytes_out: int | None = None
    error_code: str | None = None


class OpsInboundPage(_Model):
    items: list[OpsInbound]


class OpsTargetCalls(_Model):
    target: str
    calls: int
    errors: int
    client_errors: int
    error_rate: float
    p95_ms: int
    last_error_at: Instant | None = None
    last_call_at: Instant | None = None
    quota: None = None


class OpsOutboundPage(_Model):
    items: list[OpsTargetCalls]
    window_from: Instant
    window_to: Instant


class OpsReceipt(_Model):
    id: int
    source: str
    endpoint: str
    status_code: int | None
    received_at: Instant
    parse_status: str


class OpsLogRecord(_Model):
    log_id: str
    source: Literal["system", "request", "audit", "run"]
    at: Instant
    app: str
    level: str
    logger: str | None = None
    event: str | None = None
    message: str
    request_id: str | None = None
    run_id: str | None = None
    actor: str | None = None
    detail: dict[str, Any] = Field(default_factory=dict)


class OpsLogs(_Model):
    items: list[OpsLogRecord]


class ConsoleLogs(OpsLogs):
    first_cursor: str


class TimelineHttp(OpsTimelineHttp):
    pass


class OpsTimelineItem(_Model):
    at: Instant
    app: str
    kind: TimelineKind
    ref: str
    summary: str
    level: str | None = None


class OpsTimeline(_Model):
    request_id: str
    items: list[OpsTimelineItem]
    http: TimelineHttp | None = None


class OpsStall(_Model):
    run_id: str
    stalled: bool | None
    observed_ms: int | None
    reason: str | None = None
    last_update_at: Instant | None = None
