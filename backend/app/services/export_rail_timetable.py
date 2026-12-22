"""도시철도 역 상세 service export(ADR-013 내부 채널): 하루 예정 시간표를 행선지별로 묶고 다음 열차를 붙인다.

키는 `/v1/service/exports/rail-stations`의 `natural_key`(= `rail_station_references.identity_key`)다. 도시철도(KRIC 공개
파일)는 `운영기관|노선|역번호|역명`, 일반철도·KTX는 `kric_general_portal:<역 id>`이다. 시간표는 공개
`/v1/forest/rail/timetables`와 같은 `stored_rail_timetables`(저장된 KRIC 시간표, 원천 조회 없음)이고 다음 열차 규칙도
같은 `upcoming_clock`이다.

일반철도는 역 하나의 출발 안내판이 없다. TAGO 열차정보는 출발역·도착역 쌍(`/v1/forest/rail/general/timetable`)으로만
조회되고 그 결과도 요청 때 제공기관을 부르는 경로라, 이 export는 일반철도 키에 404 `RAIL_STATION_TIMETABLE_UNSUPPORTED`를 낸다.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.export_guard import ExportDeadlineRoute
from app.core.problems import coded_not_found
from app.core.time_utils import now_utc, to_seoul
from app.models import RailServiceDay, RailStationReference, ReferenceExportState
from app.schemas import (
    ExportRailDestinationGroup, RailDepartureItem, RailStationTimetableExport, RailTimetableItem,
    RailTimetableResponse, ServiceExportMeta,
)
from app.services.export_price_history import _response, history_statement_deadline
from app.services.general_rail_reference import KRIC_GENERAL_SCOPE, KRIC_GENERAL_SOURCE
from app.services.kric_collection import aware
from app.services.rail_maritime_collection import KRIC_FILE_SOURCE
from app.services.rail_timetable import (
    CALENDAR_MAX_AGE, HOLIDAY_FALLBACK_DESCRIPTION, _clock_key, can_show_next, stored_rail_timetables, upcoming_clock,
)

#: 이 경로 transaction의 문장별 서버 상한(밀리초). 역 1곳의 유니크 인덱스 조회와 저장 시간표 1행이다.
RAIL_STATEMENT_TIMEOUT_MS = 5_000
RAIL_TIMEOUT_DETAIL = "역 시간표 조회가 제시간에 끝나지 않았습니다. 잠시 후 다시 조회하세요."
#: 행선지마다 붙이는 다음 예정 수.
NEXT_PER_GROUP = 3
#: 오늘이 아닌 날짜는 공휴일 달력이 있는 범위(수집이 오늘부터 32일을 저장한다)만 받는다.
MAX_FUTURE_DAYS = 31
GENERAL_RAIL_PREFIX = KRIC_GENERAL_SOURCE + ":"
#: `/rail-stations` export의 승인 head(`export_references.reference_specs`의 rail-station spec과 같은 kind·scope).
RAIL_REFERENCE_KIND = "rail-station"
KRIC_FILE_SCOPE = "nationwide"

#: 404 problem의 가산 `code`. 인증 실패 404에는 code가 없다.
RAIL_STATION_NOT_FOUND = "RAIL_STATION_NOT_FOUND"
RAIL_STATION_TIMETABLE_UNSUPPORTED = "RAIL_STATION_TIMETABLE_UNSUPPORTED"
_NOT_FOUND_DETAILS = {
    RAIL_STATION_NOT_FOUND: "철도역 export 키를 찾을 수 없습니다.",
    RAIL_STATION_TIMETABLE_UNSUPPORTED: "일반철도·KTX 역은 역 하나의 시간표를 제공하지 않습니다(출발·도착역 쌍으로만 조회됩니다).",
}


async def _published(session: AsyncSession, scope: str, station_id: int) -> bool:
    """`/rail-stations` export와 같은 승인 head(`reference_export_states`, kind=rail-station)의 membership에 있는가."""
    head = await session.get(ReferenceExportState, (RAIL_REFERENCE_KIND, scope))
    return head is not None and station_id in set(head.member_ids or ())


class RailStationMissing(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _row_clock(row: RailDepartureItem) -> str:
    return _clock_key(row.departure_time or row.arrival_time) or "999999"


def _groups(item: RailTimetableItem, current_clock: str | None) -> list[ExportRailDestinationGroup]:
    """관리 화면 `metroDestinationGroups`와 같은 행선지 묶음. `current_clock`이 None이면 다음 열차를 붙이지 않는다."""
    grouped: dict[str | None, list[RailDepartureItem]] = {}
    for row in item.items:
        grouped.setdefault(row.destination_name or None, []).append(row)
    groups = []
    for name, rows in grouped.items():
        rows.sort(key=_row_clock)
        timed = [row for row in rows if _clock_key(row.departure_time or row.arrival_time) is not None]
        groups.append(ExportRailDestinationGroup(
            destination_name=name,
            arrival_only=all(not row.departure_time for row in rows) and any(row.arrival_time for row in rows),
            first_time=(timed[0].departure_time or timed[0].arrival_time) if timed else None,
            last_time=(timed[-1].departure_time or timed[-1].arrival_time) if timed else None,
            next_departures=[] if current_clock is None else [
                row for row in rows if upcoming_clock(row.departure_time, current_clock) is not None
            ][:NEXT_PER_GROUP],
            departures=rows,
        ))
    groups.sort(key=lambda group: (_row_clock(group.departures[0]), group.destination_name or "￿"))
    return groups


def build_rail_page(
    identity_key: str, service_date: date, response: RailTimetableResponse, direction: str | None,
) -> RailStationTimetableExport:
    item = response.items[0]
    available = can_show_next(response.basis, item)
    groups = _groups(item, to_seoul(response.generated_at).strftime("%H%M%S") if available else None)
    if direction is not None:
        groups = [group for group in groups if group.destination_name == direction]
    # 시간표가 없는 상태(not_collected·unlinked·day_unresolved)는 원천 실패가 아니다 — 이유는 `status`가 말한다.
    status = "stale" if item.status == "stored" and item.stale else "ok"
    return RailStationTimetableExport(
        meta=ServiceExportMeta(generated_at=now_utc(), source_collected_at=item.collected_at, source_status=status,
                               item_count=sum(len(group.departures) for group in groups)),
        identity_key=identity_key, station_name=item.station_name, line_name=item.line_name,
        service_date=service_date, day_code=response.day_code, basis=response.basis, status=item.status,
        collection_status=item.collection_status, last_attempt_at=item.last_attempt_at, collected_at=item.collected_at,
        stale=item.stale, source_name=item.source_name, time_precision=item.time_precision,
        served_day_code=item.served_day_code, day_fallback=item.day_fallback,
        next_departures_available=available, groups=groups,
    )


async def read_station_timetable(
    session: AsyncSession, identity_key: str, service_date: date | None, direction: str | None,
    *, allow_holiday_fallback: bool = False,
) -> RailStationTimetableExport:
    if session.bind.dialect.name == "postgresql":
        await session.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        await session.execute(text(f"SET LOCAL statement_timeout = {int(RAIL_STATEMENT_TIMEOUT_MS)}"))
    if identity_key.startswith(GENERAL_RAIL_PREFIX):
        known = await session.scalar(select(RailStationReference.id).where(
            RailStationReference.source == KRIC_GENERAL_SOURCE, RailStationReference.identity_key == identity_key))
        published = known is not None and await _published(session, KRIC_GENERAL_SCOPE, known)
        raise RailStationMissing(RAIL_STATION_TIMETABLE_UNSUPPORTED if published else RAIL_STATION_NOT_FOUND)
    place = await session.scalar(select(RailStationReference).where(
        RailStationReference.source == KRIC_FILE_SOURCE, RailStationReference.identity_key == identity_key))
    # 철도역 export가 지금 내는 집합(승인 head의 membership)에 없는 역은 모르는 키로 본다.
    if place is None or not await _published(session, KRIC_FILE_SCOPE, place.id):
        raise RailStationMissing(RAIL_STATION_NOT_FOUND)
    now = now_utc()
    today = to_seoul(now).date()
    day = service_date or today
    if day == today:
        # 오늘: 공개 시간표와 같은 달력 판정(0~4시 미확정·달력 없음 포함)과 다음 열차.
        response = await stored_rail_timetables(session, [place], None, allow_holiday_fallback=allow_holiday_fallback)
    else:
        calendar = await session.get(RailServiceDay, day)
        if calendar is not None and now - aware(calendar.verified_at) <= CALENDAR_MAX_AGE:
            response = await stored_rail_timetables(
                session, [place], calendar.day_code, from_calendar=True, allow_holiday_fallback=allow_holiday_fallback,
            )
        else:
            # 그 날짜의 운행 요일을 정하지 못했다. 다른 요일 시간표를 추정해 내지 않는다.
            response = RailTimetableResponse(generated_at=now, day_code=None, basis="calendar_unavailable", items=[
                RailTimetableItem(place_id=place.id, station_name=place.station_name or "이름 없는 역",
                                  line_name=place.operating_line_name, status="day_unresolved"),
            ])
    return build_rail_page(identity_key, day, response, direction)


def build_rail_timetable_router(get_db: Callable[..., AsyncIterator[AsyncSession]]) -> APIRouter:
    # 상위 service router의 token/peer Depends를 그대로 상속한다. handler 전체 상한(25초)은 다른 export와 같다.
    router = APIRouter(route_class=ExportDeadlineRoute)

    @router.get(
        "/rail-stations/{identity_key:path}/timetable", response_model=RailStationTimetableExport,
        responses={200: {"headers": {
            "ETag": {"schema": {"type": "string"}, "description": "시간표·다음 열차의 weak ETag(meta.generated_at 제외)"},
            "Content-Encoding": {"schema": {"type": "string"}, "description": "요청 시 gzip 지원"},
        }}, 304: {"description": "같은 시간표·다음 열차"}, 404: {}, 422: {}, 503: {}},
    )
    async def rail_station_timetable_export(
        request: Request,
        identity_key: str = Path(min_length=1, max_length=400, description=(
            "`/rail-stations` export의 natural_key. URL 인코딩해서 보낸다(`|`는 그대로 둬도 된다)")),
        service_date: date | None = Query(default=None, alias="date", description=(
            "한국(KST) 운행 날짜 YYYY-MM-DD. 생략하면 오늘. 오늘부터 31일 뒤까지(그 밖은 422)")),
        direction: str | None = Query(default=None, min_length=1, max_length=160, description=(
            "행선지(종착역) 이름 하나로 groups를 거른다. 응답 groups[].destination_name 값을 그대로 쓴다")),
        allow_holiday_fallback: bool = Query(default=False, description=HOLIDAY_FALLBACK_DESCRIPTION),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """도시철도 역의 하루 예정 시간표(행선지별)와 다음 열차. 실시간 도착 정보가 아니다.

        404 problem의 `code`: `RAIL_STATION_NOT_FOUND`(모르는 키), `RAIL_STATION_TIMETABLE_UNSUPPORTED`(일반철도·KTX 키).
        저장 시간표가 없거나 연결 코드가 없으면 200이고 `status`(not_collected·unlinked·day_unresolved)로 알린다.
        문장 상한(5초) 초과는 503 `EXPORT_QUERY_TIMEOUT`.
        """
        if service_date is not None:
            today = to_seoul(now_utc()).date()
            if not today <= service_date <= today + timedelta(days=MAX_FUTURE_DAYS):
                raise HTTPException(422, f"date는 오늘(KST)부터 {MAX_FUTURE_DAYS}일 뒤까지여야 합니다.")
        try:
            async with history_statement_deadline(session, request, label="rail timetable", detail=RAIL_TIMEOUT_DETAIL):
                page = await read_station_timetable(
                    session, identity_key, service_date, direction, allow_holiday_fallback=allow_holiday_fallback,
                )
        except RailStationMissing as exc:
            await session.rollback()
            return coded_not_found(request, exc.code, _NOT_FOUND_DETAILS[exc.code])
        await session.rollback()
        return _response(page, request, cursor_epoch=None, cursor_revision=None)

    return router
