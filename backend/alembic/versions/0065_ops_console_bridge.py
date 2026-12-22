"""공용 운영 콘솔 Dagster 브리지 산출 표 — `ops_console` 스키마(OPS-CONSOLE-ADOPT PR②).

정본은 kor-travel-common `docs/architecture/ops-console.md` §6.1(브리지 산출)·§8(실패 서명)·§11(보존)이다. common 생성기가
이 네 표를 만들지 않으므로 forest 소유 DDL이고(geo `0034_ops_console_bridge`와 같은 모양), 문장은 이 파일 안에 얼린다.

- `ops_run_summary`: 끝난 run 한 행(카탈로그 통계·job 상세 원천, 보존 90일).
- `ops_failure_signature`: 실패 서명 묶음(첫·마지막 발생, 횟수, ack·mute, 보존 마지막 발생 뒤 180일).
- `ops_failure_occurrence`: 서명별 발생 run(보존 90일).
- `ops_alert_delivery`: 경보 전달 기록(pending → sent/failed/suppressed, UNIQUE(signature, run_id, channel), 보존 90일).

쓰는 곳은 API lifespan의 브리지 leader(`app/core/ops_bridge.py`) 하나다. 보존 삭제는 `app/core/ops_console.py` `RETENTION`.
새 표만 만들고 기존 표는 잠그지 않는다. DB 역할이 하나(소유자 = runtime)라 grant는 없다(0064와 같음).

SQLite(개발 기본 create_all)에서는 아무것도 하지 않는다.

Revision ID: 0065_ops_console_bridge
Revises: 0064_ops_console
"""

from alembic import op

revision = "0065_ops_console_bridge"
down_revision = "0064_ops_console"
branch_labels = None
depends_on = None

SCHEMA = "ops_console"

FROZEN_STATEMENTS: tuple[str, ...] = (
    """CREATE TABLE ops_console.ops_run_summary (
  run_id        text        PRIMARY KEY,
  job_key       text        NOT NULL,
  status        text        NOT NULL,
  trigger_kind  text        NOT NULL CHECK (trigger_kind IN ('schedule', 'sensor', 'action', 'reexecution', 'manual')),
  trigger_name  text        NULL,
  parent_run_id text        NULL,
  started_at    timestamptz NULL,
  ended_at      timestamptz NULL,
  duration_ms   bigint      NULL CHECK (duration_ms IS NULL OR duration_ms >= 0),
  signature     text        NULL,
  max_cpu_pct   double precision NULL,
  max_rss_bytes bigint      NULL,
  recorded_at   timestamptz NOT NULL DEFAULT now()
)""",
    """CREATE TABLE ops_console.ops_failure_signature (
  signature       text        PRIMARY KEY,
  components      jsonb       NOT NULL,
  job_keys        text[]      NOT NULL,
  first_seen_at   timestamptz NOT NULL,
  last_seen_at    timestamptz NOT NULL,
  count_total     bigint      NOT NULL CHECK (count_total >= 1),
  last_run_id     text        NOT NULL,
  sample_message  text        NULL,
  state           text        NOT NULL CHECK (state IN ('open', 'acked', 'resolved')),
  ack_by          text        NULL,
  ack_at          timestamptz NULL,
  ack_memo        text        NULL,
  mute_until      timestamptz NULL,
  last_alerted_at timestamptz NULL
)""",
    """CREATE TABLE ops_console.ops_failure_occurrence (
  run_id    text        PRIMARY KEY,
  signature text        NOT NULL REFERENCES ops_console.ops_failure_signature (signature) ON DELETE CASCADE,
  job_key   text        NOT NULL,
  at        timestamptz NOT NULL
)""",
    """CREATE TABLE ops_console.ops_alert_delivery (
  delivery_id     bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  signature       text        NOT NULL REFERENCES ops_console.ops_failure_signature (signature) ON DELETE CASCADE,
  run_id          text        NOT NULL,
  channel         text        NOT NULL,
  status          text        NOT NULL CHECK (status IN ('pending', 'sent', 'failed', 'suppressed')),
  attempts        smallint    NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  error_code      text        NULL,
  next_attempt_at timestamptz NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  sent_at         timestamptz NULL,
  CONSTRAINT ops_alert_delivery_once UNIQUE (signature, run_id, channel)
)""",
    """CREATE INDEX ops_run_summary_job_ended_idx ON ops_console.ops_run_summary (job_key, ended_at DESC)""",
    """CREATE INDEX ops_run_summary_recorded_idx ON ops_console.ops_run_summary (recorded_at)""",
    """CREATE INDEX ops_failure_signature_last_seen_idx ON ops_console.ops_failure_signature (last_seen_at DESC)""",
    """CREATE INDEX ops_failure_occurrence_signature_at_idx ON ops_console.ops_failure_occurrence (signature, at DESC)""",
    """CREATE INDEX ops_failure_occurrence_at_idx ON ops_console.ops_failure_occurrence (at)""",
    """CREATE INDEX ops_alert_delivery_due_idx ON ops_console.ops_alert_delivery (next_attempt_at)
  WHERE status IN ('pending', 'failed')""",
    """CREATE INDEX ops_alert_delivery_created_idx ON ops_console.ops_alert_delivery (created_at)""",
    """REVOKE ALL ON TABLE ops_console.ops_run_summary FROM PUBLIC""",
    """REVOKE ALL ON TABLE ops_console.ops_failure_signature FROM PUBLIC""",
    """REVOKE ALL ON TABLE ops_console.ops_failure_occurrence FROM PUBLIC""",
    """REVOKE ALL ON TABLE ops_console.ops_alert_delivery FROM PUBLIC""",
)

#: 지우는 순서(자식 → 부모).
TABLES = ("ops_alert_delivery", "ops_failure_occurrence", "ops_failure_signature", "ops_run_summary")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    for statement in FROZEN_STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    for table in TABLES:
        op.execute(f"DROP TABLE IF EXISTS {SCHEMA}.{table}")
