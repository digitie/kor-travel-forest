"""공개 지도 API `/v1/public/*`. 지도 인증이나 외부 키로 읽기만 한다.

관리 API와 내부 내보내기와 라우터를 나눴다. 원본 행, 수집 오류, 내부 식별자는 내지 않는다. 공개 gateway는 이 경로만 넘긴다.
목록은 메모리에 있어(`app/services/public_catalog.py`) 대부분의 요청이 DB를 읽지 않는다. DB를 읽는 것은 산 하나의 선과 은퇴한 장소뿐이다.

수집이 오래 멈춰도 마지막 자료를 기준일과 함께 준다. 내부 내보내기의 503 규칙은 쓰지 않는다. 지도에서 장소가 사라지는 편이 더 나쁘다.
"""

from __future__ import annotations

import asyncio
import gzip
import re
from collections import Counter
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import date, datetime
from hashlib import sha256
from typing import Annotated, Any, Literal
from urllib.parse import urlsplit
from uuid import UUID

from anyio import to_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.conditional import accepts_gzip
from app.core.geo_query import Bounds, bounds_query
from app.core.time_utils import now_utc, serialize_utc
from app.service_exports import begin_snapshot, end_snapshot
from app.services import public_catalog as catalogs, public_details as details
from app.services.public_catalog import KINDS, Catalog, CatalogUnavailableError, Kind, Place, PublicCatalog
from app.services.same_forests import borrowed, other_name
from app.services.source_feature_identity import haversine_meters
from app.services.source_feature_types import KST
from app.services.source_features import DATASETS
from app.services.source_geometry import to_geojson

#: 낱개로 내는 상한. 넘으면 묶음과 묶이지 않은 곳만 낸다. 그래도 넘으면 둘의 합이 이 안에 들 때까지 더 크게 묶는다.
MAX_ITEMS = 500
MAX_SEARCH = 30
MAX_RUNNING = 8
#: 동시에 DB를 읽는 공개 요청. 목록을 다시 읽는 연결 하나와 합쳐도 관리 화면이 쓸 연결이 남는다.
MAX_READING = 2
CACHE_CONTROL = "private, no-store"
#: 산길 응답의 목표 크기(gzip). 넘으면 선을 더 줄인다.
MAX_TRAIL_BYTES = 60_000
#: 선을 줄이는 오차(도). 0.00004도는 약 4m다.
LINE_TOLERANCE = 0.00004
READ_SECONDS = 10
#: 지도가 우리나라보다 넓게 보여도 이 안만 찾는다.
KOREA = (123.0, 32.0, 133.0, 39.5)
#: 상세에서 선을 함께 보이는 장소.
LINED = (catalogs.TRAILS, "krforest_barrier_free_trails")
START_METERS, LOOP_METERS, FACILITY_MARGIN = 400.0, 300.0, 0.005


ICONS = ("trail(산길), access(무장애나눔길), peak(봉우리), path(국립공원 탐방로), forest(자연휴양림), garden(수목원), welfare(산림복지시설), flowers(정원), kids(유아숲체험원), "
         "fine(명품숲), national(국립공원), information(탐방안내소), shelter(대피소), campsite(야영장), geosite(지질명소), scenery(경관자원), "
         "view(조망점), eco(생태관광지), restroom(화장실), sign(숲길 시설)")


class PublicSource(BaseModel):
    title: str
    attribution: str = Field(description="화면에 적을 출처")
    reference_date: date | None = Field(default=None, description="자료가 말하는 날. 계속 바뀌는 자료는 비어 있다")
    url: str


class PublicCollectedSource(PublicSource):
    collected_at: datetime | None = Field(description="마지막으로 받은 시각")


class PublicSourceState(PublicCollectedSource):
    kinds: list[Kind]
    group: str = Field(description="기관 이름. 같은 기관의 자료는 이어서 온다")


class PublicSourceList(BaseModel):
    items: list[PublicSourceState]


class PublicPlace(BaseModel):
    id: str = Field(description="`icon`이 `trail`이면 산이나 둘레길 이름이고 `/v1/public/trails/{id}`로 연다. 나머지는 장소 번호이고 `/v1/public/places/{id}`로 연다")
    kind: Kind
    icon: str = Field(description=ICONS)
    name: str
    longitude: float
    latitude: float
    caption: str = Field(description="목록 둘째 줄. 주소나 산길 수. 새로 더한 장소는 종류를 먼저 적는다")


class PublicSearchItem(PublicPlace):
    longitude: float | None = Field(description="주소로도 위치를 정확히 찾지 못한 곳은 비어 있다")
    latitude: float | None


class PublicMapItem(PublicPlace):
    cluster: int | None = Field(default=None, description="이 장소가 든 묶음의 순서. 묶이지 않았으면 비어 있다")


class PublicCluster(BaseModel):
    longitude: float
    latitude: float
    count: int
    same_spot: bool = Field(description="끝까지 확대해도 풀리지 않는다")


class PublicHidden(BaseModel):
    kind: Kind
    label: str = Field(description="`경관자원` 같은 이름")
    min_zoom: float = Field(description="이 단계부터 나온다")


class PublicMap(BaseModel):
    counts: dict[Kind, int] = Field(description="범위 안의 종류별 수. 묶음과 낱개를 합친 수와 같다")
    truncated: bool = Field(description=f"{MAX_ITEMS}곳이 넘어 묶인 장소를 `items`에서 뺐다. 목록을 보려면 확대한다")
    items: list[PublicMapItem]
    clusters: list[PublicCluster]
    hidden: list[PublicHidden] = Field(description="물은 종류 가운데 더 확대해야 나오는 것. 범위 안에 실제로 있는지는 보지 않는다")


class PublicFact(BaseModel):
    label: str
    value: str


class PublicNearby(PublicPlace):
    distance_meters: int


class PublicRow(BaseModel):
    title: str
    line: str | None = Field(description="둘째 줄")
    aside: str | None = Field(default=None, description="오른쪽에 적는 값. 거리나 요금이다")


class PublicSection(BaseModel):
    """상세에 붙는 자료 한 칸. 값은 화면에 그대로 적을 수 있게 다듬었다. 배열의 순서가 화면의 순서다."""

    key: Literal["guide", "units", "season", "courses", "segments", "grade", "overview", "introduction"]
    title: str
    summary: str | None = Field(default=None, description="접었을 때 제목 아래에 적는 한 줄")
    text: str | None = Field(default=None, description="소개 글. 문단은 줄바꿈으로 나눈다")
    facts: list[PublicFact] = []
    rows: list[PublicRow] = []
    note: str | None = Field(default=None, description="주의 문구")
    source: PublicCollectedSource


class PublicControl(BaseModel):
    timing: Literal["current", "unknown", "planned", "past"] = Field(
        description="적힌 날짜로 나눈 때. `current`는 아직 끝나지 않았을 수 있는 것이다. 지금 통제하는지는 뜻하지 않는다")
    name: str
    line: str = Field(description="사유와 적힌 기간. 기간은 원천의 글 그대로다")
    trail_unknown: bool = Field(description="탐방로를 짚은 통제인데 어느 탐방로인지 찾지 못했다")


class PublicControls(BaseModel):
    """탐방로 통제 공지와 이력. 지금의 통제 여부가 아니다."""

    items: list[PublicControl] = Field(description="아직 끝나지 않았을 수 있는 것, 날짜를 알 수 없는 것, 계획, 지난 이력 순서다")
    total: int
    truncated: bool = Field(description="지난 이력을 오래된 것부터 뺐다")
    park_only_count: int | None = Field(description="탐방로에만 있다. 어느 탐방로인지 알 수 없어 국립공원에만 붙은 것의 수. 지난 이력은 세지 않는다")
    source: PublicCollectedSource


class PublicPark(BaseModel):
    id: str
    name: str
    control_count: int | None = Field(description="국립공원에 붙은 통제 공지와 이력의 수. 통제 자료를 받은 적이 없으면 비어 있다")


class PublicParkTrail(BaseModel):
    id: str
    name: str
    length_meters: int | None
    control_count: int | None


class PublicPlaceDetail(BaseModel):
    id: str
    kind: Kind
    icon: str
    label: str = Field(description="자연휴양림, 탐방안내소 같은 종류 이름")
    name: str
    longitude: float | None
    latitude: float | None
    address: str | None
    phone_number: str | None
    homepage_url: str | None
    operating_status: str | None
    facts: list[PublicFact]
    source: PublicSource
    trail_id: str | None = Field(default=None, description="산길 코스의 번호로 물었을 때 그 산. `/v1/public/trails/{trail_id}`")
    retired_at: datetime | None = Field(default=None, description="원천에서 사라진 것을 확인한 시각. 나머지 값은 마지막 내용이다")
    nearby_trails: list[PublicNearby] = Field(description="직선거리 20km 안의 산길. 가까운 순서로 5개까지이고 없으면 비어 있다")
    location_source: Literal["source", "address"] | None = Field(
        description="위치의 출처. `address`는 자료에 좌표가 없어 주소로 찾은 것이다. 비어 있으면 위치를 모르고 지도에도 없다")
    sections: list[PublicSection]
    controls: PublicControls | None = Field(description="국립공원과 국립공원 탐방로에만 있다. 통제 자료를 받은 적이 없으면 비어 있다")
    park: PublicPark | None = Field(description="이 장소가 있는 국립공원. 확실할 때만 있다")
    trails: list[PublicParkTrail] = Field(description="국립공원의 탐방로 전체. 다른 장소는 비어 있다")
    lines: list[list[tuple[float, float]]] = Field(description="길의 선. 조각마다 하나이고 경도, 위도 순서다. 선이 없는 장소는 비어 있다")


class PublicCourse(BaseModel):
    id: UUID
    label: str = Field(description="`12번 길`이나 `먼멧재길`")
    start_name: str | None = Field(description="시작점 400m 안의 탐방안내소")
    length_meters: int
    ascent_meters: int | None = Field(description="다듬은 고도로 더한 오르막")
    descent_meters: int | None
    highest_meters: int | None
    lowest_meters: int | None
    profile: list[int] | None = Field(description="같은 간격으로 고른 고도(m), 최대 64점")
    is_loop: bool = Field(description="시작점과 끝점이 300m 안이다")
    part_count: int = Field(description="원본 기록이 끊긴 조각 수. 2 이상이면 화면에 알린다")
    lines: list[list[tuple[float, float]]] = Field(description="조각마다 하나. 경도, 위도")
    sections: list[PublicSection]


class PublicTrail(BaseModel):
    id: str
    name: str
    longitude: float
    latitude: float
    source: PublicSource
    courses: list[PublicCourse]
    facilities: list[PublicPlace] = Field(description="산길 둘레의 탐방안내소와 대피소")
    sections: list[PublicSection] = Field(description="산 소개")
    park: PublicPark | None = Field(description="이 산의 국립공원. 확실할 때만 있다")


class PublicSearchResult(BaseModel):
    items: list[PublicSearchItem]
    truncated: bool


#: 가까운 산길로 보여 줄 직선거리(m). 자연휴양림 다섯 곳 가운데 네 곳은 이 안에 산길이 있다. 더 멀면 가깝다고 하기 어렵다.
NEARBY_METERS = 20_000.0

_WON = re.compile(r"(?<![\d,])(\d{4,})\s*원")


def _list(value: Any) -> str | None:
    """원천은 여러 값을 `+`로 잇는다."""
    text = ", ".join(part for piece in str(value or "").split("+") if (part := " ".join(piece.split())))
    return text or None


def _fee(value: Any) -> str | None:
    text = _list(value)
    if text in {"0", "무", "없음", "무료"}:
        return "무료"
    return _WON.sub(lambda match: f" {int(match.group(1)):,}원", text).replace("  ", " ").strip() if text else None


def _stay(attributes: dict[str, Any]) -> str | None:
    available = attributes.get("accommodation_available")
    if available == "N":
        return "없음"
    if available != "Y":
        return None
    capacity = str(attributes.get("capacity") or "")
    return f"가능, 하루 {int(capacity):,}명까지" if capacity.isdecimal() and int(capacity) else "가능"


def place_facts(source: str, attributes: dict[str, Any]) -> list[PublicFact]:
    """상세에 보여 줄 값. 여기 적은 것만 나간다. 값이 없으면 줄을 만들지 않는다."""
    area = attributes.get("area_square_meters")
    facts: dict[str, Any] = {
        "krforest_recreation_forests": lambda: {
            "입장료": _fee(attributes.get("entrance_fee")), "숙박": _stay(attributes),
            "시설": _list(attributes.get("main_facilities")), "운영": attributes.get("institution_name")},
        "krforest_arboretums": lambda: {"운영": attributes.get("owner_type")},
        "knps_shelters": lambda: {"관리": attributes.get("park_office_name"),
                                  "지은 해": f"{year}년" if (year := attributes.get("built_year")) else None},
        "knps_campgrounds": lambda: {"자리": f"{count}면" if (count := attributes.get("site_count")) else None,
                                     "요금": {True: "유료", False: "무료"}.get(attributes.get("fee_charged"))},
        "knps_visitor_centers": lambda: {"휠체어": {True: "이용할 수 있음"}.get(attributes.get("wheelchair_accessible"))},
        "knps_restrooms": lambda: {"휠체어": {True: "이용할 수 있음"}.get(attributes.get("wheelchair_accessible"))},
        "knps_geosites": lambda: {"지질공원": attributes.get("geopark_name"), "인증": attributes.get("designation"),
                                  "넓이": f"{int(area):,}㎡" if str(area or "").isdecimal() else None},
    }.get(source, dict)()
    return [PublicFact(label=label, value=str(value)) for label, value in facts.items() if value]


HOMEPAGE = re.compile(r"https?://[\w-]+(?:\.[\w-]+)+(?::\d{1,5})?(?:[/?#][^\s<>\"\\^`{|}]*)?", re.IGNORECASE)


def _homepage(value: str | None) -> str | None:
    """원천의 주소는 그대로 링크가 된다. 브라우저가 읽을 수 있는 http와 https 주소만 낸다."""
    value = (value or "").strip()
    try:
        return value if HOMEPAGE.fullmatch(value) and urlsplit(value).port != 0 else None
    except ValueError:  # 65535를 넘는 포트
        return None


def _bounds(bounds: Annotated[Bounds, Depends(bounds_query)]) -> Bounds:
    west, south, east, north = bounds
    if not (west < east and south < north):  # NaN도 여기서 걸린다.
        raise HTTPException(422, "범위는 서<동, 남<북이어야 합니다.")
    return max(west, KOREA[0]), max(south, KOREA[1]), min(east, KOREA[2]), min(north, KOREA[3])


def _unavailable() -> HTTPException:
    return HTTPException(503, "지금은 자료를 읽을 수 없습니다. 잠시 뒤 다시 시도하세요.", headers={"Retry-After": "10"})


async def _read[T](slots: asyncio.Semaphore, session: AsyncSession, action: Callable[[], Awaitable[T]]) -> T:
    """차례를 기다려 한 번 읽고 연결을 돌려준다. DB가 바쁘거나 멈췄으면 내부 사정을 적지 않고 503으로 답한다."""
    try:
        async with asyncio.timeout(READ_SECONDS), slots:
            await begin_snapshot(session)
            result = await action()
            await end_snapshot(session)
            return result
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        raise _unavailable() from exc


def _public(place: Place | catalogs.Facility) -> dict[str, Any]:
    return {"id": place.id, "kind": place.kind, "icon": place.icon, "name": place.name, "caption": place.caption,
            "longitude": None if place.longitude is None else round(place.longitude, 5),
            "latitude": None if place.latitude is None else round(place.latitude, 5)}


def render_map(
    catalog: Catalog, bbox: tuple[float, float, float, float], kinds: list[Kind], zoom: float, facilities: Sequence[catalogs.Facility] = (),
) -> PublicMap:
    places = [*catalogs.in_view(catalog, bbox, kinds, zoom), *facilities]
    truncated = len(places) > MAX_ITEMS
    clusters = catalogs.clusters_of(places, zoom, MAX_ITEMS if truncated else None)
    member = {index: number for number, cluster in enumerate(clusters) for index in cluster.members}

    return PublicMap(
        counts=dict(Counter(place.kind for place in places)), truncated=truncated,
        items=[PublicMapItem(**_public(place), cluster=member.get(index)) for index, place in enumerate(places)
               if not (truncated and index in member)],
        clusters=[PublicCluster(longitude=round(cluster.longitude, 5), latitude=round(cluster.latitude, 5),
                                count=len(cluster.members), same_spot=catalogs.stays_together([places[i] for i in cluster.members])) for cluster in clusters],
        hidden=[PublicHidden(kind=catalogs.PLACE_DATASETS[key][0], label=catalogs.PLACE_DATASETS[key][2], min_zoom=catalogs.MIN_ZOOMS[key])
                for key in catalogs.hidden_datasets(kinds, zoom, max(bbox[2] - bbox[0], bbox[3] - bbox[1]))])


def _source(row: Any) -> PublicSource:
    values = catalogs.dataset_source(row.source, row.subset)
    # 휴양림은 자료마다가 아니라 항목마다 기준일이 있다.
    return PublicSource(**{**values, "reference_date": row.attributes_json.get("reference_date") or values["reference_date"]})


def render_place(
    catalog: Catalog, row: Any, place: Place | None, geometry: bytes | None = None, tolerance: float = LINE_TOLERANCE, *, now: datetime | None = None,
) -> PublicPlaceDetail:
    """`now`는 시간대가 없는 한국 시각이다."""
    now = now or now_utc().astimezone(KST).replace(tzinfo=None)
    if row.source == catalogs.COURSES:
        kind, icon, label = "trail", "trail", "산길"
    else:
        kind, icon, label = (place.kind, place.icon, place.label) if place else catalogs.PLACE_DATASETS[row.source]
    trail_id = catalog.course_trails.get(str(row.place_id))
    park = details.place_park(catalog, row)
    in_park = row.source in (catalogs.AREAS, catalogs.TRAILS)
    # 국립공원은 넓고 공단 탐방로는 그 공원의 길이라 가까운 산길을 따로 보이지 않는다.
    near = catalogs.nearest_trails(place, catalog.trails.values(), 5, NEARBY_METERS) if (
        place and place.longitude is not None and not row.retired_at and not in_park) else []
    attached = details.attached_to(catalog, row, place)
    sites = place.repeated if place else ()
    phone, phone_source = borrowed(row, sites, "phone_number")
    homepage, homepage_source = borrowed(row, sites, "homepage_url", _homepage)
    facts = [*place_facts(row.source, row.attributes_json),
             *(PublicFact(**fact) for fact in details.facts_of(details.added_facts(row.source, row.attributes_json, attached)))]
    if name := other_name(row.name, sites):
        facts.append(PublicFact(label="다른 이름", value=name))
    # 같은 자료의 옛 기록은 출처가 이미 적혀 있다.
    named = [site.source for site in sites if other_name(row.name, [site])]
    if used := dict.fromkeys(source for source in (*named, phone_source, homepage_source) if source and source != row.source):
        facts.append(PublicFact(label="함께 쓴 자료", value=", ".join(DATASETS[source].attribution for source in used)))
    return PublicPlaceDetail(
        id=str(row.place_id), kind=kind, icon=icon, label=label, name=row.name,
        longitude=place.longitude if place else row.longitude, latitude=place.latitude if place else row.latitude,
        address=row.address, phone_number=phone, homepage_url=homepage,
        operating_status=row.operating_status, facts=facts, source=_source(row),
        trail_id=trail_id, retired_at=serialize_utc(row.retired_at) if row.retired_at else None,
        nearby_trails=[PublicNearby(**_public(other), distance_meters=round(meters)) for other, meters in near],
        location_source=place.located if place else None if row.longitude is None else "source",
        sections=details.place_sections(catalog, row, attached, now.date()),
        controls=details.controls_of(catalog, row, park, now) if in_park else None, park=details.park_link(catalog, row),
        trails=details.park_trails(catalog, place) if place and row.source == catalogs.AREAS else [],
        lines=_lines(geometry, tolerance) if geometry else [])


def _kinds(key: str) -> list[Kind]:
    """자료를 쓰는 종류. 상세에 붙는 자료는 붙는 장소의 종류다."""
    supplement = DATASETS[key].supplement
    used = [catalogs.PLACE_DATASETS[item][0] if item in catalogs.PLACE_DATASETS else "trail" for item in (supplement.targets if supplement else (key,))]
    return list(dict.fromkeys(used))


def render_sources(catalog: Catalog) -> PublicSourceList:
    keys = [*((key, None) for key in catalogs.PLACE_DATASETS), *((catalogs.COURSES, item) for item in catalogs.TRAIL_SUBSETS),
            *((key, None) for key in catalogs.ATTACHED)]
    items = [PublicSourceState(
        **catalogs.dataset_source(key, subset), group=catalogs.agency(DATASETS[key].attribution), kinds=_kinds(key),
        collected_at=serialize_utc(when) if (when := catalog.last_success.get(key)) else None) for key, subset in keys]
    groups = list(dict.fromkeys(item.group for item in items))
    return PublicSourceList(items=sorted(items, key=lambda item: groups.index(item.group)))


def _lines(data: bytes, tolerance: float) -> list[list[tuple[float, float]]]:
    from shapely import from_wkb  # 산길을 열 때만 쓴다.

    shape = from_wkb(data).simplify(tolerance, preserve_topology=False)
    parts = getattr(shape, "geoms", [shape])
    return [[(round(x, 5), round(y, 5)) for x, y in part.coords] for part in parts]


def _ends(data: bytes) -> tuple[tuple[float, float], tuple[float, float]]:
    shape = to_geojson(data)
    lines = [shape["coordinates"]] if shape["type"] == "LineString" else shape["coordinates"]
    return lines[0][0], lines[-1][-1]


def render_trail(catalog: Catalog, trail: catalogs.Trail, geometries: dict[int, bytes], tolerance: float = LINE_TOLERANCE) -> PublicTrail:
    centers = [place for place in catalog.places if place.icon == "information"]
    courses, west, south, east, north = [], 180.0, 90.0, -180.0, -90.0
    for course in trail.courses:
        data = geometries.get(course.feature_id)
        if data is None:
            continue  # 목록을 읽은 뒤 은퇴하거나 바뀐 코스다. 다음 갱신에 빠진다.
        lines, (start, end) = _lines(data, tolerance), _ends(data)
        for line in lines:
            west, south = min(west, *(x for x, _ in line)), min(south, *(y for _, y in line))
            east, north = max(east, *(x for x, _ in line)), max(north, *(y for _, y in line))
        values = course.attributes
        near = catalogs.nearest(course, centers, 1, START_METERS)
        highest, lowest = values.get("elevation_max"), values.get("elevation_min")
        courses.append(PublicCourse(
            id=UUID(course.place_id), label=course.label, start_name=near[0][0].name if near else None,
            length_meters=round(values["length_meters"]), ascent_meters=values.get("ascent_meters"),
            descent_meters=values.get("descent_meters"), highest_meters=None if highest is None else round(highest),
            lowest_meters=None if lowest is None else round(lowest), profile=values.get("elevation_profile"),
            is_loop=haversine_meters((start[1], start[0]), (end[1], end[0])) <= LOOP_METERS,
            part_count=values["part_count"], lines=lines, sections=details.course_sections(catalog, course.feature_id)))
    margin = FACILITY_MARGIN
    around = [place for place in catalog.places if place.icon in {"information", "shelter"}
              and west - margin <= place.longitude <= east + margin and south - margin <= place.latitude <= north + margin]
    return PublicTrail(
        id=trail.place.id, name=trail.place.name, longitude=round(trail.place.longitude, 5), latitude=round(trail.place.latitude, 5),
        source=PublicSource(**catalogs.dataset_source(catalogs.COURSES, trail.subset)), courses=courses,
        facilities=[PublicPlace(**_public(place)) for place in around],
        sections=details.mountain_sections(catalog, trail), park=details.mountain_park_link(catalog, trail))


def _packed(model: BaseModel) -> tuple[bytes, str]:
    body = model.model_dump_json().encode()
    return gzip.compress(body, 6, mtime=0), f'W/"{sha256(body).hexdigest()[:32]}"'


def _pack_lines(render: Callable[[float], BaseModel]) -> tuple[bytes, str]:
    """긴 길은 상한에 맞을 때까지 선의 오차를 두 배씩 늘린다."""
    tolerance = LINE_TOLERANCE
    while True:
        packed = _packed(render(tolerance))
        if len(packed[0]) <= MAX_TRAIL_BYTES or tolerance > 0.001:
            return packed
        tolerance *= 2


def _respond(request: Request, packed: tuple[bytes, str]) -> Response:
    body, etag = packed
    headers = {"ETag": etag, "Cache-Control": CACHE_CONTROL, "Vary": "Accept-Encoding"}
    known = {part.strip().removeprefix("W/") for part in request.headers.get("if-none-match", "").split(",")}
    if etag.removeprefix("W/") in known or "*" in known:
        return Response(status_code=304, headers=headers)
    if accepts_gzip(request.headers.get("accept-encoding", "")):
        return Response(body, media_type="application/json", headers={**headers, "Content-Encoding": "gzip"})
    return Response(gzip.decompress(body), media_type="application/json", headers=headers)


Kinds = Annotated[list[Literal["trail", "forest", "park", "geosite", "restroom"]] | None,
                  Query(description="종류. 여러 번 쓴다. 없으면 화장실을 뺀 전체다", max_length=len(KINDS))]
NOT_FOUND = {404: {"description": "없는 번호"}}
DEFAULT_KINDS: list[Kind] = [kind for kind in KINDS if kind != "restroom"]


def build_public_router(
    get_db: Callable[..., AsyncIterator[AsyncSession]], get_sessions: Callable[..., async_sessionmaker[AsyncSession]],
) -> APIRouter:
    catalog_store, reading, running = PublicCatalog(), asyncio.Semaphore(MAX_READING), 0
    #: 산길은 선을 읽고 줄이는 데 오래 걸려 만든 응답을 두고 쓴다. 다 합쳐 5MB쯤이다.
    trail_cache: dict[tuple[int, str], tuple[bytes, str]] = {}

    async def limit_running() -> AsyncIterator[None]:
        nonlocal running
        if running >= MAX_RUNNING:
            raise HTTPException(429, "요청이 몰렸습니다. 잠시 뒤 다시 시도하세요.", headers={"Retry-After": "2"})
        running += 1
        try:
            yield
        finally:
            running -= 1

    async def current(sessions: async_sessionmaker[AsyncSession] = Depends(get_sessions)) -> Catalog:
        try:
            return await catalog_store.get(sessions)
        except CatalogUnavailableError:
            raise _unavailable() from None

    router = APIRouter(prefix="/public", dependencies=[Depends(limit_running)], tags=["public"])

    @router.head("/map", include_in_schema=False)
    @router.get("/map", response_model=PublicMap)
    async def public_map(
        request: Request,
        bounds: Annotated[Bounds, Depends(_bounds)],
        zoom: Annotated[float, Query(ge=4, le=20, description="타일 512px 기준 확대 단계")],
        kinds: Kinds = None,
        catalog: Catalog = Depends(current), session: AsyncSession = Depends(get_db),
    ) -> Response:
        """화면 안의 장소와 묶음. 목록에 쓰는 수와 지도에 그리는 수가 언제나 같다."""
        wanted = kinds or DEFAULT_KINDS
        facilities = (await _read(reading, session, lambda: catalogs.facilities_in(session, bounds))
                      if catalogs.shows_facilities(bounds, wanted, zoom) else [])
        return _respond(request, await to_thread.run_sync(
            lambda: _packed(render_map(catalog, bounds, wanted, zoom, facilities))))

    @router.head("/search", include_in_schema=False)
    @router.get("/search", response_model=PublicSearchResult)
    async def public_search(
        request: Request, q: Annotated[str, Query(min_length=2, max_length=40)], kinds: Kinds = None,
        catalog: Catalog = Depends(current),
    ) -> Response:
        """이름과 주소로 찾는다."""
        word = " ".join(q.split())
        if len(word) < 2:
            raise HTTPException(422, "검색어는 두 글자 이상입니다.")
        found = catalogs.search(catalog, word, kinds or DEFAULT_KINDS, MAX_SEARCH + 1)
        return _respond(request, _packed(PublicSearchResult(
            items=[PublicSearchItem(**_public(place)) for place in found[:MAX_SEARCH]], truncated=len(found) > MAX_SEARCH)))

    @router.head("/sources", include_in_schema=False)
    @router.get("/sources", response_model=PublicSourceList)
    async def public_sources(request: Request, catalog: Catalog = Depends(current)) -> Response:
        """지도에 쓴 자료의 출처, 기준일, 받은 시각. 같은 기관의 자료를 이어서 준다."""
        return _respond(request, _packed(render_sources(catalog)))

    @router.head("/places/{place_id}", include_in_schema=False)
    @router.get("/places/{place_id}", response_model=PublicPlaceDetail, responses=NOT_FOUND)
    async def public_place(
        request: Request, place_id: UUID, catalog: Catalog = Depends(current), session: AsyncSession = Depends(get_db),
    ) -> Response:
        """장소 하나. 은퇴한 장소는 마지막 내용과 `retired_at`을 준다."""
        place = catalog.by_id.get(str(place_id))
        row = place.row if place else None
        if row is None:
            row = await _read(reading, session, lambda: catalogs.find_stored(session, place_id))
            if row is None:
                raise HTTPException(404, "없는 장소입니다.")
            place = catalog.by_id.get(str(row.place_id))
            if place is None and row.source == catalogs.FACILITIES and not row.retired_at:
                place = catalogs.place_of(row)
        if row.source not in LINED:
            return _respond(request, _packed(render_place(catalog, row, place)))
        geometry = (await _read(reading, session, lambda: catalogs.course_geometries(session, [row.id]))).get(row.id)
        return _respond(request, await to_thread.run_sync(
            _pack_lines, lambda tolerance: render_place(catalog, row, place, geometry, tolerance)))

    @router.head("/trails/{trail_id}", include_in_schema=False)
    @router.get("/trails/{trail_id}", response_model=PublicTrail, responses=NOT_FOUND)
    async def public_trail(
        request: Request, trail_id: str, catalog: Catalog = Depends(current), session: AsyncSession = Depends(get_db),
    ) -> Response:
        """산이나 둘레길 하나의 산길 전체. 선과 고도 단면이 함께 온다."""
        trail = catalog.trails.get(trail_id)
        if trail is None:
            raise HTTPException(404, "없는 산길입니다.")
        key = (catalog.version, trail_id)
        if (packed := trail_cache.get(key)) is None:
            geometries = await _read(reading, session, lambda: catalogs.course_geometries(
                session, [course.feature_id for course in trail.courses]))
            packed = await to_thread.run_sync(_pack_lines, lambda tolerance: render_trail(catalog, trail, geometries, tolerance))
            for old in [old for old in trail_cache if old[0] != key[0]]:
                del trail_cache[old]
            trail_cache[key] = packed
        return _respond(request, packed)

    return router
