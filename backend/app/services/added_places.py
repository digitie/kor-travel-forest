"""새로 더한 장소와 길: 국립공원 경관자원과 조망점, 무장애나눔길, 정원, 유아숲체험원, 명품숲, 생태관광지.

모두 `listed=False`다. 이름을 대고 물으면 나오고, 장소 목록과 검색에는 아직 나오지 않는다.

- **경관자원**(15107949): 사찰은 kor-travel-map의 문화 자료와 겹쳐 뺀다. 지질명소와 이름과 위치가 같으면 `duplicate_of`에 상대를 적는다.
- **조망점**(15003458): 2014년 자료라 지금은 들어가지 못하는 곳일 수 있다. 원천의 관리번호가 반올림돼 사무소·분류·일련번호로 만든다.
- **무장애나눔길**(15163314): 한 길이 여러 선으로 나뉘어 있어 시도와 이름이 같은 선을 모은다. 길이와 관리기관은 조성정보(15063418)에서 더한다.
- **정원**(15162876): 좌표가 없다. 관람정보(15109947)에 이름과 시군구가 같은 정원이 있으면 좌표와 요금을 더한다.
- **유아숲체험원**(15081674), **명품숲**(15038042): 주소뿐이고 좌표가 없다.
- **생태관광지**(15135097): `첫번째 좌표`가 위도, `두번째 좌표`가 경도다.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

import httpx
from krforest.models import ForestSpatialFeature
from sqlalchemy import select

from app.models import SourceFeature
from app.services.forest_supplements import visited_address, visiting
from app.services.park_supplements import PARK_BY_OFFICE
from app.services.place_ids import SAME_NAME_DISTANCE_M, name_key
from app.services.provider_files import MAX_DOWNLOAD_BYTES, fetch_knps_table, fetch_krforest, fetch_krforest_table, sido_of
from app.services.source_feature_identity import current_sido_name, haversine_meters
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import encode_lines, in_korea, length_meters
from app.services.source_rows import Table, amount, number, place_key, plain_name, position, record, select_rows, text

TEMPLE = "사찰"
#: 조성정보의 좌표가 길에서 이보다 멀면 다른 길이다.
SAME_TRAIL_M = 1500.0

fetch_viewpoints = partial(fetch_knps_table, key="knps_viewpoints")
fetch_kid_forests = partial(fetch_krforest_table, key="15081674")
fetch_renowned_forests = partial(fetch_krforest_table, key="15038042")
fetch_ecotour_places = partial(fetch_krforest_table, key="15135097")


# 국립공원 ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class KnownPlace:
    """다른 자료에 이미 있는 장소."""

    dataset: str
    source_entity_id: str
    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True, slots=True)
class ScenicTable:
    table: Table
    known: tuple[KnownPlace, ...] = ()


async def fetch_scenic_resources(context: FetchContext) -> Fetched:
    rows = (await context.session.execute(select(
        SourceFeature.source, SourceFeature.source_entity_id, SourceFeature.name, SourceFeature.latitude, SourceFeature.longitude,
    ).where(SourceFeature.source == "knps_geosites", SourceFeature.retired_at.is_(None), SourceFeature.latitude.is_not(None),
            SourceFeature.longitude.is_not(None)).order_by(SourceFeature.source_entity_id))).all()
    await context.session.rollback()
    fetched = await fetch_knps_table(context, "knps_scenic_resources")
    return Fetched(ScenicTable(fetched.items, tuple(KnownPlace(*row) for row in rows)), fetched.provenance)


def _same_place(name: str, where: Mapping[str, float], known: Iterable[KnownPlace]) -> dict[str, str] | None:
    """이름이 같고 가까운 장소. 둘 이상이면 가장 가까운 곳이다."""
    if not where:
        return None
    spot = where["latitude"], where["longitude"]
    near = [(distance, place) for place in known if name_key(place.name) == name_key(name)
            and (distance := haversine_meters(spot, (place.latitude, place.longitude))) <= SAME_NAME_DISTANCE_M]
    if not near:
        return None
    place = min(near, key=lambda item: (item[0], item[1].source_entity_id))[1]
    return {"dataset": place.dataset, "source_entity_id": place.source_entity_id, "name": place.name}


def select_scenic_resources(source: ScenicTable, _context: SelectContext | None = None) -> Selection:
    table = source.table
    kept = [row for row in table.rows if text(row, "자원분류") != TEMPLE]

    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        park, kind, name, address = (text(row, key) for key in ("국립공원", "자원분류", "경관자원", "자원주소"))
        where = position(row.get("위도"), row.get("경도"))
        return record(row, place_key(park, kind, name, at=where, address=address), name, {
            "reference_date": table.reference_date, "park_name": park, "resource_type": kind,
            "top_100_scenery": text(row, "100대경관") == "Y", "duplicate_of": _same_place(name or "", where, source.known),
        }, address=address, region_name=sido_of(address), **where)

    chosen = select_rows(kept, build)
    return Selection(chosen.records, len(table.rows), {**chosen.excluded, "temple": len(table.rows) - len(kept)})


def _joined_lines(rows: Sequence[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], int]:
    """영어 이름 안에서 줄이 바뀌어 둘로 갈라진 행을 잇는다. 잇지 못한 조각의 수를 함께 준다.

    앞 조각은 뒤쪽 칸이 비어 있고, 뒤 조각은 첫 칸(관리번호)이 비어 있으며 둘째 칸부터가 앞 조각의 다음 칸이다.
    """
    joined: list[Mapping[str, Any]] = []
    broken = 0
    for row in rows:
        columns, values = list(row), [text(row, key) for key in row]
        if values[0]:
            joined.append(row)
            continue
        before = [text(joined[-1], key) for key in joined[-1]] if joined else []
        filled = next((index + 1 for index in range(len(before) - 1, -1, -1) if before[index]), 0)
        rest = [row[key] for key in columns[1:]]
        room = len(columns) - filled
        if joined and list(joined[-1]) == columns and 0 < filled and room > 1 and not any(text({"v": value}, "v") for value in rest[room:]):
            joined[-1] = {**joined[-1], **dict(zip(columns[filled:], rest, strict=False))}
        else:
            broken += 1
    return joined, broken


def select_viewpoints(table: Table, _context: SelectContext | None = None) -> Selection:
    rows, broken = _joined_lines(table.rows)
    lines = len(table.rows) - len(rows) - broken

    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        values = {match[1]: text(row, key) for key in row if (match := re.search(r"\(([A-Z_]+)\)$", key))}
        office, kind, serial = (values.get(name) for name in ("PO_CD", "CLASS_CD", "SEQNO"))
        return record(row, f"{office}:{kind}:{serial}" if office and kind and serial else None, values.get("KOR_NM"), {
            "reference_date": table.reference_date, "park_name": PARK_BY_OFFICE.get(office or ""), "park_office_code": office,
            "name_en": values.get("ENG_NM"), "view_length_m": number(values, "VIEW_LENG"), "view_azimuth": number(values, "VIEW_AZ"),
            "elevation": number(values, "ELEVATION")}, **position(values.get("LATITUDE"), values.get("LONGITUDE")))

    chosen = select_rows(rows, build)
    return Selection(chosen.records, len(table.rows), {**chosen.excluded, **({"joined": lines} if lines else {}), "broken_line": broken})


# 무장애나눔길 --------------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BarrierFreeTrails:
    lines: tuple[ForestSpatialFeature, ...]
    #: 조성정보(15063418).
    works: Table
    reference_date: str | None = None


async def fetch_barrier_free_trails(context: FetchContext, *, transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    files: list[Any] = []

    async def read(client: Any) -> Sequence[ForestSpatialFeature]:
        files[:] = [await client.files.current_file("15163314")]
        return await client.travel.barrier_free_trail_features(file=files[0])

    lines = (await fetch_krforest(context, read, transport=transport, max_bytes=MAX_DOWNLOAD_BYTES)).items
    works = await fetch_krforest_table(context, "15063418", transport=transport)
    return Fetched(BarrierFreeTrails(tuple(lines), works.items, files[0].reference_date), {
        "file_id": files[0].file_id, "file_title": files[0].title, "file_rows": len(lines), "others": {"15063418": dict(works.provenance)}})


def _trail_core(name: str | None) -> str:
    """`평창군 남산 무장애나눔길 조성` → `평창군남산`"""
    return re.sub(r"무장애나눔(?:숲)?길|무장애숲길|무장애|나눔길|조성(?:사업)?|사업$", "", plain_name(name))


def _work_of(name: str, lines: Sequence[Sequence[tuple[float, float]]], works: Sequence[tuple[str, tuple[float, float], Mapping[str, Any]]],
             ) -> Mapping[str, Any] | None:
    """가까운 조성 사업 가운데 이름이 서로 품는 것. 하나로 정해지지 않으면 잇지 않는다."""
    core = _trail_core(name)
    found = [row for work, spot, row in works if core and work and (core in work or work in core)
             and min(haversine_meters(spot, (lat, lon)) for line in lines for lon, lat in line) <= SAME_TRAIL_M]
    return found[0] if len(found) == 1 else None


def select_barrier_free_trails(source: BarrierFreeTrails, _context: SelectContext | None = None) -> Selection:
    works = [(_trail_core(text(row, "사업명")), (spot["latitude"], spot["longitude"]), row) for row in source.works.rows
             if (spot := position(row.get("위도(도)"), row.get("경도(도)")))]
    trails: dict[tuple[str, str], list[ForestSpatialFeature]] = defaultdict(list)
    excluded: Counter[str] = Counter(unnamed=0, no_line=0, joined=0)
    for line in source.lines:
        region, name = current_sido_name(line.raw.get("시도")), text({"name": line.name}, "name")
        if region and name:
            trails[region, name].append(line)
        else:
            excluded["unnamed"] += 1
    records = []
    for (region, name), pieces in trails.items():
        pieces.sort(key=lambda piece: piece.source_id)
        lines = [line for piece in pieces for line in _lines(piece.geometry)]
        if not lines:
            excluded["no_line"] += len(pieces)
            continue
        excluded["joined"] += len(pieces) - 1
        work, (longitude, latitude) = _work_of(name, lines, works), lines[0][0]
        address = text(work, "주소") if work else None
        raw = {"pieces": [{"source_id": piece.source_id, **piece.raw} for piece in pieces], "work": dict(work) if work else None}
        records.append(record(raw, f"{region}::{name}", name, {
            "reference_date": source.reference_date, "length_meters": round(length_meters(lines), 1), "part_count": len(lines),
            "built_year": number(work or {}, "조성연도"), "built_length_meters": number(work or {}, "조성길이(m)"),
            "manager": text(work or {}, "관리기관"),
        }, latitude=latitude, longitude=longitude, region_name=region, address=address, geometry_wkb=encode_lines(lines)))
    return Selection(tuple(records), len(source.lines), dict(excluded))


def _lines(geometry: Mapping[str, Any]) -> Iterator[list[tuple[float, float]]]:
    """두 점이 넘고 우리나라 안에 있는 선."""
    parts = {"LineString": [geometry["coordinates"]], "MultiLineString": geometry["coordinates"]}.get(geometry["type"], [])
    for part in parts:
        line = [(float(point[0]), float(point[1])) for point in part]
        if len(set(line)) >= 2 and all(in_korea(lon, lat) for lon, lat in line):
            yield line


# 정원, 유아숲체험원, 명품숲, 생태관광지 ------------------------------------------------------------------------------


async def fetch_gardens(context: FetchContext) -> Fetched:
    return await fetch_krforest_table(context, "15162876", "15109947")


def _towns(address: str | None) -> set[str]:
    return {word for word in (address or "").split(" ") if re.fullmatch(r"\w+[시군구]", word)}


def select_gardens(table: Table, _context: SelectContext | None = None) -> Selection:
    visits: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in table.others[0].rows if table.others else ():
        visits[plain_name(text(row, "정원명"))].append(row)

    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        name, address = text(row, "정원명"), text(row, "정원주소")
        found = [visit for visit in visits.get(plain_name(name), ()) if _towns(visited_address(visit)[0]) & _towns(address)]
        visit = found[0] if len(found) == 1 else None
        where = position(visit.get("위도"), visit.get("경도")) if visit else {}
        return record(row, text(row, "정원번호(ID)"), name, {
            "reference_date": table.reference_date, "garden_type": text(row, "정원구분"), "registered_on": text(row, "지정등록일자"),
            "operator": text(row, "조성(운영주체)"), "area_square_meters": number(row, "총면적(제곱미터)"),
            "green_area_square_meters": number(row, "녹지면적(제곱미터)"), "plant_species_count": amount(row, "식물종수"),
            "opening_hours": text(row, "운영시간"), "best_season": text(row, "관람 추천시기"), "fee_note": text(row, "이용요금"),
            "information_desk": text(row, "안내소"), "parking": text(row, "주차장"), "food": text(row, "식음시설"),
            "theme_gardens": text(row, "주요 테마정원 목록"),
            "coordinate_source": "15109947" if where else None, "visiting": visiting(visit) if visit else None,
        }, address=address, region_name=sido_of(address), phone_number=text(visit, "전화번호") if visit else None,
            homepage_url=text(visit, "홈페이지") if visit else None, **where)

    return select_rows(table.rows, build)


def select_kid_forests(table: Table, _context: SelectContext | None = None) -> Selection:
    """원천에 번호가 없다. 시도, 이름, 시도를 뺀 주소로 번호를 만든다. 시도의 이름이 바뀌어도 번호는 그대로다."""
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        name, address = text(row, "시설명"), text(row, "주소")
        region = sido_of(address)
        return record(row, place_key(region or "-", name, address=(address or "").split(" ", 1)[-1] if region else address), name, {
            "reference_date": table.reference_date, "operating_period": text(row, "운영기간"), "how_to_join": text(row, "참여방법"),
        }, address=address, region_name=region, phone_number=text(row, "전화번호"))

    return select_rows(table.rows, build)


def select_renowned_forests(table: Table, _context: SelectContext | None = None) -> Selection:
    """주소가 산의 지번이라 입구가 아니다. 차로 갈 때 쓰는 주소가 있으면 따로 낸다."""
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        name, address = text(row, "명품숲 명"), text(row, "개소")
        return record(row, name, name, {
            "reference_date": table.reference_date, "forest_type": text(row, "유형"), "selected_year": number(row, "선정년도"),
            "main_species": text(row, "주요 수종"), "area_hectares": number(row, "면적(ha)"), "manager": text(row, "관리기관"),
            "second_phone_number": text(row, "탐방문의2"), "note": text(row, "특이사항"),
            "navigation_address": text(row, "비고(차량 이용시 네이게이션상의 목적지 주소)"),
        }, address=address, region_name=sido_of(address), phone_number=text(row, "탐방문의1"))

    return select_rows(table.rows, build)


def select_ecotour_places(table: Table, _context: SelectContext | None = None) -> Selection:
    def build(row: Mapping[str, Any]) -> SourceFeatureRecord | None:
        return record(row, text(row, "인덱스 키"), text(row, "제목"), {
            "reference_date": table.reference_date, "course_key": text(row, "코스 인덱스 키"), "map_url": text(row, "지도 주소"),
        }, **position(row.get("첫번째 좌표"), row.get("두번째 좌표")))

    return select_rows(table.rows, build)
