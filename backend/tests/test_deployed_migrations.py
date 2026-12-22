"""배포한 migration 파일의 수정을 막는 CI 검사(`scripts/ci/deployed_migrations.py`)."""

from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "ci" / "deployed_migrations.py"
spec = importlib.util.spec_from_file_location("deployed_migrations", SCRIPT)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


@pytest.fixture
def repo(tmp_path):
    """첫 배포 전 저장소. `commit()`은 지금 내용을 커밋하고 번호를 돌려준다."""
    versions = tmp_path / module.VERSIONS
    versions.mkdir(parents=True)
    (tmp_path / module.LIST).write_text("# 비어 있음\n", encoding="utf-8")
    (versions / "0001_initial.py").write_text("one\n", encoding="utf-8")

    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.autocrlf=false", *args],
            check=True, capture_output=True, text=True).stdout.strip()

    def commit() -> str:
        git("add", "backend")
        git("commit", "-q", "--allow-empty", "-m", "x")
        return git("rev-parse", "HEAD")

    git("init", "-q")
    return tmp_path, versions, commit


def test_this_repository_passes():
    assert module.check(ROOT, None) == []


def test_initial_file_can_change_until_it_is_recorded(repo):
    root, versions, commit = repo
    base = commit()
    (versions / "0001_initial.py").write_text("changed\n", encoding="utf-8")
    assert module.check(root, base) == []
    released = commit()
    [line] = module.record(root, released)
    assert line.endswith("  0001_initial.py") and module.check(root, released) == []
    assert module.record(root, released) == []
    # 줄바꿈만 다른 checkout은 같은 파일이다.
    (versions / "0001_initial.py").write_bytes(b"changed\r\n")
    assert module.check(root, released) == []

    (versions / "0001_initial.py").write_text("again\n", encoding="utf-8")
    assert "0001_initial.py: 배포한 파일이다" in module.check(root, released)[0]
    (versions / "0001_initial.py").unlink()
    assert "0001_initial.py: 배포한 파일이다" in module.check(root, released)[0]


def test_record_cannot_be_removed_to_pass(repo):
    root, versions, commit = repo
    module.record(root, commit())
    base = commit()
    (root / module.LIST).write_text("", encoding="utf-8")
    (versions / "0001_initial.py").write_text("changed\n", encoding="utf-8")
    assert module.check(root, None) == []
    assert "배포 기록을 지우거나 바꿨다" in module.check(root, base)[0]


def test_forgotten_record_is_found_when_the_next_file_is_added(repo):
    root, versions, commit = repo
    released = commit()
    (versions / "0002_next.py").write_text("two\n", encoding="utf-8")
    assert "둘 이상" in module.check(root, released)[0]
    module.record(root, released)
    assert module.check(root, released) == []


def test_record_refuses_a_file_changed_after_the_release(repo):
    root, versions, commit = repo
    released = commit()
    (versions / "0001_initial.py").write_text("changed\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="배포한 내용과 지금 파일이 다르다"):
        module.record(root, released)
    assert module.parse((root / module.LIST).read_text(encoding="utf-8")) == {}


def test_unknown_base_and_broken_lines_fail(repo):
    root, _versions, commit = repo
    commit()
    with pytest.raises(SystemExit, match="기준 커밋"):
        module.check(root, "0" * 40)
    (root / module.LIST).write_text("abc 0001_initial.py\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="한 줄씩"):
        module.check(root, None)
