"""관리 화면의 서버가 싣는 헤더의 이름(규약 M8.1).

`X-Kor-Travel-Forest-…`가 정본이고 옛 `X-Forest-Admin-…`도 받는다. 앱의 나머지는 정본 이름만 읽는다. 옛 이름은 가장 바깥에서 정본으로 바꾼다.
하나만 와도 되지만, 함께 온 두 값이 다르면 관리 헤더가 하나도 없는 요청으로 다룬다.
"""

from __future__ import annotations

from typing import Any

from kortravelcommon.admin_roles import actor_header_name, roles_header_name

APP_ID = "Kor-Travel-Forest"
SECRET_HEADER = f"X-{APP_ID}-Admin-Proxy-Secret".lower()
ACTOR_HEADER = actor_header_name(APP_ID).lower()
#: 바꾼 기록에 보일 계정 이름(URL 인코딩). 주체 헤더는 해시라 이름을 알 수 없다. 권한 판단에는 쓰지 않는다.
ACTOR_NAME_HEADER = f"{ACTOR_HEADER}-name"
ROLES_HEADER = roles_header_name(APP_ID).lower()
#: 옛 이름 → 정본.
LEGACY_NAMES = {
    "x-forest-admin-token": SECRET_HEADER,
    "x-forest-admin-actor": ACTOR_HEADER,
    "x-forest-admin-actor-name": ACTOR_NAME_HEADER,
    "x-forest-admin-roles": ROLES_HEADER,
}
_CANONICAL = {name.encode(): canonical.encode()
              for legacy, canonical in LEGACY_NAMES.items() for name in (legacy, canonical)}

type Headers = list[tuple[bytes, bytes]]


def canonical_headers(headers: Headers) -> Headers:
    """관리 헤더를 정본 이름 하나로 모은다. 같은 뜻의 값이 서로 다르면 관리 헤더를 모두 뺀다."""
    found: dict[bytes, set[bytes]] = {}
    rest: Headers = []
    for name, value in headers:
        if canonical := _CANONICAL.get(name.lower()):
            found.setdefault(canonical, set()).add(value)
        else:
            rest.append((name, value))
    if not found:
        return headers
    if any(len(values) > 1 for values in found.values()):
        return rest
    return rest + [(name, value) for name, values in found.items() for value in values]


class AdminHeaderMiddleware:
    """가장 바깥에 둔다. 요청 번호를 믿을지도 이 헤더로 정한다."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] in {"http", "websocket"}:
            if any(name.lower() in _CANONICAL for name, _ in scope.get("headers", [])):
                scope.setdefault("state", {})["admin_headers_present"] = True
            scope = {**scope, "headers": canonical_headers(list(scope.get("headers") or []))}
        await self.app(scope, receive, send)
