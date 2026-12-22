"""고속도로 관측 유일 키를 시간 우선 `(source, observed_at, identity_key)`로 바꾼다(2026-12-04 odroid 실측).

근거(odroid 공용 PostgreSQL 18.6 `kor_travel_forest`, 읽기 전용 조회):

* 고속도로 수집 한 번은 같은 `observed_at` 하나로 8,410행을 넣는다(최근 실행 3개 모두 관측 시각 1종). 유일 키
  `(source, identity_key, observed_at)`(4.2 GB)는 identity마다 자기 구간 끝에 한 항목씩 붙으므로 한 실행이 서로 다른 leaf
  약 8,400개를 고친다. checkpoint(15분) 뒤 첫 수정마다 full-page image(8 KB)를 쓰고, 무작위 분할로 leaf가 반쯤 빈다.
  시간 우선이면 같은 실행의 항목이 오른쪽 끝 leaf 수십 개에 모인다.
* 합성(postgres:18, 8,410 identity × 200회 = 168만 행, 0053 뒤 인덱스 구성, 매번 CHECKPOINT 뒤 8,410행 한 묶음):
  WAL 행당 8.7 KB·360 ms → 1.5 KB·120~200 ms. 유일 인덱스 147 → 126 MB.
* `ix_highway_traffic_observed`(272 MB, `observed_at` 하나)는 시간 우선 유일 키와 `ix_highway_traffic_statistics_observed`
  (`observed_at`가 첫 열)가 같은 범위·정렬을 맡으므로 지운다.

수집의 기존 행 조회(`source = ? AND (identity_key, observed_at) IN (...)`)는 세 열이 모두 등호라 열 순서와 상관없이 유일
인덱스를 쓴다.

단계(모두 운영 수집 INSERT·조회를 막지 않거나 순간만 잠근다):

1. `CREATE UNIQUE INDEX CONCURRENTLY uq_highway_traffic_snapshot_tf` — 38 GB 표를 두 번 읽고 정렬한다. 운영에서 수십 분,
   정렬 임시 파일이 최대 약 4 GB 생긴다. 문장 상한을 두지 않고 잠금 대기 상한만 둔다. 실패한 잔재(invalid)는 지우고
   다시 만든다(0053과 같다).
2. 한 문장(DO 블록) 안에서 기존 제약을 지우고 새 인덱스로 같은 이름의 제약을 만든다(`ADD CONSTRAINT ... USING INDEX`는
   인덱스 이름을 제약 이름으로 바꾼다). ACCESS EXCLUSIVE를 순간만 쥔다 — 한 번에 5초만 기다리고 못 잡으면 5초 쉬고 다시
   한다(최대 24번, 약 4분). 옛 인덱스(4.2 GB) 파일은 commit 때 지운다.
   제약이 이미 시간 우선이면 아무것도 하지 않는다(재실행).
3. `DROP INDEX CONCURRENTLY IF EXISTS ix_highway_traffic_observed`.

호출자가 연 transaction 안에서 단계 실행할 때(시험)와 SQLite는 CONCURRENTLY 없이 같은 결과를 만든다.
"""

import sqlalchemy as sa

from alembic import op

revision = "0054_highway_uq_time_first"
down_revision = "0053_hot_scan_indexes"
branch_labels = None
depends_on = None

TABLE = "highway_traffic_snapshots"
CONSTRAINT = "uq_highway_traffic_snapshot"
#: 새 유일 인덱스를 먼저 만드는 임시 이름. 2단계가 제약 이름으로 바꾼다.
STAGED = "uq_highway_traffic_snapshot_tf"
TIME_FIRST = ("source", "observed_at", "identity_key")
IDENTITY_FIRST = ("source", "identity_key", "observed_at")
OBSERVED_INDEX = "ix_highway_traffic_observed"
#: 진행 중 transaction(수집 store·통계 집계)을 기다리는 상한. 넘기면 실패하고 재실행이 이어서 한다.
LOCK_TIMEOUT = "60s"
#: 제약 교체(ACCESS EXCLUSIVE)는 짧게 기다리고 되풀이한다(뒤의 수집 INSERT를 오래 세우지 않는다).
SWAP_LOCK_TIMEOUT = "5s"
SWAP_ATTEMPTS = 24
SWAP_RETRY_SLEEP = 5


def _concurrent() -> bool:
    return op.get_bind().dialect.name == "postgresql" and not getattr(op.get_context(), "_in_external_transaction", False)


def _swap_sql(staged: str, columns: tuple[str, ...]) -> str:
    """제약 `uq_highway_traffic_snapshot`이 `columns` 순서가 아니면 `staged` 인덱스로 바꿔 단다(한 문장, 원자적).

    ACCESS EXCLUSIVE를 기다리는 동안 뒤에 오는 수집 INSERT·조회도 같이 줄을 선다. 그래서 한 번에 `SWAP_LOCK_TIMEOUT`만
    기다리고, 못 잡으면 그 시도만 되돌리고(예외 블록 = subtransaction) `SWAP_RETRY_SLEEP`초 쉰 뒤 다시 한다(최대
    `SWAP_ATTEMPTS`번). 다 실패하면 예외를 그대로 올린다 — migration을 다시 실행하면 이미 만든 인덱스를 그대로 쓴다.
    """
    wanted = ", ".join(columns)
    return (
        "DO $$ DECLARE attempt integer := 0; BEGIN "
        f"IF EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{CONSTRAINT}' "
        f"AND conrelid = '{TABLE}'::regclass AND pg_get_constraintdef(oid) = 'UNIQUE ({wanted})') THEN RETURN; END IF; "
        f"PERFORM set_config('lock_timeout', '{SWAP_LOCK_TIMEOUT}', true); "
        "LOOP BEGIN "
        f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {CONSTRAINT}; "
        f"ALTER TABLE {TABLE} ADD CONSTRAINT {CONSTRAINT} UNIQUE USING INDEX {staged}; "
        "RETURN; "
        "EXCEPTION WHEN lock_not_available THEN attempt := attempt + 1; "
        f"IF attempt >= {SWAP_ATTEMPTS} THEN RAISE; END IF; PERFORM pg_sleep({SWAP_RETRY_SLEEP}); "
        "END; END LOOP; END $$"
    )


def _ensure_unique(name: str, columns: tuple[str, ...]) -> None:
    """유효한 인덱스는 그대로 두고, invalid 잔재는 지운 뒤 다시 만든다(autocommit 블록 안)."""
    is_valid = op.get_bind().scalar(sa.text(
        "SELECT pg_index.indisvalid FROM pg_index WHERE pg_index.indexrelid = pg_catalog.to_regclass(:name)"
    ), {"name": name})
    if is_valid is True:
        return
    if is_valid is False:
        op.drop_index(name, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
    op.create_index(name, TABLE, list(columns), unique=True, postgresql_concurrently=True, if_not_exists=True)


def _constraint_is(columns: tuple[str, ...]) -> bool:
    return op.get_bind().scalar(sa.text(
        "SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name "
        "AND conrelid = pg_catalog.to_regclass(:table)"
    ), {"name": CONSTRAINT, "table": TABLE}) == f"UNIQUE ({', '.join(columns)})"


def _apply_online(staged: str, columns: tuple[str, ...], *, drop_observed: bool) -> None:
    with op.get_context().autocommit_block():
        op.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
        op.execute("SET statement_timeout = 0")
        try:
            if not _constraint_is(columns):
                _ensure_unique(staged, columns)
                op.execute(_swap_sql(staged, columns))
            if drop_observed:
                op.drop_index(OBSERVED_INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
            else:
                _ensure_plain_observed()
        finally:
            op.execute("RESET statement_timeout")
            op.execute("RESET lock_timeout")


def _ensure_plain_observed() -> None:
    is_valid = op.get_bind().scalar(sa.text(
        "SELECT pg_index.indisvalid FROM pg_index WHERE pg_index.indexrelid = pg_catalog.to_regclass(:name)"
    ), {"name": OBSERVED_INDEX})
    if is_valid is True:
        return
    if is_valid is False:
        op.drop_index(OBSERVED_INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
    op.create_index(OBSERVED_INDEX, TABLE, ["observed_at"], postgresql_concurrently=True, if_not_exists=True)


def _apply_in_transaction(columns: tuple[str, ...], *, drop_observed: bool) -> None:
    """시험의 단계 migration·SQLite: 같은 이름으로 제약을 다시 만든다."""
    with op.batch_alter_table(TABLE) as batch:
        batch.drop_constraint(CONSTRAINT, type_="unique")
        batch.create_unique_constraint(CONSTRAINT, list(columns))
    if drop_observed:
        op.drop_index(OBSERVED_INDEX, table_name=TABLE, if_exists=True)
    else:
        op.create_index(OBSERVED_INDEX, TABLE, ["observed_at"], if_not_exists=True)


def upgrade() -> None:
    if not _concurrent():
        _apply_in_transaction(TIME_FIRST, drop_observed=True)
        return
    if op.get_context().as_sql:
        _offline(STAGED, TIME_FIRST, drop_observed=True)
        return
    _apply_online(STAGED, TIME_FIRST, drop_observed=True)


def _offline(staged: str, columns: tuple[str, ...], *, drop_observed: bool) -> None:
    """오프라인 `alembic upgrade --sql`(`psql -v ON_ERROR_STOP=1 -f`로 실행, 0053과 같은 3단계).

    1. (transaction 안) 임시 인덱스가 invalid 잔재면 `<이름>_invalid`로 이름만 바꾼다.
    2. (COMMIT 뒤 transaction 밖) 잠금 상한만 걸고 잔재 DROP, 임시 유일 인덱스 CREATE, 제약 교체(DO 블록), 시간 인덱스
       DROP 또는 CREATE — 인덱스 문장은 모두 CONCURRENTLY. CREATE INDEX CONCURRENTLY는 조건문 안에 둘 수 없어 제약이 이미
       원하는 순서여도 임시 인덱스를 만들고, 교체가 일어나지 않았으면 바로 지운다(오프라인 스크립트는 이전 버전에서만 돈다).
    3. (다시 BEGIN 안) 제약이 원하는 순서가 아니거나 잔재가 남았으면 예외로 버전 전진을 막는다.
    """
    op.execute(
        f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_index WHERE indexrelid = pg_catalog.to_regclass('{staged}') "
        f"AND NOT indisvalid) THEN IF pg_catalog.to_regclass('{staged}_invalid') IS NOT NULL THEN RAISE EXCEPTION "
        f"'{staged}_invalid 가 이미 있다. DROP INDEX CONCURRENTLY {staged}_invalid 뒤 다시 실행'; END IF; "
        f"ALTER INDEX {staged} RENAME TO {staged}_invalid; END IF; END $$"
    )
    with op.get_context().autocommit_block():
        op.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
        op.execute("SET statement_timeout = 0")
        op.drop_index(f"{staged}_invalid", table_name=TABLE, postgresql_concurrently=True, if_exists=True)
        op.create_index(staged, TABLE, list(columns), unique=True, postgresql_concurrently=True, if_not_exists=True)
        op.execute(_swap_sql(staged, columns))
        # 제약이 이미 원하는 순서였으면 위 CREATE가 만든 임시 인덱스가 남는다.
        op.drop_index(staged, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
        if drop_observed:
            op.drop_index(OBSERVED_INDEX, table_name=TABLE, postgresql_concurrently=True, if_exists=True)
        else:
            op.create_index(OBSERVED_INDEX, TABLE, ["observed_at"], postgresql_concurrently=True, if_not_exists=True)
        op.execute("RESET statement_timeout")
        op.execute("RESET lock_timeout")
    wanted = ", ".join(columns)
    op.execute(
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{CONSTRAINT}' "
        f"AND conrelid = '{TABLE}'::regclass AND pg_get_constraintdef(oid) = 'UNIQUE ({wanted})') THEN "
        f"RAISE EXCEPTION '{CONSTRAINT} 가 ({wanted}) 순서가 아니라 버전을 올리지 않는다'; END IF; "
        f"IF pg_catalog.to_regclass('{staged}_invalid') IS NOT NULL THEN RAISE EXCEPTION "
        f"'{staged}_invalid 잔재가 남았다. DROP INDEX CONCURRENTLY {staged}_invalid 뒤 다시 실행'; END IF; END $$"
    )


def downgrade() -> None:
    """identity 우선 유일 키와 `ix_highway_traffic_observed`를 되살린다.

    운영에서는 38 GB 표를 다시 읽고 정렬하는 CONCURRENTLY 생성이 두 번이라 오래 걸린다. 롤백은 downgrade 대신
    `alembic stamp 0053_hot_scan_indexes`로 한다: 0053 코드는 같은 이름의 유일 제약과 등호 조회만 쓰므로 시간 우선 키로도
    그대로 동작한다.
    """
    if not _concurrent():
        _apply_in_transaction(IDENTITY_FIRST, drop_observed=False)
        return
    staged = "uq_highway_traffic_snapshot_if"
    if op.get_context().as_sql:
        _offline(staged, IDENTITY_FIRST, drop_observed=False)
        return
    _apply_online(staged, IDENTITY_FIRST, drop_observed=False)
