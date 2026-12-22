"""Map과 같은 원천 식별 규칙.

kor-travel-map은 `provider`·`dataset_key`·원천 식별자로 `feature_id`를, 원본 dict의 해시로 `source_record_key`를 만든다.
forest가 원천을 대신 받아도 두 값이 바뀌지 않아야 하므로, 이 모듈의 규칙은 Map `d2e269f3e`의 다음 코드와 결과가 같다.

- `normalize_korean_text`: `core/address.py`
- `current_sido_name`: `core/venue_match.py`
- `make_payload_hash`: `core/ids.py`

규칙을 바꾸면 Map에 이미 있는 장소가 은퇴하고 새 장소로 다시 생긴다. 결과는 `tests/test_recreation_forests.py`가 Map이
실제로 만든 값으로 고정한다.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import unicodedata
from typing import Any

_WHITESPACE = re.compile(r"\s+")

#: 시도 이름 접두 → 지금의 공식 이름. 원천 파일은 옛 이름과 새 이름을 섞어 쓴다. 긴 접두부터 본다.
_SIDO_NAMES = tuple(sorted({
    "서울": "서울특별시", "부산": "부산광역시", "대구": "대구광역시", "인천": "인천광역시",
    "광주": "전남광주통합특별시", "전남": "전남광주통합특별시", "전라남": "전남광주통합특별시",
    "대전": "대전광역시", "울산": "울산광역시", "세종": "세종특별자치시", "경기": "경기도", "강원": "강원특별자치도",
    "충북": "충청북도", "충청북": "충청북도", "충남": "충청남도", "충청남": "충청남도",
    "전북": "전북특별자치도", "전라북": "전북특별자치도", "경북": "경상북도", "경상북": "경상북도",
    "경남": "경상남도", "경상남": "경상남도", "제주": "제주특별자치도",
}.items(), key=lambda item: -len(item[0])))

#: 행정 코드 앞 두 자리 → 시도. 강원과 전북은 특별자치도가 되기 전의 코드도 쓴다.
_SIDO_CODES = {
    "11": "서울", "26": "부산", "27": "대구", "28": "인천", "29": "광주", "30": "대전", "31": "울산", "36": "세종", "41": "경기",
    "42": "강원", "51": "강원", "43": "충북", "44": "충남", "45": "전북", "52": "전북", "46": "전남", "47": "경북", "48": "경남",
    "49": "제주", "50": "제주",
}
_CURRENT_SIDO_NAMES = frozenset(name for _prefix, name in _SIDO_NAMES)


def normalize_korean_text(value: str | None) -> str | None:
    """NFKC로 맞추고 공백을 하나로 줄인다. 빈 문자열은 None이다."""
    if value is None:
        return None
    text = unicodedata.normalize("NFKC", value).strip()
    return _WHITESPACE.sub(" ", text) if text else None


def current_sido_name(value: str | None) -> str | None:
    """시도 이름을 지금의 공식 이름으로 바꾼다. 모르는 이름은 앞뒤 공백만 정리한다."""
    text = unicodedata.normalize("NFC", value or "").strip()
    if not text:
        return None
    return next((name for prefix, name in _SIDO_NAMES if text.startswith(prefix)), text)


def is_sido_name(value: str | None) -> bool:
    return value in _CURRENT_SIDO_NAMES


def sido_name_from_code(code: str | None) -> str | None:
    """행정 코드의 앞 두 자리로 찾은 시도 이름."""
    return current_sido_name(_SIDO_CODES.get((code or "")[:2]))


def make_payload_hash(data: Any) -> str:
    """정렬한 JSON의 SHA-256 앞 32자. JSON 값만 받는다(날짜·숫자 변환은 호출자가 먼저 한다)."""
    text = json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(text.encode()).hexdigest()[:32]


def haversine_meters(a: tuple[float, float], b: tuple[float, float]) -> float:
    """(위도, 경도) 두 점의 거리(m). 지구 반지름은 Map과 같은 6,371,000m다."""
    lat_a, lat_b = math.radians(a[0]), math.radians(b[0])
    half = (math.sin((lat_b - lat_a) / 2) ** 2
            + math.cos(lat_a) * math.cos(lat_b) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2)
    return 6_371_000.0 * 2 * math.atan2(math.sqrt(half), math.sqrt(1 - half))
