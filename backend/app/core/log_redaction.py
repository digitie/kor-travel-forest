"""로그에 제공기관 키가 남지 않게 한다. API 서버와 Dagster 실행이 함께 쓴다.

httpx는 요청마다 전체 URL을 INFO로 남긴다. 공공데이터 API는 키를 `serviceKey` query로 받으므로 그 로그가 켜지면 키가 샌다.
라이브러리가 이 로그를 피해 부르더라도(`python-krmount-api`) 여기서 한 번 더 가린다.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from urllib.parse import quote, unquote

from kortravelcommon.ops.redaction import Redactor

from app.services.upstream_errors import SERVICE_KEY_PATTERN

#: 요청 URL을 남기는 logger. logger filter는 자식 logger의 기록에 걸리지 않으므로 이름을 모두 적는다.
HTTP_LOGGERS = ("httpx", "httpcore.connection", "httpcore.http11", "httpcore.http2", "httpcore.proxy", "httpcore.socks")


class AccessRedactor(Redactor):
    """uvicorn의 요청 주소 인자에서 로그인 쿼리를 통째로 제외한다."""

    def redact_text(self, text: str) -> str:
        if text.startswith(("/auth/oauth/google/callback?", "/map-auth/")):
            text = text.partition("?")[0]
        return super().redact_text(text)


def secret_forms(secrets: Iterable[str | None]) -> list[str]:
    """가릴 비밀값의 원문·URL 디코딩형·인코딩형·이중 인코딩형(긴 것부터)."""
    forms: set[str] = set()
    for secret in filter(None, secrets):
        for base in {secret, unquote(secret)}:
            encoded = quote(base, safe="")
            forms.update({base, encoded, quote(encoded, safe="")})
    return sorted(forms, key=len, reverse=True)


def redact(text: str, forms: Iterable[str]) -> str:
    for form in forms:
        text = text.replace(form, "<redacted>")
    return SERVICE_KEY_PATTERN.sub(r"\1<redacted>", text)


class RequestLogRedaction(logging.Filter):
    """기록의 문장을 가린 글로 바꾼다. 어떤 handler보다 먼저 적용된다."""

    def __init__(self, forms: list[str]) -> None:
        super().__init__()
        self._forms = forms

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            record.msg = redact(record.getMessage(), self._forms)
        except Exception:  # noqa: BLE001 — 읽지 못한 문장은 남기지 않는다.
            record.msg = "<unavailable>"
        record.args = None
        return True


def install_request_log_redaction(secrets: Iterable[str | None]) -> None:
    """HTTP 요청 로그에 가림을 건다. 다시 부르면 새 키 목록으로 바꾼다."""
    redaction = RequestLogRedaction(secret_forms(secrets))
    for name in HTTP_LOGGERS:
        target = logging.getLogger(name)
        for existing in [item for item in target.filters if isinstance(item, RequestLogRedaction)]:
            target.removeFilter(existing)
        target.addFilter(redaction)


class _Forward(logging.Handler):
    def __init__(self, emit: Callable[[int, str], None], forms: list[str]) -> None:
        super().__init__(logging.INFO)
        self._emit, self._forms = emit, forms

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._emit(record.levelno, redact(record.getMessage(), self._forms))
        except Exception:  # noqa: BLE001 — 진행 기록의 실패가 수집을 막지 않는다.
            self.handleError(record)


@contextmanager
def forward_logs(names: Iterable[str], emit: Callable[[int, str], None], secrets: Iterable[str | None]) -> Iterator[None]:
    """이 구간 동안 고른 logger의 INFO 이상을 `emit`으로 넘긴다. root와 다른 logger의 수준은 바꾸지 않는다."""
    handler = _Forward(emit, secret_forms(secrets))
    targets = [(target, target.level) for target in map(logging.getLogger, names)]
    for target, _ in targets:
        target.addHandler(handler)
        target.setLevel(logging.INFO)
    try:
        yield
    finally:
        for target, level in targets:
            target.removeHandler(handler)
            target.setLevel(level)
