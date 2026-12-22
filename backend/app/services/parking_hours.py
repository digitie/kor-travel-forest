"""전국주차장 운영 요일과 저장된 공휴일 분류를 공용 운영시간 판정에 연결한다."""
from datetime import date, datetime, timedelta
from typing import Literal

from kortravelcommon.opening_hours import SpecialOpeningDay, from_day_groups, today_summary, weekly_rows
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import serialize_utc, to_seoul
from app.models import RailServiceDay
from app.schemas import ParkingHoursSummary, PublicParkingItem
from app.services.rail_timetable import CALENDAR_MAX_AGE

DayClass = Literal["weekday", "saturday", "holiday"]
_GROUPS: dict[str, DayClass] = {"평일": "weekday", "토요일": "saturday", "공휴일": "holiday"}


async def parking_date_classes(session: AsyncSession, at: datetime) -> dict[date, DayClass]:
    """수집기가 KASI 정상 응답으로만 만든 달력에서 오늘과 전날만 읽는다."""
    today = to_seoul(at).date()
    days = await session.scalars(select(RailServiceDay).where(
        RailServiceDay.service_date.in_((today - timedelta(days=1), today)),
    ))
    classes: dict[date, DayClass] = {}
    for row in days:
        day = row.service_date
        if not timedelta(0) <= at - serialize_utc(row.verified_at) <= CALENDAR_MAX_AGE:
            continue
        # 9는 일요일과 공휴일을 합친 코드다. 일요일이면 공휴일 여부를 알 수 없다.
        if row.day_code == "9" and day.weekday() != 6:
            classes[day] = "holiday"
        elif row.day_code == "7" and day.weekday() == 5:
            classes[day] = "saturday"
        elif row.day_code == "8" and day.weekday() < 5:
            classes[day] = "weekday"
    return classes


def parking_hours_summary(
    item: PublicParkingItem, at: datetime, classes: dict[date, DayClass],
) -> ParkingHoursSummary:
    """운영 요일이 명시된 경우에만 해당 묶음을 사용한다. 원문 여섯 칸은 응답에 그대로 둔다."""
    labels = {token.strip() for token in (item.operating_days or "").split("+")}
    declared = labels <= _GROUPS.keys()
    pairs = item.opening_hours.model_dump()
    closed = set()
    for label, group in _GROUPS.items():
        if declared and label in labels:
            continue
        start, end = f"{group}_open", f"{group}_close"
        # 명시적 운영 요일에서 제외되고 시각도 없는 경우만 휴무다. 누락·상충은 미확정이다.
        if declared and not pairs[start] and not pairs[end]:
            closed.add(group)
        # 상충하는 쌍은 구간으로 인정하지 않되 한쪽 시각은 남긴다. 전날 분류가
        # 빠져도 공용 판정기가 미완성 자료와 명시적인 휴무를 구분해야 한다.
        if pairs[start]:
            pairs[end] = None

    hours = from_day_groups(source_text=item.operating_days, **pairs)
    week = weekly_rows(hours)
    for row in week:
        group = {0: None, 6: "saturday"}.get(row["day"], "weekday")
        if group in closed and row["text"] == "정보 없음":
            row["text"] = "휴무"
    day = to_seoul(at).date()
    yesterday = day - timedelta(days=1)
    previous = classes.get(yesterday)
    if previous in closed:
        # 전날에 시작한 영업만 배제한다. 오늘을 예외일로 덮으면 전날 야간 영업까지 잘린다.
        hours.special_days.append(SpecialOpeningDay(date=yesterday, is_closed=True))
    today = today_summary(hours, at, date_classes=classes)
    if classes.get(day) in closed:
        if today["text"] == "정보 없음":
            today["text"] = "휴무"
        # 전날 일정이 확인되지 않으면 넘어온 영업을 배제할 수 없다.
        if today["status"] == "unknown" and previous and (
            previous in closed or hours.day_groups.span(previous) is not None
        ):
            today["status"] = "closed"
    return ParkingHoursSummary(as_of=at, today=today, week=week)
