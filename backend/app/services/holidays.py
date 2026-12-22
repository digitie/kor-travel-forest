from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta

from kasi import KasiClient
from kasi.exceptions import KasiError

from app.core.config import Settings
from app.services import runtime_settings
from app.core.time_utils import now_utc

WEEKDAY_LABELS = ["월", "화", "수", "목", "금", "토", "일"]

SAMPLE_HOLIDAYS = [
    (date(2025, 5, 5), "어린이날"),
    (date(2025, 6, 6), "현충일"),
    (date(2025, 8, 15), "광복절"),
    (date(2025, 10, 3), "개천절"),
    (date(2025, 10, 9), "한글날"),
    (date(2025, 12, 25), "기독탄신일"),
    (date(2026, 1, 1), "신정"),
    (date(2026, 2, 16), "설날"),
    (date(2026, 2, 17), "설날"),
    (date(2026, 2, 18), "설날"),
    (date(2026, 3, 2), "삼일절 대체공휴일"),
    (date(2026, 5, 5), "어린이날"),
    (date(2026, 5, 25), "부처님오신 날"),
]


@dataclass(frozen=True, slots=True)
class HolidayItem:
    local_date: date
    name: str
    is_holiday: bool = True


@dataclass(frozen=True, slots=True)
class HolidayLookupResult:
    source: str
    status: str
    error_message: str | None
    items: list[HolidayItem]


class HolidayClient:
    source: str

    async def fetch_month(self, year: int, month: int) -> list[HolidayItem]:
        raise NotImplementedError


class FixtureHolidayClient(HolidayClient):
    source = "sample_holiday_info"

    async def fetch_month(self, year: int, month: int) -> list[HolidayItem]:
        return [
            HolidayItem(local_date=local_date, name=name)
            for local_date, name in SAMPLE_HOLIDAYS
            if (local_date.year, local_date.month) == (year, month)
        ]


class KasiHolidayClient(HolidayClient):
    """`python-kasi-api`(`kasi`)의 `holiday_month()`(`SpcdeInfoService/getRestDeInfo`)로
    한 달의 공휴일을 조회한다. HTTP 호출, 응답 envelope·결과코드 처리, 페이지 순회,
    총건수 완전성과 행 형식 검증은 모두 kasi가 맡고, 어긋나면 `KasiError`를 던진다
    (ADR-006: provider 라이브러리 원칙). 이 클라이언트는 결과를 `HolidayItem`으로 옮길 뿐이다."""

    source = "kasi_holiday_info"

    def __init__(self, settings: Settings) -> None:
        if not settings.data_go_kr_service_key:
            raise ValueError("공공데이터 서비스키가 필요합니다.")
        self.settings = settings

    async def fetch_month(self, year: int, month: int) -> list[HolidayItem]:
        async with KasiClient(
            service_key=self.settings.data_go_kr_service_key,
            timeout=self.settings.api_timeout_seconds,
        ) as client:
            holidays = await client.holiday_month(sol_year=year, sol_month=month)
        return [
            HolidayItem(local_date=holiday.solar_date, name=holiday.name, is_holiday=holiday.is_holiday)
            for holiday in holidays
        ]


class HolidayService:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.client = _build_client(settings)
        self._cache: dict[tuple[int, int], tuple[datetime, HolidayLookupResult]] = {}

    async def get_holidays(self, start_date: date, end_date: date) -> HolidayLookupResult:
        if end_date < start_date:
            return HolidayLookupResult(source="none", status="success", error_message=None, items=[])
        if self.client is None:
            return HolidayLookupResult(
                source="disabled",
                status="config_error",
                error_message="공휴일 API 서비스키가 설정되지 않았습니다.",
                items=[],
            )

        items: list[HolidayItem] = []
        errors: list[str] = []
        sources: set[str] = set()

        for year, month in _iter_months(start_date, end_date):
            result = await self._get_month(self.client, year, month)
            sources.add(result.source)
            if result.error_message:
                errors.append(result.error_message)
            items.extend(
                item
                for item in result.items
                if item.is_holiday and start_date <= item.local_date <= end_date
            )

        unique_items = _deduplicate_holidays(items)
        status = "success"
        if errors:
            status = "upstream_error"
        elif sources == {"sample_holiday_info"}:
            status = "sample"

        return HolidayLookupResult(
            source=",".join(sorted(sources)) or "none",
            status=status,
            error_message="\n".join(errors) if errors else None,
            items=unique_items,
        )

    async def get_recent_holidays(self, end_date: date, limit: int = 8) -> HolidayLookupResult:
        start_date = end_date - timedelta(days=730)
        result = await self.get_holidays(start_date, end_date)
        by_date = collapse_holidays_by_date(result.items)
        return HolidayLookupResult(
            source=result.source,
            status=result.status,
            error_message=result.error_message,
            items=sorted(by_date, key=lambda item: item.local_date, reverse=True)[:limit],
        )

    async def _get_month(self, client: HolidayClient, year: int, month: int) -> HolidayLookupResult:
        cache_key = (year, month)
        current_time = now_utc()
        cached = self._cache.get(cache_key)
        if cached and cached[0] > current_time:
            return cached[1]

        try:
            items = await client.fetch_month(year, month)
            result = HolidayLookupResult(
                source=client.source,
                status="success",
                error_message=None,
                items=_deduplicate_holidays(items),
            )
        except (KasiError, ValueError) as exc:
            # kasi의 인증·한도·서버 오류와 불완전한 달·형식이 어긋난 행(KasiParseError)을 모두
            # 같은 상위 실패로 기록한다. 일부 행만 남겨 확인된 달처럼 보이게 하지 않는다.
            result = HolidayLookupResult(
                source="kasi_holiday_info",
                status="upstream_error",
                error_message=f"공휴일 API 응답을 읽지 못했습니다. {type(exc).__name__}",
                items=[],
            )

        expires_at = current_time + timedelta(seconds=max(self.settings.holiday_cache_seconds, 0))
        self._cache[cache_key] = (expires_at, result)
        return result


def collapse_holidays_by_date(items: list[HolidayItem]) -> list[HolidayItem]:
    names_by_date: dict[date, set[str]] = {}
    for item in items:
        names_by_date.setdefault(item.local_date, set()).add(item.name)
    return [
        HolidayItem(local_date=local_date, name=" / ".join(sorted(names)))
        for local_date, names in names_by_date.items()
    ]


def format_holiday_sentence(items: list[HolidayItem]) -> str:
    if not items:
        return "지난주, 이번주, 다음주에는 공휴일이 없습니다."
    labels = [
        f"{item.local_date.month}/{item.local_date.day} ({WEEKDAY_LABELS[item.local_date.weekday()]}) {item.name}"
        for item in items
    ]
    return f"{', '.join(labels)} 입니다."


def _iter_months(start_date: date, end_date: date) -> list[tuple[int, int]]:
    cursor = date(start_date.year, start_date.month, 1)
    end_month = date(end_date.year, end_date.month, 1)
    months: list[tuple[int, int]] = []
    while cursor <= end_month:
        months.append((cursor.year, cursor.month))
        if cursor.month == 12:
            cursor = date(cursor.year + 1, 1, 1)
        else:
            cursor = date(cursor.year, cursor.month + 1, 1)
    return months


def _deduplicate_holidays(items: list[HolidayItem]) -> list[HolidayItem]:
    seen: set[tuple[date, str]] = set()
    unique: list[HolidayItem] = []
    for item in sorted(items, key=lambda holiday: (holiday.local_date, holiday.name)):
        key = (item.local_date, item.name)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _build_client(settings: Settings) -> HolidayClient | None:
    if settings.data_go_kr_service_key:
        return KasiHolidayClient(settings)
    if runtime_settings.sample_clients_allowed(settings):
        return FixtureHolidayClient()
    return None
