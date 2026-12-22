"""관리 토큰의 바이트 경계와 실제 피어 판정 회귀 검사."""

from types import SimpleNamespace

import pytest

from app.core.ops_console import admin_token_matches, trust_request_id
from app.services.place_map_admission import ADMIN, PUBLIC, PlaceMapGate, admin_lane_proof


@pytest.mark.parametrize("token,accepted", [
    ("a" * 31, False),
    ("a" * 32, True),
    ("é" * 15, False),
    ("é" * 16, True),
])
def test_admin_and_request_id_use_the_same_utf8_byte_limit(token: str, accepted: bool) -> None:
    trusted = trust_request_id(SimpleNamespace(forest_admin_write_token=token))
    header = b"X-Forest-Admin-Token"
    assert admin_token_matches(token, token) is accepted
    assert trusted({"headers": [(header, token.encode("latin-1"))]}) is accepted
    assert not admin_token_matches(token, None)
    assert not admin_token_matches(token, token + " ")
    assert not trusted({"headers": [(b"x-forest-actor", token.encode("latin-1"))]})
    assert not trusted({"headers": [(header, b"wrong"), (header, token.encode("latin-1"))]})


def test_admin_lane_checks_direct_loopback_and_preserves_empty_forwarding_markers() -> None:
    token = "é" * 16
    proof = admin_lane_proof(token)
    assert proof is not None
    gate = PlaceMapGate(admin_token=token)
    headers = {"x-forest-places-lane": proof.decode("ascii")}
    assert gate.lane_for(headers, "127.0.0.2") == ADMIN
    assert gate.lane_for(headers, "::1") == ADMIN
    assert gate.lane_for(headers, "127.0.0.1:80") == PUBLIC
    for name in ("forwarded", "x-forwarded-for", "x-forest-listener"):
        assert gate.lane_for({**headers, name: ""}, "::1") == PUBLIC
