"""고속도로 관측 이력을 `observed_at` 하루 범위 분할 표로 바꾸고 기존 표를 첫 분할로 붙인다(보존 정리의 전제).

근거(odroid 공용 PostgreSQL 18.6 `kor_travel_forest`, 읽기 전용 조회, 2026-12-04):

* `highway_traffic_snapshots` 38 GB(heap 26·인덱스 12 GB), 2026-10-14부터 지운 적이 없다(`n_tup_del` 0). 최근 하루 88만~113만 행.
* 행을 지워 보존하면(DELETE) 같은 양의 WAL·FPI를 한 번 더 쓰고, 지운 자리를 치우는 VACUUM이 매번 인덱스 전체를 훑는다. 파일은
  줄지 않는다(오래된 행이 파일 앞쪽에 있어 끝을 자를 수 없다). 0055 뒤에도 옛 행 공간 약 26 GB는 표를 다시 써야(VACUUM FULL·
  pg_repack, 표 크기 임시 공간·긴 잠금) 돌아온다.
* 하루 범위 분할이면 보존은 오래된 분할을 떼어(`DETACH ... CONCURRENTLY`) 지우는 것(파일 삭제)이다. 기존 표는 통째로 첫 분할
  (`MINVALUE`~T)이 되므로 보존 기간이 지나면 한 번에 빠진다.

0056이 단 검증된 CHECK(`observed_at < T`)가 전제다. 단계(같은 SQL을 온라인·오프라인 모두 쓴다. 각 단계는 따로 commit한다):

1. T가 1시간 안이면(0056 뒤 오래 미뤘으면) 0056의 CHECK·검증을 새 T로 다시 한다(표 한 번 읽기).
2. FK 두 개를 지운다: `highway_traffic_current.snapshot_id` → 이 표(분할 부모에는 id 단독 유일 키가 없다. 값은 출처 표시로 남는다),
   이 표의 `collection_run_id` → `collection_runs`(`collection_runs` 행을 지우지 않으므로 FK 동작이 없다). FK 삭제는 양쪽 표를
   잠근다 — `collection_runs`는 **모든 forest 수집기**가 쓰는 표다. 한 번에 5초만 기다리고 못 잡으면 5초 쉰 뒤 다시 한다(최대
   24번). 두 FK는 따로 commit한다(첫 FK의 잠금을 둘째의 재시도 동안 쥐지 않게). 그다음 `DROP INDEX CONCURRENTLY
   ix_highway_traffic_collection_run_id`(248 MB, 운영 사용 0회).
3. 전환(문장 하나, 카탈로그만, `statement_timeout 30s`, 잠금 대기 5초 — 못 잡으면 5초 쉬고 문장을 다시 실행, 최대 24번): 기존 표의 인덱스 정의가 기대와 같고 이 표를
   가리키거나 이 표가 가리키는 FK가 없음을 확인한다(다르면 예외 — ATTACH가 인덱스를 잠근 채 새로 만들거나 FK를 검증하지 않게).
   기존 표를 `highway_traffic_snapshots_legacy`로, 인덱스 이름에 `_legacy`를 붙인다. 같은 열(`LIKE ... INCLUDING DEFAULTS`)의 분할
   부모를 원래 이름으로 만들고 시간 우선 유일 키·통계 인덱스 둘을 정의한 뒤 기존 표를 `FOR VALUES FROM (MINVALUE) TO (T)`로 붙인다
   (검증된 CHECK라 표를 읽지 않고, 0054에서 만든 같은 정의의 인덱스를 그대로 붙인다). T부터 7일치 하루 분할을 만든다. id 일련번호는
   부모 소유로 옮긴다(기존 표를 지워도 남게). 잠금: 기존 표 ACCESS EXCLUSIVE(순간).

분할 부모에는 기본키가 없다(분할 표의 기본키는 분할 열을 포함해야 하고, 기존 표의 id 기본키 인덱스를 붙일 수 없다). 행 식별은
시간 우선 유일 키 `(source, observed_at, identity_key)`가 맡고 수집의 갱신도 이 키로 한다. 분할 만들기·보존 정리는
`app.services.highway_retention`(매일 `highway_retention_job`)이 한다.

호출자가 연 transaction 안에서 단계 실행할 때(시험)는 같은 문장을 그 transaction에서 차례로 실행한다. SQLite는 분할이 없다.

downgrade는 운영 롤백이 아니다: 모든 분할의 행을 기존 표(보존 정리로 이미 지웠으면 새 일반 표 — 그 경우 인덱스를 잠근 채 만든다)로
옮기는 동안 표 전체가 잠긴다. FK는 NOT VALID로 되살리고(검증 읽기 없음) `collection_run_id` 인덱스는 transaction 밖에서 CONCURRENTLY로
만든다. 운영 롤백은 PR 본문의 stamp 절차(하루 분할마다 `(id)` 인덱스)다.
"""

from alembic import op

revision = "0057_highway_partition_cutover"
down_revision = "0056_highway_partition_bound"
branch_labels = None
depends_on = None

TABLE = "highway_traffic_snapshots"
LEGACY = "highway_traffic_snapshots_legacy"
BOUND = "ck_highway_traffic_snapshots_legacy_bound"
RUN_INDEX = "ix_highway_traffic_collection_run_id"
#: 마이그레이션이 전환 시각부터 미리 만드는 하루 분할 수. 이후는 매일 `highway_retention_job`이 이어 만든다.
PREMAKE_DAYS = 7
LOCK_TIMEOUT = "5s"
ATTEMPTS = 24
RETRY_SLEEP = 5
#: 3단계는 표를 읽지 않는 카탈로그 변경뿐이다(잠금 대기는 재시도가 따로 센다).
CUTOVER_TIMEOUT = "30s"
#: 전환 전 기존 표에 있어야 하는 인덱스(이름 → (유일, `pg_get_indexdef`의 USING 뒤)). 부모 정의와 같아야 ATTACH가 그대로 붙인다.
EXPECTED_INDEXES = {
    "uq_highway_traffic_snapshot": (True, "btree (source, observed_at, identity_key)"),
    "ix_highway_traffic_statistics_observed": (False, "btree (observed_at, route_no, direction) INCLUDE (speed, free_flow_speed)"),
    "ix_highway_traffic_statistics_route_observed": (
        False, "btree (route_no, observed_at, direction) INCLUDE (speed, free_flow_speed)"),
}

_IS_PLAIN = f"(SELECT relkind FROM pg_class WHERE oid = '{TABLE}'::regclass) = 'r'"
_FOREIGN_KEYS = (f"(SELECT count(*) FROM pg_constraint WHERE contype = 'f' "
                 f"AND (conrelid = '{TABLE}'::regclass OR confrelid = '{TABLE}'::regclass))")


def _retrying(body: str) -> str:
    """잠금을 잡는 문장들을 짧은 잠금 대기 × 재시도로 감싼 plpgsql 조각(시도마다 subtransaction)."""
    return (f"PERFORM set_config('lock_timeout', '{LOCK_TIMEOUT}', true); attempt := 0; "
            f"LOOP BEGIN {body} EXIT; EXCEPTION WHEN lock_not_available THEN attempt := attempt + 1; "
            f"IF attempt >= {ATTEMPTS} THEN RAISE; END IF; PERFORM pg_sleep({RETRY_SLEEP}); END; END LOOP;")


#: 1. T가 1시간 안이면 0056의 CHECK를 새 T로 다시 단다(검증은 다음 문장).
REBOUND = f"""DO $$
DECLARE
  bound timestamptz;
  latest timestamptz;
  wanted timestamptz;
  attempt integer;
BEGIN
  IF NOT {_IS_PLAIN} THEN RETURN; END IF;
  SELECT substring(pg_get_constraintdef(oid) FROM '''([^'']+)''')::timestamptz INTO bound
    FROM pg_constraint WHERE conname = '{BOUND}' AND conrelid = '{TABLE}'::regclass;
  IF bound IS NOT NULL AND bound >= now() + interval '1 hour' THEN RETURN; END IF;
  SELECT max(observed_at) INTO latest FROM {TABLE};
  wanted := date_trunc('day', (now() AT TIME ZONE 'UTC') + interval '4 days') AT TIME ZONE 'UTC';
  IF latest IS NOT NULL THEN
    wanted := greatest(wanted, date_trunc('day', (latest AT TIME ZONE 'UTC') + interval '1 day') AT TIME ZONE 'UTC');
  END IF;
  {_retrying(
      f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {BOUND}; "
      f"EXECUTE 'ALTER TABLE {TABLE} ADD CONSTRAINT {BOUND} CHECK (observed_at < ' || quote_literal(wanted) "
      f"|| '::timestamptz) NOT VALID';")}
END $$"""

VALIDATE_BOUND = f"""DO $$
BEGIN
  IF {_IS_PLAIN} AND EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{BOUND}'
                             AND conrelid = '{TABLE}'::regclass AND NOT convalidated) THEN
    ALTER TABLE {TABLE} VALIDATE CONSTRAINT {BOUND};
  END IF;
END $$"""

#: 2. FK 두 개(짧은 잠금 × 재시도). 문장(= transaction)을 따로 둔다 — 첫 FK 삭제가 잡은 `highway_traffic_current`·이 표의
#: ACCESS EXCLUSIVE를 둘째 FK가 `collection_runs` 잠금을 재시도하는 동안(최대 약 4분) 쥐고 있지 않게.
def _drop_foreign_key(table: str, name: str) -> str:
    return f"""DO $$
DECLARE
  attempt integer;
BEGIN
  IF NOT {_IS_PLAIN} THEN RETURN; END IF;
  {_retrying(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS {name};")}
END $$"""


DROP_CURRENT_FOREIGN_KEY = _drop_foreign_key("highway_traffic_current", "highway_traffic_current_snapshot_id_fkey")
DROP_RUN_FOREIGN_KEY = _drop_foreign_key(TABLE, "highway_traffic_snapshots_collection_run_id_fkey")
DROP_FOREIGN_KEYS = (DROP_CURRENT_FOREIGN_KEY, DROP_RUN_FOREIGN_KEY)

_INDEX_CHECKS = " ".join(
    f"IF NOT EXISTS (SELECT 1 FROM pg_index i WHERE i.indexrelid = to_regclass('{name}') AND i.indrelid = '{TABLE}'::regclass "
    f"AND i.indisvalid AND i.indisunique = {str(unique).lower()} "
    f"AND split_part(pg_get_indexdef(i.indexrelid), ' USING ', 2) = '{definition}') THEN "
    f"RAISE EXCEPTION '{name} 정의가 기대와 다르다({definition}). 0054를 확인한다'; END IF;"
    for name, (unique, definition) in EXPECTED_INDEXES.items()
)

#: 3. 전환(카탈로그만, 한 transaction).
CUTOVER = f"""DO $$
DECLARE
  bound timestamptz;
  day timestamptz;
  attempt integer;
BEGIN
  IF NOT {_IS_PLAIN} THEN RETURN; END IF;
  SELECT substring(pg_get_constraintdef(oid) FROM '''([^'']+)''')::timestamptz INTO bound
    FROM pg_constraint WHERE conname = '{BOUND}' AND conrelid = '{TABLE}'::regclass AND convalidated;
  IF bound IS NULL THEN
    RAISE EXCEPTION '{BOUND} 가 없거나 검증되지 않았다. migration을 다시 실행한다';
  END IF;
  IF bound < now() + interval '30 minutes' THEN
    RAISE EXCEPTION USING MESSAGE = '전환 시각 ' || bound || ' 이 너무 가깝다. migration을 다시 실행하면 새 시각으로 검증한다';
  END IF;
  IF {_FOREIGN_KEYS} > 0 THEN
    RAISE EXCEPTION '{TABLE} 를 가리키거나 이 표가 가리키는 FK가 남았다. migration을 다시 실행한다';
  END IF;
  {_INDEX_CHECKS}
  ALTER TABLE {TABLE} RENAME TO {LEGACY};
  ALTER INDEX highway_traffic_snapshots_pkey RENAME TO {LEGACY}_pkey;
  ALTER INDEX uq_highway_traffic_snapshot RENAME TO uq_highway_traffic_snapshot_legacy;
  ALTER INDEX ix_highway_traffic_statistics_observed RENAME TO ix_highway_traffic_statistics_observed_legacy;
  ALTER INDEX ix_highway_traffic_statistics_route_observed RENAME TO ix_highway_traffic_statistics_route_observed_legacy;
  CREATE TABLE {TABLE} (LIKE {LEGACY} INCLUDING DEFAULTS) PARTITION BY RANGE (observed_at);
  ALTER SEQUENCE highway_traffic_snapshots_id_seq OWNED BY {TABLE}.id;
  ALTER TABLE {TABLE} ADD CONSTRAINT uq_highway_traffic_snapshot UNIQUE (source, observed_at, identity_key);
  CREATE INDEX ix_highway_traffic_statistics_observed ON {TABLE} (observed_at, route_no, direction)
    INCLUDE (speed, free_flow_speed);
  CREATE INDEX ix_highway_traffic_statistics_route_observed ON {TABLE} (route_no, observed_at, direction)
    INCLUDE (speed, free_flow_speed);
  EXECUTE 'ALTER TABLE {TABLE} ATTACH PARTITION {LEGACY} FOR VALUES FROM (MINVALUE) TO (' || quote_literal(bound) || ')';
  FOR offset_days IN 0..{PREMAKE_DAYS - 1} LOOP
    day := bound + offset_days * interval '1 day';
    EXECUTE 'CREATE TABLE ' || quote_ident('{TABLE}_p' || to_char(day AT TIME ZONE 'UTC', 'YYYYMMDD'))
            || ' PARTITION OF {TABLE} FOR VALUES FROM (' || quote_literal(day) || ') TO ('
            || quote_literal(day + interval '1 day') || ')';
  END LOOP;
END $$"""

#: downgrade: 모든 분할의 행을 일반 표 하나로 모은다(운영 롤백이 아니다 — 모듈 설명). FK는 NOT VALID, 실행 인덱스는 따로.
MERGE_BACK = f"""DO $$
DECLARE
  part record;
  columns text;
BEGIN
  IF (SELECT relkind FROM pg_class WHERE oid = '{TABLE}'::regclass) <> 'p' THEN RETURN; END IF;
  SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum) INTO columns FROM pg_attribute
   WHERE attrelid = '{TABLE}'::regclass AND attnum > 0 AND NOT attisdropped;
  IF EXISTS (SELECT 1 FROM pg_inherits WHERE inhparent = '{TABLE}'::regclass AND inhrelid = to_regclass('{LEGACY}')) THEN
    ALTER TABLE {TABLE} DETACH PARTITION {LEGACY};
  ELSE
    CREATE TABLE {LEGACY} (LIKE {TABLE} INCLUDING DEFAULTS);
    ALTER TABLE {LEGACY} ADD CONSTRAINT {LEGACY}_pkey PRIMARY KEY (id);
    ALTER TABLE {LEGACY} ADD CONSTRAINT uq_highway_traffic_snapshot_legacy UNIQUE (source, observed_at, identity_key);
    CREATE INDEX ix_highway_traffic_statistics_observed_legacy ON {LEGACY} (observed_at, route_no, direction)
      INCLUDE (speed, free_flow_speed);
    CREATE INDEX ix_highway_traffic_statistics_route_observed_legacy ON {LEGACY} (route_no, observed_at, direction)
      INCLUDE (speed, free_flow_speed);
  END IF;
  ALTER TABLE {LEGACY} DROP CONSTRAINT IF EXISTS {BOUND};
  FOR part IN SELECT inhrelid::regclass AS name FROM pg_inherits WHERE inhparent = '{TABLE}'::regclass LOOP
    EXECUTE 'INSERT INTO {LEGACY} (' || columns || ') SELECT ' || columns || ' FROM ' || part.name::text;
  END LOOP;
  ALTER SEQUENCE highway_traffic_snapshots_id_seq OWNED BY {LEGACY}.id;
  DROP TABLE {TABLE};
  ALTER TABLE {LEGACY} RESET (autovacuum_enabled);
  ALTER TABLE {LEGACY} RENAME TO {TABLE};
  ALTER INDEX {LEGACY}_pkey RENAME TO highway_traffic_snapshots_pkey;
  ALTER INDEX uq_highway_traffic_snapshot_legacy RENAME TO uq_highway_traffic_snapshot;
  ALTER INDEX ix_highway_traffic_statistics_observed_legacy RENAME TO ix_highway_traffic_statistics_observed;
  ALTER INDEX ix_highway_traffic_statistics_route_observed_legacy RENAME TO ix_highway_traffic_statistics_route_observed;
  ALTER TABLE {TABLE} ADD CONSTRAINT highway_traffic_snapshots_collection_run_id_fkey
    FOREIGN KEY (collection_run_id) REFERENCES collection_runs (id) ON DELETE SET NULL NOT VALID;
  ALTER TABLE highway_traffic_current ADD CONSTRAINT highway_traffic_current_snapshot_id_fkey
    FOREIGN KEY (snapshot_id) REFERENCES {TABLE} (id) ON DELETE SET NULL NOT VALID;
END $$"""


def _postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _in_external_transaction() -> bool:
    return bool(getattr(op.get_context(), "_in_external_transaction", False))


def upgrade() -> None:
    if not _postgresql():
        return
    if _in_external_transaction():
        for statement in (REBOUND, VALIDATE_BOUND, *DROP_FOREIGN_KEYS):
            op.execute(statement)
        op.execute(f"DROP INDEX IF EXISTS {RUN_INDEX}")
        op.execute(CUTOVER)
        return
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '60s'")
        try:
            op.execute("SET statement_timeout = 0")
            op.execute(REBOUND)
            op.execute(VALIDATE_BOUND)
            for statement in DROP_FOREIGN_KEYS:
                op.execute(statement)
            op.drop_index(RUN_INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
            op.execute(f"SET statement_timeout = '{CUTOVER_TIMEOUT}'")
            op.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
            _cutover_with_retries()
        finally:
            op.execute("RESET statement_timeout")
            op.execute("RESET lock_timeout")


def _cutover_with_retries() -> None:
    """전환 문장은 잠금을 한 번에 5초만 기다리고 문장 전체가 30초를 넘지 않는다. 잠금을 못 잡으면(55P03) 5초 쉬고 다시 한다
    (최대 24번). 오프라인 SQL은 한 번만 실행한다 — 실패하면 운영자가 스크립트를 다시 실행한다."""
    if op.get_context().as_sql:
        op.execute(CUTOVER)
        return
    import time

    from sqlalchemy.exc import DBAPIError

    for attempt in range(1, ATTEMPTS + 1):
        try:
            op.execute(CUTOVER)
            return
        except DBAPIError as exc:
            code = getattr(getattr(exc, "orig", None), "sqlstate", None) or getattr(getattr(exc, "orig", None), "pgcode", None)
            if code != "55P03" or attempt == ATTEMPTS:
                raise
            time.sleep(RETRY_SLEEP)


def downgrade() -> None:
    if not _postgresql():
        return
    op.execute(MERGE_BACK)
    if _in_external_transaction():
        op.create_index(RUN_INDEX, TABLE, ["collection_run_id"], if_not_exists=True)
        return
    with op.get_context().autocommit_block():
        op.create_index(RUN_INDEX, TABLE, ["collection_run_id"], postgresql_concurrently=True, if_not_exists=True)
