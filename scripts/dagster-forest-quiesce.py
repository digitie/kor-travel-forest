#!/usr/bin/env python3
"""Forest Dagster location을 배포 전에 멈추고(pause·drain) 배포 뒤 원래대로 되돌린다(restore).

승인된 source clone의 scripts/_common/dagster_deploy_runs.py도 함께 전달한다. 단독 복사는 거절한다.
운영(n150) 호스트에서 표준 라이브러리만으로 돈다. 공용 webserver의 loopback GraphQL만 쓰고
공용 daemon·다른 테넌트의 instigator는 건드리지 않는다.

Manager `ktdctl service-release apply-core-candidate forest`는 이 상태를 **검사만** 한다
(receipt의 `instigators`와 비교해 Forest는 모두 STOPPED·나머지는 그대로, Forest active run 0,
code-server worker 0). 멈추고 되돌리는 일은 배포 담당이 이 스크립트로 한다.

    snapshot --out S [--expect-stopped NAME]
                       원래 상태 저장(0600, 이미 있으면 거절). S의 `instigators`가 receipt 값이다. 원래 STOPPED인
                       것은 이름으로 정확히 준다(다르면 거절 — 앞선 pause 잔재 보호).
    pause-long --snapshot S [--keep NAME] [--short-max-minutes 15]
                       1단계: 짧은 주기 schedule(연속 tick 간격 15분 이하), 그 job만 겨누는(또는 run을 내지 않는)
                       sensor, --keep은 두고 나머지만 멈춘다.
    drain-long --snapshot S   1단계 대기: 짧은 job이 아닌 run이 끝날 때까지 기다린다. 짧은 주기는 계속 tick한다.
    pause    --snapshot S   2단계: 이 location의 RUNNING schedule·sensor를 모두 멈추고 결과를 다시 확인한다.
    drain    --snapshot S   2단계 대기: active run·worker가 0이 될 때까지 기다린다(상한 넘으면 pause 유지, 종료 3).
    check    --snapshot S   Manager와 같은 조건을 한 번 본다(0 통과, 1 미통과).
    restore  --snapshot S   저장한 상태로 되돌린다. 코드 기본값을 따르던 것은 reset으로 기본값 추종에 돌려놓는다.
    status             읽기 전용 요약.

`--location`(기본 kor-travel-forest)·`--code-server`로 같은 공용 plane의 다른 location에도 쓴다. 기본 location이 아니면
`--code-server`는 필수이고, snapshot에 적힌 code-server와 다르면 모든 명령이 거절한다.
snapshot·pause-long·pause는 다른 배포 도구(`apply-when-ready`·`rollout.py`·`codex-*` unit)가 돌면 거절한다.
종료 코드: 0 성공, 1 check 미통과, 2 오류(snapshot 뒤 instigator drift 포함 — 원인을 본 뒤 restore), 3 drain 상한 초과.
2단계 순서(pause-long → drain-long → pause → drain)는 긴 run을 기다리는 동안 짧은 주기 수집을
멈추지 않는다. 모두 멈추는 시간은 2단계 drain(짧은 run 종료) + 교체 + restore뿐이다.
"""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import os
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

# 승인된 clone의 scripts/_common도 함께 전달한다. 시스템 Python에서 외부 패키지를 찾지 않는다.
_DEPLOY_RUNS_SHA256 = "521768d8c7dfe11bee4a613c3bd1b2308a73c859f85b75f060b61e39448c0649"


def _load_deploy_runs():
    """격리 실행과 runpy 모두 검증한 바이트만 실행한다. 캐시나 검색 경로를 쓰지 않는다."""
    script = Path(__file__).absolute()
    try:
        if script.resolve(strict=True) != script:
            raise OSError
        directory = os.open(script.parent / "_common", os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            fd = os.open("dagster_deploy_runs.py", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
            with os.fdopen(fd, "rb") as source:
                if not stat.S_ISREG(os.fstat(fd).st_mode):
                    raise OSError
                data = source.read(65536)
        finally:
            os.close(directory)
        if len(data) == 65536 or hashlib.sha256(data).hexdigest() != _DEPLOY_RUNS_SHA256:
            raise OSError
    except (OSError, RuntimeError):
        raise SystemExit("Common 활성 실행 판정 파일이 없거나 승인본과 다르다") from None
    namespace = {"__name__": "_common.dagster_deploy_runs"}
    exec(compile(data, "_common/dagster_deploy_runs.py", "exec", dont_inherit=True), namespace)
    return namespace["assess_active_runs"], namespace["IncompleteActiveRuns"]


assess_active_runs, IncompleteActiveRuns = _load_deploy_runs()

LOCATION = "kor-travel-forest"
DEFAULT_GRAPHQL_URL = "http://127.0.0.1:11002/graphql"
DEFAULT_CODE_SERVER = "kor-travel-forest-dagster-code-server-1"
# Manager service_release_core_candidate._ACTIVE와 같다. QUEUED·NOT_STARTED도 막는다.
ACTIVE_STATUSES = ("NOT_STARTED", "QUEUED", "STARTING", "STARTED", "CANCELING")
# 다시 켜진 센서를 멈추기 전에 그 센서의 마지막 평가가 끝나기를 기다리는 시간.
RESTOP_WAIT_SECONDS = 10
RUN_LIMIT = 1000
RESPONSE_LIMIT = 4 * 1024 * 1024
# Manager _WORKER_PROBE와 같다. code-server 안의 실행 중 run 프로세스 PID 목록.
WORKER_PROBE = r"""
import os,pathlib,json
rows=[]
for p in pathlib.Path('/proc').iterdir():
 if not p.name.isdigit() or int(p.name)==os.getpid():continue
 try:
  args=(p/'cmdline').read_bytes().split(b'\0')
  if b'execute_run' in args or any(a.startswith(b'from multiprocessing.spawn import spawn_main') for a in args):rows.append(int(p.name))
 except (FileNotFoundError,ProcessLookupError):pass
print(json.dumps(rows))
"""

CATALOG_QUERY = (
    "{repositoriesOrError{__typename ... on RepositoryConnection{nodes{name location{name}"
    " schedules{id name defaultStatus canReset cronSchedule pipelineName scheduleState{status}}"
    " sensors{id name defaultStatus canReset targets{pipelineName} sensorState{status}}}}}}"
)
RUNS_QUERY = (
    "{runsOrError(filter:{statuses:[" + ",".join(ACTIVE_STATUSES) + "]},limit:" + str(RUN_LIMIT) + ")"
    "{__typename ... on Runs{results{runId status pipelineName repositoryOrigin{repositoryLocationName} tags{key value}}}}}"
)


class QuiesceError(RuntimeError):
    pass


class TransientError(QuiesceError):
    """webserver·docker 일시 실패. drain은 상한 안에서 다시 시도한다."""


class Dagster:
    def __init__(self, url: str, code_server: str, location: str = LOCATION) -> None:
        parts = urlsplit(url)
        if parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost"}:
            raise QuiesceError("공용 GraphQL은 loopback http 주소만 받는다")
        if not location:
            raise QuiesceError("location 이름이 비었다")
        self.url = url
        self.code_server = code_server
        self.location = location

    def graphql(self, query: str, variables: dict | None = None) -> dict:
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        request = urllib.request.Request(
            self.url, data=body, headers={"Content-Type": "application/json"}, method="POST"
        )
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                raw = response.read(RESPONSE_LIMIT + 1)
        except urllib.error.HTTPError as exc:
            # Dagster는 질의 오류를 HTTP 400으로 돌려준다.
            raise QuiesceError(f"GraphQL HTTP {exc.code}: {exc.read(500).decode(errors='replace')}") from None
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise TransientError(f"GraphQL 연결 실패: {exc}") from None
        if len(raw) > RESPONSE_LIMIT:
            raise QuiesceError("GraphQL 응답 상한을 넘었다")
        try:
            payload = json.loads(raw)
        except ValueError:
            raise QuiesceError("GraphQL 응답이 JSON이 아니다") from None
        if not isinstance(payload, dict):
            raise QuiesceError("GraphQL 응답 형식이 잘못됐다")
        if payload.get("errors") or not isinstance(payload.get("data"), dict):
            raise QuiesceError(f"GraphQL 오류: {json.dumps(payload.get('errors'), ensure_ascii=False)[:500]}")
        return payload["data"]

    def workers(self) -> list[int]:
        try:
            completed = subprocess.run(
                ["docker", "exec", self.code_server, "python", "-I", "-c", WORKER_PROBE],
                capture_output=True, text=True, timeout=60, check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            raise TransientError(f"worker probe 실행 실패: {exc}") from None
        if completed.returncode:
            raise TransientError(f"worker probe 실패(exit {completed.returncode}): {completed.stderr.strip()[:300]}")
        try:
            rows = json.loads(completed.stdout)
        except json.JSONDecodeError:
            raise QuiesceError("worker probe 응답이 JSON이 아니다") from None
        if not isinstance(rows, list):
            raise QuiesceError("worker probe 응답이 목록이 아니다")
        return rows


def catalog(dagster: Dagster) -> list[dict]:
    """모든 location의 schedule·sensor. Manager receipt `instigators` 행 + 복원에 쓰는 필드."""
    repos = dagster.graphql(CATALOG_QUERY)["repositoriesOrError"]
    if repos.get("__typename") != "RepositoryConnection":
        raise QuiesceError("instigator catalog 조회 실패")
    if len([r for r in repos["nodes"] if r["location"]["name"] == dagster.location]) != 1:
        raise QuiesceError(f"{dagster.location} repository가 없거나 둘 이상이다")
    rows: list[dict] = []
    for repo in repos["nodes"]:
        for kind in ("schedule", "sensor"):
            for item in repo[kind + "s"]:
                rows.append({
                    "location": repo["location"]["name"],
                    "repository": repo["name"],
                    "kind": kind,
                    "name": item["name"],
                    "status": item[kind + "State"]["status"],
                    "id": item["id"],
                    "default_status": item["defaultStatus"],
                    "explicit": bool(item["canReset"]),
                    "cron": item.get("cronSchedule") if kind == "schedule" else None,
                    # 이 instigator가 run을 낼 수 있는 job. 빈 목록인 sensor는 run을 내지 않는다(회수·정산 같은 부수 작업).
                    "jobs": sorted(
                        [item["pipelineName"]] if kind == "schedule" and item.get("pipelineName")
                        else {t["pipelineName"] for t in (item.get("targets") or []) if t.get("pipelineName")}
                    ),
                })
    keys = [_key(r) for r in rows]
    if len(keys) != len(set(keys)) or any(r["status"] not in {"RUNNING", "STOPPED"} for r in rows):
        raise QuiesceError("instigator catalog가 올바르지 않다(중복 또는 알 수 없는 상태)")
    return rows


def _key(row: dict) -> tuple[str, str, str, str]:
    return (row["location"], row["repository"], row["kind"], row["name"])


def receipt_rows(rows: list[dict]) -> list[dict]:
    return [{k: r[k] for k in ("location", "repository", "kind", "name", "status")} for r in rows]


def statuses(rows: list[dict]) -> dict:
    return {_key(r): r["status"] for r in rows}


def expected_paused(snapshot: dict) -> dict:
    return {k: "STOPPED" if k[0] == snapshot["location"] else v for k, v in statuses(snapshot["instigators"]).items()}


def instigator_problems(snapshot: dict, current: list[dict]) -> list[str]:
    want, have = expected_paused(snapshot), statuses(current)
    problems = []
    for key in sorted(set(want) | set(have)):
        if want.get(key) != have.get(key):
            problems.append(f"{'/'.join(key)}: 기대 {want.get(key, '없음')}, 현재 {have.get(key, '없음')}")
    return problems


def forest_runs(dagster: Dagster) -> list[dict]:
    """이 location이거나 출처가 불명확한 active run. Manager와 같이 불명확한 run도 막는다.

    각 행의 `schedule`·`sensor`는 run을 낸 instigator 이름(`dagster/schedule_name`·`dagster/sensor_name` tag)이다.
    """
    runs = dagster.graphql(RUNS_QUERY).get("runsOrError")
    try:
        verdicts = assess_active_runs(runs, location=dagster.location, limit=RUN_LIMIT)
    except IncompleteActiveRuns:
        raise QuiesceError("active run 관측이 불완전하다") from None
    blocking = []
    for row, verdict in zip(runs["results"], verdicts, strict=True):
        if verdict == "other":
            continue
        # 불명확한 실행은 짧은 job이라도 1단계 대기에서 제외하지 않는다.
        named = {t["key"]: t["value"] for t in row["tags"]}
        blocking.append({
            "run_id": row["runId"], "status": row.get("status"),
            "location": dagster.location if verdict == "target" else None,
            "job": row.get("pipelineName"),
            "schedule": named.get("dagster/schedule_name"), "sensor": named.get("dagster/sensor_name"),
        })
    return blocking


def quiet_problems(dagster: Dagster, snapshot: dict) -> list[str]:
    problems = instigator_problems(snapshot, catalog(dagster))
    problems += [f"run {r['run_id']} {r['status']} ({r['location'] or '출처 불명'})" for r in forest_runs(dagster)]
    workers = dagster.workers()
    if workers:
        problems.append(f"code-server worker {len(workers)}개 실행 중")
    return problems


def load_snapshot(path: Path, location: str = LOCATION, code_server: str = DEFAULT_CODE_SERVER) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("location") != location or not isinstance(data.get("instigators"), list) or not isinstance(data.get("forest"), list):
        raise QuiesceError(f"{path}는 이 스크립트의 snapshot이 아니다")
    # worker probe가 다른 location의 code-server를 보면 drain이 거짓 통과한다. snapshot에 적은 컨테이너와 같아야 한다
    # (이 필드가 없는 옛 snapshot은 기본 forest location·컨테이너일 때만 받는다).
    saved = data.get("code_server", DEFAULT_CODE_SERVER if location == LOCATION else None)
    if saved != code_server:
        raise QuiesceError(f"{path}의 code-server({saved})와 --code-server({code_server})가 다르다")
    return data


def write_new(path: Path, data: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


#: 같은 location을 멈추고 되돌리는 다른 배포 도구(Codex `apply-when-ready.sh`·`rollout.py`, `codex-*` systemd unit).
#: 둘이 함께 돌면 서로의 pause를 "원래 상태"로 저장하거나 상대가 멈춘 것을 되살린다 — 시작 자체를 거절한다.
OTHER_TOOL_PATTERN = r"apply-when-ready|rollout\.py"


def other_deploy_tools() -> list[str]:
    """실행 중인 다른 배포 도구. 확인할 수 없으면(도구 없음·실패) 거절 쪽으로 QuiesceError."""
    found: list[str] = []
    commands = (
        ["pgrep", "-af", OTHER_TOOL_PATTERN],
        ["systemctl", "list-units", "--no-legend", "--plain", "--state=active,activating,deactivating,reloading", "codex-*"],
    )
    for argv in commands:
        try:
            done = subprocess.run(argv, capture_output=True, text=True, timeout=15, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise QuiesceError(f"다른 배포 도구를 확인할 수 없다({argv[0]}): {exc}") from None
        if done.returncode not in (0, 1):
            raise QuiesceError(f"다른 배포 도구를 확인할 수 없다({argv[0]} exit {done.returncode})")
        for line in done.stdout.splitlines():
            pid = line.split(maxsplit=1)[0] if line.strip() else ""
            if argv[0] == "pgrep" and pid.isdigit() and int(pid) in {os.getpid(), os.getppid()}:
                continue
            if line.strip():
                found.append(f"{argv[0]}: {line.strip()[:200]}")
    return found


def _refuse_concurrent_tools() -> None:
    found = other_deploy_tools()
    if found:
        raise QuiesceError("다른 배포 도구가 돌고 있다 — 같은 location을 둘이 멈추고 되돌리면 안 된다. 끝난 뒤 다시: "
                           + "; ".join(found))


def cmd_snapshot(dagster: Dagster, args) -> int:
    _refuse_concurrent_tools()
    rows = catalog(dagster)
    forest = [r for r in rows if r["location"] == dagster.location]
    stopped = {r["name"] for r in forest if r["status"] == "STOPPED"}
    expected = set(args.expect_stopped)
    if stopped != expected:
        # 명시 STOPPED는 앞선 배포의 pause가 남은 것일 수 있다(restore가 영영 켜지 않는다). 그래서 원래 멈춰 있는 것을 이름으로
        # 정확히 받는다 — 하나라도 다르면 거절한다(이중 pause 보호). 저장 상태 없이 기본값 STOPPED인 것도 새 release가
        # 기본값을 RUNNING으로 바꾸면 교체 직후 돌기 시작해 Manager 사후 검사가 거절하므로 같이 적는다.
        raise QuiesceError(
            "STOPPED 집합이 --expect-stopped와 다르다 — 뜻밖의 STOPPED: " + (", ".join(sorted(stopped - expected)) or "없음")
            + " / 기대했지만 RUNNING이거나 없음: " + (", ".join(sorted(expected - stopped)) or "없음")
            + " — 앞선 배포의 quiesce-*.json이 있으면 그것으로 restore부터 한다"
        )
    data = {
        "location": dagster.location,
        "code_server": dagster.code_server,
        "taken_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "instigators": receipt_rows(rows),
        "forest": [{k: r[k] for k in ("repository", "kind", "name", "status", "default_status", "explicit")} for r in forest],
    }
    try:
        write_new(args.out, data)
    except FileExistsError:
        raise QuiesceError(f"{args.out}가 이미 있다 — 원래 상태를 덮어쓰지 않는다") from None
    running = sum(r["status"] == "RUNNING" for r in forest)
    print(f"snapshot {args.out}: 전체 {len(rows)}개, Forest {len(forest)}개(RUNNING {running})")
    return 0


def _refuse_drift(dagster: Dagster, snapshot: dict, current: list[dict]) -> None:
    """snapshot 뒤 바뀐 instigator가 있으면 거절한다. 이 location이 snapshot의 RUNNING에서 STOPPED로 간 것은 우리 pause다."""
    want, have = statuses(snapshot["instigators"]), statuses(current)
    drift = [
        "/".join(k) for k in sorted(set(want) | set(have))
        if want.get(k) != have.get(k) and not (k[0] == dagster.location and have.get(k) == "STOPPED" and k in want)
    ]
    if drift:
        raise QuiesceError("snapshot 뒤 바뀐 instigator가 있다(Manager 검사도 거절한다): " + ", ".join(drift))


def _stop(dagster: Dagster, row: dict) -> None:
    if row["kind"] == "schedule":
        result = dagster.graphql(
            "mutation($id:String){stopRunningSchedule(id:$id){__typename ... on PythonError{message}}}", {"id": row["id"]}
        )["stopRunningSchedule"]
        ok = result["__typename"] == "ScheduleStateResult"
    else:
        result = dagster.graphql(
            "mutation($id:String){stopSensor(id:$id){__typename ... on PythonError{message}}}", {"id": row["id"]}
        )["stopSensor"]
        ok = result["__typename"] == "StopSensorMutationResult"
    if not ok:
        raise QuiesceError(f"{row['kind']} {row['name']} 정지 실패: {json.dumps(result, ensure_ascii=False)[:300]}")


def _restop_revived(dagster: Dagster, label: str, stopped: list[dict], keep: set[tuple[str, str]] = frozenset()) -> list[dict]:
    """멈추는 순간 돌고 있던 센서는 끝나면서 앞서 읽은 RUNNING을 다시 적는다. 끝나기를 기다려 그 센서만 한 번 더 멈춘다."""
    if any(row["kind"] == "sensor" for row in stopped):
        time.sleep(RESTOP_WAIT_SECONDS)
    after = catalog(dagster)
    revived = [row for row in after if row["location"] == dagster.location and row["kind"] == "sensor"
               and row["status"] == "RUNNING" and (row["kind"], row["name"]) not in keep]
    if not revived:
        return after
    print(f"{label}: 다시 켜진 센서를 한 번 더 멈춘다: " + ", ".join(sorted(row["name"] for row in revived)), flush=True)
    for row in revived:
        _stop(dagster, row)
    return catalog(dagster)


def cmd_pause(dagster: Dagster, args) -> int:
    _refuse_concurrent_tools()
    snapshot = load_snapshot(args.snapshot, dagster.location, dagster.code_server)
    current = catalog(dagster)
    _refuse_drift(dagster, snapshot, current)
    stopped = [row for row in current if row["location"] == dagster.location and row["status"] == "RUNNING"]
    for row in stopped:
        _stop(dagster, row)
    problems = instigator_problems(snapshot, _restop_revived(dagster, "pause", stopped))
    if problems:
        raise QuiesceError("pause 뒤 상태가 기대와 다르다: " + "; ".join(problems))
    print(f"pause: {dagster.location} instigator {len(stopped)}개를 멈췄다. 이제 drain으로 run·worker 종료를 기다린다.")
    return 0


def _minutes(field: str) -> set[int] | None:
    """cron 분 필드의 분 집합. `*`·`*/n`·`a-b/n`·`a-b`·`a,b`·숫자만 읽는다(그 밖은 None — 짧은 주기로 보지 않는다)."""
    result: set[int] = set()
    for part in field.split(","):
        base, _, step_text = part.partition("/")
        if step_text and not step_text.isdigit():
            return None
        step = int(step_text) if step_text else 1
        if step <= 0:
            return None
        if base == "*":
            start, end = 0, 59
        elif "-" in base:
            low, _, high = base.partition("-")
            if not (low.isdigit() and high.isdigit()):
                return None
            start, end = int(low), int(high)
        elif base.isdigit():
            start = int(base)
            end = 59 if step_text else start
        else:
            return None
        if not 0 <= start <= end <= 59:
            return None
        result.update(range(start, end + 1, step))
    return result or None


def short_cadence(cron: str | None, max_minutes: int) -> bool:
    """매시간·매일 같은 분에 도는 cron이고, 연속 두 tick 사이(시간 경계를 넘는 것 포함)가 `max_minutes` 이하인가."""
    if not cron:
        return False
    fields = cron.split()
    if len(fields) != 5 or any(f != "*" for f in fields[1:]):
        return False
    minutes = _minutes(fields[0])
    if not minutes:
        return False
    ordered = sorted(minutes)
    gaps = [b - a for a, b in itertools.pairwise(ordered)] + [ordered[0] + 60 - ordered[-1]]
    return max(gaps) <= max_minutes


def kept_instigators(dagster: Dagster, current: list[dict], keep: list[str],
                     max_minutes: int) -> tuple[set[tuple[str, str]], list[str]]:
    """1단계에서 계속 돌릴 이 location의 (kind, name)과 경고.

    - 짧은 주기 schedule(연속 tick 간격 `max_minutes` 이하)과 `--keep` schedule.
    - 그 schedule들의 job만 겨누는 sensor — 짧은 주기 수집을 지키는 회수·infra 재시도 sensor다. 겨누는 job이 없는 sensor(`forest_worker_recovery`처럼 run을 내지 않는
      회수·정산)도 남긴다. 긴 job을 하나라도 겨누는 sensor는 멈춘다 — 1단계 동안 긴 run을 다시 띄우면 대기가 끝나지 않는다.
    - `--keep` sensor.
    """
    mine = [r for r in current if r["location"] == dagster.location]
    by_name: dict[str, list[dict]] = {}
    for row in mine:
        by_name.setdefault(row["name"], []).append(row)
    unknown = sorted(set(keep) - set(by_name))
    if unknown:
        raise QuiesceError(f"--keep 이름이 {dagster.location}에 없다: " + ", ".join(unknown))
    ambiguous = sorted(name for name in keep if len(by_name[name]) > 1)
    if ambiguous:
        raise QuiesceError("--keep 이름이 schedule·sensor 둘 다에 있다(어느 쪽인지 모호하다): " + ", ".join(ambiguous))
    warnings = [f"--keep {name}: 이미 STOPPED라 남길 것이 없다" for name in keep if by_name[name][0]["status"] != "RUNNING"]
    schedules = {
        ("schedule", r["name"]) for r in mine
        if r["kind"] == "schedule" and (r["name"] in keep or short_cadence(r.get("cron"), max_minutes))
    }
    short_jobs = {job for r in mine if ("schedule", r["name"]) in schedules for job in r.get("jobs", [])}
    sensors = {
        ("sensor", r["name"]) for r in mine
        if r["kind"] == "sensor" and (r["name"] in keep or set(r.get("jobs", [])) <= short_jobs)
    }
    return schedules | sensors, warnings


def cmd_pause_long(dagster: Dagster, args) -> int:
    """1단계: 짧은 주기 schedule(과 `--keep`)은 그대로 두고 나머지 RUNNING instigator만 멈춘다."""
    _refuse_concurrent_tools()
    snapshot = load_snapshot(args.snapshot, dagster.location, dagster.code_server)
    current = catalog(dagster)
    _refuse_drift(dagster, snapshot, current)
    keep, warnings = kept_instigators(dagster, current, args.keep, args.short_max_minutes)
    for line in warnings:
        print("주의: " + line, file=sys.stderr)
    stopped, kept = [], []
    for row in current:
        if row["location"] != dagster.location or row["status"] != "RUNNING":
            continue
        if (row["kind"], row["name"]) in keep:
            kept.append(f"{row['kind']} {row['name']}")
            continue
        _stop(dagster, row)
        stopped.append(row)
    after = _restop_revived(dagster, "pause-long", stopped, keep)
    _refuse_drift(dagster, snapshot, after)
    # 켜진 채인 것은 위의 비교에서 처음과 같아 보인다. 멈춘 것이 정말 멈춰 있는지 따로 본다.
    current_status = statuses(after)
    if left := sorted(row["name"] for row in stopped if current_status[_key(row)] != "STOPPED"):
        raise QuiesceError("pause-long 뒤에도 켜져 있다: " + ", ".join(left))
    print(f"pause-long: {len(stopped)}개를 멈췄다. 계속 도는 짧은 주기 {len(kept)}개: " + (", ".join(kept) or "없음"))
    print("다음: drain-long으로 긴 run이 끝나기를 기다린 뒤 pause → drain(짧은 상한).")
    return 0


def long_runs(dagster: Dagster) -> list[dict]:
    """1단계가 기다리는 run: 이 location(또는 출처 불명)의 active run 중 짧은 job이 아닌 것.

    짧은 job = 지금 RUNNING인 이 location schedule의 job(1단계 뒤에는 짧은 주기·`--keep` schedule만 RUNNING이다). run을 낸
    instigator가 아니라 job으로 가른다 — 남겨 둔 sensor가 긴 job을 겨누면 그 run은 긴 쪽이다.
    """
    short_jobs = {job for r in catalog(dagster)
                  if r["location"] == dagster.location and r["kind"] == "schedule" and r["status"] == "RUNNING"
                  for job in r.get("jobs", [])}
    return [r for r in forest_runs(dagster) if not (r["location"] == dagster.location and r.get("job") in short_jobs)]


def cmd_drain_long(dagster: Dagster, args) -> int:
    """1단계 대기: 긴 run이 끝나기를 기다린다. 짧은 주기 schedule은 이 동안 계속 tick한다(멈춘 것이 없다)."""
    snapshot = load_snapshot(args.snapshot, dagster.location, dagster.code_server)
    deadline = time.monotonic() + args.timeout
    while True:
        try:
            _refuse_drift(dagster, snapshot, catalog(dagster))
            problems = [f"run {r['run_id']} {r['status']} ({r['location'] or '출처 불명'})" for r in long_runs(dagster)]
        except TransientError as exc:
            problems = [f"일시 실패, 다시 본다: {exc}"]
        except QuiesceError as exc:
            # 1단계 pause(긴 instigator 정지)가 그대로 남아 있다 — 다음 단계로 가지 말고 되돌린다.
            raise QuiesceError(f"{exc}\nRESTORE REQUIRED: 1단계 pause가 남아 있다. 원인을 본 뒤 "
                               f"`restore --snapshot {args.snapshot}`로 되돌린다.") from None
        if not problems:
            print("drain-long: 긴 run 0 — 이제 pause(나머지 짧은 주기까지 정지) → drain --timeout 600.")
            return 0
        if time.monotonic() >= deadline:
            print(f"drain-long: {args.timeout}초 안에 긴 run이 끝나지 않았다. 짧은 주기 schedule은 계속 돌고 있다 — "
                  "다시 drain-long 하거나 restore로 접는다.", file=sys.stderr)
            for line in problems:
                print("  " + line, file=sys.stderr)
            return 3
        print(f"drain-long: 긴 run 대기 {len(problems)}건 — " + "; ".join(problems[:3]), flush=True)
        time.sleep(args.interval)


def cmd_check(dagster: Dagster, args) -> int:
    problems = quiet_problems(dagster, load_snapshot(args.snapshot, dagster.location, dagster.code_server))
    for line in problems:
        print(line)
    print("check: 통과" if not problems else f"check: 미통과 {len(problems)}건")
    return 0 if not problems else 1


def cmd_drain(dagster: Dagster, args) -> int:
    snapshot = load_snapshot(args.snapshot, dagster.location, dagster.code_server)
    deadline = time.monotonic() + args.timeout
    while True:
        try:
            problems = quiet_problems(dagster, snapshot)
        except TransientError as exc:
            problems = [f"일시 실패, 다시 본다: {exc}"]
        if not problems:
            print("drain: Forest active run·worker 0, instigator는 기대대로 멈춰 있다 — 배포해도 된다.")
            return 0
        if time.monotonic() >= deadline:
            print(f"drain: {args.timeout}초 안에 비지 않았다. pause는 유지한다(restore로 되돌리거나 원인을 본다).", file=sys.stderr)
            for line in problems:
                print("  " + line, file=sys.stderr)
            return 3
        print(f"drain: 대기 {len(problems)}건 — " + "; ".join(problems[:3]), flush=True)
        time.sleep(args.interval)


def cmd_restore(dagster: Dagster, args) -> int:
    snapshot = load_snapshot(args.snapshot, dagster.location, dagster.code_server)
    current = {(r["kind"], r["name"]): r for r in catalog(dagster) if r["location"] == dagster.location}
    changed, missing, notes, failures = 0, [], [], []
    for saved in snapshot["forest"]:
        row = current.get((saved["kind"], saved["name"]))
        if row is None:
            missing.append(f"{saved['kind']} {saved['name']}")
            continue
        selector_kind = "scheduleSelector" if saved["kind"] == "schedule" else "sensorSelector"
        selector = {"repositoryLocationName": dagster.location, "repositoryName": row["repository"],
                    ("scheduleName" if saved["kind"] == "schedule" else "sensorName"): saved["name"]}
        if not saved["explicit"]:
            # 원래 코드 기본값을 따랐다 — 저장 상태를 지워 기본값 추종으로 돌린다(새 release 기본값 포함).
            if not row["explicit"]:
                continue
            field = "resetSchedule" if saved["kind"] == "schedule" else "resetSensor"
            if row["default_status"] != saved["status"]:
                notes.append(f"{saved['kind']} {saved['name']}: 코드 기본값이 {saved['status']}→{row['default_status']}로 바뀌어 그 값을 따른다")
        elif saved["status"] == "RUNNING":
            if row["status"] == "RUNNING" and row["explicit"]:
                continue
            field = "startSchedule" if saved["kind"] == "schedule" else "startSensor"
        else:
            if row["status"] == "STOPPED" and row["explicit"]:
                continue
            failures.append(f"{saved['kind']} {saved['name']}: 원래 명시 STOPPED인데 현재 다르다 — 손으로 확인한다")
            continue
        input_type = "ScheduleSelector" if saved["kind"] == "schedule" else "SensorSelector"
        result = dagster.graphql(
            f"mutation($s:{input_type}!){{{field}({selector_kind}:$s){{__typename ... on PythonError{{message}}}}}}",
            {"s": selector},
        )[field]
        if result["__typename"] not in {"ScheduleStateResult", "Sensor"}:
            failures.append(f"{field} {saved['name']} 실패: {json.dumps(result, ensure_ascii=False)[:300]}")
            continue
        changed += 1
    after = {(r["kind"], r["name"]): r for r in catalog(dagster) if r["location"] == dagster.location}
    wrong = []
    for saved in snapshot["forest"]:
        row = after.get((saved["kind"], saved["name"]))
        if row is None:
            continue
        want = row["default_status"] if not saved["explicit"] else saved["status"]
        if row["status"] != want or row["explicit"] != saved["explicit"]:
            wrong.append(f"{saved['kind']} {saved['name']}: 기대 {want}, 현재 {row['status']}")
    for line in notes:
        print("참고: " + line)
    if missing:
        print("새 release에 없는 instigator(건너뜀): " + ", ".join(missing))
    added = sorted(set(after) - {(s["kind"], s["name"]) for s in snapshot["forest"]})
    if added:
        print("snapshot에 없던 새 instigator(코드 기본값 그대로): " + ", ".join(f"{k} {n}" for k, n in added))
    problems = failures + [f"restore 뒤 다름: {w}" for w in wrong]
    if missing or added:
        problems.append("instigator 집합이 snapshot과 다르다 — Manager 사후 검사도 거절하는 경우다. 남은 것은 되돌렸고 차이는 손으로 정산한다")
    if problems:
        raise QuiesceError("; ".join(problems))
    print(f"restore: {changed}개를 되돌렸다. Forest instigator가 snapshot과 같다.")
    return 0


def cmd_status(dagster: Dagster, args) -> int:
    rows = [r for r in catalog(dagster) if r["location"] == dagster.location]
    for r in sorted(rows, key=lambda r: (r["kind"], r["name"])):
        print(f"{r['kind']:8} {r['status']:7} {'명시' if r['explicit'] else '기본값':3} {r['name']}")
    runs = forest_runs(dagster)
    print(f"Forest active run {len(runs)}개, worker {len(dagster.workers())}개")
    return 0


def parse(argv: list[str]):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--graphql-url", default=DEFAULT_GRAPHQL_URL)
    # 기본 location이 아니면 반드시 준다 — 기본값(forest 컨테이너)으로 worker를 보면 다른 location의 drain이 거짓 통과한다.
    parser.add_argument("--code-server", default=None)
    # 같은 공용 plane의 다른 location(예: weather `kortravelweather_dagster.definitions`)에도 같은 절차를 쓴다.
    parser.add_argument("--location", default=LOCATION)
    sub = parser.add_subparsers(dest="command", required=True)
    snap = sub.add_parser("snapshot")
    snap.add_argument("--out", type=Path, required=True)
    snap.add_argument("--expect-stopped", action="append", default=[], metavar="NAME",
                      help="원래 STOPPED인 이 location의 schedule·sensor 이름(정확히 이 집합이어야 한다, 여러 번)")
    for name in ("pause", "check", "restore"):
        sub.add_parser(name).add_argument("--snapshot", type=Path, required=True)
    drain = sub.add_parser("drain")
    drain.add_argument("--snapshot", type=Path, required=True)
    drain.add_argument("--timeout", type=int, default=1800)
    drain.add_argument("--interval", type=int, default=15)
    pause_long = sub.add_parser("pause-long")
    pause_long.add_argument("--snapshot", type=Path, required=True)
    pause_long.add_argument("--keep", action="append", default=[], metavar="NAME",
                            help="1단계에도 계속 돌릴 schedule·sensor 이름(여러 번)")
    pause_long.add_argument("--short-max-minutes", type=int, default=15,
                            help="연속 tick 간격이 이 분 이하인 schedule은 1단계에서 멈추지 않는다")
    drain_long = sub.add_parser("drain-long")
    drain_long.add_argument("--snapshot", type=Path, required=True)
    # 긴 대기는 이제 짧은 주기 수집을 막지 않는다 — 2시간 run 하나를 넉넉히 덮는다.
    drain_long.add_argument("--timeout", type=int, default=3 * 3600)
    drain_long.add_argument("--interval", type=int, default=30)
    sub.add_parser("status")
    args = parser.parse_args(argv)
    if args.code_server is None:
        if args.location != LOCATION:
            parser.error("--location이 기본값이 아니면 --code-server도 줘야 한다(그 location의 code-server 컨테이너)")
        args.code_server = DEFAULT_CODE_SERVER
    return args


COMMANDS = {"snapshot": cmd_snapshot, "pause": cmd_pause, "check": cmd_check,
            "drain": cmd_drain, "restore": cmd_restore, "status": cmd_status,
            "pause-long": cmd_pause_long, "drain-long": cmd_drain_long}


def main(argv: list[str] | None = None) -> int:
    args = parse(sys.argv[1:] if argv is None else argv)
    try:
        return COMMANDS[args.command](Dagster(args.graphql_url, args.code_server, args.location), args)
    except QuiesceError as exc:
        print(f"{args.command}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
