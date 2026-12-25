"""`scripts/deploy-prod-remote.sh`의 배포 식별자 계약을 진짜 스크립트로 본다.

- 승인된 앱 디렉터리·Compose project·실행 위치가 아니면 docker를 부르기 전에 멈춘다.
- 백엔드 계열 이미지는 release마다 `kor-travel-forest-backend:rel-<sha12>`를 셸 env로 받는다.
- 공용 Dagster 제어 평면(Manager ADR-54) 합류 뒤의 배포: 공용 daemon을 멈추지 않고 이 location의 run·worker가
  0일 때 교체하며, 합류 전(공용 plane이 location을 모르거나 옛 daemon이 돌 때)에는 거부한다.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = next(
    (candidate for candidate in (_BACKEND_ROOT / "scripts", _BACKEND_ROOT.parent / "scripts")
     if (candidate / "deploy-prod-remote.sh").is_file()),
    _BACKEND_ROOT.parent / "scripts",
)
_REMOTE = _SCRIPTS / "deploy-prod-remote.sh"
_SHA = "c" * 40

_FAKE_DOCKER = r'''
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[1] == "ps":
    if os.environ.get("FAKE_PS_EXIT"):
        print("Cannot connect to the Docker daemon", file=sys.stderr)
        sys.exit(int(os.environ["FAKE_PS_EXIT"]))
    sys.stdout.write(os.environ.get("FAKE_PS_OUTPUT", ""))
    sys.exit(0)
print(f"fake docker: unexpected {sys.argv[1:]}", file=sys.stderr)
sys.exit(3)
'''


def _run(tmp_path: Path, **env: str) -> tuple[subprocess.CompletedProcess[str], list[list[str]]]:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    docker = bin_dir / "docker"
    docker.write_text(f"#!{sys.executable}\n{_FAKE_DOCKER}", encoding="utf-8")
    docker.chmod(0o755)
    log = tmp_path / "docker.jsonl"
    log.write_text("", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(_REMOTE), "--host", "192.0.2.7"],
        cwd=tmp_path,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "CANDIDATE_SHA": _SHA, "DEPLOY_MODE": "deploy-prebuilt",
             "PREBUILT_HANDOFF_FILE": "/x/handoff.json", "PREBUILT_HANDOFF_SHA256": "0" * 64, "FAKE_LOG": str(log), **env},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return result, [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


def test_deploy_refuses_outside_the_approved_directory_before_calling_docker(tmp_path: Path) -> None:
    result, calls = _run(tmp_path)
    # 테스트 디렉터리는 승인된 디렉터리가 아니다. compose도, 다른 docker 명령도 부르지 않는다.
    assert result.returncode == 2
    assert "run from the staged approved app directory" in result.stderr
    assert calls == []


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"REMOTE_APP_DIR": "/home/digitie/apps/other"}, "only the approved app directory may be used"),
        ({"COMPOSE_PROJECT_NAME": "other"}, "unexpected environment file or Compose project"),
    ],
)
def test_deploy_refuses_an_unapproved_directory_and_project(tmp_path: Path, env: dict[str, str], message: str) -> None:
    result, calls = _run(tmp_path, **env)
    assert result.returncode == 2
    assert message in result.stderr
    assert calls == []  # 문자열 검사에서 멈춘다.


def test_release_image_is_pinned_per_release_through_the_shell_env() -> None:
    text = _REMOTE.read_text(encoding="utf-8")
    source = text.index('source "${REMOTE_ENV_FILE}"')
    pin = text.index('export BACKEND_RUNTIME_IMAGE="kor-travel-forest-backend:rel-${CANDIDATE_SHA:0:12}"')
    sha = text.index('export RELEASE_SHA="${CANDIDATE_SHA}"')
    up = text.index("\ncompose up -d --no-build ")
    # env 파일을 source한 뒤에 export해야 파일의 값(다른 배포가 적어 둔 draft 이미지·옛 RELEASE_SHA)을 덮는다.
    # `set -a; source`가 둘을 셸 env로 export하고, 셸 env는 --env-file보다 우선한다.
    assert source < pin < up
    assert source < sha < up
    assert "awk '!/^(RELEASE_SHA|BACKEND_RUNTIME_IMAGE|KOR_TRAVEL_DAGSTER_SHARED_INSTANCE_CONFIG)=/'" in text


def _function(text: str, name: str) -> str:
    """스크립트에서 함수 하나의 정의(`name() {` … 첫 `\\n}\\n`)."""

    start = text.index(f"{name}() {{\n")
    return text[start : text.index("\n}\n", start) + 3]


def test_shared_plane_deploy_checks_this_location_without_stopping_the_shared_daemon() -> None:
    """공용 daemon은 다른 앱도 돌린다 — 멈추지 않고 이 location만 확인한 뒤 교체한다."""

    text = _REMOTE.read_text(encoding="utf-8")
    plane_guard = text.index('plane_state="$(location_state)"')
    gate = text.index("\nverify_legacy_compose compose || exit 2\nstrict_prebuilt_gate\n")
    up = text.index("\ncompose up -d --no-build ")
    assert plane_guard < gate < up
    assert text.index('wait_code_server_health\nwait_location_loaded\n') > up
    # 옛 전용 daemon을 멈추고 되살리던 길은 없다.
    assert "docker stop" not in text
    assert "docker start" not in text
    assert "dagster-daemon-1\"" not in text
    # 공용 webserver에 이 location으로 좁혀 묻는다(다른 테넌트의 run을 세지 않는다).
    assert 'dagster_graphql_url="http://127.0.0.1:11002/graphql"' in text
    assert 'dagster_location="kor-travel-forest"' in text
    assert "14004" not in text


def test_failure_keeps_the_exit_status_and_removes_only_the_generated_files(tmp_path: Path) -> None:
    """실패하면 이 스크립트가 되돌리지 않는다. 만든 임시 파일만 지우고 같은 종료값으로 끝난다."""

    cleanup = _function(_REMOTE.read_text(encoding="utf-8"), "cleanup_remote")
    runtime_env, overlay = tmp_path / ".env.prod.runtime", tmp_path / "overlay.json"
    for path in (runtime_env, overlay):
        path.write_text("x", encoding="utf-8")
    script = (
        "set -euo pipefail\n" + cleanup
        + "docker() { echo unexpected-docker; }\ncompose() { echo unexpected-compose; }\n"
        + f"RUNTIME_ENV_FILE={str(runtime_env)!r}\nPREBUILT_COMPOSE_FILE={str(overlay)!r}\n"
        + "trap cleanup_remote EXIT\nexit 17\n"
    )
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
    assert (result.returncode, result.stdout, result.stderr) == (17, "", "")
    assert not runtime_env.exists() and not overlay.exists()


@pytest.mark.parametrize("mode", ["", "deploy", "prepare-shared-dagster-cutover"])
def test_the_scripts_refuse_every_mode_that_builds_on_the_server(tmp_path: Path, mode: str) -> None:
    result, calls = _run(tmp_path, DEPLOY_MODE=mode)
    assert (result.returncode, calls) == (2, [])
    assert "DEPLOY_MODE must be deploy-prebuilt" in result.stderr
    stage = (_SCRIPTS / "deploy-prod.sh").read_text(encoding="utf-8")
    guard = stage[stage.index('if [[ -n "${DEPLOY_MODE:-}"') :]
    guard = guard[: guard.index("\nfi\n") + 4]
    for env, code in (({"DEPLOY_MODE": mode} if mode else {"DEPLOY_STAGE_ONLY": "false"}, 2), ({}, 0),
                      ({"DEPLOY_STAGE_ONLY": "true"}, 0)):
        staged = subprocess.run(["bash", "-c", "set -euo pipefail\n" + guard], env={"PATH": "/usr/bin:/bin", **env},
                                capture_output=True, text=True, check=False)
        assert staged.returncode == code, (env, staged.stderr)


def test_neither_script_builds_an_image() -> None:
    for name in ("deploy-prod.sh", "deploy-prod-remote.sh"):
        text = (_SCRIPTS / name).read_text(encoding="utf-8")
        assert not re.search(r"(compose|docker)[^\n]* build\b|--build\b(?<!--no-build)", text), name
    assert "docker " not in (_SCRIPTS / "deploy-prod.sh").read_text(encoding="utf-8")


def test_runbooks_point_core_replacement_to_the_manager_command() -> None:
    # 상태 볼륨이 붙은 코드 서버는 배포 스크립트가 거절한다. 문서가 막힌 경로를 안내하지 않게 한다.
    for name in ("docs/architecture/shared-db-dagster.md", "docs/runbooks/deployment.md"):
        text = (_SCRIPTS.parent / name).read_text(encoding="utf-8")
        assert "ktdctl service-release apply-core-candidate forest" in text, name
        assert "DEPLOY_MODE=deploy ./scripts/deploy-prod.sh" not in text, name
        assert "docker compose -f docker-compose.yml -f docker-compose.shared.yml up -d --build" not in text, name
    assert "forest.override.yml" in (_SCRIPTS.parent / "docs/architecture/shared-db-dagster.md").read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("workspace", "expected"),
    [
        ({"__typename": "Workspace", "locationEntries": [{"name": "kor-travel-forest", "locationOrLoadError": {"__typename": "RepositoryLocation"}}]}, "RepositoryLocation"),
        ({"__typename": "Workspace", "locationEntries": [{"name": "kor-travel-forest", "locationOrLoadError": {"__typename": "PythonError"}}]}, "PythonError"),
        ({"__typename": "Workspace", "locationEntries": [{"name": "kortravelmap.dagster.definitions", "locationOrLoadError": {"__typename": "RepositoryLocation"}}]}, "absent"),
    ],
)
def test_location_state_reads_only_this_location(workspace: dict[str, object], expected: str) -> None:
    text = _REMOTE.read_text(encoding="utf-8")
    script = ("set -o pipefail\n" + _function(text, "location_state")
              + 'dagster_location=kor-travel-forest\ndagster_workspace_query=q\ndagster_graphql_url=u\n'
              + 'curl() { printf "%s" "$PAYLOAD"; }\nlocation_state\n')
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False,
                            env={**os.environ, "PAYLOAD": json.dumps({"data": {"workspaceOrError": workspace}})})
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == expected


def test_deploy_refuses_before_the_plane_carries_the_location_or_while_the_old_daemon_runs() -> None:
    """합류 전 배포는 code-server만 공용 instance로 옮겨 Manager 전환의 펜스를 건너뛴다 — 거부한다."""

    text = _REMOTE.read_text(encoding="utf-8")
    guard = text[text.index('plane_state="$(location_state)"') : text.index("# BEGIN replacement gate")]
    for plane, legacy_running, expected in (
        ("absent", "false", "does not list kor-travel-forest."),
        ("RepositoryLocation", "true", "still runs next to the shared plane"),
        ("RepositoryLocation", "false", "PASSED"),
        ("PythonError", "false", "PASSED"),
    ):
        script = ('COMPOSE_PROJECT_NAME=kor-travel-forest\ndagster_location=kor-travel-forest\n'
                  + f'location_state() {{ echo {plane}; }}\n'
                  + f'docker() {{ echo {legacy_running}; }}\n'
                  + guard + 'echo PASSED\n')
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
        assert expected in result.stdout + result.stderr, (plane, legacy_running, result.stderr)
        assert (result.returncode == 0) is (expected == "PASSED")


def test_code_server_health_wait_rejects_a_dead_code_server_and_accepts_a_healthy_one() -> None:
    text = _REMOTE.read_text(encoding="utf-8")
    definition = _function(text, "wait_code_server_health")
    for state, expected in (("false unhealthy", 1), ("true healthy", 0)):
        script = (definition + 'dagster_code_server=test-code-server\n'
                  + f'docker() {{ printf "%s\\n" "{state}"; }}\n'
                  + 'sleep() { :; }\nwait_code_server_health\n')
        result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False)
        assert result.returncode == expected, result.stderr
        if expected:
            assert "Dagster code-server가 healthy가 되지 않았다" in result.stderr


@pytest.mark.parametrize(("starting_polls", "expected", "polls"), [(80, 0, 81), (500, 1, 140)])
def test_code_server_health_wait_covers_the_compose_start_period(
    tmp_path: Path, starting_polls: int, expected: int, polls: int
) -> None:
    """compose healthcheck 창(start_period 600+interval 90+timeout 10초) 동안 `starting`은 실패가 아니다. 뒤에는 실패한다."""

    definition = _function(_REMOTE.read_text(encoding="utf-8"), "wait_code_server_health")
    counter = tmp_path / "polls"
    counter.write_text("0", encoding="ascii")
    docker = (
        'docker() { local n=$(($(cat "$COUNTER") + 1)); printf "%s" "$n" > "$COUNTER"; '
        + f'if ((n <= {starting_polls})); then echo "true starting"; else echo "true healthy"; fi; }}\n'
    )
    script = definition + "dagster_code_server=test-code-server\n" + docker + "sleep() { :; }\nwait_code_server_health\n"
    result = subprocess.run(["bash", "-c", script], capture_output=True, text=True, check=False,
                            env={**os.environ, "COUNTER": str(counter)})
    assert result.returncode == expected, result.stderr
    assert int(counter.read_text(encoding="ascii")) == polls


@pytest.mark.parametrize(
    ("password", "accepted"),
    [("Abc123._~-", True), ("", False), ("has space", False), ("p@ss", False), ("a/b", False)],
)
def test_shared_password_check_matches_the_manager_rule(password: str, accepted: bool) -> None:
    text = _REMOTE.read_text(encoding="utf-8")
    match = re.search(r'"\$\{KOR_TRAVEL_DAGSTER_SHARED_APP_PASSWORD:-\}" =~ (\S+) \]\]', text)
    assert match
    result = subprocess.run(["bash", "-c", '[[ $1 =~ $2 ]]', "_", password, match.group(1)],
                            capture_output=True, text=True, check=False)
    assert (result.returncode == 0) is accepted



def test_remote_deploy_script_has_valid_bash_syntax() -> None:
    result = subprocess.run(["bash", "-n", str(_REMOTE)], capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr


def test_deploy_scripts_accept_only_the_renamed_directory_and_project() -> None:
    for name in ("deploy-prod.sh", "deploy-prod-remote.sh", "deploy-forest-admin-prod.sh"):
        text = (_SCRIPTS / name).read_text(encoding="utf-8")
        assert "/home/digitie/apps/kor-travel-forest" in text, name
        assert "kor-travel-airport" not in text, name
    for name in ("deploy-prod.sh", "deploy-prod-remote.sh"):
        text = (_SCRIPTS / name).read_text(encoding="utf-8")
        assert 'COMPOSE_PROJECT_NAME:-kor-travel-forest}' in text, name


def test_interrupted_sync_preserves_current_release_receipts() -> None:
    text = (_SCRIPTS / "deploy-prod.sh").read_text(encoding="utf-8")
    sync = text.index("rsync -a --delete")
    manifest_update = text.index('"${CANDIDATE_SHA}" > "${REMOTE_APP_DIR}/.release-sha"')
    sync_step = text[sync:manifest_update]

    assert '--exclude=".release-sha"' in sync_step
    assert '--exclude=".forest-admin-release-sha"' in sync_step


def test_stage_receipt_is_invalidated_before_either_shared_checkout_sync() -> None:
    backend = (_SCRIPTS / "deploy-prod.sh").read_text(encoding="utf-8")
    admin = (_SCRIPTS / "deploy-forest-admin-prod.sh").read_text(encoding="utf-8")
    remote = _REMOTE.read_text(encoding="utf-8")

    assert backend.index('rm -f -- "${STAGE_MARKER}"') < backend.index("rsync -a --delete")
    assert backend.index("rsync -a --delete") < backend.index('mv -f -- "${stage_marker_tmp}" "${STAGE_MARKER}"')
    assert admin.index('rm -f -- "${REMOTE_APP_DIR}/.staged-release-sha"') < admin.index("rsync -a --exclude=")
    assert 'bash ./scripts/verify-release-stage.sh "${REMOTE_APP_DIR}" "${CANDIDATE_SHA}"' in remote


def test_all_shared_checkout_writers_hold_the_same_release_lock() -> None:
    names = ("deploy-prod.sh", "deploy-forest-admin-prod.sh", "deploy-prod-remote.sh")
    lock_path = "/home/digitie/apps/.kor-travel-forest-build/.kor-travel-forest-deploy.lock"
    for name in names:
        source = (_SCRIPTS / name).read_text(encoding="utf-8")
        assert lock_path in source, name
        assert "flock -n 9" in source, name
    backend, admin, remote = ((_SCRIPTS / name).read_text(encoding="utf-8") for name in names)
    assert backend.index("flock -n 9") < backend.index("rsync -a --delete")
    assert admin.index("flock -n 9") < admin.index("rsync -a --exclude=")
    assert remote.index("flock -n 9") < remote.index('bash ./scripts/verify-release-stage.sh')
    # 옛 전용 Dagster 세 서비스 긴급 교체 스크립트는 공용 plane 합류로 없어졌다(되살아나면 옛 daemon을 띄운다).
    assert not (_SCRIPTS / "redeploy-dagster-services-server14.sh").exists()




def test_release_lock_is_inherited_by_remote_deploy_child(tmp_path: Path) -> None:
    lock_path = str(tmp_path / "shared-release.lock")
    result = subprocess.run(
        ["bash", "-c", 'exec 9>"$1"; flock -n 9; bash -c \'[[ "$(readlink -f /proc/$$/fd/9)" == "$1" ]] && flock -n 9\' _ "$1"', "_", lock_path],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    contested = subprocess.run(
        ["bash", "-c", 'exec 9>"$1"; flock -n 9; bash -c \'exec 9>&-; exec 9>"$1"; flock -n 9\' _ "$1"; child_status=$?; exit "$child_status"', "_", lock_path],
        capture_output=True,
        text=True,
        check=False,
    )
    assert contested.returncode != 0


def test_remote_stage_guard_refuses_interrupted_or_superseded_sync(tmp_path: Path) -> None:
    verifier = _SCRIPTS / "verify-release-stage.sh"
    marker = tmp_path / ".staged-release-sha"
    override = tmp_path / "forest.override.yml"

    def verify() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(verifier), str(tmp_path), _SHA],
            capture_output=True,
            text=True,
            check=False,
        )

    # 이전 배포가 남아 있어도 이번 동기화 시작 시 marker가 제거되면 재배포를 거부한다.
    assert verify().returncode == 2
    marker.write_text("a" * 40 + "\n", encoding="ascii")
    assert verify().returncode == 2
    override.write_text("services: {}\n", encoding="utf-8")
    marker.write_text(_SHA + "\n", encoding="ascii")
    assert verify().returncode == 0
    marker.unlink()
    assert verify().returncode == 2
    marker.symlink_to(tmp_path / "old-receipt")
    assert verify().returncode == 2


def test_admin_deploy_defaults_to_prebuilt_images(tmp_path: Path) -> None:
    """mode를 빼도 운영 서버에서 빌드하지 않는다. 이미지 ID가 없으면 원격에 닿기 전에 멈춘다."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in {"git": f"echo {_SHA}", "ssh": 'echo ssh >> "$CALLS"', "scp": 'echo scp >> "$CALLS"'}.items():
        (bin_dir / name).write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        (bin_dir / name).chmod(0o755)
    calls = tmp_path / "calls"
    result = subprocess.run(
        ["bash", str(_SCRIPTS / "deploy-forest-admin-prod.sh"), "--host", "192.0.2.7"], cwd=tmp_path, check=False,
        env={"PATH": f"{bin_dir}:{Path(sys.executable).parent}:/usr/bin:/bin", "CALLS": str(calls)}, capture_output=True, text=True)
    assert result.returncode == 2 and "사전 빌드 image ID" in result.stderr, result.stderr
    assert not calls.exists()
    admin = (_SCRIPTS / "deploy-forest-admin-prod.sh").read_text(encoding="utf-8")
    assert 'admin_deploy_mode="${DEPLOY_MODE:-deploy-prebuilt}"' in admin
    # 관리자 동기화는 `--delete`를 쓰지 않는다(공유 checkout의 운영 파일 보호).
    assert "rsync -a --exclude=" in admin and "--delete" not in admin


def _seconds(block: str, key: str) -> int:
    match = re.search(rf"^\s+{key}: (\d+)s$", block, re.MULTILINE)
    assert match, key
    return int(match.group(1))


def test_code_server_health_wait_matches_the_compose_healthcheck() -> None:
    """`starting` 대기 예산은 code-server compose healthcheck의 start_period+interval+timeout과 같다."""

    compose = _SCRIPTS.parent / "docker-compose.shared.yml"
    if not compose.is_file():
        pytest.skip("compose 파일이 없는 이미지 안 실행")
    text = compose.read_text(encoding="utf-8")
    start = text.index("\n  dagster-code-server:\n")
    block = text[start:text.index("\nnetworks:\n", start)]
    expected = sum(_seconds(block, key) for key in ("start_period", "interval", "timeout"))
    definition = _function(_REMOTE.read_text(encoding="utf-8"), "wait_code_server_health")
    match = re.search(r"start_wait_seconds=(\d+)", definition)
    assert match and int(match.group(1)) == expected
