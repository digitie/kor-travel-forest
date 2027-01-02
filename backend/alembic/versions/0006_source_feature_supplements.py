"""보강 자료의 항목과 그것을 붙인 장소의 짝. 이미 있는 표는 바꾸지 않는다."""

from alembic import op

revision = "0006_source_feature_supplements"
down_revision = "0005_public_api_keys"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("""
        CREATE TABLE source_feature_supplements (
            supplement_id integer NOT NULL REFERENCES source_features (id) ON DELETE CASCADE,
            target_id integer NOT NULL REFERENCES source_features (id) ON DELETE CASCADE,
            match varchar(20) NOT NULL,
            created_at timestamptz NOT NULL,
            PRIMARY KEY (supplement_id, target_id)
        )
    """)
    op.execute("CREATE INDEX ix_source_feature_supplements_target ON source_feature_supplements (target_id)")


def downgrade() -> None:
    # 수집할 때 다시 만드는 값이라 지워도 잃는 것이 없다.
    op.drop_table("source_feature_supplements")
