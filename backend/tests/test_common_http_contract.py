import pytest
from app.core.conditional import matches_export_etag


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, False),
        ("*", True),
        ("W/*", False),
        (' "other", W/* ', False),
        ('W/*, "abc"', True),
        ('W/"abc"', True),
        ('"def", "abc"', True),
        ('W/"ABC"', False),
    ],
)
def test_weak_etag_comparison(value, expected) -> None:
    assert matches_export_etag(value, 'W/"abc"') is expected


def test_common_headers_preserve_public_policy(client) -> None:
    for scheme in ("http", "https"):
        response = client.get("/absent", headers={"x-forwarded-proto": scheme})
        assert response.status_code == 404
        assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "content-security-policy" not in response.headers
        assert ("strict-transport-security" in response.headers) == (scheme == "https")
