"""지도와 공항 목록이 읽는 공항 기준정보. 원천 수집 없이 krairport 번들의 이름을 저장한다."""

from collections.abc import Iterable

from krairport import get_airport_or_none
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy import or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import now_utc
from app.models import Airport


async def ensure_airports(session: AsyncSession, codes: Iterable[str]) -> None:
    """설정한 공항 행을 맞춘다. 값이 같으면 `updated_at`도 그대로다(동시 기동에도 안전)."""
    at = now_utc()
    rows = [
        dict(code=airport.code, name_ko=airport.name_korean, name_en=airport.name_english,
             source="incheon" if airport.code == "ICN" else "kac", created_at=at, updated_at=at)
        for airport in map(get_airport_or_none, sorted(set(codes))) if airport is not None
    ]
    if not rows:
        return
    insert = pg_insert if session.get_bind().dialect.name == "postgresql" else sqlite_insert
    statement = insert(Airport).values(rows)
    new = statement.excluded
    await session.execute(statement.on_conflict_do_update(
        index_elements=[Airport.code],
        set_=dict(name_ko=new.name_ko, name_en=new.name_en, source=new.source, updated_at=new.updated_at),
        where=or_(Airport.name_ko != new.name_ko, Airport.name_en.is_distinct_from(new.name_en),
                  Airport.source != new.source),
    ))
