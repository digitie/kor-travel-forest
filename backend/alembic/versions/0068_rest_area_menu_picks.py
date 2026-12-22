"""휴게소별 추천 메뉴와 월별 갱신 선점 상태를 저장한다."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0068_rest_area_menu_picks"
down_revision = "0067_ops_console_store_patch"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "rest_area_menu_picks",
        sa.Column("std_rest_code", sa.String(20), primary_key=True),
        sa.Column("menus", sa.JSON().with_variant(JSONB, "postgresql"), nullable=False),
        sa.Column("completed_month", sa.Date(), nullable=True),
        sa.Column("claim_month", sa.Date(), nullable=True),
        sa.Column("claimed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("rest_area_menu_picks")
