# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""Forest 콘솔에서 허용하는 Dagster operation과 저장소 경계."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import httpx
from kortravelcommon.dagster_diagnostics import (
    TERMINAL_RUN_STATUSES,
    TICK_STATUSES,
    UNFINISHED_RUN_STATUSES,
)
from kortravelcommon.dagster_ops import RunAction, execute_run_action, supports_full_reexecution
from kortravelcommon.dagster_run_scope import matches_run, matches_run_events
from kortravelcommon.http import bounded_request
from kortravelcommon.ops.dagster_bridge import DagsterUnavailable

from app.core.ops_bridge import REPOSITORY, _graphql_url

# 받아 온 상태의 분류는 호스트 버전과 무관하다. 조회할 때만 옛 호스트의 enum을 구분한다.
_SUSPENDED_SINCE = (1, 13, 35)
UNFINISHED = UNFINISHED_RUN_STATUSES
TERMINAL = TERMINAL_RUN_STATUSES
LAUNCHABLE = frozenset({
    "recreation_forest_collection_job", "arboretum_collection_job", "forest_welfare_collection_job",
    "mountain_course_collection_job", "trail_point_collection_job", "visitor_center_collection_job",
    "shelter_collection_job", "campground_collection_job", "restroom_collection_job", "geosite_collection_job",
    "park_trail_collection_job", "protected_area_collection_job", "mountain_trail_collection_job",
    "dulle_trail_collection_job", "landslide_forecast_collection_job",
    "trail_control_collection_job", "visit_course_collection_job", "trail_section_collection_job",
    "camp_shelter_collection_job", "visitor_office_collection_job", "park_overview_collection_job",
    "reservation_unit_collection_job", "scenic_resource_collection_job", "viewpoint_collection_job",
    "recreation_detail_collection_job", "arboretum_detail_collection_job", "healing_forest_collection_job",
    "barrier_free_trail_collection_job", "garden_collection_job", "kid_forest_collection_job",
    "renowned_forest_collection_job", "ecotour_place_collection_job", "top_mountain_collection_job",
    "trail_grade_collection_job", "mountain_info_collection_job", "dulle_section_collection_job",
    "trail_facility_collection_job", "mountain_peak_collection_job",
})
SOURCE_RUN_TAG = "kortravel/operator-source-run"
SUBMISSION_TAG = "kortravel/ops-submission"
_NAME = re.compile(r"[A-Za-z0-9_]{1,200}")

# 네 상태를 모두 지정해야 Dagster가 전체 이력 순위 계산 대신 대상별 최신 한 건을 읽는다.
DOCUMENTS: Mapping[str, str] = {
    "KtOpsForestHostVersion": "query KtOpsForestHostVersion { version }",
    "KtOpsForestCatalog": """
query KtOpsForestCatalog($selector: RepositorySelector!) {
  repositoryOrError(repositorySelector: $selector) {
    __typename
    ... on Repository {
      name location { name }
      jobs { name hasLaunchExecutionPermission }
      assetNodes { id }
      schedules {
        name pipelineName cronSchedule executionTimezone defaultStatus
        scheduleState { id status hasStartPermission hasStopPermission ticks(limit: 1, statuses: [TICK_STATUSES]) { status timestamp runIds } }
        futureTicks(limit: 1) { results { timestamp } }
      }
      sensors {
        name defaultStatus targets { pipelineName }
        sensorState { id status hasStartPermission hasStopPermission ticks(limit: 1, statuses: [TICK_STATUSES]) { status timestamp runIds } nextTick { timestamp } }
      }
    }
  }
}""".replace("TICK_STATUSES", ", ".join(TICK_STATUSES)),
    "KtOpsForestRuns": """
query KtOpsForestRuns($filter: RunsFilter!, $cursor: String, $limit: Int!) {
  runsOrError(filter: $filter, cursor: $cursor, limit: $limit) {
    __typename
    ... on Runs { results {
      runId jobName status startTime endTime updateTime
      repositoryOrigin { repositoryLocationName repositoryName }
      tags { key value }
    } }
  }
}""",
    "KtOpsForestRunDetail": """
query KtOpsForestRunDetail($runId: ID!) {
  runOrError(runId: $runId) {
    __typename
    ... on Run {
      runId jobName status startTime endTime updateTime parentRunId
      canTerminate hasTerminatePermission hasReExecutePermission
      mode solidSelection stepKeysToExecute assetSelectionCount assetCheckSelectionCount
      repositoryOrigin { repositoryLocationName repositoryName }
      tags { key value }
      stepStats { stepKey status startTime endTime attempts { startTime } }
    }
  }
}""",
    # 로그 자체에는 저장소 정보가 없어 같은 query에서 범위가 묶인 Run을 먼저 반환시킨다.
    "KtOpsForestRunEvents": """
query KtOpsForestRunEvents($filter: RunsFilter!, $cursor: String, $limit: Int!) {
  runsOrError(filter: $filter, limit: 1) {
    __typename
    ... on Runs { results {
      runId repositoryOrigin { repositoryLocationName repositoryName }
      eventConnection(afterCursor: $cursor, limit: $limit) {
        __typename cursor hasMore events {
          __typename
          ... on MessageEvent { runId message timestamp level stepKey eventType }
          ... on ExecutionStepFailureEvent { failureMetadata { metadataEntries {
            label ... on TextMetadataEntry { text } ... on IntMetadataEntry { intValue }
            ... on FloatMetadataEntry { floatValue } ... on BoolMetadataEntry { boolValue }
            ... on JsonMetadataEntry { jsonString }
          } } }
          ... on DisplayableEvent { metadataEntries {
            label ... on TextMetadataEntry { text } ... on IntMetadataEntry { intValue }
            ... on FloatMetadataEntry { floatValue } ... on BoolMetadataEntry { boolValue }
            ... on JsonMetadataEntry { jsonString }
          } }
        }
      }
    } }
  }
}""",
    "KtOpsForestLaunch": """
mutation KtOpsForestLaunch($requestId: String!, $params: ExecutionParams!) {
  result: launchIdempotentRun(requestId: $requestId, executionParams: $params) {
    __typename
    ... on IdempotentLaunchRunSuccess { replayed run {
      runId jobName status repositoryOrigin { repositoryLocationName repositoryName }
    } }
  }
}""",
    "KtOpsForestCancel": """
mutation KtOpsForestCancel($runId: String!) {
  result: terminateRun(runId: $runId, terminatePolicy: SAFE_TERMINATE) {
    __typename ... on TerminateRunSuccess { run { runId } }
  }
}""",
    "KtOpsForestForceTerminate": """
mutation KtOpsForestForceTerminate($runId: String!) {
  result: terminateRun(runId: $runId, terminatePolicy: MARK_AS_CANCELED_IMMEDIATELY) {
    __typename ... on TerminateRunSuccess { run { runId } }
  }
}""",
    "KtOpsForestStartSchedule": """
mutation KtOpsForestStartSchedule($selector: ScheduleSelector!) {
  result: startSchedule(scheduleSelector: $selector) { __typename }
}""",
    "KtOpsForestStopSchedule": """
mutation KtOpsForestStopSchedule($id: String!) {
  result: stopRunningSchedule(id: $id) { __typename }
}""",
    "KtOpsForestStartSensor": """
mutation KtOpsForestStartSensor($selector: SensorSelector!) {
  result: startSensor(sensorSelector: $selector) { __typename }
}""",
    "KtOpsForestStopSensor": """
mutation KtOpsForestStopSensor($id: String!) {
  result: stopSensor(id: $id) { __typename }
}""",
}
_COMMON_REEXECUTE = frozenset({
    "DagsterOperatorRun", "DagsterOperatorActiveRetry", "DagsterOperatorReplayConfig",
    "DagsterOperatorFullPlan", "DagsterOperatorReexecute",
})


def valid_name(value: str) -> bool:
    return _NAME.fullmatch(value) is not None and not value.startswith("__")


def uuid_text(value: Any) -> str | None:
    try:
        return str(UUID(value)) if isinstance(value, str) else None
    except ValueError:
        return None


def tags_for(run: Mapping[str, Any]) -> dict[str, str]:
    return {tag["key"]: tag["value"] for tag in run.get("tags") or []
            if isinstance(tag, dict) and isinstance(tag.get("key"), str) and isinstance(tag.get("value"), str)}


def reexecution_possible(run: dict[str, Any]) -> bool:
    keys = tags_for(run).keys()
    return (run.get("status") == "FAILURE" and run.get("hasReExecutePermission") is True
            and supports_full_reexecution(run, keys))


def instigator_state(kind: str, item: dict[str, Any]) -> dict[str, Any]:
    return item.get(f"{kind}State") or {}


def instigator_status(kind: str, item: dict[str, Any]) -> str:
    status = instigator_state(kind, item).get("status")
    if status == "DECLARED_IN_CODE":
        status = item.get("defaultStatus")
    return status if status in {"RUNNING", "STOPPED"} else "UNKNOWN"


class OpsDagster:
    def __init__(self, location: str, url: str) -> None:
        self.location = location
        self.url = url
        self.client: httpx.AsyncClient | None = None

    @property
    def selector(self) -> dict[str, str]:
        return {"repositoryLocationName": self.location, "repositoryName": REPOSITORY}

    def owns(self, run: object, *, expected_run_id: str | None = None) -> bool:
        return matches_run(run, location=self.location, repository=REPOSITORY, expected_run_id=expected_run_id)

    def run_filter(self, **filters: Any) -> dict[str, Any]:
        return {
            **filters,
            "tags": [{"key": ".dagster/repository", "value": f"{REPOSITORY}@{self.location}"},
                     *filters.get("tags", [])],
        }

    async def _send(
        self, name: str, document: str, variables: Mapping[str, Any], *, seconds: float = 10,
    ) -> dict[str, Any]:
        """응답 본문 전체. `errors`는 부르는 쪽이 본다."""
        try:
            url = _graphql_url(self.url)
            if self.client is None:
                self.client = httpx.AsyncClient(follow_redirects=False, trust_env=False)
            response = await bounded_request(
                self.client, "POST", url, json={"query": document, "operationName": name, "variables": variables},
                max_response_bytes=4 * 1024 * 1024, total_timeout_seconds=seconds,
                # 따로 주지 않으면 httpx가 5초 동안 답이 없을 때 끊는다.
                timeout=httpx.Timeout(seconds, connect=5),
            )
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError, TimeoutError) as exc:
            raise DagsterUnavailable(type(exc).__name__) from exc
        if not isinstance(payload, dict):
            raise DagsterUnavailable("GRAPHQL_ERROR")
        return payload

    async def _data(self, name: str, document: str, variables: Mapping[str, Any]) -> dict[str, Any]:
        payload = await self._send(name, document, variables)
        if payload.get("errors") or not isinstance(payload.get("data"), dict):
            raise DagsterUnavailable("GRAPHQL_ERROR")
        return payload["data"]

    async def execute(self, name: str, variables: Mapping[str, Any]) -> dict[str, Any]:
        return await self._data(name, DOCUMENTS[name], variables)

    async def common(self, document: str, variables: Mapping[str, Any]) -> dict[str, Any]:
        """공용 수집 화면이 만든 문서를 보내고 응답 본문 전체를 돌려준다. 사용자 입력은 변수에만 들어간다."""
        match = re.match(r"\s*(?:query|mutation)\s+(\w+)", document)
        if match is None:
            raise ValueError("이름 없는 Dagster 문서입니다.")
        # 주기를 저장하면 코드 위치를 다시 읽는다. 그동안 답이 오지 않는다.
        return await self._send(match.group(1), document, variables, seconds=30)

    async def catalog(self) -> dict[str, Any]:
        data = await self.execute("KtOpsForestCatalog", {"selector": self.selector})
        repo = data.get("repositoryOrError") or {}
        if (repo.get("__typename") != "Repository" or repo.get("name") != REPOSITORY
                or (repo.get("location") or {}).get("name") != self.location):
            raise DagsterUnavailable("REPOSITORY_UNAVAILABLE")
        return repo

    async def run(self, run_id: str) -> dict[str, Any] | None:
        if not uuid_text(run_id):
            return None
        node = (await self.execute("KtOpsForestRunDetail", {"runId": run_id})).get("runOrError")
        if not isinstance(node, dict) or node.get("__typename") not in ("Run", "RunNotFoundError"):
            raise DagsterUnavailable("RUN_UNAVAILABLE")
        return node if node["__typename"] == "Run" and self.owns(node, expected_run_id=run_id) else None

    async def _run_rows(self, limit: int, cursor: str | None, filters: dict[str, Any]) -> list[Any]:
        statuses = filters.get("statuses")
        if statuses and "SUSPENDED" in statuses:
            # 호스트 교체 뒤에도 직전 버전으로 판단하지 않는다. 확인 실패를 빈 실행 목록으로
            # 처리하면 대기 중인 작업을 중복 실행할 수 있어 조회 자체를 실패시킨다.
            version = (await self.execute("KtOpsForestHostVersion", {})).get("version")
            if not isinstance(version, str) or not re.fullmatch(r"[0-9]{1,6}\.[0-9]{1,6}\.[0-9]{1,6}", version):
                raise DagsterUnavailable("HOST_VERSION_UNAVAILABLE")
            if tuple(map(int, version.split("."))) < _SUSPENDED_SINCE:
                compatible = [status for status in statuses if status != "SUSPENDED"]
                if not compatible:
                    # 단일 상태 검색을 무조건 조회로 넓히지 않는다.
                    return []
                filters = {**filters, "statuses": compatible}
        node = (await self.execute("KtOpsForestRuns", {
            "filter": self.run_filter(**filters), "cursor": cursor, "limit": limit,
        })).get("runsOrError")
        if not isinstance(node, dict) or node.get("__typename") != "Runs" or not isinstance(node.get("results"), list):
            raise DagsterUnavailable("RUNS_UNAVAILABLE")
        return node["results"]

    def _owned_runs(self, rows: list[Any]) -> list[dict[str, Any]]:
        return [row for row in rows if isinstance(row, dict) and self.owns(row) and uuid_text(row.get("runId"))]

    async def runs(self, *, limit: int, cursor: str | None = None, **filters: Any) -> tuple[list[dict[str, Any]], int]:
        rows = await self._run_rows(limit, cursor, filters)
        return self._owned_runs(rows), len(rows)

    async def run_page(self, *, page_size: int, cursor: str | None, **filters: Any) -> tuple[list[dict[str, Any]], str | None]:
        # 외부 실행만 있는 쪽도 원본 경계에서 전진한다. 다음 쪽 확인용 한 행은 소비하지 않는다.
        rows = await self._run_rows(page_size + 1, cursor, filters)
        window = rows[:page_size]
        next_key = None
        if len(rows) > page_size:
            last = window[-1]
            next_key = last.get("runId") if isinstance(last, dict) else None
            if not uuid_text(next_key) or next_key == cursor:
                raise DagsterUnavailable("RUNS_CURSOR_UNAVAILABLE")
        return self._owned_runs(window), next_key

    async def events(self, run_id: str, cursor: str | None, limit: int) -> dict[str, Any] | None:
        if await self.run(run_id) is None:
            return None
        node = (await self.execute("KtOpsForestRunEvents", {
            "filter": self.run_filter(runIds=[run_id]), "cursor": cursor, "limit": limit,
        })).get("runsOrError")
        if not isinstance(node, dict) or node.get("__typename") != "Runs" or not isinstance(node.get("results"), list):
            raise DagsterUnavailable("RUN_EVENTS_UNAVAILABLE")
        rows = node["results"]
        if not rows:
            return None
        if len(rows) != 1 or not isinstance(rows[0], dict):
            raise DagsterUnavailable("RUN_EVENTS_UNAVAILABLE")
        if not self.owns(rows[0], expected_run_id=run_id):
            return None
        connection = rows[0].get("eventConnection")
        if (not isinstance(connection, dict) or connection.get("__typename") != "EventConnection"
                or not matches_run_events(connection.get("events"), run_id)):
            raise DagsterUnavailable("RUN_EVENTS_UNAVAILABLE")
        for event in connection["events"]:
            if (not isinstance(event.get("__typename"), str) or not isinstance(event.get("level"), str)
                    or not isinstance(event.get("message"), str)
                    or any(event.get(key) is not None and not isinstance(event[key], str)
                           for key in ("stepKey", "eventType"))):
                raise DagsterUnavailable("RUN_EVENTS_UNAVAILABLE")
        return connection

    async def reexecute(self, run_id: str, correlation_tags: Mapping[str, str]) -> str:
        # Common이 원본 실행과 전체 실행 계획을 다시 확인하고 원본당 고정 제출 키를 사용한다.
        async def common_graphql(document: str, variables: dict[str, object]) -> dict[str, Any]:
            match = re.match(r"\s*(?:query|mutation)\s+(\w+)", document)
            name = match.group(1) if match else ""
            if name not in _COMMON_REEXECUTE:
                raise ValueError("Unregistered Common operation")
            if name == "DagsterOperatorReexecute":
                params = dict(variables["params"])
                metadata = dict(params["executionMetadata"])
                metadata["tags"] = [*metadata["tags"], *[
                    {"key": key, "value": value} for key, value in correlation_tags.items()
                ]]
                variables = {**variables, "params": {**params, "executionMetadata": metadata}}
            return {"data": await self._data(name, document, variables)}

        return str(await execute_run_action(
            common_graphql, run_id=UUID(run_id), action=RunAction.REEXECUTE,
            location_name=self.location, repository_name=REPOSITORY,
        ))

    async def aclose(self) -> None:
        if self.client is not None:
            await self.client.aclose()
