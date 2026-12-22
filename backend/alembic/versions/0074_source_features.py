"""숲·산 원천 항목을 담는 공통 표와 이어받기용 응답 페이지 표."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0074_source_features"
down_revision = "0073_drop_parking_ev"
branch_labels = None
depends_on = None


def upgrade() -> None:
    json_type = sa.JSON().with_variant(postgresql.JSONB(astext_type=sa.Text()), "postgresql")
    timestamp = sa.DateTime(timezone=True)
    op.create_table(
        "source_features",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.String(40), nullable=False),
        sa.Column("subset", sa.String(20), nullable=True),
        sa.Column("source_entity_id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=True),
        sa.Column("longitude", sa.Float(), nullable=True),
        sa.Column("region_name", sa.String(80), nullable=True),
        sa.Column("address", sa.Text(), nullable=True),
        sa.Column("phone_number", sa.Text(), nullable=True),
        sa.Column("homepage_url", sa.Text(), nullable=True),
        sa.Column("operating_status", sa.String(40), nullable=True),
        sa.Column("attributes_json", json_type, nullable=False),
        sa.Column("raw_item_json", json_type, nullable=False),
        sa.Column("raw_payload_hash", sa.String(32), nullable=False),
        sa.Column("provider_item_json", json_type, nullable=True),
        sa.Column("geometry_wkb", sa.LargeBinary(), nullable=True),
        sa.Column("content_hash", sa.String(32), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", timestamp, nullable=False),
        sa.Column("last_seen_at", timestamp, nullable=False),
        sa.Column("changed_at", timestamp, nullable=False),
        sa.Column("retired_at", timestamp, nullable=True),
        sa.UniqueConstraint("source", "source_entity_id", name="uq_source_features_entity"),
        sa.CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="ck_source_features_point"),
    )
    # 현재 집합을 id 순서로 나눠 읽는 내보내기와 관리 화면이 쓴다.
    op.create_index("ix_source_features_active", "source_features", ["source", "id"],
                    postgresql_where=sa.text("retired_at IS NULL"))
    op.create_table(
        "source_fetch_pages",
        sa.Column("source", sa.String(40), primary_key=True),
        sa.Column("subset", sa.String(20), primary_key=True),
        sa.Column("page_size", sa.Integer(), primary_key=True),
        sa.Column("page", sa.Integer(), primary_key=True),
        sa.Column("body", sa.LargeBinary(), nullable=False),
        sa.Column("fetched_at", timestamp, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("source_fetch_pages")
    op.drop_table("source_features")
