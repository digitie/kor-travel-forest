"""고속도로 관측 이력 분할 전환의 준비: 기존 표에 전환 시각 상한 CHECK를 달고 검증한다(온라인, 0055 코드와 호환).

0057이 기존 표(38 GB)를 다시 읽지 않고 분할 부모에 `FOR VALUES FROM (MINVALUE) TO (T)`로 붙이려면 그 범위를 증명하는 **검증된**
CHECK가 있어야 한다. 검증은 표를 한 번 끝까지 읽으므로(운영 heap 26 GB) 0057의 짧은 전환과 나눈다.

1. `ADD CONSTRAINT ck_highway_traffic_snapshots_legacy_bound CHECK (observed_at < T) NOT VALID` — 카탈로그만, ACCESS EXCLUSIVE를
   순간 잡는다. 기다리는 동안 뒤의 수집 INSERT·조회가 같이 줄을 서므로 한 번에 5초만 기다리고 못 잡으면 5초 쉰 뒤 다시 한다(최대
   24번). T는 지금부터 72~96시간 뒤의 UTC 자정이다(기존 행에 원천 시각 오류로 더 늦은 관측이 있으면 그 다음 자정). 이미 있고 T가
   24시간 넘게 남았으면 그대로 쓴다(재실행).
2. `VALIDATE CONSTRAINT` — SHARE UPDATE EXCLUSIVE라 수집 INSERT·조회를 막지 않는다. 문장 상한 없이 표를 한 번 읽는다.

**주의**: NOT VALID CHECK도 새 행에는 바로 적용된다. 0057 전환 전에 T가 지나면 수집 INSERT(`observed_at >= T`)가 실패한다. 0057은
T가 1시간 안으로 다가왔으면 새 T로 1·2를 다시 한다. 0057을 미루어야 하면 `ALTER TABLE highway_traffic_snapshots DROP CONSTRAINT
ck_highway_traffic_snapshots_legacy_bound`(즉시)로 풀고 다시 이 migration부터 한다.

downgrade는 CHECK를 지운다(즉시). 호출자가 연 transaction 안에서 단계 실행할 때(시험)는 같은 문장을 그 transaction에서 차례로 실행한다.
SQLite는 분할이 없다.
"""

from alembic import op

revision = "0056_highway_partition_bound"
down_revision = "0055_highway_drop_raw_item"
branch_labels = None
depends_on = None

TABLE = "highway_traffic_snapshots"
BOUND = "ck_highway_traffic_snapshots_legacy_bound"
LOCK_TIMEOUT = "5s"
ATTEMPTS = 24
RETRY_SLEEP = 5

_IS_PLAIN = f"(SELECT relkind FROM pg_class WHERE oid = '{TABLE}'::regclass) = 'r'"


def _retrying(body: str) -> str:
    """ACCESS EXCLUSIVE 문장들을 짧은 잠금 대기 × 재시도로 감싼 plpgsql 조각(시도마다 subtransaction)."""
    return (f"PERFORM set_config('lock_timeout', '{LOCK_TIMEOUT}', true); attempt := 0; "
            f"LOOP BEGIN {body} EXIT; EXCEPTION WHEN lock_not_available THEN attempt := attempt + 1; "
            f"IF attempt >= {ATTEMPTS} THEN RAISE; END IF; PERFORM pg_sleep({RETRY_SLEEP}); END; END LOOP;")


#: 1. 전환 시각 T의 CHECK(NOT VALID). 이미 분할이면 아무것도 하지 않는다. 0057도 같은 문장을 쓴다(T가 너무 가까울 때).
ADD_BOUND = f"""DO $$
DECLARE
  bound timestamptz;
  validated boolean;
  latest timestamptz;
  wanted timestamptz;
  attempt integer;
BEGIN
  IF NOT {_IS_PLAIN} THEN RETURN; END IF;
  SELECT max(observed_at) INTO latest FROM {TABLE};
  wanted := date_trunc('day', (now() AT TIME ZONE 'UTC') + interval '4 days') AT TIME ZONE 'UTC';
  IF latest IS NOT NULL THEN
    wanted := greatest(wanted, date_trunc('day', (latest AT TIME ZONE 'UTC') + interval '1 day') AT TIME ZONE 'UTC');
  END IF;
  SELECT substring(pg_get_constraintdef(oid) FROM '''([^'']+)''')::timestamptz, convalidated INTO bound, validated
    FROM pg_constraint WHERE conname = '{BOUND}' AND conrelid = '{TABLE}'::regclass;
  IF bound IS NOT NULL AND bound >= now() + interval '24 hours' AND (validated OR bound > latest) THEN RETURN; END IF;
  {_retrying(
      f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {BOUND}; "
      f"EXECUTE 'ALTER TABLE {TABLE} ADD CONSTRAINT {BOUND} CHECK (observed_at < ' || quote_literal(wanted) "
      f"|| '::timestamptz) NOT VALID';")}
END $$"""

#: 2. 기존 행 검증(표 한 번 읽기, 쓰기를 막지 않는다).
VALIDATE_BOUND = f"""DO $$
BEGIN
  IF {_IS_PLAIN} AND EXISTS (SELECT 1 FROM pg_constraint WHERE conname = '{BOUND}'
                             AND conrelid = '{TABLE}'::regclass AND NOT convalidated) THEN
    ALTER TABLE {TABLE} VALIDATE CONSTRAINT {BOUND};
  END IF;
END $$"""

DROP_BOUND = f"""DO $$
DECLARE
  attempt integer;
BEGIN
  IF NOT {_IS_PLAIN} THEN RETURN; END IF;
  {_retrying(f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS {BOUND};")}
END $$"""


def _postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _in_external_transaction() -> bool:
    return bool(getattr(op.get_context(), "_in_external_transaction", False))


def upgrade() -> None:
    if not _postgresql():
        return
    if _in_external_transaction():
        op.execute(ADD_BOUND)
        op.execute(VALIDATE_BOUND)
        return
    with op.get_context().autocommit_block():
        # VALIDATE의 SHARE UPDATE EXCLUSIVE 대기 상한(autovacuum은 양보한다). 검증 읽기 자체에는 문장 상한이 없다.
        op.execute("SET lock_timeout = '60s'")
        op.execute("SET statement_timeout = 0")
        try:
            op.execute(ADD_BOUND)
            op.execute(VALIDATE_BOUND)
        finally:
            op.execute("RESET statement_timeout")
            op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _postgresql():
        return
    op.execute(DROP_BOUND)
