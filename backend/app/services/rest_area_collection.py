"""고속도로 휴게소 기준정보와 휴게소 주유소 현재 유가 수집 (ADR-013).

- 기준정보: data.go.kr 표준데이터 `tn_pubr_public_rest_area_api`(`krex.restarea.list_all`,
  data.go.kr 키). 원천에 안정 식별자가 없어 `name::route_name::direction`(strip→lower)을
  자연키로 쓴다 — kor-travel-map이 같은 원천에서 쓰던 키와 같아야 이관 뒤 Feature가 이어진다.
- 유가: 한국도로공사 EX `curStateStation`(`krex.restarea.fuel_prices`, EX 키). 휴게소 코드
  (`service_area_code`)별 현재값 1행만 유지한다. 원천에 관측 시각이 없어 수집 시각을 쓴다.
- 먹거리: 한국도로공사 EX 0615 휴게소코드정보(`krex.restarea.service_area_codes`)와 0502 푸드메뉴
  (`krex.restarea.food_menus`). 두 원천을 한 수집·한 transaction으로 받아 같은 시각으로 남긴다 — 코드와
  메뉴가 서로 다른 세대가 되지 않게 한다. 휴게소 기준정보(data.go.kr)와의 대응은 소비자(Map)가 맞춘다.

두 수집 모두 성공한 수집 시각을 `forest_collection_states.last_success_at`과 각 행의
`last_seen_at`에 같은 값으로 남긴다. service export는 이 값으로 "마지막 수집이 본 집합"을 고른다.

세 수집 모두 저장한 배치의 필드 채움률을 :data:`REST_AREA_COMPLETENESS`의 선언 필드로 재서 실행 행에 남긴다
(`services/field_completeness.py`). 2026-12-02 data.go.kr 필드 이름 변경으로 기준정보 215행의 노선·방향·주유/LPG/전기충전
여부가 6주 동안 null이었는데 수집은 매번 성공이었다 — 같은 일이 생기면 첫 실행에서 degraded로 보인다.
"""

from __future__ import annotations

from app.services.fuel_statistics import STATISTICS_PRICE_LIMIT, cleanup_fuel_statistics, try_publish_fuel_statistics

import asyncio
from datetime import timedelta
import json
import logging
import re
from collections.abc import Awaitable, Callable
from typing import Any

from kortravelcommon.snapshot_shrink import check_snapshot_shrink
from krex import KrexClient, RestArea, RestAreaCode as KrexRestAreaCode, RestAreaFoodMenu as KrexRestAreaFoodMenu
from krex import RestAreaFuelPrice as KrexRestAreaFuelPrice
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.time_utils import now_utc, serialize_utc
from app.models import (
    CollectionRun,
    RawApiResponse,
    RestAreaCode,
    RestAreaFoodMenu,
    RestAreaFuelPrice,
    RestAreaReference,
)
from app.schemas import RestAreaHours
from app.services.field_completeness import CompletenessSpec, acknowledged_fields, record_field_completeness
from app.services.schema_drift import provider_secrets, run_error_message
from app.services.forest_collection import (
    _collect_krex_pages,
    _plain_json,
    get_or_create_state,
)

logger = logging.getLogger(__name__)

# python-krex-api c5b3160 tests/data/schema-drift/rest_area_std.json에서 확인한 두 필드.
# 기준정보 원본은 그대로 저장한다. 요일 정보가 없어 매일 또는 24시간 영업으로 확장하지 않는다.
REST_AREA_HOUR_KEYS = ("operOpenHhmm", "operCloseHhmm")


def rest_area_hours(raw: object) -> RestAreaHours:
    """기존 저장본에서도 시각만 투영한다. 임의 원문이나 다른 시설의 자료는 공개하지 않는다."""
    def clock(key: str) -> str | None:
        value = raw.get(key) if isinstance(raw, dict) else None
        if isinstance(value, str) and re.fullmatch(r"(?:[01]?[0-9]|2[0-3]):?[0-5][0-9]|24:?00", value.strip()):
            return value.strip()
        return None

    return RestAreaHours(open=clock(REST_AREA_HOUR_KEYS[0]), close=clock(REST_AREA_HOUR_KEYS[1]))


REST_AREA_SOURCE = "krex_rest_area"
REST_AREA_FUEL_SOURCE = "krex_rest_area_fuel"
REST_AREA_TRIGGER = "dagster_rest_area_reference"
REST_AREA_FUEL_TRIGGER = "dagster_rest_area_fuel"
REST_AREA_FOOD_SOURCE = "krex_rest_area_food"
REST_AREA_FOOD_TRIGGER = "dagster_rest_area_food"
#: 0502는 서버가 한 페이지를 99행으로 자른다(2026-11-27 실측 7,291행 = 74페이지).
FOOD_MENU_PAGE_SIZE = 99
#: 0502 페이지 상한(약 29,700행). 공용 KREX 상한(100페이지 = 9,900행)은 지금 행 수의 1.36배뿐이라 따로 둔다.
FOOD_MENU_MAX_PAGES = 300
#: 엄격 파서(krex)가 버린 행 비율의 상한. 넘으면 계약이 바뀐 것으로 보고 수집을 실패시킨다. 그 아래면 행만 빼고
#: 건수를 경고로 남긴다 — 모르는 값 한 행이 매일 수집 전체를 막지 않게 한다.
FOOD_MAX_INVALID_RATIO = 0.01
#: 직전 성공 집합 대비 허용 감소율을 넘으면 실패(상류가 일부만 준 날 Map이 메뉴를 대량 삭제로 읽지 않게).
FOOD_MAX_DROP_RATIO = {"codes": 0.1, "menus": 0.2}
#: 직전 집합이 이보다 작으면 비율 하한을 보지 않는다(운영은 코드 약 585·메뉴 약 7,300행).
FOOD_KEEP_RATIO_BASELINE = 50
#: 축소 가드가 **처음 거부한 실행**에서 이만큼 지나면 비율 하한을 보지 않는다 — 원천이 정당하게 크게 줄었을 때 매일
#: 실패로 굳지 않고 다음날 수집이 새 집합을 받는다. export stale(3일)보다 먼저 풀린다. 기준은 마지막 성공이 아니라 첫
#: 거부다: 무관한 며칠 장애 뒤 처음 온 축소 배치가 한 번도 거부되지 않고 받아지지 않게(2026-12-03 리뷰).
FOOD_KEEP_RATIO_MAX_AGE = timedelta(hours=36)
#: 휴게소 기준정보 현재 집합(마지막 성공 수집이 본 행) 대비 허용 감소율을 넘으면 실패한다. 지도·목록은 마지막 성공 세대만
#: 보이므로(place_map_reads.current_rest_area_conditions), 일부만 받은 성공 실행 하나가 곧바로 지도 집합을 줄인다.
#: 운영은 215곳. 비율 하한은 먹거리와 같은 기준선·해제 시각을 쓴다.
REFERENCE_MAX_DROP_RATIO = 0.1
#: 휴게소 자연키(`이름::노선::방향`)를 이루는 필드. 직전 집합에서 채워져 있던(≥50%) 필드가 이번 배치에서 무너지면(≤1%)
#: 자연키가 통째로 바뀐다 — 2026-12 필드 이름 변경 사고에서 215곳이 `이름::::`로 다시 생겼다. 시간으로 풀지 않고
#: `collection_field_completeness_acknowledged_csv`에 `krex_rest_area:<필드>`로 확인해야 받는다.
REFERENCE_IDENTITY_FIELDS = ("route_name", "direction")
REFERENCE_IDENTITY_FILLED = 0.5
REFERENCE_IDENTITY_COLLAPSED = 0.01
_FACILITY_CLASSES = {"0": "rest_area", "1": "gas_station"}
_DIRECTIONS = {"0": "up", "1": "down"}
_SEASONS = {"4": "all_year", "S": "summer", "W": "winter"}


#: 행 `raw_item_json` 안에서 표에 없는 코드를 남기는 키(`{필드: 원천 코드}`).
UNMAPPED_CODES_KEY = "_unmapped_codes"


def _code_label(labels: dict[str, str], code: Any, field: str, unmapped: dict[str, str]) -> str | None:
    """SDK 코드값을 저장 라벨로 옮긴다. 값이 없으면 None이다.

    표에 없는 코드는 컬럼을 None으로 두되 조용히 버리지 않는다 — `unmapped[field]`에 원천 코드를 남겨 행의
    `raw_item_json[UNMAPPED_CODES_KEY]`에 싣고, 수집 결과의 `unmapped_code_count`로 센다(수집은 계속한다).
    krex `Direction`은 다른 엔드포인트와 공유해 0615에 오지 않는 방위(E·W·S·N)도 가진다. 그런 값이나 SDK에 새로
    늘어난 코드가 흔적 없이 NULL이 되면 방향·분류가 빠진 행이 오류 없이 쌓인다(2026-12 휴게소 필드 개명 사고와 같은 부류).
    컬럼에 원천 코드를 그대로 넣지 않는 것은 컬럼 어휘(`up`·`down` 등)를 소비자가 그대로 읽기 때문이다.
    """
    if code is None:
        return None
    value = str(getattr(code, "value", code))
    if value not in labels:
        unmapped[field] = value
        return None
    return labels[value]


def _flag_unmapped(raw: Any, unmapped: dict[str, str]) -> Any:
    if not unmapped:
        return raw
    return {**(raw or {}), UNMAPPED_CODES_KEY: dict(unmapped)}


def rest_area_identity(name: str | None, route_name: str | None, direction: str | None) -> str:
    """휴게소 자연키. kor-travel-map `_rest_area_natural_key`와 같은 규칙이다."""
    return "::".join((value or "").strip().lower() for value in (name, route_name, direction))


#: 필드 채움률 게이트가 보는 "채워져 있어야 할" 필드(원천 → 표별 선언). 원천이 정당하게 늘 비워 두는 필드는 넣지 않는다 —
#: 100% null이면 이력 없이도 degraded이기 때문이다. 휴게소 유가 `lpg_price`는 LPG를 파는(`has_lpg`) 행만 분모로 잰다
#: (2026-12-02 운영 68% 채움, null은 정확히 `has_lpg=false`인 행). 운영 채움률: 유가 `route_code`·`service_area_code2` 100%,
#: 먹거리 코드 `service_area_code` 99.7%.
REST_AREA_COMPLETENESS: dict[str, tuple[CompletenessSpec, ...]] = {
    REST_AREA_SOURCE: (CompletenessSpec(RestAreaReference, REST_AREA_SOURCE, (
        "route_name", "direction", "latitude", "longitude", "has_gas_station", "has_lpg_station", "has_ev_charger",
        "phone_number", "data_reference_date")),),
    REST_AREA_FUEL_SOURCE: (CompletenessSpec(RestAreaFuelPrice, REST_AREA_FUEL_SOURCE, (
        "service_area_name", "service_area_code2", "route_code", "route_name", "direction", "oil_company", "has_lpg",
        "address", "phone_number", "gasoline_price", "diesel_price"), conditional=(("lpg_price", "has_lpg"),)),),
    REST_AREA_FOOD_SOURCE: (
        CompletenessSpec(RestAreaCode, REST_AREA_FOOD_SOURCE, (
            "facility_class", "direction", "route_code", "route_name", "service_area_code", "address", "phone_number"),
            label="codes"),
        CompletenessSpec(RestAreaFoodMenu, REST_AREA_FOOD_SOURCE, (
            "price", "is_best", "is_premium", "is_recommended", "season", "app_listed", "menu_updated_on"),
            label="menus"),
    ),
}


class EmptyRestAreaCollectionError(RuntimeError):
    """휴게소 기준정보·휴게소 유가 수집이 저장할 행을 0건 받았다.

    두 원천은 전국 집합이라 0건은 "휴게소가 없다"가 아니라 상류 장애·계약 변화다. 성공으로 남기면
    3일 창이 지난 뒤 export가 빈 200을 내고 소비자(Map)가 전량 삭제로 읽는다. 실패로 남겨 export가
    503이 되게 한다(ADR-013).
    """


class ShrunkRestAreaFoodCollectionError(EmptyRestAreaCollectionError):
    """휴게소 먹거리 집합이 직전 성공보다 크게 줄었다(상류 일부 응답 의심). 직전 집합을 유지한다."""


class ShrunkRestAreaReferenceCollectionError(EmptyRestAreaCollectionError):
    """휴게소 기준정보 집합이 직전 성공보다 크게 줄었다(상류 일부 응답 의심). 직전 집합(지도·export)을 유지한다."""


class CollapsedRestAreaIdentityError(EmptyRestAreaCollectionError):
    """휴게소 자연키 필드(노선·방향)가 이번 배치에서 무너졌다. 받으면 모든 휴게소가 새 자연키로 다시 생긴다."""


class InvalidRestAreaFoodRowsError(RuntimeError):
    """0502/0615 응답에서 파싱하지 못한 행이 상한을 넘었다(계약 변화 의심)."""


async def _collect_food_pages(
    fetch: Callable[[int], Awaitable[Any]], endpoint: str, *, max_pages: int,
) -> tuple[tuple[Any, ...], int]:
    """전 페이지를 읽어 (파싱된 행, 버린 행 수)를 돌려준다. 원문 행 합계는 `count`와 같아야 한다.

    공용 `_collect_krex_pages`는 파싱된 행 수를 `count`와 맞춰 한 행만 못 읽어도 실패한다. 여기서는 원문 행
    수(`raw.list`)로 완결을 확인하고, 버린 행은 :data:`FOOD_MAX_INVALID_RATIO` 안에서만 받아들인다.
    """
    items: list[Any] = []
    received = 0
    expected: int | None = None
    for page_no in range(1, max_pages + 1):
        page = await fetch(page_no)
        raw = getattr(page, "raw", None)
        raw_rows = raw.get("list") if isinstance(raw, dict) else None
        page_received = len(raw_rows) if isinstance(raw_rows, list) else len(page.items)
        if page.total_count is not None:
            if expected is None:
                expected = page.total_count
            elif page.total_count != expected:
                raise RuntimeError(f"{endpoint} changed total_count while paging")
        items.extend(page.items)
        received += page_received
        if expected is not None and received > expected:
            raise RuntimeError(f"{endpoint} returned more rows than total_count")
        if expected is not None and received >= expected:
            break
        if page_received == 0:
            if expected is None:
                break
            raise RuntimeError(f"{endpoint} pagination ended early: expected {expected}, received {received}")
        if expected is None and page_received < (page.num_of_rows or FOOD_MENU_PAGE_SIZE):
            break
    else:
        raise RuntimeError(f"{endpoint} exceeded the {max_pages}-page safety limit")
    invalid = received - len(items)
    if invalid > max(received, 1) * FOOD_MAX_INVALID_RATIO:
        raise InvalidRestAreaFoodRowsError(f"{endpoint}: {invalid}/{received} rows failed to parse")
    if invalid:
        logger.warning("rest_area_food_invalid_rows endpoint=%s invalid=%d received=%d", endpoint, invalid, received)
    return tuple(items), invalid


class RestAreaCollectionService:
    def __init__(self, settings: Settings, *, client_factory: Callable[..., KrexClient] = KrexClient) -> None:
        self.settings = settings
        self._client_factory = client_factory

    async def collect_references(self, session: AsyncSession, *, trigger: str = REST_AREA_TRIGGER) -> dict[str, Any]:
        if not self.settings.rest_area_collection_enabled:
            return {"status": "skipped", "reason": "rest area collection is disabled"}
        if not self.settings.data_go_kr_service_key:
            return {"status": "skipped", "reason": "DATA_GO_KR_SERVICE_KEY is required"}

        async def fetch(client: KrexClient) -> tuple[RestArea, ...]:
            return await _collect_krex_pages(
                lambda page_no: client.restarea.list_all(num_of_rows=1000, page_no=page_no),
                "python-krex-api:restarea.list_all",
            )

        return await self._run(session, trigger, REST_AREA_SOURCE, "python-krex-api:restarea.list_all",
                               fetch, self._store_references)

    async def collect_fuel_prices(self, session: AsyncSession, *, trigger: str = REST_AREA_FUEL_TRIGGER) -> dict[str, Any]:
        if not self.settings.rest_area_collection_enabled:
            return {"status": "skipped", "reason": "rest area collection is disabled"}
        if not self.settings.kex_ex_api_key:
            return {"status": "skipped", "reason": "KEX_EX_API_KEY is required"}

        async def fetch(client: KrexClient) -> tuple[KrexRestAreaFuelPrice, ...]:
            return await _collect_krex_pages(
                lambda page_no: client.restarea.fuel_prices(num_of_rows=1000, page_no=page_no),
                "python-krex-api:restarea.fuel_prices",
            )

        return await self._run(session, trigger, REST_AREA_FUEL_SOURCE, "python-krex-api:restarea.fuel_prices",
                               fetch, self._store_fuel_prices)

    async def collect_food(self, session: AsyncSession, *, trigger: str = REST_AREA_FOOD_TRIGGER) -> dict[str, Any]:
        """0615 휴게소 코드(1회 호출)와 0502 푸드메뉴(전 페이지)를 함께 받는다."""
        if not self.settings.rest_area_collection_enabled:
            return {"status": "skipped", "reason": "rest area collection is disabled"}
        if not self.settings.kex_ex_api_key:
            return {"status": "skipped", "reason": "KEX_EX_API_KEY is required"}

        async def fetch(client: KrexClient) -> tuple[Any, ...]:
            # 0615는 페이지 인자를 무시하고 전체를 한 번에 준다. `count`가 없는 응답은 완결을 알 수 없어 실패다(의도).
            codes, invalid_codes = await _collect_food_pages(
                lambda page_no: client.restarea.service_area_codes(),
                "python-krex-api:restarea.service_area_codes", max_pages=1,
            )
            menus, invalid_menus = await _collect_food_pages(
                lambda page_no: client.restarea.food_menus(num_of_rows=FOOD_MENU_PAGE_SIZE, page_no=page_no),
                "python-krex-api:restarea.food_menus", max_pages=FOOD_MENU_MAX_PAGES,
            )
            self._food_invalid_rows = invalid_codes + invalid_menus
            return (*codes, *menus)

        return await self._run(session, trigger, REST_AREA_FOOD_SOURCE,
                               "python-krex-api:restarea.service_area_codes+food_menus", fetch, self._store_food)

    async def _run(
        self,
        session: AsyncSession,
        trigger: str,
        source: str,
        endpoint: str,
        fetch: Callable[[KrexClient], Awaitable[tuple[Any, ...]]],
        store: Callable[[AsyncSession, tuple[Any, ...], Any], Awaitable[int | tuple[int, dict[str, Any]]]],
    ) -> dict[str, Any]:
        self._trigger = trigger  # 축소 가드의 "첫 거부" 시각을 같은 trigger의 실패 실행에서 찾는다.
        run = CollectionRun(started_at=now_utc(), status="running", trigger=trigger)
        session.add(run)
        state = await get_or_create_state(session, source)
        state.last_started_at = run.started_at
        state.updated_at = now_utc()
        await session.commit()
        run_id = run.id
        raw_committed = False
        try:
            client = self._client_factory(
                ex_api_key=self.settings.kex_ex_api_key,
                go_api_key=self.settings.data_go_kr_service_key,
                timeout=self.settings.api_timeout_seconds,
            )
            try:
                items = await fetch(client)
            finally:
                await client.aclose()
            collected_at = now_utc()
            # 저장 함수는 저장 건수, 또는 (저장 건수, 결과에 더할 집계)를 돌려준다.
            outcome = await store(session, items, collected_at)
            stored, extra = outcome if isinstance(outcome, tuple) else (outcome, {})
            if stored == 0:
                raise EmptyRestAreaCollectionError(f"{source}: received {len(items)}, stored 0")
            # 차단 모드에서는 여기서 FieldCompletenessDegradedError로 저장을 되돌린다(아래 except가 실패로 남긴다).
            completeness = await record_field_completeness(
                session, run_id=run_id, source=source, specs=REST_AREA_COMPLETENESS[source],
                collected_at=collected_at, settings=self.settings,
            )
            summary = {"received": len(items), "stored": stored, **extra, **completeness.summary()}
            session.add(RawApiResponse(
                collection_run_id=run_id, source=source, endpoint=endpoint, request_params_json=None,
                status_code=200, body_text=json.dumps(summary, sort_keys=True), received_at=collected_at,
                parse_status="success", parse_error=None,
            ))
            state = await get_or_create_state(session, source)
            state.last_success_at = collected_at
            state.last_error = None
            state.next_due_at = None
            state.updated_at = now_utc()
            # 원본 저장을 먼저 확정하고, 아직 running인 실행의 소유권 아래 통계를 게시한다.
            await session.commit()
            raw_committed = True
            if source == REST_AREA_FUEL_SOURCE:
                # 발행 실패는 원천 성공을 취소하지 않는다. 결과에만 남겨 op metadata로 보이게 한다.
                summary["fuel_statistics_published"] = await try_publish_fuel_statistics(session, source, collected_at)
                await session.commit()
                summary.update((await cleanup_fuel_statistics(session, source)).metadata())
            stored_run = await session.get(CollectionRun, run_id)
            stored_run.status = "success"
            stored_run.finished_at = now_utc()
            await session.commit()
            return {"status": "success", "run_id": run_id, **summary}
        except (Exception, asyncio.CancelledError) as exc:
            await session.rollback()
            # provider 예외 문자열에는 요청 URL·인증정보가 들어갈 수 있으므로 유형만 보존한다. 원천 형식 변경
            # (`*SchemaDriftError`)만 사라진 필드를 알 수 있게 메시지까지 남긴다(키 이름뿐, 값 없음).
            message = run_error_message(exc, secrets=provider_secrets(self.settings))
            stored_run = await session.get(CollectionRun, run_id)
            if stored_run is not None:
                stored_run.status = "partial_success" if raw_committed else "failed"
                stored_run.finished_at = now_utc()
                stored_run.error_message = message
            if not raw_committed:
                state = await get_or_create_state(session, source)
                state.last_error = message
                state.updated_at = now_utc()
            # 파생 통계/정리 취소가 이미 확정된 원천 성공을 실패로 바꿔 export를 막지 않는다.
            # 실행은 부분 성공으로 기록하고 원래 예외/취소는 Dagster로 전달한다.
            await session.commit()
            raise

    async def _store_references(self, session: AsyncSession, items: tuple[RestArea, ...], collected_at: Any) -> int:
        batch: dict[str, Any] = {}
        for item in items:
            if not (item.name or "").strip():
                continue
            batch.setdefault(rest_area_identity(item.name, item.route_name, item.direction), item)
        await self._refuse_degraded_reference_set(session, list(batch.values()))
        stored = 0
        for identity, item in batch.items():
            values = {
                "name": item.name.strip(),
                "route_name": item.route_name,
                "direction": item.direction,
                "latitude": item.lat,
                "longitude": item.lon,
                "has_gas_station": item.has_gas_station,
                "has_lpg_station": item.has_lpg_station,
                "has_ev_charger": item.has_ev_charger,
                "phone_number": item.phone_number,
                "data_reference_date": item.reference_date.isoformat() if item.reference_date else None,
                "last_seen_at": collected_at,
                "raw_item_json": _plain_json(dict(item.raw)),
            }
            row = await session.scalar(select(RestAreaReference).where(
                RestAreaReference.source == REST_AREA_SOURCE, RestAreaReference.identity_key == identity,
            ))
            if row is None:
                session.add(RestAreaReference(
                    source=REST_AREA_SOURCE, identity_key=identity, first_seen_at=collected_at, **values,
                ))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            stored += 1
        await session.flush()
        return stored

    async def _store_fuel_prices(
        self, session: AsyncSession, items: tuple[KrexRestAreaFuelPrice, ...], collected_at: Any,
    ) -> int:
        stored = 0
        seen: set[str] = set()
        rejected = 0

        def price(code: str, product: str, value: Any) -> int | None:
            # 저장 경계 검사(공급자 파싱은 krex 몫, ADR-004): 정수가 아니거나 1억 이상(통계 NUMERIC(10,2) 밖)·-2^31 미만(INTEGER 밖)인 값만
            # 미제공(null)으로 둔다. 그런 값이 한 건이라도 오면 예전에는 수집 또는 통계 공개 transaction 전체가 실패했다. 0·음수는
            # 예전처럼 그대로 저장한다(공급자가 "판매 안 함"을 0으로 줄 수 있고 export 계약을 바꾸지 않는다; 통계는 0 이하를 뺀다).
            # 원문은 raw_item_json에 남는다.
            nonlocal rejected
            if value is None:
                return None
            if isinstance(value, bool) or not isinstance(value, int) or not -(2**31) <= value < STATISTICS_PRICE_LIMIT:
                rejected += 1
                if rejected == 1:
                    logger.warning("rest_area_fuel_price_out_of_range station_key=%s product=%s", code, product)
                return None
            return value
        for item in items:
            code = (item.service_area_code or "").strip()
            if not code or code in seen:
                continue
            seen.add(code)
            values = {
                "service_area_code2": item.service_area_code2,
                "service_area_name": item.service_area_name,
                "route_code": item.route_code,
                "route_name": item.route_name,
                "direction": item.direction,
                "oil_company": item.oil_company,
                "has_lpg": item.has_lpg,
                "phone_number": item.phone_number,
                "address": item.address,
                "gasoline_price": price(code, "B027", item.gasoline_price),
                "diesel_price": price(code, "D047", item.diesel_price),
                "lpg_price": price(code, "K015", item.lpg_price),
                "last_seen_at": collected_at,
                "raw_item_json": _plain_json(dict(item.raw)),
            }
            row = await session.scalar(select(RestAreaFuelPrice).where(
                RestAreaFuelPrice.source == REST_AREA_FUEL_SOURCE, RestAreaFuelPrice.service_area_code == code,
            ))
            if row is None:
                session.add(RestAreaFuelPrice(
                    source=REST_AREA_FUEL_SOURCE, service_area_code=code, first_seen_at=collected_at, **values,
                ))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            stored += 1
        if rejected:
            logger.warning("rest_area_fuel_prices_out_of_range count=%d limit=%d", rejected, STATISTICS_PRICE_LIMIT)
        await session.flush()
        return stored

    async def _store_food(self, session: AsyncSession, items: tuple[Any, ...],
                          collected_at: Any) -> int | tuple[int, dict[str, Any]]:
        """코드와 메뉴를 upsert한다. 어느 한쪽이 0건이면 0을 돌려 수집을 실패로 남긴다(전국 집합).

        저장하면 `(저장 건수, {"unmapped_code_count": n})` — 표에 없는 분류·방향·계절 코드 수(행
        `raw_item_json._unmapped_codes`). 0이 아니면 매핑 표를 늘려야 한다.
        """
        codes = [item for item in items if isinstance(item, KrexRestAreaCode)]
        menus = [item for item in items if isinstance(item, KrexRestAreaFoodMenu)]
        if not codes or not menus:
            return 0
        await self._refuse_shrunk_food_set(session, len({item.std_rest_code for item in codes}),
                                           len({(item.std_rest_code, item.seq) for item in menus}))
        code_values: dict[str, dict[str, Any]] = {}
        unmapped_count = 0
        for item in codes:
            code = item.std_rest_code.strip()
            if not code or code in code_values:
                continue
            unmapped: dict[str, str] = {}
            code_values[code] = {
                "name": item.name.strip()[:160],
                "facility_class": _code_label(_FACILITY_CLASSES, item.facility_class, "facility_class", unmapped),
                "direction": _code_label(_DIRECTIONS, item.direction, "direction", unmapped),
                "route_code": item.route_code,
                "route_name": item.route_name,
                "service_area_code": item.service_area_code,
                "address": item.address,
                "phone_number": item.phone_number,
                "last_seen_at": collected_at,
                "raw_item_json": _flag_unmapped(_plain_json(dict(item.raw)), unmapped),
            }
            unmapped_count += len(unmapped)
        menu_values: dict[tuple[str, str], dict[str, Any]] = {}
        for item in menus:
            key = (item.std_rest_code.strip(), item.seq.strip())
            if not key[0] or not key[1] or key in menu_values:
                continue
            unmapped = {}
            menu_values[key] = {
                "food_name": item.food_name.strip()[:200],
                "price": item.price if item.price is not None and 0 <= item.price < 2**31 else None,
                "is_best": item.is_best,
                "is_premium": item.is_premium,
                "is_recommended": item.is_recommended,
                "season": _code_label(_SEASONS, item.season, "season", unmapped),
                "app_listed": item.app_listed,
                "menu_updated_on": item.menu_updated_on,
                "last_seen_at": collected_at,
                "raw_item_json": _flag_unmapped(_plain_json(dict(item.raw)), unmapped),
            }
            unmapped_count += len(unmapped)
            # 0615에는 노선명이 비어 오는 행이 있다. 같은 휴게소 메뉴의 노선명으로 채우고, 0615에 없는 휴게소
            # 코드(2026-11-27 함양 2곳)는 메뉴 행에서 코드 행을 만든다(분류·방향은 모른다).
            values = code_values.get(key[0])
            if values is None:
                code_values[key[0]] = {
                    "name": (item.rest_area_name or key[0]).strip()[:160], "facility_class": None, "direction": None,
                    "route_code": item.route_code, "route_name": item.route_name, "service_area_code": None,
                    "address": item.address, "phone_number": None, "last_seen_at": collected_at, "raw_item_json": None,
                }
            elif values["route_name"] is None and item.route_name and (
                    values["route_code"] is None or values["route_code"] == item.route_code):
                values["route_name"] = item.route_name
        existing_codes = {row.std_rest_code: row for row in (await session.scalars(
            select(RestAreaCode).where(RestAreaCode.source == REST_AREA_FOOD_SOURCE))).all()}
        for code, values in code_values.items():
            row = existing_codes.get(code)
            if row is None:
                session.add(RestAreaCode(source=REST_AREA_FOOD_SOURCE, std_rest_code=code,
                                         first_seen_at=collected_at, **values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
        existing_menus = {(row.std_rest_code, row.seq): row for row in (await session.scalars(
            select(RestAreaFoodMenu).where(RestAreaFoodMenu.source == REST_AREA_FOOD_SOURCE))).all()}
        for (code, seq), values in menu_values.items():
            row = existing_menus.get((code, seq))
            if row is None:
                session.add(RestAreaFoodMenu(source=REST_AREA_FOOD_SOURCE, std_rest_code=code, seq=seq,
                                             first_seen_at=collected_at, **values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
        await session.flush()
        if unmapped_count:
            logger.warning("rest_area_food_unmapped_codes count=%d (raw_item_json.%s)", unmapped_count, UNMAPPED_CODES_KEY)
        logger.info("rest_area_food_stored codes=%d menus=%d invalid_rows=%d", len(code_values), len(menu_values),
                    getattr(self, "_food_invalid_rows", 0))
        return len(code_values) + len(menu_values), {"unmapped_code_count": unmapped_count}

    async def _first_refusal_released(self, session: AsyncSession, error: type[Exception], since: Any, source: str) -> bool:
        """마지막 성공 뒤 같은 trigger에서 이 축소 오류로 처음 거부한 실행이 `FOOD_KEEP_RATIO_MAX_AGE`보다 오래됐는가."""
        first = await session.scalar(select(func.min(CollectionRun.started_at)).where(
            CollectionRun.trigger == getattr(self, "_trigger", None), CollectionRun.status == "failed",
            CollectionRun.error_message.like(f"{error.__name__}%"), CollectionRun.started_at > since))
        if first is None or now_utc() - serialize_utc(first) < FOOD_KEEP_RATIO_MAX_AGE:
            return False
        logger.warning("%s_shrink_guard_released first_refusal_at=%s last_success_at=%s", source, first, since)
        return True

    async def _refuse_degraded_reference_set(self, session: AsyncSession, items: list[RestArea]) -> None:
        """현재 집합보다 크게 줄었거나 자연키 필드가 무너진 배치를 저장 전에 거부한다(지도·export는 직전 집합 유지).

        빈 배치는 여기서 판정하지 않는다 — 저장 0건으로 `EmptyRestAreaCollectionError`가 된다.
        """
        if not items:
            return
        state = await get_or_create_state(session, REST_AREA_SOURCE)
        if state.last_success_at is None:
            return
        seen_from = state.last_success_at
        current_set = (RestAreaReference.source == REST_AREA_SOURCE, RestAreaReference.last_seen_at >= seen_from)
        previous = await session.scalar(select(func.count()).select_from(RestAreaReference).where(*current_set)) or 0
        if previous < FOOD_KEEP_RATIO_BASELINE:
            return
        acknowledged = acknowledged_fields(self.settings, REST_AREA_SOURCE)
        for field in REFERENCE_IDENTITY_FIELDS:
            if field in acknowledged:
                continue
            column = getattr(RestAreaReference, field)
            filled = await session.scalar(select(func.count()).select_from(RestAreaReference).where(
                *current_set, column.is_not(None), func.trim(column) != "")) or 0
            now_filled = sum(1 for item in items if (getattr(item, field) or "").strip())
            if filled / previous >= REFERENCE_IDENTITY_FILLED and now_filled / len(items) <= REFERENCE_IDENTITY_COLLAPSED:
                message = (f"{REST_AREA_SOURCE}: {field} filled {now_filled}/{len(items)} (previous {filled}/{previous}); "
                           f"fix the source, or acknowledge once with {REST_AREA_SOURCE}:{field}")
                logger.warning("rest_area_reference_identity_collapsed %s", message)
                raise CollapsedRestAreaIdentityError(message)
        if not check_snapshot_shrink(
            previous, len(items), min_previous=FOOD_KEEP_RATIO_BASELINE, max_drop_ratio=REFERENCE_MAX_DROP_RATIO,
        ).below_floor:
            return
        if await self._first_refusal_released(session, ShrunkRestAreaReferenceCollectionError, seen_from, "rest_area_reference"):
            return
        message = f"{REST_AREA_SOURCE}: {len(items)} < {1 - REFERENCE_MAX_DROP_RATIO:.0%} of previous {previous}"
        logger.warning("rest_area_reference_shrink_refused %s", message)
        raise ShrunkRestAreaReferenceCollectionError(message)

    async def _refuse_shrunk_food_set(self, session: AsyncSession, codes: int, menus: int) -> None:
        """직전 성공 집합(마지막 성공이 본 행)보다 크게 줄면 실패한다 — export가 축소 집합을 200으로 내지 않게."""
        state = await get_or_create_state(session, REST_AREA_FOOD_SOURCE)
        if state.last_success_at is None:
            return
        seen_from = state.last_success_at
        previous = {
            "codes": await session.scalar(select(func.count()).select_from(RestAreaCode).where(
                RestAreaCode.source == REST_AREA_FOOD_SOURCE, RestAreaCode.last_seen_at >= seen_from)) or 0,
            "menus": await session.scalar(select(func.count()).select_from(RestAreaFoodMenu).where(
                RestAreaFoodMenu.source == REST_AREA_FOOD_SOURCE, RestAreaFoodMenu.last_seen_at >= seen_from)) or 0,
        }
        current = {"codes": codes, "menus": menus}
        shrunk = [
            f"{kind} {current[kind]} < {1 - drop:.0%} of previous {previous[kind]}"
            for kind, drop in FOOD_MAX_DROP_RATIO.items()
            if check_snapshot_shrink(
                previous[kind], current[kind], min_previous=FOOD_KEEP_RATIO_BASELINE, max_drop_ratio=drop,
            ).below_floor
        ]
        if not shrunk or await self._first_refusal_released(session, ShrunkRestAreaFoodCollectionError, seen_from, "rest_area_food"):
            return
        message = f"{REST_AREA_FOOD_SOURCE}: {'; '.join(shrunk)}"
        logger.warning("rest_area_food_shrink_refused %s", message)
        raise ShrunkRestAreaFoodCollectionError(message)
