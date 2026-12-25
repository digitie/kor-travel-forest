"""관리 토큰의 바이트 경계 회귀 검사."""

from types import SimpleNamespace

import pytest

from app.core.admin_headers import SECRET_HEADER
from app.core.ops_console import admin_token_matches, trust_request_id


@pytest.mark.parametrize("token,accepted", [
    ("a" * 31, False),
    ("a" * 32, True),
    ("é" * 15, False),
    ("é" * 16, True),
])
def test_admin_and_request_id_use_the_same_utf8_byte_limit(token: str, accepted: bool) -> None:
    trusted = trust_request_id(SimpleNamespace(forest_admin_write_token=token))
    header = SECRET_HEADER.encode()
    assert admin_token_matches(token, token) is accepted
    assert trusted({"headers": [(header, token.encode("latin-1"))]}) is accepted
    assert not admin_token_matches(token, None)
    assert not admin_token_matches(token, token + " ")
    assert not trusted({"headers": [(b"x-forest-actor", token.encode("latin-1"))]})
    assert not trusted({"headers": [(header, b"wrong"), (header, token.encode("latin-1"))]})

