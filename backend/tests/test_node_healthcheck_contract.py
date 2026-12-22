"""공개/관리자 UI의 core HTTP GET 판정과 전체 요청 시간 제한 계약."""

from pathlib import Path

import pytest
import yaml

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
ROOT = (
    _BACKEND_ROOT / "compose-contract"
    if (_BACKEND_ROOT / "compose-contract" / "docker-compose.shared.yml").is_file()
    else _BACKEND_ROOT.parent
)
_ROLES = [
    ("docker-compose.shared.yml", "frontend", "http://127.0.0.1:${PUBLIC_WEB_PORT:-12303}/", "30s", "10"),
    ("docker-compose.forest-admin.yml", "forest-admin-web", "http://127.0.0.1:${FOREST_PUBLIC_WEB_PORT:-12305}/login", "45s", "5"),
]


def _health(filename: str, role: str) -> dict:
    # BaseLoader는 Compose의 !reset 태그도 데이터로 읽고 env 보간 원문을 유지한다.
    document = yaml.load((ROOT / filename).read_text(), Loader=yaml.BaseLoader)
    health = document["services"][role]["healthcheck"]
    if filename == "docker-compose.shared.yml":
        base = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
        health = {**base["services"][role]["healthcheck"], **health}
    return health


@pytest.mark.parametrize(("filename", "role", "url", "interval", "retries"), _ROLES)
def test_ui_health_uses_exec_form_curl_without_node(
    filename: str, role: str, url: str, interval: str, retries: str,
) -> None:
    health = _health(filename, role)
    # 점검마다 Node 인터프리터를 띄우지 않는다(H1). runner 이미지의 curl을 셸 없이 부른다 — strict 2xx
    # (`--location --max-redirs 0`이면 3xx가 실패), 응답 1MiB 상한, 전체 4초, 프록시 env 무시.
    assert health["test"] == [
        "CMD", "curl", "-q", "--silent", "--fail", "--location", "--max-redirs", "0", "--max-time", "4",
        "--max-filesize", "1048576", "--noproxy", "*", "--output", "/dev/null", url,
    ]
    assert str(health["timeout"]) == "5s"


@pytest.mark.parametrize(
    "dockerfile", ["frontend/Dockerfile", "packages/kor-travel-forest-admin/frontend/Dockerfile"],
)
def test_ui_runner_images_install_curl_for_the_probe(dockerfile: str) -> None:
    path = ROOT / dockerfile
    if not path.is_file():
        pytest.skip("compose-contract 사본에는 이 Dockerfile이 없다.")
    runner = path.read_text().split(" AS runner\n", 1)[1]
    assert (
        "COPY deploy/healthcheck-curl/install.sh /tmp/install-healthcheck-curl.sh\n"
        "RUN sh /tmp/install-healthcheck-curl.sh && rm /tmp/install-healthcheck-curl.sh\n"
    ) in runner
    # Common Node guard는 정적 sh 스크립트를 받는다. 스크립트는 curl 설치만 한다(npm 우회로 쓰지 않는다).
    script = (ROOT / "deploy/healthcheck-curl/install.sh").read_text()
    commands = [line for line in script.splitlines() if line and not line.startswith("#")]
    # runner는 node:26.13.1-trixie-slim(Debian)이다(T-510). 목록은 같은 단계에서 지운다.
    assert commands == [
        "set -eu",
        "apt-get update",
        "apt-get install --no-install-recommends -y curl",
        "rm -rf /var/lib/apt/lists/*",
        "curl --version >/dev/null",
    ]


@pytest.mark.parametrize(("filename", "role", "url", "interval", "retries"), _ROLES)
def test_ui_health_preserves_endpoint_and_docker_observation_window(
    filename: str, role: str, url: str, interval: str, retries: str,
) -> None:
    health = _health(filename, role)
    assert health["test"][-1] == url
    assert health["interval"] == interval
    assert str(health["retries"]) == retries
    assert health["start_period"] == "20s"
