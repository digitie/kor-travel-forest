#!/usr/bin/env python3
"""운영 배포 임시 파일을 검증한 checkout과 같은 디스크의 전용 디렉터리에만 만든다."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import sys

APP = Path("/home/digitie/apps/kor-travel-forest")
# n150은 SSD 하나(root filesystem)를 쓴다. checkout은 rsync --delete 대상이라 그 밖에 둔다.
BUILD = Path("/home/digitie/apps/.kor-travel-forest-build")

LOCK = ".kor-travel-forest-deploy.lock"


def _others_can_write(path: Path) -> bool:
    return bool(path.lstat().st_mode & (stat.S_IWGRP | stat.S_IWOTH))


def validate_permissions(app: Path, build: Path) -> None:
    """Manager가 교체 직전에 보는 조건을 복사하기 전에 본다. 상위 폴더와 잠금 파일을 소유자만 쓸 수 있어야 한다."""
    for directory in {*app.parents, *build.parents}:
        info = directory.lstat()
        # /tmp처럼 남의 항목을 바꿀 수 없는 폴더는 넘긴다(시험이 쓴다). Manager는 더 좁게 허용한다.
        sticky = info.st_uid == 0 and info.st_mode & stat.S_ISVTX
        if _others_can_write(directory) and not sticky:
            raise ValueError("parent directory writable by group or others")
    lock = build / LOCK
    try:
        info = lock.lstat()
    except FileNotFoundError:
        return
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise ValueError("unsafe deploy lock file")
    if _others_can_write(lock):
        raise ValueError("deploy lock writable by group or others")


def validate_storage(app: Path, build: Path) -> Path:
    resolved = app.resolve(strict=True)
    stage_root = build.resolve(strict=True)
    if not resolved.is_dir() or not stage_root.is_dir():
        raise ValueError("required directories absent")
    metadata = stage_root.stat()
    if metadata.st_uid != os.getuid() or metadata.st_mode & 0o777 != 0o700:
        raise ValueError("unsafe staging owner or mode")
    environment = (resolved / ".env.prod").resolve(strict=True)
    if not environment.is_file():
        raise ValueError("environment absent")
    device = resolved.stat().st_dev
    if any(path.stat().st_dev != device for path in (stage_root, environment)):
        raise ValueError("wrong storage device")
    # tmpfs·overlay·네트워크 mount가 아니라 로컬 블록 장치인지 확인한다.
    for path in (resolved, stage_root, environment):
        mount = subprocess.run(
            ["findmnt", "-T", str(path), "-n", "-o", "SOURCE"],
            capture_output=True, text=True, timeout=10, check=True,
        ).stdout.strip()
        if not mount.startswith("/dev/"):
            raise ValueError("not a local block device")
    if not os.access(stage_root, os.W_OK | os.X_OK):
        raise ValueError("staging not writable")
    # Manager는 잠금 파일의 경로에 링크를 허용하지 않는다. checkout의 링크는 허용한다.
    if stage_root != build:
        raise ValueError("symlinked staging path")
    validate_permissions(resolved, stage_root)
    return build


def main(argv=None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--app-dir", required=True)
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    try:
        if args.app_dir != str(APP):
            raise ValueError("unapproved app directory")
        root = validate_storage(APP, BUILD)
        if not args.check_only:
            # mkdtemp는 기존 경로를 재사용하지 않으며 mode0700으로 만든다.
            print(tempfile.mkdtemp(prefix="forest-deploy.", dir=root))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        # ValueError의 문구는 위에서 정한 고정 문구뿐이다. 다른 오류는 경로가 섞일 수 있어 종류만 적는다.
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        print(f"배포 거절: 승인된 checkout과 staging 효과 검증 실패. reason={reason}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
