"""관리자 설정 provider 키를 암호문으로만 저장한다(공용 `kortravelcommon.secrets`).

`runtime_settings.value`를 `ciphertext`로 바꾸고 상태 표시용 `hint`(끝 4자) 열과 Fernet token 형식 CHECK를 더한다.
0069~0070(#419)은 키 저장을 꺼 둔 채(PATCH 503)였으므로 이 표에는 평문 행이 없다 — 데이터 이관은 없다. 혹시 남은
평문 행이 있으면 CHECK 검증이 실패해 upgrade가 멈춘다(평문을 암호문으로 착각하지 않는다).
downgrade는 저장된 행을 먼저 지우고 열 이름·CHECK·hint를 되돌린다. 옛 코드(0070)는 쓰기만 꺼져 있고 읽기는 살아 있어
`value`의 Fernet token을 그대로 provider 키로 보낸다(암호문이 원천 API로 나가고 수집이 실패한다) — 그래서 남기지 않는다.
되돌린 뒤에는 env 키가 실효 값이다. 관리 화면에서 저장한 키는 다시 올린 뒤 다시 입력한다.
"""

import sqlalchemy as sa

from alembic import op

revision = "0071_provider_key_ciphertext"
down_revision = "0070_ops_console_store_parity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("runtime_settings") as batch:
        batch.alter_column("value", new_column_name="ciphertext", existing_type=sa.Text(), existing_nullable=False)
        batch.add_column(sa.Column("hint", sa.String(8), nullable=True))
        batch.create_check_constraint("ck_runtime_settings_ciphertext", "ciphertext LIKE 'gAAAAA%'")


def downgrade() -> None:
    op.execute("DELETE FROM runtime_settings")
    with op.batch_alter_table("runtime_settings") as batch:
        batch.drop_constraint("ck_runtime_settings_ciphertext", type_="check")
        batch.drop_column("hint")
        batch.alter_column("ciphertext", new_column_name="value", existing_type=sa.Text(), existing_nullable=False)
