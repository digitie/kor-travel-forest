#!/usr/bin/env python3
"""API gateway(12401)와 공개 지도 nginx(API 12407, 웹 12408)의 실제 동작 probe.

compose의 `nginx:1.30-alpine@sha256:…`(아래 NGINX_IMAGE와 같은 값)에 template과 `19-export-allowlist.sh`를 같은 위치로
mount하고 운영과 같은 메모리 한도로 띄운다. 공식 entrypoint(20-envsubst-on-templates.sh)가 렌더링한 결과가 template에서
port 변수만 바꾼 문자열과 같은지 확인한다(nginx 변수가 env로 치환되지 않았는지). 그 뒤 `nginx -t`를 실행하고, loopback
127.0.0.1:12402에 띄운 stub upstream으로 동작을 확인한다.

stub과 gateway는 운영처럼 host network를 쓴다(Linux Docker 엔진 필요: CI runner·WSL). 네트워크는 이미지 pull만 쓴다.
실행: `python3 scripts/gateway-probe.py` (12401·12402·12407·12408이 비어 있어야 한다).
환경 문제(port 사용 중·pull·기동 실패)는 `SETUP FAIL`, 동작 불일치는 `FAIL`로 표시하고 둘 다 exit 1이다.
확인 항목은 docs/runbooks/request-timing-logs.md "CI 검증"과 같다.
"""
from __future__ import annotations

import argparse
import base64
import difflib
import http.client
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

ROOT = Path(__file__).resolve().parents[1]
ADMIN_TEMPLATE = ROOT / "deploy/forest-admin/api-gateway.conf.template"
ADMIN_ALLOWLIST = ROOT / "deploy/forest-admin/19-export-allowlist.sh"
ADMIN_COMPOSE = ROOT / "docker-compose.forest-admin.yml"
PUBLIC_TEMPLATE = ROOT / "deploy/forest-public/nginx.conf.template"
PUBLIC_DOCKERFILE = ROOT / "deploy/forest-public/Dockerfile"
PUBLIC_WEB_PORT, PUBLIC_API_PORT = 12408, 12407
PUBLIC_ORIGIN = "https://map.example.test"
UPSTREAM_PORT = 12402
TEMP_FILE_WARNING = "buffered to a temporary file"
# compose가 쓰는 것과 같은 tag@digest다(common 권장안 nginx 안정 줄,
# multi-arch index digest). compose만 바꾸면 아래 첫 check가 실패한다.
NGINX_TAG = "nginx:1.30-alpine"
NGINX_IMAGE = NGINX_TAG + "@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce"
# 운영 export 동시 상한(template과 같은 값이어야 한다).
EXPORT_CONN_LIMIT = 6
EXPORT = "/v1/service/exports/source-features/krforest_recreation_forests"
# 운영 compose의 mem_limit·memswap_limit과 같다(swap 1MiB — `==`은 일부 cgroup driver에서 무제한으로 풀린다).
MEMORY, MEMORY_SWAP = "64m", "65m"
SLOW_SECONDS = 3.0
# gzip으로 거의 줄지 않는 채움 문자(멈춘 클라이언트 시험이 실제로 쓰기를 막히게 한다).
FILLER = base64.b64encode(os.urandom(6_100_000))

FAILURES: list[str] = []


class SetupFailure(Exception):
    """probe 대상이 아니라 실행 환경(port·pull·build·기동)이 실패했다."""


def check(name: str, condition: bool, detail: object = "") -> None:
    print(("PASS " if condition else "FAIL ") + name + ("" if condition else f" :: {detail}"), flush=True)
    if not condition:
        FAILURES.append(name)


# ---------------------------------------------------------------- stub upstream (backend 12402 대역)

class Recorder:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.requests: list[dict] = []

    def add(self, item: dict) -> None:
        with self.lock:
            self.requests.append(item)

    def count(self) -> int:
        with self.lock:
            return len(self.requests)

    def last(self) -> dict:
        with self.lock:
            return self.requests[-1]


RECORDER = Recorder()


class StubServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 128

    def handle_error(self, request, client_address) -> None:
        # gateway가 멈춘 클라이언트를 끊으면 stub 쓰기가 broken pipe로 끝난다. 정상이다.
        pass


FOREST_COOKIE = "__Host-kt-forest=" + "a" * 43


class IdentityStub(BaseHTTPRequestHandler):
    """외부 인증 호출 없이 수신한 쿠키·헤더·메서드를 검사한다."""

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:
        cookie = self.headers.get("Cookie", "")
        if self.headers.get("X-Kor-Travel-Forest-Map-Token") or self.headers.get("X-KTF-API-Key"):
            status = 400
        elif self.headers.get("Authorization") or self.headers.get("X-Other") or self.headers.get("Referer"):
            status = 400
        elif self.path == "/auth/oauth/google/callback?code=SECRET&state=fixture" and not cookie:
            self.send_response(303)
            self.send_header("Location", PUBLIC_ORIGIN + "/#map_code=fixture")
            self.send_header("Set-Cookie", "blocked=1")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        elif self.path == "/map-auth/forest/check":
            status = {FOREST_COOKIE: 204, "__Host-kt-forest=down": 503, "__Host-kt-forest=wrong": 200}.get(cookie, 401)
        elif self.path == "/map-auth/forest/session" and cookie == FOREST_COOKIE:
            status = 200
        else:
            status = 401
        self.send_response(status)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_POST(self) -> None:
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if (self.headers.get("Origin") != PUBLIC_ORIGIN or self.headers.get("Authorization")
                or self.headers.get("X-Other") or self.headers.get("Referer")
                or self.headers.get("Cookie") not in (None, FOREST_COOKIE)
                or self.headers.get("Content-Type") != "application/json" or body != b"{}"):
            self.send_response(400)
        else:
            self.send_response(204 if self.path.endswith("/logout") else 200)
            if self.path.endswith("/exchange"):
                self.send_header("Set-Cookie", FOREST_COOKIE + "; Secure; HttpOnly; SameSite=Lax; Path=/")
            elif self.path.endswith("/logout"):
                self.send_header("Set-Cookie", "__Host-kt-forest=; Max-Age=0; Secure; HttpOnly; SameSite=Lax; Path=/")
        self.send_header("Content-Length", "0")
        self.end_headers()


def public_gateway(page: Path) -> Gateway:
    template = page.parent / "public-probe.conf.template"
    contents = PUBLIC_TEMPLATE.read_text(encoding="utf-8")
    template.write_text(contents.replace("listen 0.0.0.0:", "listen 127.0.0.1:"), encoding="utf-8")
    template.chmod(0o644)
    return Gateway("public", NGINX_IMAGE, PUBLIC_API_PORT, "FOREST_MAP_API_PORT", template, [
        "-e", f"FOREST_MAP_WEB_PORT={PUBLIC_WEB_PORT}", "-e", f"FOREST_MAP_WEB_ORIGIN={PUBLIC_ORIGIN}",
        "-e", "FOREST_MAP_TRUSTED_PROXY=127.0.0.1",
        "--memory", MEMORY, "--memory-swap", MEMORY_SWAP, "--read-only",
        "--user", "101:101", "--cap-drop", "ALL", "--security-opt", "no-new-privileges:true",
        *(arg for path in ("/etc/nginx/conf.d", "/var/cache/nginx", "/run") for arg in ("--tmpfs", f"{path}:uid=101,gid=101")),
        "-v", f"{template}:/etc/nginx/templates/default.conf.template:ro", "-v", f"{page}:/usr/share/nginx/html:ro"])


ADMIN_HEADERS = ("X-Forest-Admin-Token", "X-Forest-Admin-Actor", "X-Forest-Admin-Actor-Name", "X-Forest-Admin-Roles",
                 "X-Kor-Travel-Forest-Admin-Proxy-Secret", "X-Kor-Travel-Forest-Actor", "X-Kor-Travel-Forest-Actor-Name",
                 "X-Kor-Travel-Forest-Roles")


# 로컬 대역만 받는 고정 시험 문자열. 확인 결과만 기록한다.
MAP_CREDENTIAL = "test-unit-only-" * 3


class Stub(IdentityStub):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args) -> None:
        pass

    def do_GET(self) -> None:  # noqa: N802
        if self.path.startswith(("/map-auth/", "/auth/")):
            return super().do_GET()
        parts = urlsplit(self.path)
        params = dict(parse_qsl(parts.query, keep_blank_values=True))  # 같은 이름은 마지막 값(Starlette와 같다)
        seen = {
            "path": parts.path,
            "query": parts.query,
            "xff": self.headers.get_all("X-Forwarded-For") or [],
            "secrets": [name for name in ("Cookie", "Authorization") if self.headers.get(name)],
            "method": self.command,
            "client_key": self.headers.get("X-KTF-API-Key") == "client-fixture",
            "verified_map": self.headers.get("X-Kor-Travel-Forest-Map-Token") == MAP_CREDENTIAL,
        }
        if parts.path == "/v1/ops/live":
            seen.update({
                "upgrade": self.headers.get("Upgrade"),
                "connection": self.headers.get("Connection"),
                "origin": self.headers.get("Origin"),
                "subprotocol": self.headers.get("Sec-WebSocket-Protocol"),
                "admin_header_present": any(name in self.headers for name in ADMIN_HEADERS),
            })
            RECORDER.add(seen)
            self.send_response(101)
            self.send_header("Connection", "Upgrade")
            self.send_header("Upgrade", "websocket")
            self.send_header("Sec-WebSocket-Protocol", "kt-ops-live.v1")
            self.send_header("Server-Timing", "internal;dur=1")
            self.end_headers()
            self.close_connection = True
            return
        RECORDER.add(seen)
        if parts.path.endswith("/slow") or "slow" in params:
            time.sleep(SLOW_SECONDS)
        status = 200
        headers = {"Content-Type": "application/json", "Server-Timing": "app;dur=1.0, sql;dur=0.5"}
        if parts.path.endswith("/backend-busy") or params.get("status") == "503":
            status, headers["Retry-After"] = 503, "60"
        body = json.dumps({"stub": True, **seen}).encode()
        big = int(params["big"]) if params.get("big", "").isdigit() else 0
        if big:
            body = body[:-1] + b',"pad":"' + FILLER[:max(0, big - len(body) - 16)] + b'"}'
        self.send_response(status)
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def start_stub() -> StubServer:
    server = StubServer(("127.0.0.1", UPSTREAM_PORT), Stub)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


# ---------------------------------------------------------------- docker helpers

def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def port_free(port: int) -> bool:
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def compose_image() -> str:
    text = ADMIN_COMPOSE.read_text(encoding="utf-8")
    block = text.split("  forest-api-gateway:", 1)[1].split("\n  forest-admin-web:", 1)[0]
    return re.search(r"^\s+image:\s*\"?([^\s\"]+)", block, re.M).group(1)


def pull(image: str) -> None:
    if not run(["docker", "image", "inspect", image]).returncode:
        return
    for attempt in (1, 2):
        result = run(["docker", "pull", "-q", image])
        if not result.returncode:
            return
        if attempt == 1:
            time.sleep(5)
    raise SetupFailure(f"docker pull {image}: {result.stderr.strip()}")


class Gateway:
    def __init__(self, name: str, image: str, port: int, port_var: str, template: Path,
                 run_args: list[str]) -> None:
        self.name, self.image, self.port, self.port_var = name, image, port, port_var
        self.template, self.run_args = template, run_args
        self.container = f"gateway-probe-{name}-{uuid.uuid4().hex[:12]}"

    def base_args(self) -> list[str]:
        credential = ["-e", "FOREST_MAP_READ_CREDENTIAL=" + MAP_CREDENTIAL] if self.name == "public" else []
        return ["--platform", "linux/amd64", "--pull", "never", "--network", "host",
                "-e", f"{self.port_var}={self.port}", *credential, *self.run_args]

    def nginx_t(self) -> subprocess.CompletedProcess:
        return run(["docker", "run", "--rm", *self.base_args(), self.image, "nginx", "-t"])

    def start(self) -> None:
        result = run(["docker", "run", "-d", "--name", self.container, *self.base_args(), self.image])
        if result.returncode:
            raise SetupFailure(f"{self.name} 시작 실패: {result.stderr}")
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                if request(self.port, "/health")[0] == 200:
                    return
            except OSError:
                pass
            time.sleep(0.2)
        raise SetupFailure(f"{self.name} health 대기 실패: {self.logs()}")

    def rendered(self) -> str:
        return run(["docker", "exec", self.container, "cat", "/etc/nginx/conf.d/default.conf"]).stdout

    def logs(self) -> tuple[str, str]:
        result = run(["docker", "logs", self.container])
        return result.stdout, result.stderr

    def stop(self) -> None:
        run(["docker", "rm", "-f", self.container])


def request(port: int, path: str, headers: list[tuple[str, str]] | None = None,
            method: str = "GET", payload: bytes | None = None) -> tuple[int, dict[str, list[str]], bytes]:
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    try:
        conn.putrequest(method, path, skip_accept_encoding=True)
        for key, value in headers or []:
            conn.putheader(key, value)
        if payload is not None:
            conn.putheader("Content-Length", str(len(payload)))
        conn.endheaders(payload)
        response = conn.getresponse()
        body = response.read()
        merged: dict[str, list[str]] = {}
        for key, value in response.getheaders():
            merged.setdefault(key.lower(), []).append(value)
        return response.status, merged, body
    finally:
        conn.close()


def upstream_after(port: int, path: str, headers=None):
    before = RECORDER.count()
    status, response_headers, body = request(port, path, headers)
    called = RECORDER.count() > before
    return status, response_headers, body, (RECORDER.last() if called else None)


def concurrent(port: int, path: str, count: int, headers=None):
    with ThreadPoolExecutor(max_workers=count) as pool:
        futures = []
        for index in range(count):
            futures.append(pool.submit(request, port, path, headers))
            if index < count - 1:
                time.sleep(0.02)
        return [future.result() for future in futures]


def problem_of(body: bytes) -> dict:
    try:
        value = json.loads(body)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


# ---------------------------------------------------------------- 공통 시험

def check_render(gw: Gateway) -> None:
    expected = gw.template.read_text(encoding="utf-8").replace("${" + gw.port_var + "}", str(gw.port))
    rendered = gw.rendered()
    diff = "".join(difflib.unified_diff(expected.splitlines(True), rendered.splitlines(True),
                                        "template(port만 치환)", "entrypoint 렌더링"))
    check(f"{gw.name}: entrypoint 렌더링 = template에서 ${{{gw.port_var}}}만 치환", rendered == expected,
          "\n" + diff[:4000])
    check(f"{gw.name}: 렌더링에 남은 ${{...}} 없음", "${" not in rendered)


def check_server_timing(gw: Gateway, hidden: list[str], kept: list[str]) -> None:
    for path in hidden:
        status, headers, _ = request(gw.port, path)
        check(f"{gw.name}: {path} Server-Timing 숨김", status == 200 and "server-timing" not in headers,
              (status, headers.get("server-timing")))
    for path in kept:
        status, headers, _ = request(gw.port, path)
        check(f"{gw.name}: {path} Server-Timing 유지", status == 200 and "server-timing" in headers,
              (status, headers))


def check_access_log(gw: Gateway) -> None:
    stdout, _ = gw.logs()
    lines = [line for line in stdout.splitlines() if line and not line.startswith("/docker-entrypoint")
             and "Configuration complete" not in line and not re.match(r"^\d\d-", line)]
    pattern = re.compile(
        r'^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d \S+ "([A-Z]+) [^"? ]*" \d{3} \d+ '
        r"rt=\d+\.\d{3} (uct=\S+ uht=\S+ )?urt=\S+ ust=\S+" + "$")
    bad = [line for line in lines if not pattern.match(line)]
    check(f"{gw.name}: access log 모든 줄이 timing 형식", bool(lines) and not bad, bad[:3] or "로그 없음")
    check(f"{gw.name}: access log에 query·cursor 값 없음", not any("SECRET" in line or "?" in line for line in lines),
          [line for line in lines if "SECRET" in line][:2])
    check(f"{gw.name}: /health는 access log에 남지 않음", not any('"GET /health"' in line for line in lines))


def check_no_temp_file(gw: Gateway) -> None:
    # proxy_max_temp_file_size 0이 있으면 이 경고는 날 수 없다. 이 검사는 그 지시문이 빠지는 회귀를 잡는다
    _, stderr = gw.logs()
    warnings = [line for line in stderr.splitlines() if TEMP_FILE_WARNING in line]
    check(f"{gw.name}: '{TEMP_FILE_WARNING}' 경고 없음(temp 지시문 회귀 검출)", not warnings, warnings[:2])


# ---------------------------------------------------------------- gateway별 시험

PROBLEM_KEYS = {"type", "title", "status", "detail", "instance", "code", "request_id", "errors"}


def check_problem(name: str, headers: dict, body: bytes, status: int, code: str, instance: str) -> None:
    problem = problem_of(body)
    check(f"{name}는 공통 code와 요청 번호가 있는 problem+json",
          headers.get("content-type", [""])[0].startswith("application/problem+json") and set(problem) == PROBLEM_KEYS
          and (problem["status"], problem["code"], problem["instance"]) == (status, code, instance)
          and headers.get("x-request-id") == [problem["request_id"]], (headers, body[:300]))


def probe_admin(gw: Gateway) -> None:
    check_render(gw)
    check_server_timing(gw, hidden=["/health", "/readyz", "/v1/public/sources"], kept=[EXPORT])
    for path in ("/v1/forest/providers", "/v1/forest/source-features/krmount_courses", "/v1/admin/me", "/mcp", "/docs"):
        status, headers, body, seen = upstream_after(gw.port, path)
        check(f"admin: 열지 않은 경로 {path} 404", status == 404 and seen is None, status)
        check_problem(f"admin: {path}의 404", headers, body, 404, "ROUTE_NOT_FOUND", path)
    status, headers, body = request(gw.port, EXPORT, method="POST")
    check_problem("admin: export POST의 403", headers, body, 403, "FORBIDDEN", EXPORT)
    check("admin: 읽기 경로 POST 거절", request(gw.port, "/v1/public/sources", method="POST")[0] == 403)
    data = "/v1/public/sources"
    status, headers, _ = request(gw.port, data, method="OPTIONS")
    check("외부 읽기 사전 요청", status == 204 and headers.get("access-control-allow-origin") == ["*"])
    status, _, _, seen = upstream_after(gw.port, data, [("X-KTF-API-Key", "client-fixture"), ("Cookie", "ignored")])
    check("외부 헤더만 전달", status == 200 and seen and seen["client_key"] and not seen["verified_map"] and not seen["secrets"])
    status, _, _, seen = upstream_after(gw.port, data + "?key=SECRET", [("Origin", PUBLIC_ORIGIN)])
    check("브라우저 키 전달", status == 200 and seen and seen["query"] == "key=SECRET" and not seen["verified_map"])
    status, _, _, seen = upstream_after(gw.port, data, [("X-Kor-Travel-Forest-Map-Token", MAP_CREDENTIAL)])
    check("외부 경로로 지도 전용 자격을 받지 않음", status == 403 and seen is None)
    check("admin: export POST 거절", request(gw.port, EXPORT, method="POST")[0] == 403)

    ws_path = "/v1/ops/live"
    ws_headers = [("Connection", "Upgrade"), ("Upgrade", "websocket"),
                  ("Origin", "https://forest-admin.example.test"),
                  ("Sec-WebSocket-Protocol", "kt-ops-live.v1, test-ticket"),
                  *((name, "stub-value") for name in ADMIN_HEADERS)]
    status, headers, _, seen = upstream_after(gw.port, ws_path, ws_headers)
    check("admin: WebSocket Upgrade·Origin·protocol 전달, 관리자 토큰 제거",
          status == 101 and seen is not None and seen["upgrade"] == "websocket"
          and seen["connection"].lower() == "upgrade" and seen["origin"] == ws_headers[2][1]
          and seen["subprotocol"] == ws_headers[3][1] and not seen["admin_header_present"]
          and "server-timing" not in headers)
    for path in (ws_path, ws_path + "/", ws_path + "/events", "/v1/ops/capabilities", "/v1/ops/actions"):
        status, _, _, seen = upstream_after(gw.port, path)
        check(f"admin: 공개 HTTP {path} 차단", status == 404 and seen is None)
    status, _, _ = request(gw.port, ws_path, ws_headers, "POST")
    check("admin: WebSocket 경로의 POST 차단", status == 405)

    status, _, _, seen = upstream_after(gw.port, EXPORT + "?cursor=SECRET",
                                        [("X-Forwarded-For", "10.0.0.1")])
    check("admin: export는 클라이언트 XFF를 지우고 전달", status == 200 and seen and seen["xff"] in ([], [""]), seen)

    size = 1_300_000
    status, _, body = request(gw.port, f"{EXPORT}?big={size}")
    check("admin: export 1.3MB 본문 전체 수신", status == 200 and len(body) >= size - 64, (status, len(body)))

    results = concurrent(gw.port, "/v1/service/exports/slow", EXPORT_CONN_LIMIT + 2)
    ok_count = sum(1 for status, _, _ in results if status == 200)
    busy = [(headers, body) for status, headers, body in results if status == 503]
    check(f"admin: export 동시 {EXPORT_CONN_LIMIT + 2}건 → 200 {EXPORT_CONN_LIMIT}건·503 2건",
          ok_count == EXPORT_CONN_LIMIT and len(busy) == 2, [status for status, _, _ in results])
    for headers, body in busy[:1]:
        problem = problem_of(body)
        check("admin: export 503은 Retry-After 10 + problem+json code=EXPORT_BUSY",
              headers.get("retry-after") == ["10"]
              and headers.get("content-type", [""])[0].startswith("application/problem+json")
              and set(problem) == PROBLEM_KEYS
              and problem.get("code") == "EXPORT_BUSY" and problem.get("status") == 503
              and problem.get("instance") == "/v1/service/exports/slow", (headers, body[:300]))

    status, headers, body = request(gw.port, "/v1/service/exports/backend-busy")
    check("admin: backend 503은 gateway가 바꾸지 않고 전달(Retry-After 60, stub 본문)",
          status == 503 and headers.get("retry-after") == ["60"] and b'"stub": true' in body,
          (status, headers, body[:120]))

    check_access_log(gw)
    stdout, _ = gw.logs()
    busy_lines = [line for line in stdout.splitlines() if '"GET /v1/service/exports/slow" 503 ' in line]
    check("admin: export 동시 상한 거절 줄은 uct=-",
          len(busy_lines) == 2 and all(" uct=- " in line for line in busy_lines), busy_lines)
    backend_busy = [line for line in stdout.splitlines() if '"GET /v1/service/exports/backend-busy" 503 ' in line]
    check("admin: backend 503 전달 줄은 ust=503", len(backend_busy) == 1 and " ust=503" in backend_busy[0], backend_busy)
    check_no_temp_file(gw)


def probe_login(gw: Gateway) -> None:
    prefix = "/map-auth/forest/"
    origin = [("Origin", PUBLIC_ORIGIN)]
    scoped = [("Cookie", "other=1; " + FOREST_COOKIE + "; __Host-kt-ev=ignored"),
              ("Authorization", "Bearer ignored"), ("X-Other", "ignored"), ("Referer", "https://example.test/SECRET")]
    callback = "/auth/oauth/google/callback?code=SECRET&state=fixture"
    status, headers, _ = request(gw.port, callback, scoped)
    check("public: 콜백 쿼리와 복귀 주소만 전달", status == 303 and "set-cookie" not in headers
          and headers.get("location") == [PUBLIC_ORIGIN + "/#map_code=fixture"])
    check("public: 콜백은 API의 GET만 허용", request(gw.port, callback, scoped, "POST")[0] == 405
          and request(PUBLIC_WEB_PORT, callback, scoped)[0] == 404)
    check("public: API에서 세션 직접 조회 차단", request(gw.port, prefix + "session", scoped)[0] == 404)
    for port in (PUBLIC_WEB_PORT, gw.port):
        status, _, _, seen = upstream_after(port, "/v1/public/sources", [
            *scoped, ("X-Kor-Travel-Forest-Map-Token", "wrong"), ("X-KTF-API-Key", "client-fixture")])
        check(f"{port}: 확인된 세션만 지도 자격으로 바꾸고 브라우저의 헤더는 버림",
              status == 200 and seen and seen["verified_map"] and not seen["client_key"] and not seen["secrets"])
        for endpoint in ("map", "search", "places/1234", "trails/abc", "sources"):
            path = "/v1/public/" + endpoint
            status, _, _, seen = upstream_after(port, path)
            check(f"{port}: 세션 없는 {endpoint} 차단", status == 401 and seen is None, status)
        for path, credentials in (
            ("/v1/public/map", [("X-KTF-API-Key", "client-fixture")]),
            ("/v1/public/map?key=SECRET", []),
            ("/v1/public/map", [("X-Kor-Travel-Forest-Map-Token", MAP_CREDENTIAL)]),
        ):
            status, _, _, seen = upstream_after(port, path, credentials)
            check(f"{port}: 사용자 세션을 외부 키나 서비스 자격으로 대체할 수 없음", status == 401 and seen is None)
        status, _, _, seen = upstream_after(port, "/v1/public/map", [("Cookie", FOREST_COOKIE), ("Cookie", FOREST_COOKIE)])
        check(f"{port}: 여러 헤더에 걸친 중복 쿠키 거절", status == 401 and seen is None, status)
        for value in ("__Host-kt-forest=expired", "__Host-kt-ev=other", FOREST_COOKIE + ";" + FOREST_COOKIE, "__host-kt-forest=" + "a" * 43,
                      "__Host-kt-forest=wrong", "__Host-kt-forest=down"):
            status, headers, _, seen = upstream_after(port, "/v1/public/map", [("Cookie", value)])
            failed = value.endswith(("=wrong", "=down"))
            expected = status == 503 and headers.get("x-forest-auth") == ["unavailable"] if failed else status == 401
            check(f"{port}: 다른 세션·중복·인증 장애 거부", expected and seen is None, status)
        check(f"{port}: 내부 확인 경로 비공개", request(port, "/_forest_check", scoped)[0] == 404)
        check(f"{port}: 확인 경로 노출 없음", request(port, prefix + "check", scoped)[0] == 404)
    check("public: 다른 앱 경로 없음", request(PUBLIC_WEB_PORT, "/map-auth/ev/session", scoped)[0] == 404)
    check("public: 인증 주소 쿼리 거절", request(PUBLIC_WEB_PORT, prefix + "session?SECRET", scoped)[0] == 400)
    check("public: 세션 쿠키 선별", request(PUBLIC_WEB_PORT, prefix + "session", scoped)[0] == 200)
    check("public: 세션 없는 OPTIONS 허용", request(PUBLIC_WEB_PORT, "/v1/public/map", [], "OPTIONS")[0] == 204)
    for action in ("start", "exchange", "logout"):
        path = prefix + action
        check("public: 인증 GET 거절", request(PUBLIC_WEB_PORT, path)[0] == 405)
        for wrong in ([], [*origin, *origin], [("Origin", "null")], [("Origin", PUBLIC_ORIGIN + ".evil")], [("Origin", PUBLIC_ORIGIN.upper())]):
            check("public: POST 출처 불일치 거절", request(PUBLIC_WEB_PORT, path, wrong, "POST", b"{}")[0] == 403)
        for cookies in ([], scoped):
            status, headers, _ = request(PUBLIC_WEB_PORT, path, [*origin, *cookies, ("Content-Type", "application/json")], "POST", b"{}")
            issued = headers.get("set-cookie", [])
            expected = {
                "start": [],
                "exchange": [FOREST_COOKIE + "; Secure; HttpOnly; SameSite=Lax; Path=/"],
                "logout": ["__Host-kt-forest=; Max-Age=0; Secure; HttpOnly; SameSite=Lax; Path=/"],
            }
            check(f"public: {action} 본문·출처·쿠키 전달과 발급·삭제", status == (204 if action == "logout" else 200)
                  and issued == expected[action] and "access-control-allow-origin" not in headers
                  and "no-store" in headers["cache-control"][0], status)
    status, headers, _, seen = upstream_after(PUBLIC_WEB_PORT, "/v1/public/map?bbox=SECRET", scoped)
    check("public: 세션 확인 뒤 백엔드에는 전용 지도 자격만 전달",
          status == 200 and seen and seen["verified_map"] and not seen["secrets"] and seen["query"] == "bbox=SECRET"
          and "no-store" in headers["cache-control"][0] and "set-cookie" not in headers, status)


def probe_public(gw: Gateway) -> None:
    """공개 지도의 API 쪽. 적힌 경로만 열리고, 비밀 헤더가 지워지고, 주소마다 속도를 제한한다."""
    probe_login(gw)
    client = [("X-Forwarded-For", "203.0.113.1"), ("Cookie", FOREST_COOKIE)]
    map_path = "/v1/public/map?bbox=SECRET&zoom=9"
    status, headers, _, seen = upstream_after(gw.port, map_path, [
        *client, ("Origin", PUBLIC_ORIGIN), ("Authorization", "Bearer 1")])
    check("public: 지도 전달, 비밀 헤더와 클라이언트 주소 제거", status == 200 and seen and seen["secrets"] == []
          and seen["xff"] in ([], [""]) and seen["query"] == "bbox=SECRET&zoom=9", seen)
    check("public: CORS 미허용, 내부 계측 숨김", "access-control-allow-origin" not in headers
          and "server-timing" not in headers, headers)
    _, headers, _ = request(gw.port, map_path, [*client, ("Origin", "https://evil.example.test")])
    check("public: 다른 출처에는 CORS를 주지 않음", "access-control-allow-origin" not in headers, headers)
    trail = "/v1/public/trails/%EB%B6%81%ED%95%9C%EC%82%B0"
    status, _, _, seen = upstream_after(gw.port, trail, client)
    check("public: 한글 산 이름을 받은 그대로 전달", status == 200 and seen and seen["path"] == trail, seen)
    status, _, _, seen = upstream_after(gw.port, "/v1/public/sources", client)
    check("public: 출처 열림", status == 200 and seen, status)
    for path in ("/", "/docs", "/openapi.json", "/metrics", "/v1/admin/me", "/v1/public/", "/v1/public/map/", "/v1/public/other", "/@bad_gateway", "/@gateway_timeout",
                 "/v1/public/../admin/me", "/v1/public/places/%2e%2e%2f%2e%2e%2fadmin%2fme", "/v1/service/exports/places",
                 "/v1/forest/source-features/krmount_courses", "/v1/ops/live", "/mcp",
                 "/v1/public/x/../map", "/v1/public/./map", "/v1/public//map", "/v1/public/x/%2E%2E/map", "/v1/admin/..%2fpublic/map", "/health"):
        status, _, _, seen = upstream_after(gw.port, path, client)
        if path == "/health":
            check("public: 상태 확인은 nginx가 직접 답함", status == 200 and seen is None, status)
            continue
        check(f"public: 열지 않은 경로 {path} 거절", status in (400, 404) and seen is None, status)
    for path, method, expected, code in (("/v1/public/other", "GET", 404, "ROUTE_NOT_FOUND"), ("/v1/public/map", "POST", 405, "METHOD_NOT_ALLOWED")):
        status, headers, body = request(gw.port, path, [*client, ("Origin", PUBLIC_ORIGIN)], method)
        check_problem(f"public: {method} {path}의 {expected}", headers, body, expected, code, "/v1/public")
        check(f"public: {expected}에도 CORS 없음", status == expected and "access-control-allow-origin" not in headers, headers)
    for method in ("POST", "PUT", "DELETE", "PATCH"):
        before = RECORDER.count()
        status, _, _ = request(gw.port, "/v1/public/map", client, method)
        check(f"public: {method} 거절", status in (403, 405) and RECORDER.count() == before, status)
    status, headers, _ = request(gw.port, map_path, [*client, ("Origin", PUBLIC_ORIGIN), ("Access-Control-Request-Method", "GET")], "OPTIONS")
    check("public: preflight 204", status == 204 and "access-control-allow-origin" not in headers, (status, headers))
    status, _, body = request(gw.port, map_path, client, "HEAD")
    check("public: HEAD는 본문 없이 200", status == 200 and not body, status)

    with ThreadPoolExecutor(max_workers=60) as pool:
        flood = list(pool.map(lambda _: request(gw.port, map_path, [("Cookie", FOREST_COOKIE), ("X-Forwarded-For", "203.0.113.2"), ("Origin", PUBLIC_ORIGIN)]), range(60)))
    busy = [(headers, body) for status, headers, body in flood if status == 429]
    check("public: 한 주소의 60건 가운데 일부만 429", 5 <= len(busy) <= 20, len(busy))
    for headers, body in busy[:1]:
        check("public: 429는 Retry-After가 있고 CORS가 없는 problem+json", headers.get("retry-after") == ["2"]
              and "access-control-allow-origin" not in headers
              and headers["content-type"][0].startswith("application/problem+json") and problem_of(body).get("code") == "RATE_LIMITED" and set(problem_of(body)) == PROBLEM_KEYS, (headers, body))
    check("public: 다른 주소는 영향 없음", request(gw.port, map_path, [("Cookie", FOREST_COOKIE), ("X-Forwarded-For", "203.0.113.3")])[0] == 200)

    status, headers, body = request(PUBLIC_WEB_PORT, "/")
    check("public: 웹 첫 화면과 보안 헤더", status == 200 and b"<html" in body and headers.get("cache-control") == ["no-cache"]
          and "frame-ancestors 'none'" in headers.get("content-security-policy", [""])[0], (status, headers))
    status, headers, _ = request(PUBLIC_WEB_PORT, "/maplibre/worker.mjs")
    check("public: .mjs는 JavaScript 형식, 보안 헤더 유지", status == 200 and headers.get("content-type", [""])[0].startswith("text/javascript")
          and headers.get("cache-control") == ["public, max-age=86400"] and "content-security-policy" in headers, (status, headers))
    check("public: .mjs POST 거절, 없는 .mjs는 404", request(PUBLIC_WEB_PORT, "/maplibre/worker.mjs", method="POST")[0] in (403, 405)
          and request(PUBLIC_WEB_PORT, "/none.mjs")[0] == 404)
    check("public: 웹 POST 거절", request(PUBLIC_WEB_PORT, "/", method="POST")[0] in (403, 405))
    logs = "".join(gw.logs())
    check("public: 인증·조회 주소와 쿠키를 로그에 남기지 않음", not any(s in logs for s in ("SECRET", FOREST_COOKIE, "/map-auth/", "/v1/public/")))
    check_access_log(gw)
    check_no_temp_file(gw)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--admin-port", type=int, default=12401)
    parser.add_argument("--keep", action="store_true", help="끝난 뒤 컨테이너를 지우지 않는다(디버그)")
    args = parser.parse_args()

    started = time.time()
    stub = None
    gateways: list[Gateway] = []
    try:
        for port in (UPSTREAM_PORT, args.admin_port, PUBLIC_WEB_PORT, PUBLIC_API_PORT):
            if not port_free(port):
                raise SetupFailure(f"port {port} 사용 중: 비어 있는 환경(CI runner 등)에서 실행한다")
        admin_image = compose_image()
        check(f"compose gateway가 probe 고정 이미지와 같은 tag@digest({NGINX_IMAGE})",
              admin_image == NGINX_IMAGE, admin_image)
        check("공개 지도 이미지도 같은 nginx", f"FROM {NGINX_IMAGE}\n" in PUBLIC_DOCKERFILE.read_text(encoding="utf-8"))
        if FAILURES:
            return 1
        pull(NGINX_IMAGE)

        admin = Gateway("admin", NGINX_IMAGE, args.admin_port, "FOREST_PUBLIC_API_PORT", ADMIN_TEMPLATE, [
            "-e", "FOREST_EXPORT_CONSUMER_CIDR=127.0.0.1/32", "--memory", MEMORY, "--memory-swap", MEMORY_SWAP,
            "-v", f"{ADMIN_TEMPLATE}:/etc/nginx/templates/default.conf.template:ro",
            "-v", f"{ADMIN_ALLOWLIST}:/docker-entrypoint.d/19-export-allowlist.sh:ro",
        ])

        stub = start_stub()
        result = admin.nginx_t()
        check("admin: nginx -t", result.returncode == 0 and "test is successful" in result.stderr, result.stderr[-800:])
        if not FAILURES:
            gateways.append(admin)
            admin.start()
            probe_admin(admin)
        temp = tempfile.TemporaryDirectory()
        page = Path(temp.name) / "html"
        page.mkdir()
        page.chmod(0o755)
        (page / "index.html").write_text("<html></html>", encoding="utf-8")
        (page / "maplibre").mkdir()
        (page / "maplibre/worker.mjs").write_text("export {};", encoding="utf-8")
        public = public_gateway(page)
        result = public.nginx_t()
        check("public: nginx -t", result.returncode == 0 and "test is successful" in result.stderr, result.stderr[-800:])
        if result.returncode == 0:
            gateways.append(public)
            public.start()
            probe_public(public)
            stub.shutdown()
            stub.server_close()
            stub = None
            status, headers, body = request(PUBLIC_API_PORT, "/v1/public/sources", [("X-Forwarded-For", "203.0.113.4"), ("Origin", PUBLIC_ORIGIN), ("Cookie", FOREST_COOKIE)])
            check("public: 백엔드 중단 시 세션 확인 실패로 차단",
                  status == 503 and headers.get("x-forest-auth") == ["unavailable"]
                  and "access-control-allow-origin" not in headers)
    except SetupFailure as error:
        print(f"SETUP FAIL {error}", flush=True)
        return 1
    finally:
        if stub is not None:
            stub.shutdown()
        if not args.keep:
            for gw in gateways:
                gw.stop()
    print(f"\n{'FAIL' if FAILURES else 'OK'}: {len(FAILURES)} failure(s), {time.time() - started:.1f}s", flush=True)
    for name in FAILURES:
        print("  - " + name)
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
