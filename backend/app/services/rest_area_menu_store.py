"""휴게소 추천 후보 조회와 월별 갱신. 호출자가 각 호출 후 커밋하고 외부 요청은 트랜잭션 밖에서 한다."""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from itertools import groupby

from kortravelcommon.ai_search import ChoiceMatch
from sqlalchemy import or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import serialize_utc
from app.models import RestAreaCode, RestAreaFoodMenu, RestAreaMenuPick, ForestCollectionState
from app.services.rest_area_collection import REST_AREA_FOOD_SOURCE

CLAIM_TTL = timedelta(minutes=15)


@dataclass(frozen=True)
class MenuCandidate:
    std_rest_code: str
    name: str
    route_name: str | None
    direction: str | None
    menus: tuple[str, ...]
    guidance: frozenset[str] = frozenset()


def _destination(name: str) -> str | None:
    match = re.fullmatch(r"[^()]+\(([^()]+)\)\s*(?:휴게소)?", name.strip())
    if not match:
        return None
    target = "".join(match[1].split()).removesuffix("방향")
    if target in {"상", "하", "양", "상하", "상하행", "상하행선", "상행", "하행", "상행선", "하행선", "공통", "미상"}:
        return None
    return target if target.isalnum() else None


def opposite_codes(areas: Iterable[MenuCandidate]) -> dict[str, str]:
    """메뉴 수나 이번 달 선점과 관계없이 노선과 목적지가 명확한 반대편만 식별한다."""
    by_name: dict[tuple[str, str], list[MenuCandidate]] = {}
    for area in areas:
        route = (area.route_name or "").strip()
        base = re.sub(r"\s*\([^()]*\)\s*", "", area.name.strip())
        by_name.setdefault((route, base), []).append(area)

    result = {}
    for (route, base), pair in by_name.items():
        if route in {"", "-", "미상", "미확인"} or base in {"", "휴게소"} or len(pair) != 2:
            continue
        if {a.direction for a in pair} != {"up", "down"}:
            continue
        codes = {a.std_rest_code for a in pair}
        if len(codes) != 2 or not all(re.fullmatch(r"[0-9]{6}", code) for code in codes):
            continue
        targets = {_destination(a.name) for a in pair}
        if None not in targets and len(targets) == 2:
            first, second = pair
            result[first.std_rest_code] = second.std_rest_code
            result[second.std_rest_code] = first.std_rest_code
    return result


# '원조', '이천쌀', '2인분', '참치마요', '사이다' 같은 이름은 허용한다.
_WEB_NON_NAME = re.compile(
    r"₩|￦|[<>@*]|https?:|//|[a-z0-9-]+\.[a-z]{2,}\b"
    r"|\d[\d,.\s]*(?:[십백천만]\s*)*원(?!조)|(?:[일이삼사오육칠팔구]?[십백천만])\s*원(?!조)"
    r"|\d{1,3}(?:,\d{3})+(?=\s*(?:$|[)\]~]|부터|이상|이하))"
    r"|잘\s*팔리는\s*(?:메뉴|음식)"
    r"|\bKRW\s*\d|\d\s*KRW|[!?。！？]|\.(?:\s|$)"
    r"|(?:니다|세요|해요|예요|이에요|어요|아요|돼요|네요|죠|군요|드려요|보자|"
    r"추천한다|맛있다|인기다|유명하다|꼽힌다|좋다|있다|없다)(?:[\s~…,]|$)"
    r"|(?:추천|대표|인기)\s*(?:메뉴|음식)(?:는|은|입니다|[:：])"
    r"|(?:추천|강추|가격)\s*:|(?:추천|강추|맛있음|인기|유명|유명한 곳|추천함)$",
    re.IGNORECASE,
)


def web_name_key(name: str) -> str:
    """미일치 추천을 제외할 때만 쓴다. 공백을 뺀 키로 공식 이름을 선택하지 않는다."""
    return unicodedata.normalize("NFC", "".join(name.split()))


def valid_web_name(name: str) -> bool:
    """공식 메뉴에 없는 자유 입력에만 적용한다. 가격을 지워 다른 메뉴명으로 만들지 않는다."""
    return (
        0 < len(name) <= 200 and name.isprintable() and name == name.strip()
        and any(c.isalpha() for c in name)
        and not _WEB_NON_NAME.search(unicodedata.normalize("NFKC", name))
    )


def recommendation_names(rows: Iterable[tuple[str, int | None]]) -> tuple[dict[str, str], frozenset[str]]:
    """0원 매장 안내는 추천에서만 제외한다. 가격 미상이나 같은 이름의 판매 행은 유지한다."""
    available: dict[str, str] = {}
    guidance = set()
    for raw, price in rows:
        name = raw.strip()
        if not name:
            continue
        key = unicodedata.normalize("NFC", name)
        if price == 0:
            guidance.add(key)
        else:
            available[key] = name
    return available, frozenset(guidance.difference(available))


async def list_candidates(session: AsyncSession) -> list[MenuCandidate]:
    """0615 코드와 0502 메뉴가 함께 저장된 마지막 성공 세대를 한 문장에서 읽는다."""
    code, menu, state = RestAreaCode, RestAreaFoodMenu, ForestCollectionState
    rows = await session.execute(
        select(code.std_rest_code, code.name, code.route_name, code.direction, menu.food_name, menu.price)
        .select_from(code)
        .join(state, state.source == code.source)
        .join(menu, (menu.source == code.source) & (menu.std_rest_code == code.std_rest_code))
        .where(
            code.source == REST_AREA_FOOD_SOURCE,
            code.last_seen_at == state.last_success_at,
            menu.last_seen_at == state.last_success_at,
            # 0502에만 있어 수집기가 보완한 휴게소는 분류가 없다. 앱 노출 여부는 판매 여부가 아니다.
            or_(code.facility_class.is_(None), code.facility_class == "rest_area"),
        )
        .order_by(code.std_rest_code)
    )
    candidates = []
    for (std_rest_code, name, route_name, direction), group in groupby(rows, key=lambda row: row[:4]):
        menus, guidance = recommendation_names((row.food_name, row.price) for row in group)
        # 안내만 있는 반대편도 미일치 추천 검증에는 필요하다.
        if menus or guidance:
            candidates.append(MenuCandidate(
                std_rest_code, name, route_name, direction, tuple(sorted(menus.values())), guidance,
            ))
    return candidates


async def claim(session: AsyncSession, code: str, month: date, now: datetime) -> bool:
    """코드별로 한 작업만 선점한다. 재시도는 새 시각을 쓰고 완료한 달보다 과거로 되돌리지 않는다."""
    pick = RestAreaMenuPick
    month = month.replace(day=1)
    now = serialize_utc(now)
    insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(pick).values(std_rest_code=code, menus=[], claim_month=month, claimed_at=now)
    statement = statement.on_conflict_do_update(
        index_elements=[pick.std_rest_code],
        set_={"claim_month": month, "claimed_at": now},
        where=(
            or_(pick.completed_month.is_(None), pick.completed_month < month)
            & (pick.claimed_at < now)
            & or_(pick.claim_month.is_(None), (pick.claim_month <= month) & (pick.claimed_at <= now - CLAIM_TTL))
        ),
    )
    return await session.scalar(statement.returning(pick).execution_options(populate_existing=True)) is not None


async def finish(
    session: AsyncSession, code: str, month: date, claimed_at: datetime,
    menus: tuple[ChoiceMatch | str, ...] | None,
) -> bool:
    """현재 선점자만 해제한다. 명시적 빈 응답만 추천을 비운다. 전부 탈락하면 저장 실패를 알린다."""
    pick = RestAreaMenuPick
    month = month.replace(day=1)
    # 만료는 재선점 허용 시점이다. 다른 작업이 재선점했다면 이전 작업은 성공·실패 모두 반영하지 않는다.
    statement = update(pick).where(
        pick.std_rest_code == code, pick.claim_month == month, pick.claimed_at == serialize_utc(claimed_at),
    ).values(claim_month=None)
    accepted = True
    if menus is not None:
        picks = [
            item if isinstance(item, str) else {"name": item.name, "matched": item.matched}
            for item in menus
            if isinstance(item, str) or item.matched or valid_web_name(item.name)
        ]
        accepted = not menus or bool(picks)
        if accepted:
            statement = statement.values(menus=picks, completed_month=month)
    released = await session.scalar(statement.returning(pick).execution_options(populate_existing=True))
    return released is not None and accepted
