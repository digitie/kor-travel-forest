"""추천 명단과 항목의 바뀌지 않는 번호, 항목 설명, 수집 주기와 부하 기록.

kor-travel-map에 남은 장소와 한 명단으로 합치려면 Map과 같은 번호가 있어야 한다. 비워 두어도 되는 열만 더하므로 이미 떠 있는 옛 백엔드는 그대로 돈다. 다시 뜨지는
못한다. 올린 뒤 `python -m app.deploy.place_extras --apply`를 다시 돌려야 채워진다.

수집 화면의 표 세 개도 여기서 만든다. 열은 공용(`kortravelcommon.schedule_settings`, `collection_load`)이 정한다. 내리면 화면에서 바꾼 주기와 부하 기록이 지워지고 수집은
코드의 기본 주기로 돈다.

Revision ID: 0004_place_list_ids
Revises: 0003_place_extras
"""
from alembic import op

revision = "0004_place_list_ids"
down_revision = "0003_place_extras"
branch_labels = None
depends_on = None

_COLLECTION_TABLES = (
    """CREATE TABLE dagster_schedule_settings (
        schedule_name varchar(200) PRIMARY KEY,
        cron varchar(120),
        base_cron varchar(500) NOT NULL,
        revision integer NOT NULL,
        applied_cron varchar(500),
        applied_revision integer,
        applied_at timestamptz,
        updated_at timestamptz NOT NULL DEFAULT now(),
        updated_by varchar(200) NOT NULL,
        reason varchar(500) NOT NULL,
        CONSTRAINT dagster_schedule_settings_revision_check CHECK (revision >= 1),
        CONSTRAINT dagster_schedule_settings_applied_revision_check CHECK (applied_revision IS NULL OR applied_revision <= revision),
        CONSTRAINT dagster_schedule_settings_applied_shape_check CHECK (
            (applied_revision IS NULL) = (applied_at IS NULL) AND (applied_revision IS NULL) = (applied_cron IS NULL))
    )""",
    """CREATE TABLE collection_run_load (
        run_id varchar(36) PRIMARY KEY,
        job_name varchar(200) NOT NULL,
        started_at timestamptz NOT NULL,
        sampled_at timestamptz NOT NULL,
        finished boolean NOT NULL,
        samples integer NOT NULL,
        cpu_seconds double precision NOT NULL,
        peak_rss_bytes bigint NOT NULL,
        read_bytes bigint NOT NULL,
        write_bytes bigint NOT NULL,
        db_active_seconds double precision NOT NULL,
        db_lock_seconds double precision NOT NULL,
        db_read_bytes bigint NOT NULL,
        db_wal_bytes bigint NOT NULL,
        now_cpu_cores double precision NOT NULL,
        now_rss_bytes bigint NOT NULL,
        now_read_per_second double precision NOT NULL,
        now_write_per_second double precision NOT NULL,
        now_db_sessions integer NOT NULL,
        now_db_active integer NOT NULL,
        now_db_waiting integer NOT NULL
    )""",
    "CREATE INDEX collection_run_load_job_idx ON collection_run_load (job_name, started_at)",
    "CREATE INDEX collection_run_load_started_idx ON collection_run_load (started_at)",
    """CREATE TABLE collection_run_load_watch (
        id smallint PRIMARY KEY,
        until timestamptz NOT NULL,
        CONSTRAINT collection_run_load_watch_one_row_check CHECK (id = 1)
    )""",
)


#: 명단을 오래 읽는 연결이 있으면 잠금을 기다리는 동안 뒤에 온 조회도 모두 막힌다. 잡지 못하면 아무것도 바꾸지 않고 실패한다.
_LOCK_TIMEOUT = "SET LOCAL lock_timeout = '5s'"


def upgrade() -> None:
    op.execute(_LOCK_TIMEOUT)
    op.execute("ALTER TABLE place_lists ADD COLUMN list_id uuid CONSTRAINT place_lists_list_id_key UNIQUE, ADD COLUMN item_summary text")
    op.execute("ALTER TABLE place_list_items ADD COLUMN item_id uuid CONSTRAINT place_list_items_item_id_key UNIQUE")
    for statement in _COLLECTION_TABLES:
        op.execute(statement)


def downgrade() -> None:
    op.execute(_LOCK_TIMEOUT)
    op.execute("DROP TABLE collection_run_load_watch, collection_run_load, dagster_schedule_settings")
    op.execute("ALTER TABLE place_list_items DROP COLUMN item_id")
    op.execute("ALTER TABLE place_lists DROP COLUMN item_summary, DROP COLUMN list_id")
