"""숲·산 원천 항목의 공통 형태. 데이터셋별 변환과 저장이 함께 쓴다."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True, slots=True)
class SourceFeatureRecord:
    """원천 항목 하나. `raw`는 Map이 저장하는 원본 dict와 같은 모양이고 `provider_row`는 제공기관이 준 행 그대로다."""

    source_entity_id: str
    name: str
    raw: dict[str, Any]
    raw_payload_hash: str
    latitude: float | None = None
    longitude: float | None = None
    region_name: str | None = None
    address: str | None = None
    phone_number: str | None = None
    homepage_url: str | None = None
    operating_status: str | None = None
    attributes: dict[str, Any] = field(default_factory=dict)
    provider_row: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class Selection:
    """한 번 받은 전체 집합에서 고른 항목. 받은 수는 언제나 고른 수와 이유별로 뺀 수의 합이다."""

    records: tuple[SourceFeatureRecord, ...]
    received: int
    excluded: Mapping[str, int] = field(default_factory=dict)
    #: 직전에 있던 식별자가 이번에 없는 이유를 아는가. 아는 부재는 축소 가드가 세지 않는다.
    explains_absent: Callable[[str, Collection[str]], bool] = lambda _previous, _present: False

    def __post_init__(self) -> None:
        if self.received != len(self.records) + sum(self.excluded.values()):
            raise ValueError("받은 수와 고른 수·뺀 수의 합이 다릅니다")
        if len({row.source_entity_id for row in self.records}) != len(self.records):
            raise ValueError("원천 식별자가 겹칩니다")
