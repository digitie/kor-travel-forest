"""국립공원공단 자료 가운데 이미 있는 탐방로, 시설, 국립공원에 붙이는 것.

| 자료 | 붙이는 곳 |
|---|---|
| 탐방로 통제(15179686), 탐방코스(15179682), 탐방로 구간(15179646) | 탐방로. 통제 공지와, 탐방로를 찾지 못한 통제와 탐방코스는 국립공원 |
| 야영장·대피소(15179676), 예약시설(15165126) | 야영장, 대피소 |
| 탐방안내소(15179680) | 탐방안내소 |
| 개요(15179630) | 국립공원 |

**통제 자료는 지금의 통제 여부가 아니다.** 지난 해의 통제 이력, 공지, 계획이 섞여 있다. 통제 기간은 `11월~12월 (29일)` 같은 글이고 시작과 끝 날짜가
없다. 그래서 날짜로 바꾸지 않고 글 그대로 `period_basis`(무엇을 적은 것인지)와 함께 낸다. `지금 열림`이나 `지금 통제 중`으로 읽히는 값은 만들지 않는다.
적힌 날짜는 보여 줄 순서를 정할 때만 읽는다(`control_time`). 새 통제가 막히지 않게, 짝이 크게 줄거나 번호가 바뀌어도 저장하고 알리기만 한다(`always_stored`).

**탐방로에 붙이는 규칙.** 같은 국립공원 안에서만 본다. 지점 이름을 `~`로 나눠 순서대로 견준다. 거꾸로 적은 것도 같은 길이다.

- 지점이 코스 이름과 모두 같으면 `name`.
- 코스 이름이나 상세구간 안에 이어진 그대로 들어 있으면 `section`. 가운데 지점이 하나라도 다르면 붙이지 않는다.

탐방코스는 `문장대1코스`처럼 지점이 없는 이름이 많다. 이름이 같은 탐방로가 하나뿐일 때만 탐방로에 붙이고 나머지는 국립공원에 붙인다.
통제 이력과 계획은 탐방로를 찾지 못하면 `trail_unknown`으로 국립공원에 붙인다. 탐방로 구간은 붙이지 않고 수만 센다.

**시설에 붙이는 규칙.** 같은 국립공원, 같은 종류에서 이름이 같은 시설이 하나뿐일 때만 붙인다. 원천마다 `백무동`, `백무동 야영장`, `달궁자동차1`처럼 다르게 적어
시설 종류와 `자동차`를 뺀 이름으로 견준다.
"""

from __future__ import annotations

import contextlib
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from datetime import datetime, timedelta
from functools import partial
from typing import Any, Literal, NamedTuple

from app.services.provider_files import fetch_knps_rows, fetch_knps_table, sido_of
from app.services.source_feature_types import Link, LinkRow, SelectContext, Selection, SourceFeatureRecord, Supplement
from app.services.source_rows import Table, amount, grouped, number, record, select_groups, select_rows, text

TRAILS, AREAS, CAMPGROUNDS, SHELTERS, CENTERS = (
    "knps_trails", "knps_protected_areas", "knps_campgrounds", "knps_shelters", "knps_visitor_centers")
CONTROLS = "knps_trail_controls"
NOTICE = "공지"
#: 공원사무소 코드 → 국립공원. 뒷자리는 한 공원을 나눠 맡은 사무소다. 태백산과 팔공산은 시설과 탐방로 자료에 없다.
PARK_BY_OFFICE = {
    "101": "지리산", "102": "지리산", "103": "지리산", "201": "계룡산", "301": "한려해상", "401": "설악산", "501": "속리산", "601": "내장산",
    "602": "내장산", "701": "가야산", "801": "덕유산", "901": "오대산", "1001": "주왕산", "1101": "태안해안", "1201": "다도해해상",
    "1202": "다도해해상", "1301": "치악산", "1401": "월악산", "1501": "북한산", "1502": "북한산", "1601": "소백산", "1602": "소백산",
    "1701": "월출산", "1801": "변산반도", "1901": "경주", "2001": "한라산", "2101": "무등산",
}
_PARKS = frozenset(PARK_BY_OFFICE.values())
#: 길의 상태를 적은 말. 이름이 아니다.
_STATE = re.compile(r"\((?:미조성|편도|왕복|순환)\)")
_COURSE_SUFFIX = re.compile(r"(?:탐방로|코스|구간)$")
_FACILITY_KIND = re.compile(r"탐방안내소|탐방지원센터|야영장|대피소")

fetch_trail_controls = partial(fetch_knps_rows, name="trail_controls")
fetch_visit_courses = partial(fetch_knps_rows, name="visit_courses")
fetch_trail_sections = partial(fetch_knps_rows, name="trail_sections")
fetch_camp_shelters = partial(fetch_knps_rows, name="camp_shelters")
fetch_visitor_offices = partial(fetch_knps_rows, name="visitor_centers")
fetch_park_overviews = partial(fetch_knps_rows, name="park_overviews")
fetch_reservation_units = partial(fetch_knps_table, key="knps_reservation_units")


# 고르기 --------------------------------------------------------------------------------------------------------------


def _each(key: str, name: str, attributes: Callable[[Mapping[str, Any]], dict[str, Any]], **values: str) -> Callable[..., Selection]:
    """행마다 항목 하나를 만드는 고르기 함수. `values`는 항목의 열 → 원천 열이다."""
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        found = {column: text(row, source) for column, source in values.items()}
        return record(row, text(row, key), text(row, name), {"park_name": text(row, "parkName"), **attributes(row)},
                      region_name=sido_of(found.get("address")), **found)

    def select(table: Table, _context: SelectContext | None = None) -> Selection:
        return select_rows(table.rows, build)

    return select


select_trail_controls = _each("eventId", "displayName", lambda row: {
    "record_type": text(row, "recordType"), "reference_year": number(row, "referenceYear"),
    "reason": text(row, "displayReason"), "category": text(row, "eventCategory"),
    "period_basis": text(row, "periodBasis"), "period_text": text(row, "periodText")})
select_visit_courses = _each("courseId", "courseName", lambda row: {
    "category": text(row, "category"), "difficulty": text(row, "difficulty"),
    "distance_km": number(row, "distanceKm"), "distance_type": text(row, "distanceType"),
    "duration_minutes": number(row, "durationMinutes"), "transport": text(row, "transport")})
select_trail_sections = _each("recordId", "sectionName", lambda row: {
    "reference_date": text(row, "asOf"), "begin_name": text(row, "startName"), "end_name": text(row, "endName"),
    "length_km": number(row, "lengthKm"), "width_min_m": number(row, "widthMinM"), "width_max_m": number(row, "widthMaxM")})
select_camp_shelters = _each("recordId", "facilityName", lambda row: {
    "reference_date": text(row, "asOf"), "facility_type": text(row, "facilityType"), "established_year": number(row, "establishedYear"),
    "capacity": number(row, "capacity"), "capacity_unit": text(row, "capacityUnit")}, address="address")
select_visitor_offices = _each("recordId", "facilityName", lambda row: {
    "reference_date": text(row, "asOf"), "facility_type": text(row, "facilityType"), "office": text(row, "office")}, address="address")
#: 명소 수, 시설 수, 탐방객 수. 탐방객 통계는 `visitor_year`의 값이다.
_OVERVIEW_NUMBERS = {"area_km2": "areaKm2", "visitor_year": "year", "peak_month": "peakMonth", "quiet_month": "quietMonth", "trail_km": "trailKm"}
_OVERVIEW_COUNTS = {
    "annual_visitors": "annualVisitors", "peak_daily_visitors": "peakAvgDailyVisitors", "quiet_daily_visitors": "quietAvgDailyVisitors",
    "scenic_site_count": "scenicSites", "trail_section_count": "trailSections", "nature_trail_count": "natureTrails", "parking_lot_count": "parkingLots",
    "parking_space_count": "parkingSpaces", "visitor_center_count": "visitorInfoOffices", "support_center_count": "visitorSupportCenters",
    "restroom_count": "restrooms"}
select_park_overviews = _each("parkId", "parkName", lambda row: {
    "reference_date": text(row, "asOf"), "designated_on": text(row, "designatedOn"), "designation_order": number(row, "designationOrder"),
    "regions": (text(row, "regions") or "").split("|"), **{name: number(row, key) for name, key in _OVERVIEW_NUMBERS.items()},
    **{name: amount(row, key) for name, key in _OVERVIEW_COUNTS.items()}})


def _reservation_unit(rows: Sequence[Mapping[str, Any]], reference_date: str | None) -> SourceFeatureRecord | None:
    """자리마다 한 행인 자료를 시설 하나로 모은다. 유형, 인원, 요금이 같은 자리는 수로 센다."""
    first = rows[0]
    park, name, address = (text(first, key) for key in ("국립공원명", "시설명", "주소"))
    kinds = Counter((text(row, "상세유형"), number(row, "기준인원"), amount(row, "주중요금(원)"), amount(row, "주말성수기요금(원)")) for row in rows)

    def notes(key: str) -> list[str]:
        return list(dict.fromkeys(value for row in rows if (value := text(row, key))))

    return record(rows, f"{park}::{name}" if park and name else None, name, {
        "reference_date": reference_date, "park_name": park, "facility_type": "야영장", "unit_count": len(rows),
        "units": [{"type": kind, "count": count, "capacity": people, "weekday_fee": weekday, "peak_fee": peak}
                  for (kind, people, weekday, peak), count in kinds.items()],
        "check_in_out": notes("입퇴실정보"), "conditions": notes("이용조건"), "amenities": notes("편의시설정보"),
    }, address=address, region_name=sido_of(address))


def select_reservation_units(table: Table, _context: SelectContext | None = None) -> Selection:
    return select_groups(grouped(table.rows, "국립공원명", "시설명"), lambda rows: _reservation_unit(rows, table.reference_date))


# 통제의 때 -----------------------------------------------------------------------------------------------------------

#: 끝나는 날을 적지 않은 공지는 올린 날부터 이만큼 지금의 것일 수 있다고 본다.
OPEN_ENDED = timedelta(days=30)


_RANGE = re.compile(r"[~∼～]|\s[-–—]\s|부터|종료\s*(?:일시|일|시각)?\s*[:：]?\s*(?=\d)")
#: `2026-08-31 03:00`, 띄어 쓴 `2027. 1. 5`, 해를 뺀 `02-28`.
_DATE = r"(?<!\d)(?:(\d{4,})\s*(?:[-/]|\.\s*))?(\d{1,2})\s*(?:[-/]|\.\s*)(\d{1,2})(?!\d)(?:\.?\s+(\d{1,2}):(\d{2}))?"
_WRITTEN_DATE = re.compile(_DATE)
#: `2026-09-05까지`나 `12월 통제 종료`. 바로 앞의 날짜가 끝이다.
_UNTIL = re.compile(rf"(?:{_DATE}|\d{{1,2}}월(?:\s*\d{{1,2}}일)?)\s*(?:까지|(?:통제\s*)?종료)")
#: `18:00`, `18:00까지`, `06:00 예정`. 다른 말이 더 있으면 끝을 모르는 것으로 둔다.
_ONLY_TIME = re.compile(r"\s*(\d{1,2}):(\d{2})\s*(?:까지|종료)?\s*(?:예정)?\s*")


class ControlTime(NamedTuple):
    """자료에 적힌 날짜로 본 때. 지금 통제하는지를 뜻하지 않는다."""

    timing: Literal["current", "unknown", "planned", "past"]
    #: 순서를 정하는 시각. 계획은 이를수록 앞이고 나머지는 늦을수록 앞이다.
    at: datetime

    @property
    def order(self) -> tuple[int, float]:
        ahead = self.timing == "planned"
        seconds = (self.at - datetime(1970, 1, 1)).total_seconds()
        return ("current", "unknown", "planned", "past").index(self.timing), seconds if ahead else -seconds


def _year(value: Any) -> int:
    """1900~2100의 정수만 해로 본다. 원천이 `202511`이나 `2025.5`를 적어도 한 행 때문에 상세 전체가 멈추면 안 된다."""
    if not isinstance(value, int) or not 1900 <= value <= 2100:
        raise ValueError("해를 읽지 못했습니다")
    return value


def _dates(text: str, year: Any) -> list[datetime]:
    """적힌 날짜들. 해가 없으면 `year`의 것으로 본다. 하나라도 읽지 못하면 ValueError다. `24:00`은 그날의 끝이다."""
    return [datetime(_year(int(found[1]) if found[1] else year), int(found[2]), int(found[3]),
                     *((23, 59) if found[4] == "24" else (int(found[4] or 0), int(found[5] or 0))))
            for found in _WRITTEN_DATE.finditer(text)]


def _begins(text: str, year: Any) -> datetime:
    """`2026-08-31 · 적용 시작 2026-08-31 03:00`처럼 올린 날과 시작을 함께 적는다. 늦은 쪽이 시작이다."""
    if dates := _dates(text, year):
        return max(dates)
    # `11월~12월`이나 `12~2월`의 앞쪽이다.
    return datetime(_year(year), _months(r"(?<!\d)(\d{1,2})월|^\s*(\d{1,2})\s*$", text)[0], 1)


def _ends(text: str, year: Any) -> datetime:
    """이 시각부터는 지난 것이다. 시각을 적지 않은 날은 그날까지, 달만 적었으면 그 달의 끝까지다."""
    if dates := _dates(text, year):
        end = max(dates)
        # `2026-08-10 09:00 ~ 18:00`이 남았으면 시각은 하루 가운데의 것이다. 그날까지로 본다.
        if (end.hour, end.minute) != (0, 0) and not _RANGE.search(text):
            return end
        return datetime(end.year, end.month, end.day) + timedelta(days=1)
    year, month = _year(year), _months(r"(?<!\d)(\d{1,2})월", text)[-1]
    return datetime(year + (month == 12), month % 12 + 1, 1)


def _months(pattern: str, text: str) -> list[int]:
    months = [int(next(filter(None, found.groups()))) for found in re.finditer(pattern, text)]
    if not months or not all(1 <= month <= 12 for month in months):
        raise ValueError("날짜가 없습니다")
    return months


def _read(parse: Callable[[str, Any], datetime], text: str, year: Any) -> datetime | None:
    with contextlib.suppress(ValueError, OverflowError):
        return parse(text, year)
    return None


def _written_span(period: str, year: Any) -> tuple[datetime | None, datetime | None, bool]:
    """적힌 기간의 처음, 끝, 기간으로 적었는지. 읽지 못한 것은 None이다."""
    begin, *rest = _RANGE.split(period, maxsplit=1)
    if not rest and ("까지" in period or "종료" in period):
        # `2026-09-05까지`는 끝이고, `별도 안내 시까지`나 `적용 종료 미정`은 끝을 적지 않은 것이다.
        until = _UNTIL.search(period)
        begin, rest = (period[:until.start()], [until[0]]) if until else (period, [""])
    start = _read(_begins, begin, year)
    if not rest:
        # 달 하나만 적었으면 그 달의 끝까지다.
        return start, None if _WRITTEN_DATE.search(period) else _read(_ends, period, year), False
    if start and (clock := _ONLY_TIME.fullmatch(rest[0])):
        # `2026-08-31 09:00 ~ 18:00`의 끝은 시작한 날의 시각이다. `22:00 ~ 06:00`이면 이튿날이다.
        hours, minutes = int(clock[1]), int(clock[2])
        if hours > 24 or minutes > 59:
            return start, None, True
        end = datetime(start.year, start.month, start.day) + timedelta(hours=hours, minutes=minutes)
        return start, end if end > start else end + timedelta(days=1), True
    end = _read(_ends, rest[0], start.year if start else year)
    if start and end and end <= start:
        # `2026-12-01 ~ 02-28`의 끝은 다음 해다. 해를 적고도 앞서면 잘못 적은 것이다.
        end = None if re.search(r"\d{4,}\s*[-./]", rest[0]) else _read(_ends, rest[0], start.year + 1)
    return start, end, True


def control_time(attributes: Mapping[str, Any], now: datetime) -> ControlTime:
    """통제 자료 한 건의 때. `now`는 한국 시각이고 시간대가 없다. 어떤 값이 와도 예외를 내지 않는다.

    모르는 것을 지난 것으로 넘기지 않는다. 기간인데 끝이 없거나 읽지 못하면 `current`, 날짜를 아예 읽지 못하면 `unknown`이다. 기간을 비운 이력만 해를 보고
    지난 것으로 넘긴다.
    """
    period, year = str(attributes.get("period_text") or ""), None
    with contextlib.suppress(ValueError):
        year = _year(attributes.get("reference_year"))
    start, end, ranged = _written_span(period, year)
    at = start or end or datetime(year or 1970, 1, 1)
    if start and start > now:
        return ControlTime("planned", at)
    if end or (start and not ranged):
        return ControlTime("current" if now < (end or at + OPEN_ENDED) else "past", at)
    if ranged:
        return ControlTime("current", at)
    old = not period and "이력" in str(attributes.get("record_type") or "") and year and year < now.year - 1
    return ControlTime("past" if old else "unknown", at)


# 탐방로와 국립공원에 붙이기 ------------------------------------------------------------------------------------------


def path_of(name: str) -> tuple[str, ...]:
    """`A ~ B(미조성)` → 지점 이름의 순서."""
    plain = re.sub(r"[\s·ㆍ]", "", _STATE.sub("", name))
    return tuple(part for part in re.split(r"[~∼～→↔]+|[-–]+", plain) if part)


def _within(part: tuple[str, ...], whole: tuple[str, ...]) -> bool:
    return any(part == whole[start:start + len(part)] for start in range(len(whole) - len(part) + 1))


def _plain(name: str) -> str:
    return _COURSE_SUFFIX.sub("", "~".join(path_of(name)))


def park_key(name: str | None) -> str:
    return re.sub(r"\s|국립공원$", "", name or "")


def _national_parks(places: Iterable[LinkRow]) -> dict[str, list[int]]:
    """국립공원 이름(`지리산`) → 경계 항목."""
    found: dict[str, list[int]] = defaultdict(list)
    for place in places:
        if place.source == AREAS and place.attributes.get("area_kind") == "national_park":
            found[park_key(place.name)].append(place.id)
    return found


def _park_links(row: LinkRow, parks: Mapping[str, list[int]], match: str = "park") -> Iterator[Link]:
    yield from (Link(row.id, place, match) for place in parks.get(park_key(row.attributes.get("park_name")), ()))


def _trails(places: Iterable[LinkRow]) -> dict[str, list[LinkRow]]:
    found: dict[str, list[LinkRow]] = defaultdict(list)
    for place in places:
        if place.source == TRAILS and (park := PARK_BY_OFFICE.get(str(place.attributes.get("park_office_code")))):
            found[park].append(place)
    return found


def match_trails(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    """통제 자료와 탐방로 구간. 공지는 탐방로를 짚지 않아 국립공원에 붙인다.

    통제 이력과 계획의 탐방로를 찾지 못해도 국립공원에 붙인다(`trail_unknown`). 아무 데도 나오지 않으면 통제가 없는 길처럼 보인다.
    """
    parks = _national_parks(places)
    paths = {park: [(trail.id, path_of(trail.name), [path_of(section) for section in trail.attributes.get("detail_sections") or ()])
                    for trail in trails] for park, trails in _trails(places).items()}
    for row in rows:
        if row.attributes.get("record_type") == NOTICE:
            yield from _park_links(row, parks)
            continue
        path, found = path_of(row.name), False
        ways = (path, path[::-1])
        for trail, name, sections in paths.get(park_key(row.attributes.get("park_name")), ()) if len(path) >= 2 else ():
            match = "name" if name in ways else "section" if any(
                _within(way, whole) for way in ways for whole in (name, *sections)) else None
            if match:
                found = True
                yield Link(row.id, trail, match)
        if not found:
            yield from _park_links(row, parks, "trail_unknown")


def match_visit_courses(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    parks = _national_parks(places)
    names: dict[tuple[str, str], list[int]] = defaultdict(list)
    for park, trails in _trails(places).items():
        for trail in trails:
            names[park, _plain(trail.name)].append(trail.id)
    for row in rows:
        found = names.get((park_key(row.attributes.get("park_name")), _plain(row.name)), ())
        if len(found) == 1:
            yield Link(row.id, found[0], "name")
        else:
            yield from _park_links(row, parks)


def match_parks(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    parks = _national_parks(places)
    for row in rows:
        yield from _park_links(row, parks)


# 시설에 붙이기 -------------------------------------------------------------------------------------------------------


def office_park(attributes: Mapping[str, Any]) -> str | None:
    """사무소로 안 국립공원. 대피소 자료에는 코드 대신 `지리산경남` 같은 사무소 이름이 있다."""
    office = attributes.get("park_office_name") or ""
    return PARK_BY_OFFICE.get(str(attributes.get("park_office_code"))) or next(
        (park for park in _PARKS if office.startswith(park)), None)


def _facility_names(name: str) -> tuple[str, str]:
    """시설 종류를 뺀 이름과, `자동차`까지 뺀 이름."""
    plain = _FACILITY_KIND.sub("", re.sub(r"\s", "", name))
    return plain, plain.replace("자동차", "")


def _facility_kind(row: LinkRow) -> str:
    """탐방안내소와 탐방지원센터는 이름이 같은 곳이 따로 있다. 야영장의 종류는 가르지 않는다."""
    kind = row.attributes.get("facility_type") or ""
    return "야영장" if kind.endswith("야영장") else kind


def match_facilities(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    """정확한 이름을 먼저 보고, 없으면 `자동차`를 뺀 이름을 본다. 양쪽 모두 하나뿐일 때만 붙인다."""
    def index(listed: Iterable[LinkRow], park_of: Callable[[LinkRow], str | None]) -> tuple[dict[tuple, list[int]], ...]:
        found: tuple[dict[tuple, list[int]], ...] = (defaultdict(list), defaultdict(list))
        for item in listed:
            for names, name in zip(found, _facility_names(item.name), strict=True):
                names[park_of(item), _facility_kind(item), name].append(item.id)
        return found

    theirs = index(places, lambda place: office_park(place.attributes))
    ours = index(rows, lambda row: park_key(row.attributes.get("park_name")))
    linked: set[int] = set()
    for mine, listed in zip(ours, theirs, strict=True):
        for key, found in mine.items():
            if len(found) == len(listed.get(key, ())) == 1 and found[0] not in linked:
                linked.add(found[0])
                yield Link(found[0], listed[key][0], "name")


TRAIL_CONTROLS = Supplement(
    (TRAILS, AREAS), match_trails,
    "지난 통제 이력, 공지, 계획을 모은 자료이며 지금의 통제 여부가 아니다. 가기 전에 국립공원공단의 공지를 확인한다",
    always_stored=True)
VISIT_COURSES = Supplement((TRAILS, AREAS), match_visit_courses)
TRAIL_SECTIONS = Supplement((TRAILS,), match_trails)
CAMP_SHELTERS = Supplement((CAMPGROUNDS, SHELTERS), match_facilities)
VISITOR_OFFICES = Supplement((CENTERS,), match_facilities)
RESERVATION_UNITS = Supplement((CAMPGROUNDS,), match_facilities, "요금과 이용 조건은 기준일의 값이다. 빈자리는 알 수 없다. 예약하기 전에 국립공원 예약시스템을 확인한다")
PARK_OVERVIEWS = Supplement((AREAS,), match_parks)
