"""고속도로 관측 행의 항목 원본 `raw_item_json`을 지운다(2026-12-04 odroid 실측).

근거(odroid 공용 PostgreSQL 18.6 `kor_travel_forest`, 읽기 전용 조회):

* `highway_traffic_snapshots` 표본(0.05%, 17,862행) 평균 행 743바이트 중 `raw_item_json`이 580바이트(78%)다. 행이 2 KB보다
  작아 TOAST·압축 없이 heap에 그대로 들어가므로 heap 26 GB 중 약 20 GB가 이 열이다.
* 같은 원본이 실행마다 `raw_api_responses`에 있다: 고속도로 원천 저장은 응답 항목 전체(`items`, 같은 `_provider_json(item)`)를
  그 실행의 `raw_api_responses.body_text`에 쓰고, 같은 transaction에서 관측 행을 쓴다. 운영 전수 대조(배포 전): 관측 행이 있는 실행
  4,312개 모두 `krex_traffic_flow` 200 응답이 있고 `collection_run_id`가 빈 행은 0이다(반복 확인 UPDATE가 행의 실행을 그 실행으로
  옮기므로 행의 마지막 확인 실행 응답에 그 관측이 있다).
* 코드는 이 열을 읽지 않는다(공개 `/forest/highways/traffic`도 typed 열만 내보낸다).

원본 응답의 보존: 다음 단계(0056·0057 분할과 `highway_retention_job`)부터 소통 원본 응답은 35일 뒤 지운다. 그 뒤 기존 표에 남은
더 오래된 관측 행(기존 표는 전환 시각 + 35일에 통째로 지운다)에는 원본이 없다.

`DROP COLUMN`은 카탈로그만 바꾼다(표를 다시 쓰지 않는다 — 디스크는 바로 줄지 않는다). 새 행·새 판(UPDATE)부터 이 열 없이(NULL
비트) 쓴다. ACCESS EXCLUSIVE를 기다리는 동안 뒤의 수집 INSERT·조회가 같이 줄을 서므로 한 번에 5초만 기다리고 못 잡으면 5초 쉰 뒤
다시 한다(최대 24번). downgrade는 빈 열을 되살린다(`ADD COLUMN ... NULL`, 즉시). 지운 값은 돌아오지 않는다.
"""

import sqlalchemy as sa

from alembic import op

revision = "0055_highway_drop_raw_item"
down_revision = "0054_highway_uq_time_first"
branch_labels = None
depends_on = None

TABLE = "highway_traffic_snapshots"
COLUMN = "raw_item_json"
LOCK_TIMEOUT = "5s"
ATTEMPTS = 24
RETRY_SLEEP = 5


def _retrying(statement: str) -> str:
    """ACCESS EXCLUSIVE 문장을 짧은 잠금 대기 × 재시도로 감싼 DO 블록(시도마다 subtransaction)."""
    return (
        "DO $$ DECLARE attempt integer := 0; BEGIN "
        f"PERFORM set_config('lock_timeout', '{LOCK_TIMEOUT}', true); "
        f"LOOP BEGIN {statement}; RETURN; "
        "EXCEPTION WHEN lock_not_available THEN attempt := attempt + 1; "
        f"IF attempt >= {ATTEMPTS} THEN RAISE; END IF; PERFORM pg_sleep({RETRY_SLEEP}); "
        "END; END LOOP; END $$"
    )


DROP = _retrying(f"ALTER TABLE {TABLE} DROP COLUMN IF EXISTS {COLUMN}")
RESTORE = _retrying(f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS {COLUMN} JSONB")


def _postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _postgresql():
        with op.batch_alter_table(TABLE) as batch:
            batch.drop_column(COLUMN)
        return
    op.execute(DROP)


def downgrade() -> None:
    if not _postgresql():
        with op.batch_alter_table(TABLE) as batch:
            batch.add_column(sa.Column(COLUMN, sa.JSON(), nullable=True))
        return
    op.execute(RESTORE)
