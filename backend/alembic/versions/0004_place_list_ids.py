"""추천 명단과 항목의 바뀌지 않는 번호, 항목 설명.

kor-travel-map에 남은 장소와 한 명단으로 합치려면 Map과 같은 번호가 있어야 한다. 비워 두어도 되는 열만 더하므로 이미 떠 있는 옛 백엔드는 그대로 돈다. 다시 뜨지는
못한다. 올린 뒤 `python -m app.deploy.place_extras --apply`를 다시 돌려야 채워진다.

Revision ID: 0004_place_list_ids
Revises: 0003_place_extras
"""
from alembic import op

revision = "0004_place_list_ids"
down_revision = "0003_place_extras"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE place_lists ADD COLUMN list_id uuid CONSTRAINT place_lists_list_id_key UNIQUE, ADD COLUMN item_summary text")
    op.execute("ALTER TABLE place_list_items ADD COLUMN item_id uuid CONSTRAINT place_list_items_item_id_key UNIQUE")


def downgrade() -> None:
    op.execute("ALTER TABLE place_list_items DROP COLUMN item_id")
    op.execute("ALTER TABLE place_lists DROP COLUMN item_summary, DROP COLUMN list_id")
