# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# Adapted from kor-travel-geo PR #672 (Youn-sok Choi).
"""공용 운영 콘솔 Dagster 브리지(OPS-CONSOLE-ADOPT) — run·step 원장 이벤트, run 요약, 실패 서명, 경보.

정본 설계: kor-travel-common `docs/architecture/ops-console.md` §6.1(브리지)·§8(실패 서명)·
§11(보존), ADR-022 결정 7. common `DagsterBridge`가 leader 선출(전용 NullPool 연결의 두 정수
advisory 잠금)·epoch fencing·겹쳐 읽기·`dagster.run`/`dagster.step` 이벤트를 맡고, forest는
`on_run_finished` 콜백으로 같은 fenced transaction 안에서 다음을 쓴다.

- `ops_console.ops_run_summary`: 끝난 run 한 행(카탈로그 통계·job 상세의 원천). 트리거는 run tag로
  판정한다(schedule·sensor·action·reexecution, 그 밖 manual).
- 실패(`FAILURE`, 상한 초과 자동 취소 포함)면 §8 서명을 계산해 `ops_console.ops_failure_signature`·
  `ops_failure_occurrence`를 갱신하고, 경보 규칙에 맞으면 `ops_console.ops_alert_delivery`에 `pending`
  행을 넣는다. 원장 `failure.signature` 이벤트에는 식별자·상태만 싣는다(자유 텍스트 없음, §10).
- 성공(`SUCCESS`)이면 그 job이 걸린 열린 서명을 `resolved`로 바꾼다(재발하면 다시 경보).

경보 전송(Telegram, 다섯 앱 공용 운영 bot — Manager가 `KT_OPS_TELEGRAM_BOT_TOKEN`·
`KT_OPS_TELEGRAM_CHAT_ID`로 주입)은 commit 뒤 leader의 sweeper가 한다: 5분이 지난 `pending`과
`failed`를 지수 backoff(5분 → 최대 1시간)로 다시 보내고 5회 실패하면 멈춘다(at-least-once).

기존 Dagster 실패 sensor(`ops.run_failure_alerts`)는 같은 사실을 따로 쓴다 — 그 sensor·표·
`/v1/ops/dagster/*` 실패 경로는 `{ops}` REST가 들어오는 다음 PR에서 함께 지운다.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Mapping
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

import httpx
from kortravelcommon.backoff import bridge_backoff
from kortravelcommon.dagster_monitoring import (
    RunFacts,
    TerminalRunMonitor,
    canceled_by_max_runtime,
    run_facts,
    run_failure_components,
    run_trigger,
)
from kortravelcommon.dagster_run_scope import matches_run, matches_run_events
from kortravelcommon.http import bounded_request
from kortravelcommon.ops.alert_delivery import TelegramPolicy, telegram_request
from kortravelcommon.ops.context import writing_var
from kortravelcommon.ops.dagster_bridge import (
    OPERATIONS,
    BridgeRun,
    BridgeStats,
    DagsterBridge,
    DagsterUnavailable,
    DeferBridgeRun,
)
from kortravelcommon.ops.events import emit_event
from kortravelcommon.ops.grouped_alerts import (
    GroupAlert,
    queue_group_alert,
    sweep_groups,
)
from kortravelcommon.ops.signature import FailureComponents, classify_signature
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import NullPool

from app.core.ops_console import LEDGER, scrub

if TYPE_CHECKING:
    from kortravelcommon.ops.live import LiveHub
    from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

    from app.core.config import Settings

__all__ = [
    "FOREST_OPERATIONS",
    "FailureRecorder",
    "ForestDagsterGraphQL",
    "OpsBridge",
    "TelegramAlertSender",
    "run_trigger",
]

_LOGGER = logging.getLogger(__name__)

REPOSITORY = "__repository__"
APP_PREFIXES = ("app",)
ALERT_COALESCE = timedelta(hours=1)
DELIVERY_TTL = timedelta(minutes=5)
DELIVERY_MAX_ATTEMPTS = 5
DELIVERY_BACKOFF_BASE = timedelta(minutes=5)
DELIVERY_BACKOFF_MAX = timedelta(hours=1)
#: 끝난 run의 마지막 이벤트 몇 개를 읽는다(실패 이벤트는 끝에 있다). 다른 이벤트는
#: 종류와 실행 ID만 받아 응답이 작다.
TAIL_EVENTS = 1000  # Dagster logsForRun의 요청당 상한. 커서도 같은 폭으로 되감는다.
UNAVAILABLE_RETRIES = 3

FOREST_OPERATIONS: Mapping[str, str] = {
    "KtOpsForestRunFinished": """
query KtOpsForestRunFinished($runId: ID!) {
  runOrError(runId: $runId) {
    __typename
    ... on Run {
      runId
      jobName
      status
      startTime
      endTime
      parentRunId
      tags { key value }
      repositoryOrigin { repositoryLocationName repositoryName }
    }
    ... on RunNotFoundError { message }
    ... on PythonError { message }
  }
}
""",
    # run 이벤트 끝부분만 — 실패 이벤트는 run 끝에 있다(eventConnection은 오래된 것부터라 긴 run이면
    # 앞쪽만 읽힌다). afterCursor는 브리지가 아는 마지막 storage id에서 되감은 값이다.
    "KtOpsForestRunTail": """
query KtOpsForestRunTail($runId: ID!, $afterCursor: String, $limit: Int!) {
  logsForRun(runId: $runId, afterCursor: $afterCursor, limit: $limit) {
    __typename
    ... on EventConnection {
      events {
        __typename
          ... on MessageEvent { runId }
          ... on ExecutionStepFailureEvent {
            stepKey
            timestamp
            message
            error {
              className
              message
              stack
              cause { className message stack cause { className message stack } }
            }
          }
          ... on RunFailureEvent {
            timestamp
            message
            error { className message stack cause { className message stack } }
          }
      }
    }
    ... on PythonError { message }
    ... on RunNotFoundError { message }
  }
}
""",
}


class ForestDagsterGraphQL:
    """common 명명 operation 레지스트리 + forest operation만 보내는 GraphQL 클라이언트.

    common `DagsterGraphQL`은 모듈 레지스트리만 받으므로 같은 계약(`bounded_request`, 4 MiB·
    10초, redirect 금지, `DagsterUnavailable`)으로 forest operation을 더한다. URL은 배포 설정의 내부 GraphQL endpoint다.
    """

    def __init__(self, client: httpx.AsyncClient, url: str) -> None:
        self._client = client
        self._url = url
        self._documents = {**OPERATIONS, **FOREST_OPERATIONS}

    async def execute(self, operation: str, variables: Mapping[str, Any]) -> dict[str, Any]:
        document = self._documents.get(operation)
        if document is None:
            raise ValueError(f"unregistered operation: {operation}")
        token = writing_var.set(True)  # 브리지 polling 자체는 운영 호출 집계에서 제외한다.
        try:
            response = await bounded_request(
                self._client,
                "POST",
                self._url,
                json={"query": document, "variables": dict(variables), "operationName": operation},
                max_response_bytes=4 * 1024 * 1024,
                total_timeout_seconds=10.0,
            )
        except httpx.HTTPError as exc:
            raise DagsterUnavailable(type(exc).__name__) from exc
        finally:
            writing_var.reset(token)
        if response.status_code != 200:
            raise DagsterUnavailable(f"HTTP_{response.status_code}")
        try:
            body = response.json()
        except ValueError as exc:
            raise DagsterUnavailable("BAD_JSON") from exc
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict) or body.get("errors"):
            raise DagsterUnavailable("GRAPHQL_ERROR")
        if operation in ("KtOpsRunEvents", "KtOpsForestRunTail"):
            logs = data.get("logsForRun")
            if not isinstance(logs, dict) or logs.get("__typename") == "RunNotFoundError":
                raise DeferBridgeRun
            # 종료 로그의 목록 누락이 load_tail의 일시 장애 대체 경로로 넘어가지 않게 한다.
            if (operation == "KtOpsForestRunTail" and logs.get("__typename") == "EventConnection"
                    and not isinstance(logs.get("events"), list)):
                raise DeferBridgeRun
        return data


_ASYNC_PG_ERROR = re.compile(r"^(?:asyncpg\.exceptions\.)?([A-Za-z]+)$")


def _sqlstate(error: Mapping[str, Any] | None) -> str:
    """Dagster 원인 사슬의 asyncpg 예외 형식을 SQLSTATE로 변환한다."""
    import asyncpg.exceptions

    current = error
    for _ in range(9):
        if not isinstance(current, Mapping):
            break
        match = _ASYNC_PG_ERROR.fullmatch(str(current.get("className") or ""))
        if match:
            code = getattr(getattr(asyncpg.exceptions, match.group(1), None), "sqlstate", None)
            if isinstance(code, str):
                return code
        current = current.get("cause")
    return ""


def _sample_message(facts: RunFacts) -> str | None:
    """실패 원문의 위치·검색어를 피하기 위해 예외 형식만 남긴다."""
    error = (facts.step_failure or {}).get("error") or (facts.run_failure or {}).get("error") or {}
    name = error.get("className") if isinstance(error, Mapping) else None
    return name if isinstance(name, str) and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,199}", name) else None


class FailureRecorder(TerminalRunMonitor):
    """`on_run_finished` 콜백 — 브리지의 fenced transaction 안에서 요약·서명·경보 행을 쓴다."""

    def __init__(self, graphql: ForestDagsterGraphQL, *, telegram_enabled: bool) -> None:
        super().__init__(unavailable_retries=UNAVAILABLE_RETRIES)
        self.graphql = graphql
        self.telegram_enabled = telegram_enabled

    async def _fetch(self, run: BridgeRun, cursor: str | None) -> dict[str, Any] | None:
        data = await self.graphql.execute("KtOpsForestRunFinished", {"runId": run.run_id})
        node = data.get("runOrError")
        if isinstance(node, dict) and node.get("__typename") == "PythonError":
            raise DagsterUnavailable("RUN_DETAILS_UNAVAILABLE")
        if not isinstance(node, dict) or node.get("__typename") != "Run":
            return None
        if node.get("jobName") != run.job_name or not matches_run(
            node, location=run.location, repository=REPOSITORY, expected_run_id=run.run_id,
        ):
            return None  # 소유 범위 불일치는 일시 장애 재시도나 이전 관측값으로 대체하지 않는다.
        # 잘못된 종료 시각은 쓰기 전에 해당 실행만 보류한다.
        if any(node.get(key) is not None and type(node[key]) not in (float, int)
               for key in ("startTime", "endTime")):
            return None
        await self.load_tail(
            self.graphql, "KtOpsForestRunTail", run_id=run.run_id, node=node,
            cursor=cursor, limit=TAIL_EVENTS,
        )
        if not matches_run_events(node["eventConnection"]["events"], run.run_id):
            raise DeferBridgeRun
        return data

    async def prepare_finished(self, run: BridgeRun, cursor: str | None) -> Mapping[str, Any] | None:
        # 브리지가 이번 주기의 마지막 커서를 확정하기 전에 소유권과 종료 로그를 함께 검증한다.
        # 출처 불일치는 해당 실행만 보류하고, 통신 장애만 커밋 전 3회까지 재시도한다.
        try:
            return await self._fetch(run, cursor)
        except DagsterUnavailable:
            available = self.fallback(run.run_id)
            if available is None:
                raise
            _LOGGER.error("ops bridge: run %s incomplete — recording available facts", run.run_id)
            return available

    async def __call__(self, conn: AsyncConnection, run: BridgeRun) -> None:
        if run.terminal_payload is None:
            raise RuntimeError("검증한 종료 실행 정보가 없습니다")
        # 요약·경보 쓰기가 실패하면 브리지의 완료 상태와 로그 커서도 함께 롤백한다.
        await self._record(conn, run, run.terminal_payload)

    async def _record(self, conn: AsyncConnection, run: BridgeRun, data: Mapping[str, Any]) -> None:
        facts = run_facts(run, data)
        signature: str | None = None
        if facts.status in ("FAILURE", "CANCELED"):
            components = run_failure_components(
                facts, app_prefixes=APP_PREFIXES, sqlstate=_sqlstate
            )
            by_max_runtime = canceled_by_max_runtime(facts)
            signature = classify_signature(
                components, canceled=facts.status == "CANCELED", by_max_runtime=by_max_runtime
            )
            await self._record_failure(conn, facts, components, signature)
        elif facts.status == "SUCCESS":
            await self._resolve(conn, facts)
        await self._summary(conn, facts, signature)

    async def _summary(
        self, conn: AsyncConnection, facts: RunFacts, signature: str | None
    ) -> None:
        kind, name = run_trigger(facts.tags)
        await conn.execute(
            text(
                "INSERT INTO ops_console.ops_run_summary (run_id, job_key, status, trigger_kind, "
                "trigger_name, parent_run_id, started_at, ended_at, duration_ms, signature) "
                "VALUES (:run_id, :job_key, :status, :kind, :name, :parent, :started, :ended, "
                ":duration, :signature) ON CONFLICT (run_id) DO UPDATE SET status = "
                "EXCLUDED.status, ended_at = EXCLUDED.ended_at, "
                "duration_ms = EXCLUDED.duration_ms, "
                "signature = EXCLUDED.signature, recorded_at = now()"
            ),
            {
                "run_id": facts.run_id,
                "job_key": facts.job_key,
                "status": facts.status,
                "kind": kind,
                "name": scrub(name)[:200] if name else None,
                "parent": facts.parent_run_id,
                "started": facts.started_at,
                "ended": facts.ended_at,
                "duration": facts.duration_ms,
                "signature": signature,
            },
        )

    async def _record_failure(
        self,
        conn: AsyncConnection,
        facts: RunFacts,
        components: FailureComponents,
        signature: str,
    ) -> None:
        at = facts.ended_at or datetime.now(UTC)
        seen = (
            await conn.execute(
                text("SELECT 1 FROM ops_console.ops_failure_occurrence WHERE run_id = :r"),
                {"r": facts.run_id},
            )
        ).first()
        if seen is not None:
            return  # 같은 run을 다시 처리(겹쳐 읽기·재시작) — 횟수를 두 번 세지 않는다
        prev = (
            await conn.execute(
                text(
                    "SELECT state, mute_until, last_alerted_at FROM ops_console.ops_failure_signature "
                    "WHERE signature = :s FOR UPDATE"
                ),
                {"s": signature},
            )
        ).first()
        row = (
            await conn.execute(
                text(
                    "INSERT INTO ops_console.ops_failure_signature (signature, components, job_keys, "
                    "first_seen_at, last_seen_at, count_total, last_run_id, sample_message, state) "
                    "VALUES (:s, CAST(:components AS jsonb), ARRAY[CAST(:job AS text)], :at, :at, "
                    "1, :run_id, :sample, 'open') ON CONFLICT (signature) DO UPDATE SET "
                    "last_seen_at = GREATEST(ops_console.ops_failure_signature.last_seen_at, EXCLUDED.last_seen_at), "  # noqa: E501
                    "count_total = ops_console.ops_failure_signature.count_total + 1, "
                    "last_run_id = EXCLUDED.last_run_id, sample_message = EXCLUDED.sample_message, "
                    "job_keys = CASE WHEN "
                    "CAST(:job AS text) = ANY(ops_console.ops_failure_signature.job_keys) "
                    "THEN ops_console.ops_failure_signature.job_keys "
                    "ELSE ops_console.ops_failure_signature.job_keys || CAST(:job AS text) END, "
                    "state = CASE WHEN ops_console.ops_failure_signature.state = 'resolved' THEN 'open' "
                    "ELSE ops_console.ops_failure_signature.state END "
                    "RETURNING state, (xmax = 0) AS created"
                ),
                {
                    "s": signature,
                    "components": json.dumps(components.__dict__, ensure_ascii=False),
                    "job": facts.job_key,
                    "at": at,
                    "run_id": facts.run_id,
                    "sample": _sample_message(facts),
                },
            )
        ).one()
        # occurrence의 FK가 서명 행을 요구하므로 서명 upsert 뒤에 넣는다.
        await conn.execute(
            text(
                "INSERT INTO ops_console.ops_failure_occurrence (run_id, signature, job_key, at) "
                "VALUES (:run_id, :signature, :job_key, :at) ON CONFLICT (run_id) DO NOTHING"
            ),
            {"run_id": facts.run_id, "signature": signature, "job_key": facts.job_key, "at": at},
        )
        state = str(row[0])
        now = datetime.now(UTC)
        muted = prev is not None and prev[1] is not None and prev[1] > now
        delivery = await queue_group_alert(
            conn, LEDGER, signature=signature, run_id=facts.run_id, now=now,
            muted=muted, acked=state == "acked",
            reopened=prev is not None and prev[0] == "resolved",
            last_alert=prev[2] if prev is not None else None, enabled=self.telegram_enabled,
            coalesce=ALERT_COALESCE, ttl=DELIVERY_TTL,
        )
        await emit_event(
            conn,
            LEDGER.schema,
            topic="failure.signature",
            key=signature,
            kind="signature.created" if row[1] else "signature.recurred",
            data={
                "signature": signature,
                "state": "muted" if muted else state,
                "job_key": facts.job_key,
                "run_id": facts.run_id,
                "last_seen_at": at.isoformat(),
                "delivery": delivery,
            },
        )

    async def _resolve(self, conn: AsyncConnection, facts: RunFacts) -> None:
        ended = facts.ended_at or datetime.now(UTC)
        rows = (
            await conn.execute(
                text(
                    "UPDATE ops_console.ops_failure_signature SET state = 'resolved' "
                    "WHERE state IN ('open', 'acked') AND CAST(:job AS text) = ANY(job_keys) "
                    # infra 서명은 job을 가리지 않는다 — 한 job 성공으로 남의 것을 닫지 않게.
                    "AND signature NOT LIKE 'infra:%' "
                    "AND last_seen_at < :ended RETURNING signature"
                ),
                {"job": facts.job_key, "ended": ended},
            )
        ).all()
        for (signature,) in rows:
            await emit_event(
                conn,
                LEDGER.schema,
                topic="failure.signature",
                key=str(signature),
                kind="signature.resolved",
                data={"signature": str(signature), "state": "resolved", "job_key": facts.job_key,
                      "run_id": facts.run_id},
            )


#: 저장한 수집 주기와 실제 일정을 견주는 간격(초).
RECONCILE_SECONDS = 60


class TelegramAlertSender:
    """`ops_console.ops_alert_delivery`의 보낼 행을 Telegram으로 보낸다(leader만, commit 뒤)."""

    def __init__(
        self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._transport = transport
        token = (settings.kt_ops_telegram_bot_token or "").strip()
        self.token = token if re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token) else None
        self.chat_id = settings.kt_ops_telegram_chat_id
        self.app = settings.kt_ops_app

    @property
    def enabled(self) -> bool:
        return bool(self.token and self.chat_id)

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(timeout=httpx.Timeout(5.0), transport=self._transport, trust_env=False)

    async def _send(self, client: httpx.AsyncClient, message: str) -> str | None:
        assert self.token and self.chat_id
        return await telegram_request(
            client, token=self.token, chat_id=self.chat_id, message=message,
            policy=TelegramPolicy(timeout=5, size=16_384, network="upper", rejected="TELEGRAM_ERROR"),
        )

    async def notify(self, message: str) -> None:
        """실패 서명이 없는 알림 하나를 바로 보낸다. 설정이 없으면 보내지 않는다."""
        if not self.enabled:
            return
        async with self._client() as client:
            if error := await self._send(client, message):
                _LOGGER.warning("ops alert not delivered (%s)", error)

    async def sweep(self, engine: AsyncEngine, *, limit: int = 5) -> int:
        if not self.enabled:
            return 0
        async with self._client() as client:
            async def send(alert: GroupAlert) -> str | None:
                return await self._send(client, alert.message)

            return await sweep_groups(
                engine, LEDGER, send, app=self.app, limit=limit, maximum=DELIVERY_MAX_ATTEMPTS,
                base=DELIVERY_BACKOFF_BASE, cap=DELIVERY_BACKOFF_MAX,
            )


def _graphql_url(raw: str) -> str:
    parts = urlsplit(raw)
    if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None
        or parts.password is not None or parts.path != "/graphql" or parts.query or parts.fragment):
        raise ValueError("OPS_DAGSTER_GRAPHQL_URL must be an HTTP(S) /graphql endpoint")
    return str(httpx.URL(raw))


class OpsBridge:
    """API lifespan task — common 브리지의 leader 루프 + 경보 sweeper."""

    def __init__(
        self, settings: Settings, *, engine: AsyncEngine, hub: LiveHub | None = None,
        reconcile: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        """`engine`은 운영 콘솔이 함께 쓰는 것이다. `reconcile`은 leader가 1분마다 부른다."""
        self._reconcile, self._next_reconcile = reconcile, 0.0
        self.settings = settings
        self.engine = engine
        url = _graphql_url(settings.ops_dagster_graphql_url)
        self.leader_engine = create_async_engine(
            engine.url,
            poolclass=NullPool,
            hide_parameters=True,
            connect_args={
                "timeout": 5,
                "command_timeout": 10,
                "server_settings": {"tcp_keepalives_idle": "10", "tcp_keepalives_interval": "5",
                                    "tcp_keepalives_count": "3",
                                    "application_name": "kor-travel-forest-ops-bridge"},
            },
        )
        self.http = httpx.AsyncClient(follow_redirects=False, trust_env=False)
        self.graphql = ForestDagsterGraphQL(self.http, url)
        self.sender = TelegramAlertSender(settings)
        self.recorder = FailureRecorder(self.graphql, telegram_enabled=self.sender.enabled)
        self.bridge = DagsterBridge(
            engine=engine,
            leader_engine=self.leader_engine,
            cfg=LEDGER,
            graphql=self.graphql,
            code_locations=[settings.ops_dagster_location],
            repositories={settings.ops_dagster_location: REPOSITORY},
            prepare_finished=self.recorder.prepare_finished,
            on_run_finished=self.recorder,
            hub=hub,  # dagster.run_log 휘발 줄은 이 프로세스의 구독자에게만
        )
        self._stop = asyncio.Event()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="kt-forest-ops-bridge")

    async def _poll_once(self) -> BridgeStats | None:
        stats = await self.bridge.poll_once()
        if stats is not None:
            self.recorder.batch_committed()
        return stats

    async def _run(self) -> None:
        backoff = 1.0
        while not self._stop.is_set():
            interval = self.bridge.election_interval
            try:
                stats = await self._poll_once()
                if stats is not None:
                    bridge = self.bridge
                    interval = bridge.active_interval if stats.open_runs else bridge.idle_interval
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except DagsterUnavailable as exc:
                _LOGGER.warning("ops bridge: Dagster unavailable (%s), backoff %.0fs", exc, backoff)
                interval, backoff = bridge_backoff(backoff)
            except Exception:
                _LOGGER.warning("ops bridge cycle failed", exc_info=True)
                interval, backoff = bridge_backoff(backoff)
            if self.bridge.epoch is not None:
                # 경보 전송은 Dagster 조회 성공과 무관하다(leader일 때만).
                try:
                    await self.sender.sweep(self.engine)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    _LOGGER.warning("ops alert sweep failed", exc_info=True)
                await self._reconcile_schedules()
            with suppress(TimeoutError):
                await asyncio.wait_for(self._stop.wait(), timeout=interval)

    async def _reconcile_schedules(self) -> None:
        """저장했지만 Dagster에 실리지 않은 수집 주기를 다시 반영한다."""
        if self._reconcile is None or time.monotonic() < self._next_reconcile:
            return
        self._next_reconcile = time.monotonic() + RECONCILE_SECONDS
        token = writing_var.set(True)  # 1분마다 도는 확인은 운영 호출 집계에서 제외한다.
        try:
            await self._reconcile()
        except Exception as exc:  # noqa: BLE001 - 다음 차례에 다시 본다. 원문에는 내부 주소가 있을 수 있다.
            _LOGGER.warning("ops schedule reconcile failed (%s)", type(exc).__name__)
        finally:
            writing_var.reset(token)

    async def stop(self) -> None:
        self._stop.set()
        if self._task is not None:
            self._task.cancel()
            with suppress(asyncio.CancelledError):
                await self._task
        try:
            await self.bridge.step_down()
        finally:
            try:
                await self.http.aclose()
            finally:
                await self.leader_engine.dispose()
