"""운영 역할의 유한한 메모리와 memory+swap = memory + 1m 한도를 검증한다.

Docker 29 + runc systemd cgroup driver는 `memswap_limit == mem_limit`을 "swap 미지정"으로 다룬다.
생성 시 cgroup swap은 0이지만 systemd unit의 `MemorySwapMax`는 infinity로 남아, systemd가 unit
속성을 다시 적용하면(daemon-reload 등) swap이 무제한이 된다. `mem + 1m`이면 runc가 명시적
`MemorySwapMax=1M`을 unit에 써서 재적용 뒤에도 swap이 1MiB로 묶인다
(docker-manager `docs/memswap-systemd.md`, ADR-014 결정 11).
"""
import re
from pathlib import Path

import pytest
import yaml

_BACKEND = Path(__file__).resolve().parents[1]
_ROOT = _BACKEND / "compose-contract" if (_BACKEND / "compose-contract").is_dir() else _BACKEND.parent
_ROLES = {
    "docker-compose.shared.yml": {"backend": 512, "dagster-code-server": 2560},
    "docker-compose.forest-admin.yml": {"forest-admin-web": 512, "forest-api-gateway": 64},
}
# 공개 fuel 쌍은 별도 project이며 위 3648MiB 예산 합계에 들어가지 않는다.
_FUEL_ROLES = {"docker-compose.forest-public.yml": {"forest-public-api-gateway": 64, "forest-public-web": 512}}
_SWAP_MARGIN_MIB = 1


def _mib(value: str) -> int:
    match = re.fullmatch(r"(\d+)m", value)
    assert match, f"memory literal must be '<n>m', got {value!r}"
    return int(match.group(1))


def _validate(service: dict, expected_mib: int) -> None:
    assert expected_mib > 0
    assert service["mem_limit"] == f"{expected_mib}m"
    # `==`이면 systemd unit에 MemorySwapMax=infinity가 남는다 — 반드시 정확히 1m 크게 둔다.
    assert _mib(service["memswap_limit"]) == _mib(service["mem_limit"]) + _SWAP_MARGIN_MIB


@pytest.mark.parametrize("filename,roles", {**_ROLES, **_FUEL_ROLES}.items())
def test_operating_roles_have_finite_memory_and_one_mib_swap(filename, roles):
    # Compose 전용 태그를 실행하지 않고 리터럴 계약을 읽는다.
    services = yaml.load((_ROOT / filename).read_text(), Loader=yaml.BaseLoader)["services"]
    for role, mib in roles.items():
        _validate(services[role], mib)
    assert {name for name, service in services.items() if "mem_limit" in service} == set(roles)


def _compose_files() -> list[Path]:
    files = sorted(_ROOT.glob("docker-compose*.yml")) + sorted(_ROOT.glob("*.override.yml"))
    # 저장소 루트와 이미지 compose-contract 모두 세 역할 파일을 담는다 — 빈 sweep으로 통과하지 않게 한다.
    assert {path.name for path in files} >= set(_ROLES) | set(_FUEL_ROLES)
    return files


def test_every_service_with_memory_limit_has_one_mib_swap():
    # 위 역할 목록 밖에서 새 서비스가 메모리 줄을 갖게 돼도 `mem + 1m` 계약을 벗어나지 못하게 모든 compose 파일을 훑는다.
    checked = set()
    for path in _compose_files():
        services = (yaml.load(path.read_text(), Loader=yaml.BaseLoader) or {}).get("services") or {}
        for name, service in services.items():
            if not isinstance(service, dict) or not ({"mem_limit", "memswap_limit"} & service.keys()):
                continue
            assert "mem_limit" in service and "memswap_limit" in service, (path.name, name)
            assert _mib(service["memswap_limit"]) == _mib(service["mem_limit"]) + _SWAP_MARGIN_MIB, (path.name, name)
            checked.add((path.name, name))
    expected = {(filename, role) for filename, roles in {**_ROLES, **_FUEL_ROLES}.items() for role in roles}
    assert checked >= expected


@pytest.mark.parametrize("patch", [
    {"mem_limit": "0", "memswap_limit": "0"},
    {"mem_limit": "0", "memswap_limit": "1m"},
    # 옛 형태: swap 미지정으로 해석돼 systemd 재적용 뒤 swap 무제한이 된다.
    {"mem_limit": "512m", "memswap_limit": "512m"},
    {"mem_limit": "512m", "memswap_limit": "514m"},
    {"mem_limit": "512m", "memswap_limit": "1g"},
    {"mem_limit": "512m", "memswap_limit": "-1"},
    {"mem_limit": "512m"},
    {"memswap_limit": "513m"},
])
def test_unlimited_equal_mismatched_or_missing_swap_is_rejected(patch):
    with pytest.raises((AssertionError, KeyError)):
        _validate(patch, 512)


def test_valid_patch_is_accepted():
    _validate({"mem_limit": "512m", "memswap_limit": "513m"}, 512)


def test_total_budget_is_explicit():
    assert sum(mib for roles in _ROLES.values() for mib in roles.values()) == 3648


def test_batch_code_server_is_cpu_capped_and_not_weighted_up():
    # batch run worker가 도는 code-server는 4코어 Odroid에서 2코어까지만 쓴다. 비중은 기본(1024) 그대로 —
    # 공용 daemon·webserver(2048)가 schedule tick·StartRun에서 batch에 밀리지 않게 한다(Manager `docs/cpu-weights.md`).
    services = yaml.load((_ROOT / "docker-compose.shared.yml").read_text(), Loader=yaml.BaseLoader)["services"]
    code_server = services["dagster-code-server"]
    assert code_server["cpus"] == "2"
    assert "cpu_shares" not in code_server
    assert {name for name, service in services.items() if "cpus" in service} == {"dagster-code-server"}
