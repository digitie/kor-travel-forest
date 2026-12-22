"""기존 휴게소 계약의 방향·노선별 연결과 400 m 주유소 짝 판정(Map ADR-127/136)."""

from __future__ import annotations

import math
import re
import statistics
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date
from typing import Final, Literal

from app.schemas import ExportRestAreaFood, ExportRestAreaFoodMenu
from app.service_exports import _menu_recommendations

REST_AREA_LINK_AUTO_CONFIDENCE: Final[float] = 0.9
"""휴게소 ↔ KREX 코드 연결을 자동으로 쓰는 하한."""
STATION_PAIR_AUTO_CONFIDENCE: Final[float] = 0.8
"""주유소 ↔ 휴게소 짝을 PinVi에 자동으로 보이는 하한. 아래는 관리자 검토 목록에만 남는다."""
STATION_PAIR_RADIUS_M: Final[float] = 400.0
"""주유소 짝 후보 반경. 2026-11-27 운영 실측: 휴게소 400 m 안 주유소 242곳(휴게소 214곳)."""
FEATURED_MENU_LIMIT: Final[int] = 12
SEASONAL_MENU_LIMIT: Final[int] = 10

_NOISE = re.compile(r"[\s·・.\-_/]")
_SUFFIX = re.compile(r"(휴게소|주유소|충전소|주차장|쉼터)+$")
_PAREN = re.compile(r"^(?P<base>[^()]+)\((?P<dest>[^()]+)\)(?P<tail>.*)$")
_CORP = re.compile(r"\(주\)|㈜|\(유\)|\(합\)|\(재\)|주식회사")


def _clean(value: str) -> str:
    return _NOISE.sub("", value)


def _strip_dest(value: str) -> str:
    return value[:-2] if value.endswith("방향") and len(value) > 2 else value


def name_key(name: str) -> tuple[str, str | None]:
    """휴게소·주유소 이름 → ``(이름, 행선지)``.

    ``칠서(양평)``·``칠서휴게소(양평방향)``·``칠서(양평)휴게소``는 모두 ``("칠서", "양평")``,
    괄호가 없으면
    ``("덕평", None)``이다. 공백·가운뎃점과 끝의 "휴게소"·"방향"을 걷어 낸다.
    """
    text = _clean(name.strip())
    match = _PAREN.match(text)
    if match is None:
        return _SUFFIX.sub("", text), None
    base = _SUFFIX.sub("", match.group("base"))
    dest = _strip_dest(_SUFFIX.sub("", match.group("dest")))
    return base, (dest or None)


# -- 휴게소 ↔ KREX 표준 코드 ---------------------------------------------------


@dataclass(frozen=True, slots=True)
class RestAreaLink:
    """Map 휴게소 하나의 KREX 연결 결과. ``food``가 None이면 연결하지 못한 것이다."""

    natural_key: str
    name: str
    confidence: float
    method: Literal["name_exact", "name_merged", "ambiguous", "shared_code", "no_match"]
    food: ExportRestAreaFood | None
    candidates: tuple[str, ...] = ()
    """연결하지 못했을 때 검토용 후보 KREX 코드."""

    @property
    def linked(self) -> bool:
        return self.food is not None and self.confidence >= REST_AREA_LINK_AUTO_CONFIDENCE


def _compatible_food_source(primary: ExportRestAreaFood, source: ExportRestAreaFood) -> bool:
    """이름과 행선지가 같아도 방향이나 노선이 충돌하는 옛 코드는 제외한다."""
    if source.direction and source.direction != primary.direction:
        return False
    if _route_relation(primary.route_code, source.route_code) == "conflict":
        return False
    # 0502가 함양처럼 복수 노선을 쉼표로 구분해 주는 경우가 있다.
    routes = {s.strip() for s in (primary.route_name or "").split(",") if s.strip()}
    other = {s.strip() for s in (source.route_name or "").split(",") if s.strip()}
    return not routes or not other or not routes.isdisjoint(other)


def link_rest_areas(
    areas: Iterable[tuple[str, str]],
    foods: Iterable[ExportRestAreaFood],
) -> dict[str, RestAreaLink]:
    """``(natural_key, 원천 이름)`` 목록을 KREX 휴게소 코드에 잇는다.

    주유소(``facility_class=gas_station``) 행은 후보가 아니다. 분류를 모르는 행(0502에만 있는
    코드)은 후보다 — 메뉴가 있으니 휴게소다.
    """
    index: dict[tuple[str, str | None], list[ExportRestAreaFood]] = defaultdict(list)
    for food in foods:
        if food.facility_class == "gas_station":
            continue
        index[name_key(food.name)].append(food)
    first: dict[str, RestAreaLink] = {}
    for natural_key, name in areas:
        candidates = index.get(name_key(name), [])
        classified = [food for food in candidates if food.facility_class is not None]
        menu_only = [food for food in candidates if food.facility_class is None]
        if len(candidates) == 1:
            first[natural_key] = RestAreaLink(natural_key, name, 1.0, "name_exact", candidates[0])
        elif len(classified) == 1 and menu_only:
            # 0615 코드 하나 + 0502에만 있는 옛 코드(2026-11-27 함양 000551 ↔ 000161). 코드·방향은
            # 0615, 메뉴는 합치되 같은 (이름, 가격)은 한 번만 둔다.
            primary = classified[0]
            # 판매 목록과 추천을 같은 코드에서 모아야 반대편 판매명이 미일치 추천을 지우지 않는다.
            sources = [primary]
            sources.extend(food for food in menu_only if _compatible_food_source(primary, food))
            menus = _dedupe_menus(tuple(menu for source in sources for menu in source.menus))
            picks = (pick for source in sources for pick in source.menu_recommendations)
            merged = primary.model_copy(update={
                "menus": list(menus),
                "menu_recommendations": _menu_recommendations(
                    [pick.model_dump() for pick in picks], menus
                ),
            })
            first[natural_key] = RestAreaLink(
                natural_key, name, 0.95, "name_merged", merged,
                tuple(sorted(food.std_rest_code for food in candidates)),
            )
        elif candidates:
            first[natural_key] = RestAreaLink(
                natural_key, name, 0.0, "ambiguous", None,
                tuple(sorted(food.std_rest_code for food in candidates)),
            )
        else:
            first[natural_key] = RestAreaLink(natural_key, name, 0.0, "no_match", None)
    # 한 KREX 코드에 Map 휴게소 둘 이상이 붙으면 어느 쪽도 믿지 않는다.
    owners: dict[str, list[str]] = defaultdict(list)
    for link in first.values():
        if link.food is not None:
            owners[link.food.std_rest_code].append(link.natural_key)
    for code, keys in owners.items():
        if len(keys) > 1:
            for key in keys:
                link = first[key]
                first[key] = RestAreaLink(key, link.name, 0.0, "shared_code", None, (code,))
    return first


def _dedupe_menus(
    menus: tuple[ExportRestAreaFoodMenu, ...],
) -> tuple[ExportRestAreaFoodMenu, ...]:
    seen: set[tuple[str, int | None]] = set()
    out: list[ExportRestAreaFoodMenu] = []
    for menu in menus:
        key = (_clean(menu.name), menu.price)
        if key not in seen:
            seen.add(key)
            out.append(menu)
    return tuple(out)


REST_AREA_FUEL_EXACT_CONFIDENCE: Final[float] = 1.0
"""이름·행선지가 같고 0615 노선 코드가 휴게소와 같은 주유소."""
REST_AREA_FUEL_NAME_ONLY_CONFIDENCE: Final[float] = 0.9
"""노선 코드를 모르지만 이름 전체(행선지 포함)가 같은 주유소 하나."""
REST_AREA_FUEL_PREFIX_CONFIDENCE: Final[float] = 0.9
"""이름이 휴게소 이름을 앞에 품고("옥천만남" ↔ "옥천만남의광장") 노선 코드가 같은 주유소."""

RestAreaFuelLinkMethod = Literal[
    "name_route_code",
    "name_only",
    "name_prefix_route_code",
    "ambiguous",
    "route_conflict",
    "shared_station",
    "no_match",
]
REST_AREA_FUEL_AUTO_METHODS: Final[frozenset[str]] = frozenset(
    {"name_route_code", "name_only", "name_prefix_route_code"}
)


@dataclass(frozen=True, slots=True)
class RestAreaFuelLink:
    """Map 휴게소 하나의 휴게소 주유소 연결(ADR-136).

    ``station_codes``는 자동으로 붙이는 0615 표준 코드(유가 export ``service_area_code2``)다. 양방향
    휴게소("덕평"·"행담도")는 방향마다 주유소가 있어 둘 이상일 수 있다. 연결하지 않으면 비고,
    ``candidates``에 검토 후보 코드가 남는다.
    """

    natural_key: str
    name: str
    method: RestAreaFuelLinkMethod
    confidence: float
    station_codes: tuple[str, ...] = ()
    candidates: tuple[str, ...] = ()

    @property
    def linked(self) -> bool:
        return bool(self.station_codes)


@dataclass(frozen=True, slots=True)
class _Station:
    code: str
    base: str
    dest: str | None
    route_code: str | None


def _route_relation(area_route: str | None, station_route: str | None) -> str:
    if area_route and station_route:
        return "same" if area_route == station_route else "conflict"
    return "unknown"


def _station_extends_area_name(station_base: str, area_base: str, rest_bases: set[str]) -> bool:
    """앞부분 단계 후보인가.

    주유소 이름이 휴게소 이름으로 시작하고 더 길며, 0615 휴게소 이름이 아니다.
    """
    return (
        len(area_base) >= 2
        and station_base != area_base
        and station_base.startswith(area_base)
        and station_base not in rest_bases
    )


def link_rest_area_fuel(
    areas: Iterable[tuple[str, str]],
    foods: Sequence[ExportRestAreaFood],
    rest_links: Mapping[str, RestAreaLink] | None = None,
) -> dict[str, RestAreaFuelLink]:
    """``(Map 자연키, 원천 이름)`` 휴게소마다 휴게소 주유소의 0615 표준 코드를 정한다(ADR-136).

    유가 export(``rest-area-fuel-prices``)의 ``service_area_code2``는 0615 주유소 행의 표준 코드와
    같다(2026-12-02 운영 226/226, 이름도 226/226 같다). 그래서 연결은 0615 안에서 한다.

    1. 휴게소의 노선 코드는 ADR-127 연결(:func:`link_rest_areas`)이 고른 0615 휴게소 행의 것이다.
    2. **정확**: 0615 주유소 중 :func:`name_key` 이름이 같고, 휴게소 이름에 행선지가 있으면 행선지도
       같은 행. 노선 코드가 휴게소와 같은 행은 모두 붙인다(양방향 휴게소의 방향별 주유소, 같은
       방향의 주유소·충전소). 노선 코드를 모르면 이름 전체(행선지 포함)가 같은 행이 하나일 때만
       붙인다. 노선 코드가 다른 행은 붙이지 않는다.
    3. **앞부분**: 정확 후보가 없고 휴게소 노선 코드를 알 때, 이름이 휴게소 이름으로 **시작하는**
       같은 노선의 주유소("마장" → "마장복합(상)", "옥천만남" → "옥천만남의광장"). 반대 방향(주유소
       이름이 휴게소 이름의 앞부분 — "옥천만남"에 "옥천(부산)")은 받지 않고, 이름이 0615의 다른
       휴게소 이름과 같은 주유소("옥천")는 Map에 그 휴게소가 없어도 뺀다. 정확 단계에서 다른
       휴게소가 가져간 코드도 뺀다.
    4. 한 코드를 휴게소 둘 이상이 가지면 어느 쪽에도 붙이지 않는다(``shared_station``).

    원천 방향 표기는 비교하지 않는다. 행선지(이름 괄호)가 두 원천 모두의 방향 표기다.
    2026-12-02 운영 실측: 0615 상하행(``direction``)은 같은 휴게소의 휴게소 행과 주유소 행이
    서로 다른 곳이 있고(구리(일산)·밀양영남루(울산)), 유가 export ``direction``은 226행 중
    89행이 이름 괄호의 행선지와 다르다("부여백제(서천)주유소"가 "공주"). data.go.kr
    ``roadRouteNm``·``roadRouteDrc``(상행/하행)도 정체·연결에 쓰지 않는다 — 비었다 채워지는
    필드라 연결이 그 변화에 흔들리지 않게 한다.
    """
    area_list = list(areas)
    links = rest_links if rest_links is not None else link_rest_areas(area_list, foods)
    by_base: dict[str, list[_Station]] = defaultdict(list)
    rest_bases: set[str] = set()
    for food in foods:
        base, dest = name_key(food.name)
        if food.facility_class != "gas_station":
            rest_bases.add(base)
            continue
        by_base[base].append(_Station(food.std_rest_code, base, dest, food.route_code))

    def _area_route(key: str) -> str | None:
        link = links.get(key)
        return link.food.route_code if link is not None and link.linked and link.food else None

    out: dict[str, RestAreaFuelLink] = {}
    pending_prefix: list[tuple[str, str, str, str | None, str]] = []
    for key, name in area_list:
        base, dest = name_key(name)
        route = _area_route(key)
        named = [
            station for station in by_base.get(base, [])
            if dest is None or station.dest == dest
        ]
        if not named:
            if route is not None:
                pending_prefix.append((key, name, base, dest, route))
            else:
                out[key] = RestAreaFuelLink(key, name, "no_match", 0.0)
            continue
        relation = {station.code: _route_relation(route, station.route_code) for station in named}
        same = sorted(station.code for station in named if relation[station.code] == "same")
        unknown = sorted(station.code for station in named if relation[station.code] == "unknown")
        if same:
            out[key] = RestAreaFuelLink(
                key, name, "name_route_code", REST_AREA_FUEL_EXACT_CONFIDENCE,
                tuple(same), tuple(unknown),
            )
        elif len(unknown) == 1 and len(named) == 1 and named[0].dest == dest:
            out[key] = RestAreaFuelLink(
                key, name, "name_only", REST_AREA_FUEL_NAME_ONLY_CONFIDENCE, tuple(unknown)
            )
        elif unknown:
            out[key] = RestAreaFuelLink(key, name, "ambiguous", 0.0, (), tuple(unknown))
        else:
            out[key] = RestAreaFuelLink(
                key, name, "route_conflict", 0.0, (),
                tuple(sorted(station.code for station in named)),
            )
    claimed = {code for link in out.values() for code in link.station_codes}
    for key, name, base, dest, route in pending_prefix:
        prefixed = sorted(
            station.code
            for station_base, stations in by_base.items()
            if _station_extends_area_name(station_base, base, rest_bases)
            for station in stations
            if (dest is None or station.dest == dest)
            and station.route_code == route
            and station.code not in claimed
        )
        out[key] = (
            RestAreaFuelLink(
                key, name, "name_prefix_route_code", REST_AREA_FUEL_PREFIX_CONFIDENCE,
                tuple(prefixed),
            )
            if prefixed
            else RestAreaFuelLink(key, name, "no_match", 0.0)
        )
    owners: dict[str, list[str]] = defaultdict(list)
    for link in out.values():
        for code in link.station_codes:
            owners[code].append(link.natural_key)
    shared = {code for code, keys in owners.items() if len(keys) > 1}
    if shared:
        for key, link in list(out.items()):
            lost = tuple(code for code in link.station_codes if code in shared)
            if not lost:
                continue
            kept = tuple(code for code in link.station_codes if code not in shared)
            candidates = tuple(sorted({*link.candidates, *lost}))
            out[key] = (
                replace(link, station_codes=kept, candidates=candidates)
                if kept
                else RestAreaFuelLink(key, link.name, "shared_station", 0.0, (), candidates)
            )
    return out


def _base_related(left: str, right: str) -> bool:
    """같은 휴게소의 다른 표기인가("보성녹차" ↔ "보성", "금산인삼랜드" ↔ "인삼랜드")."""
    if not left or not right:
        return False
    short, long_ = sorted((left, right), key=len)
    return long_.startswith(short) if len(short) >= 2 else False


# -- 메뉴 요약 ----------------------------------------------------------------


MenuTag = Literal["best", "premium", "recommended"]


@dataclass(frozen=True, slots=True)
class MenuItem:
    name: str
    price: int | None
    tags: tuple[MenuTag, ...]
    season: Literal["all_year", "summer", "winter"] | None


@dataclass(frozen=True, slots=True)
class MenuSummary:
    menu_count: int
    price_min: int | None
    price_median: int | None
    price_max: int | None
    menus: tuple[MenuItem, ...]
    featured: tuple[MenuItem, ...]
    seasonal: tuple[MenuItem, ...]
    menu_updated_on: date | None


def _tags(menu: ExportRestAreaFoodMenu) -> tuple[MenuTag, ...]:
    tags: list[MenuTag] = []
    if menu.is_best:
        tags.append("best")
    if menu.is_premium:
        tags.append("premium")
    if menu.is_recommended:
        tags.append("recommended")
    return tuple(tags)


def _item(menu: ExportRestAreaFoodMenu) -> MenuItem:
    return MenuItem(name=menu.name, price=menu.price, tags=_tags(menu), season=menu.season)


def _price_order(menu: ExportRestAreaFoodMenu) -> tuple[int, str]:
    return (menu.price if menu.price is not None else 1 << 31, menu.name)


def summarize_menus(menus: Sequence[ExportRestAreaFoodMenu]) -> MenuSummary:
    """메뉴 목록 → 대표·추천 메뉴, 가격대(최저·중앙·최고), 계절 메뉴. 같은 입력이면 같은 출력이다.

    - 가격대는 0보다 큰 가격만 쓴다. 중앙값은 짝수 개면 낮은 쪽(실제 메뉴 가격 중 하나)이다.
    - 0원 행은 대표·계절 목록에 넣지 않는다(``menu_count``에는 센다).
    - 대표·추천: 대표 → 프리미엄 → 추천 순, 같은 무리 안에서는 가격·이름 순, 최대
      :data:`FEATURED_MENU_LIMIT`.
    - 계절: 여름·겨울 메뉴(사계절 제외), 여름 → 겨울, 가격·이름 순, 최대
      :data:`SEASONAL_MENU_LIMIT`.
    """
    prices = sorted(menu.price for menu in menus if menu.price is not None and menu.price > 0)
    # 0원 행("자율식당" 같은 매장 안내)은 메뉴가 아니다 — 대표·계절 목록에서 뺀다.
    listed = [menu for menu in menus if menu.price != 0]
    featured = sorted(
        (menu for menu in listed if menu.is_best or menu.is_premium or menu.is_recommended),
        key=lambda menu: (
            0 if menu.is_best else 1 if menu.is_premium else 2,
            *_price_order(menu),
        ),
    )
    seasonal = sorted(
        (menu for menu in listed if menu.season in ("summer", "winter")),
        key=lambda menu: (0 if menu.season == "summer" else 1, *_price_order(menu)),
    )
    updated = [menu.menu_updated_on for menu in menus if menu.menu_updated_on is not None]
    return MenuSummary(
        menu_count=len(menus),
        price_min=prices[0] if prices else None,
        price_median=int(statistics.median_low(prices)) if prices else None,
        price_max=prices[-1] if prices else None,
        menus=tuple(
            _item(menu)
            for menu in sorted(
                menus, key=lambda m: (m.name, m.price is None, m.price, _tags(m), m.season or "")
            )
        ),
        featured=tuple(_item(menu) for menu in featured[:FEATURED_MENU_LIMIT]),
        seasonal=tuple(_item(menu) for menu in seasonal[:SEASONAL_MENU_LIMIT]),
        menu_updated_on=max(updated) if updated else None,
    )


# -- 오피넷 주유소 ↔ 휴게소 ----------------------------------------------------


@dataclass(frozen=True, slots=True)
class StationPairCandidate:
    """400 m 안 휴게소 후보 하나."""

    key: str
    """후보 식별자(호출자가 정한다 — 보통 휴게소 상태의 ``feature_id``)."""
    rest_area_name: str
    direction_code: Literal["up", "down"] | None
    distance_m: float


@dataclass(frozen=True, slots=True)
class StationPair:
    key: str
    confidence: float
    method: str
    distance_m: float

    @property
    def automatic(self) -> bool:
        return self.confidence >= STATION_PAIR_AUTO_CONFIDENCE


_UPDOWN: Final[Mapping[str, Literal["up", "down"]]] = {
    "상": "up", "상행": "up", "하": "down", "하행": "down",
}
_REVIEW: Final[float] = 0.6
"""검토 목록으로 보내는 신뢰도(자동 하한 미만)."""


def _station_tokens(station_name: str) -> tuple[str, set[str], set[tuple[str, str]]]:
    """주유소 이름 → (정리한 이름, 행선지 토큰, ``(이름, 행선지)`` 쌍)."""
    text = _clean(_CORP.sub("", station_name))
    pairs = {
        (_SUFFIX.sub("", match.group(1))[-8:], _strip_dest(match.group(2)))
        for match in re.finditer(r"([가-힣A-Za-z0-9]+?)\(([^()]+)\)", text)
    }
    tokens = {_strip_dest(dest) for _, dest in pairs}
    tokens.update(match.group(1) for match in re.finditer(r"([가-힣]+?)방향", text))
    return text, tokens, pairs


def _station_mentions(text: str, pairs: set[tuple[str, str]], base: str) -> bool:
    """주유소 이름이 휴게소 이름을 담는가.

    "밀양(함양)" ↔ "밀양영남루", "고삼하이파크고삼(세종)" ↔ "고삼호수". 빈 이름은 담지 않는다.
    """
    if len(base) < 2:
        return False
    if base in text:
        return True
    for station_base, _ in pairs:
        for start in range(len(station_base) - 1):
            if _base_related(station_base[start:], base):
                return True
    stem = _SUFFIX.sub("", re.split(r"주유소|충전소", text)[0])
    return any(_base_related(stem[start:], base) for start in range(max(len(stem) - 1, 0)))


def _direction_named(text: str, tokens: set[str], base: str, dest: str) -> bool:
    """주유소 이름이 이 행선지를 가리키는가.

    괄호·"…방향" 토큰, 또는 휴게소 이름 바로 뒤("홍천서울주유소")만 본다(부분 문자열 아님).
    """
    if dest in tokens:
        return True
    at = text.find(base)
    return at >= 0 and text[at + len(base):].startswith(dest)


def _score(
    station_name: str, candidate: StationPairCandidate, others: Sequence[StationPairCandidate]
) -> tuple[float, str]:
    text, tokens, pairs = _station_tokens(station_name)
    base, dest = name_key(candidate.rest_area_name)
    if not _station_mentions(text, pairs, base):
        return 0.3, "distance_only"
    if "양방향" in tokens or dest is None:
        return 0.9, "name_bidirectional"
    if _direction_named(text, tokens, base, dest):
        return 0.95, "name_direction"
    updown = {_UPDOWN[token] for token in tokens if token in _UPDOWN}
    if candidate.direction_code is not None and updown == {candidate.direction_code}:
        # 오피넷 (상)/(하)는 노선마다 기준이 KREX 상하행과 다를 수 있다(2026-11-27 중부내륙선). 같은
        # 휴게소 이름의 다른 방향 후보보다 이 후보가 가까울 때만 자동으로 본다.
        rivals = [
            other for other in others
            if other is not candidate and name_key(other.rest_area_name)[0] == base
        ]
        if all(candidate.distance_m < other.distance_m for other in rivals):
            return 0.85, "name_updown_nearest"
        return _REVIEW, "name_updown_far"
    if tokens:
        # 이름에 행선지·상하행 표기가 있는데 이 후보와 맞지 않는다.
        return _REVIEW, "name_conflict"
    return _REVIEW, "name_only"


def pair_station(
    station_name: str, candidates: Sequence[StationPairCandidate]
) -> StationPair | None:
    """주유소 하나를 400 m 안 휴게소 후보 중 하나와 짝짓는다(한 주유소만 본 판정). 후보가 없으면
    None.

    이름 근거가 거리보다 앞선다(같은 휴게소 상하행 주유소의 좌표가 서로 바뀌어 있는 원천 사례가
    있다).
    이름이 휴게소만 가리키고 방향 표기가 없으면(``name_only``) 그 휴게소 이름의 후보가 하나일 때만
    0.85(``name_single``)다. 같은 휴게소에 더 강한 짝이 있으면 약한 짝을 내리는 일대일 판정은
    :func:`pair_stations`가 한다.
    """
    if not candidates:
        return None
    scored = sorted(
        (
            (*_score(station_name, candidate, candidates), candidate)
            for candidate in candidates
        ),
        key=lambda row: (-row[0], row[2].distance_m, row[2].key),
    )
    confidence, method, best = scored[0]
    if method == "name_only" and sum(1 for row in scored if row[1] == "name_only") == 1:
        confidence, method = 0.85, "name_single"
    tied = [
        row
        for row in scored
        if row[0] == confidence and row[1] == method and row[2] is not best
    ]
    if tied and confidence >= STATION_PAIR_AUTO_CONFIDENCE and method != "name_bidirectional":
        # 같은 근거로 둘이 맞으면 고르지 않는다.
        confidence, method = _REVIEW, f"{method}_tie"
    return StationPair(best.key, confidence, method, best.distance_m)


@dataclass(frozen=True, slots=True)
class StationPoint:
    key: str
    name: str
    lon: float
    lat: float


@dataclass(frozen=True, slots=True)
class RestAreaPoint:
    key: str
    name: str
    direction_code: Literal["up", "down"] | None
    lon: float
    lat: float


def _distance_m(lon1: float, lat1: float, lon2: float, lat2: float) -> float:
    rad = math.pi / 180.0
    a = (
        math.sin((lat2 - lat1) * rad / 2) ** 2
        + math.cos(lat1 * rad) * math.cos(lat2 * rad) * math.sin((lon2 - lon1) * rad / 2) ** 2
    )
    return 2 * 6_372_797.560856 * math.asin(math.sqrt(a))


def pair_stations(
    stations: Iterable[StationPoint],
    rest_areas: Sequence[RestAreaPoint],
    *,
    radius_m: float = STATION_PAIR_RADIUS_M,
) -> dict[str, StationPair]:
    """주유소 전부를 한 번에 짝짓고 일대일로 다듬는다(:func:`pair_station` + 아래).

    한 휴게소에 자동 짝이 여럿이면 가장 강한 근거만 남기고 더 약한 근거의 짝은 검토로 내린다
    (``…_weaker``) — 휴게소 주유소는 방향마다 보통 하나라, 이름에 휴게소 지명이 든 근처 일반 주유소
    ("경산I.C주유소")가 약한 근거로 같은 휴게소에 붙는 오짝을 막는다. 같은 근거끼리(주유소·충전소
    따로
    등록)는 둘 다 둔다. 반경 밖 주유소는 결과에 없다.
    """
    # 위도 0.01°(약 1.1 km) 격자로 후보를 좁힌다.
    grid: dict[tuple[int, int], list[RestAreaPoint]] = defaultdict(list)
    for area in rest_areas:
        grid[(int(area.lat * 100), int(area.lon * 100))].append(area)
    pairs: dict[str, StationPair] = {}
    for station in stations:
        cell = (int(station.lat * 100), int(station.lon * 100))
        candidates = []
        for dlat in (-1, 0, 1):
            for dlon in (-1, 0, 1):
                for area in grid.get((cell[0] + dlat, cell[1] + dlon), ()):
                    distance = _distance_m(station.lon, station.lat, area.lon, area.lat)
                    if distance <= radius_m:
                        candidates.append(StationPairCandidate(
                            area.key, area.name, area.direction_code, distance
                        ))
        pair = pair_station(station.name, candidates)
        if pair is not None:
            pairs[station.key] = pair
    best: dict[str, float] = defaultdict(float)
    for pair in pairs.values():
        if pair.automatic:
            best[pair.key] = max(best[pair.key], pair.confidence)
    for key, pair in list(pairs.items()):
        if pair.automatic and pair.confidence < best[pair.key]:
            pairs[key] = StationPair(pair.key, _REVIEW, f"{pair.method}_weaker", pair.distance_m)
    return pairs
