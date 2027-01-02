"""좌표가 없는 정원, 유아숲체험원, 명품숲의 위치를 주소로 찾는다. 주소 좌표는 VWorld에서 받는다.

- 도로명과 건물번호, 또는 법정동과 번지까지 맞은 것만 쓴다. 답으로 온 정제 주소를 우리 주소와 한 번 더 견준다.
- 산 번지, 여러 필지, 읍면까지만 적은 주소는 한 점으로 나타낼 수 없어 묻지 않는다. 검색에만 나온다.
- 결과와 이유는 `address_positions`에 둔다. 원천 자료와 섞지 않는다. 주소가 바뀐 곳과 지난번에 실패한 곳만 다시 묻는다.
- 수집한 뒤에 이어서 한다. 키가 없거나 VWorld가 멈춰도 수집은 성공이다.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping
from datetime import timedelta
from typing import Any, NamedTuple

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from vworld import VworldAuthError, VworldClient, VworldNoDataError, VworldRateLimitError, VworldSchemaDriftError, parse_geocode_response

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.models import AddressPosition, RawApiResponse, SourceFeature
from app.services.schema_drift import SourceSchemaDriftError, check_schema_drift, provider_secrets, run_error_message
from app.services.source_feature_identity import normalize_korean_text
from app.services.provider_files import sido_of

logger = logging.getLogger(__name__)

ADDRESS_DATASETS = ("krforest_gardens", "krforest_kid_forests", "krforest_renowned_forests")
#: 호출 기록(`raw_api_responses`)의 이름.
CALLS = "vworld_address"
FOUND, FAILED = "found", "failed"
#: 결과 → 실행 결과에 적을 말.
RESULTS = {
    FOUND: "위치를 찾음", "mountain": "산 번지", "several": "여러 필지", "area": "읍면동이나 일대까지만 적힘", "placeholder": "실제 주소가 아님",
    "unclear": "시도나 시군구를 알 수 없음", "not_found": "찾지 못함", "mismatch": "다른 주소가 나옴", "region": "다른 시도가 나옴",
    FAILED: "오류가 나서 다음에 다시 찾음", "waiting": "아직 찾지 않음", "no_address": "주소가 없음"}
#: 이어진 실패가 이만큼이면 VWorld가 멈춘 것으로 보고 그만둔다.
MAX_FAILURES = 3
#: 서로 다른 곳에서 이만큼 형식이 어긋나면 원천 전체가 바뀐 것으로 본다.
MAX_DRIFTS = 2

#: 정원 자료에는 `경상남도 주요 시·군 수목/정원 등록지구 27번지`처럼 실제 주소가 아닌 글이 있다.
_PLACEHOLDER = re.compile(r"주요 시·군|^전국 ")
_ROAD = re.compile(r"(?:^|\s)([가-힣A-Za-z0-9·.]+(?:로|길))\s*(\d+(?:-\d+)?)(?=$|[\s,(])")
_PARCEL = re.compile(r"(?:^|\s)([가-힣0-9·]+(?:읍|면|동|리|가))\s+(산\s*)?(\d+(?:-\d+)?)(?:번지)?(?=$|[\s,(])")
_SEVERAL = re.compile(r"\s*(?:\(.*?\)\s*)?(?:외(?:\s|\d|$)|,\s*산?\s*\d+(?:-\d+)?(?:번지)?\s*(?:$|[,(외]))")
_AREA = re.compile(r"일원|일대")
_GWANGJU = frozenset({"동구", "서구", "남구", "북구", "광산구"})
_SPLIT_ROAD = re.compile(r"(로)\s+(\d+번?길)")


class Question(NamedTuple):
    """물을 주소. `reason`이 있으면 묻지 않는다."""

    reason: str | None = None
    method: str | None = None
    address: str = ""
    sido: str = ""
    #: 시, 군, 구.
    towns: tuple[str, ...] = ()
    #: 지번 주소의 읍, 면, 동, 리. 도로명이면 도로 이름 하나다.
    parts: tuple[str, ...] = ()
    number: str = ""


class Answer(NamedTuple):
    result: str
    matched: str | None = None
    latitude: float | None = None
    longitude: float | None = None


def is_placeholder(address: str | None) -> bool:
    return bool(_PLACEHOLDER.search(address or ""))


def _region(sido: str | None, towns: tuple[str, ...]) -> str | None:
    """시도의 지금 이름. 군위군은 2023년에 경상북도에서 대구로 옮겼다."""
    return "대구광역시" if sido == "경상북도" and "군위군" in towns else sido


def other_sido(asked: Question) -> Question | None:
    """이름이 바뀐 시도를 다른 이름으로 적은 물음. VWorld가 둘 가운데 하나만 알 때가 있다."""
    first, rest = asked.address.split(" ", 1)
    joined = "광주광역시" if rest.split(" ", 1)[0] in _GWANGJU else "전라남도"
    names = {"강원특별자치도": "강원도", "전북특별자치도": "전라북도", "전남광주통합특별시": joined, "대구광역시": "경상북도" if "군위군" in asked.towns else None}
    name = names.get(asked.sido) if first == asked.sido else asked.sido if names.get(asked.sido) else None
    return asked._replace(address=f"{name} {rest}") if name else None


def question(address: str) -> Question:
    """주소를 읽어 물을 것인지 정한다."""
    if is_placeholder(address):
        return Question("placeholder")
    text = _SPLIT_ROAD.sub(r"\1\2", normalize_korean_text(address) or "")
    method, found = "road", _ROAD.search(text)
    if found is None:
        method, found = "parcel", _PARCEL.search(text)
    if found is None:
        return Question("area")
    rest = text[found.end():]
    if method == "parcel" and found[2]:
        return Question("mountain")
    if _SEVERAL.match(rest):
        return Question("several")
    if _AREA.search(rest):
        return Question("area")
    words = text[:found.end(1)].split()
    towns = tuple(word for word in words[1:] if re.fullmatch(r"[가-힣]+[시군구]", word))
    sido = _region(sido_of(text), towns)
    if sido is None or not (towns or sido.startswith("세종")):
        return Question("unclear")
    parts = (found[1],) if method == "road" else tuple(word for word in words[1:] if re.search(r"(?:읍|면|동|리|가)$", word))
    return Question(None, method, text[:found.end()].strip(), sido, towns, parts, found[len(found.groups())])


def check_answer(asked: Question, response: Mapping[str, Any]) -> Answer:
    """정제 주소가 물은 주소와 모두 맞을 때만 좌표를 쓴다. 동이나 도로의 가운데를 돌려준 답은 여기서 걸린다."""
    refined, result = response["refined"], response["result"]
    structure, point = refined["structure"], result["point"]
    matched, towns = str(refined.get("text") or ""), tuple(str(structure.get("level2") or "").split())
    if _region(sido_of(str(structure.get("level1") or "")), towns) != asked.sido:
        return Answer("region", matched)
    names = (str(structure.get("level4L")),) if asked.method == "road" else tuple(matched.split())
    number = re.sub(r"\s|번지$", "", str(structure.get("level5") or ""))
    if not (set(asked.towns) <= set(towns) and set(asked.parts) <= set(names) and number == asked.number):
        return Answer("mismatch", matched)
    longitude, latitude = float(point["x"]), float(point["y"])
    if result.get("crs") != "EPSG:4326" or not (math.isfinite(longitude) and 124 <= longitude <= 132 and 32 <= latitude <= 39.5):
        return Answer("mismatch", matched)
    return Answer(FOUND, matched, latitude, longitude)


def _check_shape(response: Mapping[str, Any]) -> None:
    """읽는 칸이 사라졌으면 조용히 "다른 주소"로 넘기지 않는다. 세종에는 시군구(`level2`)가 없어 보지 않는다."""
    def check(name: str, value: Any, *keys: str) -> Any:
        check_schema_drift(CALLS, name, [value], {key: (key,) for key in keys})
        if not isinstance(value, Mapping):
            raise SourceSchemaDriftError(CALLS, name, {key: (key,) for key in keys})
        return value

    check("getcoord", response, "refined", "result")
    refined = check("getcoord refined", response["refined"], "text", "structure")
    check("getcoord structure", refined["structure"], "level1", "level4L", "level5")
    result = check("getcoord result", response["result"], "crs", "point")
    check("getcoord point", result["point"], "x", "y")


async def ask_vworld(client: VworldClient, asked: Question) -> Answer:
    """주소 하나를 묻는다. 좌표를 어디에 묻는지는 이 함수만 안다."""
    try:
        response = parse_geocode_response(await client.get_coord(asked.address, asked.method or "")).response
    except VworldNoDataError:
        return Answer("not_found")
    _check_shape(response)
    return check_answer(asked, response)


async def _counts(session: AsyncSession, dataset: str) -> dict[str, int]:
    """종류별 수. 지금 있는 곳만 센다."""
    rows = (await session.execute(select(
        SourceFeature.address, AddressPosition.address, AddressPosition.result,
    ).outerjoin(AddressPosition, AddressPosition.source_feature_id == SourceFeature.id).where(
        SourceFeature.source == dataset, SourceFeature.retired_at.is_(None), SourceFeature.latitude.is_(None)))).all()
    found = Counter("no_address" if not address else result if asked == address else "waiting" for address, asked, result in rows)
    return {RESULTS[key]: found[key] for key in RESULTS if found[key]}


async def locate_addresses(
    session: AsyncSession, settings: Settings, dataset: str, *, run_id: int | None = None,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep, client_factory: Callable[..., Any] = VworldClient,
) -> dict[str, Any]:
    """한 종류의 위치를 찾고 결과별 수를 돌려준다. 하나씩 묻고 하나마다 저장한다."""
    pending = (await session.execute(select(SourceFeature.id, SourceFeature.address).outerjoin(
        AddressPosition, AddressPosition.source_feature_id == SourceFeature.id).where(
        SourceFeature.source == dataset, SourceFeature.retired_at.is_(None), SourceFeature.latitude.is_(None), SourceFeature.address > "",
        or_(AddressPosition.source_feature_id.is_(None), AddressPosition.address != SourceFeature.address, AddressPosition.result == FAILED),
    ).order_by(SourceFeature.id))).all()

    async def save(feature_id: int, address: str, answer: Answer, method: str | None = None) -> None:
        await session.merge(AddressPosition(
            source_feature_id=feature_id, address=address, method=method, result=answer.result, matched_address=answer.matched,
            latitude=answer.latitude, longitude=answer.longitude, checked_at=now_utc()))

    questions = []
    for feature_id, address in pending:
        if (asked := question(address)).reason:
            await save(feature_id, address, Answer(asked.reason))
        else:
            questions.append((feature_id, address, asked))
    await session.commit()

    stopped = None
    if questions and not settings.vworld_api_key:
        stopped = "VWorld 키가 없어 찾지 않았습니다"
    elif questions:
        stopped = await _ask_all(session, settings, questions, save, run_id, sleep, client_factory)
    summary = {"results": await _counts(session, dataset), **({"stopped": stopped} if stopped else {})}
    await session.commit()
    if stopped:
        logger.warning("주소로 위치를 다 찾지 못했습니다: source=%s %s", dataset, stopped)
    return summary


async def _ask_all(session, settings, questions, save, run_id, sleep, client_factory) -> str | None:
    """멈춘 이유를 돌려준다. 다 물었으면 None이다."""
    used = sum(int((params or {}).get("calls", 0)) for params in await session.scalars(select(RawApiResponse.request_params_json).where(
        RawApiResponse.source == CALLS, RawApiResponse.received_at >= now_utc() - timedelta(days=1))))
    receipt = RawApiResponse(
        collection_run_id=run_id, source=CALLS, endpoint="getcoord", request_params_json={"calls": 0}, status_code=0, body_text="null",
        received_at=now_utc(), parse_status="pending", parse_error=None)
    session.add(receipt)
    await session.commit()
    calls = failures = drifts = refusals = 0
    answered, stopped = False, None
    async with client_factory(
        api_key=settings.vworld_api_key, timeout=settings.vworld_timeout_seconds, max_retries=0, max_rps=5.0) as client:
        for feature_id, address, asked in questions:
            answer, error = Answer("not_found"), None
            for form in filter(None, (asked, other_sido(asked))):
                if used + calls >= settings.vworld_address_max_calls_per_day:
                    stopped = "하루 호출 상한에 닿았습니다"
                    break
                if calls:
                    await sleep(settings.vworld_address_interval_seconds)
                calls += 1
                # 부르기 전에 적는다. 도중에 죽어도 하루 호출 수가 모자라게 세어지지 않는다.
                receipt.request_params_json = {"calls": calls}
                await session.commit()
                try:
                    answer = await ask_vworld(client, form)
                    answered, failures, refusals = True, 0, 0
                except Exception as exc:  # noqa: BLE001 — 한 곳의 실패가 수집을 실패시키지 않는다.
                    answer, error = Answer(FAILED), exc
                if answer.result != "not_found":
                    break
            if stopped:
                break
            await save(feature_id, address, answer, asked.method)
            if error is not None:
                receipt.parse_error = name = run_error_message(error, secrets=provider_secrets(settings))
                failures += 1
                if isinstance(error, (SourceSchemaDriftError, VworldSchemaDriftError)):
                    drifts += 1
                refusals += isinstance(error, VworldAuthError)
                # 답을 받은 뒤의 인증 오류 하나는 VWorld가 가끔 내는 일시 오류다.
                if (isinstance(error, VworldRateLimitError) or (isinstance(error, VworldAuthError) and (not answered or refusals >= 2))
                        or failures >= MAX_FAILURES or drifts >= MAX_DRIFTS):
                    stopped = name
            await session.commit()
            if stopped:
                break
    receipt.parse_status, receipt.status_code = ("failed", 0) if stopped else ("success", 200)
    await session.commit()
    return stopped
