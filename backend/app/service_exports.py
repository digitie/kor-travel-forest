"""내부 서비스용 일괄 export `/v1/service/exports/*` (ADR-013).

kor-travel-map이 숲·산 원천 데이터를 provider에 직접 묻지 않고 forest가 저장한 값을
읽어 가는 경로다. 공개 지도 API와 달리 원본 provider 행(`raw`)을 함께 주므로 토큰과 **접속한
쪽의 주소**(loopback 기본)로 닫는다. 토큰이 없거나 짧거나 다르거나, 허용 대역 밖에서 접속하면 경로
자체를 숨긴다(404) — 관리자 경로와 같은 관례다. `Host` 헤더는 호출자가 마음대로 정하는
값이라 판정에 쓰지 않는다(backend는 host network라 `request.client`가 실제 peer 주소다).

모든 dataset은 같은 원칙을 따른다: 200이면 그 응답의 집합은 "마지막 성공 수집의 현재 집합"이라는
뜻이고, 소비자는 거기 없는 행을 사라진 것으로 다뤄도 된다. 그 전제가 서지 않으면 503이다.

- 참조 데이터(숲·산 원천)는 **마지막 성공 수집 시각**으로만 판정한다. 성공이 stale
  기준(`reference_stale_after`) 안이면 그 뒤의 시도가 실패했어도 마지막 성공 수집의 집합을 200으로
  낸다(실패한 시도는 저장 transaction을 되돌려 그 집합을 바꾸지 않는다). 그 사실은
  `collection.last_attempt_failed`로 알린다. 성공이 없거나 기준을 넘었으면 503이다.
- 원천을 끝까지 받았지만 일부 행을 읽지 못한 수집(지금은 산사태 예보만 있다)은 읽은 행을 반영하고 실패로 남는다. 기준은 그 시각부터 센다. 이 집합에
  남은 항목은 원천에서 사라졌을 수 있고, `collection.partially_unread`로 알린다.

200 본문의 `collection.failed`·`stale`은 언제나 false다. 한 응답 안의 상태 행과 데이터 행은
REPEATABLE READ 한 snapshot에서 읽는다.

응답 본문(DTO 구성·JSON 직렬화·gzip)은 마지막 SQL 뒤 읽기 transaction을 닫고(연결을 pool로 반납) 전용
worker thread에서 만든다 — 단일 uvicorn event loop를 막지 않고, snapshot을 송신 끝까지 쥐지 않는다.
본문 바이트는 FastAPI 기본 직렬화(pydantic `dump_json`)와 같다.
"""

from __future__ import annotations

import asyncio
import gzip
import ipaddress
import json
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import datetime, timedelta
from functools import cache, partial, wraps
from typing import Any

from anyio import CapacityLimiter, to_thread
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from kortravelcommon.auth import constant_time_equal, peer_in_networks
from kortravelcommon.pg_errors import pg_error_info
from pydantic import BaseModel, TypeAdapter
from sqlalchemy import Text, cast, func, select
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.problems import ProblemCode, source_retry_after_seconds, unavailable
from app.core.time_utils import now_utc, serialize_utc
from app.models import ForestCollectionState, SourceFeature
from app.schemas import (
    ExportCollectionState,
    ExportSourceDataset,
    ExportSourceFeature,
    SourceFeatureExportPage,
)
from app.core.conditional import accepts_gzip
from app.services.source_features import DATASETS
from app.services.source_feature_types import SourceDataset
from app.services.source_geometry import to_geojson

SERVICE_TOKEN_HEADER = "x-kor-travel-forest-service-token"
MIN_SERVICE_TOKEN_LENGTH = 32
#: 참조 데이터 stale 기준 — 집합을 원천과 마지막으로 맞춘 때(`last_applied_at`)에서 이만큼 지나면 503(그 사이의 실패한
#: 시도는 503 사유가 아니다). 데이터셋마다 그때의 정기 주기의 3배다.
def reference_stale_after(source: str, moment: datetime | None = None) -> timedelta:
    return 3 * DATASETS[source].interval_at(moment or now_utc())


#: stale 503의 `Retry-After` 힌트 계산에 쓰는 수집 한 번의 예상 수행 시간. 진행 중인 수집은 시작 + 이 시간,
#: 아니면 다음 예정 + 이 시간 뒤에 새 성공을 기대한다(ADR-013 개정 2026-11-24).
EXPECTED_RUN_DURATION = timedelta(minutes=10)
MAX_PAGE_SIZE = 1000
#: 한 응답에 담는 도형의 크기(WKB). 넘으면 `limit`보다 적게 내고 다음 쪽으로 넘긴다. 탐방로 전체는 14MB라 한 응답에 담지 않는다.
MAX_PAGE_GEOMETRY_BYTES = 3_000_000
#: keyset cursor는 int4 PK다. 범위 밖 값은 bind 단계에서 DataError(일반 500)가 되므로 422로 막는다.
MAX_CURSOR = 2**31 - 1
#: snapshot **문장 하나**의 서버 상한. 페이지 SQL은 PK·보조 인덱스 조회라 평소 수십 ms다. 한 요청은 문장이 최대
#: 4개라 이 값만으로는 요청 전체가 Map read timeout(30초) 안에 끝난다고 보장하지 못한다 — 요청 전체는
#: `REQUEST_DEADLINE_SECONDS`가 묶는다(T1 timeout 예산). 넘으면 57014 → 503(`Retry-After` 60).
SNAPSHOT_STATEMENT_TIMEOUT = "20s"
#: AccessExclusive를 기다리는 DDL(migration) 뒤에 줄 서서 막히지 않게 한다. 넘으면 55P03 → 503(`Retry-After` 10).
SNAPSHOT_LOCK_TIMEOUT = "3s"
#: T1 요청 전체(DB 단계 + 본문 구성 대기·구성) 상한(초). Map read timeout 30초 안에 응답(또는 503)이 닿게 5초를
#: 남긴다. 넘으면 503(`Retry-After` 60). 이미 시작한 본문 구성 thread는 끊지 못해, 그 경우 구성이 끝난 뒤 503이 된다
#: (500행 페이지 구성은 로컬 수십~수백 ms다).
REQUEST_DEADLINE_SECONDS = 25
#: 본문 구성 slot(`RENDER_CONCURRENCY`) 대기 상한(초). 넘으면 503(`Retry-After` 10).
RENDER_QUEUE_TIMEOUT_SECONDS = 5
#: T1 snapshot 경합·상한 초과 503의 `Retry-After`(초). export 실패 계약(ADR-013 개정 2026-11-24)의 `EXPORT_BUSY`·
#: `EXPORT_PREPARE_TIMEOUT`과 같은 값이다.
BUSY_RETRY_AFTER_SECONDS = 10
TIMEOUT_RETRY_AFTER_SECONDS = 60
LOCK_NOT_AVAILABLE = "55P03"
QUERY_CANCELED = "57014"
#: 본문 구성(DTO·JSON·gzip)을 동시에 돌리는 worker thread 수 상한. 단일 프로세스의 GIL·CPU를 export가 독점하지 않게 한다.
RENDER_CONCURRENCY = 2
#: 이보다 작은 본문은 압축하지 않는다.
GZIP_MIN_BYTES = 512
#: 한 번의 `dump_json`으로 직렬화하는 item 수. 이 단위로 GIL을 놓아 event loop가 끼어들 틈을 둔다(합성 500행에서
#: 묶음당 약 5ms 이하였다).
DUMP_GROUP = 25

logger = logging.getLogger(__name__)


def _raw_text(column: Any) -> Any:
    """원본 행(JSONB)을 문자열로 받아 worker thread에서 `json.loads`한다.

    asyncpg는 JSONB를 fetch 중(event loop)에 `json.loads`로 푼다(합성 500행에서 약 16ms). jsonb의
    text 출력은 asyncpg가 받는 문자열과 같은 정규형이라 풀린 값도 같다(기본 deserializer = `json.loads`).
    """
    return cast(column, Text).label(column.key)


_SOURCE_FEATURE_COLUMNS = (
    SourceFeature.id, SourceFeature.subset, SourceFeature.geometry_wkb, SourceFeature.source_entity_id, SourceFeature.name,
    SourceFeature.latitude,
    SourceFeature.longitude, SourceFeature.region_name, SourceFeature.address, SourceFeature.phone_number,
    SourceFeature.homepage_url, SourceFeature.operating_status, SourceFeature.revision, SourceFeature.changed_at,
    SourceFeature.first_seen_at, SourceFeature.last_seen_at, SourceFeature.raw_payload_hash,
    _raw_text(SourceFeature.attributes_json), _raw_text(SourceFeature.raw_item_json),
)


def build_service_export_router(
    settings: Settings, get_db: Callable[..., AsyncIterator[AsyncSession]],
) -> APIRouter:
    def require_service_token(request: Request) -> None:
        require_service_access(request, settings)

    router = APIRouter(prefix="/service/exports", dependencies=[Depends(require_service_token)],
                       tags=["service-exports"])
    # app마다 하나. 기동 전(event loop 밖)에 만들어도 anyio가 첫 사용 때 backend에 묶는다.
    render_limiter = CapacityLimiter(RENDER_CONCURRENCY)

    @router.get("/source-features/{dataset}", response_model=SourceFeatureExportPage)
    @bounded
    async def export_source_features(
        request: Request,
        dataset: str,
        cursor: str | None = Query(default=None, max_length=20),
        limit: int = Query(default=500, ge=1, le=MAX_PAGE_SIZE),
        session: AsyncSession = Depends(get_db),
    ) -> Response:
        """숲·산 원천 항목의 현재 집합(자연휴양림 등). 마지막 성공 수집에 있던 항목만 낸다."""
        spec = DATASETS.get(dataset)
        if spec is None:
            raise HTTPException(status_code=404, detail="Not Found")
        await begin_snapshot(session)
        state = await _state(session, dataset)
        collection = _require_current(_reference_collection(dataset, state), state)
        listed = (await session.execute(
            select(SourceFeature.id, func.length(SourceFeature.geometry_wkb))
            .where(SourceFeature.source == dataset, SourceFeature.retired_at.is_(None),
                   SourceFeature.id > _decode_cursor(cursor))
            .order_by(SourceFeature.id).limit(limit + 1)
        )).all()
        count = _page_length([size or 0 for _, size in listed[:limit]])
        rows = () if not count else (await session.execute(
            select(*_SOURCE_FEATURE_COLUMNS)
            .where(SourceFeature.source == dataset, SourceFeature.retired_at.is_(None),
                   SourceFeature.id.between(listed[0].id, listed[count - 1].id))
            .order_by(SourceFeature.id)
        )).all()
        await end_snapshot(session)
        return await _render(request, session, render_limiter, partial(
            _source_feature_page, spec, collection, rows, len(listed) > count,
        ))

    return router


def _page_length(sizes: Sequence[int]) -> int:
    """도형 크기의 합이 상한을 넘기 전까지의 행 수. 하나가 상한보다 커도 그 하나는 낸다."""
    total = 0
    for index, size in enumerate(sizes):
        total += size
        if index and total > MAX_PAGE_GEOMETRY_BYTES:
            return index
    return len(sizes)


def require_service_access(request: Request, settings: Settings) -> None:
    """서비스 토큰과 실제 접속 주소를 함께 본다."""
    configured = settings.forest_service_export_token or ""
    provided = request.headers.get(SERVICE_TOKEN_HEADER, "")
    if len(configured) < MIN_SERVICE_TOKEN_LENGTH or not constant_time_equal(
        provided.encode(), configured.encode(),
    ) or not _client_allowed(request, settings):
        raise HTTPException(status_code=404, detail="Not Found")


def _client_allowed(request: Request, settings: Settings) -> bool:
    """접속한 peer 주소가 허용 대역 안인가. IPv4-mapped IPv6는 IPv4로 본다."""
    if request.client is None:
        return False
    try:
        address = ipaddress.ip_address(request.client.host)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return peer_in_networks(address, settings.service_export_allowed_client_networks)


def _busy() -> HTTPException:
    """snapshot 잠금 대기(55P03)·본문 구성 slot 대기 초과. 수 초 안에 풀린다(`EXPORT_BUSY`)."""
    return unavailable(ProblemCode.EXPORT_BUSY, "내보내기가 잠시 혼잡합니다. 잠시 후 다시 요청하세요.",
                       retry_after=BUSY_RETRY_AFTER_SECONDS)


def _timed_out() -> HTTPException:
    """snapshot 문장 상한(57014)·요청 전체 상한 초과(`EXPORT_PREPARE_TIMEOUT`)."""
    return unavailable(ProblemCode.EXPORT_PREPARE_TIMEOUT,
                       "내보내기 응답 준비 시간이 초과되었습니다. 잠시 후 다시 요청하세요.",
                       retry_after=TIMEOUT_RETRY_AFTER_SECONDS)


def bounded(handler: Callable[..., Awaitable[Response]]) -> Callable[..., Awaitable[Response]]:
    """T1 handler 전체에 `REQUEST_DEADLINE_SECONDS`를 두고, snapshot 상한 초과를 원인 불명 500 대신 503으로 낸다.

    - 요청 전체 상한 초과 → 503 `Retry-After` 60. 진행 중인 SQL은 취소되고 연결은 `get_db`가 닫는다.
    - 55P03(`lock_timeout`, 예: migration의 AccessExclusive 대기) → 503 `Retry-After` 10.
    - 57014(`statement_timeout`) → 503 `Retry-After` 60.
    그 밖의 오류(이 deadline이 아닌 `TimeoutError` 포함)는 예전 그대로 올린다.
    """
    @wraps(handler)
    async def within_deadline(*args: Any, **kwargs: Any) -> Response:
        deadline = asyncio.timeout(REQUEST_DEADLINE_SECONDS)
        try:
            async with deadline:
                return await handler(*args, **kwargs)
        except TimeoutError as exc:
            if not deadline.expired():
                raise
            raise _timed_out() from exc
        except DBAPIError as exc:
            info = pg_error_info(exc)
            if info is not None and info.sqlstate == LOCK_NOT_AVAILABLE:
                raise _busy() from exc
            if info is not None and info.sqlstate == QUERY_CANCELED:
                raise _timed_out() from exc
            raise
    return within_deadline


async def end_snapshot(session: AsyncSession) -> None:
    """마지막 SQL 뒤 읽기 snapshot을 닫아 pool 연결을 돌려준다.

    읽기 전용이라 rollback이다. rollback은 세션의 ORM 객체(`state`)를 만료시키므로 이 뒤에는 ORM 속성을
    읽지 않는다 — 만료된 속성을 읽으면 async lazy load가 `MissingGreenlet`을 낸다. 데이터 행은 Core `Row`,
    상태는 미리 만든 `ExportCollectionState`·datetime으로 넘긴다.

    행은 이미 모두 읽었으므로 rollback이 연결 오류로 실패해도 페이지는 낸다. 그 연결은 pool로 돌리지 않고
    버린다(`invalidate`).
    """
    try:
        await session.rollback()
    except (DBAPIError, OSError) as exc:
        logger.warning("T1 export snapshot rollback failed; invalidating connection: %s", type(exc).__name__)
        await session.invalidate()


async def begin_snapshot(session: AsyncSession) -> None:
    """상태 행과 데이터 행을 한 snapshot에서 읽도록 트랜잭션을 REPEATABLE READ READ ONLY로 연다.

    첫 문장 전에 불러야 한다. 연결이 pool로 돌아갈 때 SQLAlchemy가 격리 수준과 READ ONLY를 되돌리고,
    transaction 범위 설정(`set_config(..., true)` = `SET LOCAL`)은 transaction과 함께 사라진다.
    두 상한은 한 왕복으로 건다 — 이 SELECT가 RR snapshot을 잡지만 상태·데이터 행은 그 뒤 같은 snapshot에서 읽는다.
    """
    if session.bind.dialect.name == "postgresql":
        await session.connection(execution_options={
            "isolation_level": "REPEATABLE READ", "postgresql_readonly": True,
        })
        await session.execute(select(
            func.set_config("statement_timeout", SNAPSHOT_STATEMENT_TIMEOUT, True),
            func.set_config("lock_timeout", SNAPSHOT_LOCK_TIMEOUT, True),
        ))


def _require_current(
    collection: ExportCollectionState, state: ForestCollectionState | None,
) -> ExportCollectionState:
    """집합을 낼 수 없으면(이력 없음·`failed`·`stale`) 503 — 소비자가 빈·낡은 집합을 삭제로 읽지 않게.

    이력 없음은 `EXPORT_NO_HISTORY`, 그 밖은 `EXPORT_SOURCE_NOT_CURRENT`다. 후자의 `Retry-After`는 수집 상태로 계산한
    힌트다(진행 중인 수집의 예상 끝, 다음 예정 + 예상 수행 시간, 모르면 1800초 — `source_retry_after_seconds`).
    문구는 예전과 같다.
    """
    detail = f"{collection.source} 수집이 최근에 성공하지 않았습니다."
    if collection.last_applied_at is None:
        raise unavailable(ProblemCode.EXPORT_NO_HISTORY, detail)
    if collection.failed or collection.stale:
        raise unavailable(ProblemCode.EXPORT_SOURCE_NOT_CURRENT, detail, retry_after=source_retry_after_seconds(
            state, EXPECTED_RUN_DURATION, now=now_utc(),
        ))
    return collection


def _decode_cursor(cursor: str | None) -> int:
    if cursor is None:
        return 0
    if not cursor.isascii() or not cursor.isdecimal() or int(cursor) > MAX_CURSOR:
        raise HTTPException(status_code=422, detail="cursor는 이전 응답의 next_cursor를 그대로 보내야 합니다.")
    return int(cursor)


async def _state(session: AsyncSession, source: str) -> ForestCollectionState | None:
    return await session.scalar(select(ForestCollectionState).where(ForestCollectionState.source == source))


def _reference_collection(source: str, state: ForestCollectionState | None) -> ExportCollectionState:
    """참조 데이터는 저장한 집합의 나이로만 판정한다(ADR-013 결정 3). `last_attempt_failed`는 사실만 알린다.

    실패한 시도는 저장 transaction을 되돌리므로 마지막 성공 수집의 집합이 그대로 남는다. 성공이 stale 기준
    안이면 그 집합을 내고(`failed=false`, `last_attempt_failed=true`), 기준을 넘으면 `stale`로 503이다. 읽은 행을 반영하고
    실패로 끝난 수집은 자료가 새것이므로 그 시각부터 센다. 못 읽는 행 하나 때문에 발효 중인 예보가 통째로 사라지면 안 된다.
    """
    applied = serialize_utc(state.last_applied_at) if state and state.last_applied_at else None
    return ExportCollectionState(
        source=source, last_success_at=serialize_utc(state.last_success_at) if state and state.last_success_at else None,
        last_applied_at=applied, partially_unread=bool(state and state.last_partial_at), failed=False,
        stale=applied is None or now_utc() - applied > reference_stale_after(source),
        last_attempt_failed=bool(state and state.last_error),
    )


async def _render(
    request: Request, session: AsyncSession, limiter: CapacityLimiter, build: Callable[[], BaseModel],
) -> Response:
    """`build`(DTO 구성)·JSON 직렬화·gzip을 전용 limiter 아래 worker thread에서 한다.

    호출 전에 `end_snapshot`으로 연결을 반납해 둔다 — `build`는 세션을 쓰지 않는다. `response_model`은
    OpenAPI 문서에 그대로 남고, 본문은 FastAPI 기본 경로(`TypeAdapter.dump_json(by_alias=True)`)와 같은 바이트다.
    gzip은 요청이 받을 때만 level 1이다(Map httpx 기본 `Accept-Encoding: gzip, deflate`). slot 대기는
    `RENDER_QUEUE_TIMEOUT_SECONDS`까지이고, slot을 얻었을 때 소비자가 이미 끊었으면 구성하지 않는다.
    """
    if session.in_transaction():
        raise RuntimeError("T1 export 본문은 읽기 transaction을 닫은 뒤 구성한다")
    compress = accepts_gzip(request.headers.get("accept-encoding", ""))
    queue = asyncio.timeout(RENDER_QUEUE_TIMEOUT_SECONDS)
    try:
        async with queue:
            await limiter.acquire()
    except TimeoutError as exc:
        if not queue.expired():
            raise
        raise _busy() from exc
    try:
        if await request.is_disconnected():
            # 응답을 받을 쪽이 없다. slot과 CPU를 쓰지 않는다(nginx 관례의 499, 본문 없음).
            return Response(status_code=499)
        body, compressed = await to_thread.run_sync(_encode, build, compress)
    finally:
        limiter.release()
    headers = {"Vary": "Accept-Encoding"}
    if compressed:
        headers["Content-Encoding"] = "gzip"
    return Response(body, media_type="application/json", headers=headers)


def _encode(build: Callable[[], BaseModel], compress: bool) -> tuple[bytes, bool]:
    body = _dump(build())
    if compress and len(body) >= GZIP_MIN_BYTES:
        return gzip.compress(body, compresslevel=1, mtime=0), True
    return body, False


def _dump(page: BaseModel) -> bytes:
    """`TypeAdapter(type(page)).dump_json(page, by_alias=True)`와 같은 바이트를 item 묶음 단위로 만든다.

    pydantic-core는 `dump_json` 동안 GIL을 놓지 않는다. 500행(약 1.7MB)을 한 번에 직렬화하면 그동안 worker
    thread가 event loop를 멈추므로, 봉투(`items=[]`)와 item 묶음(`DUMP_GROUP`개)을 따로 직렬화해 한 번의 join으로
    잇는다. JSON 문자열 안의 `"`는 언제나 escape되므로 봉투에서 따옴표 그대로의 `"items":[]`는 key 하나뿐이다.
    그래도 정확히 한 번이 아니면 한 번에 직렬화한다.
    """
    adapter = _adapter(type(page))
    items = getattr(page, "items", None)
    if not items:
        return adapter.dump_json(page, by_alias=True)
    envelope = adapter.dump_json(page.model_copy(update={"items": []}), by_alias=True)
    head, marker, tail = envelope.partition(_ITEMS_MARKER)
    if not marker or _ITEMS_MARKER in tail:
        return adapter.dump_json(page, by_alias=True)
    group = _list_adapter(type(items[0]))
    parts = [head, b'"items":[']
    for start in range(0, len(items), DUMP_GROUP):
        if start:
            parts.append(b",")
        parts.append(group.dump_json(items[start:start + DUMP_GROUP], by_alias=True)[1:-1])
    parts += [b"]", tail]
    return b"".join(parts)


_ITEMS_MARKER = b'"items":[]'


@cache
def _adapter(model: type[BaseModel]) -> TypeAdapter[Any]:
    return TypeAdapter(model)


@cache
def _list_adapter(model: type[BaseModel]) -> TypeAdapter[Any]:
    return TypeAdapter(list[model])  # type: ignore[valid-type]


def _loads(value: str | None) -> Any:
    return None if value is None else json.loads(value)


# 아래 구성 함수는 worker thread에서 돈다. 인자는 닫힌 snapshot에서 꺼낸 Core `Row`·평범한 값뿐이다.

def _source_feature_page(
    spec: SourceDataset, collection: ExportCollectionState, page: Sequence[Any], has_more: bool,
) -> SourceFeatureExportPage:
    return SourceFeatureExportPage(
        generated_at=now_utc(), collection=collection,
        dataset=ExportSourceDataset(
            dataset=spec.key, title=spec.title, provider=spec.provider, entity_type=spec.entity_type,
            kind=spec.kind, category=spec.category, attribution=spec.attribution, source_url=spec.source_url,
            reference_date=spec.reference_date,
            subsets=dict(spec.subsets)),
        items=[ExportSourceFeature(
            source_entity_id=row.source_entity_id, subset=row.subset, name=row.name, latitude=row.latitude, longitude=row.longitude,
            region_name=row.region_name, address=row.address, phone_number=row.phone_number,
            homepage_url=row.homepage_url, operating_status=row.operating_status,
            attributes=_loads(row.attributes_json), revision=row.revision, changed_at=serialize_utc(row.changed_at),
            first_seen_at=serialize_utc(row.first_seen_at), last_seen_at=serialize_utc(row.last_seen_at),
            raw=_loads(row.raw_item_json), raw_payload_hash=row.raw_payload_hash,
            geometry=to_geojson(row.geometry_wkb) if row.geometry_wkb else None,
        ) for row in page],
        next_cursor=str(page[-1].id) if has_more else None, has_more=has_more,
    )
