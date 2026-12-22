"""여행 UI용 읽기 계약: 누락/빈 응답 구분, 다중 선택, 제공자 호출 금지."""
import asyncio
import pytest

from app.core.time_utils import now_utc
from app.models import FuelStation


@pytest.mark.parametrize("params", [
    {"sources": ""}, {"sources": "a,,b"}, {"sources": "a, "},
    {"sources": ",".join(["a"] * 11)}, {"sources": "x" * 81},
    {"source": "a", "sources": "a,b"}, {"source": "", "sources": "a"},
    {"product_codes": ""}, {"product_codes": "B027,"},
    {"product_codes": ",".join(["B027"] * 6)}, {"product_codes": "x" * 21},
    {"product_code": "B027", "product_codes": "D047"},
])
def test_place_multi_filters_reject_ambiguous_or_unbounded_input(client, params):
    assert client.get("/v1/forest/features/places", params=params).status_code == 422


def test_place_sources_survive_response_limit_and_empty_bounds(client):
    async def seed():
        now = now_utc()
        async with client.app.state.session_factory() as session:
            for number, source in enumerate(["source_one", "source_two"]):
                session.add(FuelStation(source=source, identity_key=f"S{number}", name=f"출처 주유소{number}",
                    address="원천 주소", longitude=127, latitude=37, query_level="sigungu",
                    sido_value="11", sido_name="서울", sigungu_value="11000", sigungu_name="종로구",
                    source_kinds=[], first_seen_at=now, last_seen_at=now))
            await session.commit()
    asyncio.run(seed())
    for extra in ["limit=1", "min_longitude=129&max_longitude=130&min_latitude=35&max_latitude=36"]:
        response = client.get(f"/v1/forest/features/places?kind=fuel_station&{extra}")
        assert response.status_code == 200
        body = response.json()
        assert set(body["available_sources"]) == {"source_one", "source_two"}
        assert len(body["items"]) <= 1
