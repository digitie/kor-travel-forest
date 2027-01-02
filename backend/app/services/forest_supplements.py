"""산림청과 산하 기관의 자료 가운데 이미 있는 휴양림, 수목원, 산, 숲길에 붙이는 것.

| 자료 | 붙이는 곳 | 견주는 값 |
|---|---|---|
| 국립자연휴양림 홍보(15064415), 시설(15064419), 예약 정책(15064416) | 자연휴양림, 수목원·휴양림 위치도 | 이름 |
| 수목원 관람정보(15109934) | 수목원·휴양림 위치도 | 이름과 위치 |
| 치유의숲(15107928) | 산림복지시설 | 이름 |
| 100대 명산(15112801) | 숲길 코스의 100대 명산 | 산 이름 |
| 산 정보(15158978) | 등산로 | 산 이름과 시군구 |
| 국가숲길 이용등급(15110618) | 숲길 코스의 국가숲길 | 숲길과 노선 이름 |
| 둘레길 정보(15158968) | 숲길 코스의 지리산둘레길 | 구간의 시작과 끝 |

이름이 같은 산이 많다. 산 이름은 괄호를 남기고 견준다. `백운산(광양)`, `백운산(정선)`, `백운산(포천)`은 서로 다른 산이다.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from functools import partial
from typing import Any

from krforest import plain_text

from app.services.mountain_courses import TOP_100_SUBSET
from app.services.park_supplements import path_of
from app.services.provider_files import fetch_krforest_rows, fetch_krforest_table, sido_of
from app.services.source_feature_identity import normalize_korean_text, sido_name_from_code, sigungu_name_from_code
from app.services.source_feature_types import FetchContext, Fetched, Link, LinkRow, SelectContext, Selection, SourceFeatureRecord, Supplement
from app.services.source_rows import (
    Table, amount, grouped, match_by_name, number, plain_name, position, record, select_groups, select_rows, text)

NATIONAL_TRAIL_SUBSET, DULLE_TRAIL = "15108080", "지리산둘레길"
INTRODUCTIONS, FACILITIES, POLICIES = "15064415", "15064419", "15064416"
#: 국립자연휴양림의 세 파일. 휴양림마다 항목 하나씩이다.
RECREATION_SUBSETS = {INTRODUCTIONS: "홍보", FACILITIES: "시설", POLICIES: "예약 정책"}


async def fetch_recreation_details(context: FetchContext) -> Fetched:
    return await fetch_krforest_table(context, str(context.subset))


fetch_arboretum_details = partial(fetch_krforest_table, key="15109934")
fetch_healing_forests = partial(fetch_krforest_table, key="15107928")
fetch_top_mountains = partial(fetch_krforest_table, key="15112801")
fetch_trail_grades = partial(fetch_krforest_table, key="15110618")
#: 이 원천은 쪽을 넘기는 동안 행의 순서를 지키지 않는다. 100행씩 받으면 받을 때마다 다른 행이 겹치고 빠져 끝내 온전히 받지 못한다. 그래서 API가 허용하는 가장 큰 쪽으로 받는다.
fetch_mountain_infos = partial(fetch_krforest_rows, name="mountain_information", key="mntnid", page_size=1000)
fetch_dulle_sections = partial(fetch_krforest_rows, name="dulle_trail_services", key="dullegilid")


# 휴양림 --------------------------------------------------------------------------------------------------------------


def _address(row: Mapping[str, Any], key: str) -> str | None:
    """앞에 붙은 우편번호를 뗀다."""
    return re.sub(r"^\(\s*\d{5}\s*\)\s*", "", text(row, key) or "") or None


def _flag(row: Mapping[str, Any], key: str) -> bool | None:
    return {"Y": True, "N": False}.get(text(row, key) or "")


def _period(value: str | None) -> tuple[str | None, str | None]:
    """`2026-03-25~2026-05-05`"""
    found = re.fullmatch(r"(\d{4}-\d{2}-\d{2})~(\d{4}-\d{2}-\d{2})", value or "")
    return (found[1], found[2]) if found else (None, None)


def _introduction(rows: Sequence[Mapping[str, Any]], table: Table) -> SourceFeatureRecord | None:
    row, address = rows[0], _address(rows[0], "기관주소")
    return record(row, text(row, "기관코드"), text(row, "기관명"), {
        "reference_date": table.reference_date, "detail_type": "introduction", "introduction": text(row, "기관설명"),
        "opened_year": number(row, "기관조성년도"), "capacity": number(row, "최대수용인원"), "opening_hours": text(row, "운영시간"),
    }, address=address, region_name=sido_of(address), phone_number=text(row, "기관전화번호"))


def _facility(rows: Sequence[Mapping[str, Any]], table: Table) -> SourceFeatureRecord | None:
    """객실과 야영데크. 원천의 경도 열에 위도가, 위도 열에 경도가 들어 있다. 좌표는 객실의 것이라 쓰지 않는다."""
    first, address = rows[0], _address(rows[0], "주소")
    return record(rows, text(first, "기관아이디"), text(first, "기관명"), {
        "reference_date": table.reference_date, "detail_type": "facilities", "facility_count": len(rows),
        "facilities": [{
            "type": text(row, "상품구분"), "name": text(row, "상품명"), "area": text(row, "면적"),
            "off_season_weekday_fee": amount(row, "비수기주중단가"), "off_season_weekend_fee": amount(row, "비수기주말단가"),
            "peak_weekday_fee": amount(row, "성수기주중단가"), "peak_weekend_fee": amount(row, "성수기주말단가")} for row in rows],
    }, address=address, region_name=sido_of(address), homepage_url=text(first, "홈페이지주소"))


def _policy(rows: Sequence[Mapping[str, Any]], table: Table) -> SourceFeatureRecord | None:
    """이용 기간이 끝난 정책은 뺀다. 남은 것이 없어도 휴양림은 남긴다. 다음 해 자료가 늦게 올라오는 동안 비는 것이 정상이다."""
    first, policies = rows[0], []
    for row in rows:
        (apply_from, apply_to), (use_from, use_to) = _period(text(row, "요청일자")), _period(text(row, "사용일자"))
        if use_to and not (table.today and use_to < table.today.isoformat()):
            policies.append({"category": text(row, "정책구분"), "name": text(row, "정책유형"), "apply_from": apply_from,
                             "apply_to": apply_to, "use_from": use_from, "use_to": use_to})
    return record(rows, text(first, "기관아이디"), text(first, "기관명"), {
        "reference_date": table.reference_date, "detail_type": "reservation_policies", "policies": policies,
    }, phone_number=text(first, "연락처"), homepage_url=text(first, "홈페이지주소"), **position(first.get("위도"), first.get("경도")))


_RECREATION_KEYS = {INTRODUCTIONS: "기관코드", FACILITIES: "기관아이디", POLICIES: "기관아이디"}
_RECREATION_BUILDERS = {INTRODUCTIONS: _introduction, FACILITIES: _facility, POLICIES: _policy}


def select_recreation_details(table: Table, context: SelectContext) -> Selection:
    subset = str(context.subset)
    build = _RECREATION_BUILDERS[subset]

    def one(rows: Sequence[Mapping[str, Any]]) -> SourceFeatureRecord | None:
        found = build(rows, table)
        if found is None:
            return None
        # 세 파일의 기관 번호가 같다. 자료 번호를 앞에 붙여 가른다. 번호는 `101`과 `0101`을 섞어 쓴다.
        return record(found.raw, f"{subset}:{found.source_entity_id.zfill(4)}", found.name, found.attributes, **{
            name: getattr(found, name) for name in ("address", "region_name", "phone_number", "homepage_url", "latitude", "longitude")})

    return select_groups(grouped(table.rows, _RECREATION_KEYS[subset]), one)


# 수목원과 정원, 치유의숲 ---------------------------------------------------------------------------------------------


def visiting(row: Mapping[str, Any]) -> dict[str, Any]:
    """수목원(15109934)과 정원(15109947)의 관람정보. 2022년 값이라 행마다 적힌 기준일을 함께 낸다."""
    return {
        "reference_date": text(row, "데이터기준일자"), "fee_charged": _flag(row, "입장료여부"),
        **{name: amount(row, key) for name, key in {
            "adult_fee": "성인입장료", "teen_fee": "청소년입장료", "child_fee": "어린이입장료", "disabled_fee": "장애인입장료"}.items()},
        "fee_note": text(row, "기타입장료"), "open_days": text(row, "개관일"), "closed_days": text(row, "휴관일"),
        "seasonal_plants": {season: text(row, f"{label}대표수종") for season, label in {
            "spring": "봄", "summer": "여름", "autumn": "가을", "winter": "겨울"}.items()},
        "programs": text(row, "교육체험프로그램명") if _flag(row, "교육체험프로그램운영여부") else None,
        "program_reservable": _flag(row, "교육체험프로그램예약가능여부"),
        "pets_allowed": _flag(row, "반려동물동반가능여부"), "guide_dogs_allowed": _flag(row, "안내견동반가능여부"),
    }


def visited_address(row: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """주소와 시도. 원천은 시도를 다른 열에 적는다."""
    region = sido_of(text(row, "시도"))
    return " ".join(part for part in (region, text(row, "전체주소")) if part) or None, region


def select_arboretum_details(table: Table, _context: SelectContext | None = None) -> Selection:
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        address, region = visited_address(row)
        return record(row, text(row, "수목원아이디"), text(row, "수목원명"), visiting(row), address=address, region_name=region,
                      phone_number=text(row, "전화번호"), homepage_url=text(row, "홈페이지"), **position(row.get("위도"), row.get("경도")))

    return select_rows(table.rows, build)


def select_healing_forests(table: Table, _context: SelectContext | None = None) -> Selection:
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        name, address = text(row, "시설명"), text(row, "주소")
        return record(row, name, name, {
            "reference_date": table.reference_date, "how_to_join": text(row, "참여방법"), "manager_type": text(row, "관리주체"),
        }, address=address, region_name=sido_of(address) or sido_of(text(row, "지역")), phone_number=text(row, "전화번호"),
            homepage_url=text(row, "홈페이지"))

    return select_rows(table.rows, build)


# 산 ------------------------------------------------------------------------------------------------------------------


def _paragraphs(row: Mapping[str, Any], columns: Mapping[str, str]) -> dict[str, str | None]:
    return {name: plain_text(row.get(key)) for name, key in columns.items()}


def select_top_mountains(table: Table, _context: SelectContext | None = None) -> Selection:
    """난이도는 100곳 가운데 71곳이 비어 쓰지 않는다."""
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        name, address = text(row, "명산_이름"), plain_text(row.get("명산_소재지"))
        return record(row, name, name, {
            "reference_date": table.reference_date, "height_m": number(row, "명산_높이"), **_paragraphs(row, {
                "selection_reason": "특징_및_선정_이유", "overview": "산_개요", "highlights": "산행포인트", "courses_text": "산행코스",
                "transport": "교통정보"}),
        }, address=address, region_name=sido_of(address), **position(row.get("Y좌표"), row.get("X좌표")))

    return select_rows(table.rows, build)


def _sidos(address: str | None) -> list[str]:
    """`경기도 가평군 북면, 강원도 춘천시 서면` → 시도들. 시도를 적지 않은 부분은 앞의 시도에 딸린 것이다."""
    return list(dict.fromkeys(name for part in re.split(r"[,·ㆍ/]", address or "") if (name := sido_of(part))))


def select_mountain_infos(table: Table, _context: SelectContext | None = None) -> Selection:
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        address = plain_text(row.get("mntninfopoflc"))
        return record(row, text(row, "mntnid"), plain_text(row.get("mntnnm")), {
            "height_m": number(row, "mntninfohght"), "regions": _sidos(address), **_paragraphs(row, {
                "subtitle": "mntnsbttlinfo", "introduction": "mntninfodscrt", "overview": "mntninfodtlinfocont",
                "selection_reason": "hndfmsmtnslctnrson", "transport": "pbtrninfodscrt", "highlights": "hkngpntdscrt",
                "courses_text": "ptmntrcmmncoursdscrt", "manager": "mntninfomngmemnbdnm"}),
        }, address=address, region_name=sido_of(address))

    return select_rows(table.rows, build)


def _mountain_key(name: str | None) -> str:
    """띄어쓰기와 가운뎃점만 뺀 산 이름. 괄호 속 지명은 산을 가르는 말이라 남긴다."""
    return re.sub(r"[\s·ㆍ]", "", normalize_korean_text(name) or "")


#: 시군구를 적지 않아도 어디인지 아는 곳. 도는 넓어서 시군구가 있어야 한다.
_CITIES = frozenset({"서울특별시", "부산광역시", "대구광역시", "인천광역시", "대전광역시", "울산광역시", "세종특별자치시"})


def _districts(address: str | None) -> set[tuple[str, str | None]]:
    """`강원도 춘천시 북산면ㆍ동면, 홍천군 두촌면` → (강원, 춘천시), (강원, 홍천군). 시군구가 없는 광역시는 (울산, 없음)이다."""
    found: set[tuple[str, str | None]] = set()
    region: str | None = None
    for part in re.split(r"[,·ㆍ/]", address or ""):
        words = part.split()
        if name := sido_of(part.strip()):
            region, words = name, words[1:]
        town = next((word for word in words[:1] if re.fullmatch(r"\w+[시군구]", word)), None)
        if region and (town or (region in _CITIES and not words)):
            found.add((region, town))
    return found


def match_top_mountains(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    courses: dict[str, list[int]] = defaultdict(list)
    for place in places:
        if place.source_entity_id.startswith(f"{TOP_100_SUBSET}:") and (mountain := place.attributes.get("mountain_name")):
            courses[_mountain_key(mountain)].append(place.id)
    for row in rows:
        yield from (Link(row.id, course, "name") for course in courses.get(_mountain_key(row.name), ()))


def match_mountain_infos(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    """이름과 시군구가 모두 같은 산. 여러 시군구에 걸친 산은 하나가 맞으면 된다. 시군구를 모르면 붙이지 않는다.

    등산로의 `mountain_code` 앞 다섯 자리가 시군구 코드다. 이름과 시군구가 같은 산이 어느 한쪽에라도 둘이면 붙이지 않는다.
    """
    trails: dict[tuple[str, str], list[int]] = defaultdict(list)
    for place in places:
        if mountain := place.attributes.get("mountain_name"):
            trails[_mountain_key(mountain), str(place.attributes.get("mountain_code"))].append(place.id)
    spots = {key: (sido_name_from_code(key[1]), sigungu_name_from_code(key[1])) for key in trails}
    named: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for key, (region, town) in spots.items():
        if region and town:
            named[key[0]].append(key)
    districts = {row.id: _districts(row.address) for row in rows}

    def same_spot(key: tuple[str, str], row: LinkRow) -> tuple[str | None, ...] | None:
        """산 정보의 주소와 맞는 자리. 시군구까지, 시군구를 적지 않은 광역시면 시도까지다."""
        region, town = spots[key]
        return (region, town) if (region, town) in districts[row.id] else (region,) if (region, None) in districts[row.id] else None

    sharing: dict[str, list[LinkRow]] = defaultdict(list)
    for row in rows:
        sharing[_mountain_key(row.name)].append(row)
    for name, mountains in named.items():
        for key in mountains:
            claimed = [(row, spot) for row in sharing.get(name, ()) if (spot := same_spot(key, row))]
            # 한 자리에 이름이 같은 산이 둘이면 어느 쪽인지 모른다.
            if len(claimed) == 1 and sum(spots[other][:len(claimed[0][1])] == claimed[0][1] for other in mountains) == 1:
                yield from (Link(claimed[0][0].id, trail, "name") for trail in trails[key])


# 국가숲길 ------------------------------------------------------------------------------------------------------------


def _route_key(name: str | None) -> str:
    """`03.백제부흥군길_04-01`과 `백제부흥군길_4_1코스`를 같게 만든다."""
    plain = re.sub(r"^\d+(?:-\d+)?\.|코스$|\s", "", name or "")
    return re.sub(r"(?<!\d)0+(?=\d)", "", re.sub(r"[_-]+", "-", plain)).removeprefix("내포")


def _national_trails(places: Iterable[LinkRow]) -> Iterator[tuple[int, str, str]]:
    """`9900000006_지리산둘레길_16.가탄-송정` → 숲길 이름과 노선 이름."""
    for place in places:
        parts = place.name.split("_", 2)
        if place.source_entity_id.startswith(f"{NATIONAL_TRAIL_SUBSET}:") and len(parts) == 3:
            yield place.id, plain_name(parts[1]), parts[2]


def _trail_grade(rows: Sequence[Mapping[str, Any]], reference_date: str | None) -> SourceFeatureRecord | None:
    """500m쯤마다 한 행인 자료를 노선 하나로 모은다. 등급은 숫자 그대로 둔다. 원천에 뜻이 적혀 있지 않다."""
    trail, route = text(rows[0], "숲길명"), text(rows[0], "노선명")

    def meters_by(key: str) -> dict[str, int]:
        found: dict[str, float] = defaultdict(float)
        for row in rows:
            if (grade := text(row, key)) and (meters := number(row, "구간거리(m)")):
                found[grade] += meters
        return {grade: round(meters) for grade, meters in sorted(found.items())}

    def values(key: str) -> list[float]:
        return [value for row in rows if (value := number(row, key)) is not None]

    return record(rows, f"{trail}::{route}" if trail and route else None, route, {
        "reference_date": reference_date, "trail_name": trail, "section_count": len(rows), "length_meters": round(sum(values("구간거리(m)"))),
        "uphill_grade_meters": meters_by("숲길이용등급(오르막길)"), "downhill_grade_meters": meters_by("숲길이용등급(내리막길)"),
        # 구간마다 잰 평균 가운데 가장 큰 것이다. 그 안의 짧은 급경사는 더 가파를 수 있다.
        "max_section_average_slope_percent": max(values("평균경사도(퍼센트)"), default=None), "min_altitude_m": min(values("최저해발고(m)"), default=None),
        "max_altitude_m": max(values("최고해발고(m)"), default=None), "min_width_m": min(values("노면폭(m)"), default=None)})


def select_trail_grades(table: Table, _context: SelectContext | None = None) -> Selection:
    return select_groups(grouped(table.rows, "숲길명", "노선명"), lambda rows: _trail_grade(rows, table.reference_date))


def match_trail_grades(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    """노선 하나가 여러 선으로 나뉘어 있으면 모두에 붙인다."""
    routes: dict[tuple[str, str], list[int]] = defaultdict(list)
    for place, trail, route in _national_trails(places):
        routes[trail, _route_key(route)].append(place)
    for row in rows:
        yield from (Link(row.id, place, "name") for place in routes.get(
            (plain_name(row.attributes.get("trail_name")), _route_key(row.name)), ()))


def select_dulle_sections(table: Table, _context: SelectContext | None = None) -> Selection:
    """거리와 시간은 단위를 확인하지 못해 글 그대로 둔다."""
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        begin, end = plain_text(row.get("dullegilsections")), plain_text(row.get("dullegilsectione"))
        return record(row, text(row, "dullegilid"), f"{begin}~{end}" if begin and end else None, {
            "begin_name": begin, "end_name": end, "trail_type": text(row, "dullegilgbn"), "distance_text": text(row, "dullegildistance"),
            "duration_text": text(row, "dullegiltime"), **_paragraphs(row, {
                "via": "dullegilvia", "introduction": "dullegilintro", "overview": "dullegildetailintro"})})

    return select_rows(table.rows, build)


def match_dulle_sections(rows: Sequence[LinkRow], places: Sequence[LinkRow]) -> Iterator[Link]:
    """시작과 끝이 모두 같은 지리산둘레길 구간. 가운데 지점은 보지 않는다."""
    sections: dict[tuple[str, str], list[int]] = defaultdict(list)
    for place, trail, route in _national_trails(places):
        path = path_of(re.sub(r"^\d+\.", "", route))
        if trail == DULLE_TRAIL and len(path) >= 2:
            sections[path[0], path[-1]].append(place)
    for row in rows:
        path = path_of(row.name)
        if len(path) >= 2:
            yield from (Link(row.id, place, "name") for way in (path, path[::-1]) for place in sections.get((way[0], way[-1]), ()))


_FEES = "요금과 쉬는 날은 기준일의 값이라 지금과 다를 수 있다"
RECREATION_DETAILS = Supplement(("krforest_recreation_forests", "krforest_arboretums"), match_by_name, "시설 요금은 기준일의 값이라 지금과 다를 수 있다")
ARBORETUM_DETAILS = Supplement(("krforest_arboretums",), match_by_name, _FEES)
HEALING_FORESTS = Supplement(("krforest_welfare",), match_by_name)
TOP_MOUNTAINS = Supplement(("krmount_courses",), match_top_mountains, "교통편은 바뀌었을 수 있다")
MOUNTAIN_INFOS = Supplement(("krforest_mountain_trails",), match_mountain_infos, "교통편은 바뀌었을 수 있다")
TRAIL_GRADES = Supplement(("krmount_courses",), match_trail_grades)
DULLE_SECTIONS = Supplement(("krmount_courses",), match_dulle_sections)
