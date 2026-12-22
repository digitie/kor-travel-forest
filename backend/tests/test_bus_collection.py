from __future__ import annotations

import asyncio
from pathlib import Path
from types import SimpleNamespace

from datagokr import TagoBusTerminal
from pydantic import ValidationError
import pytest
from sqlalchemy import func, select

from app.core.config import Settings
from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.models import BusTerminalReference, CollectionRun
from app.services.bus_collection import BusReferenceCollectionService


class _BusProvider:
    def __init__(self, service_type: str) -> None:
        self.service_type = service_type

    async def iter_terminals(self, *, num_of_rows: int, max_pages: int):
        assert (num_of_rows, max_pages) == (100, 100)
        yield TagoBusTerminal(
            terminalId=f"{self.service_type}-terminal",
            terminalNm=f"{self.service_type}-터미널",
            cityName="테스트시",
        )

    async def city_list(self):
        return SimpleNamespace(items=(SimpleNamespace(),))

    async def class_list(self):
        return SimpleNamespace(items=(SimpleNamespace(),))


class _BusClient:
    def __init__(self, **_kwargs: object) -> None:
        self.express_bus = _BusProvider("express")
        self.intercity_bus = _BusProvider("intercity")

    async def __aenter__(self) -> "_BusClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


def test_bus_reference_collection_stores_terminal_reference_only(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'bus-reference.sqlite3'}",
        seed_sample_data=False,
        enable_scheduler=False,
        bus_reference_collection_enabled=True,
        data_go_kr_service_key="test-key",
    )
    engine, session_factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        service = BusReferenceCollectionService(settings, client_factory=_BusClient)
        async with session_factory() as session:
            first = await service.collect(session)
        async with session_factory() as session:
            second = await service.collect(session)
        async with session_factory() as session:
            assert await session.scalar(select(func.count()).select_from(BusTerminalReference)) == 2
            assert await session.scalar(select(func.count()).select_from(CollectionRun)) == 1
        assert first["status"] == "success"
        assert first["express_terminal_count"] == 1
        assert first["intercity_terminal_count"] == 1
        assert second == {"status": "skipped", "reason": "TAGO bus reference is not due for 72 hours"}
        await engine.dispose()

    asyncio.run(run())


@pytest.mark.parametrize("location_source,provenance", [
    ("vworld_place", "_vworld_place"), ("kakao_place", "_kakao_place"),
])
def test_bus_reference_upsert_keeps_verified_location_only_for_unchanged_identity(
    tmp_path: Path, location_source: str, provenance: str,
) -> None:
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'bus-location.sqlite3'}",
                        seed_sample_data=False)
    engine, factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        now = now_utc()
        async with factory() as session:
            session.add(BusTerminalReference(source="data_go_kr_tago", service_type="intercity",
                terminal_id="B1", terminal_name="강릉", city_name="강원도", latitude=37.75,
                longitude=128.88, location_source=location_source, first_seen_at=now,
                last_seen_at=now, raw_item_json={provenance: {"title": "강릉시외버스터미널"}}))
            await session.commit()
            service = BusReferenceCollectionService(settings)
            await service._upsert_terminal(session, "intercity", TagoBusTerminal(
                terminalId="B1", terminalNm="강릉", cityName="강원도"), now)
            await session.commit()
            row = await session.scalar(select(BusTerminalReference).where(BusTerminalReference.terminal_id == "B1"))
            assert (row.latitude, row.location_source) == (37.75, location_source)
            assert row.raw_item_json[provenance]["title"] == "강릉시외버스터미널"
            await service._upsert_terminal(session, "intercity", TagoBusTerminal(
                terminalId="B1", terminalNm="새강릉", cityName="강원도"), now)
            await session.commit()
            assert (row.latitude, row.longitude, row.location_source) == (None, None, None)
            assert provenance not in row.raw_item_json
        await engine.dispose()

    asyncio.run(run())


def test_postgres_bus_reference_lease_uses_dedicated_connection() -> None:
    class LockConnection:
        def __init__(self) -> None:
            self.statements: list[str] = []

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def scalar(self, statement):
            self.statements.append(str(statement))
            return True

    async def run() -> None:
        connection = LockConnection()
        session = SimpleNamespace(
            bind=SimpleNamespace(dialect=SimpleNamespace(name="postgresql"), connect=lambda: connection)
        )
        service = BusReferenceCollectionService(Settings())

        async with service._postgres_collection_lease(session) as acquired:
            assert acquired is True
            assert len(connection.statements) == 1

        assert len(connection.statements) == 2
        assert "pg_try_advisory_lock" in connection.statements[0]
        assert "pg_advisory_unlock" in connection.statements[1]

    asyncio.run(run())


def test_bus_timetable_cache_covers_provider_protection_interval() -> None:
    assert Settings().bus_timetable_cache_seconds == Settings().bus_timetable_min_interval_seconds == 900

    with pytest.raises(ValidationError, match="BUS_TIMETABLE_CACHE_SECONDS"):
        Settings(bus_timetable_cache_seconds=300, bus_timetable_min_interval_seconds=301)


class _LenientBusProvider(_BusProvider):
    """Map 엄격 identity가 거절하는 행 — 이름 없음·id 없음·중복 id."""

    async def iter_terminals(self, *, num_of_rows: int, max_pages: int):
        assert (num_of_rows, max_pages) == (100, 100)
        yield TagoBusTerminal(terminalId=f"{self.service_type}-1", terminalNm="옛 이름", cityName="테스트시")
        yield TagoBusTerminal(terminalId=f"{self.service_type}-2", cityName="테스트시")
        yield TagoBusTerminal(terminalNm="코드 없는 터미널", cityName="테스트시")
        yield TagoBusTerminal(terminalId=f"{self.service_type}-1", terminalNm="새 이름", cityName="테스트시")


class _LenientBusClient(_BusClient):
    def __init__(self, **_kwargs: object) -> None:
        self.express_bus = _LenientBusProvider("express")
        self.intercity_bus = _LenientBusProvider("intercity")


def test_flag_off_bus_reference_keeps_pre_map_lenient_terminal_rows(tmp_path: Path) -> None:
    """엄격 identity는 Map membership(플래그 ON)용이다. 플래그 OFF는 id 없는 항목만 건너뛴다."""
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'bus-lenient.sqlite3'}",
        seed_sample_data=False,
        enable_scheduler=False,
        bus_reference_collection_enabled=True,
        data_go_kr_service_key="test-key",
        forest_map_current_enabled=False,
    )
    engine, session_factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        service = BusReferenceCollectionService(settings, client_factory=_LenientBusClient)
        async with session_factory() as session:
            result = await service.collect(session)
        async with session_factory() as session:
            rows = (await session.scalars(select(BusTerminalReference).order_by(
                BusTerminalReference.service_type, BusTerminalReference.terminal_id))).all()
            run_row = await session.scalar(select(CollectionRun))
        assert result["status"] == "success" and run_row.status == "success"
        assert [(row.service_type, row.terminal_id, row.terminal_name) for row in rows] == [
            ("express", "express-1", "새 이름"), ("express", "express-2", None),
            ("intercity", "intercity-1", "새 이름"), ("intercity", "intercity-2", None),
        ]
        await engine.dispose()

    asyncio.run(run())


class _FailingBusProvider:
    async def iter_terminals(self, **_kwargs: object):
        raise RuntimeError("TAGO unavailable")
        yield None


class _FailingBusClient:
    def __init__(self, **_kwargs: object) -> None:
        self.express_bus = _FailingBusProvider()
        self.intercity_bus = _FailingBusProvider()

    async def __aenter__(self) -> "_FailingBusClient":
        return self

    async def __aexit__(self, *_args: object) -> None:
        return None


def test_failed_bus_reference_collection_preserves_failure_reason(tmp_path: Path) -> None:
    settings = Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'bus-reference.sqlite3'}",
        seed_sample_data=False,
        enable_scheduler=False,
        bus_reference_collection_enabled=True,
        data_go_kr_service_key="test-key",
    )
    engine, session_factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        service = BusReferenceCollectionService(settings, client_factory=_FailingBusClient)
        async with session_factory() as session:
            with pytest.raises(RuntimeError, match="TAGO unavailable"):
                await service.collect(session)
        async with session_factory() as session:
            failed = await session.scalar(select(CollectionRun))
        assert failed is not None
        assert failed.status == "failed"
        assert failed.error_message == "RuntimeError"
        await engine.dispose()

    asyncio.run(run())
