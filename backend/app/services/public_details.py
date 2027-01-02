"""공개 상세에 적는 값. 원천의 칸을 그대로 내지 않고 화면에 적을 말로 다듬는다.

여기 적은 것만 밖으로 나간다. 값이 없으면 줄을 만들지 않고, 줄이 하나도 없으면 칸을 만들지 않는다. DB와 네트워크를 쓰지 않는다.
응답 모델은 `app/public_api.py`에 있고 여기서는 그 모양의 dict를 만든다.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from datetime import date, datetime
from typing import Any

from app.core.time_utils import serialize_utc
from app.services.park_supplements import CONTROLS, NOTICE, control_time
from app.services.public_catalog import (
    PARK_LABEL, Attached, Catalog, Place, Trail, dataset_source, length_text, mountain_park, park_of, peak_height,
)

#: 통제 공지와 이력을 내는 상한. 넘으면 지난 이력만 오래된 것부터 뺀다.
MAX_CONTROLS = 200
#: 화면에 안내하는 예약 방법. 나머지는 대상이 정해진 추첨이라 적지 않는다.
LOTTERY = "주말 추첨"

type Fact = dict[str, str]


def won(value: Any) -> str | None:
    return f"{value:,}원" if isinstance(value, int) and value > 0 else None


def korean_date(value: Any, *, year: bool = True) -> str | None:
    try:
        day = date.fromisoformat(str(value))
    except ValueError:
        return None
    return f"{day.year}년 {day.month}월 {day.day}일" if year else f"{day.month}월 {day.day}일"


def minutes_text(value: Any) -> str | None:
    if not isinstance(value, int) or value <= 0:
        return None
    hours, minutes = divmod(value, 60)
    return " ".join(part for part in (f"{hours}시간" if hours else "", f"{minutes}분" if minutes else "") if part)


def number(value: float) -> str:
    return f"{value:,.1f}".removesuffix(".0")


def split_list(value: Any, separators: str = ",/") -> str | None:
    """`전화/방문/공문`, `월요일,기타,1월1일` → 쉼표로 이은 글. 뜻이 없는 `기타`는 뺀다."""
    parts = [part.strip() for part in re.split(rf"[{separators}](?![^(]*\))", str(value or ""))]
    return ", ".join(part for part in parts if part and part != "기타") or None


def months_text(value: Any) -> str | None:
    """`2025-03~2025-11` → `2025년 3월~11월`. 모르는 모양은 그대로 둔다."""
    found = re.fullmatch(r"(\d{4})-(\d{2})~(\d{4})-(\d{2})", str(value or "").strip())
    if not found:
        return str(value).strip() if value else None
    begin, first, end, last = map(int, found.groups())
    return f"{begin}년 {first}월~{last}월" if begin == end else f"{begin}년 {first}월~{end}년 {last}월"


def facts_of(values: dict[str, Any]) -> list[Fact]:
    return [{"label": label, "value": str(value)} for label, value in values.items() if value not in (None, "", [])]


def source_of(catalog: Catalog, item: Attached) -> dict[str, Any]:
    """출처와 기준일. 항목마다 기준일이 있으면 그것을 쓴다."""
    values = dataset_source(item.source, item.subset)
    return {**values, "reference_date": item.attributes.get("reference_date") or values["reference_date"],
            "collected_at": _collected(catalog, item.source)}


def _collected(catalog: Catalog, key: str) -> datetime | None:
    return serialize_utc(when) if (when := catalog.last_success.get(key)) else None


def _section(catalog: Catalog, item: Attached, key: str, title: str, **values: Any) -> dict[str, Any] | None:
    """보일 것이 없으면 칸을 만들지 않는다."""
    if not any(values.get(name) for name in ("text", "facts", "rows")):
        return None
    return {"key": key, "title": title, **values, "source": source_of(catalog, item)}


def _courses(catalog: Catalog, items: Sequence[Attached]) -> dict[str, Any] | None:
    """국립공원 탐방코스. 탐방로에 하나만 붙었으면 줄이 아니라 값으로 적는다."""
    def how(item: Attached) -> dict[str, Any]:
        values = item.attributes
        return {"난이도": values.get("difficulty"), "시간": minutes_text(values.get("duration_minutes")),
                "거리": f"{number(km)}km" if (km := values.get("distance_km")) else None, "교통": values.get("transport")}

    if not items:
        return None
    if len(items) == 1 and "park" not in items[0].match:
        return _section(catalog, items[0], "courses", "추천 탐방코스", facts=facts_of({"코스": items[0].name, **how(items[0])}))
    rows = []
    for item in sorted(items, key=lambda item: (item.name, item.id)):
        values = how(item)
        rows.append({"title": item.name, "line": ", ".join(filter(None, (values["난이도"], values["시간"]))) or None, "aside": values["거리"]})
    return _section(catalog, items[0], "courses", "추천 탐방코스", rows=rows)


def _segments(catalog: Catalog, items: Sequence[Attached]) -> dict[str, Any] | None:
    def width(values: dict[str, Any]) -> str | None:
        low, high = values.get("width_min_m"), values.get("width_max_m")
        if not low and not high:
            return None
        return f"너비 {number(low)}~{number(high)}m" if low and high and low != high else f"너비 {number(low or high)}m"

    return _section(catalog, items[0], "segments", "구간", rows=[{
        "title": item.name, "line": width(item.attributes),
        "aside": length_text(km * 1000) if (km := item.attributes.get("length_km")) else None} for item in items]) if items else None


def _overview(catalog: Catalog, item: Attached) -> dict[str, Any] | None:
    values = item.attributes
    visitors, year = values.get("annual_visitors"), values.get("visitor_year")
    counts = {"탐방안내소": "visitor_center_count", "화장실": "restroom_count", "주차장": "parking_lot_count"}
    return _section(catalog, item, "overview", "공원 개요", facts=facts_of({
        "한 해 탐방객": f"{visitors:,}명" + (f" ({year}년)" if year else "") if visitors else None,
        "붐비는 달": f"{month}월" if (month := values.get("peak_month")) else None,
        "한산한 달": f"{month}월" if (month := values.get("quiet_month")) else None,
        "시설": ", ".join(f"{label} {count}곳" for label, key in counts.items() if (count := values.get(key)))}))


def _camp_units(catalog: Catalog, item: Attached) -> Iterable[dict[str, Any] | None]:
    values = item.attributes
    rows = [{
        "title": unit["type"],
        "line": ", ".join(filter(None, (
            f"{unit['count']}자리" if unit.get("count") else None, f"{unit['capacity']}명 기준" if unit.get("capacity") else None,
            f"주중 {fee}" if (fee := won(unit.get("weekday_fee"))) else None))) or None,
        "aside": f"성수기 {fee}" if (fee := won(unit.get("peak_fee"))) else None} for unit in values.get("units") or ()]
    yield _section(catalog, item, "units", "자리와 요금", rows=rows,
                   note="요금과 이용 조건은 기준일의 값입니다. 빈자리와 지금 요금은 국립공원 예약시스템에서 확인하세요.")
    yield _section(catalog, item, "guide", "이용 안내", facts=facts_of({
        label: "\n".join(values.get(key) or ()) for label, key in (("입실과 퇴실", "check_in_out"), ("시설", "amenities"), ("조건", "conditions"))}))


def _reservation(item: Attached | None, today: date) -> str | None:
    """아직 신청할 수 있는 주말 추첨. 지난 것은 적지 않는다."""
    for policy in sorted((item.attributes.get("policies") or ()) if item else (), key=lambda policy: str(policy.get("apply_from"))):
        begin, end = korean_date(policy.get("apply_from"), year=False), korean_date(policy.get("apply_to"), year=False)
        month = korean_date(policy.get("use_from"), year=False)
        if LOTTERY in str(policy.get("name")) and begin and end and month and policy["apply_to"] >= today.isoformat():
            return f"{month.split()[0]} 이용분 {LOTTERY}은 {begin}~{end} 신청"
    return None


def _recreation(catalog: Catalog, items: Sequence[Attached], today: date) -> Iterable[dict[str, Any] | None]:
    by_type = {item.attributes.get("detail_type"): item for item in items}
    about, policies, rooms = (by_type.get(key) for key in ("introduction", "reservation_policies", "facilities"))
    booking = _reservation(policies, today)
    if guide := policies if booking else about:
        yield _section(catalog, guide, "guide", "이용 안내", facts=facts_of({
            "운영 시간": about.attributes.get("opening_hours") if about else None, "예약 기간": booking}),
            note="다른 예약 방법은 숲나들e에서 확인하세요." if booking else None)
    if rooms:
        yield _section(catalog, rooms, "units", "객실과 야영 자리", rows=list(_rooms(rooms.attributes.get("facilities") or ())),
                       note="요금은 기준일의 값이라 지금과 다를 수 있습니다.")
    if about:
        opened = about.attributes.get("opened_year")
        yield _section(catalog, about, "introduction", "소개", text=about.attributes.get("introduction"),
                       facts=facts_of({"문을 연 해": f"{opened}년" if opened else None}))


def _rooms(facilities: Iterable[dict[str, Any]]) -> Iterable[dict[str, Any]]:
    """방마다 한 줄이면 수십 줄이다. 넓이와 요금이 같은 것끼리 묶는다. 회의실 같은 부대시설은 뺀다."""
    kinds = {"숙박": "객실", "야영": "야영 자리"}
    fees = ("off_season_weekday_fee", "peak_weekday_fee", "peak_weekend_fee")
    groups = Counter((room["type"], re.sub(r"m2$", "m²", str(room.get("area") or "")), *(room.get(fee) or 0 for fee in fees))
                     for room in facilities if room.get("type") in kinds)
    for (kind, area, low, peak, weekend), count in sorted(groups.items(), key=lambda group: (list(kinds).index(group[0][0]), group[0][2:], group[0][1])):
        title = f"{kinds[kind]}, {area}" if re.fullmatch(r"[1-9][\d.]*m²", area) else kinds[kind]
        yield {"title": title, "line": f"{count}곳" + (f", 비수기 주중 {won(low)}" if low else ""),
               "aside": f"성수기 {won(max(peak, weekend))}" if peak or weekend else None}


def _visiting(catalog: Catalog, item: Attached, *, with_fees: bool = True) -> Iterable[dict[str, Any] | None]:
    """수목원과 정원의 관람 안내."""
    values = item.attributes
    people = (("어른", "adult_fee"), ("청소년", "teen_fee"), ("어린이", "child_fee"))
    fee = "무료" if values.get("fee_charged") is False else ", ".join(f"{who} {won(values.get(key))}" for who, key in people if won(values.get(key)))
    days = [day.strip().removesuffix("요일") for day in str(values.get("open_days") or "").split(",") if day.strip()]
    allowed = {True: "함께 갈 수 있음", False: "함께 갈 수 없음"}
    year = str(values.get("reference_date") or "")[:4]
    yield _section(catalog, item, "guide", "관람 안내", facts=facts_of({
        **({"입장료": fee, "요금 안내": values.get("fee_note")} if with_fees else {}),
        "여는 날": "매일" if len(set(days)) == 7 else ", ".join(days), "쉬는 날": split_list(values.get("closed_days"), ","),
        "반려동물": allowed.get(values.get("pets_allowed")), "안내견": allowed[True] if values.get("guide_dogs_allowed") else None}),
        note=f"{year + '년 자료입니다. ' if year else ''}요금과 쉬는 날이 바뀌었을 수 있습니다.")
    plants = values.get("seasonal_plants") or {}
    yield _section(catalog, item, "season", "계절과 체험", facts=facts_of({
        **{label: plants.get(key) for label, key in (("봄", "spring"), ("여름", "summer"), ("가을", "autumn"), ("겨울", "winter"))},
        "체험": split_list(values.get("programs"), ",")}))


def _by_source(items: Iterable[Attached]) -> dict[str, list[Attached]]:
    found: dict[str, list[Attached]] = {}
    for item in {item.id: item for item in items}.values():
        found.setdefault(item.source, []).append(item)
    return found


def attached_to(catalog: Catalog, row: Any, place: Place | None) -> list[Attached]:
    """장소와 그 장소가 대신하는 같은 휴양림의 기록에 붙은 자료."""
    return [item for one in (row, *(place.repeated if place else ())) for item in catalog.attached.get(one.id, ())]


def place_sections(catalog: Catalog, row: Any, items: Iterable[Attached], today: date) -> list[dict[str, Any]]:
    """배열의 순서가 화면의 순서다. 이용 안내와 요금, 시설, 소개 순서로 적는다."""
    found = _by_source(items)
    sections: list[dict[str, Any] | None] = [
        _courses(catalog, found.get("knps_visit_courses", ())), _segments(catalog, found.get("knps_trail_sections", ()))]
    sections += [_overview(catalog, item) for item in found.get("knps_park_overviews", ())[:1]]
    if units := found.get("knps_reservation_units"):
        sections += _camp_units(catalog, units[0])
    elif camps := found.get("knps_camp_shelters"):
        values = camps[0].attributes
        size = f"{values['capacity']:,}{values.get('capacity_unit') or ''}" if values.get("capacity") else None
        sections.append(_section(catalog, camps[0], "guide", "이용 안내", facts=facts_of({"규모": size})))
    sections += _recreation(catalog, found.get("krforest_recreation_details", ()), today)
    for item in found.get("krforest_arboretum_details", ())[:1]:
        sections += _visiting(catalog, item)
    for item in found.get("krforest_healing_forests", ())[:1]:
        sections.append(_section(catalog, item, "guide", "이용 안내", facts=facts_of({
            "참여 방법": split_list(item.attributes.get("how_to_join")), "관리": item.attributes.get("manager_type")})))
    if visiting := row.attributes_json.get("visiting"):
        # 정원 자료에 요금이 따로 있으면 더 새것이라 그것만 적는다.
        own = Attached(row.id, row.source, row.subset, row.name, row.address, visiting, "self")
        sections += _visiting(catalog, own, with_fees=not row.attributes_json.get("fee_note"))
    return [section for section in sections if section]


def mountain_sections(catalog: Catalog, trail: Trail) -> list[dict[str, Any]]:
    """100대 명산의 소개. 산의 모든 코스에 같은 자료가 붙어 있어 하나만 쓴다. 등산 코스와 버스 편의 글은 오래돼 적지 않는다."""
    item = next((item for course in trail.courses for item in catalog.attached.get(course.feature_id, ())
                 if item.source == "krforest_top_mountains"), None)
    if item is None:
        return []
    height = item.attributes.get("height_m")
    section = _section(
        catalog, item, "introduction", f"{trail.place.name} 소개", summary=(f"높이 {round(height):,}m, " if height else "") + "100대 명산",
        text=item.attributes.get("overview"),
        facts=facts_of({"높이": f"{number(height)}m" if height else None, "선정 이유": item.attributes.get("selection_reason")}))
    return [section] if section else []


def course_sections(catalog: Catalog, feature_id: int) -> list[dict[str, Any]]:
    """국가숲길 노선의 이용등급."""
    def grades(values: dict[str, Any] | None) -> str:
        return ", ".join(f"{grade}등급 {length_text(meters)}" for grade, meters in sorted((values or {}).items()) if meters)

    sections = []
    for item in [item for item in catalog.attached.get(feature_id, ()) if item.source == "krforest_trail_grades"][:1]:
        values = item.attributes
        slope, width, low, high = (values.get(key) for key in (
            "max_section_average_slope_percent", "min_width_m", "min_altitude_m", "max_altitude_m"))
        sections.append(_section(catalog, item, "grade", "이용등급", facts=facts_of({
            "오르막": grades(values.get("uphill_grade_meters")), "내리막": grades(values.get("downhill_grade_meters")),
            "가파르기": f"구간 평균으로 가장 큰 값 {number(slope)}%" if slope else None,
            "너비": f"가장 좁은 곳 {number(width)}m" if width else None,
            "높이": f"{number(low)}~{number(high)}m" if low is not None and high is not None else None}),
            note="등급의 뜻은 자료에 적혀 있지 않아 숫자만 보여 줍니다."))
    return [section for section in sections if section]


# 통제 공지와 이력 ------------------------------------------------------------------------------------------------


def control_line(attributes: dict[str, Any]) -> str:
    """사유와 기간. 기간은 적힌 그대로다. 통제하는지를 말하는 낱말은 쓰지 않는다."""
    period, reason = str(attributes.get("period_text") or "").strip(), attributes.get("reason")
    if attributes.get("record_type") == NOTICE:
        kind = attributes.get("category")
        label = NOTICE if kind in (None, "", "통제") else f"{kind} {NOTICE}"
        posted, *rest = [part.strip() for part in period.split("·")]
        begin, end = (next((part.removeprefix(name).strip() for part in rest if part.startswith(name)), None) for name in ("적용 시작", "적용 종료"))
        when = f"{begin or '시작하는 날은 적혀 있지 않음'} ~ {end}" if end else f"{begin}부터, 끝나는 날은 적혀 있지 않음" if begin else "끝나는 날은 적혀 있지 않음"
        return ", ".join((label, f"{posted} 올림" if posted else "올린 날은 적혀 있지 않음", when))
    period = period or "기간은 적혀 있지 않음"
    year = attributes.get("reference_year")
    if "이력" in str(attributes.get("record_type") or ""):
        # 이력은 달만 적혀 있어 해를 앞에 붙인다.
        return ", ".join(filter(None, (f"{year}년" if year and str(year) not in period else None, period, reason)))
    return ", ".join(filter(None, (reason, period)))


def control_count(catalog: Catalog, feature_id: int) -> int | None:
    """붙은 통제 자료의 수. 지난 이력도 센다. 통제 자료를 받은 적이 없으면 None이다."""
    if not catalog.last_success.get(CONTROLS):
        return None
    return sum(item.source == CONTROLS for item in catalog.attached.get(feature_id, ()))


def controls_of(catalog: Catalog, row: Any, park: Place | None, now: datetime) -> dict[str, Any] | None:
    """국립공원(`park`가 없다)이나 탐방로의 통제 자료. `now`는 시간대가 없는 한국 시각이다."""
    if not (collected := _collected(catalog, CONTROLS)):
        return None

    def controls(feature_id: int) -> list[Attached]:
        return [item for item in catalog.attached.get(feature_id, ()) if item.source == CONTROLS]

    timed = sorted(((control_time(item.attributes, now), item) for item in controls(row.id)),
                   key=lambda pair: (*pair[0].order, pair[1].name, pair[1].id))
    # 지난 이력은 순서의 끝에 있다. 앞의 것은 아무리 많아도 빼지 않는다.
    kept = max(MAX_CONTROLS, sum(time.timing != "past" for time, _item in timed))
    return {
        "items": [{"timing": time.timing, "name": item.name, "line": control_line(item.attributes), "trail_unknown": item.match == "trail_unknown"}
                  for time, item in timed[:kept]],
        "total": len(timed), "truncated": len(timed) > kept,
        # 탐방로에 붙은 것은 공원에 붙지 않는다.
        "park_only_count": sum(control_time(item.attributes, now).timing != "past" for item in controls(park.row.id)) if park else None,
        "source": {**dataset_source(CONTROLS), "collected_at": collected}}


# 국립공원 ---------------------------------------------------------------------------------------------------------


def _park(catalog: Catalog, place: Place | None) -> dict[str, Any] | None:
    return {"id": place.id, "name": place.name, "control_count": control_count(catalog, place.row.id)} if place else None


def place_park(catalog: Catalog, row: Any) -> Place | None:
    return catalog.parks.get(park_of(row) or "")


def park_link(catalog: Catalog, row: Any) -> dict[str, Any] | None:
    return _park(catalog, place_park(catalog, row))


def mountain_park_link(catalog: Catalog, trail: Trail) -> dict[str, Any] | None:
    return _park(catalog, mountain_park(catalog, trail))


def park_trails(catalog: Catalog, place: Place) -> list[dict[str, Any]]:
    return [{"id": trail.id, "name": trail.name, "length_meters": round(trail.row.attributes_json["length_meters"]),
             "control_count": control_count(catalog, trail.row.id)} for trail in catalog.park_trails.get(place.name.removesuffix(PARK_LABEL).strip(), ())]


# 새로 더한 장소의 값 ------------------------------------------------------------------------------------------------


def _direction(azimuth: Any) -> str | None:
    names = ("북쪽", "북동쪽", "동쪽", "남동쪽", "남쪽", "남서쪽", "서쪽", "북서쪽")
    return names[round(azimuth / 45) % 8] if isinstance(azimuth, int | float) and 0 <= azimuth <= 360 else None


def added_facts(source: str, values: dict[str, Any], items: Iterable[Attached]) -> dict[str, Any]:
    """새로 더한 장소의 값. 라벨 → 값."""
    get = values.get
    def year(name: str) -> str | None:
        return f"{get(name)}년" if get(name) else None

    def park_area() -> dict[str, Any]:
        """공원 개요가 있으면 그 값이 더 새것이다."""
        about = next((item.attributes for item in items if item.source == "knps_park_overviews"), {})
        area = about.get("area_km2") or get("area_square_meters", 0) / 1e6
        return {"지역": ", ".join(about.get("regions") or ()), "면적": f"{number(area)}km²" if area else None,
                "지정": korean_date(about.get("designated_on")) or year("designated_year")}

    builders: dict[str, Callable[[], dict[str, Any]]] = {
        "knps_protected_areas": park_area,
        "knps_trails": lambda: {"길이": length_text(get("length_meters")), "가는 시간": minutes_text(get("duration_minutes")),
                                "돌아오는 시간": minutes_text(get("return_minutes"))},
        "knps_scenic_resources": lambda: {"종류": get("resource_type"), "국립공원 100경": "선정" if get("top_100_scenery") else None},
        "knps_viewpoints": lambda: {"높이": f"{number(get('elevation'))}m" if get("elevation") else None, "보는 방향": _direction(get("view_azimuth"))},
        "krforest_gardens": lambda: {
            "종류": get("garden_type"), "운영 시간": get("opening_hours"), "입장료": get("fee_note"), "좋은 때": get("best_season"),
            "정원": get("theme_gardens"), "주차": get("parking"), "먹을 곳": get("food"), "운영": get("operator")},
        "krforest_kid_forests": lambda: {"여는 때": months_text(get("operating_period")), "참여 방법": split_list(get("how_to_join"))},
        "krforest_renowned_forests": lambda: {
            "선정": year("selected_year"), "종류": get("forest_type"), "나무": get("main_species"),
            "넓이": f"{number(get('area_hectares'))}ha" if get("area_hectares") else None, "관리": get("manager"),
            "차로 갈 때": get("navigation_address")},
        "krforest_barrier_free_trails": lambda: {"길이": length_text(get("length_meters")), "만든 해": year("built_year"), "관리": get("manager")},
        "krmount_peaks": lambda: {"높이": f"{height:,}m" if (height := peak_height(values)) else None, "산": get("trail_name")},
        "krmount_trail_facilities": lambda: {"산길": get("trail_name"), "설명": get("description")},
    }
    return builders[source]() if source in builders else {}
