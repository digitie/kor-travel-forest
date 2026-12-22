"""Forest 관리자 자원 조회. 주소와 수집 대상은 서버에서만 정한다."""

from __future__ import annotations

import httpx
from kortravelcommon.ops.resource_reader import ResourceReader as CommonResourceReader
from kortravelcommon.ops.resources import ROOT_MOUNTS
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.ops_bridge import _graphql_url

# Forest·Fuel 상시 서비스와 공용 PostgreSQL·Dagster는 모두 Odroid의 호스트 네트워크를 쓴다.
# 공용 인터페이스의 송수신량을 각 컨테이너의 트래픽으로 중복 집계하지 않는다.
CONTAINERS = (
    ("odroid", "kor-travel-forest-backend-1"),
    ("odroid", "kor-travel-forest-dagster-code-server-1"),
    ("odroid", "kor-travel-forest-frontend-1"),
    ("odroid", "kor-travel-forest-forest-api-gateway-1"),
    ("odroid", "kor-travel-forest-forest-admin-web-1"),
    ("odroid", "kor-travel-forest-fuel-fuel-api-gateway-1"),
    ("odroid", "kor-travel-forest-fuel-fuel-web-1"),
    ("odroid", "kor-travel-shared-postgres"),
    ("odroid", "kor-travel-dagster-daemon"),
    ("odroid", "kor-travel-dagster-webserver"),
)
MOUNTS = (*ROOT_MOUNTS, ("odroid", "/mnt/media"))
CACHE_SECONDS = 10


class ResourceReader(CommonResourceReader):
    def __init__(self, engine: AsyncEngine, settings: Settings) -> None:
        try:
            dagster = _graphql_url(settings.ops_dagster_graphql_url).removesuffix("/graphql")
        except (ValueError, httpx.InvalidURL):
            dagster = ""
        super().__init__(
            lambda: engine,
            prometheus_url=(settings.kt_ops_prometheus_url or "").strip(),
            dagster_url=dagster,
            container_targets=CONTAINERS,
            shared_network_targets=CONTAINERS,
            mount_targets=MOUNTS,
            psi_unsupported_hosts=("odroid",),
            cache_seconds=CACHE_SECONDS,
        )
