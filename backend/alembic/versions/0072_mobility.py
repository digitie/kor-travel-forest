"""교통 원천별 최신 스냅샷과 전기차 요청 예산."""

import sqlalchemy as sa

from alembic import op

revision = "0072_mobility"
down_revision = "0071_provider_key_ciphertext"


def upgrade():
    op.create_table(
        "mobility_records",
        sa.Column("dataset", sa.String(20), primary_key=True),
        sa.Column("ordinal", sa.Integer, primary_key=True),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("match_key", sa.String(64)),
        sa.Column("search_text", sa.Text, nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_mobility_match", "mobility_records", ["dataset", "match_key"])
    op.create_table(
        "ev_daily_budget",
        sa.Column("day", sa.Date, primary_key=True),
        sa.Column("calls", sa.Integer, nullable=False),
    )


def downgrade():
    op.drop_table("ev_daily_budget")
    op.drop_table("mobility_records")
