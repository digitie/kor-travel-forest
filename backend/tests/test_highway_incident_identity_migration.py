"""0066의 PostgreSQL 데이터 이관과 Python identity 식을 검증한다."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import sqlalchemy as sa
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from krex import Incident

from app.models import HighwayIncident, HighwayIncidentSnapshot
from app.services.highway_incidents import current_incidents
from app.services.forest_collection import INCIDENT_SOURCE, _incident_identity

REVISION = "0066_highway_incident_identity"
IDENTITY_FIELDS = (
    "occurred_date", "occurred_time", "route_no", "direction", "incident_type_code", "point_name", "message",
)


def _migration():
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parents[1] / "alembic"))
    return ScriptDirectory.from_config(config).get_revision(REVISION).module


@pytest.mark.parametrize("changes", [
    {},
    {"direction": None, "incident_type_code": ""},
    {"occurred_date": None},
    {"occurred_time": ""},
    {"route_no": None, "point_name": None},
    dict.fromkeys(IDENTITY_FIELDS),
])
def test_incident_identity_matches_postgres(client, changes):
    if client.app.state.engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL identity SQL 검증")

    async def check():
        item = Incident(occurred_date="2026.12.12", occurred_time="21:00:56", route_no="1100",
                        direction="성남방향", incident_type_code="22", point_name="시험 지점",
                        message="안개 | 속도 주의", incident_type=None, route_name=None,
                        process_status=None, process_status_code=None, latitude=None,
                        longitude=None, congestion_length=None, series_no=None, raw={}).model_copy(update=changes)
        columns = ", ".join(f"CAST(:{name} AS text) AS {name}" for name in IDENTITY_FIELDS)
        query = sa.text(f"SELECT {_migration().IDENTITY_SQL} FROM (SELECT {columns}) AS fixture")
        async with client.app.state.engine.connect() as connection:
            actual = await connection.scalar(query, {name: getattr(item, name) for name in IDENTITY_FIELDS})
        assert actual == _incident_identity(item)

    client.portal.call(check)


def test_migration_coalesces_legacy_rows_and_preserves_ids_and_latest_seen(client):
    engine = client.app.state.engine
    if engine.dialect.name != "postgresql":
        pytest.skip("PostgreSQL 0066 이관 검증")
    base = datetime(2026, 12, 12, tzinfo=UTC)
    migration = _migration()
    snapshots = HighwayIncidentSnapshot.__table__
    incidents = HighwayIncident.__table__

    def at(minutes):
        return base + timedelta(minutes=minutes)

    def step(connection, action):
        with Operations.context(MigrationContext.configure(connection)):
            action()

    async def check():
        async with engine.connect() as connection:
            # 전용 시험 DB에서만 직전 스키마를 만들고 모든 변경을 rollback한다.
            transaction = await connection.begin()
            try:
                await connection.run_sync(step, migration.downgrade)
                ids = []
                for series, observed, collected, message in (
                    (1, 0, 1, "A"), (9, 0, 0, "중복"), (3, 2, 3, "A"),
                    (4, 4, 5, "B"), (5, 6, 8, "B"), (6, 9, 10, "A"),
                    # 다른 순번의 같은 사건·관측. 최신 확인을 살리고 동률이면 작은 ID를 택한다.
                    (7, 9, 12, "재확인"), (8, 9, 12, "동률 중복"),
                ):
                    ids.append(await connection.scalar(sa.insert(snapshots).values(
                        source=INCIDENT_SOURCE, identity_key=f"series:{series}", series_no=series,
                        occurred_date="2026.12.12", occurred_time="21:00:56", route_no="1100",
                        direction="성남방향", incident_type_code="22", message=message,
                        observed_at=at(observed), collected_at=at(collected), raw_item_json={"raw": {"seriesNM": series}},
                    ).returning(snapshots.c.id)))
                await connection.run_sync(step, migration.upgrade)

                key = "acc:2026.12.12 21:00:56|1100|성남방향|22"
                # 활성 export가 쓰는 마지막 성공 수집 하한으로 조회한다.
                active = (await connection.execute(current_incidents(
                    ("id", "identity_key", "message", "collected_at"), since=at(12),
                ).where(HighwayIncident.source == INCIDENT_SOURCE))).all()
                assert active == [(ids[6], key, "재확인", at(12))]
                state_rows = (await connection.execute(
                    sa.select(snapshots).order_by(snapshots.c.observed_at)
                )).all()
                assert [(row.id, row.identity_key, row.collected_at, row.message) for row in state_rows] == [
                    (ids[0], key, at(3), "A"), (ids[3], key, at(8), "B"), (ids[6], key, at(12), "재확인"),
                ]
                assert [row.series_no for row in state_rows] == [1, 4, 7]
                assert state_rows[-1].raw_item_json == {"raw": {"seriesNM": 7}}
                incident = (await connection.execute(sa.select(incidents))).one()
                assert (incident.identity_key, incident.latest_snapshot_id) == (key, ids[6])
                assert (incident.first_seen_at, incident.last_seen_at) == (at(0), at(12))
                next_id = await connection.scalar(sa.insert(snapshots).values(
                    source=INCIDENT_SOURCE, identity_key="next", observed_at=at(13), collected_at=at(13),
                ).returning(snapshots.c.id))
                assert next_id > ids[-1]
            finally:
                await transaction.rollback()

    client.portal.call(check)
