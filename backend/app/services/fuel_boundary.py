"""오피넷 지역 식별자와 법정 코드를 구분해 선택한 시군구만 표시한다."""
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from vworld import VworldClient
from vworld.exceptions import VworldAuthError, VworldError

from app.models import FuelStation
from app.services.fuel_station_filters import OPINET, sido_display_name


async def selected_boundary(
    session: AsyncSession, key: str | None, sido: str, sigungu: str,
) -> dict | None:
    if not key or not sido.strip() or not sigungu.strip():
        return None
    station = FuelStation
    row = (await session.execute(
        select(station.longitude, station.latitude, station.sido_name, station.sigungu_name)
        .where(station.source == OPINET, station.sido_value == sido, station.sigungu_value == sigungu,
               station.longitude.between(124, 132), station.latitude.between(32, 39.5))
        .order_by(station.id).limit(1)
    )).first()
    if row is None:
        return None
    try:
        async with VworldClient(api_key=key, timeout=3, max_retries=0) as client:
            address = await client.get_address((row.longitude, row.latitude), type="parcel")
            results = address["response"]["result"]
            if len(results) != 1:
                return None
            region = results[0]["structure"]
            province = sido_display_name(sido, row.sido_name)
            if sido_display_name(region["level1"], None) != sido_display_name(province, None):
                return None
            if region["level2"].replace(" ", "") != row.sigungu_name.replace(" ", ""):
                return None
            legal = region["level4LC"]
            if not isinstance(legal, str) or not re.fullmatch(r"[0-9]{10}", legal):
                return None
            code = legal[:5]
            # 동일 키도 VWorld 경로별로 인증 결과가 달라지는 경우가 있다.
            try:
                collection = await client.get_admin_boundaries("sigg", codes=[code], source="data-api")
            except VworldAuthError:
                collection = await client.get_admin_boundaries("sigg", codes=[code], source="ogc")
            features = collection["features"]
            if len(features) != 1 or features[0]["properties"]["__vworld_code"] != code:
                return None
            return {"code": code, "data": collection}
    except (VworldError, KeyError, TypeError, AttributeError):
        return None
