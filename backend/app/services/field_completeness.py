"""수집 배치의 필드 채움률 품질 게이트(2026-12-02 휴게소 필드 이름 변경 사고의 수집기 쪽 방어).

data.go.kr가 휴게소 표준데이터 필드 이름을 바꾼 뒤 provider 라이브러리가 옛 이름을 읽어 `None`을 돌려줬고, 약 6주 동안
`rest_area_references` 215행 전부의 노선·방향·주유/LPG/전기충전 여부가 null이었다. 수집은 매번 "성공"이었다. 행 수 검사
(0건·급감)는 필드 단위 결측을 보지 못한다.

이 모듈은 수집이 **이번 배치로 저장한 행**(`last_seen_at == 수집 시각`)에서 "채워져 있어야 할" 필드마다 non-null 비율을 재고
직전 성공 실행의 기준선과 비교한다. 판정 규칙(세부·임계치: `docs/architecture/collection.md` "필드 채움률 품질 게이트"):

- ``all_null`` — 비어 있지 않은 배치에서 선언 필드가 100% null. 이력 없이도(첫 실행) degraded이고 재기준선으로 풀리지 않는다.
- ``collapsed`` — 기준선이 :data:`POPULATED_RATIO` 이상이던 필드가 :data:`COLLAPSED_RATIO` 이하로 떨어졌다.
- ``dropped`` — 기준선 대비 채움률이 설정 `collection_field_completeness_max_drop`(절대 비율)보다 더 떨어졌다.

결과는 그 실행의 `collection_runs.field_completeness`(source별 JSON)에 남는다. degraded 필드는 기준선을 바로 바꾸지 않는다 —
떨어진 값이 다음 실행의 새 기준이 되어 경보가 한 번 만에 조용히 풀리지 않게 한다. 같은 필드가 ``collapsed``/``dropped``로
연속 `collection_field_completeness_rebaseline_runs`번이면 그 실행에서 기준선을 새 값으로 옮기고(재기준선, 로그) degraded에서
뺀다 — 원천이 정당하게 바뀐 경우 경보가 영원히 켜져 있지 않게 한다. ``all_null``은 고치거나 명시적으로 확인
(`collection_field_completeness_acknowledged_csv`)할 때까지 남는다.

기본은 기록·경보만 하고(export를 막지 않는다), `collection_field_completeness_blocking=true`면
:class:`FieldCompletenessDegradedError`로 수집 transaction을 되돌려 실패로 남긴다.

판정(`evaluate`·`FieldDegradation`·`Evaluation`)은 `kortravelcommon.field_completeness`가 정본이다. 이 모듈은 SQL 측정·
`collection_runs` 저장·설정·차단 모드·고정 event·오류 코드만 둔다. 이전 상태(기준선·연속 횟수)의 형식이 틀리면
공용 판정이 `ValueError`를 낸다.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from kortravelcommon import field_completeness as _common
from kortravelcommon.field_completeness import (
    COLLAPSED_RATIO,
    POPULATED_RATIO,
    Evaluation,
    FieldDegradation,
    evaluate,
)
from kortravelcommon.field_completeness import ratio as _ratio
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import serialize_utc
from app.models import CollectionRun

logger = logging.getLogger(__name__)

__all__ = [
    "BLOCKED_ERROR_CODE", "COLLAPSED_RATIO", "DEGRADED_ERROR_CODE", "DEGRADED_EVENT", "POPULATED_RATIO",
    "REBASELINE_EVENT", "REPORT_RUN_STATUSES", "CompletenessReport", "CompletenessSpec", "Evaluation",
    "FieldCompletenessDegradedError", "FieldDegradation", "acknowledged_fields", "evaluate", "latest_reports",
    "measure_batch", "record_field_completeness",
]

#: 기준선을 읽는 직전 실행·운영 상태가 보고서를 읽는 실행의 상태. 휴게소 유가는 원천 저장 뒤 통계 발행만 실패하면 `partial_success`다.
REPORT_RUN_STATUSES = ("success", "partial_success")
#: 운영 로그·Dagster 이벤트에서 찾는 고정 event 이름.
DEGRADED_EVENT = "forest_field_completeness_degraded"
REBASELINE_EVENT = "forest_field_completeness_rebaselined"
#: Dagster 결과 metadata·관리 콘솔의 고정 오류 코드(대문자). `/v1/forest/providers`의 원천 `error_code`는 같은 뜻의
#: 소문자 `field_completeness_degraded`다(그 목록의 다른 코드 `collection_failed`·`collection_lost`와 같은 표기).
DEGRADED_ERROR_CODE = "FIELD_COMPLETENESS_DEGRADED"
#: 차단 모드에서 degraded 배치를 되돌린 실행 실패(Dagster `Failure` metadata)의 고정 오류 코드.
BLOCKED_ERROR_CODE = "FIELD_COMPLETENESS_BLOCKED"


@dataclass(frozen=True)
class CompletenessSpec:
    """한 표에서 이번 배치 행을 고르는 방법과 채워져 있어야 할 필드.

    ``label``이 있으면 보고서 필드 이름이 ``"{label}.{field}"``가 된다(한 원천이 표 둘을 쓰는 휴게소 먹거리).
    ``conditional``은 ``필드 → 불리언 열``: 그 열이 참인 행만 분모로 잰다(예: 휴게소 유가 `lpg_price`는 `has_lpg`인 행만).
    """

    model: Any
    source: str
    fields: tuple[str, ...]
    label: str | None = None
    conditional: tuple[tuple[str, str], ...] = ()

    def key(self, name: str) -> str:
        return f"{self.label}.{name}" if self.label else name

    def all_fields(self) -> tuple[str, ...]:
        return self.fields + tuple(name for name, _column in self.conditional)


@dataclass(frozen=True)
class CompletenessReport:
    source: str
    #: 필드 이름 → (채워진 행, 배치 행).
    counts: dict[str, tuple[int, int]]
    evaluation: Evaluation
    baseline_run_id: int | None = None
    blocking: bool = False

    @property
    def degraded(self) -> tuple[FieldDegradation, ...]:
        return self.evaluation.degraded

    @property
    def status(self) -> str:
        return "degraded" if self.degraded else "ok"

    def summary(self) -> dict[str, Any]:
        """수집 결과(dict)·Dagster metadata에 싣는 작은 요약."""
        return {"field_completeness_status": self.status,
                "field_completeness_degraded": [f"{item.field}:{item.rule}" for item in self.degraded]}

    def as_json(self, *, checked_at: datetime) -> dict[str, Any]:
        return {
            "status": self.status,
            "checked_at": serialize_utc(checked_at).isoformat(),
            "fields": {name: {"populated": populated, "total": total, "ratio": _ratio(populated, total)}
                       for name, (populated, total) in self.counts.items()},
            "degraded": [item.as_json() for item in self.degraded],
            "baseline": self.evaluation.baseline,
            "streaks": self.evaluation.streaks,
            "rebaselined": {name: {"from": before, "to": after}
                            for name, (before, after) in self.evaluation.rebaselined.items()},
            "acknowledged": list(self.evaluation.acknowledged),
            "baseline_run_id": self.baseline_run_id,
        }


class FieldCompletenessDegradedError(RuntimeError):
    """차단 모드(`collection_field_completeness_blocking=true`)에서 채움률이 degraded인 배치. 문장에는 필드·비율만 있다."""


def acknowledged_fields(settings: Settings, source: str) -> frozenset[str]:
    """설정 `collection_field_completeness_acknowledged_csv`(``원천:필드`` 목록)에서 이 원천의 확인된 필드."""
    return _common.acknowledged_fields(settings.collection_field_completeness_acknowledged_csv, source)


async def measure_batch(
    session: AsyncSession, specs: Sequence[CompletenessSpec], collected_at: datetime,
) -> dict[str, tuple[int, int]]:
    """이번 배치가 저장한 행(`last_seen_at == collected_at`)의 필드별 (non-null 행, 분모 행). 표마다 집계 한 번이다."""
    await session.flush()
    counts: dict[str, tuple[int, int]] = {}
    for spec in specs:
        columns: list[Any] = [func.count()] + [func.count(getattr(spec.model, name)) for name in spec.fields]
        for name, flag in spec.conditional:
            condition = getattr(spec.model, flag).is_(True)
            columns += [func.count(getattr(spec.model, name)).filter(condition), func.count().filter(condition)]
        row = (await session.execute(select(*columns).select_from(spec.model).where(
            spec.model.source == spec.source, spec.model.last_seen_at == collected_at,
        ))).one()
        total = int(row[0] or 0)
        values = list(row[1:])
        for name in spec.fields:
            counts[spec.key(name)] = (int(values.pop(0) or 0), total)
        for name, _flag in spec.conditional:
            populated, eligible = values.pop(0), values.pop(0)
            counts[spec.key(name)] = (int(populated or 0), int(eligible or 0))
    return counts


async def _previous_report(session: AsyncSession, run: CollectionRun, source: str) -> tuple[int | None, dict[str, Any] | None]:
    """같은 trigger의 직전 성공 실행 중 이 원천의 보고서가 있는 가장 최근 것.

    부분 인덱스 `ix_collection_runs_field_completeness`(`(trigger, id) WHERE field_completeness IS NOT NULL`)를 거꾸로 읽어
    보고서가 있는 실행만 본다 — 5분 주기 고속도로 실행 등 보고서 없는 실행을 수집 transaction 안에서 훑지 않는다.
    """
    candidates = (await session.scalars(
        select(CollectionRun).where(
            CollectionRun.trigger == run.trigger,
            CollectionRun.id < run.id,
            CollectionRun.field_completeness.is_not(None),
            CollectionRun.status.in_(REPORT_RUN_STATUSES),
        ).order_by(CollectionRun.id.desc()).limit(5)
    )).all()
    for candidate in candidates:
        report = (candidate.field_completeness or {}).get(source)
        if isinstance(report, dict):
            return candidate.id, report
    return None, None


async def record_field_completeness(
    session: AsyncSession,
    *,
    run_id: int,
    source: str,
    specs: Sequence[CompletenessSpec],
    collected_at: datetime,
    settings: Settings,
) -> CompletenessReport:
    """이번 배치를 재고 판정해 실행 행에 남긴다. 호출한 수집 transaction 안에서 쓴다(성공과 함께 commit).

    degraded면 고정 event 이름으로 경고 로그를 남긴다. 재기준선한 필드는 별도 event로 남긴다. 차단 모드면 기록 대신
    :class:`FieldCompletenessDegradedError`를 던져 수집기가 transaction을 되돌리고 실패로 남기게 한다.
    """
    run = await session.get(CollectionRun, run_id)
    if run is None:
        raise RuntimeError(f"collection run {run_id} disappeared before field completeness check")
    counts = await measure_batch(session, specs, collected_at)
    baseline_run_id, previous = await _previous_report(session, run, source)
    previous_baseline = previous.get("baseline") if previous else None
    previous_streaks = previous.get("streaks") if previous else None
    evaluation = evaluate(
        counts, previous_baseline if isinstance(previous_baseline, dict) else None,
        max_drop=settings.collection_field_completeness_max_drop,
        previous_streaks=previous_streaks if isinstance(previous_streaks, dict) else None,
        rebaseline_runs=settings.collection_field_completeness_rebaseline_runs,
        acknowledged=acknowledged_fields(settings, source),
    )
    report = CompletenessReport(source=source, counts=counts, evaluation=evaluation, baseline_run_id=baseline_run_id,
                                blocking=settings.collection_field_completeness_blocking)
    if evaluation.rebaselined:
        logger.warning("%s source=%s run_id=%s fields=%s", REBASELINE_EVENT, source, run_id, "; ".join(
            f"{name} {before:.0%}->{after:.0%}" for name, (before, after) in evaluation.rebaselined.items()))
    if report.degraded:
        logger.warning("%s source=%s run_id=%s blocking=%s fields=%s", DEGRADED_EVENT, source, run_id,
                       report.blocking, "; ".join(item.describe() for item in report.degraded))
        if report.blocking:
            raise FieldCompletenessDegradedError(
                f"{source}: field completeness degraded: " + "; ".join(item.describe() for item in report.degraded))
    # JSON 열은 제자리 변경을 추적하지 않으므로 새 dict로 바꿔 넣는다.
    run.field_completeness = {**(run.field_completeness or {}), source: report.as_json(checked_at=collected_at)}
    return report


async def latest_reports(session: AsyncSession, triggers: set[str]) -> dict[str, dict[str, Any]]:
    """운영 상태 화면용: trigger별로 보고서가 있는 가장 최근 끝난 실행(`success`·`partial_success`)의 보고서 묶음.

    가장 최근 실행만 보면 실행 중·실패 실행 동안 표시가 깜빡인다. 부분 인덱스로 trigger마다 한 행만 읽는다.
    """
    if not triggers:
        return {}
    ranked = select(
        CollectionRun.id,
        func.row_number().over(partition_by=CollectionRun.trigger, order_by=CollectionRun.id.desc()).label("rank"),
    ).where(
        CollectionRun.trigger.in_(triggers), CollectionRun.field_completeness.is_not(None),
        CollectionRun.status.in_(REPORT_RUN_STATUSES),
    ).subquery()
    rows = (await session.scalars(select(CollectionRun).join(ranked, CollectionRun.id == ranked.c.id)
                                  .where(ranked.c.rank == 1))).all()
    return {row.trigger: row.field_completeness for row in rows if isinstance(row.field_completeness, dict)}
