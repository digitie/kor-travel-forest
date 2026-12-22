"""주차장·전기차 충전소 기능의 표와 전용 trigger 함수를 지운다."""

import sqlalchemy as sa

from alembic import op

revision = "0073_drop_parking_ev"
down_revision = "0072_mobility"
branch_labels = None
depends_on = None

# 참조하는 표부터 지운다. trigger는 표와 함께 사라진다.
_TABLES = (
    "parking_analytics_lot_slots", "parking_analytics_lot_hours", "parking_analytics_observation_crossings",
    "parking_analytics_airport_slots", "parking_analytics_series_crossings", "parking_analytics_dirty",
    "parking_analytics_rollup_state", "analytics_caches", "parking_archive_issues", "parking_statistics_buckets",
    "parking_global_statistics_buckets", "parking_latest_states", "parking_current", "parking_snapshots",
    "parking_fee_rules", "parking_lots", "public_parking_lots", "ev_daily_budget",
)
_COMPONENTS = ("parking_source", "places.public_parking_lots")


def upgrade():
    for table in _TABLES:
        op.drop_table(table)
    revisions = sa.table("reference_export_input_revisions", sa.column("component", sa.String()))
    op.execute(revisions.delete().where(revisions.c.component.in_(_COMPONENTS)))
    records = sa.table("mobility_records", sa.column("dataset", sa.String()))
    op.execute(records.delete().where(records.c.dataset.in_(("parking", "parking-live", "ev"))))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP FUNCTION public.parking_analytics_mark_dirty()")
        op.execute("DROP FUNCTION public.kt_reference_revision_parking_source()")


def downgrade():
    raise NotImplementedError("주차장·전기차 표는 되살리지 않는다. 필요하면 백업에서 복원한다.")
