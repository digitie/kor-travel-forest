"""공개 지도가 보여 주는 장소 목록. 수집이 끝난 자료를 한 번 읽어 메모리에 두고 모든 공개 요청이 함께 쓴다.

자료는 한 달에 한 번 바뀌고 다 합쳐 2천 곳이 안 된다. 요청마다 DB를 읽지 않으므로 공개 요청이 몰려도 수집과 관리 화면이 쓰는 연결이
줄지 않는다. 1분에 한 번 마지막 성공 시각을 보고 달라졌으면 다시 읽는다. 다시 읽지 못하면 갖고 있던 목록을 계속 쓴다.

- 산길은 산이나 둘레길 이름 하나로 묶는다. 원천의 코스 이름이 번호뿐이라 낱개로는 고를 수 없다.
- 휴양림은 두 자료에 함께 있다. 이름과 위치가 맞으면 표준데이터만 보여 준다.
- 읽을 수 없는 행은 건너뛰고 수를 로그에 남긴다. 행 하나 때문에 지도 전체가 멈추지 않는다.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from time import monotonic
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import ForestCollectionState, PlaceId, SourceFeature
from app.service_exports import begin_snapshot
from app.services.mountain_courses import COURSE_DATES, COURSE_SUBSETS, TOP_100_SUBSET
from app.services.source_feature_identity import haversine_meters
from app.services.source_features import DATASETS

logger = logging.getLogger(__name__)

Kind = Literal["trail", "forest", "park", "geosite", "restroom"]
KINDS: tuple[Kind, ...] = ("trail", "forest", "park", "geosite", "restroom")
#: 데이터셋 → 종류, 아이콘, 종류 이름. 여기에 없는 데이터셋은 공개하지 않는다.
PLACE_DATASETS: dict[str, tuple[Kind, str, str]] = {
    "krforest_recreation_forests": ("forest", "forest", "자연휴양림"),
    "krforest_arboretums": ("forest", "garden", "수목원"),
    "krforest_welfare": ("forest", "welfare", "산림복지시설"),
    "knps_visitor_centers": ("park", "information", "탐방안내소"),
    "knps_shelters": ("park", "shelter", "대피소"),
    "knps_campgrounds": ("park", "campsite", "야영장"),
    "knps_geosites": ("geosite", "geosite", "지질명소"),
    "knps_restrooms": ("restroom", "restroom", "화장실"),
}
COURSES = "krmount_courses"
PUBLIC_DATASETS = (*PLACE_DATASETS, COURSES)
#: 산길로 묶는 자료. 국가숲길에 있는 이름은 앞의 자료를 쓴다. 종주길과 전국 주요 봉우리는 넣지 않는다.
TRAIL_SUBSETS = (TOP_100_SUBSET, "15108080", "15098179")
#: 화장실은 600곳이라 이보다 넓게 보면 내지 않는다.
RESTROOM_MIN_ZOOM = 11.0
#: 이 확대 단계부터 산을 묶지 않는다. 지도에서 산 이름이 사라지지 않게 한다. 산끼리는 여기서 겹치지 않는다.
TRAIL_MIN_ZOOM = 9.0
#: 지도를 가장 크게 확대한 단계. 웹의 MAX_ZOOM과 같다.
MAX_ZOOM = 18.0
SAME_FOREST_METERS, SAME_SPOT_METERS = 1000.0, 50.0
#: 이름이나 위치가 달라 위의 기준으로는 가려지지 않는 같은 휴양림. 위치도의 식별자 → 표준데이터의 식별자.
#: 두 자료의 주소와 전화번호를 하나씩 견줘 정했다. 비슷해 보인다고 더하지 않는다.
SAME_FORESTS = {
    "가학산자연휴양림::46820380": "흑석산자연휴양림::전남광주통합특별시",
    "남이자연휴양림::44710360": "금산산림문화타운::충청남도",
    "무주자연휴양림::45730320": "반딧불 자연휴양림::전북특별자치도",
    "주작산자연휴양림::46810350": "주작산자연휴양림::전남광주통합특별시",
    "태백고원자연휴양림::42190104": "태백고원자연휴양림::강원특별자치도",
}
#: 목록을 읽는 시간의 상한. 목록이 아직 없으면 요청이 이만큼 기다린다.
CHECK_SECONDS, RETRY_SECONDS, LOAD_SECONDS = 60.0, 10.0, 10.0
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
    longitude: float
    latitude: float
    caption: str
    row: Any = None
    #: 소문자로 바꾼 검색 대상. 이름, 주소, 지역.
    text: str = ""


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


_GENERIC = re.compile(r"[\s()]|국립|도립|군립|시립|자연|치유의숲|휴양림")


def _core(name: str) -> str:
    return _GENERIC.sub("", name)


def without_repeated_forests(places: Sequence[Place]) -> list[Place]:
    """위치도에만 있는 휴양림은 남기고, 표준데이터에도 있는 휴양림은 표준데이터 것만 남긴다."""
    standard = [place for place in places if place.row.source == "krforest_recreation_forests"]
    listed = {place.row.source_entity_id for place in standard}

    def repeated(place: Place) -> bool:
        if SAME_FORESTS.get(place.row.source_entity_id) in listed:
            return True
        core = _core(place.name)
        for other in standard:
            apart, known = distance(place, other), _core(other.name)
            if apart <= SAME_SPOT_METERS or (apart <= SAME_FOREST_METERS and core and known and (core in known or known in core)):
                return True
        return False

    return [place for place in places if not (
        place.row.source == "krforest_arboretums" and place.row.attributes_json.get("category") == "휴양림" and repeated(place))]


def _place(row: Any) -> Place:
    kind, icon, label = PLACE_DATASETS[row.source]
    attributes = row.attributes_json
    if row.source == "krforest_arboretums" and attributes.get("category") == "휴양림":
        icon, label = "forest", "자연휴양림"
    elif row.source.startswith("knps_") and attributes.get("facility_type"):
        label = attributes["facility_type"]
    where = row.address or (f"{attributes['geopark_name']} 지질공원" if attributes.get("geopark_name") else "")
    return Place(
        id=str(row.place_id), kind=kind, icon=icon, label=label, name=row.name, longitude=row.longitude, latitude=row.latitude,
        caption=where, row=row, text=f"{row.name} {where} {row.region_name or ''}".lower())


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


def build_catalog(signature: tuple[Any, ...], rows: Sequence[Any]) -> Catalog:
    places = without_repeated_forests([place for _row, place in _readable((row for row in rows if row.source in PLACE_DATASETS), _place)])
    trails = _trails(row for row in rows if row.source == COURSES)
    shown = (*(trail.place for trail in trails), *places)
    return Catalog(
        signature=signature, places=shown, trails={trail.place.id: trail for trail in trails},
        by_id={place.id: place for place in shown},
        course_trails={course.place_id: trail.place.id for trail in trails for course in trail.courses})


def in_view(catalog: Catalog, bbox: tuple[float, float, float, float], kinds: Iterable[Kind], zoom: float) -> list[Place]:
    west, south, east, north = bbox
    wanted = {kind for kind in kinds if kind != "restroom" or zoom >= RESTROOM_MIN_ZOOM}
    return [place for place in catalog.places if place.kind in wanted
            and west <= place.longitude <= east and south <= place.latitude <= north]


def _pixel(longitude: float, latitude: float, scale: float) -> tuple[float, float]:
    sine = math.sin(math.radians(latitude))
    return (longitude + 180) / 360 * scale, (0.5 - math.log((1 + sine) / (1 - sine)) / (4 * math.pi)) * scale


def clusters_of(places: Sequence[Place], zoom: float, limit: int | None = None) -> list[Cluster]:
    """화면에서 겹칠 만큼 가까운 곳을 묶는다. 둘 이상인 것만 돌려준다.

    먼저 확대 단계마다 고정된 64px 칸으로 나눠 지도를 조금 옮겨도 묶음이 바뀌지 않게 한다. 칸의 경계에서 맞닿은 묶음은 큰 쪽에 합친다.
    `TRAIL_MIN_ZOOM`부터 산은 묶지 않는다. `limit`을 주면 묶음과 묶이지 않은 곳의 합이 그 안에 들 때까지 산까지 묶고 칸을 두 배씩 키운다.
    """
    clusters, pixels = _grouped(places, zoom, CLUSTER_PIXELS, zoom >= TRAIL_MIN_ZOOM), CLUSTER_PIXELS
    while limit is not None and len(places) - sum(len(cluster.members) - 1 for cluster in clusters) > limit:
        clusters, pixels = _grouped(places, zoom, pixels, False), pixels * 2
    return clusters


def stays_together(members: Sequence[Place]) -> bool:
    """끝까지 확대해도 한 묶음으로 남는가. 그러면 누를 때 확대하지 않고 고르는 목록을 연다."""
    longitudes, latitudes = [place.longitude for place in members], [place.latitude for place in members]
    if max(longitudes) - min(longitudes) > 0.001 or max(latitudes) - min(latitudes) > 0.001:
        return False
    return [len(cluster.members) for cluster in clusters_of(members, MAX_ZOOM)] == [len(members)]


def _grouped(places: Sequence[Place], zoom: float, pixels: float, keep_trails: bool) -> list[Cluster]:
    scale = 512 * 2 ** (math.floor(zoom * 2) / 2)
    points = [_pixel(place.longitude, place.latitude, scale) for place in places]
    cells: dict[tuple[int, int], list[int]] = defaultdict(list)
    for index, (x, y) in enumerate(points):
        if keep_trails and places[index].kind == "trail":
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
        return not name.startswith(word), word not in name, KINDS.index(place.kind), len(name), name

    return sorted((place for place in catalog.places if place.kind in wanted and word in place.text), key=rank)[:limit]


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

    async def _refresh(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        async with sessions() as session:
            await begin_snapshot(session)
            states = (await session.execute(select(ForestCollectionState.source, ForestCollectionState.last_success_at).where(
                ForestCollectionState.source.in_(PUBLIC_DATASETS)).order_by(ForestCollectionState.source))).all()
            signature = tuple(map(tuple, states))
            fresh = monotonic() - self._loaded_at < MAX_AGE_SECONDS
            if self._catalog is not None and self._catalog.signature == signature and fresh:
                return
            rows = (await session.execute(select(
                PlaceId.place_id, SourceFeature.id, SourceFeature.source, SourceFeature.source_entity_id, SourceFeature.subset,
                SourceFeature.name, SourceFeature.latitude, SourceFeature.longitude, SourceFeature.region_name, SourceFeature.address,
                SourceFeature.phone_number, SourceFeature.homepage_url, SourceFeature.operating_status,
                SourceFeature.attributes_json, SourceFeature.retired_at,
            ).join(PlaceId, PlaceId.source_feature_id == SourceFeature.id).where(
                PlaceId.is_primary.is_(True), SourceFeature.retired_at.is_(None), SourceFeature.latitude.is_not(None),
                SourceFeature.source.in_(PLACE_DATASETS) | (
                    (SourceFeature.source == COURSES) & SourceFeature.subset.in_(TRAIL_SUBSETS)),
            ).order_by(SourceFeature.id))).all()
        catalog = await asyncio.to_thread(build_catalog, signature, rows)
        self._catalog = replace(catalog, last_success=dict(signature), version=self._catalog.version + 1 if self._catalog else 1)
        self._loaded_at = monotonic()


async def find_stored(session: AsyncSession, place_id: UUID) -> Any | None:
    """목록에 없는 번호. 옛 번호이거나 은퇴한 장소다. 공개하지 않는 데이터셋과 코스는 찾지 못한 것으로 답한다.

    코스의 식별자는 자료 번호로 시작한다. Map에서 넘어와 은퇴한 코스는 `subset`이 비어 있어 식별자로 가린다.
    """
    public_course = or_(*(SourceFeature.source_entity_id.startswith(f"{subset}:") for subset in TRAIL_SUBSETS))
    asked = select(PlaceId.source_feature_id).where(PlaceId.place_id == place_id).scalar_subquery()
    return (await session.execute(select(
        PlaceId.place_id, SourceFeature.id, SourceFeature.source, SourceFeature.subset, SourceFeature.name, SourceFeature.latitude,
        SourceFeature.longitude, SourceFeature.region_name, SourceFeature.address, SourceFeature.phone_number,
        SourceFeature.homepage_url, SourceFeature.operating_status, SourceFeature.attributes_json, SourceFeature.retired_at,
    ).join(PlaceId, PlaceId.source_feature_id == SourceFeature.id).where(
        SourceFeature.id == asked, PlaceId.is_primary.is_(True),
        SourceFeature.source.in_(PLACE_DATASETS) | ((SourceFeature.source == COURSES) & public_course)))).first()


async def course_geometries(session: AsyncSession, ids: Sequence[int]) -> dict[int, bytes]:
    return {row.id: row.geometry_wkb for row in await session.execute(
        select(SourceFeature.id, SourceFeature.geometry_wkb).where(SourceFeature.id.in_(ids)))}


def dataset_source(key: str, subset: str | None = None) -> dict[str, Any]:
    """화면에 적는 출처. 숲길 코스는 자료 번호마다 이름과 기준일이 다르다."""
    spec = DATASETS[key]
    if key == COURSES and subset in COURSE_SUBSETS:
        return {"title": COURSE_SUBSETS[subset], "attribution": f"{spec.attribution} {COURSE_SUBSETS[subset]}",
                "reference_date": COURSE_DATES.get(subset), "url": f"https://www.data.go.kr/data/{subset}/fileData.do"}
    return {"title": spec.title, "attribution": spec.attribution, "reference_date": spec.reference_date, "url": spec.source_url}
