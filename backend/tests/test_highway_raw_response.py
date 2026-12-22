"""고속도로 관측 행에는 항목 원본(`raw_item_json`)을 두지 않는다. 원본은 실행마다 `raw_api_responses` 응답 본문에 남는다."""
import json
from datetime import timedelta

import sqlalchemy as sa
from app.core.time_utils import now_utc
from app.models import HighwayTrafficSnapshot, RawApiResponse
from app.services.forest_collection import TRAFFIC_SOURCE, ForestCollectionService
from sqlalchemy import select
from test_traffic_current import _execute, _flow, replace
from test_traffic_statistics_split import ScriptedTrafficProvider, _iso

def test_model_has_no_item_raw_column():
    assert "raw_item_json" not in HighwayTrafficSnapshot.__table__.c


def test_collection_keeps_every_item_raw_in_the_run_response_body(test_settings):
    """관측 행에는 원본이 없고, 같은 실행의 원본 응답 본문(`items`)에 저장한 관측마다 원천 항목이 그대로 있다."""
    test_settings.forest_collection_enabled = True

    async def check(factory, engine):
        provider = ScriptedTrafficProvider()
        service = ForestCollectionService(test_settings, provider)
        base = await _flow()
        now = now_utc()
        provider.items = tuple(
            replace(base, conzone_id=f"z{index}", updated_at=_iso(now - timedelta(minutes=2)), speed=float(40 + index),
                    raw={"conzoneId": f"z{index}", "extra": index})
            for index in range(3)
        )
        async with factory() as session:
            result = await service.collect(session, trigger="test", scope="highway")
        assert result["status"] == "success"
        async with factory() as session:
            rows = (await session.scalars(select(HighwayTrafficSnapshot))).all()
            assert {row.conzone_id for row in rows} == {"z0", "z1", "z2"}
            run_ids = {row.collection_run_id for row in rows}
            assert len(run_ids) == 1
            bodies = (await session.scalars(select(RawApiResponse.body_text).where(
                RawApiResponse.collection_run_id == run_ids.pop(), RawApiResponse.source == TRAFFIC_SOURCE))).all()
            assert len(bodies) == 1
            items = {item["conzone_id"]: item for item in json.loads(bodies[0])["items"]}
            assert set(items) == {"z0", "z1", "z2"}
            assert all(items[f"z{index}"]["raw"] == {"conzoneId": f"z{index}", "extra": index} for index in range(3))
        if engine.dialect.name == "postgresql":
            async with engine.connect() as connection:
                assert await connection.scalar(sa.text(
                    "SELECT count(*) FROM information_schema.columns WHERE table_name = 'highway_traffic_snapshots' "
                    "AND column_name = 'raw_item_json'")) == 0

    _execute(test_settings, check)
