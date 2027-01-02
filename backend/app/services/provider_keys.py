"""관리 화면에서 바꾸는 외부 API 키. 저장, 암호화, 다시 읽기는 `kortravelcommon.provider_keys`가 한다.

DB에 저장한 값이 환경 설정보다 우선한다. 저장한 값을 읽지 못하면 환경 설정으로 대신하지 않고 그 키를 쓰는 작업만 멈춘다.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from kortravelcommon.provider_keys import AsyncProviderKeys, ProviderKey, ProviderKeyChange, ProviderKeys
from kortravelcommon.secrets import SecretCipher, credential_key_env_name
from sqlalchemy import insert
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.db.session import create_sync_engine
from app.models import RuntimeSettingAudit, runtime_settings

DATA_GO_KR, VWORLD = "data_go_kr_service_key", "vworld_api_key"
#: 화면 순서의 허용 목록.
KEYS = (
    ProviderKey(DATA_GO_KR, "공공데이터포털 공통 서비스 키(숲길 지점, 산사태 예보)", "DATA_GO_KR_SERVICE_KEY"),
    ProviderKey(VWORLD, "VWorld 서버 키(주소로 위치 찾기)", "VWORLD_API_KEY"),
)
KEY_ENV = credential_key_env_name("FOREST_")


def _audit(changes: tuple[ProviderKeyChange, ...]) -> tuple[Any, list[dict[str, Any]]]:
    at = now_utc()
    return insert(RuntimeSettingAudit), [
        {"at": at, "actor": item.actor, "action": f"provider_key.{item.action}", "payload": {"key": item.name}}
        for item in changes]


async def _record(connection: AsyncConnection, changes: tuple[ProviderKeyChange, ...]) -> None:
    await connection.execute(*_audit(changes))


def _record_sync(connection: Connection, changes: tuple[ProviderKeyChange, ...]) -> None:
    connection.execute(*_audit(changes))


def _options(settings: Settings) -> dict[str, Any]:
    secret = settings.forest_credential_encryption_key
    return {
        "environment": lambda name: getattr(settings, name),
        "cipher": SecretCipher.from_value(secret.get_secret_value() if secret else None, required=False, env_name=KEY_ENV),
        "key_env": KEY_ENV,
    }


def api_keys(
    engine: AsyncEngine, settings: Settings, *, on_change: Callable[[frozenset[str]], None] | None = None,
) -> AsyncProviderKeys:
    """API 프로세스의 저장소."""
    return AsyncProviderKeys(engine, runtime_settings, KEYS, audit=_record, on_change=on_change, **_options(settings))


def worker_keys(settings: Settings) -> ProviderKeys:
    """Dagster와 명령줄의 저장소. 설정 객체마다 하나를 쓴다."""
    if settings._provider_keys is None:
        settings._provider_keys = ProviderKeys(
            create_sync_engine(settings.database_url), runtime_settings, KEYS, audit=_record_sync, **_options(settings))
    return settings._provider_keys


if __name__ == "__main__":  # `python -m app.services.provider_keys status|rotate|clear`
    from kortravelcommon.provider_keys.cli import main

    from app.core.config import get_settings

    raise SystemExit(main(worker_keys(get_settings())))
