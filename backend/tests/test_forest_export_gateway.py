"""운영 export 소비자 제한은 빈 값 거절·IPv4/CIDR 검증·쓰기 금지를 보존한다."""
from pathlib import Path
import re
import subprocess
import pytest

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND if (BACKEND / "scripts").is_dir() else BACKEND.parent
SCRIPT = ROOT / "deploy/forest-admin/19-export-allowlist.sh"

def run_script(tmp_path, value, mcp_value=""):
    destination = tmp_path / "allow.conf"
    destination.write_text("prior")
    mcp_destination = tmp_path / "mcp-allow.conf"
    mcp_destination.write_text("prior-mcp")
    source = SCRIPT.read_text().replace("/etc/nginx/forest-export-allow.conf", str(destination))
    source = source.replace("/etc/nginx/forest-mcp-allow.conf", str(mcp_destination))
    env = {"PATH": "/usr/bin:/bin", "FOREST_EXPORT_CONSUMER_CIDR": value,
           "FOREST_MCP_CONSUMER_CIDR": mcp_value}
    result = subprocess.run(["sh", "-c", source], env=env, capture_output=True, text=True)
    return result, destination.read_text()

@pytest.mark.parametrize("value", ["", "127.0.0.1", "192.0.2.10/32", "198.51.100.0/24"])
def test_allowlist_exact_validated_output(tmp_path, value):
    result, content = run_script(tmp_path, value)
    assert result.returncode == 0, result.stderr
    assert content == (f"allow {value};\n" if value else "") + "deny all;\n"

@pytest.mark.parametrize("value", [
    "127.0.0.1; allow all", "127.0.0.1\nallow all", "127.0.0.1\\nallow all",
    "127.0.0.1/33", "256.0.0.1", "1.2.3", "1.2.3.4/", "/24",
    "001.2.3.4", "1.2.3.4/01", "1.2.3.4/24/1", "example.org", "::1", "unix:",
])
def test_invalid_value_is_rejected_before_file_write(tmp_path, value):
    result, content = run_script(tmp_path, value)
    assert result.returncode != 0
    assert content == "prior"


@pytest.mark.parametrize("mcp_value", ["", "192.168.1.1/32", "192.0.2.0/24"])
def test_mcp_allowlist_does_not_widen_export(tmp_path, mcp_value):
    result, content = run_script(tmp_path, "192.168.1.14/32", mcp_value)
    assert result.returncode == 0, result.stderr
    assert content == "allow 192.168.1.14/32;\ndeny all;\n"
    assert (tmp_path / "mcp-allow.conf").read_text() == (
        (f"allow {mcp_value};\n" if mcp_value else "") + "deny all;\n"
    )


@pytest.mark.parametrize("mcp_value", [
    "invalid", "192.168.1.1; allow all", "192.168.1.1/33", "192.168.1.1\n",
])
def test_invalid_mcp_cidr_preserves_both_allowlists(tmp_path, mcp_value):
    result, content = run_script(tmp_path, "192.168.1.14/32", mcp_value)
    assert result.returncode != 0
    assert content == "prior"
    assert (tmp_path / "mcp-allow.conf").read_text() == "prior-mcp"


def test_mcp_gateway_is_exact_and_preserves_streaming_and_peer_gate():
    template = (ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text()
    mcp = template.split("location = /mcp {", 1)[1].split("\n    }", 1)[0]
    assert "include /etc/nginx/forest-mcp-allow.conf;" in mcp
    assert "limit_except GET POST { deny all; }" in mcp
    assert 'proxy_set_header X-Forwarded-For "";' in mcp
    assert "proxy_buffering off;" in mcp
    assert "proxy_cache off;" in mcp
    assert "proxy_request_buffering off;" in mcp

def test_export_gateway_does_not_expand_admin_or_public_contract():
    template = (ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text()
    export = template.split("location ^~ /v1/service/exports/ {", 1)[1].split("\n    }", 1)[0]
    assert "include /etc/nginx/forest-export-allow.conf;" in export
    assert "limit_except GET { deny all; }" in export
    assert 'proxy_set_header X-Forwarded-For "";' in export
    assert "proxy_pass http://127.0.0.1:12402;" in export
    assert "proxy_read_timeout 120s;" in export
    assert "location / { return 404; }" in template
    assert "/admin/" not in template
    compose = (ROOT / "docker-compose.forest-admin.yml").read_text()
    assert 'FOREST_EXPORT_CONSUMER_CIDR: "${FOREST_EXPORT_CONSUMER_CIDR:-}"' in compose
    assert "/docker-entrypoint.d/19-export-allowlist.sh:ro" in compose


@pytest.mark.parametrize("path,allowed", [
    ("/v1/forest/fuel/stations/1/price-history", True),
    ("/v1/forest/fuel/stations/9274/price-history", True),
    ("/v1/forest/fuel/stations", True),
    ("/v1/forest/fuel/statistics", True),
    # 장기 추이는 아래 정규식이 아니라 동시 상한이 있는 정확 일치 location이 받는다(test_gateway_guard_rails).
    ("/v1/forest/fuel/statistics/history", False),
    ("/v1/forest/fuel/statistics/history/", False),
    ("/v1/forest/fuel/statistics/history/delete", False),
    ("/v1/forest/fuel/stations/0/price-history", False),
    ("/v1/forest/fuel/stations/-1/price-history", False),
    ("/v1/forest/fuel/stations/1x/price-history", False),
    ("/v1/forest/fuel/stations/1/price-history/delete", False),
    ("/v1/forest/fuel/stations/1/price-history/", False),
    ("/v1/forest/fuel/stations/1/prices", False),
    ("/v1/admin/backups", False),
    ("/v1/service/exports/fuel-stations/opinet:1/price-history", False),
])
def test_public_fuel_history_is_an_exact_read_route(path, allowed):
    template = (ROOT / "deploy/forest-admin/api-gateway.conf.template").read_text()
    location = next(line.strip() for line in template.splitlines()
                    if line.strip().startswith("location ~ ^/v1/forest/"))
    pattern = location.removeprefix("location ~ ").removesuffix(" {")
    assert bool(re.fullmatch(pattern, path)) is allowed
    block = template.split(location, 1)[1].split("\n    }", 1)[0]
    assert "limit_except GET { deny all; }" in block
    assert "proxy_read_timeout 30s;" in block
