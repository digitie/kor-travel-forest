"""항공편·공항 기능의 표를 지운다."""

import sqlalchemy as sa

from alembic import op

revision = "0075_drop_airports"
down_revision = "0074_source_features"
branch_labels = None
depends_on = None


def upgrade():
    # 장소 지도의 revision trigger는 표와 함께 사라진다.
    op.drop_table("airports")
    revisions = sa.table("reference_export_input_revisions", sa.column("component", sa.String()))
    op.execute(revisions.delete().where(revisions.c.component == "places.airports"))


def downgrade():
    raise NotImplementedError("공항 표는 되살리지 않는다. 필요하면 백업에서 복원한다.")
