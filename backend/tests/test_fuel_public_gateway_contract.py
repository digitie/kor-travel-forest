"""fuel 공개 쌍의 좁은 경로·method·고정 upstream과 compose 분리를 검증한다."""

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
if not (ROOT / "docker-compose.forest-public.yml").is_file():
    ROOT = Path("/app/compose-contract")
KIND_QUERY_CASES = [
    ("kinds=fuel_station", 422),
    ("kind=fuel_station", 200),
    ("kind=rail_station", 200),
    ("kind=fuel_station&kind=rail_station", 200),
    ("%6bind=rail_station", 200),
    ("kind=rail_station%26kind%3Dferry_port", 200),
    ("kinds=rail_station", 422),
    ("%6bind%73=rail_station", 422),
    ("kind=fuel_station&kinds=", 422),
    ("kinds=rail_station&kinds=fuel_station", 422),
    ("KiNd=rail_station", 200),
    ("kind=rail_station;kind=ferry_port", 200),
]


def test_fuel_compose_is_separate_two_role_reader_without_database_or_secrets():
    config = yaml.safe_load((ROOT / "docker-compose.forest-public.yml").read_text())
    assert config["name"] == "kor-travel-forest-public"
    services = config["services"]
    assert set(services) == {"forest-public-api-gateway", "forest-public-web"}
    assert all(service["network_mode"] == "host" for service in services.values())
    assert all("env_file" not in service and "volumes" not in service for service in services.values())
    gateway, web = services["forest-public-api-gateway"], services["forest-public-web"]
    assert set(gateway["environment"]) == {"FOREST_PUBLIC_APP_API_PORT"}
    assert gateway["environment"]["FOREST_PUBLIC_APP_API_PORT"].endswith(":-12307}")
    assert web["environment"]["FOREST_UI_MODE"] == "public"
    assert web["environment"]["BACKEND_INTERNAL_URL"].startswith("http://127.0.0.1:")
    assert web["environment"]["BACKEND_INTERNAL_URL"].endswith(":-12307}")
    assert web["environment"]["FOREST_PUBLIC_APP_WEB_PORT"].endswith(":-12308}")
    assert not any(
        name in service["environment"]
        for service in services.values()
        for name in ["DATABASE_URL", "DAGSTER_HOME", "FOREST_UI_PASSWORD", "FOREST_UI_SESSION_SECRET"]
    )
    assert gateway["build"]["dockerfile"] == "deploy/forest-public/Dockerfile.gateway"
    assert web["build"]["dockerfile"] == "packages/kor-travel-forest-admin/frontend/Dockerfile"


def test_gateway_uses_fixed_fuel_alias_and_rejects_other_readers_and_credentials():
    text = (ROOT / "deploy/forest-public/api-gateway.conf.template").read_text()
    assert "location = /v1/forest/fuel/places" in text
    # kind와 판정한 limit을 마지막에 붙여 Starlette의 마지막 값 규칙으로 고정한다.
    assert ("http://127.0.0.1:12302/v1/forest/features/places?$args&kind=fuel_station"
            "&limit=$fuel_places_limit;") in text
    assert "proxy_method GET;" in text
    assert "proxy_set_header Host 127.0.0.1;" in text
    assert 'proxy_set_header Authorization "";' in text
    assert 'proxy_set_header Cookie "";' in text
    assert 'proxy_set_header X-Forwarded-For "";' in text
    assert "proxy_hide_header Set-Cookie;" in text
    assert "location / { return 404; }" in text
    assert "if ($fuel_read_method = 0) { return 405; }" in text
    assert text.count("proxy_pass ") == 5
    assert "stations/[1-9][0-9]*/price-history" in text
    assert "|price-distribution|" in text
    assert "|statistics|price-distribution|" in text
    # 장기 추이는 동시 상한이 있는 정확 일치 location이다(정규식에서 뺐다).
    assert "location = /v1/forest/fuel/statistics/history {" in text and "statistics/history|" not in text
    assert "|nearby|" not in text
    assert "|area-catalog|" in text
    assert "regions" not in text and "/mcp" not in text and "/exports/" not in text
    assert "$arg_zoom" not in text and "zoom=" not in text


def test_public_cors_is_exact_and_preflight_never_reaches_upstream():
    text = (ROOT / "deploy/forest-public/api-gateway.conf.template").read_text()
    assert '"https://forest-public.digitie.mywire.org" "https://forest-public.digitie.mywire.org";' in text
    assert '"OPTIONS:https://forest-public.digitie.mywire.org:GET" 1;' in text
    assert '"OPTIONS:https://forest-public.digitie.mywire.org:HEAD" 1;' in text
    assert "~^OPTIONS: 2;" in text
    assert text.count("if ($fuel_preflight = 1) { return 204; }") == 4
    assert text.count("if ($fuel_preflight = 2) { return 403; }") == 4
    assert "add_header Access-Control-Allow-Credentials" not in text
    assert 'add_header Access-Control-Allow-Origin "*"' not in text
    # 장소 지도 429·504의 Retry-After를 다른 출처 화면도 읽어 재조회 시각을 정한다.
    # X-Limit-Applied(places 200에 backend가 붙이는 적용 limit)도 다른 출처 화면이 읽는다.
    assert 'add_header Access-Control-Expose-Headers "ETag, Retry-After, X-Limit-Applied" always;' in text
    assert "proxy_hide_header Access-Control-Expose-Headers;" in text


def test_fuel_gateway_image_has_no_python_or_migration_role():
    text = (ROOT / "deploy/forest-public/Dockerfile.gateway").read_text()
    # common 권장안 nginx 안정 줄 + multi-arch index digest. scripts/gateway-probe.py NGINX_IMAGE와 같은 값이다.
    froms = [line for line in text.splitlines() if line.startswith("FROM ")]
    assert froms == ["FROM nginx:1.30-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce"]
    assert "org.opencontainers.image.revision=$RELEASE_SHA" in text
    assert "COPY --chmod=0644 deploy/forest-public/api-gateway.conf.template" in text
    assert "RUN " not in text and "uvicorn" not in text and "alembic" not in text


def test_nearby_gateway_accepts_only_the_bounded_body_reader():
    text = (ROOT / "deploy/forest-public/api-gateway.conf.template").read_text()
    assert '"POST:/v1/forest/fuel/nearby" 1;' in text
    block = text.split("location = /v1/forest/fuel/nearby {", 1)[1].split("\n    }", 1)[0]
    for directive in ('if ($request_method != POST) { return 405; }', 'if ($args != "") { return 400; }',
                      'client_max_body_size 1k;', 'proxy_method POST;', 'limit_conn fuel_nearby 2;',
                      'limit_conn_status 429;', 'error_page 429 = @fuel_nearby_busy;',
                      'proxy_pass http://127.0.0.1:12302/v1/forest/fuel/nearby;'):
        assert directive in block
    assert "limit_conn_zone $server_port zone=fuel_nearby:1m;" in text
