"""돌발 사건 identity를 응답 순번에서 발생 일시·노선·방향·유형으로 바꾸고 사건 행을 둔다(INCIDENT-IDENTITY-SERIESNM, ADR-020).

근거(odroid 읽기 전용, 2026-12-12): `highway_incident_snapshots` 71만 행·1.3 GB(heap 1.08 GB, 행 평균 약 1.5 KB 인라인)·identity
392개. identity `series:{seriesNM}`의 `seriesNM`은 KREX 0611 응답 안 순번이라 같은 `series:N`에 매 주기 다른 사건이 들어왔다 —
하루(2026-12-11 UTC) 운영 원본 응답 120개를 재생하면 옛 코드가 새 상태 행 10,992개(운영 실제와 같은 수)와 넓은 행 재관측
UPDATE 11,869번(HOT 0)을 쓴다. 응답에는 사건 ID가 없다(원본 키 24개 전수 확인).

변경:

1. `highway_incidents` — 사건(identity)당 한 행: 최신 상태 행 id, 노선, 처음·마지막 확인 시각. 재관측은 이 좁은 행의
   `last_seen_at`만 올린다(넓은 상태 행을 다시 쓰지 않는다). 활성 집합·지도·통계가 `last_seen_at` 인덱스로 고른다(그래서
   재관측 갱신은 HOT이 아니다 — 모델 설명). 장소 지도 입력이라 `kt_places_revision` 문장 trigger와 revision 행(`places.highway_incidents`)을 단다.
2. 기존 상태 행을 새 identity로 다시 묶는다(PostgreSQL):
   - identity 식은 `forest_collection._incident_identity`와 같다(발생 일시·노선이 있으면
     `acc:{일자} {시각}|{노선}|{방향}|{유형 코드}`, 없으면 일시·노선·지점·문구의 sha256).
   - 같은 identity·같은 관측 시각의 행은 마지막 확인(`collected_at`)이 가장 늦은 행을 둔다.
     같은 확인 시각이면 ID가 가장 작은 행을 택한다. 상태와 확인 시각은 같은 행에서 가져온다.
   - identity마다 관측 시각 순서로 상태(`_incident_state` 열 — 응답 순번·원본 JSON 제외)가 앞 행과 같은 연속 구간을 한 상태
     행으로 합친다. 그 행의 `observed_at`은 구간의 처음, `collected_at`은 구간 행들의 마지막 확인 중 가장 늦은 값이다.
   - 사건 행은 마지막 구간을 최신 상태로 가리키고, 처음 확인 = 첫 관측, 마지막 확인 = 전체 행의 마지막 확인이다. 그래서
     migration 직후에도 마지막 성공 수집이 본 사건이 service export 활성 집합·지도에 그대로 나온다.
   다시 묶은 결과를 임시 표에 먼저 만들고(상태 행 표에는 읽기 잠금만), 그 다음 상태 행 표를 비우고(ACCESS EXCLUSIVE) 채운다.
   운영 크기는 원본 1.3 GB를 한 번 읽는다 — 배포는 수집을 멈춘 뒤 한다(`docs/runbooks/deployment.md`).
3. 상태 행 인덱스: 활성 집합·지도가 쓰던 `ix_highway_incidents_source_collected`·`ix_highway_incidents_recent_cover`를 지우고
   (이제 사건 행에서 고른다) 보존 정리용 `ix_highway_incidents_collected_at`을 만든다.

downgrade: 사건 행 표를 지우고 인덱스를 되돌린다. 다시 묶은 상태 행은 옛 identity(`series:N`)로 되돌릴 수 없다 — 옛 코드는
새 identity를 그대로 identity로 쓰고, 최신 상태 행의 `collected_at`을 사건 행의 마지막 확인으로 맞춰 둔다.
"""
from uuid import uuid4

import sqlalchemy as sa

from alembic import op

revision = "0066_highway_incident_identity"
down_revision = "0065_ops_console_bridge"
branch_labels = None
depends_on = None

COMPONENT = "places.highway_incidents"
ACTIONS = ("INSERT", "UPDATE", "DELETE", "TRUNCATE")
STATE = ("occurred_date", "occurred_time", "incident_type", "incident_type_code", "direction", "message", "point_name",
         "route_no", "route_name", "process_status", "process_status_code", "latitude", "longitude", "congestion_length")
COPIED = (*STATE, "series_no", "raw_item_json")

#: `forest_collection._incident_identity`와 같은 식(시험이 두 식의 결과를 비교한다).
IDENTITY_SQL = """CASE
    WHEN nullif(occurred_date, '') IS NOT NULL AND nullif(occurred_time, '') IS NOT NULL AND nullif(route_no, '') IS NOT NULL
    THEN 'acc:' || occurred_date || ' ' || occurred_time || '|' || route_no || '|' || coalesce(direction, '')
         || '|' || coalesce(incident_type_code, '')
    ELSE 'incident:' || encode(sha256(convert_to(concat_ws('|', coalesce(occurred_date, ''), coalesce(occurred_time, ''),
         coalesce(route_no, ''), coalesce(point_name, ''), coalesce(message, '')), 'UTF8')), 'hex')
END"""


def _rebuild() -> None:
    state_row = "ROW(" + ", ".join(STATE) + ")"
    columns = ", ".join(COPIED)
    # 구간 계산은 좁은 열로만 한다(원본 JSON까지 정렬·window에 싣으면 운영 크기 1.3 GB를 몇 번 옮긴다). 구간마다 대표 행
    # (구간의 첫 행) id만 고른 뒤 원래 행에서 나머지 열을 붙인다.
    op.execute(f"""
        CREATE TEMP TABLE incident_runs ON COMMIT DROP AS
        WITH keyed AS (
            SELECT DISTINCT ON (source, new_key, observed_at) id, source, new_key, observed_at, collected_at, {", ".join(STATE)}
            FROM (SELECT s.id, s.source, s.observed_at, s.collected_at, {", ".join("s." + name for name in STATE)},
                         {IDENTITY_SQL} AS new_key
                  FROM highway_incident_snapshots s) k
            ORDER BY source, new_key, observed_at, collected_at DESC, id
        ), marked AS (
            SELECT *, CASE WHEN lag({state_row}) OVER w IS NOT DISTINCT FROM {state_row} THEN 0 ELSE 1 END AS starts
            FROM keyed WINDOW w AS (PARTITION BY source, new_key ORDER BY observed_at)
        ), grouped AS (
            SELECT *, sum(starts) OVER (PARTITION BY source, new_key ORDER BY observed_at
                                        ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS run_no
            FROM marked
        ), runs AS (
            SELECT id, source, new_key, observed_at, run_no, route_no,
                   max(collected_at) OVER (PARTITION BY source, new_key, run_no) AS run_last_seen,
                   row_number() OVER (PARTITION BY source, new_key, run_no ORDER BY observed_at, id) AS run_position
            FROM grouped
        )
        SELECT id, source, new_key, observed_at, run_no, route_no, run_last_seen FROM runs WHERE run_position = 1
    """)
    op.execute(f"""
        CREATE TEMP TABLE incident_rebuild ON COMMIT DROP AS
        SELECT r.id, s.collection_run_id, r.source, r.new_key, r.observed_at, r.run_last_seen, {", ".join("s." + c for c in COPIED)}
        FROM incident_runs r JOIN highway_incident_snapshots s ON s.id = r.id
    """)
    op.execute("""
        CREATE TEMP TABLE incident_rebuild_events ON COMMIT DROP AS
        SELECT DISTINCT ON (source, new_key) source, new_key, route_no, id AS latest_snapshot_id,
               min(observed_at) OVER (PARTITION BY source, new_key) AS first_seen_at,
               max(run_last_seen) OVER (PARTITION BY source, new_key) AS last_seen_at
        FROM incident_runs ORDER BY source, new_key, run_no DESC
    """)
    # 여기부터 상태 행 표 ACCESS EXCLUSIVE(TRUNCATE) — 다시 묶은 행(운영 추정 수만 행)만 넣는다.
    op.execute("TRUNCATE highway_incident_snapshots")
    op.execute(f"""
        INSERT INTO highway_incident_snapshots (id, collection_run_id, source, identity_key, observed_at, collected_at, {columns})
        SELECT id, collection_run_id, source, new_key, observed_at, run_last_seen, {columns} FROM incident_rebuild
    """)
    op.execute("""
        INSERT INTO highway_incidents (source, identity_key, route_no, latest_snapshot_id, first_seen_at, last_seen_at)
        SELECT source, new_key, route_no, latest_snapshot_id, first_seen_at, last_seen_at FROM incident_rebuild_events
    """)


def upgrade() -> None:
    postgresql = op.get_bind().dialect.name == "postgresql"
    if postgresql:
        # 수집·조회가 표를 쥐고 있으면 오래 기다리지 않고 실패한다(배포는 수집을 멈춘 뒤 다시 실행).
        op.execute("SET LOCAL lock_timeout = '10s'")
        op.execute("DROP TABLE IF EXISTS highway_incidents")
    op.create_table(
        "highway_incidents",
        sa.Column("source", sa.String(40), primary_key=True),
        sa.Column("identity_key", sa.String(240), primary_key=True),
        sa.Column("route_no", sa.String(40), nullable=True),
        sa.Column("latest_snapshot_id", sa.Integer(), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_highway_incidents_last_seen_at", "highway_incidents", ["last_seen_at"])
    if postgresql:
        _rebuild()
    else:
        # 시험용 SQLite는 옛 identity 행을 남기지 않는다(다시 묶는 식은 PostgreSQL 전용).
        op.execute("DELETE FROM highway_incident_snapshots")
    op.drop_index("ix_highway_incidents_recent_cover", table_name="highway_incident_snapshots")
    op.drop_index("ix_highway_incidents_source_collected", table_name="highway_incident_snapshots")
    op.create_index("ix_highway_incidents_collected_at", "highway_incident_snapshots", ["collected_at"])
    op.bulk_insert(
        sa.table("reference_export_input_revisions", sa.column("component", sa.String()),
                 sa.column("epoch", sa.String()), sa.column("revision", sa.BigInteger())),
        [{"component": COMPONENT, "epoch": str(uuid4()), "revision": 0}],
    )
    if postgresql:
        for action in ACTIONS:
            op.execute(f"CREATE TRIGGER kt_places_revision_{action.lower()} AFTER {action} "
                       "ON public.highway_incidents FOR EACH STATEMENT EXECUTE FUNCTION public.kt_places_revision()")
        op.execute("ANALYZE highway_incident_snapshots")
        op.execute("ANALYZE highway_incidents")


def downgrade() -> None:
    postgresql = op.get_bind().dialect.name == "postgresql"
    if postgresql:
        op.execute("SET LOCAL lock_timeout = '10s'")
        op.execute("""
            UPDATE highway_incident_snapshots s SET collected_at = r.last_seen_at
            FROM highway_incidents r WHERE r.latest_snapshot_id = s.id AND s.collected_at < r.last_seen_at
        """)
    op.drop_index("ix_highway_incidents_collected_at", table_name="highway_incident_snapshots")
    op.create_index("ix_highway_incidents_source_collected", "highway_incident_snapshots", ["source", "collected_at"])
    op.create_index("ix_highway_incidents_recent_cover", "highway_incident_snapshots", ["collected_at"],
                    postgresql_include=["id", "source", "identity_key", "observed_at"])
    op.drop_table("highway_incidents")
    op.execute(sa.text("DELETE FROM reference_export_input_revisions WHERE component = :component")
               .bindparams(component=COMPONENT))
