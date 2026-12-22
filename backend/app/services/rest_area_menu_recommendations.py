"""국내 웹에서 찾은 월간 추천 음식을 방향별 도로공사 메뉴와 대조한다."""

import asyncio
import json

import httpx
from kortravelcommon.ai_search import ChoiceMatch, SearchError, search_choice_matches
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import get_settings
from app.core.time_utils import now_utc, to_seoul
from app.dagster.recovery import ensure_collection_owner_active
from app.db.session import create_engine_and_session_factory
from app.models import RestAreaMenuPick
from app.services.rest_area_menu_store import (
    MenuCandidate, claim, finish, list_candidates, opposite_codes, valid_web_name, web_name_key,
)

# 공사·관광·정책 자료, 지역 보도, 휴게소 전문 사이트, 지도와 방문 후기를 함께 찾는다.
# 공용 검색은 하위 도메인도 허용하며 도구가 참조한 주소를 별도로 검증한다.
_DOMAINS = (
    "ex.co.kr", "exfood.co.kr", "data.go.kr", "korea.kr", "visitkorea.or.kr", "knto.or.kr",
    "roadpick.kr", "koreahighwayfood.com", "rest.mustarddata.com", "car.kbizin.com", "jadeye.net",
    "naver.com", "daum.net", "kakao.com", "tistory.com", "brunch.co.kr", "diningcode.com",
    "siksinhot.com", "polle.com", "clien.net", "bobaedream.co.kr", "yna.co.kr", "newsis.com",
    "hankyung.com", "mk.co.kr", "hani.co.kr", "joongang.co.kr", "donga.com", "chosun.com",
    "kbs.co.kr", "imbc.com", "sbs.co.kr", "kado.net", "kwnews.co.kr", "kyeongin.com", "kyeonggi.com",
    "daejonilbo.com", "joongdo.co.kr", "cctoday.co.kr", "ccdailynews.com", "jbnews.com",
    "jjan.kr", "kjdaily.com", "kwangju.co.kr", "imaeil.com", "yeongnam.com", "knnews.co.kr",
    "kookje.co.kr", "busan.com", "ulsanpress.net",
)


class _OneSearchForest(httpx.AsyncHTTPTransport):
    """Common 1.6.0은 도구를 최대 세 번 허용하므로 전송 직전에 지점별 한도를 적용한다."""

    def __init__(self) -> None:
        super().__init__(trust_env=False, retries=0)
        self._sent = False

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        if self._sent or request.method != "POST" or request.url != "https://api.openai.com/v1/responses":
            raise SearchError("허용하지 않은 검색 요청입니다.")
        self._sent = True
        body = json.loads(request.content)
        if body["service_tier"] != "flex" or [tool["type"] for tool in body["tools"]] != ["web_search"]:
            raise SearchError("검색 요금제 또는 도구가 다릅니다.")
        body["max_tool_calls"] = 1
        headers = request.headers.copy()
        del headers["content-length"]
        limited = httpx.Request(request.method, request.url, headers=headers, json=body, extensions=request.extensions)
        return await super().handle_async_request(limited)


def _prompt(area: MenuCandidate) -> str:
    # Common이 같은 코드로 공식 후보 목록을 덧붙인다. 반대편 목록은 로컬 검증에만 사용한다.
    locations = {
        area.std_rest_code: {
            "휴게소": area.name, "노선": area.route_name,
            "방향": {"up": "상행", "down": "하행"}.get(area.direction or ""),
        }
    }
    return (
        "휴게소명과 괄호 안 목적지, 노선과 방향을 확인하고 국내 사이트에서 한국어로 대표 음식과 맛집을 찾아라. "
        "같은 이름의 다른 노선, 반대편 지점, 주변 식당은 제외하라. "
        "이 지점만 한 번 검색하라. 검색어는 '휴게소명 목적지방향 맛집 대표메뉴'처럼 짧게 쓰고 페이지 열기와 추가 검색은 하지 마라. "
        "도로공사·관광 자료, 지역 기사와 최근 방문 후기를 교차 확인하라. 단순 판매 목록은 추천 근거가 아니다. "
        "코드별로 먼저 웹에서 근거가 충분한 음식을 고른 다음 해당 방향의 도로공사 공식 메뉴와 대조하라. "
        "별칭이나 띄어쓰기가 달라도 같은 음식임이 확실하면 name에 공식 메뉴명을 원문 그대로 쓰고 matched를 true로 하라. "
        "이 지점의 추천 근거는 분명하지만 공식 메뉴와 대응되지 않으면 억지로 연결하지 말고 "
        "name에 웹에서 확인한 음식명만 쓰고 matched를 false로 하라. 반대편 메뉴를 미일치 추천으로 넣지 마라. "
        "코드별로 두 종류를 합쳐 추천 순서대로 최대 3개를 중복 없이 반환하라. 근거가 부족하면 빈 배열로 두어라. "
        "설명, 가격, 순위 숫자, 링크는 쓰지 마라.\n"
        + json.dumps(locations, ensure_ascii=False)
    )


def _search_options(area: MenuCandidate) -> tuple[str, ...]:
    """정렬된 후보에서 Common 한도에 들어가는 원문만 보낸다. 초과분은 검증 목록에 남긴다."""
    options = []
    remaining = 7500
    for name in area.menus:
        if len(options) == 500 or not remaining:
            break
        if 0 < len(name) <= min(remaining, 200) and name.isprintable() and name == name.strip():
            options.append(name)
            remaining -= len(name)
    return tuple(options)


def _validate_matches(
    selections: dict[str, tuple[ChoiceMatch, ...]], area: MenuCandidate, opposite: MenuCandidate | None,
) -> tuple[ChoiceMatch, ...]:
    if selections.keys() != {area.std_rest_code}:
        raise SearchError("요청한 휴게소 코드와 응답이 다릅니다.")
    excluded = {web_name_key(name) for name in area.menus}
    guidance = {web_name_key(name) for name in area.guidance}
    if opposite:
        excluded.update(web_name_key(name) for name in opposite.menus)
        guidance.update(web_name_key(name) for name in opposite.guidance)
    items = selections[area.std_rest_code]
    result = []
    for item in items:
        key = web_name_key(item.name)
        if item.matched:
            if item.name not in area.menus:
                raise SearchError("이 방향의 공식 메뉴가 아닙니다.")
        elif key in guidance or not valid_web_name(item.name):
            continue
        elif key in excluded:
            raise SearchError("공식 메뉴를 미일치 추천으로 사용할 수 없습니다.")
        result.append(item)
    if items and not result:
        raise SearchError("응답에 유효한 추천이 없습니다.")
    return tuple(result)


async def _refresh(sessions: async_sessionmaker[AsyncSession], api_key: str) -> dict[str, int]:
    month = to_seoul(now_utc()).date().replace(day=1)
    async with sessions.begin() as session:
        locations = await list_candidates(session)
    areas = [area for area in locations if area.menus]
    if not areas:
        raise RuntimeError("추천에 사용할 휴게소 메뉴 수집 결과가 없습니다.")

    counts = {"total": len(areas), "updated": 0, "empty": 0, "skipped": 0, "failed": 0, "pending": 0}

    opposite = opposite_codes(locations)
    by_code = {area.std_rest_code: area for area in locations}

    async def process(area: MenuCandidate) -> str:
        ensure_collection_owner_active()
        code = area.std_rest_code
        options = _search_options(area)
        if not options:
            return "skipped"
        claimed_at = now_utc()
        async with sessions.begin() as session:
            if not await claim(session, code, month, claimed_at):
                row = await session.get(RestAreaMenuPick, code)
                return "skipped" if row and row.completed_month and row.completed_month >= month else "pending"

        # Common은 호출 단위로 출처를 검증한다. 대기 중에는 DB 연결을 반환한다.
        ensure_collection_owner_active()
        try:
            selections = await search_choice_matches(
                api_key=api_key, prompt=_prompt(area), groups={code: options}, allowed_domains=_DOMAINS,
                transport=_OneSearchForest(),
            )
            matches = _validate_matches(selections, area, by_code[opposite[code]] if code in opposite else None)
        except SearchError:
            matches = None
        ensure_collection_owner_active()
        async with sessions.begin() as session:
            saved = await finish(session, code, month, claimed_at, matches)
        if not saved or matches is None:
            return "failed"
        return "updated" if matches else "empty"

    consecutive_errors = 0
    for start in range(0, len(areas), 3):
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(process(area)) for area in areas[start:start + 3]]
        stop = False
        for task in tasks:
            result = task.result()
            counts[result] += 1
            if result == "failed":
                consecutive_errors += 1
                stop |= consecutive_errors >= 3
            elif result in ("updated", "empty"):
                consecutive_errors = 0
        if stop:
            counts["pending"] += len(areas) - start - len(tasks)
            break
    return counts


async def _run(api_key: str) -> dict[str, int]:
    engine, sessions = create_engine_and_session_factory(get_settings().database_url, collector=True)
    try:
        return await _refresh(sessions, api_key)
    finally:
        await engine.dispose()


def refresh_menu_recommendations(*, api_key: str) -> dict[str, int]:
    return asyncio.run(_run(api_key))
