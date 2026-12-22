from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from krex import RestArea
from sqlalchemy import func, select

from app.core.config import Settings
from app.db.session import create_engine_and_session_factory, init_database
from app.models import CollectionRun, RestAreaReference
from app.services.rest_area_collection import RestAreaCollectionService


def _settings(tmp_path: Path, **values: object) -> Settings:
    defaults: dict[str, object] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'rest-area.sqlite3'}",
        "seed_sample_data": False,
        "enable_scheduler": False,
        "rest_area_collection_enabled": True,
        "data_go_kr_service_key": "test-key",
    }
    return Settings(
        **(defaults | values),
    )


def _rest_area() -> RestArea:
    return RestArea(
        name="테스트휴게소",
        route_name="테스트고속도로",
        direction="서울방향",
        lat=37.5,
        lon=127.1,
        has_gas_station=True,
        has_lpg_station=False,
        has_ev_charger=True,
        phone_number="02-0000-0000",
        reference_date=date(2026, 9, 1),
        raw={"restAreaNm": "테스트휴게소"},
    )


def test_rest_area_collection_upserts_saved_map_reference_without_duplicate_places(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    engine, session_factory = create_engine_and_session_factory(settings.database_url)

    async def fetch(**_kwargs):
        return SimpleNamespace(items=(_rest_area(),), total_count=1)

    async def close():
        pass

    def client_factory(**_kwargs):
        return SimpleNamespace(restarea=SimpleNamespace(list_all=fetch), aclose=close)

    async def run() -> None:
        await init_database(engine)
        service = RestAreaCollectionService(settings, client_factory=client_factory)
        async with session_factory() as session:
            first = await service.collect_references(session)
        async with session_factory() as session:
            second = await service.collect_references(session)
        async with session_factory() as session:
            row = await session.scalar(select(RestAreaReference))
            assert row is not None
            assert (row.name, row.route_name, row.direction, row.latitude, row.longitude) == (
                "테스트휴게소", "테스트고속도로", "서울방향", 37.5, 127.1
            )
            assert await session.scalar(select(func.count()).select_from(CollectionRun)) == 2
        quality = {"field_completeness_status": "ok", "field_completeness_degraded": []}
        assert first == {"status": "success", "run_id": 1, "received": 1, "stored": 1, **quality}
        assert second == {"status": "success", "run_id": 2, "received": 1, "stored": 1, **quality}
        await engine.dispose()

    asyncio.run(run())


def test_rest_area_collection_is_disabled_without_explicit_setting(tmp_path: Path) -> None:
    settings = _settings(tmp_path, rest_area_collection_enabled=False)
    engine, session_factory = create_engine_and_session_factory(settings.database_url)

    async def run() -> None:
        await init_database(engine)
        async with session_factory() as session:
            assert (await RestAreaCollectionService(settings).collect_references(session))["status"] == "skipped"
        await engine.dispose()

    asyncio.run(run())


def test_rest_area_fuel_prices_outside_storable_range_are_stored_as_missing(tmp_path: Path, caplog) -> None:
    """저장 경계 검사(PR #302): 정수가 아니거나 1억 이상인 휴게소 가격은 미제공(null)으로 둔다. 0·음수는 예전처럼 그대로다.

    예전에는 2^31 이상이면 수집 transaction이, 1억 이상이면 통계 공개 transaction이 실패했다."""
    from datetime import datetime, timezone

    from app.models import RestAreaFuelPrice
    from app.services.fuel_statistics import STATISTICS_PRICE_LIMIT

    settings = _settings(tmp_path)
    engine, session_factory = create_engine_and_session_factory(settings.database_url)
    stamp = datetime(2026, 11, 27, 3, tzinfo=timezone.utc)

    def item(code: str, gasoline, diesel, lpg):
        return SimpleNamespace(service_area_code=code, service_area_code2=None, service_area_name=code, route_code="0010",
            route_name="경부선", direction="상행", oil_company=None, has_lpg=lpg is not None, phone_number=None, address=None,
            gasoline_price=gasoline, diesel_price=diesel, lpg_price=lpg, raw={"code": code, "gasoline": gasoline})

    async def run() -> None:
        await init_database(engine)
        service = RestAreaCollectionService(settings)
        async with session_factory() as session:
            stored = await service._store_fuel_prices(session, (
                item("A", 1700, STATISTICS_PRICE_LIMIT - 1, None),
                item("B", STATISTICS_PRICE_LIMIT, 2**31, 0),
                item("C", -5, True, 1100),
                item("D", -(2**31) - 1, -(2**31), None),
            ), stamp)
            await session.commit()
            rows = {row.service_area_code: (row.gasoline_price, row.diesel_price, row.lpg_price, row.raw_item_json["gasoline"])
                    for row in await session.scalars(select(RestAreaFuelPrice))}
        assert stored == 4
        assert rows == {"A": (1700, STATISTICS_PRICE_LIMIT - 1, None, 1700),
                        "B": (None, None, 0, STATISTICS_PRICE_LIMIT),
                        "C": (-5, None, 1100, -5),
                        "D": (None, -(2**31), None, -(2**31) - 1)}
        await engine.dispose()

    with caplog.at_level("WARNING", logger="app.services.rest_area_collection"):
        asyncio.run(run())
    messages = [record.getMessage() for record in caplog.records]
    assert sum("rest_area_fuel_price_out_of_range" in message for message in messages) == 1
    assert any("rest_area_fuel_prices_out_of_range count=4" in message for message in messages)


def _areas(count: int, *, route: str | None = "경부선", direction: str | None = "서울방향") -> list[RestArea]:
    return [RestArea(
        name=f"휴게소{index:03d}", route_name=route, direction=direction, lat=37.0 + index / 1000, lon=127.0,
        has_gas_station=True, has_lpg_station=False, has_ev_charger=True, phone_number=None,
        reference_date=date(2026, 12, 1), raw={"restAreaNm": f"휴게소{index:03d}"},
    ) for index in range(count)]


def _guarded_runner(tmp_path: Path, **settings_values: object):
    """같은 DB에 휴게소 기준정보 수집을 거듭 돌린다. `run(items)`는 결과(또는 예외), `current()`는 지도 현재 세대."""
    from app.models import ForestCollectionState
    from app.services.rest_area_collection import REST_AREA_SOURCE

    settings = _settings(tmp_path, **settings_values)
    engine, session_factory = create_engine_and_session_factory(settings.database_url)
    holder: dict[str, list[RestArea]] = {"items": []}

    async def fetch(**_kwargs):
        return SimpleNamespace(items=tuple(holder["items"]), total_count=len(holder["items"]))

    async def close():
        pass

    service = RestAreaCollectionService(settings, client_factory=lambda **_: SimpleNamespace(
        restarea=SimpleNamespace(list_all=fetch), aclose=close))
    asyncio.run(init_database(engine))

    def run(items: list[RestArea]):
        holder["items"] = items

        async def go():
            async with session_factory() as session:
                return await service.collect_references(session)
        return asyncio.run(go())

    def current() -> set[str]:
        async def go():
            async with session_factory() as session:
                generation = select(ForestCollectionState.last_success_at).where(
                    ForestCollectionState.source == REST_AREA_SOURCE).scalar_subquery()
                return set((await session.scalars(select(RestAreaReference.identity_key).where(
                    RestAreaReference.last_seen_at == generation))).all())
        return asyncio.run(go())

    def age_last_success(hours: int) -> None:
        from datetime import timedelta

        async def go():
            async with session_factory() as session:
                state = await session.scalar(select(ForestCollectionState).where(
                    ForestCollectionState.source == REST_AREA_SOURCE))
                state.last_success_at = state.last_success_at - timedelta(hours=hours)
                await session.execute(RestAreaReference.__table__.update().values(
                    last_seen_at=state.last_success_at))
                await session.commit()
        asyncio.run(go())

    def age_refusals(hours: int) -> None:
        from datetime import timedelta

        async def go():
            async with session_factory() as session:
                for row in (await session.scalars(select(CollectionRun).where(CollectionRun.status == "failed"))).all():
                    row.started_at = row.started_at - timedelta(hours=hours)
                await session.commit()
        asyncio.run(go())

    def state_error() -> str | None:
        async def go():
            async with session_factory() as session:
                return await session.scalar(select(ForestCollectionState.last_error).where(
                    ForestCollectionState.source == REST_AREA_SOURCE))
        return asyncio.run(go())

    def error_code() -> str | None:
        from app.services.provider_status import provider_status

        async def go():
            async with session_factory() as session:
                response = await provider_status(session, settings)
            return {item.source: item for item in response.items}[REST_AREA_SOURCE].error_code
        return asyncio.run(go())

    return SimpleNamespace(run=run, current=current, age_last_success=age_last_success, age_refusals=age_refusals,
                           state_error=state_error, error_code=error_code, close=lambda: asyncio.run(engine.dispose()))


def test_a_shrunk_reference_set_fails_and_keeps_the_map_generation(tmp_path: Path) -> None:
    """지도는 마지막 성공 세대만 보이므로, 크게 줄어든 성공 실행 하나가 지도 휴게소를 줄이면 안 된다."""
    import pytest
    from app.services.rest_area_collection import ShrunkRestAreaReferenceCollectionError

    runner = _guarded_runner(tmp_path)
    try:
        assert runner.run(_areas(60))["stored"] == 60
        with pytest.raises(ShrunkRestAreaReferenceCollectionError):
            runner.run(_areas(53))  # 88% < 90%
        assert len(runner.current()) == 60
        assert runner.run(_areas(54))["stored"] == 54  # 90%는 받는다
        assert len(runner.current()) == 54
    finally:
        runner.close()


def test_the_reference_shrink_guard_releases_36_hours_after_the_first_refusal(tmp_path: Path) -> None:
    """해제 시계는 마지막 성공이 아니라 첫 거부다. 며칠 장애 뒤 처음 온 축소 배치도 일단 거부한다."""
    import pytest
    from app.services.rest_area_collection import ShrunkRestAreaReferenceCollectionError

    runner = _guarded_runner(tmp_path)
    try:
        runner.run(_areas(60))
        runner.age_last_success(24 * 5)  # 무관한 5일 장애
        with pytest.raises(ShrunkRestAreaReferenceCollectionError):
            runner.run(_areas(20))
        assert len(runner.current()) == 60
        error = runner.state_error()
        assert error.startswith("ShrunkRestAreaReferenceCollectionError: krex_rest_area: 20 < 90% of previous 60")
        assert runner.error_code() == "rest_area_shrink_refused"
        runner.age_refusals(35)
        with pytest.raises(ShrunkRestAreaReferenceCollectionError):
            runner.run(_areas(20))  # 첫 거부에서 35시간 — 아직
        runner.age_refusals(2)  # 첫 거부에서 37시간
        assert runner.run(_areas(20))["stored"] == 20
        assert len(runner.current()) == 20
    finally:
        runner.close()


def test_an_empty_batch_is_an_empty_collection_not_a_guard_refusal(tmp_path: Path) -> None:
    """이름 필드가 사라져 전부 버려지면(빈 배치) 기존 EmptyRestAreaCollectionError — "붕괴 0/0"이나 축소가 아니다."""
    import pytest
    from app.services.rest_area_collection import (
        CollapsedRestAreaIdentityError,
        EmptyRestAreaCollectionError,
        ShrunkRestAreaReferenceCollectionError,
    )

    runner = _guarded_runner(tmp_path)
    try:
        runner.run(_areas(60))
        nameless = [area.model_copy(update={"name": ""}) if hasattr(area, "model_copy") else area for area in _areas(60)]
        with pytest.raises(EmptyRestAreaCollectionError) as raised:
            runner.run(nameless)
        assert not isinstance(raised.value, (ShrunkRestAreaReferenceCollectionError, CollapsedRestAreaIdentityError))
        assert len(runner.current()) == 60
    finally:
        runner.close()


def test_collapsed_identity_fields_are_refused_until_acknowledged(tmp_path: Path) -> None:
    """2026-12 사고 재현: 노선·방향이 전부 null로 오면 모든 휴게소가 `이름::::`로 다시 생긴다 — 저장하지 않는다."""
    import pytest
    from app.services.rest_area_collection import CollapsedRestAreaIdentityError

    runner = _guarded_runner(tmp_path)
    try:
        runner.run(_areas(60))
        before = runner.current()
        with pytest.raises(CollapsedRestAreaIdentityError, match="route_name"):
            runner.run(_areas(60, route=None, direction=None))
        assert runner.current() == before
        # 실행 기록에 건수와 확인 키가 남는다(운영 화면 rest_area_identity_collapsed).
        assert "krex_rest_area:route_name" in runner.state_error()
        assert "filled 0/60 (previous 60/60)" in runner.state_error()
        assert runner.error_code() == "rest_area_identity_collapsed"
        # 시간으로 풀리지 않는다.
        runner.age_last_success(37)
        with pytest.raises(CollapsedRestAreaIdentityError):
            runner.run(_areas(60, route=None, direction=None))
    finally:
        runner.close()
    (tmp_path / "ack").mkdir()
    acknowledged = _guarded_runner(tmp_path / "ack", collection_field_completeness_acknowledged_csv=(
        "krex_rest_area:route_name,krex_rest_area:direction"))
    try:
        acknowledged.run(_areas(60))
        assert acknowledged.run(_areas(60, route=None, direction=None))["stored"] == 60
        assert all(key.endswith("::::") for key in acknowledged.current())
    finally:
        acknowledged.close()


def test_recovered_identity_fields_replace_the_collapsed_generation(tmp_path: Path) -> None:
    """반대 방향(사고 수정 배포: null → 채움)은 막지 않는다."""
    runner = _guarded_runner(tmp_path)
    try:
        runner.run(_areas(60, route=None, direction=None))
        assert runner.run(_areas(60))["stored"] == 60
        assert all(key.endswith("::경부선::서울방향") for key in runner.current())
    finally:
        runner.close()
