"""Pinvi 서버용 교통 상태. 인증과 peer 검사를 본문 해석보다 먼저 한다."""

import asyncio
import logging
from hashlib import sha256
from time import monotonic
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request
from fastapi.exceptions import RequestValidationError, ResponseValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import AwareDatetime
from sqlalchemy.exc import SQLAlchemyError

from app import service_exports as se
from app import forest_dto as dto
from app import forest_state as state
from app.services.export_price_history import (
    PriceHistoryUnavailable,
    history_statement_deadline,
    read_price_history_page,
)
from app.forest_index import NearBatch, query
from app.forest_records import PRODUCTS, PRODUCT_NAMES

FeatureId = Annotated[str, Path(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")]
logger = logging.getLogger(__name__)


def problem(request, status, code, message):
    return JSONResponse(
        dict(
            type="about:blank",
            title=code,
            status=status,
            code=code,
            detail=message,
            instance=request.scope["route"].path,
        ),
        status_code=status,
        media_type="application/problem+json",
    )


def response(request, data, size=None, cursor=None):
    elapsed = int((monotonic() - request.state.forest_start) * 1000)
    page = dict(page_size=size, next_cursor=cursor) if size else None
    return dict(data=data, meta=dict(duration_ms=elapsed, request_id=uuid4().hex, page=page))


def missing(request):
    return problem(request, 404, "NOT_FOUND", "해당 항목이 없습니다.")


async def history_block(request, session, key, args, cursor_key, timeout_ms):
    reason = None
    try:
        async with history_statement_deadline(session, request):
            read = await read_price_history_page(
                request, key, *args, session, cursor_key, statement_timeout_ms=timeout_ms
            )
    except PriceHistoryUnavailable:
        reason = "upstream_no_collection"
    except HTTPException as exc:
        if exc.status_code == 409:
            raise
        reason = {404: "upstream_not_found", 422: "request_rejected", 503: "upstream_timeout"}.get(
            exc.status_code, "upstream_unavailable"
        )
    finally:
        await se._end_snapshot(session)
    if reason:
        return dto.PriceHistoryBlock(
            status="unavailable",
            reason=reason,
            generated_at=None,
            source_collected_at=None,
            source_status=None,
            has_more=False,
            next_cursor=None,
            truncated=False,
            items=[],
        )
    page = read.page
    items = [
        dict(
            product_key=PRODUCTS.get(row.product_code, row.product_code.lower()),
            product_code=row.product_code,
            product_name=PRODUCT_NAMES.get(row.product_code),
            price=row.price,
            observed_at=row.observed_at,
            collected_at=None,
            provider_updated_at=None,
        )
        for row in page.items
    ]
    return dto.PriceHistoryBlock(
        status="available",
        reason=None,
        generated_at=page.meta.generated_at,
        source_collected_at=page.meta.source_collected_at,
        source_status=page.meta.source_status,
        has_more=page.has_more,
        truncated=page.has_more,
        next_cursor=page.next_cursor,
        items=items,
    )


def build_forest_router(settings, get_db):
    cache = state.Cache()
    cursor_key = sha256((settings.forest_service_export_token or "").encode()).digest()

    class ServiceRoute(APIRoute):
        def get_route_handler(self):
            handle = super().get_route_handler()

            async def internal(request):
                se.require_service_access(request, settings)
                request.state.forest_start = monotonic()
                try:
                    async with asyncio.timeout(25):
                        result = await handle(request)
                        result.headers["Cache-Control"] = "private, no-store"
                        return result
                except RequestValidationError:
                    return problem(request, 422, "VALIDATION_ERROR", "조회 조건을 확인하세요.")
                except state.Missing:
                    return problem(request, 503, "FOREST_STATE_NOT_LOADED", "아직 적재되지 않았습니다.")
                except HTTPException as exc:
                    if exc.status_code == 422:
                        return problem(request, 422, "VALIDATION_ERROR", "조회 조건을 확인하세요.")
                    if exc.status_code != 409:
                        raise
                    code = (
                        "FOREST_PRICE_HISTORY_CURSOR_EXPIRED"
                        if self.path.endswith("/price-history")
                        else "FOREST_STATE_GENERATION_EXPIRED"
                    )
                    return problem(request, 409, code, "자료가 바뀌었습니다. 처음부터 조회하세요.")
                except (
                    SQLAlchemyError,
                    TimeoutError,
                    ValueError,
                    KeyError,
                    TypeError,
                    ResponseValidationError,
                ) as exc:
                    logger.warning("교통 상태 조회 실패 %s %s", self.name, type(exc).__name__)
                    return problem(
                        request, 503, "FOREST_STATE_UNAVAILABLE", "교통 상태를 조회할 수 없습니다."
                    )

            return internal

    router = APIRouter(prefix="/service/forest", route_class=ServiceRoute, tags=["교통 상태"])

    async def snapshot(session=Depends(get_db)):
        await se._begin_snapshot(session)
        try:
            yield await cache.current(session)
        finally:
            await se._end_snapshot(session)

    @router.get("/status", response_model=dto.ForestStatusResponse)
    async def forest_status(request: Request, current=Depends(snapshot)):
        return response(request, await current.status())

    def register(dataset, list_model, detail_model):
        path = "/" + dataset.replace("_", "-")

        @router.get(path, response_model=list_model, name="list_" + dataset)
        async def listing(request: Request, selection=Depends(query), current=Depends(snapshot)):
            data, cursor = await current.page(dataset, selection)
            size = selection.limit if isinstance(selection, NearBatch) else selection[0]
            return response(request, data, size, cursor)

        if dataset in (state.FUEL, state.INCIDENTS):

            @router.post(path + "/near-batch", response_model=list_model, name="near_" + dataset)
            async def near(request: Request, body: NearBatch, current=Depends(snapshot)):
                data, cursor = await current.page(dataset, body)
                return response(request, data, body.limit, cursor)

        @router.get(path + "/{feature_id}", response_model=detail_model, name="detail_" + dataset)
        async def detail(request: Request, feature_id: FeatureId, current=Depends(snapshot)):
            data = await current.detail(dataset, feature_id)
            return response(request, data) if data else missing(request)

    register(state.FUEL, dto.FuelStationListResponse, dto.FuelStationDetailResponse)
    register(state.REST, dto.RestAreaListResponse, dto.RestAreaDetailResponse)
    register(state.INCIDENTS, dto.HighwayIncidentListResponse, dto.HighwayIncidentDetailResponse)
    register(state.AIR, dto.AirportListResponse, dto.AirportDetailResponse)

    @router.get(
        "/fuel-stations/{feature_id}/price-history", response_model=dto.ServiceStationPriceHistoryResponse
    )
    async def forest_price_history(
        request: Request,
        feature_id: FeatureId,
        product_code: str | None = Query(None, min_length=1, max_length=20),
        since: AwareDatetime | None = None,
        until: AwareDatetime | None = None,
        limit: int = Query(200, ge=1, le=1000),
        cursor: str | None = Query(None, min_length=1, max_length=4096),
        current=Depends(snapshot),
    ):
        if since and until and since > until:
            raise HTTPException(422, "시작 시각이 종료 시각보다 늦습니다.")
        detail = await current.detail(state.FUEL, feature_id, history=True)
        if not detail:
            return missing(request)
        item = detail["item"]
        await se._end_snapshot(current.session)
        block = await history_block(
            request,
            current.session,
            item["natural_key"],
            (product_code, since, until, limit, cursor),
            cursor_key,
            settings.fuel_price_history_statement_timeout_ms,
        )
        data = dict(
            feature_id=feature_id,
            natural_key=item["natural_key"],
            current_prices=item["prices"],
            history=block,
            freshness=detail["freshness"],
        )
        return response(request, data, limit, block.next_cursor)

    return router
