"""내부 서비스용 일괄 export `/v1/service/exports/*` (ADR-013).

kor-travel-map이 OpiNet·KREX·공항 데이터를 provider에 직접 묻지 않고 forest가 저장한 값을
읽어 가는 경로다. 공개 지도 API와 달리 원본 provider 행(`raw`)을 함께 주므로 토큰과 **접속한
쪽의 주소**(loopback 기본)로 닫는다. 토큰이 없거나 짧거나 다르거나, 허용 대역 밖에서 접속하면 경로
자체를 숨긴다(404) — 관리자 좌표 보정 경로와 같은 관례다. `Host` 헤더는 호출자가 마음대로 정하는
값이라 판정에 쓰지 않는다(backend는 host network라 `request.client`가 실제 peer 주소다).

모든 dataset은 같은 원칙을 따른다: 200이면 그 응답의 집합은 "마지막 성공 수집의 현재 집합"이라는
뜻이고, 소비자는 거기 없는 행을 사라진 것으로 다뤄도 된다. 그 전제가 서지 않으면 503이다.

- 참조 데이터(주유소·휴게소·휴게소 유가)는 **마지막 성공 수집 시각**으로만 판정한다. 성공이 stale
  기준(`REFERENCE_STALE_AFTER`) 안이면 그 뒤의 시도가 실패했어도 마지막 성공 수집의 집합을 200으로
  낸다(실패한 시도는 저장 transaction을 되돌려 그 집합을 바꾸지 않는다). 그 사실은
  `collection.last_attempt_failed`로 알린다. 성공이 없거나 기준을 넘었으면 503이다.
- 돌발 활성 집합은 "지금"의 집합이라 마지막 수집이 실패했거나 30분을 넘으면 503이다.

200 본문의 `collection.failed`·`stale`은 언제나 false다. 한 응답 안의 상태 행과 데이터 행은
REPEATABLE READ 한 snapshot에서 읽는다.

응답 본문(DTO 구성·JSON 직렬화·gzip)은 마지막 SQL 뒤 읽기 transaction을 닫고(연결을 pool로 반납) 전용
worker thread에서 만든다 — 단일 uvicorn event loop를 막지 않고, snapshot을 송신 끝까지 쥐지 않는다
(감사 T1-03·T1-04·RT-08). 본문 바이트는 FastAPI 기본 직렬화(pydantic `dump_json`)와 같다.
"""

from __future__ import annotations

import asyncio
import gzip
import ipaddress
import json
import logging
import re
import unicodedata
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from functools import cache, partial, wraps
from typing import Any

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from kortravelcommon.auth import constant_time_equal, peer_in_networks
from kortravelcommon.pg_errors import pg_error_info
from krairport import list_airports
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import Text, cast, false, func, or_, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.problems import FAST_SOURCE_RETRY_AFTER_SECONDS, ProblemCode, source_retry_after_seconds, unavailable
from app.core.time_utils import now_utc, serialize_utc
from app import ev_stations
from app.models import (
    MobilityRecord,
    Airport,
    FuelLatestPrice,
    FuelStation,
    HighwayIncident,
    HighwayIncidentSnapshot,
    ParkingLot,
    RestAreaCode,
    RestAreaFoodMenu,
    RestAreaFuelPrice,
    RestAreaMenuPick,
    RestAreaReference,
    ForestCollectionState,
)
from app.schemas import (
    AirportExportResponse,
    EvExportCollection,
    EvStationExportPage,
    ExportEvStation,
    ExportAirport,
    ExportCollectionState,
    ExportFuelPrice,
    ExportFuelStation,
    ExportHighwayIncident,
    ExportMenuRecommendation,
    ExportRestArea,
    ExportRestAreaFood,
    ExportRestAreaFoodMenu,
    ExportRestAreaFuelPrice,
    FuelStationExportPage,
    HighwayIncidentActiveSet,
    RestAreaExportPage,
    RestAreaFoodExportPage,
    RestAreaFuelPriceExportPage,
)
from app.services.current_projection import fuel_rows, projected_rows
from app.services.export_addresses import build_admin_addresses, fetch_admin_address_rows
from app.services.export_airport_detail import build_airport_detail_router
from app.mobility import mobility_router
from app.public_parking_routes import build_public_parking_export_router
from app.services.export_current import build_current_export_router
from app.services.export_references import build_reference_export_router
from app.services.export_price_distribution import build_price_distribution_router
from app.services.export_price_history import build_price_history_router
from app.services.export_rail_timetable import build_rail_timetable_router
from app.services.parking_history_cache import accepts_gzip
from app.services.highway_incidents import current_incidents
from app.services.rest_area_collection import REST_AREA_FOOD_SOURCE, REST_AREA_FUEL_SOURCE, REST_AREA_SOURCE, rest_area_hours
from app.services.rest_area_menu_store import (
    MenuCandidate, opposite_codes, recommendation_names, valid_web_name, web_name_key,
)
from app.services.forest_collection import (
    FUEL_FETCH_TIMEOUT_SECONDS,
    FUEL_STALE_AFTER,
    INCIDENT_SOURCE,
    OPINET_SOURCE,
)

SERVICE_TOKEN_HEADER = "x-kor-travel-forest-service-token"
MIN_SERVICE_TOKEN_LENGTH = 32
#: 참조 데이터는 마지막 성공 수집보다 이만큼 이전까지 본 행을 현재 집합으로 본다. 한 번의 부분
#: 수집(일부 지역 실패)으로 행이 사라졌다고 판단하지 않기 위한 여유다.
CURRENT_SET_WINDOW = timedelta(days=3)
#: 돌발 활성 집합은 5분 수집이 이보다 오래 성공하지 못하면 내주지 않는다(소비자가 해소로 오판).
INCIDENT_ACTIVE_SET_MAX_AGE = timedelta(minutes=30)
#: 참조 데이터 stale 기준 — 마지막 **성공** 수집에서 이만큼 지나면 503(그 사이의 실패한 시도는 503 사유가
#: 아니다). 정기 주기(유가 8시간·휴게소 1일·휴게소 유가 4시간)의 약 3배. 오피넷은 공개 API의 유가
#: 신선도(`FUEL_STALE_AFTER`, 24시간)에 유가 수집 한 번의 상한(`FUEL_FETCH_TIMEOUT_SECONDS`, 3.5시간)을 더한다.
#: 유예는 첫 성공의 **완료** 시각부터 재는데 다음 정기 시도는 시작 기준 8시간 tick이라, 세 번째 시도가 첫 성공보다
#: 오래 걸리면 그 차이만큼 503이 났다(남은 틈 (1) — docs/architecture/service-exports.md §4, ADR-013 결정 3,
#: 감사 G1-F4(a), 2026-11-24). 공개 화면의 유가
#: 신선도 표시는 그대로 24시간이고, Map Valkey max_age(48시간)보다 작게 둔다.
REFERENCE_STALE_AFTER = {
    OPINET_SOURCE: FUEL_STALE_AFTER + timedelta(seconds=FUEL_FETCH_TIMEOUT_SECONDS),
    REST_AREA_SOURCE: timedelta(days=3),
    REST_AREA_FUEL_SOURCE: timedelta(hours=12),
    # 휴게소 먹거리는 하루 한 번 수집한다(정기 주기의 3배).
    REST_AREA_FOOD_SOURCE: timedelta(days=3),
}
#: stale 503의 `Retry-After` 힌트 계산에 쓰는 수집 한 번의 예상 수행 시간. 진행 중인 수집은 시작 + 이 시간,
#: 아니면 다음 예정 + 이 시간 뒤에 새 성공을 기대한다(ADR-013 개정 2026-11-24). 유가는 odroid 성공 run
#: 5,946~6,371초를 덮는 2시간이다.
EXPECTED_RUN_DURATION = {
    OPINET_SOURCE: timedelta(hours=2),
    REST_AREA_SOURCE: timedelta(minutes=10),
    REST_AREA_FUEL_SOURCE: timedelta(minutes=10),
    REST_AREA_FOOD_SOURCE: timedelta(minutes=10),
}
MAX_PAGE_SIZE = 1000
#: keyset cursor는 int4 PK다. 범위 밖 값은 bind 단계에서 DataError(일반 500)가 되므로 422로 막는다(감사 T1-09).
MAX_CURSOR = 2**31 - 1
#: snapshot **문장 하나**의 서버 상한. 페이지 SQL은 PK·보조 인덱스 조회라 평소 수십 ms다. 한 요청은 문장이 최대
#: 4개라 이 값만으로는 요청 전체가 Map read timeout(30초) 안에 끝난다고 보장하지 못한다 — 요청 전체는
#: `REQUEST_DEADLINE_SECONDS`가 묶는다(감사 RT-04, T1 timeout 예산). 넘으면 57014 → 503(`Retry-After` 60).
SNAPSHOT_STATEMENT_TIMEOUT = "20s"
#: AccessExclusive를 기다리는 DDL(migration) 뒤에 줄 서서 막히지 않게 한다. 넘으면 55P03 → 503(`Retry-After` 10).
SNAPSHOT_LOCK_TIMEOUT = "3s"
#: T1 요청 전체(DB 단계 + 본문 구성 대기·구성) 상한(초). Map read timeout 30초 안에 응답(또는 503)이 닿게 5초를
#: 남긴다. 넘으면 503(`Retry-After` 60). 이미 시작한 본문 구성 thread는 끊지 못해, 그 경우 구성이 끝난 뒤 503이 된다
#: (500행 페이지 구성은 로컬 수십~수백 ms다).
REQUEST_DEADLINE_SECONDS = 25
#: 본문 구성 slot(`RENDER_CONCURRENCY`) 대기 상한(초). 넘으면 503(`Retry-After` 10).
RENDER_QUEUE_TIMEOUT_SECONDS = 5
#: T1 snapshot 경합·상한 초과 503의 `Retry-After`(초). export 실패 계약(ADR-013 개정 2026-11-24)의 `EXPORT_BUSY`·
#: `EXPORT_PREPARE_TIMEOUT`과 같은 값이다.
BUSY_RETRY_AFTER_SECONDS = 10
TIMEOUT_RETRY_AFTER_SECONDS = 60
LOCK_NOT_AVAILABLE = "55P03"
QUERY_CANCELED = "57014"
#: 본문 구성(DTO·JSON·gzip)을 동시에 돌리는 worker thread 수 상한(감사 T1-03). 공개 유가 지도
#: `fuel_map_limiter`와 같은 2다 — 단일 프로세스의 GIL·CPU를 export가 독점하지 않게 한다.
RENDER_CONCURRENCY = 2
#: 이보다 작은 본문은 압축하지 않는다(T4 가격 이력 `_response`와 같은 기준, 감사 T1-06).
GZIP_MIN_BYTES = 512
#: 한 번의 `dump_json`으로 직렬화하는 item 수. 이 단위로 GIL을 놓아 event loop가 끼어들 틈을 둔다(로컬 500행
#: 주유소 페이지에서 묶음당 약 5ms 이하, 전체 직렬화 시간은 한 번에 할 때와 비슷했다).
DUMP_GROUP = 25

logger = logging.getLogger(__name__)


def _raw_text(column: Any) -> Any:
    """원본 행(JSONB)을 문자열로 받아 worker thread에서 `json.loads`한다(감사 T1-03).

    asyncpg는 JSONB를 fetch 중(event loop)에 `json.loads`로 푼다(합성 500행에서 약 16ms). jsonb의
    text 출력은 asyncpg가 받는 문자열과 같은 정규형이라 풀린 값도 같다(기본 deserializer = `json.loads`).
    """
    return cast(column, Text).label(column.key)


_FUEL_STATION_COLUMNS = (
    FuelStation.id, FuelStation.source_station_id, FuelStation.source, FuelStation.name, FuelStation.brand_code,
    FuelStation.brand_name, FuelStation.phone, FuelStation.address, FuelStation.longitude, FuelStation.latitude,
    FuelStation.is_self, FuelStation.is_24h, FuelStation.has_carwash, FuelStation.has_maintenance,
    FuelStation.has_cvs, FuelStation.first_seen_at, FuelStation.last_seen_at,
    _raw_text(FuelStation.raw_item_json),
)
_FUEL_PRICE_COLUMNS = (
    FuelLatestPrice.fuel_station_id, FuelLatestPrice.product_code, FuelLatestPrice.price,
    FuelLatestPrice.provider_updated_at, FuelLatestPrice.observed_at, FuelLatestPrice.collected_at,
)
_REST_AREA_COLUMNS = (
    RestAreaReference.id, RestAreaReference.identity_key, RestAreaReference.source, RestAreaReference.name,
    RestAreaReference.route_name, RestAreaReference.direction, RestAreaReference.longitude,
    RestAreaReference.latitude, RestAreaReference.has_gas_station, RestAreaReference.has_lpg_station,
    RestAreaReference.has_ev_charger, RestAreaReference.phone_number, RestAreaReference.data_reference_date,
    RestAreaReference.first_seen_at, RestAreaReference.last_seen_at,
    _raw_text(RestAreaReference.raw_item_json),
)
_REST_AREA_FUEL_COLUMNS = (
    RestAreaFuelPrice.id, RestAreaFuelPrice.service_area_code, RestAreaFuelPrice.source,
    RestAreaFuelPrice.service_area_code2, RestAreaFuelPrice.service_area_name, RestAreaFuelPrice.route_code,
    RestAreaFuelPrice.route_name, RestAreaFuelPrice.direction, RestAreaFuelPrice.oil_company,
    RestAreaFuelPrice.has_lpg, RestAreaFuelPrice.phone_number, RestAreaFuelPrice.address,
    RestAreaFuelPrice.gasoline_price, RestAreaFuelPrice.diesel_price, RestAreaFuelPrice.lpg_price,
    RestAreaFuelPrice.last_seen_at, _raw_text(RestAreaFuelPrice.raw_item_json),
)
_REST_AREA_CODE_COLUMNS = (
    RestAreaCode.id, RestAreaCode.std_rest_code, RestAreaCode.source, RestAreaCode.name,
    RestAreaCode.facility_class, RestAreaCode.direction, RestAreaCode.route_code, RestAreaCode.route_name,
    RestAreaCode.service_area_code, RestAreaCode.address, RestAreaCode.phone_number, RestAreaCode.first_seen_at,
    RestAreaCode.last_seen_at,
)
_REST_AREA_MENU_COLUMNS = (
    RestAreaFoodMenu.std_rest_code, RestAreaFoodMenu.seq, RestAreaFoodMenu.food_name, RestAreaFoodMenu.price,
    RestAreaFoodMenu.is_best, RestAreaFoodMenu.is_premium, RestAreaFoodMenu.is_recommended, RestAreaFoodMenu.season,
    RestAreaFoodMenu.app_listed, RestAreaFoodMenu.menu_updated_on,
)
#: 활성 집합 열. `collected_at`은 사건 행의 마지막 확인 시각이다(`incident_column`, ADR-020).
_INCIDENT_COLUMN_NAMES = (
    "identity_key", "source", "occurred_date", "occurred_time", "incident_type", "incident_type_code", "direction",
    "message", "point_name", "route_no", "route_name", "process_status", "process_status_code", "latitude",
    "longitude", "congestion_length", "series_no", "observed_at", "collected_at",
    _raw_text(HighwayIncidentSnapshot.raw_item_json),
)


def build_service_export_router(
    settings: Settings, get_db: Callable[..., AsyncIterator[AsyncSession]],
) -> APIRouter:
    def require_service_token(request: Request) -> None:
        require_service_access(request, settings)

    router = APIRouter(prefix="/service/exports", dependencies=[Depends(require_service_token)],
                       tags=["service-exports"])
    router.include_router(mobility_router(get_db, export=True))
    router.include_router(build_public_parking_export_router(get_db))
    # app마다 하나. 기동 전(event loop 밖)에 만들어도 anyio가 첫 사용 때 backend에 묶는다(`fuel_map_limiter`와 같다).
    render_limiter = CapacityLimiter(RENDER_CONCURRENCY)

    @router.get("/ev-stations", response_model=EvStationExportPage)
    @_bounded
    async def export_ev_stations(
        request: Request,
        cursor: str | None = Query(default=None, max_length=75),
        limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """충전소 전량 게시본. 세대가 바뀌면 이전 커서로 이어 읽을 수 없다."""
        start = 0
        if cursor is not None:
            match = re.fullmatch(r"([0-9a-f]{64})[.]([1-9][0-9]{0,9})", cursor)
            if match is None:
                raise HTTPException(422, "이전 응답의 next_cursor를 그대로 보내세요.")
            start = _decode_cursor(match[2])
        await _begin_snapshot(session)
        head = await ev_stations.current(session)
        if cursor is not None and match[1] != head.generation:
            raise HTTPException(409, "충전소 자료가 갱신되었습니다. 첫 페이지부터 다시 조회하세요.")
        # 증분으로 0번 행 시각이 변경돼도 전량 원장의 유효 기간은 연장하지 않는다.
        payload = await session.scalar(select(MobilityRecord.payload).where(
            ev_stations.EV, MobilityRecord.ordinal == 0,
        ))
        if not isinstance(payload, dict):
            raise ev_stations.inconsistent()
        full_at = await ev_stations.full_time(session, payload, head.collected_at)
        if full_at is None or head.collected_at > now_utc():
            raise ev_stations.inconsistent()
        expected = payload.get("full_count")
        if expected is not None and (type(expected) is not int or expected < 1):
            raise ev_stations.inconsistent()
        # 참조 집합과 같이 정기 주기 3회(월 최대 31일)를 넘긴 원장으로 교체하지 않는다.
        if now_utc() - full_at > timedelta(days=31 * 3):
            raise unavailable(ProblemCode.EXPORT_SOURCE_NOT_CURRENT, "충전소 전량 자료가 오래되었습니다.")
        rows = await ev_stations.station_rows(session, select(
            MobilityRecord.ordinal, MobilityRecord.match_key, _raw_text(MobilityRecord.payload),
        ).where(ev_stations.EV, MobilityRecord.ordinal >= start).order_by(
            MobilityRecord.ordinal,
        ).limit(limit + 1), head)
        await ev_stations.require_unique(session, [r.match_key for r in rows[:limit]])
        await _end_snapshot(session)
        if expected is not None and start < expected and len(rows) != min(expected - start, limit + 1):
            raise ev_stations.inconsistent()
        if not rows:
            raise HTTPException(422, "충전소 페이지 범위를 벗어났습니다.")
        if any(row.ordinal != start + i for i, row in enumerate(rows)):
            raise ev_stations.inconsistent()
        return await _render(request, session, render_limiter, partial(
            _ev_station_page, head, full_at, rows[:limit], len(rows) > limit,
        ))

    @router.get("/fuel-stations", response_model=FuelStationExportPage)
    @_bounded
    async def export_fuel_stations(
        request: Request,
        cursor: str | None = Query(default=None, max_length=20),
        limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """오피넷 주유소와 유종별 최신 가격. 안정 ID(uni_id)가 없는 행은 내보내지 않는다."""
        await _begin_snapshot(session)
        state = await _state(session, OPINET_SOURCE)
        collection = _require_current(_reference_collection(OPINET_SOURCE, state), state)
        after = _decode_cursor(cursor)
        query = (
            select(*_FUEL_STATION_COLUMNS)
            .where(FuelStation.source == OPINET_SOURCE, FuelStation.source_station_id.is_not(None),
                   FuelStation.id > after)
            .order_by(FuelStation.id).limit(limit + 1)
        )
        query = _current_set(query, FuelStation.last_seen_at, state)
        stations = await fuel_rows(session, query)
        page, has_more = stations[:limit], len(stations) > limit
        prices: Sequence[Any] = ()
        if page:
            prices = (await session.execute(select(*_FUEL_PRICE_COLUMNS).where(
                FuelLatestPrice.fuel_station_id.in_([row.id for row in page]),
            ).order_by(FuelLatestPrice.fuel_station_id, FuelLatestPrice.product_code))).all()
        addresses = await fetch_admin_address_rows(session, "fuel_station", page)
        await _end_snapshot(session)
        return await _render(request, session, render_limiter, partial(
            _fuel_station_page, collection, page, has_more, prices, addresses,
        ))

    @router.get("/rest-areas", response_model=RestAreaExportPage)
    @_bounded
    async def export_rest_areas(
        request: Request,
        cursor: str | None = Query(default=None, max_length=20),
        limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """고속도로 휴게소 기준정보(data.go.kr 표준데이터)."""
        await _begin_snapshot(session)
        state = await _state(session, REST_AREA_SOURCE)
        collection = _require_current(_reference_collection(REST_AREA_SOURCE, state), state)
        query = (
            select(*_REST_AREA_COLUMNS)
            .where(RestAreaReference.source == REST_AREA_SOURCE, RestAreaReference.id > _decode_cursor(cursor))
            .order_by(RestAreaReference.id).limit(limit + 1)
        )
        rows = await projected_rows(
            session, _current_set(query, RestAreaReference.last_seen_at, state), RestAreaReference,
            "rest_areas", ("name", "route_name", "direction", "has_gas_station", "has_lpg_station", "has_ev_charger"),
        )
        page, has_more = rows[:limit], len(rows) > limit
        addresses = await fetch_admin_address_rows(session, "rest_area", page)
        await _end_snapshot(session)
        return await _render(request, session, render_limiter, partial(
            _rest_area_page, collection, page, has_more, addresses,
        ))

    @router.get("/rest-area-fuel-prices", response_model=RestAreaFuelPriceExportPage)
    @_bounded
    async def export_rest_area_fuel_prices(
        request: Request,
        cursor: str | None = Query(default=None, max_length=20),
        limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """휴게소 주유소 현재 유가(한국도로공사 EX). `observed_at`은 forest 수집 시각이다."""
        await _begin_snapshot(session)
        state = await _state(session, REST_AREA_FUEL_SOURCE)
        collection = _require_current(_reference_collection(REST_AREA_FUEL_SOURCE, state), state)
        query = (
            select(*_REST_AREA_FUEL_COLUMNS)
            .where(RestAreaFuelPrice.source == REST_AREA_FUEL_SOURCE, RestAreaFuelPrice.id > _decode_cursor(cursor))
            .order_by(RestAreaFuelPrice.id).limit(limit + 1)
        )
        rows = await projected_rows(
            session, _current_set(query, RestAreaFuelPrice.last_seen_at, state), RestAreaFuelPrice,
            "rest_area_fuel_prices", ("service_area_name", "route_name", "direction", "oil_company", "has_lpg", "gasoline_price", "diesel_price", "lpg_price"),
        )
        page, has_more = rows[:limit], len(rows) > limit
        await _end_snapshot(session)
        return await _render(request, session, render_limiter, partial(
            _rest_area_fuel_page, collection, page, has_more,
        ))

    @router.get("/rest-area-food", response_model=RestAreaFoodExportPage)
    @_bounded
    async def export_rest_area_food(
        request: Request,
        cursor: str | None = Query(default=None, max_length=20),
        limit: int = Query(default=200, ge=1, le=MAX_PAGE_SIZE),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """휴게소·주유소 표준 코드(KREX 0615)와 휴게소별 메뉴(KREX 0502).

        한 수집이 두 원천을 한 transaction으로 바꾸므로 현재 집합은 마지막 성공 수집이 본 행 **그대로**다
        (다른 참조 데이터의 3일 여유를 두지 않는다 — 원천에서 빠진 메뉴가 며칠씩 남지 않게).
        """
        await _begin_snapshot(session)
        state = await _state(session, REST_AREA_FOOD_SOURCE)
        collection = _require_current(_reference_collection(REST_AREA_FOOD_SOURCE, state), state)
        seen_from = collection.last_success_at  # _require_current를 지났으면 None이 아니다
        query = (
            select(*_REST_AREA_CODE_COLUMNS, RestAreaMenuPick.menus.label("picks"))
            .outerjoin(RestAreaMenuPick, (RestAreaMenuPick.std_rest_code == RestAreaCode.std_rest_code)
                       & RestAreaMenuPick.completed_month.is_not(None))
            .where(RestAreaCode.source == REST_AREA_FOOD_SOURCE, RestAreaCode.id > _decode_cursor(cursor),
                   RestAreaCode.last_seen_at >= seen_from)
            .order_by(RestAreaCode.id).limit(limit + 1)
        )
        rows = await projected_rows(session, query, RestAreaCode, "rest_area_food",
                                    ("name", "facility_class", "direction", "route_name"))
        page, has_more = rows[:limit], len(rows) > limit
        menus: Sequence[Any] = ()
        opposite: dict[str, str] = {}
        if page:
            codes = {row.std_rest_code for row in page}
            # 반대편 지점이 다른 페이지에 있어도 같은 스냅샷에서 검증한다.
            web_codes = {
                row.std_rest_code for row in page if isinstance(row.picks, list)
                and any(isinstance(pick, dict) and pick.get("matched") is False for pick in row.picks)
            }
            if web_codes:
                locations = await session.execute(
                    select(RestAreaCode.std_rest_code, RestAreaCode.name, RestAreaCode.route_name, RestAreaCode.direction)
                    .where(RestAreaCode.source == REST_AREA_FOOD_SOURCE, RestAreaCode.last_seen_at >= seen_from,
                           or_(RestAreaCode.facility_class.is_(None), RestAreaCode.facility_class == "rest_area"))
                )
                opposite = opposite_codes(MenuCandidate(*location, ()) for location in locations)
                codes.update(opposite[code] for code in web_codes if code in opposite)
            menu_query = (
                select(*_REST_AREA_MENU_COLUMNS)
                .where(RestAreaFoodMenu.source == REST_AREA_FOOD_SOURCE,
                       RestAreaFoodMenu.std_rest_code.in_(codes),
                       RestAreaFoodMenu.last_seen_at >= seen_from)
                .order_by(RestAreaFoodMenu.std_rest_code, func.length(RestAreaFoodMenu.seq), RestAreaFoodMenu.seq)
            )
            menus = await projected_rows(
                session, menu_query, RestAreaFoodMenu, "rest_area_menus",
                ("food_name", "price", "is_best", "is_premium", "is_recommended", "season", "app_listed"),
            )
        await _end_snapshot(session)
        return await _render(request, session, render_limiter, partial(
            _rest_area_food_page, collection, page, has_more, menus, opposite,
        ))

    @router.get("/highway-incidents/active", response_model=HighwayIncidentActiveSet)
    @_bounded
    async def export_active_highway_incidents(
        request: Request, session: AsyncSession = Depends(get_db),
    ) -> Response:
        """마지막 성공 돌발 수집의 활성 사건 전체(페이지 없음).

        수집이 실패했거나 30분 넘게 성공하지 못했으면 503이다 — 오래된 집합을 주면 소비자가
        사라진 사건을 해소로 오판한다. 전국 활성 돌발 0건은 상류 이상으로 보고 수집이 성공으로 받지 않으므로
        빈 목록 대신 503이 된다(INCIDENT-EMPTY-SET-20261124).
        """
        await _begin_snapshot(session)
        state = await _state(session, INCIDENT_SOURCE)
        if state is None or state.last_success_at is None:
            raise unavailable(ProblemCode.EXPORT_NO_HISTORY, "고속도로 돌발 수집이 최근에 성공하지 않았습니다.",
                              retry_after=FAST_SOURCE_RETRY_AFTER_SECONDS)
        if (state.last_error is not None
                or now_utc() - serialize_utc(state.last_success_at) > INCIDENT_ACTIVE_SET_MAX_AGE):
            raise unavailable(ProblemCode.EXPORT_INCIDENTS_NOT_CURRENT, "고속도로 돌발 수집이 최근에 성공하지 않았습니다.")
        collected_at = serialize_utc(state.last_success_at)
        # 마지막 성공 수집이 다시 본 사건(사건 행 `last_seen_at`)마다 최신 상태 행 하나(ADR-020).
        query = (
            current_incidents(_INCIDENT_COLUMN_NAMES, since=collected_at)
            .where(HighwayIncident.source == INCIDENT_SOURCE)
            .order_by(HighwayIncidentSnapshot.id)
        )
        rows = await projected_rows(session, query, HighwayIncidentSnapshot, "highway_incidents",
                                    ("incident_type", "direction", "route_name", "process_status"))
        # `state`는 ORM 객체라 snapshot을 닫으면(rollback) 만료된다 — 응답에 쓸 값은 그 전에 꺼낸다.
        collection = _collection(INCIDENT_SOURCE, state, False)
        await _end_snapshot(session)
        if not rows:
            # 수집이 0건을 성공으로 받지 않지만(INCIDENT-EMPTY-SET-20261124), 배포 직전의 옛 "0건 성공" 상태나 다른 경로가
            # 행 없이 성공 시각만 올린 경우에도 빈 집합을 전량 해소로 내보내지 않는다.
            raise unavailable(ProblemCode.EXPORT_EMPTY_SET, "고속도로 돌발 활성 집합이 비었습니다(상류 이상으로 보고 내지 않습니다).")
        return await _render(request, session, render_limiter, partial(_incident_set, collection, collected_at, rows))

    @router.get("/airports", response_model=AirportExportResponse)
    @_bounded
    async def export_airports(request: Request, session: AsyncSession = Depends(get_db)) -> Response:
        """운영 중인 국내 공항 전체(krairport 번들 메타데이터, 주차 수집 여부와 무관)."""
        await _begin_snapshot(session)
        with_parking = set((await session.scalars(
            select(Airport.code).join(ParkingLot, ParkingLot.airport_id == Airport.id).distinct()
        )).all())
        await _end_snapshot(session)
        return await _render(request, session, render_limiter, partial(_airport_page, with_parking))

    router.include_router(build_current_export_router(settings, get_db))
    router.include_router(build_reference_export_router(settings, get_db))
    router.include_router(build_price_history_router(settings, get_db))
    router.include_router(build_price_distribution_router(get_db))
    router.include_router(build_airport_detail_router(get_db))
    router.include_router(build_rail_timetable_router(get_db))
    return router


def require_service_access(request: Request, settings: Settings) -> None:
    """내부 export와 같은 토큰·실제 peer 경계를 MCP에도 적용한다."""
    configured = settings.forest_service_export_token or ""
    provided = request.headers.get(SERVICE_TOKEN_HEADER, "")
    if len(configured) < MIN_SERVICE_TOKEN_LENGTH or not constant_time_equal(
        provided.encode(), configured.encode(),
    ) or not _client_allowed(request, settings):
        raise HTTPException(status_code=404, detail="Not Found")


def _client_allowed(request: Request, settings: Settings) -> bool:
    """접속한 peer 주소가 허용 대역 안인가. IPv4-mapped IPv6는 IPv4로 본다."""
    if request.client is None:
        return False
    try:
        address = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return peer_in_networks(address, settings.service_export_allowed_client_networks)


def _busy() -> HTTPException:
    """snapshot 잠금 대기(55P03)·본문 구성 slot 대기 초과. 수 초 안에 풀린다(`EXPORT_BUSY`)."""
    return unavailable(ProblemCode.EXPORT_BUSY, "내보내기가 잠시 혼잡합니다. 잠시 후 다시 요청하세요.",
                       retry_after=BUSY_RETRY_AFTER_SECONDS)


def _timed_out() -> HTTPException:
    """snapshot 문장 상한(57014)·요청 전체 상한 초과(`EXPORT_PREPARE_TIMEOUT`)."""
    return unavailable(ProblemCode.EXPORT_PREPARE_TIMEOUT,
                       "내보내기 응답 준비 시간이 초과되었습니다. 잠시 후 다시 요청하세요.",
                       retry_after=TIMEOUT_RETRY_AFTER_SECONDS)


def _bounded(handler: Callable[..., Awaitable[Response]]) -> Callable[..., Awaitable[Response]]:
    """T1 handler 전체에 `REQUEST_DEADLINE_SECONDS`를 두고, snapshot 상한 초과를 원인 불명 500 대신 503으로 낸다.

    - 요청 전체 상한 초과 → 503 `Retry-After` 60. 진행 중인 SQL은 취소되고 연결은 `get_db`가 닫는다.
    - 55P03(`lock_timeout`, 예: migration의 AccessExclusive 대기) → 503 `Retry-After` 10.
    - 57014(`statement_timeout`) → 503 `Retry-After` 60.
    그 밖의 오류(이 deadline이 아닌 `TimeoutError` 포함)는 예전 그대로 올린다.
    """
    @wraps(handler)
    async def bounded(*args: Any, **kwargs: Any) -> Response:
        deadline = asyncio.timeout(REQUEST_DEADLINE_SECONDS)
        try:
            async with deadline:
                return await handler(*args, **kwargs)
        except TimeoutError as exc:
            if not deadline.expired():
                raise
            raise _timed_out() from exc
        except DBAPIError as exc:
            info = pg_error_info(exc)
            if info is not None and info.sqlstate == LOCK_NOT_AVAILABLE:
                raise _busy() from exc
            if info is not None and info.sqlstate == QUERY_CANCELED:
                raise _timed_out() from exc
            raise
    return bounded


async def _end_snapshot(session: AsyncSession) -> None:
    """마지막 SQL 뒤 읽기 snapshot을 닫아 pool 연결을 돌려준다(감사 T1-04·RT-08, T4 `price_history`와 같다).

    읽기 전용이라 rollback이다. rollback은 세션의 ORM 객체(`state`)를 만료시키므로 이 뒤에는 ORM 속성을
    읽지 않는다 — 만료된 속성을 읽으면 async lazy load가 `MissingGreenlet`을 낸다. 데이터 행은 Core `Row`,
    상태는 미리 만든 `ExportCollectionState`·datetime으로 넘긴다.

    행은 이미 모두 읽었으므로 rollback이 연결 오류로 실패해도 페이지는 낸다. 그 연결은 pool로 돌리지 않고
    버린다(`invalidate`).
    """
    try:
        await session.rollback()
    except (DBAPIError, OSError) as exc:
        logger.warning("T1 export snapshot rollback failed; invalidating connection: %s", type(exc).__name__)
        await session.invalidate()


async def _begin_snapshot(session: AsyncSession) -> None:
    """상태 행과 데이터 행을 한 snapshot에서 읽도록 트랜잭션을 REPEATABLE READ READ ONLY로 연다.

    첫 문장 전에 불러야 한다. 연결이 pool로 돌아갈 때 SQLAlchemy가 격리 수준과 READ ONLY를 되돌리고,
    transaction 범위 설정(`set_config(..., true)` = `SET LOCAL`)은 transaction과 함께 사라진다(감사 RT-04).
    두 상한은 한 왕복으로 건다 — 이 SELECT가 RR snapshot을 잡지만 상태·데이터 행은 그 뒤 같은 snapshot에서 읽는다.
    """
    if session.bind.dialect.name == "postgresql":
        await session.connection(execution_options={
            "isolation_level": "REPEATABLE READ", "postgresql_readonly": True,
        })
        await session.execute(select(
            func.set_config("statement_timeout", SNAPSHOT_STATEMENT_TIMEOUT, True),
            func.set_config("lock_timeout", SNAPSHOT_LOCK_TIMEOUT, True),
        ))


def _require_current(
    collection: ExportCollectionState, state: ForestCollectionState | None,
) -> ExportCollectionState:
    """집합을 낼 수 없으면(이력 없음·`failed`·`stale`) 503 — 소비자가 빈·낡은 집합을 삭제로 읽지 않게.

    이력 없음은 `EXPORT_NO_HISTORY`, 그 밖은 `EXPORT_SOURCE_NOT_CURRENT`다. 후자의 `Retry-After`는 수집 상태로 계산한
    힌트다(진행 중인 수집의 예상 끝, 다음 예정 + 예상 수행 시간, 모르면 1800초 — `source_retry_after_seconds`).
    문구는 예전과 같다.
    """
    detail = f"{collection.source} 수집이 최근에 성공하지 않았습니다."
    if collection.last_success_at is None:
        raise unavailable(ProblemCode.EXPORT_NO_HISTORY, detail)
    if collection.failed or collection.stale:
        raise unavailable(ProblemCode.EXPORT_SOURCE_NOT_CURRENT, detail, retry_after=source_retry_after_seconds(
            state, EXPECTED_RUN_DURATION.get(collection.source, timedelta(minutes=10)), now=now_utc(),
        ))
    return collection


def _decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    if not cursor.isascii() or not cursor.isdecimal() or int(cursor) > MAX_CURSOR:
        raise HTTPException(status_code=422, detail="cursor는 이전 응답의 next_cursor를 그대로 보내야 합니다.")
    return int(cursor)


async def _state(session: AsyncSession, source: str) -> ForestCollectionState | None:
    return await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == source))


def _current_set(query: Any, last_seen_column: Any, state: ForestCollectionState | None) -> Any:
    """마지막 성공 수집 근처에 본 행만 현재 집합으로 낸다. 수집 이력이 없으면 빈 집합이다."""
    if state is None or state.last_success_at is None:
        return query.where(false())
    return query.where(last_seen_column >= serialize_utc(state.last_success_at) - CURRENT_SET_WINDOW)


def _collection(
    source: str, state: ForestCollectionState | None, stale: bool, *, failed: bool | None = None,
) -> ExportCollectionState:
    """`failed`는 "실패 때문에 집합을 낼 수 없다"(503 사유), `last_attempt_failed`는 마지막 시도의 사실이다.

    `failed`를 주지 않으면 마지막 시도의 실패가 곧 503 사유다(돌발 활성 집합).
    """
    last_attempt_failed = bool(state and state.last_error)
    return ExportCollectionState(
        source=source,
        last_success_at=serialize_utc(state.last_success_at) if state and state.last_success_at else None,
        failed=last_attempt_failed if failed is None else failed,
        stale=stale,
        last_attempt_failed=last_attempt_failed,
    )


def _reference_collection(source: str, state: ForestCollectionState | None) -> ExportCollectionState:
    """참조 데이터는 마지막 성공 수집의 나이로만 판정한다(ADR-013 결정 3).

    실패한 시도는 저장 transaction을 되돌리므로 마지막 성공 수집의 집합이 그대로 남는다. 성공이 stale 기준
    안이면 그 집합을 내고(`failed=false`, `last_attempt_failed=true`), 기준을 넘으면 `stale`로 503이다.
    """
    last_success: datetime | None = serialize_utc(state.last_success_at) if state and state.last_success_at else None
    stale = last_success is None or now_utc() - last_success > REFERENCE_STALE_AFTER[source]
    return _collection(source, state, stale, failed=False)


async def _render(
    request: Request, session: AsyncSession, limiter: CapacityLimiter, build: Callable[[], BaseModel],
) -> Response:
    """`build`(DTO 구성)·JSON 직렬화·gzip을 전용 limiter 아래 worker thread에서 한다(감사 T1-03·T1-06).

    호출 전에 `_end_snapshot`으로 연결을 반납해 둔다 — `build`는 세션을 쓰지 않는다. `response_model`은
    OpenAPI 문서에 그대로 남고, 본문은 FastAPI 기본 경로(`TypeAdapter.dump_json(by_alias=True)`)와 같은 바이트다.
    gzip은 요청이 받을 때만 level 1이다(Map httpx 기본 `Accept-Encoding: gzip, deflate`). slot 대기는
    `RENDER_QUEUE_TIMEOUT_SECONDS`까지이고, slot을 얻었을 때 소비자가 이미 끊었으면 구성하지 않는다.
    """
    if session.in_transaction():
        raise RuntimeError("T1 export 본문은 읽기 transaction을 닫은 뒤 구성한다")
    compress = accepts_gzip(request.headers.get("accept-encoding", ""))
    queue = asyncio.timeout(RENDER_QUEUE_TIMEOUT_SECONDS)
    try:
        async with queue:
            await limiter.acquire()
    except TimeoutError as exc:
        if not queue.expired():
            raise
        raise _busy() from exc
    try:
        if await request.is_disconnected():
            # 응답을 받을 쪽이 없다. slot과 CPU를 쓰지 않는다(nginx 관례의 499, 본문 없음).
            return Response(status_code=499)
        body, compressed = await to_thread.run_sync(_encode, build, compress)
    finally:
        limiter.release()
    headers = {"Vary": "Accept-Encoding"}
    if compressed:
        headers["Content-Encoding"] = "gzip"
    return Response(body, media_type="application/json", headers=headers)


def _encode(build: Callable[[], BaseModel], compress: bool) -> tuple[bytes, bool]:
    body = _dump(build())
    if compress and len(body) >= GZIP_MIN_BYTES:
        return gzip.compress(body, compresslevel=1, mtime=0), True
    return body, False


def _dump(page: BaseModel) -> bytes:
    """`TypeAdapter(type(page)).dump_json(page, by_alias=True)`와 같은 바이트를 item 묶음 단위로 만든다.

    pydantic-core는 `dump_json` 동안 GIL을 놓지 않는다. 500행(약 1.7MB)을 한 번에 직렬화하면 그동안 worker
    thread가 event loop를 멈추므로, 봉투(`items=[]`)와 item 묶음(`DUMP_GROUP`개)을 따로 직렬화해 한 번의 join으로
    잇는다. JSON 문자열 안의 `"`는 언제나 escape되므로 봉투에서 따옴표 그대로의 `"items":[]`는 key 하나뿐이다.
    그래도 정확히 한 번이 아니면 한 번에 직렬화한다.
    """
    adapter = _adapter(type(page))
    items = getattr(page, "items", None)
    if not items:
        return adapter.dump_json(page, by_alias=True)
    envelope = adapter.dump_json(page.model_copy(update={"items": []}), by_alias=True)
    head, marker, tail = envelope.partition(_ITEMS_MARKER)
    if not marker or _ITEMS_MARKER in tail:
        return adapter.dump_json(page, by_alias=True)
    group = _list_adapter(type(items[0]))
    parts = [head, b'"items":[']
    for start in range(0, len(items), DUMP_GROUP):
        if start:
            parts.append(b",")
        parts.append(group.dump_json(items[start:start + DUMP_GROUP], by_alias=True)[1:-1])
    parts += [b"]", tail]
    return b"".join(parts)


_ITEMS_MARKER = b'"items":[]'


@cache
def _adapter(model: type[BaseModel]) -> TypeAdapter[Any]:
    return TypeAdapter(model)


@cache
def _list_adapter(model: type[BaseModel]) -> TypeAdapter[Any]:
    return TypeAdapter(list[model])  # type: ignore[valid-type]


def _loads(value: str | None) -> Any:
    return None if value is None else json.loads(value)


# 아래 구성 함수는 worker thread에서 돈다. 인자는 닫힌 snapshot에서 꺼낸 Core `Row`·평범한 값뿐이다.

def _ev_station_page(head, full_at, rows, has_more) -> EvStationExportPage:
    items = []
    for row in rows:
        item = ev_stations.station(row.match_key, row.payload if isinstance(row.payload, dict) else _loads(row.payload))
        items.append(ExportEvStation(**item.model_dump(), natural_key=item.station_id))
    return EvStationExportPage(
        **head.model_dump(), generated_at=now_utc(), items=items, has_more=has_more,
        next_cursor=f"{head.generation}.{rows[-1].ordinal + 1}" if has_more else None,
        collection=EvExportCollection(last_success_at=head.collected_at, full_collected_at=full_at),
    )


def _fuel_station_page(
    collection: ExportCollectionState, page: Sequence[Any], has_more: bool, price_rows: Sequence[Any],
    address_rows: Sequence[tuple[int, Any, Any]],
) -> FuelStationExportPage:
    prices: dict[int, list[ExportFuelPrice]] = {}
    for row in price_rows:
        prices.setdefault(row.fuel_station_id, []).append(ExportFuelPrice(
            product_code=row.product_code,
            price=float(row.price) if row.price is not None else None,
            provider_updated_at=serialize_utc(row.provider_updated_at) if row.provider_updated_at else None,
            observed_at=serialize_utc(row.observed_at),
            collected_at=serialize_utc(row.collected_at),
        ))
    addresses = build_admin_addresses(address_rows)
    items = [ExportFuelStation(
        natural_key=row.source_station_id, source=row.source, name=row.name,
        brand_code=row.brand_code, brand_name=row.brand_name, phone=row.phone, address=row.address,
        longitude=row.longitude, latitude=row.latitude, is_self=row.is_self, is_24h=row.is_24h,
        has_carwash=row.has_carwash, has_maintenance=row.has_maintenance, has_cvs=row.has_cvs,
        first_seen_at=serialize_utc(row.first_seen_at), last_seen_at=serialize_utc(row.last_seen_at),
        prices=prices.get(row.id, []), admin=addresses.get(row.id), raw=_loads(row.raw_item_json),
    ) for row in page]
    return FuelStationExportPage(
        generated_at=now_utc(), collection=collection, items=items,
        next_cursor=str(page[-1].id) if has_more else None, has_more=has_more,
    )


def _rest_area_page(
    collection: ExportCollectionState, page: Sequence[Any], has_more: bool,
    address_rows: Sequence[tuple[int, Any, Any]],
) -> RestAreaExportPage:
    addresses = build_admin_addresses(address_rows)
    items = []
    for row in page:
        raw = _loads(row.raw_item_json)
        items.append(ExportRestArea(
            natural_key=row.identity_key, source=row.source, name=row.name, route_name=row.route_name,
            direction=row.direction, longitude=row.longitude, latitude=row.latitude,
            has_gas_station=row.has_gas_station, has_lpg_station=row.has_lpg_station,
            has_ev_charger=row.has_ev_charger, phone_number=row.phone_number,
            data_reference_date=row.data_reference_date, first_seen_at=serialize_utc(row.first_seen_at),
            last_seen_at=serialize_utc(row.last_seen_at), admin=addresses.get(row.id),
            raw=raw, opening_hours=rest_area_hours(raw),
        ))
    return RestAreaExportPage(
        generated_at=now_utc(), collection=collection, items=items,
        next_cursor=str(page[-1].id) if has_more else None, has_more=has_more,
    )


def _rest_area_fuel_page(
    collection: ExportCollectionState, page: Sequence[Any], has_more: bool,
) -> RestAreaFuelPriceExportPage:
    items = [ExportRestAreaFuelPrice(
        service_area_code=row.service_area_code, source=row.source,
        service_area_code2=row.service_area_code2, service_area_name=row.service_area_name,
        route_code=row.route_code, route_name=row.route_name, direction=row.direction,
        oil_company=row.oil_company, has_lpg=row.has_lpg, phone_number=row.phone_number,
        address=row.address, gasoline_price=row.gasoline_price, diesel_price=row.diesel_price,
        lpg_price=row.lpg_price, observed_at=serialize_utc(row.last_seen_at), raw=_loads(row.raw_item_json),
    ) for row in page]
    return RestAreaFuelPriceExportPage(
        generated_at=now_utc(), collection=collection, items=items,
        next_cursor=str(page[-1].id) if has_more else None, has_more=has_more,
    )


def _menu_recommendations(
    picks: object, current: Sequence[ExportRestAreaFoodMenu], opposite: Sequence[ExportRestAreaFoodMenu] = (),
) -> list[ExportMenuRecommendation]:
    """이전 문자열은 일치 항목으로 읽고, 판매 목록에서 사라진 추천을 미일치로 바꾸지 않는다."""
    if not isinstance(picks, list) or not current:
        return []
    available, guidance = recommendation_names((menu.name, menu.price) for menu in current)
    if not available:
        return []
    excluded = {web_name_key(menu.name) for menu in current}
    excluded.update(web_name_key(menu.name) for menu in opposite)
    result = []
    seen = set()
    for item in picks:
        if isinstance(item, str):
            name, matched = item, True
        elif isinstance(item, dict) and item.keys() == {"name", "matched"}:
            name, matched = item["name"], item["matched"]
        else:
            continue
        if not isinstance(name, str) or not 1 <= len(name) <= 200 or not name.isprintable() or name != name.strip():
            continue
        key = unicodedata.normalize("NFC", name)
        if key in guidance or key in seen or not isinstance(matched, bool) or matched != (key in available):
            continue
        if not matched and (web_name_key(name) in excluded or not valid_web_name(name)):
            continue
        result.append(ExportMenuRecommendation(name=available.get(key, name), matched=matched))
        seen.add(key)
        if len(result) == 3:
            break
    return result


def _rest_area_food_page(
    collection: ExportCollectionState, page: Sequence[Any], has_more: bool, menu_rows: Sequence[Any],
    opposite: dict[str, str],
) -> RestAreaFoodExportPage:
    menus: dict[str, list[ExportRestAreaFoodMenu]] = {}
    for row in menu_rows:
        menus.setdefault(row.std_rest_code, []).append(ExportRestAreaFoodMenu(
            seq=row.seq, name=row.food_name, price=row.price, is_best=row.is_best, is_premium=row.is_premium,
            is_recommended=row.is_recommended, season=row.season, app_listed=row.app_listed,
            menu_updated_on=row.menu_updated_on,
        ))
    items = []
    for row in page:
        current = menus.get(row.std_rest_code, [])
        recommendations = _menu_recommendations(
            row.picks if row.facility_class != "gas_station" else None, current,
            menus.get(opposite.get(row.std_rest_code, ""), []),
        )
        items.append(ExportRestAreaFood(
            std_rest_code=row.std_rest_code, source=row.source, name=row.name,
            facility_class=row.facility_class, direction=row.direction, route_code=row.route_code,
            route_name=row.route_name, service_area_code=row.service_area_code, address=row.address,
            phone_number=row.phone_number, first_seen_at=serialize_utc(row.first_seen_at),
            last_seen_at=serialize_utc(row.last_seen_at), menus=current,
            menu_recommendations=recommendations,
            recommended_menus=[item.name for item in recommendations if item.matched],
        ))
    return RestAreaFoodExportPage(
        generated_at=now_utc(), collection=collection, items=items,
        next_cursor=str(page[-1].id) if has_more else None, has_more=has_more,
    )


def _incident_set(
    collection: ExportCollectionState, collected_at: datetime, rows: Sequence[Any],
) -> HighwayIncidentActiveSet:
    items = [ExportHighwayIncident(
        identity_key=row.identity_key, source=row.source, occurred_date=row.occurred_date,
        occurred_time=row.occurred_time, incident_type=row.incident_type,
        incident_type_code=row.incident_type_code, direction=row.direction, message=row.message,
        point_name=row.point_name, route_no=row.route_no, route_name=row.route_name,
        process_status=row.process_status, process_status_code=row.process_status_code,
        latitude=row.latitude, longitude=row.longitude, congestion_length=row.congestion_length,
        series_no=row.series_no, observed_at=serialize_utc(row.observed_at),
        collected_at=serialize_utc(row.collected_at),
        raw=_incident_raw(_loads(row.raw_item_json)),
    ) for row in rows]
    return HighwayIncidentActiveSet(
        generated_at=now_utc(), collection=collection, collected_at=collected_at, items=items,
    )


def _incident_raw(value: Any) -> Any:
    return (value or {}).get("raw") if isinstance(value, dict) else None


def _airport_page(with_parking: set[str]) -> AirportExportResponse:
    # 정적 번들 공개 함수다 — 요청마다 httpx 클라이언트 2개를 만들던 `KrairportClient()`를 쓰지 않는다(감사 T1-08).
    items = [ExportAirport(
        code=airport.code, icao_code=airport.icao_code, name_korean=airport.name_korean,
        name_english=airport.name_english, municipality=airport.municipality,
        longitude=airport.coordinate.lon if airport.coordinate else None,
        latitude=airport.coordinate.lat if airport.coordinate else None,
        airport_type=getattr(airport.airport_type, "value", airport.airport_type),
        metadata_source=airport.source, has_parking_data=airport.code in with_parking,
    ) for airport in sorted(list_airports(active=True), key=lambda value: value.code)]
    return AirportExportResponse(generated_at=now_utc(), items=items)
