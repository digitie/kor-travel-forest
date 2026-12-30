"""공개 지도 배포 계약. 실제 nginx 동작은 `scripts/gateway-probe.py`가 확인한다."""
import re

from app.main import create_app
from test_dagster_healthcheck_contract import ROOT, _ComposeLoader

import yaml

TEMPLATE = (ROOT / "deploy/forest-public/nginx.conf.template").read_text(encoding="utf-8")
COMPOSE = (ROOT / "docker-compose.forest-public.yml").read_text(encoding="utf-8")


def test_the_gateway_opens_exactly_the_public_routes(test_settings):
    allowed = re.compile(re.search(r"location ~ (\^/v1/public/\S+) \{", TEMPLATE).group(1))
    routes = {path for path, methods in create_app(test_settings).openapi()["paths"].items() if "get" in methods}
    sample = {path: re.sub(r"\{\w+\}", "0a1b2c3d-0000-4000-8000-000000000000", path) for path in routes}
    public = {path for path in routes if path.startswith("/v1/public/")}
    assert {path for path in routes if allowed.match(sample[path])} == public != set()
    api = TEMPLATE.split("FOREST_MAP_API_PORT};", 1)[1]
    assert re.findall(r"^    location ([^\n]+) \{", api, re.M) == ["= /health", f"~ {allowed.pattern}", "@busy", "@bad_gateway", "@gateway_timeout", "@not_found", "@method_not_allowed", "/"]
    assert "location / { return 404; }" in api
    # `@`로 시작하는 것은 error_page만 부른다. 새 오류 답이 백엔드로 이어지는 길이 되지 않는다.
    assert api.count("proxy_pass ") == 1
    for name in re.findall(r"^    location (@\w+) \{", api, re.M):
        assert re.search(rf"error_page \d+ = {name};", api)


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
    assert not re.search(r"PASSWORD|SECRET|ADMIN|DATABASE|TOKEN", COMPOSE)
    # 주소는 저장소에 적지 않는다. 없으면 켜지지 않는다.
    assert environment["FOREST_MAP_TRUSTED_PROXY"].startswith("${FOREST_MAP_TRUSTED_PROXY:?")


def test_gateway_credential_is_bound_to_verified_status():
    environment = yaml.load(COMPOSE, Loader=_ComposeLoader)["services"]["forest-public"]["environment"]
    assert not re.search("CREDENTIAL", COMPOSE.replace("FOREST_MAP_READ_CREDENTIAL", ""))
    assert environment["FOREST_MAP_READ_CREDENTIAL"].startswith("${FOREST_MAP_READ_CREDENTIAL:?")
    assert 'default "unverified";' in TEMPLATE and '204 "${FOREST_MAP_READ_CREDENTIAL}";' in TEMPLATE
    assert "proxy_set_header X-Kor-Travel-Forest-Map-Token $forest_read_credential;" in TEMPLATE
