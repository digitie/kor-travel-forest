"""한국등산·트레킹지원센터 숲길 지점 OpenAPI 두 자료 → 지점 원천 항목.

원본: kor-travel-map `d2e269f3e` `src/kortravelmap/providers/travel_content.py`의 `place_bundles`. 원천 식별자와 원본 dict는
Map과 같다. 페이지 검사와 파싱은 `python-krmount-api`가 맡는다.

공공데이터 서버가 504를 자주 낸다. 라이브러리는 언제나 1페이지부터 읽으므로, 라이브러리에 주는 HTTP transport가 받은 페이지를
저장해 두고 다음 실행에서 그대로 돌려준다. 실패한 페이지부터 이어서 받는 효과가 난다. 저장한 페이지는 모든 자료를 받으면 지운다.
"""

from __future__ import annotations

import logging
from collections import Counter
from datetime import timedelta
from time import monotonic
from typing import Any
from urllib.parse import unquote

import httpx
from kortravelcommon.retrying import RetryPolicy, acall_with_retries
from krmount import MountClient, MountError, Record
from krmount.records import parse_page
from sqlalchemy import delete

from app.core.time_utils import now_utc
from app.models import SourceFetchPage
from app.services.source_feature_identity import make_payload_hash
from app.services.source_feature_types import FetchContext, SelectContext, Selection, SourceFeatureRecord

logger = logging.getLogger(__name__)

#: 활용 승인을 받은 자료 번호. 라이브러리에 자료가 늘어도 자동으로 받지 않는다.
POINT_SUBSETS = {"15097947": "100대 명산", "15098010": "오감만족 숲길"}
PAGE_SIZE = 1000
#: 페이지 하나의 재시도. 30초부터 늘려 약 15분을 기다린다. 그래도 안 되면 다음 실행이 이어서 받는다.
PAGE_RETRY_POLICY = RetryPolicy(max_attempts=6, base_seconds=30, cap_seconds=600, max_retry_after_seconds=900)
#: 이보다 오래된 저장 페이지는 버린다. 다른 시점의 자료를 섞지 않는다.
SAVED_PAGE_MAX_AGE = timedelta(days=3)
#: 자료가 매일 새로 찍는 시각. 내용이 바뀐 것으로 보지 않는다.
_VOLATILE_KEYS = frozenset({"crtrDt"})


class TrailPointPageError(RuntimeError):
    """한 페이지를 끝내 받지 못했다. 문장에는 자료 번호, 페이지, 응답 코드만 넣는다(키와 본문 없음)."""

    def __init__(self, subset: str, page: str, status: int | None, *, retryable: bool) -> None:
        super().__init__(f"{subset} {page}페이지: {f'HTTP {status}' if status else '연결 실패'}")
        self.retryable = retryable


class ResumingTransport(httpx.AsyncBaseTransport):
    """받은 페이지를 저장하고, 저장한 페이지는 네트워크 없이 돌려주는 transport."""

    def __init__(self, context: FetchContext, inner: httpx.AsyncBaseTransport) -> None:
        self._context, self._inner = context, inner
        self.reused = 0

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        context, page = self._context, request.url.params["pageNo"]
        key = (context.source, context.subset, int(request.url.params["numOfRows"]), int(page))
        saved = await context.session.get(SourceFetchPage, key)
        body = None if saved is None else saved.body
        await context.session.rollback()
        if body is not None:
            self.reused += 1
            return httpx.Response(200, content=body)
        body = await acall_with_retries(
            lambda attempt: self._load(request, page, attempt), policy=PAGE_RETRY_POLICY, sleep=context.sleep,
            should_retry=lambda exc: isinstance(exc, TrailPointPageError) and exc.retryable)
        try:
            # HTTP 200에 오류 본문이 오기도 한다. 읽을 수 있는 페이지만 저장한다. 오류는 라이브러리가 다시 판정한다.
            parse_page(body, int(page), key=unquote(context.settings.data_go_kr_service_key or ""))
        except MountError:
            return httpx.Response(200, content=body)
        context.session.add(SourceFetchPage(source=key[0], subset=key[1], page_size=key[2], page=key[3],
                                            body=body, fetched_at=now_utc()))
        await context.session.commit()
        return httpx.Response(200, content=body)

    async def _load(self, request: httpx.Request, page: str, attempt: int) -> bytes:
        started, status, body = monotonic(), None, b""
        try:
            response = await self._inner.handle_async_request(request)
            try:
                status = response.status_code
                body = await response.aread()
            finally:
                await response.aclose()
        except httpx.TransportError:
            status = None
        logger.info("trail_point_page subset=%s page=%s status=%s attempt=%d ms=%d",
                    self._context.subset, page, status, attempt, round((monotonic() - started) * 1000))
        if status != 200:
            raise TrailPointPageError(str(self._context.subset), page, status,
                                      retryable=status is None or status == 429 or status >= 500)
        return body

    async def aclose(self) -> None:
        await self._inner.aclose()


async def _forget_pages(context: FetchContext, *extra: Any) -> None:
    await context.session.execute(delete(SourceFetchPage).where(
        SourceFetchPage.source == context.source, SourceFetchPage.subset == context.subset, *extra))
    await context.session.commit()


async def fetch_points(context: FetchContext, *, transport: httpx.AsyncBaseTransport | None = None) -> list[Record]:
    """자료 하나를 마지막 페이지까지 받는다. 실패하면 받은 페이지를 남겨 두고 올린다."""
    await _forget_pages(context, SourceFetchPage.fetched_at < now_utc() - SAVED_PAGE_MAX_AGE)
    resuming = ResumingTransport(context, transport or httpx.AsyncHTTPTransport())
    async with MountClient(service_key=context.settings.data_go_kr_service_key, transport=resuming) as client:
        try:
            records = [record async for record in client.iter_records(str(context.subset), page_size=PAGE_SIZE)]
        except MountError:
            # 전체 건수가 페이지마다 다르거나 본문이 오류다. 저장한 페이지를 섞어 쓰지 않도록 처음부터 다시 받게 한다.
            await _forget_pages(context)
            raise
    logger.info("trail_point_fetched subset=%s records=%d reused_pages=%d", context.subset, len(records), resuming.reused)
    return records


def select_points(records: list[Record], context: SelectContext) -> Selection:
    chosen: dict[str, SourceFeatureRecord] = {}
    excluded: Counter[str] = Counter(missing_name=0, missing_coordinates=0, duplicate_key=0)
    for record in records:
        name = record.name or record.trail_name
        if not name:
            excluded["missing_name"] += 1
            continue
        if record.latitude is None or record.longitude is None:
            excluded["missing_coordinates"] += 1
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
            stable_raw={field: value for field, value in record.raw.items() if field not in _VOLATILE_KEYS},
        )
        previous = chosen.get(key)
        if previous is not None:
            excluded["duplicate_key"] += 1
            # 순서와 관계없이 같은 행이 남는다.
            if previous.raw_payload_hash <= point.raw_payload_hash:
                continue
        chosen[key] = point
    return Selection(records=tuple(chosen.values()), received=len(records), excluded=dict(excluded))
