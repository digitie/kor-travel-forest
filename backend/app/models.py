from __future__ import annotations

from kortravelcommon.reverse_address import reverse_address_tables

from datetime import date, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    BigInteger,
    CheckConstraint,
    Computed,
    Date,
    DateTime,
    Float,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Identity,
    Integer,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Text,
    UniqueConstraint,
    event,
    literal,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class PublicParkingLot(Base):
    """전국주차장표준데이터. 공항 잔여면 관측과 분리한 주차장 기준정보다."""

    __tablename__ = "public_parking_lots"
    __table_args__ = (
        UniqueConstraint("source", "source_key", name="uq_public_parking_lot_source_key"),
        Index("ix_public_parking_lots_current", "source", "last_seen_at", "id"),
        Index("ix_public_parking_lots_bbox", "source", "last_seen_at", "longitude", "latitude"),
        CheckConstraint("capacity IS NULL OR capacity >= 0", name="ck_public_parking_capacity"),
    )

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), Identity(), primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    source_key: Mapped[str] = mapped_column(Text)
    provider_id: Mapped[str | None] = mapped_column(Text, nullable=True)
    name: Mapped[str] = mapped_column(Text)
    category: Mapped[str | None] = mapped_column(Text, nullable=True)
    parking_type: Mapped[str | None] = mapped_column(Text, nullable=True)
    road_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    land_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    capacity: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fee_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    basic_minutes: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    basic_fee: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    additional_minutes: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    additional_fee: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    daily_minutes: Mapped[float | None] = mapped_column(Numeric(10, 3), nullable=True)
    daily_fee: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    monthly_fee: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    operating_days: Mapped[str | None] = mapped_column(Text, nullable=True)
    opening_hours_json: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    payment_methods: Mapped[str | None] = mapped_column(Text, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone: Mapped[str | None] = mapped_column(Text, nullable=True)
    institution_name: Mapped[str | None] = mapped_column(Text, nullable=True)
    institution_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    disabled_parking: Mapped[str | None] = mapped_column(Text, nullable=True)
    reference_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    raw_json: Mapped[dict[str, Any]] = mapped_column(JSON().with_variant(JSONB, "postgresql"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# 파생 주소는 원천 주소·좌표와 분리해 같은 소비자 DB에 저장한다.
reverse_address_tables(Base.metadata)


JSON_TYPE = JSON().with_variant(JSONB, "postgresql")


class Airport(Base):
    __tablename__ = "airports"
    __table_args__ = (
        UniqueConstraint("code", name="uq_airports_code"),
        Index("ix_airports_code", "code"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(10))
    name_ko: Mapped[str] = mapped_column(String(120))
    name_en: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source: Mapped[str] = mapped_column(String(30))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    parking_lots: Mapped[list["ParkingLot"]] = relationship(back_populates="airport")


class ParkingLot(Base):
    __tablename__ = "parking_lots"
    __table_args__ = (
        UniqueConstraint("airport_id", "source_lot_id", name="uq_parking_lot_source"),
        UniqueConstraint("id", "airport_id", name="uq_parking_lot_id_airport"),
        Index(
            "uq_parking_lot_legacy_source",
            "airport_id",
            "legacy_source_lot_id",
            unique=True,
            postgresql_where=text("legacy_source_lot_id IS NOT NULL"),
            sqlite_where=text("legacy_source_lot_id IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    airport_id: Mapped[int] = mapped_column(ForeignKey("airports.id", ondelete="CASCADE"), index=True)
    source_lot_id: Mapped[str] = mapped_column(String(120))
    legacy_source_lot_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    name: Mapped[str] = mapped_column(String(120))
    terminal: Mapped[str | None] = mapped_column(String(40), nullable=True)
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    total_spaces_hint: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    airport: Mapped[Airport] = relationship(back_populates="parking_lots")
    snapshots: Mapped[list["ParkingSnapshot"]] = relationship(back_populates="parking_lot")


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    __table_args__ = (
        # 채움률 기준선·운영 상태가 trigger마다 "보고서가 있는 최근 실행"을 거꾸로 한 행만 읽는다(0052).
        Index("ix_collection_runs_field_completeness", "trigger", "id",
              postgresql_where=text("field_completeness IS NOT NULL"),
              sqlite_where=text("field_completeness IS NOT NULL")),
        # 실행 중 행(평소 0~2개)만 읽는다: Dagster 회수·유가 진행 중 확인·교통 상태 실행 중 목록(0053).
        # 질의는 `COLLECTION_RUN_RUNNING` literal을 쓴다 — 아래 상수 설명.
        Index("ix_collection_runs_status_id", "status", "id"),
        # trigger별 마지막 시작(정체 경보·KRIC·일반철도·provider 상태)을 한 항목으로 읽는다(0053).
        Index("ix_collection_runs_trigger_started", "trigger", "started_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(30))
    trigger: Mapped[str] = mapped_column(String(30))
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)

    # API DTO는 그대로 두고 worker 소유권/회수 경계만 내부적으로 연결한다.
    orchestrator_run_id: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: 이 실행이 저장한 배치의 필드 채움률 보고서(원천 이름 → 보고서). 다음 실행의 기준선이다(`services/field_completeness.py`).
    field_completeness: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


#: `collection_runs.status = 'running'`의 오른쪽 값. 바인드 변수가 아니라 SQL literal로 낸다(0053).
#: asyncpg prepared statement가 generic plan으로 바뀌면 `status = $n`의 선택도를 상태 종류 수로만 짐작해(약 1/6)
#: `ix_collection_runs_status_id` 대신 기본키를 끝까지 훑는다(합성 1.8만 행: 372블록 대 3블록). literal이면 통계로 'running'이
#: 드문 값임을 알아 어느 계획에서나 이 인덱스를 고른다.
COLLECTION_RUN_RUNNING = literal("running", String(30), literal_execute=True)


class RawApiResponse(Base):
    __tablename__ = "raw_api_responses"
    __table_args__ = (
        # 대상별 마지막 영수증(`source`·`endpoint`의 가장 최근 `received_at`·`id`)을 찾는다. 장소 위치 보강은 실행마다 대상
        # 수천 개를 한 건씩 확인한다(0059 — 예전에는 `source` 인덱스로 그 원천의 응답을 모두 정렬했다).
        Index("ix_raw_api_responses_source_endpoint_received", "source", "endpoint",
              text("received_at DESC"), text("id DESC")),
        # 원천별 하루 호출 수·최근 실패를 센다.
        Index("ix_raw_api_responses_source_received", "source", "received_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection_run_id: Mapped[int | None] = mapped_column(
        ForeignKey("collection_runs.id", ondelete="SET NULL"),
        index=True,
    )
    source: Mapped[str] = mapped_column(String(40))
    endpoint: Mapped[str] = mapped_column(String(255))
    request_params_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)
    status_code: Mapped[int] = mapped_column(Integer)
    body_text: Mapped[str] = mapped_column(Text)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    parse_status: Mapped[str] = mapped_column(String(30))
    parse_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class HighwayTrafficSnapshot(Base):
    """고속도로 소통 관측 이력. PostgreSQL에서는 `observed_at` 하루 범위 분할 표다(0056).

    분할 부모에는 기본키가 없고(분할 표의 기본키는 분할 열을 포함해야 한다) 시간 우선 유일 키가 행을 식별한다. 수집의 갱신은
    이 키로 한다(`id`로 갱신하면 분할마다 id 인덱스가 없어 순차 탐색이 된다). ORM 기본키 `id`는 SQLite 시험 schema와 매퍼용이다.
    분할 만들기·보존 정리는 `app.services.highway_retention`. 분할 표(`*_legacy`, `*_pYYYYMMDD`)는 Alembic 비교에서 뺀다.
    """

    __tablename__ = "highway_traffic_snapshots"
    __table_args__ = (
        # 시간 우선(0054): 한 수집이 같은 `observed_at`로 넣는 수천 행이 오른쪽 끝 leaf 몇 개에 모인다. identity 우선이면
        # 행마다 다른 leaf를 고쳐 checkpoint 뒤 full-page image가 행 수만큼 생긴다. `observed_at` 단독 인덱스는 이 키와
        # 아래 시간 우선 통계 인덱스가 대신해 0054에서 지웠다.
        UniqueConstraint(
            "source",
            "observed_at",
            "identity_key",
            name="uq_highway_traffic_snapshot",
        ),
        # `(route_no, observed_at)`·`(conzone_id, observed_at)` 인덱스는 0053에서 지웠다: 운영 사용 0회이고 노선 조건 질의는
        # 아래 두 통계 인덱스가 맡는다. 시간이 첫 열이 아닌 인덱스는 5분 묶음 INSERT마다 leaf가 흩어져 WAL을 키운다.
        Index(
            "ix_highway_traffic_statistics_route_observed",
            "route_no",
            "observed_at",
            "direction",
            postgresql_include=["speed", "free_flow_speed"],
        ),
        Index(
            "ix_highway_traffic_statistics_observed",
            "observed_at",
            "route_no",
            "direction",
            postgresql_include=["speed", "free_flow_speed"],
        ),
        # `collection_run_id` FK·인덱스는 0056에서 지웠다(출처 표시만, `collection_runs` 행은 지우지 않는다).
        {"postgresql_partition_by": "RANGE (observed_at)"},
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    identity_key: Mapped[str] = mapped_column(String(240))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    route_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    route_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    conzone_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    conzone_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    free_flow_speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    congestion_level: Mapped[str | None] = mapped_column(String(20), nullable=True)
    # 항목 원본(`raw_item_json`, 운영 행당 약 580바이트·행의 78%)은 0055에서 지웠다. 같은 원본이 실행마다
    # `raw_api_responses.body_text`의 `items`에 압축돼 남는다 — 보존 정리 뒤(0056·0057)에는 35일만. 그보다 오래된 관측에는 원본이 없다.


class HighwayTrafficCurrentState(Base):
    """정상 완결된 source/filter 집합의 작은 포인터다. 이력 보존과 분리한다."""

    __tablename__ = "highway_traffic_current_states"
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    generation: Mapped[str] = mapped_column(String(36))
    attempt_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    attempt_order: Mapped[int] = mapped_column(Integer)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    member_count: Mapped[int] = mapped_column(Integer)


class HighwayTrafficCurrent(Base):
    """source/scope별 지금 소통 집합 그 자체(`app.services.traffic_current`). 행에 세대 표지가 없다(0058).

    보조 인덱스가 없어(기본키만) 값 갱신은 HOT이 될 수 있다(`fillfactor` 70). 구성원·세대·확인 시각은 같은 transaction의
    `highway_traffic_current_states`가 가진다.
    """

    __tablename__ = "highway_traffic_current"
    __table_args__ = ({"postgresql_with": {"fillfactor": 70}},)
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(240), primary_key=True)
    #: 이 항목을 만든 관측 행의 id(출처 표시). 관측 이력은 분할 표라 FK가 없다(0056) — 보존 정리로 지워진 행을 가리킬 수 있다.
    snapshot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    snapshot_order: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    #: 이 관측이 처음 저장(또는 값 정정)된 시각(관측 이력과 같다). `carried`로 넘긴 행은 넘길 때의 직전 집합 확인 시각
    #: (`previous_confirmed_at`)을 그대로 가진다 — 그 구성원이 마지막으로 확인된 때다.
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    #: 이번 집합에는 없지만 격리된 무효 행 수 이하로 빠져 직전 값을 넘겨 둔 구성원.
    carried: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("false"))
    route_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    route_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    conzone_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    conzone_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(20), nullable=True)
    speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    free_flow_speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    congestion_level: Mapped[str | None] = mapped_column(String(20), nullable=True)


class HighwayTrafficFiveMinuteStatistic(Base):
    """원본 교통 관측을 보존한 채 통계 API가 읽는 5분 사전 집계다."""

    __tablename__ = "highway_traffic_five_minute_statistics"
    __table_args__ = (
        UniqueConstraint(
            "bucket_start",
            "route_no_key",
            "direction_key",
            name="uq_highway_traffic_five_minute_statistics",
        ),
        # 같은 열의 일반 인덱스(`ix_highway_traffic_five_minute_statistics_bucket_route`)는 0059에서 지웠다 — 유일 키 인덱스가 같다.
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    bucket_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    # 원본의 NULL 그룹 키는 복합 unique key를 안정적으로 유지하기 위해 빈 문자열로 보관한다.
    route_no_key: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    direction_key: Mapped[str] = mapped_column(String(20), nullable=False, default="")
    observations: Mapped[int] = mapped_column(BigInteger, nullable=False)
    speed_observations: Mapped[int] = mapped_column(BigInteger, nullable=False)
    speed_sum: Mapped[float | None] = mapped_column(Float, nullable=True)
    minimum_speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    maximum_speed: Mapped[float | None] = mapped_column(Float, nullable=True)
    free_flow_speed_observations: Mapped[int] = mapped_column(BigInteger, nullable=False)
    free_flow_speed_sum: Mapped[float | None] = mapped_column(Float, nullable=True)
    latest_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class HighwayIncidentSnapshot(Base):
    """돌발 사건의 상태 이력. 사건(identity)의 상태가 바뀔 때만 새 행이 생긴다(ADR-020).

    - `observed_at`: 이 상태를 처음 본 수집 시각.
    - `collected_at`: 이 상태를 마지막으로 본 수집 시각. 다음 상태가 생길 때 확정한다 — 사건의 **최신 상태 행**에서는
      처음 본 시각에 머물러 있고, 실제 마지막 확인 시각은 `HighwayIncident.last_seen_at`이다(재관측마다 넓은 이 행을
      다시 쓰지 않으려고 좁은 사건 행만 갱신한다).
    - `series_no`: 그 응답 안의 순번(KREX `seriesNM`). 사건 식별자가 아니다.
    """

    __tablename__ = "highway_incident_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "source",
            "identity_key",
            "observed_at",
            name="uq_highway_incident_snapshot",
        ),
        Index("ix_highway_incidents_route_observed", "route_no", "observed_at"),
        Index("ix_highway_incidents_statistics_observed", "observed_at", "route_no"),
        # 보존 정리가 마지막 확인이 오래된 지난 상태 행을 찾는다(0064). 활성 집합·지도는 `highway_incidents`에서 고른다.
        Index("ix_highway_incidents_collected_at", "collected_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: 처음 저장한 실행. 감사용 연결이라 FK를 두지 않는다(0059 — 행마다 `collection_runs` 확인, 실행 행은 지우지 않는다).
    collection_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(40))
    identity_key: Mapped[str] = mapped_column(String(240))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    occurred_date: Mapped[str | None] = mapped_column(String(20), nullable=True)
    occurred_time: Mapped[str | None] = mapped_column(String(20), nullable=True)
    incident_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    incident_type_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(120), nullable=True)
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    point_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    route_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    route_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    process_status: Mapped[str | None] = mapped_column(String(120), nullable=True)
    process_status_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    congestion_length: Mapped[float | None] = mapped_column(Float, nullable=True)
    series_no: Mapped[int | None] = mapped_column(Integer, nullable=True)
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class HighwayIncident(Base):
    """돌발 사건 하나(identity)당 한 행 — 최신 상태 행과 처음·마지막 확인 시각(ADR-020, 0066).

    수집마다 응답에 다시 나온 사건은 이 좁은 행의 `last_seen_at`만 갱신한다. 활성 집합(service export)·지도 24시간 창·
    통계는 이 표에서 사건을 고르고 `latest_snapshot_id`로 최신 상태 행을 붙인다. 보존 정리가 마지막 확인이 보존 기간보다
    오래된 사건을 상태 행과 함께 지운다. 상태 행과 FK를 두지 않는다(0059와 같은 이유 — 행마다 확인 비용).
    """

    __tablename__ = "highway_incidents"
    __table_args__ = (
        # 활성 집합·지도 24시간 창·지도 캐시 경계·통계가 이 열로 고른다. 이 인덱스 때문에 재관측 갱신은 HOT이 아니다 —
        # 인덱스 없이 HOT으로 두면 하루 WAL이 약 4.8 MB 더 적지만(재생 실측 9.9 → 5.1 MB) 그 조회들이 사건 행 표 전체
        # (60일치 약 7만 행)를 순차로 읽어 지도 요청마다 수~십수 ms가 늘었다(돌발 이관 초안 측정).
        Index("ix_highway_incidents_last_seen_at", "last_seen_at"),
    )

    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    identity_key: Mapped[str] = mapped_column(String(240), primary_key=True)
    #: identity에 들어 있어 사건 동안 바뀌지 않는다. 노선별 통계가 상태 행을 붙이지 않고 센다.
    route_no: Mapped[str | None] = mapped_column(String(40), nullable=True)
    latest_snapshot_id: Mapped[int] = mapped_column(Integer, nullable=False)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FuelStation(Base):
    __tablename__ = "fuel_stations"
    __table_args__ = (
        UniqueConstraint("source", "identity_key", name="uq_fuel_station_identity"),
        Index("ix_fuel_stations_last_seen", "last_seen_at"),
        Index("ix_fuel_stations_seen_id", text("last_seen_at DESC"), text("id DESC")),
        Index("ix_fuel_stations_region", "sido_value", "sigungu_value"),
        Index(
            "ix_fuel_stations_map_coordinates",
            "longitude",
            "latitude",
            postgresql_where=text("longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90"),
            sqlite_where=text("longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    identity_key: Mapped[str] = mapped_column(String(300))
    source_station_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    name: Mapped[str] = mapped_column(String(200))
    brand_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    brand_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    phone: Mapped[str | None] = mapped_column(String(40), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    business_number: Mapped[str | None] = mapped_column(String(40), nullable=True)
    cb_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    station_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    query_level: Mapped[str] = mapped_column(String(20))
    sido_value: Mapped[str] = mapped_column(String(40))
    sido_name: Mapped[str] = mapped_column(String(80))
    sigungu_value: Mapped[str] = mapped_column(String(80))
    sigungu_name: Mapped[str] = mapped_column(String(120))
    dong_value: Mapped[str | None] = mapped_column(String(80), nullable=True)
    dong_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    katec_x: Mapped[float | None] = mapped_column(Float, nullable=True)
    katec_y: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    source_kinds: Mapped[list[str]] = mapped_column(JSON_TYPE)
    is_illegal: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_self: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_24h: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_kpetro: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_electronic: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_good: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_good_strong: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_region_franchise: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    has_carwash: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    has_maintenance: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    has_cvs: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    cs_yn: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    discount_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    save_event_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    representative_event_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    on_event_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    other_business_info: Mapped[str | None] = mapped_column(Text, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class FuelPriceSnapshot(Base):
    __tablename__ = "fuel_price_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "fuel_station_id",
            "source",
            "product_code",
            "observed_at",
            name="uq_fuel_price_snapshot",
        ),
        CheckConstraint("price IS NULL OR price >= 0", name="ck_fuel_price_nonnegative"),
        # 주유소 가격 이력(service export). 유종·수집 시각 단독 인덱스와 실행 id 인덱스는 0059에서 지웠다(운영 사용 0~3회).
        Index("ix_fuel_prices_station_observed", "fuel_station_id", "observed_at"),
        Index(
            "ix_fuel_prices_statistics_priced",
            "collected_at",
            "product_code",
            "fuel_station_id",
            postgresql_include=["price", "observed_at"],
            postgresql_where=text("price IS NOT NULL"),
            sqlite_where=text("price IS NOT NULL"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: 처음 저장한 실행. 감사용 연결이라 FK를 두지 않는다(0059 — 행마다 `collection_runs` 확인, 실행 행은 지우지 않는다).
    collection_run_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    fuel_station_id: Mapped[int] = mapped_column(ForeignKey("fuel_stations.id", ondelete="CASCADE"))
    source: Mapped[str] = mapped_column(String(40))
    product_code: Mapped[str] = mapped_column(String(20))
    price: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    provider_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # 항목 원본은 두지 않는다(0059). 예전에는 그 수집 시점의 주유소 원본 전체를 유종마다 다시 써 행의 92%(운영 평균 1,068바이트 중
    # 985바이트)가 이 열이었고, 코드는 읽지 않았다. 지운 뒤에는 수집별 원본 이력이 없다 — `fuel_stations.raw_item_json`은 수집마다
    # 덮어써 마지막 원본만 남고, 오피넷 `raw_api_responses`에는 본문 대신 건수만 남는다.


class FuelLatestPrice(Base):
    """주유소·유종별 최신 유가. 원본 유가 행과 같은 트랜잭션에서 upsert한다.

    0022 이전에는 전 이력을 다시 읽는 materialized view였다. 이력이 커지며 갱신과
    대조 질의가 60초 statement timeout을 넘겨 영구 stale로 굳었다(2026-10-02 n150).
    """

    __tablename__ = "fuel_latest_prices"
    # 수집마다 모든 행의 `collected_at`(세대 표지)·`snapshot_id`를 바꾼다. 보조 인덱스·FK가 없어(0059) 그 갱신은 HOT이 될 수 있고,
    # 페이지 절반을 비워 둔다.
    __table_args__ = ({"postgresql_with": {"fillfactor": 50}},)

    fuel_station_id: Mapped[int] = mapped_column(
        ForeignKey("fuel_stations.id", ondelete="CASCADE"), primary_key=True,
    )
    product_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    #: 이 최신 값을 쓴 `fuel_price_snapshots.id`. 원본 행은 지우지 않으므로 FK를 두지 않는다(0059).
    snapshot_id: Mapped[int] = mapped_column(Integer)
    price: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    provider_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FuelRefreshPrice(Base):
    """Short-lived OpenAPI price for map and station reads, outside the batch cohort."""

    __tablename__ = "fuel_refresh_prices"
    __table_args__ = (Index("ix_fuel_refresh_prices_expires_at", "expires_at"),)

    fuel_station_id: Mapped[int] = mapped_column(
        ForeignKey("fuel_stations.id", ondelete="CASCADE"), primary_key=True,
    )
    product_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    price: Mapped[float] = mapped_column(Numeric(10, 2))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FuelRefreshStationGate(Base):
    __tablename__ = "fuel_refresh_station_gates"

    fuel_station_id: Mapped[int] = mapped_column(
        ForeignKey("fuel_stations.id", ondelete="CASCADE"), primary_key=True,
    )
    allowed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class FuelRefreshBudget(Base):
    """One DB-wide lease and daily OpenAPI call counter shared by the API workers."""

    __tablename__ = "fuel_refresh_budget"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    day: Mapped[date] = mapped_column(Date)
    used: Mapped[int] = mapped_column(Integer)
    lease_id: Mapped[str | None] = mapped_column(String(32))
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class FuelStatisticsState(Base):
    """준비가 끝난 통계의 공개 세대. 원본 저장과 별도로 전환한다."""

    __tablename__ = "fuel_statistics_states"
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    day: Mapped[date] = mapped_column(Date)


#: `fuel_statistics_points.fuel_station_id` 계산식. PostgreSQL·SQLite가 같은 뜻으로 읽는 식만 쓴다(정규식 없음).
#: 0060 migration이 같은 문자열을 쓴다.
FUEL_POINT_STATION_ID_SQL = (
    "CASE WHEN source = 'opinet_browser' AND length(station_key) BETWEEN 1 AND 9 "
    "AND trim(station_key, '0123456789') = '' THEN CAST(station_key AS INTEGER) END"
)


class FuelStatisticsPoint(Base):
    """지도 통계 전용 가격 세대. 공개 포인터와 일치하는 완성 세대만 조회한다."""

    __tablename__ = "fuel_statistics_points"
    # DB 계산 열(`fuel_station_id`)을 INSERT RETURNING으로 미리 읽지 않는다(읽을 때 가져온다). 여러 행 ORM insert가
    # RETURNING 행을 매개변수와 맞추는 데 SQLite에서 시각 표현이 달라 실패했다.
    __mapper_args__ = {"eager_defaults": False}
    __table_args__ = (
        # 공개 화면은 늘 "한 세대 + 유종"을 읽는다. 기본키를 세대·유종 순으로 두어(0060) 그 읽기·정리·세대 비교가 기본키
        # 앞부분을 쓴다 — 예전 세대·세대+유종 인덱스 둘은 지웠다(인덱스 4개 → 2개, 게시 WAL −15%). 새 세대 행은 기본키 오른쪽에
        # 쌓이고 지난 세대를 지운 왼쪽 페이지는 VACUUM 뒤 재사용되므로 크기는 세대 약 3개 분량에서 멈춘다(로컬 16주기 측정).
        # 운영 205 MB는 정리가 밀렸던 54세대 시절의 흔적이다. 주유소 하나의 point 읽기는 (세대 × 유종) skip scan이다.
        PrimaryKeyConstraint("source", "generated_at", "product_code", "station_key", name="fuel_statistics_points_pkey"),
        Index("ix_fuel_statistics_points_bbox", "longitude", "latitude"),
    )
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    station_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    product_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    #: 오피넷 point의 `fuel_stations.id`(= int(station_key)). 고속도로 휴게소 point·숫자가 아닌 키는 NULL이다. DB가 계산해
    #: 저장하는 열(STORED generated)이라 쓰는 쪽은 넣지 않고, 채우기·빈 구간이 없다. 주유소 조인은 이 정수 열로 한다 — 예전
    #: `id = CASE WHEN source = ... THEN station_key::int END` 조인식은 계획기가 선택도를 몰라 주유소 쪽 두 입력을 곱으로 묶고
    #: point를 쌍마다 찾았다(운영 37.8초, 0060). 열은 표의 실제 값이라 통계·등가 클래스가 생긴다. FK는 두지 않는다(파생 표).
    fuel_station_id: Mapped[int | None] = mapped_column(Integer, Computed(FUEL_POINT_STATION_ID_SQL, persisted=True))
    name: Mapped[str] = mapped_column(String(200))
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    brand_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    price: Mapped[float] = mapped_column(Numeric(10, 2))


class FuelStatisticsDaily(Base):
    """KST 하루의 마지막 정상 수집 기준 집계. 기간 제한 없이 보존한다."""

    __tablename__ = "fuel_statistics_daily"
    __table_args__ = (
        # 통계 페이지의 "공개 세대 하루의 모든 범주" 읽기. 기본키는 scope_key가 day보다 앞서서, 시군구처럼 범주가 많은
        # scope는 모든 날짜·유종의 색인 항목(과 그 죽은 행)을 훑었다(운영 시군구 2~3초, 0050).
        Index("ix_fuel_statistics_daily_current", "source", "scope", "day", "product_code"),
    )
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope: Mapped[str] = mapped_column(String(24), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    product_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    label: Mapped[str] = mapped_column(String(300))
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)


class FuelStatisticsHistory(Base):
    """장기 가격 추이용 일별 요약. ``fuel_statistics_daily``와 같은 키·같은 공개 transaction으로 쓰고 영구 보존한다.

    일별 행의 ``metrics_json``(10곳 순위 포함, 시군구 하루 약 1MB)을 읽지 않고 몇 년치 평균·최저·최고·주유소 수를
    읽기 위한 좁은 표다. 값은 같은 날짜 일별 행의 지표와 같다(평균은 소수 둘째 자리 반올림 값).
    """

    __tablename__ = "fuel_statistics_history"
    __table_args__ = (
        CheckConstraint("station_count > 0 AND average_price > 0", name="ck_fuel_statistics_history_values"),
        # 공개 transaction의 "그날 행 교체"(source, day). 기본키는 day가 마지막이라 표가 자랄수록 범주마다 다시 찾는다.
        Index("ix_fuel_statistics_history_day", "source", "day"),
    )
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope: Mapped[str] = mapped_column(String(24), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(512), primary_key=True)
    product_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    label: Mapped[str] = mapped_column(String(300))
    average_price: Mapped[float] = mapped_column(Numeric(10, 2))
    minimum_price: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    maximum_price: Mapped[float | None] = mapped_column(Numeric(10, 2), nullable=True)
    station_count: Mapped[int] = mapped_column(Integer)


class FuelRegionSummary(Base):
    """수집 성공 세대별 행정구역 통계. 지도는 공개 세대만, 이력은 영구 보존한다."""

    __tablename__ = "fuel_region_summaries"
    __table_args__ = (
        CheckConstraint("scope IN ('sido', 'sigungu')", name="ck_fuel_region_scope"),
        CheckConstraint("station_count > 0 AND average_price > 0", name="ck_fuel_region_values"),
    )
    source: Mapped[str] = mapped_column(Text, primary_key=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    scope: Mapped[str] = mapped_column(Text, primary_key=True)
    region_key: Mapped[str] = mapped_column(Text, primary_key=True)
    product_code: Mapped[str] = mapped_column(Text, primary_key=True)
    label: Mapped[str] = mapped_column(Text)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    average_price: Mapped[float] = mapped_column(Numeric(12, 4))
    station_count: Mapped[int] = mapped_column(Integer)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)


class ForestCollectionState(Base):
    __tablename__ = "forest_collection_states"
    __table_args__ = (
        UniqueConstraint("source", name="uq_forest_collection_state_source"),
        Index("ix_forest_collection_states_next_due", "next_due_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RailStationReference(Base):
    """KRIC 공개 파일에서 주기적으로 동기화하는 도시·광역철도 역사 기준정보."""

    __tablename__ = "rail_station_references"
    __table_args__ = (
        UniqueConstraint("source", "identity_key", name="uq_rail_station_reference_identity"),
        Index("ix_rail_station_reference_operator_line", "rail_operator_name", "operating_line_name"),
        Index("ix_rail_station_reference_last_seen", "last_seen_at"),
        Index(
            "ix_rail_station_reference_map_coordinates",
            "longitude",
            "latitude",
            postgresql_where=text("longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90"),
            sqlite_where=text("longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    identity_key: Mapped[str] = mapped_column(String(400))
    rail_operator_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    operating_line_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    station_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    station_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    station_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    english_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    lot_address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    road_address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    station_phone_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    data_reference_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class RailServiceDay(Base):
    """KASI 확인을 마친 한국 날짜별 KRIC 운행 요일. 조회 시 외부 API를 호출하지 않는다."""

    __tablename__ = "rail_service_days"
    __table_args__ = (CheckConstraint("day_code IN ('7', '8', '9')", name="ck_rail_service_day"),)
    service_date: Mapped[date] = mapped_column(Date, primary_key=True)
    day_code: Mapped[str] = mapped_column(Text)
    verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KricStationCode(Base):
    """공식 역사 코드 파일의 식별자. 위치 파일과는 명시적으로 연결한다."""

    __tablename__ = "kric_station_codes"
    __table_args__ = (
        UniqueConstraint("operator_code", "line_code", "station_code", name="uq_kric_station_code"),
        UniqueConstraint("rail_station_id", name="uq_kric_station_place"),
    )
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), Identity(), primary_key=True)
    operator_code: Mapped[str] = mapped_column(Text)
    line_code: Mapped[str] = mapped_column(Text)
    station_code: Mapped[str] = mapped_column(Text)
    operator_name: Mapped[str] = mapped_column(Text)
    line_name: Mapped[str] = mapped_column(Text)
    station_name: Mapped[str] = mapped_column(Text)
    rail_station_id: Mapped[int | None] = mapped_column(ForeignKey("rail_station_references.id", ondelete="SET NULL"))
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KricStationMappingRegistry(Base):
    """KRIC 코드 카탈로그와 역 연결 규칙의 JSONB 정본."""

    __tablename__ = "kric_station_mapping_registry"
    __table_args__ = (CheckConstraint("id = 1", name="ck_kric_station_mapping_registry_singleton"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    catalog_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, default=list)
    automatic_mappings_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, default=list)
    manual_mappings_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, default=list)
    catalog_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    catalog_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mappings_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KricTimetableAttempt(Base):
    """역·운행일별 일일 호출 원장. 실패가 다른 역의 수집을 막지 않는다."""

    __tablename__ = "kric_timetable_attempts"
    station_id: Mapped[int] = mapped_column(ForeignKey("kric_station_codes.id", ondelete="CASCADE"), primary_key=True)
    day_code: Mapped[str] = mapped_column(String(1), primary_key=True)
    attempted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    outcome: Mapped[str] = mapped_column(String(16), default="pending")
    provider: Mapped[str] = mapped_column(String(24), default="kric", server_default="kric")
    provider_revision: Mapped[str | None] = mapped_column(String(32), nullable=True)
    __table_args__ = (
        CheckConstraint("day_code IN ('7', '8', '9')", name="ck_kric_attempt_day"),
        CheckConstraint("outcome IN ('pending', 'stored', 'no_data', 'error')", name="ck_kric_attempt_outcome"),
        CheckConstraint("provider IN ('kric', 'humetro')", name="ck_rail_attempt_provider"),
    )


class KricTimetableSnapshot(Base):
    """역·요일별 마지막 정상 예정 시간표. 빈 성공 응답도 수집 시각을 가진다."""

    __tablename__ = "kric_timetable_snapshots"
    __table_args__ = (
        UniqueConstraint("station_id", "day_code", name="uq_kric_timetable_station_day"),
        CheckConstraint("day_code IN ('7', '8', '9')", name="ck_kric_timetable_day"),
        Index("ix_kric_timetable_collected", "collected_at"),
    )
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), Identity(), primary_key=True)
    station_id: Mapped[int] = mapped_column(ForeignKey("kric_station_codes.id", ondelete="CASCADE"))
    day_code: Mapped[str] = mapped_column(Text)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    items_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE)


class RestAreaReference(Base):
    """한국도로공사 공개 기준정보에서 동기화한 고속도로 휴게소."""

    __tablename__ = "rest_area_references"
    __table_args__ = (
        UniqueConstraint("source", "identity_key", name="uq_rest_area_reference_identity"),
        Index("ix_rest_area_reference_last_seen", "last_seen_at"),
        Index("ix_rest_area_reference_route", "route_name", "direction"),
        Index("ix_rest_area_reference_coordinates", "latitude", "longitude"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    identity_key: Mapped[str] = mapped_column(String(400))
    name: Mapped[str] = mapped_column(String(160))
    route_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(80), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    has_gas_station: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    has_lpg_station: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    has_ev_charger: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    data_reference_date: Mapped[str | None] = mapped_column(String(40), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class RestAreaCode(Base):
    """한국도로공사 0615 휴게소코드정보(하이쉼마루) — 휴게소·주유소 표준 코드와 상하행.

    `std_rest_code`(6자리 `svarCd`)는 0502 푸드메뉴의 `stdRestCd`와 같다. `service_area_code`는 다른 KREX
    원천의 `serviceAreaCode`와 같은 `A…`/`B…` 코드다. 0502에만 있는 코드는 메뉴 행에서 만든 행으로 둔다
    (`facility_class`·`direction`이 비어 있다).
    """

    __tablename__ = "rest_area_codes"
    __table_args__ = (
        UniqueConstraint("source", "std_rest_code", name="uq_rest_area_code"),
        Index("ix_rest_area_codes_last_seen", "last_seen_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    std_rest_code: Mapped[str] = mapped_column(String(20))
    name: Mapped[str] = mapped_column(String(160))
    facility_class: Mapped[str | None] = mapped_column(String(20), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(10), nullable=True)
    route_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    route_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    service_area_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class RestAreaFoodMenu(Base):
    """한국도로공사 0502 휴게소 푸드메뉴현황 — 휴게소(`std_rest_code`)별 메뉴 한 행."""

    __tablename__ = "rest_area_food_menus"
    __table_args__ = (
        UniqueConstraint("source", "std_rest_code", "seq", name="uq_rest_area_food_menu"),
        Index("ix_rest_area_food_menus_code", "std_rest_code"),
        Index("ix_rest_area_food_menus_last_seen", "last_seen_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    std_rest_code: Mapped[str] = mapped_column(String(20))
    seq: Mapped[str] = mapped_column(String(20))
    food_name: Mapped[str] = mapped_column(String(200))
    price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_best: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_premium: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    is_recommended: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    season: Mapped[str | None] = mapped_column(String(20), nullable=True)
    app_listed: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    menu_updated_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class RestAreaMenuPick(Base):
    """표준 휴게소 코드별 마지막 추천과 월별 갱신 선점 상태. 수집 원본과 별도로 보존한다."""

    __tablename__ = "rest_area_menu_picks"

    std_rest_code: Mapped[str] = mapped_column(String(20), primary_key=True)
    # 기존 문자열은 공식 메뉴와 일치한 추천이다. 새 항목에는 일치 여부도 기록한다.
    menus: Mapped[list[str | dict[str, str | bool]]] = mapped_column(JSON_TYPE)
    completed_month: Mapped[date | None] = mapped_column(Date)
    claim_month: Mapped[date | None] = mapped_column(Date)
    # 선점 해제 후에도 마지막 시각은 남겨 같은 인수로 늦게 도착한 완료 요청과 재시도를 구별한다.
    claimed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class RestAreaFuelPrice(Base):
    """한국도로공사 EX `curStateStation`의 휴게소 주유소 현재 유가(휴게소별 최신 1행).

    원천에는 관측 시각이 없어 `collected_at`이 관측 시각이다. 이력은 소비자(Map)가 보관한다.
    """

    __tablename__ = "rest_area_fuel_prices"
    __table_args__ = (
        UniqueConstraint("source", "service_area_code", name="uq_rest_area_fuel_price_code"),
        Index("ix_rest_area_fuel_prices_last_seen", "last_seen_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    service_area_code: Mapped[str] = mapped_column(String(40))
    service_area_code2: Mapped[str | None] = mapped_column(String(40), nullable=True)
    service_area_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    route_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    route_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    direction: Mapped[str | None] = mapped_column(String(80), nullable=True)
    oil_company: Mapped[str | None] = mapped_column(String(80), nullable=True)
    has_lpg: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    phone_number: Mapped[str | None] = mapped_column(String(80), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    gasoline_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    diesel_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lpg_price: Mapped[int | None] = mapped_column(Integer, nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class BusTimetableSnapshot(Base):
    """노선·운행일·등급별 마지막 정상 TAGO 응답. 호출 보호와 독립해서 조회한다."""

    __tablename__ = "bus_timetable_snapshots"
    __table_args__ = (
        CheckConstraint("service_type IN ('express', 'intercity')", name="ck_bus_timetable_service_type"),
        Index("ix_bus_timetable_service_date", "service_date"),
    )
    service_type: Mapped[str] = mapped_column(Text, primary_key=True)
    departure_terminal_id: Mapped[str] = mapped_column(Text, primary_key=True)
    arrival_terminal_id: Mapped[str] = mapped_column(Text, primary_key=True)
    service_date: Mapped[date] = mapped_column(Date, primary_key=True)
    bus_grade_id: Mapped[str] = mapped_column(Text, primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    response_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)


class GeneralRailQuerySnapshot(Base):
    """TAGO 일반철도 기준정보·운행일별 정상 응답. 인증키·실패 원문은 저장하지 않는다."""

    __tablename__ = "general_rail_query_snapshots"
    __table_args__ = (
        CheckConstraint("operation IN ('catalog', 'stations', 'timetable', 'station_guide')", name="ck_general_rail_operation"),
        Index("ix_general_rail_query_fetched", "fetched_at"),
    )
    operation: Mapped[str] = mapped_column(Text, primary_key=True)
    request_key: Mapped[str] = mapped_column(Text, primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    response_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)


class FerryReferenceSnapshot(Base):
    """원천별 마지막 정상 배편 기준자료. 실패는 성공 응답을 교체하지 않는다."""

    __tablename__ = "ferry_reference_snapshots"
    __table_args__ = (
        CheckConstraint("dataset IN ('passenger_routes', 'ferry_routes', 'ferry_facilities', 'official_terminals')", name="ck_ferry_reference_dataset"),
    )
    dataset: Mapped[str] = mapped_column(Text, primary_key=True)
    response_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)
    last_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)


class FerryPort(Base):
    __tablename__ = "ferry_ports"
    __table_args__ = (
        UniqueConstraint("source", "port_id", name="uq_ferry_port_source_id"),
        Index("ix_ferry_ports_last_seen", "last_seen_at"),
        Index("ix_ferry_ports_coordinates", "latitude", "longitude"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    port_id: Mapped[str] = mapped_column(String(120))
    port_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_source: Mapped[str | None] = mapped_column(String(80), nullable=True)
    location_point_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class FerryTimetableSnapshot(Base):
    """항구별 운항일 시간표의 DB 캐시.

    운항정보 제공자는 출발 항구와 날짜를 기준으로만 조회할 수 있다. 한 응답을 한 행에
    보관해 동일한 항구·운항일 조회가 provider를 다시 호출하지 않도록 한다.
    """

    __tablename__ = "ferry_timetable_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "source", "departure_port_id", "service_date",
            name="uq_ferry_timetable_snapshot_port_date",
        ),
        Index(
            "ix_ferry_timetable_snapshot_lookup",
            "source", "departure_port_id", "service_date",
        ),
        Index("ix_ferry_timetable_snapshot_service_date", "service_date"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    departure_port_id: Mapped[str] = mapped_column(String(120))
    service_date: Mapped[date] = mapped_column(Date)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    items_json: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, nullable=False)


class FerryTerminalReference(Base):
    __tablename__ = "ferry_terminal_references"
    __table_args__ = (UniqueConstraint("source", "terminal_id", name="uq_ferry_terminal_source_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    terminal_id: Mapped[str] = mapped_column(String(120))
    terminal_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    address: Mapped[str | None] = mapped_column(String(300), nullable=True)
    telephone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class FerryShipTypeReference(Base):
    __tablename__ = "ferry_ship_type_references"
    __table_args__ = (UniqueConstraint("source", "ship_type_id", name="uq_ferry_ship_type_source_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    ship_type_id: Mapped[str] = mapped_column(String(120))
    ship_type_name: Mapped[str | None] = mapped_column(String(160), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class BusTerminalReference(Base):
    """TAGO 고속·시외버스의 저변동 터미널 기준정보.

    운행 시간표는 별도 snapshot 테이블에 저장하며 기준정보와 섞지 않는다.
    """

    __tablename__ = "bus_terminal_references"
    __table_args__ = (
        UniqueConstraint("source", "service_type", "terminal_id", name="uq_bus_terminal_reference"),
        CheckConstraint(
            "(latitude IS NULL AND longitude IS NULL) OR "
            "(latitude IS NOT NULL AND longitude IS NOT NULL AND "
            "latitude BETWEEN 32 AND 39.5 AND longitude BETWEEN 124 AND 132)",
            name="ck_bus_terminal_reference_coordinates",
        ),
        Index("ix_bus_terminal_reference_lookup", "service_type", "terminal_name"),
        Index("ix_bus_terminal_reference_last_seen", "last_seen_at"),
        Index("ix_bus_terminal_reference_coordinates", "latitude", "longitude"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    service_type: Mapped[str] = mapped_column(String(20))
    terminal_id: Mapped[str] = mapped_column(String(120))
    terminal_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    city_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    location_source: Mapped[str | None] = mapped_column(String(80), nullable=True)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class ParkingSnapshot(Base):
    __tablename__ = "parking_snapshots"
    __table_args__ = (
        UniqueConstraint("parking_lot_id", "observed_at", "source", name="uq_parking_snapshot"),
        ForeignKeyConstraint(
            ["parking_lot_id", "airport_id"],
            ["parking_lots.id", "parking_lots.airport_id"],
            ondelete="CASCADE",
            name="fk_snapshot_lot_airport",
        ),
        CheckConstraint(
            "occupied_spaces >= 0 AND total_spaces >= 0 AND available_spaces >= 0",
            name="ck_snapshot_nonnegative_spaces",
        ),
        CheckConstraint(
            "available_spaces <= total_spaces",
            name="ck_snapshot_available_within_capacity",
        ),
        CheckConstraint(
            "congestion_ratio IS NULL OR (congestion_ratio >= 0 AND congestion_ratio <= 100)",
            name="ck_snapshot_congestion_ratio",
        ),
        Index("ix_parking_snapshots_airport_observed", "airport_id", "observed_at"),
        Index(
            "ix_parking_snapshots_history_cover", "airport_id", "observed_at",
            postgresql_include=(
                "parking_lot_id", "id", "collected_at", "source",
                "occupied_spaces", "total_spaces", "available_spaces",
            ),
        ),
        Index("ix_parking_snapshots_lot_observed", "parking_lot_id", "observed_at"),
        Index("ix_parking_snapshots_airport_lot_observed", "airport_id", "parking_lot_id", "observed_at"),
        Index(
            "ix_parking_snapshots_airport_lot_observed_desc",
            "airport_id",
            "parking_lot_id",
            text("observed_at DESC"),
            text("id DESC"),
        ),
        Index("ix_parking_snapshots_collection_run_id", "collection_run_id"),
        Index("ix_parking_snapshots_collected_at", "collected_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collection_run_id: Mapped[int | None] = mapped_column(ForeignKey("collection_runs.id", ondelete="SET NULL"))
    airport_id: Mapped[int] = mapped_column(Integer, index=True)
    parking_lot_id: Mapped[int] = mapped_column(Integer, index=True)
    source: Mapped[str] = mapped_column(String(40))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    occupied_spaces: Mapped[int] = mapped_column(Integer)
    total_spaces: Mapped[int] = mapped_column(Integer)
    available_spaces: Mapped[int] = mapped_column(Integer)
    congestion_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    congestion_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)

    parking_lot: Mapped[ParkingLot] = relationship(back_populates="snapshots")


class ParkingStatisticsBucket(Base):
    """영구 보존하는 10분 통계. 원천 응답과 개별 관측 배열은 넣지 않는다."""

    __tablename__ = "parking_statistics_buckets"
    __table_args__ = (
        CheckConstraint("raw_count > 0 AND selected_count > 0 AND selected_count <= raw_count",
                        name="ck_parking_statistics_counts"),
        CheckConstraint("bucket_end > bucket_at", name="ck_parking_statistics_window"),
    )

    airport_id: Mapped[int] = mapped_column(ForeignKey("airports.id", ondelete="RESTRICT"), primary_key=True)
    bucket_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    bucket_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    format_version: Mapped[int] = mapped_column(Integer)
    raw_count: Mapped[int] = mapped_column(Integer)
    selected_count: Mapped[int] = mapped_column(Integer)
    max_snapshot_id: Mapped[int] = mapped_column(Integer)
    raw_sha256: Mapped[str] = mapped_column(Text)
    statistics_sha256: Mapped[str] = mapped_column(Text)
    statistics_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ParkingGlobalStatisticsBucket(Base):
    """전국 동일 관측시각 합계의 충분통계와 검산한 공항 membership. 영구 보존한다."""

    __tablename__ = "parking_global_statistics_buckets"
    __table_args__ = (
        CheckConstraint("raw_count > 0 AND selected_count > 0 AND selected_count <= raw_count",
                        name="ck_parking_global_statistics_counts"),
        CheckConstraint("bucket_end > bucket_at", name="ck_parking_global_statistics_window"),
    )

    bucket_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    bucket_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    format_version: Mapped[int] = mapped_column(Integer)
    raw_count: Mapped[int] = mapped_column(Integer)
    selected_count: Mapped[int] = mapped_column(Integer)
    max_snapshot_id: Mapped[int] = mapped_column(Integer)
    raw_sha256: Mapped[str] = mapped_column(Text)
    statistics_sha256: Mapped[str] = mapped_column(Text)
    statistics_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    airport_proofs_json: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    sealed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ParkingArchiveIssue(Base):
    """집계 보류의 작은 상태. 원문·개별 관측을 보관하거나 통계를 덮어쓰지 않는다."""

    __tablename__ = "parking_archive_issues"
    scope_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    bucket_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    reason: Mapped[str] = mapped_column(String(60))
    max_seen_snapshot_id: Mapped[int] = mapped_column(Integer)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ParkingLatestState(Base):
    """public current의 observed_at/id 선택을 보존하는 lot별 파생 상태. raw FK는 없다."""

    __tablename__ = "parking_latest_states"
    __table_args__ = (
        ForeignKeyConstraint(["parking_lot_id", "airport_id"],
                             ["parking_lots.id", "parking_lots.airport_id"], ondelete="RESTRICT",
                             name="fk_parking_latest_lot_airport"),
        CheckConstraint("occupied_spaces >= 0 AND total_spaces >= 0 AND available_spaces >= 0 "
                        "AND available_spaces <= total_spaces", name="ck_parking_latest_spaces"),
        CheckConstraint("congestion_ratio IS NULL OR (congestion_ratio >= 0 AND congestion_ratio <= 100)",
                        name="ck_parking_latest_congestion"),
    )

    parking_lot_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    airport_id: Mapped[int] = mapped_column(Integer)
    snapshot_order: Mapped[int] = mapped_column(Integer)
    source: Mapped[str] = mapped_column(String(40))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    latest_ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    occupied_spaces: Mapped[int] = mapped_column(Integer)
    total_spaces: Mapped[int] = mapped_column(Integer)
    available_spaces: Mapped[int] = mapped_column(Integer)
    congestion_label: Mapped[str | None] = mapped_column(String(40), nullable=True)
    congestion_ratio: Mapped[float | None] = mapped_column(Float, nullable=True)


class AnalyticsCache(Base):
    __tablename__ = "analytics_caches"
    __table_args__ = (
        UniqueConstraint(
            "metric",
            "scope_key",
            "days",
            "interval_minutes",
            "limit",
            "future_hours",
            name="uq_analytics_cache_scope",
        ),
        Index("ix_analytics_caches_lookup", "metric", "scope_key"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    metric: Mapped[str] = mapped_column(String(60))
    scope_key: Mapped[str] = mapped_column(String(80))
    airport_code: Mapped[str | None] = mapped_column(String(10), nullable=True)
    parking_lot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    days: Mapped[int] = mapped_column(Integer, default=0)
    interval_minutes: Mapped[int] = mapped_column(Integer, default=0)
    limit: Mapped[int] = mapped_column(Integer, default=0)
    future_hours: Mapped[int] = mapped_column(Integer, default=0)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    source_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    payload_json: Mapped[Any] = mapped_column(JSON_TYPE)
    #: 정렬한 JSON의 SHA-256. 갱신은 payload 본문을 읽지 않고 이 값으로 같은 결과의 재기록을 건너뛴다.
    payload_digest: Mapped[str | None] = mapped_column(String(64), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


# --- 주차 분석 누적 집계(PARKING-ANALYTICS-INCREMENTAL) -------------------------------------------------------
# `parking_snapshots`의 원본 21일을 매 갱신마다 다시 읽지 않도록, 바뀐 관측 범위만 다시 계산해 두는 파생 표들이다.
# 원본 변경은 `parking_snapshots`의 trigger가 `parking_analytics_dirty`에 (주차장, 관측 범위)로 남기고, 공항 수집 lock 아래의
# 사전집계 갱신이 그 범위만 다시 계산한다(`app.services.analytics_rollup`). 같은 관측 시각의 중복은 기존 분석과 같은 소스
# 우선순위로 한 행만 쓴다. 모든 시각은 UTC이며 22일보다 오래된 행은 갱신이 지운다.


class ParkingAnalyticsLotSlot(Base):
    """주차장 × 10분 칸(UTC 격자). 칸 시각 t의 값은 [t-10분, t]의 마지막 관측(시계열 bucket 값과 같은 규칙)."""

    __tablename__ = "parking_analytics_lot_slots"
    __table_args__ = (
        ForeignKeyConstraint(["parking_lot_id", "airport_id"], ["parking_lots.id", "parking_lots.airport_id"],
                             ondelete="CASCADE", name="fk_parking_analytics_lot_slot_lot"),
        Index("ix_parking_analytics_lot_slots_airport", "airport_id", "slot_at"),
    )

    parking_lot_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    slot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    airport_id: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    available_spaces: Mapped[int] = mapped_column(Integer)
    occupied_spaces: Mapped[int] = mapped_column(Integer)
    total_spaces: Mapped[int] = mapped_column(Integer)


class ParkingAnalyticsLotHour(Base):
    """주차장 × UTC 1시간의 관측 수·잔여면 합·최솟값·최댓값(요일×시간 패턴용)."""

    __tablename__ = "parking_analytics_lot_hours"
    __table_args__ = (
        ForeignKeyConstraint(["parking_lot_id", "airport_id"], ["parking_lots.id", "parking_lots.airport_id"],
                             ondelete="CASCADE", name="fk_parking_analytics_lot_hour_lot"),
        Index("ix_parking_analytics_lot_hours_airport", "airport_id", "hour_at"),
    )

    parking_lot_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    hour_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    airport_id: Mapped[int] = mapped_column(Integer)
    observations: Mapped[int] = mapped_column(Integer)
    available_sum: Mapped[int] = mapped_column(BigInteger)
    available_min: Mapped[int] = mapped_column(Integer)
    available_max: Mapped[int] = mapped_column(Integer)


class ParkingAnalyticsObservationCrossing(Base):
    """한 주차장의 연속한 두 관측 사이 임계치 통과(임계치 이벤트용). 창 안 판정은 직전 관측 시각으로 한다."""

    __tablename__ = "parking_analytics_observation_crossings"
    __table_args__ = (
        ForeignKeyConstraint(["parking_lot_id", "airport_id"], ["parking_lots.id", "parking_lots.airport_id"],
                             ondelete="CASCADE", name="fk_parking_analytics_observation_crossing_lot"),
        Index("ix_parking_analytics_observation_crossings_airport", "airport_id", "crossed_at"),
    )

    parking_lot_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    crossed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    threshold: Mapped[int] = mapped_column(Integer, primary_key=True)
    airport_id: Mapped[int] = mapped_column(Integer)
    direction: Mapped[str] = mapped_column(String(4))
    previous_observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    previous_available_spaces: Mapped[int] = mapped_column(Integer)
    current_available_spaces: Mapped[int] = mapped_column(Integer)


class ParkingAnalyticsAirportSlot(Base):
    """공항 × 10분 칸 합계 — 그 칸 값(`parking_analytics_lot_slots`)이 있는 주차장의 잔여·점유·전체면 합과 주차장 수(0063).

    7일 시계열 사전집계를 읽을 때 공항 전체 범위는 이 표에서 칸 1,008개만 읽는다(주차장 × 칸을 매번 합하지 않는다). 갱신이 주차장 칸을
    다시 계산한 범위에서 같이 다시 쓴다. 칸 값이 없는 칸은 행이 없다.
    """

    __tablename__ = "parking_analytics_airport_slots"

    airport_id: Mapped[int] = mapped_column(ForeignKey("airports.id", ondelete="CASCADE"), primary_key=True)
    slot_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    available_sum: Mapped[int] = mapped_column(BigInteger)
    occupied_sum: Mapped[int] = mapped_column(BigInteger)
    total_sum: Mapped[int] = mapped_column(BigInteger)
    lot_count: Mapped[int] = mapped_column(Integer)


class ParkingAnalyticsSeriesCrossing(Base):
    """10분 합계 시계열(공항 전체 `scope_lot_id=0` 또는 주차장)의 하향 임계치 통과(임계치 인사이트용).

    칸에 관측이 없으면 합계는 0이다(시계열 bucket과 같다). 칸 t의 통과는 t-10분 칸과 t 칸의 합계로 정한다.
    """

    __tablename__ = "parking_analytics_series_crossings"

    airport_id: Mapped[int] = mapped_column(ForeignKey("airports.id", ondelete="CASCADE"), primary_key=True)
    scope_lot_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    crossed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    threshold: Mapped[int] = mapped_column(Integer, primary_key=True)
    previous_available_spaces: Mapped[int] = mapped_column(Integer)
    current_available_spaces: Mapped[int] = mapped_column(Integer)


class ParkingAnalyticsDirty(Base):
    """다시 계산할 원본 관측 범위. `parking_snapshots`의 trigger가 넣고 사전집계 갱신이 꺼내 지운다.

    `parking_lot_id`가 NULL인 행은 전체 재구성 표지다(TRUNCATE·migration·계산 규칙 변경).
    """

    __tablename__ = "parking_analytics_dirty"

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), Identity(), primary_key=True)
    parking_lot_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    airport_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    observed_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    observed_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ParkingAnalyticsRollupState(Base):
    """누적 집계를 믿을 수 있는지 판정하는 상태(한 행, id=1). `trigger_fingerprint`는 마지막 갱신이 본 변경 표지 trigger의
    정의 지문(pg_trigger 행 xmin)이다 — trigger가 꺼졌다 켜지는 등 바뀌면 그 사이 변경을 놓쳤을 수 있어 전체 재구성한다.

    `synced_at`은 누적 집계를 마지막으로 맞춘 갱신의 생성 시각이다. 7일 시계열 사전집계는 payload에 항목을 저장하지 않고 읽을 때
    10분 칸 표에서 만든다 — 사전집계 행을 쓴 시각(`updated_at` = 그 갱신의 `generated_at`)이 이 값과 같을 때만 칸 표가 그 생성 시점 그대로다(0063)."""

    __tablename__ = "parking_analytics_rollup_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    trigger_fingerprint: Mapped[str | None] = mapped_column(Text, nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: `synced_at` 때의 `parking_lots` 행 수·id 합. 주차장 삭제(CASCADE)는 갱신 밖에서 주차장 칸을 지우므로, 읽는 쪽은 지금 값과 다르면
    #: 공항 칸 합계를 믿지 않는다(다음 갱신까지 원본 계산).
    lot_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    lot_id_sum: Mapped[int | None] = mapped_column(BigInteger, nullable=True)


#: 분석 값에 쓰는 관측 열. UPDATE가 이 열을 바꾸지 않으면(예: 수집 실행 삭제의 `collection_run_id` SET NULL) 표지를 남기지 않는다.
PARKING_ANALYTICS_SOURCE_COLUMNS = (
    "parking_lot_id", "airport_id", "observed_at", "source", "collected_at",
    "available_spaces", "occupied_spaces", "total_spaces",
)

#: PostgreSQL 변경 표지 trigger. Alembic `0062_parking_analytics_rollup`과 같은 정의다(마이그레이션은 이 상수를 import하지
#: 않고 그 시점 SQL을 그대로 갖는다). 문장 단위 transition table로 (주차장, 관측 범위)를 한 행씩 남긴다.
PARKING_ANALYTICS_POSTGRES_TRIGGER_DDL = (
    """
    CREATE OR REPLACE FUNCTION parking_analytics_mark_dirty() RETURNS trigger
    LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
    BEGIN
        IF TG_OP = 'TRUNCATE' THEN
            INSERT INTO parking_analytics_dirty (parking_lot_id) VALUES (NULL);
        ELSIF TG_OP = 'INSERT' THEN
            INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
            SELECT parking_lot_id, airport_id, min(observed_at), max(observed_at)
            FROM parking_analytics_new_rows GROUP BY parking_lot_id, airport_id;
        ELSIF TG_OP = 'DELETE' THEN
            INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
            SELECT parking_lot_id, airport_id, min(observed_at), max(observed_at)
            FROM parking_analytics_old_rows GROUP BY parking_lot_id, airport_id;
        ELSE
            INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
            SELECT changed.parking_lot_id, changed.airport_id, min(changed.observed_at), max(changed.observed_at)
            FROM (
                SELECT o.parking_lot_id, o.airport_id, o.observed_at, n.parking_lot_id AS new_lot,
                       n.airport_id AS new_airport, n.observed_at AS new_observed
                FROM parking_analytics_old_rows o JOIN parking_analytics_new_rows n ON n.id = o.id
                WHERE (o.parking_lot_id, o.airport_id, o.observed_at, o.source, o.collected_at,
                       o.available_spaces, o.occupied_spaces, o.total_spaces)
                      IS DISTINCT FROM
                      (n.parking_lot_id, n.airport_id, n.observed_at, n.source, n.collected_at,
                       n.available_spaces, n.occupied_spaces, n.total_spaces)
            ) pairs
            CROSS JOIN LATERAL (VALUES (pairs.parking_lot_id, pairs.airport_id, pairs.observed_at),
                                       (pairs.new_lot, pairs.new_airport, pairs.new_observed))
                AS changed (parking_lot_id, airport_id, observed_at)
            GROUP BY changed.parking_lot_id, changed.airport_id;
        END IF;
        RETURN NULL;
    END;
    $$
    """,
    """
    CREATE TRIGGER trg_parking_analytics_dirty_insert AFTER INSERT ON parking_snapshots
    REFERENCING NEW TABLE AS parking_analytics_new_rows
    FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()
    """,
    """
    CREATE TRIGGER trg_parking_analytics_dirty_update AFTER UPDATE ON parking_snapshots
    REFERENCING OLD TABLE AS parking_analytics_old_rows NEW TABLE AS parking_analytics_new_rows
    FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()
    """,
    """
    CREATE TRIGGER trg_parking_analytics_dirty_delete AFTER DELETE ON parking_snapshots
    REFERENCING OLD TABLE AS parking_analytics_old_rows
    FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()
    """,
    """
    CREATE TRIGGER trg_parking_analytics_dirty_truncate AFTER TRUNCATE ON parking_snapshots
    FOR EACH STATEMENT EXECUTE FUNCTION parking_analytics_mark_dirty()
    """,
)

_SQLITE_CHANGED = " OR ".join(f"OLD.{column} IS NOT NEW.{column}" for column in PARKING_ANALYTICS_SOURCE_COLUMNS)
#: SQLite(개발·테스트)용 같은 표지. 행 단위 trigger다.
PARKING_ANALYTICS_SQLITE_TRIGGER_DDL = (
    """
    CREATE TRIGGER IF NOT EXISTS trg_parking_analytics_dirty_insert AFTER INSERT ON parking_snapshots BEGIN
        INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
        VALUES (NEW.parking_lot_id, NEW.airport_id, NEW.observed_at, NEW.observed_at);
    END
    """,
    f"""
    CREATE TRIGGER IF NOT EXISTS trg_parking_analytics_dirty_update AFTER UPDATE ON parking_snapshots
    WHEN {_SQLITE_CHANGED} BEGIN
        INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
        VALUES (OLD.parking_lot_id, OLD.airport_id, OLD.observed_at, OLD.observed_at),
               (NEW.parking_lot_id, NEW.airport_id, NEW.observed_at, NEW.observed_at);
    END
    """,
    """
    CREATE TRIGGER IF NOT EXISTS trg_parking_analytics_dirty_delete AFTER DELETE ON parking_snapshots BEGIN
        INSERT INTO parking_analytics_dirty (parking_lot_id, airport_id, observed_from, observed_to)
        VALUES (OLD.parking_lot_id, OLD.airport_id, OLD.observed_at, OLD.observed_at);
    END
    """,
)


@event.listens_for(Base.metadata, "after_create")
def _create_parking_analytics_triggers(_target, connection, **_kwargs) -> None:
    """`create_all`로 만든 DB(SQLite 개발·테스트, 임시 PostgreSQL)에도 변경 표지 trigger를 건다.

    trigger가 없으면 누적 집계가 원본 변경을 모르고 조용히 낡는다. 운영 PostgreSQL은 Alembic이 같은 정의를 만든다.
    """
    from sqlalchemy import inspect

    if not {"parking_snapshots", "parking_analytics_dirty"} <= set(inspect(connection).get_table_names()):
        return  # 일부 표만 만드는 시험 DB
    if connection.dialect.name == "sqlite":
        for statement in PARKING_ANALYTICS_SQLITE_TRIGGER_DDL:
            connection.exec_driver_sql(statement)
    elif connection.dialect.name == "postgresql":
        exists = connection.exec_driver_sql(
            "SELECT 1 FROM pg_trigger WHERE tgname = 'trg_parking_analytics_dirty_insert' "
            "AND tgrelid = 'parking_snapshots'::regclass"
        ).first()
        if exists is None:
            for statement in PARKING_ANALYTICS_POSTGRES_TRIGGER_DDL:
                connection.exec_driver_sql(statement)
    else:
        return
    if "parking_analytics_dirty" in {table.name for table in _kwargs.get("tables") or ()}:
        # 표지 표를 지금 만들었다 — 기존 개발 DB에 이미 있던 관측을 첫 갱신이 누적 집계에 채우게 한다.
        connection.exec_driver_sql("INSERT INTO parking_analytics_dirty (parking_lot_id) VALUES (NULL)")


class ParkingCurrent(Base):
    """Map 현재 상태용 작은 typed 표. 이력 FK나 raw payload는 보관하지 않는다."""

    __tablename__ = "parking_current"
    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    parking_lot_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    generation: Mapped[str] = mapped_column(String(36))
    airport_code: Mapped[str] = mapped_column(String(10))
    lot_code: Mapped[str] = mapped_column(String(120))
    name: Mapped[str] = mapped_column(String(120))
    total_spaces: Mapped[int] = mapped_column(Integer)
    occupied_spaces: Mapped[int] = mapped_column(Integer)
    available_spaces: Mapped[int] = mapped_column(Integer)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ParkingFeeRule(Base):
    __tablename__ = "parking_fee_rules"
    __table_args__ = (
        ForeignKeyConstraint(
            ["parking_lot_id", "airport_id"],
            ["parking_lots.id", "parking_lots.airport_id"],
            name="fk_fee_rule_lot_airport",
        ),
        Index(
            "uq_parking_fee_rule_lot",
            "airport_id",
            "parking_lot_id",
            "vehicle_size",
            "day_type",
            unique=True,
            postgresql_where=text("parking_lot_id IS NOT NULL"),
            sqlite_where=text("parking_lot_id IS NOT NULL"),
        ),
        Index(
            "uq_parking_fee_rule_generic",
            "airport_id",
            "vehicle_size",
            "day_type",
            unique=True,
            postgresql_where=text("parking_lot_id IS NULL"),
            sqlite_where=text("parking_lot_id IS NULL"),
        ),
        CheckConstraint(
            "free_minutes >= 0 AND basic_minutes > 0 AND unit_minutes > 0",
            name="ck_fee_rule_valid_intervals",
        ),
        CheckConstraint(
            "basic_fee >= 0 AND unit_fee >= 0 AND daily_max_fee >= 0",
            name="ck_fee_rule_nonnegative_fees",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    airport_id: Mapped[int] = mapped_column(ForeignKey("airports.id", ondelete="CASCADE"), index=True)
    parking_lot_id: Mapped[int | None] = mapped_column(ForeignKey("parking_lots.id", ondelete="SET NULL"), nullable=True)
    vehicle_size: Mapped[str] = mapped_column(String(20))
    day_type: Mapped[str] = mapped_column(String(20))
    free_minutes: Mapped[int] = mapped_column(Integer)
    basic_minutes: Mapped[int] = mapped_column(Integer)
    basic_fee: Mapped[int] = mapped_column(Integer)
    unit_minutes: Mapped[int] = mapped_column(Integer)
    unit_fee: Mapped[int] = mapped_column(Integer)
    daily_max_fee: Mapped[int] = mapped_column(Integer)
    source_updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_item_json: Mapped[dict[str, Any] | None] = mapped_column(JSON_TYPE, nullable=True)


class ReferenceExportArtifact(Base):
    """입력 revision에 고정된 불변 본문. HTTP handle 만료와 분리해 보관한다."""

    __tablename__ = "reference_export_artifacts"
    __table_args__ = (
        UniqueConstraint("kind", "scope_key", "input_revision", name="uq_reference_artifact_input"),
        CheckConstraint("item_count > 0 AND item_count <= 20000", name="ck_reference_artifact_count"),
        CheckConstraint("byte_count > 0 AND byte_count <= 16777216", name="ck_reference_artifact_bytes"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    scope_key: Mapped[str] = mapped_column(String(64))
    input_revision: Mapped[str] = mapped_column(String(64))
    source_collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    item_count: Mapped[int] = mapped_column(Integer)
    byte_count: Mapped[int] = mapped_column(Integer)
    content_digest: Mapped[str] = mapped_column(String(64))


class ReferenceExportArtifactItem(Base):
    __tablename__ = "reference_export_artifact_items"
    __table_args__ = (CheckConstraint("ordinal > 0", name="ck_reference_artifact_ordinal"),)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("reference_export_artifacts.id", ondelete="CASCADE"), primary_key=True)
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)


class ReferenceExportArtifactHead(Base):
    """종류/범위마다 마지막 승인 본문 하나를 pin한다. 읽을 때마다 갱신하지 않는다."""

    __tablename__ = "reference_export_artifact_heads"
    kind: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    artifact_id: Mapped[str] = mapped_column(ForeignKey("reference_export_artifacts.id", ondelete="RESTRICT"), index=True)


class ServiceExportSnapshot(Base):
    """유한 수명의 immutable DTO. 원천·이력 정본과 독립적인 HTTP 탐색 자료다."""

    __tablename__ = "service_export_snapshots"
    __table_args__ = (
        Index("ix_service_export_snapshot_expires", "expires_at"),
        UniqueConstraint("kind", "scope_key", "generation", name="uq_service_export_snapshot_generation"),
        Index("ix_service_export_snapshot_generation", "kind", "scope_key", "generation", "expires_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    scope_key: Mapped[str] = mapped_column(String(64))
    generation: Mapped[str] = mapped_column(String(36))
    source_collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    item_count: Mapped[int] = mapped_column(Integer)
    content_digest: Mapped[str] = mapped_column(String(64))
    artifact_id: Mapped[str | None] = mapped_column(ForeignKey("reference_export_artifacts.id", ondelete="RESTRICT"), nullable=True, index=True)


class ServiceExportSnapshotItem(Base):
    __tablename__ = "service_export_snapshot_items"
    snapshot_id: Mapped[str] = mapped_column(
        ForeignKey("service_export_snapshots.id", ondelete="CASCADE"), primary_key=True,
    )
    ordinal: Mapped[int] = mapped_column(Integer, primary_key=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)


class ReferenceExportInputRevision(Base):
    """참조 export 입력의 transaction-local statement revision. 무관한 PG commit과 독립이다."""

    __tablename__ = "reference_export_input_revisions"
    component: Mapped[str] = mapped_column(String(40), primary_key=True)
    epoch: Mapped[str] = mapped_column(String(36), nullable=False, default=lambda: str(uuid4()))
    revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")


class ReferenceExportRevisionMemo(Base):
    """입력 revision 계산 결과의 공유 memo(0061). 키는 프로세스 memo와 같다 — 입력별 transactional
    `(component, epoch, revision)`·본문 코드 지문·종류·head(세대·확인 시각·membership·proof).

    값(`revision`)은 여전히 실제 source·주소·매핑 행을 해시한 것이다. 이 표는 같은 키에서 그 해시를 다시 하지 않게 할
    뿐이다 — 5분 공항 수집의 준비 op는 run마다 새 프로세스라 프로세스 memo가 늘 비어 있어, 바뀌지 않은 철도역·버스·
    여객선 입력을 run마다 전부 다시 해시했다(운영 철도 777 ms × 4,419회). 종류마다 최근 행 몇 개만 둔다.
    """

    __tablename__ = "reference_export_revision_memos"
    __table_args__ = (Index("ix_reference_export_revision_memos_kind_created", "kind", "created_at"),)
    memo_key: Mapped[str] = mapped_column(String(64), primary_key=True)
    kind: Mapped[str] = mapped_column(String(40))
    revision: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ReferenceExportState(Base):
    """저변동 source 범위별 마지막 완결 성공과 실패 상태. native run 전체와 구분한다."""

    __tablename__ = "reference_export_states"
    kind: Mapped[str] = mapped_column(String(40), primary_key=True)
    scope_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    generation: Mapped[str] = mapped_column(String(36))
    attempt_order: Mapped[int] = mapped_column(Integer)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    member_ids: Mapped[list[int]] = mapped_column(JSON_TYPE)
    proof: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    last_attempt_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(120), nullable=True)


class RuntimeSetting(Base):
    """관리자 설정 화면에서 바꾼 런타임 설정(키-값). 지금은 provider 키만 쓴다(`app.services.runtime_settings`).

    값이 있으면 같은 이름의 env 설정보다 우선한다. 행이 없으면 env로 돌아간다. 값은 공용 `kortravelcommon.secrets`
    `SecretCipher`(Fernet)의 암호문만 둔다 — 평문은 CHECK로도 막는다(Fernet token은 `gAAAAA`로 시작한다). `hint`는 상태 표시용
    끝 4자(`secret_hint`, 짧으면 null)로, key 없이도 설정 상태를 답하려고 저장 때 남긴다.
    """

    __tablename__ = "runtime_settings"
    __table_args__ = (
        CheckConstraint("ciphertext LIKE 'gAAAAA%'", name="ck_runtime_settings_ciphertext"),
    )
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    ciphertext: Mapped[str] = mapped_column(Text)
    hint: Mapped[str | None] = mapped_column(String(8), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_by: Mapped[str | None] = mapped_column(String(200), nullable=True)


class RuntimeSettingAudit(Base):
    """런타임 설정 변경 감사 기록. 비밀 값은 `[REDACTED]`로만 남긴다."""

    __tablename__ = "runtime_setting_audits"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), Identity(), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    actor: Mapped[str | None] = mapped_column(String(200), nullable=True)
    action: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)


class AdminAuthEvent(Base):
    """관리 화면 로그인·로그아웃 기록. 관리 BFF(서버 쪽 login/logout route)만 관리자 토큰으로 남긴다."""

    __tablename__ = "admin_auth_events"
    __table_args__ = (
        CheckConstraint("event_type IN ('login', 'logout')", name="ck_admin_auth_events_type"),
        CheckConstraint("outcome IN ('success', 'failure')", name="ck_admin_auth_events_outcome"),
        # 보존 기간 정리(`record_auth_event`)가 오래된 행을 찾는다.
        Index("ix_admin_auth_events_at", "at"),
    )
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), Identity(), primary_key=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    event_type: Mapped[str] = mapped_column(String(16))
    outcome: Mapped[str] = mapped_column(String(16))
    username: Mapped[str | None] = mapped_column(String(128), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(64), nullable=True)
    client: Mapped[str | None] = mapped_column(String(128), nullable=True)


class MobilityRecord(Base):
    __tablename__ = "mobility_records"
    __table_args__ = (Index("ix_mobility_match", "dataset", "match_key"),)

    dataset: Mapped[str] = mapped_column(String(20), primary_key=True)
    ordinal: Mapped[int] = mapped_column(primary_key=True)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    match_key: Mapped[str | None] = mapped_column(String(64))
    search_text: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict] = mapped_column(JSON)


class EvDailyBudget(Base):
    __tablename__ = "ev_daily_budget"
    day: Mapped[date] = mapped_column(primary_key=True)
    calls: Mapped[int]
