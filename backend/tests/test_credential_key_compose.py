"""provider 키 암호화 key(`FOREST_CREDENTIAL_ENCRYPTION_KEY`)가 키를 읽는 모든 Python 서비스 컨테이너에 들어가는가.

운영 bringup은 `--env-file`로 compose 변수만 주고 서비스에 `env_file`이 없다 — compose `environment:`에 명시해야 컨테이너에
들어간다. 빠지면 그 프로세스는 저장된 키를 읽지 못해(env로 대신하지 않음) provider 호출이 비어 있는 키로 실패한다.
"""

from pathlib import Path

import pytest
import yaml

KEY = "FOREST_CREDENTIAL_ENCRYPTION_KEY"
#: 호스트 새 이름(n150 공용 .env) 우선, 없으면 옛 이름(forest.env), 둘 다 없으면 빈 값(키 저장 503) — 릴리스 N 매핑.
PASSTHROUGH = "${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:-${FOREST_CREDENTIAL_ENCRYPTION_KEY:-}}"


def _root() -> Path:
    backend = Path(__file__).resolve().parents[1]
    contract = backend / "compose-contract"
    return contract if contract.is_dir() else backend.parent


class _ComposeLoader(yaml.SafeLoader):
    """compose 전용 tag(`!reset`·`!override`)는 값만 읽는다. anchor·merge key(`<<: *…`)는 safe loader가 풀어 준다."""


def _compose_tag(loader: yaml.SafeLoader, _suffix: str, node: yaml.Node) -> object:
    if isinstance(node, yaml.MappingNode):
        return loader.construct_mapping(node, deep=True)
    if isinstance(node, yaml.SequenceNode):
        return loader.construct_sequence(node, deep=True)
    return loader.construct_scalar(node)  # type: ignore[arg-type]


_ComposeLoader.add_multi_constructor("!", _compose_tag)


def _services(filename: str) -> dict:
    return yaml.load((_root() / filename).read_text(encoding="utf-8"), Loader=_ComposeLoader)["services"]  # noqa: S506


def test_every_runtime_settings_process_receives_the_encryption_key() -> None:
    expected = {
        "docker-compose.shared.yml": ("backend", "dagster-code-server"),
        "docker-compose.yml": ("backend",),
        "docker-compose.live.yml": ("backend",),
    }
    for filename, names in expected.items():
        services = _services(filename)
        for name in names:
            environment = services[name].get("environment") or {}
            assert environment.get(KEY) == PASSTHROUGH, (filename, name)


def test_encryption_key_is_not_baked_into_images_or_given_to_web_services() -> None:
    for filename in ("docker-compose.shared.yml", "docker-compose.yml", "docker-compose.forest-admin.yml",
                     "docker-compose.forest-public.yml"):
        for name, service in _services(filename).items():
            assert KEY not in str(service.get("build", {})), (filename, name)
            if name in {"forest-admin-web", "forest-public-web", "forest-api-gateway", "forest-public-api-gateway"}:
                assert KEY not in str(service.get("environment", {})), (filename, name)


def test_prod_env_example_documents_the_key() -> None:
    text = (_root() / ".env.prod.example").read_text(encoding="utf-8")
    assert f"{KEY}=\n" in text
    assert "KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY" in text


def test_deploy_script_reads_only_the_key_line_from_the_shared_env() -> None:
    """배포 스크립트는 n150 공용 .env에서 이 키 한 줄만 `sudo -n`으로 읽어 셸 env로 준다(공용 .env 전체를 넘기지 않음)."""
    script_path = Path(__file__).resolve().parents[2] / "scripts" / "deploy-prod-remote.sh"
    if not script_path.is_file():
        pytest.skip("저장소 checkout에서만 확인한다(이미지 compose-contract에는 배포 스크립트가 없다).")
    script = script_path.read_text(encoding="utf-8")
    assert "sudo -n sed -n 's/^KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY=//p'" in script
    assert 'export KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY="${forest_credential_key}"' in script
    # 공용 .env 전체를 compose에 넘기지 않는다.
    assert "--env-file /opt/kor-travel-docker-manager/.env" not in script
    assert '--env-file "${SHARED_MANAGER_ENV_FILE}"' not in script
    # 값은 runtime env 사본·출력에 쓰지 않는다.
    assert script.count("forest_credential_key") == 4
    assert "set -x" not in script
