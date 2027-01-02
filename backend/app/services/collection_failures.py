"""수집 실패의 종류와 다시 실행할지를 정한다. 수집 상태, Dagster 실패 metadata, 관리 화면이 같은 코드를 쓴다.

판정은 `kortravelcommon.provider_errors`가 한다. 여기서는 forest가 부르는 라이브러리의 분류만 더한다. HTTP 상태는 공용 목록
(408·425·429·500·502·503·504)만 일시 오류로 본다. 라이브러리와 같은 목록이다.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from contextvars import ContextVar
from datetime import timedelta

from knps.exceptions import KnpsApiError
from kortravelcommon.provider_errors import ProviderErrorPolicy, Verdict, pg_verdict, retry_after
from krforest.exceptions import ForestApiError
from krmount import MountError, PageMismatchError

from app.services.schema_drift import SOURCE_SCHEMA_DRIFT, is_schema_drift_error

#: `python-datagokr-api`의 `TransportError`는 재시도 여부를 알려 주지 않는다. 상태 코드가 없으면 연결 실패다.
PROVIDER_ERRORS = ProviderErrorPolicy(
    transient_types=frozenset({("datagokr", "TransportError")}),
    quota_result_codes={"krmount": "result_code"},
)
#: 공공데이터포털이 HTTP 200 본문으로 알리는 서버 쪽 일시 오류(응용·DB·HTTP·서비스 연결)와 키 오류.
#: 라이브러리는 본문 오류를 `retryable=False`로 두고 부르는 쪽이 코드로 정하게 한다.
_TRANSIENT_RESULT_CODES = frozenset({"01", "1", "02", "2", "04", "4", "05", "5"})
_AUTH_RESULT_CODES = frozenset({"20", "21", "30", "31", "32", "33"})

COLLECTION_FAILED = "COLLECTION_FAILED"
SHRINK_REFUSED = "SOURCE_FEATURE_SHRINK_REFUSED"
SOURCE_EMPTY = "SOURCE_FEATURE_EMPTY"
CHANGE_REFUSED = "SOURCE_FEATURE_CHANGE_REFUSED"
FIELD_COMPLETENESS_BLOCKED = "FIELD_COMPLETENESS_BLOCKED"
PROVIDER_AUTH = "PROVIDER_AUTH"
PROVIDER_RATE_LIMIT = "PROVIDER_RATE_LIMIT"
PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
PROVIDER_PAGE_MISMATCH = "PROVIDER_PAGE_MISMATCH"
DATABASE_RETRYABLE = "DATABASE_RETRYABLE"
RUN_DEADLINE_EXCEEDED = "RUN_DEADLINE_EXCEEDED"
RUN_WORKER_LOST = "RUN_WORKER_LOST"

#: 몇 시간 뒤 같은 요청이 성공할 수 있는 실패. 나머지는 사람이 원인을 고쳐야 한다.
RERUN_CODES = frozenset({
    PROVIDER_RATE_LIMIT, PROVIDER_UNAVAILABLE, PROVIDER_PAGE_MISMATCH, DATABASE_RETRYABLE, RUN_DEADLINE_EXCEEDED})
#: 여러 자료가 함께 실패했을 때 대표로 보일 순서. 사람이 고쳐야 하는 것이 먼저다.
_PRIORITY = (
    CHANGE_REFUSED, SHRINK_REFUSED, SOURCE_EMPTY, SOURCE_SCHEMA_DRIFT, PROVIDER_AUTH, COLLECTION_FAILED, PROVIDER_RATE_LIMIT,
    PROVIDER_PAGE_MISMATCH, PROVIDER_UNAVAILABLE, DATABASE_RETRYABLE, RUN_DEADLINE_EXCEEDED)
FAILURE_CODES = frozenset({*_PRIORITY, FIELD_COMPLETENESS_BLOCKED, RUN_WORKER_LOST})

#: 자동 재실행 간격과 횟수. 하루를 넘겨 보므로 자정에 초기화되는 호출 한도도 풀린다.
RERUN_DELAY = timedelta(hours=6)
RERUN_LIMIT = 4
_RERUN_DELAY_MAX = timedelta(hours=24)

#: 지금 실행의 시간 상한. 취소가 상한 때문인지 가른다.
run_deadline: ContextVar[asyncio.Timeout | None] = ContextVar("forest_run_deadline", default=None)


class RunDeadlineExceeded(TimeoutError):
    """실행 시간 상한을 넘었다. 받은 페이지는 남아 다음 실행이 이어 받는다."""


class MissingServiceKeyError(RuntimeError):
    """제공기관 키가 필요한 데이터셋인데 설정이 비었다."""


class SourceFileError(RuntimeError):
    """제공기관이 파일을 주지 않았거나 파일 정보의 형식이 바뀌었다. 문장에는 자료 번호와 라이브러리의 고정 문구만 넣는다."""


class PartlyUnreadError(SourceFileError):
    """읽지 못한 행이 있다. 읽은 항목은 이미 반영했고, 없어 보이는 항목은 그대로 두었다."""


#: 작은 집합에서 한 번에 사라져도 되는 수. 큰 집합은 설정의 비율로 본다.
SMALL_SET_LOSSES = 2


def allowed_losses(count: int, ratio: float) -> float:
    """이유 없이 잃어도 되는 수. 작은 집합은 비율로 재면 하나만 줄어도 막히므로 `SMALL_SET_LOSSES`까지 둔다. 전부를 잃을 수는 없다."""
    return max(count * ratio, min(SMALL_SET_LOSSES, count - 1))


class ShrunkSourceFeatureSetError(RuntimeError):
    """이유를 모르는 부재가 상한을 넘었다. 직전 집합을 그대로 둔다."""


class ChangedSourceFeatureSetError(RuntimeError):
    """같은 식별자가 다른 장소를 가리키거나 위치 값이 사라졌다. 직전 집합을 그대로 둔다."""


class EmptySourceFeatureSetError(RuntimeError):
    """원천이 저장할 항목을 하나도 주지 않았다. 직전 집합을 그대로 둔다."""


class IncompleteSourceCollectionError(RuntimeError):
    """여러 자료 가운데 일부가 실패해 아무것도 바꾸지 않았다. `failures`는 자료 번호별 원인이다."""

    def __init__(self, message: str, failures: Mapping[str, BaseException]) -> None:
        super().__init__(message)
        self.failures = dict(failures)


def _mount_error(exc: BaseException) -> MountError | None:
    current: BaseException | None = exc
    for _ in range(8):
        if current is None or isinstance(current, MountError):
            return current
        current = current.__cause__
    return None


def _failure_kind(exc: BaseException) -> str | None:
    """`python-krforest-api`와 `python-knps-api`가 HTTP 200 본문의 오류까지 나눈 분류. 상태 코드가 없을 때 이것으로 가른다."""
    return exc.failure_kind if isinstance(exc, (ForestApiError, KnpsApiError)) else None


def is_transient(exc: BaseException) -> bool:
    """잠시 뒤 같은 요청이 성공할 수 있는가. 한도 초과와 형식 변경은 아니다."""
    mount = _mount_error(exc)
    if mount is not None and mount.result_code in _TRANSIENT_RESULT_CODES:
        return True
    if _failure_kind(exc) in ("server", "page_mismatch") and getattr(exc, "status_code", None) is None:
        return True
    return PROVIDER_ERRORS.is_transient(exc)


def failure_code(exc: BaseException) -> str:
    """실패 하나를 고정 코드로 바꾼다. 모르는 실패는 `COLLECTION_FAILED`다."""
    if isinstance(exc, IncompleteSourceCollectionError):
        codes = {failure_code(item) for item in exc.failures.values()}
        return next((code for code in _PRIORITY if code in codes), COLLECTION_FAILED)
    deadline = run_deadline.get()
    if isinstance(exc, RunDeadlineExceeded) or (
            isinstance(exc, asyncio.CancelledError) and deadline is not None and deadline.expired()):
        return RUN_DEADLINE_EXCEEDED
    if isinstance(exc, ShrunkSourceFeatureSetError):
        return SHRINK_REFUSED
    if isinstance(exc, EmptySourceFeatureSetError):
        return SOURCE_EMPTY
    if isinstance(exc, ChangedSourceFeatureSetError):
        return CHANGE_REFUSED
    if type(exc).__name__ == "FieldCompletenessDegradedError":
        return FIELD_COMPLETENESS_BLOCKED
    if isinstance(exc, SourceFileError) or is_schema_drift_error(exc):
        return SOURCE_SCHEMA_DRIFT
    mount = _mount_error(exc)
    status = getattr(mount or exc, "status_code", None)
    kind = _failure_kind(exc)
    if isinstance(mount, PageMismatchError) or kind == "page_mismatch":
        return PROVIDER_PAGE_MISMATCH
    if isinstance(exc, MissingServiceKeyError) or status in (401, 403) or kind == "auth" or (
            mount is not None and mount.result_code in _AUTH_RESULT_CODES):
        return PROVIDER_AUTH
    if status == 429 or kind == "rate_limit" or PROVIDER_ERRORS.classify(exc) is Verdict.QUOTA:
        return PROVIDER_RATE_LIMIT
    if pg_verdict(exc) is Verdict.TRANSIENT:
        return DATABASE_RETRYABLE
    return PROVIDER_UNAVAILABLE if is_transient(exc) else COLLECTION_FAILED


def rerun_delay(exc: BaseException) -> timedelta | None:
    """자동으로 다시 실행할 때까지의 시간. 다시 해도 낫지 않으면 None이다.

    여러 자료가 실패했으면 모두 나을 수 있을 때만 다시 실행한다. 하나라도 사람이 고쳐야 하면 다시 받아도 확정하지 못한다.
    제공기관이 더 오래 기다리라고 하면(`Retry-After`) 하루까지 따른다.
    """
    causes = list(exc.failures.values()) if isinstance(exc, IncompleteSourceCollectionError) else [exc]
    if not all(failure_code(item) in RERUN_CODES for item in causes):
        return None
    hinted = timedelta(seconds=max((retry_after(item) or 0 for item in causes), default=0))
    return min(max(RERUN_DELAY, hinted), _RERUN_DELAY_MAX)
