"""주유소 상세용 가격 등급·지역 비교·시군구 분포(T4, ADR-013). service export 토큰을 가진 소비자(Map, PinVi 직접 호출)가 쓴다.

공개 `GET /v1/forest/fuel/price-distribution?station_id=`와 **같은 계산**(`price_distribution`)을 오피넷 자연키
(`station_key` = uni_id, 가격 이력 export와 같은 키)로 부른다. 계산·등급 규칙·응답 모양을 다시 만들지 않는다 —
본문의 `distribution`은 공개 응답 schema(`FuelPriceDistributionResponse`) 그대로라 두 경로가 어긋날 수 없다.

유종은 하나만 고른다. 주유소가 파는 **모든 유종의 시군구 등급**은 어느 유종을 고르든 `station.product_grades[]`에
들어 있고, 시군구·시도·전국 비교(`station.comparisons[]`)와 시군구 분포(`sigungu.histogram`·`quantiles`)는 고른
유종 하나에 대해서만 준다. 생략하면 휘발유(B027), 휘발유를 팔지 않으면 화면 유종 순서(경유→고급휘발유→LPG→등유)로
처음 파는 유종이다. 계산 전에 그 주유소의 공개 세대 유종을 한 번 읽어 고르므로 계산은 한 번이다. 원천 조회·저장은 없다.

한 요청은 REPEATABLE READ 한 snapshot에서 읽는다(유종 선택과 계산이 같은 공개 세대를 본다). 문장 상한은
`DISTRIBUTION_STATEMENT_TIMEOUT_MS`이고 넘으면 503 `EXPORT_QUERY_TIMEOUT`이다(handler 전체 상한 25초보다 작다).
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Callable
from typing import Any, Literal, get_args

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.export_guard import ExportDeadlineRoute
from app.core.problems import ProblemCode, problem_body, unavailable
from app.core.time_utils import now_utc, serialize_utc
from app.models import FuelStation, FuelStatisticsPoint, FuelStatisticsState
from app.schemas import (
    ExportFuelStationSummary, FuelPriceDistributionExport, FuelPriceDistributionResponse, ServiceExportMeta,
)
from app.services.export_price_history import _response, history_statement_deadline, station_lookup_statement
from app.services.fuel_price_distribution import OPINET, price_distribution
from app.services.fuel_station_filters import FuelStationFilters
from app.services.fuel_statistics import _PRODUCT_ORDER
from app.services.forest_collection import FUEL_STALE_AFTER

logger = logging.getLogger(__name__)

#: 받을 수 있는 유종 코드. 화면 유종 순서(`_PRODUCT_ORDER`)와 같은 다섯 개이며 시험이 둘을 맞춘다. 그 밖(소문자·빈 값
#: 포함)은 422다 — 아무 문자열이나 받으면 공유 전국 가격 색인 cache(16칸 LRU)를 쓸모없는 키로 밀어낸다.
ExportProductCode = Literal["B027", "D047", "B034", "K015", "C004"]
EXPORT_PRODUCT_CODES: tuple[str, ...] = get_args(ExportProductCode)
#: `product_code`를 생략했을 때 먼저 고르는 유종(휘발유). 팔지 않으면 `_PRODUCT_ORDER` 순으로 처음 파는 유종이다.
DEFAULT_PRODUCT_CODE = "B027"
#: 이 경로 transaction의 문장별 서버 상한(밀리초). 전국 가격 색인 첫 적재(유종당 약 1.1만 행)를 덮고 handler 전체
#: 상한(25초) 안에 끝난다. 가격 이력(3초)과 따로 둔다.
DISTRIBUTION_STATEMENT_TIMEOUT_MS = 12_000
DISTRIBUTION_TIMEOUT_DETAIL = "가격 분포 조회가 제시간에 끝나지 않았습니다. 잠시 후 다시 조회하세요."
NO_GENERATION_DETAIL = "공개된 유가 통계 세대가 없습니다."

#: 404 problem의 가산 `code`. 인증·접속 주소가 맞지 않아 경로를 숨긴 404에는 code가 없다.
STATION_NOT_FOUND = "STATION_NOT_FOUND"
STATION_REGION_UNKNOWN = "STATION_REGION_UNKNOWN"
STATION_NOT_PRICED = "STATION_NOT_PRICED"
_NOT_FOUND_DETAILS = {
    STATION_NOT_FOUND: "주유소 자연키를 찾을 수 없습니다.",
    STATION_REGION_UNKNOWN: "지역(시도·시군구) 정보가 없는 주유소라 지역 가격 비교를 낼 수 없습니다.",
    STATION_NOT_PRICED: "현재 공개 유가 통계 세대에 이 주유소의 가격이 없습니다.",
}


class StationNotComparable(Exception):
    """이 주유소로는 비교를 낼 수 없다(404 + code)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _fallback_product(products: list[str]) -> str | None:
    """휘발유를 팔지 않는 주유소(LPG 충전소 등)가 파는 유종 중 화면 순서로 첫 유종."""
    if not products:
        return None
    return sorted(products, key=lambda code: (_PRODUCT_ORDER.get(code, len(_PRODUCT_ORDER)), code))[0]


async def _current_products(session: AsyncSession, station_id: int, generated_at: Any) -> list[str]:
    """공개 세대에서 이 주유소에 가격이 있는 유종. (source, station_key)로 기본키 skip scan(세대 × 유종 몇 번)을 하고
    세대는 Python에서 고른다(`price_distribution`과 같은 방식)."""
    p = FuelStatisticsPoint
    rows = (await session.execute(select(p.product_code, p.generated_at).where(
        p.source == OPINET, p.station_key == str(station_id), p.price > 0,
    ))).all()
    target = serialize_utc(generated_at)
    return sorted({row.product_code for row in rows if serialize_utc(row.generated_at) == target})


async def read_station_distribution(
    session: AsyncSession, station_key: str, product_code: str | None,
) -> FuelPriceDistributionExport:
    """자연키 → 주유소 1행(가격 이력 export와 같은 `station_lookup_statement`) → 유종 선택 → 공개 분포 계산 한 번."""
    if session.bind.dialect.name == "postgresql":
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        await session.execute(text(f"SET LOCAL statement_timeout = {int(DISTRIBUTION_STATEMENT_TIMEOUT_MS)}"))
    # 유니크 인덱스 1행 조회 하나로 비교에 쓸 지역과 시트 머리 요약(이름·상표·전산보고·품질인증)을 함께 읽는다.
    station = (await session.execute(station_lookup_statement(station_key).add_columns(
        FuelStation.sido_value, FuelStation.sigungu_value, FuelStation.name, FuelStation.is_electronic,
        FuelStation.is_kpetro))).one_or_none()
    if station is None:
        raise StationNotComparable(STATION_NOT_FOUND)
    if not station.sido_value or not station.sigungu_value:
        raise StationNotComparable(STATION_REGION_UNKNOWN)
    state = await session.get(FuelStatisticsState, OPINET)
    if state is None or state.generated_at is None:
        # 공개 세대가 없으면 비교할 모집단이 없다. 빈 비교를 200으로 주면 Map이 "등급 없음"을 캐시한다.
        raise unavailable(ProblemCode.EXPORT_NO_PUBLISHED_STATISTICS, NO_GENERATION_DETAIL)
    products = await _current_products(session, station.id, state.generated_at)
    if not products:
        # 같은 이유로 "가격 없음"도 200 빈 등급으로 주지 않는다(폐업·이번 세대 미수집 주유소).
        raise StationNotComparable(STATION_NOT_PRICED)
    chosen = product_code
    if chosen is None:
        chosen = DEFAULT_PRODUCT_CODE if DEFAULT_PRODUCT_CODE in products else _fallback_product(products)
    # 공개 화면 기본(필터 없음)과 같은 필터 객체라 전국 가격 색인 cache key도 같다.
    body: dict[str, Any] = await price_distribution(
        session, product_code=chosen or DEFAULT_PRODUCT_CODE, sido_value=None, sigungu_value=None,
        station_id=station.id, filters=FuelStationFilters())
    distribution = FuelPriceDistributionResponse.model_validate(body)
    generated_at = serialize_utc(distribution.generated_at or state.generated_at)
    grades = distribution.station.product_grades if distribution.station is not None else []
    now = now_utc()
    return FuelPriceDistributionExport(
        meta=ServiceExportMeta(
            generated_at=now, source_collected_at=generated_at,
            source_status="stale" if now - generated_at > FUEL_STALE_AFTER else "ok",
            item_count=len(grades),
        ),
        station_key=station_key,
        station=ExportFuelStationSummary(
            name=station.name, brand_code=station.brand_code, brand_name=station.brand_name,
            is_electronic=station.is_electronic, is_kpetro=station.is_kpetro,
        ),
        distribution=distribution,
    )


def _not_comparable(request: Request, code: str) -> JSONResponse:
    detail = _NOT_FOUND_DETAILS[code]
    logger.warning("problem response status=404 code=%s path=%s detail=%s", code, request.url.path, detail)
    return JSONResponse(status_code=404, media_type="application/problem+json", headers={
        "Cache-Control": "private, no-cache",
    }, content=problem_body(status=404, title="Not Found", detail=detail, instance=request.url.path, code=code))


def build_price_distribution_router(get_db: Callable[..., AsyncIterator[AsyncSession]]) -> APIRouter:
    # 상위 service router의 token/peer Depends를 그대로 상속한다. handler 전체 상한(25초)은 T2/T3/T4와 같다.
    router = APIRouter(route_class=ExportDeadlineRoute)

    @router.get(
        "/fuel-stations/{station_key}/price-distribution", response_model=FuelPriceDistributionExport,
        responses={200: {"headers": {
            "ETag": {"schema": {"type": "string"}, "description": "공개 세대·계산 결과의 weak ETag(meta.generated_at 제외)"},
            "Content-Encoding": {"schema": {"type": "string"}, "description": "요청 시 gzip 지원"},
        }}, 304: {"description": "공개 세대·계산 결과가 동일함(계산은 매번 한다)"}, 404: {}, 503: {}},
    )
    async def price_distribution_export(
        request: Request,
        station_key: str = Path(min_length=1, max_length=80, description="오피넷 주유소 ID(uni_id). 가격 이력 export와 같은 키"),
        product_code: ExportProductCode | None = Query(
            default=None,
            description="비교·분포를 계산할 유종 하나(B027 휘발유, D047 경유, B034 고급휘발유, K015 LPG, C004 등유). "
                        "생략하면 B027, 휘발유를 팔지 않으면 경유→고급휘발유→LPG→등유 순으로 처음 파는 유종. "
                        "그 밖의 값(소문자·빈 값 포함)은 422"),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """주유소 자연키의 요약·유종별 시군구 등급과 고른 유종의 시군구·시도·전국 비교·시군구 가격 분포.

        `station`은 같은 주유소 행에서 읽은 이름·상표·`is_electronic`(전산보고)·`is_kpetro`(품질인증)이다(주유소 export와
        같은 뜻, 확인되지 않으면 null). 30일 차트는 같은 자연키의 `/price-history`로 받는다.

        `distribution`은 공개 `/v1/forest/fuel/price-distribution?station_id=` 응답과 같은 schema·같은 계산이다.
        `distribution.station.product_grades[]`는 파는 모든 유종의 같은 시군구 안 등급이고(고른 유종이 먼저),
        `comparisons[]`(시군구·시도·전국)와 `sigungu`(histogram·quantiles)는 실제로 계산한 유종
        `distribution.product_code` 하나다. 표본이 `minimum_sample`(3) 미만인 범위는 `sufficient=false`, `grade=null`이고
        시군구 분포도 `sufficient=false`(그래프를 그리지 않는다)다 — 이것은 200이다. 명시한 유종을 팔지 않으면
        `station.sells_product=false`, `price=null`, `comparisons=[]`다.
        404 problem의 `code`: `STATION_NOT_FOUND`(모르는 자연키), `STATION_REGION_UNKNOWN`(지역 정보 없음),
        `STATION_NOT_PRICED`(현재 공개 세대에 가격 없음). 인증 실패 404에는 code가 없다. 공개 통계 세대가 없으면 503
        `EXPORT_NO_PUBLISHED_STATISTICS`, 문장 상한(12초) 초과는 503 `EXPORT_QUERY_TIMEOUT`이며 둘 다 `meta`가 없다.
        """
        try:
            async with history_statement_deadline(session, request, label="price distribution",
                                                  detail=DISTRIBUTION_TIMEOUT_DETAIL):
                page = await read_station_distribution(session, station_key, product_code)
        except StationNotComparable as exc:
            await session.rollback()
            return _not_comparable(request, exc.code)
        # gzip/JSON CPU 작업 중에는 DB 연결을 잡지 않는다.
        await session.rollback()
        return _response(page, request, cursor_epoch=None, cursor_revision=None)

    return router
