"""앱별 HTTP 집계와 수집 시점의 DB 상태를 Prometheus text 0.0.4로 제공한다."""

from __future__ import annotations

import asyncio
from functools import partial
from threading import Lock

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from kortravelcommon.ops.resource_router import can_read_resources
from kortravelcommon.prometheus_http import (
    HttpObservation,
    escape_label_value,
    instrument_http,
    metric_route,
)
from kortravelcommon.provider_keys.metrics import provider_keys_exposition
from kortravelcommon.sync_freshness_metrics import collect_scrape_group
from kortravelcommon.web.metrics_auth import bearer_metrics_dependency
from sqlalchemy import func, select

from app.core import ops_live
from app.core.admin_headers import ROLES_HEADER, SECRET_HEADER
from app.core.config import Settings
from app.core.problems import ProblemCode
from app.core.time_utils import now_utc, serialize_utc
from app.models import ForestCollectionState, SourceFeature, SourceFeatureSupplement
from app.service_exports import reference_stale_after
from app.services.source_features import DATASETS

_PATH = f"{ops_live.OPS_PREFIX}/metrics"
_REQUESTS = "forest_http_requests_total"
_DURATION = "forest_http_request_duration_seconds"


_READ_TIMEOUT_SECONDS = 2.0


async def _source_gauges(session_factory, settings: Settings) -> list[str]:
    """원천별 마지막 성공 나이와 내보내기가 멈추는 기준. 한 번도 성공하지 않은 원천은 제외한다."""
    async with session_factory() as session:
        states = (await session.scalars(select(ForestCollectionState).where(
            ForestCollectionState.source.in_(tuple(DATASETS)),
            ForestCollectionState.last_success_at.is_not(None),
        ).order_by(ForestCollectionState.source))).all()
    now = now_utc()
    lines = ["# TYPE forest_source_states gauge", f"forest_source_states {len(states)}"]
    for name, value in (
        ("last_success_age_seconds", lambda row: max(0, int((now - serialize_utc(row.last_success_at)).total_seconds()))),
        ("stale_threshold_seconds", lambda row: int(reference_stale_after(row.source).total_seconds())),
        ("last_attempt_failed", lambda row: int(row.last_error is not None)),
    ):
        metric = f"forest_source_{name}"
        lines.append(f"# TYPE {metric} gauge")
        lines.extend(f'{metric}{{source="{row.source}"}} {value(row)}' for row in states)
    return lines


async def _link_gauges(session_factory, _settings: Settings) -> list[str]:
    """보강 자료가 붙은 짝의 수. `name`이 줄고 `trail_unknown`이나 `kept`가 늘면 원천이나 장소의 이름이 바뀐 것이다."""
    table = SourceFeatureSupplement
    async with session_factory() as session:
        rows = (await session.execute(select(SourceFeature.source, table.match, func.count()).join(
            SourceFeature, SourceFeature.id == table.supplement_id).group_by(SourceFeature.source, table.match).order_by(
            SourceFeature.source, table.match))).all()
    return ["# TYPE forest_source_links gauge", *(
        f'forest_source_links{{source="{escape_label_value(source)}",match="{escape_label_value(match)}"}} {count}' for source, match, count in rows)]


_READS = {"source_freshness": _source_gauges, "source_links": _link_gauges}


class HttpMetrics:
    def __init__(self) -> None:
        self._lock = Lock()
        self._errors = dict.fromkeys(_READS, 0)
        self._samples: dict[tuple[str, str, int, str], tuple[int, float]] = {}

    async def collect(self, request: Request, settings: Settings) -> str:
        async def read_group(operation: str) -> list[str]:
            async with asyncio.timeout(_READ_TIMEOUT_SECONDS):
                return await _READS[operation](request.app.state.session_factory, settings)

        def count_error(operation: str) -> None:
            with self._lock:
                self._errors[operation] += 1

        lines = []
        for operation in _READS:
            group = await collect_scrape_group(
                partial(read_group, operation), on_error=partial(count_error, operation)
            )
            if group is not None:
                lines.extend(group)
        lines.append("# TYPE forest_metrics_errors_total counter")
        with self._lock:
            for operation, count in self._errors.items():
                lines.append(f'forest_metrics_errors_total{{operation="{operation}"}} {count}')
        shared = provider_keys_exposition("forest", request.app.state.provider_keys) + request.app.state.service_token_usage.exposition()
        return self.render() + "\n".join(lines) + "\n" + shared.decode()

    async def measure(self, request: Request, call_next) -> Response:
        if request.url.path.rstrip("/") == _PATH:
            return await call_next(request)

        def observe(sample: HttpObservation, _response: Response | None) -> None:
            # 라우팅이 끝난 뒤 템플릿만 읽는다. 경로 값·쿼리·예외 문구는 레이블에 넣지 않는다.
            # 아직 받지 않은 보강 자료의 503만 `code`를 더해 경보가 서버 오류와 가른다(`app.service_exports`).
            code = ProblemCode.EXPORT_NO_HISTORY.value if getattr(request.state, "not_collected", False) else ""
            key = (sample.method, metric_route(request.scope), sample.status_code, code)
            with self._lock:
                count, seconds = self._samples.get(key, (0, 0.0))
                self._samples[key] = count + 1, seconds + sample.duration_seconds

        return await instrument_http(request.method, lambda: call_next(request), observe)

    def render(self) -> str:
        with self._lock:
            snapshot = self._samples.copy()
        counts = [f"# TYPE {_REQUESTS} counter"]
        durations = [f"# TYPE {_DURATION} summary"]
        for (method, route, status, code), (count, seconds) in sorted(snapshot.items()):
            route = escape_label_value(route)
            extra = f',code="{code}"' if code else ""
            labels = f'{{method="{method}",route="{route}",status="{status}"{extra}}}'
            counts.append(f"{_REQUESTS}{labels} {count}")
            durations.append(f"{_DURATION}_count{labels} {count}")
            durations.append(f"{_DURATION}_sum{labels} {seconds}")
        return "\n".join(counts + durations) + "\n"


def install_http_metrics(app: FastAPI, runtime: ops_live.OpsRuntime, *, not_found_detail: str) -> None:
    metrics = HttpMetrics()
    app.middleware("http")(metrics.measure)
    principal = ops_live.principal_dependency(runtime, not_found_detail=not_found_detail)

    settings = runtime.settings
    secret = settings.forest_metrics_token
    token = secret.get_secret_value() if secret else None
    if token in {
        (settings.forest_admin_write_token or "").strip(),
        (settings.forest_service_export_token or "").strip(),
        (settings.forest_service_export_token_next or "").strip(),
    }:
        token = None
    bearer = bearer_metrics_dependency(token)

    async def authorize(request: Request) -> None:
        if "authorization" in request.headers:
            if (len(request.headers.getlist("authorization")) != 1
                    or SECRET_HEADER in request.headers
                    or ROLES_HEADER in request.headers):
                raise HTTPException(status_code=404, detail=not_found_detail)
            bearer(request)
            return
        caller = await principal(request)
        if not can_read_resources(caller.scopes):
            raise HTTPException(status_code=403, detail="지표 조회 권한이 없습니다.")

    @app.get(_PATH, include_in_schema=False, dependencies=[Depends(authorize)])
    async def scrape(request: Request) -> Response:
        return Response(await metrics.collect(request, settings), media_type="text/plain; version=0.0.4",
                        headers={"Cache-Control": "no-store"})
