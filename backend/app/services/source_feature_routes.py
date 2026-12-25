"""숲·산 원천 자료의 읽기 전용 관리 조회. 저장한 값만 읽고 제공기관을 부르지 않는다."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer

from app.core.time_utils import serialize_utc
from app.models import ForestCollectionState, PlaceId, PlaceList, PlaceListItem, SourceFeature
from app.schemas import (
    ExportSourceGeometry, ForestPlaceList, ForestPlaceListItem, ForestPlaceLists, SourceFeatureItem, SourceFeatureList)
from app.services.source_features import DATASETS
from app.services.source_geometry import to_geojson

MAX_ITEMS = 2000


def build_source_feature_router(get_db: Callable[..., AsyncIterator[AsyncSession]],
                                require_admin_token: Callable[..., Any]) -> APIRouter:
    router = APIRouter(dependencies=[Depends(require_admin_token)])

    @router.get("/forest/source-features/{dataset}", response_model=SourceFeatureList,
                responses={404: {"description": "등록하지 않은 데이터셋"}})
    async def source_features(
        dataset: str,
        q: Annotated[str | None, Query(max_length=80)] = None,
        region: Annotated[str | None, Query(max_length=80)] = None,
        subset: Annotated[str | None, Query(max_length=20)] = None,
        include_retired: bool = False,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_ITEMS)] = 500,
        session: AsyncSession = Depends(get_db),
    ) -> SourceFeatureList:
        """저장한 항목. 이름, 주소, 숲길 이름으로 찾고 시도와 자료로 거른다."""
        spec = DATASETS.get(dataset)
        if spec is None:
            raise HTTPException(404, "등록하지 않은 데이터셋입니다.")
        filters = [SourceFeature.source == dataset]
        if not include_retired:
            filters.append(SourceFeature.retired_at.is_(None))
        regions = (await session.scalars(select(SourceFeature.region_name).where(
            *filters, SourceFeature.region_name.is_not(None)).distinct().order_by(SourceFeature.region_name))).all()
        if q and q.strip():
            filters.append(or_(*(column.icontains(q.strip(), autoescape=True) for column in (
                SourceFeature.name, SourceFeature.address,
                SourceFeature.attributes_json["member"].as_string(), SourceFeature.attributes_json["trail_name"].as_string()))))
        if subset:
            filters.append(SourceFeature.subset == subset)
        if region:
            filters.append(SourceFeature.region_name == region)
        total = await session.scalar(select(func.count()).select_from(SourceFeature).where(*filters))
        rows = (await session.scalars(select(SourceFeature).options(
            defer(SourceFeature.geometry_wkb), defer(SourceFeature.raw_item_json), defer(SourceFeature.provider_item_json),
        ).where(*filters).order_by(
            SourceFeature.name, SourceFeature.id).offset(offset).limit(limit))).all()
        state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == dataset))
        return SourceFeatureList(
            dataset=dataset, title=spec.title, attribution=spec.attribution, source_url=spec.source_url,
            reference_date=spec.reference_date,
            last_success_at=serialize_utc(state.last_success_at) if state and state.last_success_at else None,
            last_applied_at=serialize_utc(state.last_applied_at) if state and state.last_applied_at else None,
            partially_unread=bool(state and state.last_partial_at),
            last_attempt_failed=bool(state and state.last_error),
            total=total or 0, regions=list(regions), subsets=dict(spec.subsets),
            items=[SourceFeatureItem(
                id=row.id, subset=row.subset, source_entity_id=row.source_entity_id, name=row.name,
                latitude=row.latitude, longitude=row.longitude, region_name=row.region_name, address=row.address,
                phone_number=row.phone_number, homepage_url=row.homepage_url, operating_status=row.operating_status,
                attributes=row.attributes_json, revision=row.revision, changed_at=serialize_utc(row.changed_at),
                last_seen_at=serialize_utc(row.last_seen_at),
                retired_at=serialize_utc(row.retired_at) if row.retired_at else None,
            ) for row in rows],
        )

    @router.get("/forest/source-features/{dataset}/{feature_id}/geometry", response_model=ExportSourceGeometry,
                responses={404: {"description": "항목이나 도형이 없음"}})
    async def source_feature_geometry(
        dataset: str, feature_id: Annotated[int, Path(ge=1, le=2**31 - 1)], session: AsyncSession = Depends(get_db),
    ) -> dict:
        """경로 하나의 도형."""
        geometry = await session.scalar(select(SourceFeature.geometry_wkb).where(
            SourceFeature.source == dataset, SourceFeature.id == feature_id))
        if geometry is None:
            raise HTTPException(404, "저장된 도형이 없습니다.")
        return to_geojson(geometry)

    @router.get("/forest/place-lists", response_model=ForestPlaceLists)
    async def place_lists(session: AsyncSession = Depends(get_db)) -> ForestPlaceLists:
        """추천 명단과 거기에 든 장소. 내용은 저장소의 파일로만 바꾼다."""
        items: dict[str, list[ForestPlaceListItem]] = {}
        for item, feature in (await session.execute(select(PlaceListItem, SourceFeature).join(
                PlaceId, PlaceId.place_id == PlaceListItem.place_id).join(SourceFeature, SourceFeature.id == PlaceId.source_feature_id).options(
                defer(SourceFeature.geometry_wkb), defer(SourceFeature.raw_item_json), defer(SourceFeature.provider_item_json),
                ).order_by(PlaceListItem.list_key, PlaceListItem.position))).all():
            items.setdefault(item.list_key, []).append(ForestPlaceListItem(
                place_id=item.place_id, name=item.name, place_name=feature.name, address=feature.address or feature.region_name,
                dataset_title=DATASETS[feature.source].title if feature.source in DATASETS else feature.source,
                retired=feature.retired_at is not None))
        return ForestPlaceLists(lists=[ForestPlaceList(
            key=row.list_key, title=row.title, source_name=row.source_name, source_url=row.source_url, items=items.get(row.list_key, []))
            for row in (await session.scalars(select(PlaceList).order_by(PlaceList.list_key))).all()])

    return router
