"""main의 필수 검사가 늘 생기고 끝나는지 본다. 이름이 바뀌거나 workflow가 경로로 걸러지면 병합이 막힌다."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
WORKFLOWS = ROOT / ".github" / "workflows"
E2E = "forest-admin-isolated-e2e.yml"
ADMIN = ROOT / "packages/kor-travel-forest-admin/frontend"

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


def commands(job: dict) -> list[str]:
    return [step["run"].strip() for step in job["steps"] if "run" in step]


@pytest.mark.parametrize("workflow", sorted(set(REQUIRED.values())))
def test_no_step_hides_a_failure(workflow):
    """실패를 삼키는 설정이 하나라도 들어오면 필수 검사가 초록으로 남는다."""
    for name, job in load(workflow)["jobs"].items():
        assert "continue-on-error" not in job, name
        for step in job.get("steps", []):
            assert "continue-on-error" not in step, (name, step)
            assert not re.search(r"\|\|\s*(true|:|exit 0)|set \+e", step.get("run", "")), (name, step)


def test_admin_check_runs_every_stage():
    job = load("ci.yml")["jobs"]["forest-admin"]
    assert commands(job)[1:] == [
        "node --test ../../../scripts/verify-web-runtime.test.cjs",
        "npm install --global npm@12.0.1\nnpm ci --engine-strict",
        "npm run check:dependencies", "npm run doctor", "npm run lint", "npm run type-check", "npm run test", "npm run build",
    ]
    assert not [step for step in job["steps"] if "if" in step]


def test_e2e_shards_run_every_spec():
    job = load(E2E)["jobs"]["e2e-shards"]
    assert job["name"] == "isolated-e2e (${{ matrix.shard }}/2)"
    assert job["strategy"] == {"fail-fast": False, "matrix": {"shard": [1, 2]}}
    steps = {step["run"]: step.get("if") for step in job["steps"] if "run" in step}
    assert steps["npm run test:e2e -- --workers 2 --shard ${{ matrix.shard }}/2"] is None
    assert steps["bash scripts/test-ops-cutover.sh"] == "${{ matrix.shard == 1 && !cancelled() }}"
    scripts = json.loads((ADMIN / "package.json").read_text(encoding="utf-8"))["scripts"]
    assert scripts["test:e2e"] == "playwright test"


def test_image_job_checks_the_deployed_dockerfile():
    build, verify, start = commands(load(E2E)["jobs"]["admin-image"])
    assert "docker build" in build and "packages/kor-travel-forest-admin/frontend/Dockerfile" in build
    assert "/app/verify-web-runtime.cjs forest-admin-web" in verify and "--entrypoint node" in verify
    assert "docker run" in start and "/login" in start and start.endswith("exit 1")


def test_e2e_jobs_follow_the_classifier():
    """판정을 고정값으로 바꾸면 시험이 늘 건너뛰어진다."""
    jobs = load(E2E)["jobs"]
    changes = jobs["e2e-changes"]
    assert "if" not in changes and changes["outputs"] == {"e2e": "${{ steps.classify.outputs.e2e }}"}
    (classify,) = commands(changes)
    assert "python3 scripts/ci/backend_ci.py e2e-changes --base HEAD^1 --head HEAD" in classify
    assert "e2e=false" not in classify
    for name in ("e2e-shards", "admin-image"):
        assert jobs[name]["needs"] == "e2e-changes" and jobs[name]["if"] == "needs.e2e-changes.outputs.e2e == 'true'"
    aggregate = jobs["isolated-e2e"]
    assert set(aggregate["needs"]) == set(jobs) - {"isolated-e2e"}
    assert aggregate["steps"][0]["env"] == {
        "CHANGES": "${{ needs.e2e-changes.result }}", "AFFECTED": "${{ needs.e2e-changes.outputs.e2e }}",
        "SHARDS": "${{ needs.e2e-shards.result }}", "IMAGE": "${{ needs.admin-image.result }}",
    }


@pytest.mark.parametrize(("path", "expected"), [
    ("packages/kor-travel-forest-admin/frontend/app/layout.tsx", True),
    ("backend/app/core/ops_live.py", True),
    ("backend/alembic/versions/0001_initial.py", True),
    (".github/workflows/forest-admin-isolated-e2e.yml", True),
    ("scripts/ci/backend_ci.py", True),
    ("backend/app/main.py", True),
    ("backend/app/db/session.py", True),
    ("backend/uv.lock", True),
    ("scripts/verify-web-runtime.cjs", True),
    ("backend/app/services/trail_points.py", False),
    ("docs/tasks.md", False),
])
def test_e2e_paths(path, expected):
    assert backend_ci.is_e2e_affecting(path) is expected


def test_e2e_push_paths_match_the_classifier():
    paths = load(E2E)[True]["push"]["paths"]
    assert [path.replace("/**", "/*") for path in paths] == list(backend_ci.E2E_PATTERNS)


@pytest.mark.parametrize(("changes", "affected", "shards", "image", "passed"), [
    ("success", "true", "success", "success", True),
    ("success", "false", "skipped", "skipped", True),
    ("success", "true", "failure", "success", False),
    ("success", "true", "success", "failure", False),
    ("success", "true", "skipped", "success", False),
    ("success", "true", "success", "skipped", False),
    ("success", "true", "cancelled", "success", False),
    ("success", "false", "skipped", "failure", False),
    ("failure", "", "skipped", "skipped", False),
    ("success", "", "skipped", "skipped", False),
])
def test_e2e_aggregate(changes, affected, shards, image, passed):
    script = load(E2E)["jobs"]["isolated-e2e"]["steps"][0]["run"]
    result = subprocess.run(["bash", "-e", "-c", script], capture_output=True, check=False,
                            env={"PATH": "/usr/bin:/bin", "CHANGES": changes, "AFFECTED": affected,
                                 "SHARDS": shards, "IMAGE": image})
    assert (result.returncode == 0) is passed
