"""전국주차장정보 파일과 공용 운영시간의 경계. 외부 호출 없이 실제 파일 파서를 쓴다."""
from datetime import datetime, timedelta
import json

import pytest
from datagokr.services.standard import ParkingLotService

from app.core.time_utils import SEOUL_TZ, serialize_utc
from app.models import PublicParkingLot, RailServiceDay, ForestCollectionState
from app.public_parking_routes import parking_item
from app.services.parking_hours import parking_hours_summary
from app.services.public_parking_collection import SOURCE, parking_row
from test_public_parking import provider

SATURDAY = datetime(2026, 12, 12, 1, tzinfo=SEOUL_TZ)
FRIDAY = SATURDAY.date() - timedelta(days=1)


def summary(*, at=SATURDAY, days="평일", start="20:00", close="02:00", **values):
    lot = provider(operDay=days, weekdayOperOpenHhmm=start, weekdayOperColseHhmm=close, **values)
    row = PublicParkingLot(id=1, **parking_row(lot, at))
    return parking_hours_summary(parking_item(row, at), at, {FRIDAY: "weekday", SATURDAY.date(): "saturday"})


@pytest.mark.parametrize(("close", "saturday", "carry"), [
    ("02:00", "휴무", "02:00"),
    ("05:59", "휴무", "05:59"),
    ("06:00", "00:00~06:00", None),
])
def test_business_day_and_actual_opening_are_separate(close, saturday, carry):
    result = summary(close=close)
    # 평일 자료이므로 금요일 새벽에는 목요일에 시작한 06시 종료분도 보인다.
    prefix = "00:00~06:00 · " if close == "06:00" else ""
    assert result.week[4].text == f"{prefix}20:00~익일 {close}"
    assert result.week[5].text == saturday
    assert result.today.status == "open" and result.today.carry_until == carry
    assert result.today.text == saturday
    at_end = datetime.fromisoformat(f"2026-12-12T{close}:00+09:00")
    assert summary(at=at_end, close=close).today.status == "closed"


@pytest.mark.parametrize("close", [None, "시각 미상", "20:00"])
def test_unconfirmed_friday_close_cannot_prove_saturday_closed(close):
    # 영업일 표의 휴무와 실제 새벽 영업 여부는 독립적이다.
    closed_day = summary(close=close)
    assert closed_day.week[5].text == "휴무"
    assert closed_day.today.status == "unknown" and closed_day.today.carry_until is None
    own = dict(days="평일+토요일", close=close, satOperOperOpenHhmm="09:00", satOperCloseHhmm="18:00")
    assert summary(**own).today.status == "unknown"
    assert summary(at=SATURDAY.replace(hour=9), **own).today.status == "open"


def test_explicit_friday_closure_rules_out_carry_without_closing_saturday():
    own = dict(days="토요일", start=None, close=None, satOperOperOpenHhmm="09:00", satOperCloseHhmm="18:00")
    result = summary(**own)
    assert result.week[4].text == "휴무" and result.today.text == "09:00~18:00"
    assert result.today.status == "closed" and result.today.carry_until is None
    assert summary(at=SATURDAY.replace(hour=9), **own).today.status == "open"
    # 운영 요일과 충돌하는 시각이 있으면 전날 휴무로 단정하지 않는다.
    assert summary(**{**own, "start": "20:00"}).today.status == "unknown"


@pytest.mark.parametrize(("start", "close"), [("20:00", None), (None, "02:00"), ("20:00", "02:00")])
def test_missing_friday_class_does_not_hide_conflicting_weekday_hours(start, close):
    lot = provider(operDay="토요일", weekdayOperOpenHhmm=start, weekdayOperColseHhmm=close,
                   satOperOperOpenHhmm="09:00", satOperCloseHhmm="18:00")
    row = PublicParkingLot(id=1, **parking_row(lot, SATURDAY))
    item = parking_item(row, SATURDAY)
    classes = {SATURDAY.date(): "saturday"}
    result = parking_hours_summary(item, SATURDAY, classes)
    assert result.week[4].text == "정보 없음"
    assert result.today.status == "unknown" and result.today.carry_until is None
    assert result.today.text == "09:00~18:00"
    assert parking_hours_summary(item, SATURDAY.replace(hour=9), classes).today.status == "open"
    assert (item.opening_hours.weekday_open, item.opening_hours.weekday_close) == (start, close)


def test_saturday_own_opening_missing_and_conflicting_hours():
    pair = dict(satOperOperOpenHhmm="09:00", satOperCloseHhmm="17:00")
    result = summary(days="평일+토요일", **pair)
    assert result.week[5].text == "09:00~17:00"
    assert result.today.status == "open" and result.today.carry_until == "02:00"
    noon = SATURDAY.replace(hour=12)
    assert summary(at=noon, days="평일+토요일", **pair).today.status == "open"
    assert summary(at=noon, days="평일", **pair).today.status == "unknown"
    assert summary(at=noon, days="평일+토요일", satOperOperOpenHhmm="09:00").today.status == "unknown"
    assert summary(at=noon, days=None, **pair).today.status == "unknown"


def test_parking_file_to_detail_with_verified_calendar(client, monkeypatch):
    raw = {
        **dict.fromkeys((
            "PRKPLCE_SE PRKPLCE_TYPE PRKCMPRT FEEDING_SE ENFORCE_SE PARKINGCHRGE_INFO BASIC_TIME "
            "BASIC_CHARGE ADD_UNIT_TIME ADD_UNIT_CHARGE DAY_CMMTKT_ADJ_TIME DAY_CMMTKT MONTH_CMMTKT "
            "METPAY SPCMNT INSTITUTION_NM PHONE_NUMBER LATITUDE LONGITUDE PWDBS_PPK_ZONE_YN INSTT_CODE INSTT_NM"
        ).split()),
        "PRKPLCE_NO": "P-1", "PRKPLCE_NM": "중앙 주차장", "RDNMADR": "중앙로", "LNMADR": None,
        "REFERENCE_DATE": "2026-12-01", "OPER_DAY": "평일+토요일+공휴일",
        "WEEKDAY_OPER_OPEN_HHMM": "20:00", "WEEKDAY_OPER_COLSE_HHMM": "02:00",
        "SAT_OPER_OPER_OPEN_HHMM": "13:00", "SAT_OPER_CLOSE_HHMM": "17:00",
        "HOLIDAY_OPER_OPEN_HHMM": "09:00", "HOLIDAY_CLOSE_OPEN_HHMM": "12:00",
    }

    class LocalFile:
        async def get(self, url, *, params):
            if "ext" in params:
                return json.dumps({"totalCount": 1, "tableVO": {
                    "publicDataPk": "15012896", "svcTableNm": "tn_pubr_prkplce_info_svc",
                    "colNmList": list(raw),
                }}).encode()
            return json.dumps([raw]).encode()

    now = serialize_utc(SATURDAY)
    monkeypatch.setattr("app.public_parking_routes.now_utc", lambda: now)

    async def seed():
        async with client.app.state.session_factory() as session:
            transport = LocalFile()
            service = ParkingLotService(transport=transport, public_transport=transport)
            pages = [page async for page in service.iter_file_pages()]
            lot = PublicParkingLot(**parking_row(pages[0].items[0], now))
            assert lot.raw_json == raw
            session.add_all([lot, ForestCollectionState(source=SOURCE, last_success_at=now, updated_at=now)])
            for offset, code in ((-1, "8"), (0, "9"), (1, "9")):
                session.add(RailServiceDay(service_date=SATURDAY.date() + timedelta(days=offset),
                                           day_code=code, verified_at=now))
            await session.flush()
            lot_id = lot.id
            await session.commit()
            return lot_id

    path = "/v1/forest/parking-lots"
    detail = f"{path}/{client.portal.call(seed)}"
    original = client.get(path).raise_for_status().json()["items"][0]
    item = client.get(detail).raise_for_status().json()
    hours = item.pop("hours_summary")
    assert item == original and "raw" not in item
    assert item["opening_hours"]["weekday_close"] == "02:00"
    assert hours["today"] == {"date": "2026-12-12", "text": "09:00~12:00", "status": "open", "carry_until": "02:00"}
    assert hours["week"][5]["text"] == "13:00~17:00"
    assert hours["week"][6]["text"] == "정보 없음"
    now += timedelta(hours=9)
    assert client.get(detail).json()["hours_summary"]["today"]["status"] == "open"
    now += timedelta(days=1)  # 일요일의 코드 9는 공휴일을 입증하지 않는다.
    assert client.get(detail).json()["hours_summary"]["today"]["status"] == "unknown"

    async def expire_calendar():
        async with client.app.state.session_factory() as session:
            for day in (SATURDAY.date(), FRIDAY):
                stored = await session.get(RailServiceDay, day)
                stored.verified_at = serialize_utc(SATURDAY) - timedelta(days=3)
            await session.commit()

    client.portal.call(expire_calendar)
    now = serialize_utc(SATURDAY)
    assert client.get(detail).json()["hours_summary"]["today"]["status"] == "unknown"
