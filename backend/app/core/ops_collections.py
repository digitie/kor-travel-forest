"""수집 화면. 조회와 주기 저장은 공용 `CollectionConsole`이 하고 여기서는 Forest의 값만 잇는다."""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime

import httpx
from kortravelcommon.ops.action_store import ActionStore
from kortravelcommon.ops.collection_console import CollectionConsole
from kortravelcommon.ops.resources import read_available_memory
from kortravelcommon.schedule_apply import ScheduleApplier
from kortravelcommon.schedule_settings import ScheduleSetting, mark_applied, read_settings
from sqlalchemy.ext.asyncio import AsyncEngine

from app.core.config import Settings
from app.core.ops_bridge import TelegramAlertSender
from app.core.ops_dagster import OpsDagster
from app.core.ops_resources import ResourceReader
from app.models import collection_loads, schedule_settings
from app.services.collection_catalog import CATALOG

HOST = "n150"
#: 같은 Dagster를 쓰는 다른 앱의 코드 위치와 화면에 보일 이름.
APP_LABELS = {
    "kor-travel-forest": "Forest",
    "kortravelmap.dagster.definitions": "Map",
    "ktc.dagster.definitions": "Concierge",
    "pinvi.etl.definitions": "PinVi",
}

_log = logging.getLogger("app.ops_collections")


def build_collections(
    settings: Settings, *, engine: Callable[[], AsyncEngine], dagster: OpsDagster,
    resources: ResourceReader | None, audit: ActionStore | None,
) -> tuple[CollectionConsole, ScheduleApplier]:
    async def read() -> Mapping[str, ScheduleSetting]:
        async with engine().connect() as conn:
            return await conn.run_sync(lambda sync: read_settings(sync, schedule_settings))

    async def mark(schedule: str, revision: int, cron: str) -> None:
        async with engine().begin() as conn:
            await conn.run_sync(lambda sync: mark_applied(
                sync, schedule_settings, schedule=schedule, revision=revision, cron=cron))

    async def alert(location: str) -> None:
        _log.error("저장한 수집 주기를 Dagster에 반영하지 못했습니다: %s", location)
        await TelegramAlertSender(settings).notify(
            f"[{settings.kt_ops_app}] 저장한 수집 주기를 Dagster에 반영하지 못했습니다. 코드 위치 {location}의 상태를 확인하세요.")

    async def memory_history() -> Sequence[tuple[datetime, int]]:
        url = (settings.kt_ops_prometheus_url or "").strip()
        if not url:
            return []
        async with httpx.AsyncClient(follow_redirects=False, trust_env=False) as client:
            return await read_available_memory(client, url, HOST)

    applier = ScheduleApplier(dagster.common, location=dagster.location, read=read, mark=mark, on_failure=alert)
    return CollectionConsole(
        CATALOG, location=dagster.location, graphql=dagster.common, engine=engine, settings_table=schedule_settings,
        load_tables=collection_loads, applier=applier, audit=audit, resources=resources, host=HOST,
        app_labels=APP_LABELS, memory_history=memory_history,
    ), applier
