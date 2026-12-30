"""API gateway의 소요 시간 access log, 공개 범위, export 버퍼·동시 상한, Server-Timing 숨김 계약.

실제 nginx 동작(nginx -t, export 동시 상한, temp file 경고, access log 형식)은 CI `gateway-probe` job이
nginx:1.30-alpine(고정 digest)과 loopback stub으로 확인한다(`scripts/gateway-probe.py`). 이 시험은 그 동작을
만드는 설정 문장을 고정한다.
"""
import json
import re
from pathlib import Path

import pytest

from app.core.admin_headers import LEGACY_NAMES
from app.core.problems import DEFAULT_CODES, RETRY_AFTER_SECONDS, ProblemCode

BACKEND = Path(__file__).resolve().parents[1]
# 저장소 checkout은 repo root, backend 회귀 이미지는 /app/compose-contract에 deploy/가 있다.
ROOT = BACKEND.parent if (BACKEND.parent / "deploy").is_dir() else BACKEND / "compose-contract"
ADMIN = ROOT / "deploy/forest-admin/api-gateway.conf.template"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8").replace("\r\n", "\n")


def _block(text: str, header: str) -> str:
    return text.split(header + " {", 1)[1].split("\n    }", 1)[0]


def test_ops_live_is_the_only_public_ops_location():
    template = _text(ADMIN)
    assert re.findall(r"location[^\n]* /v1/ops[^\n]*", template) == ["location = /v1/ops/live {"]
    block = _block(template, "    location = /v1/ops/live")
    for directive in (
        "proxy_set_header Upgrade $http_upgrade;",
        "proxy_set_header Connection $forest_ops_connection;",
        *(f'proxy_set_header {name.title()} "";' for pair in LEGACY_NAMES.items() for name in pair),
        "proxy_read_timeout 75s;",
        "proxy_send_timeout 75s;",
        "proxy_buffering off;",
        "proxy_hide_header Server-Timing;",
    ):
        assert directive in block


def test_timing_access_log_has_durations_but_no_query_or_request_line():
    text = _text(ADMIN)
    match = re.search(r"log_format forest_timing ((?:'[^']*'\s*)+);", text)
    assert match
    fmt = "".join(re.findall(r"'([^']*)'", match.group(1)))
    for field in ("$time_iso8601", "$status", "$body_bytes_sent", "$request_time", "$upstream_connect_time",
                  "$upstream_header_time", "$upstream_response_time", "$upstream_status",
                  '"$request_method $forest_log_path"'):
        assert field in fmt, field
    # cursor·토큰·좌표가 남는 변수는 쓰지 않는다. 디코드한 $uri도 쓰지 않는다(%20이 공백이 되어 필드가 밀린다).
    for forbidden in ("$request ", '$request"', "$request_uri", "$args", "$query_string", "$arg_",
                      "$http_authorization", "$http_cookie", "$uri"):
        assert forbidden not in fmt, forbidden
    # 경로 변수는 디코드 전 요청 경로에서 query(? 뒤)를 뗀 값이다.
    path_map = text.split("map $request_uri $forest_log_path {", 1)[1].split("\n}", 1)[0]
    assert "~^([^?]*) $1;" in path_map
    assert re.match(r"^([^?]*)", "/v1/service/exports/source-features/krmount_courses?cursor=SECRET").group(1) == (
        "/v1/service/exports/source-features/krmount_courses")
    server = text.split("server {", 1)[1]
    assert "    access_log /dev/stdout forest_timing;" in server.split("location", 1)[0]
    assert "access_log off;" in _block(text, "    location = /health")


def test_export_location_never_buffers_large_pages_to_temp_files_and_bounds_total_memory():
    text = _text(ADMIN)
    block = _block(text, "    location ^~ /v1/service/exports/")
    assert "proxy_max_temp_file_size 0;" in block
    match = re.search(r"proxy_buffers (\d+) (\d+)k;", block)
    assert match
    per_request = int(match.group(1)) * int(match.group(2)) * 1024
    assert "proxy_buffering off;" not in block
    # 동시 상한 × 요청당 버퍼가 64MiB gateway(공개 API·WS 공유)의 1/4(16MiB)을 넘지 않는다.
    limit = re.search(r"limit_conn forest_export (\d+);", block)
    assert limit
    assert int(limit.group(1)) * per_request <= 16 * 1024 * 1024
    assert "limit_conn_zone $forest_export_slot zone=forest_export:1m;" in text
    assert "limit_conn_status 503;" in block
    assert "error_page 503 = @forest_export_busy;" in block
    # 거절은 Retry-After가 있는 problem+json이다. instance는 JSON에 안전한 문자만 허용한 map 값이다.
    # export 503 사유 code 계약(ProblemCode)의 EXPORT_BUSY와 그 Retry-After 힌트를 쓴다.
    busy = _block(text, "    location @forest_export_busy")
    assert f"add_header Retry-After {RETRY_AFTER_SECONDS[ProblemCode.EXPORT_BUSY]} always;" in busy
    assert "default_type application/problem+json;" in busy
    problem = json.loads(re.search(r"return 503 '([^']*)';", busy).group(1).replace(
        "$forest_instance", "/v1/service/exports/source-features/krmount_courses"))
    assert set(problem) == {"type", "title", "status", "detail", "instance", "code", "request_id", "errors"} and problem["status"] == 503
    assert problem["code"] == ProblemCode.EXPORT_BUSY
    instance_map = text.split("map $uri $forest_instance {", 1)[1].split("\n}", 1)[0]
    pattern = re.search(r"~(\S+) \$uri;", instance_map).group(1)
    assert re.match(pattern, "/v1/service/exports/source-features/krmount_courses/krmount:1/geometry")
    for name, status in (("forbidden", 403), ("not_found", 404), ("method_not_allowed", 405)):
        made = json.loads(re.search(rf"return {status} '([^']*)';", _block(text, f"    location @forest_{name}")).group(1))
        assert (made["status"], made["code"], made["errors"]) == (status, DEFAULT_CODES[status], [])
    for unsafe in ('/v1/service/exports/a"b', "/v1/service/exports/a\\b", "/v1/service/exports/a b"):
        assert not re.match(pattern, unsafe), unsafe


def test_public_locations_are_an_exact_allowlist():
    """외부 키로 읽을 수 있는 경로만 전달한다. 관리·백업·숲 목록 경로는 이 listener에서 404다."""
    text = _text(ADMIN)
    assert re.findall(r"^    location ([^\n]+) \{", text, re.M) == [
        "= /health", "= /readyz", "~ ^/v1/public/(map|search|sources|places/[0-9a-fA-F-]+|trails/[^/]+)$", "^~ /v1/service/exports/", "@forest_export_busy", "@forest_forbidden", "@forest_not_found", "@forest_method_not_allowed", "= /v1/ops/live", "/"]
    assert "    location / { return 404; }" in text
    block = _block(text, "    location ~ ^/v1/public/(map|search|sources|places/[0-9a-fA-F-]+|trails/[^/]+)$")
    for directive in ("limit_except GET OPTIONS { deny all; }", "proxy_set_header Host 127.0.0.1;", "proxy_read_timeout 30s;"):
        assert directive in block, directive


@pytest.mark.parametrize(("location", "hidden"), [
    ("= /health", True), ("= /readyz", True), ("~ ^/v1/public/(map|search|sources|places/[0-9a-fA-F-]+|trails/[^/]+)$", True), ("^~ /v1/service/exports/", False)])
def test_public_locations_hide_server_timing_but_export_keeps_it(location, hidden):
    block = _block(_text(ADMIN), f"    location {location}")
    assert ("proxy_hide_header Server-Timing;" in block) is hidden
