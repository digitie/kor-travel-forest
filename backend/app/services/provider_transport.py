"""제공기관 호출에 쓰는 httpx transport. HTTP 200으로 온 HTML 점검 화면을 503으로 바꾼다.

공공데이터포털은 점검 중에 200과 함께 안내 화면을 보낼 때가 있다. 그대로 두면 라이브러리가 "형식이 바뀐 응답"으로 읽어 사람이 고칠
때까지 멈춘다. 503으로 바꾸면 라이브러리와 재시도 규칙이 일시 오류로 다룬다. 정상 응답은 JSON, XML, ZIP뿐이라 HTML은 언제나
기다리던 응답이 아니다. 산림청처럼 파일을 받기 전에 안내 화면을 거치는 주소만 `html_urls`로 알린다. 정상 JSON에도
`Content-Type: text/html`이 붙어 오므로 머리말이 아니라 본문의 앞부분으로 가린다.
"""

from __future__ import annotations

import logging
import re
from collections.abc import AsyncIterator, Collection

import httpx

from app.services.collection_failures import SourceFileError

logger = logging.getLogger(__name__)

#: 판정에 필요한 만큼만 먼저 읽고 그만큼만 본다. 파일 전체를 메모리에 두지 않는다.
_HEAD_BYTES = 1024
#: 주석은 처음 만나는 `-->`에서 끝난다. `.*?`로 쓰면 주석을 나누는 방법이 주석 수만큼 곱으로 늘어 판정이 멈춘다.
_HTML = re.compile(
    rb"(?:\xef\xbb\xbf)?\s*(?:<\?xml[^>]*>\s*)?(?:<!--(?:(?!-->).)*-->\s*)*<(?:!doctype\s+html|html)\b", re.IGNORECASE | re.DOTALL)


class _Rest(httpx.AsyncByteStream):
    """먼저 읽은 앞부분과 나머지를 이어 보낸다."""

    def __init__(self, head: bytes, rest: AsyncIterator[bytes], response: httpx.Response, max_bytes: int | None) -> None:
        self._head, self._rest, self._response, self._max_bytes = head, rest, response, max_bytes

    async def __aiter__(self) -> AsyncIterator[bytes]:
        received = len(self._head)
        yield self._head
        async for chunk in self._rest:
            received += len(chunk)
            if self._max_bytes is not None and received > self._max_bytes:
                raise SourceFileError(f"받는 파일이 {self._max_bytes}바이트보다 큽니다")
            yield chunk

    async def aclose(self) -> None:
        await self._response.aclose()


class ProviderTransport(httpx.AsyncBaseTransport):
    def __init__(self, inner: httpx.AsyncBaseTransport | None = None, *, html_urls: Collection[str] = (),
                 max_bytes: int | None = None) -> None:
        self._inner = inner or httpx.AsyncHTTPTransport()
        self._html_urls = frozenset(html_urls)
        self._max_bytes = max_bytes

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self._inner.handle_async_request(request)
        if response.status_code != 200 or str(request.url.copy_with(query=None)) in self._html_urls:
            return response
        response.request = request
        try:
            chunks, head = response.aiter_bytes(), bytearray()
            async for chunk in chunks:
                head.extend(chunk)
                if len(head) >= _HEAD_BYTES:
                    break
        except BaseException:
            await response.aclose()
            raise
        if _HTML.match(head[:_HEAD_BYTES]):
            await response.aclose()
            # 주소에는 키가 들어 있어 적지 않는다.
            logger.warning("provider_html_page host=%s treated_as=503", request.url.host)
            return httpx.Response(503, request=request)
        # 본문은 이미 압축을 풀었다. 포털은 `Content-Disposition`에 한글 파일 이름을 그대로 넣으므로 받은 바이트를 그대로 옮긴다.
        headers = [(name, value) for name, value in response.headers.raw
                   if name.lower() not in (b"content-encoding", b"content-length", b"transfer-encoding")]
        return httpx.Response(200, headers=headers, stream=_Rest(bytes(head), chunks, response, self._max_bytes),
                              extensions=response.extensions, request=request)

    async def aclose(self) -> None:
        await self._inner.aclose()
