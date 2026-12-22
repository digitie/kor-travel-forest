def test_common_headers_preserve_public_policy(client) -> None:
    for scheme in ("http", "https"):
        response = client.get("/absent", headers={"x-forwarded-proto": scheme})
        assert response.status_code == 404
        assert response.headers["permissions-policy"] == "camera=(), microphone=(), geolocation=()"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert "content-security-policy" not in response.headers
        assert ("strict-transport-security" in response.headers) == (scheme == "https")
