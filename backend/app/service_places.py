"""PinVi가 숲·산 장소를 읽는 내부 조회 `/v1/service/exports/places*` (ADR-023).

`source-features`가 데이터셋 전체를 옮기는 길이라면 이쪽은 화면이 필요한 만큼 읽는 길이다. 토큰과 접속 주소 확인은 같다.

장소 번호(`place_id`)는 바뀌지 않는다. 옛 번호로 물어도 같은 장소를 준다. 은퇴한 장소도 마지막 내용과 `retired_at`을 함께 준다. 그래서
저장된 여행에 든 장소는 언제나 이름과 위치를 보여 줄 수 있다. 목록과 검색은 은퇴한 장소와 다른 자료의 같은 길(`attributes.duplicate_of`)을 빼고, 많으면
자르고 `truncated`로 알린다.

두 자료에 함께 있는 휴양림도 대표 하나만 낸다(`services/same_forests.py`). 명단, 사진, 같은 곳의 번호는 대표에 합친다.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable, Collection, Mapping, Sequence
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from kortravelcommon.web.problems import ProblemException, unavailable
from sqlalchemy import Select, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.geo_query import Bounds, bounds_query, point_query
from app.core.time_utils import now_utc, serialize_utc
from app.models import ForestCollectionState, PlaceId, PlaceList, PlaceListItem, SourceFeature, SourceFeatureSupplement
from app.schemas import (ExportListedPlace, ExportPlace, ExportPlaceBatch, ExportPlaceBatchItem, ExportPlaceDetail, ExportPlaceList,
                         ExportPlaceListDetail, ExportPlaceSupplement)
from app.service_exports import begin_snapshot, bounded, end_snapshot
from app.services.containing_areas import ContainingAreas
from app.services.park_supplements import CONTROLS, control_time
from app.services.place_extras import Extras, read_extras
from app.services.same_forests import STANDARD, SameForestIndex, SameForests, borrowed
from app.services.source_feature_types import KST
from app.services.source_features import DATASETS
from app.services.source_geometry import in_korea, to_geojson

MAX_PLACES = 500
MAX_BATCH = 100
MAX_SEARCH = 50
#: 장소 하나에 함께 주는 보강 자료. 국립공원에는 여러 해의 통제 이력이 붙는다. 지금 것과 계획은 이 수를 넘어도 자르지 않는다.
MAX_SUPPLEMENTS = 200
Datasets = Annotated[list[str] | None, Query(description="데이터셋 이름. 여러 번 쓸 수 있고, 없으면 전체다", max_length=20)]

_COLUMNS = (
    SourceFeature.id, SourceFeature.source, SourceFeature.subset, SourceFeature.name, SourceFeature.latitude,
    SourceFeature.longitude, SourceFeature.region_name, SourceFeature.address, SourceFeature.phone_number,
    SourceFeature.homepage_url, SourceFeature.operating_status, SourceFeature.attributes_json, SourceFeature.revision,
    SourceFeature.changed_at, SourceFeature.retired_at, SourceFeature.geometry_wkb.is_not(None).label("has_geometry"),
)


def _active() -> Select[Any]:
    """목록과 검색에 내는 장소. 대표 번호가 붙고 살아 있으며, 다른 자료의 같은 길이 아닌 것이다."""
    return select(PlaceId.place_id, *_COLUMNS).join(PlaceId, PlaceId.source_feature_id == SourceFeature.id).where(
        PlaceId.is_primary.is_(True), SourceFeature.retired_at.is_(None),
        SourceFeature.attributes_json["duplicate_of"]["dataset"].as_string().is_(None))


def _once(sources: Sequence[str], same: SameForests) -> Select[Any]:
    """같은 휴양림은 대표만 낸다. 대표의 자료를 묻지 않았으면 위치도의 것을 그대로 낸다."""
    query = _active().where(SourceFeature.source.in_(sources))
    return query.where(SourceFeature.id.not_in(same.shown)) if STANDARD in sources and same.shown else query


def _merged(rows: Sequence[Extras]) -> Extras:
    """여러 항목에 덧붙인 것을 겹치지 않게 모은다."""
    result = Extras()
    for extra in rows:
        result.lists += [entry for entry in extra.lists if entry not in result.lists]
        result.photos += [photo for photo in extra.photos if photo["url"] not in {known["url"] for known in result.photos}]
        result.map_place_ids += [number for number in extra.map_place_ids if number not in result.map_place_ids]
    return result


async def _extras(session: AsyncSession, ids: Collection[int], same: SameForests) -> dict[int, Extras]:
    """대표에는 숨긴 항목에 덧붙인 것과 그 번호까지 준다. 소비자가 가진 자료가 숨긴 번호를 가리켜도 한 곳으로 합쳐진다."""
    sites = {number: same.repeated.get(number, ()) for number in ids}
    found = await read_extras(session, {*ids, *(row.id for rows in sites.values() for row in rows)})
    return {number: _merged([*(found[key] for key in (number, *(row.id for row in sites[number])) if key in found),
                             Extras(map_place_ids=[row.place_id for row in sites[number]])]) for number in ids}


def _place(row: Any, extras: Mapping[int, Extras], same: SameForests) -> dict[str, Any]:
    place = _stored_place(row, extras)
    if shown := same.shown.get(row.id):
        place["attributes"] = {**row.attributes_json, "duplicate_of": {
            "dataset": shown.source, "source_entity_id": shown.source_entity_id, "name": shown.name, "place_id": str(shown.place_id)}}
    if sites := same.repeated.get(row.id):
        used = {row.source: DATASETS[row.source].attribution}
        for name in ("phone_number", "homepage_url"):
            place[name], source = borrowed(row, sites, name)
            if source:
                used[source] = DATASETS[source].attribution
        place["attribution"] = ", ".join(used.values())
        place["attributes"] = {**row.attributes_json, "also_listed": [{
            "place_id": str(site.place_id), "dataset": site.source, "name": site.name, "address": site.address,
            "phone_number": site.phone_number, "homepage_url": site.homepage_url, "attribution": DATASETS[site.source].attribution,
            "reference_date": site.attributes_json.get("reference_date") or DATASETS[site.source].reference_date,
            "retired_at": serialize_utc(site.retired_at) if site.retired_at else None} for site in sites]}
    return place


def _stored_place(row: Any, extras: Mapping[int, Extras]) -> dict[str, Any]:
    spec, extra = DATASETS[row.source], extras.get(row.id) or Extras()
    return {
        "place_id": row.place_id, "dataset": row.source, "subset": row.subset, "kind": spec.kind,
        # 경계는 국립공원, 도립공원, 습지처럼 항목마다 분류가 다르다.
        "category": row.attributes_json.get("category_code", spec.category),
        "name": row.name, "latitude": row.latitude, "longitude": row.longitude, "region_name": row.region_name,
        "address": row.address, "phone_number": row.phone_number, "homepage_url": row.homepage_url,
        "operating_status": row.operating_status, "attributes": row.attributes_json, "attribution": spec.attribution,
        "reference_date": row.attributes_json.get("reference_date") or spec.reference_date,
        "lists": extra.lists, "photos": extra.photos, "map_place_ids": extra.map_place_ids,
        "source_url": spec.source_url, "has_geometry": row.has_geometry, "revision": row.revision,
        "changed_at": serialize_utc(row.changed_at),
        "retired_at": serialize_utc(row.retired_at) if row.retired_at else None,
    }


async def _list(session: AsyncSession, rows: Sequence[Any], limit: int, same: SameForests) -> ExportPlaceList:
    extras = await _extras(session, [row.id for row in rows[:limit]], same)
    await end_snapshot(session)
    return ExportPlaceList(items=[ExportPlace(**_place(row, extras, same)) for row in rows[:limit]], truncated=len(rows) > limit)


async def _supplements(session: AsyncSession, ids: Sequence[int]) -> tuple[list[ExportPlaceSupplement], int]:
    """장소에 붙인 보강 자료와 전체 수. 숨긴 기록에 붙은 것도 대표가 함께 준다.

    국립공원에는 여러 해의 통제 이력이 붙는다. 많으면 지난 통제 이력만 오래된 것부터 자른다.
    """
    rows = (await session.execute(select(
        SourceFeature.id, SourceFeature.source, SourceFeature.name, SourceFeature.address, SourceFeature.phone_number, SourceFeature.homepage_url,
        SourceFeature.attributes_json, SourceFeature.changed_at, SourceFeatureSupplement.match,
    ).join(SourceFeatureSupplement, SourceFeatureSupplement.supplement_id == SourceFeature.id).where(
        SourceFeatureSupplement.target_id.in_(ids), SourceFeature.retired_at.is_(None),
        SourceFeature.source.in_([key for key, dataset in DATASETS.items() if dataset.supplement])))).all()
    collected = {state.source: serialize_utc(state.last_applied_at) for state in await session.scalars(select(ForestCollectionState).where(
        ForestCollectionState.source.in_({row.source for row in rows}))) if state.last_applied_at} if rows else {}
    order = {key: index for index, key in enumerate(DATASETS)}
    unique = list({row.id: row for row in rows}.values())
    now = now_utc().astimezone(KST).replace(tzinfo=None)
    times = {row.id: control_time(row.attributes_json, now) for row in unique if row.source == CONTROLS}

    def place_in_list(row: Any) -> tuple[Any, ...]:
        when = times[row.id].order if row.id in times else (0, -(row.attributes_json.get("reference_year") or 0))
        return order[row.source], *when, row.name, row.id

    ordered = sorted(unique, key=place_in_list)
    past = [row.id for row in ordered if row.id in times and times[row.id].timing == "past"]
    dropped = set(past[max(MAX_SUPPLEMENTS - (len(ordered) - len(past)), 0):])
    return [ExportPlaceSupplement(
        dataset=row.source, title=spec.title, name=row.name, match=row.match, address=row.address, phone_number=row.phone_number,
        homepage_url=row.homepage_url, attributes=row.attributes_json, attribution=spec.attribution, source_url=spec.source_url,
        reference_date=row.attributes_json.get("reference_date") or spec.reference_date, caution=spec.supplement.caution,
        timing=times[row.id].timing if row.id in times else None,
        collected_at=collected.get(row.source), changed_at=serialize_utc(row.changed_at))
        for row in ordered if row.id not in dropped and (spec := DATASETS[row.source])], len(ordered)


def _datasets(names: list[str] | None) -> list[str]:
    """모르는 이름은 빈 결과가 아니라 오류다. 이름을 잘못 쓴 것을 자료가 없는 것으로 읽지 않게 한다."""
    places = {key for key, dataset in DATASETS.items() if dataset.supplement is None}
    if names and (unknown := sorted(set(names) - places)):
        raise HTTPException(422, f"모르는 데이터셋입니다: {', '.join(unknown)[:200]}")
    # 등록에서 뺀 데이터셋의 행이 DB에 남아 있어도 내지 않는다. 산사태 예보는 장소가 아니고, 새로 더한 자료는 아직 화면에 내기로 정하지 않았다.
    # 둘 다 이름을 대야 나온다.
    return names or [key for key, dataset in DATASETS.items() if key in places and dataset.kind != "notice" and dataset.listed]


def _bounds(bounds: Annotated[Bounds, Depends(bounds_query)]) -> Bounds:
    west, south, east, north = bounds
    if not (west < east and south < north and in_korea(west, south) and in_korea(east, north)):
        raise HTTPException(422, "범위는 우리나라 안에서 서<동, 남<북이어야 합니다.")
    return bounds


def build_service_place_router(
    get_db: Callable[..., AsyncIterator[AsyncSession]], require_service_token: Callable[..., Awaitable[Any]],
) -> APIRouter:
    areas, forests = ContainingAreas(), SameForestIndex()
    router = APIRouter(prefix="/service/exports/places", dependencies=[Depends(require_service_token)], tags=["service-places"])

    @router.get("", response_model=ExportPlaceList)
    @bounded
    async def places_in_bounds(
        bounds: Annotated[Bounds, Depends(_bounds)],
        dataset: Datasets = None,
        listed: Annotated[bool, Query(description="추천 명단에 든 곳만")] = False,
        limit: Annotated[int, Query(ge=1, le=MAX_PLACES)] = 200,
        session: AsyncSession = Depends(get_db),
    ) -> ExportPlaceList:
        """화면 안의 장소. 많으면 앞에서부터 자르고 `truncated`가 참이다. 소비자는 더 확대하도록 안내한다."""
        west, south, east, north = bounds
        sources = _datasets(dataset)
        await begin_snapshot(session)
        same = await forests.get(session)
        query = _once(sources, same).where(
            SourceFeature.latitude.between(south, north),
            SourceFeature.longitude.between(west, east))
        if listed:
            numbers = select(PlaceId.source_feature_id).join(PlaceListItem, PlaceListItem.place_id == PlaceId.place_id)
            # 명단이 숨긴 번호를 가리켜도 대표가 나온다.
            sites = await session.scalars(numbers.where(PlaceId.source_feature_id.in_(same.shown)).distinct()) if same.shown else ()
            query = query.where(SourceFeature.id.in_(numbers) | SourceFeature.id.in_({same.shown[site].id for site in sites}))
        rows = (await session.execute(query.order_by(SourceFeature.id).limit(limit + 1))).all()
        return await _list(session, rows, limit, same)

    @router.get("/search", response_model=ExportPlaceList)
    @bounded
    async def search_places(
        q: Annotated[str, Query(min_length=2, max_length=80)],
        dataset: Datasets = None,
        limit: Annotated[int, Query(ge=1, le=MAX_SEARCH)] = 20,
        session: AsyncSession = Depends(get_db),
    ) -> ExportPlaceList:
        """이름, 주소, 산 이름으로 찾는다. 이름이 검색어로 시작하는 것, 이름에 든 것, 나머지 순서이고 짧은 이름이 먼저다."""
        word = q.strip()
        if len(word) < 2:
            raise HTTPException(422, "검색어는 두 글자 이상입니다.")
        sources = _datasets(dataset)
        await begin_snapshot(session)
        same = await forests.get(session)
        starts, contains, anywhere = same.matching(word)
        rows = (await session.execute(_once(sources, same).where(
            or_(SourceFeature.id.in_(anywhere), *(column.icontains(word, autoescape=True) for column in (
                SourceFeature.name, SourceFeature.address, SourceFeature.attributes_json["mountain_name"].as_string()))),
        ).order_by(
            # 이름의 가나다순은 DB의 정렬 규칙에 따라 달라져 쓰지 않는다.
            or_(SourceFeature.name.istartswith(word, autoescape=True), SourceFeature.id.in_(starts)).desc(),
            or_(SourceFeature.name.icontains(word, autoescape=True), SourceFeature.id.in_(contains)).desc(), func.length(SourceFeature.name), SourceFeature.id,
        ).limit(limit + 1))).all()
        return await _list(session, rows, limit, same)

    @router.get("/batch", response_model=ExportPlaceBatch)
    @bounded
    async def places_by_id(
        id: Annotated[list[UUID], Query(min_length=1, max_length=MAX_BATCH, description="장소 번호. 여러 번 쓴다")],
        session: AsyncSession = Depends(get_db),
    ) -> ExportPlaceBatch:
        """저장된 장소를 한 번에 다시 읽는다. 요청한 번호마다 한 줄이고, 모르는 번호는 `place`가 null이다."""
        await begin_snapshot(session)
        rows, same = await _resolve(session, id), await forests.get(session)
        extras = await _extras(session, {row.id for row in rows.values()}, same)
        await end_snapshot(session)
        return ExportPlaceBatch(items=[ExportPlaceBatchItem(
            requested_id=key, place=ExportPlace(**_place(rows[key], extras, same)) if key in rows else None) for key in dict.fromkeys(id)])

    @router.get("/containing", response_model=ExportPlaceList)
    @bounded
    async def areas_containing(
        point: Annotated[tuple[float, float], Depends(point_query)],
        session: AsyncSession = Depends(get_db),
    ) -> ExportPlaceList:
        """이 좌표를 덮는 국립공원과 보호지역. 작은 면이 앞이다. 없으면 빈 목록이다. 자르지 않는다."""
        await begin_snapshot(session)
        ids = await areas.find(session, point[1], point[0])
        rows = (await session.execute(_active().where(SourceFeature.id.in_(ids)))).all() if ids else []
        return await _list(session, sorted(rows, key=lambda row: ids.index(row.id)), len(rows), SameForests())

    @router.get("/lists/{list_id}", response_model=ExportPlaceListDetail, responses={
        404: {"description": "숲·산 장소가 든 명단이 아니다"}, 503: {"description": "명단을 아직 넣지 않았다"}})
    @bounded
    async def listed_places(list_id: UUID, session: AsyncSession = Depends(get_db)) -> ExportPlaceListDetail:
        """추천 명단 하나와 거기 든 숲·산 장소. 자르지 않는다."""
        await begin_snapshot(session)
        # 넣기 전에 404를 주면 소비자가 "숲·산 장소가 없는 명단"으로 읽고 그 장소를 빠뜨린다.
        if not (await session.scalars(select(PlaceList.list_id).where(PlaceList.list_id.is_not(None)).limit(1))).first():
            raise unavailable("PLACE_LISTS_NOT_LOADED", "추천 명단을 아직 넣지 않았습니다.", retry_after=3600)
        found = (await session.execute(select(*PlaceList.__table__.columns).where(PlaceList.list_id == list_id))).one_or_none()
        if found is None:
            raise ProblemException(404, "숲·산 장소가 든 명단이 아닙니다.", code="PLACE_LIST_NOT_FOUND")
        items = (await session.execute(select(PlaceListItem.item_id, PlaceListItem.position, PlaceListItem.name, PlaceListItem.place_id)
                 .where(PlaceListItem.list_key == found.list_key).order_by(PlaceListItem.position, PlaceListItem.item_id))).all()
        rows, same = await _resolve(session, [item.place_id for item in items]), await forests.get(session)
        if sites := {key: same.shown[row.id].place_id for key, row in rows.items() if row.id in same.shown}:
            shown = await _resolve(session, list(sites.values()))
            rows |= {key: shown[number] for key, number in sites.items()}
        extras = await _extras(session, {row.id for row in rows.values()}, same)
        await end_snapshot(session)
        return ExportPlaceListDetail(
            list_id=list_id, key=found.list_key, **{name: getattr(found, name) for name in (
                "title", "provider", "source_name", "source_url", "item_summary")},
            items=[ExportListedPlace(item_id=item.item_id, position=item.position, name=item.name,
                                     place=ExportPlace(**_place(rows[item.place_id], extras, same))) for item in items])

    @router.get("/{place_id}", response_model=ExportPlaceDetail, responses={404: {"description": "모르는 장소 번호"}})
    @bounded
    async def place_detail(
        place_id: UUID,
        geometry: Annotated[bool, Query(description="경로 도형을 함께 받는다")] = False,
        session: AsyncSession = Depends(get_db),
    ) -> ExportPlaceDetail:
        """장소 하나. 은퇴한 장소도 마지막 내용을 준다."""
        await begin_snapshot(session)
        row = (await _resolve(session, [place_id])).get(place_id)
        if row is None:
            raise HTTPException(404, "모르는 장소 번호입니다.")
        aliases = (await session.scalars(select(PlaceId.place_id).where(
            PlaceId.source_feature_id == row.id, PlaceId.is_primary.is_(False)).order_by(PlaceId.place_id))).all()
        shape = await session.scalar(select(SourceFeature.geometry_wkb).where(SourceFeature.id == row.id)) if geometry else None
        same = await forests.get(session)
        extras = await _extras(session, [row.id], same)
        supplements, total = await _supplements(session, [row.id, *(site.id for site in same.repeated.get(row.id, ()))])
        await end_snapshot(session)
        return ExportPlaceDetail(
            **_place(row, extras, same), aliases=list(aliases), geometry=to_geojson(shape) if shape else None,
            supplements=supplements, supplements_total=total, supplements_truncated=total > len(supplements))

    return router


async def _resolve(session: AsyncSession, ids: Sequence[UUID]) -> dict[UUID, Any]:
    """요청한 번호 → 대표 번호가 붙은 행. 옛 번호로 물어도 대표 번호를 돌려준다."""
    asked = select(PlaceId.place_id.label("requested_id"), PlaceId.source_feature_id).where(
        PlaceId.place_id.in_(set(ids))).subquery()
    rows = (await session.execute(select(asked.c.requested_id, PlaceId.place_id, *_COLUMNS)
        .join(SourceFeature, SourceFeature.id == asked.c.source_feature_id)
        .join(PlaceId, PlaceId.source_feature_id == SourceFeature.id)
        .where(PlaceId.is_primary.is_(True), SourceFeature.source.in_(list(DATASETS))))).all()
    return {row.requested_id: row for row in rows}
