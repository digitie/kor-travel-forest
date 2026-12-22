from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from kasi._http import KasiHttpResult
from kasi.exceptions import KasiRateLimitError

from app.core.config import Settings
from app.services.holidays import (
    HolidayItem,
    HolidayService,
    KasiHolidayClient,
    collapse_holidays_by_date,
    format_holiday_sentence,
)

# 2026-12-02 data.go.kr `getRestDeInfo` 2026년 5월 실제 응답 body(locdate·seq가 JSON 숫자).
MAY_2026_ROWS = [
    {"dateKind": "01", "dateName": "노동절", "isHoliday": "Y", "locdate": 20260501, "seq": 2},
    {"dateKind": "01", "dateName": "어린이날", "isHoliday": "Y", "locdate": 20260505, "seq": 2},
    {"dateKind": "01", "dateName": "부처님오신날", "isHoliday": "Y", "locdate": 20260524, "seq": 1},
    {"dateKind": "01", "dateName": "대체공휴일(부처님오신날)", "isHoliday": "Y", "locdate": 20260525, "seq": 1},
]


def _body(rows: Any, total: Any = "auto") -> dict[str, Any]:
    body: dict[str, Any] = {"items": {"item": rows} if rows else "", "pageNo": 1, "numOfRows": 50}
    if total == "auto":
        total = len(rows) if isinstance(rows, list) else int(bool(rows))
    if total is not None:
        body["totalCount"] = total
    return body


def _kasi_http(monkeypatch: pytest.MonkeyPatch, *bodies_or_errors: Any) -> AsyncMock:
    """실제 kasi `holiday_month()` 검증을 그대로 통과시키고 HTTP 결과만 바꾼다."""

    effects = [
        item if isinstance(item, Exception)
        else KasiHttpResult(body=item, request={}, response={"status_code": 200})
        for item in bodies_or_errors
    ]
    mock = AsyncMock(side_effect=effects)
    monkeypatch.setattr("kasi._http.KasiHttp.get_result", mock)
    return mock


def _service() -> HolidayService:
    return HolidayService(Settings(data_go_kr_service_key="fake"))


@pytest.mark.asyncio
async def test_kasi_holiday_client_maps_recorded_month(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [*MAY_2026_ROWS, {"dateKind": "", "dateName": "기념일", "isHoliday": "N", "locdate": "20260509", "seq": ""}]
    _kasi_http(monkeypatch, _body(rows))

    items = await KasiHolidayClient(Settings(data_go_kr_service_key="fake")).fetch_month(2026, 5)

    assert items == [
        HolidayItem(local_date=date(2026, 5, 1), name="노동절"),
        HolidayItem(local_date=date(2026, 5, 5), name="어린이날"),
        HolidayItem(local_date=date(2026, 5, 24), name="부처님오신날"),
        HolidayItem(local_date=date(2026, 5, 25), name="대체공휴일(부처님오신날)"),
        HolidayItem(local_date=date(2026, 5, 9), name="기념일", is_holiday=False),
    ]


@pytest.mark.asyncio
async def test_service_returns_only_holidays_in_range(monkeypatch: pytest.MonkeyPatch) -> None:
    rows = [*MAY_2026_ROWS, {"dateKind": "", "dateName": "기념일", "isHoliday": "N", "locdate": "20260509", "seq": ""}]
    _kasi_http(monkeypatch, _body(rows))

    result = await _service().get_holidays(date(2026, 5, 2), date(2026, 5, 24))

    assert (result.source, result.status, result.error_message) == ("kasi_holiday_info", "success", None)
    assert result.items == [
        HolidayItem(local_date=date(2026, 5, 5), name="어린이날"),
        HolidayItem(local_date=date(2026, 5, 24), name="부처님오신날"),
    ]


@pytest.mark.asyncio
async def test_explicitly_empty_month_is_success(monkeypatch: pytest.MonkeyPatch) -> None:
    _kasi_http(monkeypatch, _body("", total=0))

    result = await _service().get_holidays(date(2026, 4, 1), date(2026, 4, 30))

    assert (result.status, result.items, result.error_message) == ("success", [], None)


def _row(**overrides: Any) -> dict[str, Any]:
    # 원천의 다섯 키를 모두 둔다. 키 자체가 빠진 응답은 kasi schema-drift 검사 몫이고,
    # 여기서는 값이 어긋난 행이 그 달 전체를 실패시키는지만 본다.
    return {"dateKind": "01", "dateName": "휴일", "isHoliday": "Y", "locdate": "20260928", "seq": 1, **overrides}


@pytest.mark.asyncio
@pytest.mark.parametrize("rows,total", [
    # 행 형식 오류는 조용히 버려지지 않고 그 달 전체가 실패한다.
    ([_row(dateName="")], "auto"),
    ([_row(isHoliday="")], "auto"),
    ([_row(isHoliday="unknown")], "auto"),
    ([_row(locdate="20260999")], "auto"),
    ([_row(locdate="20261001")], "auto"),  # 요청 월 밖
    ([_row(), _row(dateName="")], "auto"),  # 정상 행이 있어도 남기지 않는다
    ([_row(), None], 2),
    # 완전성을 확인할 수 없는 달은 공휴일 없는 달이 아니다.
    ([], None),
    ([_row()], None),
    ([_row()], 0),
    ([], 51),
])
async def test_unverifiable_month_is_upstream_error_without_partial_rows(
    monkeypatch: pytest.MonkeyPatch, rows: list[Any], total: Any,
) -> None:
    _kasi_http(monkeypatch, _body(rows, total), _body("", 0))

    result = await _service().get_holidays(date(2026, 9, 1), date(2026, 9, 30))

    assert result.source == "kasi_holiday_info"
    assert result.status == "upstream_error"
    assert result.error_message == "공휴일 API 응답을 읽지 못했습니다. KasiParseError"
    assert result.items == []


@pytest.mark.asyncio
async def test_library_errors_are_recorded_like_upstream_failures(monkeypatch: pytest.MonkeyPatch) -> None:
    _kasi_http(monkeypatch, KasiRateLimitError("LIMITED"), _body(MAY_2026_ROWS))
    service = _service()

    result = await service.get_holidays(date(2026, 4, 30), date(2026, 5, 31))

    # 4월 실패, 5월 성공 → 성공한 달의 공휴일은 남기되 상태는 upstream_error.
    assert result.status == "upstream_error"
    assert result.error_message == "공휴일 API 응답을 읽지 못했습니다. KasiRateLimitError"
    assert [item.local_date for item in result.items] == [
        date(2026, 5, 1), date(2026, 5, 5), date(2026, 5, 24), date(2026, 5, 25),
    ]


@pytest.mark.asyncio
async def test_kasi_holiday_client_rate_limit_error_propagates() -> None:
    client = AsyncMock()
    client.holiday_month.side_effect = KasiRateLimitError("LIMITED")
    context_manager = AsyncMock()
    context_manager.__aenter__.return_value = client
    context_manager.__aexit__.return_value = False

    with patch("app.services.holidays.KasiClient", return_value=context_manager):
        with pytest.raises(KasiRateLimitError):
            await KasiHolidayClient(Settings(data_go_kr_service_key="test-key")).fetch_month(2026, 5)
    client.holiday_month.assert_awaited_once_with(sol_year=2026, sol_month=5)


@pytest.mark.asyncio
async def test_month_result_is_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    mock = _kasi_http(monkeypatch, _body(MAY_2026_ROWS))
    service = _service()

    first = await service.get_holidays(date(2026, 5, 1), date(2026, 5, 31))
    second = await service.get_holidays(date(2026, 5, 1), date(2026, 5, 10))

    assert mock.await_count == 1
    assert len(first.items) == 4 and len(second.items) == 2


@pytest.mark.asyncio
async def test_sample_client_without_key() -> None:
    service = HolidayService(Settings(data_go_kr_service_key=None, use_sample_client_when_no_key=True))

    result = await service.get_holidays(date(2026, 2, 1), date(2026, 2, 28))

    assert (result.source, result.status) == ("sample_holiday_info", "sample")
    assert [item.local_date for item in result.items] == [date(2026, 2, 16), date(2026, 2, 17), date(2026, 2, 18)]


def test_format_holiday_sentence_collapses_same_date_names() -> None:
    items = collapse_holidays_by_date(
        [
            HolidayItem(local_date=date(2026, 5, 5), name="어린이날"),
            HolidayItem(local_date=date(2026, 5, 5), name="부처님오신 날"),
        ]
    )

    assert format_holiday_sentence(items) == "5/5 (화) 부처님오신 날 / 어린이날 입니다."
