"""n150 배포의 Dagster code-server overlay 전달 계약."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

BACKEND = Path(__file__).resolve().parents[1]
# 저장소 checkout은 `<repo>/backend/tests`다. Docker 회귀 이미지는 `/app/tests`이고 무비밀 compose 계약 파일은
# `/app/compose-contract/`, scripts는 `/app/scripts`에 있다.
ROOT = BACKEND.parent if (BACKEND.parent / "forest.override.yml").is_file() else BACKEND / "compose-contract"
SCRIPTS = BACKEND / "scripts" if (BACKEND / "scripts" / "deploy-prod.sh").is_file() else BACKEND.parent / "scripts"


class _ComposeLoader(yaml.SafeLoader):
    pass


def _construct_tagged(loader: yaml.SafeLoader, node: yaml.Node) -> Any:
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    return loader.construct_scalar(node)


for _tag in ("!reset", "!override"):
    _ComposeLoader.add_constructor(_tag, _construct_tagged)


def _load(path: Path) -> dict[str, Any]:
    result = yaml.load(path.read_text(encoding="utf-8"), Loader=_ComposeLoader)
    assert isinstance(result, dict)
    return result


def _flag(command: list[str], *names: str) -> str | None:
    for index, value in enumerate(command[:-1]):
        if value in names:
            return command[index + 1]
    return None


def test_tracked_override_matches_base_probe_and_uses_port_12406() -> None:
    base = _load(ROOT / "docker-compose.shared.yml")
    override = _load(ROOT / "forest.override.yml")
    base_service = base["services"]["dagster-code-server"]
    override_service = override["services"]["dagster-code-server"]
    command = override_service["command"]
    health_test = override_service["healthcheck"]["test"]

    # H1: 같은 heartbeat 래퍼·같은 파일 신선도 점검. 포트는 래퍼가 `--` 뒤 명령행에서 읽는다.
    wrapper = base_service["command"][: base_service["command"].index("--") + 1]
    assert wrapper[:3] == ["python", "-m", "kortravelcommon.heartbeat"]
    assert command[: len(wrapper)] == wrapper
    command = command[len(wrapper):]
    assert command[:3] == ["dagster", "code-server", "start"]
    assert _flag(command, "-h", "--host") == "127.0.0.1"
    assert _flag(command, "-p", "--port") == "12406"
    assert _flag(command, "--location-name", "-l") == "kor-travel-forest"
    assert health_test == base_service["healthcheck"]["test"] == [
        "CMD", "find", "/tmp/kt-heartbeat", "-mmin", "+2", "-exec", "python", "-I", "-m", "kortravelcommon.heartbeat", "check", "--max-age", "120",
    "--escalate-after", "600", "--escalate-never-healthy-after", "1800", "--hold-while-run-workers",
    "--escalate-ceiling", "7200", "--file", "{}", "+",
    ]
    assert command == base_service["command"][len(wrapper):]  # 기본 compose도 같은 포트로 듣는다.


def test_every_resident_service_caps_its_container_log() -> None:
    services = {
        name: service
        for filename in ("docker-compose.shared.yml", "docker-compose.forest-admin.yml")
        for name, service in _load(ROOT / filename)["services"].items()
        if service.get("restart") != "no"
    }
    assert set(services) == {"backend", "dagster-code-server", "forest-api-gateway", "forest-admin-web"}
    expected = {"driver": "json-file", "options": {"max-size": "50m", "max-file": "5"}}
    assert {name: service.get("logging") for name, service in services.items()} == dict.fromkeys(services, expected)


def test_production_never_serves_the_api_documents() -> None:
    backend = _load(ROOT / "docker-compose.shared.yml")["services"]["backend"]
    assert backend["environment"]["ENABLE_API_DOCS"] == "false"


def test_production_deployment_stages_and_renders_the_override_before_build() -> None:
    stage = (SCRIPTS / "deploy-prod.sh").read_text(encoding="utf-8")
    remote = (SCRIPTS / "deploy-prod-remote.sh").read_text(encoding="utf-8")
    release_guard = (SCRIPTS / "verify-release-stage.sh").read_text(encoding="utf-8")

    assert "git ls-files --error-unmatch -- forest.override.yml" in stage
    assert "tar -tzf \"${ARCHIVE_PATH}\" | grep -x 'forest.override.yml' >/dev/null" in stage
    assert "${REMOTE_SOURCE}/forest.override.yml" in stage
    assert "forest.override.yml" in release_guard
    compose = remote[remote.index("compose() {"):remote.index("\n}\n", remote.index("compose() {"))]
    assert '-f "${FOREST_OVERRIDE_FILE}"' in compose
    assert 'FOREST_OVERRIDE_FILE="${REMOTE_APP_DIR}/forest.override.yml"' in remote
    assert "/opt/kor-travel-odroid" not in remote
    preflight = remote.index("\nverify_legacy_compose compose || exit 2\n")
    assert preflight < remote.index("\ncompose build\n")
    assert preflight < remote.index('strict_prebuilt_gate --overlay >') < remote.index('\nif [[ "${DEPLOY_MODE}" == "prepare-shared-dagster-cutover" ]]; then')


def test_rendered_compose_guard_accepts_only_port_12406_for_command_and_healthcheck() -> None:
    verifier = SCRIPTS / "verify-forest-override.py"
    wrapper = [
        "python", "-m", "kortravelcommon.heartbeat", "run", "--file", "/tmp/kt-heartbeat",
        "--probe", "kortravelcommon.dagster_heartbeat:code_server_probe", "--",
    ]
    valid = {
        "services": {
            "dagster-code-server": {
                "command": [
                    *wrapper, "dagster", "code-server", "start", "-h", "127.0.0.1", "-p", "12406",
                    "-m", "app.dagster.definitions", "--location-name", "kor-travel-forest",
                    "--inject-env-vars-from-instance",
                ],
                "healthcheck": {"test": ["CMD", "find", "/tmp/kt-heartbeat", "-mmin", "+2", "-exec", "python", "-I", "-m", "kortravelcommon.heartbeat", "check", "--max-age", "120",
    "--escalate-after", "600", "--escalate-never-healthy-after", "1800", "--hold-while-run-workers",
    "--escalate-ceiling", "7200", "--file", "{}", "+"]},
            }
        }
    }
    accepted = subprocess.run(
        [sys.executable, str(verifier)], input=json.dumps(valid), capture_output=True, text=True, check=False
    )
    assert accepted.returncode == 0, accepted.stderr

    invalid = json.loads(json.dumps(valid))
    port_index = invalid["services"]["dagster-code-server"]["command"].index("-p") + 1
    invalid["services"]["dagster-code-server"]["command"][port_index] = "14005"
    rejected = subprocess.run(
        [sys.executable, str(verifier)], input=json.dumps(invalid), capture_output=True, text=True, check=False
    )
    assert rejected.returncode == 2
    assert "12406" in rejected.stderr

    duplicate_port = json.loads(json.dumps(valid))
    duplicate_port["services"]["dagster-code-server"]["command"][len(wrapper) + 6:len(wrapper) + 6] = [
        "--port", "14005",
    ]
    rejected_duplicate = subprocess.run(
        [sys.executable, str(verifier)], input=json.dumps(duplicate_port), capture_output=True, text=True, check=False
    )
    assert rejected_duplicate.returncode == 2


def test_overlay_adds_one_external_nocopy_state_mount_only_to_code_server() -> None:
    overlay = _load(ROOT / "forest.override.yml")
    base = _load(ROOT / "docker-compose.shared.yml")
    volume = "kor-travel-forest-dagster-state"
    assert overlay["volumes"] == {volume: {"name": volume, "external": True}}
    assert {
        name: service["volumes"] for name, service in overlay["services"].items() if "volumes" in service
    } == {
        "dagster-code-server": [
            {"type": "volume", "source": volume, "target": "/opt/dagster/state", "volume": {"nocopy": True}}
        ]
    }
    mounts = base["services"]["dagster-code-server"]["volumes"]
    assert any(mount.endswith(":/app/dagster_home/dagster.yaml:ro") for mount in mounts)
    for filename in ("docker-compose.yml", "docker-compose.shared.yml", "docker-compose.forest-admin.yml"):
        assert volume not in (ROOT / filename).read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("candidate_mount", "current", "allowed"),
    [
        (True, "unreachable", False),
        (False, "mounted", False),
        (False, "inspect-error", False),
        (False, "list-error", False),
        (False, "mountless", True),
        (False, "absent", True),
    ],
)
def test_legacy_guard_refuses_managed_transitions(tmp_path, candidate_mount, current, allowed):
    service = _load(ROOT / "forest.override.yml")["services"]["dagster-code-server"]
    if not candidate_mount:
        service.pop("volumes")
    docker = tmp_path / "docker"
    docker.write_text(
        """#!/bin/sh
printf '%s\\n' "$*" >> "$CALLS"
case "$2" in
  ls)
    case "$CURRENT" in
      list-error|unreachable) exit 1 ;;
      absent) exit 0 ;;
      *) echo container-id ;;
    esac ;;
  inspect)
    case "$CURRENT" in
      mounted) echo '[{"Name":"kor-travel-forest-dagster-state","Destination":"/opt/dagster/state"}]' ;;
      mountless) echo '[{"Destination":"/app/collector-state"}]' ;;
      *) exit 1 ;;
    esac ;;
  *) exit 1 ;;
esac
""",
        encoding="utf-8",
    )
    docker.chmod(0o755)
    calls = tmp_path / "calls"
    result = subprocess.run(
        [sys.executable, str(SCRIPTS / "verify-forest-override.py"), "--legacy-replacement"],
        input=json.dumps({"services": {"dagster-code-server": service}}),
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "CURRENT": current, "CALLS": str(calls)},
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == (0 if allowed else 2), result.stderr
    if not allowed:
        assert "ktdctl service-release apply-core-candidate forest" in result.stderr
        assert "state.seed on first attachment" in result.stderr
    if candidate_mount:
        assert not calls.exists()
    else:
        observed_calls = calls.read_text().splitlines()
        assert observed_calls[0].startswith("container ls -aq")
        assert "label=com.docker.compose.project=kor-travel-forest" in observed_calls[0]
        assert "label=com.docker.compose.service=dagster-code-server" in observed_calls[0]


def test_rendered_compose_guard_rejects_an_unwrapped_code_server_or_another_probe() -> None:
    verifier = SCRIPTS / "verify-forest-override.py"
    base = _load(ROOT / "forest.override.yml")
    service = base["services"]["dagster-code-server"]
    for mutate in (
        lambda s: s.update(command=s["command"][s["command"].index("--") + 1:]),
        lambda s: s["healthcheck"].update(test=["CMD", "find", "/tmp/kt-heartbeat", "-mmin", "-2"]),
        lambda s: s["healthcheck"].update(test=["CMD-SHELL", "true"]),
    ):
        document = {"services": {"dagster-code-server": json.loads(json.dumps(service))}}
        mutate(document["services"]["dagster-code-server"])
        result = subprocess.run(
            [sys.executable, str(verifier)], input=json.dumps(document), capture_output=True, text=True, check=False
        )
        assert result.returncode == 2, document
