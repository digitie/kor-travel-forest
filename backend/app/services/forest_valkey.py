"""현재 상태 게시 행 전용 저장소. 원장 조회와 접근 판정에는 관여하지 않는다."""

import asyncio
import hashlib
import hmac
import time
from contextlib import suppress
from urllib.parse import unquote, urlsplit

from redis.asyncio import Redis
from redis.asyncio.retry import Retry
from redis.backoff import NoBackoff

TTL = 600
MAX_VALUE = 8192
BATCH = 128
MAX_ROWS = 1024


def open_store(settings):
    """설정 오류로 API 기동을 막지 않는다. URL 옵션·원격 호스트는 허용하지 않는다."""
    if not settings.forest_valkey_url:
        return None
    try:
        url = urlsplit(settings.forest_valkey_url.get_secret_value())
        if (url.scheme not in ("redis", "valkey") or url.hostname != "127.0.0.1"
                or url.port != 12404 or url.path not in ("", "/", "/0")
                or url.query or url.fragment or url.username not in (None, "", "default")):
            return None
        password = unquote(url.password or "")
        if settings.forest_valkey_password:
            configured = settings.forest_valkey_password.get_secret_value()
            if password and password != configured:
                return None
            password = configured
        if not password:
            return None
        client = Redis(host=url.hostname, port=url.port, password=password, protocol=2,
                       max_connections=4, socket_connect_timeout=0.05, socket_timeout=0.08,
                       retry=Retry(NoBackoff(), 0))
        return Store(client, password.encode())
    except Exception:
        return None


class Store:
    """서명은 행의 위치와 만료도 묶는다. 값 교체·부분 쓰기·시간 초과는 미스로 처리한다."""

    def __init__(self, client, secret: bytes):
        self.client = client
        self._signing = hmac.digest(secret, b"forest-projection-v1", "sha256")
        self._retry_at = 0.0

    async def aclose(self):
        with suppress(Exception):
            await self.client.aclose()

    @property
    def available(self):
        return time.monotonic() >= self._retry_at

    def key(self, dataset: str, identity: bytes) -> bytes:
        return b"tr:1:" + dataset.encode() + b":" + hashlib.sha256(identity).digest()

    def seal(self, key, body):
        message = (int(time.time()) + TTL).to_bytes(8) + body
        return hmac.digest(self._signing, key + message, "sha256") + message

    def unpack(self, key, value):
        if not isinstance(value, bytes) or not 40 < len(value) <= MAX_VALUE:
            return None
        if not hmac.compare_digest(value[:32], hmac.digest(self._signing, key + value[32:], "sha256")):
            return None
        if not 0 < int.from_bytes(value[32:40]) - time.time() <= TTL:
            return None
        return value[40:]

    async def read(self, keys):
        if not self.available or not 0 < len(keys) <= MAX_ROWS:
            return {}
        hits = {}
        try:
            async with asyncio.timeout(0.15):
                for start in range(0, len(keys), BATCH):
                    chunk = keys[start:start + BATCH]
                    async with self.client.pipeline(transaction=False) as pipe:
                        for key in chunk:
                            pipe.getrange(key, 0, MAX_VALUE)
                        for key, value in zip(chunk, await pipe.execute(), strict=True):
                            if body := self.unpack(key, value):
                                hits[key] = body
        except Exception:
            self._retry_at = time.monotonic() + 5
        return hits

    async def write(self, entries):
        if not self.available or not 0 < len(entries) <= MAX_ROWS:
            return
        try:
            async with asyncio.timeout(0.15):
                items = list(entries.items())
                for start in range(0, len(items), BATCH):
                    async with self.client.pipeline(transaction=False) as pipe:
                        for key, body in items[start:start + BATCH]:
                            if 0 < len(body) <= MAX_VALUE - 40:
                                pipe.set(key, self.seal(key, body), ex=TTL, nx=True)
                        await pipe.execute()
        except Exception:
            self._retry_at = time.monotonic() + 5
