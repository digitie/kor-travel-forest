"""main의 필수 검사가 늘 생기고 끝나는지 본다. 이름이 바뀌거나 workflow가 경로로 걸러지면 병합이 막힌다."""
from __future__ import annotations

import importlib.util
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
E2E = "forest-admin-isolated-e2e.yml"

#: 검사 이름 → workflow 파일. 재사용 workflow의 검사는 `작업 이름 / with.name`이다. ruleset과 함께 바꾼다(docs/runbooks/branch-protection.md).
REQUIRED = {
    "changes": "ci.yml",
    "backend": "ci.yml",
    "gateway-probe": "ci.yml",
    "forest-admin": "ci.yml",
    "dependencies": "common-adoption.yml",
    "migrations / migration-contract": "common-adoption.yml",
    "docs / documentation-policy": "common-adoption.yml",
    "isolated-e2e": E2E,
}

spec = importlib.util.spec_from_file_location("backend_ci", ROOT / "scripts/ci/backend_ci.py")
assert spec and spec.loader
backend_ci = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backend_ci)


def load(name: str) -> dict:
    # `on`은 YAML 1.1에서 참으로 읽힌다.
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(("check", "workflow"), REQUIRED.items())
def test_required_check_always_reports(check, workflow):
    document = load(workflow)
    job_id, _, called = check.partition(" / ")
    job = document["jobs"][job_id]
    assert job.get("name", job_id) == job_id and "strategy" not in job
    assert not called or job["with"]["name"] == called
    triggers = document[True]
    assert "pull_request" in triggers and not triggers["pull_request"], "PR을 경로나 종류로 거르면 검사가 생기지 않는다"
    # GitHub는 건너뛴 필수 검사를 성공으로 친다. 앞 작업이 있으면 늘 돌면서 그 결과를 스스로 봐야 한다.
    assert job.get("if") == ("always()" if "needs" in job else None)


def test_admin_check_fails_when_the_common_policy_fails():
    job = load("ci.yml")["jobs"]["forest-admin"]
    first = job["steps"][0]
    assert job["needs"] == "common-policy" and first["env"] == {"POLICY": "${{ needs.common-policy.result }}"}
    assert first["run"] == 'test "$POLICY" = "success"' and "if" not in first and "continue-on-error" not in first


@pytest.mark.parametrize(("path", "expected"), [
    ("packages/kor-travel-forest-admin/frontend/app/layout.tsx", True),
    ("backend/app/core/ops_live.py", True),
    ("backend/alembic/versions/0001_initial.py", True),
    (".github/workflows/forest-admin-isolated-e2e.yml", True),
    ("scripts/ci/backend_ci.py", True),
    ("backend/app/services/trail_points.py", False),
    ("docs/tasks.md", False),
])
def test_e2e_paths(path, expected):
    assert backend_ci.is_e2e_affecting(path) is expected


def test_e2e_push_paths_match_the_classifier():
    paths = load(E2E)[True]["push"]["paths"]
    assert [path.replace("/**", "/*") for path in paths] == list(backend_ci.E2E_PATTERNS)


@pytest.mark.parametrize(("changes", "affected", "shards", "passed"), [
    ("success", "true", "success", True),
    ("success", "false", "skipped", True),
    ("success", "true", "failure", False),
    ("success", "true", "skipped", False),
    ("success", "true", "cancelled", False),
    ("failure", "", "skipped", False),
    ("success", "", "skipped", False),
])
def test_e2e_aggregate(changes, affected, shards, passed):
    script = load(E2E)["jobs"]["isolated-e2e"]["steps"][0]["run"]
    result = subprocess.run(["bash", "-e", "-c", script], capture_output=True, check=False,
                            env={"PATH": "/usr/bin:/bin", "CHANGES": changes, "AFFECTED": affected, "SHARDS": shards})
    assert (result.returncode == 0) is passed
