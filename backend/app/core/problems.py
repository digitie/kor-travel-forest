"""RFC 7807 problem의 기계 판독 사유 `code`와 `Retry-After` (ADR-013 개정 2026-11-24).

오류 본문은 지금처럼 `type/title/status/detail/instance` problem+json이고 한국어 `detail` 문장도 그대로다.
여기에 확장 멤버 `code`(UPPER_SNAKE 문자열)와 HTTP `Retry-After: <정수 초>` 헤더를 더한다. 사유를 따로 정하지 않은
오류의 `code`는 상태마다 같은 값(`DEFAULT_CODES`)이고, 상태 코드 말고 다른 뜻은 없다. 계약 전문은 `docs/architecture/service-exports.md`의 "503 응답" 절이다.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable, Mapping
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from kortravelcommon.ops.request_id import current_request_id
from kortravelcommon.web import db_errors as _db_errors
from kortravelcommon.web.db_errors import transient_cause
from kortravelcommon.web.problems import ProblemException, problem_body

from app.core.time_utils import serialize_utc

_logger = logging.getLogger(__name__)


class ProblemCode(StrEnum):
    #: T1 참조 집합(숲·산 원천)의 근거 수집 마지막 성공이 stale 기준을 넘었다.
    #: 다음 정기 수집이 성공하기 전에는 풀리지 않는다.
    EXPORT_SOURCE_NOT_CURRENT = "EXPORT_SOURCE_NOT_CURRENT"
    #: 근거 수집이 한 번도 성공하지 않았다.
    EXPORT_NO_HISTORY = "EXPORT_NO_HISTORY"
    #: snapshot admission 경합(55P03·40P01 재시도 뒤, 반복 40001·SnapshotRace, 경합 뒤 재시도가 예산을 다 씀).
    #: 수 초 안에 풀린다.
    EXPORT_BUSY = "EXPORT_BUSY"
    #: 요청 경로 본문 구성 예산(15초) 초과, snapshot 작업 안의 statement timeout(57014), 또는 본문 구성 중
    #: export handler 전체 상한(25초) 초과.
    EXPORT_PREPARE_TIMEOUT = "EXPORT_PREPARE_TIMEOUT"
    #: `/v1/service/exports/*`에서 pool checkout timeout·DB 접속 실패·PG 기동 중(57P03)·접속 수 초과(53300)·끊긴
    #: 연결 같은 일시 DB 불가, 또는 본문 구성 밖에서 export handler 전체 상한(25초) 초과. 다른 경로는 예전처럼 500이다.
    TRANSIENT_DB = "TRANSIENT_DB"


#: code별 기본 `Retry-After`(초). **힌트다** — 소비자가 정기 polling을 멈출 근거가 아니고, 값은 계약이 아니라 운영
#: 중에 바뀔 수 있다(계약은 code의 뜻이다). EXPORT_SOURCE_NOT_CURRENT는 수집 상태로 `source_retry_after_seconds`를
#: 계산한다.
RETRY_AFTER_SECONDS: dict[ProblemCode, int] = {
    ProblemCode.EXPORT_SOURCE_NOT_CURRENT: 1800,
    ProblemCode.EXPORT_NO_HISTORY: 3600,
    ProblemCode.EXPORT_BUSY: 10,
    ProblemCode.EXPORT_PREPARE_TIMEOUT: 60,
    ProblemCode.TRANSIENT_DB: 15,
}
#: TRANSIENT_DB 503과 snapshot 57014 503을 적용하는 경로 접두어. 공개·관리 경로는 일시 DB 오류도 예전처럼
#: 500이다.
SERVICE_EXPORT_PATH_PREFIX = "/v1/service/exports/"
#: EXPORT_SOURCE_NOT_CURRENT 계산값의 하한·상한(초). 상한은 1시간이다 — 다음 정기 수집이 7시간 뒤여도 그 사이
#: 수동·복구 수집이 성공할 수 있고, 힌트를 넘겨 짚어 늦게 다시 묻는 쪽(최신 집합을 놓침)이 몇 번 더 묻는 쪽(싼 503)보다 나쁘다.
SOURCE_RETRY_AFTER_MIN_SECONDS = 60
SOURCE_RETRY_AFTER_MAX_SECONDS = 3600
#: 진행 중인 수집이 예상 수행 시간을 넘겼을 때 다시 볼 간격(초).
SOURCE_RUN_OVERRUN_RETRY_SECONDS = 300
#: 진행 중 판정에서 실패 기록(`updated_at`)과 시작 기록(`last_started_at`)의 시계 차이 허용(같은 claim의 두 now_utc()).
_START_RECORD_TOLERANCE = timedelta(seconds=5)

#: 사유를 따로 정하지 않은 오류의 `code`. 여러 앱이 같은 값을 쓴다. 없는 경로와 인증 실패의 404가 같은 값이라 서로 구별되지 않는다.
DEFAULT_CODES = {
    401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "ROUTE_NOT_FOUND", 405: "METHOD_NOT_ALLOWED", 409: "CONFLICT",
    422: "VALIDATION_ERROR", 429: "RATE_LIMITED", 500: "INTERNAL_ERROR", 502: "BAD_GATEWAY", 503: "SERVICE_UNAVAILABLE",
    504: "GATEWAY_TIMEOUT",
}
OTHER_CODE = "HTTP_ERROR"
TRANSIENT_DB_DETAIL = "데이터베이스에 잠시 연결할 수 없습니다. 잠시 후 다시 요청하세요."


class CodedHTTPException(ProblemException):
    """앱 `ProblemCode`와 code별 기본 `Retry-After`를 쓰는 공용 `ProblemException`.

    본문·헤더 규칙(`Retry-After`는 1 이상 정수 초, `code`는 있을 때만)은 `kortravelcommon.web.problems`가 정본이다.
    """

    def __init__(
        self, status_code: int, detail: Any, *, code: ProblemCode, retry_after: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        seconds = RETRY_AFTER_SECONDS[code] if retry_after is None else retry_after
        super().__init__(status_code, detail, code=code, retry_after=seconds, headers=headers)


def unavailable(code: ProblemCode, detail: str, *, retry_after: int | None = None) -> CodedHTTPException:
    """503 + `code` + `Retry-After`. 호출자는 `raise unavailable(...)`로 쓴다."""
    return CodedHTTPException(503, detail, code=code, retry_after=retry_after)


def _clamp_source_seconds(seconds: float) -> int:
    return min(max(int(seconds), SOURCE_RETRY_AFTER_MIN_SECONDS), SOURCE_RETRY_AFTER_MAX_SECONDS)


def _aware(value: datetime | None) -> datetime | None:
    return serialize_utc(value) if value is not None else None


def source_retry_after_seconds(state: Any, expected_run: timedelta, *, now: datetime) -> int:
    """stale T1 집합의 `Retry-After` 힌트(초). 새 성공이 보일 것으로 기대되는 때까지, [60, 3600]으로 자른다.

    `state`는 `ForestCollectionState`(또는 같은 이름의 속성을 가진 객체)다.

    - **수집이 진행 중**(마지막 시작이 마지막 성공보다 뒤이고 그 뒤 실패 기록이 없으며, 시작한 지 예상 수행 시간의
      3배가 지나지 않음): `시작 + 예상 수행 시간 − now`. 예상을 넘겼으면 300초.
    - **그 밖**: 1800. 다음 실행 시각은 Dagster 일정이 정하므로 여기서는 모른다.

    힌트일 뿐이다. 소비자는 이 값 때문에 정기 polling을 멈추지 않는다.
    """
    default = RETRY_AFTER_SECONDS[ProblemCode.EXPORT_SOURCE_NOT_CURRENT]
    if state is None:
        return default
    started, success = _aware(state.last_started_at), _aware(state.last_success_at)
    updated = _aware(getattr(state, "updated_at", None))
    failed_after_start = (state.last_error is not None and updated is not None and started is not None
                          and updated > started + _START_RECORD_TOLERANCE)
    if (started is not None and (success is None or started > success) and not failed_after_start
            and now - started < 3 * expected_run):
        remaining = (started + expected_run - now).total_seconds()
        return _clamp_source_seconds(remaining if remaining > 0 else SOURCE_RUN_OVERRUN_RETRY_SECONDS)
    return default


def forest_problem(*, status: int, detail: Any, instance: str, code: str | None = None,
                   errors: Iterable[Mapping[str, Any]] = ()) -> dict[str, Any]:
    """모든 오류 본문에 요청 번호(`X-Request-ID`와 같은 값)와 칸별 오류를 더한다.

    `errors`는 `safe_validation_errors()`의 결과다. PinVi는 `DEFAULT_CODES`의 값을 사유가 없는 것으로 읽어 5xx를 장애로 센다.
    표에 없는 값을 기본으로 넣지 않는다.
    """
    return problem_body(status=status, detail=detail, instance=instance, code=code or DEFAULT_CODES.get(status, OTHER_CODE), extra={
        "request_id": current_request_id() or "-",
        "errors": [{"field": ".".join(map(str, error["loc"])), "message": error["msg"]} for error in errors],
    })


class DatabaseConnectError(ConnectionError):
    """API 엔진의 DB 접속 단계 실패(거부·주소·네트워크). 원래 예외는 `__cause__`에 남는다.

    `ConnectionError`(OSError)를 그대로 상속하므로 기존 `except OSError` 처리는 같게 동작한다.
    """


class DatabaseConnectTimeout(DatabaseConnectError, TimeoutError):
    """asyncpg 접속 timeout. `except TimeoutError` 처리도 그대로 잡는다."""


def database_sqlstate(exc: BaseException) -> str | None:
    """`orig`→`__cause__` 사슬의 SQLSTATE(공용 `web.db_errors.sqlstate`). `__context__`는 보지 않는다."""
    return _db_errors.sqlstate(exc)


def is_transient_db_error(exc: BaseException) -> bool:
    """잠시 뒤 다시 부르면 풀릴 DB 불가인가(공용 `web.db_errors`). 원인 불명 DB 오류·문장 오류는 False(계속 500).

    문장 상한(57014)·경합(55P03·40P01·40001)은 export snapshot이 따로 code로 가르므로 `contention=False`다.
    공용판은 SQLSTATE 없는 `OperationalError`(접속 거부·끊김)를 인증·접속 규칙 오류가 아니면 일시 장애로 본다.
    """
    return _db_errors.is_transient_db_error(exc, contention=False, extra_types=(DatabaseConnectError,))


__all__ = [
    "DEFAULT_CODES", "OTHER_CODE", "RETRY_AFTER_SECONDS", "SERVICE_EXPORT_PATH_PREFIX", "TRANSIENT_DB_DETAIL",
    "CodedHTTPException", "DatabaseConnectError", "DatabaseConnectTimeout", "ProblemCode",
    "database_sqlstate", "forest_problem", "is_transient_db_error", "problem_body", "source_retry_after_seconds", "transient_cause",
    "unavailable",
]
