"""산림청·국립공원공단 파일 자료를 받는 공통 처리. 공개 파일이라 서비스키가 필요 없다.

두 라이브러리(`python-krforest-api`, `python-knps-api`)는 파일을 받아 읽는 일을 한 번에 한다. 읽지 못한 파일은 다시 받아도 같으므로
원천 형식 오류(`SourceFileError`)로 바꾼다. 연결과 서버 오류는 그대로 올려 재시도 규칙이 판단하게 한다.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

import httpx
from knps import KnpsClient
from knps.exceptions import KnpsApiError
from krforest import ForestClient
from krforest.catalog import FOREST_GO_FILE_DOWNLOAD_HISTORY_URL, FOREST_GO_FILE_DOWNLOAD_POPUP_URL
from krforest.exceptions import ForestApiError

from app.services.collection_failures import SourceFileError
from app.services.provider_transport import ProviderTransport
from app.services.schema_drift import is_schema_drift_error
from app.services.source_feature_identity import current_sido_name, is_sido_name, normalize_korean_text
from app.services.source_feature_types import FetchContext, Fetched

DOWNLOAD_TIMEOUT_SECONDS = 60
#: 받은 파일을 읽지 못했거나 자료가 비었다는 라이브러리의 분류.
_FILE_FAILURES = frozenset({"crs", "csv", "empty", "geometry", "no_data", "parse", "zip", "zip_bomb"})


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
    *, transport: httpx.AsyncBaseTransport | None = None,
) -> Fetched:
    async def read() -> Sequence[Any]:
        # 산림청은 파일을 주기 전에 안내 화면과 이력 등록을 거친다. 두 주소의 HTML은 정상 응답이다.
        borrowed = ProviderTransport(
            transport, html_urls=(FOREST_GO_FILE_DOWNLOAD_POPUP_URL, FOREST_GO_FILE_DOWNLOAD_HISTORY_URL))
        client = ForestClient(http_transport=borrowed, files_only=True, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        try:
            return await call(client)
        finally:
            await client.aclose()
            await borrowed.aclose()

    return await _read(context, read)


async def fetch_knps(
    context: FetchContext, call: Callable[[KnpsClient], Awaitable[Sequence[Any]]],
    *, transport: httpx.AsyncBaseTransport | None = None,
) -> Fetched:
    async def read() -> Sequence[Any]:
        borrowed = ProviderTransport(transport)
        client = KnpsClient(http_transport=borrowed, timeout=DOWNLOAD_TIMEOUT_SECONDS)
        try:
            return await call(client)
        finally:
            await client.aclose()
            await borrowed.aclose()

    return await _read(context, read)


def sido_of(address: str | None) -> str | None:
    """주소의 첫 낱말이 시도면 지금의 공식 이름. 시군구부터 적은 주소는 짐작하지 않는다."""
    words = (normalize_korean_text(address) or "").split(" ")
    name = current_sido_name(words[0])
    return name if is_sido_name(name) else None
