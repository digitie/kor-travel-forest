"""Compose에 실제 선언한 UI probe(curl)를 로컬 HTTP fixture로 검증한다(DB 없음).

H1: 점검마다 Node 인터프리터를 띄우지 않으려고 runner 이미지에 curl을 넣고 exec 형식으로 부른다. 옛 `node -e`
probe의 판정(strict 2xx·redirect 비추종·1MiB 상한·전체 4초)을 같은 fixture로 그대로 재현한다.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
import yaml
from test_dagster_healthcheck_contract import ROOT, _ComposeLoader

NODE = shutil.which("node")
CURL = shutil.which("curl")
FIXTURE = Path(__file__).parent / "fixtures" / "node-health-server.mjs"
CASES = [
    ("base", "docker-compose.yml", "frontend", "http://127.0.0.1:3000/"),
    ("shared", "docker-compose.shared.yml", "frontend", "http://127.0.0.1:${PUBLIC_WEB_PORT:-12303}/"),
    ("admin", "docker-compose.forest-admin.yml", "forest-admin-web",
     "http://127.0.0.1:${FOREST_PUBLIC_WEB_PORT:-12305}/login"),
    ("fuel", "docker-compose.fuel.yml", "fuel-web", "http://127.0.0.1:${FOREST_FUEL_WEB_PORT:-12308}/"),
]
pytestmark = pytest.mark.skipif(
    (NODE is None or CURL is None) and not os.environ.get("CI"),
    reason="Node fixture와 curl이 필요하다(CI ubuntu에는 둘 다 있다).",
)


def declared_probe(filename: str, service: str) -> tuple[list[str], str]:
    services = yaml.load((ROOT / filename).read_text(), Loader=_ComposeLoader)["services"]
    argv = services[service]["healthcheck"]["test"]
    assert argv[:2] == ["CMD", "curl"]
    return argv[1:], argv[-1]


@contextmanager
def server(mode: str):
    proc = subprocess.Popen(
        [NODE, str(FIXTURE), mode], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, env={"PATH": os.defpath, "LANG": "C.UTF-8"},
    )
    assert proc.stdout is not None
    info = json.loads(proc.stdout.readline())
    state = {"port": info["port"]}
    try:
        yield state
    finally:
        try:
            stdout, stderr = proc.communicate("stop\n", timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            raise
        assert proc.returncode == 0 and stderr == ""
        state["calls"] = json.loads(stdout.strip())["calls"]


def run_probe(filename: str, service: str, state: dict):
    argv, old_url = declared_probe(filename, service)
    path = "/login" if old_url.endswith("/login") else "/"
    argv[-1] = f"http://127.0.0.1:{state['port']}{path}"
    started = time.monotonic()
    result = subprocess.run(argv, capture_output=True, timeout=7, check=False,
                            env={"PATH": os.defpath, "LANG": "C.UTF-8"})
    return result, time.monotonic() - started, path


@pytest.mark.parametrize(("role", "filename", "service", "url"), CASES)
@pytest.mark.parametrize("mode", ["ok", "no_content", "upper_2xx", "max_body"])
def test_ui_health_consumes_complete_strict_2xx(role, filename, service, url, mode):
    with server(mode) as state:
        result, _elapsed, path = run_probe(filename, service, state)
        assert result.returncode == 0
        assert result.stdout == result.stderr == b""
    assert [call["path"] for call in state["calls"]] == [path]


@pytest.mark.parametrize(("role", "filename", "service", "url"), CASES)
@pytest.mark.parametrize("mode", [
    "redirect", "unavailable", "aborted", "oversized_length",
    "oversized_chunked", "headers_stall", "slow_drip", "closed",
])
def test_ui_health_rejects_incomplete_or_unbounded(role, filename, service, url, mode):
    with server(mode) as state:
        result, elapsed, path = run_probe(filename, service, state)
        assert result.returncode != 0
        assert result.stdout == result.stderr == b""
        if mode in {"headers_stall", "slow_drip"}:
            assert 3.5 <= elapsed < 5.0
    expected = [] if mode == "closed" else [path]
    assert [call["path"] for call in state["calls"]] == expected


def test_declarations_keep_original_urls_and_same_probe_flags():
    flags = set()
    for _role, filename, service, expected_url in CASES:
        argv, url = declared_probe(filename, service)
        assert url == expected_url
        flags.add(tuple(argv[:-1]))
    assert len(flags) == 1
