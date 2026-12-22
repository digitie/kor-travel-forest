# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""정상 이미지 산출의 실제 Git/archive/OCI 경계. Docker·네트워크·DB는 호출하지 않는다."""

from __future__ import annotations

import csv
import hashlib
import importlib.util
import io
import json
import os
import re
import shlex
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts" if (ROOT / "scripts").is_dir() else Path("/app/scripts")
CONTRACT_ROOT = ROOT if (ROOT / "deploy/forest-public").is_dir() else Path("/app/compose-contract")


@pytest.fixture
def builder():
    spec = importlib.util.spec_from_file_location(
        "forest_build_test", SCRIPTS / "build-images.py"
    )
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_isolated_build_inputs_distribution(tmp_path):
    for name in ("build-images.py", "verify-prebuilt-handoff.py"):
        (tmp_path / name).write_bytes((SCRIPTS / name).read_bytes())
    local = tmp_path / "_common"
    original = SCRIPTS / "_common/build_inputs.py"

    def invoke():
        return subprocess.run(
            [sys.executable, "-IBS", "build-images.py", "--help"],
            cwd=tmp_path,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )

    local.symlink_to(original.parent)
    assert "승인본" in invoke().stderr
    local.unlink()
    local.mkdir()
    module = local / "build_inputs.py"
    assert "승인본" in invoke().stderr
    module.write_bytes(original.read_bytes() + b"\n")
    assert "승인본" in invoke().stderr
    module.write_bytes(original.read_bytes())
    assert invoke().returncode == 0


def test_shared_build_input_contract(builder, tmp_path, monkeypatch):
    with pytest.raises(builder.ContractError):
        builder.verify_context(tmp_path / "missing", {})
    seen = []
    monkeypatch.setattr(builder._inputs, "materialize", lambda *args, run: seen.append(run))
    builder.materialize(tmp_path, "a" * 40, tmp_path)
    assert seen == [builder.run]


@pytest.fixture
def source(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    files = {
        ".gitignore": ".env\n",
        ".dockerignore": "**/.env.*\n!.env.prod.example\n",
        ".env.prod.example": "public root example",
        "backend/Dockerfile": "FROM scratch\nCOPY backend /app\n",
        "backend/app.txt": "backend",
        "backend/Dockerfile.dagster-gateway": "FROM scratch\nCOPY backend/app.txt /app/app.txt\n",
        "deploy/forest-public/Dockerfile.gateway": (CONTRACT_ROOT / "deploy/forest-public/Dockerfile.gateway").read_text(),
        "deploy/forest-public/api-gateway.conf.template": (CONTRACT_ROOT / "deploy/forest-public/api-gateway.conf.template").read_text(),
        "packages/kor-travel-forest-admin/frontend/Dockerfile": "FROM scratch\nCOPY packages/kor-travel-forest-admin/frontend /app\n",
        "packages/kor-travel-forest-admin/frontend/app.txt": "admin",
        "packages/kor-travel-forest-admin/frontend/.env.example": "public example",
    }
    for name, content in files.items():
        p = repo / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)

    def git(*args):
        return subprocess.check_output(
            ["git", "-C", str(repo), *args], text=True
        ).strip()

    git("init", "-q")
    git("config", "user.name", "forest-build-test")
    git("config", "user.email", "build-test@example.invalid")
    git(
        "remote", "add", "origin", "https://github.com/digitie/kor-travel-forest.git"
    )
    git("add", "--", *files)
    git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture")
    return (repo, git)


def args(builder, source, tmp_path, *extra):
    repo, git = source
    return builder.arguments(
        [
            "--repo",
            str(repo),
            "--revision",
            git("rev-parse", "HEAD"),
            "--expected-tree",
            git("rev-parse", "HEAD^{tree}"),
            "--role",
            "forest-admin-web",
            "--architecture",
            "amd64",
            "--output-dir",
            str(tmp_path / "output"),
            *extra,
        ]
    )


class FakeDocker:
    """Docker를 실행하지 않고 정상 build 결과와 변조 결과를 분리한다."""

    def __init__(self, builder, monkeypatch, mutation=None):
        self.builder, self.calls, self.image = (builder, [], None)
        self.inspections = []
        original = builder.run

        def build(command, env, log, values):
            self.calls.append(command)
            labels = {
                command[i + 1].split("=", 1)[0]: command[i + 1].split("=", 1)[1]
                for i, part in enumerate(command[:-1])
                if part == "--label"
            }
            role = labels["io.kor-travel-forest.build-role"]
            release_name = builder.contract.BUILD_RECIPES[role][2]
            self.image = {
                "Id": "sha256:" + "a" * 64,
                "Os": "linux",
                "Architecture": command[command.index("--platform") + 1].removeprefix(
                    "linux/"
                ),
                "Config": {
                    "User": "node"
                    if role == "forest-admin-web"
                    else "",
                    "Labels": labels,
                    "Env": [release_name + "=" + env[release_name]],
                },
            }
            if mutation:
                mutation(self.image)
            if "--metadata-file" in command:
                Path(command[command.index("--metadata-file") + 1]).write_text(
                    json.dumps(
                        {
                            "containerimage.config.digest": "sha256:" + "a" * 64,
                            "containerimage.digest": "sha256:" + "b" * 64,
                        }
                    )
                )
            elif "--iidfile" in command:
                Path(command[command.index("--iidfile") + 1]).write_text(
                    "sha256:" + "a" * 64
                )
            else:
                output = command[command.index("--output") + 1]
                fields = next(csv.reader([output], strict=True))
                options = dict(field.split("=", 1) for field in fields)
                assert options["type"] == "oci"
                path = Path(options["dest"])
                write_oci(path, self.image["Architecture"], self.image["Config"])
            log.write_text("mock normal build; no Docker executed\n")

        def run(command, **kwargs):
            if command[:3] == ["docker", "image", "inspect"]:
                self.inspections.append(command[3])
                return json.dumps([self.image]).encode()
            return original(command, **kwargs)

        monkeypatch.setattr(builder, "execute_build", build)
        monkeypatch.setattr(builder, "run", run)


@pytest.mark.skipif(not (ROOT / ".git").exists(), reason="Git checkout의 실제 배포 입력 검사")
def test_backend_copy_inputs_from_committed_recipe(builder, tmp_path):
    revision = builder.git(ROOT, "rev-parse", "HEAD")
    snapshot = builder.materialize(ROOT, revision, tmp_path)
    source = tmp_path / "source"
    builder.verify_context(source, snapshot)
    dockerfile = builder.contract.BUILD_RECIPES["backend"][0]
    copied = builder.copy_inputs(source, dockerfile, snapshot)

    ui = source / "packages/kor-travel-forest-mcp-ui"
    lock = json.loads((ui / "package-lock.json").read_text(encoding="utf-8"))
    archives = {
        (ui / spec.removeprefix("file:")).resolve().relative_to(source).as_posix()
        for spec in lock["packages"][""]["dependencies"].values()
        if spec.startswith("file:")
    }
    # runtime도 관리자 디렉터리 전체를 복사하므로 files에만 있으면 빌더 누락을 놓친다.
    assert archives
    assert archives == {path for path in copied["selectors"] if path.endswith(".tgz")}
    assert archives <= copied["files"].keys()


def test_clean_archive_excludes_ignored_untracked_and_covers_shared_admin(
    builder, source, tmp_path
):
    repo, git = source
    (repo / ".env").write_text("PRIVATE_NOT_IN_CONTEXT")
    revision, tree = (git("rev-parse", "HEAD"), git("rev-parse", "HEAD^{tree}"))
    builder.verify_source(repo, revision, tree)
    output = tmp_path / "archive"
    output.mkdir()
    snapshot = builder.materialize(repo, revision, output)
    assert ".env" not in snapshot["files"]
    assert not (output / "source/.env").exists()
    copied = builder.copy_inputs(
        output / "source",
        builder.contract.BUILD_RECIPES["forest-admin-web"][0],
        snapshot,
    )
    assert "packages/kor-travel-forest-admin/frontend/app.txt" in copied["files"]
    assert "packages/kor-travel-forest-admin/frontend/.env.example" not in copied["files"]


@pytest.mark.parametrize(
    "change", ["dirty", "untracked", "head", "tree", "origin", "alternates"]
)
def test_changed_or_noncanonical_source_fails_before_docker(
    builder, source, tmp_path, change
):
    repo, git = source
    a = args(builder, source, tmp_path)
    if change == "dirty":
        (repo / "packages/kor-travel-forest-admin/frontend/app.txt").write_text("changed")
    if change == "untracked":
        (repo / "extra").write_text("changed")
    if change == "head":
        a.revision = "0" * 40
    if change == "tree":
        a.expected_tree = "0" * 40
    if change == "origin":
        git("remote", "set-url", "origin", "https://example.invalid/other.git")
    if change == "alternates":
        (repo / ".git/objects/info/alternates").write_text("/missing\n")
    with pytest.raises(builder.ContractError):
        builder.build(a, {})
    assert not a.output_dir.exists()


def test_context_mutation_rejected(builder, source, tmp_path):
    output = tmp_path / "archive"
    output.mkdir()
    repo, git = source
    snapshot = builder.materialize(repo, git("rev-parse", "HEAD"), output)
    (output / "source/packages/kor-travel-forest-admin/frontend/app.txt").write_text("changed")
    with pytest.raises(builder.ContractError, match="bytes"):
        builder.verify_context(output / "source", snapshot)


def test_gitlink_is_recorded_without_checkout(builder, source, tmp_path):
    repo, git = source
    oid = git("rev-parse", "HEAD")
    git("update-index", "--add", "--cacheinfo", "160000," + oid + ",third_party/frozen")
    git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "gitlink")
    output = tmp_path / "archive"
    output.mkdir()
    value = builder.materialize(repo, git("rev-parse", "HEAD"), output)
    assert value["gitlinks"] == {"third_party/frozen": oid}


@pytest.mark.parametrize(
    "inputs",
    [
        {"DATABASE_URL": "DO_NOT_PRINT_SECRET"},
        {"NEXT_PUBLIC_API_PORT": "8000"},
        {"NEXT_PUBLIC_VWORLD_API_KEY": "line\nbreak"},
        {"NEXT_PUBLIC_FOREST_DAGSTER_URL": "https://example.invalid:invalid"},
        {"NEXT_PUBLIC_FOREST_DAGSTER_URL": "https://user:password@example.invalid"},
        {"NEXT_PUBLIC_FOREST_DAGSTER_URL": "https://example.invalid/?key=secret"},
    ],
)
def test_wrong_public_role_and_credential_inputs_refuse(
    builder, source, tmp_path, inputs
):
    a = args(builder, source, tmp_path)
    with pytest.raises(builder.ContractError):
        builder.build(a, inputs)
    assert not a.output_dir.exists()


@pytest.mark.parametrize(
    "extra",
    [
        ["--role", "forest-api-gateway"],
        ["--architecture", "amd64,arm64"],
        ["--output", "registry"],
        ["--target", "builder"],
        ["--build-arg", "TOKEN=DO_NOT_PRINT_SECRET"],
        ["--revision", "HEAD"],
    ],
)
def test_invalid_cli_never_echoes_input_values(
    builder, capsys, source, tmp_path, extra
):
    with pytest.raises(SystemExit) as failure:
        args(builder, source, tmp_path, *extra)
    assert failure.value.code == 2
    assert "DO_NOT_PRINT_SECRET" not in capsys.readouterr().err


@pytest.mark.parametrize(
    "bad",
    [
        "id",
        "arch",
        "role",
        "revision",
        "source",
        "release",
        "duplicate-release",
        "root-user",
        "copy",
        "input",
        "tree",
    ],
)
def test_wrong_actual_image_is_not_receipted(
    builder, source, tmp_path, monkeypatch, bad
):
    a = args(builder, source, tmp_path)

    def mutate(image):
        labels = image["Config"]["Labels"]
        if bad == "id":
            image["Id"] = "sha256:" + "b" * 64
        if bad == "arch":
            image["Architecture"] = "arm64"
        if bad == "role":
            labels["io.kor-travel-forest.build-role"] = "backend"
        if bad == "revision":
            labels["org.opencontainers.image.revision"] = "0" * 40
        if bad == "source":
            labels["org.opencontainers.image.source"] = "https://example.invalid/wrong"
        if bad in {"copy", "input", "tree"}:
            name = {
                "copy": "copy-sha256",
                "input": "public-input-sha256",
                "tree": "source-tree",
            }[bad]
            labels["io.kor-travel-forest." + name] = "0" * 64
        if bad == "root-user":
            image["Config"]["User"] = "root"
        if bad == "release":
            image["Config"]["Env"] = ["FOREST_ADMIN_RELEASE_SHA=unknown"]
        if bad == "duplicate-release":
            image["Config"]["Env"] *= 2

    FakeDocker(builder, monkeypatch, mutate)
    with pytest.raises(builder.ContractError):
        builder.build(a, {})
    assert not (a.output_dir / "build-receipt.json").exists()


def test_normal_build_uses_real_command_result_and_existing_image_mapping(
    builder, source, tmp_path, monkeypatch
):
    a = args(
        builder,
        source,
        tmp_path,
        "--role",
        "backend",
        "--role",
        "dagster-code-server",
        "--role",
        "migrate",
    )
    docker = FakeDocker(builder, monkeypatch)
    receipt = builder.build(a, {"NEXT_PUBLIC_VWORLD_API_KEY": "fixture-browser-key"})
    assert len(docker.calls) == 2
    assert (
        receipt["images"]["backend"]
        == receipt["images"]["dagster-code-server"]
        == receipt["images"]["migrate"]
    )
    assert (
        receipt["normalDockerBuild"] is True and receipt["actualApplyAllowed"] is False
    )
    assert all(cmd[:2] == ["docker", "build"] for cmd in docker.calls)
    assert all("tag" not in cmd and "push" not in cmd for cmd in docker.calls)
    assert "sourceManifestSHA256" in receipt


def test_source_moved_during_normal_build_refuses(
    builder, source, tmp_path, monkeypatch
):
    a = args(builder, source, tmp_path)
    repo, git = source
    docker = FakeDocker(builder, monkeypatch)
    real = builder.execute_build

    def moved(*values):
        real(*values)
        (repo / "packages/kor-travel-forest-admin/frontend/app.txt").write_text("moved during build")
        git("add", "--", "packages/kor-travel-forest-admin/frontend/app.txt")
        git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "move")

    monkeypatch.setattr(builder, "execute_build", moved)
    with pytest.raises(builder.ContractError, match="HEAD"):
        builder.build(a, {})
    assert docker.calls and (not (a.output_dir / "build-receipt.json").exists())


def test_stdout_and_stderr_build_output_is_redacted(builder, monkeypatch, tmp_path):

    class Process:
        stdout = io.StringIO("value=PRIVATE_BROWSER_KEY\n")

        def wait(self):
            return 0

    monkeypatch.setattr(builder.subprocess, "Popen", lambda *a, **k: Process())
    log = tmp_path / "build.log"
    builder.execute_build(["docker", "build"], {}, log, ["PRIVATE_BROWSER_KEY"])
    assert "PRIVATE_BROWSER_KEY" not in log.read_text()
    assert "[REDACTED]" in log.read_text()


def test_owned_dockerfile_coverage_and_role_profiles(builder):
    if (ROOT / "backend/Dockerfile").is_file():
        actual = {
            str(p.relative_to(ROOT))
            for parent in [
                "backend",
                "deploy/forest-public",
                "packages/kor-travel-forest-admin/frontend",
            ]
            for p in (ROOT / parent).glob("Dockerfile*")
            if p.is_file() and not p.name.endswith(".dockerignore")
        }
        paths = {name: ROOT / name for name in actual}
    else:
        paths = {
            "deploy/forest-public/Dockerfile.gateway": Path("/app/compose-contract/deploy/forest-public/Dockerfile.gateway"),
            "backend/Dockerfile": Path("/app/Dockerfile"),
            "backend/Dockerfile.dagster-gateway": Path(
                "/app/Dockerfile.dagster-gateway"
            ),
            "packages/kor-travel-forest-admin/frontend/Dockerfile": Path(
                "/app/compose-contract/packages/kor-travel-forest-admin/frontend/Dockerfile"
            ),
        }
    assert set(paths) == {value[0] for value in builder.contract.BUILD_RECIPES.values()}
    for role, (name, _, release_name) in builder.contract.BUILD_RECIPES.items():
        text = paths[name].read_text()
        target = builder.contract.BUILD_RECIPES[role][1]
        if target:
            assert re.search(
                r"^FROM .+ AS " + re.escape(target) + r"$", text, re.MULTILINE
            ), role
        if role == "forest-admin-web":
            assert target == "runner"
            runner = text.rsplit(" AS runner", 1)[1]
            assert re.search(r"^USER node$", runner, re.MULTILINE), role
        assert "ARG " + release_name + "=unknown" in text, role
        declarations = [
            token
            for line in text.replace(chr(92) + chr(10), " ").splitlines()
            if line.startswith("ENV ")
            for token in shlex.split(line)[1:]
        ]
        assert release_name + "=" + "$" + "{" + release_name + "}" in declarations, role


@pytest.mark.parametrize(
    "value", [{}, {"normalDockerBuild": False}, {"normalDockerBuild": 1}]
)
def test_unobserved_or_false_build_marker_refused(builder, value):
    with pytest.raises(builder.ContractError):
        builder.contract.validate_normal_build_marker(value)


def test_original_m30_and_metadata_only_copy_have_explicit_link(builder):
    fixture = json.loads(
        (Path(__file__).with_name("fixtures") / "normal-build-m30.json").read_text()
    )
    original = fixture["originalProjection"]
    assert original["source"] == "f30dbd823614399d6dc671eb1f1bf4d8f46c6064"
    assert original["architecture"] == "arm64" and original["buildExit"] == 0
    raw = json.dumps(original).encode()
    compatible = fixture["compatibleProjection"]
    with pytest.raises(builder.ContractError):
        builder.contract.validate_normal_build_marker(original)
    builder.contract.validate_normal_build_marker(
        compatible, raw, hashlib.sha256(raw).hexdigest()
    )
    with pytest.raises(builder.ContractError):
        builder.contract.validate_normal_build_marker(compatible, raw, "0" * 64)
    with pytest.raises(builder.ContractError):
        builder.contract.validate_normal_build_marker(
            {**compatible, "image": "other"}, raw, hashlib.sha256(raw).hexdigest()
        )


def write_oci(path, architecture, image_config, mutation=None):
    layer = b"image layer"
    config = {"os": "linux", "architecture": architecture, "config": image_config}

    def descriptor(data):
        return {
            "digest": "sha256:" + hashlib.sha256(data).hexdigest(),
            "size": len(data),
        }

    config_bytes = json.dumps(config).encode()
    manifest = {"config": descriptor(config_bytes), "layers": [descriptor(layer)]}
    if mutation == "size":
        manifest["layers"][0]["size"] += 1
    manifest_bytes = json.dumps(manifest).encode()
    index = {"manifests": [descriptor(manifest_bytes)]}
    with tarfile.open(path, "w") as t:
        for name, data in [
            ("index.json", json.dumps(index).encode()),
            (
                "blobs/sha256/" + descriptor(config_bytes)["digest"].split(":")[1],
                config_bytes,
            ),
            (
                "blobs/sha256/" + descriptor(manifest_bytes)["digest"].split(":")[1],
                manifest_bytes,
            ),
            (
                "blobs/sha256/" + descriptor(layer)["digest"].split(":")[1],
                b"wrong layer" if mutation == "bytes" else layer,
            ),
        ]:
            info = tarfile.TarInfo(name)
            info.size = len(data)
            t.addfile(info, io.BytesIO(data))
    return descriptor(config_bytes)["digest"]


def test_oci_actual_config_and_layer_hash_not_filename_identity(builder, tmp_path):
    path = tmp_path / "result.oci.tar"
    config_id = write_oci(path, "arm64", {"Env": [], "Labels": {}})
    image = builder.oci_image(path)
    assert image["Architecture"] == "arm64"
    assert image["Id"] == config_id


@pytest.mark.parametrize("mutation", ["bytes", "size"])
def test_corrupt_oci_layer_never_counts_as_output(builder, tmp_path, mutation):
    path = tmp_path / "corrupt.oci.tar"
    write_oci(path, "arm64", {"Env": [], "Labels": {}}, mutation)
    with pytest.raises(builder.ContractError, match="layer"):
        builder.oci_image(path)


@pytest.mark.parametrize(
    "architecture,output", [("arm64", "docker"), ("amd64", "oci"), ("arm64", "oci")]
)
def test_single_architecture_outputs_use_actual_normal_build_result(
    builder, source, tmp_path, monkeypatch, architecture, output
):
    a = args(
        builder, source, tmp_path, "--architecture", architecture, "--output", output
    )
    docker = FakeDocker(builder, monkeypatch)
    receipt = builder.build(a, {})
    artifact = receipt["artifacts"]["forest-admin-web"]
    assert artifact["architecture"] == architecture
    assert artifact["loaded"] is (output == "docker")
    assert receipt["images"]["forest-admin-web"].startswith("sha256:")
    assert "--platform" in docker.calls[0]
    assert "linux/" + architecture in docker.calls[0]
    assert (
        docker.calls[0][:2] == ["docker", "build"]
        if output == "docker"
        else docker.calls[0][:3] == ["docker", "buildx", "build"]
    )
    assert receipt["actualApplyAllowed"] is False


def test_same_bytes_rewrite_is_not_hidden_by_hash_restore(builder, source, tmp_path):
    repo, git = source
    output = tmp_path / "archive"
    output.mkdir()
    snapshot = builder.materialize(repo, git("rev-parse", "HEAD"), output)
    p = output / "source/packages/kor-travel-forest-admin/frontend/app.txt"
    value = p.read_bytes()
    p.write_bytes(b"changed")
    p.write_bytes(value)
    with pytest.raises(builder.ContractError, match="metadata"):
        builder.verify_context(output / "source", snapshot)


def test_interrupted_build_only_terminates_its_owned_group(
    builder, monkeypatch, tmp_path
):
    calls = []

    class BrokenOutput:
        def __iter__(self):
            raise KeyboardInterrupt()

        def close(self):
            calls.append("close")

    class Process:
        pid = 123456789
        stdout = BrokenOutput()

        def poll(self):
            return None

        def wait(self, timeout=None):
            calls.append(("wait", timeout))
            return 0

    monkeypatch.setattr(builder.subprocess, "Popen", lambda *a, **k: Process())
    monkeypatch.setattr(builder.os, "killpg", lambda pid, sig: calls.append((pid, sig)))
    with pytest.raises(KeyboardInterrupt):
        builder.execute_build(["docker", "build"], {}, tmp_path / "build.log", [])
    assert calls[0] == (Process.pid, builder.signal.SIGTERM)
    assert ("wait", 15) in calls
    assert "close" in calls


def test_wrong_web_target_is_refused_before_docker(
    builder, source, tmp_path, monkeypatch
):
    a = args(builder, source, tmp_path)
    docker = FakeDocker(builder, monkeypatch)
    monkeypatch.setitem(
        builder.contract.BUILD_RECIPES,
        "forest-admin-web",
        ("packages/kor-travel-forest-admin/frontend/Dockerfile", "builder", "FOREST_ADMIN_RELEASE_SHA"),
    )
    with pytest.raises(builder.ContractError, match="production target"):
        builder.build(a, {})
    assert docker.calls == []
    assert not (a.output_dir / "build-receipt.json").exists()


def test_archive_explicitly_uses_canonical_lf_despite_local_git_setting(
    builder, source, tmp_path, monkeypatch
):
    repo, git = source
    git("config", "core.autocrlf", "true")
    commands = []
    original = builder.run

    def observe(command, **kwargs):
        commands.append(command)
        return original(command, **kwargs)

    monkeypatch.setattr(builder, "run", observe)
    output = tmp_path / "canonical-archive"
    output.mkdir()
    builder.materialize(repo, git("rev-parse", "HEAD"), output)
    archive = next(command for command in commands if "archive" in command)
    assert archive[archive.index("-c") + 1] == "core.autocrlf=false"
    assert archive.index("core.autocrlf=false") < archive.index("archive")
    assert (
        output / "source/.dockerignore"
    ).read_bytes() == b"**/.env.*\n!.env.prod.example\n"


def test_legacy_gateway_receipt_cannot_claim_current_api_gateway_build(
    builder, source, tmp_path, monkeypatch
):
    a = args(builder, source, tmp_path)
    a.role = ["dagster-gateway"]
    FakeDocker(builder, monkeypatch)
    receipt = builder.build(a, {})
    assert (
        receipt["artifacts"]["dagster-gateway"]["roleProfile"]
        == "legacy-disabled-owned-artifact"
    )
    assert "forest-api-gateway" not in receipt["images"]
    assert receipt["actualApplyAllowed"] is False and receipt["deployReady"] is False


@pytest.mark.parametrize("term_times_out", [False, True])
def test_eof_final_wait_interrupt_reclaims_owned_group(
    builder, monkeypatch, tmp_path, term_times_out
):
    calls = []

    class Process:
        pid = 123456789
        stdout = io.StringIO("")

        def poll(self):
            return None

        def wait(self, timeout=None):
            calls.append(("wait", timeout))
            if len([x for x in calls if x[0] == "wait"]) == 1:
                raise InterruptedError("cancel during EOF wait")
            if timeout == 15 and term_times_out:
                raise subprocess.TimeoutExpired("owned-build", timeout)
            return 0

    process = Process()
    monkeypatch.setattr(builder.subprocess, "Popen", lambda *a, **k: process)
    monkeypatch.setattr(
        builder.os, "killpg", lambda pid, sig: calls.append(("kill", pid, sig))
    )
    with pytest.raises(InterruptedError, match="EOF wait"):
        builder.execute_build(["docker", "build"], {}, tmp_path / "eof.log", [])
    kills = [x for x in calls if x[0] == "kill"]
    assert kills == [("kill", process.pid, builder.signal.SIGTERM)] + (
        [("kill", process.pid, builder.signal.SIGKILL)] if term_times_out else []
    )
    assert [x for x in calls if x[0] == "wait"] == [
        ("wait", None),
        ("wait", 15),
        *([("wait", None)] if term_times_out else []),
    ]
    assert process.stdout.closed


def test_normal_eof_final_wait_never_kills_owned_group(builder, monkeypatch, tmp_path):
    calls = []

    class Process:
        stdout = io.StringIO("")

        def wait(self, timeout=None):
            calls.append(("wait", timeout))
            return 0

    monkeypatch.setattr(builder.subprocess, "Popen", lambda *a, **k: Process())
    monkeypatch.setattr(
        builder.os, "killpg", lambda *args: calls.append(("kill", args))
    )
    builder.execute_build(["docker", "build"], {}, tmp_path / "normal-eof.log", [])
    assert calls == [("wait", None)]


@pytest.mark.parametrize("path_kind", ["normal", "comma", "quotes", "duplicate-dest"])
def test_oci_csv_preserves_single_destination_and_repo_boundary(
    builder, source, tmp_path, monkeypatch, path_kind
):
    repo, _ = source
    name = {
        "normal": "oci-output",
        "comma": "oci,output",
        "quotes": 'oci"output',
        "duplicate-dest": "oci-output,dest=" + str(repo / "packages"),
    }[path_kind]
    a = args(builder, source, tmp_path, "--output", "oci")
    a.output_dir = tmp_path / name
    docker = FakeDocker(builder, monkeypatch)
    receipt = builder.build(a, {})
    command = docker.calls[0]
    option = command[command.index("--output") + 1]
    fields = next(csv.reader([option], strict=True))
    expected = a.output_dir / "forest-admin-web.oci.tar"
    assert fields == ["type=oci", "dest=" + str(expected)]
    assert len([field for field in fields if field.startswith("dest=")]) == 1
    if path_kind == "quotes":
        # Buildx의 CSV 인용부호 규약: 경로 안의 quote는 두 번 써야 한다.
        assert '""' in option
    assert expected.is_file()
    assert not (repo / "packages/kor-travel-forest-admin/frontend/forest-admin-web.oci.tar").exists()
    assert builder.oci_image(expected)["Id"] == receipt["images"]["forest-admin-web"]
    assert receipt["actualApplyAllowed"] is False


def test_restrictive_umask_keeps_canonical_public_directories_traversable(
    builder, source, tmp_path
):
    repo, git = source
    name = "packages/kor-travel-forest-admin/frontend/public/fuel-brands/probe.svg"
    asset = repo / name
    asset.parent.mkdir(parents=True)
    asset.write_text("<svg />")
    git("add", "--", name)
    git("-c", "core.hooksPath=/dev/null", "commit", "-qm", "public directory fixture")
    output = tmp_path / "private-build"
    output.mkdir(mode=0o700)
    previous = os.umask(0o077)
    try:
        snapshot = builder.materialize(repo, git("rev-parse", "HEAD"), output)
    finally:
        os.umask(previous)
    with tarfile.open(output / "tracked-source.tar") as archive:
        member = archive.getmember(str(Path(name).parent) + "/")
        expected_mode = tarfile.tar_filter(member, str(output / "source")).mode
    directory = output / "source" / Path(name).parent
    assert expected_mode == 0o755
    assert stat.S_IMODE(directory.stat().st_mode) == expected_mode
    assert directory.stat().st_mode & (stat.S_IROTH | stat.S_IXOTH) == (
        stat.S_IROTH | stat.S_IXOTH
    )
    assert stat.S_IMODE(output.stat().st_mode) == 0o700
    assert stat.S_IMODE((output / "source").stat().st_mode) == 0o700
    assert (output / "source" / name).read_text() == "<svg />"
    builder.verify_context(output / "source", snapshot)
    directory.chmod(0o700)
    with pytest.raises(builder.ContractError, match="metadata"):
        builder.verify_context(output / "source", snapshot)


@pytest.mark.parametrize("output", ["docker", "oci"])
def test_persistent_builder_and_external_cache_reach_actual_build_argv(
    builder, source, tmp_path, monkeypatch, output
):
    imports = [
        "type=registry,ref=registry.example/forest:backend-arm64",
        "type=local,src=/cache/forest arm64",
    ]
    exports = [
        "type=registry,ref=registry.example/forest:backend-arm64,mode=max",
        "type=local,dest=/cache/forest-next,mode=max",
    ]
    extra = ["--output", output, "--builder", "forest-persistent"]
    for value in imports:
        extra += ["--cache-from", value]
    for value in exports:
        extra += ["--cache-to", value]
    a = args(builder, source, tmp_path, *extra)
    docker = FakeDocker(builder, monkeypatch)
    receipt = builder.build(a, {})
    command = docker.calls[0]
    assert command[:3] == ["docker", "buildx", "build"]
    assert command[command.index("--builder") + 1] == "forest-persistent"
    for flag, expected in [("--cache-from", imports), ("--cache-to", exports)]:
        assert [
            command[i + 1] for i, value in enumerate(command) if value == flag
        ] == expected
    assert "--provenance=false" in command
    assert ("--load" in command) is (output == "docker")
    assert ("--metadata-file" in command) is (output == "docker")
    assert ("--output" in command) is (output == "oci")
    assert "--iidfile" not in command
    artifact = receipt["artifacts"]["forest-admin-web"]
    assert artifact["command"] == command
    assert artifact["loaded"] is (output == "docker")
    if output == "docker":
        # Fake Buildx returns different manifest/config digests, as real exporters can.
        assert artifact["imageID"] == "sha256:" + "a" * 64
    else:
        assert artifact["imageID"] == builder.oci_image(
            a.output_dir / "forest-admin-web.oci.tar"
        )["Id"]
    assert receipt["actualApplyAllowed"] is False
    assert receipt["deployReady"] is False


@pytest.mark.parametrize(
    "extra",
    [
        ["--builder", "forest-persistent"],
        ["--cache-from", "type=local,src=/cache/previous"],
        ["--cache-to", "type=local,dest=/cache/next,mode=max"],
    ],
)
def test_each_cache_option_selects_buildx_with_docker_load(
    builder, source, tmp_path, monkeypatch, extra
):
    a = args(builder, source, tmp_path, *extra)
    docker = FakeDocker(builder, monkeypatch)
    builder.build(a, {})
    assert docker.calls[0][:3] == ["docker", "buildx", "build"]
    assert "--load" in docker.calls[0]
    assert "--provenance=false" in docker.calls[0]


@pytest.mark.parametrize(
    "invalid_metadata",
    [
        {"containerimage.digest": "sha256:" + "b" * 64},
        {"containerimage.config.digest": "sha256:invalid"},
        {"containerimage.config.digest": None},
        {
            "containerimage.config.digest": "sha256:" + "a" * 64,
            "containerimage.digest": "sha256:invalid",
        },
        {
            "containerimage.config.digest": "sha256:" + "c" * 64,
            "containerimage.digest": "sha256:" + "d" * 64,
        },
    ],
)
def test_buildx_missing_malformed_or_unrelated_metadata_never_creates_receipt(
    builder, source, tmp_path, monkeypatch, invalid_metadata
):
    a = args(builder, source, tmp_path, "--builder", "forest-persistent")
    FakeDocker(builder, monkeypatch)
    original = builder.execute_build

    def corrupt_metadata(command, *rest):
        original(command, *rest)
        metadata = Path(command[command.index("--metadata-file") + 1])
        metadata.write_text(json.dumps(invalid_metadata))

    monkeypatch.setattr(builder, "execute_build", corrupt_metadata)
    with pytest.raises((builder.ContractError, KeyError)):
        builder.build(a, {})
    assert not (a.output_dir / "build-receipt.json").exists()


def test_cache_reuse_cannot_receipt_a_stale_image_revision(
    builder, source, tmp_path, monkeypatch
):
    a = args(
        builder,
        source,
        tmp_path,
        "--builder",
        "forest-persistent",
        "--cache-from",
        "type=registry,ref=registry.example/forest:previous",
    )

    def stale_image(image):
        image["Config"]["Labels"]["org.opencontainers.image.revision"] = "0" * 40

    FakeDocker(builder, monkeypatch, stale_image)
    with pytest.raises(builder.ContractError, match="OCI/source/tree/role/input"):
        builder.build(a, {})
    assert not (a.output_dir / "build-receipt.json").exists()


@pytest.mark.parametrize(
    "store,actual_id",
    [
        ("classic", "sha256:" + "a" * 64),
        ("containerd", "sha256:" + "b" * 64),
        ("unrelated", "sha256:" + "c" * 64),
    ],
)
def test_buildx_inspects_unique_tag_and_receipts_actual_store_id(
    builder, source, tmp_path, monkeypatch, store, actual_id
):
    a = args(builder, source, tmp_path, "--builder", "forest-persistent")

    def store_identity(image):
        image["Id"] = actual_id

    docker = FakeDocker(builder, monkeypatch, store_identity)
    if store == "unrelated":
        with pytest.raises(builder.ContractError, match="metadata와 실제 image 불일치"):
            builder.build(a, {})
        assert not (a.output_dir / "build-receipt.json").exists()
    else:
        receipt = builder.build(a, {})
        assert receipt["images"]["forest-admin-web"] == actual_id
        assert receipt["artifacts"]["forest-admin-web"]["imageID"] == actual_id
    command = docker.calls[0]
    tag = command[command.index("--tag") + 1]
    assert docker.inspections == [tag]
    assert command[:3] == ["docker", "buildx", "build"]
    assert "--load" in command and "--provenance=false" in command

@pytest.mark.parametrize("output", ["docker", "oci"])
@pytest.mark.parametrize("include_admin_alias", [False, True])
def test_explicit_fuel_roles_build_only_gateway_and_deduplicated_admin(
    builder, source, tmp_path, monkeypatch, output, include_admin_alias
):
    repo, git = source
    requested = ["forest-public-api-gateway", "forest-public-web"]
    if include_admin_alias:
        requested.append("forest-admin-web")
    cli = [
        "--repo", str(repo), "--revision", git("rev-parse", "HEAD"),
        "--expected-tree", git("rev-parse", "HEAD^{tree}"),
        "--architecture", "arm64", "--output", output,
        "--output-dir", str(tmp_path / "fuel-output"),
        "--builder", "forest-persistent",
        "--cache-from", "type=local,src=/cache/previous",
    ]
    for role in requested:
        cli += ["--role", role]
    a = builder.arguments(cli)
    docker = FakeDocker(builder, monkeypatch)
    seen_env = {}
    original = builder.execute_build

    def capture(command, env, *rest):
        labels = [command[i + 1] for i, part in enumerate(command[:-1]) if part == "--label"]
        role = next(value.split("=", 1)[1] for value in labels if value.startswith("io.kor-travel-forest.build-role="))
        seen_env[role] = env.copy()
        return original(command, env, *rest)

    monkeypatch.setattr(builder, "execute_build", capture)
    inputs = {
        "NEXT_PUBLIC_VWORLD_API_KEY": "fixture-browser-key",
        "NEXT_PUBLIC_FOREST_DAGSTER_URL": "https://dagster.example.invalid",
    }
    receipt = builder.build(a, inputs)
    assert set(receipt["images"]) == set(requested)
    assert set(receipt["artifacts"]) == {"forest-public-api-gateway", "forest-admin-web"}
    assert len(docker.calls) == 2
    gateway = receipt["artifacts"]["forest-public-api-gateway"]
    admin = receipt["artifacts"]["forest-admin-web"]
    assert gateway["dockerfile"] == "deploy/forest-public/Dockerfile.gateway"
    assert set(gateway["COPY"]["files"]) == {"deploy/forest-public/api-gateway.conf.template"}
    assert gateway["COPY"]["files"]["deploy/forest-public/api-gateway.conf.template"] == hashlib.sha256(
        (repo / "deploy/forest-public/api-gateway.conf.template").read_bytes()
    ).hexdigest()
    assert gateway["publicInputHashes"] == {}
    assert admin["publicInputHashes"] == {k: builder.digest(v.encode()) for k, v in inputs.items()}
    assert admin["dockerfile"] == builder.contract.BUILD_RECIPES["forest-admin-web"][0]
    assert receipt["images"]["forest-public-web"] == admin["imageID"]
    if include_admin_alias:
        assert receipt["images"]["forest-admin-web"] == receipt["images"]["forest-public-web"]
    assert receipt["release_sha"] == git("rev-parse", "HEAD")
    assert receipt["tree"] == git("rev-parse", "HEAD^{tree}")
    assert receipt["sourceManifestSHA256"] == builder.digest(
        (a.output_dir / "source-manifest.json").read_bytes()
    )
    for role, artifact in receipt["artifacts"].items():
        command = artifact["command"]
        assert command[command.index("--builder") + 1] == "forest-persistent"
        assert command[command.index("--cache-from") + 1] == "type=local,src=/cache/previous"
        release = builder.contract.BUILD_RECIPES[role][2]
        assert seen_env[role][release] == a.revision
        assert "--build-arg" in command and release in command
        assert artifact["roleProfile"] == "current-owned-build"
        if role == "forest-public-api-gateway":
            assert not any(name in command for name in inputs)
            assert "--target" not in command
        else:
            assert command[command.index("--target") + 1] == "runner"
            assert all(seen_env[role][k] == v for k, v in inputs.items())
        if output == "oci":
            assert builder.oci_image(a.output_dir / (role + ".oci.tar"))["Id"] == artifact["imageID"]
    assert builder.contract.ROLES == {"backend", "dagster-code-server"}
    assert builder.contract.LEGACY_BUILD_ROLES == {"dagster-gateway"}
    assert not receipt["actualApplyAllowed"] and not receipt["deployReady"]


@pytest.mark.parametrize("requested", ["forest-public-api-gateway", "forest-public-web"])
@pytest.mark.parametrize("bad", ["missing-release", "wrong-role"])
def test_fuel_build_still_rejects_unbound_actual_image(
    builder, source, tmp_path, monkeypatch, requested, bad
):
    a = args(builder, source, tmp_path)
    a.role = [requested]

    def corrupt(image):
        if bad == "missing-release":
            image["Config"]["Env"] = []
        else:
            image["Config"]["Labels"]["io.kor-travel-forest.build-role"] = requested + "-wrong"

    FakeDocker(builder, monkeypatch, corrupt)
    with pytest.raises(builder.ContractError):
        builder.build(a, {})
    assert not (a.output_dir / "build-receipt.json").exists()


def test_fuel_gateway_rejects_public_inputs_before_build(builder, source, tmp_path, monkeypatch):
    a = args(builder, source, tmp_path)
    a.role = ["forest-public-api-gateway"]
    docker = FakeDocker(builder, monkeypatch)
    with pytest.raises(builder.ContractError, match="public build input"):
        builder.build(a, {"NEXT_PUBLIC_VWORLD_API_KEY": "not-a-gateway-input"})
    assert docker.calls == []
    assert not a.output_dir.exists()
