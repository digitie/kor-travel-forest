# ruff: noqa: E501
"""Upgrade the ops console action store for Common Python 1.7.0 (operator resolution parity).

Common 1.7.0 `ActionStore` reads `ops_action.resolution_actor`·`resolution_reason`, so this must run before the app.
The upgrade freezes Common `store_patch_sql` at ddee2322418d (py-v1.7.0) for
`LedgerConfig(namespace_key=0x4B545452, schema="ops_console")` (no separate runtime role, as in 0067).
Downgrade runs Common `store_patch_downgrade_sql` (common #254): back to the 0067 (dev10) shape, refusing (SQLSTATE 55000)
while operator-resolved rows exist.
"""

from alembic import op

revision = "0070_ops_console_store_parity"
down_revision = "0069_admin_settings"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    for statement in UPGRADE_SQL:
        op.execute(statement)


def downgrade() -> None:
    """공용 `store_patch_downgrade_sql`(common #254)로 1.7.0 패치를 되돌려 0067(dev10) 모양으로 돌린다.

    0067이 이미 dev10 모양(재조회 확정 열·정비 UPDATE 권한)을 만들었으므로 정확한 역연산이다(dev10 열은 남긴다).
    운영자 확정 행(`resolved_by = 'operator'`)이 있으면 감사 기록을 잃으므로 SQLSTATE 55000으로 거절하고 아무것도
    바꾸지 않는다. 첫 문장이 `ops_action`을 잠그므로 alembic 트랜잭션 안에서 돈다. 앱(1.7 `ActionStore`)을 내린 뒤 실행한다.
    """
    if op.get_context().dialect.name != "postgresql":
        return
    from kortravelcommon.ops.events import LedgerConfig
    from kortravelcommon.ops.store import store_patch_downgrade_sql

    op.execute("SET LOCAL lock_timeout = '5s'")
    for statement in store_patch_downgrade_sql(LedgerConfig(namespace_key=0x4B545452, schema="ops_console")):
        op.execute(statement)


UPGRADE_SQL: tuple[str, ...] = (
    """ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolved_by text NULL""",
    """ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolved_request_id text NULL""",
    """ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolution_actor text NULL""",
    """ALTER TABLE ops_console.ops_action ADD COLUMN IF NOT EXISTS resolution_reason text NULL""",
    """ALTER TABLE ops_console.ops_action DROP CONSTRAINT IF EXISTS ops_action_resolved_by_check""",
    """ALTER TABLE ops_console.ops_action ADD CONSTRAINT ops_action_resolved_by_check CHECK (resolved_by IN ('requery', 'operator'))""",
    """ALTER TABLE ops_console.ops_action DROP CONSTRAINT IF EXISTS ops_action_operator_resolution""",
    """ALTER TABLE ops_console.ops_action ADD CONSTRAINT ops_action_operator_resolution CHECK ((resolved_by IS NOT DISTINCT FROM 'operator') = (resolution_actor IS NOT NULL) AND (resolution_reason IS NULL OR resolved_by = 'operator'))""",
    """CREATE INDEX IF NOT EXISTS ops_action_target_idx ON ops_console.ops_action (target_kind, target_id, created_at DESC, id DESC)""",
    """CREATE OR REPLACE FUNCTION ops_console.ops_action_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    -- 첫 시도의 진행 중 거절만(lease 안 — 만료된 시도는 효과가 있었을 수 있다)
    IF OLD.state = 'in_progress' AND OLD.attempt = 1 AND OLD.lease_until >= pg_catalog.now() THEN
      RETURN OLD;
    END IF;
    IF OLD.state = 'done' AND ((false) OR pg_catalog.pg_has_role(
         current_user, (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID),
         'MEMBER')) THEN
      RETURN OLD;  -- 보존 삭제(purge_older_than)는 정비 역할만
    END IF;
    RAISE EXCEPTION 'ops_action: 완료된 감사 행은 지울 수 없다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 확정 표시(재조회·운영자)는 unknown → 확정 전이에서만 붙는다(위조·떼기 금지).
  IF (NEW.resolved_by IS DISTINCT FROM OLD.resolved_by
      OR NEW.resolved_request_id IS DISTINCT FROM OLD.resolved_request_id
      OR NEW.resolution_actor IS DISTINCT FROM OLD.resolution_actor
      OR NEW.resolution_reason IS DISTINCT FROM OLD.resolution_reason)
     AND NOT (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done'
              AND NEW.result IS DISTINCT FROM 'unknown'
              AND NEW.resolved_by IN ('requery', 'operator')) THEN
    RAISE EXCEPTION 'ops_action: 확정 표시는 unknown 확정에서만 바꿀 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 정비 역할(표 소유자 아님)은 purge 전 lease 만료 시도를 unknown(202)으로 확정하는 것만 한다.
  IF (false) AND NOT pg_catalog.pg_has_role(current_user,
       (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID), 'MEMBER') THEN
    IF OLD.state = 'in_progress' AND OLD.lease_until < pg_catalog.now()
       AND NEW.state = 'done' AND NEW.result = 'unknown' AND NEW.http_status = 202
       AND NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
       AND NEW.effect IS NOT DISTINCT FROM OLD.effect
       AND NEW.reason_code IS NOT DISTINCT FROM OLD.reason_code THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'ops_action: 정비 역할은 만료 시도의 unknown 확정만 할 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 같은 시도 안의 전이(renew·완료·lease 만료 확정·같은 시도의 늦은 확정): 시도·토큰 고정
  IF NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
     AND ((OLD.state = 'in_progress' AND NEW.state = 'done')
          OR (OLD.state = 'in_progress' AND NEW.state = 'in_progress'
              AND OLD.lease_until >= pg_catalog.now())  -- 만료된 lease는 되살리지 않는다
          OR (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done')) THEN
    RETURN NEW;
  END IF;
  -- recover: unknown → 새 시도(시도 +1, 새 토큰)
  IF OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'in_progress'
     AND NEW.attempt = OLD.attempt + 1
     AND NEW.attempt_token IS DISTINCT FROM OLD.attempt_token THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'ops_action: 허용되지 않는 상태 전이 % → %', OLD.state, NEW.state
    USING ERRCODE = 'insufficient_privilege';
END
$fn$""",
)
