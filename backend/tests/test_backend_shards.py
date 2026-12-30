"""pytest 수집을 끝까지 확인하고 조각별 파일 순서를 유지한다."""

import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts/ci/backend_ci.py"
_SPEC = importlib.util.spec_from_file_location("backend_ci", _SCRIPT)
ci = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ci)


@pytest.mark.parametrize("listing", [
    "",
    "a::x",
    "a::x\n\n2 tests collected in 1s",
    "a::x\na::x\n\n2 tests collected in 1s",
    "a::x\n\nINTERNALERROR> x\n1 test collected in 1s",
])
def test_invalid_collection_aborts(tmp_path, listing):
    path = tmp_path / "collected.txt"
    path.write_text(listing, encoding="utf-8")
    with pytest.raises(SystemExit):
        ci.read_collected(path)


def test_warning_summary_and_path_order(tmp_path):
    path = tmp_path / "collected.txt"
    ids = [f"{name}.py::test" for name in "dbca"]
    path.write_text("\n".join(ids) + "\n\nc.py::test\n4 tests collected in 1s\n", encoding="utf-8")
    assert ci.read_collected(path) == ids
    assert ci.build_plan(ids, {}, 2) == [["a.py", "c.py"], ["b.py", "d.py"]]
    assert ci.build_plan(ids, {"d.py": 20, "a.py": 1, "c.py": 1}, 2) == [["d.py"], ["a.py", "b.py", "c.py"]]
    with pytest.raises(SystemExit):
        ci.build_plan(ids, {}, 5)


def test_estimates_without_durations_preserve_existing_plan():
    ids = [f"{name}::{i}" for name, count in zip("abcd", [5, 3, 2, 1], strict=True) for i in range(count)]
    assert ci.build_plan(ids, {}, 2) == [["a"], ["b", "c", "d"]]


@pytest.mark.parametrize("change", ["missing", "duplicate", "access"])
def test_verify_keeps_union_and_access_checks(tmp_path, change):
    folder = tmp_path / "shard-1"
    folder.mkdir()
    (folder / "collected.txt").write_text("a::x\n\n1 test collected in 1s\n", encoding="utf-8")
    record = {"executed": ["a::x"], "accessed": [], "file_durations": {"a": 0.1}, "session_seconds": 1.0}
    args = SimpleNamespace(records=tmp_path, shards=1, durations_out=None)
    path = folder / "record.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    assert ci.cmd_verify(args) == 0
    if change == "missing":
        record["executed"].clear()
    elif change == "duplicate":
        record["executed"].append("a::x")
    else:
        record["accessed"].append("docs/unclassified.md")
    path.write_text(json.dumps(record), encoding="utf-8")
    assert ci.cmd_verify(args) == 1
