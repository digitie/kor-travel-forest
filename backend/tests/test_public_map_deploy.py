"""공개 지도 배포 계약. 실제 nginx 동작은 `scripts/gateway-probe.py`가 확인한다."""
import re

import yaml
from test_dagster_healthcheck_contract import ROOT, _ComposeLoader

from app.main import create_app

TEMPLATE = (ROOT / "deploy/forest-public/nginx.conf.template").read_text(encoding="utf-8")
COMPOSE = (ROOT / "docker-compose.forest-public.yml").read_text(encoding="utf-8")


def test_the_gateway_opens_exactly_the_public_routes(test_settings):
    allowed = re.compile(re.search(r"location ~ (\^/v1/public/\S+) \{", TEMPLATE).group(1))
    routes = {path for path, methods in create_app(test_settings).openapi()["paths"].items() if "get" in methods}
    sample = {path: re.sub(r"\{\w+\}", "0a1b2c3d-0000-4000-8000-000000000000", path) for path in routes}
    public = {path for path in routes if path.startswith("/v1/public/")}
    assert {path for path in routes if allowed.match(sample[path])} == public != set()
    web, api = TEMPLATE.split("listen 0.0.0.0:${FOREST_MAP_API_PORT};")
    assert re.findall(r"^    location ([^\n]+) \{", api, re.MULTILINE) == [
        "= /health", "= /auth/oauth/google/callback", "= /_forest_check", f"~ {allowed.pattern}", "@identity_unavailable", "@forest_data",
        "@busy", "@bad_gateway", "@gateway_timeout", "@not_found", "@method_not_allowed", "/",
    ]
    assert "location / { return 404; }" in api
    assert "location ~ ^/map-auth/forest/(start|exchange|session|logout)$" in web
    assert re.findall(r"proxy_pass (\S+);", web) == [
        "http://127.0.0.1:12402", "http://127.0.0.1:${FOREST_MAP_API_PORT}",
    ]
    assert re.findall(r"proxy_pass (\S+);", api) == [
        "http://127.0.0.1:12402/auth/oauth/google/callback",
        "http://127.0.0.1:12402/map-auth/forest/check", "http://127.0.0.1:12402",
    ]
    check = api.split("location = /_forest_check {")[1].split("\n    }")[0]
    assert "internal;" in check and "proxy_pass http://127.0.0.1:12402/map-auth/forest/check;" in check
    route = api.split(f"location ~ {allowed.pattern} {{")[1].split("\n    }")[0]
    assert "auth_request /_forest_check;" in route
    assert "auth_request_set $forest_status $upstream_status;" in route
    assert 'try_files "" @forest_data;' in route
    data = api.split("location @forest_data {")[1].split("\n    }")[0]
    assert "if ($forest_status != 204) { return 500; }" in data
    assert "proxy_pass http://127.0.0.1:12402;" in data
    assert api.count("@forest_data") == 2
    for name in re.findall(r"^    location (@\w+) \{", api, re.MULTILINE):
        if name != "@forest_data":
            assert re.search(rf"error_page (?:\d+ )+= {name};", api)


def test_public_container_only_has_dedicated_read_credential_and_own_ports():
    service = yaml.load(COMPOSE, Loader=_ComposeLoader)["services"]
    assert list(service) == ["forest-public"]
    public = service["forest-public"]
    environment = public["environment"]
    assert "env_file" not in public and "volumes" not in public and public["read_only"] is True
    assert public["cap_drop"] == ["ALL"] and "\nUSER 101:101" in (ROOT / "deploy/forest-public/Dockerfile").read_text(encoding="utf-8")
    assert all(mount.endswith(":uid=101,gid=101") for mount in public["tmpfs"])
    # 웹과 API 가운데 하나만 죽어도 알 수 있어야 한다.
    probe = public["healthcheck"]["test"]
    assert "--fail-early" in probe and re.search(r"WEB_PORT\S+/$", probe[-2]) and re.search(r"API_PORT\S+/health$", probe[-1])
    # Manager의 포트 표: 7번 자리가 공개 API, 8번 자리가 공개 웹이다.
    assert environment["FOREST_MAP_API_PORT"].endswith(":-12407}") and environment["FOREST_MAP_WEB_PORT"].endswith(":-12408}")
    assert set(environment) == set(re.findall(r"\$\{(FOREST_MAP_\w+)\}", TEMPLATE))
    assert "FOREST_MAP_AUTH_" not in COMPOSE
    assert not re.search(r"PASSWORD|SECRET|ADMIN|DATABASE|TOKEN", COMPOSE)
    # 주소는 저장소에 적지 않는다. 없으면 켜지지 않는다.
    assert environment["FOREST_MAP_TRUSTED_PROXY"].startswith("${FOREST_MAP_TRUSTED_PROXY:?")


def test_gateway_credential_is_bound_to_verified_status():
    environment = yaml.load(COMPOSE, Loader=_ComposeLoader)["services"]["forest-public"]["environment"]
    assert not re.search("CREDENTIAL", COMPOSE.replace("FOREST_MAP_READ_CREDENTIAL", ""))
    assert environment["FOREST_MAP_READ_CREDENTIAL"].startswith("${FOREST_MAP_READ_CREDENTIAL:?")
    before, data = TEMPLATE.split("    location @forest_data {")
    assert "proxy_pass_request_headers off;" in before.split("# API.")[1]
    assert "FOREST_MAP_READ_CREDENTIAL" not in before
    directive = 'proxy_set_header X-Kor-Travel-Forest-Map-Token "${FOREST_MAP_READ_CREDENTIAL}";'
    assert TEMPLATE.count("FOREST_MAP_READ_CREDENTIAL") == 1
    assert data.index("if ($forest_status != 204)") < data.index(directive) < data.index("proxy_pass ")


def test_only_backend_receives_forest_login_settings():
    keys = {"FOREST_MAP_AUTH_" + suffix for suffix in (
        "DATABASE_URL", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "PKCE_SECRET", "DOMAIN")}
    for file in ("docker-compose.yml", "docker-compose.shared.yml", "docker-compose.live.yml"):
        services = yaml.load((ROOT / file).read_text(), Loader=_ComposeLoader)["services"]
        for name, service in services.items():
            present = keys.intersection(service.get("environment", {}))
            assert present == (keys if name == "backend" else set())


def test_missing_login_settings_close_only_login(test_settings, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.delenv("FOREST_MAP_AUTH_DATABASE_URL", raising=False)
    app = create_app(test_settings)
    paths = app.openapi()["paths"]
    assert not any(path.startswith(("/map-auth/", "/auth/")) for path in paths)
    with TestClient(app) as client:
        for path in ("/map-auth/forest/session", "/auth/oauth/google/callback?state=map.forest." + "A" * 43):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 503
            assert "no-store" in response.headers["cache-control"]
        assert client.get("/map-auth/ev/session").status_code == 401
        assert client.get("/health").status_code == 200
