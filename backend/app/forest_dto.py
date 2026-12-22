"""교통 상태 서비스의 호환 응답. 원문과 비공개 열이 섞이면 거부한다."""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class PageMeta(BaseModel):
    page_size: int
    next_cursor: str | None = None
    total: int | None = None


class Meta(BaseModel):
    duration_ms: int
    request_id: str
    page: PageMeta | None = None
    cluster: None = None


PriceHistoryUnavailableReason = Literal[
    "disabled",
    "not_configured",
    "upstream_not_found",
    "upstream_unsupported",
    "request_rejected",
    "upstream_no_collection",
    "upstream_timeout",
    "upstream_unavailable",
    "upstream_rejected",
    "upstream_contract",
]


class _StateModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class StateCoordinate(_StateModel):
    lon: float = Field(ge=-180.0, le=180.0)
    lat: float = Field(ge=-90.0, le=90.0)


class StateAddress(_StateModel):
    road: str | None = None
    jibun: str | None = None
    bjd_code: str | None = None


class FuelPriceState(_StateModel):
    product_key: str
    product_code: str
    product_name: str | None = None
    price: float | None
    unit: Literal["KRW/L"] = "KRW/L"
    provider_updated_at: AwareDatetime | None = None
    collected_at: AwareDatetime


class FuelStationState(_StateModel):
    feature_id: str
    kind: Literal["place"] = "place"
    category: str
    marker_icon: str
    marker_color: str
    name: str
    natural_key: str
    coord: StateCoordinate | None
    address: StateAddress
    phone: str | None = None
    brand_code: str | None = None
    brand_name: str | None = None
    is_self: bool | None = None
    is_24h: bool | None = None
    has_carwash: bool | None = None
    has_maintenance: bool | None = None
    has_cvs: bool | None = None
    lpg_available: bool | None = None
    prices: list[FuelPriceState]
    source_last_seen_at: AwareDatetime


class HighwayIncidentState(_StateModel):
    feature_id: str
    kind: Literal["notice"] = "notice"
    category: str
    marker_icon: str
    marker_color: str
    title: str
    notice_type: str
    natural_key: str
    occurred_at: AwareDatetime | None = None
    incident_type: str | None = None
    incident_type_code: str | None = None
    process_status: str | None = None
    process_status_code: str | None = None
    route_no: str | None = None
    route_name: str | None = None
    direction: str | None = None
    point_name: str | None = None
    message: str | None = None
    congestion_length: float | None = None
    coord: StateCoordinate | None


class ForestFreshness(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str
    generation: str
    source_collected_at: AwareDatetime | None
    loaded_at: AwareDatetime
    age_seconds: int
    max_age_seconds: int
    stale: bool
    item_count: int


class FuelStationOut(FuelStationState):
    distance_m: float | None = None


class HighwayIncidentOut(HighwayIncidentState):
    distance_m: float | None = None


class FuelStationListData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[FuelStationOut]
    truncated: bool
    freshness: ForestFreshness


class HighwayIncidentListData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[HighwayIncidentOut]
    truncated: bool
    freshness: ForestFreshness


class FuelStationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: FuelStationListData
    meta: Meta


class HighwayIncidentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: HighwayIncidentListData
    meta: Meta


class FuelStationDetailData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: FuelStationOut
    freshness: ForestFreshness


class HighwayIncidentDetailData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: HighwayIncidentOut
    freshness: ForestFreshness


class FuelStationDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: FuelStationDetailData
    meta: Meta


class HighwayIncidentDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: HighwayIncidentDetailData
    meta: Meta


class PriceHistoryPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_key: str
    product_code: str
    product_name: str | None
    price: float | None
    provider_updated_at: AwareDatetime | None
    observed_at: AwareDatetime
    collected_at: AwareDatetime | None


class PriceHistoryBlock(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["available", "unavailable"]
    reason: PriceHistoryUnavailableReason | None
    generated_at: AwareDatetime | None
    source_collected_at: AwareDatetime | None
    source_status: Literal["ok", "stale"] | None
    has_more: bool
    next_cursor: str | None
    truncated: bool
    items: list[PriceHistoryPoint]


class FuelStationPriceHistoryData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    feature_id: str
    natural_key: str
    current_prices: list[FuelPriceState]
    history: PriceHistoryBlock
    freshness: ForestFreshness


class ServiceStationPriceHistoryResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: FuelStationPriceHistoryData
    meta: Meta


class ForestDatasetStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str
    loaded: bool
    freshness: ForestFreshness | None
    error: str | None = None


class ForestStatusData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    store: Literal["ok"]
    datasets: list[ForestDatasetStatus]


class ForestStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: ForestStatusData
    meta: Meta
