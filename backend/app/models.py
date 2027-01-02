from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from kortravelcommon.collection_load import collection_load_tables
from kortravelcommon.provider_keys import provider_key_table
from kortravelcommon.schedule_settings import schedule_settings_table
from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Identity,
    Integer,
    String,
    LargeBinary,
    Text,
    UniqueConstraint,
    Uuid,
    literal,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


JSON_TYPE = JSON().with_variant(JSONB, "postgresql")


class CollectionRun(Base):
    __tablename__ = "collection_runs"
    __table_args__ = (
        # 채움률 기준선·운영 상태가 trigger마다 "보고서가 있는 최근 실행"을 거꾸로 한 행만 읽는다.
        Index("ix_collection_runs_field_completeness", "trigger", "id",
              postgresql_where=text("field_completeness IS NOT NULL"),
              sqlite_where=text("field_completeness IS NOT NULL")),
        # 실행 중 행(평소 0~2개)만 읽는다: Dagster 회수.
        # 질의는 `COLLECTION_RUN_RUNNING` literal을 쓴다 — 아래 상수 설명.
        Index("ix_collection_runs_status_id", "status", "id"),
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


#: `collection_runs.status = 'running'`의 오른쪽 값. 바인드 변수가 아니라 SQL literal로 낸다.
#: asyncpg prepared statement가 generic plan으로 바뀌면 `status = $n`의 선택도를 상태 종류 수로만 짐작해(약 1/6)
#: `ix_collection_runs_status_id` 대신 기본키를 끝까지 훑는다(합성 1.8만 행: 372블록 대 3블록). literal이면 통계로 'running'이
#: 드문 값임을 알아 어느 계획에서나 이 인덱스를 고른다.
COLLECTION_RUN_RUNNING = literal("running", String(30), literal_execute=True)


class RawApiResponse(Base):
    __tablename__ = "raw_api_responses"
    __table_args__ = (
        # 원천·주소별 마지막 응답을 찾는다.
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


class ForestCollectionState(Base):
    __tablename__ = "forest_collection_states"
    __table_args__ = (UniqueConstraint("source", name="uq_forest_collection_state_source"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    last_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    #: 저장한 집합이 일부를 읽지 못한 수집의 것이면 그 시각. 끝까지 받아 읽은 행만 반영했고 실행은 실패로 남았다. 완전히 성공하면 비운다.
    last_partial_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: 실패 종류의 고정 코드(`app/services/collection_failures.py`). `last_error`가 있을 때만 있다.
    last_error_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    @property
    def last_applied_at(self) -> datetime | None:
        """저장한 집합을 원천과 마지막으로 맞춘 시각. 내보내기의 기한은 이것으로 본다. 실패 표시와 경보는 `last_success_at`을 본다."""
        return self.last_partial_at or self.last_success_at


#: 관리 화면에서 저장한 외부 API 키의 암호문. 열과 CHECK는 공용 선언이 정한다.
runtime_settings = provider_key_table(Base.metadata)
#: 관리 화면에서 바꾼 수집 주기, 수집 실행이 쓴 자원과 실시간 화면을 보는 중인지. 셋 다 열은 공용이 정한다.
schedule_settings = schedule_settings_table(Base.metadata)
collection_loads = collection_load_tables(Base.metadata)


class RuntimeSettingAudit(Base):
    """외부 API 키를 저장하거나 지운 기록. 키의 이름만 남기고 값은 남기지 않는다."""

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


class SourceFeature(Base):
    """숲·산 원천 항목(자연휴양림, 등산 코스, 숲길 지점). 데이터셋 등록은 `app/services/source_features.py`에 있다.

    한 번의 성공 수집이 데이터셋 전체를 바꾼다. 사라진 항목은 지우지 않고 `retired_at`을 적는다. 다시 나타나면 같은 행을
    되살린다. `revision`은 내용이 바뀌거나 은퇴·복귀할 때만 오른다.
    """

    __tablename__ = "source_features"
    __table_args__ = (
        UniqueConstraint("source", "source_entity_id", name="uq_source_features_entity"),
        CheckConstraint("(latitude IS NULL) = (longitude IS NULL)", name="ck_source_features_point"),
        Index("ix_source_features_active", "source", "id", postgresql_where=text("retired_at IS NULL")),
        Index("ix_source_features_position", "latitude", "longitude",
              postgresql_where=text("retired_at IS NULL AND latitude IS NOT NULL")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    #: 데이터셋 이름. Map의 `dataset_key`와 같다.
    source: Mapped[str] = mapped_column(String(40))
    #: 자료가 여럿인 데이터셋의 자료 번호. 자료마다 따로 받고 따로 바꾼다.
    subset: Mapped[str | None] = mapped_column(String(20), nullable=True)
    source_entity_id: Mapped[str] = mapped_column(Text)
    name: Mapped[str] = mapped_column(Text)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    region_name: Mapped[str | None] = mapped_column(String(80), nullable=True)
    address: Mapped[str | None] = mapped_column(Text, nullable=True)
    phone_number: Mapped[str | None] = mapped_column(Text, nullable=True)
    homepage_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    operating_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    attributes_json: Mapped[dict] = mapped_column(JSON_TYPE)
    #: Map이 저장하는 원본 dict와 같은 모양. `raw_payload_hash`는 이 값의 해시다.
    raw_item_json: Mapped[dict] = mapped_column(JSON_TYPE)
    raw_payload_hash: Mapped[str] = mapped_column(String(32))
    #: 제공기관이 준 행 그대로.
    provider_item_json: Mapped[dict | None] = mapped_column(JSON_TYPE, nullable=True)
    #: 경로 도형(2차원 WGS84 WKB, `app/services/source_geometry.py`).
    geometry_wkb: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    content_hash: Mapped[str] = mapped_column(String(32))
    revision: Mapped[int] = mapped_column(Integer)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    retired_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SourceFeatureSupplement(Base):
    """보강 자료의 항목을 어느 장소에 붙였는지. 수집할 때마다 규칙으로 다시 만든다(`app/services/supplements.py`)."""

    __tablename__ = "source_feature_supplements"
    __table_args__ = (Index("ix_source_feature_supplements_target", "target_id"),)

    supplement_id: Mapped[int] = mapped_column(ForeignKey("source_features.id", ondelete="CASCADE"), primary_key=True)
    target_id: Mapped[int] = mapped_column(ForeignKey("source_features.id", ondelete="CASCADE"), primary_key=True)
    #: 붙인 근거(`name`, `section`, `park` 등).
    match: Mapped[str] = mapped_column(String(20))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AddressPosition(Base):
    """좌표가 없는 장소를 주소로 찾은 결과(`app/services/address_positions.py`). 원천 자료와 섞지 않는다. 지도에 못 올리면 이유를 적는다."""

    __tablename__ = "address_positions"
    __table_args__ = (
        CheckConstraint("(result = 'found') = (latitude IS NOT NULL AND longitude IS NOT NULL)", name="ck_address_positions_found"),)

    source_feature_id: Mapped[int] = mapped_column(ForeignKey("source_features.id", ondelete="CASCADE"), primary_key=True)
    #: 찾을 때의 주소. 지금 주소와 다르면 쓰지 않고 다시 찾는다.
    address: Mapped[str] = mapped_column(Text)
    #: `road`(도로명), `parcel`(지번). 찾지 않았으면 비어 있다.
    method: Mapped[str | None] = mapped_column(String(10), nullable=True)
    #: `found` 또는 지도에 올리지 않은 이유.
    result: Mapped[str] = mapped_column(String(20))
    matched_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    checked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PlaceId(Base):
    """밖에 알리는 장소 번호. 한 항목에 여럿일 수 있고 그중 하나가 대표다(ADR-023).

    항목을 처음 저장할 때 번호를 하나 만든다. kor-travel-map에서 넘어온 장소는 Map의 번호를 이어받아 대표로 삼는다. 한 번 알린 번호는
    지우지 않는다. 항목이 은퇴해도, Map에서 여럿이던 장소가 하나로 합쳐져도 옛 번호로 찾을 수 있다. 7일만 두는 산사태 예보는 예외다.
    """

    __tablename__ = "place_ids"
    __table_args__ = (
        CheckConstraint("origin IN ('forest', 'map')", name="ck_place_ids_origin"),
        Index("ix_place_ids_feature", "source_feature_id"),
        Index("uq_place_ids_primary", "source_feature_id", unique=True,
              postgresql_where=text("is_primary"), sqlite_where=text("is_primary")),
    )

    place_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    source_feature_id: Mapped[int] = mapped_column(ForeignKey("source_features.id", ondelete="RESTRICT"))
    origin: Mapped[str] = mapped_column(String(10))
    is_primary: Mapped[bool] = mapped_column(Boolean)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PlaceList(Base):
    """추천 명단(한국관광 100선, 수목원 스탬프투어 등). 내용의 정본은 `app/services/place_extras.json`이다."""

    __tablename__ = "place_lists"

    list_key: Mapped[str] = mapped_column(String(100), primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    provider: Mapped[str] = mapped_column(String(80))
    source_name: Mapped[str] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text)
    #: 바뀌지 않는 명단 번호. kor-travel-map의 `collection_id`와 같다. `0004`를 올린 뒤 명단을 다시 넣을 때까지 비어 있다.
    list_id: Mapped[uuid.UUID | None] = mapped_column(unique=True)
    #: 명단의 모든 장소에 붙이는 설명.
    item_summary: Mapped[str | None] = mapped_column(Text)


class PlaceListItem(Base):
    __tablename__ = "place_list_items"
    __table_args__ = (Index("ix_place_list_items_place", "place_id"),)

    list_key: Mapped[str] = mapped_column(ForeignKey("place_lists.list_key", ondelete="CASCADE"), primary_key=True)
    place_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("place_ids.place_id", ondelete="RESTRICT"), primary_key=True)
    #: 원래 명단의 순서. 나머지 장소가 Map에 있어 번호가 건너뛴다.
    position: Mapped[int] = mapped_column(Integer)
    #: 명단에 적힌 이름. 장소 이름과 다를 수 있다.
    name: Mapped[str] = mapped_column(Text)
    #: 바뀌지 않는 항목 번호. kor-travel-map의 `curation_item_id`와 같다.
    item_id: Mapped[uuid.UUID | None] = mapped_column(unique=True)


class PlacePhoto(Base):
    """한국관광공사 관광사진. 주소만 두고 파일은 저장하지 않는다."""

    __tablename__ = "place_photos"

    place_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("place_ids.place_id", ondelete="RESTRICT"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True)
    url: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    photographer: Mapped[str | None] = mapped_column(Text, nullable=True)
    month: Mapped[str | None] = mapped_column(String(6), nullable=True)
    location: Mapped[str | None] = mapped_column(Text, nullable=True)


class PlaceMapTwin(Base):
    """같은 곳을 가리키는 kor-travel-map의 다른 자료(관광공사, 고캠핑 등). 확인한 것만 있다.

    휴양림 자료와 수목원 자료에 함께 있는 곳은 두 항목이 같은 Map 번호를 가리킨다.
    """

    __tablename__ = "place_map_twins"
    __table_args__ = (Index("ix_place_map_twins_place", "place_id"),)

    map_place_id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    place_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("place_ids.place_id", ondelete="RESTRICT"), primary_key=True)


class SourceFetchPage(Base):
    """아직 끝나지 않은 수집이 받아 둔 응답 페이지. 다음 실행이 이어서 쓰고, 모든 자료를 끝까지 받으면 지운다."""

    __tablename__ = "source_fetch_pages"

    source: Mapped[str] = mapped_column(String(40), primary_key=True)
    subset: Mapped[str] = mapped_column(String(20), primary_key=True)
    page_size: Mapped[int] = mapped_column(Integer, primary_key=True)
    page: Mapped[int] = mapped_column(Integer, primary_key=True)
    body: Mapped[bytes] = mapped_column(LargeBinary)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
