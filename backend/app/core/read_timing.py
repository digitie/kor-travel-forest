"""조회 관측: 본문/질의/매개변수 없이 route template와 비용만 기록한다.

구현은 `kortravelcommon.web.timing`(`ServerTimingMiddleware`)이 정본이다. 이 모듈은 forest의 임계·항상 기록
경로·앱 계수(`page_builds`·`fingerprint_calculations`)만 정한다. 로그 한 줄(`slow_request`·`export_request`)과
Server-Timing 필드의 뜻·읽는 법은 docs/runbooks/request-timing-logs.md를 따른다.
"""

from __future__ import annotations

from kortravelcommon.web import timing as _timing
from kortravelcommon.web.timing import (
    RequestTiming as ReadTiming,
)
from kortravelcommon.web.timing import (
    ServerTimingMiddleware,
    count,
    current_timing,
    observe_engine,
    observe_native_statement,
)
from starlette.types import ASGIApp

__all__ = [
    "ALWAYS_LOGGED_PATH_PREFIXES", "DEFAULT_SLOW_EXPORT_THRESHOLD_MS", "DEFAULT_SLOW_REQUEST_THRESHOLD_MS",
    "FINGERPRINT_CALCULATIONS", "LOGGER_NAME", "PAGE_BUILDS", "ReadTiming", "ReadTimingMiddleware", "current_timing",
    "observe_engine", "observe_fingerprint", "observe_native_statement", "observe_page_build",
]

#: 요청 관측 로그를 남기는 logger 이름(공용 모듈). 운영 로그 파싱·시험은 이 이름으로 거른다.
LOGGER_NAME = _timing.__name__
#: 느린 요청 로그의 기본 임계(ms). 운영 값은 Settings `slow_request_threshold_ms`
#: (env `SLOW_REQUEST_THRESHOLD_MS`)로 바꾼다.
DEFAULT_SLOW_REQUEST_THRESHOLD_MS = 1000
#: export 경로(`ALWAYS_LOGGED_PATH_PREFIXES`)의 느린 요청 임계(ms). 운영 값은 Settings `slow_export_threshold_ms`
#: (env `SLOW_EXPORT_THRESHOLD_MS`). export는 쪽당 수백 행을 내는 배치 읽기라 화면 요청 기준(1초)이면
#: 정상 쪽(fuel-stations 500행 약 1.7MB, 운영 중앙 2.7초)이 `slow_request`를 채워 화면 쪽 느린 요청을 가린다
#: (2026-11-29 배포 뒤 342건 중 285건). export는 어차피 모든 요청이 `export_request`로 남는다.
DEFAULT_SLOW_EXPORT_THRESHOLD_MS = 5000
#: 지연과 무관하게 모든 요청을 한 줄씩 남기는 경로 접두어. Map 소비자 export(ADR-013)는 하루 수백 건
#: 규모라 1초 미만 요청까지 남겨야 서버 쪽 지연 분포(p50/p95)와 cold/warm 구분을 만들 수 있다.
ALWAYS_LOGGED_PATH_PREFIXES = ("/v1/service/exports/",)
#: 앱 계수. Server-Timing에서는 `pool`·`loop_cpu` 뒤, 로그 줄에서는 `error=` 뒤에 등록 순서로 실린다(0이어도 싣는다).
PAGE_BUILDS = "page_builds"
FINGERPRINT_CALCULATIONS = "fingerprint_calculations"

#: 시험이 요청 밖에서 계수 문맥을 직접 열 때 쓴다(공용 모듈의 ContextVar).
_current = _timing._CURRENT


def observe_page_build() -> None:
    count(PAGE_BUILDS)


def observe_fingerprint() -> None:
    count(FINGERPRINT_CALCULATIONS)


class ReadTimingMiddleware(ServerTimingMiddleware):
    """forest 설정을 고정한 `ServerTimingMiddleware`. 내부 소비자(Map)용이라 Server-Timing 헤더를 켠다."""

    def __init__(self, app: ASGIApp, slow_threshold_ms: float = DEFAULT_SLOW_REQUEST_THRESHOLD_MS,
                 slow_export_threshold_ms: float = DEFAULT_SLOW_EXPORT_THRESHOLD_MS) -> None:
        if slow_threshold_ms < 0:
            raise ValueError("slow_threshold_ms는 0 이상이어야 합니다.")
        if slow_export_threshold_ms < 0:
            raise ValueError("slow_export_threshold_ms는 0 이상이어야 합니다.")
        super().__init__(
            app,
            slow_threshold_ms=slow_threshold_ms,
            path_thresholds_ms={prefix: slow_export_threshold_ms for prefix in ALWAYS_LOGGED_PATH_PREFIXES},
            always_log_prefixes=ALWAYS_LOGGED_PATH_PREFIXES,
            always_label="export_request",
            header=True,
            counters=(PAGE_BUILDS, FINGERPRINT_CALCULATIONS),
        )
