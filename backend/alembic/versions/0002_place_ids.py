"""밖에 알리는 장소 번호와 위치 조회 인덱스.

`place_ids`에는 kor-travel-map에서 이어받은 번호와 forest가 만든 번호를 함께 둔다(ADR-023). 이미 저장된 항목의 번호는 다음 수집이나
`python -m app.deploy.place_ids`가 채운다. 새 표만 더하므로 옛 backend가 그대로 돈다.

Revision ID: 0002_place_ids
Revises: 0001_initial
"""
from alembic import op

revision = "0002_place_ids"
down_revision = "0001_initial"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE place_ids (
    place_id uuid PRIMARY KEY,
    source_feature_id integer NOT NULL,
    origin varchar(10) NOT NULL,
    is_primary boolean NOT NULL,
    created_at timestamptz NOT NULL,
    CONSTRAINT ck_place_ids_origin CHECK (origin IN ('forest', 'map')),
    CONSTRAINT place_ids_source_feature_id_fkey FOREIGN KEY (source_feature_id) REFERENCES source_features (id) ON DELETE RESTRICT
)""")
    op.execute("CREATE INDEX ix_place_ids_feature ON place_ids (source_feature_id)")
    op.execute("CREATE UNIQUE INDEX uq_place_ids_primary ON place_ids (source_feature_id) WHERE is_primary")
    op.execute("""CREATE INDEX ix_source_features_position
    ON source_features (latitude, longitude)
    WHERE retired_at IS NULL AND latitude IS NOT NULL""")


def downgrade() -> None:
    op.execute("DROP INDEX ix_source_features_position")
    op.drop_table("place_ids")
