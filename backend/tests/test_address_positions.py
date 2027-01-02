"""주소로 위치 찾기. 정확히 맞은 것만 지도에 올리고, 키가 없거나 VWorld가 멈춰도 수집은 성공이다."""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select
from vworld import VworldAuthError, VworldNoDataError, VworldRateLimitError, VworldServerError

from app.models import AddressPosition, RawApiResponse, SourceFeature
from app.services.address_positions import CALLS, check_answer, locate_addresses, other_sido, question
from test_public_api import feature

KIDS = "krforest_kid_forests"


def reply(sido="서울특별시", town="관악구", name="신림동", number="458-1", text=None, x="126.95", y="37.45"):
    structure = {"level0": "대한민국", "level1": sido, "level2": town, "level3": "", "level4L": name, "level5": number, "detail": ""}
    return {"response": {"status": "OK", "refined": {"text": text or f"{sido} {town} {name} {number}", "structure": structure},
                         "result": {"crs": "EPSG:4326", "point": {"x": x, "y": y}}}}


class Geocoder:
    """답을 순서대로 준다. 예외면 낸다."""

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []

    def __call__(self, **options):
        assert options["max_retries"] == 0
        return self

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def get_coord(self, address, kind):
        self.asked.append((kind, address))
        answer = self.answers.pop(0) if self.answers else VworldNoDataError("NOT_FOUND")
        if isinstance(answer, Exception):
            raise answer
        return answer


@pytest.mark.parametrize(("address", "reason"), [
    ("서울특별시 관악구 신림동 산68-2", "mountain"),
    ("충북 충주시 수안보면 수회리 산58-1 외 7필지", "mountain"),
    ("경기도 용인시 기흥구 영덕동 1237 외 2", "several"),
    ("경기도 용인시 기흥구 영덕동 1237, 1238", "several"),
    ("강원특별자치도 춘천시 신북읍 산천리", "area"),
    ("경기도 용인시 기흥구 영덕동 1237 일원", "area"),
    ("경상남도 주요 시·군 수목/정원 등록지구 27번지", "placeholder"),
    ("전국 정원교육 실습지 3번지", "placeholder"),
    ("관악구 신림동 12", "unclear"),
    ("경기도 신림동 12", "unclear"),
])
def test_addresses_that_are_not_one_spot_are_never_asked(address, reason):
    assert question(address).reason == reason


@pytest.mark.parametrize(("address", "method", "asked", "number"), [
    ("경상남도 남해군 남면 남면로 1534-110", "road", "경상남도 남해군 남면 남면로 1534-110", "1534-110"),
    ("서울 종로구 새솔로 12번길 3 (가람동)", "road", "서울 종로구 새솔로12번길 3", "3"),
    ("서울특별시 관악구 신림동 458-1번지 관악산", "parcel", "서울특별시 관악구 신림동 458-1번지", "458-1"),
    ("세종특별자치시 전의면 신방리 506", "parcel", "세종특별자치시 전의면 신방리 506", "506"),
])
def test_exact_addresses_are_read(address, method, asked, number):
    found = question(address)
    assert (found.reason, found.method, found.address, found.number) == (None, method, asked, number)


@pytest.mark.parametrize(("values", "result"), [
    ({}, "found"),
    ({"number": "458"}, "mismatch"),
    ({"number": ""}, "mismatch"),
    ({"name": "봉천동"}, "mismatch"),
    ({"town": "동작구"}, "mismatch"),
    ({"sido": "부산광역시"}, "region"),
    ({"x": "0", "y": "0"}, "mismatch"),
])
def test_the_answer_must_repeat_our_address(values, result):
    answer = check_answer(question("서울특별시 관악구 신림동 458-1"), reply(**values)["response"])
    assert answer.result == result
    assert (answer.latitude is not None) is (result == "found")


def test_a_similar_road_is_not_accepted():
    asked = question("경상남도 남해군 남면로 15")
    assert check_answer(asked, reply("경상남도", "남해군", "남면로", "15")["response"]).result == "found"
    assert check_answer(asked, reply("경상남도", "남해군", "남면대로", "15")["response"]).result == "mismatch"


@pytest.mark.parametrize(("ours", "theirs", "town"), [
    ("강원도 춘천시", "강원특별자치도", "춘천시"), ("전라북도 정읍시", "전북특별자치도", "정읍시"),
    ("광주광역시 서구", "전남광주통합특별시", "서구"), ("전남광주통합특별시 신안군", "전라남도", "신안군"),
    ("경상북도 군위군", "대구광역시", "군위군"), ("대구 군위군", "경상북도", "군위군"),
])
def test_old_and_new_region_names_are_the_same_place(ours, theirs, town):
    assert check_answer(question(f"{ours} 가람로 3"), reply(theirs, town, "가람로", "3")["response"]).result == "found"


def test_the_other_region_name_is_asked_once():
    assert other_sido(question("강원도 춘천시 가람로 3")).address == "강원특별자치도 춘천시 가람로 3"
    assert other_sido(question("전남광주통합특별시 서구 가람로 3")).address == "광주광역시 서구 가람로 3"
    assert other_sido(question("경상북도 군위군 가람로 3")).address == "대구광역시 군위군 가람로 3"
    assert other_sido(question("대구광역시 중구 가람로 3")) is None


@pytest.fixture
def app_factory_settings(client, test_settings):
    return test_settings, client.app.state.session_factory


@pytest.fixture
def locate(app_factory_settings):
    """주소를 넣고 찾는다. 저장된 결과는 `(주소, 결과)`로 돌려준다."""
    settings, sessions = app_factory_settings

    async def run(geocoder, *addresses, **options):
        async with sessions() as session:
            known = len((await session.scalars(select(SourceFeature))).all())
            session.add_all(feature(KIDS, str(known + index), f"숲{index}", None, None, address=address) for index, address in enumerate(addresses))
            await session.commit()
            waits = []

            async def sleep(seconds):
                waits.append(seconds)

            summary = await locate_addresses(
                session, settings.model_copy(update={"vworld_api_key": "server-key-value", **options}), KIDS, sleep=sleep, client_factory=geocoder)
            stored = {row.address: row.result for row in await session.scalars(select(AddressPosition))}
            calls = list(await session.scalars(select(RawApiResponse).where(RawApiResponse.source == CALLS).order_by(RawApiResponse.id)))
            return summary, stored, waits, calls

    return lambda *args, **options: asyncio.run(run(*args, **options))


GOOD, MOUNTAIN, OTHER = "서울특별시 관악구 신림동 458-1", "서울특별시 관악구 신림동 산68-2", "서울특별시 관악구 신림동 9"


def test_reasons_are_stored_and_counted(locate):
    geocoder = Geocoder(reply(), VworldNoDataError("NOT_FOUND"))
    summary, stored, waits, calls = locate(geocoder, GOOD, MOUNTAIN, OTHER, None)
    assert summary == {"results": {"위치를 찾음": 1, "산 번지": 1, "찾지 못함": 1, "주소가 없음": 1}}
    assert stored == {GOOD: "found", MOUNTAIN: "mountain", OTHER: "not_found"}
    assert geocoder.asked == [("parcel", GOOD), ("parcel", OTHER)] and waits == [1.0]
    assert [(call.request_params_json, call.parse_status) for call in calls] == [({"calls": 2}, "success")]
    # 주소가 그대로면 다시 묻지 않는다.
    again = Geocoder()
    assert locate(again)[0]["results"]["위치를 찾음"] == 1 and again.asked == []


def test_only_changed_and_failed_addresses_are_asked_again(locate, app_factory_settings):
    locate(Geocoder(reply(), VworldServerError("SYSTEM_ERROR")), GOOD, OTHER)

    async def move():
        async with app_factory_settings[1]() as session:
            row = await session.scalar(select(SourceFeature).where(SourceFeature.address == GOOD))
            row.address = "서울특별시 관악구 신림동 10"
            await session.commit()

    asyncio.run(move())
    geocoder = Geocoder(reply(number="10"), reply(number="9"))
    summary, *_ = locate(geocoder)
    assert [address for _kind, address in geocoder.asked] == ["서울특별시 관악구 신림동 10", OTHER]
    assert summary == {"results": {"위치를 찾음": 2}}


def test_without_a_key_nothing_is_asked(locate):
    geocoder = Geocoder()
    summary, stored, _waits, calls = locate(geocoder, GOOD, MOUNTAIN, vworld_api_key=None)
    assert (geocoder.asked, calls, stored) == ([], [], {MOUNTAIN: "mountain"})
    assert summary == {"results": {"산 번지": 1, "아직 찾지 않음": 1}, "stopped": "VWorld 키가 없어 찾지 않았습니다"}


ADDRESSES = [f"서울특별시 관악구 신림동 {number}" for number in range(1, 8)]


@pytest.mark.parametrize(("answers", "asked"), [
    ([VworldRateLimitError("OVER_REQUEST_LIMIT: server-key-value")], 1),
    ([VworldAuthError("INVALID_KEY: server-key-value")], 1),
    ([reply(number="1"), VworldAuthError("INCORRECT_KEY"), VworldAuthError("INCORRECT_KEY")], 3),
    ([VworldServerError("x"), VworldServerError("x"), VworldServerError("x")], 3),
    ([{"response": {"status": "OK", "refined": {}, "result": {}}}] * 2, 2),
])
def test_it_stops_when_the_whole_provider_fails(locate, answers, asked):
    geocoder = Geocoder(*answers)
    summary, _stored, _waits, calls = locate(geocoder, *ADDRESSES)
    assert len(geocoder.asked) == asked and summary["stopped"]
    assert calls[-1].parse_status == "failed" and "server-key-value" not in f"{summary}{calls[-1].parse_error}"


def test_one_refusal_between_answers_does_not_stop(locate):
    geocoder = Geocoder(reply(number="1"), VworldAuthError("INCORRECT_KEY"), *(reply(number=str(number)) for number in range(3, 8)))
    summary, *_ = locate(geocoder, *ADDRESSES)
    assert summary == {"results": {"위치를 찾음": 6, "오류가 나서 다음에 다시 찾음": 1}}


def test_the_daily_limit_counts_earlier_runs(locate):
    first = Geocoder(*(reply(number=str(number)) for number in range(1, 4)))
    summary, *_ = locate(first, *ADDRESSES, vworld_address_max_calls_per_day=3)
    assert len(first.asked) == 3 and summary["stopped"] == "하루 호출 상한에 닿았습니다"
    second = Geocoder()
    locate(second, vworld_address_max_calls_per_day=3)
    assert second.asked == []
