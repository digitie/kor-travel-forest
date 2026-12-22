"""수집 작업 전체의 읽기 전용 운영 목록. 설정과 실행 성공을 구분한다."""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc
from app.models import CollectionRun, ForestCollectionState
from app.schemas import ProviderCollectionStatus, ProviderStatusResponse
from app.services.field_completeness import latest_reports
from app.services.forest_collection import LOST_FUEL_ATTEMPT_ERROR, parse_isolated_rows
from app.services.source_features import DATASETS


async def provider_status(session: AsyncSession, settings: Settings) -> ProviderStatusResponse:
    forest = settings.forest_collection_enabled
    keyed = bool(settings.data_go_kr_service_key)
    catalog = [
        ("krex_traffic_flow", "고속도로 소통", "realtime_collection_job", "forest_dagster_highway", forest and bool(settings.kex_ex_api_key), settings.forest_collect_interval_seconds),
        ("krex_traffic_incident", "고속도로 돌발", "realtime_collection_job", "forest_dagster_highway", forest and bool(settings.kex_ex_api_key), settings.forest_collect_interval_seconds),
        ("opinet_browser", "오피넷 주유소·유가", "fuel_collection_job", "forest_dagster_fuel", forest and settings.opinet_browser_enabled, 28800),
        ("krex_rest_area", "휴게소 기준정보", "rest_area_reference_collection_job", "dagster_rest_area_reference", keyed and settings.rest_area_collection_enabled, 86400),
        ("krex_rest_area_food", "휴게소 먹거리(코드·메뉴)", "rest_area_food_collection_job", "dagster_rest_area_food", settings.rest_area_collection_enabled and bool(settings.kex_ex_api_key), 86400),
        ("krex_rest_area_fuel", "휴게소 주유소 유가", "rest_area_fuel_price_collection_job", "dagster_rest_area_fuel", settings.rest_area_collection_enabled and bool(settings.kex_ex_api_key), 14400),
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
        # 무효 원천 행만 격리한 부분 성공은 실패가 아니다(유효 행은 저장·승격). 격리가 늘 남는 행 하나 때문에
        # 공동 job의 원천이 계속 실패로 보이지 않게, 격리 기록 말고 다른 오류가 없을 때만 실패에서 뺀다.
        isolated, other_errors = parse_isolated_rows(run.error_message if run else None)
        isolated_only = bool(run and run.status == "partial_success" and isolated and not other_errors)
        if isolated_only and not state and run.finished_at is not None:
            # 격리만 있는 실행은 정상 행을 저장·승격했다. 공동 job의 최근 성공 시각이 멈춰 신선도 신호가 사라지지 않게 한다.
            last_success = max(filter(None, (last_success, run.finished_at)), key=serialize_utc)
        own_isolated = isolated.get(source) if run and run.status == "partial_success" else None
        failed = bool(state.last_error) if state else bool(
            run and run.status in {"failed", "failure", "partial", "partial_success"} and not isolated_only)
        source_status = "failed" if failed else "success" if state and state.last_success_at else "not_collected"
        status = "disabled" if not enabled else source_status if state else run.status if run else "not_collected"
        if enabled and not failed and own_isolated:
            status = "partial_success"
        elif enabled and not state and isolated_only:
            status = "success"  # 같은 job의 다른 원천만 행을 격리했다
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
                        # 휴게소 축소 가드(첫 거부 36시간 뒤 자동 해제)와 자연키 붕괴 가드(원천 수정 또는 1회 확인 필요)는
                        # 처리 방법이 달라 원인 미상 실패와 구분한다. 직전 집합(지도·export)은 그대로다.
                        else "rest_area_shrink_refused" if failed and state and (state.last_error or "").startswith(
                            ("ShrunkRestAreaReferenceCollectionError", "ShrunkRestAreaFoodCollectionError"))
                        else "rest_area_identity_collapsed" if failed and state and (state.last_error or "").startswith(
                            "CollapsedRestAreaIdentityError")
                        else "source_feature_shrink_refused" if failed and state and (state.last_error or "").startswith(
                            "ShrunkSourceFeatureSetError")
                        else "collection_failed" if failed
                        else "field_completeness_degraded" if completeness_status == "degraded" else None),
            field_completeness_status=completeness_status if completeness_status in {"ok", "degraded"} else None,
            degraded_fields=degraded_fields,
            isolated_rows=own_isolated if enabled and not failed and own_isolated else None,
            job_isolated_rows=sum(isolated.values()) if isolated_only else None))
    return ProviderStatusResponse(generated_at=now_utc(), items=items)
