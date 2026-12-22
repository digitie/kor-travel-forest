"""쓰기마다 비용만 내고 읽는 곳이 없는 인덱스·FK·중복 열을 지우고, 대상별 영수증 조회 인덱스를 만든다(2026-12-11 odroid 실측).

근거(odroid 공용 PostgreSQL 18.6 `kor_travel_forest`, 읽기 전용 — `kor_travel_geo`의 클러스터 `pg_stat_statements`를 forest
dbid로 거른 값(2026-11-17부터)과 `pg_stat_user_tables`·`pg_stat_user_indexes`(서버 시작 2026-11-09부터)):

* `raw_api_responses` — `source = ? AND endpoint = ? ORDER BY received_at DESC, id DESC LIMIT 1`(장소 위치 보강·카카오 장소·항만
  호출이 대상마다 마지막 영수증을 본다) 62만 회·평균 36 ms·누적 22,431초. 인덱스가 `source` 하나라 그 원천의 응답(최대 6만 행)을
  모두 읽어 정렬했다. → `(source, endpoint, received_at DESC, id DESC)`와 하루 호출 수용 `(source, received_at)`. `source` 단독은
  둘이 대신한다.
* `fuel_price_snapshots`(heap 5.9 GB·인덱스 9개 1.6 GB, 수집당 약 6만 행 upsert) — upsert 1,685문장 평균 6.0초·누적 10,180초·
  WAL 39 GB(행당 약 11.6 KB).
  - `raw_item_json`이 행 평균 1,068바이트 중 985바이트(92%, 표본 0.1%)다. 그 수집 시점의 주유소 항목 원본 전체를 유종마다 다시
    쓴 값이다. 코드는 이 열을 읽지 않는다. → 열 삭제. **지우면 수집별 원본 이력이 없어진다**: `fuel_stations.raw_item_json`은 수집마다
    덮어써 마지막 원본만 남고, 오피넷 `raw_api_responses`에는 원본 본문이 아니라 건수만 남는다. 원본 이력이 필요해지면 이 열 대신
    수집 단위 원본 보관(압축 파일 등)을 따로 둔다.
  - 쓰기만 하는 인덱스: `ix_fuel_prices_latest_lookup`(347 MB, 사용 0 — 전 이력 재계산은 시험·수동 복구뿐),
    `ix_fuel_prices_station_collected`(93 MB, 0), `ix_fuel_prices_product_collected`(47 MB, 0), `ix_fuel_prices_product_observed`
    (104 MB, 3), `ix_fuel_prices_collection_run_id`(43 MB, 119 — 저장 전후 개수 세기에만 썼다. 이제 RETURNING으로 센다). → 삭제.
  - `collection_run_id` → `collection_runs` FK: 행마다 `SELECT ... FOR KEY SHARE`(클러스터 누적 4,330만 회·3,636초 중 이 표 몫).
    실행 행은 지우지 않으므로 ON DELETE SET NULL도 일하지 않는다. → FK 삭제(열은 둔다).
* `fuel_latest_prices`(6만 행) — 수집마다 모든 행의 세대 표지 `collected_at`·`snapshot_id`를 바꾼다. UPDATE 344만 회 중 HOT 6만
  (1.7%): `snapshot_id` 인덱스(19 MB, 사용 99)에 걸려 HOT이 될 수 없었다. 그 인덱스와 FK(`fuel_price_snapshots` CASCADE — 원본을
  지우는 경로가 없다)는 갱신마다 인덱스 쓰기와 행마다 FK 확인만 낸다. → FK·인덱스 삭제, `fillfactor=50`(새 페이지부터 — 다음
  수집이 모든 행을 새 판으로 옮기며 절반씩 빈 페이지에 놓는다).
* `highway_incident_snapshots`(인덱스 9개) — 수집마다 재관측 행의 `collected_at`을 한 행씩 UPDATE(43만 회·HOT 0). 같은 첫 열을 가진
  인덱스가 있는 `ix_highway_incidents_collected_at`(recent_cover가 대신)·`ix_highway_incidents_observed`(statistics_observed가 대신)와
  사용 0인 `ix_highway_incidents_collection_run_id`, 그리고 `collection_runs` FK를 지운다. 행 단위 문장 자체는 코드에서 묶음으로 바꿨다.
* `highway_traffic_five_minute_statistics` — `ix_highway_traffic_five_minute_statistics_bucket_route`(67 MB)가 유일 키
  `uq_highway_traffic_five_minute_statistics`(48 MB)와 같은 열·같은 순서다. → 삭제.

단계마다 따로 commit한다(0057과 같은 이유 — 한 transaction이면 앞 단계의 ACCESS EXCLUSIVE(`collection_runs`·`raw_api_responses`·
`fuel_latest_prices`)를 마지막 CLUSTER가 끝날 때까지 쥐어 모든 수집기·관리 실행 목록·공개 유가 지도가 멈춘다). 각 문장은 잠금을
한 번에 5초만 기다리고, 못 잡거나(55P03) 교착으로 끊기면(40P01) 5초 쉬고 그 문장만 다시 한다(최대 24번). 인덱스 생성·삭제는
`CONCURRENTLY`(앞선 실패가 남긴 INVALID 인덱스는 지우고 다시 만든다). FK·열 삭제는 카탈로그만 바꾸는 순간 잠금이다.

마지막 단계는 `CLUSTER fuel_price_snapshots USING fuel_price_snapshots_pkey`(id 순서 = 이미 물리 순서)와 `ANALYZE`다. 열 삭제만으로는
기존 행 값(heap 5.9 GB의 약 92%)이 남고, 새 작은 행(약 90바이트)이 기존 페이지마다 남은 몇백 바이트 틈으로 흩어져 들어가 checkpoint
뒤 첫 수정마다 그 페이지 전체(8 KB)를 WAL에 쓴다(로컬 실측: 수집 한 번의 heap FPI 20 MB → 225 MB). 다시 쓰면(지운 열 값은 NULL로
다시 쓰인다) 공간이 돌아오고 새 행이 끝에 붙는다. 다시 쓰는 동안 **`fuel_price_snapshots`만** ACCESS EXCLUSIVE다(유가 가격 이력·
통계 조회와 유가 수집이 기다린다. 로컬 188만 행 7초, 운영 542만 행은 수십 초~수 분 예상). 배포 절차는 `docs/runbooks/deployment.md`.

downgrade도 단계마다 commit한다. 인덱스는 CONCURRENTLY로 되살리고(운영 542만 행에 다섯 개 — 수 분), FK는 NOT VALID로 되살린다(검증
읽기 없음). 열은 빈 채로 돌아온다(지운 원본 값은 돌아오지 않는다). 호출자가 연 transaction 안에서 실행하면(시험) 같은 문장을
CONCURRENTLY 없이 차례로 실행한다. SQLite 시험 schema는 ORM 모델(`create_all`)이 만든다.
"""

from alembic import op

revision = "0059_forest_write_diet"
down_revision = "0058_highway_current_set"
branch_labels = None
depends_on = None

LOCK_TIMEOUT = "5s"
ATTEMPTS = 24
RETRY_SLEEP = 5
#: 다시 해도 되는 실패: 잠금 대기 초과, 교착 감지로 끊김.
RETRYABLE = frozenset({"55P03", "40P01"})


class Index:
    """CONCURRENTLY로 만들 인덱스(이름, 표, 정의)."""

    def __init__(self, name: str, table: str, definition: str) -> None:
        self.name, self.table, self.definition = name, table, definition

    def sql(self, concurrently: bool) -> str:
        return (f"CREATE INDEX {'CONCURRENTLY ' if concurrently else ''}IF NOT EXISTS {self.name} "
                f"ON {self.table} {self.definition}")


class DropIndex:
    def __init__(self, name: str) -> None:
        self.name = name

    def sql(self, concurrently: bool) -> str:
        return f"DROP INDEX {'CONCURRENTLY ' if concurrently else ''}IF EXISTS {self.name}"


#: 업그레이드 단계. 문자열은 한 문장(따로 commit), Index·DropIndex는 CONCURRENTLY 문장이다.
UPGRADE = (
    # raw_api_responses: 대상별 마지막 영수증·원천별 하루 호출 수.
    Index("ix_raw_api_responses_source_endpoint_received", "raw_api_responses",
          "(source, endpoint, received_at DESC, id DESC)"),
    Index("ix_raw_api_responses_source_received", "raw_api_responses", "(source, received_at)"),
    DropIndex("ix_raw_api_responses_source"),
    # fuel_latest_prices: HOT을 막던 snapshot_id 인덱스와 그 FK.
    "ALTER TABLE fuel_latest_prices DROP CONSTRAINT IF EXISTS fuel_latest_prices_snapshot_id_fkey",
    DropIndex("ix_fuel_latest_prices_snapshot_id"),
    "ALTER TABLE fuel_latest_prices SET (fillfactor = 50)",
    # fuel_price_snapshots: FK·쓰기 전용 인덱스·중복 원본 열.
    "ALTER TABLE fuel_price_snapshots DROP CONSTRAINT IF EXISTS fuel_price_snapshots_collection_run_id_fkey",
    DropIndex("ix_fuel_prices_latest_lookup"),
    DropIndex("ix_fuel_prices_station_collected"),
    DropIndex("ix_fuel_prices_product_collected"),
    DropIndex("ix_fuel_prices_product_observed"),
    DropIndex("ix_fuel_prices_collection_run_id"),
    "ALTER TABLE fuel_price_snapshots DROP COLUMN IF EXISTS raw_item_json",
    # highway_incident_snapshots: FK와 대신하는 인덱스가 있거나 쓰지 않는 인덱스.
    "ALTER TABLE highway_incident_snapshots DROP CONSTRAINT IF EXISTS highway_incident_snapshots_collection_run_id_fkey",
    DropIndex("ix_highway_incidents_collected_at"),
    DropIndex("ix_highway_incidents_observed"),
    DropIndex("ix_highway_incidents_collection_run_id"),
    # 5분 통계: 유일 키와 같은 열의 인덱스.
    DropIndex("ix_highway_traffic_five_minute_statistics_bucket_route"),
)

#: 마지막 단계(따로 commit): 표 다시 쓰기와 통계 갱신. 잠금은 fuel_price_snapshots 하나.
REWRITE = (
    "CLUSTER fuel_price_snapshots USING fuel_price_snapshots_pkey",
    "ANALYZE fuel_price_snapshots",
)

DOWNGRADE = (
    Index("ix_highway_traffic_five_minute_statistics_bucket_route", "highway_traffic_five_minute_statistics",
          "(bucket_start, route_no_key, direction_key)"),
    Index("ix_highway_incidents_collected_at", "highway_incident_snapshots", "(collected_at)"),
    Index("ix_highway_incidents_observed", "highway_incident_snapshots", "(observed_at)"),
    Index("ix_highway_incidents_collection_run_id", "highway_incident_snapshots", "(collection_run_id)"),
    "ALTER TABLE highway_incident_snapshots DROP CONSTRAINT IF EXISTS highway_incident_snapshots_collection_run_id_fkey",
    "ALTER TABLE highway_incident_snapshots ADD CONSTRAINT highway_incident_snapshots_collection_run_id_fkey "
    "FOREIGN KEY (collection_run_id) REFERENCES collection_runs(id) ON DELETE SET NULL NOT VALID",
    "ALTER TABLE fuel_price_snapshots SET WITHOUT CLUSTER",
    "ALTER TABLE fuel_price_snapshots ADD COLUMN IF NOT EXISTS raw_item_json JSONB",
    Index("ix_fuel_prices_collection_run_id", "fuel_price_snapshots", "(collection_run_id)"),
    Index("ix_fuel_prices_product_observed", "fuel_price_snapshots", "(product_code, observed_at)"),
    Index("ix_fuel_prices_product_collected", "fuel_price_snapshots", "(product_code, collected_at)"),
    Index("ix_fuel_prices_station_collected", "fuel_price_snapshots", "(fuel_station_id, collected_at)"),
    Index("ix_fuel_prices_latest_lookup", "fuel_price_snapshots",
          "(fuel_station_id, product_code, collected_at DESC, id DESC)"),
    "ALTER TABLE fuel_price_snapshots DROP CONSTRAINT IF EXISTS fuel_price_snapshots_collection_run_id_fkey",
    "ALTER TABLE fuel_price_snapshots ADD CONSTRAINT fuel_price_snapshots_collection_run_id_fkey "
    "FOREIGN KEY (collection_run_id) REFERENCES collection_runs(id) ON DELETE SET NULL NOT VALID",
    "ALTER TABLE fuel_latest_prices RESET (fillfactor)",
    Index("ix_fuel_latest_prices_snapshot_id", "fuel_latest_prices", "(snapshot_id)"),
    "ALTER TABLE fuel_latest_prices DROP CONSTRAINT IF EXISTS fuel_latest_prices_snapshot_id_fkey",
    "ALTER TABLE fuel_latest_prices ADD CONSTRAINT fuel_latest_prices_snapshot_id_fkey "
    "FOREIGN KEY (snapshot_id) REFERENCES fuel_price_snapshots(id) ON DELETE CASCADE NOT VALID",
    Index("ix_raw_api_responses_source", "raw_api_responses", "(source)"),
    DropIndex("ix_raw_api_responses_source_received"),
    DropIndex("ix_raw_api_responses_source_endpoint_received"),
)


def _drop_invalid(index: Index) -> str:
    """앞선 CREATE INDEX CONCURRENTLY 실패가 남긴 INVALID 인덱스(IF NOT EXISTS가 건너뛴다)를 지운다."""
    return (f"DO $$ BEGIN IF EXISTS (SELECT 1 FROM pg_index WHERE indexrelid = to_regclass('{index.name}') "
            f"AND NOT indisvalid) THEN EXECUTE 'DROP INDEX {index.name}'; END IF; END $$")


def _in_external_transaction() -> bool:
    return bool(getattr(op.get_context(), "_in_external_transaction", False))


def _execute_retrying(statement: str) -> None:
    """한 문장을 잠금 5초 대기로 실행하고, 잠금 대기 초과·교착이면 5초 쉬고 그 문장만 다시 한다(최대 24번).

    autocommit 연결이라 실패한 문장은 그 문장만 되돌린다. 오프라인 SQL은 한 번만 낸다(실패하면 운영자가 다시 실행한다 — 모든
    문장이 멱등이다).
    """
    if op.get_context().as_sql:
        op.execute(statement)
        return
    import time

    from sqlalchemy.exc import DBAPIError

    for attempt in range(1, ATTEMPTS + 1):
        try:
            op.execute(statement)
            return
        except DBAPIError as exc:
            orig = getattr(exc, "orig", None)
            code = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
            if code not in RETRYABLE or attempt == ATTEMPTS:
                raise
            time.sleep(RETRY_SLEEP)


def _run(steps) -> None:
    if _in_external_transaction():
        for step in steps:
            op.execute(step if isinstance(step, str) else step.sql(concurrently=False))
        return
    with op.get_context().autocommit_block():
        op.execute(f"SET lock_timeout = '{LOCK_TIMEOUT}'")
        op.execute("SET statement_timeout = 0")
        try:
            for step in steps:
                if isinstance(step, Index):
                    _execute_retrying(_drop_invalid(step))
                _execute_retrying(step if isinstance(step, str) else step.sql(concurrently=True))
        finally:
            op.execute("RESET statement_timeout")
            op.execute("RESET lock_timeout")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    _run(UPGRADE)
    _run(REWRITE)


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    _run(DOWNGRADE)
