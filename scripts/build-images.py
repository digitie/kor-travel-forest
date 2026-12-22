#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""동일 tracked archive에서 정상 이미지만 산출한다. 배포·SSH·DB·retag 기능은 없다."""

from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import io
import json
import os
import re
import signal
import stat
import subprocess
import sys
import tarfile
from pathlib import Path
from types import ModuleType
from urllib.parse import urlsplit

_spec = importlib.util.spec_from_file_location(
    "forest_prebuilt_contract",
    Path(__file__).with_name("verify-prebuilt-handoff.py"),
)
contract = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(contract)
ContractError = contract.ContractError
PUBLIC_INPUTS = {
    "backend": set(),
    "dagster-gateway": set(),
    "fuel-api-gateway": set(),
    "frontend": {"NEXT_PUBLIC_API_BASE_URL", "NEXT_PUBLIC_API_PORT"},
    "forest-admin-web": {
        "NEXT_PUBLIC_VWORLD_API_KEY",
        "NEXT_PUBLIC_FOREST_DAGSTER_URL",
    },
}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def json_hash(value) -> str:
    return digest(json.dumps(value, sort_keys=True, separators=(",", ":")).encode())


def run(argv, *, cwd=None) -> bytes:
    p = subprocess.run(argv, cwd=cwd, capture_output=True, check=False)
    if p.returncode:
        raise ContractError("외부 읽기/빌드 명령이 실패했습니다")
    return p.stdout


def git(repo: Path, *args: str) -> str:
    return (
        run(
            [
                "git",
                "--no-replace-objects",
                "-c",
                "core.fsmonitor=false",
                "-C",
                str(repo),
                *args,
            ]
        )
        .decode()
        .strip()
    )


def verify_source(repo: Path, revision: str, tree: str) -> None:
    if any(
        os.environ.get(k)
        for k in (
            "GIT_DIR",
            "GIT_WORK_TREE",
            "GIT_INDEX_FILE",
            "GIT_OBJECT_DIRECTORY",
            "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        )
    ):
        raise ContractError("외부 Git context를 거부합니다")
    if Path(git(repo, "rev-parse", "--show-toplevel")).resolve() != repo:
        raise ContractError("repo root context가 아닙니다")
    metadata = Path(git(repo, "rev-parse", "--absolute-git-dir"))
    if (metadata / "objects/info/alternates").exists() or (
        metadata / "info/grafts"
    ).exists():
        raise ContractError("외부 object/graft를 거부합니다")
    if git(repo, "remote", "get-url", "origin") != contract.BUILD_SOURCE:
        raise ContractError("canonical origin 불일치")
    if (
        git(repo, "rev-parse", "HEAD") != revision
        or git(repo, "rev-parse", "HEAD^{tree}") != tree
    ):
        raise ContractError("HEAD/tree가 이동했거나 frozen 입력과 다릅니다")
    if git(repo, "status", "--porcelain=v1", "--untracked-files=all"):
        raise ContractError("dirty source를 거부합니다")


# Common의 표준 라이브러리 전용 모듈 원문이다. 갱신 시 사본과 해시를 함께 검토한다.
_BUILD_INPUTS_SHA256 = "a8e9051a814b60c70664cf809fb7c033bd83ed223336ff01342b1ae72ebea5c8"


def _load_build_inputs():
    """격리 Python에서도 승인한 사본만 읽고, 검증한 바이트를 그대로 실행한다."""
    script = Path(__file__).absolute()
    try:
        if script.resolve(strict=True) != script:
            raise OSError
        directory = os.open(script.parent / "_common", os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            fd = os.open("build_inputs.py", flags, dir_fd=directory)
            with os.fdopen(fd, "rb") as source:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise OSError
                data = source.read(65536)
        finally:
            os.close(directory)
        if len(data) == 65536 or hashlib.sha256(data).hexdigest() != _BUILD_INPUTS_SHA256:
            raise OSError
    except (OSError, RuntimeError):
        raise SystemExit("Common 빌드 입력 모듈이 없거나 승인본과 다릅니다") from None
    module = ModuleType("_common.build_inputs")
    # 검증 후 경로를 다시 열거나 기존 pyc를 불러오지 않는다.
    code = compile(data, "_common/build_inputs.py", "exec", dont_inherit=True)
    exec(code, vars(module))  # noqa: S102
    return module


_inputs = _load_build_inputs()


def materialize(repo: Path, revision: str, output: Path) -> dict:
    try:
        return _inputs.materialize(repo, revision, output, run=run)
    except _inputs.BuildInputError as exc:
        raise ContractError(str(exc)) from exc


def verify_context(source: Path, snapshot: dict) -> None:
    try:
        _inputs.verify_context(source, snapshot)
    except _inputs.BuildInputError as exc:
        raise ContractError(str(exc)) from exc


def copy_inputs(source: Path, dockerfile: str, snapshot: dict) -> dict:
    try:
        return _inputs.copy_inputs(source, dockerfile, snapshot)
    except _inputs.BuildInputError as exc:
        raise ContractError(str(exc)) from exc


def public_inputs(value: dict, roles: list[str]) -> dict:
    allowed = set().union(*(PUBLIC_INPUTS[r] for r in roles))
    if not isinstance(value, dict) or not set(value).issubset(allowed):
        raise ContractError("허용되지 않은 public build input")
    for name, content in value.items():
        if (
            not isinstance(content, str)
            or len(content) > 4096
            or any(c in content for c in "\r\n\x00")
        ):
            raise ContractError("잘못된 public build input")
        if name == "NEXT_PUBLIC_API_PORT":
            if not content.isdigit() or not 1 <= int(content) <= 65535:
                raise ContractError("잘못된 public port")
        elif name.endswith("URL") and content:
            try:
                parsed = urlsplit(content)
                _ = parsed.port
            except ValueError as exc:
                raise ContractError("잘못된 public URL") from exc
            if (
                parsed.scheme not in {"http", "https"}
                or not parsed.hostname
                or parsed.username
                or parsed.password
                or parsed.query
                or parsed.fragment
            ):
                raise ContractError(
                    "credential/query가 포함된 URL은 public input이 아닙니다"
                )
    return value


def execute_build(command: list[str], env: dict, log: Path, values: list[str]) -> None:
    with log.open("x") as stream:
        p = subprocess.Popen(
            command,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,
        )
        try:
            for line in p.stdout:
                for value in sorted({v for v in values if v}, key=len, reverse=True):
                    line = line.replace(value, "[REDACTED]")
                stream.write(line)
                stream.flush()
            code = p.wait()
        except BaseException:
            if p.poll() is None:
                os.killpg(p.pid, signal.SIGTERM)
                try:
                    p.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid, signal.SIGKILL)
                    p.wait()
            raise
        finally:
            p.stdout.close()
        if code:
            raise ContractError("normal Docker build 실패; redacted log를 보세요")


def oci_image(path: Path) -> dict:
    with tarfile.open(path) as t:

        def blob(desc):
            if not re.fullmatch("sha256:[0-9a-f]{64}", desc["digest"]):
                raise ContractError("OCI descriptor digest 형식 오류")
            b = t.extractfile("blobs/sha256/" + desc["digest"].split(":")[1]).read()
            if "sha256:" + digest(b) != desc["digest"] or len(b) != desc["size"]:
                raise ContractError("OCI blob hash 불일치")
            return json.loads(b)

        index = json.load(t.extractfile("index.json"))
        descriptors = index["manifests"]
        if len(descriptors) != 1:
            raise ContractError("단일 architecture OCI만 지원합니다")
        manifest = blob(descriptors[0])
        config = blob(manifest["config"])
        for layer in manifest["layers"]:
            if not re.fullmatch("sha256:[0-9a-f]{64}", layer["digest"]):
                raise ContractError("OCI layer digest 형식 오류")
            size = 0
            member = t.extractfile("blobs/sha256/" + layer["digest"].split(":")[1])
            hashed = hashlib.sha256()
            while block := member.read(1024 * 1024):
                hashed.update(block)
                size += len(block)
            if (
                "sha256:" + hashed.hexdigest() != layer["digest"]
                or size != layer["size"]
            ):
                raise ContractError("OCI layer hash 불일치")
        return {
            "Id": manifest["config"]["digest"],
            "Os": config["os"],
            "Architecture": config["architecture"],
            "Config": config["config"],
        }


def build(args, inputs: dict) -> dict:
    repo = args.repo.resolve()
    output = args.output_dir.absolute()
    if (
        output.exists()
        or output.is_relative_to(repo)
        or any(p.is_symlink() for p in output.parents)
    ):
        raise ContractError("새 repo 밖 output directory가 필요합니다")
    output = output.resolve()
    if output.is_relative_to(repo):
        raise ContractError("repo 내부 output을 거부합니다")
    roles = [contract.BUILD_ROLE_IMAGE[r] for r in args.role]
    if len(set(args.role)) != len(args.role):
        raise ContractError("중복 build role")
    # exporter는 argv 내부도 CSV로 읽는다. 파일 생성 전에 dest를 단일 필드로 결박한다.
    oci_outputs = {}
    if args.output == "oci":
        for role in dict.fromkeys(roles):
            record = io.StringIO(newline="")
            csv.writer(record).writerow(
                ["type=oci", "dest=" + str(output / (role + ".oci.tar"))]
            )
            oci_outputs[role] = record.getvalue().removesuffix("\r\n")
    inputs = public_inputs(inputs, roles)
    verify_source(repo, args.revision, args.expected_tree)
    output.mkdir(parents=True, mode=448)
    snapshot = materialize(repo, args.revision, output)
    source = output / "source"
    write_json(output / "source-manifest.json", snapshot)
    artifacts = {}
    for role in dict.fromkeys(roles):
        verify_source(repo, args.revision, args.expected_tree)
        verify_context(source, snapshot)
        dockerfile, target, release_name = contract.BUILD_RECIPES[role]
        if role in {"frontend", "forest-admin-web"} and target != "runner":
            raise ContractError("web production target은 runner여야 합니다")
        copies = copy_inputs(source, dockerfile, snapshot)
        selected = {k: v for k, v in inputs.items() if k in PUBLIC_INPUTS[role]}
        hashes = {k: digest(v.encode()) for k, v in selected.items()}
        input_hash = json_hash(hashes)
        labels = {
            "org.opencontainers.image.source": contract.BUILD_SOURCE,
            "org.opencontainers.image.revision": args.revision,
            "io.kor-travel-forest.source-tree": args.expected_tree,
            "io.kor-travel-forest.build-role": role,
            "io.kor-travel-forest.copy-sha256": copies["sha256"],
            "io.kor-travel-forest.public-input-sha256": input_hash,
        }
        tag = (
            "kor-travel-forest-build:"
            + role
            + "-"
            + args.revision[:12]
            + "-"
            + args.architecture
            + "-"
            + digest(str(output).encode())[:12]
        )
        env = {**os.environ, **selected, release_name: args.revision}
        use_buildx = bool(
            args.output == "oci" or args.builder or args.cache_from or args.cache_to
        )
        cmd = (
            ["docker", "buildx", "build", "--provenance=false"]
            if use_buildx
            else ["docker", "build"]
        )
        if args.builder:
            cmd += ["--builder", args.builder]
        for value in args.cache_from:
            cmd += ["--cache-from", value]
        for value in args.cache_to:
            cmd += ["--cache-to", value]
        cmd += [
            "--platform",
            "linux/" + args.architecture,
            "--file",
            str(source / dockerfile),
            "--tag",
            tag,
        ]
        if target:
            cmd += ["--target", target]
        for key, value in labels.items():
            cmd += ["--label", key + "=" + value]
        for key in [*sorted(selected), release_name]:
            cmd += ["--build-arg", key]
        iid = output / (role + ".iid")
        metadata = output / (role + ".metadata.json")
        if args.output == "docker":
            if use_buildx:
                cmd += ["--load", "--metadata-file", str(metadata)]
            else:
                cmd += ["--iidfile", str(iid)]
        else:
            cmd += ["--output", oci_outputs[role]]
        cmd.append(str(source))
        execute_build(
            cmd, env, output / (role + ".redacted.log"), list(selected.values())
        )
        verify_source(repo, args.revision, args.expected_tree)
        verify_context(source, snapshot)
        if args.output == "docker":
            if use_buildx:
                build_metadata = json.loads(metadata.read_text())
                identities = [build_metadata["containerimage.config.digest"]]
                if "containerimage.digest" in build_metadata:
                    identities.append(build_metadata["containerimage.digest"])
                if any(
                    not isinstance(value, str)
                    or not re.fullmatch("sha256:[0-9a-f]{64}", value)
                    for value in identities
                ):
                    raise ContractError("Buildx metadata digest 형식 오류")
                # store에 따라 config/manifest ID를 반환한다. 고유 빌드 tag로 확인한다.
                image = json.loads(run(["docker", "image", "inspect", tag]))[0]
                if image["Id"] not in identities:
                    raise ContractError("Buildx metadata와 실제 image 불일치")
            else:
                identity = iid.read_text().strip()
                if not re.fullmatch("sha256:[0-9a-f]{64}", identity):
                    raise ContractError("실제 build iid가 없습니다")
                image = json.loads(run(["docker", "image", "inspect", identity]))[0]
                if image["Id"] != identity:
                    raise ContractError("반환 iid와 실제 image 불일치")
        else:
            image = oci_image(output / (role + ".oci.tar"))
        contract.validate_normal_build_image(
            image,
            role,
            args.revision,
            args.architecture,
            args.expected_tree,
            copies["sha256"],
            input_hash,
        )
        artifacts[role] = {
            "imageID": image["Id"],
            "architecture": args.architecture,
            "loaded": args.output == "docker",
            "normalDockerBuild": True,
            "roleProfile": "legacy-disabled-owned-artifact"
            if role in contract.LEGACY_BUILD_ROLES
            else "current-owned-build",
            "dockerfile": dockerfile,
            "COPY": copies,
            "publicInputHashes": hashes,
            "command": cmd,
            "logSHA256": digest((output / (role + ".redacted.log")).read_bytes()),
        }
    receipt = {
        "version": 1,
        "kind": "forest-normal-build",
        "normalDockerBuild": True,
        "mode": "NORMAL_BUILD_ONLY",
        "release_sha": args.revision,
        "tree": args.expected_tree,
        "source": contract.BUILD_SOURCE,
        "architecture": args.architecture,
        "output": args.output,
        "actualApplyAllowed": False,
        "deployReady": False,
        "images": {
            role: artifacts[contract.BUILD_ROLE_IMAGE[role]]["imageID"]
            for role in args.role
        },
        "sourceManifestSHA256": digest((output / "source-manifest.json").read_bytes()),
        "sourceFiles": len(snapshot["files"]),
        "gitlinks": snapshot["gitlinks"],
        "artifacts": artifacts,
    }
    contract.validate_normal_build_marker(receipt)
    write_json(output / "build-receipt.json", receipt)
    return receipt


def write_json(path: Path, value) -> None:
    with path.open("x") as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


class QuietParser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "잘못된 build 옵션입니다. --help의 지원 옵션을 확인하세요.\n")


def arguments(argv=None):
    p = QuietParser(description=__doc__, allow_abbrev=False)
    p.add_argument("--repo", type=Path, default=Path.cwd())
    p.add_argument("--revision", required=True)
    p.add_argument("--expected-tree", required=True)
    p.add_argument(
        "--role",
        choices=sorted(contract.BUILD_ROLE_IMAGE),
        action="append",
        required=True,
    )
    p.add_argument("--architecture", choices=["amd64", "arm64"], required=True)
    p.add_argument("--output", choices=["docker", "oci"], default="docker")
    p.add_argument("--output-dir", type=Path, required=True)
    p.add_argument("--builder", help="기존 persistent Buildx builder 이름")
    p.add_argument(
        "--cache-from", action="append", default=[], help="Buildx cache import 사양. 반복 가능"
    )
    p.add_argument(
        "--cache-to", action="append", default=[], help="Buildx cache export 사양. 반복 가능"
    )
    p.add_argument(
        "--public-inputs",
        type=Path,
        help="허용 public 값의 JSON. -는 stdin이며 값은 argv/log에 출력하지 않는다.",
    )
    a = p.parse_args(argv)
    if not re.fullmatch("[0-9a-f]{40}", a.revision) or not re.fullmatch(
        "[0-9a-f]{40}", a.expected_tree
    ):
        p.error("invalid identity")
    return a


def terminate_owned_build(signum, frame) -> None:
    raise InterruptedError("정상 build 취소 요청")


def main(argv=None) -> int:
    a = arguments(argv)
    os.umask(63)
    signal.signal(signal.SIGTERM, terminate_owned_build)
    try:
        data = {}
        if a.public_inputs:
            text = (
                sys.stdin.read(65537)
                if str(a.public_inputs) == "-"
                else a.public_inputs.read_text()
            )
            if len(text) > 65536:
                raise ContractError("public input JSON 크기 초과")
            data = json.loads(text)
        result = build(a, data)
        print(
            json.dumps(
                {
                    "release_sha": result["release_sha"],
                    "images": result["images"],
                    "receipt": str(a.output_dir / "build-receipt.json"),
                    "actualApplyAllowed": False,
                }
            )
        )
        return 0
    except (
        ContractError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        tarfile.TarError,
    ) as exc:
        print("build-only 거부: " + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
