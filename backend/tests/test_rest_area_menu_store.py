"""외부 API 없이 휴게소 먹거리의 성공 세대와 월별 갱신 소유권을 검증한다."""

import asyncio
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app.core.time_utils import SEOUL_TZ
from app.db.session import create_engine_and_session_factory
from app.models import Base, RestAreaCode, RestAreaFoodMenu, RestAreaMenuPick, ForestCollectionState
from app.services.rest_area_collection import REST_AREA_FOOD_SOURCE
from app.services.rest_area_menu_store import CLAIM_TTL, MenuCandidate, claim, finish, list_candidates

NOW = datetime(2026, 11, 30, 15, 0, 0, 123456, tzinfo=UTC)
MONTH = date(2026, 12, 1)
NEXT = date(2027, 1, 1)
CODE = "000001"
SOURCE = REST_AREA_FOOD_SOURCE


@pytest.fixture
async def sessions(tmp_path: Path):
    # 동시 선점 시험의 두 세션이 서로 다른 연결로 같은 데이터베이스에 접근한다.
    engine, factory = create_engine_and_session_factory(f"sqlite+aiosqlite:///{tmp_path / 'menus.db'}")
    tables = [model.__table__ for model in (ForestCollectionState, RestAreaCode, RestAreaFoodMenu, RestAreaMenuPick)]
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all, tables=tables)
        yield factory
    finally:
        await engine.dispose()


async def test_only_same_successful_food_generation_and_unique_nonempty_names(sessions):
    old = NOW - timedelta(days=1)
    later = NOW + timedelta(days=1)

    def area(code, name, seen=NOW, kind="rest_area", source=SOURCE, **kwargs):
        return RestAreaCode(source=source, std_rest_code=code, name=name, facility_class=kind,
                            first_seen_at=old, last_seen_at=seen, **kwargs)

    def food(code, seq, name, seen=NOW, source=SOURCE):
        return RestAreaFoodMenu(source=source, std_rest_code=code, seq=seq, food_name=name,
                                first_seen_at=old, last_seen_at=seen)

    async with sessions.begin() as session:
        session.add_all([
            area(CODE, "서울만남", route_name="경부선", direction="down"),
            food(CODE, "1", " 국밥 "), food(CODE, "2", "국밥"), food(CODE, "3", "우동"),
            food(CODE, "4", "단종", old), food(CODE, "5", "다른 세대", later),
            food(CODE, "6", "다른 원천", source="other"),
            area("000002", "함양", kind=None), food("000002", "1", "호두과자"),
            area("000003", "과거", old), food("000003", "1", "국밥"),
            area("000004", "주유소", kind="gas_station"), food("000004", "1", "국밥"),
            area("000005", "빈 메뉴"), food("000005", "1", " \t"),
            area("000006", "다른 원천", source="other"), food("000006", "1", "국밥", source="other"),
            ForestCollectionState(source="other", last_success_at=NOW, updated_at=NOW),
        ])
    async with sessions.begin() as session:
        assert await list_candidates(session) == []
    async with sessions.begin() as session:
        session.add(ForestCollectionState(source=SOURCE, last_success_at=NOW, last_started_at=later,
                                             last_error="후속 수집 실패", updated_at=later))
    async with sessions.begin() as session:
        assert await list_candidates(session) == [
            MenuCandidate(CODE, "서울만남", "경부선", "down", ("국밥", "우동")),
            MenuCandidate("000002", "함양", None, None, ("호두과자",)),
        ]


@pytest.mark.parametrize("invalid", ["매장 안내", "반대편 안내", "매장안내", "반대편안내"])
async def test_zero_price_guidance_is_not_sent_or_saved_as_a_web_only_pick(sessions, monkeypatch, invalid):
    from kortravelcommon.ai_search import ChoiceMatch
    from app.services import rest_area_menu_recommendations as jobs

    async with sessions.begin() as session:
        session.add(ForestCollectionState(source=SOURCE, last_success_at=NOW, updated_at=NOW))
        for code, direction, target in [(CODE, "up", "서울"), ("000002", "down", "부산")]:
            session.add(RestAreaCode(source=SOURCE, std_rest_code=code, name=f"만남({target})휴게소",
                                     direction=direction, route_name="경부선", first_seen_at=NOW, last_seen_at=NOW))
            session.add(RestAreaFoodMenu(source=SOURCE, std_rest_code=code, seq="1",
                                         food_name=" 매장 안내 " if code == CODE else "반대편 안내",
                                         price=0, first_seen_at=NOW, last_seen_at=NOW))
        for seq, name, price in [("2", "우동", 0), ("3", "우동", 6000), ("4", "국밥", None)]:
            session.add(RestAreaFoodMenu(source=SOURCE, std_rest_code=CODE, seq=seq, food_name=name,
                                         price=price, first_seen_at=NOW, last_seen_at=NOW))

    async def search(*, groups, prompt, **kwargs):
        assert groups == {CODE: ("국밥", "우동")}
        assert "매장 안내" not in prompt
        return {CODE: (ChoiceMatch(invalid, False), ChoiceMatch("우동", True), ChoiceMatch("군밤", False))}

    monkeypatch.setattr(jobs, "search_choice_matches", search)
    monkeypatch.setattr(jobs, "now_utc", lambda: NOW)
    counts = await jobs._refresh(sessions, "fixture")
    assert counts["total"] == counts["updated"] == 1
    async with sessions.begin() as session:
        assert await session.get(RestAreaMenuPick, "000002") is None
        assert (await session.get(RestAreaMenuPick, CODE)).menus == [
            {"name": "우동", "matched": True}, {"name": "군밤", "matched": False},
        ]


async def test_concurrent_claim_has_one_winner_and_committed_completion_blocks_whole_month(sessions):
    async def compete(at):
        async with sessions.begin() as session:
            return await claim(session, CODE, MONTH, at)

    times = [NOW, NOW + timedelta(seconds=1)]
    won = await asyncio.gather(*(compete(at) for at in times))
    assert won.count(True) == 1
    owner = times[won.index(True)]
    async with sessions.begin() as session:
        assert await finish(session, CODE, MONTH, owner.astimezone(SEOUL_TZ), ("우동", "국밥"))
    async with sessions.begin() as session:
        assert not await claim(session, CODE, MONTH.replace(day=31), NOW + timedelta(days=30))
    async with sessions.begin() as session:
        pick = (await session.scalars(select(RestAreaMenuPick))).one()
        assert (pick.completed_month, pick.menus, pick.claim_month) == (MONTH, ["우동", "국밥"], None)
        assert await claim(session, "000002", MONTH, NOW)


async def test_expired_claim_cannot_finish_or_release_new_owner(sessions):
    takeover = NOW + CLAIM_TTL
    async with sessions.begin() as session:
        assert await claim(session, CODE, MONTH, NOW)
    async with sessions.begin() as session:
        assert not await claim(session, CODE, MONTH, takeover - timedelta(microseconds=1))
    async with sessions.begin() as session:
        assert await claim(session, CODE, MONTH, takeover)
    for result in (None, ("늦은 응답",)):
        async with sessions.begin() as session:
            assert not await finish(session, CODE, MONTH, NOW, result)
    async with sessions.begin() as session:
        assert not await finish(session, CODE, NEXT, takeover, ("잘못된 달",))
    async with sessions.begin() as session:
        assert await finish(session, CODE, MONTH, takeover, ("국밥",))
    async with sessions.begin() as session:
        assert not await finish(session, CODE, MONTH, takeover, ())
        assert (await session.get(RestAreaMenuPick, CODE)).menus == ["국밥"]


async def test_failure_preserves_result_retry_can_complete_empty_and_never_regress(sessions):
    later = NOW + timedelta(days=31)
    retry = later + timedelta(microseconds=1)
    async with sessions.begin() as session:
        assert await claim(session, CODE, MONTH, NOW)
    async with sessions.begin() as session:
        assert await finish(session, CODE, MONTH, NOW, ("국밥",))
    async with sessions.begin() as session:
        assert await claim(session, CODE, NEXT, later)
    async with sessions.begin() as session:
        assert (await session.get(RestAreaMenuPick, CODE)).menus == ["국밥"]
        assert await finish(session, CODE, NEXT, later, None)
    async with sessions.begin() as session:
        pick = await session.get(RestAreaMenuPick, CODE)
        assert (pick.menus, pick.completed_month, pick.claim_month) == (["국밥"], MONTH, None)
        assert not await claim(session, CODE, NEXT, later)
    async with sessions.begin() as session:
        assert await claim(session, CODE, NEXT, retry)
    async with sessions.begin() as session:
        assert not await finish(session, CODE, NEXT, later, ("늦은 응답",))
    async with sessions.begin() as session:
        assert await finish(session, CODE, NEXT, retry, ())
    for month in (MONTH, NEXT):
        async with sessions.begin() as session:
            assert not await claim(session, CODE, month, retry + CLAIM_TTL)
            pick = await session.get(RestAreaMenuPick, CODE)
            assert (pick.completed_month, pick.menus) == (NEXT, [])


async def test_caller_owns_both_transactions(sessions):
    async with sessions() as session:
        assert await claim(session, CODE, MONTH, NOW)
        await session.rollback()
        assert await session.get(RestAreaMenuPick, CODE) is None
        assert await claim(session, CODE, MONTH, NOW)
        await session.commit()
        assert await finish(session, CODE, MONTH, NOW, ("국밥",))
        await session.rollback()
        assert await finish(session, CODE, MONTH, NOW, None)
        await session.commit()
        assert await claim(session, CODE, MONTH, NOW + timedelta(seconds=1))


@pytest.mark.parametrize("name", [
    "국밥 8,000", "서울 방향 휴게소에서 가장 잘 팔리는 메뉴",
    "수제비 8천원", "튀김우동 7,000원부터", "우동 7천 원대", "국밥 1만원", "우동(７，０００원)",
    "이곳은 수제비가 유명합니다", "현지인이 추천하는 음식입니다.", "우동을 드셔 보세요", "정말 맛있어요",
    "비빔밥이 인기다", "추천 메뉴는 국밥", "https://example.org/food", "여기서는 국밥을 추천드려요",
    "수제비가 유명한 곳", "여기서 우동을 먹어보자", "국밥이 맛있습니다~", "추천: 떡볶이",
])
async def test_store_rejects_unverified_price_and_prose(sessions, name):
    from kortravelcommon.ai_search import ChoiceMatch

    async with sessions.begin() as session:
        assert await claim(session, CODE, MONTH, NOW)
        assert await finish(session, CODE, MONTH, NOW, (
            ChoiceMatch(name, False), ChoiceMatch("참치마요", False), ChoiceMatch("원조 1인 세트", True),
        ))
        assert (await session.get(RestAreaMenuPick, CODE)).menus == [
            {"name": "참치마요", "matched": False}, {"name": "원조 1인 세트", "matched": True},
        ]


@pytest.mark.parametrize("name", [
    "이천쌀밥", "원조 수제비", "한우 1++ 국밥", "튀김우동", "치킨마요", "사이다", "소떡소떡",
    "떡갈비(2인분)", "한우 불고기 덮밥", "육회비빔밥", "오징어·새우 튀김", "BHC 치킨", "아메리카노 1,000ml",
])
def test_web_food_names_preserve_real_words_and_servings(name):
    from app.services.rest_area_menu_store import valid_web_name

    assert valid_web_name(name)


async def test_store_rejects_all_filtered_without_completing_month(sessions):
    from kortravelcommon.ai_search import ChoiceMatch

    later = NOW + timedelta(days=31)
    async with sessions.begin() as session:
        assert await claim(session, CODE, MONTH, NOW)
        assert await finish(session, CODE, MONTH, NOW, ("우동",))
        assert await claim(session, CODE, NEXT, later)
        assert not await finish(session, CODE, NEXT, later, (ChoiceMatch("인기 메뉴는 국밥입니다", False),))
        row = await session.get(RestAreaMenuPick, CODE)
        assert (row.menus, row.completed_month, row.claim_month) == (["우동"], MONTH, None)
        assert await claim(session, CODE, NEXT, later + timedelta(seconds=1))
