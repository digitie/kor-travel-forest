"""한 달에 휴게소당 한 번, Common의 실제 응답 파서부터 추천 저장까지 확인한다."""

import json
import unicodedata
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from kortravelcommon.ai_search import ChoiceMatch
from sqlalchemy import select

from app.db.session import create_engine_and_session_factory
from app.models import Base, RestAreaMenuPick
from app.services import rest_area_menu_recommendations as jobs
from app.services.rest_area_menu_store import MenuCandidate

KEY = "fixture-only-openai-key"
NOW = datetime(2026, 12, 31, 15, 5, tzinfo=UTC)
AREAS = [
    MenuCandidate("000001", "함양(대전)휴게소", "통영대전선", "up", ("국밥", "비빔밥")),
    MenuCandidate("000002", "함양(통영)휴게소", "통영대전선", "down", ("우동",)),
]


@pytest.fixture
async def sessions(tmp_path, monkeypatch):
    async def reject_network(*args, **kwargs):
        pytest.fail("실제 검색 요청 금지")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", reject_network)
    engine, factory = create_engine_and_session_factory(f"sqlite+aiosqlite:///{tmp_path / 'picks.db'}")
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all, tables=[RestAreaMenuPick.__table__])

    async def areas(session):
        return AREAS

    monkeypatch.setattr(jobs, "list_candidates", areas)
    monkeypatch.setattr(jobs, "now_utc", lambda: NOW)
    try:
        yield factory
    finally:
        await engine.dispose()


@pytest.mark.parametrize("paired", [True, False])
async def test_monthly_search_to_json_without_network(sessions, monkeypatch, paired):
    official = '명품 먹거리 "대야식당" 소고기무국'
    areas = [replace(AREAS[0], menus=(official, "비빔밥")), AREAS[1]]
    if not paired:
        areas = [replace(a, route_name=None) for a in areas]
    picks = [
        {"name": "비빔밥", "matched": True},
        {"name": "수제 호두과자", "matched": False},
        {"name": official, "matched": True},
    ]

    async def candidates(session):
        return areas

    monkeypatch.setattr(jobs, "list_candidates", candidates)
    calls = []

    async def respond(self, request):
        body = json.loads(request.content)
        calls.append(body)
        assert request.url.host == "api.openai.com"
        assert "ex.co.kr" in body["tools"][0]["filters"]["allowed_domains"]
        assert body["service_tier"] == "flex"
        assert body["model"] == "gpt-6-luna" and body["reasoning"]["effort"] == "medium"
        assert request.url.path == "/v1/responses"
        assert body["max_tool_calls"] == 1
        assert int(request.headers["content-length"]) == len(request.content)
        assert body["tool_choice"] == "required" and body["store"] is False
        fields = body["text"]["format"]["schema"]["properties"]
        selected = {code: picks if code == "000001" else [] for code in fields}
        return httpx.Response(200, json={"status": "completed", "output": [
            {"type": "web_search_call", "status": "completed", "action": {
                "type": "search", "sources": [{"type": "url", "url": "https://www.ex.co.kr/menu"}],
            }},
            {"type": "message", "status": "completed", "role": "assistant", "content": [
                {"type": "output_text", "text": json.dumps(selected)},
            ]},
        ]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    counts = await jobs._refresh(sessions, KEY)
    assert counts == dict(total=2, updated=1, empty=1, skipped=0, failed=0, pending=0)
    assert (await jobs._refresh(sessions, KEY))["skipped"] == 2
    assert len(calls) == 2
    calls.sort(key=lambda body: "통영)휴게소" in body["input"])
    for index, area in enumerate(areas):
        body = calls[index]
        fields = body["text"]["format"]["schema"]["properties"]
        field = fields[area.std_rest_code]
        assert field["maxItems"] == 3
        assert set(field["items"]["required"]) == {"name", "matched"}
        assert set(fields) == {area.std_rest_code}
        assert areas[1 - index].name not in body["input"]
        prompt = jobs._prompt(area)
        assert body["input"].startswith(prompt)
        assert "도로공사 공식 메뉴" in prompt and "matched를 false" in prompt
        assert "한 번 검색" in prompt
        assert json.loads(prompt.splitlines()[-1])[area.std_rest_code] == {
            "휴게소": area.name, "노선": area.route_name, "방향": ("상행", "하행")[index],
        }
        assert json.loads(body["input"].splitlines()[-1]) == {area.std_rest_code: list(area.menus)}
    async with sessions.begin() as session:
        rows = (await session.scalars(select(RestAreaMenuPick).order_by(RestAreaMenuPick.std_rest_code))).all()
        assert [r.menus for r in rows] == [picks, []]
        assert all(r.completed_month == date(2027, 1, 1) for r in rows)

    monkeypatch.setattr(jobs, "now_utc", lambda: NOW + timedelta(days=31))
    assert (await jobs._refresh(sessions, KEY))["updated"] == 1
    assert len(calls) == 4


@pytest.mark.parametrize("invalid", [
    {"000001": (ChoiceMatch("우동", True),)},
    {"000001": (ChoiceMatch("우동", False),)},
    {"000001": (ChoiceMatch("없는 메뉴", True),)},
    {"000001": (), "000003": ()},
])
async def test_invalid_direction_or_group_fails_only_its_own_claim(sessions, monkeypatch, invalid):
    calls = []

    async def wrong(**kwargs):
        calls.append(kwargs["groups"])
        return invalid if "000001" in kwargs["groups"] else {"000002": (ChoiceMatch("우동", True),)}

    monkeypatch.setattr(jobs, "search_choice_matches", wrong)
    counts = await jobs._refresh(sessions, KEY)
    assert counts["failed"] == counts["updated"] == 1
    assert sorted(calls, key=lambda group: next(iter(group))) == [{a.std_rest_code: a.menus} for a in AREAS]
    async with sessions.begin() as session:
        bad = await session.get(RestAreaMenuPick, "000001")
        good = await session.get(RestAreaMenuPick, "000002")
        assert bad.completed_month is bad.claim_month is None
        assert good.completed_month == date(2027, 1, 1) and good.claim_month is None
        assert good.menus == [{"name": "우동", "matched": True}]


async def test_single_search_rejects_a_menu_from_the_completed_direction(sessions, monkeypatch):
    month = date(2027, 1, 1)
    earlier = NOW - timedelta(minutes=1)
    async with sessions.begin() as session:
        assert await jobs.claim(session, "000002", month, earlier)
        assert await jobs.finish(session, "000002", month, earlier, ("우동",))

    async def wrong(*, groups, **kwargs):
        assert groups == {"000001": AREAS[0].menus}
        return {"000001": (ChoiceMatch(unicodedata.normalize("NFD", "우동"), False),)}

    monkeypatch.setattr(jobs, "search_choice_matches", wrong)
    counts = await jobs._refresh(sessions, KEY)
    assert counts["failed"] == counts["skipped"] == 1


async def test_unmatched_only_is_a_completed_result_and_survives_next_month_failure(sessions, monkeypatch):
    async def lookup(**kwargs):
        return {code: (ChoiceMatch("군밤", False),) if code == "000001" else () for code in kwargs["groups"]}

    monkeypatch.setattr(jobs, "search_choice_matches", lookup)
    assert await jobs._refresh(sessions, KEY) == dict(total=2, updated=1, empty=1, skipped=0, failed=0, pending=0)
    assert (await jobs._refresh(sessions, KEY))["skipped"] == 2

    async def failed(**kwargs):
        raise jobs.SearchError("검색 실패")

    monkeypatch.setattr(jobs, "search_choice_matches", failed)
    monkeypatch.setattr(jobs, "now_utc", lambda: NOW + timedelta(days=31))
    assert (await jobs._refresh(sessions, KEY))["failed"] == 2
    async with sessions.begin() as session:
        row = await session.get(RestAreaMenuPick, "000001")
        assert row.menus == [{"name": "군밤", "matched": False}]
        assert row.completed_month == date(2027, 1, 1) and row.claim_month is None


async def test_repeated_provider_outage_stops_billing_and_can_resume(sessions, monkeypatch):
    async def many(session):
        return [MenuCandidate(str(i), "휴게소", None, None, ("국밥",)) for i in range(5)]

    calls = []

    async def fail(**kwargs):
        calls.append(kwargs)
        raise jobs.SearchError("실패")

    monkeypatch.setattr(jobs, "list_candidates", many)
    monkeypatch.setattr(jobs, "search_choice_matches", fail)
    counts = await jobs._refresh(sessions, KEY)
    assert counts["failed"] == len(calls) == 3 and counts["pending"] == 2

    async def recover(**kwargs):
        return {code: (ChoiceMatch("국밥", True),) for code in kwargs["groups"]}

    monkeypatch.setattr(jobs, "search_choice_matches", recover)
    monkeypatch.setattr(jobs, "now_utc", lambda: NOW + timedelta(minutes=1))
    assert (await jobs._refresh(sessions, KEY))["updated"] == 5


async def test_search_has_no_open_transactions_and_bounded_concurrency(sessions, monkeypatch):
    import asyncio

    async def many(session):
        return [MenuCandidate(str(i), "휴게소", None, None, ("비빔밥",)) for i in range(6)]

    barrier = asyncio.Barrier(3)
    active = peak = 0

    async def lookup(**kwargs):
        nonlocal active, peak
        active += 1
        peak = max(active, peak)
        await asyncio.wait_for(barrier.wait(), timeout=5)
        assert sessions.kw["bind"].sync_engine.pool.checkedout() == 0
        await asyncio.wait_for(barrier.wait(), timeout=5)
        active -= 1
        return {code: (ChoiceMatch("비빔밥", True),) for code in kwargs["groups"]}

    monkeypatch.setattr(jobs, "list_candidates", many)
    monkeypatch.setattr(jobs, "search_choice_matches", lookup)
    assert (await jobs._refresh(sessions, KEY))["updated"] == 6
    assert peak == 3


async def test_claim_without_completion_is_pending_and_not_billed(sessions, monkeypatch):
    async with sessions.begin() as session:
        assert await jobs.claim(session, AREAS[0].std_rest_code, date(2027, 1, 1), NOW - timedelta(minutes=1))

    async def only_second(**kwargs):
        assert kwargs["groups"] == {"000002": AREAS[1].menus}
        return {"000002": ()}

    monkeypatch.setattr(jobs, "search_choice_matches", only_second)
    counts = await jobs._refresh(sessions, KEY)
    assert counts["pending"] == counts["empty"] == 1
    assert counts["failed"] == counts["skipped"] == 0


async def test_late_success_in_second_batch_does_not_reset_circuit_breaker(sessions, monkeypatch):
    async def many(session):
        return [MenuCandidate(str(i), "휴게소", None, None, (str(i),)) for i in range(9)]

    async def lookup(**kwargs):
        (code,) = kwargs["groups"]
        if code in {"1", "2", "3"}:
            raise jobs.SearchError("실패")
        return {code: (ChoiceMatch(code, True),)}

    monkeypatch.setattr(jobs, "list_candidates", many)
    monkeypatch.setattr(jobs, "search_choice_matches", lookup)
    counts = await jobs._refresh(sessions, KEY)
    assert counts["pending"] == counts["failed"] == counts["updated"] == 3


@pytest.mark.parametrize("changes", [
    {"name": "함양(대전)휴게소"}, {"name": "함양휴게소"}, {"name": "함양( )휴게소"},
    *[{"name": f"함양({d})휴게소"} for d in ("양 방향", "미상 방향", "상하행선", "상", "하", "대 전 방 향")],
    {"name": "함양(대전 방향)휴게소"}, {"name": "함양(양방향)휴게소"}, {"name": "함양(하행)휴게소"},
    {"name": "함양(통영)(다른목적지)휴게소"}, {"name": "산청(통영)휴게소"},
    {"direction": None}, {"direction": "up"}, {"route_name": "다른노선"}, {"route_name": " "},
    {"std_rest_code": "00002"}, {"std_rest_code": "000001"},
])
def test_uncertain_pairs_are_searched_separately(changes):
    first, second = AREAS[0], replace(AREAS[1], **changes)
    assert jobs.opposite_codes([first, second]) == {}


def test_opposite_side_survives_oversized_lists():
    first, second = AREAS
    third = replace(second, std_rest_code="000003")
    assert not jobs.opposite_codes([first, second, third])
    other = replace(third, route_name="별도노선")
    menus = tuple(f"메뉴{i:013d}" for i in range(501))
    extra = replace(second, menus=menus)
    assert jobs.opposite_codes([first, other, extra]) == {"000001": "000002", "000002": "000001"}
    assert jobs._search_options(extra) == menus[:500]
    for area, opposite in [(extra, first), (first, extra)]:
        with pytest.raises(jobs.SearchError):
            jobs._validate_matches({area.std_rest_code: (ChoiceMatch(menus[-1], False),)}, area, opposite)
    long = replace(first, menus=("면" * 201, *menus[:499], "밥" * 16, "김밥"))
    assert jobs._search_options(long) == (*menus[:499], "김밥")


async def test_completed_direction_leaves_only_the_other_single_search(sessions, monkeypatch):
    month = date(2027, 1, 1)
    earlier = NOW - timedelta(minutes=1)
    async with sessions.begin() as session:
        assert await jobs.claim(session, "000002", month, earlier)
        assert await jobs.finish(session, "000002", month, earlier, ("우동",))

    async def remaining(**kwargs):
        assert kwargs["groups"] == {"000001": AREAS[0].menus}
        assert kwargs["prompt"] == jobs._prompt(AREAS[0])
        return {code: (ChoiceMatch("국밥", True),) for code in kwargs["groups"]}

    monkeypatch.setattr(jobs, "search_choice_matches", remaining)
    assert await jobs._refresh(sessions, KEY) == dict(total=2, updated=1, empty=0, skipped=1, failed=0, pending=0)


@pytest.mark.parametrize("failures", [{0, 1, 2}, {0, 1}])
async def test_three_individual_failures_stop_billing_even_with_opposite_sides(sessions, monkeypatch, failures):
    import asyncio

    async def pairs(session):
        return [replace(a, route_name=f"노선{i}", std_rest_code=f"{2 * i + j:06d}")
                for i in range(4) for j, a in enumerate(AREAS)]

    calls = []
    barrier = asyncio.Barrier(3)

    async def search(*, groups, **kwargs):
        assert len(groups) == 1
        pair = int(next(iter(groups)))
        calls.append(pair)
        if pair < 3:
            await asyncio.wait_for(barrier.wait(), timeout=5)
            assert sessions.kw["bind"].sync_engine.pool.checkedout() == 0
            await asyncio.wait_for(barrier.wait(), timeout=5)
        if pair in failures:
            raise jobs.SearchError("검색 실패")
        return {code: (ChoiceMatch(menus[0], True),) for code, menus in groups.items()}

    monkeypatch.setattr(jobs, "list_candidates", pairs)
    monkeypatch.setattr(jobs, "search_choice_matches", search)
    counts = await jobs._refresh(sessions, KEY)
    if len(failures) == 3:
        assert sorted(calls) == [0, 1, 2]
        assert counts == dict(total=8, updated=0, empty=0, skipped=0, failed=3, pending=5)
    else:
        assert sorted(calls) == list(range(8))
        assert counts == dict(total=8, updated=6, empty=0, skipped=0, failed=2, pending=0)


async def test_each_failure_keeps_last_month_without_retries(sessions, monkeypatch):
    month = date(2026, 12, 1)
    earlier = NOW - timedelta(days=1)
    async with sessions.begin() as session:
        for area in AREAS:
            assert await jobs.claim(session, area.std_rest_code, month, earlier)
            assert await jobs.finish(session, area.std_rest_code, month, earlier, area.menus)

    calls = []

    async def outage(self, request):
        calls.append(request)
        return httpx.Response(429)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", outage)
    assert await jobs._refresh(sessions, KEY) == dict(total=2, updated=0, empty=0, skipped=0, failed=2, pending=0)
    assert len(calls) == 2
    async with sessions.begin() as session:
        for area in AREAS:
            row = await session.get(RestAreaMenuPick, area.std_rest_code)
            assert row.completed_month == month and row.claim_month is None
            assert row.menus == list(area.menus)


async def test_sources_cannot_be_shared_between_directions(sessions, monkeypatch):
    calls = []

    async def respond(self, request):
        body = json.loads(request.content)
        (code,) = body["text"]["format"]["schema"]["properties"]
        calls.append(code)
        assert body["max_tool_calls"] == 1
        sources = [{"type": "url", "url": "https://www.ex.co.kr/menu"}] if code == "000001" else []
        data = {code: [{"name": "군밤", "matched": False}]}
        return httpx.Response(200, json={"status": "completed", "output": [
            {"type": "web_search_call", "status": "completed", "action": {"type": "search", "sources": sources}},
            {"type": "message", "status": "completed", "role": "assistant", "content": [
                {"type": "output_text", "text": json.dumps(data)},
            ]},
        ]})

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", respond)
    assert await jobs._refresh(sessions, KEY) == dict(total=2, updated=1, empty=0, skipped=0, failed=1, pending=0)
    assert sorted(calls) == ["000001", "000002"]
    async with sessions.begin() as session:
        good = await session.get(RestAreaMenuPick, "000001")
        bad = await session.get(RestAreaMenuPick, "000002")
        assert good.menus == [{"name": "군밤", "matched": False}]
        assert bad.claim_month is bad.completed_month is None and bad.menus == []


async def test_oversized_candidates_one_call_no_empty_branch_charge(sessions, monkeypatch):
    names = tuple(f"우동{i}" for i in range(501))

    async def candidates(session):
        return [replace(AREAS[0], menus=names), replace(AREAS[1], menus=("면" * 201,))]

    calls = []

    async def search(*, groups, **kwargs):
        calls.append(groups)
        return {"000001": (ChoiceMatch("우동0", True), ChoiceMatch("수제비 8천원", False),
                            ChoiceMatch("참치마요", False))}

    monkeypatch.setattr(jobs, "list_candidates", candidates)
    monkeypatch.setattr(jobs, "search_choice_matches", search)
    assert (await jobs._refresh(sessions, KEY))["updated"] == 1
    assert (await jobs._refresh(sessions, KEY))["skipped"] == 2
    assert calls == [{"000001": names[:500]}]
    async with sessions.begin() as session:
        assert await session.get(RestAreaMenuPick, "000002") is None
        assert (await session.get(RestAreaMenuPick, "000001")).menus == [
            {"name": "우동0", "matched": True}, {"name": "참치마요", "matched": False},
        ]


@pytest.mark.parametrize("name", ["한우 국밥", "한 우  국밥", unicodedata.normalize("NFD", "한우 국밥")])
def test_whitespace_cannot_disguise_opposite_menu(name):
    other = replace(AREAS[1], menus=("한우국밥",))
    with pytest.raises(jobs.SearchError):
        jobs._validate_matches({"000001": (ChoiceMatch(name, False),)}, AREAS[0], other)


def test_compact_collisions_never_choose_an_official_spelling():
    area = replace(AREAS[0], menus=("한우 국밥", "한 우국밥"))
    for matched in (True, False):
        with pytest.raises(jobs.SearchError):
            jobs._validate_matches({"000001": (ChoiceMatch("한우국밥", matched),)}, area, None)
    for original in area.menus:
        exact = (ChoiceMatch(original, True),)
        assert jobs._validate_matches({"000001": exact}, area, None) == exact


async def test_all_filtered_stops_billing_and_only_explicit_empty_clears(sessions, monkeypatch):
    areas = [replace(AREAS[0], std_rest_code=f"{i:06d}") for i in range(1, 7)]
    previous = date(2026, 12, 1)
    earlier = NOW - timedelta(days=1)
    async with sessions.begin() as session:
        for area in areas:
            code = area.std_rest_code
            assert await jobs.claim(session, code, previous, earlier)
            assert await jobs.finish(session, code, previous, earlier, ("국밥",))

    async def candidates(session):
        return areas

    calls = []
    response = (ChoiceMatch("여기서는 국밥을 추천합니다", False),)

    async def search(*, groups, **kwargs):
        (code,) = groups
        calls.append(code)
        return {code: response}

    monkeypatch.setattr(jobs, "list_candidates", candidates)
    monkeypatch.setattr(jobs, "search_choice_matches", search)
    assert await jobs._refresh(sessions, KEY) == dict(total=6, updated=0, empty=0, failed=3, pending=3, skipped=0)
    assert sorted(calls) == ["000001", "000002", "000003"]
    async with sessions.begin() as session:
        for area in areas:
            row = await session.get(RestAreaMenuPick, area.std_rest_code)
            assert (row.menus, row.completed_month, row.claim_month) == (["국밥"], previous, None)

    response = ()
    monkeypatch.setattr(jobs, "now_utc", lambda: NOW + timedelta(minutes=1))
    assert (await jobs._refresh(sessions, KEY))["empty"] == 6
    async with sessions.begin() as session:
        for area in areas:
            row = await session.get(RestAreaMenuPick, area.std_rest_code)
            assert (row.menus, row.completed_month, row.claim_month) == ([], date(2027, 1, 1), None)
