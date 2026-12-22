"""공개 유가 순위의 단일 유종 페이지. 같은 모집단에서 전체 개수와 현재 페이지를 읽는다."""
from sqlalchemy import String, cast, func, literal, select, true
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import FuelStation, FuelStatisticsPoint
from app.schemas import (
    PublicFuelPageProduct, PublicFuelPageResponse, PublicFuelRadiusRequest, PublicFuelRankedStation, PublicFuelViewportRequest,
)
from app.services.current_projection import ranked_rows
from app.services.fuel_search import PRODUCT_NAMES, circle_bounds_conditions, collection_metadata, distance_expression
from app.services.fuel_station_filters import FLAG_COLUMNS, OPINET, FuelStationFilters, fixed_generation, station_for_point


def fuel_page_statement(generated_at, query: PublicFuelRadiusRequest | PublicFuelViewportRequest):
    p = FuelStatisticsPoint
    distance = distance_expression(p.latitude, p.longitude, query.latitude, query.longitude)
    points = select(p.station_key, p.fuel_station_id, p.name, p.brand_name, p.address, p.latitude, p.longitude, p.price,
                    distance.label("distance_m")).where(
        p.source == OPINET, p.generated_at == fixed_generation(generated_at), p.product_code == query.product_code,
        p.price > 0, cast(p.price, String).not_in(("NaN", "Infinity", "-Infinity")),
    )
    if isinstance(query, PublicFuelViewportRequest):
        b = query.bounds
        points = points.where(p.longitude.between(b.west, b.east), p.latitude.between(b.south, b.north))
    else:
        points = points.where(*circle_bounds_conditions(p, query.latitude, query.longitude, 5000), distance <= 5000)

    filters = FuelStationFilters(brands=tuple(query.brands), **{flag: getattr(query, flag) for flag in FLAG_COLUMNS})
    conditions = filters.station_conditions()
    if conditions:
        points = points.join(FuelStation, station_for_point()).where(*conditions)
    eligible = points.cte("area_stations")
    if query.near_min is not None:
        minimum = select(func.min(eligible.c.price)).scalar_subquery()
        eligible = select(eligible).where(eligible.c.price <= minimum + query.near_min).cte("near_min_stations")

    def order(rows):
        return rows.c.price, rows.c.distance_m, rows.c.station_key

    # 가격 세대가 같아도 주유소 시설·상표가 바뀌면 페이지 경계가 달라진다.
    # 순서가 고정된 숫자 키 문자열을 합쳐 전체 개수와 같은 집계에서 지문을 만든다.
    population = eligible
    revision = literal(None, type_=String)
    if conditions:
        population = select(eligible.c.station_key).order_by(eligible.c.station_key).subquery()
        keys = func.aggregate_strings(population.c.station_key, ",")
        revision = func.md5(func.coalesce(keys, ""))
    total = select(func.count().label("station_count"), revision.label("cohort_revision")).select_from(population).cte("total")
    page = select(eligible).order_by(*order(eligible)).limit(100).offset(query.offset).cte("page")
    # 마지막 페이지를 넘긴 경우에도 전체 개수 한 행을 보존한다.
    # 품질인증은 화면에 내는 최대 100곳만 행마다 기본키로 읽는다. 조인으로 쓰면 계획기가 fuel_stations 전체를 읽을 수 있다.
    certified = select(FuelStation.is_kpetro).where(
        FuelStation.id == page.c.fuel_station_id).correlate(page).scalar_subquery().label("is_kpetro")
    return select(total, page, certified).select_from(total.outerjoin(page, true())).order_by(*order(page))


async def public_fuel_page(session: AsyncSession, query: PublicFuelRadiusRequest | PublicFuelViewportRequest) -> PublicFuelPageResponse:
    metadata = await collection_metadata(session)
    product = PublicFuelPageProduct(product_code=query.product_code, product_name=PRODUCT_NAMES[query.product_code],
                                    station_count=None, cohort_revision=None, ranked_stations=[])
    if metadata.generated_at is not None:
        rows = await ranked_rows(session, fuel_page_statement(metadata.generated_at, query),
                                 metadata.generated_at, query.product_code)
        for row in rows:
            product.station_count = row["station_count"]
            product.cohort_revision = row["cohort_revision"]
            if row["station_key"] is not None:
                product.ranked_stations.append(PublicFuelRankedStation(**{**row, "distance_m": round(row["distance_m"], 2)}))
    return PublicFuelPageResponse(search_area=query.search_area, collection=metadata, products=[product])
