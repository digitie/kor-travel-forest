"""제공기관 오류를 비밀값 없이 한 줄로 바꾼다. 수집, 로그, 실행 기록이 함께 쓴다."""

from __future__ import annotations

import re

import httpx

SERVICE_KEY_PATTERN = re.compile(r"(serviceKey=)[^&'\"\s]+", re.IGNORECASE)


def sanitize_upstream_error(error: Exception | str, service_key: str | None) -> str:
    if isinstance(error, httpx.HTTPStatusError):
        response = error.response
        body = sanitize_upstream_error(response.text, service_key) if response is not None else ""
        if body:
            return f"HTTP {response.status_code}: {body}"
        if response is not None:
            return f"HTTP {response.status_code}"

    message = str(error).strip() or error.__class__.__name__
    if service_key:
        message = message.replace(service_key, "<redacted>")
    message = SERVICE_KEY_PATTERN.sub(r"\1<redacted>", message)
    return " ".join(message.split())
