"""KRIC 예정 시간표를 역·운행일별 하루 한 번 저장하고 미수집분은 다음 배치로 이어간다."""
from __future__ import annotations

import asyncio
import heapq
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

from kric import HUMETRO_PARSER_REVISION, HumetroAuthError, HumetroClient, HumetroRateLimitError, KricAuthError, KricRateLimitError, KricClient, KricFileClient, KricNetworkError, KricNoDataError, KricServerError, RustfsObjectStore, StationCodeInfo, StoredObject
from sqlalchemy import or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, to_seoul
from app.models import (
    CollectionRun, KricStationCode, KricStationMappingRegistry, KricTimetableSnapshot,
    RailServiceDay, RailStationReference, RawApiResponse, KricTimetableAttempt,
)
from app.services.rail_station_mapping import (
    automatic_station_mappings,
    catalog_digest,
    effective_station_mappings,
    station_catalog,
)
from app.services.holidays import HolidayService
from app.services.schema_drift import (
    SOURCE_SCHEMA_DRIFT, SourceSchemaDriftError, classified_error_name, is_schema_drift_error, provider_secrets,
    run_error_message,
)

TRIGGER = "dagster_kric_timetable"
#: 원천 전체를 24시간 쉬게 하는 실패. 실행 기록에는 기반 클래스 이름으로 남긴다(하위 클래스도 같은 대기).
KRIC_SOURCE_WIDE_ERRORS = (KricAuthError, KricRateLimitError, HumetroAuthError, HumetroRateLimitError)
#: 역 시간표 행에서 스냅샷에 옮기는 SDK 필드. 이름을 직접 읽는다 — SDK가 필드 이름을 바꾸면 조용히 null이 되지 않고
#: 실패한다. 열차별 시간표(`trainUseInfo/subwayTimetable`, `SubwayTimetableEntry`)에는 기·종점 코드가 원래 없다.
KRIC_TIMETABLE_FIELDS = ("arrival_time", "departure_time", "origin_station_code", "terminal_station_code", "train_number")
KRIC_SUBWAY_TIMETABLE_ABSENT_FIELDS = frozenset({"origin_station_code", "terminal_station_code"})
#: 원천 형식 변경으로 막힌 제공기관을 다음 실행에서도 쉬게 하는 시간과 그 영수증 상태. 다른 제공기관은 계속 돈다.
SCHEMA_DRIFT_BLOCK = timedelta(hours=24)
# 저장본이 한 번도 없는 역·요일이 원천에서 "데이터 없음"(03)으로 확정되면 매일 다시 묻지 않는다.
# 대체 조회까지 2회를 쓰는 이 역들이 시간당 호출 예산을 먼저 소진해 저장본 갱신이 밀리는 것을 막는다.
KRIC_NO_DATA_RETRY = timedelta(days=7)
SCHEMA_DRIFT_STATUS = "schema_drift"
#: 제공기관 이름 → 영수증 source.
TIMETABLE_SOURCES = {"kric": "kric_timetable", "humetro": "humetro_timetable"}


def kric_timetable_items(rows, endpoint: str) -> list[dict[str, Any]]:
    """SDK 시간표 행을 스냅샷 dict로 옮긴다. SDK 필드가 사라지면(이름 변경) 필드 이름을 담은 drift 오류다.

    열차별 시간표(`SubwayTimetableEntry`)에는 기·종점 코드가 원래 없어 명시적으로 None이다.
    """
    absent = KRIC_SUBWAY_TIMETABLE_ABSENT_FIELDS if endpoint == "trainUseInfo/subwayTimetable" else frozenset()
    wanted = [name for name in KRIC_TIMETABLE_FIELDS if name not in absent]
    missing = {name: (name,) for name in wanted if rows and not any(hasattr(row, name) for row in rows)}
    if missing:
        raise SourceSchemaDriftError("kric", endpoint, missing, ())
    return [{**{name: None if name in absent else getattr(row, name) for name in KRIC_TIMETABLE_FIELDS},
             "provider_operation": endpoint} for row in rows]


def aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.replace(tzinfo=UTC)


class KricTimetableCollectionService:
    def __init__(
        self, settings: Settings, *, client_factory: Callable[..., Any] = KricClient,
        humetro_client_factory: Callable[..., Any] = HumetroClient,
        code_fetcher: Callable[[], Awaitable[tuple[tuple[StationCodeInfo, ...], StoredObject | None]]] | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.settings = settings
        self.client_factory = client_factory
        self.humetro_client_factory = humetro_client_factory
        self.code_fetcher = code_fetcher or self._fetch_codes
        self.sleep = sleep

    @asynccontextmanager
    async def _lease(self, session: AsyncSession) -> AsyncIterator[bool]:
        engine = session.bind
        if engine is None or engine.dialect.name != "postgresql":
            yield True
            return
        async with engine.connect() as connection:
            acquired = bool(await connection.scalar(text("SELECT pg_try_advisory_lock(hashtext('forest:kric_timetable'))")))
            try:
                yield acquired
            finally:
                if acquired:
                    await connection.execute(text("SELECT pg_advisory_unlock(hashtext('forest:kric_timetable'))"))

    async def collect(self, session: AsyncSession) -> dict[str, Any]:
        if not self.settings.kric_timetable_collection_enabled or not self.settings.kric_service_key:
            return {"status": "skipped", "reason": "KRIC timetable collection is disabled or unconfigured"}
        async with self._lease(session) as acquired:
            if not acquired:
                return {"status": "skipped", "reason": "another KRIC batch is active"}
            latest = await session.scalar(select(CollectionRun).where(CollectionRun.trigger == TRIGGER).order_by(CollectionRun.started_at.desc()).limit(1))
            if latest:
                # 공통 인증/할당량 오류는 원천 전체 보호, 그 외에는 다음 시간에 미수집분을 계속한다.
                delay = 24 if latest.error_message in {error.__name__ for error in KRIC_SOURCE_WIDE_ERRORS} else 1
                # 다음 정시 실행이 몇 초 빨리 시작해도 한 시간 전체를 건너뛰지 않는다.
                same_hour = now_utc().replace(minute=0, second=0, microsecond=0) == aware(latest.started_at).replace(minute=0, second=0, microsecond=0)
                if delay == 24 and now_utc() - aware(latest.started_at) < timedelta(hours=24):
                    return {"status": "skipped", "reason": "KRIC batch retry interval has not elapsed"}
                if delay == 1 and same_hour:
                    # 실패한 구 파서를 교체한 복구는 같은 파서의 재시도와 구분한다.
                    # 인증/할당량 보호는 위에서 끝내고, lease와 HTTP 예산은 그대로 적용한다.
                    previous_parser_failed = latest.status in {"failed", "partial"} and bool(await session.scalar(
                        select(KricTimetableAttempt.station_id).where(
                            KricTimetableAttempt.provider == "humetro", KricTimetableAttempt.outcome == "error",
                            or_(KricTimetableAttempt.provider_revision.is_(None), KricTimetableAttempt.provider_revision != HUMETRO_PARSER_REVISION),
                        ).limit(1)))
                    if not previous_parser_failed:
                        return {"status": "skipped", "reason": "KRIC batch retry interval has not elapsed"}
            run = CollectionRun(started_at=now_utc(), status="running", trigger=TRIGGER)
            session.add(run)
            await session.commit()
            run_id = run.id
            secrets = provider_secrets(self.settings)
            try:
                stations = list((await session.scalars(select(KricStationCode).where(KricStationCode.active.is_(True)))).all())
                catalog_fresh = stations and all(now_utc() - aware(row.last_seen_at) < timedelta(hours=24) for row in stations)
                archive = None
                if not catalog_fresh:
                    codes, archive = await self.code_fetcher()
                    stations = await self._sync_codes(session, codes)
                await self._sync_calendar(session)
                if not catalog_fresh:
                    session.add(RawApiResponse(
                        collection_run_id=run_id, source="kric_station_codes", endpoint="data.kric.go.kr:notice-17",
                        request_params_json=None, status_code=200, received_at=now_utc(), parse_status="success",
                        body_text=json.dumps({"station_count": len(stations), "rustfs_object_key": archive.object_key if archive else None,
                            "rustfs_bucket": archive.bucket if archive else None, "checksum_sha256": archive.checksum_sha256 if archive else None}),
                    ))
                await session.commit()
                snapshots = {(row.station_id, row.day_code): row for row in (await session.execute(select(
                    KricTimetableSnapshot.id, KricTimetableSnapshot.station_id,
                    KricTimetableSnapshot.day_code, KricTimetableSnapshot.collected_at,
                ))).all()}
                attempts = {(row.station_id, row.day_code): row for row in (await session.scalars(select(KricTimetableAttempt))).all()}
                missing_since = datetime.min.replace(tzinfo=UTC)
                today = to_seoul(now_utc()).weekday()
                preferred_day = "7" if today == 5 else "9" if today == 6 else "8"
                candidate_count = 0
                def provider(station):
                    return "humetro" if station.operator_code == "BS" and station.line_code in {"1", "2", "3", "4"} else "kric"
                # 원천 형식 변경으로 막힌 제공기관은 24시간 쉰다(인증·한도의 24시간 대기와 같은 뜻, 제공기관 단위).
                # 다른 제공기관은 매시 계속 돈다.
                blocked = {name for name, source in TIMETABLE_SOURCES.items() if await session.scalar(
                    select(RawApiResponse.id).where(
                        RawApiResponse.source == source, RawApiResponse.parse_status == SCHEMA_DRIFT_STATUS,
                        RawApiResponse.received_at >= now_utc() - SCHEMA_DRIFT_BLOCK,
                    ).limit(1))}
                drift_messages: dict[str, str] = {}

                async def block_provider(name, endpoint, exc, affected) -> None:
                    """이 제공기관을 이번 실행 끝까지 막고 형식 변경을 남긴다. 대상 시도는 묶어 두지 않는다."""
                    message = run_error_message(exc, secrets=secrets)
                    drift_messages.setdefault(name, message)
                    blocked.add(name)
                    for row in affected:
                        # `pending`·방금 시각으로 남기면 그 역·요일이 24시간 묶인다. 형식 변경은 역의 잘못이 아니다 —
                        # 시도 시각을 하루 앞으로 돌려 제공기관 막힘이 풀리는 즉시 다시 대상이 되게 한다.
                        row.outcome = "error"
                        row.attempted_at = now_utc() - timedelta(hours=24)
                    session.add(RawApiResponse(collection_run_id=run_id, source=TIMETABLE_SOURCES[name], endpoint=endpoint,
                        status_code=0, received_at=now_utc(), parse_status=SCHEMA_DRIFT_STATUS, parse_error=message,
                        body_text=json.dumps({"error_type": type(exc).__name__})))
                    await session.commit()

                def due(station, day):
                    previous = snapshots.get((station.id, day))
                    attempt = attempts.get((station.id, day))
                    if provider(station) in blocked:
                        return False
                    return ((previous is None or now_utc() - aware(previous.collected_at) >= timedelta(hours=24))
                        and (attempt is None or attempt.provider != provider(station)
                            or (provider(station) == "humetro" and attempt.outcome == "error" and attempt.provider_revision != HUMETRO_PARSER_REVISION)
                            or now_utc() - aware(attempt.attempted_at) >= retry_after(previous, attempt)))
                def retry_after(previous, attempt):
                    return (KRIC_NO_DATA_RETRY if previous is None and attempt.provider == "kric" and attempt.outcome == "no_data"
                        else timedelta(hours=24))
                def eligible_candidates():
                    nonlocal candidate_count
                    for station in stations:
                        for day in ("7", "8", "9"):
                            if due(station, day):
                                candidate_count += 1
                                yield station, day
                candidates = eligible_candidates()
                def confirmed_empty(pair):
                    # 7일 보류가 끝난 "데이터 없음" 재확인은 만료된 저장본 갱신 뒤로 미룬다(한꺼번에 돌아와 예산을 먼저 쓰지 않게).
                    attempt = attempts.get((pair[0].id, pair[1]))
                    return ((pair[0].id, pair[1]) not in snapshots and attempt is not None
                        and attempt.provider == "kric" and attempt.outcome == "no_data")
                candidates = heapq.nsmallest(self.settings.kric_timetable_max_calls, candidates, key=lambda pair: (
                    confirmed_empty(pair),
                    aware(snapshots[(pair[0].id, pair[1])].collected_at) if (pair[0].id, pair[1]) in snapshots else missing_since,
                    pair[1] != preferred_day, pair[0].id, pair[1],
                ))
                count = 0
                attempted = 0
                failures = 0
                no_data = 0
                provider_calls = 0
                alternate_stored = 0
                alternate_deferred = 0
                humetro_stored = 0
                humetro_calls = 0
                humetro_done = set()
                consecutive_failures = 0
                async with self.client_factory(self.settings.kric_service_key, timeout=self.settings.api_timeout_seconds) as client, self.humetro_client_factory(timeout=self.settings.api_timeout_seconds) as humetro:
                    for station, day in candidates:
                        if provider(station) in blocked:
                            continue  # 이번 실행 중 형식 변경으로 막힌 제공기관
                        if provider(station) == "humetro" and station.id in humetro_done:
                            continue
                        if provider_calls >= self.settings.kric_timetable_max_calls:
                            break
                        # 4시간 Dagster 상한 전에 끝내고 다음 시간 배치에서 미수집 역을 재개한다.
                        if now_utc() - aware(run.started_at) >= timedelta(hours=3):
                            break
                        if attempted:
                            await self.sleep(self.settings.kric_timetable_request_interval_seconds)
                        if now_utc() - aware(run.started_at) >= timedelta(hours=3):
                            break
                        if provider(station) == "humetro":
                            humetro_done.add(station.id)
                            # 공식 페이지 하나가 모든 요일을 포함한다. 방향별 HTTP는 각각 세고
                            # 같은 정상 원문의 다른 요일도 함께 저장해 중복 조회를 줄인다.
                            days = [value for value in ("7", "8", "9") if due(station, value)]
                            if not days or provider_calls + 2 > self.settings.kric_timetable_max_calls:
                                continue
                            for value in days:
                                attempt = attempts.get((station.id, value))
                                if attempt is None:
                                    attempt = KricTimetableAttempt(station_id=station.id, day_code=value)
                                    attempts[(station.id, value)] = attempt
                                    session.add(attempt)
                                attempt.provider, attempt.attempted_at, attempt.outcome = "humetro", now_utc(), "pending"
                                attempt.provider_revision = HUMETRO_PARSER_REVISION
                            attempted += len(days)
                            await session.commit()
                            try:
                                provider_calls += 1
                                humetro_calls += 1
                                first = await humetro.get_station_page_for_kric(line_code=station.line_code, station_code=station.station_code)
                                if not first.available_directions or not set(first.available_directions) <= {"0", "1"} or first.direction not in first.available_directions:
                                    raise ValueError("HUmetro direction contract invalid")
                                pages = [first]
                                for direction in first.available_directions:
                                    if direction == first.direction:
                                        continue
                                    await self.sleep(self.settings.kric_timetable_request_interval_seconds)
                                    provider_calls += 1
                                    humetro_calls += 1
                                    page = await humetro.get_station_page_for_kric(line_code=station.line_code, station_code=station.station_code, direction=direction)
                                    if page.available_directions != first.available_directions:
                                        raise ValueError("HUmetro direction set changed during collection")
                                    pages.append(page)
                                rows = [row for page in pages for row in page.items]
                                if (not rows or any(page.station_code != station.station_code or page.line_code != station.line_code for page in pages)
                                        or any((row.rail_operator_code, row.line_code, row.station_code) != ("BS", station.line_code, station.station_code) or row.day_code not in {"7", "8", "9"} for row in rows)):
                                    raise ValueError("HUmetro timetable identity or content invalid")
                                for page in pages:
                                    session.add(RawApiResponse(collection_run_id=run_id, source="humetro_timetable", endpoint="humetro/stationtime",
                                        request_params_json={"line_code":station.line_code,"station_code":station.station_code,"direction":page.direction},
                                        status_code=200, received_at=now_utc(), parse_status="success",
                                        body_text=json.dumps({"source_url":page.source_url,"source_station_code":page.source_station_code,"checksum_sha256":page.checksum_sha256,"row_count":len(page.items),"parser_revision":HUMETRO_PARSER_REVISION})))
                                for value in days:
                                    items = [{"departure_time":row.departure_time,"arrival_time":None,"train_number":None,
                                        "origin_station_code":None,"terminal_station_code":row.terminal_station_code,
                                        "destination_name":row.destination_name,"source_clock":row.source_clock,
                                        "provider_operation":"humetro/stationtime","time_precision":"minute"} for row in rows if row.day_code == value]
                                    attempt = attempts[(station.id,value)]
                                    if not items:
                                        attempt.outcome = "no_data"
                                        no_data += 1
                                        continue
                                    snapshot = snapshots.get((station.id,value))
                                    if snapshot is None:
                                        snapshot = KricTimetableSnapshot(station_id=station.id, day_code=value, collected_at=now_utc(), items_json=items)
                                        session.add(snapshot)
                                    else:
                                        await session.execute(update(KricTimetableSnapshot).where(KricTimetableSnapshot.id == snapshot.id).values(collected_at=now_utc(),items_json=items))
                                    snapshots[(station.id,value)] = snapshot
                                    attempt.outcome = "stored"
                                    count += 1
                                    humetro_stored += 1
                                await session.commit()
                                consecutive_failures = 0
                            except Exception as exc:
                                if is_schema_drift_error(exc):
                                    # 원천 형식 변경: 이 제공기관만 막고 다른 제공기관은 계속한다. 실행은 끝에서 실패다.
                                    await block_provider("humetro", "humetro/stationtime", exc,
                                                         [attempts[(station.id, value)] for value in days])
                                    continue
                                if not isinstance(exc, (KricNetworkError, KricServerError)):
                                    raise
                                failures += len(days)
                                consecutive_failures += 1
                                for value in days:
                                    attempts[(station.id,value)].outcome = "error"
                                session.add(RawApiResponse(collection_run_id=run_id, source="humetro_timetable", endpoint="humetro/stationtime",
                                    status_code=0, received_at=now_utc(), parse_status="error", parse_error=type(exc).__name__,body_text=json.dumps({"error_type":type(exc).__name__,"parser_revision":HUMETRO_PARSER_REVISION})))
                                await session.commit()
                                if consecutive_failures >= 3:
                                    break
                            continue
                        attempted += 1
                        attempt = attempts.get((station.id, day))
                        if attempt is None:
                            attempt = KricTimetableAttempt(station_id=station.id, day_code=day, attempted_at=now_utc(), outcome="pending", provider="kric")
                            session.add(attempt)
                            attempts[(station.id,day)] = attempt
                        else:
                            attempt.attempted_at = now_utc()
                            attempt.outcome = "pending"
                            attempt.provider = "kric"
                            attempt.provider_revision = None
                        await session.commit()  # 실패/강제 종료 때도 같은 역을 하루에 반복 호출하지 않는다.
                        endpoint = "convenientInfo/stationTimetable"
                        try:
                            provider_calls += 1
                            try:
                                rows = await client.get_station_timetable(rail_operator_code=station.operator_code,
                                    line_code=station.line_code, station_code=station.station_code, day_code=day)
                            except KricNoDataError:
                                if provider_calls >= self.settings.kric_timetable_max_calls:
                                    alternate_deferred += 1
                                    raise
                                session.add(RawApiResponse(collection_run_id=run_id, source="kric_timetable",
                                    endpoint=endpoint, status_code=200,
                                    request_params_json={"operator_code": station.operator_code, "line_code": station.line_code,
                                        "station_code": station.station_code, "day_code": day},
                                    received_at=now_utc(), parse_status="no_data", body_text='{"resultCode":"03"}'))
                                await session.commit()
                                await self.sleep(self.settings.kric_timetable_request_interval_seconds)
                                endpoint = "trainUseInfo/subwayTimetable"
                                provider_calls += 1
                                rows = await client.get_subway_timetable(rail_operator_code=station.operator_code,
                                    line_code=station.line_code, station_code=station.station_code, day_code=day)
                        except KricNoDataError:
                            no_data += 1
                            consecutive_failures = 0
                            # 예산 때문에 대체 조회를 못 한 경우는 "데이터 없음" 확정이 아니므로 7일 보류 대상에서 뺀다.
                            attempt.outcome = "pending" if endpoint == "convenientInfo/stationTimetable" else "no_data"
                            session.add(RawApiResponse(collection_run_id=run_id, source="kric_timetable",
                                endpoint=endpoint, status_code=200,
                                request_params_json={"operator_code": station.operator_code, "line_code": station.line_code,
                                    "station_code": station.station_code, "day_code": day},
                                received_at=now_utc(), parse_status="no_data", body_text='{"resultCode":"03"}'))
                            await session.commit()  # 마지막 정상 저장본을 빈 응답으로 덮어쓰지 않는다.
                            continue
                        except Exception as exc:
                            if is_schema_drift_error(exc):
                                # 원천 형식 변경: 이 제공기관만 막고 다른 제공기관은 계속한다. 실행은 끝에서 실패다.
                                await block_provider("kric", endpoint, exc, [attempt])
                                continue
                            if not isinstance(exc, (KricNetworkError, KricServerError)):
                                raise
                            # 개별 역의 서버/스키마 실패가 뒤의 모든 역을 48시간 막지 않게 한다.
                            # 인증·할당량 오류와 응답 정체 불일치는 기존처럼 배치를 즉시 중단한다.
                            failures += 1
                            attempt.outcome = "error"
                            consecutive_failures += 1
                            session.add(RawApiResponse(collection_run_id=run_id, source="kric_timetable",
                                endpoint=endpoint, status_code=0,
                                request_params_json={"operator_code": station.operator_code, "line_code": station.line_code,
                                    "station_code": station.station_code, "day_code": day},
                                received_at=now_utc(), parse_status="error", parse_error=type(exc).__name__,
                                body_text=json.dumps({"error_type": type(exc).__name__})))
                            await session.commit()
                            if consecutive_failures >= 3:
                                break
                            continue
                        consecutive_failures = 0
                        if any((row.rail_operator_code, row.line_code, row.station_code, str(row.day_code)) !=
                               (station.operator_code, station.line_code, station.station_code, day) for row in rows):
                            raise ValueError("KRIC timetable response identity does not match requested station/day")
                        # 열차별 API에는 기·종점이 없다. SDK의 실제 typed 시각/열차번호만
                        # 저장하고 행선지를 열차번호나 역 순서로 추정하지 않는다.
                        try:
                            items = kric_timetable_items(rows, endpoint)
                        except SourceSchemaDriftError as exc:
                            await block_provider("kric", endpoint, exc, [attempt])
                            continue
                        if endpoint == "trainUseInfo/subwayTimetable":
                            alternate_stored += 1
                            session.add(RawApiResponse(collection_run_id=run_id, source="kric_timetable",
                                endpoint=endpoint, status_code=200,
                                request_params_json={"operator_code": station.operator_code, "line_code": station.line_code,
                                    "station_code": station.station_code, "day_code": day},
                                received_at=now_utc(), parse_status="success", body_text=json.dumps({"stored_row_count":len(items)})))
                        attempt.outcome = "stored"
                        snapshot = snapshots.get((station.id, day))
                        if snapshot is None:
                            snapshot = KricTimetableSnapshot(station_id=station.id, day_code=day, collected_at=now_utc(), items_json=items)
                            session.add(snapshot)
                        else:
                            await session.execute(update(KricTimetableSnapshot).where(KricTimetableSnapshot.id == snapshot.id).values(collected_at=now_utc(), items_json=items))
                        await session.commit()  # 다음 역 실패가 앞서 검증한 정상 저장본을 없애지 않는다.
                        count += 1
                run.status = "partial" if failures and count else "failed" if failures else "success"
                run.finished_at = now_utc()
                run.error_message = json.dumps({"failed_snapshot_count": failures,
                    "stopped_after_consecutive_failures": consecutive_failures >= 3}) if failures else None
                if drift_messages:
                    # 형식 변경은 정상 저장분이 있어도 실행 실패다(다른 제공기관 저장분은 이미 확정했다).
                    run.status = "failed"
                    run.error_message = "\n".join(drift_messages[name] for name in sorted(drift_messages))
                await session.commit()
                return {"status": run.status, "run_id": run_id, "station_count": len(stations),
                        **({"error_code": SOURCE_SCHEMA_DRIFT, "schema_drift_providers": sorted(drift_messages)}
                           if drift_messages else {}),
                        "linked_station_count": sum(station.rail_station_id is not None for station in stations),
                        "stored_snapshot_count": count, "failed_snapshot_count": failures,
                        "no_data_snapshot_count": no_data,
                        "provider_call_count": provider_calls, "alternate_stored_snapshot_count": alternate_stored,
                        "humetro_stored_snapshot_count":humetro_stored,"humetro_provider_call_count":humetro_calls,
                        "alternate_deferred_snapshot_count": alternate_deferred,
                        "attempted_snapshot_count": attempted, "deferred_snapshot_count": candidate_count - attempted}
            except (Exception, asyncio.CancelledError) as exc:
                await session.rollback()
                stored_run = await session.get(CollectionRun, run_id)
                if stored_run:
                    stored_run.status, stored_run.finished_at, stored_run.error_message = "failed", now_utc(), (
                        classified_error_name(exc, KRIC_SOURCE_WIDE_ERRORS) or run_error_message(exc, secrets=secrets))
                    await session.commit()
                if isinstance(exc, asyncio.CancelledError):
                    raise asyncio.CancelledError() from None
                # Dagster가 traceback을 기록해도 provider URL·인증키 원문은 노출하지 않는다.
                raise RuntimeError(f"KRIC collection failed: {type(exc).__name__}") from None

    async def _sync_codes(self, session: AsyncSession, codes: tuple[StationCodeInfo, ...]) -> list[KricStationCode]:
        keys = [(row.rail_operator_code, row.line_code, row.station_code) for row in codes]
        if not codes or any(not all(key) for key in keys) or len(set(keys)) != len(keys):
            raise ValueError("KRIC station code file is empty, incomplete or has duplicate identities")
        if any(not all((row.rail_operator_name, row.line_name, row.station_name)) for row in codes):
            raise ValueError("KRIC station code file has incomplete names")
        place_rows = (await session.scalars(
            select(RailStationReference).where(RailStationReference.source == "kric_public_file")
        )).all()
        registry = await session.scalar(
            select(KricStationMappingRegistry).where(KricStationMappingRegistry.id == 1).with_for_update()
        )
        if registry is None:
            registry = KricStationMappingRegistry(
                id=1, catalog_json=[], automatic_mappings_json=[], manual_mappings_json=[], updated_at=now_utc(),
            )
            session.add(registry)
        catalog = station_catalog(codes)
        automatic = automatic_station_mappings(codes, place_rows)
        effective = effective_station_mappings(
            codes, place_rows, automatic, registry.manual_mappings_json or [],
        )
        old = {
            (row.operator_code, row.line_code, row.station_code): row
            for row in (await session.scalars(select(KricStationCode))).all()
        }
        # KRIC 코드 목록 JSON과 수동 연결 JSON을 함께 저장한다. 새 코드 목록이 올 때
        # 관리자가 고친 매핑은 유지하고, 유일한 코드·역번호·역명 대조만 자동 적용한다.
        await session.execute(update(KricStationCode).values(active=False, rail_station_id=None))
        result = []
        seen_at = now_utc()
        place_ids = {str(place.identity_key): place.id for place in place_rows}
        for item, key in zip(codes, keys, strict=True):
            name = (item.rail_operator_name, item.line_name, item.station_name)
            station = old.get(key)
            if station is None:
                station = KricStationCode(operator_code=key[0], line_code=key[1], station_code=key[2])
                session.add(station)
            station.operator_name, station.line_name, station.station_name = name
            resolved = effective.get(key)
            station.rail_station_id = place_ids.get(resolved[0]) if resolved else None
            station.active, station.last_seen_at = True, seen_at
            result.append(station)
        registry.catalog_json = catalog
        registry.automatic_mappings_json = automatic
        registry.catalog_sha256 = catalog_digest(catalog)
        registry.catalog_updated_at = seen_at
        registry.updated_at = seen_at
        await session.flush()
        return result

    async def _fetch_codes(self) -> tuple[tuple[StationCodeInfo, ...], StoredObject | None]:
        settings = self.settings
        if not settings.rustfs_is_configured:
            raise RuntimeError("RustFS configuration is required for KRIC station code files")
        async with RustfsObjectStore.from_s3_compatible_settings(
            endpoint_url=settings.rustfs_endpoint_url, bucket=settings.rustfs_bucket,
            access_key_id=settings.rustfs_access_key_id, secret_access_key=settings.rustfs_secret_access_key,
            region_name=settings.rustfs_region_name, prefix=settings.rustfs_raw_prefix,
            allow_insecure_http=settings.rustfs_allow_insecure_http,
        ) as store, KricFileClient(timeout=settings.api_timeout_seconds) as client:
            return await client.get_station_codes_to_rustfs(store)

    async def _sync_calendar(self, session: AsyncSession) -> None:
        if not self.settings.data_go_kr_service_key:
            return
        start = to_seoul(now_utc()).date()
        existing = await session.get(RailServiceDay, start)
        if existing and now_utc() - aware(existing.verified_at) < timedelta(hours=24):
            return
        result = await HolidayService(self.settings).get_holidays(start, start + timedelta(days=31))
        if result.status != "success" or result.source != "kasi_holiday_info":
            return  # 확인 실패를 평일로 저장하지 않는다. 기존 정상 달력은 보존한다.
        holidays = {item.local_date for item in result.items if item.is_holiday}
        for offset in range(32):
            day = start + timedelta(days=offset)
            code = "9" if day.weekday() == 6 or day in holidays else "7" if day.weekday() == 5 else "8"
            stored = await session.get(RailServiceDay, day)
            if stored is None:
                session.add(RailServiceDay(service_date=day, day_code=code, verified_at=now_utc()))
            else:
                stored.day_code, stored.verified_at = code, now_utc()
