"""배포 전 Forest pause·drain과 배포 뒤 restore 스크립트(T-DEPLOY-02)."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

LOC = "kor-travel-forest"


def _module():
    path = Path(__file__).parents[2] / "scripts" / "dagster-forest-quiesce.py"
    if not path.exists():
        path = Path("/app/scripts/dagster-forest-quiesce.py")
    spec = importlib.util.spec_from_file_location("dagster_forest_quiesce", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


q = _module()


@pytest.fixture(autouse=True)
def _no_other_deploy_tools(monkeypatch):
    # 실제 pgrep·systemctl을 부르지 않는다. 사전 검사 자체는 아래 전용 시험이 본다.
    monkeypatch.setattr(q, "other_deploy_tools", list)


class FakeDagster(q.Dagster):
    """GraphQL 요청 문자열로 분기하는 메모리 공용 instance."""

    def __init__(self, items, runs=(), workers=(), location=LOC, code_server="cs"):
        super().__init__("http://127.0.0.1:11002/graphql", code_server, location)
        # items: (location, repo, kind, name) -> {"stored": None|"RUNNING"|"STOPPED", "default": ...}
        self.items = {k: dict(v) for k, v in items.items()}
        self.runs = list(runs)
        self.worker_pids = list(workers)
        self.mutations = []

    def status(self, key):
        item = self.items[key]
        return item["stored"] or item["default"]

    def graphql(self, query, variables=None):
        variables = variables or {}
        if query.startswith("{repositoriesOrError"):
            repos = {}
            for (loc, repo, kind, name), item in self.items.items():
                node = repos.setdefault((loc, repo), {"name": repo, "location": {"name": loc}, "schedules": [], "sensors": []})
                node[kind + "s"].append({
                    "id": f"{loc}|{kind}|{name}", "name": name, "defaultStatus": item["default"],
                    "canReset": item["stored"] is not None, kind + "State": {"status": self.status((loc, repo, kind, name))},
                    **({"cronSchedule": item.get("cron", "0 3 * * *"), "pipelineName": item.get("job", name + "_job")}
                       if kind == "schedule" else
                       {"targets": [{"pipelineName": job} for job in item.get("targets", [])]}),
                })
            return {"repositoriesOrError": {"__typename": "RepositoryConnection", "nodes": list(repos.values())}}
        if query.startswith("{runsOrError"):
            return {"runsOrError": {"__typename": "Runs", "results": self.runs}}
        for field in ("stopRunningSchedule", "stopSensor"):
            if field + "(" in query:
                key = next(k for k in self.items if f"{k[0]}|{k[2]}|{k[3]}" == variables["id"])
                assert key[0] == self.location, "다른 테넌트를 건드렸다"
                self.items[key]["stored"] = "STOPPED"
                self.mutations.append((field, key[3]))
                return {field: {"__typename": "ScheduleStateResult" if field == "stopRunningSchedule" else "StopSensorMutationResult"}}
        for field in ("startSchedule", "startSensor", "resetSchedule", "resetSensor"):
            if field + "(" in query:
                sel = variables["s"]
                name = sel.get("scheduleName") or sel.get("sensorName")
                key = next(k for k in self.items if k[0] == sel["repositoryLocationName"] and k[3] == name)
                self.items[key]["stored"] = None if field.startswith("reset") else "RUNNING"
                self.mutations.append((field, name))
                return {field: {"__typename": "ScheduleStateResult" if "Schedule" in field else "Sensor"}}
        raise AssertionError(query)

    def workers(self):
        return list(self.worker_pids)


def _items():
    return {
        (LOC, "forest", "schedule", "short_a"): {"stored": "RUNNING", "default": "STOPPED"},
        (LOC, "forest", "schedule", "course"): {"stored": None, "default": "RUNNING"},
        (LOC, "forest", "schedule", "manual_only"): {"stored": "STOPPED", "default": "RUNNING"},
        (LOC, "forest", "sensor", "recovery"): {"stored": "RUNNING", "default": "STOPPED"},
        ("kor-travel-weather", "weather", "schedule", "forecast"): {"stored": "RUNNING", "default": "STOPPED"},
    }


def _run(dagster, *argv):
    args = q.parse(list(argv))
    try:
        return q.COMMANDS[args.command](dagster, args)
    except q.QuiesceError as exc:
        return f"error: {exc}"


def test_full_cycle_pauses_only_forest_and_restores_original_mode(tmp_path):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    assert _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only") == 0
    data = json.loads(snap.read_text(encoding="utf-8"))
    assert {"location", "repository", "kind", "name", "status"} == set(data["instigators"][0])
    assert (snap.stat().st_mode & 0o777) in (0o600, 0o666)  # Windows는 권한 비트를 무시한다

    assert _run(fake, "pause", "--snapshot", str(snap)) == 0
    assert all(fake.status(k) == "STOPPED" for k in fake.items if k[0] == LOC)
    assert fake.status(("kor-travel-weather", "weather", "schedule", "forecast")) == "RUNNING"
    assert {name for _, name in fake.mutations} == {"short_a", "course", "recovery"}
    assert _run(fake, "check", "--snapshot", str(snap)) == 0

    fake.mutations.clear()
    assert _run(fake, "restore", "--snapshot", str(snap)) == 0
    # 기본값을 따르던 course은 reset으로 기본값 추종에 돌아가고, 명시 RUNNING은 start, 명시 STOPPED는 그대로.
    assert sorted(fake.mutations) == [("resetSchedule", "course"), ("startSchedule", "short_a"), ("startSensor", "recovery")]
    assert fake.items[(LOC, "forest", "schedule", "course")]["stored"] is None
    assert fake.status((LOC, "forest", "schedule", "manual_only")) == "STOPPED"
    # 다시 restore해도 바꿀 것이 없다.
    fake.mutations.clear()
    assert _run(fake, "restore", "--snapshot", str(snap)) == 0
    assert fake.mutations == []


def test_snapshot_never_overwrites_and_refuses_already_paused_state(tmp_path):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    assert _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only") == 0
    original = snap.read_text(encoding="utf-8")
    assert "이미 있다" in _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    assert snap.read_text(encoding="utf-8") == original

    _run(fake, "pause", "--snapshot", str(snap))
    assert "--expect-stopped와 다르다" in _run(fake, "snapshot", "--out", str(tmp_path / "late.json"),
                                              "--expect-stopped", "manual_only")
    assert not (tmp_path / "late.json").exists()


def test_pause_refuses_when_another_tenant_changed_since_snapshot(tmp_path):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    fake.items[("kor-travel-weather", "weather", "schedule", "forecast")]["stored"] = "STOPPED"
    assert "바뀐 instigator" in _run(fake, "pause", "--snapshot", str(snap))
    assert fake.mutations == []


def test_pause_is_rerunnable_after_partial_pause(tmp_path):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    fake.items[(LOC, "forest", "schedule", "short_a")]["stored"] = "STOPPED"
    assert _run(fake, "pause", "--snapshot", str(snap)) == 0
    assert ("stopRunningSchedule", "short_a") not in fake.mutations


@pytest.fixture(autouse=True)
def no_restop_wait(monkeypatch):
    monkeypatch.setattr(q, "RESTOP_WAIT_SECONDS", 0)


@pytest.mark.parametrize("revivals", [1, 2])
def test_pause_stops_a_sensor_revived_by_its_last_evaluation_only_once_more(tmp_path, monkeypatch, revivals):
    """멈추는 순간 돌던 센서는 끝나면서 다시 켜진다. 기다렸다가 그 센서만 한 번 더 멈추고, 또 켜지면 거절한다."""
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    original, left, waits = fake.graphql, [revivals], []

    def graphql(query, variables=None):
        result = original(query, variables)
        if "stopSensor(" in query and left[0]:
            left[0] -= 1
            fake.items[(LOC, "forest", "sensor", "recovery")]["stored"] = "RUNNING"
        return result

    monkeypatch.setattr(fake, "graphql", graphql)
    monkeypatch.setattr(q.time, "sleep", waits.append)
    result = _run(fake, "pause", "--snapshot", str(snap))
    assert waits == [q.RESTOP_WAIT_SECONDS]
    assert sorted(name for _, name in fake.mutations) == ["course", "recovery", "recovery", "short_a"]
    assert result == 0 if revivals == 1 else "pause 뒤 상태가 기대와 다르다" in result


@pytest.mark.parametrize("command", ["pause", "pause-long"])
@pytest.mark.parametrize("revivals", [0, 1, 2])
def test_both_pauses_wait_for_the_last_evaluation_before_looking(tmp_path, monkeypatch, command, revivals):
    """평가가 끝나는 때는 멈춘 직후가 아니라 기다리는 동안이다."""
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    fake.items[(LOC, "forest", "sensor", "recovery")]["targets"] = ["course_job"]
    key, original, left = (LOC, "forest", "sensor", "recovery"), fake.graphql, [revivals - 1]

    def graphql(query, variables=None):
        again = "stopSensor(" in query and fake.items[key]["stored"] == "RUNNING" and left[0] > 0 and len(waits) > 0
        result = original(query, variables)
        if again:
            fake.items[key]["stored"] = "RUNNING"
        return result

    waits = []

    def sleep(seconds):
        waits.append(seconds)
        if revivals:
            fake.items[key]["stored"] = "RUNNING"

    monkeypatch.setattr(fake, "graphql", graphql)
    monkeypatch.setattr(q.time, "sleep", sleep)
    result = _run(fake, command, "--snapshot", str(snap))
    assert waits == [0]
    assert result == 0 if revivals < 2 else "recovery" in result
    assert fake.status(key) == ("RUNNING" if revivals == 2 else "STOPPED")


@pytest.mark.parametrize(
    ("run", "blocks"),
    [
        ({"runId": "a", "status": "QUEUED", "repositoryOrigin": {"repositoryLocationName": LOC}, "tags": []}, True),
        ({"runId": "b", "status": "STARTED", "repositoryOrigin": None, "tags": [{"key": "dagster/code_location", "value": LOC}]}, True),
        ({"runId": "c", "status": "STARTED", "repositoryOrigin": None, "tags": []}, True),  # 출처 불명
        ({"runId": "d", "status": "STARTED", "repositoryOrigin": {"repositoryLocationName": "kor-travel-weather"}, "tags": []}, False),
    ],
)
def test_drain_blocks_on_forest_or_unclear_runs_and_keeps_pause_on_timeout(tmp_path, run, blocks):
    fake = FakeDagster(_items(), runs=[run])
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    _run(fake, "pause", "--snapshot", str(snap))
    code = _run(fake, "drain", "--snapshot", str(snap), "--timeout", "0", "--interval", "0")
    assert code == (3 if blocks else 0)
    assert all(fake.status(k) == "STOPPED" for k in fake.items if k[0] == LOC)


def test_drain_waits_for_code_server_workers(tmp_path):
    fake = FakeDagster(_items(), workers=[101])
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    _run(fake, "pause", "--snapshot", str(snap))
    assert _run(fake, "check", "--snapshot", str(snap)) == 1
    fake.worker_pids = []
    assert _run(fake, "drain", "--snapshot", str(snap), "--timeout", "0") == 0


def test_snapshot_refuses_any_stopped_forest_instigator_without_flag(tmp_path):
    # 명시 STOPPED(manual_only)는 앞선 배포의 pause 잔재일 수 있다.
    fake = FakeDagster(_items())
    assert "manual_only" in _run(fake, "snapshot", "--out", str(tmp_path / "s.json"))
    assert not (tmp_path / "s.json").exists()


def test_restore_continues_past_a_failed_mutation_and_exits_nonzero(tmp_path):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    _run(fake, "pause", "--snapshot", str(snap))
    original = fake.graphql

    def flaky(query, variables=None):
        if "startSchedule(" in query and variables["s"]["scheduleName"] == "short_a":
            return {"startSchedule": {"__typename": "PythonError", "message": "boom"}}
        return original(query, variables)

    fake.graphql = flaky
    result = _run(fake, "restore", "--snapshot", str(snap))
    assert "startSchedule short_a" in result
    # 실패한 것 뒤의 instigator도 되돌렸다.
    assert fake.status((LOC, "forest", "sensor", "recovery")) == "RUNNING"
    assert fake.items[(LOC, "forest", "schedule", "course")]["stored"] is None


def test_drain_retries_transient_failures_within_timeout(tmp_path):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    _run(fake, "pause", "--snapshot", str(snap))
    calls = {"n": 0}

    def workers():
        calls["n"] += 1
        if calls["n"] == 1:
            raise q.TransientError("docker exec timeout")
        return []

    fake.workers = workers
    assert _run(fake, "drain", "--snapshot", str(snap), "--timeout", "5", "--interval", "0") == 0
    assert calls["n"] == 2


def test_queries_validate_against_the_pinned_dagster_graphql_schema():
    graphql = pytest.importorskip("graphql")
    schema_module = pytest.importorskip("dagster_graphql.schema")
    schema = schema_module.create_schema().graphql_schema
    documents = [q.CATALOG_QUERY, q.RUNS_QUERY,
                 "mutation($id:String){stopRunningSchedule(id:$id){__typename ... on PythonError{message}}}",
                 "mutation($id:String){stopSensor(id:$id){__typename ... on PythonError{message}}}"]
    for field, selector_kind, input_type in (
        ("startSchedule", "scheduleSelector", "ScheduleSelector"), ("resetSchedule", "scheduleSelector", "ScheduleSelector"),
        ("startSensor", "sensorSelector", "SensorSelector"), ("resetSensor", "sensorSelector", "SensorSelector"),
    ):
        documents.append(f"mutation($s:{input_type}!){{{field}({selector_kind}:$s){{__typename ... on PythonError{{message}}}}}}")
    for document in documents:
        assert graphql.validate(schema, graphql.parse(document)) == [], document


def test_restore_reports_removed_and_new_instigators(tmp_path, capsys):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    _run(fake, "pause", "--snapshot", str(snap))
    del fake.items[(LOC, "forest", "sensor", "recovery")]
    fake.items[(LOC, "forest", "schedule", "brand_new")] = {"stored": None, "default": "RUNNING"}
    assert "집합이 snapshot과 다르다" in _run(fake, "restore", "--snapshot", str(snap))
    out = capsys.readouterr().out
    assert "sensor recovery" in out and "schedule brand_new" in out
    assert fake.items[(LOC, "forest", "schedule", "brand_new")]["stored"] is None


def test_only_loopback_graphql_is_accepted():
    with pytest.raises(q.QuiesceError):
        q.Dagster("http://192.168.1.13:11002/graphql", "cs")
    with pytest.raises(q.QuiesceError):
        q.Dagster("https://127.0.0.1:11002/graphql", "cs")


# ── 2단계 drain(pause-long → drain-long → pause → drain) ─────────────────────────────────────

def _two_phase_items():
    return {
        # staggered_cron(interval_minutes=5, phase_minutes=1) — 5분 주기 수집(짧은 주기 예시)
        (LOC, "forest", "schedule", "short_a"): {"stored": None, "default": "RUNNING", "cron": "1-59/5 * * * *"},
        (LOC, "forest", "schedule", "short_b"): {"stored": "RUNNING", "default": "RUNNING", "cron": "3-59/5 * * * *"},
        (LOC, "forest", "schedule", "course"): {"stored": None, "default": "RUNNING", "cron": "0 */8 * * *"},
        (LOC, "forest", "schedule", "hourly_reference"): {"stored": None, "default": "RUNNING", "cron": "0 * * * *"},
        # run을 내지 않는 회수 sensor, 5분 job의 infra 재시도, 긴 job의 infra 재시도.
        (LOC, "forest", "sensor", "recovery"): {"stored": "RUNNING", "default": "STOPPED"},
        (LOC, "forest", "sensor", "infra_retry_short_a"): {"stored": None, "default": "RUNNING", "targets": ["short_a_job"]},
        (LOC, "forest", "sensor", "infra_retry_short_b"): {"stored": None, "default": "RUNNING", "targets": ["short_b_job"]},
        (LOC, "forest", "sensor", "infra_retry_course"): {"stored": None, "default": "RUNNING", "targets": ["course_job"]},
        (LOC, "forest", "sensor", "annual_reference"): {"stored": None, "default": "RUNNING",
                                                          "targets": ["annual_reference_job"]},
        ("kor-travel-weather", "weather", "schedule", "alerts"): {"stored": None, "default": "RUNNING", "cron": "*/5 * * * *"},
    }


def _run_row(run_id, *, job=None, schedule=None, sensor=None, location=LOC, status="STARTED"):
    tags = [{"key": "dagster/code_location", "value": location}]
    if schedule:
        tags.append({"key": "dagster/schedule_name", "value": schedule})
    if sensor:
        tags.append({"key": "dagster/sensor_name", "value": sensor})
    return {"runId": run_id, "status": status, "pipelineName": job, "repositoryOrigin": {"repositoryLocationName": location},
            "tags": tags}


@pytest.mark.parametrize(
    ("cron", "short"),
    [
        ("*/5 * * * *", True),
        ("1-59/5 * * * *", True),
        ("*/10 * * * *", True),
        ("26,41 * * * *", False),  # 45분 공백(41→26)
        ("0,15,30,45 * * * *", True),
        ("0 * * * *", False),
        ("*/5 9-18 * * *", False),  # 시간 제한 — 밤에는 공백이 길다
        ("0 */8 * * *", False),
        ("@hourly", False),
        ("", False),
        (None, False),
    ],
)
def test_short_cadence(cron, short):
    assert q.short_cadence(cron, 15) is short


def test_two_phase_keeps_short_schedules_running_while_long_runs_drain(tmp_path):
    long_run = _run_row("long", job="course_job", schedule="course")
    short_run = _run_row("short", job="short_a_job", schedule="short_a")
    retry_run = _run_row("retry", job="short_b_job", sensor="infra_retry_short_b")
    fake = FakeDagster(_two_phase_items(), runs=[long_run, short_run, retry_run], workers=[11, 12])
    snap = tmp_path / "snap.json"
    assert _run(fake, "snapshot", "--out", str(snap)) == 0

    assert _run(fake, "pause-long", "--snapshot", str(snap)) == 0
    assert sorted(name for _, name in fake.mutations) == ["annual_reference", "course", "hourly_reference", "infra_retry_course"]
    for name in ("short_a", "short_b"):
        assert fake.status((LOC, "forest", "schedule", name)) == "RUNNING"
    # 5분 수집을 지키는 sensor(회수·그 job의 infra 재시도)는 1단계에도 돈다.
    for name in ("recovery", "infra_retry_short_a", "infra_retry_short_b"):
        assert fake.status((LOC, "forest", "sensor", name)) == "RUNNING"
    assert fake.status(("kor-travel-weather", "weather", "schedule", "alerts")) == "RUNNING"

    # 긴 run이 남아 있으면 기다린다(상한 0 → 3). 짧은 주기는 그대로 RUNNING이다.
    assert _run(fake, "drain-long", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 3
    assert fake.status((LOC, "forest", "schedule", "short_a")) == "RUNNING"
    # 짧은 job run(schedule이 냈든 infra 재시도 sensor가 냈든)만 남으면 1단계 끝.
    fake.runs = [short_run, retry_run]
    assert _run(fake, "drain-long", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 0

    # 2단계: 나머지(짧은 주기)까지 멈추고 짧은 run·worker가 끝나기를 기다린다.
    assert _run(fake, "pause", "--snapshot", str(snap)) == 0
    assert all(fake.status(k) == "STOPPED" for k in fake.items if k[0] == LOC)
    assert _run(fake, "drain", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 3
    fake.runs, fake.worker_pids = [], []
    assert _run(fake, "drain", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 0
    assert _run(fake, "check", "--snapshot", str(snap)) == 0

    fake.mutations.clear()
    assert _run(fake, "restore", "--snapshot", str(snap)) == 0
    assert all(fake.status(k) == "RUNNING" for k in fake.items)


def test_drain_long_counts_manual_unclear_and_long_job_runs_as_long(tmp_path):
    items = _two_phase_items()
    # 긴 job과 짧은 job을 함께 겨누는 재시도 sensor(weather `weather_infrastructure_retry` 모양)는 1단계에서 멈춘다.
    items[(LOC, "forest", "sensor", "infra_retry_all")] = {"stored": None, "default": "RUNNING",
                                                              "targets": ["short_a_job", "course_job"]}
    fake = FakeDagster(items)
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap))
    _run(fake, "pause-long", "--snapshot", str(snap))
    assert fake.status((LOC, "forest", "sensor", "infra_retry_all")) == "STOPPED"
    for run in (
        _run_row("manual", job="course_job"),  # 손으로 띄운 긴 job
        _run_row("paused", job="course_job", schedule="course"),  # 1단계에서 멈춘 schedule이 낸 run
        _run_row("nojob"),  # job을 모르는 run
        {"runId": "x", "status": "STARTED", "repositoryOrigin": None, "tags": []},  # 출처 불명
    ):
        fake.runs = [run]
        assert _run(fake, "drain-long", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 3, run
    fake.runs = [_run_row("other-tenant", job="alerts_job", schedule="alerts", location="kor-travel-weather")]
    assert _run(fake, "drain-long", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 0


def test_kept_sensor_targeting_a_long_job_does_not_hide_its_runs(tmp_path):
    fake = FakeDagster(_two_phase_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap))
    assert _run(fake, "pause-long", "--snapshot", str(snap), "--keep", "infra_retry_course") == 0
    assert fake.status((LOC, "forest", "sensor", "infra_retry_course")) == "RUNNING"
    # 남긴 sensor가 낸 run이라도 긴 job이면 기다린다(instigator가 아니라 job으로 가른다).
    fake.runs = [_run_row("r", job="course_job", sensor="infra_retry_course")]
    assert _run(fake, "drain-long", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 3


def test_pause_long_keep_validation_and_threshold(tmp_path, capsys):
    items = _two_phase_items()
    items[(LOC, "forest", "sensor", "course")] = {"stored": None, "default": "RUNNING", "targets": ["course_job"]}
    items[(LOC, "forest", "schedule", "manual_only")] = {"stored": "STOPPED", "default": "RUNNING"}
    fake = FakeDagster(items)
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    assert "없다: nope" in _run(fake, "pause-long", "--snapshot", str(snap), "--keep", "nope")
    assert "모호하다): course" in _run(fake, "pause-long", "--snapshot", str(snap), "--keep", "course")
    assert fake.mutations == []
    assert _run(fake, "pause-long", "--snapshot", str(snap), "--keep", "manual_only", "--short-max-minutes", "60") == 0
    assert "manual_only: 이미 STOPPED" in capsys.readouterr().err
    # 60분 이하 간격이면 매시 schedule도 남는다.
    assert sorted(name for _, name in fake.mutations) == ["annual_reference", "course", "course", "infra_retry_course"]
    assert fake.status((LOC, "forest", "schedule", "hourly_reference")) == "RUNNING"


def test_drain_long_refuses_drift(tmp_path):
    fake = FakeDagster(_two_phase_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap))
    _run(fake, "pause-long", "--snapshot", str(snap))
    fake.items[("kor-travel-weather", "weather", "schedule", "alerts")]["stored"] = "STOPPED"
    assert "바뀐 instigator" in _run(fake, "drain-long", "--snapshot", str(snap), "--timeout", "0", "--interval", "0")


def test_location_option_targets_another_tenant_only(tmp_path):
    weather = "kortravelweather_dagster.definitions"
    cs = "kor-travel-weather-dagster-code-server-latest"
    items = {
        (weather, "weather", "schedule", "regional_alerts"): {"stored": None, "default": "RUNNING", "cron": "*/5 * * * *"},
        (weather, "weather", "schedule", "kma_short_forecast"): {"stored": None, "default": "RUNNING",
                                                                 "cron": "15 2,5,8,11,14,17,20,23 * * *"},
        (weather, "weather", "sensor", "sync_recovery"): {"stored": None, "default": "RUNNING"},
        (weather, "weather", "sensor", "infra_retry"): {"stored": None, "default": "RUNNING",
                                                        "targets": ["regional_alerts_job", "kma_short_forecast_job"]},
        (LOC, "forest", "schedule", "course"): {"stored": None, "default": "RUNNING", "cron": "0 */8 * * *"},
    }
    fake = FakeDagster(items, location=weather, code_server=cs)
    snap = tmp_path / "snap.json"
    args = ["--location", weather, "--code-server", cs]
    assert q.parse([*args, "status"]).code_server == cs
    assert _run(fake, *args, "snapshot", "--out", str(snap)) == 0
    data = json.loads(snap.read_text(encoding="utf-8"))
    assert (data["location"], data["code_server"]) == (weather, cs)
    assert _run(fake, *args, "pause-long", "--snapshot", str(snap)) == 0
    assert sorted(name for _, name in fake.mutations) == ["infra_retry", "kma_short_forecast"]
    assert _run(fake, *args, "pause", "--snapshot", str(snap)) == 0
    assert fake.status((LOC, "forest", "schedule", "course")) == "RUNNING"
    # forest용 snapshot으로 다른 location을 다루지 않는다.
    forest = FakeDagster(items)
    assert "snapshot이 아니다" in _run(forest, "pause", "--snapshot", str(snap))


def test_non_default_location_requires_and_pins_the_code_server(tmp_path, capsys):
    weather = "kortravelweather_dagster.definitions"
    with pytest.raises(SystemExit):
        q.parse(["--location", weather, "status"])
    assert "--code-server" in capsys.readouterr().err
    assert q.parse(["status"]).code_server == q.DEFAULT_CODE_SERVER
    items = {(weather, "weather", "schedule", "regional_alerts"): {"stored": None, "default": "RUNNING", "cron": "*/5 * * * *"}}
    snap = tmp_path / "snap.json"
    _run(FakeDagster(items, location=weather, code_server="weather-cs"), "snapshot", "--out", str(snap))
    # 다른 code-server로 drain·check·restore하면 거짓 통과할 수 있다 — 거절한다.
    other = FakeDagster(items, location=weather, code_server="kor-travel-forest-dagster-code-server-1")
    for command in ("drain", "check", "restore", "pause", "pause-long", "drain-long"):
        assert "code-server" in str(_run(other, command, "--snapshot", str(snap))), command


def test_old_snapshot_without_code_server_is_accepted_only_for_the_default(tmp_path):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    data = json.loads(snap.read_text(encoding="utf-8"))
    del data["code_server"]
    old = tmp_path / "old.json"
    old.write_text(json.dumps(data), encoding="utf-8")
    real = FakeDagster(_items(), code_server=q.DEFAULT_CODE_SERVER)
    assert _run(real, "check", "--snapshot", str(old)) in (0, 1)
    assert "code-server" in _run(fake, "check", "--snapshot", str(old))  # fake의 "cs"는 기본 컨테이너가 아니다


# ── 원래 STOPPED 정확 지정·다른 배포 도구 배제·restore 안내 ───────────────────────────────────

def test_expect_stopped_must_match_exactly(tmp_path):
    fake = FakeDagster(_items())
    assert "뜻밖의 STOPPED: manual_only" in _run(fake, "snapshot", "--out", str(tmp_path / "a.json"))
    # 기대한 이름이 RUNNING이면(앞선 배포가 되살렸거나 이름이 틀렸다) 거절한다.
    assert "RUNNING이거나 없음: short_a" in _run(fake, "snapshot", "--out", str(tmp_path / "b.json"),
                                              "--expect-stopped", "manual_only", "--expect-stopped", "short_a")
    assert _run(fake, "snapshot", "--out", str(tmp_path / "c.json"), "--expect-stopped", "manual_only") == 0
    assert not (tmp_path / "a.json").exists() and not (tmp_path / "b.json").exists()


@pytest.mark.parametrize("command", ["snapshot", "pause", "pause-long"])
def test_mutating_steps_refuse_while_another_deploy_tool_runs(tmp_path, monkeypatch, command):
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    assert _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only") == 0
    monkeypatch.setattr(q, "other_deploy_tools", lambda: ["pgrep: 4242 bash apply-when-ready.sh"])
    argv = ["--out", str(tmp_path / "x.json")] if command == "snapshot" else ["--snapshot", str(snap)]
    assert "다른 배포 도구가 돌고 있다" in _run(fake, command, *argv)
    assert fake.mutations == []


def test_restore_and_drain_still_work_while_another_tool_runs(tmp_path, monkeypatch):
    # 되돌리기는 막지 않는다 — 막으면 사고 중에 pause가 남는다.
    fake = FakeDagster(_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap), "--expect-stopped", "manual_only")
    _run(fake, "pause", "--snapshot", str(snap))
    monkeypatch.setattr(q, "other_deploy_tools", lambda: ["systemctl: codex-rollout.service"])
    assert _run(fake, "drain", "--snapshot", str(snap), "--timeout", "0", "--interval", "0") == 0
    assert _run(fake, "restore", "--snapshot", str(snap)) == 0


def test_other_deploy_tools_reads_pgrep_and_systemctl(monkeypatch):
    import os
    import subprocess

    calls = []

    def fake_run(argv, **kwargs):
        calls.append(argv[0])
        if argv[0] == "pgrep":
            out = f"{os.getpid()} python3 dagster-forest-quiesce.py\n777 bash /srv/x/apply-when-ready.sh\n"
            return subprocess.CompletedProcess(argv, 0, out, "")
        return subprocess.CompletedProcess(argv, 0, "codex-weather-rollout.service loaded active running x\n", "")

    monkeypatch.undo()
    monkeypatch.setattr(q.subprocess, "run", fake_run)
    found = q.other_deploy_tools()
    assert calls == ["pgrep", "systemctl"]
    assert found == ["pgrep: 777 bash /srv/x/apply-when-ready.sh",
                     "systemctl: codex-weather-rollout.service loaded active running x"]
    monkeypatch.setattr(q.subprocess, "run", lambda argv, **kw: subprocess.CompletedProcess(argv, 1, "", ""))
    assert q.other_deploy_tools() == []

    def missing(argv, **kw):
        raise FileNotFoundError(argv[0])

    monkeypatch.setattr(q.subprocess, "run", missing)
    with pytest.raises(q.QuiesceError, match="확인할 수 없다"):
        q.other_deploy_tools()


def test_drain_long_drift_says_restore_required(tmp_path):
    fake = FakeDagster(_two_phase_items())
    snap = tmp_path / "snap.json"
    _run(fake, "snapshot", "--out", str(snap))
    _run(fake, "pause-long", "--snapshot", str(snap))
    fake.items[("kor-travel-weather", "weather", "schedule", "alerts")]["stored"] = "STOPPED"
    message = _run(fake, "drain-long", "--snapshot", str(snap), "--timeout", "0", "--interval", "0")
    assert "RESTORE REQUIRED" in message and "restore --snapshot" in message


@pytest.mark.parametrize("origin,tags", [
    (LOC, ["weather"]), ("weather", [LOC]), (LOC, [LOC, LOC]),
    (None, [LOC, LOC]), ("weather", ["weather", "weather"]), (None, []), (LOC, [" "]),
])
def test_ambiguous_short_job_waits_in_both_phases(origin, tags):
    row = _run_row("r", job="short_a_job", schedule="short_a")
    row["repositoryOrigin"] = None if origin is None else {"repositoryLocationName": origin}
    row["tags"] = row["tags"][1:] + [{"key": "dagster/code_location", "value": tag} for tag in tags]
    fake = FakeDagster(_two_phase_items(), runs=[row])
    expected = [{"run_id": "r", "location": None, "status": "STARTED",
                 "job": "short_a_job", "schedule": "short_a", "sensor": None}]
    assert q.long_runs(fake) == expected
    assert q.forest_runs(fake) == expected


@pytest.mark.parametrize("payload", [
    {}, {"runsOrError": {"__typename": "Runs"}},
    {"runsOrError": {"__typename": "Runs", "results": [{"tags": []}]}},
    {"runsOrError": {"__typename": "Runs", "results": [_run_row(str(i), location="weather") for i in range(1000)]}},
])
def test_incomplete_runs_do_not_clear_drain(payload):
    fake = FakeDagster(_items())

    def graphql(query):
        assert "statuses:[NOT_STARTED,QUEUED,STARTING,STARTED,CANCELING]},limit:1000" in query
        assert "runId status pipelineName repositoryOrigin{repositoryLocationName} tags{key value}" in query
        return payload

    fake.graphql = graphql
    with pytest.raises(q.QuiesceError, match="불완전"):
        q.forest_runs(fake)


def test_graphql_errors_with_empty_runs_block(monkeypatch):
    import io

    body = {"errors": [{"message": "error"}], "data": {"runsOrError": {"__typename": "Runs", "results": []}}}
    monkeypatch.setattr(q.urllib.request, "urlopen", lambda *a, **kw: io.BytesIO(json.dumps(body).encode()))
    with pytest.raises(q.QuiesceError, match="GraphQL"):
        q.forest_runs(q.Dagster(q.DEFAULT_GRAPHQL_URL, "cs"))


def test_deploy_runs_distribution(tmp_path):
    # 승인 clone과 같은 상대 경로만 전달한다. 단독 복사·변조·링크는 명령 해석 전 차단한다.
    script = Path(q.__file__)
    copy = tmp_path / script.name
    copy.write_bytes(script.read_bytes())
    local = tmp_path / "_common"
    local.mkdir()
    module = local / "dagster_deploy_runs.py"
    original = script.parent / "_common" / module.name
    assert hashlib.sha256(original.read_bytes()).hexdigest() == q._DEPLOY_RUNS_SHA256

    def invoke(*args):
        return subprocess.run([sys.executable, "-IB", *args], cwd=tmp_path, capture_output=True, text=True)

    def refused():
        result = invoke(copy, "--help")
        assert result.returncode != 0 and "승인본" in result.stderr

    refused()
    module.write_bytes(original.read_bytes() + b"\n")
    refused()
    module.unlink()
    module.symlink_to(original)
    refused()
    module.unlink()
    local.rmdir()
    local.symlink_to(original.parent)
    refused()
    local.unlink()
    local.mkdir()
    module.write_bytes(original.read_bytes())
    assert invoke(copy, "--help").returncode == 0
    assert invoke("-c", "import runpy,sys; runpy.run_path(sys.argv[1])", copy).returncode == 0
