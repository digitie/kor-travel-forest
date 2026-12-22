"""국립공원공단 시설 네 자료와 국가지질공원 지질명소 → 원천 항목.

원본: kor-travel-map `6a8c0c42` `src/kortravelmap/providers/knps.py`. 받기와 읽기는 `python-knps-api`가 맡는다.

**탐방안내소·화장실·야영장의 관리번호는 원천 파일에서 깨져 있다.** 표 계산 프로그램을 거치며 12자리 번호가 `1.00102E+11`처럼
반올림됐다. 2026-12-22 파일의 766행 가운데 367행이 그렇다. Map은 이 값을 그대로 써서 서로 다른 시설을 하나로 합쳤다(화장실 600곳이
325곳). 관리번호는 `공원사무소코드 + 분류코드 4자리 + 일련번호 4자리`라 옆 열로 되살릴 수 있고, 되살린 번호는 겹치지 않는다. 멀쩡한
399행 가운데 398행은 이 규칙과 똑같고 1행은 일련번호만 다르다. 그래서 깨진 번호만 되살리고 나머지는 원천 값을 쓴다.

대피소와 지질명소는 원천에 믿을 만한 번호가 없다. 대피소는 `사무소::이름`, 지질명소는 `지질공원::이름`을 쓴다. Map이 쓰던 행 해시와
연번은 다른 값이 바뀌거나 행이 늘면 함께 바뀐다. Map 장소와는 이름과 좌표로 잇는다(`app/services/place_ids.py`).
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Callable, Iterable, Mapping
from functools import partial
from typing import Any

from knps.models import KnpsPlaceRecord

from app.services.collection_failures import SourceFileError
from app.services.provider_files import fetch_knps, sido_of
from app.services.source_feature_identity import make_payload_hash, normalize_korean_text
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import in_korea

#: 국립공원 시설 파일의 분류코드.
FACILITY_CLASSES = {
    "103": "탐방안내소", "104": "탐방지원센터", "201": "화장실", "202": "이동식 화장실", "302": "야영장", "303": "자동차야영장"}
#: 반올림된 관리번호. 일련번호는 1부터라 멀쩡한 번호는 0000으로 끝나지 않는다.
_ROUNDED_ID = re.compile(r"[0-9.]+E\+[0-9]+|[0-9]+0000", re.IGNORECASE)
_FULL_ID = re.compile(r"[0-9]{11,12}")
_CODE = re.compile(r"\(([A-Z_]+)\)$")
_YEAR = re.compile(r"(1[89]|20)[0-9]{2}")


async def fetch_facilities(context: FetchContext) -> Fetched:
    return await fetch_knps(context, lambda client: client.files.read_place_records(context.source))


async def fetch_geosites(context: FetchContext) -> Fetched:
    return await fetch_knps(context, lambda client: client.files.read_place_records("geosites"))


def _codes(item: KnpsPlaceRecord) -> dict[str, str | None]:
    """`공원사무소코드(PO_CD)` 같은 열 이름에서 코드만 떼어 찾기 쉽게 한다."""
    return {match.group(1): normalize_korean_text(value) for key, value in item.raw.items() if (match := _CODE.search(key))}


def facility_id(codes: Mapping[str, str | None]) -> str:
    """관리번호. 원천에서 반올림된 번호는 사무소·분류·일련번호로 되살린다. 되살릴 수 없으면 형식이 바뀐 것이다."""
    published = codes.get("ID_CD") or ""
    if _FULL_ID.fullmatch(published) and not _ROUNDED_ID.fullmatch(published):
        return published
    office, kind, serial = (codes.get(name) or "" for name in ("PO_CD", "CLASS_CD", "SEQNO"))
    restored = f"{office}{kind.zfill(4)}{serial.zfill(4)}"
    if not (office.isdecimal() and kind.isdecimal() and serial.isdecimal() and _FULL_ID.fullmatch(restored)):
        raise SourceFileError("국립공원 시설의 관리번호를 되살릴 열이 없습니다")
    return restored


def _flag(value: str | None) -> bool | None:
    return {"1": True, "0": False}.get(value or "")


def _number(value: str | None) -> int | None:
    return int(value) if value and value.isdecimal() else None


def _record(item: KnpsPlaceRecord, key: str, name: str, **values: Any) -> SourceFeatureRecord:
    usable = item.latitude is not None and item.longitude is not None and in_korea(item.longitude, item.latitude)
    address = normalize_korean_text(values.pop("address", item.road_address or item.jibun_address))
    raw = dict(item.raw)
    return SourceFeatureRecord(
        source_entity_id=key, name=name, latitude=item.latitude if usable else None,
        longitude=item.longitude if usable else None, address=address, region_name=sido_of(address),
        phone_number=normalize_korean_text(item.tel), raw=raw, raw_payload_hash=make_payload_hash(raw), **values)


def _facility(item: KnpsPlaceRecord, name: str) -> SourceFeatureRecord:
    codes = _codes(item)
    return _record(
        item, facility_id(codes), name,
        operating_status="사용 중지" if codes.get("USE_YN") == "0" else None,
        attributes={
            "facility_type": FACILITY_CLASSES.get(codes.get("CLASS_CD") or ""), "park_office_code": codes.get("PO_CD"),
            "name_en": normalize_korean_text(item.name_en), "jibun_address": normalize_korean_text(item.jibun_address),
            "elevation": item.elevation, "wheelchair_accessible": _flag(codes.get("DSPSN_TOIL")),
            "site_count": _number(codes.get("CMP_NUM")), "fee_charged": _flag(codes.get("CMP_CHR")),
        })


def _shelter(item: KnpsPlaceRecord, name: str) -> SourceFeatureRecord:
    office = normalize_korean_text(item.raw.get("사무소"))
    if office is None:
        raise SourceFileError("knps_shelters: 관리 사무소 열이 없습니다")
    year = _YEAR.search(item.raw.get("시공년") or "")
    return _record(item, f"{office}::{name}", name, attributes={
        "facility_type": "대피소", "park_office_name": office,
        "floor_area": _number(normalize_korean_text(item.raw.get("연면적."))), "built_year": int(year.group()) if year else None})


def _geosite(item: KnpsPlaceRecord, name: str) -> SourceFeatureRecord:
    park = normalize_korean_text(item.raw.get("지질공원명"))
    if park is None:
        raise SourceFileError("knps_geosites: 지질공원 이름 열이 없습니다")
    return _record(item, f"{park}::{name}", name, address=item.raw.get("대표주소"), attributes={
        "geopark_name": park, "designation": normalize_korean_text(item.raw.get("구분")),
        "area_square_meters": normalize_korean_text(item.raw.get("총 면적(m2)"))})


def _select(
    build: Callable[[KnpsPlaceRecord, str], SourceFeatureRecord],
    items: Iterable[KnpsPlaceRecord], _context: SelectContext | None = None,
) -> Selection:
    listed = list(items)
    records: dict[str, SourceFeatureRecord] = {}
    excluded: Counter[str] = Counter(unnamed=0, duplicate_key=0)
    for item in listed:
        name = normalize_korean_text(item.name)
        if name is None:
            excluded["unnamed"] += 1
            continue
        record = build(item, name)
        if record.source_entity_id in records:
            excluded["duplicate_key"] += 1
        else:
            records[record.source_entity_id] = record
    return Selection(tuple(records.values()), len(listed), dict(excluded), {
        "invalid_coordinates": sum(record.latitude is None for record in records.values())})


select_facilities = partial(_select, _facility)
select_shelters = partial(_select, _shelter)
select_geosites = partial(_select, _geosite)
