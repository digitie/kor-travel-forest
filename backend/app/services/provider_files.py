"""산림청·국립공원공단 자료를 받는 공통 처리. 파일은 공개라 서비스키가 필요 없고, 목록 API는 있어야 한다.

두 라이브러리(`python-krforest-api`, `python-knps-api`)는 파일을 받아 읽는 일을 한 번에 한다. 읽지 못한 파일은 다시 받아도 같으므로
원천 형식 오류(`SourceFileError`)로 바꾼다. 연결과 서버 오류는 그대로 올려 재시도 규칙이 판단하게 한다.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import replace
from typing import Any

import httpx
from knps import KnpsClient
from knps.exceptions import KnpsApiError, KnpsServerError
from knps.openapi import open_api
from krforest import ForestClient
from krforest.catalog import FOREST_GO_FILE_DOWNLOAD_HISTORY_URL, FOREST_GO_FILE_DOWNLOAD_POPUP_URL
from krforest.exceptions import ForestApiError, ForestServerError

from app.core.time_utils import now_utc
from app.services.collection_failures import MissingServiceKeyError, SourceFileError
from app.services.provider_transport import ProviderTransport
from app.services.schema_drift import is_schema_drift_error
from app.services.source_feature_identity import current_sido_name, is_sido_name, normalize_korean_text
from app.services.source_feature_types import KST, FetchContext, Fetched
from app.services.source_rows import Table, settle_repeats

DOWNLOAD_TIMEOUT_SECONDS = 60
#: 파일 하나의 상한. 표 파일은 라이브러리가 막고, 도형 ZIP은 부르는 쪽이 이 값을 준다.
MAX_DOWNLOAD_BYTES = 50 * 1024 * 1024
#: 받은 파일을 읽지 못했거나 자료가 비었다는 라이브러리의 분류.
_FILE_FAILURES = frozenset({"crs", "csv", "empty", "geometry", "no_data", "parse", "too_large", "zip", "zip_bomb"})
logger = logging.getLogger(__name__)


async def _read(context: FetchContext, read: Callable[[], Awaitable[Sequence[Any]]]) -> Fetched:
    async def once() -> Sequence[Any]:
        try:
            return await read()
        except (ForestApiError, KnpsApiError) as exc:
            if is_schema_drift_error(exc) or exc.failure_kind not in _FILE_FAILURES:
                raise
            # 라이브러리 문장에는 받은 값이 들어갈 수 있어 분류만 남긴다.
            raise SourceFileError(f"{context.source}: 파일을 읽지 못했습니다({exc.failure_kind})") from exc

    rows = await context.retry(once)
    return Fetched(rows, {"file_rows": len(rows)})


async def fetch_krforest(
    context: FetchContext, call: Callable[[ForestClient], Awaitable[Sequence[Any]]],
    *, api_key: str | None = None, transport: httpx.AsyncBaseTransport | None = None, max_bytes: int | None = None,
) -> Fetched:
    """키를 주면 목록 API를, 주지 않으면 공개 파일을 읽는 클라이언트로 부른다."""
    async def read() -> Sequence[Any]:
        # 산림청은 파일을 주기 전에 안내 화면과 이력 등록을 거친다. 두 주소의 HTML은 정상 응답이다.
        borrowed = ProviderTransport(
            transport, html_urls=(FOREST_GO_FILE_DOWNLOAD_POPUP_URL, FOREST_GO_FILE_DOWNLOAD_HISTORY_URL), max_bytes=max_bytes)
        client = ForestClient(api_key=api_key, http_transport=borrowed, files_only=api_key is None, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        try:
            return await call(client)
        finally:
            await client.aclose()
            await borrowed.aclose()

    return await _read(context, read)


async def fetch_knps(
    context: FetchContext, call: Callable[[KnpsClient], Awaitable[Sequence[Any]]],
    *, api_key: str | None = None, transport: httpx.AsyncBaseTransport | None = None,
) -> Fetched:
    async def read() -> Sequence[Any]:
        borrowed = ProviderTransport(transport)
        client = KnpsClient(api_key=api_key, http_transport=borrowed, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        try:
            return await call(client)
        finally:
            await client.aclose()
            await borrowed.aclose()

    return await _read(context, read)


def service_key(context: FetchContext) -> str:
    """공공데이터포털 키. 없으면 부르지 않고 키 문제로 끝낸다."""
    key = context.settings.data_go_kr_service_key
    if not key:
        raise MissingServiceKeyError(f"{context.source}: DATA_GO_KR_SERVICE_KEY를 쓸 수 없습니다(없거나 저장한 값을 읽지 못함)")
    return key


class _WholeList:
    """목록 API의 쪽을 모두 이은 것이 한 벌인지 본다.

    쪽을 넘기는 사이 순서가 밀리면 한 행이 겹치고 다른 행이 빠져도 건수는 맞는다. 그래서 번호가 겹치면 처음부터 다시 받는다. 이때는
    쪽 크기를 바꾼다. 늘 같은 자리에서 밀린 것이면 겹치는 번호가 달라지고, 원천이 정말로 번호를 겹쳐 쓰는 것이면 그대로다. 그대로면 저장하고 수를 실행 기록에
    남긴다.
    """

    def __init__(self, source: str, key: str, page_size: int) -> None:
        self.source, self.key, self.page_size = source, key, page_size
        self._sizes = {page_size: max(1, page_size * 7 // 10), max(1, page_size * 7 // 10): page_size}
        self.seen: Counter[Any] | None = None

    def repeats_again(self, rows: Sequence[Mapping[str, Any]]) -> bool:
        """받은 것을 써도 되는가. 처음 겹친 것이면 거짓이다."""
        numbers = Counter(row[self.key] for row in rows if row.get(self.key))
        before, self.seen = self.seen, numbers
        if max(numbers.values(), default=1) == 1 or numbers == before:
            return True
        self.page_size = self._sizes[self.page_size]
        return False

    def table(self, rows: Sequence[Mapping[str, Any]]) -> Fetched:
        settled, repeated = settle_repeats(rows, self.key)
        if any(repeated.values()):
            logger.warning("source_rows_repeated source=%s same=%d different=%d", self.source, *repeated.values())
        return Fetched(Table(settled), {"source_rows": len(rows), **({} if not any(repeated.values()) else repeated)})


async def fetch_knps_rows(
    context: FetchContext, name: str, *, page_size: int = 1000, transport: httpx.AsyncBaseTransport | None = None,
) -> Fetched:
    """국립공원공단 목록 API 하나의 모든 행. 건수가 맞지 않거나 쪽 사이가 밀렸으면 처음부터 다시 받는다."""
    whole = _WholeList(context.source, open_api(name).identity, page_size)

    async def read(client: KnpsClient) -> Sequence[Any]:
        rows = await client.openapi.read_rows(name, page_size=whole.page_size)
        if not whole.repeats_again(rows):
            raise KnpsServerError(f"{name}: 번호가 겹치는 행이 있습니다", endpoint=name, failure_kind="page_mismatch")
        return rows

    return whole.table((await fetch_knps(context, read, api_key=service_key(context), transport=transport)).items)


async def fetch_krforest_rows(
    context: FetchContext, name: str, key: str, *, page_size: int = 100, transport: httpx.AsyncBaseTransport | None = None,
) -> Fetched:
    """산림청 목록 API 하나의 모든 행. `key`는 번호 열이다. 나머지는 `fetch_knps_rows`와 같다."""
    whole = _WholeList(context.source, key, page_size)

    async def read(client: ForestClient) -> Sequence[Any]:
        rows = await client.read_rows(name, page_size=whole.page_size)
        if not whole.repeats_again(rows):
            raise ForestServerError(f"{name}: 번호가 겹치는 행이 있습니다", endpoint=name, failure_kind="page_mismatch")
        return rows

    return whole.table((await fetch_krforest(context, read, api_key=service_key(context), transport=transport)).items)


async def _table(context: FetchContext, fetch: Callable[..., Awaitable[Fetched]], key: str, **options: Any) -> tuple[Table, dict[str, Any]]:
    files: list[Any] = []

    async def read(client: Any) -> Sequence[Any]:
        files[:] = [await client.files.current_file(key)]
        return await client.files.read_table_rows(key, file=files[0])

    rows = (await fetch(context, read, **options)).items
    table = Table(tuple(rows), files[0].reference_date, today=now_utc().astimezone(KST).date())
    return table, {"file_id": files[0].file_id, "file_title": files[0].title, "file_rows": len(rows)}


async def fetch_knps_table(context: FetchContext, key: str, *, transport: httpx.AsyncBaseTransport | None = None) -> Fetched:
    """국립공원공단의 표 파일 하나. 포털에 지금 올라온 파일을 묻고 그 파일을 받는다."""
    return Fetched(*await _table(context, fetch_knps, key, transport=transport))


async def fetch_krforest_table(
    context: FetchContext, key: str, *others: str, transport: httpx.AsyncBaseTransport | None = None,
) -> Fetched:
    """산림 관련 표 파일 하나. `others`는 함께 읽어 값을 더할 파일이다."""
    table, provenance = await _table(context, fetch_krforest, key, transport=transport)
    if not others:
        return Fetched(table, provenance)
    found = [await _table(context, fetch_krforest, other, transport=transport) for other in others]
    return Fetched(replace(table, others=tuple(part for part, _details in found)),
                   {**provenance, "others": {other: details for other, (_part, details) in zip(others, found, strict=True)}})


def sido_of(address: str | None) -> str | None:
    """주소의 첫 낱말이 시도면 지금의 공식 이름. 시군구부터 적은 주소는 짐작하지 않는다."""
    words = (normalize_korean_text(address) or "").split(" ")
    name = current_sido_name(words[0])
    return name if is_sido_name(name) else None
