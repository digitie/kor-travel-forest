"""외부 controller handoff를 실제 공식 자식의 분기와 읽기 전용 probe로 검산한다."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess

import pytest

_ROOT = Path(__file__).resolve().parents[2]
_SCRIPTS = _ROOT / "scripts" if (_ROOT / "scripts").is_dir() else Path("/app/scripts")
_HELPER = _SCRIPTS / "verify-prebuilt-handoff.py"
_REMOTE = _SCRIPTS / "deploy-prod-remote.sh"
_SHA = "c" * 40
_CID = "d" * 64
_ID = "sha256:" + "a" * 64


@pytest.fixture
def guard():
    spec = importlib.util.spec_from_file_location("prebuilt_handoff", _HELPER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def receipt(guard, tmp_path):
    state = tmp_path / "state"
    state.mkdir()
    (state / "run.json").write_text("latest")
    fingerprint = guard.scan_state(state)
    return {"version": 1, "release_sha": _SHA,
        "images": {"backend": _ID, "dagster-code-server": _ID},
        "schema_revisions": ["0072_head"],
        "instigators": [{"location": guard.LOCATION, "repository": "forest", "kind": "schedule",
                          "name": "airport", "status": "RUNNING"}],
        "state": {"source_container": _CID, "manifest": guard.state_manifest(fingerprint),
                  "fingerprint": fingerprint}}


class Runtime:
    def __init__(self, guard, value):
        self.guard, self.value = guard, value
        self.runs = []
        self.statuses = ["NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING", "SUCCESS", "FAILURE", "CANCELED"]
        self.filters = []
        self.states = copy.deepcopy(value["instigators"])
        self.states[0]["status"] = "STOPPED"
        self.workers = []
        self.cid = _CID
        self.state = copy.deepcopy(value["state"]["fingerprint"])
        self.image_ids = {"kor-travel-forest-backend:rel-" + _SHA[:12]: _ID}
        self.schema = value["schema_revisions"]
        self.heads = value["schema_revisions"]
        self.calls = []

    def command(self, args):
        self.calls.append(args)
        if args[:3] == ["docker", "image", "inspect"]:
            return [{"Id": self.image_ids[args[3]], "Architecture": "amd64"}]
        if args[:2] == ["docker", "inspect"]:
            return [{"Id": self.cid, "State": {"Running": True}, "Config": {"Labels": {
                "com.docker.compose.project": "kor-travel-forest",
                "com.docker.compose.service": "dagster-code-server"}}}]
        if args[:2] == ["docker", "run"]:
            return self.heads
        if args[:2] == ["docker", "exec"]:
            code = args[-1]
            if code == self.guard.WORKER_PROBE:
                return self.workers
            if code == self.guard.SCHEMA_PROBE:
                return self.schema
            return self.state
        raise AssertionError(args)

    def graphql(self, query):
        if '__type(name:"RunStatus")' in query:
            return {"__type": {"enumValues": [{"name": name} for name in self.statuses]}}
        if "runsOrError" in query:
            self.filters.append(set(query.split("statuses:[")[1].split("]")[0].split(",")))
            return {"runsOrError": {"__typename": "Runs", "results": self.runs}}
        nodes = {}
        for row in self.states:
            repo = nodes.setdefault((row["location"], row["repository"]), {
                "name": row["repository"], "location": {"name": row["location"]}, "schedules": [], "sensors": []})
            repo[row["kind"] + "s"].append({"name": row["name"], row["kind"] + "State": {"status": row["status"]}})
        return {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": list(nodes.values())}}


def run_row(status="STARTED", origin="kor-travel-forest", tag="kor-travel-forest"):
    return {"runId": "run", "status": status, "repositoryOrigin": {"repositoryLocationName": origin},
            "tags": [] if tag is None else [{"key": "dagster/code_location", "value": tag}]}


@pytest.mark.parametrize("extra", [[], ["SUSPENDED", "RESUMING"]])
def test_both_probes_query_all_supported_nonterminal_states(guard, tmp_path, extra):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    runtime.statuses.extend(extra)
    runtime.runs = [dict(run_row(origin="weather", tag=None), runId=str(i)) for i in range(999)]
    guard.verify(value, _SHA, runtime.command, runtime.graphql)
    assert runtime.filters == [{"NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING", *extra}] * 2
    runtime.runs.append(dict(runtime.runs[0], runId="999"))
    with pytest.raises(guard.ContractError):
        guard.verify_drained(value, runtime.command, runtime.graphql)


@pytest.mark.parametrize("status", [None, "STARTED", "bad]}", 1])
def test_unusable_status_schema_refuses_before_run_query(guard, tmp_path, status):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    if status is None:
        runtime.statuses.remove("QUEUED")
    else:
        runtime.statuses.append(status)
    with pytest.raises(guard.ContractError):
        guard.verify_drained(value, runtime.command, runtime.graphql)
    assert not runtime.filters


@pytest.mark.parametrize("change", ["duplicate", "missing", "blank", "conflict", "suspended"])
def test_uncertain_or_target_run_refuses_before_worker_probe(guard, tmp_path, change):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    runtime.statuses.append("SUSPENDED")
    row = run_row(origin="weather", tag="weather")
    runtime.runs = [row]
    if change == "duplicate":
        runtime.runs.append(row.copy())
    if change == "missing":
        del row["runId"]
    if change == "blank":
        row["repositoryOrigin"] = None
        row["tags"][0]["value"] = ""
    if change == "conflict":
        row["tags"][0]["value"] = "other"
    if change == "suspended":
        runtime.runs = [run_row("SUSPENDED")]
    with pytest.raises(guard.ContractError):
        guard.verify_drained(value, runtime.command, runtime.graphql)
    assert not runtime.calls


def test_graphql_errors_override_empty_results(guard, monkeypatch):
    data = {"runsOrError": {"__typename": "Runs", "results": []}}
    payload = json.dumps({"data": data, "errors": [{"message": "partial"}]}).encode()
    monkeypatch.setattr(guard.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(payload))
    with pytest.raises(guard.ContractError):
        guard.graphql("{runsOrError{__typename}}")


def test_unapproved_run_evaluator_cannot_execute(guard, tmp_path, monkeypatch):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    script = tmp_path / _HELPER.name
    script.write_bytes(_HELPER.read_bytes())
    monkeypatch.setattr(guard, "__file__", str(script))
    (tmp_path / "_common").mkdir()
    (tmp_path / "_common/dagster_deploy_runs.py").write_text("raise AssertionError")
    with pytest.raises(guard.ContractError, match="승인본"):
        guard.verify_drained(value, runtime.command, runtime.graphql)


def test_empty_fresh_handoff_passes_without_build_or_migration(guard, tmp_path):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    guard.verify(value, _SHA, runtime.command, runtime.graphql)
    assert not any("build" in args or "upgrade" in args for args in runtime.calls)


@pytest.mark.parametrize("status", ["NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING"])
def test_all_five_forest_states_refuse_without_waiting(guard, tmp_path, status):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    runtime.runs = [run_row(status)]
    with pytest.raises(guard.ContractError, match="active"):
        guard.verify(value, _SHA, runtime.command, runtime.graphql)


@pytest.mark.parametrize("rows", [
    [run_row(origin=None, tag=None)], [run_row(origin="foreign")],
    [run_row()] * 1000,
    [run_row(tag=None)], [run_row(origin=None)],
])
def test_missing_or_disagreeing_identity_and_truncation_refuse(guard, tmp_path, rows):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    runtime.runs = rows
    with pytest.raises(guard.ContractError):
        guard.verify(value, _SHA, runtime.command, runtime.graphql)


@pytest.mark.parametrize("change", ["worker", "running", "catalog", "cid", "image", "schema", "heads", "state", "completed-run"])
def test_changed_handoff_refuses_even_when_no_run_remains(guard, tmp_path, change):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    if change == "worker": runtime.workers = [{"pid": 80, "ppid": 1, "started_ticks": 2, "kind": "execute_run"}]
    if change == "running": runtime.states[0]["status"] = "RUNNING"
    if change == "catalog": runtime.states[0]["name"] = "changed"
    if change == "cid": runtime.cid = "e" * 64
    if change == "image": runtime.image_ids["kor-travel-forest-backend:rel-" + _SHA[:12]] = "sha256:" + "b" * 64
    if change == "schema": runtime.schema = ["old"]
    if change == "heads": runtime.heads = ["new"]
    if change == "state": runtime.state["entries"]["run.json"]["sha256"] = "f" * 64
    if change == "completed-run": runtime.state["entries"]["run.json"]["ctime_ns"] += 1
    with pytest.raises(guard.ContractError):
        guard.verify(value, _SHA, runtime.command, runtime.graphql)


def test_receipt_bytes_symlink_and_candidate_are_checked(guard, tmp_path, monkeypatch):
    value = receipt(guard, tmp_path)
    assert guard.RECEIPT_UID == 0
    monkeypatch.setattr(guard, "RECEIPT_UID", os.getuid())
    tmp_path.chmod(0o711)
    path = tmp_path / "handoff.json"
    data = json.dumps(value).encode()
    path.write_bytes(data)
    path.chmod(0o644)
    digest = hashlib.sha256(data).hexdigest()
    assert guard.load_receipt(path, digest) == value
    with pytest.raises(guard.ContractError): guard.load_receipt(path, "0" * 64)
    linked = tmp_path / "link.json"
    linked.symlink_to(path)
    with pytest.raises(guard.ContractError): guard.load_receipt(linked, digest)
    runtime = Runtime(guard, value)
    with pytest.raises(guard.ContractError): guard.verify(value, "a" * 40, runtime.command, runtime.graphql)


@pytest.mark.parametrize("change", ["directory-mode", "file-mode", "hardlink", "owner"])
def test_receipt_security_metadata_refuses(guard, tmp_path, monkeypatch, change):
    value = receipt(guard, tmp_path)
    monkeypatch.setattr(guard, "RECEIPT_UID", os.getuid())
    tmp_path.chmod(0o711)
    path = tmp_path / "receipt.json"
    data = json.dumps(value).encode()
    path.write_bytes(data)
    path.chmod(0o644)
    if change == "directory-mode": tmp_path.chmod(0o755)
    if change == "file-mode": path.chmod(0o666)
    if change == "hardlink": os.link(path, tmp_path / "duplicate")
    if change == "owner": monkeypatch.setattr(guard, "RECEIPT_UID", os.getuid() + 1)
    with pytest.raises(guard.ContractError):
        guard.load_receipt(path, hashlib.sha256(data).hexdigest())


def test_an_extra_empty_forest_repository_is_ambiguous(guard, tmp_path):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)

    def graphql(query):
        data = runtime.graphql(query)
        if "repositoriesOrError" in data:
            data["repositoriesOrError"]["nodes"].append({"name": "empty", "location": {"name": guard.LOCATION},
                                                        "schedules": [], "sensors": []})
        return data

    with pytest.raises(guard.ContractError, match="ambiguous"):
        guard.verify(value, _SHA, runtime.command, graphql)


def test_source_fingerprint_detects_same_bytes_rewritten_and_add_remove(guard, tmp_path):
    value = receipt(guard, tmp_path)
    before = value["state"]["fingerprint"]
    file = tmp_path / "state/run.json"
    file.write_text("latest")
    assert guard.scan_state(file.parent) != before
    before = guard.scan_state(file.parent)
    other = file.parent / "finished-run"
    other.write_text("finished")
    other.unlink()
    assert guard.scan_state(file.parent) != before


@pytest.mark.parametrize("change", ["run", "worker", "instigator"])
def test_scan_is_followed_by_a_fresh_drain_probe(guard, tmp_path, change):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)

    def command(args):
        result = runtime.command(args)
        if args[-1] == guard.state_probe():
            if change == "run": runtime.runs = [run_row("QUEUED")]
            if change == "worker": runtime.workers = [{"pid": 80}]
            if change == "instigator": runtime.states[0]["status"] = "RUNNING"
        return result

    with pytest.raises(guard.ContractError):
        guard.verify(value, _SHA, command, runtime.graphql)


def test_foreign_location_is_read_only_but_state_change_refuses(guard, tmp_path):
    value = receipt(guard, tmp_path)
    value["instigators"].append({"location": "weather", "repository": "weather", "kind": "sensor",
                                 "name": "weather_sensor", "status": "RUNNING"})
    runtime = Runtime(guard, value)
    runtime.runs = [run_row(origin="weather", tag=None)]
    guard.verify(value, _SHA, runtime.command, runtime.graphql)
    runtime.states[1]["status"] = "STOPPED"
    with pytest.raises(guard.ContractError, match="instigators"):
        guard.verify(value, _SHA, runtime.command, runtime.graphql)


@pytest.mark.parametrize("change", ["short-release", "missing-role", "extra-role", "different-cs", "missing-times", "copy-diff"])
def test_old_or_incomplete_receipt_never_falls_back(guard, tmp_path, change):
    value = receipt(guard, tmp_path)
    runtime = Runtime(guard, value)
    if change == "short-release": value["release_sha"] = _SHA[:12]
    if change == "missing-role": del value["images"]["backend"]
    if change == "extra-role": value["images"]["migrate"] = _ID
    if change == "different-cs": value["images"]["dagster-code-server"] = "sha256:" + "e" * 64
    if change == "missing-times": del value["state"]["fingerprint"]["entries"]["run.json"]["ctime_ns"]
    if change == "copy-diff": value["state"]["manifest"]["run.json"]["bytes"] += 1
    with pytest.raises(guard.ContractError):
        guard.verify(value, _SHA, runtime.command, runtime.graphql)


def test_official_preparation_only_verifies_the_strict_handoff(tmp_path):
    text = _REMOTE.read_text()
    start = text.index('PREBUILT_COMPOSE_FILE="$(mktemp')
    tail = '\nverify_legacy_compose compose || exit 2\n'
    branch = text[start:text.index(tail, start) + len(tail)]
    log = tmp_path / "build-calls"
    script = ('set -euo pipefail\nREMOTE_APP_DIR="$APP"\n'
              + 'strict_prebuilt_gate() { echo gate >> "$CALLS"; echo "{}"; }\n'
              + 'compose() { echo "$*" >> "$CALLS"; }\n'
              + 'verify_legacy_compose() { "$@" config --format json; }\n' + branch)
    result = subprocess.run(["bash", "-c", script], env={**os.environ, "CALLS": str(log), "APP": str(tmp_path)},
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert log.read_text().splitlines() == ["gate", "config --format json"]


def test_official_strict_branch_has_no_build_wait_or_fallback(tmp_path):
    text = _REMOTE.read_text()
    assert '"deploy-prebuilt"' in text
    branch = text[text.index('# BEGIN replacement gate'):text.index('# END replacement gate')]
    for busy, mounted in [(False, False), (True, False), (False, True)]:
        log = tmp_path / f"strict-{busy}-{mounted}"
        script = ('set -euo pipefail\n'
            + 'strict_prebuilt_gate() { echo probe >> "$CALLS"; ' + ('return 2; ' if busy else '') + '}\n'
            + 'compose() { printf "%s\\n" "$*" >> "$CALLS"; }\n'
            + 'verify_manager_instance_config() { return 0; }\n'
            + 'verify_legacy_compose() { echo mount-check >> "$CALLS"; ' + ('return 2; ' if mounted else '') + '}\n'
            + 'sleep() { echo unexpected-sleep >> "$CALLS"; exit 77; }\n'
            + branch)
        result = subprocess.run(["bash", "-c", script], env={**os.environ, "CALLS": str(log)}, capture_output=True, text=True)
        calls = log.read_text().splitlines()
        assert result.returncode == (2 if busy or mounted else 0), result.stderr
        expected = ["mount-check"]
        if not mounted:
            expected.append("probe")
        if not busy and not mounted:
            expected.append("up -d --no-build --pull never --no-deps backend dagster-code-server")
        assert calls == expected


@pytest.mark.parametrize("change", [None, "admin-id", "gateway-id", "release", "missing-release", "architecture", "missing-input"])
def test_admin_handoff_checks_only_its_two_pinned_images(guard, change):
    admin = {"Id": _ID, "Architecture": "amd64", "Config": {"Env": ["FOREST_ADMIN_RELEASE_SHA=" + _SHA]}}
    gateway = {"Id": "sha256:" + "b" * 64, "Architecture": "amd64"}
    admin_id = _ID
    if change == "admin-id": admin["Id"] = gateway["Id"]
    if change == "gateway-id": gateway["Id"] = _ID
    if change == "release": admin["Config"]["Env"] = ["FOREST_ADMIN_RELEASE_SHA=" + "a" * 40]
    if change == "missing-release": admin["Config"]["Env"] = []
    if change == "architecture": admin["Architecture"] = "arm64"
    if change == "missing-input": admin_id = None
    calls = []

    def command(args):
        calls.append(args)
        assert args[:3] == ["docker", "image", "inspect"]
        return [admin if args[3] == _ID else gateway]

    if change:
        with pytest.raises(guard.ContractError):
            guard.admin_overlay(_SHA, admin_id, "sha256:" + "b" * 64, command)
    else:
        overlay = guard.admin_overlay(_SHA, admin_id, gateway["Id"], command)
        assert set(overlay["services"]) == {"forest-admin-web", "forest-api-gateway"}
        assert overlay["services"]["forest-admin-web"]["image"] == _ID
        assert len(calls) == 2


@pytest.mark.parametrize("failed", [False, True])
def test_official_admin_branch_has_no_build_and_never_falls_back(tmp_path, failed):
    text = (_SCRIPTS / "deploy-forest-admin-prod.sh").read_text()
    # 이미지 확인은 checkout을 덮기 전에 끝난다.
    assert text.index("# END admin prebuilt check") < text.index("rsync -a ") < text.index("# BEGIN admin replacement gate")
    branch = "\n".join(text[text.index(f"# BEGIN admin {name}"):text.index(f"# END admin {name}")]
                       for name in ("prebuilt check", "replacement gate"))
    log = tmp_path / "admin-calls"
    script = ('set -euo pipefail\nadmin_deploy_mode=deploy-prebuilt\n'
              + 'stage="$APP"\nREMOTE_STAGE="$APP"\nCANDIDATE_SHA="$SHA"\nprebuilt_admin_id="$ID"\nprebuilt_gateway_id="$ID"\nREMOTE_ENV_FILE=.env.prod\n'
              + 'python3() { echo validate >> "$CALLS"; ' + ('return 2; ' if failed else 'echo "{}"; ') + '}\n'
              + 'docker() { echo "$*" >> "$CALLS"; }\n'
              + 'require_password_gate() { echo "gate ${gate_image[*]} $*" >> "$CALLS"; }\n' + branch)
    result = subprocess.run(["bash", "-c", script], env={**os.environ, "APP": str(tmp_path), "SHA": _SHA,
                            "ID": _ID, "CALLS": str(log)}, capture_output=True, text=True)
    calls = log.read_text().splitlines()
    assert result.returncode == (2 if failed else 0), result.stderr
    assert calls[0] == "validate"
    assert len(calls) == (1 if failed else 3)
    if not failed:
        # 비밀번호 저장소 관문이 컨테이너 교체보다 먼저이고, 교체할 관리 화면 이미지로 확인한다.
        assert calls[1].startswith(f"gate --image {_ID} -f docker-compose.forest-admin.yml -f ")
        assert "--no-build --pull never --no-deps --force-recreate forest-api-gateway forest-admin-web" in calls[2]
        assert "--build" not in calls[2]
        assert "dagster" not in calls[2]
