"""main의 필수 검사가 늘 생기고 끝나는지 본다. 이름이 바뀌거나 workflow가 경로로 걸러지면 병합이 막힌다."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import tomllib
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
    "forest-web": "ci.yml",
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


@pytest.mark.parametrize("name", ["forest-admin", "forest-web"])
def test_web_check_fails_when_the_common_policy_fails(name):
    job = load("ci.yml")["jobs"][name]
    first = job["steps"][0]
    assert job["needs"] == "common-policy" and first["env"] == {"POLICY": "${{ needs.common-policy.result }}"}
    assert first["run"] == 'test "$POLICY" = "success"' and "if" not in first and "continue-on-error" not in first


def commands(job: dict) -> list[str]:
    return [step["run"].strip() for step in job["steps"] if "run" in step]


def conditions(job: dict) -> dict[str, str | None]:
    """실행 명령 → 단계의 `if`. 명령이 바뀌거나 조건이 붙으면 아래 비교가 어긋난다."""
    return {step["run"].strip(): step.get("if") for step in job["steps"] if "run" in step}


def run_script(script: str, **env: str) -> bool:
    result = subprocess.run(["bash", "-e", "-c", script], capture_output=True, check=False, env={"PATH": "/usr/bin:/bin", **env})
    return result.returncode == 0


@pytest.mark.parametrize("workflow", sorted(set(REQUIRED.values())))
def test_no_step_hides_a_failure(workflow):
    """실패를 삼키는 설정이 하나라도 들어오면 필수 검사가 초록으로 남는다.

    common의 `gate`로 옮긴 뒤에는 `gate`가 모든 job을 기다리는지, 경로 필터와 `continue-on-error`는 common `policy`의 "gate 구성"이
    맡는다. 단계의 명령과 조건은 그 뒤에도 이 파일이 맡는다.
    """
    document = load(workflow)
    scopes = [("workflow", document), *document["jobs"].items()]
    for name, scope in scopes:
        assert "continue-on-error" not in scope, name
        assert scope.get("defaults", {}).get("run", {}).get("shell") is None, name
    for name, job in document["jobs"].items():
        for step in job.get("steps", []):
            assert "continue-on-error" not in step, (name, step)
            # `bash`는 GitHub가 `-e -o pipefail`로 부른다. 다른 지정은 종료 코드를 바꿀 수 있다.
            assert step.get("shell") in (None, "bash"), (name, step)
            assert not re.search(r"\|\||set \+e|;\s*(true|:)\s*$", step.get("run", ""), re.MULTILINE), (name, step)


@pytest.mark.parametrize(("workflow", "expected"), [
    ("ci.yml", {"backend-tests": "needs.changes.outputs.backend == 'true'", "backend": "always()",
                "forest-admin": "always()", "forest-web": "always()", "gate": "${{ !cancelled() }}"}),
    ("common-adoption.yml", {}),
    (E2E, {"e2e-shards": "needs.e2e-changes.outputs.e2e == 'true'", "admin-image": "needs.e2e-changes.outputs.e2e == 'true'",
           "isolated-e2e": "always()"}),
])
def test_only_these_jobs_are_conditional(workflow, expected):
    assert {name: job["if"] for name, job in load(workflow)["jobs"].items() if "if" in job} == expected


def test_gate_waits_for_all_jobs_and_only_allows_unaffected_backend_shards_to_skip():
    workflow = load("ci.yml")
    assert workflow[True] == {"pull_request": None, "push": {"branches": ["main"]}, "workflow_dispatch": None}
    jobs = workflow["jobs"]
    gate = jobs["gate"]
    assert not {"name", "strategy"} & gate.keys()
    assert set(gate["needs"]) == set(jobs) - {"gate"}
    assert jobs["backend-tests"]["needs"] == "changes"
    pin = jobs["common-policy"]["with"]["common-ref"]
    assert re.fullmatch("[0-9a-f]{40}", pin)
    common = "digitie/kor-travel-common/.github"
    assert jobs["policy"]["uses"] == f"{common}/workflows/policy-check.yml@{pin}"
    assert not {"needs", "if", "with"} & jobs["policy"].keys()
    assert gate["steps"] == [{
        "uses": f"{common}/actions/gate@{pin}",
        "with": {"needs": "${{ toJSON(needs) }}", "skippable": "backend-tests: backend\n"},
    }]


def test_common_policy_checks_both_frontends_and_the_gate():
    policy = tomllib.loads((ROOT / "kor-travel-common.policy.toml").read_text(encoding="utf-8"))
    assert policy["gate"] == {"workflow": ".github/workflows/ci.yml"}
    assert policy["python"] == [{"root": "backend"}]
    assert {"migrations", "fragments", "ledger", "vendored", "redaction", "alerts"} <= policy.keys()
    admin = ADMIN.relative_to(ROOT).as_posix()
    frontends = {admin: f"{admin}/Dockerfile", "packages/kor-travel-forest-web": "deploy/forest-public/Dockerfile"}
    assert {row["package"]: (row["lock"], row["node-dockerfiles"]) for row in policy["frontend"]} == {
        f"{folder}/package.json": (f"{folder}/package-lock.json", [dockerfile]) for folder, dockerfile in frontends.items()
    }
    adoption = policy["adoption"]
    assert set(adoption["ux"]) == set(frontends)
    assert {row[0] for row in adoption["palette"]} == {f"{folder}/app/forest-palette.css" for folder in frontends}
    assert ["uv", "backend/uv.lock", "backend"] in adoption["lock"]
    for folder in frontends:
        assert ["npm", f"{folder}/package-lock.json", "root"] in adoption["lock"]


def assert_only_npm_cache_save_is_conditional(job: dict) -> None:
    steps = job["steps"]
    assert [step for step in steps if "if" in step] == [steps[-1]]
    save = steps[-1]
    assert re.fullmatch(r"actions/cache/save@[0-9a-f]{40}", save["uses"])
    assert save["if"] == (
        "github.event_name == 'push' && github.ref == 'refs/heads/main' && "
        "steps.npm_archive.outputs.cache-hit != 'true' && steps.npm_archive.outputs.cache-primary-key != ''"
    )
    assert save["with"] == {"path": "~/.npm", "key": "${{ steps.npm_archive.outputs.cache-primary-key }}"}
    restore, = (step for step in steps if step.get("id") == "npm_archive")
    assert restore["uses"] == save["uses"].replace("/save@", "/restore@")
    assert restore["with"]["path"] == save["with"]["path"]


def test_admin_check_runs_every_stage():
    job = load("ci.yml")["jobs"]["forest-admin"]
    assert commands(job)[1:] == [
        "node --test ../../../scripts/verify-web-runtime.test.cjs",
        "npm install --global npm@12.2.3\nnpm ci --engine-strict",
        "npm run check:dependencies", "npm run doctor", "npm run lint", "npm run type-check", "npm run test", "npm run build",
    ]
    assert_only_npm_cache_save_is_conditional(job)


def test_public_web_check_opens_the_deployed_image():
    job = load("ci.yml")["jobs"]["forest-web"]
    assert commands(job)[1:] == [
        "npm install --global npm@12.2.3\nnpm ci --engine-strict",
        "npm run check:dependencies", "npm run doctor", "npm run lint", "npm run type-check", "npm run test",
        "npx playwright install --with-deps chromium", "npm run image:up", "npm run test:e2e",
        """test "$(curl --silent --output /dev/null --write-out '%{http_code}' http://127.0.0.1:12407/v1/admin/me)" = 404""",
    ]
    assert_only_npm_cache_save_is_conditional(job)
    scripts = json.loads((ROOT / "packages/kor-travel-forest-web/package.json").read_text(encoding="utf-8"))["scripts"]
    assert scripts["test:e2e"] == "playwright test"
    assert scripts["image:up"] == "docker compose --env-file e2e/image.env --file ../../docker-compose.forest-public.yml up --build --detach --wait"


def test_gateway_probe_runs_the_probe():
    assert conditions(load("ci.yml")["jobs"]["gateway-probe"]) == {"python3 scripts/gateway-probe.py": None}


def test_backend_classifier_decides_and_guards_deployed_migrations():
    job = load("ci.yml")["jobs"]["changes"]
    assert job["outputs"] == {"backend": "${{ steps.classify.outputs.backend }}"}
    guard, classify = commands(job)
    assert guard == "python3 -B .common/tools/deployed_migrations.py check --base HEAD^1"
    assert tomllib.loads((ROOT / "kor-travel-common.policy.toml").read_text(encoding="utf-8"))["deployed"] == [
        {"versions": "backend/alembic/versions", "list": "backend/alembic/deployed.sha256", "max-pending": 1}]
    assert "python3 scripts/ci/backend_ci.py changes --base HEAD^1 --head HEAD" in classify and "backend=false" not in classify
    assert set(conditions(job).values()) == {None}


@pytest.mark.parametrize(("event", "base", "default", "revision", "narrow"), [
    ("pull_request", "main", "main", "merge base head", True),
    ("pull_request", "feature", "main", "merge base head", False),
    ("pull_request", "", "", "merge base head", False),
    ("pull_request", "main", "main", "commit parent", False),
    ("push", "", "main", "merge base head", False),
    ("workflow_dispatch", "", "main", "merge base head", False),
])
def test_backend_scope_narrows_only_for_merge_against_default_branch(event, base, default, revision, narrow, tmp_path):
    step = next(step for step in load("ci.yml")["jobs"]["changes"]["steps"] if step.get("id") == "classify")
    assert step["env"] == {
        "EVENT_NAME": "${{ github.event_name }}",
        "BASE_REF": "${{ github.base_ref }}",
        "DEFAULT_BRANCH": "${{ github.event.repository.default_branch }}",
    }
    # 문서만 바뀐 경우를 흉내 내서 실제 workflow의 분기와 출력값을 확인한다.
    output = tmp_path / "output"
    script = """
git() { echo "$REVISION"; }
python3() { echo "backend=false" >> "$GITHUB_OUTPUT"; }
""" + step["run"]
    assert run_script(script, EVENT_NAME=event, BASE_REF=base, DEFAULT_BRANCH=default,
                      REVISION=revision, GITHUB_OUTPUT=str(output))
    assert output.read_text(encoding="utf-8") == ("backend=false\n" if narrow else "backend=true\n")


def test_backend_shards_run_every_test():
    job = load("ci.yml")["jobs"]["backend-tests"]
    assert job["strategy"] == {"fail-fast": False, "matrix": {"shard": [1, 2, 3, 4]}} and job["env"]["SHARD_COUNT"] == "4"
    steps = conditions(job)
    assert steps["uv sync --extra dev --locked"] is None
    assert steps["uv run alembic -c alembic.ini upgrade head"] is None
    assert steps['uv run pytest -q -rs --durations=25 -p pytest_ci_record $(cat "$RECORD_DIR/files.txt")'] is None
    for once in ("uv run alembic -c alembic.ini check", "uv run python ../scripts/export_openapi.py --check"):
        assert steps[once] == "matrix.shard == 1"
    (plan,) = [run for run in steps if "backend_ci.py plan" in run]
    assert "uv run pytest tests --collect-only -q" in plan and steps[plan] is None


BACKEND_SKIPPED = "needs.changes.result == 'success' && needs.changes.outputs.backend == 'false'"


@pytest.mark.parametrize(("changes", "affected", "shards", "passed"), [
    ("success", "false", "skipped", True),
    ("success", "true", "success", True),
    ("success", "true", "failure", False),
    ("success", "true", "cancelled", False),
    ("success", "true", "skipped", False),
    ("success", "", "skipped", False),
    ("failure", "", "skipped", False),
    ("failure", "false", "skipped", False),
])
def test_backend_aggregate(changes, affected, shards, passed):
    """건너뛴 것은 판정이 성공하고 필요 없다고 했을 때만 통과한다. 그 밖에는 조각의 결과와 시험 합집합을 본다."""
    job = load("ci.yml")["jobs"]["backend"]
    assert job["needs"] == ["changes", "backend-tests"]
    skipped, require, verify = [step for step in job["steps"] if "run" in step]
    assert skipped["if"] == BACKEND_SKIPPED
    assert require["if"] == verify["if"] == "${{ !(" + BACKEND_SKIPPED + ") }}"
    assert require["env"] == {"CHANGES": "${{ needs.changes.result }}", "SHARDS": "${{ needs.backend-tests.result }}"}
    assert verify["run"].split() == [
        "python3", "scripts/ci/backend_ci.py", "verify", "--records", ".backend-ci-records", "--shards", "4",
        "--durations-out", "backend-test-durations.json"]
    unaffected = changes == "success" and affected == "false"
    assert (unaffected or run_script(require["run"], CHANGES=changes, SHARDS=shards)) is passed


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
    job = load(E2E)["jobs"]["admin-image"]
    assert job["env"] == {"IMAGE": "forest-admin-web:ci"}
    assert conditions(job) == {
        """docker build --platform linux/amd64 --file packages/kor-travel-forest-admin/frontend/Dockerfile \\
  --build-arg FOREST_ADMIN_RELEASE_SHA="$GITHUB_SHA" \\
  --build-arg NEXT_PUBLIC_VWORLD_API_KEY=forest-layout-local-fixture --tag "$IMAGE" .""": None,
        'docker run --rm --network none --entrypoint node "$IMAGE" /app/verify-web-runtime.cjs forest-admin-web "$GITHUB_SHA"': None,
        """docker run --rm --interactive --network none --entrypoint node "$IMAGE" --input-type=module - \\
  < packages/kor-travel-forest-admin/frontend/scripts/check-image-login.mjs""": None,
        """docker run --detach --name forest-admin-web --publish 127.0.0.1:12405:12405 "$IMAGE"
for _ in $(seq 1 30); do
  if curl -sf -o /dev/null http://127.0.0.1:12405/login; then exit 0; fi
  sleep 1
done
docker logs forest-admin-web
exit 1""": None,
    }


def test_e2e_jobs_follow_the_classifier():
    """판정을 고정값으로 바꾸면 시험이 늘 건너뛰어진다."""
    jobs = load(E2E)["jobs"]
    changes = jobs["e2e-changes"]
    assert "if" not in changes and changes["outputs"] == {"e2e": "${{ steps.classify.outputs.e2e }}"}
    ((classify, condition),) = conditions(changes).items()
    assert condition is None
    assert "python3 scripts/ci/backend_ci.py e2e-changes --base HEAD^1 --head HEAD" in classify
    assert "e2e=false" not in classify
    for name in ("e2e-shards", "admin-image"):
        assert jobs[name]["needs"] == "e2e-changes" and jobs[name]["if"] == "needs.e2e-changes.outputs.e2e == 'true'"
    aggregate = jobs["isolated-e2e"]
    assert len(aggregate["steps"]) == 1 and "if" not in aggregate["steps"][0]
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
    assert run_script(script, CHANGES=changes, AFFECTED=affected, SHARDS=shards, IMAGE=image) is passed
