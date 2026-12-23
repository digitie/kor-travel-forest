"""컨테이너 베이스 이미지·다단계·non-root 계약(T-510, common `docs/standards/container-base-images.md`).

권장안은 강제가 아니지만 이 저장소는 채택했다. 베이스는 tag(배포판 포함)와 multi-arch index digest를 함께 적고,
backend runtime에는 컴파일러·헤더를 두지 않으며 uid·gid 10001로 돈다. 운영 볼륨 소유권은 align 스크립트가 맞춘다.
"""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend/Dockerfile"
ALIGN = ROOT / "scripts/align-runtime-volume-ownership.sh"

PYTHON = "python:3.12-slim-trixie@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14"
NODE = "node:26.13.1-trixie-slim@sha256:abe7e5a82b61a8ef67b315b85497c9e65173387ccf2f4a029248184b8e020be5"
NGINX = "nginx:1.30-alpine@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce"
UV = "ghcr.io/astral-sh/uv:0.11.21@sha256:ff07b86af50d4d9391d9daf4ff89ce427bc544f9aae87057e69a1cc0aa369946"

pytestmark = pytest.mark.skipif(not BACKEND.is_file(), reason="저장소 checkout에서만 본다(이미지 안 계약 사본에는 없다).")


def _froms(path: Path) -> list[tuple[str, str | None]]:
    rows = []
    for line in path.read_text(encoding="utf-8").splitlines():
        match = re.match(r"^FROM\s+(?:--platform=\S+\s+)?(\S+)(?:\s+AS\s+(\S+))?$", line)
        if match:
            rows.append((match.group(1), match.group(2)))
    return rows


def _stages(path: Path) -> dict[str, str]:
    text = path.read_text(encoding="utf-8")
    parts = re.split(r"(?m)^(?=FROM\s)", text)
    stages = {}
    for part in parts:
        match = re.match(r"FROM\s+(?:--platform=\S+\s+)?\S+(?:\s+AS\s+(\S+))?", part)
        if match:
            stages[match.group(1) or f"#{len(stages)}"] = part
    return stages


@pytest.mark.parametrize(
    ("dockerfile", "expected"),
    [
        ("backend/Dockerfile", {UV, PYTHON}),
        ("packages/kor-travel-forest-admin/frontend/Dockerfile", {NODE, "dependencies"}),
        ("deploy/forest-public/Dockerfile", {NODE, NGINX}),
    ],
)
def test_every_external_base_is_the_recommended_tag_and_index_digest(dockerfile: str, expected: set[str]) -> None:
    images = {image for image, _ in _froms(ROOT / dockerfile)}
    assert images == expected
    for image in images - {"dependencies"}:
        assert re.fullmatch(r"[^@\s]+:[^@\s]+@sha256:[0-9a-f]{64}", image), image


def test_admin_api_gateway_compose_image_matches_the_gateway_dockerfiles() -> None:
    text = (ROOT / "docker-compose.forest-admin.yml").read_text(encoding="utf-8")
    block = text.split("  forest-api-gateway:", 1)[1].split("\n  forest-admin-web:", 1)[0]
    assert re.search(r"^\s+image:\s*(\S+)$", block, re.MULTILINE).group(1) == NGINX


def test_backend_is_builder_then_runtime_with_the_same_python_digest() -> None:
    froms = _froms(BACKEND)
    python = [(image, name) for image, name in froms if image.startswith("python:")]
    assert python == [(PYTHON, "python-builder"), (PYTHON, "runtime")]
    # build-images.py의 backend recipe는 target 없이 마지막 stage를 쓴다 — runtime이 마지막이어야 한다.
    assert froms[-1] == (PYTHON, "runtime")


def test_compilers_headers_and_git_stay_in_the_builder() -> None:
    stages = _stages(BACKEND)
    builder, runtime = stages["python-builder"], stages["runtime"]
    assert "apt-get install --no-install-recommends -y git \\\n" in builder
    code = "\n".join(line for line in runtime.splitlines() if not line.lstrip().startswith("#"))
    for forbidden in ("g++", "build-essential", " git ", "gnupg", "COPY --from=uv"):
        assert forbidden not in code, forbidden
    assert "apt-get install --no-install-recommends -y postgresql-client-18" in runtime
    assert "COPY --from=python-builder /opt/venv /opt/venv" in runtime
    # 의존성은 모두 wheel이거나 순수 Python이라 컴파일러가 필요 없다.
    assert "g++" not in builder and "libgdal" not in builder
    # 브라우저로 수집하는 원천이 없다.
    assert "playwright" not in runtime and "libatomic" not in runtime and "HOME=" not in runtime


def test_runtime_runs_as_fixed_non_root_uid_after_the_last_root_step() -> None:
    runtime = _stages(BACKEND)["runtime"]
    assert "groupadd --system --gid 10001 appuser" in runtime
    assert "useradd --system --uid 10001 --gid 10001" in runtime
    users = re.findall(r"(?m)^USER\s+(\S+)$", runtime)
    assert users == ["10001:10001"]
    user = runtime.index("\nUSER 10001:10001\n")
    assert not re.search(r"(?m)^(RUN|COPY|ADD)\s", runtime[user:])
    # 쓰기 경로(백업·공용 Dagster 로컬 쓰기·DAGSTER_HOME)만 appuser 소유다.
    # /opt/dagster/state 루트는 root 0755다(Manager가 운영 state volume 루트의 root 소유를 검증한다).
    assert (
        "chown 10001:10001 /app/backups /opt/dagster/state/artifacts "
        "/opt/dagster/state/compute_logs /app/dagster_home"
    ) in runtime


def _fake_docker(tmp_path: Path, user: str) -> dict[str, str]:
    """docker 호출을 기록하고 `run`은 경로별 남은 개수 0을 돌려주는 가짜."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    docker = bin_dir / "docker"
    # 인자는 NUL로 나눠 한 호출을 한 줄에 적는다. run은 sh -c 스크립트의 `for p in …;` 목록만큼 "경로 0"을 낸다.
    docker.write_text(
        "#!/bin/sh\n"
        r'printf "%s\0" "$@" >> "$CALLS"; printf "\n" >> "$CALLS"' "\n"
        'case "$1 $2" in\n'
        f'  "image inspect") echo "{user}" ;;\n'
        '  "container inspect") exit 0 ;;\n'
        r"""  run*) eval "set -- $(printf '%s' "$*" | sed -n 's/.*for p in \([^;]*\);.*/\1/p')"; """
        r"""for p in "$@"; do echo "$p 0"; done ;;""" "\n"
        "esac\n"
    )
    docker.chmod(0o755)
    return {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "CALLS": str(tmp_path / "calls")}


def _calls(tmp_path: Path) -> list[list[str]]:
    rows = (tmp_path / "calls").read_text().split("\n")
    return [row.split("\0")[:-1] for row in rows if row]


@pytest.mark.parametrize("apply", [False, True])
def test_align_script_fixes_only_writable_mounts_as_root_from_the_live_containers(tmp_path: Path, apply: bool) -> None:
    env = _fake_docker(tmp_path, "10001:10001")
    args = ["bash", str(ALIGN), *(["--apply"] if apply else []), "kor-travel-forest-backend:rel-test"]
    result = subprocess.run(args, env=env, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    runs = [call for call in _calls(tmp_path) if call[0] == "run"]
    assert len(runs) == 4
    for root, check in zip(runs[::2], runs[1::2], strict=True):
        assert root[6:-1] == check[6:-1]
        assert check[:6] == ["run", "--rm", "--network", "none", "--user", "10001:10001"]
        assert '[ -w "$p" ] && [ -x "$p" ]' in check[-1]
        assert 'chown' not in check[-1]
        assert '|| continue' not in root[-1]
        assert 'Unsafe directory' in root[-1]
    runs = runs[::2]
    assert [call[call.index("--volumes-from") + 1] for call in runs] == [
        "kor-travel-forest-dagster-code-server-1",
        "kor-travel-forest-backend-1",
    ]
    for call in runs:
        assert call[:6] == ["run", "--rm", "--network", "none", "--user", "0:0"]
        assert call[call.index("--entrypoint") + 1 : call.index("--entrypoint") + 3] == [
            "/bin/sh", "kor-travel-forest-backend:rel-test",
        ]
        script = call[-1]
        assert ("-exec chown -h 10001:10001 {} +" in script) is apply
        assert r"\( ! -uid 10001 -o ! -gid 10001 \)" in script
    state = runs[0][-1]
    # Manager가 검증하는 state volume 루트·generation marker는 대상이 아니다.
    assert "for p in /opt/dagster/state/artifacts /opt/dagster/state/compute_logs;" in state
    assert "for p in /app/backups;" in runs[1][-1]
    assert ("apply " if apply else "dry-run ") + "dagster-code-server /opt/dagster/state/artifacts: 0 item(s)" in result.stdout


def test_align_script_refuses_an_image_that_does_not_run_as_10001(tmp_path: Path) -> None:
    env = _fake_docker(tmp_path, "")
    result = subprocess.run(
        ["bash", str(ALIGN), "--apply", "old-root-image"], env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "expected 10001:10001" in result.stderr
    assert not [call for call in _calls(tmp_path) if call[0] == "run"]


def _align_state_script(tmp_path: Path, *args: str) -> str:
    env = _fake_docker(tmp_path, "10001:10001")
    subprocess.run(["bash", str(ALIGN), *args, "test"], env=env, capture_output=True, check=True)
    script = next(call[-1] for call in _calls(tmp_path) if call[0] == "run").replace("/opt/dagster/state", "./state")
    # 시험은 root가 아니므로 소유자를 바꾸는 부분만 뺀다.
    return script.replace("-o 10001 -g 10001 ", "").replace("chown -h 10001:10001", "true")


@pytest.mark.parametrize("apply", [False, True])
def test_align_creates_missing_state_children_only_when_applied(tmp_path: Path, apply: bool) -> None:
    script = _align_state_script(tmp_path, *(["--apply"] if apply else []))
    state = tmp_path / "state"
    state.mkdir()
    (state / "generation").write_text("current")
    result = subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    assert (state / "generation").read_text() == "current"
    created = {"artifacts", "compute_logs"} if apply else set()
    assert {item.name for item in state.iterdir()} == {"generation", *created}
    if not apply:
        assert result.stdout.splitlines() == ["./state/artifacts 1", "./state/compute_logs 1"]


@pytest.mark.parametrize("target", ["elsewhere", "missing"])
def test_align_refuses_linked_state_children(tmp_path: Path, target: str) -> None:
    script = _align_state_script(tmp_path, "--apply")
    (tmp_path / "state").mkdir()
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / "state/artifacts").symlink_to(tmp_path / target)
    result = subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True, check=False)
    assert result.returncode != 0 and "Unsafe directory: ./state/artifacts" in result.stderr
    assert not (tmp_path / "missing").exists()
