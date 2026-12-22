"""수집 작업 전체의 읽기 전용 운영 목록. 설정과 실행 성공을 구분한다."""
import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc, to_seoul
from app.models import CollectionRun, FerryPort, FerryTimetableSnapshot, KricStationCode, KricTimetableSnapshot, ForestCollectionState
from app.schemas import AnalyticsRefreshStatus, KricCoverage, ProviderCollectionStatus, ProviderStatusResponse
from app.services.analytics_cache import ANALYTICS_REFRESH_WARN_AFTER, DASHBOARD_REFRESH_GRACE, analytics_refresh_health
from app.services.field_completeness import latest_reports
from app.services.forest_collection import LOST_FUEL_ATTEMPT_ERROR, parse_isolated_rows

logger = logging.getLogger(__name__)


async def provider_status(session: AsyncSession, settings: Settings) -> ProviderStatusResponse:
    forest = settings.forest_collection_enabled
    keyed = bool(settings.data_go_kr_service_key)
    catalog = [
        ("kac_parking", "한국공항공사 주차", "realtime_collection_job", "dagster_airport", keyed, settings.collect_interval_seconds),
        ("incheon_parking", "인천공항 주차", "realtime_collection_job", "dagster_airport", keyed and settings.enable_incheon_collection, settings.collect_interval_seconds),
        ("kac_fee", "한국공항공사 주차요금", "realtime_collection_job", "dagster_airport", keyed and settings.enable_fee_collection, settings.collect_interval_seconds),
        ("incheon_fee", "인천공항 주차요금", "realtime_collection_job", "dagster_airport", keyed and settings.enable_incheon_fee_collection, settings.collect_interval_seconds),
        ("krex_traffic_flow", "고속도로 소통", "realtime_collection_job", "forest_dagster_highway", forest and bool(settings.kex_ex_api_key), settings.forest_collect_interval_seconds),
        ("krex_traffic_incident", "고속도로 돌발", "realtime_collection_job", "forest_dagster_highway", forest and bool(settings.kex_ex_api_key), settings.forest_collect_interval_seconds),
        ("opinet_browser", "오피넷 주유소·유가", "fuel_collection_job", "forest_dagster_fuel", forest and settings.opinet_browser_enabled, 28800),
        ("kric_public_file", "KRIC 역·노선 파일", "rail_reference_collection_job", "dagster_rail", settings.rail_reference_collection_enabled, 172800),
        ("kric_timetable", "KRIC 예정 시간표", "kric_timetable_collection_job", "dagster_kric_timetable", settings.kric_timetable_collection_enabled and bool(settings.kric_service_key), 86400),
        ("general_rail_timetable", "일반철도 예정 시간표", "general_rail_timetable_collection_job", "dagster_general_rail_timetable", bool(settings.data_go_kr_service_key), 86400),
        ("data_go_kr_maritime", "여객항구·선종", "maritime_reference_collection_job", "dagster_maritime", keyed and settings.maritime_reference_collection_enabled, 259200),
        ("ferry_timetable", "여객선 10일 운항시간표", "ferry_timetable_collection_job", "dagster_ferry_timetable", keyed and settings.ferry_timetable_collection_enabled, 14400),
        ("data_go_kr_tago", "TAGO 고속·시외버스 터미널", "bus_reference_collection_job", "dagster_bus_reference", keyed and settings.bus_reference_collection_enabled, 259200),
        ("vworld_place", "VWorld 항구·버스 터미널 위치", "place_location_collection_job", "dagster_place_locations", settings.place_location_collection_enabled and bool(settings.vworld_api_key), 86400),
        ("kakao_place", "카카오 항구·버스 터미널 위치", "kakao_place_location_collection_job", "dagster_kakao_place_locations", settings.kakao_place_collection_enabled and bool(settings.kakao_rest_api_key), 86400),
        ("krex_rest_area", "휴게소 기준정보", "rest_area_reference_collection_job", "dagster_rest_area_reference", keyed and settings.rest_area_collection_enabled, 86400),
        ("krex_rest_area_food", "휴게소 먹거리(코드·메뉴)", "rest_area_food_collection_job", "dagster_rest_area_food", settings.rest_area_collection_enabled and bool(settings.kex_ex_api_key), 86400),
        ("krex_rest_area_fuel", "휴게소 주유소 유가", "rest_area_fuel_price_collection_job", "dagster_rest_area_fuel", settings.rest_area_collection_enabled and bool(settings.kex_ex_api_key), 14400),
    ]
    catalog.append(("vadahub", "배편 항로·시설 기준자료", "vadahub_reference_collection_job", "dagster_vadahub", settings.vadahub_collection_enabled, 604800))
    triggers = {row[3] for row in catalog}
    ranked = select(CollectionRun.id, func.row_number().over(partition_by=CollectionRun.trigger, order_by=(CollectionRun.started_at.desc(), CollectionRun.id.desc())).label("rank")).where(CollectionRun.trigger.in_(triggers), CollectionRun.status != "skipped").subquery()
    runs = (await session.scalars(select(CollectionRun).join(ranked, CollectionRun.id == ranked.c.id).where(ranked.c.rank == 1))).all()
    by_trigger = {row.trigger: row for row in runs}
    kric_attempt = await session.scalar(select(func.max(CollectionRun.started_at)).where(CollectionRun.trigger == "dagster_kric_timetable"))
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
        if source == "general_rail_timetable" and last_started:
            next_due = serialize_utc(last_started) + timedelta(hours=24)
        if source == "kric_timetable" and kric_attempt:
            if kric_attempt.tzinfo is None:
                kric_attempt = kric_attempt.replace(tzinfo=now_utc().tzinfo)
            next_due = (kric_attempt + timedelta(hours=24) if run and run.error_message in {"KricAuthError", "KricRateLimitError"}
                        else kric_attempt.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1))
            # 진단 후 보호 기록은 성공으로 계산하지 않되, 언제까지 대기하는지는 보여준다.
            if enabled and run is None:
                status = "throttled" if next_due > now_utc() else "not_collected"
        # 공항은 같은 job을 공유한다. job 성공을 개별 provider 성공으로 단정하지 않는다.
        if source in {"kac_parking", "incheon_parking", "kac_fee", "incheon_fee"} and enabled:
            status = "shared_job_" + status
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
                        else "collection_failed" if failed
                        else "field_completeness_degraded" if completeness_status == "degraded" else None),
            field_completeness_status=completeness_status if completeness_status in {"ok", "degraded"} else None,
            degraded_fields=degraded_fields,
            isolated_rows=own_isolated if enabled and not failed and own_isolated else None,
            job_isolated_rows=sum(isolated.values()) if isolated_only else None))
    for source, name, enabled in [("flights", "공항 출도착", keyed and settings.enable_flight_status_markers), ("bus_timetable", "TAGO 버스 시간표", keyed), ("general_rail", "TAGO 일반철도 시간표", keyed)]:
        items.append(ProviderCollectionStatus(source=source, name=name, mode="on_demand", enabled=enabled, status="on_demand" if enabled else "disabled"))
    for source, name in [("seoulgokr", "서울 교통정보")]:
        items.append(ProviderCollectionStatus(source=source, name=name, mode="unconnected", enabled=False, status="unconnected"))
    today = to_seoul(now_utc()).date()
    end = today + timedelta(days=settings.ferry_timetable_storage_days)
    ports = int(await session.scalar(select(func.count()).select_from(FerryPort).where(FerryPort.source == "data_go_kr_maritime")) or 0)
    stored = int(await session.scalar(select(func.count()).select_from(FerryTimetableSnapshot).join(FerryPort, (FerryPort.source == FerryTimetableSnapshot.source) & (FerryPort.port_id == FerryTimetableSnapshot.departure_port_id)).where(FerryTimetableSnapshot.service_date >= today, FerryTimetableSnapshot.service_date < end, FerryPort.source == "data_go_kr_maritime")) or 0)
    stations, linked = (await session.execute(select(func.count(KricStationCode.id), func.count(KricStationCode.rail_station_id)).where(KricStationCode.active.is_(True)))).one()
    count, fresh, oldest = (await session.execute(select(
        func.count(KricTimetableSnapshot.id),
        func.count(KricTimetableSnapshot.id).filter(KricTimetableSnapshot.collected_at >= now_utc() - timedelta(hours=48)),
        func.min(KricTimetableSnapshot.collected_at),
    ).join(KricStationCode, KricStationCode.id == KricTimetableSnapshot.station_id).where(KricStationCode.active.is_(True)))).one()
    coverage = KricCoverage(station_count=stations, linked_station_count=linked, expected_snapshots=stations * 3,
        stored_snapshots=count, fresh_snapshots=fresh, oldest_collected_at=serialize_utc(oldest) if oldest else None)
    try:
        health = await analytics_refresh_health(session, settings)
    except Exception:  # noqa: BLE001 — 부가 판정 실패로 수집 상태 목록 전체를 500으로 만들지 않는다.
        logger.warning("airport analytics refresh health check failed", exc_info=True)
        await session.rollback()
        health = None
    analytics = None if health is None else AnalyticsRefreshStatus(
        status=health.status, alerting=health.alerting, generated_at=health.generated_at,
        pending_since=health.pending_since, pending_seconds=health.pending_seconds,
        generated_age_seconds=health.generated_age_seconds,
        warn_after_seconds=int(ANALYTICS_REFRESH_WARN_AFTER.total_seconds()),
        fallback_after_seconds=int(DASHBOARD_REFRESH_GRACE.total_seconds()),
    )
    return ProviderStatusResponse(generated_at=now_utc(), items=items, ferry_window_start=today, ferry_window_end=end - timedelta(days=1), ferry_expected_snapshots=ports * settings.ferry_timetable_storage_days, ferry_stored_snapshots=stored, kric_coverage=coverage, airport_analytics_cache=analytics)
