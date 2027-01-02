"""공개 지도가 보여 주는 장소 목록. 수집이 끝난 자료를 한 번 읽어 메모리에 두고 모든 공개 요청이 함께 쓴다.

자료는 거의 한 달에 한 번 바뀐다. 요청마다 DB를 읽지 않으므로 공개 요청이 몰려도 수집과 관리 화면이 쓰는 연결이
줄지 않는다. 1분에 한 번 마지막 성공 시각을 보고 달라졌으면 다시 읽는다. 다시 읽지 못하면 갖고 있던 목록을 계속 쓴다.

- 산길은 산이나 둘레길 이름 하나로 묶는다. 원천의 코스 이름이 번호뿐이라 낱개로는 고를 수 없다.
- 휴양림은 두 자료에 함께 있다. 이름과 위치가 맞으면 표준데이터만 보여 준다(`same_forests.py`).
- 숲길 시설은 6만 곳이 넘어 따로 둔다. 지도에 그릴 값만 칸으로 나눠 들고 있고 상세는 DB에서 읽는다. 자기 자료가 바뀔 때만 다시 읽는다.
- 국립공원 탐방로와 위치를 모르는 곳은 지도에 없고 검색과 국립공원 상세에서 연다(`Catalog.unmapped`).
- 상세에 붙는 자료(`ATTACHED`)도 함께 읽어 둔다. 화면의 문구는 `public_details.py`가 만든다.
- 읽을 수 없는 행은 건너뛰고 수를 로그에 남긴다. 행 하나 때문에 지도 전체가 멈추지 않는다.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from time import monotonic
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import AddressPosition, ForestCollectionState, PlaceId, SourceFeature, SourceFeatureSupplement
from app.service_exports import begin_snapshot
from app.services.mountain_courses import COURSE_DATES, COURSE_SUBSETS, TOP_100_SUBSET
from app.services.address_positions import is_placeholder
from app.services.park_supplements import AREAS, TRAILS, office_park, park_key
from app.services.same_forests import SITES, STANDARD, match_forests
from app.services.source_feature_identity import haversine_meters
from app.services.source_features import DATASETS

logger = logging.getLogger(__name__)

Kind = Literal["trail", "forest", "park", "geosite", "restroom"]
KINDS: tuple[Kind, ...] = ("trail", "forest", "park", "geosite", "restroom")
#: 숲길 시설과 봉우리.
FACILITIES, PEAKS = "krmount_trail_facilities", "krmount_peaks"
SCENERY, VIEWPOINTS = "knps_scenic_resources", "knps_viewpoints"
GARDENS = "krforest_gardens"
#: 데이터셋 → 종류, 아이콘, 종류 이름. 여기에 없는 데이터셋은 공개하지 않는다. 같은 기관끼리 이어 적는다(출처 화면의 순서).
PLACE_DATASETS: dict[str, tuple[Kind, str, str]] = {
    AREAS: ("park", "national", "국립공원"),
    TRAILS: ("trail", "path", "국립공원 탐방로"),
    "knps_visitor_centers": ("park", "information", "탐방안내소"),
    "knps_shelters": ("park", "shelter", "대피소"),
    "knps_campgrounds": ("park", "campsite", "야영장"),
    "knps_geosites": ("geosite", "geosite", "지질명소"),
    SCENERY: ("geosite", "scenery", "경관자원"),
    VIEWPOINTS: ("geosite", "view", "조망점"),
    "knps_restrooms": ("restroom", "restroom", "화장실"),
    "krforest_recreation_forests": ("forest", "forest", "자연휴양림"),
    "krforest_arboretums": ("forest", "garden", "수목원"),
    "krforest_welfare": ("forest", "welfare", "산림복지시설"),
    GARDENS: ("forest", "flowers", "정원"),
    "krforest_kid_forests": ("forest", "kids", "유아숲체험원"),
    "krforest_renowned_forests": ("forest", "fine", "명품숲"),
    "krforest_barrier_free_trails": ("trail", "access", "무장애나눔길"),
    PEAKS: ("trail", "peak", "봉우리"),
    FACILITIES: ("restroom", "sign", "숲길 시설"),
    "krforest_ecotour_places": ("geosite", "eco", "생태관광지"),
}
#: 종류를 먼저 적는 장소. 이름만으로 무엇인지 알기 어렵다.
LABELED = frozenset(key for key, (_kind, icon, _label) in PLACE_DATASETS.items() if icon in {
    "national", "path", "scenery", "view", "flowers", "kids", "fine", "access", "peak", "sign", "eco"})
#: 상세에만 붙는 자료. 상세에 보이지 않는 보강 자료는 넣지 않는다.
ATTACHED = (
    "knps_trail_controls", "knps_visit_courses", "knps_trail_sections", "knps_camp_shelters", "knps_park_overviews", "knps_reservation_units",
    "krforest_recreation_details", "krforest_arboretum_details", "krforest_healing_forests", "krforest_top_mountains", "krforest_trail_grades")
#: 숲길 시설의 종류 코드 가운데 뜻을 확인한 것. 원천에 설명이 없어, 그 코드가 붙은 이름의 열에 아홉이 같은 것을 가리킬 때만 적었다.
FACILITY_TYPES = {"TOILET": "화장실", "SPRING": "약수터", "REST": "쉼터", "SIGN": "갈림길", "PEAK": "봉우리", "PHOTO": "포토존"}
#: 지도에 내지 않는 숲길 시설. 음식점과 가게는 문을 닫았는지 알 수 없다.
HIDDEN_FACILITIES = ("FOOD", "STORE")
COURSES = "krmount_courses"
PUBLIC_DATASETS = (*PLACE_DATASETS, COURSES, *ATTACHED)
#: 산길로 묶는 자료. 국가숲길에 있는 이름은 앞의 자료를 쓴다. 종주길과 전국 주요 봉우리는 넣지 않는다.
TRAIL_SUBSETS = (TOP_100_SUBSET, "15108080", "15098179")
#: 화장실은 600곳이라 이보다 넓게 보면 내지 않는다.
RESTROOM_MIN_ZOOM = 11.0
#: 수가 많아 이 단계부터 나오는 자료.
MIN_ZOOMS = {"knps_restrooms": RESTROOM_MIN_ZOOM, SCENERY: 10.0, VIEWPOINTS: 10.0, PEAKS: 11.0, FACILITIES: 13.0}
#: 숲길 시설을 내는 가장 넓은 범위(도). 확대 단계와 다르게 넓은 범위를 물으면 6만 곳을 모두 훑게 된다.
MAX_FACILITY_SPAN = 0.5
#: 숲길 시설을 나눠 두는 칸의 크기(도).
FACILITY_CELL = 0.05
#: 이름이 같은 국립공원과 산이 이보다 멀면 다른 산이다.
SAME_MOUNTAIN_METERS = 20_000.0
PARK_LABEL = "국립공원"
#: 이름이 다르지만 같은 곳인 산 → 국립공원.
PARK_MOUNTAINS = {"변산": "변산반도"}
#: 이 확대 단계부터 산을 묶지 않는다. 지도에서 산 이름이 사라지지 않게 한다. 산끼리는 여기서 겹치지 않는다.
TRAIL_MIN_ZOOM = 9.0
#: 지도를 가장 크게 확대한 단계. 웹의 MAX_ZOOM과 같다.
MAX_ZOOM = 18.0
#: 목록을 읽는 시간의 상한. 목록이 아직 없으면 요청이 이만큼 기다린다.
CHECK_SECONDS, RETRY_SECONDS, LOAD_SECONDS = 60.0, 10.0, 30.0
#: 장소 번호만 바뀌면(Map 번호 이어받기) 성공 시각이 그대로다. 그때도 늦지 않게 다시 읽는다.
MAX_AGE_SECONDS = 3600.0
CLUSTER_PIXELS, MERGE_PIXELS = 64.0, 40.0


@dataclass(frozen=True)
class Place:
    """지도와 목록에 나오는 한 곳. 산길은 산 하나가 한 곳이고 `id`가 산 이름이다."""

    id: str
    kind: Kind
    icon: str
    label: str
    name: str
    #: 지도에 없는 곳은 비어 있다. `Catalog.places`에 든 곳은 언제나 값이 있다.
    longitude: float | None
    latitude: float | None
    caption: str
    row: Any = None
    #: 소문자로 바꾼 검색 대상. 이름, 주소, 지역.
    text: str = ""
    #: 이 휴양림에 합친 행. 목록에는 이 장소만 나온다.
    repeated: tuple[Any, ...] = ()
    #: 어디인지 알 수 없는 곳. 검색에서 이름이 제대로 있는 곳보다 뒤에 둔다.
    vague: bool = False
    #: 좌표가 자료의 것인지, 주소로 찾은 것인지.
    located: Literal["source", "address"] | None = None


@dataclass(frozen=True, slots=True)
class Facility:
    """숲길 시설. 수가 많아 지도에 그릴 값만 둔다."""

    id: str
    name: str
    longitude: float
    latitude: float
    caption: str
    kind: Kind = "restroom"
    icon: str = "sign"


@dataclass(frozen=True, slots=True)
class Attached:
    """상세에 붙는 보강 자료 한 건."""

    id: int
    source: str
    subset: str | None
    name: str
    address: str | None
    attributes: dict[str, Any]
    match: str


type Facilities = dict[tuple[int, int], tuple[Facility, ...]]


@dataclass(frozen=True)
class Course:
    place_id: str
    feature_id: int
    #: 화면에 적을 번호나 이름. `12번 길`, `먼멧재길`.
    label: str
    longitude: float
    latitude: float
    attributes: dict[str, Any]


@dataclass(frozen=True)
class Trail:
    place: Place
    subset: str
    courses: tuple[Course, ...]


@dataclass(frozen=True)
class Catalog:
    signature: tuple[Any, ...]
    #: 다시 읽을 때마다 하나씩 오른다. 응답을 갈무리해 둔 쪽이 옛것을 버리는 기준이다.
    version: int = 0
    places: tuple[Place, ...] = ()
    #: 지도에 없고 검색과 상세에만 있는 곳.
    unmapped: tuple[Place, ...] = ()
    #: 칸(`FACILITY_CELL`) → 숲길 시설.
    facilities: Facilities = field(default_factory=dict)
    #: 붙일 곳의 `SourceFeature.id` → 보강 자료.
    attached: dict[int, tuple[Attached, ...]] = field(default_factory=dict)
    #: 국립공원 이름(`지리산`) → 장소와 그 공원의 탐방로.
    parks: dict[str, Place] = field(default_factory=dict)
    park_trails: dict[str, tuple[Place, ...]] = field(default_factory=dict)
    trails: dict[str, Trail] = field(default_factory=dict)
    by_id: dict[str, Place] = field(default_factory=dict)
    #: 코스 번호 → 산 이름.
    course_trails: dict[str, str] = field(default_factory=dict)
    last_success: dict[str, Any] = field(default_factory=dict)


@dataclass
class Cluster:
    longitude: float
    latitude: float
    members: list[int]


def distance(a: Place | Course, b: Place | Course) -> float:
    return haversine_meters((a.latitude, a.longitude), (b.latitude, b.longitude))


def kilometers(meters: float) -> str:
    return f"{meters / 1000:.1f}km"


def without_repeated_forests(places: Sequence[Place]) -> list[Place]:
    """같은 휴양림은 대표만 남긴다(`same_forests.py`). 숨긴 기록의 이름과 주소로도 찾게 한다."""
    same = match_forests(place.row for place in places)
    texts = {place.row.id: place.text for place in places}
    kept = []
    for place in places:
        if place.row.retired_at or place.row.id in same.shown:
            continue
        if others := same.repeated.get(place.row.id):
            place = replace(place, repeated=tuple(others), text=" ".join((place.text, *(texts[other.id] for other in others))))
        kept.append(place)
    return kept


def length_text(meters: float) -> str:
    return kilometers(meters) if meters >= 1000 else f"{round(meters)}m"


def peak_height(attributes: dict[str, Any]) -> int | None:
    """봉우리의 높이. 설명에 적힌 `해발 1430m`를 먼저 쓴다. 높이 열은 조사할 때 기기로 잰 값이라 수십 m씩 다르다."""
    written = re.search(r"(?<!\d)(\d{3,4}|\d,\d{3})(?:\.\d+)?\s*m", str(attributes.get("description") or ""), re.IGNORECASE)
    value = written[1].replace(",", "") if written else attributes.get("altitude")
    return round(float(value)) if value else None


def park_of(row: Any) -> str | None:
    """장소가 있는 국립공원의 이름(`지리산`). 자료에 적힌 공원이나 사무소로만 정한다."""
    if row.source not in _IN_PARKS:
        return None
    return park_key(row.attributes_json.get("park_name")) or office_park(row.attributes_json)


_IN_PARKS = frozenset(key for key in PLACE_DATASETS if key.startswith("knps_") and key not in {AREAS, "knps_geosites"})


def _where(row: Any) -> str:
    """새로 더한 장소의 둘째 줄에서 종류 다음에 적는 말."""
    attributes = row.attributes_json
    park = f"{name} 국립공원" if (name := park_of(row)) else None
    if row.source == AREAS:
        # 넓이는 적지 않는다. 경계 자료와 공원 개요의 값이 달라 상세와 어긋난다.
        parts = [f"{year}년 지정" if (year := attributes.get("designated_year")) else None]
    elif row.source == TRAILS:
        parts = [park, length_text(attributes["length_meters"])]
    elif row.source == PEAKS:
        height = peak_height(attributes)
        parts = [attributes.get("trail_name"), f"{height:,}m" if height else None]
    elif row.source == "krforest_barrier_free_trails":
        parts = [length_text(attributes["length_meters"])]
    elif row.source == FACILITIES:
        parts = [attributes.get("trail_name")]
    else:
        parts = [park or row.address]
    return ", ".join(part for part in parts if part)


def is_public(row: Any) -> bool:
    """데이터셋은 공개해도 내지 않는 행. 국립공원이 아닌 보호지역, 지질명소와 같은 경관자원, 음식점과 가게다."""
    attributes = row.attributes_json
    if row.source == AREAS:
        return attributes.get("area_kind") == "national_park"
    if row.source == SCENERY:
        return not attributes.get("duplicate_of")
    return row.source != FACILITIES or attributes.get("place_type_code") not in HIDDEN_FACILITIES


def place_of(row: Any) -> Place:
    kind, icon, label = PLACE_DATASETS[row.source]
    attributes = row.attributes_json
    if row.source in LABELED:
        if row.source == FACILITIES:
            label = FACILITY_TYPES.get(attributes.get("place_type_code"), label)
        located = "source" if row.longitude is not None else "address" if row.found_longitude is not None else None
        longitude, latitude = (row.longitude, row.latitude) if located == "source" else (row.found_longitude, row.found_latitude)
        where = _where(row)
        return Place(
            id=str(row.place_id), kind=kind, icon=icon, label=label, name=row.name, longitude=longitude, latitude=latitude,
            caption=f"{label}, {where}" if where else label, row=row, located=located,
            vague=row.source == GARDENS and is_placeholder(row.address),
            text=f"{row.name} {where} {row.address or ''} {row.region_name or ''}".lower())
    if row.source == "krforest_arboretums" and attributes.get("category") == "휴양림":
        icon, label = "forest", "자연휴양림"
    elif row.source.startswith("knps_") and attributes.get("facility_type"):
        label = attributes["facility_type"]
    where = row.address or (f"{attributes['geopark_name']} 지질공원" if attributes.get("geopark_name") else "")
    return Place(
        id=str(row.place_id), kind=kind, icon=icon, label=label, name=row.name, longitude=row.longitude, latitude=row.latitude,
        caption=where, row=row, text=f"{row.name} {where} {row.region_name or ''}".lower(), located="source")


_NUMBER = re.compile(r"_0*(\d+)$")
_PREFIX = re.compile(r"^\d+[._]\s*")


def _course_label(row: Any, trail: str) -> str:
    """`북한산_0000000012` → `12번 길`, `9900000001_DMZ펀치볼둘레길_01.먼멧재길` → `먼멧재길`."""
    if row.subset == TOP_100_SUBSET:
        return f"{number.group(1)}번 길" if (number := _NUMBER.search(row.name)) else row.name
    name = _PREFIX.sub("", row.name)
    name = _PREFIX.sub("", name.removeprefix(trail).lstrip("_ "))
    return trail if not name or name.startswith("트랙") else name


def _trail_name(row: Any) -> str:
    """산이나 둘레길 이름. 이름이 없거나 화면에 쓸 값이 숫자가 아니면 예외를 올린다."""
    attributes = row.attributes_json
    float(attributes["length_meters"]), int(attributes["part_count"])
    name = attributes["mountain_name"] if row.subset == TOP_100_SUBSET else _PREFIX.sub("", attributes["member"].split("/")[0])
    if not isinstance(name, str) or not name.strip():
        raise ValueError("이름 없는 산길")
    return name


def _readable[T](rows: Iterable[Any], make: Callable[[Any], T]) -> list[tuple[Any, T]]:
    """행마다 `make`를 부르고, 읽을 수 없는 행은 빼고 센다."""
    made, skipped = [], Counter()
    for row in rows:
        try:
            made.append((row, make(row)))
        except (LookupError, TypeError, ValueError, AttributeError):
            skipped[row.source] += 1
    if skipped:
        logger.warning("공개 목록에서 읽을 수 없는 행을 뺐습니다: %s", dict(skipped))
    return made


def _trails(rows: Iterable[Any]) -> list[Trail]:
    grouped: dict[tuple[str, str], list[Any]] = defaultdict(list)
    for row, name in _readable(rows, _trail_name):
        grouped[row.subset, name].append(row)
    trails: dict[str, Trail] = {}
    for (subset, name), members in sorted(grouped.items(), key=lambda item: (TRAIL_SUBSETS.index(item[0][0]), item[0][1])):
        if name in trails:
            continue
        courses = tuple(Course(str(row.place_id), row.id, _course_label(row, name), row.longitude, row.latitude, row.attributes_json)
                        for row in sorted(members, key=lambda row: row.name))
        lengths = [course.attributes["length_meters"] for course in courses]
        spread = kilometers(min(lengths)) if len(courses) == 1 else f"{kilometers(min(lengths))}~{kilometers(max(lengths))}"
        trails[name] = Trail(Place(
            id=name, kind="trail", icon="trail", label="산길", name=name,
            longitude=sum(course.longitude for course in courses) / len(courses),
            latitude=sum(course.latitude for course in courses) / len(courses),
            caption=f"산길 {len(courses)}개, {spread}", text=name.lower()), subset, courses)
    return list(trails.values())


def _without_repeated_peaks(places: Iterable[Place]) -> Iterator[Place]:
    """같은 봉우리를 여러 번 조사한 것은 하나만 낸다. `duplicate_of`가 같은 지점을 가리키면 같은 봉우리다."""
    seen: set[str] = set()
    for place in places:
        if place.row.source == PEAKS:
            same = (place.row.attributes_json.get("duplicate_of") or {}).get("source_entity_id") or place.row.source_entity_id
            if same in seen:
                continue
            seen.add(same)
        yield place


def group_facilities(rows: Iterable[Any]) -> Facilities:
    """숲길 시설을 칸에 나눠 담는다. 둘째 줄의 글은 산마다 같아 하나를 함께 쓴다."""
    cells: dict[tuple[int, int], list[Facility]] = defaultdict(list)
    captions: dict[tuple[str | None, str | None], str] = {}
    for row in rows:
        key = row.code, row.trail_name
        if key not in captions:
            label = FACILITY_TYPES.get(row.code, PLACE_DATASETS[FACILITIES][2])
            captions[key] = f"{label}, {row.trail_name}" if row.trail_name else label
        cells[_cell(row.longitude, row.latitude)].append(
            Facility(str(row.place_id), row.name, row.longitude, row.latitude, captions[key]))
    return {cell: tuple(items) for cell, items in cells.items()}


def _cell(longitude: float, latitude: float) -> tuple[int, int]:
    return math.floor(longitude / FACILITY_CELL), math.floor(latitude / FACILITY_CELL)


def build_catalog(
    signature: tuple[Any, ...], rows: Sequence[Any], attached: Iterable[Any] = (), facilities: Facilities | None = None,
) -> Catalog:
    found = [place for _row, place in _readable((row for row in rows if row.source in PLACE_DATASETS and is_public(row)), place_of)]
    places = list(_without_repeated_peaks(without_repeated_forests(found)))
    mapped = [place for place in places if place.longitude is not None and place.row.source != TRAILS]
    unmapped = [place for place in places if place.longitude is None or place.row.source == TRAILS]
    trails = _trails(row for row in rows if row.source == COURSES)
    shown = (*(trail.place for trail in trails), *mapped)
    links: dict[int, list[Attached]] = defaultdict(list)
    for row in attached:
        links[row.target_id].append(Attached(row.id, row.source, row.subset, row.name, row.address, row.attributes_json, row.match))
    park_trails: dict[str, list[Place]] = defaultdict(list)
    for place in unmapped:
        if place.row.source == TRAILS and (park := park_of(place.row)):
            park_trails[park].append(place)
    return Catalog(
        signature=signature, places=shown, unmapped=tuple(unmapped), trails={trail.place.id: trail for trail in trails},
        by_id={place.id: place for place in (*shown, *unmapped)}, facilities=facilities or {},
        course_trails={course.place_id: trail.place.id for trail in trails for course in trail.courses},
        attached={target: tuple(items) for target, items in links.items()},
        parks={park_key(place.name): place for place in mapped if place.row.source == AREAS},
        park_trails={park: tuple(sorted(items, key=lambda place: place.name)) for park, items in park_trails.items()})


def mountain_park(catalog: Catalog, trail: Trail) -> Place | None:
    """산의 국립공원. 이름이 같고 가까울 때만 잇는다. 같은 이름의 산이 다른 곳에도 있다."""
    park = catalog.parks.get(PARK_MOUNTAINS.get(trail.place.name, trail.place.name))
    return park if park and distance(trail.place, park) <= SAME_MOUNTAIN_METERS else None


def hidden_datasets(kinds: Iterable[Kind], zoom: float, span: float = 0.0) -> list[str]:
    """물은 종류 가운데 이 단계에서는 내지 않는 자료."""
    wanted = set(kinds)
    return [key for key, least in MIN_ZOOMS.items() if PLACE_DATASETS[key][0] in wanted and (
        zoom < least or (key == FACILITIES and span > MAX_FACILITY_SPAN))]


def in_view(catalog: Catalog, bbox: tuple[float, float, float, float], kinds: Iterable[Kind], zoom: float) -> list[Place | Facility]:
    west, south, east, north = bbox
    wanted, hidden = set(kinds), {PLACE_DATASETS[key][1] for key in hidden_datasets(kinds, zoom, max(east - west, north - south))}
    found: list[Place | Facility] = [
        place for place in catalog.places if place.kind in wanted and place.icon not in hidden
        and west <= place.longitude <= east and south <= place.latitude <= north]
    if PLACE_DATASETS[FACILITIES][0] in wanted and PLACE_DATASETS[FACILITIES][1] not in hidden:
        (left, bottom), (right, top) = _cell(west, south), _cell(east, north)
        found += [item for x in range(left, right + 1) for y in range(bottom, top + 1) for item in catalog.facilities.get((x, y), ())
                  if west <= item.longitude <= east and south <= item.latitude <= north]
    return found


def _pixel(longitude: float, latitude: float, scale: float) -> tuple[float, float]:
    sine = math.sin(math.radians(latitude))
    return (longitude + 180) / 360 * scale, (0.5 - math.log((1 + sine) / (1 - sine)) / (4 * math.pi)) * scale


def clusters_of(places: Sequence[Place | Facility], zoom: float, limit: int | None = None) -> list[Cluster]:
    """화면에서 겹칠 만큼 가까운 곳을 묶는다. 둘 이상인 것만 돌려준다.

    먼저 확대 단계마다 고정된 64px 칸으로 나눠 지도를 조금 옮겨도 묶음이 바뀌지 않게 한다. 칸의 경계에서 맞닿은 묶음은 큰 쪽에 합친다.
    `TRAIL_MIN_ZOOM`부터 산은 묶지 않는다. `limit`을 주면 묶음과 묶이지 않은 곳의 합이 그 안에 들 때까지 산까지 묶고 칸을 두 배씩 키운다.
    """
    clusters, pixels = _grouped(places, zoom, CLUSTER_PIXELS, zoom >= TRAIL_MIN_ZOOM), CLUSTER_PIXELS
    while limit is not None and len(places) - sum(len(cluster.members) - 1 for cluster in clusters) > limit:
        clusters, pixels = _grouped(places, zoom, pixels, False), pixels * 2
    return clusters


def stays_together(members: Sequence[Place | Facility]) -> bool:
    """끝까지 확대해도 한 묶음으로 남는가. 그러면 누를 때 확대하지 않고 고르는 목록을 연다."""
    longitudes, latitudes = [place.longitude for place in members], [place.latitude for place in members]
    if max(longitudes) - min(longitudes) > 0.001 or max(latitudes) - min(latitudes) > 0.001:
        return False
    return [len(cluster.members) for cluster in clusters_of(members, MAX_ZOOM)] == [len(members)]


def _grouped(places: Sequence[Place | Facility], zoom: float, pixels: float, keep_trails: bool) -> list[Cluster]:
    scale = 512 * 2 ** (math.floor(zoom * 2) / 2)
    points = [_pixel(place.longitude, place.latitude, scale) for place in places]
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, (x, y) in enumerate(points):
        if keep_trails and places[index].icon == "trail":
            continue
        cells[int(x // pixels), int(y // pixels)].append(index)

    def middle(members: list[int]) -> tuple[float, float]:
        return sum(points[i][0] for i in members) / len(members), sum(points[i][1] for i in members) / len(members)

    order = sorted(cells, key=lambda cell: (-len(cells[cell]), cell))
    for cell in order:
        if not cells[cell]:
            continue
        x, y = middle(cells[cell])
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                other = (cell[0] + dx, cell[1] + dy)
                if other != cell and cells.get(other):
                    ox, oy = middle(cells[other])
                    if math.hypot(ox - x, oy - y) < MERGE_PIXELS * pixels / CLUSTER_PIXELS:
                        cells[cell] += cells[other]
                        cells[other] = []
    return [Cluster(sum(places[i].longitude for i in members) / len(members), sum(places[i].latitude for i in members) / len(members), members)
            for cell in order if len(members := cells[cell]) > 1]


def search(catalog: Catalog, word: str, kinds: Iterable[Kind], limit: int) -> list[Place]:
    """이름이 검색어로 시작하는 것, 이름에 든 것, 주소에 든 것 순서다. 같은 순위에서는 산길이 먼저고 짧은 이름이 먼저다."""
    word, wanted = word.lower(), set(kinds)

    def rank(place: Place) -> tuple[Any, ...]:
        name = place.name.lower()
        names = [name, *(row.name.lower() for row in place.repeated)]
        return (place.vague, not any(each.startswith(word) for each in names), not any(word in each for each in names),
                KINDS.index(place.kind), len(name), name)

    return sorted((place for place in (*catalog.places, *catalog.unmapped) if place.kind in wanted and word in place.text), key=rank)[:limit]


def nearest(place: Place | Course, candidates: Iterable[Place], limit: int, within: float = math.inf) -> list[tuple[Place, float]]:
    ranked = sorted(((other, distance(place, other)) for other in candidates), key=lambda pair: pair[1])
    return [pair for pair in ranked[:limit] if pair[1] <= within]


def nearest_trails(place: Place, trails: Iterable[Trail], limit: int, within: float) -> list[tuple[Place, float]]:
    """가까운 산길. 산길에 든 코스 가운데 가장 가까운 코스의 출발점까지 잰다. 긴 길의 가운데는 길에서 멀 수 있다."""
    ranked = sorted(((trail.place, min(distance(place, course) for course in trail.courses)) for trail in trails), key=lambda pair: pair[1])
    return [pair for pair in ranked[:limit] if pair[1] <= within]


class CatalogUnavailableError(RuntimeError):
    """목록을 한 번도 읽지 못했다."""


class PublicCatalog:
    """목록 하나를 나눠 쓴다. 다시 읽는 일은 한 번에 하나만 하고, 그동안 다른 요청은 갖고 있던 목록을 쓴다."""

    def __init__(self) -> None:
        self._catalog: Catalog | None = None
        self._loaded_at = 0.0
        self._check_at = 0.0
        #: 숲길 시설과 그것을 읽은 때의 성공 시각.
        self._facilities: tuple[Any, Facilities] = (None, {})
        self._lock = asyncio.Lock()

    async def get(self, sessions: async_sessionmaker[AsyncSession]) -> Catalog:
        waiting = monotonic() < self._check_at
        if self._catalog is not None and (waiting or self._lock.locked()):
            return self._catalog
        if waiting:
            raise CatalogUnavailableError
        async with self._lock:
            if monotonic() < self._check_at:
                if self._catalog is None:  # 방금 실패했다. 줄 서 있던 요청이 차례로 다시 읽지 않는다.
                    raise CatalogUnavailableError
                return self._catalog
            try:
                async with asyncio.timeout(LOAD_SECONDS):
                    await self._refresh(sessions)
                self._check_at = monotonic() + CHECK_SECONDS
            except Exception as exc:
                self._check_at = monotonic() + RETRY_SECONDS
                logger.warning("공개 목록을 읽지 못했습니다: %s", type(exc).__name__)
                if self._catalog is None:
                    raise CatalogUnavailableError from exc
            return self._catalog

    async def warm(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        """첫 요청이 기다리지 않게 띄울 때 미리 읽는다. 숲길 시설이 많아 몇 초가 걸린다. 실패하면 첫 요청이 다시 읽는다."""
        try:
            async with self._lock, asyncio.timeout(LOAD_SECONDS):
                await self._refresh(sessions)
        except Exception as exc:  # noqa: BLE001 — 미리 읽기가 실패해도 서버는 뜬다.
            logger.warning("공개 목록을 미리 읽지 못했습니다: %s", type(exc).__name__)

    async def _refresh(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        async with sessions() as session:
            await begin_snapshot(session)
            states = (await session.execute(select(
                ForestCollectionState.source, ForestCollectionState.last_success_at, ForestCollectionState.last_partial_at).where(
                ForestCollectionState.source.in_(PUBLIC_DATASETS)).order_by(ForestCollectionState.source))).all()
            located = (await session.execute(select(func.count(), func.max(AddressPosition.checked_at)))).one()
            signature = (*map(tuple, states), tuple(located))
            fresh = monotonic() - self._loaded_at < MAX_AGE_SECONDS
            if self._catalog is not None and self._catalog.signature == signature and fresh:
                return
            rows = (await session.execute(_places().where(
                PlaceId.is_primary.is_(True),
                # 은퇴한 휴양림은 보이지 않는다. 옛 기록을 대표에 잇는 데만 쓴다.
                SourceFeature.retired_at.is_(None) | SourceFeature.source.in_((STANDARD, SITES)),
                SourceFeature.source.in_([key for key in PLACE_DATASETS if key != FACILITIES]) | (
                    (SourceFeature.source == COURSES) & SourceFeature.subset.in_(TRAIL_SUBSETS)),
                SourceFeature.latitude.is_not(None) | SourceFeature.source.in_(LABELED),
                # 국립공원이 아닌 보호지역은 읽지 않는다.
                or_(SourceFeature.source != AREAS, SourceFeature.attributes_json["area_kind"].as_string() == "national_park"),
            ).order_by(SourceFeature.id))).all()
            attached = (await session.execute(select(
                SourceFeatureSupplement.target_id, SourceFeatureSupplement.match, SourceFeature.id, SourceFeature.source, SourceFeature.subset,
                SourceFeature.name, SourceFeature.address, SourceFeature.attributes_json,
            ).join(SourceFeature, SourceFeature.id == SourceFeatureSupplement.supplement_id).where(
                SourceFeature.source.in_(ATTACHED), SourceFeature.retired_at.is_(None)).order_by(SourceFeature.id))).all()
            facilities = await self._load_facilities(session, [state for state in states if state.source == FACILITIES])
        catalog = await asyncio.to_thread(build_catalog, signature, rows, attached, facilities)
        self._catalog = replace(catalog, last_success={state.source: state.last_success_at for state in states},
                                version=self._catalog.version + 1 if self._catalog else 1)
        self._loaded_at = monotonic()

    async def _load_facilities(self, session: AsyncSession, state: Sequence[Any]) -> Facilities:
        """자기 자료가 바뀌었을 때만 읽는다. 행을 조금씩 받아 한꺼번에 메모리에 올리지 않는다."""
        known = tuple(map(tuple, state))
        if not known or known != self._facilities[0]:
            attributes = SourceFeature.attributes_json
            code = attributes["place_type_code"].as_string()
            found = await session.stream(select(
                PlaceId.place_id, SourceFeature.name, SourceFeature.longitude, SourceFeature.latitude, code.label("code"),
                attributes["trail_name"].as_string().label("trail_name"),
            ).join(PlaceId, PlaceId.source_feature_id == SourceFeature.id).where(
                PlaceId.is_primary.is_(True), SourceFeature.source == FACILITIES, SourceFeature.retired_at.is_(None),
                SourceFeature.latitude.is_not(None), or_(code.is_(None), code.not_in(HIDDEN_FACILITIES)),
            ).order_by(SourceFeature.id).execution_options(yield_per=2000))
            self._facilities = known, group_facilities([row async for row in found])
        return self._facilities[1]


def _places() -> Any:
    """장소의 행. 좌표가 없는 곳은 주소로 찾은 좌표를 함께 준다."""
    return select(
        PlaceId.place_id, SourceFeature.id, SourceFeature.source, SourceFeature.source_entity_id, SourceFeature.subset,
        SourceFeature.name, SourceFeature.latitude, SourceFeature.longitude, SourceFeature.region_name, SourceFeature.address,
        SourceFeature.phone_number, SourceFeature.homepage_url, SourceFeature.operating_status,
        SourceFeature.attributes_json, SourceFeature.retired_at,
        AddressPosition.latitude.label("found_latitude"), AddressPosition.longitude.label("found_longitude"),
    ).join(PlaceId, PlaceId.source_feature_id == SourceFeature.id).outerjoin(AddressPosition, and_(
        # 주소가 바뀌었는데 아직 다시 찾지 못했으면 옛 주소의 좌표를 쓰지 않는다.
        AddressPosition.source_feature_id == SourceFeature.id, AddressPosition.address == SourceFeature.address))


async def find_stored(session: AsyncSession, place_id: UUID) -> Any | None:
    """목록에 없는 번호. 옛 번호이거나, 은퇴한 장소이거나, 숲길 시설이다. 공개하지 않는 데이터셋과 행, 코스는 찾지 못한 것으로 답한다.

    코스의 식별자는 자료 번호로 시작한다. Map에서 넘어와 은퇴한 코스는 `subset`이 비어 있어 식별자로 가린다.
    """
    public_course = or_(*(SourceFeature.source_entity_id.startswith(f"{subset}:") for subset in TRAIL_SUBSETS))
    asked = select(PlaceId.source_feature_id).where(PlaceId.place_id == place_id).scalar_subquery()
    row = (await session.execute(_places().where(
        SourceFeature.id == asked, PlaceId.is_primary.is_(True),
        SourceFeature.source.in_(PLACE_DATASETS) | ((SourceFeature.source == COURSES) & public_course)))).first()
    return row if row is None or row.source == COURSES or is_public(row) else None


async def course_geometries(session: AsyncSession, ids: Sequence[int]) -> dict[int, bytes]:
    return {row.id: row.geometry_wkb for row in await session.execute(
        select(SourceFeature.id, SourceFeature.geometry_wkb).where(SourceFeature.id.in_(ids)))}


def agency(attribution: str) -> str:
    """출처 화면에서 묶는 기관 이름."""
    first = attribution.split()[0]
    if first.startswith("공공데이터포털"):
        return "지방자치단체"
    return "산림청과 산하 기관" if first in {"산림청", "한국산림복지진흥원", "한국수목원정원관리원"} else first


def dataset_source(key: str, subset: str | None = None) -> dict[str, Any]:
    """화면에 적는 출처. 숲길 코스는 자료 번호마다 이름과 기준일이 다르다."""
    spec = DATASETS[key]
    if key == COURSES and subset in COURSE_SUBSETS:
        return {"title": COURSE_SUBSETS[subset], "attribution": f"{spec.attribution} {COURSE_SUBSETS[subset]}",
                "reference_date": COURSE_DATES.get(subset), "url": f"https://www.data.go.kr/data/{subset}/fileData.do"}
    return {"title": spec.title, "attribution": spec.attribution, "reference_date": spec.reference_date, "url": spec.source_url}
