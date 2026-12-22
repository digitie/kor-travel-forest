"""숲·산 원천 수집의 공통 흐름: 전체 집합을 받고, 확인하고, 한 transaction으로 바꾼다.

데이터셋을 더하려면 `DATASETS`에 등록하고 받기 함수와 고르기 함수를 준다. 저장 표, 실행 기록, 채움률 검사, 서비스
내보내기, 관리 화면, 수집 상태 목록은 등록 정보를 따라 그대로 동작한다.

한 번의 실행은 다음 순서다.
1. 원천을 끝까지 받는다. 일시 오류는 간격을 늘리며 다시 받는다. 이 동안 DB transaction을 잡지 않는다.
2. 저장할 항목을 고른다. 0건이면 실패다.
3. 이유를 모르는 부재가 상한을 넘으면 실패다. 일부만 받은 결과로 기존 항목을 내리지 않는다.
4. 새 항목을 넣고, 바뀐 항목의 개정 번호를 올리고, 사라진 항목에 `retired_at`을 적는다.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from typing import Any, Literal

from datagokr.exceptions import TransportError
from kortravelcommon.provider_errors import is_transient
from kortravelcommon.retrying import RetryPolicy, acall_with_retries
from sqlalchemy import bindparam, insert, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.models import CollectionRun, RawApiResponse, SourceFeature
from app.services.field_completeness import CompletenessSpec, record_field_completeness
from app.services.forest_collection import get_or_create_state
from app.services.recreation_forests import fetch_recreation_forests, select_recreation_forests
from app.services.schema_drift import provider_secrets, run_error_message
from app.services.source_feature_identity import make_payload_hash
from app.services.source_feature_types import Selection, SourceFeatureRecord

logger = logging.getLogger(__name__)

#: 받기 한 번의 재시도. 월 1회 수집이라 길게 기다려도 되지만 한 실행 안에서 끝낸다.
FETCH_RETRY_POLICY = RetryPolicy(max_attempts=4, base_seconds=15, cap_seconds=300, max_retry_after_seconds=600)
#: 직전 집합이 이보다 작으면 부재 비율을 보지 않는다.
ABSENT_RATIO_BASELINE = 20


class ShrunkSourceFeatureSetError(RuntimeError):
    """이유를 모르는 부재가 상한을 넘었다. 직전 집합을 그대로 둔다."""


class EmptySourceFeatureSetError(RuntimeError):
    """원천이 저장할 항목을 하나도 주지 않았다. 직전 집합을 그대로 둔다."""


@dataclass(frozen=True)
class SourceDataset:
    """원천 데이터셋 하나. `key`·`provider`·`entity_type`·`category`는 Map의 값과 같아야 한다(`feature_id` 입력)."""

    key: str
    title: str
    provider: str
    entity_type: str
    kind: Literal["place", "route", "area", "notice"]
    category: str
    attribution: str
    source_url: str
    job_name: str
    trigger: str
    #: 수집 주기. 신선도 판정과 관리 화면이 쓴다. 실제 일정은 `cron`이고 기본 정지다.
    interval: timedelta
    cron: str
    completeness_fields: tuple[str, ...]
    fetch: Callable[[], Awaitable[Sequence[Any]]]
    select: Callable[[Iterable[Any]], Selection]


RECREATION_FORESTS = SourceDataset(
    key="krforest_recreation_forests",
    title="자연휴양림",
    provider="python-krforest-api",
    entity_type="recreation_forest",
    kind="place",
    category="03030000",
    attribution="공공데이터포털 전국휴양림표준데이터",
    source_url="https://www.data.go.kr/data/15013111/standard.do",
    job_name="recreation_forest_collection_job",
    trigger="dagster_recreation_forest",
    interval=timedelta(days=31),
    cron="5 4 4 * *",
    completeness_fields=("latitude", "longitude", "region_name", "address", "phone_number", "homepage_url"),
    fetch=fetch_recreation_forests,
    select=select_recreation_forests,
)

DATASETS: dict[str, SourceDataset] = {dataset.key: dataset for dataset in (RECREATION_FORESTS,)}


def _is_retryable(exc: BaseException) -> bool:
    # 형식이 바뀐 응답은 다시 받아도 같다. 연결 오류와 429·5xx만 다시 받는다.
    if isinstance(exc, TransportError):
        return exc.status_code is None or exc.status_code == 429 or exc.status_code >= 500
    return is_transient(exc)


def _values(record: SourceFeatureRecord) -> dict[str, Any]:
    values = asdict(record)
    values["raw_item_json"] = values.pop("raw")
    values["provider_item_json"] = values.pop("provider_row")
    values["attributes_json"] = values.pop("attributes")
    return values


async def replace_source_features(
    session: AsyncSession, dataset: SourceDataset, selection: Selection, collected_at: datetime,
    *, max_absent_ratio: float,
) -> dict[str, int]:
    """전체 집합을 바꾼다. 호출한 쪽이 commit한다."""
    if not selection.records:
        raise EmptySourceFeatureSetError(f"{dataset.key}: 받은 {selection.received}건 중 저장할 항목이 없습니다")
    if session.bind.dialect.name == "postgresql":
        # 같은 데이터셋의 두 실행이 겹치면 뒤 실행이 앞 실행의 결과를 보고 비교하게 한다.
        await session.execute(text("SELECT pg_advisory_xact_lock(hashtext('kor_travel_forest:source_features'), hashtext(:key))"),
                              {"key": dataset.key})
    stored = {row.source_entity_id: row for row in (await session.execute(select(
        SourceFeature.id, SourceFeature.source_entity_id, SourceFeature.content_hash, SourceFeature.retired_at,
    ).where(SourceFeature.source == dataset.key))).all()}
    active = {key for key, row in stored.items() if row.retired_at is None}
    present = {record.source_entity_id for record in selection.records}
    absent = active - present
    explained = {key for key in absent if selection.explains_absent(key, present)}
    unexplained = len(absent) - len(explained)
    if len(active) >= ABSENT_RATIO_BASELINE and unexplained > len(active) * max_absent_ratio:
        raise ShrunkSourceFeatureSetError(
            f"{dataset.key}: 직전 {len(active)}건 중 {unexplained}건이 이유 없이 사라졌습니다"
            f"(상한 {max_absent_ratio:.0%}). 직전 집합을 유지합니다")

    added, changed = [], []
    for record in selection.records:
        values = _values(record)
        content_hash = make_payload_hash(values)
        row = stored.get(record.source_entity_id)
        if row is None:
            added.append({**values, "source": dataset.key, "content_hash": content_hash, "revision": 1,
                          "first_seen_at": collected_at, "last_seen_at": collected_at, "changed_at": collected_at})
        elif row.retired_at is not None or row.content_hash != content_hash:
            values.pop("source_entity_id")
            changed.append({**values, "content_hash": content_hash, "row_id": row.id})
    if absent:
        ids = [stored[key].id for key in absent]
        await session.execute(update(SourceFeature).where(SourceFeature.id.in_(ids)).values(
            retired_at=collected_at, changed_at=collected_at, revision=SourceFeature.revision + 1))
    if changed:
        # 항목마다 다른 열은 executemany 매개변수의 이름으로 SET에 들어간다.
        table = SourceFeature.__table__
        await (await session.connection()).execute(update(table).where(table.c.id == bindparam("row_id")).values(
            retired_at=None, changed_at=collected_at, revision=table.c.revision + 1), changed)
    await session.execute(update(SourceFeature).where(
        SourceFeature.source == dataset.key, SourceFeature.retired_at.is_(None),
    ).values(last_seen_at=collected_at).execution_options(synchronize_session=False))
    if added:
        await session.execute(insert(SourceFeature), added)
    return {"stored": len(selection.records), "added": len(added), "changed": len(changed),
            "retired": len(absent), "retired_explained": len(explained)}


class SourceFeatureCollectionService:
    def __init__(self, settings: Settings, dataset: SourceDataset, *,
                 fetch: Callable[[], Awaitable[Sequence[Any]]] | None = None,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.settings, self.dataset = settings, dataset
        self._fetch, self._sleep = fetch or dataset.fetch, sleep

    async def collect(self, session: AsyncSession) -> dict[str, Any]:
        dataset = self.dataset
        run = CollectionRun(started_at=now_utc(), status="running", trigger=dataset.trigger)
        session.add(run)
        state = await get_or_create_state(session, dataset.key)
        state.last_started_at = run.started_at
        state.updated_at = now_utc()
        await session.commit()
        run_id = run.id
        try:
            items = await acall_with_retries(
                lambda _attempt: self._fetch(), policy=FETCH_RETRY_POLICY, should_retry=_is_retryable, sleep=self._sleep,
                on_retry=lambda attempt, wait, exc: logger.warning(
                    "source_feature_fetch_retry source=%s attempt=%d wait_seconds=%.0f error=%s status=%s",
                    dataset.key, attempt, wait, type(exc).__name__, getattr(exc, "status_code", None)),
            )
            selection = dataset.select(items)
            collected_at = now_utc()
            counts = await replace_source_features(
                session, dataset, selection, collected_at, max_absent_ratio=self.settings.source_feature_max_absent_ratio)
            completeness = await record_field_completeness(
                session, run_id=run_id, source=dataset.key, collected_at=collected_at, settings=self.settings,
                specs=(CompletenessSpec(SourceFeature, dataset.key, dataset.completeness_fields),),
            )
            summary = {"received": selection.received, "excluded": dict(selection.excluded), **counts,
                       **completeness.summary()}
            session.add(RawApiResponse(
                collection_run_id=run_id, source=dataset.key, endpoint=dataset.source_url, request_params_json=None,
                status_code=200, body_text=json.dumps(summary, sort_keys=True, ensure_ascii=False), received_at=collected_at,
                parse_status="success", parse_error=None,
            ))
            state = await get_or_create_state(session, dataset.key)
            state.last_success_at = collected_at
            state.last_error = None
            state.next_due_at = None
            state.updated_at = now_utc()
            finished = await session.get(CollectionRun, run_id)
            finished.status = "success"
            finished.finished_at = now_utc()
            await session.commit()
            return {"status": "success", "run_id": run_id, **summary}
        except (Exception, asyncio.CancelledError) as exc:
            await session.rollback()
            message = run_error_message(exc, secrets=provider_secrets(self.settings))
            failed = await session.get(CollectionRun, run_id)
            if failed is not None:
                failed.status = "failed"
                failed.finished_at = now_utc()
                failed.error_message = message
            state = await get_or_create_state(session, dataset.key)
            state.last_error = message
            state.updated_at = now_utc()
            await session.commit()
            raise

