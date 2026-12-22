"""컨테이너 베이스 이미지·다단계·non-root 계약(T-510, common `docs/standards/container-base-images.md`).

권장안은 강제가 아니지만 이 저장소는 채택했다. 베이스는 tag(배포판 포함)와 multi-arch index digest를 함께 적고,
backend runtime에는 컴파일러·헤더를 두지 않으며 uid·gid 10001로 돈다. 운영 볼륨 소유권은 align 스크립트가 맞춘다.
"""

from __future__ import annotations

import base64
import hashlib
import json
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
        ("backend/Dockerfile", {NODE, UV, PYTHON, "scratch"}),
        ("frontend/Dockerfile", {NODE, "dependencies"}),
        ("packages/kor-travel-forest-admin/frontend/Dockerfile", {NODE, "dependencies"}),
        ("backend/Dockerfile.dagster-gateway", {NGINX}),
        ("deploy/forest-fuel/Dockerfile.gateway", {NGINX}),
    ],
)
def test_every_external_base_is_the_recommended_tag_and_index_digest(dockerfile: str, expected: set[str]) -> None:
    images = {image for image, _ in _froms(ROOT / dockerfile)}
    assert images == expected
    for image in images - {"scratch", "dependencies"}:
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
    # JS 번들은 빌더 CPU에서 만든다(QEMU 회피, 권장안 §7.1).
    assert "FROM --platform=$BUILDPLATFORM " + NODE + " AS fuel-mcp-ui" in BACKEND.read_text(encoding="utf-8")


def test_fuel_mcp_ui_copies_only_the_locked_vendor_archives_before_npm_ci() -> None:
    ui = Path("packages/kor-travel-fuel-mcp-ui")
    vendor = Path("packages/kor-travel-forest-admin/frontend/vendor")
    manifest = json.loads((ROOT / ui / "package.json").read_text(encoding="utf-8"))
    lock = json.loads((ROOT / ui / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    catalog = json.loads((ROOT / vendor.parent / "common-artifacts.json").read_text(encoding="utf-8"))["packages"]
    local = {name: spec for name, spec in manifest["dependencies"].items() if spec.startswith("file:")}
    assert set(local) == {"@kor-travel/tokens", "@kor-travel/ui", "vworld-map-core", "vworld-map-web"}
    assert lock[""]["dependencies"] == manifest["dependencies"]

    stage = _stages(BACKEND)["fuel-mcp-ui"].replace("\\\n", " ")
    before, _, commands = stage.partition("\nRUN ")
    assert "npm ci " in commands.splitlines()[0]
    assert f"WORKDIR /ui/{ui}\n" in before
    copies = [line.split()[1:] for line in before.splitlines() if line.startswith("COPY ")]
    assert [f"{ui}/package.json", f"{ui}/package-lock.json", f"{ui}/.npmrc", "./"] in copies
    sources = [src for *paths, dest in copies if dest == f"/ui/{vendor}/" for src in paths]
    # Common 갱신 때 Dockerfile에 이전 버전이 남거나 무관한 묶음까지 들어가면 실패한다.
    prefixes = {name: name.lstrip("@").replace("/", "-") for name in local}
    expected = sorted(str(vendor / catalog[name]["filename"]) for name in local)
    assert sorted(sources) == expected
    assert sorted(
        str(path.relative_to(ROOT))
        for prefix in prefixes.values()
        for path in (ROOT / vendor).glob(f"{prefix}-*.tgz")
    ) == expected

    for name, spec in local.items():
        entry = lock[f"node_modules/{name}"]
        package = catalog[name]
        archive = ROOT / vendor / package["filename"]
        assert spec == entry["resolved"] == "file:" + os.path.relpath(archive, ROOT / ui)
        assert entry["version"] == package["version"]
        assert archive.name == f"{prefixes[name]}-{entry['version']}.tgz"
        assert archive.is_file() and not archive.is_symlink()
        integrity = "sha512-" + base64.b64encode(hashlib.sha512(archive.read_bytes()).digest()).decode()
        assert entry["integrity"] == package["integrity"] == integrity
    peers = lock["node_modules/@kor-travel/ui"]["peerDependencies"]
    assert peers["@kor-travel/tokens"] == catalog["@kor-travel/tokens"]["version"]


def test_compilers_headers_and_git_stay_in_the_builder() -> None:
    stages = _stages(BACKEND)
    builder, runtime = stages["python-builder"], stages["runtime"]
    assert "apt-get install --no-install-recommends -y git libgdal-dev g++" in builder
    code = "\n".join(line for line in runtime.splitlines() if not line.lstrip().startswith("#"))
    for forbidden in ("libgdal-dev", "g++", "build-essential", "gdal-config", " git ", "gnupg", "COPY --from=uv"):
        assert forbidden not in code, forbidden
    # osgeo 바인딩(python-vadahub-api의 SHP 파서)이 runtime에서 로드할 공유 라이브러리만 둔다.
    assert "apt-get install --no-install-recommends -y postgresql-client-18 libgdal36" in runtime
    assert "COPY --from=python-builder /opt/venv /opt/venv" in runtime
    # QEMU arm64에서 30분 넘는 GDAL 바인딩 컴파일은 arch별 wheel cache로 한 번만 한다.
    assert "--mount=type=cache,id=forest-gdal-wheel-py312-${TARGETARCH}," in builder
    assert "--no-cache-dir \"GDAL==" not in builder


def test_runtime_runs_as_fixed_non_root_uid_after_the_last_root_step() -> None:
    runtime = _stages(BACKEND)["runtime"]
    assert "groupadd --system --gid 10001 appuser" in runtime
    assert "useradd --system --uid 10001 --gid 10001" in runtime
    users = re.findall(r"(?m)^USER\s+(\S+)$", runtime)
    assert users == ["10001:10001"]
    user = runtime.index("\nUSER 10001:10001\n")
    assert not re.search(r"(?m)^(RUN|COPY|ADD)\s", runtime[user:])
    # 쓰기 경로(백업·체크포인트 볼륨·공용 Dagster 로컬 쓰기·DAGSTER_HOME)만 appuser 소유다.
    # /opt/dagster/state 루트는 root 0755다(Manager가 Odroid state volume 루트의 root 소유를 검증한다).
    assert (
        "chown 10001:10001 /app/backups /app/collector-state /opt/dagster/state/artifacts "
        "/opt/dagster/state/compute_logs /app/dagster_home"
    ) in runtime


def test_runtime_keeps_playwright_chromium_outside_root_home() -> None:
    runtime = _stages(BACKEND)["runtime"]
    assert "PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright" in runtime
    install = runtime.index("RUN playwright install --with-deps chromium \\\n    && rm -rf /var/lib/apt/lists/*")
    assert runtime.index("COPY --from=python-builder /opt/venv /opt/venv") < install
    # ARM64에서는 Chromium 의존성을 설치하는 Playwright 자체가 libatomic.so.1을 쓴다.
    assert re.search(r"apt-get install [^\n]*\blibatomic1\b", runtime[:install])
    assert "HOME=" not in runtime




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
        assert 'Missing or unsafe directory' in root[-1]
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
    assert "for p in /app/collector-state /opt/dagster/state/artifacts /opt/dagster/state/compute_logs;" in state
    assert "for p in /app/backups;" in runs[1][-1]
    assert ("apply " if apply else "dry-run ") + "dagster-code-server /app/collector-state: 0 item(s)" in result.stdout


def test_align_script_refuses_an_image_that_does_not_run_as_10001(tmp_path: Path) -> None:
    env = _fake_docker(tmp_path, "")
    result = subprocess.run(
        ["bash", str(ALIGN), "--apply", "old-root-image"], env=env, capture_output=True, text=True, check=False,
    )
    assert result.returncode == 2
    assert "expected 10001:10001" in result.stderr
    assert not [call for call in _calls(tmp_path) if call[0] == "run"]


def test_align_refuses_missing_state_children(tmp_path: Path) -> None:
    env = _fake_docker(tmp_path, "10001:10001")
    subprocess.run(["bash", str(ALIGN), "test"], env=env, capture_output=True, check=True)
    script = next(call[-1] for call in _calls(tmp_path) if call[0] == "run")
    state = tmp_path / "state"
    state.mkdir()
    marker = state / "generation"
    marker.write_text("current")
    (tmp_path / "collector").mkdir()
    script = script.replace("/app/collector-state", "./collector").replace("/opt/dagster/state", "./state")
    result = subprocess.run(["sh", "-c", script], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode != 0 and "artifacts" in result.stderr
    assert list(state.iterdir()) == [marker] and marker.read_text() == "current"
