from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from kortravelcommon.settings import AuthEventOutcome, AuthEventType
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
)


class ProviderCollectionStatus(BaseModel):
    source: str
    job_status: str | None = None
    name: str
    job_name: str | None = None
    mode: Literal["scheduled", "on_demand", "unconnected"] = "scheduled"
    enabled: bool
    status: str
    interval_seconds: int | None = None
    last_started_at: datetime | None = None
    last_success_at: datetime | None = None
    last_applied_at: datetime | None = Field(default=None, description="저장한 자료를 원천과 마지막으로 맞춘 시각. 일부를 읽지 못한 수집도 넣는다")
    partially_unread: bool = Field(default=False, description="저장한 자료가 일부를 읽지 못한 수집의 것인지")
    #: 실패 종류(`app/services/collection_failures.py` 코드의 소문자)나 `field_completeness_degraded`.
    error_code: str | None = None
    #: 최근 실행이 저장한 배치의 필드 채움률 판정. 게이트를 쓰지 않는 원천이나 보고서 없는 실행(실패 등)은 null.
    #: `degraded`면(실패가 아닐 때) `error_code`가 `field_completeness_degraded`다. 수집·export는 막지 않는다.
    field_completeness_status: Literal["ok", "degraded"] | None = None
    #: degraded 필드와 규칙(`필드:규칙`, 규칙은 `all_null`·`collapsed`·`dropped`).
    degraded_fields: list[str] | None = None


class ProviderStatusResponse(BaseModel):
    generated_at: datetime
    items: list[ProviderCollectionStatus]


class HealthResponse(BaseModel):
    status: str
    release_sha: str


class ReadyComponent(BaseModel):
    name: str
    status: Literal["ok", "timeout", "unavailable"]
    latency_ms: float


class ReadyResponse(BaseModel):
    status: Literal["ok", "degraded"]
    ready: bool
    components: list[ReadyComponent]


class VersionResponse(BaseModel):
    service: str
    version: str
    commit: str


class BackupFile(BaseModel):
    filename: str
    size_bytes: int
    created_at: datetime


class BackupListResponse(BaseModel):
    items: list[BackupFile]


class BackupRestoreResponse(BaseModel):
    status: Literal["restored"]
    restored_from: BackupFile
    pre_restore_backup: BackupFile


# --- 내부 서비스 export (ADR-013) -------------------------------------------------
# `/v1/service/exports/*`는 kor-travel-map 같은 내부 소비자가 저장 데이터를 일괄로 읽는 경로다.
# 응답은 concierge export와 같은 무-envelope 모양 `{items, next_cursor, has_more}`이고
# cursor는 불투명 문자열이다. 원본 provider 행은 `raw`로 그대로 넘긴다(소비자의 lineage 증거).


class ExportCollectionState(BaseModel):
    """이 export가 근거로 삼는 forest 수집의 상태. 오류 문구는 노출하지 않는다.

    `failed`·`stale`은 "이 집합을 낼 수 없다"는 503 사유라 200 본문에서는 언제나 false다.
    `last_attempt_failed`는 마지막 수집 시도가 실패했는지의 사실이다 — 참조 데이터는 마지막 성공이 stale
    기준 안이면 그 뒤 시도가 실패해도 마지막 성공 수집의 집합을 200으로 내고 이 값을 true로 둔다(ADR-013).
    `partially_unread`면 원천을 끝까지 받았지만 일부 행을 읽지 못한 집합이다. 읽은 행은 새것이고, 원천에서 사라졌을 수
    있는 항목이 남아 있다. 기한은 `last_applied_at`으로 본다.
    """

    source: str
    last_success_at: datetime | None = Field(default=None, description="빠짐없이 읽은 마지막 수집의 시각")
    last_applied_at: datetime | None = Field(default=None, description="이 집합을 원천과 마지막으로 맞춘 시각. 일부를 읽지 못한 수집도 넣는다")
    partially_unread: bool = Field(default=False, description="일부 행을 읽지 못한 수집의 집합인지")
    failed: bool
    stale: bool
    last_attempt_failed: bool


class ExportSourceDataset(BaseModel):
    """원천 데이터셋의 고정 정보. `provider`·`dataset`·`entity_type`은 kor-travel-map이 쓰는 값과 같다."""

    dataset: str
    title: str
    provider: str
    entity_type: str
    kind: Literal["place", "route", "area", "notice", "supplement"] = Field(description="`supplement`는 다른 장소에 붙이는 자료다. 장소 번호가 없다")
    category: str = Field(description="kor-travel-map 분류 코드")
    attribution: str
    source_url: str
    reference_date: str | None = Field(default=None, description="자료가 말하는 날. 화면에 출처와 함께 적는다. 항목마다 다르거나 계속 바뀌는 자료는 비어 있다")
    caution: str | None = Field(default=None, description="값과 함께 보여 줄 주의. 탐방로 통제는 지금의 통제 여부가 아니라는 말이 들어 있다")
    subsets: dict[str, str] = Field(description="자료 번호와 이름. 자료가 하나뿐이면 비어 있다")


class ExportSourceGeometry(BaseModel):
    """GeoJSON 도형(WGS84 경도, 위도). 경로는 선, 경계는 면이다. 떨어진 구간 사이는 이어지지 않는다."""

    type: Literal["LineString", "MultiLineString", "Polygon", "MultiPolygon"]
    coordinates: list


class ExportSourceFeature(BaseModel):
    source_entity_id: str = Field(description="원천 식별자. 안정 자연키이며 kor-travel-map의 `source_entity_id`와 같다")
    subset: str | None = Field(default=None, description="자료 번호")
    name: str
    latitude: float | None = None
    longitude: float | None = None
    region_name: str | None = None
    address: str | None = None
    phone_number: str | None = None
    homepage_url: str | None = None
    operating_status: str | None = Field(default=None, description="원천이 이름 뒤에 적은 운영 상태(예: `휴장`)")
    attributes: dict = Field(description="데이터셋별 추가 값. 값이 없으면 null이다")
    revision: int = Field(description="내용이 바뀌거나 사라졌다 돌아올 때 1씩 오른다")
    changed_at: datetime
    first_seen_at: datetime
    last_seen_at: datetime
    raw: dict = Field(description="kor-travel-map이 직접 수집할 때 저장하던 원본 dict와 같은 모양")
    raw_payload_hash: str = Field(description="`raw`의 해시. kor-travel-map의 `raw_payload_hash`와 같은 규칙이다")
    geometry: ExportSourceGeometry | None = None


class SourceFeatureExportPage(BaseModel):
    generated_at: datetime
    collection: ExportCollectionState
    dataset: ExportSourceDataset
    items: list[ExportSourceFeature]
    next_cursor: str | None = None
    has_more: bool


class ExportPlaceListEntry(BaseModel):
    key: str
    title: str
    provider: str
    source_name: str = Field(description="명단을 만든 곳. 화면에 적을 출처")
    source_url: str = Field(description="명단을 알린 곳의 주소")


class ExportPlacePhoto(BaseModel):
    url: str
    title: str
    attribution: str = Field(description="사진마다 화면에 적을 출처")
    license: str
    month: str | None = Field(default=None, description="촬영한 달(`YYYYMM`)")
    location: str | None = None


class ExportPlace(BaseModel):
    """장소 하나. 데이터셋이 달라도 같은 모양이다."""

    place_id: UUID = Field(description="바뀌지 않는 장소 번호. kor-travel-map에서 온 장소는 Map의 `feature_id`와 같다")
    dataset: str
    subset: str | None = None
    kind: Literal["place", "route", "area", "notice"]
    category: str = Field(description="kor-travel-map 분류 코드")
    name: str
    latitude: float | None = Field(default=None, description="경로는 시작점, 경계는 면 안의 한 점이다")
    longitude: float | None = None
    region_name: str | None = None
    address: str | None = None
    phone_number: str | None = None
    homepage_url: str | None = None
    operating_status: str | None = None
    attributes: dict
    attribution: str = Field(description="화면에 적을 출처")
    source_url: str
    reference_date: str | None = Field(default=None, description="자료가 말하는 날. 화면에 출처와 함께 적는다. 항목마다 다르거나 계속 바뀌는 자료는 비어 있다")
    has_geometry: bool
    lists: list[ExportPlaceListEntry] = Field(default=[], description="이 장소가 든 추천 명단")
    photos: list[ExportPlacePhoto] = []
    map_place_ids: list[UUID] = Field(default=[], description="같은 곳을 가리키는 다른 번호. kor-travel-map의 다른 자료 가운데 확인한 것과, 이 장소가 대신하는 다른 기록의 번호다")
    revision: int
    changed_at: datetime
    retired_at: datetime | None = Field(default=None, description="원천에서 사라진 것을 확인한 시각. 나머지 값은 마지막으로 받은 내용이다")


class ExportPlaceSupplement(BaseModel):
    """다른 자료가 이 장소에 대해 알려 주는 것. 그 자료의 출처와 주의를 함께 보여 준다."""

    dataset: str
    title: str = Field(description="자료 이름")
    name: str
    match: str = Field(description="붙인 근거. `name` 이름이 같음, `section` 이 길의 일부 구간, `park` 이 국립공원 전체의 자료, "
                       "`trail_unknown` 이 국립공원의 탐방로인데 어느 탐방로인지 확인 안 됨(`name`에 구간이 적혀 있다), "
                       "`kept` 장소의 이름이 바뀌어 지금 규칙으로는 붙지 않는 이전의 짝")
    timing: Literal["current", "unknown", "planned", "past"] | None = Field(default=None, description="통제 자료에 적힌 날짜로 본 때. `current`는 적힌 기간에 "
        "오늘이 들거나, 올린 지 30일이 안 됐거나, 끝을 적지 않았거나 읽지 못한 것이다. `unknown`은 날짜를 읽지 못한 것이다. 조회할 때 계산하므로 "
        "이것이 바뀌어도 `revision`은 오르지 않는다. 지금 통제하는지, 열렸는지를 뜻하지 않는다. 다른 자료는 null이다")
    address: str | None = None
    phone_number: str | None = None
    homepage_url: str | None = None
    attributes: dict = Field(description="자료별 값. 값이 없으면 null이다")
    attribution: str = Field(description="화면에 적을 출처")
    source_url: str
    reference_date: str | None = Field(default=None, description="자료가 말하는 날")
    caution: str | None = Field(default=None, description="값과 함께 보여 줄 주의")
    collected_at: datetime | None = Field(description="이 자료를 제공기관에서 마지막으로 받은 시각. 화면에 함께 보여 주어 오래된 값을 지금 값으로 읽지 않게 한다")
    changed_at: datetime


class ExportPlaceDetail(ExportPlace):
    supplements: list[ExportPlaceSupplement] = Field(default=[], description="이 장소에 붙인 보강 자료. 통제는 지금 것, 때를 모르는 것, 계획, 최근 이력 순이다")
    supplements_total: int = Field(default=0, description="붙인 보강 자료의 전체 수. `supplements`의 수보다 크면 나머지를 잘랐다")
    supplements_truncated: bool = Field(default=False, description="지난 통제 이력이 많아 오래된 것을 잘랐다. 지난 것이 아닌 통제와 다른 자료는 자르지 않는다")
    aliases: list[UUID] = Field(description="같은 장소를 가리키는 다른 번호")
    geometry: ExportSourceGeometry | None = None


class ExportPlaceList(BaseModel):
    items: list[ExportPlace]
    truncated: bool = Field(description="조건에 맞는 장소가 더 있는데 `limit`에서 잘랐다")


class ExportPlaceBatchItem(BaseModel):
    requested_id: UUID
    place: ExportPlace | None = None


class ExportPlaceBatch(BaseModel):
    items: list[ExportPlaceBatchItem]


class ExportListedPlace(BaseModel):
    item_id: UUID = Field(description="바뀌지 않는 항목 번호. kor-travel-map의 `curation_item_id`와 같다")
    position: int = Field(description="원래 명단의 순서. kor-travel-map에 남은 장소의 자리는 비어 있다")
    name: str = Field(description="명단에 적힌 이름")
    place: ExportPlace


class ExportPlaceListDetail(BaseModel):
    """추천 명단 가운데 숲·산 장소만. 같은 명단의 나머지 장소는 kor-travel-map에 있다."""

    list_id: UUID = Field(description="바뀌지 않는 명단 번호. kor-travel-map의 `collection_id`와 같다")
    key: str
    title: str
    provider: str
    source_name: str
    source_url: str
    item_summary: str = Field(description="명단의 모든 장소에 붙이는 설명")
    items: list[ExportListedPlace] = Field(description="명단의 순서대로. 은퇴한 장소도 `retired_at`과 함께 있다")


class ForestPlaceListItem(BaseModel):
    place_id: UUID
    name: str = Field(description="명단에 적힌 이름")
    place_name: str
    dataset_title: str
    address: str | None = None
    retired: bool


class ForestPlaceList(BaseModel):
    key: str
    title: str
    source_name: str
    source_url: str
    items: list[ForestPlaceListItem]


class ForestPlaceLists(BaseModel):
    lists: list[ForestPlaceList]


class SourceFeatureItem(BaseModel):
    id: int
    subset: str | None = None
    source_entity_id: str
    name: str
    latitude: float | None = None
    longitude: float | None = None
    region_name: str | None = None
    address: str | None = None
    phone_number: str | None = None
    homepage_url: str | None = None
    operating_status: str | None = None
    attributes: dict
    revision: int
    changed_at: datetime
    last_seen_at: datetime
    retired_at: datetime | None = None


class SourceFeatureList(BaseModel):
    dataset: str
    title: str
    attribution: str
    source_url: str
    reference_date: str | None = Field(default=None, description="자료가 말하는 날. 화면에 출처와 함께 적는다. 항목마다 다르거나 계속 바뀌는 자료는 비어 있다")
    last_success_at: datetime | None = None
    last_applied_at: datetime | None = Field(default=None, description="저장한 자료를 원천과 마지막으로 맞춘 시각. 일부를 읽지 못한 수집도 넣는다")
    partially_unread: bool = Field(default=False, description="저장한 자료가 일부를 읽지 못한 수집의 것인지")
    last_attempt_failed: bool
    total: int = Field(description="검색 조건에 맞는 전체 항목 수")
    regions: list[str]
    subsets: dict[str, str]
    items: list[SourceFeatureItem]


# --- 관리 화면 로그인 기록. 이벤트와 오류 값은 `kortravelcommon.settings`를 따른다. ---

#: 로그 줄·표에 그대로 보여도 안전한 출력 가능 문자(제어 문자 없음).
AdminPrintableText = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00-\x1f\x7f]*$")]


class AuthEventRecord(BaseModel):
    """`kortravelcommon.settings.AuthEventRecord`·UI `AuthEventRow`와 같은 모양(id는 문자열)."""

    id: str
    at: datetime = Field(description="기록 시각(UTC)")
    type: AuthEventType
    outcome: AuthEventOutcome
    username: str | None = None
    reason: str | None = None
    client: str | None = None


class AuthEventCreate(BaseModel):
    """관리 BFF(서버 쪽 login/logout route)만 관리자 토큰으로 보낸다. 시각은 API가 정한다."""

    model_config = ConfigDict(extra="forbid")
    type: AuthEventType
    outcome: AuthEventOutcome
    username: Annotated[AdminPrintableText, Field(max_length=128)] | None = None
    reason: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_.:-]{1,64}$")] | None = None
    client: Annotated[AdminPrintableText, Field(max_length=128)] | None = None


class AuthEventPage(BaseModel):
    items: list[AuthEventRecord]
    next_before_id: int | None = Field(default=None, description="다음(더 오래된) 쪽을 읽을 `before_id`. 더 없으면 null.")


class AdminRoleLabel(BaseModel):
    """`@kor-travel/ui/admin-identity`의 `AdminIdentityRole`·`kortravelcommon.admin_roles.role_labels`와 같은 모양."""

    key: Literal["viewer", "operator", "admin"]
    label: str


class AdminIdentity(BaseModel):
    """관리 화면 rail 하단 AdminIdentity 표시용. 역할은 위계 순서(viewer → operator → admin)다."""

    actor: str = Field(description="관리 BFF가 실은 세션 사용자(`X-Kor-Travel-Forest-Actor`). 없으면 forest-admin.")
    roles: list[AdminRoleLabel]
