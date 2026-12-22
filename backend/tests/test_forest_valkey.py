"""전용 저장소의 실패 격리와 자료 노출 경계. 외부 서버를 사용하지 않는다."""

import asyncio
from unittest.mock import AsyncMock

import pytest
from pydantic import SecretStr

from app.services import forest_valkey as vk


class Memory:
    def __init__(self):
        self.data = {}
        self.commands = []
        self.calls = 0

    def pipeline(self, *, transaction):
        assert not transaction
        return self

    async def __aenter__(self):
        self.commands = []
        return self

    async def __aexit__(self, *args):
        pass

    def getrange(self, key, begin, end):
        self.commands.append(self.data.get(key, b"")[begin:end + 1])

    def set(self, key, value, *, ex, nx):
        assert ex == vk.TTL and nx
        self.data.setdefault(key, value)

    async def execute(self):
        self.calls += 1
        return self.commands


async def test_optional_local_only(test_settings):
    assert vk.open_store(test_settings) is None
    test_settings.forest_valkey_password = SecretStr("synthetic")
    for endpoint in ("example.invalid:12304", "127.0.0.1:12304/0?db=1", "127.0.0.1:12305",
                     "other:different@127.0.0.1:12304", ":wrong@127.0.0.1:12304"):
        test_settings.forest_valkey_url = SecretStr("redis://" + endpoint)
        assert vk.open_store(test_settings) is None
    test_settings.forest_valkey_url = SecretStr("redis://127.0.0.1:12304/0")
    store = vk.open_store(test_settings)
    assert store.available
    assert "synthetic" not in repr(test_settings)
    assert "forest_valkey_url" not in test_settings.model_dump()
    assert "forest_valkey_password" not in test_settings.model_dump()
    await store.aclose()


async def test_integrity_expiry_batch_and_size(monkeypatch):
    client = Memory()
    store = vk.Store(client, b"synthetic")
    keys = [store.key("ev", f"station-{i}".encode()) for i in range(vk.BATCH + 1)]
    assert all(b"station" not in key for key in keys)
    await store.write(dict.fromkeys(keys, b"[]"))
    assert len(await store.read(keys)) == len(keys)
    assert client.calls == 4
    client.data[keys[0]] = client.data[keys[1]]
    client.data[keys[2]] += b"x"
    client.data[keys[3]] = b"x" * (vk.MAX_VALUE + 1)
    assert len(await store.read(keys)) == len(keys) - 3
    assert not await store.read(keys * vk.MAX_ROWS)
    assert not await vk.Store(client, b"rotation").read(keys)
    now = vk.time.time()
    monkeypatch.setattr(vk.time, "time", lambda: now + vk.TTL)
    assert not await store.read(keys)


async def test_outage_and_cancellation():
    client = Memory()
    client.execute = AsyncMock(side_effect=TimeoutError)
    store = vk.Store(client, b"fixture")
    assert not await store.read([b"a"])
    await store.write({b"a": b"[]"})
    assert not store.available and client.execute.await_count == 1
    store = vk.Store(client, b"fixture")
    await store.write({b"a": b"[]"})
    assert not store.available
    client.execute.side_effect = asyncio.CancelledError
    with pytest.raises(asyncio.CancelledError):
        await vk.Store(client, b"fixture").read([b"a"])


def test_only_shared_api_receives_connection():
    from test_credential_key_compose import _services

    for key in ("FOREST_VALKEY_URL", "FOREST_VALKEY_PASSWORD"):
        targets = []
        for filename in ("docker-compose.shared.yml", "docker-compose.forest-admin.yml", "docker-compose.forest-public.yml"):
            for role, service in _services(filename).items():
                assert key not in str(service.get("build"))
                if key in service.get("environment", {}):
                    targets.append((filename, role, service["environment"][key]))
        assert targets == [("docker-compose.shared.yml", "backend", "${" + key + ":-}")]


async def test_version_binds_trigger_revision_and_expiry():
    from types import SimpleNamespace

    from app.services.current_projection import price_version

    session = SimpleNamespace(info={"forest_store": vk.Store(Memory(), b"fixture")},
                              bind=SimpleNamespace(dialect=SimpleNamespace(name="postgresql")))
    versions = [(f"places.fuel_{table}", "epoch", 1) for table in ("stations", "latest_prices", "refresh_prices")]
    stamp = (None, (1, 2), ("trigger",), "release", versions, None)
    version = await price_version(session, None, "release", (stamp, "future"))
    assert version and version != await price_version(session, None, "release", (stamp, None))
    versions[1] = ("places.fuel_latest_prices", "epoch", 2)
    assert version != await price_version(session, None, "release", (stamp, "future"))
    versions.pop()
    assert await price_version(session, None, "release", (stamp, "future")) is None


def test_effective_station_prices_use_complete_rows_and_expire(client):
    from datetime import timedelta

    from app.core.time_utils import now_utc
    from app.models import FuelRefreshPrice
    from app.services.current_projection import effective_rows
    from test_fuel_statistics import seed

    async def check():
        async with client.app.state.session_factory.begin() as session:
            at = now_utc()
            await seed(session, at - timedelta(hours=1))
            session.add(FuelRefreshPrice(fuel_station_id=2, product_code="B027", price=1510,
                                         checked_at=at, observed_at=at, expires_at=at + timedelta(minutes=1)))
            await session.flush()
            memory = Memory()
            session.info["forest_store"] = vk.Store(memory, b"fixture")
            rows = await effective_rows(session, [2, 3], at, "first")
            assert [r[2] for r in rows] == [1510, 1800]
            calls = memory.calls
            assert await effective_rows(session, [2], at, "first") == rows[:1]
            assert memory.calls == calls + 1
            expired = await effective_rows(session, [2], at + timedelta(minutes=1), "second")
            assert expired[0][2] == 1600

    client.portal.call(check)


def test_prewarm_covers_every_station_and_checks_writes(client, monkeypatch):
    from datetime import timedelta

    from sqlalchemy import func, select

    from app import warm_stations
    from app.core.time_utils import now_utc
    from app.models import FuelStation
    from app.services.fuel_station_filters import OPINET
    from test_fuel_statistics import seed

    if client.app.state.engine.dialect.name != "postgresql":
        pytest.skip("가격 버전은 PostgreSQL 입력 revision으로만 만든다")
    memory = Memory()
    store = vk.Store(memory, b"fixture")
    monkeypatch.setattr(warm_stations, "PAGE", 1)
    factory = client.app.state.session_factory

    async def prepare():
        async with factory.begin() as session:
            await seed(session, now_utc() - timedelta(hours=1))
            return await session.scalar(select(func.count()).select_from(FuelStation).where(FuelStation.source == OPINET))

    stations = client.portal.call(prepare)
    assert stations > 1
    assert client.portal.call(warm_stations.warm, factory, store, "release") == stations
    assert len(memory.data) >= stations
    memory.data.clear()
    memory.set = lambda *args, **kwargs: None
    with pytest.raises(RuntimeError):
        client.portal.call(warm_stations.warm, factory, store, "release")
