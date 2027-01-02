"""좌표가 없는 장소를 주소로 찾은 결과. 이미 있는 표는 바꾸지 않는다."""

from alembic import op

revision = "0007_address_positions"
down_revision = "0006_source_feature_supplements"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("""
        CREATE TABLE address_positions (
            source_feature_id integer NOT NULL PRIMARY KEY REFERENCES source_features (id) ON DELETE CASCADE,
            address text NOT NULL,
            method varchar(10),
            result varchar(20) NOT NULL,
            matched_address text,
            latitude double precision,
            longitude double precision,
            checked_at timestamptz NOT NULL,
            CONSTRAINT ck_address_positions_found CHECK ((result = 'found') = (latitude IS NOT NULL AND longitude IS NOT NULL))
        )
    """)


def downgrade() -> None:
    # 다음 수집 때 다시 찾는다.
    op.drop_table("address_positions")
