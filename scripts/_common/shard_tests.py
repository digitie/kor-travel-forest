# SPDX-License-Identifier: GPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"""pytest를 여러 조각으로 나누고, 조각의 합이 전체와 같은지 확인한다. 표준 라이브러리만 쓴다.

조각마다:
    pytest <경로> --collect-only -q -p no:cacheprovider > "$REC/collected.txt"
    python shard_tests.py plan --collected "$REC/collected.txt" --durations <시간.json> --shards 4 --shard 1 --out files.txt
    KT_SHARD_RECORD="$REC/record.json" PYTHONPATH=<이 폴더> pytest -p shard_tests $(cat files.txt)
모든 조각이 끝난 뒤:
    python shard_tests.py verify --records <조각 폴더들의 부모> --shards 4 [--durations-out 시간.json]

`-p shard_tests`로 부르면 실제로 돈 시험과 파일별 시간을 적는 pytest plugin이 된다. pytest-xdist와 함께 써도 된다.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import os
from pathlib import Path
import re
import sys

BALANCE = 1.2


def read_collected(path: Path) -> list[str]:
    raw = path.read_text(encoding="utf-8").splitlines()
    lines = [line.strip() for line in raw if line.strip()]
    if any(line.startswith("INTERNALERROR") for line in lines):
        raise ValueError(f"{path}: 수집 중 INTERNALERROR가 있었다")
    # node id 목록 뒤 첫 빈 줄부터는 경고 요약이다. 거기에도 node id가 나온다.
    head = raw[: raw.index("")] if "" in raw else raw
    ids = [line.strip() for line in head if "::" in line]
    footer = re.fullmatch(r"(\d+) tests? collected in .*", lines[-1]) if lines else None
    if not ids or footer is None or int(footer.group(1)) != len(ids):
        raise ValueError(f"{path}: 수집 요약이 시험 {len(ids)}개와 맞지 않는다")
    repeated = [node for node, count in Counter(ids).items() if count > 1]
    if repeated:
        raise ValueError(f"{path}: 같은 시험이 두 번 수집됐다: {repeated[:5]}")
    return ids


def file_of(node: str) -> str:
    return node.split("::", 1)[0]


def build_plan(
    ids: list[str], durations: dict[str, float], shards: int, *, default_seconds_per_test: float = 1.0,
) -> list[list[str]]:
    """파일을 긴 것부터 가장 가벼운 조각에 넣는다. 입력이 같으면 결과도 같다."""
    if shards < 1:
        raise ValueError("시험 조각은 하나 이상이어야 한다")
    counts = Counter(file_of(node) for node in ids)
    known = sorted(durations[name] / count for name, count in counts.items() if name in durations)
    typical = known[len(known) // 2] if known else default_seconds_per_test
    weight = {name: durations.get(name, count * typical) for name, count in counts.items()}
    loads, plan = [0.0] * shards, [[] for _ in range(shards)]
    for name in sorted(weight, key=lambda item: (-weight[item], item)):
        target = min(range(shards), key=lambda index: (loads[index], index))
        loads[target] += weight[name]
        plan[target].append(name)
    if not all(plan):
        raise ValueError(f"시험 파일 {len(weight)}개를 조각 {shards}개로 나눌 수 없다")
    # 조각 안에서는 나누지 않았을 때와 같은 순서로 돈다.
    order = {name: index for index, name in enumerate(dict.fromkeys(file_of(node) for node in ids))}
    return [sorted(names, key=order.__getitem__) for names in plan]


def verify(records: Path, shards: int) -> tuple[list[str], dict[str, float], list[str]]:
    """문제 목록, 파일별 시간, 표 줄을 돌려준다."""
    folders = sorted(path for path in records.iterdir() if path.is_dir())
    if len(folders) != shards:
        raise ValueError(f"조각 기록이 {len(folders)}개다. {shards}개가 있어야 한다")
    collected = [read_collected(folder / "collected.txt") for folder in folders]
    problems = [] if all(ids == collected[0] for ids in collected) else ["조각마다 수집한 시험 목록이 다르다"]
    executed: Counter[str] = Counter()
    durations: dict[str, float] = defaultdict(float)
    rows, lengths = ["| 조각 | 시험 | 시간(초) |", "|---|---|---|"], []
    for folder in folders:
        record = json.loads((folder / "record.json").read_text(encoding="utf-8"))
        executed.update(record["executed"])
        for name, length in record["durations"].items():
            durations[name] += length
        lengths.append(record["seconds"])
        rows.append(f"| {folder.name} | {len(record['executed'])} | {record['seconds']:.0f} |")
    expected = set(collected[0])
    for label, nodes in (("돌지 않은 시험", expected - set(executed)), ("전체 목록에 없는 시험", set(executed) - expected),
                         ("두 번 돈 시험", {node for node, count in executed.items() if count > 1})):
        if nodes:
            problems.append(f"{label} {len(nodes)}개: {sorted(nodes)[:10]}")
    ratio = max(lengths) / (sum(lengths) / len(lengths)) if sum(lengths) else 1.0
    rows.append(f"| 전체 {len(expected)} | {sum(executed.values())} | 가장 긴 조각 ÷ 평균 {ratio:.2f} |")
    if ratio > BALANCE:
        print(f"::warning title=조각 균형::가장 긴 조각이 평균의 {ratio:.2f}배다. 시간 파일을 갱신한다(CI-50)")
    return problems, {name: round(length, 2) for name, length in sorted(durations.items())}, rows


class _Recorder:
    def __init__(self, path: str) -> None:
        self.path, self.executed, self.durations = Path(path), [], defaultdict(float)
        self.seconds = 0.0

    def pytest_sessionstart(self, session) -> None:
        import time
        self.started = time.monotonic()

    def pytest_runtest_logreport(self, report) -> None:
        self.durations[file_of(report.nodeid)] += report.duration
        # setup은 건너뛴 시험을 포함해 모든 시험에 한 번 있다.
        if report.when == "setup":
            self.executed.append(report.nodeid)

    def pytest_sessionfinish(self, session) -> None:
        import time
        self.path.write_text(json.dumps({"executed": self.executed, "durations": self.durations,
                                         "seconds": time.monotonic() - self.started}), encoding="utf-8")


def pytest_configure(config) -> None:
    # xdist worker의 보고는 controller로 모인다. worker가 같은 파일을 덮어쓰지 않게 한다.
    path = os.environ.get("KT_SHARD_RECORD")
    if path and not hasattr(config, "workerinput"):
        config.pluginmanager.register(_Recorder(path), "kt-shard-recorder")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("plan", help="이 조각이 돌릴 파일 목록을 쓴다")
    one.add_argument("--collected", type=Path, required=True)
    one.add_argument("--durations", type=Path, required=True, help="파일별 초(JSON). 없으면 시험 수로 나눈다")
    one.add_argument("--shards", type=int, required=True)
    one.add_argument("--shard", type=int, required=True)
    one.add_argument("--out", type=Path, required=True)
    two = commands.add_parser("verify", help="조각의 합이 전체와 같은지 확인한다")
    two.add_argument("--records", type=Path, required=True)
    two.add_argument("--shards", type=int, required=True)
    two.add_argument("--durations-out", type=Path)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    try:
        if args.command == "plan":
            if not 1 <= args.shard <= args.shards:
                raise ValueError(f"조각 번호 {args.shard}는 1~{args.shards}이어야 한다")
            durations = json.loads(args.durations.read_text(encoding="utf-8")) if args.durations.is_file() else {}
            files = build_plan(read_collected(args.collected), durations, args.shards)[args.shard - 1]
            args.out.write_text("".join(f"{name}\n" for name in files), encoding="utf-8")
            print(f"조각 {args.shard}/{args.shards}: 파일 {len(files)}개")
            return 0
        problems, durations, rows = verify(args.records, args.shards)
    except (ValueError, OSError, KeyError) as error:
        print(f"::error title=시험 조각::{type(error).__name__}: {error}")
        return 1
    print("\n".join(rows))
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as handle:
            handle.write("\n".join(rows) + "\n")
    if args.durations_out:
        args.durations_out.write_text(json.dumps(durations, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    for problem in problems:
        print(f"::error title=시험 조각::{problem}")
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
