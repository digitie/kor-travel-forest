"""저장된 KRIC 시간표를 여행자에게 제공한다. KRIC 네트워크 요청은 하지 않는다."""
from datetime import timedelta
import re

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import now_utc, to_seoul
from app.models import KricStationCode, KricTimetableAttempt, KricTimetableSnapshot, RailServiceDay, RailStationReference
from app.schemas import RailDepartureItem, RailTimetableItem, RailTimetableResponse
from app.services.kric_collection import aware

#: 공휴일 달력(`rail_service_days`)의 운행 요일을 믿는 확인 나이 상한. 넘으면 날짜로 요일을 정하지 않는다.
CALENDAR_MAX_AGE = timedelta(hours=48)
SATURDAY_DAY = "7"
HOLIDAY_DAY = "9"
HOLIDAY_FALLBACK_DESCRIPTION = (
    "달력상 토요일의 KRIC 자료가 없을 때 참고용 휴일표를 허용한다. 기본값은 false다. "
    "served_day_code와 day_fallback을 확인해 첫차·막차·전체표에 대체 사실을 표시하는 소비자만 true로 요청한다. "
    "요일 직접 선택에는 적용하지 않으며 대체표로 다음 열차를 계산하지 않는다."
)


def _holiday_reference(
    saturday_attempt: KricTimetableAttempt | None,
    holiday: KricTimetableSnapshot | None,
    holiday_attempt: KricTimetableAttempt | None,
) -> bool:
    """KRIC 빈 응답에만 같은 역의 KRIC 휴일표를 참고용으로 허용한다. 부산교통공사는 별도 원천이다."""
    return (
        saturday_attempt is not None and saturday_attempt.provider == "kric" and saturday_attempt.outcome == "no_data"
        and holiday is not None and bool(holiday.items_json)
        and (holiday_attempt is None or holiday_attempt.provider == "kric")
        and not any(row.get("provider_operation") == "humetro/stationtime" for row in holiday.items_json)
    )


def can_show_next(basis: str, item: RailTimetableItem) -> bool:
    # 토요일 자료가 없다는 응답만으로 실제 토요일 운행 시각이 휴일과 같다고 볼 수 없다.
    return (basis == "calendar" and item.status == "stored" and item.day_fallback is None
            and not item.stale and item.collection_status in (None, "stored"))


def _clock_key(value):
    if not isinstance(value, str):
        return None
    match = re.fullmatch(r"([0-2][0-9]):([0-5][0-9])", value)
    return match[1] + match[2] + "00" if match else value if re.fullmatch(r"[0-2][0-9][0-5][0-9][0-5][0-9]", value) else None


def upcoming_clock(value, current_clock: str) -> str | None:
    """`current_clock`(HHMMSS) 이후의 다음 열차로 보여도 되는 출발 시각 키. 아니면 None.

    날짜가 없는 계획 시각은 같은 한국 날짜의 05~23시 범위만 다음 열차로 표시한다. 원문이 확정 범위 밖이면 전체
    시간표에는 남기되 다음 열차로 추정하지 않는다. 공개 시간표와 service export가 같은 규칙을 쓴다.
    """
    key = _clock_key(value)
    if key is not None and "05" <= key[:2] <= "23" and key[2:4] < "60" and key[4:] < "60" and key >= current_clock:
        return key
    return None


async def stored_rail_timetables(
    session: AsyncSession, places: list[RailStationReference], day_code: str | None, *,
    summary_only: bool = False, station_codes: list[KricStationCode] | None = None,
    from_calendar: bool = False, allow_holiday_fallback: bool = False,
) -> RailTimetableResponse:
    now = now_utc()
    local = to_seoul(now)
    basis = "selected_period"
    if day_code is None:
        # 0~4시의 00시 표기는 전일 운행의 연장인지 확인되지 않았다. 날짜를 추정하지 않는다.
        if local.hour < 5:
            basis = "overnight_unresolved"
        else:
            calendar = await session.get(RailServiceDay, local.date())
            if calendar is None or now - aware(calendar.verified_at) > CALENDAR_MAX_AGE:
                basis = "calendar_unavailable"
            else:
                basis = "calendar"
                day_code = calendar.day_code
                from_calendar = True
    active = KricStationCode.active.is_(True)
    line_key = tuple_(KricStationCode.operator_code, KricStationCode.line_code)
    if station_codes is None:
        place_ids = [place.id for place in places]
        query = select(*KricStationCode.__table__.columns).where(active)
        if day_code is None:
            query = query.where(KricStationCode.rail_station_id.in_(place_ids))
        else:
            # 연결 코드와 행선지 이름을 한 번에 읽어 대량 marker의 고정 SQL 수를 유지한다.
            lines = select(KricStationCode.operator_code, KricStationCode.line_code).where(
                active, KricStationCode.rail_station_id.in_(place_ids),
            ).correlate(None)
            query = query.where(line_key.in_(lines))
        codes = (await session.execute(query)).all() if place_ids else []
        linked = {row.rail_station_id: row for row in codes if row.rail_station_id is not None}
    else:
        lines = sorted({(code.operator_code, code.line_code) for code in station_codes})
        query = select(
            KricStationCode.operator_code, KricStationCode.line_code,
            KricStationCode.station_code, KricStationCode.station_name,
        ).where(active, line_key.in_(lines))
        codes = (await session.execute(query)).all() if lines and day_code is not None else []
        linked = {}
    names = {(row.operator_code, row.line_code, row.station_code): row.station_name for row in codes}
    # 공식 코드 카탈로그는 자체 역명을 갖는다. 위치파일 FK가 없어도 시간표를 읽는다.
    targets = [(place.id, linked.get(place.id), place.station_name or "이름 없는 역", place.operating_line_name) for place in places]
    if station_codes is not None:
        targets = [(None, code, code.station_name, code.line_name) for code in station_codes]
    station_ids = [code.id for _, code, _, _ in targets if code is not None]
    # 오늘과 달력으로 확인한 미래 날짜만 대체한다. 직접 고른 요일은 그 요일의 저장본만 조회한다.
    allow_fallback = allow_holiday_fallback and from_calendar and day_code == SATURDAY_DAY
    read_days = (SATURDAY_DAY, HOLIDAY_DAY) if allow_fallback else (day_code,)
    snapshot_rows = {(row.station_id, row.day_code): row for row in (await session.scalars(select(KricTimetableSnapshot).where(
        KricTimetableSnapshot.station_id.in_(station_ids), KricTimetableSnapshot.day_code.in_(read_days),
    ))).all()} if station_ids and day_code is not None else {}
    attempt_rows = {(row.station_id, row.day_code): row for row in (await session.scalars(select(KricTimetableAttempt).where(
        KricTimetableAttempt.station_id.in_(station_ids), KricTimetableAttempt.day_code.in_(read_days),
    ))).all()} if station_ids and day_code is not None else {}
    result = []
    for place_id, code, station_name, line_name in targets:
        snapshot = snapshot_rows.get((code.id, day_code)) if code else None
        attempt = attempt_rows.get((code.id, day_code)) if code else None
        if allow_fallback and code is not None and snapshot is None:
            holiday = snapshot_rows.get((code.id, HOLIDAY_DAY))
            holiday_attempt = attempt_rows.get((code.id, HOLIDAY_DAY))
            if _holiday_reference(attempt, holiday, holiday_attempt):
                snapshot, attempt = holiday, holiday_attempt
        item = RailTimetableItem(place_id=place_id, code_id=code.id if code else None, station_name=station_name,
            line_name=line_name, status="unlinked" if not code else "day_unresolved" if day_code is None else "stored" if snapshot else "not_collected")
        if attempt:
            item.collection_status = attempt.outcome
            item.last_attempt_at = aware(attempt.attempted_at)
        if snapshot and code:
            item.served_day_code = snapshot.day_code
            if snapshot.day_code != day_code:
                item.day_fallback = "saturday_uses_holiday"
            item.collected_at = aware(snapshot.collected_at)
            item.stale = now - item.collected_at > timedelta(hours=24)
            item.departure_count = len(snapshot.items_json)
            humetro = bool(snapshot.items_json) and all(row.get("provider_operation") == "humetro/stationtime" for row in snapshot.items_json)
            item.source_name = "부산교통공사" if humetro else "KRIC"
            item.time_precision = "minute" if humetro else None
            def departure(row):
                return RailDepartureItem(train_number=row.get("train_number"),
                    departure_time=row.get("departure_time"), arrival_time=row.get("arrival_time"),
                    origin_name=names.get((code.operator_code, code.line_code, row.get("origin_station_code"))),
                    destination_name=names.get((code.operator_code, code.line_code, row.get("terminal_station_code"))) or (row.get("destination_name") if humetro else None))
            if not summary_only:
                item.items = sorted((departure(row) for row in snapshot.items_json), key=lambda row: row.departure_time or "999999")
            if can_show_next(basis, item):
                current_clock = local.strftime("%H%M%S")
                upcoming = sorted((row for row in snapshot.items_json
                    if upcoming_clock(row.get("departure_time"), current_clock) is not None),
                    key=lambda row: _clock_key(row["departure_time"]))
                item.next_departure = departure(upcoming[0]) if upcoming else None
                if not summary_only:
                    item.upcoming_departures = [departure(row) for row in upcoming[:12]]
        result.append(item)
    return RailTimetableResponse(generated_at=now, day_code=day_code, basis=basis, items=result)
