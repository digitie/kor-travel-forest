"""전국휴양림표준데이터(공공데이터포털 15013111) → 자연휴양림 원천 항목.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/krforest.py`·`docs/etl/forest-feature-etl.md` §2.1.
다운로드와 파싱은 `python-datagokr-api`가 맡는다. 공개 파일이라 서비스키가 필요 없다.

원천에는 휴양림 고유 번호가 없다. 제공기관코드는 여러 휴양림이 함께 쓰므로 식별자가 아니다. 그래서 Map과 같이
**운영 상태 표기를 뗀 이름 :: 지금의 공식 시도 이름**을 원천 식별자로 쓴다.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable
from typing import Any

from datagokr import DataGoKrClient
from datagokr.models import PublicRecreationForest

from app.services.provider_transport import ProviderTransport
from app.services.source_feature_identity import (
    current_sido_name,
    haversine_meters,
    make_payload_hash,
    normalize_korean_text,
)
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import in_korea

#: 경상남도 도청의 제공기관코드. 시군이 이미 올린 휴양림을 `이름(시군)`으로 다시 올린다.
PROVINCE_REFILER_CODE = "6480000"
#: 도청 재등록 행을 시군 행과 같은 시설로 보는 최대 거리(m).
REFILE_MAX_DISTANCE_M = 50.0

_STATUS_SUFFIX = re.compile(
    r"\s*[(（]\s*(휴장|임시\s*휴장|임시\s*미운영|미운영|운영\s*중단|휴업|휴관|폐장)\s*[)）]\s*$"
)
_PAREN_TEXT = re.compile(r"[(（]([^)）]*)[)）]")
_NAME_NOISE = re.compile(r"[\s()（）]")
_MIN_ALIAS_CHARS = 4


async def fetch_recreation_forests(context: FetchContext) -> Fetched:
    return Fetched(await context.retry(_download))


async def _download() -> list[PublicRecreationForest]:
    """공개 파일 하나를 끝까지 받는다. 라이브러리가 선언 건수·컬럼·앞뒤 메타데이터를 검사하고, 여기서 건수를 한 번 더 본다."""
    transport = ProviderTransport()
    client = DataGoKrClient(http_transport=transport)
    rows: list[PublicRecreationForest] = []
    declared: int | None = None
    try:
        async for page in client.recreation_forest.iter_file_pages():
            rows.extend(page.items)
            declared = page.total_count
    finally:
        await client.aclose()
        await transport.aclose()
    if declared is None or declared != len(rows):
        raise ValueError(f"휴양림 공개 파일이 완전하지 않습니다: 선언 {declared}건, 받은 {len(rows)}건")
    return rows


def split_status(name: str | None) -> tuple[str | None, str | None]:
    """`간월자연휴양림(임시 미운영)` → (`간월자연휴양림`, `임시 미운영`)."""
    text = normalize_korean_text(name)
    if text is None:
        return None, None
    match = _STATUS_SUFFIX.search(text)
    if match is None:
        return text, None
    return text[:match.start()].strip() or None, " ".join(match.group(1).split())


def natural_key(name: str | None, sido_name: str | None) -> str:
    """원천 식별자 `휴양림명::시도명`. 재개장이나 시도 이름 변경으로 바뀌지 않는다."""
    return f"{split_status(name)[0] or ''}::{current_sido_name(sido_name) or ''}"


def _aliases(name: str) -> set[str]:
    inner = [_NAME_NOISE.sub("", text) for text in _PAREN_TEXT.findall(name)]
    names = {_NAME_NOISE.sub("", _PAREN_TEXT.sub("", name)), *inner}
    return {alias for alias in names if len(alias) >= _MIN_ALIAS_CHARS}


def _same_facility(a: str, b: str) -> bool:
    return any(x in y or y in x for x in _aliases(a) for y in _aliases(b))


def _point(item: PublicRecreationForest) -> tuple[float, float] | None:
    """쓸 수 있는 좌표. 하나만 있거나 우리나라 밖이면 없는 것으로 본다. 원본 값은 `raw`에 그대로 남는다."""
    if item.latitude is None or item.longitude is None or not in_korea(item.longitude, item.latitude):
        return None
    return item.latitude, item.longitude


def _is_refile(item: PublicRecreationForest) -> bool:
    return (item.instt_code or "").strip() == PROVINCE_REFILER_CODE


def _rank(item: PublicRecreationForest) -> tuple[bool, int, str]:
    """같은 식별자의 행 순위: 도청 재등록은 맨 뒤, 기준일이 늦은 행 먼저, 같으면 원문 JSON 순서."""
    day = item.reference_date.toordinal() if item.reference_date else 0
    return _is_refile(item), -day, json.dumps(item.raw, sort_keys=True, ensure_ascii=False, default=str)


def _record(item: PublicRecreationForest, key: str) -> SourceFeatureRecord:
    name, status = split_status(item.rcrfrst_nm)
    # Map이 저장하는 `raw_data`와 키·값이 같다. 값이 없는 방문 안내 키는 두지 않는다. 그래야 해시도 같다.
    visitor = {
        "capacity": None if item.aceptnc_co is None else str(item.aceptnc_co),
        "entrance_fee": item.admfee,
        "accommodation_available": item.stayng_posbl_yn,
        "main_facilities": item.main_fclty_nm,
        "reference_date": item.reference_date.isoformat() if item.reference_date else None,
    }
    raw: dict[str, Any] = {
        "name": item.rcrfrst_nm,
        "sido_name": item.ctprvn_nm,
        "forest_type": item.rcrfrst_type,
        "address": item.rdnmadr,
        "phone_number": item.telephone_number,
        "homepage_url": item.homepage_url,
        "latitude": None if item.latitude is None else str(item.latitude),
        "longitude": None if item.longitude is None else str(item.longitude),
        "institution_code": item.instt_code,
        **{field: value for field, value in visitor.items() if value is not None},
    }
    latitude, longitude = _point(item) or (None, None)
    return SourceFeatureRecord(
        source_entity_id=key,
        name=name or "",
        latitude=latitude,
        longitude=longitude,
        region_name=current_sido_name(item.ctprvn_nm),
        address=normalize_korean_text(item.rdnmadr),
        phone_number=item.telephone_number,
        homepage_url=item.homepage_url,
        operating_status=status,
        attributes={
            "forest_type": normalize_korean_text(item.rcrfrst_type),
            "institution_name": item.institution_nm,
            # 원천 면적은 단위가 섞여 있다(㎡와 ha로 보이는 값). 비교하지 말고 참고로만 쓴다.
            "area_as_published": item.rcrfrst_ar,
            **visitor,
        },
        raw=raw,
        raw_payload_hash=make_payload_hash(raw),
        provider_row=item.raw,
    )


def select_recreation_forests(items: Iterable[PublicRecreationForest], _context: SelectContext | None = None) -> Selection:
    """저장할 행을 고른다. Map `select_recreation_forest_rows`와 같은 규칙이다.

    1. 이름 없는 행은 뺀다.
    2. 도청 재등록 행은 50m 안에 이름이 같은 다른 기관 행이 있으면 뺀다.
    3. 식별자가 같은 행은 하나만 남긴다. 주소와 좌표가 같아도 이름이 다른 시설은 둘 다 남는다.
    """
    listed = list(items)
    others = [(point, base) for item in listed if not _is_refile(item)
              and (point := _point(item)) and (base := split_status(item.rcrfrst_nm)[0])]
    unnamed, refiles = 0, []
    dropped: set[str] = set()
    groups: dict[str, list[PublicRecreationForest]] = {}
    for item in listed:
        base = split_status(item.rcrfrst_nm)[0]
        if base is None:
            unnamed += 1
            continue
        key, point = natural_key(item.rcrfrst_nm, item.ctprvn_nm), _point(item)
        if _is_refile(item) and point and any(
            haversine_meters(point, other) <= REFILE_MAX_DISTANCE_M and _same_facility(base, name)
            for other, name in others
        ):
            refiles.append(base)
            dropped.add(key)
            continue
        groups.setdefault(key, []).append(item)
    chosen = {key: min(rows, key=_rank) for key, rows in groups.items()}
    records = tuple(_record(item, key) for key, item in chosen.items())
    dropped -= groups.keys()

    def explains_absent(previous: str, present: Collection[str]) -> bool:
        """사라진 식별자의 이유를 아는가: 도청 재등록으로 뺐거나, 옛 시도 이름·운영 상태가 든 옛 식별자다."""
        if previous in dropped:
            return True
        name, separator, sido = previous.rpartition("::")
        current = natural_key(name, sido) if separator else previous
        return current != previous and current in present

    return Selection(
        records=records,
        received=len(listed),
        excluded={"province_refile": len(refiles), "unnamed": unnamed,
                  "duplicate_key": sum(len(rows) - 1 for rows in groups.values())},
        cleared={"invalid_coordinates": sum(
            _point(item) is None and (item.latitude, item.longitude) != (None, None) for item in chosen.values())},
        explains_absent=explains_absent,
    )
