"""숲·산 원천 항목의 공통 형태. 데이터셋별 받기·고르기와 저장이 함께 쓴다."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings

KST = ZoneInfo("Asia/Seoul")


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
    geometry_wkb: bytes | None = None
    #: 원본에서 내용과 관계없이 바뀌는 값을 뺀 것. 주면 변경 판정에 `raw`·`provider_row` 대신 쓴다.
    stable_raw: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class Selection:
    """한 번 받은 전체 집합에서 고른 항목. 받은 수는 언제나 고른 수와 이유별로 뺀 수의 합이다."""

    records: tuple[SourceFeatureRecord, ...]
    received: int
    excluded: Mapping[str, int] = field(default_factory=dict)
    #: 저장하되 일부 값을 비운 항목 수(이유별).
    cleared: Mapping[str, int] = field(default_factory=dict)
    #: 직전에 있던 식별자가 이번에 없는 이유를 아는가. 아는 부재는 축소 가드가 세지 않는다.
    explains_absent: Callable[[str, Collection[str]], bool] = lambda _previous, _present: False
    #: 읽지 못한 행이 있어 이번 결과로는 부재를 믿을 수 없는 이유. 있으면 읽은 항목만 반영하고 실행은 실패로 끝낸다.
    unread: str | None = None
    #: `unread`일 때 이번에 없는 항목을 그대로 둘지. 저장한 식별자와 속성을 받는다.
    keeps_absent: Callable[[str, Mapping[str, Any]], bool] = lambda _key, _attributes: True
    #: 이미 저장돼 있으면 이번 값으로 덮지 않을 식별자. 값을 짐작한 항목이다.
    guessed: frozenset[str] = frozenset()

    def __post_init__(self) -> None:
        if self.received != len(self.records) + sum(self.excluded.values()):
            raise ValueError("받은 수와 고른 수·뺀 수의 합이 다릅니다")
        if len({row.source_entity_id for row in self.records}) != len(self.records):
            raise ValueError("원천 식별자가 겹칩니다")


@dataclass(frozen=True, slots=True)
class Fetched:
    """받은 자료와 출처 기록. `provenance`는 실행 기록에 남기는 작은 값이다(파일 ID, 해시, 페이지 수)."""

    items: Any
    provenance: Mapping[str, Any] = field(default_factory=dict)
    #: 앞 실행이 받아 둔 것을 다시 썼으면 그중 가장 먼저 받은 시각.
    received_at: datetime | None = None


@dataclass(frozen=True, slots=True)
class FetchContext:
    """받기 함수에 주는 것. `retry`는 파일 하나를 통째로 다시 받는 재시도다."""

    session: AsyncSession
    settings: Settings
    source: str
    subset: str | None
    retry: Callable[[Callable[[], Awaitable[Any]]], Awaitable[Any]]
    sleep: Callable[[float], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class SelectContext:
    subset: str | None
    #: 직전 집합에서 대표(`attributes.is_representative`)였던 식별자.
    representatives: frozenset[str] = frozenset()


@dataclass(frozen=True)
class SourceDataset:
    """원천 데이터셋 하나. `key`·`provider`·`entity_type`·`category`는 Map의 값과 같아야 한다(`feature_id` 입력)."""

    key: str
    title: str
    provider: str
    entity_type: str
    kind: Literal["place", "route", "area", "notice"]
    category: str
    attribution: str
    source_url: str
    job_name: str
    trigger: str
    #: 수집 주기. 신선도 판정과 관리 화면이 쓴다. 실제 일정은 `cron`이고 기본 정지다.
    #: 계절마다 주기가 다르면 긴 쪽이다. 지금의 주기는 `interval_at`이 준다.
    interval: timedelta
    #: 식 하나, 또는 달을 나눈 식 여러 개. 한국 시각이다.
    cron: str | tuple[str, ...]
    completeness_fields: tuple[str, ...]
    fetch: Callable[[FetchContext], Awaitable[Fetched]]
    #: 받은 것을 고른다. worker thread에서 돈다. DB와 네트워크를 쓰지 않는다.
    select: Callable[[Any, SelectContext], Selection]
    #: 따로 받는 자료 번호와 이름. 모두 받아야 한 번에 바꾼다. 하나가 실패해도 나머지를 끝까지 받아 본다. 비면 자료 하나다.
    subsets: Mapping[str, str] = field(default_factory=dict)
    needs_service_key: bool = False
    #: 자료가 말하는 날(`YYYY-MM-DD`). 받은 날과 여러 해 차이가 난다. 항목마다 기준일이 있거나 계속 바뀌는 자료는 비운다.
    reference_date: str | None = None
    #: 거짓이면 이번에 없는 항목을 은퇴시키지 않고 번호와 함께 지운다. 저장할 것이 하나도 없어도 성공이다.
    keeps_history: bool = True
    #: 더 자주 받는 달(한국 시각)과 그때의 주기.
    busy_months: frozenset[int] = frozenset()
    busy_interval: timedelta | None = None

    def interval_at(self, moment: datetime) -> timedelta:
        """그 시각의 수집 주기. 자주 받는 달이 시작돼도 앞 주기 하나가 지난 뒤부터 짧은 주기를 쓴다. 그 전에는 받은 적이 없는 것이 정상이다."""
        if self.busy_interval is None:
            return self.interval
        months = {when.astimezone(KST).month for when in (moment, moment - self.interval)}
        return self.busy_interval if months <= self.busy_months else self.interval
