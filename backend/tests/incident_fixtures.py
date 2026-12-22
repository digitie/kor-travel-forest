"""상태 이력과 사건 포인터를 함께 심는 시험 도우미."""

from sqlalchemy import insert

from app.models import HighwayIncident, HighwayIncidentSnapshot


async def seed_incident_history(db, values):
    snapshots = HighwayIncidentSnapshot.__table__
    rows = (await db.execute(insert(snapshots).returning(
        snapshots.c.id, snapshots.c.source, snapshots.c.identity_key, snapshots.c.route_no,
        snapshots.c.observed_at, snapshots.c.collected_at,
    ), values)).all()
    events = {}
    for row in sorted(rows, key=lambda row: (row.observed_at, row.id)):
        key = (row.source, row.identity_key)
        event = events.setdefault(key, dict(
            source=row.source, identity_key=row.identity_key,
            first_seen_at=row.observed_at, last_seen_at=row.collected_at,
        ))
        event.update(route_no=row.route_no, latest_snapshot_id=row.id,
                     last_seen_at=max(event["last_seen_at"], row.collected_at))
    await db.execute(insert(HighwayIncident.__table__), list(events.values()))
