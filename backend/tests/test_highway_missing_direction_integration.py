import asyncio

import httpx
from app.core.config import Settings
from app.core.time_utils import now_utc
from app.db.session import create_engine_and_session_factory, init_database
from app.models import CollectionRun, HighwayTrafficSnapshot
from app.services.forest_collection import (
    TRAFFIC_SOURCE,
    LiveForestProvider,
    ForestCollectionService,
)
from sqlalchemy import select


def test_real_sdk_blank_direction_keeps_all_rows_through_storage(tmp_path, monkeypatch):
    raw = {"code": "SUCCESS", "count": 2, "list": [
        # 실제 trafficAmountByRealtime 행은 routeNo·routeName·conzoneName을 늘 싣는다(krex live-sample 2026-09-19).
        # krex 형식 변경 감지(c5b31609)는 이 키가 모든 행에서 빠지면 drift로 막는다.
        {"conzoneId": "6000CZS050", "conzoneName": "가상IC-가상JC", "routeNo": "6000", "routeName": "가상선",
         "vdsId": "6000VDS01230", "updownTypeCode": " ",
         "grade": "0", "stdDate": "20261115", "stdHour": "0729", "speed": "-1"},
        {"conzoneId": "0010CZE010", "conzoneName": "구서IC-영락IC", "routeNo": "0010", "routeName": "경부선",
         "vdsId": "0010VDE00100", "updownTypeCode": "E",
         "grade": "1", "stdDate": "20261115", "stdHour": "0729", "speed": "90"},
    ]}
    calls = []
    def upstream(request):
        calls.append(request.url.path)
        return httpx.Response(200, json=raw)
    factory = httpx.AsyncClient
    class MockClient(factory):
        def __init__(self, **kwargs):
            super().__init__(transport=httpx.MockTransport(upstream), **kwargs)
    monkeypatch.setattr(httpx, "AsyncClient", MockClient)
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.sqlite'}",
                        kex_ex_api_key="fixture", opinet_browser_enabled=False,
                        forest_collection_enabled=True, enable_scheduler=False)

    async def run():
        provider = LiveForestProvider(settings)
        engine, sessions = create_engine_and_session_factory(settings.database_url)
        try:
            await init_database(engine)
            payload = await provider.collect_highway(sources=(TRAFFIC_SOURCE,))
            assert TRAFFIC_SOURCE in payload.complete_sources
            assert isinstance(payload.traffic, tuple) and len(payload.traffic) == 2
            service = ForestCollectionService(settings, provider)
            async with sessions() as session:
                collection_run = CollectionRun(started_at=now_utc(), status="running", trigger="test")
                session.add(collection_run)
                await session.flush()
                stored = await service._store_traffic(session, collection_run.id, payload.traffic)
                await session.commit()
                rows = (await session.scalars(select(HighwayTrafficSnapshot).order_by(HighwayTrafficSnapshot.id))).all()
                assert stored == len(rows) == 2
                assert rows[0].direction is None and rows[0].speed is None
                assert rows[1].speed == 90
                assert all(row.collection_run_id == collection_run.id for row in rows)
        finally:
            await provider.aclose()
            await engine.dispose()
    asyncio.run(run())
    assert calls == ["/openapi/odtraffic/trafficAmountByRealtime"]
