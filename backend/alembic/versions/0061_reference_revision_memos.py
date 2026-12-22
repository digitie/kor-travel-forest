"""기준정보 입력 revision의 공유 memo 표(2026-12-11 odroid 읽기 전용 조사).

입력 revision(`reference_export_revision.reference_payload_revision`)은 source·주소·매핑 행 전체를 sha256으로 해시한다.
같은 입력이면 프로세스 memo(입력별 transactional `(component, epoch, revision)` + head + 코드 지문 키)로 다시 하지
않지만, 5분 공항 수집 job의 `prepare_reference_exports` op는 run마다 새 프로세스라 memo가 늘 비어 있었다. 그래서 바뀌지
않은 철도역(1,466곳 + 주소·KRIC 코드·매핑 registry)·버스 터미널·여객선 입력을 run마다 전부 다시 해시했다
(`pg_stat_statements`: 철도 평균 777 ms × 4,419회 = 3,434초, 버스 341 ms × 4,359회, 여객선 138 ms × 4,393회).

이 표는 같은 키의 계산 결과를 프로세스 밖에 둔다. 값은 여전히 행 해시이고, 키는 프로세스 memo와 같다(같은 신뢰 경계).
"""

import sqlalchemy as sa

from alembic import op

revision = "0061_reference_revision_memos"
down_revision = "0060_fuel_points_station_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "reference_export_revision_memos",
        sa.Column("memo_key", sa.String(64), primary_key=True),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("revision", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_reference_export_revision_memos_kind_created", "reference_export_revision_memos",
                    ["kind", "created_at"])


def downgrade() -> None:
    op.drop_table("reference_export_revision_memos")
