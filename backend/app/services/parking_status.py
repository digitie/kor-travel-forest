"""주차장별 마지막 관측(현재 상태). 공개 `/v1/parking/current`와 공항 상세 service export가 같은 조회를 쓴다."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.time_utils import serialize_utc
from app.models import Airport, ParkingLot, ParkingSnapshot
from app.schemas import ParkingStatus
from app.services.analytics import classify_status_level


async def latest_parking_statuses(session: AsyncSession, airport_id: int | None = None) -> list[ParkingStatus]:
    """주차장마다 가장 늦은 관측 1행. `airport_id`를 주면 그 공항만, 공항 코드·잔여면 순이다."""
    latest_snapshot_id = (
        select(ParkingSnapshot.id)
        .where(
            ParkingSnapshot.airport_id == ParkingLot.airport_id,
            ParkingSnapshot.parking_lot_id == ParkingLot.id,
        )
        .order_by(ParkingSnapshot.observed_at.desc(), ParkingSnapshot.id.desc())
        .limit(1)
        .correlate(ParkingLot)
        .scalar_subquery()
    )
    query = (
        select(ParkingSnapshot, ParkingLot, Airport)
        .select_from(ParkingLot)
        .join(Airport, Airport.id == ParkingLot.airport_id)
        .join(ParkingSnapshot, ParkingSnapshot.id == latest_snapshot_id)
        .order_by(ParkingLot.id)
    )
    if airport_id is not None:
        query = query.where(ParkingLot.airport_id == airport_id)

    rows = (await session.execute(query)).all()
    items = [
        ParkingStatus(
            airport_code=airport.code,
            airport_name=airport.name_ko,
            parking_lot_id=lot.id,
            parking_lot_name=lot.name,
            terminal=lot.terminal,
            category=lot.category,
            observed_at=serialize_utc(snapshot.observed_at),
            collected_at=serialize_utc(snapshot.collected_at),
            occupied_spaces=snapshot.occupied_spaces,
            total_spaces=snapshot.total_spaces,
            available_spaces=snapshot.available_spaces,
            congestion_label=snapshot.congestion_label,
            congestion_ratio=snapshot.congestion_ratio,
            status_level=classify_status_level(snapshot.available_spaces, snapshot.total_spaces),
        )
        for snapshot, lot, airport in rows
    ]
    items.sort(key=lambda item: (item.airport_code, item.available_spaces))
    return items
