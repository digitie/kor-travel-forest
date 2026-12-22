"""공유 Prometheus 조회 주소는 Forest API 서버에서만 사용한다."""

from pathlib import Path

import yaml


def test_ops_prometheus_url_is_only_in_the_backend_runtime():
    backend = Path(__file__).resolve().parents[1]
    root = backend / "compose-contract"
    if not root.is_dir():
        root = backend.parent
    key = "KT_OPS_PROMETHEUS_URL"
    targets = []
    for filename in ("docker-compose.shared.yml", "docker-compose.forest-admin.yml", "docker-compose.forest-public.yml"):
        services = yaml.load((root / filename).read_text(), Loader=yaml.BaseLoader)["services"]
        for name, service in services.items():
            assert key not in str(service.get("build", {}))
            if key in str(service.get("environment", {})):
                targets.append((filename, name, service["environment"][key]))
    assert targets == [("docker-compose.shared.yml", "backend", "${KT_OPS_PROMETHEUS_URL:-}")]
