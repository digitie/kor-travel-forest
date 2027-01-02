#!/usr/bin/env python3
"""CI 보조 도구 — 변경 경로 판정, pytest shard 계획, shard 합집합 검증.

표준 라이브러리만 쓴다(`changes`·`verify`는 uv 환경 없이 runner의 python3로 돈다).

- `changes`: PR이 backend 결과에 영향을 줄 수 있는 경로를 하나라도 바꿨는지 판정한다.
  판정은 보수적이다. 아래 SKIP 영역(프런트엔드·문서·agent 문서) 밖의 경로는 모두 backend 영향으로 보고,
  SKIP 영역 안이어도 backend 시험이 읽는 파일(KEEP)은 영향으로 본다.
- `e2e-changes`: PR이 관리 화면 시험(isolated-e2e)을 돌려야 하는 경로를 바꿨는지 판정한다.
- `plan`: `pytest --collect-only -q` 결과를 파일 단위로 묶어 저장된 파일별 소요 시간으로 N개 shard에
  결정적으로 나눈다(LPT). 같은 입력이면 모든 shard가 같은 계획을 얻는다.
- `verify`: 각 shard가 실제 실행한 node id의 합집합이 전체 수집 목록과 정확히 같은지(누락·중복 없음),
  shard가 읽은 저장소 파일이 모두 `changes`에서 backend 영향으로 판정되는지 검사한다.
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import os
import sys
from collections import Counter, defaultdict
from pathlib import Path, PurePosixPath

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "_common"))
from ci_changed_paths import changed_or_none

# backend 시험·검사와 무관한 영역. 이 영역 밖은 모두 backend 영향이다.
SKIP_PREFIXES = (
    "docs/",
    "packages/kor-travel-forest-admin/frontend/",
    "packages/kor-travel-forest-web/",
    ".claude/",
    ".codex/",
    ".agents/",
)
# SKIP 영역 안이어도 backend 시험·검사가 읽는 파일. 실제 읽기는 `verify`가 shard 기록으로 다시 확인한다.
KEEP_EXACT = frozenset({
    "docs/openapi.json",  # export_openapi.py --check, test_lifespan
    "docs/current-state.md",  # test_docs_current_paths
    "docs/runbooks/deployment.md",  # test_docs_current_paths
    "docs/design/2027-01-02-public-new-data-examples.json",  # test_public_api
    "docs/architecture/added-sources.md",  # test_added_sources
    "docs/architecture/shared-db-dagster.md",  # test_deploy_prod_remote_guard
    "packages/kor-travel-forest-web/package.json",  # test_required_checks
})
# 이미지·배포 계약 시험이 읽거나 glob하는 파일 이름.
KEEP_NAME_PATTERNS = ("Dockerfile*", "*.dockerignore", ".env*")
# 관리 UI는 backend 시험이 TS/JS 원본 전체를 훑는다(test_forest_admin_contract·test_forest_production_ports 등).
ADMIN_FRONTEND = "packages/kor-travel-forest-admin/frontend/"
ADMIN_SKIP_SUFFIXES = frozenset({
    ".css", ".scss", ".md", ".mdx", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".woff", ".woff2",
})

# 관리 화면 시험과 이미지 확인이 보는 경로(fnmatch, `*`는 `/`도 지난다). Ops 전환 시험이 백엔드를 실제로 띄우므로 기동에 쓰는 파일의 일부를 넣는다.
# forest-admin-isolated-e2e.yml의 push 경로와 같아야 한다.
E2E_PATTERNS = (
    ADMIN_FRONTEND + "*",
    "backend/app/main.py",
    "backend/app/models.py",
    "backend/app/core/*",
    "backend/app/db/*",
    "backend/alembic/*",
    "backend/alembic.ini",
    "backend/pyproject.toml",
    "backend/uv.lock",
    "deploy/healthcheck-curl/*",
    "scripts/verify-web-runtime.cjs",
    ".dockerignore",
    ".github/workflows/forest-admin-isolated-e2e.yml",
    "scripts/ci/backend_ci.py",
    "scripts/_common/ci_changed_paths.py",
)


def is_e2e_affecting(path: str) -> bool:
    """관리 화면 시험을 돌려야 하는 경로면 True."""
    return any(fnmatch.fnmatchcase(path, pattern) for pattern in E2E_PATTERNS)


def is_backend_affecting(path: str) -> bool:
    """저장소 루트 기준 POSIX 경로가 backend 시험 결과에 영향을 줄 수 있으면 True."""
    if path in KEEP_EXACT:
        return True
    name = PurePosixPath(path).name
    if any(fnmatch.fnmatchcase(name, pattern) for pattern in KEEP_NAME_PATTERNS):
        return True
    if path.startswith(ADMIN_FRONTEND):
        return PurePosixPath(path).suffix.lower() not in ADMIN_SKIP_SUFFIXES
    if path.startswith(SKIP_PREFIXES):
        return False
    # 루트의 사람용 Markdown(AGENTS.md, README.md 등)만 건너뛴다. 하위 경로의 .md는 영향으로 본다.
    if "/" not in path and path.endswith(".md"):
        return False
    return True


def _write_output(name: str, value: str) -> None:
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"{name}={value}\n")
    print(f"{name}={value}")


def cmd_changes(args: argparse.Namespace) -> int:
    name, affects = args.output, args.affects
    paths = changed_or_none(args.base, head=args.head)
    if paths is None:
        _write_output(name, "true")
        return 0
    paths.sort()
    affecting = [p for p in paths if affects(p)]
    print(f"변경 파일 {len(paths)}개, {name} 영향 {len(affecting)}개")
    for path in affecting[:50]:
        print(f"  {name} 영향: {path!r}")
    if len(affecting) > 50:
        print(f"  … 외 {len(affecting) - 50}개")
    # 빈 diff는 판정 근거가 없으므로 실행한다.
    _write_output(name, "true" if affecting or not paths else "false")
    return 0


def read_collected(path: Path) -> list[str]:
    import shard_tests

    try:
        return shard_tests.read_collected(path)
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc)) from None


def build_plan(ids: list[str], durations: dict[str, float], shards: int) -> list[list[str]]:
    import shard_tests

    try:
        plan = shard_tests.build_plan(ids, durations, shards, default_seconds_per_test=0.7)
    except ValueError as exc:
        raise SystemExit(str(exc)) from None
    # 기존 실행 순서는 수집 순서가 아니라 조각 안의 경로순이다.
    return [sorted(files) for files in plan]


def cmd_plan(args: argparse.Namespace) -> int:
    ids = read_collected(Path(args.collected))
    durations = json.loads(Path(args.durations).read_text(encoding="utf-8")) if Path(args.durations).is_file() else {}
    plan = build_plan(ids, durations, args.shards)
    if not 1 <= args.shard <= args.shards:
        raise SystemExit(f"shard {args.shard}는 1..{args.shards} 범위가 아니다")
    files = plan[args.shard - 1]
    Path(args.out).write_text("".join(f"{f}\n" for f in files), encoding="utf-8")
    counts = Counter(node.split("::", 1)[0] for node in ids)
    for index, shard_files in enumerate(plan, start=1):
        estimate = sum(durations.get(f, 0.0) for f in shard_files)
        marker = " <- 이 shard" if index == args.shard else ""
        print(f"shard {index}: 파일 {len(shard_files)}개, 시험 {sum(counts[f] for f in shard_files)}개, "
              f"저장 소요 합 {estimate:.0f}s{marker}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    root = Path(args.records)
    shard_dirs = sorted(p for p in root.iterdir() if p.is_dir())
    if len(shard_dirs) != args.shards:
        raise SystemExit(f"shard 기록 {len(shard_dirs)}개 — {args.shards}개가 필요하다: {[p.name for p in shard_dirs]}")
    failures: list[str] = []
    collected_sets = {tuple(read_collected(d / "collected.txt")) for d in shard_dirs}
    if len(collected_sets) != 1:
        failures.append("shard마다 전체 수집 목록이 다르다(계획이 결정적이지 않다)")
    expected = list(next(iter(collected_sets)))
    executed: Counter[str] = Counter()
    durations: dict[str, float] = defaultdict(float)
    accessed: set[str] = set()
    for shard_dir in shard_dirs:
        record = json.loads((shard_dir / "record.json").read_text(encoding="utf-8"))
        executed.update(record["executed"])
        for file, seconds in record["file_durations"].items():
            durations[file] += seconds
        accessed.update(record["accessed"])
        print(f"{shard_dir.name}: 시험 {len(record['executed'])}개, 소요 합 {sum(record['file_durations'].values()):.0f}s, "
              f"pytest 세션 {record['session_seconds']:.0f}s, 단계 {record.get('phase_seconds', {})}")
    missing = sorted(set(expected) - set(executed))
    extra = sorted(set(executed) - set(expected))
    duplicated = sorted(node for node, count in executed.items() if count > 1)
    if missing:
        failures.append(f"어느 shard도 실행하지 않은 시험 {len(missing)}개: {missing[:10]}")
    if extra:
        failures.append(f"전체 수집에 없는 시험 {len(extra)}개: {extra[:10]}")
    if duplicated:
        failures.append(f"두 shard 이상에서 실행된 시험 {len(duplicated)}개: {duplicated[:10]}")
    unclassified = sorted(path for path in accessed if not is_backend_affecting(path))
    if unclassified:
        failures.append(
            "backend 시험이 읽었지만 경로 판정이 backend 무관으로 보는 파일 — "
            f"scripts/ci/backend_ci.py KEEP 목록에 추가한다: {unclassified}"
        )
    print(f"전체 수집 {len(expected)}개, 실행 {sum(executed.values())}개, backend 밖 읽은 파일 {len(accessed)}개")
    if args.durations_out:
        Path(args.durations_out).write_text(
            json.dumps({f: round(s, 2) for f, s in sorted(durations.items())}, ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8",
        )
    for failure in failures:
        print(f"::error::{failure}")
    return 1 if failures else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for command, output, affects in (
        ("changes", "backend", is_backend_affecting), ("e2e-changes", "e2e", is_e2e_affecting),
    ):
        changes = sub.add_parser(command)
        changes.add_argument("--base", required=True)
        changes.add_argument("--head", required=True)
        changes.set_defaults(func=cmd_changes, output=output, affects=affects)
    plan = sub.add_parser("plan")
    plan.add_argument("--collected", required=True)
    plan.add_argument("--durations", required=True)
    plan.add_argument("--shards", type=int, required=True)
    plan.add_argument("--shard", type=int, required=True)
    plan.add_argument("--out", required=True)
    plan.set_defaults(func=cmd_plan)
    verify = sub.add_parser("verify")
    verify.add_argument("--records", required=True)
    verify.add_argument("--shards", type=int, required=True)
    verify.add_argument("--durations-out")
    verify.set_defaults(func=cmd_verify)
    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
