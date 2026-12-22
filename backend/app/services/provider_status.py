"""수집 작업 전체의 읽기 전용 운영 목록. 설정과 실행 성공을 구분한다."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc
from app.models import CollectionRun, ForestCollectionState
from app.schemas import ProviderCollectionStatus, ProviderStatusResponse
from app.services.field_completeness import latest_reports
from app.services.forest_collection import LOST_FUEL_ATTEMPT_ERROR
from app.services.source_features import DATASETS


async def provider_status(session: AsyncSession, settings: Settings) -> ProviderStatusResponse:
    forest = settings.forest_collection_enabled
    keyed = bool(settings.data_go_kr_service_key)
    catalog = [
        ("opinet_browser", "오피넷 주유소·유가", "fuel_collection_job", "forest_dagster_fuel", forest and settings.opinet_browser_enabled, 28800),
    ]
    # 숲·산 원천. 켜고 끄는 일은 Dagster 일정이 맡는다(기본 정지).
    catalog.extend((dataset.key, dataset.title, dataset.job_name, dataset.trigger, keyed or not dataset.needs_service_key, int(dataset.interval.total_seconds()))
                   for dataset in DATASETS.values())
    triggers = {row[3] for row in catalog}
    ranked = select(CollectionRun.id, func.row_number().over(partition_by=CollectionRun.trigger, order_by=(CollectionRun.started_at.desc(), CollectionRun.id.desc())).label("rank")).where(CollectionRun.trigger.in_(triggers), CollectionRun.status != "skipped").subquery()
    runs = (await session.scalars(select(CollectionRun).join(ranked, CollectionRun.id == ranked.c.id).where(ranked.c.rank == 1))).all()
    by_trigger = {row.trigger: row for row in runs}
    successes = dict((await session.execute(select(CollectionRun.trigger, func.max(CollectionRun.finished_at)).where(CollectionRun.trigger.in_(triggers), CollectionRun.status == "success").group_by(CollectionRun.trigger))).all())
    states = {row.source: row for row in (await session.scalars(select(ForestCollectionState))).all()}
    # 채움률은 보고서가 있는 가장 최근 끝난 실행에서 읽는다(실행 중·실패 실행 동안 깜빡이지 않게).
    completeness_reports = await latest_reports(session, triggers)
    items = []
    for source, name, job, trigger, enabled, interval in catalog:
        run, state = by_trigger.get(trigger), states.get(source)
        last_success = state.last_success_at if state else successes.get(trigger)
        last_started = state.last_started_at if state else run.started_at if run else None
        failed = bool(state.last_error) if state else bool(
            run and run.status in {"failed", "failure", "partial", "partial_success"})
        source_status = "failed" if failed else "success" if state and state.last_success_at else "not_collected"
        status = "disabled" if not enabled else source_status if state else run.status if run else "not_collected"
        next_due = state.next_due_at if state else None
        # 최근 실행이 저장한 배치의 필드 채움률(성공 실행만 보고서가 있다). 수집은 성공이라 상태는 그대로 두고, 실패가 아닐
        # 때만 고정 오류 코드로 올려 운영 화면이 주의 항목으로 보이게 한다(기본은 export를 막지 않는 경보다).
        report = completeness_reports.get(trigger, {}).get(source) if enabled else None
        completeness = report if isinstance(report, dict) else None
        completeness_status = completeness.get("status") if completeness else None
        degraded_fields = ([f"{item.get('field')}:{item.get('rule')}" for item in completeness.get("degraded") or []
                            if isinstance(item, dict)] if completeness_status == "degraded" else None)
        items.append(ProviderCollectionStatus(source=source, name=name, job_name=job, job_status=run.status if run else None, enabled=enabled,
            status=status, interval_seconds=interval, last_started_at=serialize_utc(last_started) if last_started else None,
            last_success_at=serialize_utc(last_success) if last_success else None,
            next_due_at=serialize_utc(next_due) if next_due else None,
            # 실행 소실(작업자 재시작·강제 종료로 결과 없이 끝남)은 실패와 구분한다 — 관리자 재시도로 이어 할 수 있다.
            error_code=("collection_lost" if state and state.last_error == LOST_FUEL_ATTEMPT_ERROR
                        else "source_feature_shrink_refused" if failed and state and (state.last_error or "").startswith(
                            "ShrunkSourceFeatureSetError")
                        else "collection_failed" if failed
                        else "field_completeness_degraded" if completeness_status == "degraded" else None),
            field_completeness_status=completeness_status if completeness_status in {"ok", "degraded"} else None,
            degraded_fields=degraded_fields))
    return ProviderStatusResponse(generated_at=now_utc(), items=items)
