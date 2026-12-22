"""Expire Forest compute logs in the production code server's local state mount.

구현은 `kortravelcommon.dagster_compute_log_retention`이 정본이다. 이 모듈은 forest 정책 하나만 두고
Manager 유지보수 실행기가 부르는 `python -I -m app.dagster.compute_log_retention --dry-run|--apply` 이름을 유지한다.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import Any

from kortravelcommon import dagster_compute_log_retention as _common
from kortravelcommon.dagster import PROJECT_TAG
from kortravelcommon.dagster_compute_log_retention import (
    LOCATION_TAG,
    SUFFIXES,
    Report,
    RetentionPolicy,
    RetentionUnavailable,
    run_cli,
)

__all__ = [
    "HOLD_TAG", "LOCATION", "LOCATION_TAG", "POLICY", "PROJECT_TAG", "RETENTION", "STATE", "SUFFIXES", "WRITE_GRACE",
    "Report", "RetentionUnavailable", "main", "sweep",
]

STATE = Path("/opt/dagster/state")
LOCATION = "kor-travel-forest"
HOLD_TAG = "kortravelforest/compute-log-retention-hold"
RETENTION = timedelta(hours=168)
WRITE_GRACE = timedelta(hours=1)

POLICY = RetentionPolicy(
    location=LOCATION, project="forest", hold_tag=HOLD_TAG,
    state_root=PurePosixPath(STATE.as_posix()), retention=RETENTION, write_grace=WRITE_GRACE,
)


def sweep(instance: Any, state: Path, now: datetime, report: Report) -> None:
    """`state` 아래 `compute_logs` namespace를 한 번 훑는다(시험은 임시 디렉터리를 준다)."""
    _common.sweep(instance, POLICY, now, report, state=state)


def main(argv: list[str] | None = None) -> int:
    return run_cli(POLICY, argv)


if __name__ == "__main__":
    raise SystemExit(main())
