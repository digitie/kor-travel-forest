"""숲·산 원천 자료의 읽기 전용 관리 조회. 저장한 값만 읽고 제공기관을 부르지 않는다."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import serialize_utc
from app.models import ForestCollectionState, SourceFeature
from app.schemas import SourceFeatureItem, SourceFeatureList
from app.services.source_features import DATASETS

MAX_ITEMS = 2000


def build_source_feature_router(get_db: Callable[..., AsyncIterator[AsyncSession]]) -> APIRouter:
    router = APIRouter()

    @router.get("/forest/source-features/{dataset}", response_model=SourceFeatureList,
                responses={404: {"description": "등록하지 않은 데이터셋"}})
    async def source_features(
        dataset: str,
        q: Annotated[str | None, Query(max_length=80)] = None,
        region: Annotated[str | None, Query(max_length=80)] = None,
        include_retired: bool = False,
        offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
        limit: Annotated[int, Query(ge=1, le=MAX_ITEMS)] = 500,
        session: AsyncSession = Depends(get_db),
    ) -> SourceFeatureList:
        """마지막으로 성공한 수집의 항목. 이름·주소로 찾고 시도로 거른다."""
        spec = DATASETS.get(dataset)
        if spec is None:
            raise HTTPException(404, "등록하지 않은 데이터셋입니다.")
        filters = [SourceFeature.source == dataset]
        if not include_retired:
            filters.append(SourceFeature.retired_at.is_(None))
        regions = (await session.scalars(select(SourceFeature.region_name).where(
            *filters, SourceFeature.region_name.is_not(None)).distinct().order_by(SourceFeature.region_name))).all()
        if q and q.strip():
            filters.append(or_(SourceFeature.name.icontains(q.strip(), autoescape=True),
                               SourceFeature.address.icontains(q.strip(), autoescape=True)))
        if region:
            filters.append(SourceFeature.region_name == region)
        total = await session.scalar(select(func.count()).select_from(SourceFeature).where(*filters))
        rows = (await session.scalars(select(SourceFeature).where(*filters).order_by(
            SourceFeature.name, SourceFeature.id).offset(offset).limit(limit))).all()
        state = await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == dataset))
        return SourceFeatureList(
            dataset=dataset, title=spec.title, attribution=spec.attribution, source_url=spec.source_url,
            last_success_at=serialize_utc(state.last_success_at) if state and state.last_success_at else None,
            last_attempt_failed=bool(state and state.last_error),
            total=total or 0, regions=list(regions),
            items=[SourceFeatureItem(
                id=row.id, source_entity_id=row.source_entity_id, name=row.name,
                latitude=row.latitude, longitude=row.longitude, region_name=row.region_name, address=row.address,
                phone_number=row.phone_number, homepage_url=row.homepage_url, operating_status=row.operating_status,
                attributes=row.attributes_json, revision=row.revision, changed_at=serialize_utc(row.changed_at),
                last_seen_at=serialize_utc(row.last_seen_at),
                retired_at=serialize_utc(row.retired_at) if row.retired_at else None,
            ) for row in rows],
        )

    return router
