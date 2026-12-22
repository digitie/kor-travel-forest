"""다중 종류 장소의 정확한 총계·제한된 투영을 한 왕복으로 읽는다."""
from datetime import datetime
from types import SimpleNamespace

from sqlalchemy import JSON, DateTime, cast, func, literal, or_, select, union_all
from sqlalchemy.dialects.postgresql import aggregate_order_by

from app.models import (
    BusTerminalReference,
    FerryPort,
    FuelStation,
    HighwayIncidentSnapshot,
    PublicParkingLot,
    RailStationReference,
    RestAreaReference,
    ForestCollectionState,
)
from app.services.highway_incidents import MAP_INCIDENT_WINDOW, current_incidents
from app.services.rest_area_collection import REST_AREA_SOURCE, REST_AREA_HOUR_KEYS

RAIL_FACILITY_KEYS = ("환승역 여부", "유실물 취급여부", "안전발판 유무", "스크린도어 설치유무", "승강장 연결여부")


def current_rest_area_conditions() -> list:
    """지도·목록에 낼 휴게소는 마지막 **성공** 수집에서 본 행(현재 세대)뿐이다.

    수집은 받은 행마다 `last_seen_at`을 그 실행의 `collected_at`으로 쓰고, 성공하면 같은 값을
    `forest_collection_states.last_success_at`에 남긴다. 원천에서 사라졌거나 자연키가 바뀐 옛 행은 표에 남아
    있어도 지도에 다시 나오지 않는다 — 2026-12 필드 이름 변경 사고 뒤 옛 키 `이름::::` 215행이 새 키
    `이름::노선::방향` 215행과 같은 좌표에 겹쳐 보였다. Map용 export(`/v1/service/exports/rest-areas`)는 자연키
    이관을 위해 따로 3일 겹침 창(`CURRENT_SET_WINDOW`)을 쓰며 이 조건과 무관하다. 전국주차장
    (`current_parking_conditions`)과 같은 규칙이다.
    """
    generation = select(ForestCollectionState.last_success_at).where(
        ForestCollectionState.source == REST_AREA_SOURCE,
    ).scalar_subquery()
    return [RestAreaReference.source == REST_AREA_SOURCE, RestAreaReference.last_seen_at == generation]


def place_queries(requested, coordinate_conditions, include_unlocated, has_bounds, now, limit):
    specs = {
        "fuel_station": (FuelStation, "id source name longitude latitude address brand_name brand_code phone is_self is_24h has_carwash has_maintenance has_cvs is_kpetro is_electronic last_seen_at", (FuelStation.last_seen_at.desc(), FuelStation.id.desc())),
        "rail_station": (RailStationReference, "id source station_name longitude latitude rail_operator_name operating_line_name station_phone_number station_type road_address lot_address last_seen_at", (RailStationReference.last_seen_at.desc(), RailStationReference.id.desc())),
        "ferry_port": (FerryPort, "id source port_id port_name longitude latitude location_source location_point_count last_seen_at", (FerryPort.last_seen_at.desc(), FerryPort.id.desc())),
        "bus_terminal": (BusTerminalReference, "id source terminal_id terminal_name city_name longitude latitude service_type location_source last_seen_at", (BusTerminalReference.last_seen_at.desc(), BusTerminalReference.id.desc())),
        "public_parking_lot": (PublicParkingLot, "id source provider_id name longitude latitude road_address land_address phone capacity fee_info last_seen_at", (PublicParkingLot.id,)),
        "rest_area": (RestAreaReference, "id source name longitude latitude direction route_name phone_number has_gas_station has_lpg_station has_ev_charger last_seen_at", (RestAreaReference.name, RestAreaReference.id)),
        "highway_incident": (HighwayIncidentSnapshot, "id source identity_key point_name incident_type longitude latitude route_no route_name process_status direction message collected_at observed_at", (HighwayIncidentSnapshot.observed_at.desc(), HighwayIncidentSnapshot.id.desc())),
    }
    plans = {}
    for kind in requested:
        if kind not in specs:
            continue
        model, names, order = specs[kind]
        columns = [getattr(model, name) for name in names.split()]
        if kind == "rest_area":
            # 여러 종류를 한 번에 읽을 때에도 승인된 두 키만 조회한다. 숫자를 문자열로 바꾸지 않는다.
            columns.append(func.json_build_object(*[part for key in REST_AREA_HOUR_KEYS
                for part in (key, model.raw_item_json[key])]).label("raw_item_json"))
        elif kind == "rail_station":
            columns.append(func.json_build_object(*[part for key in RAIL_FACILITY_KEYS
                for part in (key, model.raw_item_json[key].as_string())]).label("raw_item_json"))
        elif kind in {"ferry_port", "bus_terminal"}:
            columns.append(func.json_build_object("_manual_location", func.json_build_object(
                "revision", model.raw_item_json["_manual_location"]["revision"])).label("raw_item_json"))
        conditions = coordinate_conditions(model)
        statement = select(*columns)
        if kind == "ferry_port" and (not include_unlocated or has_bounds):
            conditions.append(or_(model.location_source.is_(None), model.location_source != "data_go_kr_port_guideline"))
        if kind == "highway_incident":
            # 마지막 확인이 24시간 안인 사건마다 최신 상태 행 하나(사건 행 `last_seen_at` 인덱스로 고른다, ADR-020).
            statement = current_incidents(names.split(), since=now - MAP_INCIDENT_WINDOW, until=now)
        plans[kind] = (statement.where(*conditions), order, limit)
    return plans


async def read_place_plans(session, plans):
    arms, dates = [], {}
    for kind, (query, order, limit) in plans.items():
        bounded = query.add_columns(func.row_number().over(order_by=order).label("_position")).order_by(*order).limit(limit).subquery()
        fields = [column for column in bounded.c if column.key != "_position"]
        dates[kind] = [column.key for column in fields if isinstance(column.type, DateTime)]
        body = func.json_build_object(*[part for column in fields for part in (column.key, column)])
        items = select(func.coalesce(func.json_agg(aggregate_order_by(body, bounded.c._position)),
                                     cast(literal("[]"), JSON))).select_from(bounded).scalar_subquery()
        total = select(func.count()).select_from(query.subquery()).scalar_subquery()
        arms.append(select(literal(kind).label("kind"), total.label("total"), items.label("items")))
    result = {}
    if arms:
        for kind, total, items in (await session.execute(union_all(*arms))).all():
            for row in items:
                for key in dates[kind]:
                    if row[key] is not None:
                        row[key] = datetime.fromisoformat(row[key])
            result[kind] = (int(total), [SimpleNamespace(**row) for row in items])
    return result


def _distinct_index_sources(source):
    # source 선두 B-tree에서 중복 이력을 훑지 않고 다음 서로 다른 값으로 건너뛴다.
    walk = select(source).where(source.is_not(None)).order_by(source).limit(1).cte(
        "place_incident_sources", recursive=True,
    )
    following = select(source).where(source > walk.c.source).order_by(source).limit(1).correlate(walk)
    walk = walk.union_all(select(following.scalar_subquery().label("source"))
                         .select_from(walk).where(walk.c.source.is_not(None)))
    values = select(walk.c.source).where(walk.c.source.is_not(None))
    if source.nullable:
        # NOT NULL인 현재 돌발 모델에는 추가 탐색이 없다. nullable 입력도 DISTINCT와 같다.
        values = values.union_all(select(source).where(source.is_(None)).limit(1))
    return values


async def place_sources(session, requested, models):
    postgres = session.get_bind().dialect.name == "postgresql"
    queries = [_distinct_index_sources(models[kind].__table__.c.source)
               if postgres and kind == "highway_incident" else select(models[kind].source)
               for kind in requested]
    union = union_all(*queries).subquery()
    return set((await session.scalars(select(union.c.source).distinct())).all())
