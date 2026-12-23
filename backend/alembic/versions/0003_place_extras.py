"""장소에 덧붙이는 것(추천 명단, 관광사진, 같은 곳의 kor-travel-map 번호)과 일부만 읽은 수집의 시각.

표는 `python -m app.deploy.place_extras`가 채운다. 새 표와 비워 두어도 되는 열 하나만 더하므로 이미 떠 있는 옛 백엔드는 그대로 돈다. 다시 뜨지는 못한다. 옛 이미지로 되돌리려면
먼저 `0002_place_ids`로 내린다. 지워지는 표는 명령을 다시 돌리면 채워지고, 시각은 다음 수집이 다시 적는다.

Revision ID: 0003_place_extras
Revises: 0002_place_ids
"""
from alembic import op

revision = "0003_place_extras"
down_revision = "0002_place_ids"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""CREATE TABLE place_lists (
    list_key varchar(100) PRIMARY KEY,
    title text NOT NULL,
    provider varchar(80) NOT NULL,
    source_name text NOT NULL,
    source_url text NOT NULL
)""")
    op.execute("""CREATE TABLE place_list_items (
    list_key varchar(100) NOT NULL,
    place_id uuid NOT NULL,
    position integer NOT NULL,
    name text NOT NULL,
    PRIMARY KEY (list_key, place_id),
    CONSTRAINT place_list_items_list_key_fkey FOREIGN KEY (list_key) REFERENCES place_lists (list_key) ON DELETE CASCADE,
    CONSTRAINT place_list_items_place_id_fkey FOREIGN KEY (place_id) REFERENCES place_ids (place_id) ON DELETE RESTRICT
)""")
    op.execute("CREATE INDEX ix_place_list_items_place ON place_list_items (place_id)")
    op.execute("""CREATE TABLE place_photos (
    place_id uuid NOT NULL,
    position integer NOT NULL,
    url text NOT NULL,
    title text NOT NULL,
    photographer text,
    month varchar(6),
    location text,
    PRIMARY KEY (place_id, position),
    CONSTRAINT place_photos_place_id_fkey FOREIGN KEY (place_id) REFERENCES place_ids (place_id) ON DELETE RESTRICT
)""")
    op.execute("""CREATE TABLE place_map_twins (
    map_place_id uuid NOT NULL,
    place_id uuid NOT NULL,
    PRIMARY KEY (map_place_id, place_id),
    CONSTRAINT place_map_twins_place_id_fkey FOREIGN KEY (place_id) REFERENCES place_ids (place_id) ON DELETE RESTRICT
)""")
    op.execute("CREATE INDEX ix_place_map_twins_place ON place_map_twins (place_id)")
    op.execute("ALTER TABLE forest_collection_states ADD COLUMN last_partial_at timestamptz")


def downgrade() -> None:
    op.execute("ALTER TABLE forest_collection_states DROP COLUMN last_partial_at")
    for table in ("place_map_twins", "place_photos", "place_list_items", "place_lists"):
        op.drop_table(table)
