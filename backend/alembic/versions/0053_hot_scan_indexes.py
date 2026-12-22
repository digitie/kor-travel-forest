"""운영 공용 PostgreSQL의 반복 순차 탐색·쓰기 증폭을 줄이는 인덱스 정리(2026-12-03 odroid 실측).

근거(odroid `pg_stat_user_tables`·`pg_stat_statements`, 통계 초기화 2026-11-17 이후, 읽기 전용 조회):

* `collection_runs` 순차 탐색 22,319회·읽은 행 3.4억. 표는 1.8만 행뿐인데 `status = 'running'` 조건에 맞는 인덱스가 없어
  Dagster 회수(`reconcile_collection_runs`, 36,093회·평균 65.9ms·회당 388블록)와 교통 상태의 실행 중 목록이 표 전체를 읽는다.
  `(status, id)` 인덱스로 실행 중 행(평소 0~2개)만 읽는다. 질의는 `'running'`을 literal로 내서
  (`app.models.COLLECTION_RUN_RUNNING`) prepared statement가 generic plan으로 바뀌어도 이 인덱스를 고른다.
* `collection_runs`의 trigger별 마지막 시작(정체 경보 등, 43,676회)은 `started_at` 인덱스를 거꾸로 읽으며 다른 trigger 행을 거른다
  (드문 trigger면 표 끝까지). `(trigger, started_at)`로 한 항목만 읽는다.
* `highway_traffic_snapshots`(38 GB, 인덱스 8개 12 GB) INSERT가 400행 문장당 평균 672ms, 16일 WAL 103 GB(행당 7.1 KB).
  키 첫 열이 시간이 아닌 인덱스는 5분마다 들어오는 약 4,000행이 서로 다른 leaf에 흩어지고, checkpoint 뒤 첫 수정마다 full-page
  image를 쓴다. 그중 `ix_highway_traffic_conzone_observed`(949 MB)와 `ix_highway_traffic_route_observed`(482 MB)는 11-17 이후
  사용 0회이고 코드에 콘존 조건 질의가 없으며, 노선 조건 질의는 앞 두 열이 같은 `ix_highway_traffic_statistics_route_observed`나
  시간 우선 `ix_highway_traffic_statistics_observed`가 맡는다(운영 EXPLAIN 확인). 둘을 지운다.

모든 DDL은 CONCURRENTLY라 수집 INSERT·조회를 막지 않는다. 대신 진행 중인 transaction이 끝나기를 기다리므로 연결에
`lock_timeout`·`statement_timeout`을 둔다(0015와 같은 방식). 시간을 넘기면 migration이 실패하고 다시 실행하면 이어서 끝낸다:
실패한 CREATE INDEX CONCURRENTLY가 남긴 invalid 인덱스는 지우고 다시 만들고(0050과 같은 방식), DROP은 `IF EXISTS`다.
호출자가 연 transaction 안에서 단계 실행할 때(시험)와 SQLite는 일반 CREATE/DROP INDEX를 쓴다.
"""

import sqlalchemy as sa

from alembic import op

revision = "0053_hot_scan_indexes"
down_revision = "0052_run_field_completeness"
branch_labels = None
depends_on = None

#: 만들 인덱스: (이름, 표, 열).
CREATED = (
    ("ix_collection_runs_status_id", "collection_runs", ("status", "id")),
    ("ix_collection_runs_trigger_started", "collection_runs", ("trigger", "started_at")),
)
#: 지울 인덱스: (이름, 표, 열). downgrade가 같은 정의로 되살린다.
DROPPED = (
    ("ix_highway_traffic_conzone_observed", "highway_traffic_snapshots", ("conzone_id", "observed_at")),
    ("ix_highway_traffic_route_observed", "highway_traffic_snapshots", ("route_no", "observed_at")),
)
#: 진행 중 transaction(수집 store·통계 집계)을 기다리는 상한. 넘기면 실패하고 재실행이 이어서 한다.
LOCK_TIMEOUT = "60s"
#: 문장 상한. collection_runs 인덱스 생성(수만 행)과 DROP INDEX CONCURRENTLY(표를 읽지 않는다)는 몇 초면 끝난다.
STATEMENT_TIMEOUT = "300s"


def _concurrent() -> bool:
    return op.get_bind().dialect.name == "postgresql" and not getattr(op.get_context(), "_in_external_transaction", False)


def _bound(statement_timeout: str) -> None:
    op.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
    op.execute(f"SET statement_timeout = '{statement_timeout}'")


def _unbound() -> None:
    op.execute("RESET statement_timeout")
    op.execute("RESET lock_timeout")


def _ensure(name: str, table: str, columns: tuple[str, ...]) -> None:
    """유효한 인덱스는 그대로 두고, invalid 잔재는 지운 뒤 다시 만든다(autocommit 블록 안)."""
    is_valid = op.get_bind().scalar(sa.text(
        "SELECT pg_index.indisvalid FROM pg_index WHERE pg_index.indexrelid = pg_catalog.to_regclass(:name)"
    ), {"name": name})
    if is_valid is True:
        return
    if is_valid is False:
        op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)
    op.create_index(name, table, list(columns), postgresql_concurrently=True, if_not_exists=True)


def _apply(create: tuple, drop: tuple, statement_timeout: str) -> None:
    with op.get_context().autocommit_block():
        _bound(statement_timeout)
        try:
            for name, table, columns in create:
                _ensure(name, table, columns)
            for name, table, _columns in drop:
                op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)
        finally:
            _unbound()


def upgrade() -> None:
    if not _concurrent():
        for name, table, columns in CREATED:
            op.create_index(name, table, list(columns), if_not_exists=True)
        for name, table, _columns in DROPPED:
            op.drop_index(name, table_name=table, if_exists=True)
        return
    if op.get_context().as_sql:
        _offline_upgrade()
        return
    _apply(CREATED, DROPPED, STATEMENT_TIMEOUT)


def _offline_upgrade() -> None:
    """오프라인 `alembic upgrade --sql`(0050과 같은 3단계, `psql -v ON_ERROR_STOP=1 -f`로 실행).

    1. (transaction 안) 만들 인덱스가 invalid 잔재면 `<이름>_invalid`로 이름만 바꾼다(유효한 인덱스는 그대로).
    2. (COMMIT 뒤 transaction 밖) 잠금·문장 상한을 걸고 잔재 DROP, CREATE, 지울 인덱스 DROP — 모두 CONCURRENTLY.
    3. (다시 BEGIN 안) 만들 인덱스가 없거나 invalid이거나 잔재가 남았거나, 지울 인덱스가 아직 있으면 예외로 버전 전진을 막는다.
    """
    for name, _table, _columns in CREATED:
        old = f"{name}_invalid"
        op.execute(
            f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_index WHERE indexrelid = pg_catalog.to_regclass('{name}') "
            f"AND NOT indisvalid) THEN IF pg_catalog.to_regclass('{old}') IS NOT NULL THEN RAISE EXCEPTION "
            f"'{old} 가 이미 있다. DROP INDEX CONCURRENTLY {old} 뒤 다시 실행'; END IF; "
            f"ALTER INDEX {name} RENAME TO {old}; END IF; END $$"
        )
    with op.get_context().autocommit_block():
        _bound(STATEMENT_TIMEOUT)
        for name, table, columns in CREATED:
            op.drop_index(f"{name}_invalid", table_name=table, postgresql_concurrently=True, if_exists=True)
            op.create_index(name, table, list(columns), postgresql_concurrently=True, if_not_exists=True)
        for name, table, _columns in DROPPED:
            op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)
        _unbound()
    for name, _table, _columns in CREATED:
        old = f"{name}_invalid"
        op.execute(
            f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_index WHERE indexrelid = pg_catalog.to_regclass('{name}') "
            f"AND indisvalid) THEN RAISE EXCEPTION '{name} 인덱스가 없거나 invalid라 버전을 올리지 않는다'; END IF; "
            f"IF pg_catalog.to_regclass('{old}') IS NOT NULL THEN RAISE EXCEPTION "
            f"'{old} 잔재가 남았다(DROP 실패). DROP INDEX CONCURRENTLY {old} 뒤 다시 실행'; END IF; END $$"
        )
    for name, _table, _columns in DROPPED:
        op.execute(
            f"DO $$ BEGIN IF pg_catalog.to_regclass('{name}') IS NOT NULL THEN RAISE EXCEPTION "
            f"'{name} 가 아직 있다(DROP 실패). DROP INDEX CONCURRENTLY {name} 뒤 다시 실행'; END IF; END $$"
        )


def downgrade() -> None:
    """만든 두 인덱스를 지우고 지운 두 인덱스를 되살린다.

    되살리기는 38 GB 표를 끝까지 읽는 CREATE INDEX CONCURRENTLY라 운영에서 수십 분 걸릴 수 있어 문장 상한을 두지 않는다
    (잠금 대기 상한만 둔다). 오프라인 downgrade는 invalid 잔재를 확인하지 못하므로 운영자가 `pg_index.indisvalid`를 본다.
    """
    if not _concurrent():
        for name, table, _columns in CREATED:
            op.drop_index(name, table_name=table, if_exists=True)
        for name, table, columns in DROPPED:
            op.create_index(name, table, list(columns), if_not_exists=True)
        return
    if op.get_context().as_sql:
        with op.get_context().autocommit_block():
            _bound("0")
            for name, table, _columns in CREATED:
                op.drop_index(name, table_name=table, postgresql_concurrently=True, if_exists=True)
            for name, table, columns in DROPPED:
                op.create_index(name, table, list(columns), postgresql_concurrently=True, if_not_exists=True)
            _unbound()
        return
    _apply(DROPPED, CREATED, "0")
