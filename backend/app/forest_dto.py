"""교통 상태 서비스의 호환 응답. 원문과 비공개 열이 섞이면 거부한다."""

from datetime import date
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StrictBool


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


class RestAreaFuelLinkState(_StateModel):
    method: Literal[
        "name_route_code",
        "name_only",
        "name_prefix_route_code",
        "ambiguous",
        "route_conflict",
        "shared_station",
        "no_match",
    ]
    confidence: float = Field(ge=0.0, le=1.0)
    station_codes: list[str]
    candidates: list[str] = Field(default_factory=list)


class RestAreaState(_StateModel):
    feature_id: str
    kind: Literal["place"] = "place"
    category: str
    marker_icon: str
    marker_color: str
    name: str
    natural_key: str
    route_name: str | None = None
    direction: str | None = None
    coord: StateCoordinate | None
    address: StateAddress
    phone: str | None = None
    has_gas_station: bool | None = None
    has_lpg_station: bool | None = None
    has_ev_charger: bool | None = None
    fuel_link: RestAreaFuelLinkState | None = None


class RestAreaMenuItemState(_StateModel):
    name: str
    price: int | None
    tags: list[Literal["best", "premium", "recommended"]]
    season: Literal["all_year", "summer", "winter"] | None = None


class RestAreaStationPairState(_StateModel):
    feature_id: str
    name: str
    distance_m: float = Field(ge=0.0)
    confidence: float = Field(ge=0.0, le=1.0)
    method: str
    automatic: bool


class RestAreaMenuRecommendationState(_StateModel):
    name: str
    matched: StrictBool


class RestAreaFoodState(_StateModel):
    feature_id: str
    rest_area_name: str
    natural_key: str
    coord: StateCoordinate | None
    std_rest_code: str
    ex_name: str
    route_code: str | None = None
    route_name: str | None = None
    direction_code: Literal["up", "down"] | None = None
    link_method: Literal["name_exact", "name_merged"]
    link_confidence: float = Field(ge=0.0, le=1.0)
    menu_count: int = Field(ge=0)
    price_min: int | None = None
    price_median: int | None = None
    price_max: int | None = None
    menus: list[RestAreaMenuItemState] = Field(default_factory=list)
    menu_recommendations: list[RestAreaMenuRecommendationState] = Field(
        default_factory=list, max_length=3
    )
    recommended_menus: list[str] = Field(default_factory=list, max_length=3)
    featured: list[RestAreaMenuItemState]
    seasonal: list[RestAreaMenuItemState]
    menu_updated_on: date | None = None
    source_collected_at: AwareDatetime
    attribution: Literal["한국도로공사"] = "한국도로공사"
    stations: list[RestAreaStationPairState] = Field(default_factory=list)


class RestAreaFuelPriceState(_StateModel):
    feature_id: str
    kind: Literal["price"] = "price"
    service_area_code: str
    service_area_name: str | None = None
    std_rest_code: str | None = None
    route_code: str | None = None
    route_name: str | None = None
    direction: str | None = None
    oil_company: str | None = None
    phone: str | None = None
    address: str | None = None
    gasoline_price: int | None = None
    diesel_price: int | None = None
    lpg_price: int | None = None
    unit: Literal["KRW/L"] = "KRW/L"
    observed_at: AwareDatetime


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


class AirportState(_StateModel):
    feature_id: str
    kind: Literal["place"] = "place"
    category: str
    marker_icon: str
    marker_color: str
    name: str
    name_english: str
    iata_code: str
    icao_code: str | None = None
    municipality: str | None = None
    coord: StateCoordinate | None
    address: StateAddress


class ForestJoinStatus(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["ok", "degraded", "unavailable"]
    reason: Literal["below_min_rate", "no_matches", "not_measured"] | None = None
    joined_dataset: Literal["forest.rest_areas"] = "forest.rest_areas"
    total: int | None = None
    matched: int | None = None
    ambiguous: int | None = None
    unmatched: int | None = None
    rate: float | None = None
    min_rate: float | None = None
    measured_at: AwareDatetime | None = None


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
    join: ForestJoinStatus | None = None


class FuelStationOut(FuelStationState):
    distance_m: float | None = None


class RestAreaOut(RestAreaState):
    distance_m: float | None = None
    fuel_prices: list[RestAreaFuelPriceState] = Field(default_factory=list)


class HighwayIncidentOut(HighwayIncidentState):
    distance_m: float | None = None


class AirportOut(AirportState):
    distance_m: float | None = None


class FuelStationListData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[FuelStationOut]
    truncated: bool
    freshness: ForestFreshness


class RestAreaListData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[RestAreaOut]
    truncated: bool
    freshness: ForestFreshness
    fuel_price_freshness: ForestFreshness | None


class HighwayIncidentListData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[HighwayIncidentOut]
    truncated: bool
    freshness: ForestFreshness


class AirportListData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    items: list[AirportOut]
    truncated: bool
    freshness: ForestFreshness


class FuelStationListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: FuelStationListData
    meta: Meta


class RestAreaListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: RestAreaListData
    meta: Meta


class HighwayIncidentListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: HighwayIncidentListData
    meta: Meta


class AirportListResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: AirportListData
    meta: Meta


class PairedRestAreaFood(BaseModel):
    model_config = ConfigDict(extra="forbid")
    confidence: float = Field(ge=0.0, le=1.0)
    method: str
    distance_m: float
    rest_area: RestAreaFoodState


class FuelStationDetailData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: FuelStationOut
    freshness: ForestFreshness
    rest_area_food: PairedRestAreaFood | None = None
    food_freshness: ForestFreshness | None = None


class RestAreaDetailData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: RestAreaOut
    freshness: ForestFreshness
    fuel_price_freshness: ForestFreshness | None
    food: RestAreaFoodState | None = None
    food_freshness: ForestFreshness | None = None


class HighwayIncidentDetailData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: HighwayIncidentOut
    freshness: ForestFreshness


class AirportDetailData(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item: AirportOut
    freshness: ForestFreshness


class FuelStationDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: FuelStationDetailData
    meta: Meta


class RestAreaDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: RestAreaDetailData
    meta: Meta


class HighwayIncidentDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: HighwayIncidentDetailData
    meta: Meta


class AirportDetailResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    data: AirportDetailData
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
