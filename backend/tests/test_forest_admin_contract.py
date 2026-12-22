import os
import re
from pathlib import Path

import pytest


_BACKEND_ROOT = Path(__file__).resolve().parents[1]
# Docker regression image에는 계약 검증에 필요한 무비밀 admin 파일만 복사한다.
ROOT = (
    _BACKEND_ROOT / "compose-contract"
    if (_BACKEND_ROOT / "compose-contract" / "docker-compose.forest-admin.yml").is_file()
    else Path(__file__).resolve().parents[2]
)


def iter_typescript_sources(root: Path):
    for directory, directories, filenames in os.walk(root):
        directories[:] = [name for name in directories if name not in {"node_modules", ".next"}]
        for filename in filenames:
            if filename.endswith(".ts"):
                yield Path(directory) / filename


def test_forest_admin_uses_shared_project_but_separate_service_scope() -> None:
    compose = (ROOT / "docker-compose.forest-admin.yml").read_text(encoding="utf-8")

    assert "name: kor-travel-forest\n" in compose
    assert compose.count("network_mode: host") == 2
    assert "FOREST_PUBLIC_API_PORT:-12401" in compose
    assert "FOREST_PUBLIC_WEB_PORT:-12405" in compose
    assert "http://127.0.0.1:12402" in compose
    # Dagster는 공용 제어 평면이다(Manager ADR-54) — 공용 webserver의 loopback을 부르고, 옛 전용
    # webserver(14004)와 그 앞의 전용 gateway는 없다.
    assert 'FOREST_DAGSTER_INTERNAL_URL: "${FOREST_DAGSTER_INTERNAL_URL:-http://127.0.0.1:11002}"' in compose
    assert "127.0.0.1:14004" not in compose
    assert "\n  forest-dagster-gateway:" not in compose  # 서비스 정의가 없다(주석의 언급은 무관)
    assert "FOREST_DAGSTER_PORT" not in compose
    assert "project의 host-network UI/gateway 서비스다" in compose


def test_provider_status_and_worker_share_bus_collection_switch() -> None:
    compose = (ROOT / "docker-compose.shared.yml").read_text(encoding="utf-8")
    before_services, services = compose.split("\nservices:\n", 1)
    backend = services.split("  backend:\n", 1)[1].split("  dagster-migrate:\n", 1)[0]
    contract = 'BUS_REFERENCE_COLLECTION_ENABLED: "${BUS_REFERENCE_COLLECTION_ENABLED:-false}"'
    assert contract in before_services
    assert contract in backend


def test_forest_admin_does_not_receive_provider_or_database_credentials() -> None:
    compose = (ROOT / "docker-compose.forest-admin.yml").read_text(encoding="utf-8")
    admin_root = ROOT / "packages/kor-travel-forest-admin/frontend"
    admin_sources = "\n".join(
        source.read_text(encoding="utf-8") for source in iter_typescript_sources(admin_root)
    )

    assert "DATABASE_URL" not in compose
    assert "DATA_GO_KR_SERVICE_KEY" not in compose
    assert "KEX_EX_API_KEY" not in compose
    assert "RUSTFS_SECRET_ACCESS_KEY" not in compose
    assert "DATA_GO_KR_SERVICE_KEY" not in admin_sources
    assert "RUSTFS_SECRET_ACCESS_KEY" not in admin_sources


def test_forest_admin_builds_the_vworld_browser_key_into_the_map_bundle() -> None:
    compose = (ROOT / "docker-compose.forest-admin.yml").read_text(encoding="utf-8")
    dockerfile = (ROOT / "packages/kor-travel-forest-admin/frontend/Dockerfile").read_text(encoding="utf-8")
    package = (ROOT / "packages/kor-travel-forest-admin/frontend/package.json").read_text(encoding="utf-8")
    frontend = ROOT / "packages/kor-travel-forest-admin/frontend"
    map_view = (frontend / "components/forest-map.tsx").read_text(encoding="utf-8")
    gitmodules = (ROOT / ".gitmodules").read_text(encoding="utf-8")

    assert 'NEXT_PUBLIC_VWORLD_API_KEY: "${NEXT_PUBLIC_VWORLD_API_KEY:?' in compose
    assert "ARG NEXT_PUBLIC_VWORLD_API_KEY" in dockerfile
    assert "ENV NEXT_PUBLIC_VWORLD_API_KEY=${NEXT_PUBLIC_VWORLD_API_KEY}" in dockerfile
    # Next.js는 정적 참조만 번들에 넣는다. 지도 엔진·VWorld 타일 protocol·대체 화면은
    # digitie/maplibre-vworld-react(vworld-map-web/core vendor tarball, source는 submodule)가 맡는다.
    assert "process.env.NEXT_PUBLIC_VWORLD_API_KEY" in map_view
    assert 'from "vworld-map-web"' in map_view
    assert "unsupportedTileFallback" in map_view
    assert '"vworld-map-web": "file:vendor/vworld-map-web-1.2.0.tgz"' in package
    assert '"vworld-map-core": "file:vendor/vworld-map-core-1.2.0.tgz"' in package
    assert '"maplibre-gl"' in package
    assert "https://github.com/digitie/maplibre-vworld-react.git" in gitmodules
    assert not (frontend / "lib/vworld-style.ts").exists()
    assert not (frontend / "components/vworld-map.tsx").exists()


def test_forest_gateway_contract_has_bounded_upstreams() -> None:
    api_gateway = (ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text(encoding="utf-8")
    proxy = (ROOT / "packages/kor-travel-forest-admin/frontend/app/api/forest/[...path]/route.ts").read_text(encoding="utf-8")
    upstream = (ROOT / "packages/kor-travel-forest-admin/frontend/lib/upstream.ts").read_text(encoding="utf-8")

    assert "proxy_pass http://127.0.0.1:12402" in api_gateway
    assert "location ~ ^/v1/forest/" in api_gateway
    assert "features/places" in api_gateway
    assert "bus/(terminals|timetable)" in api_gateway
    assert "ports/[^/]+/timetable" in api_gateway
    assert "limit_except GET" in api_gateway
    assert "location / { return 404; }" in api_gateway
    assert "/admin/backups" not in api_gateway
    assert "proxy_set_header Host 127.0.0.1" in api_gateway
    assert "isAllowedForestPath" in upstream
    assert "fetchNoStore" in proxy
    # 옛 전용 Dagster gateway는 공용 plane 합류로 없어졌다. 외부 Dagster UI는 공용 gateway다.
    assert not (ROOT / "deploy/forest-admin/dagster-gateway.conf.template").exists()
    assert not (ROOT / "deploy/forest-admin/Dockerfile.dagster-gateway").exists()


def test_forest_admin_dagster_reads_use_authenticated_ops_bff() -> None:
    frontend = ROOT / "packages/kor-travel-forest-admin/frontend"
    assert not (frontend / "app/api/dagster").exists()
    assert 'readOps<ConsoleDiagnostics>("dagster/diagnostics", signal)' in (frontend / "lib/dagster.ts").read_text()
    assert 'redirect("/ops?view=dagster")' in (frontend / "app/admin/dagster/page.tsx").read_text()
    assert (frontend / "app/api/address-refresh/route.ts").exists()


def test_forest_runtime_forwards_port_guideline_and_timetable_limits() -> None:
    base_compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    shared_compose = (ROOT / "docker-compose.shared.yml").read_text(encoding="utf-8")

    for variable in (
        "PORT_GUIDELINE_COLLECTION_ENABLED",
        "FERRY_TIMETABLE_COLLECTION_ENABLED",
        "FERRY_TIMETABLE_STORAGE_DAYS",
        "FERRY_TIMETABLE_COLLECTION_MAX_PROVIDER_CALLS",
        "FERRY_TIMETABLE_COLLECTION_INTERVAL_SECONDS",
        "FERRY_TIMETABLE_CACHE_SECONDS",
        "FERRY_TIMETABLE_CACHE_MAX_ENTRIES",
        "FERRY_TIMETABLE_MIN_INTERVAL_SECONDS",
        "FERRY_TIMETABLE_MAX_DAYS_AHEAD",
        "BUS_TIMETABLE_CACHE_SECONDS",
        "BUS_TIMETABLE_CACHE_MAX_ENTRIES",
        "BUS_TIMETABLE_MIN_INTERVAL_SECONDS",
    ):
        assert variable in base_compose
        assert variable in shared_compose

    assert "BUS_REFERENCE_COLLECTION_ENABLED" in shared_compose
    assert 'DATA_GO_KR_SERVICE_KEY: "${DATA_GO_KR_SERVICE_KEY:-}"' in shared_compose


def test_admin_password_store_is_always_on() -> None:
    """변경한 비밀번호는 전용 볼륨에 남는다. 공개 웹에는 저장소와 로그인 값을 주지 않는다."""
    import yaml

    compose = yaml.safe_load((ROOT / "docker-compose.forest-admin.yml").read_text(encoding="utf-8"))
    web = compose["services"]["forest-admin-web"]
    # 이름과 경로는 Manager의 `deploy/ui-password` 규칙이다. 환경 파일로 끌 수 없게 값을 고정한다.
    assert web["environment"]["FOREST_UI_PASSWORD_DB"] == "/var/lib/kor-travel/forest-ui/auth/password.sqlite"
    assert web["volumes"] == [{
        "type": "volume", "source": "kor-travel-forest-ui-auth", "target": "/var/lib/kor-travel/forest-ui",
        "volume": {"nocopy": True}}]
    assert compose["volumes"] == {"kor-travel-forest-ui-auth": {}}
    for filename in ("docker-compose.yml", "docker-compose.shared.yml", "docker-compose.forest-public.yml"):
        path = ROOT / filename
        if path.is_file():
            assert "FOREST_UI_PASSWORD" not in path.read_text(encoding="utf-8"), filename


def test_forest_admin_builder_receives_public_dagster_origin() -> None:
    import yaml

    compose = yaml.safe_load((ROOT / "docker-compose.forest-admin.yml").read_text())
    assert "NEXT_PUBLIC_FOREST_DAGSTER_URL" in compose["services"]["forest-admin-web"]["build"]["args"]
    dockerfile = (ROOT / "packages/kor-travel-forest-admin/frontend/Dockerfile").read_text()
    builder = dockerfile.split("FROM dependencies AS builder", 1)[1].split(" AS runner", 1)[0]
    assert "ARG NEXT_PUBLIC_FOREST_DAGSTER_URL" in builder
    assert "ENV NEXT_PUBLIC_FOREST_DAGSTER_URL=${NEXT_PUBLIC_FOREST_DAGSTER_URL}" in builder
    instructions = re.sub(r"\\\r?\n", " ", builder)
    build = re.search(
        r"(?m)^[ \t]*RUN[ \t]+(?:--mount=\S+[ \t]+)*npm[ \t]+run[ \t]+build[ \t]*$",
        instructions,
    )
    assert build is not None, "Next build RUN instruction is missing"
    assert instructions.index("ENV NEXT_PUBLIC_FOREST_DAGSTER_URL") < build.start()


@pytest.mark.parametrize("public_origin", [None, "", "https://dagster-unit.example.invalid"])
def test_forest_admin_compose_renders_public_dagster_origin(public_origin: str | None) -> None:
    """Compose 실효 렌더는 CLI가 있는 호스트 게이트에서 실행한다."""
    import json
    import os
    import shutil
    import subprocess

    if shutil.which("docker") is None:
        pytest.skip("Docker CLI 없는 앱 이미지: 호스트의 Compose 실효 렌더 게이트로 검증")
    env = {
        **os.environ,
        "NEXT_PUBLIC_VWORLD_API_KEY": "unit-browser-key",
        "FOREST_UI_PASSWORD": "unit-password",
        "FOREST_UI_SESSION_SECRET": "unit-session-secret-32-characters",
        "FOREST_UI_PUBLIC_ORIGIN": "https://forest-unit.example.invalid",
    }
    env.pop("NEXT_PUBLIC_FOREST_DAGSTER_URL", None)
    if public_origin is not None:
        env["NEXT_PUBLIC_FOREST_DAGSTER_URL"] = public_origin
    result = subprocess.run(
        ["docker", "compose", "-f", "docker-compose.forest-admin.yml", "config", "--format", "json"],
        cwd=ROOT, env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    services = json.loads(result.stdout)["services"]
    assert services["forest-admin-web"]["build"]["args"]["NEXT_PUBLIC_FOREST_DAGSTER_URL"] == (public_origin or "https://forest-dagster.digitie.mywire.org")


def test_new_station_and_regional_reads_are_public_but_writes_are_not() -> None:
    import re
    template = (ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text()
    pattern = re.search(r"location ~ (\^/v1/forest/[^\n]+) \{", template).group(1)
    for path in ["/v1/forest/fuel/regions", "/v1/forest/rail/stations", "/v1/forest/rail/stations/274/timetable"]:
        assert re.fullmatch(pattern, path), path
    for path in ["/v1/admin/collect", "/v1/forest/rail/stations/0/timetable", "/v1/forest/rail/stations/274/delete"]:
        assert re.fullmatch(pattern, path) is None, path


def test_general_rail_guide_has_a_bounded_read_only_cold_load_route() -> None:
    import re
    template = (ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text()
    pattern = r"^/v1/forest/rail/general/(catalog|stations|timetable|guide)$"
    block = template.split("location ~ " + pattern + " {", 1)[1].split("\n    }", 1)[0]
    assert "limit_except GET { deny all; }" in block and "proxy_read_timeout 60s;" in block
    for operation in ("catalog", "stations", "timetable", "guide"):
        assert re.fullmatch(pattern, f"/v1/forest/rail/general/{operation}")
    for operation in ("collect", "delete", "guide/admin"):
        assert re.fullmatch(pattern, f"/v1/forest/rail/general/{operation}") is None
