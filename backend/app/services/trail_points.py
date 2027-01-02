"""한국등산·트레킹지원센터 숲길 지점 OpenAPI → 지점 원천 항목.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/travel_content.py`의 `place_bundles`. 원천 식별자와 원본 dict는
Map과 같다. 페이지 검사, 파싱, 이어받기 위치는 `python-krmount-api`가 맡는다.

공공데이터 서버가 504를 자주 낸다. 받은 페이지를 저장해 두고, 다음 실행이 그다음 페이지부터 이어 받는다. 한 자료만 실패하면 끝까지 받은
다른 자료는 마지막 페이지만 다시 받아 원천이 그대로인지 확인한다. 모든 자료를 받으면 저장하기 전에 수집 서비스가 페이지를 모두
지운다(`forget_saved_pages`).

**나중에 더한 네 자료**(편의시설, 안내시설, 국가숲길, 100대 명산 봉우리)는 같은 곳을 먼저 받던 두 자료에도 담고 있다. 지점 번호(`poiId`)가 같으면
`duplicate_of`에 상대를 적는다. 제공처가 100행에도 28초를 넘길 때가 있어 쪽을 작게 나눈다. 시설은 수백 번을 불러야 해 한
번에 다 못 받을 수 있고, 시간이 다 되면 다음 실행이 받은 쪽부터 이어 받는다.

봉우리는 조사할 때마다 새 번호로 들어와 같은 봉우리가 여러 번 있다. 지우거나 덮어쓰지 않고 대표 하나를 `duplicate_of`로 가리킨다(`_repeated_peaks`).
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from time import monotonic
from typing import Any

import httpx
from kortravelcommon.retrying import RetryPolicy, acall_with_retries
from krmount import MountClient, MountError, PageMismatchError, Record, RecordPage
from krmount.records import parse_page
from sqlalchemy import or_, select

from app.core.time_utils import now_utc, serialize_utc
from app.models import SourceFeature, SourceFetchPage
from app.services.collection_failures import MissingServiceKeyError, is_transient
from app.services.fetch_pages import forget_saved_pages
from app.services.provider_transport import ProviderTransport
from app.services.source_feature_identity import haversine_meters, make_payload_hash
from app.services.source_feature_types import FetchContext, Fetched, SelectContext, Selection, SourceFeatureRecord
from app.services.source_geometry import in_korea

logger = logging.getLogger(__name__)

#: 활용 승인을 받은 자료 번호. 라이브러리에 자료가 늘어도 자동으로 받지 않는다.
POINT_SUBSETS = {"15097947": "100대 명산", "15098010": "오감만족 숲길"}
PAGE_SIZE = 1000
FACILITY_SUBSETS = {"15125108": "숲길 편의시설", "15125106": "숲길 안내시설", "15108060": "국가숲길"}
PEAK_SUBSETS = {"15097953": "100대 명산 봉우리"}
#: 자료마다 다른 쪽 크기.
PAGE_SIZES = {"krmount_trail_facilities": 200, "krmount_peaks": 50}
#: 같은 지점이 있는지 볼 자료.
_LISTED_BEFORE = {"krmount_trail_facilities": ("krmount_points",), "krmount_peaks": ("krmount_points", "krmount_trail_facilities")}
#: 같은 봉우리로 보는 거리. 2027-01-02 표본에서 같은 산의 이름이 같은 점은 가장 먼 것이 54m였다.
SAME_PEAK_M = 100
#: 페이지 하나의 재시도. 30초부터 늘려 약 15분을 기다린다. 제공기관의 `Retry-After`가 더 길면 그만큼 기다리고, 상한보다 길면
#: 이번 실행을 끝낸다. 그래도 안 되면 몇 시간 뒤 실행이 이어 받는다.
PAGE_RETRY_POLICY = RetryPolicy(max_attempts=6, base_seconds=30, cap_seconds=600, max_retry_after_seconds=900)
#: 이보다 오래된 저장 페이지는 버린다. 원천이 매일 새로 만들어져 하루가 지난 페이지는 어차피 이어 쓸 수 없다.
SAVED_PAGE_MAX_AGE = timedelta(days=1)
#: 받는 도중 자료가 바뀌었을 때 한 실행에서 처음부터 다시 받는 횟수.
MAX_RESTARTS = 2
#: 자료를 만든 시각. 제공기관이 매일 새로 만들며 모든 행에 같은 값을 찍는다. 내용이 바뀐 것으로 보지 않는다.
_GENERATED_AT = "crtrDt"


def _page_size(context: FetchContext) -> int:
    return PAGE_SIZES.get(context.source, PAGE_SIZE)


class TrailPointPageError(RuntimeError):
    """한 페이지를 끝내 받지 못했다. 원인은 `__cause__`의 `MountError`다. 문장에는 키와 응답 본문이 없다."""

    def __init__(self, subset: str, error: MountError) -> None:
        reason = (f"HTTP {error.status_code}" if error.status_code
                  else f"결과 코드 {error.result_code}" if error.result_code else str(error))
        super().__init__(f"{subset} {error.page or 1}페이지: {reason}")


async def _forget_pages(context: FetchContext, *extra: Any) -> None:
    await forget_saved_pages(context.session, context.source, SourceFetchPage.subset == context.subset, *extra)


async def _saved_pages(context: FetchContext) -> tuple[list[tuple[int, list[Record], int]], datetime | None]:
    """1페이지부터 빠짐없이 이어지는 저장 페이지와 그중 가장 먼저 받은 시각. 쓸 수 없는 나머지는 지운다.

    앞쪽 페이지만 만료되면 뒤쪽이 남는다. 그대로 두면 같은 번호를 다시 저장할 때 충돌한다. 끝까지 받은 자료는 마지막 페이지를 빼고
    준다. 새로 받을 페이지가 없으면 그 사이 원천이 바뀌었는지 알 수 없기 때문이다. 다시 받은 페이지의 전체 건수와 만든 시각을
    앞 페이지와 비교한다(`_Collected`).
    """
    rows = (await context.session.execute(select(SourceFetchPage.page, SourceFetchPage.body, SourceFetchPage.fetched_at).where(
        SourceFetchPage.source == context.source, SourceFetchPage.subset == context.subset,
        SourceFetchPage.page_size == _page_size(context)).order_by(SourceFetchPage.page))).all()
    await context.session.rollback()
    usable = [row for index, row in enumerate(rows, 1) if row.page == index]
    pages = [(row.page, *parse_page(row.body, row.page)) for row in usable]
    if pages and sum(len(records) for _number, records, _total in pages) >= pages[-1][2]:
        pages.pop()
    await _forget_pages(context, or_(SourceFetchPage.page_size != _page_size(context), SourceFetchPage.page > len(pages)))
    return pages, min((serialize_utc(row.fetched_at) for row in usable[:len(pages)]), default=None)


async def _save_page(context: FetchContext, page: RecordPage) -> None:
    body = json.dumps({"header": {"resultCode": "00"}, "body": {
        "pageNo": page.number, "totalCount": page.total, "items": [record.raw for record in page.records]}}, ensure_ascii=False)
    context.session.add(SourceFetchPage(source=context.source, subset=context.subset, page_size=_page_size(context),
                                        page=page.number, body=body.encode(), fetched_at=now_utc()))
    await context.session.commit()


async def _load_page(context: FetchContext, client: MountClient, after: RecordPage | None) -> RecordPage:
    async def load(attempt: int) -> RecordPage:
        started, outcome = monotonic(), "ok"
        pages = client.iter_pages(str(context.subset), after=after, page_size=_page_size(context))
        try:
            page = await anext(pages)
            # 원천이 가끔 한 줄만 준다. 그대로 받으면 빠진 줄을 마지막 쪽에서야 알게 되어 처음부터 다시 받아야 한다. 그 쪽만 다시 부른다.
            if page.received < page.total and len(page.records) < _page_size(context):
                raise MountError(f"{_page_size(context)}행이어야 하는 쪽이 {len(page.records)}행만 왔습니다", page=page.number, retryable=True)
            return page
        except MountError as exc:
            outcome = str(exc.status_code or exc.result_code or "failed")
            raise
        finally:
            await pages.aclose()
            logger.info("trail_point_page subset=%s page=%d result=%s attempt=%d ms=%d", context.subset,
                        after.number + 1 if after else 1, outcome, attempt, round((monotonic() - started) * 1000))

    return await acall_with_retries(load, policy=PAGE_RETRY_POLICY, should_retry=is_transient, sleep=context.sleep)


class _Collected:
    """한 시점의 자료인지 확인하며 페이지를 모은다."""

    def __init__(self) -> None:
        self.records: list[Record] = []
        self.last: RecordPage | None = None
        self.generated_at: Any = None
        self.comparable = True

    def add(self, page: RecordPage) -> None:
        stamps = {record.raw.get(_GENERATED_AT) for record in page.records}
        if self.last is None:
            # 한 페이지 안에서도 값이 다르면 이 필드로 시점을 가를 수 없다. 전체 건수만 본다.
            self.comparable = len(stamps) == 1
            self.generated_at = next(iter(stamps)) if self.comparable else None
        elif page.total != self.last.total or (self.comparable and stamps != {self.generated_at}):
            error = PageMismatchError("받는 도중 자료가 새로 만들어졌습니다")
            error.page = page.number
            raise error
        self.records.extend(page.records)
        self.last = page


async def _read_all(context: FetchContext, client: MountClient) -> Fetched:
    collected = _Collected()
    saved, received_at = await _saved_pages(context)
    for number, rows, total in saved:
        collected.add(RecordPage(number, total, len(collected.records) + len(rows), tuple(rows)))
    reused = collected.last.number if collected.last else 0
    while collected.last is None or collected.last.received < collected.last.total:
        page = await _load_page(context, client, collected.last)
        collected.add(page)
        # "자료 없음" 응답은 저장하지 않는다. 다음 실행이 다시 물어본다.
        if page.total:
            await _save_page(context, page)
    logger.info("trail_point_fetched subset=%s records=%d pages=%d reused_pages=%d", context.subset,
                len(collected.records), collected.last.number, reused)
    return Fetched(collected.records, {
        "pages": collected.last.number, "reused_pages": reused, "generated_at": collected.generated_at}, received_at)


async def fetch_points(context: FetchContext, *, transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    """자료 하나를 마지막 페이지까지 받는다. 실패하면 받은 페이지를 남겨 두고 올린다.

    받는 도중 자료가 바뀌면(전체 건수나 만든 시각이 다르면) 저장한 페이지를 버리고 처음부터 다시 받는다. 한도 초과, 키 오류,
    서버 오류에서는 버리지 않는다.
    """
    key = context.settings.data_go_kr_service_key
    if not key:
        raise MissingServiceKeyError(f"{context.subset}: DATA_GO_KR_SERVICE_KEY를 쓸 수 없습니다(없거나 저장한 값을 읽지 못함)")
    await _forget_pages(context, SourceFetchPage.fetched_at < now_utc() - SAVED_PAGE_MAX_AGE)
    async with MountClient(service_key=key, transport=ProviderTransport(transport)) as client:
        for restart in range(MAX_RESTARTS + 1):
            try:
                return await _read_all(context, client)
            except PageMismatchError as exc:
                await _forget_pages(context)
                if restart == MAX_RESTARTS:
                    raise TrailPointPageError(str(context.subset), exc) from exc
                logger.warning("trail_point_restart subset=%s page=%s reason=source_changed", context.subset, exc.page)
            except MountError as exc:
                raise TrailPointPageError(str(context.subset), exc) from exc
    raise AssertionError("unreachable")


def select_points(records: list[Record], context: SelectContext) -> Selection:
    chosen: dict[str, SourceFeatureRecord] = {}
    excluded: Counter[str] = Counter(missing_name=0, missing_coordinates=0, outside_korea=0, duplicate_key=0)
    for record in records:
        name = record.name or record.trail_name
        if not name:
            excluded["missing_name"] += 1
            continue
        if record.latitude is None or record.longitude is None:
            excluded["missing_coordinates"] += 1
            continue
        # 위치를 믿을 수 없는 지점은 쓸 곳이 없다. 좌표가 없는 행과 같게 뺀다.
        if not in_korea(record.longitude, record.latitude):
            excluded["outside_korea"] += 1
            continue
        key = (f"{context.subset}:{record.source_id}:"
               f"{make_payload_hash([record.trail_id, record.longitude, record.latitude])}")
        raw = {"dataset_id": context.subset, "record": record.raw}
        point = SourceFeatureRecord(
            source_entity_id=key, name=name, latitude=record.latitude, longitude=record.longitude,
            attributes={
                "trail_id": record.trail_id, "trail_name": record.trail_name,
                "place_type": record.raw.get("orgnPlaceTpeNm"), "description": record.raw.get("dscrtCn"),
                "altitude": record.raw.get("aslAltide"),
            },
            raw=raw, raw_payload_hash=make_payload_hash(raw),
            stable_raw={field: value for field, value in record.raw.items() if field != _GENERATED_AT},
        )
        previous = chosen.get(key)
        if previous is not None:
            excluded["duplicate_key"] += 1
            # 순서와 관계없이 같은 행이 남는다.
            if previous.raw_payload_hash <= point.raw_payload_hash:
                continue
        chosen[key] = point
    if excluded["duplicate_key"]:
        # 페이지 경계가 밀려 같은 행을 두 번 받았을 수 있다. 그만큼 다른 행이 빠졌을 수 있으므로 알린다.
        logger.warning("trail_point_duplicates subset=%s count=%d", context.subset, excluded["duplicate_key"])
    return Selection(records=tuple(chosen.values()), received=len(records), excluded=dict(excluded))


@dataclass(frozen=True, slots=True)
class AddedPoints:
    records: list[Record]
    #: 지점 번호 → 먼저 받던 자료의 같은 지점.
    known: Mapping[str, Mapping[str, str]]


async def fetch_added_points(context: FetchContext, *, transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    fetched = await fetch_points(context, transport=transport)
    known: dict[str, Mapping[str, str]] = {}
    for source in _LISTED_BEFORE[context.source]:
        rows = (await context.session.execute(select(SourceFeature.source_entity_id, SourceFeature.name).where(
            SourceFeature.source == source, SourceFeature.retired_at.is_(None)).order_by(SourceFeature.source_entity_id))).all()
        for row in rows:
            known.setdefault(row.source_entity_id.split(":")[1], {
                "dataset": source, "source_entity_id": row.source_entity_id, "name": row.name})
    await context.session.rollback()
    return replace(fetched, items=AddedPoints(fetched.items, known))


def _peak_name(point: SourceFeatureRecord) -> str:
    """띄어쓰기, 앞의 산 이름, 뒤의 `정상`·`정상석`을 뺀 이름. 빼고 나서 남는 것이 없으면 그대로 둔다."""
    name = re.sub(r"[\s()]", "", point.name)
    name = re.sub(r"(?<=.)정상석?$", "", name)
    return name.removeprefix(re.sub(r"\s", "", point.attributes["trail_name"] or "")) or name


def _repeated_peaks(points: Sequence[SourceFeatureRecord], known: Mapping[str, Mapping[str, str]]) -> dict[str, Mapping[str, str]]:
    """같은 봉우리를 여러 번 조사한 지점 → 대표. 같은 산에서 이름이 같고 대표와 가까운 것만이다. 이름이 다르면 자리가 같아도 묶지 않는다.

    대표는 높이가 적힌 것 가운데 지점 번호가 가장 앞선 것이다. 그중 하나라도 먼저 받던 자료에 있으면 모두 그 지점을 가리킨다.
    """
    groups: defaultdict[tuple[str | None, str], list[list[SourceFeatureRecord]]] = defaultdict(list)
    for point in sorted(points, key=lambda item: (not item.attributes["altitude"], item.source_entity_id)):
        same_name = groups[point.attributes["trail_id"], _peak_name(point)]
        near = next((group for group in same_name if haversine_meters(
            (group[0].latitude, group[0].longitude), (point.latitude, point.longitude)) <= SAME_PEAK_M), None)
        if near is None:
            same_name.append([point])
        else:
            near.append(point)
    found: dict[str, Mapping[str, str]] = {}
    for group in (group for same_name in groups.values() for group in same_name):
        older = next((known[key] for item in group if (key := _poi_id(item)) in known), None)
        first = group[0]
        target = older or {"dataset": "krmount_peaks", "source_entity_id": first.source_entity_id, "name": first.name}
        found.update({item.source_entity_id: target for item in group if older or item is not first})
    return found


def _poi_id(point: SourceFeatureRecord) -> str:
    return point.source_entity_id.split(":")[1]


def select_added_points(points: AddedPoints, context: SelectContext) -> Selection:
    """종류는 코드 그대로 낸다. 봉우리 자료는 종류와 설명의 필드 이름이 다르다."""
    chosen = select_points(points.records, context)
    peaks = context.subset in PEAK_SUBSETS
    repeated = _repeated_peaks(chosen.records, points.known) if peaks else {}

    def added(point: SourceFeatureRecord) -> SourceFeatureRecord:
        row = point.raw["record"]
        # 봉우리의 높이 0은 재지 않은 것이다.
        altitude = row.get("aslAltide")
        return replace(point, attributes={
            "trail_id": point.attributes["trail_id"], "trail_name": point.attributes["trail_name"],
            "place_type_code": row.get("plcTypeCd") or row.get("orgnPlaceTpeCd"),
            "description": row.get("explnCn") or row.get("dscrtCn") or None, "altitude": altitude or None if peaks else altitude,
            "duplicate_of": repeated.get(point.source_entity_id) if peaks else points.known.get(_poi_id(point)),
        })

    records = tuple(added(point) for point in chosen.records)
    return replace(chosen, records=records)
