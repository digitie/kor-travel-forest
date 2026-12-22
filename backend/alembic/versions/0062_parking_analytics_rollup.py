"""주차 분석 사전집계를 누적 집계로 바꾼다 — 매 갱신마다 원본 21일을 다시 읽지 않는다(PARKING-ANALYTICS-INCREMENTAL).

근거(odroid 읽기 전용, `kor_travel_geo`의 클러스터 `pg_stat_statements`를 forest dbid로 거른 값, 통계 시작 2026-11-17):

* 공항별 21일 원본 조회(`row_number() OVER (PARTITION BY parking_lot_id, observed_at ...)`)가 5만 9천여 회·평균 371 ms·누적
  22,143 초 — forest DB 최대 비용. 공항 수집 run마다 14개 공항 × 21일(약 12만 행)을 다시 읽고 정렬한다.
* 사전집계 payload UPDATE 73만여 회·평균 10.9 ms·누적 7,967 초, 갱신 첫머리의 사전집계 전체 SELECT(payload 포함) 4,262회·평균
  1,133 ms·누적 4,830 초.

변경:

1. 누적 집계 표 넷 — 주차장×10분 칸(`parking_analytics_lot_slots`), 주차장×1시간(`parking_analytics_lot_hours`), 관측 사이
   임계치 통과(`parking_analytics_observation_crossings`), 10분 합계 시계열의 하향 통과(`parking_analytics_series_crossings`).
2. 변경 표지 표 `parking_analytics_dirty`와 `parking_snapshots`의 문장 단위 trigger(INSERT·UPDATE·DELETE·TRUNCATE). 갱신은 표지의
   (주차장, 관측 범위)만 다시 계산한다. 첫 갱신이 쓰도록 전체 재구성 표지 한 행을 넣는다(그 한 번은 예전 갱신과 비슷한 비용).
3. `analytics_caches.payload_digest` — 갱신이 payload 본문을 읽지 않고 같은 결과의 재기록을 건너뛴다.
4. `parking_analytics_rollup_state` — trigger 정의 지문(pg_trigger xmin). trigger가 꺼졌다 켜지는 등 바뀌면 갱신이 전체 재구성한다.

파생 표는 원본에서 언제든 다시 만들므로 upgrade는 같은 이름의 표를 먼저 지운다(0062 이전 덤프 복원 뒤 남은 표 — 다시 migrate해도 실패하지 않는다).

trigger 생성은 `parking_snapshots`에 SHARE ROW EXCLUSIVE 잠금을 잠깐 잡는다(수집기 INSERT와 충돌). 잠금은 5초씩 최대 24번
재시도한다. downgrade는 trigger·함수·표·열을 지운다(원본은 건드리지 않는다).
"""

import sqlalchemy as sa
from alembic import op

revision = "0062_parking_analytics_rollup"
down_revision = "0061_reference_revision_memos"
branch_labels = None
depends_on = None

LOCK_TIMEOUT = "5s"
ATTEMPTS = 24
RETRY_SLEEP = 5

FUNCTION = """
CREATE OR REPLACE FUNCTION parking_analytics_mark_dirty() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, public AS $fn$
BEGIN
    IF TG_OP = 'TRUNCATE' THEN
        INSERT INTO parking_analytics_dirty (parking_lot_id) VALUES (NULL);
    ELSIF TG_OP = 'INSERT' THEN
        INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
        SELECT parking_lot_id, airport_id, min(observed_at), max(observed_at)
        FROM parking_analytics_new_rows GROUP BY parking_lot_id, airport_id;
    ELSIF TG_OP = 'DELETE' THEN
        INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
        SELECT parking_lot_id, airport_id, min(observed_at), max(observed_at)
        FROM parking_analytics_old_rows GROUP BY parking_lot_id, airport_id;
    ELSE
        INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
        SELECT changed.parking_lot_id, changed.airport_id, min(changed.observed_at), max(changed.observed_at)
        FROM (
            SELECT o.parking_lot_id, o.airport_id, o.observed_at, n.parking_lot_id AS new_lot,
                   n.airport_id AS new_airport, n.observed_at AS new_observed
            FROM parking_analytics_old_rows o JOIN parking_analytics_new_rows n ON n.id = o.id
            WHERE (o.parking_lot_id, o.airport_id, o.observed_at, o.source, o.collected_at,
                   o.available_spaces, o.occupied_spaces, o.total_spaces)
                  IS DISTINCT FROM
                  (n.parking_lot_id, n.airport_id, n.observed_at, n.source, n.collected_at,
                   n.available_spaces, n.occupied_spaces, n.total_spaces)
        ) pairs
        CROSS JOIN LATERAL (VALUES (pairs.parking_lot_id, pairs.airport_id, pairs.observed_at),
                                   (pairs.new_lot, pairs.new_airport, pairs.new_observed))
            AS changed (parking_lot_id, airport_id, observed_at)
        GROUP BY changed.parking_lot_id, changed.airport_id;
    END IF;
    RETURN NULL;
END;
$fn$
"""

TRIGGERS = (
    "CREATE TRIGGER trg_parking_analytics_dirty_insert AFTER INSERT ON parking_snapshots "
    "REFERENCING NEW TABLE AS parking_analytics_new_rows "
    "FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()",
    "CREATE TRIGGER trg_parking_analytics_dirty_update AFTER UPDATE ON parking_snapshots "
    "REFERENCING OLD TABLE AS parking_analytics_old_rows NEW TABLE AS parking_analytics_new_rows "
    "FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()",
    "CREATE TRIGGER trg_parking_analytics_dirty_delete AFTER DELETE ON parking_snapshots "
    "REFERENCING OLD TABLE AS parking_analytics_old_rows "
    "FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()",
    "CREATE TRIGGER trg_parking_analytics_dirty_truncate AFTER TRUNCATE ON parking_snapshots "
    "FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()",
)
TRIGGER_NAMES = ("insert", "update", "delete", "truncate")


def _retrying(body: str) -> str:
    return (
        "DO $$ DECLARE attempt integer := 0; BEGIN "
        f"PERFORM set_config('lock_timeout', '{LOCK_TIMEOUT}', true); "
        f"LOOP BEGIN {body} RETURN; "
        "EXCEPTION WHEN lock_not_available THEN attempt := attempt + 1; "
        f"IF attempt >= {ATTEMPTS} THEN RAISE; END IF; PERFORM pg_sleep({RETRY_SLEEP}); "
        "END; END LOOP; END $$"
    )


def _lot_fk(name: str) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(["parking_lot_id", "airport_id"], ["parking_lots.id", "parking_lots.airport_id"],
                                   ondelete="CASCADE", name=name)


#: 파생 표(원본에서 언제든 다시 만든다). 0062 이전 덤프를 복원하면 이 표들이 그대로 남으므로 upgrade는 먼저 지우고 만든다.
DERIVED_TABLES = (
    "parking_analytics_rollup_state", "parking_analytics_dirty", "parking_analytics_series_crossings",
    "parking_analytics_observation_crossings", "parking_analytics_lot_hours", "parking_analytics_lot_slots",
)


def upgrade() -> None:
    tz = sa.DateTime(timezone=True)
    postgres = op.get_bind().dialect.name == "postgresql"
    if postgres:
        for table in DERIVED_TABLES:
            op.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
    op.create_table(
        "parking_analytics_lot_slots",
        sa.Column("parking_lot_id", sa.Integer(), primary_key=True),
        sa.Column("slot_at", tz, primary_key=True),
        sa.Column("airport_id", sa.Integer(), nullable=False),
        sa.Column("observed_at", tz, nullable=False),
        sa.Column("available_spaces", sa.Integer(), nullable=False),
        sa.Column("occupied_spaces", sa.Integer(), nullable=False),
        sa.Column("total_spaces", sa.Integer(), nullable=False),
        _lot_fk("fk_parking_analytics_lot_slot_lot"),
    )
    op.create_index("ix_parking_analytics_lot_slots_airport", "parking_analytics_lot_slots", ["airport_id", "slot_at"])
    op.create_table(
        "parking_analytics_lot_hours",
        sa.Column("parking_lot_id", sa.Integer(), primary_key=True),
        sa.Column("hour_at", tz, primary_key=True),
        sa.Column("airport_id", sa.Integer(), nullable=False),
        sa.Column("observations", sa.Integer(), nullable=False),
        sa.Column("available_sum", sa.BigInteger(), nullable=False),
        sa.Column("available_min", sa.Integer(), nullable=False),
        sa.Column("available_max", sa.Integer(), nullable=False),
        _lot_fk("fk_parking_analytics_lot_hour_lot"),
    )
    op.create_index("ix_parking_analytics_lot_hours_airport", "parking_analytics_lot_hours", ["airport_id", "hour_at"])
    op.create_table(
        "parking_analytics_observation_crossings",
        sa.Column("parking_lot_id", sa.Integer(), primary_key=True),
        sa.Column("crossed_at", tz, primary_key=True),
        sa.Column("threshold", sa.Integer(), primary_key=True),
        sa.Column("airport_id", sa.Integer(), nullable=False),
        sa.Column("direction", sa.String(4), nullable=False),
        sa.Column("previous_observed_at", tz, nullable=False),
        sa.Column("previous_available_spaces", sa.Integer(), nullable=False),
        sa.Column("current_available_spaces", sa.Integer(), nullable=False),
        _lot_fk("fk_parking_analytics_observation_crossing_lot"),
    )
    op.create_index("ix_parking_analytics_observation_crossings_airport", "parking_analytics_observation_crossings",
                    ["airport_id", "crossed_at"])
    op.create_table(
        "parking_analytics_series_crossings",
        sa.Column("airport_id", sa.Integer(), sa.ForeignKey("airports.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("scope_lot_id", sa.Integer(), primary_key=True),
        sa.Column("crossed_at", tz, primary_key=True),
        sa.Column("threshold", sa.Integer(), primary_key=True),
        sa.Column("previous_available_spaces", sa.Integer(), nullable=False),
        sa.Column("current_available_spaces", sa.Integer(), nullable=False),
    )
    op.create_table(
        "parking_analytics_dirty",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), sa.Identity(), primary_key=True),
        sa.Column("parking_lot_id", sa.Integer(), nullable=True),
        sa.Column("airport_id", sa.Integer(), nullable=True),
        sa.Column("observed_from", tz, nullable=True),
        sa.Column("observed_to", tz, nullable=True),
    )
    op.create_table(
        "parking_analytics_rollup_state",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("trigger_fingerprint", sa.Text(), nullable=True),
        sa.Column("updated_at", tz, nullable=True),
    )
    if not postgres:
        op.add_column("analytics_caches", sa.Column("payload_digest", sa.String(64), nullable=True))
        return
    op.execute("ALTER TABLE analytics_caches ADD COLUMN IF NOT EXISTS payload_digest varchar(64)")
    op.execute(FUNCTION)
    body = " ".join(
        f"IF NOT EXISTS (SELECT 1 FROM pg_trigger WHERE tgname = 'trg_parking_analytics_dirty_{name}' "
        f"AND tgrelid = 'parking_snapshots'::regclass) THEN EXECUTE '{statement}'; END IF;"
        for name, statement in zip(TRIGGER_NAMES, TRIGGERS, strict=True)
    )
    op.execute(_retrying(body))
    # 첫 갱신이 최근 22일 원본으로 누적 집계를 처음 채운다.
    op.execute("INSERT INTO parking_analytics_dirty (parking_lot_id) VALUES (NULL)")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(_retrying(" ".join(
            f"DROP TRIGGER IF EXISTS trg_parking_analytics_dirty_{name} ON parking_snapshots;" for name in TRIGGER_NAMES
        )))
        op.execute("DROP FUNCTION IF EXISTS parking_analytics_mark_dirty()")
    op.drop_column("analytics_caches", "payload_digest")
    op.drop_table("parking_analytics_rollup_state")
    op.drop_table("parking_analytics_dirty")
    op.drop_table("parking_analytics_series_crossings")
    op.drop_index("ix_parking_analytics_observation_crossings_airport", "parking_analytics_observation_crossings")
    op.drop_table("parking_analytics_observation_crossings")
    op.drop_index("ix_parking_analytics_lot_hours_airport", "parking_analytics_lot_hours")
    op.drop_table("parking_analytics_lot_hours")
    op.drop_index("ix_parking_analytics_lot_slots_airport", "parking_analytics_lot_slots")
    op.drop_table("parking_analytics_lot_slots")
