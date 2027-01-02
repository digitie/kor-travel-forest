"""배포 직후 best-effort warm.

- backend 안 loopback export 확인 모듈: 토큰은 env에서만 읽고 출력은 경로·상태·지연뿐, 토큰이 있는데 404면 3.
- 호스트 wrapper: 어떤 결과에도 exit 0, 경고만 남긴다. legacy 배포 스크립트는 current 발행 뒤에 부른다.
"""
from __future__ import annotations

import json
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar

import pytest
from kortravelcommon.service_tokens import MIN_SERVICE_TOKEN_LENGTH

from app import service_exports
from app.deploy import export_smoke
from app.services.source_features import DATASETS

TOKEN = "t" * 40
_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_SCRIPTS = next(
    (candidate for candidate in (_BACKEND_ROOT / "scripts", _BACKEND_ROOT.parent / "scripts")
     if (candidate / "post-deploy-warm.sh").is_file()),
    _BACKEND_ROOT.parent / "scripts",
)


def test_smoke_constants_match_the_export_router():
    # smoke 모듈은 표준 라이브러리만 쓰므로 값을 복제한다. 원본과 어긋나면 운영 smoke가 404를 설정 오류로 오판한다.
    assert export_smoke.TOKEN_HEADER == service_exports.SERVICE_TOKEN_HEADER
    assert export_smoke.MIN_TOKEN_LENGTH == MIN_SERVICE_TOKEN_LENGTH


def test_smoke_routes_are_pinned():
    # 아래 시험들의 줄 수는 이 tuple에서 계산하므로, 경로가 실수로 빠지는 것은 여기서만 잡힌다.
    assert export_smoke.ROUTES == tuple(f"/source-features/{key}?limit=1" for key in DATASETS)


def test_smoke_routes_exist_in_the_application(test_settings):
    from app.main import create_app
    registered = set(create_app(test_settings).openapi()["paths"])
    for path in export_smoke.ROUTES:
        assert path.startswith("/source-features/")
    assert export_smoke.PREFIX + "/source-features/{dataset}" in registered


class _Handler(BaseHTTPRequestHandler):
    statuses: ClassVar[dict[str, int]] = {}
    bodies: ClassVar[dict[str, bytes]] = {}
    seen: ClassVar[list[tuple[str, str | None]]] = []

    def do_GET(self):
        type(self).seen.append((self.path, self.headers.get(export_smoke.TOKEN_HEADER)))
        path = self.path.split("?", 1)[0]
        status = type(self).statuses.get(path, 200)
        body = type(self).bodies.get(path, b'{"items":[]}')
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        return None


@pytest.fixture
def server():
    _Handler.statuses, _Handler.bodies, _Handler.seen = {}, {}, []
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


def _smoke(server, monkeypatch, capsys, *, token=TOKEN):
    # 경로 둘로 집계 규칙을 본다.
    monkeypatch.setattr(export_smoke, "ROUTES", ("/source-features/other?limit=1", "/source-features/sample?limit=1"))
    if token is None:
        monkeypatch.delenv(export_smoke.TOKEN_ENV, raising=False)
    else:
        monkeypatch.setenv(export_smoke.TOKEN_ENV, token)
    code = export_smoke.main(["--port", str(server.server_address[1]), "--timeout-seconds", "5"])
    return code, capsys.readouterr()


def test_smoke_calls_map_routes_with_the_env_token_and_prints_no_secret(server, monkeypatch, capsys):
    code, out = _smoke(server, monkeypatch, capsys)
    assert code == 0
    assert [path for path, _ in _Handler.seen] == [
        export_smoke.PREFIX + path for path in export_smoke.ROUTES
    ]
    assert all(token == TOKEN for _, token in _Handler.seen)
    lines = out.out.strip().splitlines()
    assert len(lines) == len(export_smoke.ROUTES) + 1  # 경로마다 한 줄 + 요약
    assert lines[0].startswith("GET /v1/service/exports/source-features/other 200 ") and lines[0].endswith("ms")
    assert lines[-1] == f"export smoke summary: ok={len(export_smoke.ROUTES)} not_found=0 unreachable=0 unavailable=0 not_collected=0"
    assert TOKEN not in out.out + out.err


def test_smoke_reports_config_mismatch_before_other_failures(server, monkeypatch, capsys):
    _Handler.statuses = {"/v1/service/exports/source-features/sample": 503, "/v1/service/exports/source-features/other": 404}
    assert _smoke(server, monkeypatch, capsys)[0] == export_smoke.EXIT_CONFIG


def test_smoke_separates_unavailable_sources_by_problem_code(server, monkeypatch, capsys):
    """T1 원천이 최신이 아니라 503인 것은 배포 문제가 아니다 — problem code를 붙여 따로 센다."""
    _Handler.statuses = {"/v1/service/exports/source-features/sample": 503, "/v1/service/exports/source-features/other": 503}
    _Handler.bodies = {
        "/v1/service/exports/source-features/sample": b'{"type":"about:blank","status":503,"code":"EXPORT_NO_HISTORY",'
                                                        b'"detail":"private-canary"}',
        "/v1/service/exports/source-features/other": b"<html>not json private-canary</html>",
    }
    code, out = _smoke(server, monkeypatch, capsys)
    assert code == export_smoke.EXIT_UNAVAILABLE == 5
    lines = out.out.strip().splitlines()
    assert any(line.startswith("GET /v1/service/exports/source-features/sample 503 EXPORT_NO_HISTORY ") for line in lines)
    assert any(line.startswith("GET /v1/service/exports/source-features/other 503 ") and "EXPORT" not in line for line in lines)
    # 원래 있던 자료를 한 번도 받지 않은 것은 빈 DB에 잘못 붙은 것일 수 있다.
    assert lines[-1].endswith(" unavailable=2 not_collected=0")
    assert "private-canary" not in out.out  # problem detail·본문은 출력하지 않는다


def test_smoke_counts_never_collected_sources_apart(server, monkeypatch, capsys):
    """새 자료를 켜기 전에는 이 상태가 정상이다. 오래된 자료의 경고를 가리지 않게 종료 코드를 바꾸지 않는다."""
    monkeypatch.setattr(export_smoke, "ADDED_ROUTES", ("/source-features/sample?limit=1",))
    _Handler.statuses = {"/v1/service/exports/source-features/sample": 503}
    _Handler.bodies = {"/v1/service/exports/source-features/sample": b'{"status":503,"code":"EXPORT_NO_HISTORY"}'}
    code, out = _smoke(server, monkeypatch, capsys)
    assert code == 0 and out.out.strip().endswith("ok=1 not_found=0 unreachable=0 unavailable=0 not_collected=1")
    _Handler.bodies = {"/v1/service/exports/source-features/sample": b'{"status":503,"code":"EXPORT_NOT_CURRENT"}'}
    code, out = _smoke(server, monkeypatch, capsys)
    assert code == export_smoke.EXIT_UNAVAILABLE and out.out.strip().endswith("unavailable=1 not_collected=0")


def test_smoke_knows_which_sources_are_new():
    from app.services.source_features import ADDED_DATASETS

    assert export_smoke.ADDED_ROUTES == tuple(f"/source-features/{dataset.key}?limit=1" for dataset in ADDED_DATASETS)


def test_smoke_skips_without_token(server, monkeypatch, capsys):
    code, out = _smoke(server, monkeypatch, capsys, token=None)
    # 건너뜀은 통과가 아니다(자기 종료 코드, wrapper가 경고한다).
    assert code == export_smoke.EXIT_SKIPPED == 4 and _Handler.seen == [] and "skipped" in out.out
    short = "s" * (export_smoke.MIN_TOKEN_LENGTH - 1)
    code, out = _smoke(server, monkeypatch, capsys, token=short)
    # 설정은 됐지만 짧아서 export가 닫혀 있다 — "설정 안 됨"과 구분해 설정 불일치로 본다.
    assert code == export_smoke.EXIT_CONFIG and _Handler.seen == [] and "shorter than 32" in out.out
    assert short not in out.out


def test_smoke_connection_failure_is_a_warning(monkeypatch, capsys):
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setenv(export_smoke.TOKEN_ENV, TOKEN)
    assert export_smoke.main(["--port", str(port), "--timeout-seconds", "2"]) == export_smoke.EXIT_UNREACHABLE
    # Linux는 즉시 거절, Windows는 SYN 재시도로 시간 초과가 된다. 어느 쪽이든 도달 불가(1)다(T1 원천 문제와 다르다).
    out = capsys.readouterr().out
    assert "ConnectionRefusedError" in out or " timeout " in out
    assert f"unreachable={len(export_smoke.ROUTES)}" in out


_FAKE_DOCKER = r'''
import json, os, sys
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\n")
if sys.argv[1] == "inspect":
    print("false" if os.environ.get("FAKE_STOPPED") == sys.argv[-1] else "true")
    sys.exit(0)
if sys.argv[1] == "exec" and "app.deploy.export_smoke" in sys.argv:
    print("GET /v1/service/exports/source-features/other 200 3ms")
    sys.exit(int(os.environ.get("FAKE_SMOKE_EXIT", "0")))
sys.exit(9)
'''


def _wrapper(tmp_path: Path, **env: str):
    if sys.platform == "win32":
        pytest.skip("POSIX bash wrapper 실행 검증(운영 Odroid·CI Linux)")
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    fake = bin_dir / "docker"
    fake.write_text(f"#!{sys.executable}\n{_FAKE_DOCKER}", encoding="utf-8")
    fake.chmod(0o755)
    log = tmp_path / "docker.jsonl"
    log.write_text("", encoding="utf-8")
    result = subprocess.run(
        ["bash", str(_SCRIPTS / "post-deploy-warm.sh"), "--project", "kor-travel-forest", "--api-port", "12402"],
        capture_output=True, text=True, timeout=60, check=False,
        env={"PATH": f"{bin_dir}:/usr/bin:/bin", "FAKE_LOG": str(log), TOKEN_ENV_NAME: TOKEN, **env},
    )
    return result, [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]


TOKEN_ENV_NAME = "FOREST_SERVICE_EXPORT_TOKEN"


def test_wrapper_runs_the_smoke_in_the_backend(tmp_path: Path):
    result, calls = _wrapper(tmp_path)
    assert result.returncode == 0, result.stderr
    execs = [call for call in calls if call[0] == "exec"]
    assert len(execs) == 1
    assert execs[0][:2] == ["exec", "kor-travel-forest-backend-1"]
    assert execs[0][2:7] == ["python", "-I", "-B", "-m", "app.deploy.export_smoke"]
    # 토큰은 argv로 넘기지 않는다(컨테이너 env에서 읽는다).
    assert all(TOKEN not in " ".join(call) for call in calls)
    assert "WARN" not in result.stderr


@pytest.mark.parametrize(("env", "warning"), [
    ({"FAKE_SMOKE_EXIT": "3"}, "configuration mismatch"),
    ({"FAKE_SMOKE_EXIT": "1"}, "a route timed out or was unreachable"),
    ({"FAKE_SMOKE_EXIT": "4"}, "export smoke skipped"),
    ({"FAKE_SMOKE_EXIT": "5"}, "some exports are not available"),
    ({"FAKE_SMOKE_EXIT": "5"}, "check that it is connected to the right database"),
    ({"FAKE_STOPPED": "kor-travel-forest-backend-1"}, "export smoke skipped"),
])
def test_wrapper_never_fails_the_deploy(tmp_path: Path, env: dict[str, str], warning: str):
    result, _calls = _wrapper(tmp_path, **env)
    assert result.returncode == 0
    assert warning in result.stderr


def test_deploy_scripts_do_not_warm_inside_the_deploy_lock():
    """legacy 배포 스크립트는 lock·일정 STOPPED 안에서 warm하지 않는다(자동 warm은 lock을 푼 뒤 Manager v2가 부른다)."""
    for name in ("deploy-prod-remote.sh", "deploy-prod.sh"):
        path = _SCRIPTS / name
        if path.is_file():
            assert "post-deploy-warm" not in path.read_text(encoding="utf-8"), name


@pytest.mark.parametrize("args", [
    ["--project"], ["--api-port", "12402", "--request-timeout"],  # 값이 없는 flag(예전에는 무한 반복)
    ["--request-timeout", "0"], ["--request-timeout", "121"],
    ["--api-port", "0"], ["--api-port", "65536"], ["--project", "Bad Name"],
    ["--unknown", "x"],
])
def test_wrapper_rejects_bad_arguments_quickly(tmp_path: Path, args):
    if sys.platform == "win32":
        pytest.skip("POSIX bash wrapper 실행 검증(운영 Odroid·CI Linux)")
    result = subprocess.run(["bash", str(_SCRIPTS / "post-deploy-warm.sh"), *args], capture_output=True, text=True,
                            timeout=10, check=False, env={"PATH": "/usr/bin:/bin"})
    assert result.returncode == 2 and "Usage" in result.stderr
