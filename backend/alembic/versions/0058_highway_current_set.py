"""고속도로 current 표에서 행별 세대 표지를 없앤다 — 바뀐 구성원만 쓴다(2026-12-04 배포 뒤 odroid 실측).

근거(odroid 읽기 전용, `kor_travel_geo`의 클러스터 `pg_stat_statements`를 forest dbid로 거른 값):

* `highway_traffic_current`(8,457행)의 UPDATE 1,826만 회 중 HOT 0회. 매 주기 새 세대 uuid로 **모든 구성원**의 `generation`을
  바꾸는데 그 열이 인덱스 `ix_highway_traffic_current_members`(26 MB, 사용 1회)에 있어 HOT이 될 수 없다. upsert 문장
  4.45만 회·17.8M 행·WAL 24.96 GB(행당 1.40 KB, 주기당 약 11.8 MB)·실행 2만 초 — 원천이 멈춰 값이 하나도 안 바뀐 주기에도 같다.
* 읽는 쪽(`export_current`)은 같은 REPEATABLE READ 안에서 집합 상태(`highway_traffic_current_states`)와 행을 함께 읽고, 쓰는 쪽은
  한 transaction에서 둘을 바꾼다. 행 세대 표지가 없어도 한 세대만 보인다.

변경:

1. `carried boolean NOT NULL DEFAULT false`(즉시): 격리 행 수 이하로 빠진 구성원을 넘겨 둔 표시(예전에는 세대 표지로 구분).
2. 지금 세대가 아닌 행 삭제. 직전 코드는 이번 집합에 없는 구성원을 지우지 않고 세대 표지로만 제외했으므로, 첫 migrate에서는
   예전에 사라진 구간 수백 행이 지워질 수 있다(8천여 행 표라 즉시 끝난다).
3. `generation` 열과 인덱스 둘(`ix_highway_traffic_current_members`, FK가 없어진 `ix_highway_traffic_current_snapshot`) 삭제 — 기본키만
   남아 값 갱신이 HOT이 될 수 있다. `fillfactor=70`(새 페이지부터. 한 번 `VACUUM FULL highway_traffic_current`(8천 행, 1초 미만)을
   하면 기존 페이지에도 빈 자리가 생긴다 — 배포 메모).

모두 한 문장(DO 블록)이고 잠금은 5초씩 최대 24번 재시도한다(표 ACCESS EXCLUSIVE 순간). downgrade는 열·인덱스를 되살리고 모든 행의
세대를 지금 집합 세대로 채운다.
"""

from alembic import op

revision = "0058_highway_current_set"
down_revision = "0057_highway_partition_cutover"
branch_labels = None
depends_on = None

TABLE = "highway_traffic_current"
STATES = "highway_traffic_current_states"
LOCK_TIMEOUT = "5s"
ATTEMPTS = 24
RETRY_SLEEP = 5


def _retrying(body: str) -> str:
    return (
        "DO $$ DECLARE attempt integer := 0; BEGIN "
        f"PERFORM set_config('lock_timeout', '{LOCK_TIMEOUT}', true); "
        f"LOOP BEGIN {body} RETURN; "
        "EXCEPTION WHEN lock_not_available THEN attempt := attempt + 1; "
        f"IF attempt >= {ATTEMPTS} THEN RAISE; END IF; PERFORM pg_sleep({RETRY_SLEEP}); "
        "END; END LOOP; END $$"
    )


UPGRADE = _retrying(
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS carried boolean NOT NULL DEFAULT false; "
    f"IF EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = '{TABLE}' AND column_name = 'generation') THEN "
    f"DELETE FROM {TABLE} c WHERE NOT EXISTS (SELECT 1 FROM {STATES} s WHERE s.source = c.source "
    f"AND s.scope_key = c.scope_key AND s.generation = c.generation); "
    "END IF; "
    "DROP INDEX IF EXISTS ix_highway_traffic_current_members; "
    "DROP INDEX IF EXISTS ix_highway_traffic_current_snapshot; "
    f"ALTER TABLE {TABLE} DROP COLUMN IF EXISTS generation; "
    f"ALTER TABLE {TABLE} SET (fillfactor = 70);"
)

DOWNGRADE = _retrying(
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS generation varchar(36); "
    f"EXECUTE 'UPDATE {TABLE} c SET generation = s.generation FROM {STATES} s "
    "WHERE s.source = c.source AND s.scope_key = c.scope_key'; "
    f"EXECUTE 'UPDATE {TABLE} SET generation = '''' WHERE generation IS NULL'; "
    f"ALTER TABLE {TABLE} ALTER COLUMN generation SET NOT NULL; "
    f"CREATE INDEX IF NOT EXISTS ix_highway_traffic_current_members ON {TABLE} (source, scope_key, generation, identity_key); "
    f"CREATE INDEX IF NOT EXISTS ix_highway_traffic_current_snapshot ON {TABLE} (snapshot_id); "
    f"ALTER TABLE {TABLE} DROP COLUMN IF EXISTS carried; "
    f"ALTER TABLE {TABLE} RESET (fillfactor);"
)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(UPGRADE)


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(DOWNGRADE)
