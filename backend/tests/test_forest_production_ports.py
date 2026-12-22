"""Odroid 실제 포트와 공식 배포·gateway·관리 UI의 단일 계약."""
import re
from pathlib import Path

from test_dagster_healthcheck_contract import ROOT, _ComposeLoader
import yaml

BACKEND = Path(__file__).resolve().parents[1]
SCRIPTS = BACKEND / "scripts" if (BACKEND / "scripts").is_dir() else ROOT / "scripts"


def test_prod_deployment_and_env_use_current_backend_and_frontend_ports():
    remote = (SCRIPTS / "deploy-prod-remote.sh").read_text()
    env = (ROOT / ".env.prod.example").read_text()
    assert "require_exact PUBLIC_API_PORT 12302" in remote
    assert "require_exact PUBLIC_WEB_PORT 12303" in remote
    assert "require_exact BACKEND_INTERNAL_URL http://127.0.0.1:12302" in remote
    assert "PUBLIC_API_PORT=12302" in env
    assert "PUBLIC_WEB_PORT=12303" in env
    assert "FOREST_API_INTERNAL_URL=http://127.0.0.1:12302" in env


def _env_values(text: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for line in text.splitlines():
        if line and not line.startswith("#") and "=" in line:
            key, _, value = line.partition("=")
            values[key] = value
    return values


def test_env_example_satisfies_every_remote_require_exact():
    """`deploy-prod.sh`가 복사하라고 안내하는 예시가 원격 배포의 정확 일치 검사를 모두 통과한다."""
    remote = (SCRIPTS / "deploy-prod-remote.sh").read_text()
    required = re.findall(r"^require_exact (\w+) (\S+)$", remote, re.MULTILINE)
    assert len(required) >= 10, required  # 파서가 스크립트 모양을 놓치면 아무것도 재지 않는다.
    env = _env_values((ROOT / ".env.prod.example").read_text())
    mismatched = {name: (env.get(name), value) for name, value in required if env.get(name) != value}
    assert not mismatched, mismatched
    assert env.get("SCHEDULER_SAFETY_BUFFER_SECONDS") == "120"
    assert env.get("NEXT_PUBLIC_API_BASE_URL") == ""


def test_operational_tools_do_not_default_to_the_retired_api_port():
    """#90 이후 API는 12302다. 운영 스크립트와 관리 UI 서버 코드의 기본값이 옛 14001로 가지 않는다."""
    admin = ROOT / "packages/kor-travel-forest-admin/frontend"
    sources = [*SCRIPTS.rglob("*"), *(admin / "lib").rglob("*"), *(admin / "app").rglob("*")]
    scanned = [path for path in sources if path.is_file() and path.suffix in {".py", ".sh", ".ts", ".tsx", ".mjs", ".js"}]
    assert any(path.name == "upstream.ts" for path in scanned), "관리 UI lib을 찾지 못했다"
    stale = [str(path) for path in scanned if "127.0.0.1:14001" in path.read_text(encoding="utf-8", errors="ignore")]
    assert not stale, stale


def test_gateway_and_admin_capability_use_current_api_port():
    gateway = (ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text()
    admin = (SCRIPTS / "deploy-forest-admin-prod.sh").read_text()
    locations = dict(re.findall(r"^    location ([^\n]+) \{\n(.*?)^    }", gateway, re.MULTILINE | re.DOTALL))
    assert {
        "= /health", "^~ /v1/service/exports/", "= /mcp",
        "~ ^/v1/forest/rail/general/(catalog|stations|timetable|guide)$",
    } <= locations.keys()
    assert any(location.startswith("~ ^/v1/forest/(") for location in locations)
    # export 동시 상한 거절만 내는 내부 named location은 upstream을 부르지 않는다.
    for busy in ("@forest_export_busy", "@forest_fuel_history_busy"):
        assert re.findall(r"^\s*proxy_pass (\S+);", locations.pop(busy), re.MULTILINE) == []
    # 중첩 location(export 안의 상세 시트 몫)은 proxy 설정을 물려받지 않아 자기 proxy_pass를 갖는다. 바깥 block에서
    # 떼어 내 각각 따로 본다(바깥·중첩 모두 현재 port로 정확히 하나).
    nested_pattern = re.compile(r"^        location ([^\n]+) \{\n(.*?)^        }\n?", re.MULTILINE | re.DOTALL)
    nested: dict[str, str] = {}
    for location in list(locations):
        found = dict(nested_pattern.findall(locations[location]))
        if found:
            nested.update({f"{location} > {inner}": block for inner, block in found.items()})
            locations[location] = nested_pattern.sub("", locations[location])
    assert any(name.startswith("^~ /v1/service/exports/ > ~ ") for name in nested), nested.keys()
    locations.update(nested)
    for location, block in locations.items():
        # 공개 장소 조회만 같은 upstream의 고정 경로에 판정한 limit을 마지막 query로 붙인다.
        expected = ("http://127.0.0.1:12302/v1/forest/features/places?$args&limit=$forest_places_limit"
                    if location == "= /v1/forest/features/places" else "http://127.0.0.1:12302")
        assert re.findall(r"^\s*proxy_pass (\S+);", block, re.MULTILINE) == [expected], location
    assert "http://127.0.0.1:12302/v1/forest/admin/place-locations/capability" in admin
    assert "127.0.0.1:14001" not in gateway + admin


def test_shared_and_admin_defaults_follow_current_role_ports():
    shared = yaml.load((ROOT / "docker-compose.shared.yml").read_text(), Loader=_ComposeLoader)["services"]
    admin = yaml.load((ROOT / "docker-compose.forest-admin.yml").read_text(), Loader=_ComposeLoader)["services"]
    backend_command = shared["backend"]["command"]
    frontend_command = shared["frontend"]["command"]
    assert backend_command[backend_command.index("--port") + 1] == "${PUBLIC_API_PORT:-12302}"
    assert frontend_command[frontend_command.index("--port") + 1] == "${PUBLIC_WEB_PORT:-12303}"
    assert shared["frontend"]["environment"]["BACKEND_INTERNAL_URL"] == "http://127.0.0.1:${PUBLIC_API_PORT:-12302}"
    assert admin["forest-admin-web"]["environment"]["FOREST_API_INTERNAL_URL"] == "${FOREST_API_INTERNAL_URL:-http://127.0.0.1:12302}"


def test_admin_deploy_uses_existing_project_without_removing_other_roles():
    script = (SCRIPTS / "deploy-forest-admin-prod.sh").read_text()
    assert "--project-name kor-travel-forest " in script
    assert "--project-name kor-travel-forest-admin" not in script
    commands = [line for line in script.splitlines() if line.startswith("FOREST_ADMIN_RELEASE_SHA=")]
    assert len(commands) == 1
    assert commands[0].endswith("forest-api-gateway forest-admin-web")
    assert "--remove-orphans" not in commands[0]
    assert " down" not in commands[0]
