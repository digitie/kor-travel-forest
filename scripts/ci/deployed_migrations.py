#!/usr/bin/env python3
"""운영에 배포한 migration 파일이 그 뒤에 바뀌지 않는지 검사한다. 표준 라이브러리와 git만 쓴다.

기준은 `backend/alembic/deployed.sha256`이다. 배포한 파일의 SHA-256과 이름을 `sha256sum`과 같은 모양으로 적는다. 첫 배포 전에는 비어 있어
`0001_initial.py`를 자유롭게 고칠 수 있다. 배포한 뒤 `record`로 적으면 그때부터 막힌다.

    python3 scripts/ci/deployed_migrations.py record <배포한 커밋>   # 배포한 뒤 한 번. 바뀐 목록을 PR로 올린다
    python3 scripts/ci/deployed_migrations.py check --base <기준>    # CI

1. 목록에 있는 파일은 있어야 하고 내용이 같아야 한다.
2. 기준 브랜치의 목록에 있던 줄은 지우거나 바꿀 수 없다.
3. 목록에 없는 파일은 하나까지다. 배포하지 않은 변경은 그 파일에 모은다. 배포하고 적는 것을 잊은 채 다음 파일을 더하면 여기서 걸린다.
"""

from __future__ import annotations

import argparse
import hashlib
import re
import subprocess
import sys
from pathlib import Path

LIST = "backend/alembic/deployed.sha256"
VERSIONS = "backend/alembic/versions"
_LINE = re.compile(r"(?P<digest>[0-9a-f]{64})  (?P<name>[A-Za-z0-9_]+\.py)")


def parse(text: str) -> dict[str, str]:
    found: dict[str, str] = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        match = _LINE.fullmatch(line)
        if match is None or match["name"] in found:
            raise SystemExit(f"{LIST}:{number}: `<sha256>  <파일 이름>` 한 줄씩, 겹치지 않게 적는다")
        found[match["name"]] = match["digest"]
    return found


def digest(content: bytes) -> str:
    """Windows checkout의 줄바꿈은 무시한다."""
    return hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest()


def git(root: Path, *args: str) -> bytes | None:
    result = subprocess.run(["git", "-C", str(root), *args], capture_output=True, check=False)
    return result.stdout if result.returncode == 0 else None


def check(root: Path, base: str | None) -> list[str]:
    recorded = parse((root / LIST).read_text(encoding="utf-8"))
    files = {path.name: digest(path.read_bytes()) for path in sorted((root / VERSIONS).glob("*.py"))}
    problems = [f"{VERSIONS}/{name}: 배포한 파일이다. 고치거나 지우지 말고 새 파일을 더한다"
                for name, expected in recorded.items() if files.get(name) != expected]
    pending = [name for name in files if name not in recorded]
    if len(pending) > 1:
        problems.append(f"배포 기록이 없는 파일이 둘 이상이다({', '.join(pending)}). 배포한 것은 `record`로 적고, "
                        "배포하지 않은 것은 한 파일로 합친다")
    if base is not None:
        if git(root, "rev-parse", "--verify", f"{base}^{{commit}}") is None:
            raise SystemExit(f"기준 커밋을 찾지 못했다: {base}")
        before = git(root, "show", f"{base}:{LIST}")
        for name, expected in parse((before or b"").decode("utf-8")).items():
            if recorded.get(name) != expected:
                problems.append(f"{LIST}: {name}의 배포 기록을 지우거나 바꿨다")
    return problems


def record(root: Path, release: str) -> list[str]:
    """배포한 커밋의 migration 파일을 목록에 더한다. 지금 파일이 그 커밋과 다르면 적지 않는다."""
    listing = git(root, "ls-tree", "--name-only", f"{release}:{VERSIONS}")
    if listing is None:
        raise SystemExit(f"배포한 커밋을 찾지 못했다: {release}")
    target = root / LIST
    recorded, added = parse(target.read_text(encoding="utf-8")), []
    for name in sorted(item for item in listing.decode().split() if item.endswith(".py") and item not in recorded):
        deployed = digest(git(root, "show", f"{release}:{VERSIONS}/{name}") or b"")
        current = root / VERSIONS / name
        if not current.is_file() or digest(current.read_bytes()) != deployed:
            raise SystemExit(f"{VERSIONS}/{name}: 배포한 내용과 지금 파일이 다르다. 배포한 내용으로 되돌리고 바뀐 부분은 새 파일로 옮긴다")
        added.append(f"{deployed}  {name}")
    if added:
        with target.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write("\n".join(added) + "\n")
    return added


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="배포한 migration 파일의 수정을 막는다")
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check").add_argument("--base")
    commands.add_parser("record").add_argument("release")
    args = parser.parse_args(argv)
    if args.command == "record":
        added = record(args.root, args.release)
        print("\n".join(added) or "더할 것이 없다")
        return 0
    problems = check(args.root, args.base)
    for problem in problems:
        print(problem, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
