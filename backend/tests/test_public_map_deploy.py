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
    assert re.findall(r"^    location ([^\n]+) \{", api, re.M) == ["= /health", f"~ {allowed.pattern}", "@busy", "/"]
    assert "location / { return 404; }" in api


def test_the_public_container_has_no_secrets_and_its_own_ports():
    service = yaml.load(COMPOSE, Loader=_ComposeLoader)["services"]
    assert list(service) == ["forest-public"]
    public = service["forest-public"]
    environment = public["environment"]
    assert "env_file" not in public and "volumes" not in public and public["read_only"] is True
    # Manager의 포트 표: 7번 자리가 공개 API, 8번 자리가 공개 웹이다.
    assert environment["FOREST_MAP_API_PORT"].endswith(":-12407}") and environment["FOREST_MAP_WEB_PORT"].endswith(":-12408}")
    assert set(environment) == set(re.findall(r"\$\{(FOREST_MAP_\w+)\}", TEMPLATE))
    assert not re.search(r"PASSWORD|SECRET|ADMIN|DATABASE|TOKEN", COMPOSE)
    # 주소는 저장소에 적지 않는다. 없으면 켜지지 않는다.
    assert environment["FOREST_MAP_TRUSTED_PROXY"].startswith("${FOREST_MAP_TRUSTED_PROXY:?")
