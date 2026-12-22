"""CI shard 기록 pytest plugin — `-p pytest_ci_record`로 켠다(PYTHONPATH에 scripts/ci).

`BACKEND_CI_RECORD_DIR`의 record.json에 남긴다.
- executed: 실제로 setup 단계에 들어간 node id(건너뛴 시험 포함). shard 합집합 검증용.
- file_durations: 파일별 setup+call+teardown 합(초). shard 계획용 소요 시간 갱신에 쓴다.
- phase_seconds: setup·call·teardown 단계별 합(초). fixture 고정 비용 추적용.
- accessed: 이 프로세스가 읽기로 연 저장소 파일 중 backend/ 밖의 것. 경로 기반 생략 판정 검증용.
  같은 프로세스의 open만 본다(하위 프로세스가 읽는 파일·존재 확인·디렉터리 목록은 기록하지 않는다).
"""

from __future__ import annotations

import json
import os
import sys
import time
from collections import defaultdict
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[2] / "backend"
_REPO_PREFIX = str(_BACKEND.parent) + os.sep
_BACKEND_PREFIX = str(_BACKEND) + os.sep
_accessed: set[str] = set()
_executed: list[str] = []
_durations: dict[str, float] = defaultdict(float)
_phases: dict[str, float] = defaultdict(float)
_started = time.monotonic()
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC


def _audit(event: str, args: tuple) -> None:
    if event != "open":
        return
    path, mode, flags = args
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    elif not isinstance(path, str):
        return
    if mode is not None:
        if any(ch in mode for ch in "wax+"):
            return
    elif flags & _WRITE_FLAGS:
        return
    full = path if os.path.isabs(path) else os.path.join(os.getcwd(), path)
    full = os.path.normpath(full)
    if full.startswith(_REPO_PREFIX) and not full.startswith(_BACKEND_PREFIX):
        _accessed.add(full[len(_REPO_PREFIX):].replace(os.sep, "/"))


if os.environ.get("BACKEND_CI_RECORD_DIR"):
    sys.addaudithook(_audit)


def pytest_runtest_logreport(report) -> None:
    if report.when == "setup":
        _executed.append(report.nodeid)
    _durations[report.nodeid.split("::", 1)[0]] += report.duration
    _phases[report.when] += report.duration


def pytest_sessionfinish(session, exitstatus) -> None:
    target = os.environ.get("BACKEND_CI_RECORD_DIR")
    if not target:
        return
    out = Path(target)
    out.mkdir(parents=True, exist_ok=True)
    (out / "record.json").write_text(
        json.dumps(
            {
                "executed": _executed,
                "file_durations": {f: round(s, 3) for f, s in sorted(_durations.items())},
                "accessed": sorted(_accessed),
                "session_seconds": round(time.monotonic() - _started, 1),
                "phase_seconds": {when: round(s, 1) for when, s in sorted(_phases.items())},
                "exitstatus": int(exitstatus),
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )
