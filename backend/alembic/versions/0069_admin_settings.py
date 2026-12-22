"""관리자 설정: 런타임 설정(provider 키 덮어쓰기)·변경 감사·관리 화면 로그인 기록 표를 만든다.

1. `runtime_settings` — 키-값. 값이 있으면 같은 이름의 env 설정보다 우선한다(`app.services.runtime_settings`).
   provider 키 저장은 공용 암호화(`kortravelcommon.secrets`) 전까지 꺼져 있어 이 표는 비어 있다(평문 저장 없음).
2. `runtime_setting_audits` — 설정 변경 감사. 비밀 값은 `[REDACTED]`로만 남긴다.
3. `admin_auth_events` — 관리 BFF가 남기는 로그인·로그아웃 기록(최신순 조회는 PK 역순, 보존 정리용 `at` 인덱스).

새 표만 만든다(기존 표 잠금 없음). downgrade는 세 표를 지운다.
"""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

from alembic import op

revision = "0069_admin_settings"
down_revision = "0068_rest_area_menu_picks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    tz = sa.DateTime(timezone=True)
    op.create_table(
        "runtime_settings",
        sa.Column("key", sa.String(64), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
        sa.Column("updated_at", tz, nullable=False),
        sa.Column("updated_by", sa.String(200), nullable=True),
    )
    op.create_table(
        "runtime_setting_audits",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.Identity(), primary_key=True),
        sa.Column("at", tz, nullable=False),
        sa.Column("actor", sa.String(200), nullable=True),
        sa.Column("action", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON().with_variant(JSONB, "postgresql"), nullable=False),
    )
    op.create_table(
        "admin_auth_events",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.Identity(), primary_key=True),
        sa.Column("at", tz, nullable=False),
        sa.Column("event_type", sa.String(16), nullable=False),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("username", sa.String(128), nullable=True),
        sa.Column("reason", sa.String(64), nullable=True),
        sa.Column("client", sa.String(128), nullable=True),
        sa.CheckConstraint("event_type IN ('login', 'logout')", name="ck_admin_auth_events_type"),
        sa.CheckConstraint("outcome IN ('success', 'failure')", name="ck_admin_auth_events_outcome"),
    )
    op.create_index("ix_admin_auth_events_at", "admin_auth_events", ["at"])


def downgrade() -> None:
    op.drop_index("ix_admin_auth_events_at", table_name="admin_auth_events")
    op.drop_table("admin_auth_events")
    op.drop_table("runtime_setting_audits")
    op.drop_table("runtime_settings")
