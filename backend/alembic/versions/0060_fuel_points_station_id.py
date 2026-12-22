"""유가 통계 point의 주유소 조인을 정수 열로 바꾸고 인덱스를 줄인다(2026-12-11 odroid 읽기 전용 조사).

근거(`kor_travel_geo`의 클러스터 `pg_stat_statements`를 forest dbid로 거른 값, 표·인덱스 통계는 11-09부터):

* 공개 가격 분포의 시군구 유종 등급 문장(`product_grades_statement`)이 평균 8.8초(최근 창 22초/회). 운영 EXPLAIN ANALYZE
  37.8초: 조인 `fuel_stations.id = CASE WHEN source = 'opinet_browser' THEN station_key::int END`는 기본키를 쓰지만 계획기가
  식의 선택도를 모르고 조인 등가 클래스도 생기지 않아, 같은 시군구 조건의 주유소 두 입력(시군구 251곳 × 셀프 150곳)을
  곱으로 묶고 그 37,650쌍마다 point 기본키를 찾았다(쌍당 0.8 ms — 아래 팽창한 인덱스).
* `fuel_statistics_points`: 실제 행 3만(공개 세대 하나)·heap 11 MB에 인덱스 205 MB(기본키 114 MB·bbox 68 MB). 정리가
  못 따라가던 때(54세대 156만 행)에 커진 페이지가 그대로 남았다. INSERT는 행 단위 169만 회(executemany).
* `ix_fuel_statistics_points_generation (source, generated_at)`은 `..._generation_product (source, generated_at,
  product_code)`의 앞부분과 같다(둘 다 기본키와 별도로 모든 point를 한 번 더 담는다).

변경:

1. `fuel_station_id integer GENERATED ALWAYS AS (...) STORED` 추가 — 오피넷 point의 `station_key`(= str(fuel_stations.id))를 DB가
   정수로 계산해 저장한다(고속도로 휴게소·숫자가 아닌 키는 NULL). 쓰는 쪽은 넣지 않으므로 채우기·빈 구간이 없고, 옛 이미지가
   migrate 뒤에 게시해도 값이 찬다. 코드는 이 열로 조인한다(`station_for_point`). FK는 두지 않는다(파생 표).
   열 추가가 표를 다시 쓰며 모든 인덱스를 새로 만든다 — 팽창한 bbox 인덱스(68 MB)도 이때 돌아온다.
2. 기본키를 `(source, station_key, product_code, generated_at)` → `(source, generated_at, product_code, station_key)`로 바꾼다.
   공개 읽기·정리는 늘 "세대(+유종)"라 기본키 앞부분을 쓰고, 같은 앞부분의 `ix_fuel_statistics_points_generation`·
   `ix_fuel_statistics_points_generation_product`를 지운다(인덱스 4개 → 2개, 로컬 게시 WAL 42 → 36 MB). 주유소 하나의
   point 읽기(`station_key`만)는 PostgreSQL 18 skip scan(세대 × 유종 몇 번)이다. 새 세대가 기본키 오른쪽에 쌓이고 지운
   페이지는 VACUUM 뒤 재사용되어 정상 상태 크기는 세대 약 3개 분량이다(로컬 16주기: 기본키 8.9 MB, 예전 인덱스 4개 합 8.3 MB —
   개수는 줄고 합은 비슷하다).

표 하나의 짧은 ACCESS EXCLUSIVE다(표 다시 쓰기·기본키 재생성 한 transaction, 3만 행이라 1초 안팎). 잠금은 5초씩 최대 24번
재시도한다. 그동안 공개 유가 화면 읽기와 통계 게시가 잠깐 기다린다. downgrade는 열을 지우고 예전 기본키·인덱스 둘을 되살린다.
"""

from alembic import op

revision = "0060_fuel_points_station_id"
down_revision = "0059_forest_write_diet"
branch_labels = None
depends_on = None

TABLE = "fuel_statistics_points"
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


#: `app.models.FUEL_POINT_STATION_ID_SQL`과 같은 식(migration은 모델을 import하지 않고 값을 고정한다).
STATION_ID_SQL = (
    "CASE WHEN source = 'opinet_browser' AND length(station_key) BETWEEN 1 AND 9 "
    "AND trim(station_key, '0123456789') = '' THEN CAST(station_key AS INTEGER) END"
)

UPGRADE = _retrying(
    f"ALTER TABLE {TABLE} ADD COLUMN IF NOT EXISTS fuel_station_id integer GENERATED ALWAYS AS ({STATION_ID_SQL}) STORED; "
    f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS fuel_statistics_points_pkey; "
    f"ALTER TABLE {TABLE} ADD CONSTRAINT fuel_statistics_points_pkey "
    "PRIMARY KEY (source, generated_at, product_code, station_key); "
    "DROP INDEX IF EXISTS ix_fuel_statistics_points_generation; "
    "DROP INDEX IF EXISTS ix_fuel_statistics_points_generation_product;"
)

DOWNGRADE = _retrying(
    f"ALTER TABLE {TABLE} DROP CONSTRAINT IF EXISTS fuel_statistics_points_pkey; "
    f"ALTER TABLE {TABLE} ADD CONSTRAINT fuel_statistics_points_pkey "
    "PRIMARY KEY (source, station_key, product_code, generated_at); "
    f"CREATE INDEX IF NOT EXISTS ix_fuel_statistics_points_generation ON {TABLE} (source, generated_at); "
    "CREATE INDEX IF NOT EXISTS ix_fuel_statistics_points_generation_product "
    f"ON {TABLE} (source, generated_at, product_code); "
    f"ALTER TABLE {TABLE} DROP COLUMN IF EXISTS fuel_station_id;"
)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(UPGRADE)
    op.execute(f"ANALYZE {TABLE}")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(DOWNGRADE)
