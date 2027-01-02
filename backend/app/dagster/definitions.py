"""DB transaction 경계를 명시한 Dagster 수집 job 정의."""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
import logging
import sys
import time
import traceback
from collections.abc import Awaitable, Callable
from typing import Any

from dagster import (
    DagsterExecutionInterruptedError, DagsterRunStatus, DefaultScheduleStatus, DefaultSensorStatus, Definitions, Failure,
    RunRequest, RunsFilter, SkipReason, op, sensor,
)
from sqlalchemy import text
from sqlalchemy.engine import Engine, make_url
from kortravelcommon.dagster_deadline import remaining_run_seconds
from kortravelcommon.dagster_schedule_settings import load_schedule_settings
from kortravelcommon.dagster_schedules import schedule_factory
from kortravelcommon.deadline import call_with_deadline
from kortravelcommon.dagster import PROJECT_TAG, RecoveryPolicy, infrastructure_retry_sensor, reconciliation_sensor
from kortravelcommon.collection_sampler import mark_current_run, start_collection_sampler
from kortravelcommon.dagster_catch_up import regular_schedule_running
from kortravelcommon.dagster_jobs import JobFactory
from kortravelcommon.provider_keys import ProviderKeyUnavailable
from kortravelcommon.schedule_settings import ScheduleSetting, read_settings

from app.dagster import recovery
from app.dagster.native_recovery import with_native_recovery
from app.dagster.recovery import (
    OWNER, OWNER_LEASE, RECOVERY_BUDGET_SECONDS, ScanPosition, collection_owner,
    ensure_collection_owner_active, format_stall_alert, owned_session_factory, reconcile_collection_runs,
)

from app.core.config import Settings, get_settings
from app.core import ops_console
from app.core.log_redaction import forward_logs, install_request_log_redaction, secret_forms
from app.db.session import create_engine_and_session_factory, create_sync_engine
from app.models import collection_loads, schedule_settings
from app.services.collection_catalog import CATALOG, schedule_name
from app.services.collection_failures import (
    COLLECTION_FAILED, RERUN_LIMIT, RunDeadlineExceeded, failure_code, rerun_delay, run_deadline,
)
from app.services.upstream_errors import sanitize_upstream_error
from app.services.schema_drift import SOURCE_SCHEMA_DRIFT, is_schema_drift_error, mentions_schema_drift
from app.services.provider_keys import DATA_GO_KR, VWORLD, worker_keys
from app.services.address_positions import ADDRESS_DATASETS, locate_addresses
from app.services.source_features import ADDED_DATASETS, DATASETS, SourceFeatureCollectionService
from app.services.source_feature_types import SourceDataset
from app.services.field_completeness import (
    BLOCKED_ERROR_CODE, DEGRADED_ERROR_CODE, DEGRADED_EVENT, FieldCompletenessDegradedError,
)

#: 실행 상한(초). 공용 Dagster instance의 전역 상한(6시간, Manager `config/dagster-shared/dagster.yaml`)은
#: 다른 테넌트의 값이라, 옛 전용 instance의 상한(4시간)을 job마다 tag로 단다. run monitoring이 이 tag를 읽어
#: 넘긴 run을 실패로 끝낸다.
MAX_RUNTIME_SECONDS = 14400
#: 인프라 재시도(프로세스·launcher 장애)를 허용하는 멱등 job. 숲·산 수집은 원천 식별자로 upsert하고 한 transaction에서 끝난다.
IDEMPOTENT_JOBS = frozenset(dataset.job_name for dataset in DATASETS.values())

#: 상한을 줄인 작업. 한 번에 다 못 받는 수집이 매시간 도는 산사태 예보를 막지 않게 한다.
_RUN_LIMITS = {dataset.job_name: int(dataset.run_limit.total_seconds()) for dataset in DATASETS.values() if dataset.run_limit}

#: 필드 채움률 degraded 실행에 다는 태그(값 `degraded`). 수집 결과(SUCCESS)는 바꾸지 않는다 —
#: 자료는 다 저장했으므로 "품질 확인"이다(관리 콘솔이 이 태그로 따로 보인다). 기본은 export를 막지 않는
#: 경보다(`services/field_completeness.py`). 차단은 설정 `COLLECTION_FIELD_COMPLETENESS_BLOCKING=true`가 수집기 안에서 한다.
FIELD_COMPLETENESS_TAG = "kortravel/field-completeness"
#: 결과 metadata에 싣는 degraded 필드 수 상한.
MAX_DEGRADED_FIELDS_METADATA = 50
_FIELD_COMPLETENESS_LOGGER = logging.getLogger("app.dagster.field_completeness")


def _apply_field_completeness(context, result: dict[str, Any], metadata: dict[str, Any]) -> dict[str, Any]:
    """채움률 게이트 결과를 결과 metadata에 싣고, degraded면 경보 줄·run 태그·오류 코드를 남긴다.

    경보 줄은 고정 event 이름 한 줄(JSON)을 Dagster event log와 code-server stderr 두 곳에 남긴다(정체 경보와 같은 관례).
    부가 기록의 실패가 수집을 실패시키지 않는다.
    """
    status = result.get("field_completeness_status")
    if status not in {"ok", "degraded"}:
        return metadata
    metadata["field_completeness_status"] = status
    if status != "degraded":
        return metadata
    fields = [str(item) for item in result.get("field_completeness_degraded") or []][:MAX_DEGRADED_FIELDS_METADATA]
    metadata["field_completeness_degraded"] = ",".join(fields)
    metadata["error_code"] = DEGRADED_ERROR_CODE
    try:
        line = json.dumps({"event": DEGRADED_EVENT, "collection_run_id": result.get("run_id"), "fields": fields},
                          ensure_ascii=False, separators=(",", ":"))
        context.log.error(line)
        _FIELD_COMPLETENESS_LOGGER.error(line)
        instance = getattr(context, "instance", None)
        run_id = getattr(context, "run_id", None)
        if instance is not None and run_id:
            instance.add_run_tags(run_id, {FIELD_COMPLETENESS_TAG: "degraded"})
    except Exception:  # noqa: BLE001
        with contextlib.suppress(Exception):
            context.log.warning("FIELD_COMPLETENESS_TAG_DEFERRED")
    return metadata


def _field_completeness_blocked(detail: str | None = None) -> Failure:
    """차단 모드가 degraded 배치를 되돌린 실행의 고정 실패. 문장은 게이트가 만든 필드·비율뿐이다(원천 응답·URL 없음)."""
    description = ("필드 채움률이 degraded라 이번 배치를 저장하지 않았습니다(COLLECTION_FIELD_COMPLETENESS_BLOCKING=true). "
                   "직전 성공 자료는 그대로입니다.")
    if detail:
        description = f"{description} {detail}"[:MAX_FAILURE_DESCRIPTION_CHARS]
    return Failure(description=description, metadata={"error_code": BLOCKED_ERROR_CODE}, allow_retries=False)


def _run_field_gated(action: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """수집을 실행하고, 차단 모드의 `FieldCompletenessDegradedError`를 고정 코드 Failure로 바꾼다(사슬은 끊는다)."""
    try:
        return action()
    except FieldCompletenessDegradedError as exc:
        failure = _field_completeness_blocked(str(exc))
    failure.__suppress_context__ = True
    raise failure


#: Failure 설명의 상한(응답 본문 같은 긴 문장을 공용 event log에 그대로 두지 않는다).
MAX_FAILURE_DESCRIPTION_CHARS = 2000
#: metadata `frames`에 남기는 frame 수.
MAX_FAILURE_FRAMES = 50
#: 그대로 통과시키는 중단 신호. 나머지 BaseException(CancelledError·BaseExceptionGroup 등)은 가린다.
_PASSTHROUGH_ERRORS = (KeyboardInterrupt, SystemExit, DagsterExecutionInterruptedError)


def _secret_forms() -> list[str]:
    try:
        settings = get_settings()
        secrets = [settings.data_go_kr_service_key, settings.vworld_api_key, settings.forest_admin_write_token, settings.forest_service_export_token,
                   settings.forest_service_export_token_next]
        # 외부 API 키는 환경 설정의 값과 이 프로세스가 읽은 저장값을 모두 가린다.
        secrets.extend(worker_keys(settings).secret_values())
        try:
            secrets.append(make_url(settings.database_url).password)
        except Exception:  # noqa: BLE001 — 해석할 수 없는 URL은 통째로 가린다.
            secrets.append(settings.database_url)
    except Exception:  # noqa: BLE001 — 설정을 못 읽어도 pattern 가림은 한다.
        secrets = []
    return secret_forms(secrets)


def _type_name(error: BaseException) -> str:
    kind = type(error)
    return f"{kind.__module__}.{kind.__qualname__}"


def _redact_text(text: str, forms: list[str]) -> str:
    for form in forms:
        text = text.replace(form, "<redacted>")
    return text


def _sanitize_op_error(error: BaseException, forms: list[str]) -> str:
    """`sanitize_upstream_error`(URL의 serviceKey= 값)에 설정된 비밀값의 모든 형태를 더 가린다.

    sanitizer 자체가 실패하면(예: 읽지 않은 응답의 `httpx.ResponseNotRead`) 원문 대신 `<unavailable>`.
    """
    try:
        return _redact_text(sanitize_upstream_error(error, None), forms)  # type: ignore[arg-type]
    except Exception:  # noqa: BLE001
        return "<unavailable>"


def _error_chain(error: BaseException) -> list[BaseException]:
    chain: list[BaseException] = []
    current: BaseException | None = error
    while current is not None and all(current is not seen for seen in chain):
        chain.append(current)
        current = current.__cause__ or (None if current.__suppress_context__ else current.__context__)
    return chain


def _redacted_failure(error: BaseException) -> Failure:
    """예외 종류·가린 문장·안전한 코드 위치만 담은 Failure. 가린 전체 traceback은 stderr로 보낸다.

    stderr는 run 컨테이너의 compute log(로컬 파일)로 가고 공용 event log에는 들어가지 않는다.
    """
    forms = _secret_forms()
    error_type = _redact_text(_type_name(error), forms)
    description = f"{error_type}: {_sanitize_op_error(error, forms)}"
    if len(description) > MAX_FAILURE_DESCRIPTION_CHARS:
        description = description[: MAX_FAILURE_DESCRIPTION_CHARS - 3] + "..."
    metadata: dict[str, Any] = {"error_type": error_type}
    try:
        if (code := failure_code(error)) != COLLECTION_FAILED:
            metadata["error_code"] = code
        if any(is_schema_drift_error(item) for item in _error_chain(error)) or mentions_schema_drift(description):
            # 원천 형식 변경(라이브러리 `*SchemaDriftError`·forest `SourceSchemaDriftError`). 문장 검사는 사슬을 끊고
            # 다시 던진 예외(`… collection failed: …`)용이다.
            metadata.update({"error_code": SOURCE_SCHEMA_DRIFT, "stage": "provider_parse",
                             "recovery_hint": "CHECK_RESPONSE_CONTRACT"})
    except Exception:  # noqa: BLE001 — 분류 실패가 가린 Failure를 막지 않는다.
        pass
    try:
        chain = _error_chain(error)
        frames = traceback.extract_tb(error.__traceback__)
        if len(frames) > MAX_FAILURE_FRAMES:
            # 가장 안쪽(raise 지점 쪽) frame을 남기고 생략한 개수를 적는다.
            metadata["frames_omitted"] = str(len(frames) - MAX_FAILURE_FRAMES)
            frames = frames[-MAX_FAILURE_FRAMES:]
        metadata["frames"] = _redact_text(
            "\n".join(f"{frame.filename}:{frame.lineno} {frame.name}" for frame in frames), forms)
        metadata["error_chain"] = _redact_text("\n".join(_type_name(item) for item in chain), forms)
        blocks = []
        for item in reversed(chain):
            tb_text = "".join(traceback.format_tb(item.__traceback__))
            blocks.append(_redact_text(f"Traceback (most recent call last):\n{tb_text}{_type_name(item)}: ", forms)
                          + f"{_sanitize_op_error(item, forms)}\n")
        print("\nThe above exception was the direct cause of the following exception:\n\n".join(blocks),
              file=sys.stderr, flush=True)
    except Exception:  # noqa: BLE001 — 진단 보강의 실패가 원문을 사슬에 매달면 안 된다.
        pass
    return Failure(description=description, metadata=metadata, allow_retries=False)


def _redact_op_errors(fn: Callable[..., Any]) -> Callable[..., Any]:
    """op에서 빠져나가는 예외를 가린 `Failure`로 바꾼다.

    공용 Dagster event log(`dagster_shared`)는 모든 테넌트 UI가 읽는다. Dagster는 step 실패의 `str(exc)`·
    traceback·`__cause__`/`__context__` 사슬을 그대로 직렬화하는데, code-server는 `app.main`의 logging
    filter를 import하지 않는다. 그래서 op 경계에서 예외 종류·가린 문장·코드 위치만 남기고 사슬은 끊는다.
    의도된 `Failure`(고정 문구·메타데이터)와 중단 신호(`_PASSTHROUGH_ERRORS`)는 그대로 둔다.
    """

    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except (Failure, *_PASSTHROUGH_ERRORS):
            raise
        except BaseException as exc:  # noqa: BLE001 — 경계에서 모든 원문을 가린다.
            try:
                failure = _redacted_failure(exc)
            except Exception:  # noqa: BLE001
                failure = Failure(description=f"{_type_name(exc)}: <unavailable>",
                                  metadata={"error_type": _type_name(exc)}, allow_retries=False)
            del exc
        # except 블록 밖에서 던져 __context__에도 원래 예외가 걸리지 않게 한다.
        failure.__suppress_context__ = True
        raise failure

    return wrapper


def _recovery_policy(job_name: str) -> RecoveryPolicy:
    # provider 호출 실패는 자동 반복하지 않는다. 안전한 관측/기준 upsert만 인프라 재시도한다.
    idempotent = job_name in IDEMPOTENT_JOBS
    return RecoveryPolicy(_RUN_LIMITS.get(job_name, MAX_RUNTIME_SECONDS), idempotent=idempotent,
                          infrastructure_retries=1 if idempotent else 0)


_jobs = JobFactory(
    "forest",
    _recovery_policy,
    extra_tags=lambda _name: {
        "dagster/code_location": "kor-travel-forest",
    },
)
_REFERENCE_TAGS = {"kortravelforest/run_group": "reference"}
#: op deadline이 run monitoring보다 먼저 끝내는 여유(초)와 최소 예산.
RUN_DEADLINE_MARGIN_SECONDS = 60
MIN_RUN_DEADLINE_SECONDS = 30


def _run_deadline_seconds(max_runtime_seconds: int) -> float:
    """이 op 안의 cancellation deadline: run 시작부터 잰 실행 상한까지 남은 시간 − 여유.

    run monitoring(`dagster/max_runtime`)은 run 시작부터 잰다. step 기동이 늦으면 step 시작부터 잰 deadline은 monitoring보다 늦어 run이 밖에서 끊긴다. 실제 run의 태그·시작 시각을 읽고, 못 읽으면
    (Dagster 밖 호출·metadata 장애) step 시작부터 잰다.
    """
    lease = OWNER_LEASE.get()
    fallback = float(max_runtime_seconds - RUN_DEADLINE_MARGIN_SECONDS)
    if lease is None or lease.instance is None:
        return fallback
    try:
        record = call_with_deadline(lambda: lease.instance.get_run_record_by_id(lease.run_id), timeout_seconds=10)
        if record is None or record.start_time is None:
            return fallback
        limit = int((record.dagster_run.tags or {}).get("dagster/max_runtime", max_runtime_seconds))
        remaining = remaining_run_seconds(
            limit, elapsed_seconds=time.time() - record.start_time, reserve_seconds=RUN_DEADLINE_MARGIN_SECONDS,
        )
        return max(float(MIN_RUN_DEADLINE_SECONDS), min(remaining, fallback))
    except Exception:  # noqa: BLE001 — 예산 계산의 실패가 수집을 막지 않는다.
        return fallback


async def _run_with_session(
    settings: Settings, action: Callable[..., Awaitable[dict[str, Any]]], *args: Any,
    max_runtime_seconds: int = MAX_RUNTIME_SECONDS, **kwargs: Any,
) -> dict[str, Any]:
    ensure_collection_owner_active()
    run_id, step_key, request_id = _ops_correlation()
    # 운영 콘솔 호출·로그 기록(`ops_call_log`·`ops_log`)을 이 op 실행(event loop 하나) 동안 연다 — run_id·step_key 상관.
    # 수집 엔진의 `application_name`(`dagster-run:<run_id 앞 8자>`)도 이 상관 키(`run_id_var`)에서 정한다.
    async with ops_console.run_telemetry(settings, run_id=run_id, step_key=step_key, request_id=request_id):
        return await _run_with_session_body(settings, action, *args, max_runtime_seconds=max_runtime_seconds, **kwargs)


#: 운영 콘솔 동작(PR③)이 run을 띄울 때 다는 tag(common 설계 §13.1-8). 이 저장소는 tag를 지우거나 덮지 않는다.
OPS_ACTION_ID_TAG = "kortravel/action_id"
OPS_REQUEST_ID_TAG = "kortravel/request_id"


def _ops_correlation() -> tuple[str | None, str | None, str | None]:
    """지금 op의 Dagster run id·step key·요청 ID(운영 콘솔 상관 키). Dagster 밖 호출이면 모두 None.

    요청 ID는 run tag `kortravel/request_id`가 형식(UUID v4/v7·ULID)에 맞을 때만 쓴다 — tag는 run을 띄운 쪽이 고른 값이다.
    """
    lease = OWNER_LEASE.get()
    run_id = lease.run_id if lease is not None else None
    step_key: str | None = None
    request_id: str | None = None
    try:
        from dagster import OpExecutionContext
        from kortravelcommon.ops.request_id import is_valid_request_id

        context = OpExecutionContext.get()
        if context is not None:
            run_id = run_id or context.run_id
            step_key = context.get_step_execution_context().step.key
            tagged = (context.run.tags or {}).get(OPS_REQUEST_ID_TAG)
            request_id = tagged if is_valid_request_id(tagged) else None
    except Exception:  # noqa: BLE001 — 상관 키가 없어도 수집은 한다.
        pass
    return run_id, step_key, request_id


async def _run_with_session_body(
    settings: Settings, action: Callable[..., Awaitable[dict[str, Any]]], *args: Any,
    max_runtime_seconds: int, **kwargs: Any,
) -> dict[str, Any]:
    engine, session_factory = create_engine_and_session_factory(settings.database_url, collector=True)
    if OWNER.get() is not None:
        session_factory = owned_session_factory(engine, OWNER.get())
    try:
        async with session_factory() as session:
            try:
                # async provider는 cancellation 계약을 사용한다. native monitoring(run의 `dagster/max_runtime`)보다
                # 먼저 끝내 실패 상태를 직접 기록한다.
                async with asyncio.timeout(_run_deadline_seconds(max_runtime_seconds)) as deadline:
                    run_deadline.set(deadline)
                    result = await action(session, *args, **kwargs)
                    await session.commit()
                    return result
            except TimeoutError as exc:
                await session.rollback()
                if deadline.expired():
                    raise RunDeadlineExceeded("실행 시간 상한을 넘었습니다") from exc
                raise
            except BaseException:
                await session.rollback()
                raise
    finally:
        await engine.dispose()


def _settings(dataset: SourceDataset) -> Settings:
    """이 수집에 쓸 설정. 키가 필요한 수집만 저장소에서 키를 읽는다.

    저장한 키를 읽지 못하면 비워 둔다. 공공데이터포털 키가 없으면 수집은 `MissingServiceKeyError`로 실패하고 실행 기록에 남는다.
    VWorld 키가 없으면 주소로 위치를 찾지 않을 뿐 수집은 성공한다.
    """
    settings = get_settings()
    keys = {}
    for name in ((DATA_GO_KR,) if dataset.needs_service_key else ()) + ((VWORLD,) if dataset.key in ADDRESS_DATASETS else ()):
        try:
            keys[name] = worker_keys(settings).get(name)
        except ProviderKeyUnavailable as exc:
            logging.getLogger(__name__).error("provider_key_unavailable source=%s code=%s", dataset.key, exc.code)
            keys[name] = None
    return settings.model_copy(update=keys) if keys else settings


async def _collect(session: AsyncSession, settings: Settings, dataset: SourceDataset) -> dict[str, Any]:
    """수집을 마친 뒤 좌표가 없는 곳의 위치를 찾는다. 수집의 성공은 이미 저장했다."""
    result = await SourceFeatureCollectionService(settings, dataset).collect(session)
    if dataset.key in ADDRESS_DATASETS:
        try:
            result["positions"] = await locate_addresses(session, settings, dataset.key, run_id=result["run_id"])
        except Exception as exc:  # noqa: BLE001 — 위치를 찾지 못해도 받은 자료는 그대로다. 다음 실행이 이어 찾는다.
            result["positions"] = {"stopped": type(exc).__name__}
            logging.getLogger("app.services.address_positions").error(
                "주소로 위치를 찾다가 멈췄습니다: source=%s %s", dataset.key, type(exc).__name__)
    return result


#: 회수 keyset 위치. sensor cursor는 common 정체 시계가 소유하므로 code-server 프로세스에 둔다.
_RECOVERY_POSITION = ScanPosition()


async def _reconcile_workers(instance, remaining) -> int:
    def work_remaining() -> float:
        return remaining() - recovery.CLEANUP_RESERVE_SECONDS

    engine, factory = create_engine_and_session_factory(
        get_settings().database_url, collector=True,
        statement_timeout_seconds=recovery.RECOVERY_STATEMENT_TIMEOUT_SECONDS,
    )
    try:
        # 첫 접속의 dialect 초기화·빈 page 확인까지 포함한 작업 전체를 정리 시간 앞에서 끊는다.
        async with asyncio.timeout(max(0.0, work_remaining())):
            return await reconcile_collection_runs(
                factory, instance, position=_RECOVERY_POSITION, remaining=work_remaining,
            )
    finally:
        # dispose도 정리 시간 안에서 끝낸다. 넘으면 연결 정리를 포기한다(프로세스가 GC로 닫는다).
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(engine.dispose(), timeout=0.8 * recovery.CLEANUP_RESERVE_SECONDS)


def _reconcile_tick(context, remaining) -> int:
    # 예산을 넘겨 끊긴 thread는 tick 뒤에도 돌 수 있다. context는 instance를 꺼낸 뒤에는 예산이 남아 있을
    # 때만 쓴다(common 계약).
    return asyncio.run(_reconcile_workers(context.instance, remaining))


_STALL_LOGGER = logging.getLogger("app.dagster.recovery")


def _alert_stall(context, clock) -> None:
    """정체 경보. 별도 경보 테이블·채널이 없어 고정 event 이름 한 줄로 두 곳에 남긴다.

    sensor tick 로그(Dagster UI)와 code-server 프로세스 stderr(컨테이너 로그, `docker logs`·로그 수집기).
    """
    line = format_stall_alert(clock, now=time.time())
    context.log.error(line)
    _STALL_LOGGER.error(line)


worker_recovery = reconciliation_sensor(
    name="forest_worker_recovery", reconcile=_reconcile_tick, required_resource_keys=set(),
    budget_seconds=RECOVERY_BUDGET_SECONDS, on_stall=_alert_stall,
)


# 모든 일정은 정지 상태로 등록한다. 다른 서비스의 직접 수집과 겹치지 않는지 확인한 뒤 운영자가 하나씩 켠다.
_stopped_schedule = schedule_factory(
    "forest", "kor-travel-forest", default_status=DefaultScheduleStatus.STOPPED,
)


#: 진행 로그를 Dagster 실행 화면으로 넘기는 logger. 공용 실행 worker는 root 수준이 WARNING이라 그냥 두면 보이지 않는다.
PROGRESS_LOGGERS = ("app.services.address_positions", "app.services.source_features", "app.services.trail_points", "app.services.provider_transport")
#: 자동 재실행을 예약한 실행의 tag. 값은 `다시 실행할 시각(epoch 초):예약한 실행 ID`다. Dagster 화면에서 다시 실행하면 tag가 새 실행에
#: 물려지므로, 실행 ID가 자기 것일 때만 예약으로 본다.
RERUN_AT_TAG = "kortravelforest/rerun_at"
#: 이 실행이 몇 번째 자동 재실행인가.
RERUN_ATTEMPT_TAG = "kortravelforest/rerun_attempt"
RERUN_PARENT_TAG = "kortravelforest/rerun_parent"
RERUN_INTERVAL_SECONDS = 600


def _rerun_attempt(tags: Any) -> int:
    value = str((tags or {}).get(RERUN_ATTEMPT_TAG, "0"))
    return int(value) if value.isascii() and value.isdecimal() and len(value) <= 3 else RERUN_LIMIT


def _plan_rerun(context, error: BaseException) -> None:
    """몇 시간 뒤 나을 수 있는 실패면 다시 실행할 시각을 이 실행의 tag로 남긴다. 실제 실행은 센서가 한다."""
    try:
        delay = rerun_delay(error)
        attempt = _rerun_attempt(context.run.tags)
        if delay is None or attempt >= RERUN_LIMIT:
            return
        context.instance.add_run_tags(context.run_id, {
            RERUN_AT_TAG: f"{int(time.time() + delay.total_seconds())}:{context.run_id}"})
        context.log.warning("%d시간 뒤 자동으로 다시 실행합니다(%d/%d). 정규 일정과 재실행 센서가 켜져 있어야 합니다.",
                            round(delay.total_seconds() / 3600), attempt + 1, RERUN_LIMIT)
    except Exception:  # noqa: BLE001 — 예약 실패가 원래 실패를 가리지 않는다.
        with contextlib.suppress(Exception):
            context.log.warning("COLLECTION_RERUN_NOT_PLANNED")


def _source_feature_job(dataset: SourceDataset):
    """숲·산 원천 데이터셋 하나를 수집하는 작업. 등록 정보(`DATASETS`)에서 만든다."""

    @op(name=f"collect_{dataset.job_name.removesuffix('_collection_job')}")
    @_redact_op_errors
    def collect_source_features(context) -> dict[str, Any]:
        mark_current_run(context.run_id, context.job_name)
        with collection_owner(context.run_id, context.instance):
            try:
                settings = _settings(dataset)
                secrets = (settings.data_go_kr_service_key, settings.vworld_api_key, *worker_keys(settings).secret_values())
                install_request_log_redaction(secrets)
                with forward_logs(PROGRESS_LOGGERS, context.log.log, secrets):
                    result = _run_field_gated(lambda: asyncio.run(_run_with_session(
                        settings, _collect, settings, dataset, max_runtime_seconds=_RUN_LIMITS.get(context.job_name, MAX_RUNTIME_SECONDS))))
            except Exception as exc:
                _plan_rerun(context, exc)
                raise
            metadata = _apply_field_completeness(context, result, {
                "status": result["status"], "collection_run_id": result["run_id"]})
            metadata.update({key: result[key] for key in ("received", "stored", "added", "changed", "retired")})
            if positions := result.get("positions"):
                metadata["주소로 위치 찾기"] = positions
            context.add_output_metadata(metadata)
            context.log.info("%s 수집: %s", dataset.title, result)
            return result

    @_jobs.job(name=dataset.job_name, tags=_REFERENCE_TAGS)
    def source_feature_job() -> None:
        collect_source_features()

    return source_feature_job


SOURCE_FEATURE_JOBS = {key: _source_feature_job(dataset) for key, dataset in DATASETS.items()}


@functools.cache
def _sync_engine() -> Engine:
    """코드 서버가 저장한 주기를 읽고 부하를 적는 연결. 쓸 때만 하나 연다."""
    return create_sync_engine(get_settings().database_url)


def _saved_schedules() -> dict[str, ScheduleSetting]:
    with _sync_engine().begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SET LOCAL statement_timeout = '5s'"))
        return read_settings(conn, schedule_settings)


_saved = load_schedule_settings(_saved_schedules, CATALOG.specs)


def _regular_schedule(dataset: SourceDataset, job: Any) -> Any:
    """관리 화면에서 바꾼 주기가 있으면 그것으로, 없으면 `DATASETS`의 cron으로 만든다."""
    name = schedule_name(dataset)
    return _stopped_schedule(job=job, name=name, cron_schedule=_saved.cron(name, dataset.cron),
                             metadata=_saved.metadata(name), should_execute=_saved.should_execute(name))


_regular_schedules = {job.name: _regular_schedule(DATASETS[key], job) for key, job in SOURCE_FEATURE_JOBS.items()}
start_collection_sampler(_sync_engine, collection_loads)


@sensor(name="forest_collection_rerun", jobs=list(SOURCE_FEATURE_JOBS.values()), minimum_interval_seconds=RERUN_INTERVAL_SECONDS,
        default_status=DefaultSensorStatus.STOPPED)
def collection_rerun(context):
    """일시 오류나 한도 초과로 실패한 수집을 예약한 시각에 다시 실행한다.

    월 1회 일정이라 이것이 없으면 받아 둔 페이지가 만료되기 전에 이어 받을 기회가 없다. 작업마다 마지막 실행 하나만 본다. 그 뒤에
    수동으로 실행했으면 그 결과를 따른다. 정규 일정이 꺼져 있으면 실행하지 않는다. 운영자가 끈 수집을 되살리지 않기 위해서다. 센서도
    정지 상태로 등록하고, 일정을 켤 때 함께 켠다.
    업무 DB에는 접속하지 않는다.
    """
    requested = False
    for name, schedule in _regular_schedules.items():
        runs = context.instance.get_runs(filters=RunsFilter(job_name=name, tags={PROJECT_TAG: "forest"}), limit=1)
        if not runs or runs[0].status != DagsterRunStatus.FAILURE:
            continue
        due, _, planned_by = runs[0].tags.get(RERUN_AT_TAG, "").partition(":")
        attempt = _rerun_attempt(runs[0].tags)
        if planned_by != runs[0].run_id or not (due.isascii() and due.isdecimal()) or time.time() < int(due) or attempt >= RERUN_LIMIT:
            continue
        if not regular_schedule_running(context.instance, schedule_name=schedule.name, location_name="kor-travel-forest",
                                        default_running=False):
            continue
        requested = True
        yield RunRequest(job_name=name, run_key=f"forest/rerun/{runs[0].run_id}",
                         tags={RERUN_ATTEMPT_TAG: str(attempt + 1), RERUN_PARENT_TAG: runs[0].run_id})
    if not requested:
        yield SkipReason("다시 실행할 수집이 없습니다.")


#: 프로세스가 죽은 실행을 센서가 한 번 다시 띄우는 작업. 2027년에 더한 자료는 월 1회 받는 보강 자료라 센서를 두지 않는다. 죽은 실행은 운영자가 다시 실행한다.
_INFRA_RETRY_JOBS = [job for key, job in SOURCE_FEATURE_JOBS.items() if key not in {dataset.key for dataset in ADDED_DATASETS}]

definitions = Definitions(
    sensors=[worker_recovery, collection_rerun, *[
        infrastructure_retry_sensor(
            name=f"forest_infra_retry_{retry_job.name}",
            project="forest", location_name="kor-travel-forest", job=retry_job,
            # 재시도 run의 태그는 이 정책이 덮는다(common `infrastructure_retry_sensor`). job과 같은 상한을 쓴다.
            policy=_recovery_policy(retry_job.name),
        )
        for retry_job in _INFRA_RETRY_JOBS
    ]],
    jobs=list(SOURCE_FEATURE_JOBS.values()),
    schedules=list(_regular_schedules.values()),
)

# 옛 컨테이너에 남은 native STARTED run 정산(opt-in, 기본 STOPPED) — `app.dagster.native_recovery`.
# 정의 본문과 떨어진 끝에서 합쳐 다른 변경과 겹치지 않게 한다.
definitions = with_native_recovery(definitions)
