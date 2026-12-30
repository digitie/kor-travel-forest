# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
# Origin: kor-travel-transport@e366a4b7 scripts/build-images.py
# Derived-From: kor-travel-forest@160c2dba scripts/build-images.py
# Modified: 2026-12-30 — 단일 플랫폼 OCI 산출물 검증과 오류 처리를 분리했다.
"""단일 플랫폼 OCI tar의 참조를 검증하고 Docker inspect와 같은 이미지 정보를 돌려준다."""

import hashlib
import json
import re
import tarfile
from pathlib import Path

__all__ = ["OCIImageError", "oci_image"]


class OCIImageError(ValueError):
    """단일 이미지의 내용과 식별자를 확인할 수 없다."""


def _read_image(archive: tarfile.TarFile) -> dict:
    members = {}
    for item in archive:
        if item.name == "index.json" or item.name.startswith("blobs/sha256/"):
            if item.name in members:
                raise OCIImageError("OCI tar에 같은 경로가 두 번 나옵니다")
            members[item.name] = item

    def member(name: str):
        info = members.get(name)
        if info is None or not info.isfile():
            raise OCIImageError("OCI 파일이 없거나 일반 파일이 아닙니다")
        return archive.extractfile(info)

    def blob(desc: dict, *, layer: bool = False):
        kind = "layer" if layer else "blob"
        digest, size = desc["digest"], desc["size"]
        if not re.fullmatch("sha256:[0-9a-f]{64}", digest) or type(size) is not int or size < 0:
            raise OCIImageError(f"OCI {kind} descriptor 형식 오류")
        hashed = hashlib.sha256()
        length = 0
        data = bytearray()
        with member("blobs/sha256/" + digest[7:]) as stream:
            while block := stream.read(1024 * 1024):
                hashed.update(block)
                length += len(block)
                if not layer:
                    data.extend(block)
        if length != size or "sha256:" + hashed.hexdigest() != digest:
            raise OCIImageError(f"OCI {kind} 크기 또는 해시 불일치")
        if not layer:
            return json.loads(data)

    with member("index.json") as stream:
        descriptors = json.load(stream)["manifests"]
    if not isinstance(descriptors, list) or len(descriptors) != 1:
        raise OCIImageError("단일 플랫폼 OCI만 지원합니다")
    manifest = blob(descriptors[0])
    config = blob(manifest["config"])
    if not isinstance(manifest["layers"], list) or not isinstance(config["config"], dict):
        raise OCIImageError("OCI 레이어 또는 이미지 설정 형식 오류")
    for layer in manifest["layers"]:
        blob(layer, layer=True)
    return {
        "Id": manifest["config"]["digest"],
        "Os": config["os"],
        "Architecture": config["architecture"],
        "Config": config["config"],
    }


def oci_image(path: Path) -> dict:
    """이미지 ID는 검증한 config digest다. 역할·라벨·목표 플랫폼은 호출자가 확인한다."""
    try:
        with tarfile.open(path) as archive:
            return _read_image(archive)
    except OCIImageError:
        raise
    except (tarfile.TarError, EOFError, OSError, ValueError, KeyError, TypeError) as exc:
        raise OCIImageError("OCI tar 또는 이미지 정보가 올바르지 않습니다") from exc
