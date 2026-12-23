"""산림청 휴양림·수목원 위치도(PBD0000180)와 한국산림복지진흥원 소속기관(15061976) → 원천 항목.

원본: kor-travel-map `6a8c0c42` `src/kortravelmap/providers/krforest.py`의 `krforest_arboretums`·`krforest_welfare`. 받기와 읽기는
`python-krforest-api`가 맡는다.

수목원 자료의 식별자(`이름::지역 코드`)는 Map과 같다. 산림복지 기관의 식별자는 Map과 다르다. Map이 쓰던 연번은 기관이 하나 늘거나
줄면 뒤가 모두 밀린다. 그래서 기관 이름을 쓴다. Map 장소와는 이름과 좌표로 잇는다(`app/services/place_ids.py`).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

from krforest.models import ForestSpatialPoint, ForestWelfareInstitution

from app.services.provider_files import fetch_krforest, sido_of
from app.services.source_feature_identity import make_payload_hash, normalize_korean_text, sido_name_from_code
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import in_korea


async def fetch_arboretums(context: FetchContext) -> Fetched:
    return await fetch_krforest(context, lambda client: client.travel.recreation_forest_arboretums())


async def fetch_welfare(context: FetchContext) -> Fetched:
    return await fetch_krforest(context, lambda client: client.travel.forest_welfare_institutions())


def _arboretum(item: ForestSpatialPoint, key: str, name: str) -> SourceFeatureRecord:
    usable = item.latitude is not None and item.longitude is not None and in_korea(item.longitude, item.latitude)
    raw = {
        "name": item.name, "category": item.category, "address": item.address,
        "phone_number": item.phone_number, "homepage_url": item.homepage_url,
        "latitude": None if item.latitude is None else str(item.latitude),
        "longitude": None if item.longitude is None else str(item.longitude),
        "region_code": item.region_code, "region_name": item.region_name,
    }
    return SourceFeatureRecord(
        source_entity_id=key, name=name,
        latitude=item.latitude if usable else None, longitude=item.longitude if usable else None,
        region_name=sido_of(item.address) or sido_name_from_code(item.region_code), address=normalize_korean_text(item.address),
        phone_number=normalize_korean_text(item.phone_number), homepage_url=normalize_korean_text(item.homepage_url),
        attributes={
            # 이 자료는 휴양림과 수목원을 함께 담는다. 화면은 이 값으로 가른다.
            "category": normalize_korean_text(item.category), "owner_type": normalize_korean_text(item.owner_name),
            "town_name": normalize_korean_text(item.region_name), "town_code": item.region_code,
        },
        raw=raw, raw_payload_hash=make_payload_hash(raw), provider_row=dict(item.raw),
    )


def select_arboretums(items: Iterable[ForestSpatialPoint], _context: SelectContext | None = None) -> Selection:
    listed = list(items)
    records: dict[str, SourceFeatureRecord] = {}
    excluded: Counter[str] = Counter(unnamed=0, duplicate_key=0)
    cleared = 0
    for item in listed:
        name = normalize_korean_text(item.name)
        if name is None:
            excluded["unnamed"] += 1
            continue
        key = f"{name}::{item.region_code or item.region_name or ''}"
        if key in records:
            excluded["duplicate_key"] += 1
            continue
        records[key] = _arboretum(item, key, name)
        cleared += records[key].latitude is None and item.latitude is not None
    return Selection(tuple(records.values()), len(listed), dict(excluded), {"invalid_coordinates": cleared})


def _welfare(item: ForestWelfareInstitution, name: str) -> SourceFeatureRecord:
    usable = item.latitude is not None and item.longitude is not None and in_korea(item.longitude, item.latitude)
    # 도로명 주소와 구주소가 서로 다른 곳을 가리키면 어느 쪽도 싣지 않는다(라이브러리가 판정한다).
    address = None if item.address_conflict else normalize_korean_text(item.address)
    raw = dict(item.raw)
    return SourceFeatureRecord(
        source_entity_id=name, name=name,
        latitude=item.latitude if usable else None, longitude=item.longitude if usable else None,
        region_name=sido_of(address) or sido_name_from_code(item.legal_code), address=address,
        phone_number=normalize_korean_text(item.tel),
        attributes={"address_conflict": item.address_conflict, "coordinate_conflict": item.coordinate_conflict},
        raw=raw, raw_payload_hash=make_payload_hash(raw),
    )


def select_welfare(items: Iterable[ForestWelfareInstitution], _context: SelectContext | None = None) -> Selection:
    listed = list(items)
    records: dict[str, SourceFeatureRecord] = {}
    excluded: Counter[str] = Counter(unnamed=0, duplicate_key=0)
    for item in listed:
        name = normalize_korean_text(item.name)
        reason = "unnamed" if name is None else "duplicate_key" if name in records else None
        if reason:
            excluded[reason] += 1
        else:
            records[name] = _welfare(item, name)
    return Selection(tuple(records.values()), len(listed), dict(excluded), {
        "coordinate_conflict": sum(item.coordinate_conflict for item in listed),
        "address_conflict": sum(item.address_conflict for item in listed)})
