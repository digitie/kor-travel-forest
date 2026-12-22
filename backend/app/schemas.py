from __future__ import annotations

from datetime import date, datetime
from math import isfinite
from typing import Annotated, Any, Literal

from kortravelcommon.settings import AuthEventOutcome, AuthEventType, SecretStatusError
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    model_validator,
)

from app.services.ev_values import CHARGER_KIND, CHARGER_STATUS

FuelSearchProductCode = Literal["B027", "B034", "D047", "C004", "K015"]


class PublicNearbyFuelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    latitude: float = Field(ge=-90, le=90, description="사용자 위치의 WGS84 위도")
    longitude: float = Field(ge=-180, le=180, description="사용자 위치의 WGS84 경도")
    product_code: FuelSearchProductCode


class FuelViewportBounds(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    west: float = Field(ge=-180, le=180)
    south: float = Field(ge=-90, le=90)
    east: float = Field(ge=-180, le=180)
    north: float = Field(ge=-90, le=90)

    @model_validator(mode="after")
    def ordered_edges(self):
        if self.west >= self.east or self.south >= self.north:
            raise ValueError("서쪽·남쪽 경계는 각각 동쪽·북쪽 경계보다 작아야 합니다.")
        return self


class PublicFuelRankingRequest(PublicNearbyFuelRequest):
    latitude: float = Field(ge=-90, le=90, description="지도 중심의 WGS84 위도")
    longitude: float = Field(ge=-180, le=180, description="지도 중심의 WGS84 경도")
    offset: int = Field(default=0, ge=0, le=9223372036854775807, description="건너뛸 주유소 수. 한 페이지는 최대 100곳")
    brands: list[Literal["SKE", "GSC", "HDO", "SOL", "ALT", "NHO", "RTX", "NCO", "SKG", "E1G", "ETC"]] = Field(default_factory=list)
    self_only: bool = False
    open_24h: bool = False
    carwash: bool = False
    maintenance: bool = False
    cvs: bool = False
    kpetro: bool = False
    near_min: Literal[10, 20, 30, 50, 70, 100, 150, 200] | None = Field(
        default=None, description="선택 범위·상표·시설 조건을 만족하는 유종 최저가에 더할 금액(원)")


class PublicFuelRadiusRequest(PublicFuelRankingRequest):
    search_area: Literal["radius_5km"]


class PublicFuelViewportRequest(PublicFuelRankingRequest):
    search_area: Literal["viewport"]
    bounds: FuelViewportBounds


class NearbyFuelQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)
    latitude: float = Field(ge=-90, le=90, description="호출자가 제공하는 WGS84 위도")
    longitude: float = Field(ge=-180, le=180, description="호출자가 제공하는 WGS84 경도")
    radius_m: int = Field(default=5000, ge=1, le=50000, description="검색 반경, 미터(m). 최대 50km")
    product_codes: list[FuelSearchProductCode] = Field(default_factory=lambda: ["B027", "B034", "D047", "C004", "K015"], min_length=1, max_length=5)
    limit_per_product: int = Field(default=5, ge=1, le=20, description="유종별 최저가 동률 결과 상한")


class NearbyFuelListQuery(NearbyFuelQuery):
    limit_per_product: int = Field(default=20, ge=1, le=20, description="유종별 표시 주유소 상한")
    sort_by: Literal["price", "distance"] = "price"


class FuelWidgetQuery(NearbyFuelListQuery):
    product_codes: list[Literal["B027", "D047", "B034", "K015"]] = Field(
        default_factory=lambda: ["B027", "D047", "B034", "K015"], min_length=1, max_length=4)


class RegionalFuelQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False, hide_input_in_errors=True)
    scope: Literal["nationwide", "sigungu"] = "nationwide"
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    sido_value: str | None = Field(default=None, min_length=1, max_length=40, description="명시적 Opinet 시도 코드")
    sigungu_value: str | None = Field(default=None, min_length=1, max_length=80, description="명시적 Opinet 시군구 코드")
    product_codes: list[FuelSearchProductCode] = Field(default_factory=lambda: ["B027", "B034", "D047", "C004", "K015"], min_length=1, max_length=5)

    @model_validator(mode="after")
    def paired_location(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("latitude와 longitude를 함께 지정해야 합니다.")
        if (self.sido_value is None) != (self.sigungu_value is None):
            raise ValueError("시도·시군구 코드를 함께 지정해야 합니다.")
        if self.scope == "sigungu" and self.sido_value is None and self.latitude is None:
            raise ValueError("시군구 조회에는 좌표 또는 명시적 지역 코드가 필요합니다.")
        return self


class FuelSearchStation(BaseModel):
    station_key: str
    name: str
    address: str | None = None
    brand_name: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    price: float
    distance_m: float | None = None


class FuelSearchProduct(BaseModel):
    product_code: FuelSearchProductCode
    product_name: str
    station_count: int | None = None
    average_price: float | None = None
    minimum_price: float | None = None
    cheapest_station_count: int | None = None
    cheapest_stations: list[FuelSearchStation] = Field(default_factory=list)
    truncated: bool = False


class FuelSearchCollection(BaseModel):
    source: Literal["opinet_browser"] = "opinet_browser"
    status: Literal["ready", "unavailable"]
    reason: str | None = None
    generated_at: datetime | None = None
    last_success_at: datetime | None = None
    update_pending: bool = False
    stale: bool = False
    last_attempt_failed: bool = False


class FuelSearchRegion(BaseModel):
    status: Literal["resolved", "unavailable"]
    method: str
    reason: str | None = None
    sido_value: str | None = None
    sigungu_value: str | None = None
    label: str | None = None
    address_provider: str | None = None


class FuelSearchResponse(BaseModel):
    scope: Literal["radius", "nationwide", "sigungu"]
    collection: FuelSearchCollection
    products: list[FuelSearchProduct]
    latitude: float | None = None
    longitude: float | None = None
    radius_m: int | None = None
    region: FuelSearchRegion | None = None
    price_unit: Literal["KRW/L"] = "KRW/L"
    distance_method: Literal["great_circle_6371008.8m"] = "great_circle_6371008.8m"


class FuelRankedSearchProduct(FuelSearchProduct):
    ranked_stations: list[FuelSearchStation] = Field(default_factory=list)
    ranking_truncated: bool = False


class FuelRankedSearchResponse(FuelSearchResponse):
    products: list[FuelRankedSearchProduct]
    sort_by: Literal["price", "distance"] = "price"


class PublicFuelRankedStation(FuelSearchStation):
    is_kpetro: bool | None = Field(
        default=None, description="품질인증 주유소 표시(오피넷 KPETRO_YN). 원천에서 확인되지 않으면 null")


class PublicFuelPageProduct(BaseModel):
    product_code: FuelSearchProductCode
    product_name: str
    station_count: int | None = Field(ge=0, description="필터 적용 후 전체 주유소 수. 공개 세대가 없으면 null")
    cohort_revision: str | None = Field(description="브랜드·시설 조건에 맞는 전체 주유소 키의 지문. "
                                        "해당 조건이나 공개 세대가 없으면 null. 페이지 간 generated_at과 함께 비교한다.")
    ranked_stations: list[PublicFuelRankedStation] = Field(max_length=100)


class PublicFuelPageResponse(BaseModel):
    search_area: Literal["radius_5km", "viewport"]
    collection: FuelSearchCollection
    products: list[PublicFuelPageProduct]


class RestAreaHours(BaseModel):
    """휴게소 기준정보의 운영 시각. 적용 요일과 입점 시설별 시간은 확인되지 않는다."""

    open: str | None = Field(default=None, description="운영 시작 시각 원문(operOpenHhmm)")
    close: str | None = Field(default=None, description="운영 종료 시각 원문(operCloseHhmm)")


class PublicParkingHours(BaseModel):
    weekday_open: str | None = None
    weekday_close: str | None = None
    saturday_open: str | None = None
    saturday_close: str | None = None
    holiday_open: str | None = None
    holiday_close: str | None = None


class ParkingWeekRow(BaseModel):
    day: int = Field(ge=0, le=6, description="일요일 0, 월요일 1부터 토요일 6")
    label: str
    text: str


class ParkingToday(BaseModel):
    date: date
    status: Literal["open", "closed", "unknown"]
    text: str = Field(description="오늘 시작하는 영업일 기준 안내. 전날 영업이 이어져도 휴무일 수 있다.")
    carry_until: str | None = Field(description="전날 영업이 현재 이어지는 경우의 종료 시각. 06:00 미만만 해당")


class ParkingHoursSummary(BaseModel):
    as_of: datetime
    today: ParkingToday
    week: list[ParkingWeekRow]


class ParkingEnrichment(BaseModel):
    source: Literal["15134478", "15099883"]
    provider_id: str
    capacity: int | None
    available_spaces: int | None
    availability_collected_at: datetime | None
    free_minutes: int | None
    entrance_latitude: float | None
    entrance_longitude: float | None


class PublicParkingItem(BaseModel):
    enrichment: ParkingEnrichment | None = Field(default=None, exclude_if=lambda value: value is None)
    id: int
    source: str
    provider_id: str | None
    name: str
    category: str | None
    parking_type: str | None
    road_address: str | None
    land_address: str | None
    longitude: float | None
    latitude: float | None
    capacity: int | None
    fee_info: str | None
    basic_minutes: float | None
    basic_fee: int | None
    additional_minutes: float | None
    additional_fee: int | None
    daily_minutes: float | None
    daily_fee: int | None
    monthly_fee: int | None
    operating_days: str | None
    opening_hours: PublicParkingHours
    hours_summary: ParkingHoursSummary | None = Field(
        default=None, exclude_if=lambda value: value is None,
        description="주차장 상세의 한국 시각 기준 운영 안내. 실시간 잔여면이나 현장 관측이 아님",
    )
    payment_methods: str | None
    notes: str | None
    phone: str | None
    institution_name: str | None
    institution_code: str | None
    disabled_parking: str | None
    reference_date: date | None
    collected_at: datetime
    is_current: bool


class PublicParkingExportItem(PublicParkingItem):
    source_key: str
    raw: dict[str, Any]


class ParkingLotSummary(BaseModel):
    id: int
    source_lot_id: str
    legacy_source_lot_id: str | None = None
    name: str
    terminal: str | None = None
    category: str | None = None
    is_active: bool


class AirportSummary(BaseModel):
    code: str
    name_ko: str
    name_en: str | None = None
    source: str
    parking_lots: list[ParkingLotSummary]


class ParkingStatus(BaseModel):
    airport_code: str
    airport_name: str
    parking_lot_id: int
    parking_lot_name: str
    terminal: str | None = None
    category: str | None = None
    observed_at: datetime
    collected_at: datetime
    occupied_spaces: int
    total_spaces: int
    available_spaces: int
    congestion_label: str | None = None
    congestion_ratio: float | None = None
    status_level: str


class ParkingCurrentResponse(BaseModel):
    generated_at: datetime
    items: list[ParkingStatus]


class HistoryPoint(BaseModel):
    airport_code: str
    parking_lot_id: int
    observed_at: datetime
    occupied_spaces: int
    total_spaces: int
    available_spaces: int


class ParkingHistoryResponse(BaseModel):
    items: list[HistoryPoint]
    next_cursor: str | None = None


class HighwayTrafficItem(BaseModel):
    source: str
    identity_key: str
    observed_at: datetime
    collected_at: datetime = Field(
        description="이 관측을 처음 저장했거나 값을 정정한 시각 — 마지막 확인 시각이 아니다(원천이 같은 관측을 되풀이해도 바뀌지 않는다).",
    )
    route_no: str | None = None
    route_name: str | None = None
    conzone_id: str | None = None
    conzone_name: str | None = None
    direction: str | None = None
    speed: float | None = None
    free_flow_speed: float | None = None
    congestion_level: str | None = None


class HighwayTrafficResponse(BaseModel):
    generated_at: datetime
    days: int
    route_no: str | None = None
    items: list[HighwayTrafficItem]


class HighwayIncidentItem(BaseModel):
    source: str
    identity_key: str = Field(description="돌발 사건 식별자. 소비자는 불투명한 문자열로 취급한다.")
    observed_at: datetime
    collected_at: datetime = Field(description="이 상태를 마지막으로 확인한 시각")
    occurred_date: str | None = None
    occurred_time: str | None = None
    incident_type: str | None = None
    incident_type_code: str | None = None
    direction: str | None = None
    message: str | None = None
    point_name: str | None = None
    route_no: str | None = None
    route_name: str | None = None
    process_status: str | None = None
    process_status_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    congestion_length: float | None = None
    series_no: int | None = Field(default=None, description="이 상태를 처음 저장한 KREX 응답 안의 순번")


class HighwayIncidentResponse(BaseModel):
    generated_at: datetime
    days: int
    route_no: str | None = None
    items: list[HighwayIncidentItem]


FuelRefreshProduct = Annotated[str, StringConstraints(pattern=r"^[A-Z0-9]{1,20}$")]
FuelRefreshStationStatus = Literal["updated", "unchanged", "cooldown", "unsupported", "rate_limited", "error"]


class FuelRefreshViewport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_longitude: FiniteFloat = Field(ge=-180, le=180)
    min_latitude: FiniteFloat = Field(ge=-90, le=90)
    max_longitude: FiniteFloat = Field(ge=-180, le=180)
    max_latitude: FiniteFloat = Field(ge=-90, le=90)
    product_codes: list[FuelRefreshProduct] = Field(default_factory=list, max_length=5)

    @model_validator(mode="after")
    def check_bounds(self):
        if self.min_longitude >= self.max_longitude or self.min_latitude >= self.max_latitude:
            raise ValueError("지도 범위의 최소 좌표는 최대 좌표보다 작아야 합니다.")
        return self


class FuelRefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    station_id: int | None = Field(default=None, strict=True, gt=0, le=2_147_483_647)
    viewport: FuelRefreshViewport | None = None

    @model_validator(mode="after")
    def check_target(self):
        if (self.station_id is None) == (self.viewport is None):
            raise ValueError("주유소 ID 또는 화면 범위 중 하나를 지정해야 합니다.")
        return self


class FuelRefreshResult(BaseModel):
    station_id: int
    status: FuelRefreshStationStatus
    checked_at: datetime | None = None
    reason: str | None = None


class FuelRefreshResponse(BaseModel):
    status: Literal["completed", "partial", "failed"]
    results: list[FuelRefreshResult]


class FuelPriceItem(BaseModel):
    product_code: str
    price: float | None = None
    provider_updated_at: datetime | None = None
    observed_at: datetime
    collected_at: datetime


class FuelStationItem(BaseModel):
    """유가 기준정보. 지역 필드는 검색 문맥이며 실제 위치는 주소·좌표를 확인한다."""

    source: str
    identity_key: str
    source_station_id: str | None = None
    name: str
    brand_code: str | None = None
    brand_name: str | None = None
    phone: str | None = None
    address: str | None = None
    business_number: str | None = None
    cb_code: str | None = None
    station_type: str | None = None
    query_level: str
    sido_value: str
    sido_name: str
    sigungu_value: str
    sigungu_name: str
    dong_value: str | None = None
    dong_name: str | None = None
    katec_x: float | None = None
    katec_y: float | None = None
    longitude: float | None = None
    latitude: float | None = None
    source_kinds: list[str]
    is_illegal: bool | None = None
    is_self: bool | None = None
    is_24h: bool | None = None
    is_kpetro: bool | None = None
    is_electronic: bool | None = None
    is_good: bool | None = None
    is_good_strong: bool | None = None
    is_region_franchise: bool | None = None
    has_carwash: bool | None = None
    has_maintenance: bool | None = None
    has_cvs: bool | None = None
    cs_yn: bool | None = None
    discount_info: str | None = None
    save_event_info: str | None = None
    representative_event_info: str | None = None
    on_event_info: str | None = None
    other_business_info: str | None = None
    first_seen_at: datetime
    last_seen_at: datetime
    prices: list[FuelPriceItem]


class FuelStationResponse(BaseModel):
    generated_at: datetime
    days: int
    sido_value: str | None = None
    sigungu_value: str | None = None
    product_code: str | None = None
    fuel_prices_stale: bool = Field(default=False, description="확인된 최신 유가 읽기 모델 지연 여부. false는 직후 발생한 늦은 원본 커밋까지 보증하지 않습니다.")
    fuel_prices_last_refreshed_at: datetime | None = Field(default=None, description="주유소별 가격 읽기 모델의 마지막 성공 갱신 시각(UTC).")
    items: list[FuelStationItem]


class ManualPlaceLocationRequest(BaseModel):
    """관리자만 기존 기준정보 행의 좌표를 보정한다."""

    kind: Literal["ferry_port", "bus_terminal"]
    id: int = Field(gt=0)
    source: str = Field(min_length=1, max_length=40)
    provider_id: str = Field(min_length=1, max_length=120)
    expected_name: str = Field(min_length=1, max_length=200)
    expected_city_name: str | None = Field(max_length=120)
    expected_latitude: float | None = Field(ge=-90, le=90, allow_inf_nan=False)
    expected_longitude: float | None = Field(ge=-180, le=180, allow_inf_nan=False)
    expected_location_source: str | None = Field(max_length=80)
    expected_manual_revision: str | None = Field(max_length=64)
    latitude: float = Field(ge=32, le=39.5, allow_inf_nan=False)
    longitude: float = Field(ge=124, le=132, allow_inf_nan=False)
    note: str = Field(min_length=5, max_length=500)


class ForestPlaceMapItem(BaseModel):
    """kor-travel-map·PinVi가 지도 marker로 바로 소비할 저장 장소 요약."""

    id: int
    kind: Literal["fuel_station", "rail_station", "ferry_port", "bus_terminal", "airport", "rest_area", "highway_incident", "public_parking_lot"]
    source: str
    provider_id: str | None = None
    city_name: str | None = None
    name: str
    longitude: float | None
    latitude: float | None
    subtitle: str | None = None
    brand_name: str | None = None
    brand_code: str | None = None
    latest_price: float | None = None
    price_product_code: str | None = None
    prices: list[FuelPriceItem] = Field(default_factory=list)
    phone: str | None = None
    facilities: list[str] = Field(default_factory=list)
    is_kpetro: bool | None = Field(
        default=None,
        description="주유소 품질인증 표시(오피넷 KPETRO_YN). 주유소가 아니거나 원천에서 확인되지 않으면 null.",
    )
    is_electronic: bool | None = Field(
        default=None,
        description="주유소 거래상황 전산보고 표시(오피넷 KPETRO_DP_YN). 주유소가 아니거나 원천에서 확인되지 않으면 null.",
    )
    station_type: str | None = None
    line_names: list[str] = Field(default_factory=list)
    address: str | None = None
    updated_at: datetime
    location_source: str | None = None
    manual_location_revision: str | None = None
    location_point_count: int | None = None
    parking_capacity: int | None = None
    parking_fee_info: str | None = None
    opening_hours: RestAreaHours | None = Field(
        default=None, exclude_if=lambda value: value is None, description="고속도로 휴게소 기준정보에만 제공",
    )

    @model_validator(mode="after")
    def valid_map_coordinates(self) -> "ForestPlaceMapItem":
        # 기존 DB 원본은 보존하고 모든 지도 소비자에 유효한 좌표 쌍만 제공한다.
        if (self.longitude is None or self.latitude is None
                or not isfinite(self.longitude) or not isfinite(self.latitude)
                or not -180 <= self.longitude <= 180 or not -90 <= self.latitude <= 90):
            self.longitude = self.latitude = None
        return self


class ForestPlaceMapCluster(BaseModel):
    """저배율 지도에서 좌표별 장소 요약으로 쓰는 클러스터."""

    longitude: float = Field(ge=-180, le=180, allow_inf_nan=False)
    latitude: float = Field(ge=-90, le=90, allow_inf_nan=False)
    count: int = Field(ge=1)
    kind_counts: dict[str, int] = Field(default_factory=dict)


class FuelCheapestStation(BaseModel):
    station_key: str
    name: str
    address: str | None = None
    longitude: float | None = None
    latitude: float | None = None


class FuelRankedStation(FuelCheapestStation):
    price: float


class FuelStatisticsMetrics(BaseModel):
    station_count: int
    average_price: float
    minimum_price: float
    maximum_price: float
    price_spread: float
    standard_deviation: float
    saving_50l: float
    cheapest_station: FuelCheapestStation | None = None
    cheapest_station_count: int
    cheapest_stations: list[FuelRankedStation] = Field(default_factory=list)
    ranking_complete: bool = False


class FuelViewportStatistics(FuelStatisticsMetrics):
    update_pending: bool = False
    product_code: str
    generated_at: datetime


class FuelStatisticsGroup(FuelStatisticsMetrics):
    product_code: str = ""
    scope_key: str
    label: str
    generated_at: datetime


class FuelStatisticsHistory(BaseModel):
    product_code: str = ""
    day: date
    generated_at: datetime
    average_price: float
    station_count: int
    minimum_price: float | None = None
    maximum_price: float | None = None
    cheapest_station: FuelCheapestStation | None = None


class FuelStatisticsResponse(BaseModel):
    scope: str
    product_code: str
    history_scope_key: str | None = None
    generated_at: datetime | None = None
    update_pending: bool = False
    items: list[FuelStatisticsGroup]
    history: list[FuelStatisticsHistory]


class FuelStatisticsTrendPoint(BaseModel):
    """장기 추이의 한 점. day 버킷이면 day=first_day=last_day, day_count=1이다."""

    product_code: str
    day: date = Field(description="버킷 시작일(KST). week는 월요일, month는 1일")
    first_day: date = Field(description="버킷 안 첫 기록일")
    last_day: date = Field(description="버킷 안 마지막 기록일")
    day_count: int = Field(description="버킷 안 기록이 있는 날짜 수(빈 날짜는 만들지 않는다)")
    generated_at: datetime = Field(description="last_day의 공개 세대 수집 시각")
    average_price: float = Field(description="일별 평균의 단순 평균(날짜마다 같은 비중, 주유소 수 가중 아님)")
    minimum_price: float | None = Field(default=None, description="일별 최저의 최저. 저장되지 않은 날짜만 있으면 null")
    maximum_price: float | None = Field(default=None, description="일별 최고의 최고. 저장되지 않은 날짜만 있으면 null")
    station_count: int = Field(description="일별 유효 주유소 수의 평균(반올림)")


class FuelStatisticsTrendResponse(BaseModel):
    scope: str
    scope_key: str
    product_code: str
    source: str
    label: str | None = Field(default=None, description="범위 안 마지막 기록일의 범주 이름")
    bucket: str = Field(description="실제 적용한 버킷(day·week·month). auto 요청이면 고른 값")
    average_method: str = Field(description="버킷 평균 정의. mean_of_daily_averages = 일별 평균의 단순 평균")
    max_points: int = Field(description="유종 하나의 최대 점 수")
    from_day: date | None = Field(default=None, description="실제 범위 시작(KST, 기록이 있으면 첫 기록일 이후)")
    to_day: date | None = Field(default=None, description="실제 범위 끝(KST). 공개 세대 날짜보다 늦지 않다")
    generated_at: datetime | None = Field(default=None, description="응답이 기준으로 삼은 공개 통계 세대")
    update_pending: bool = False
    points: list[FuelStatisticsTrendPoint]


class FuelRegionSummary(BaseModel):
    scope: str
    region_key: str
    label: str
    source: str
    product_code: str
    longitude: float
    latitude: float
    average_price: float
    station_count: int


class FuelViewportSigungu(BaseModel):
    sido_value: str
    sido_name: str
    sigungu_value: str
    sigungu_name: str
    station_count: int = Field(description="현재 지도 범위 안 공개 통계 세대 주유소 수(유종 필터 적용)")


class FuelCenterSigungu(BaseModel):
    sido_value: str
    sido_name: str
    sigungu_value: str
    sigungu_name: str
    method: str = Field(description="nearest_station: 중심에서 가장 가까운 오피넷 주유소의 시군구(경계 판정이 아닌 근사)")
    distance_m: int = Field(description="중심과 그 주유소 사이 평면 근사 거리(m)")


class FuelPriceHistogramBin(BaseModel):
    start: float = Field(description="구간 시작가(포함)")
    end: float = Field(description="구간 끝가(미포함, 마지막 구간은 최고가 포함)")
    count: int


class FuelPriceQuantile(BaseModel):
    percent: int = Field(description="0~100. 낮은 가격부터 정렬한 위치")
    price: float


class FuelPriceScopeSummary(BaseModel):
    scope: str = Field(description="sigungu, sido, nationwide")
    label: str
    station_count: int
    minimum_price: float
    average_price: float
    maximum_price: float


class FuelSigunguPriceDistribution(FuelPriceScopeSummary):
    sufficient: bool = Field(description="station_count가 minimum_sample 이상인지. false면 분포 그래프를 그리지 않는다")
    bin_width: float
    histogram: list[FuelPriceHistogramBin]
    quantiles: list[FuelPriceQuantile]


class FuelPriceComparison(FuelPriceScopeSummary):
    price: float
    difference: float = Field(description="주유소 가격 - 범위 평균(원)")
    percentile: float = Field(description="100×(더 싼 곳 + 0.5×같은 가격 곳)/전체. 낮을수록 싸다")
    grade: str | None = None
    grade_label: str | None = None
    sufficient: bool


class FuelProductGrade(FuelPriceComparison):
    product_code: str


class FuelStationPricePosition(BaseModel):
    station_id: int
    name: str
    price: float | None = Field(default=None, description="공개 통계 세대의 이 유종 가격. 팔지 않거나 이번 세대에 없으면 null")
    sells_product: bool
    products: list[str] = Field(default_factory=list, description="공개 통계 세대에 가격이 있는 유종")
    comparisons: list[FuelPriceComparison] = Field(default_factory=list)
    product_grades: list[FuelProductGrade] = Field(
        default_factory=list,
        description="이 주유소가 파는 유종마다 같은 시군구(같은 필터) 안의 위치와 등급. 요청 유종도 포함. 한 SQL로 계산(추가 필드)")


class FuelGradeRule(BaseModel):
    grade: str
    label: str
    percentile_below: float | None = Field(default=None, description="이 백분위 미만이면 해당 등급. null은 나머지 전부")


class FuelPriceDistributionResponse(BaseModel):
    product_code: str
    generated_at: datetime | None = None
    update_pending: bool = False
    minimum_sample: int
    sido_value: str
    sigungu_value: str
    sido_name: str | None = None
    sigungu_name: str | None = None
    grade_rule: list[FuelGradeRule]
    filters_applied: list[str] = Field(default_factory=list, description="적용한 공개 화면 필터(셀프·상표 등). 시군구·시도·전국 모두 같은 조건")
    sigungu: FuelSigunguPriceDistribution | None = None
    sido: FuelPriceScopeSummary | None = None
    nationwide: FuelPriceScopeSummary | None = None
    station: FuelStationPricePosition | None = None


class FuelAreaSigungu(BaseModel):
    sigungu_value: str
    sigungu_name: str
    station_count: int
    bounds: list[float] = Field(description="[서, 남, 동, 북] 주유소 좌표 범위(20곳 이상은 2~98% 분위)")


class FuelAreaSido(BaseModel):
    sido_value: str
    sido_name: str
    sigungu: list[FuelAreaSigungu]


class FuelAreaCatalogResponse(BaseModel):
    items: list[FuelAreaSido]


class ForestPlaceMapResponse(BaseModel):
    fuel_regions: list[FuelRegionSummary] = Field(default_factory=list)
    generated_at: datetime
    kind: str | None = None
    total: int = 0
    truncated: bool = False
    clustered: bool = False
    fuel_statistics: list[FuelViewportStatistics] = Field(default_factory=list)
    fuel_viewport_sigungu: list[FuelViewportSigungu] = Field(default_factory=list, description="include_viewport_sigungu=true일 때만 포함. 주유소 수 내림차순 최대 40곳")
    fuel_viewport_sigungu_total: int = Field(default=0, description="include_viewport_sigungu=true일 때만 포함. 화면 안 전체 시군구 수")
    fuel_center_sigungu: FuelCenterSigungu | None = Field(default=None, description="center_longitude·center_latitude를 줄 때만 포함. 지도 중심에서 가장 가까운 오피넷 주유소의 시군구(근사). 반경 약 33 km 안에 주유소가 없으면 null")
    kind_totals: dict[str, int] = Field(default_factory=dict)
    clusters: list[ForestPlaceMapCluster] = Field(default_factory=list)
    fuel_prices_stale: bool = Field(default=False, description="확인된 최신 유가 읽기 모델 지연 여부. false는 직후 발생한 늦은 원본 커밋까지 보증하지 않습니다.")
    fuel_prices_last_refreshed_at: datetime | None = Field(default=None, description="주유소별 가격 읽기 모델의 마지막 성공 갱신 시각(UTC).")
    available_sources: list[str] = Field(default_factory=list)
    items: list[ForestPlaceMapItem]


class KricStationMappingCode(BaseModel):
    operator_code: str = Field(min_length=1, max_length=80)
    operator_name: str = Field(min_length=1, max_length=160)
    line_code: str = Field(min_length=1, max_length=80)
    line_name: str = Field(min_length=1, max_length=160)
    station_code: str = Field(min_length=1, max_length=80)
    station_name: str = Field(min_length=1, max_length=160)
    rail_station_id: int | None = None
    rail_station_identity_key: str | None = None
    match_method: Literal["manual", "exact_identity", "station_number_and_name", "unmatched"]


class KricStationPlaceOption(BaseModel):
    id: int
    identity_key: str
    operator_name: str | None = None
    line_name: str | None = None
    station_number: str | None = None
    station_name: str | None = None


class KricStationManualMapping(BaseModel):
    operator_code: str = Field(min_length=1, max_length=80)
    line_code: str = Field(min_length=1, max_length=80)
    station_code: str = Field(min_length=1, max_length=80)
    rail_station_identity_key: str = Field(min_length=1, max_length=400)
    note: str = Field(default="", max_length=500)


class KricStationMappingResponse(BaseModel):
    schema_version: Literal[1] = 1
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    catalog_sha256: str | None = None
    catalog_updated_at: datetime | None = None
    mappings_updated_at: datetime | None = None
    station_count: int
    mapped_count: int
    automatic_mapped_count: int
    manual_mapped_count: int
    unmatched_count: int
    stations: list[KricStationMappingCode]
    places: list[KricStationPlaceOption]
    mappings: list[KricStationManualMapping]


class KricStationMappingSaveRequest(BaseModel):
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    mappings: list[KricStationManualMapping] = Field(max_length=1108)


class KricAutomaticMappingCounts(BaseModel):
    """장소 개수가 아닌 active 공식 catalog 코드 기준의 연결 현황."""

    station_count: int = Field(ge=0, description="active 공식 catalog 코드 수")
    mapped_count: int = Field(ge=0)
    automatic_mapped_count: int = Field(ge=0)
    manual_mapped_count: int = Field(ge=0, description="실제 유효한 수동 연결 수")
    unmatched_count: int = Field(ge=0)


class KricAutomaticMappingCodeKey(BaseModel):
    operator_code: str
    line_code: str
    station_code: str


class KricAutomaticMappingTarget(BaseModel):
    rail_station_id: int | None = None
    rail_station_identity_key: str | None = None
    match_method: Literal["manual", "exact_identity", "station_number_and_name", "unmatched"]


class KricAutomaticMappingChange(KricAutomaticMappingCodeKey):
    operator_name: str
    line_name: str
    station_name: str
    change_type: Literal["added", "removed", "retargeted", "method_changed"]
    before: KricAutomaticMappingTarget
    after: KricAutomaticMappingTarget


class KricAutomaticMappingConflict(KricAutomaticMappingCodeKey):
    rail_station_identity_key: str
    reason: Literal["manual_code_override", "manual_target_reserved"]
    reserved_by: KricAutomaticMappingCodeKey


class KricAutomaticMappingBlocker(BaseModel):
    code: str
    message: str
    operator_code: str | None = None
    line_code: str | None = None
    station_code: str | None = None


class KricAutomaticMappingPreview(BaseModel):
    schema_version: Literal[1] = 1
    generated_at: datetime
    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    catalog_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    before: KricAutomaticMappingCounts
    after: KricAutomaticMappingCounts
    has_changes: bool
    can_apply: bool
    changes: list[KricAutomaticMappingChange] = Field(default_factory=list)
    manual_conflicts: list[KricAutomaticMappingConflict] = Field(default_factory=list)
    blockers: list[KricAutomaticMappingBlocker] = Field(default_factory=list)


class KricAutomaticMappingApplyRequest(BaseModel):
    model_config = {"extra": "forbid"}

    expected_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    candidate_revision: str = Field(pattern=r"^[0-9a-f]{64}$")


class KricAutomaticMappingApplyResponse(BaseModel):
    schema_version: Literal[1] = 1
    status: Literal["applied", "unchanged"]
    previous_revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")
    changed_link_count: int = Field(ge=0)
    summary: KricAutomaticMappingCounts


class MetroStationCatalog(BaseModel):
    generated_at: datetime
    items: list["ForestPlaceMapItem"]


class RailDepartureItem(BaseModel):
    train_number: str | None = None
    departure_time: str | None = None
    arrival_time: str | None = None
    origin_name: str | None = None
    destination_name: str | None = None


class RailDepartureSummary(BaseModel):
    place_id: int | None
    code_id: int | None = None
    station_name: str
    line_name: str | None = None
    status: Literal["unlinked", "day_unresolved", "not_collected", "stored"]
    collected_at: datetime | None = None
    stale: bool = False
    next_departure: RailDepartureItem | None = None
    departure_count: int = 0
    collection_status: Literal["pending", "stored", "no_data", "error"] | None = None
    last_attempt_at: datetime | None = None
    source_name: str | None = None
    time_precision: Literal["minute"] | None = None
    served_day_code: Literal["7", "8", "9"] | None = Field(default=None, description=(
        "실제 저장 시간표의 요일 코드. 저장본을 제공하지 않으면 null"))
    day_fallback: Literal["saturday_uses_holiday"] | None = Field(default=None, description=(
        "saturday_uses_holiday = 달력상 토요일에 KRIC 토요일 자료가 없어 휴일표를 참고용으로 표시한다. 다음 열차는 계산하지 않는다"))


class RailTimetableItem(RailDepartureSummary):
    upcoming_departures: list[RailDepartureItem] = Field(default_factory=list)
    items: list[RailDepartureItem] = Field(default_factory=list)


class RailTimetableResponse(BaseModel):
    generated_at: datetime
    day_code: Literal["7", "8", "9"] | None = None
    basis: Literal["calendar", "selected_period", "calendar_unavailable", "overnight_unresolved"]
    items: list[RailTimetableItem]


class RailDepartureSummaryResponse(BaseModel):
    generated_at: datetime
    day_code: Literal["7", "8", "9"] | None = None
    basis: Literal["calendar", "selected_period", "calendar_unavailable", "overnight_unresolved"]
    items: list[RailDepartureSummary]


class FerryReferenceRow(BaseModel):
    record_id: str
    kind: Literal["route", "facility", "terminal"]
    name: str | None = None
    departure: str | None = None
    arrival: str | None = None
    calls: str | None = None
    segment: str | None = None
    address: str | None = None
    telephone: str | None = None
    source_year: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class FerryReferenceData(BaseModel):
    dataset: Literal["passenger_routes", "ferry_routes", "ferry_facilities", "official_terminals"]
    title: str
    source: str
    source_url: str
    source_version: str
    source_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    collected_at: datetime
    items: list[FerryReferenceRow]


class FerryReferenceState(BaseModel):
    dataset: str
    title: str
    last_attempt_at: datetime | None = None
    last_error: str | None = None
    data: FerryReferenceData | None = None


class FerryReferenceResponse(BaseModel):
    items: list[FerryReferenceState]


class FerryOperationItem(BaseModel):
    vessel_name: str | None = None
    departure_port_name: str | None = None
    arrival_port_name: str | None = None
    departure_planned_time: str | None = None
    arrival_planned_time: str | None = None
    fare: str | None = None


class FerryOperationResponse(BaseModel):
    port_id: str
    port_name: str | None = None
    service_date: date
    fetched_at: datetime
    items: list[FerryOperationItem]


class FerryStoredTimetableResponse(BaseModel):
    service_date: date
    items: list[FerryOperationResponse]
    missing_port_ids: list[str]


class BusTerminalItem(BaseModel):
    id: int
    service_type: Literal["express", "intercity"]
    terminal_id: str
    terminal_name: str | None = None
    city_name: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    location_source: str | None = None
    updated_at: datetime


class BusTerminalResponse(BaseModel):
    generated_at: datetime
    service_type: Literal["express", "intercity"]
    query: str | None = None
    offset: int
    limit: int
    total: int
    next_offset: int | None = None
    items: list[BusTerminalItem]


class BusTimetableItem(BaseModel):
    route_id: str | None = None
    departure_terminal_name: str | None = None
    arrival_terminal_name: str | None = None
    departure_planned_time: str | None = None
    arrival_planned_time: str | None = None
    grade_name: str | None = None
    adult_fare: int | None = None


class BusConnectionsResponse(BaseModel):
    service_type: Literal["express", "intercity"]
    terminal_id: str
    direction: Literal["departure", "arrival"]
    service_date: date
    coverage: Literal["stored_routes"] = "stored_routes"
    truncated: bool = False
    items: list[BusTerminalItem]


class BusTimetableResponse(BaseModel):
    service_type: Literal["express", "intercity"]
    departure_terminal_id: str
    arrival_terminal_id: str
    service_date: date
    fetched_at: datetime
    total: int | None = None
    truncated: bool = False
    stored: bool = False
    stale: bool = False
    refresh_status: Literal["stored_only", "rate_limited", "not_configured", "upstream_error"] | None = None
    items: list[BusTimetableItem]


class HighwayRoad(BaseModel):
    road_id: str
    road_number: str
    name: str


class HighwayRoadCatalog(BaseModel):
    fetched_at: datetime
    source_url: str
    stale: bool = False
    items: list[HighwayRoad]


class HighwayTrafficLink(BaseModel):
    link_id: str
    section_id: str
    section_name: str
    direction: str
    speed_kmh: float | None
    length_m: float
    path: list[tuple[float, float]] = Field(default_factory=list, max_length=20_000)


class HighwayRoadTraffic(BaseModel):
    fetched_at: datetime
    source_url: str
    stale: bool = False
    road_id: str
    road_number: str
    road_name: str
    direction: str
    complete: Literal[False] = False
    items: list[HighwayTrafficLink]


class GeneralRailCode(BaseModel):
    code: str
    name: str


class GeneralRailStation(BaseModel):
    station_id: str
    station_name: str


class GeneralRailCatalogResponse(BaseModel):
    fetched_at: datetime
    stale: bool = False
    cities: list[GeneralRailCode]
    train_classes: list[GeneralRailCode]


class GeneralRailStationsResponse(BaseModel):
    fetched_at: datetime
    stale: bool = False
    city_code: str
    items: list[GeneralRailStation]


class GeneralRailGuideStation(BaseModel):
    provider_id: str
    station_code: str | None = None
    station_name: str
    address: str | None = None
    phone: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    line_names: list[str] = Field(default_factory=list)


class GeneralRailGuideResponse(BaseModel):
    fetched_at: datetime
    stale: bool = False
    kind: Literal["ktx", "main"]
    category_code: str
    categories: list[GeneralRailCode]
    total: int
    items: list[GeneralRailGuideStation]


class GeneralRailTrip(BaseModel):
    train_number: str | None = None
    departure_station_name: str | None = None
    arrival_station_name: str | None = None
    departure_planned_time: str | None = None
    arrival_planned_time: str | None = None
    grade_name: str | None = None
    adult_fare: int | None = None


class GeneralRailTimetableResponse(BaseModel):
    fetched_at: datetime
    stale: bool = False
    service_date: date
    departure_station_id: str
    arrival_station_id: str
    total: int | None = None
    truncated: bool = False
    items: list[GeneralRailTrip]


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
    next_due_at: datetime | None = None
    #: `collection_failed`·`collection_lost`·`field_completeness_degraded`, 휴게소 가드 실패는 `rest_area_shrink_refused`
    #: (첫 거부 36시간 뒤 자동 해제)·`rest_area_identity_collapsed`(원천 수정 또는 `krex_rest_area:<필드>` 1회 확인).
    error_code: str | None = None
    #: 최근 실행이 무효 원천 행을 격리하고 나머지를 저장했을 때 그 원천의 격리 행 수(`status`는 부분 성공).
    isolated_rows: int | None = None
    #: 최근 job 실행이 무효 원천 행 격리 말고는 오류가 없는 부분 성공이면 그 실행 전체의 격리 행 수(`job_status` 해석용).
    job_isolated_rows: int | None = None
    #: 최근 실행이 저장한 배치의 필드 채움률 판정. 게이트를 쓰지 않는 원천이나 보고서 없는 실행(실패 등)은 null.
    #: `degraded`면(실패가 아닐 때) `error_code`가 `field_completeness_degraded`다. 수집·export는 막지 않는다.
    field_completeness_status: Literal["ok", "degraded"] | None = None
    #: degraded 필드와 규칙(`필드:규칙`, 규칙은 `all_null`·`collapsed`·`dropped`).
    degraded_fields: list[str] | None = None


class KricCoverage(BaseModel):
    station_count: int
    linked_station_count: int
    expected_snapshots: int
    stored_snapshots: int
    fresh_snapshots: int
    oldest_collected_at: datetime | None = None


class AnalyticsRefreshStatus(BaseModel):
    """공항 기본 통계 사전집계(대시보드 묶음)의 갱신 상태. `app.services.analytics_cache.AnalyticsRefreshHealth`."""

    status: Literal["ok", "empty", "delayed", "stale", "missing"] = Field(
        description=(
            "ok 정상 · delayed 갱신 지연(미반영 적재 15분 이상, 경보) · stale 대시보드가 원본 계산으로 떨어짐(미반영 적재 40분 이상 또는 "
            "사전집계 2시간 초과, 경보) · missing 사전집계 없음(경보) · empty 관측 없음"
        ),
    )
    alerting: bool
    generated_at: datetime | None = Field(default=None, description="공항 기본 시계열 사전집계 중 가장 오래된 생성 시각")
    pending_since: datetime | None = Field(default=None, description="사전집계에 아직 반영되지 않은 가장 오래된 적재의 수집 시각")
    pending_seconds: int | None = None
    generated_age_seconds: int | None = Field(default=None, description="가장 오래된 기본 사전집계의 나이(초)")
    warn_after_seconds: int
    fallback_after_seconds: int


class ProviderStatusResponse(BaseModel):
    generated_at: datetime
    items: list[ProviderCollectionStatus]
    ferry_window_start: date
    ferry_window_end: date
    ferry_expected_snapshots: int
    ferry_stored_snapshots: int
    kric_coverage: KricCoverage | None = None
    airport_analytics_cache: AnalyticsRefreshStatus | None = None


class ForestCollectionRunStatus(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    trigger: str
    error: str | None = None


class ForestCollectorStatus(BaseModel):
    scheduler_enabled: bool
    collection_enabled: bool
    collect_interval_seconds: int
    client_mode: str
    enabled_sources: list[str]
    fuel_prices_stale: bool = Field(default=False, description="확인된 최신 유가 읽기 모델 지연 여부. 상태 행이 없어도 원본이 있으면 참입니다.")
    last_fuel_success_at: datetime | None = None
    next_fuel_due_at: datetime | None = None
    last_fuel_error: str | None = None
    last_run: ForestCollectionRunStatus | None = None
    recent_runs: list[ForestCollectionRunStatus] = Field(default_factory=list)
    running_run_count: int = 0
    running_runs: list[ForestCollectionRunStatus] = Field(default_factory=list)
    sources: list["ForestSourceStatus"] = Field(default_factory=list)


class ForestSourceStatus(BaseModel):
    source: str
    last_started_at: datetime | None = None
    last_success_at: datetime | None = None
    next_due_at: datetime | None = None
    last_error: str | None = None


class HighwayTrafficStatistics(BaseModel):
    route_no: str | None = None
    direction: str | None = None
    observations: int
    average_speed: float | None = None
    minimum_speed: float | None = None
    maximum_speed: float | None = None
    average_free_flow_speed: float | None = None
    latest_observed_at: datetime | None = None


class HighwayIncidentStatistics(BaseModel):
    route_no: str | None = None
    incidents: int = Field(description="조회 기간 안에 확인한 서로 다른 돌발 사건 수")
    latest_observed_at: datetime | None = Field(default=None, description="해당 노선 돌발 사건의 마지막 확인 시각 중 최댓값")


class FuelPriceStatistics(BaseModel):
    product_code: str
    stations: int
    observations: int
    average_price: float | None = None
    minimum_price: float | None = None
    maximum_price: float | None = None
    latest_observed_at: datetime | None = None
    latest_collected_at: datetime | None = None


class ForestStatisticsResponse(BaseModel):
    generated_at: datetime
    days: int
    route_no: str | None = None
    traffic: list[HighwayTrafficStatistics]
    incidents: list[HighwayIncidentStatistics]
    fuel_prices: list[FuelPriceStatistics]


class ForestCollectionSummary(BaseModel):
    collection_run_id: int
    status: str
    client_mode: str
    raw_response_count: int
    traffic_snapshot_count: int
    incident_snapshot_count: int
    fuel_station_count: int
    fuel_price_count: int
    errors: list[str]


class TimeSeriesPoint(BaseModel):
    bucket_at: datetime
    available_spaces: int
    occupied_spaces: int
    total_spaces: int
    lot_observations: int


class ParkingTimeSeriesResponse(BaseModel):
    generated_at: datetime
    airport_code: str | None = None
    parking_lot_id: int | None = None
    days: int
    interval_minutes: int
    future_hours: int = 0
    start_date: str | None = None
    end_date: str | None = None
    items: list[TimeSeriesPoint]


class FlightStatusItem(BaseModel):
    airport_code: str
    direction: str
    flight_number: str
    codeshare_flight_numbers: list[str] = Field(default_factory=list)
    airline: str | None = None
    scheduled_at: datetime
    estimated_at: datetime | None = None
    marker_at: datetime
    origin_airport: str
    destination_airport: str
    status: str | None = None
    line_type: str | None = None


class FlightStatusResponse(BaseModel):
    generated_at: datetime
    airport_code: str
    local_date: str
    source: str
    status: str
    error_message: str | None = None
    items: list[FlightStatusItem]


class ParkingOutlookLot(BaseModel):
    parking_lot_id: int
    parking_lot_name: str
    sample_days: int
    observations: int
    average_available_spaces: float
    minimum_available_spaces: int
    maximum_available_spaces: int
    full_days: int
    full_day_ratio: float
    minimum_capacity: int
    maximum_capacity: int
    latest_observed_at: datetime


class ParkingOutlookResponse(BaseModel):
    generated_at: datetime
    airport_code: str
    arrival_at: datetime
    history_days: int
    weekday: int
    hour: int
    items: list[ParkingOutlookLot]


class HourlyBucket(BaseModel):
    hour: int
    average_available_spaces: float
    min_available_spaces: int
    max_available_spaces: int
    observations: int


class WeekdayBucket(BaseModel):
    weekday: int
    weekday_name: str
    average_available_spaces: float
    min_available_spaces: int
    max_available_spaces: int
    observations: int


class WeekdayHourBucket(BaseModel):
    hour: int
    average_available_spaces: float | None = None
    min_available_spaces: int | None = None
    max_available_spaces: int | None = None
    observations: int


class WeekdayHourlyPattern(BaseModel):
    weekday: int
    weekday_name: str
    average_available_spaces: float | None = None
    min_available_spaces: int | None = None
    max_available_spaces: int | None = None
    observations: int
    hourly_buckets: list[WeekdayHourBucket]


class HolidayItemSummary(BaseModel):
    local_date: str
    name: str
    weekday: int
    weekday_name: str


class HolidaySummaryResponse(BaseModel):
    generated_at: datetime
    start_date: str
    end_date: str
    source: str
    status: str
    error_message: str | None = None
    sentence: str
    items: list[HolidayItemSummary]


class HolidayPatternItem(BaseModel):
    local_date: str
    name: str
    day_type: Literal["holiday", "saturday", "sunday"] = "holiday"
    weekday: int
    weekday_name: str
    average_available_spaces: float | None = None
    min_available_spaces: int | None = None
    max_available_spaces: int | None = None
    observations: int
    hourly_buckets: list[WeekdayHourBucket]


class HolidayPatternResponse(BaseModel):
    generated_at: datetime
    airport_code: str | None = None
    parking_lot_id: int | None = None
    source: str
    status: str
    error_message: str | None = None
    items: list[HolidayPatternItem]


class ThresholdEvent(BaseModel):
    parking_lot_id: int
    parking_lot_name: str
    airport_code: str
    airport_name: str
    threshold: int
    direction: str
    crossed_at: datetime
    previous_available_spaces: int
    current_available_spaces: int


class ThresholdWeekdayTime(BaseModel):
    threshold: int
    weekday: int
    weekday_name: str
    typical_minutes_of_day: int | None = None
    sample_count: int


class ThresholdDateHistoryItem(BaseModel):
    threshold: int
    local_date: str
    weekday: int
    weekday_name: str
    crossed_at: datetime
    minutes_of_day: int
    available_spaces: int


class ThresholdInsightsResponse(BaseModel):
    generated_at: datetime
    airport_code: str | None = None
    parking_lot_id: int | None = None
    days: int
    interval_minutes: int
    weekday_items: list[ThresholdWeekdayTime]
    history_items: list[ThresholdDateHistoryItem]


class FeeCalculationRequest(BaseModel):
    airport_code: str
    parking_lot_id: int | None = None
    vehicle_size: Literal["small", "large"] = Field(default="small")
    entry_at: datetime
    exit_at: datetime

    @model_validator(mode="after")
    def validate_interval(self) -> "FeeCalculationRequest":
        if self.entry_at.tzinfo is None or self.exit_at.tzinfo is None:
            raise ValueError("입출차 시각에는 시간대가 필요합니다.")
        if self.exit_at <= self.entry_at:
            raise ValueError("출차 시각은 입차 시각보다 늦어야 합니다.")
        if (self.exit_at - self.entry_at).total_seconds() > 366 * 86400:
            raise ValueError("요금 계산 기간은 최대 366일입니다.")
        return self


class FeeBreakdown(BaseModel):
    date: str
    day_type: str
    duration_minutes: int
    applied_fee: int


class FeeCalculationResponse(BaseModel):
    supported: bool
    airport_code: str
    vehicle_size: str
    total_fee: int | None = None
    currency: str = "KRW"
    message: str | None = None
    reason_code: str | None = None
    official_url: str | None = None
    rule_updated_at: datetime | None = None
    parking_lot_id: int | None = None
    breakdown: list[FeeBreakdown] = Field(default_factory=list)


class CollectionSummary(BaseModel):
    collection_run_id: int
    status: str
    client_mode: str
    raw_response_count: int
    snapshot_count: int
    fee_rule_count: int
    errors: list[str]


class CollectionRunStatus(BaseModel):
    id: int
    started_at: datetime
    finished_at: datetime | None = None
    status: str
    trigger: str
    error_message: str | None = None
    raw_response_count: int
    snapshot_count: int


class CollectorStatusResponse(BaseModel):
    scheduler_enabled: bool
    collect_interval_seconds: int
    effective_collect_interval_seconds: int
    scheduler_safety_buffer_seconds: int
    manual_collect_enabled: bool
    manual_collect_min_interval_seconds: int
    client_mode: str
    enabled_sources: list[str]
    data_go_kr_service_key_configured: bool
    supported_airport_codes: list[str]
    latest_snapshot_observed_at: datetime | None = None
    latest_snapshot_collected_at: datetime | None = None
    earliest_snapshot_observed_at: datetime | None = None
    manual_collect_available_at: datetime | None = None
    manual_collect_blocked: bool = False
    upstream_rate_limited: bool = False
    upstream_rate_limited_until: datetime | None = None
    last_run: CollectionRunStatus | None = None
    recent_runs: list[CollectionRunStatus]


class HealthResponse(BaseModel):
    status: str
    database: str
    seeded: bool
    release_sha: str
    #: T3 기준정보 본문 코드 지문(ADR-016). 배포 직후 준비가 code-server와 API의 본문 namespace를 대조한다.
    reference_payload_fingerprint: str | None = None
    #: "enabled" = 기준정보 본문 artifact 재사용 경로가 켜져 있다. "disabled" = 지문을 만들 수 없어(소스 없는 이미지 등)
    #: 매 첫 페이지가 본문을 요청 안에서 완전 구성한다(정확하지만 느린 성능 저하 상태).
    reference_artifacts: Literal["enabled", "disabled"] = "disabled"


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


class DashboardBootstrapResponse(BaseModel):
    """The minimum payload required to paint the first dashboard view."""

    airports: list[AirportSummary]
    current: ParkingCurrentResponse
    collector: CollectorStatusResponse
    holidays: HolidaySummaryResponse


class DashboardAnalyticsResponse(BaseModel):
    """Cached, lazy-loaded analytics returned in one network round trip."""

    threshold_events: list[ThresholdEvent]
    threshold_insights: ThresholdInsightsResponse
    weekday_hour_patterns: list[WeekdayHourlyPattern]
    holiday_patterns: HolidayPatternResponse
    time_series: ParkingTimeSeriesResponse
    analytics_generated_at: datetime | None = Field(
        default=None,
        description=(
            "기간 분석(임계 이벤트·임계 요약·요일 시간대·시계열)의 기준 시각(UTC). 낸 값 중 가장 오래된 생성 시각이다. "
            "공항 수집 직후 사전집계 갱신을 기다리는 동안이나 갱신이 실패하면 현재값보다 늦을 수 있다."
        ),
    )
    analytics_age_seconds: int | None = Field(
        default=None, ge=0,
        description="응답 시각 기준 `analytics_generated_at`의 나이(초, 서버 시계). 화면의 늦음 판정에 쓴다.",
    )


# --- 내부 서비스 export (ADR-013) -------------------------------------------------
# `/v1/service/exports/*`는 kor-travel-map 같은 내부 소비자가 저장 데이터를 일괄로 읽는 경로다.
# 응답은 concierge export와 같은 무-envelope 모양 `{items, next_cursor, has_more}`이고
# cursor는 불투명 문자열이다. 원본 provider 행은 `raw`로 그대로 넘긴다(소비자의 lineage 증거).


class ExportCollectionState(BaseModel):
    """이 export가 근거로 삼는 forest 수집의 상태. 오류 문구는 노출하지 않는다.

    `failed`·`stale`은 "이 집합을 낼 수 없다"는 503 사유라 200 본문에서는 언제나 false다.
    `last_attempt_failed`는 마지막 수집 시도가 실패했는지의 사실이다 — 참조 데이터는 마지막 성공이 stale
    기준 안이면 그 뒤 시도가 실패해도 마지막 성공 수집의 집합을 200으로 내고 이 값을 true로 둔다(ADR-013).
    """

    source: str
    last_success_at: datetime | None = None
    failed: bool
    stale: bool
    last_attempt_failed: bool


class PublicParkingPage(BaseModel):
    generated_at: datetime
    collection: ExportCollectionState
    items: list[PublicParkingItem]
    next_cursor: str | None = None
    has_more: bool = False


class PublicParkingExportPage(BaseModel):
    generated_at: datetime
    collection: ExportCollectionState
    items: list[PublicParkingExportItem]
    next_cursor: str | None = None
    has_more: bool = False


class ExportFuelPrice(BaseModel):
    product_code: str
    price: float | None = None
    provider_updated_at: datetime | None = None
    observed_at: datetime
    collected_at: datetime


class ExportAdminAddress(BaseModel):
    """현재 좌표와 일치하는 마지막 reverse 주소. resolved_at은 실제 확인 시각이다."""

    legal_dong_code: str | None = Field(default=None, pattern=r"^[0-9]{10}$")
    admin_dong_code: str | None = None
    sido_name: str | None = None
    sigungu_name: str | None = None
    legal_dong_name: str | None = None
    road_address: str | None = None
    parcel_address: str | None = None
    postal_code: str | None = None
    provider: Literal["vworld", "kakao"]
    resolved_at: datetime


class ExportFuelStation(BaseModel):
    natural_key: str = Field(description="오피넷 주유소 ID(uni_id). 안정 자연키")
    source: str
    name: str
    brand_code: str | None = None
    brand_name: str | None = None
    phone: str | None = None
    address: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    is_self: bool | None = None
    is_24h: bool | None = None
    has_carwash: bool | None = None
    has_maintenance: bool | None = None
    has_cvs: bool | None = None
    first_seen_at: datetime
    last_seen_at: datetime
    prices: list[ExportFuelPrice]
    admin: ExportAdminAddress | None = None
    raw: dict | None = None


class FuelStationExportPage(BaseModel):
    generated_at: datetime
    collection: ExportCollectionState
    items: list[ExportFuelStation]
    next_cursor: str | None = None
    has_more: bool


class ExportRestArea(BaseModel):
    facility_type: Literal["service_area"] = "service_area"
    natural_key: str = Field(description="`name::route_name::direction`(strip→lower). 원천에 안정 ID가 없다")
    source: str
    name: str
    route_name: str | None = None
    direction: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    has_gas_station: bool | None = None
    has_lpg_station: bool | None = None
    has_ev_charger: bool | None = None
    phone_number: str | None = None
    data_reference_date: str | None = None
    first_seen_at: datetime
    last_seen_at: datetime
    admin: ExportAdminAddress | None = None
    raw: dict | None = None
    opening_hours: RestAreaHours | None = None


class RestAreaExportPage(BaseModel):
    generated_at: datetime
    collection: ExportCollectionState
    items: list[ExportRestArea]
    next_cursor: str | None = None
    has_more: bool


class ExportRestAreaFuelPrice(BaseModel):
    service_area_code: str = Field(description="한국도로공사 휴게소 코드. 안정 자연키")
    source: str
    service_area_code2: str | None = None
    service_area_name: str | None = None
    route_code: str | None = None
    route_name: str | None = None
    direction: str | None = None
    oil_company: str | None = None
    has_lpg: bool | None = None
    phone_number: str | None = None
    address: str | None = None
    gasoline_price: int | None = None
    diesel_price: int | None = None
    lpg_price: int | None = None
    observed_at: datetime = Field(description="원천에 관측 시각이 없어 forest 수집 시각")
    raw: dict | None = None


class RestAreaFuelPriceExportPage(BaseModel):
    generated_at: datetime
    collection: ExportCollectionState
    items: list[ExportRestAreaFuelPrice]
    next_cursor: str | None = None
    has_more: bool


class ExportRestAreaFoodMenu(BaseModel):
    seq: str = Field(description="휴게소 안에서 고유한 메뉴 순번(KREX 0502 `seq`)")
    name: str
    price: int | None = Field(default=None, description="원. 원천 값을 읽을 수 없으면 null")
    is_best: bool | None = Field(default=None, description="대표(베스트푸드) `bestfoodyn`")
    is_premium: bool | None = Field(default=None, description="프리미엄 `premiumyn`")
    is_recommended: bool | None = Field(default=None, description="추천 `recommendyn`")
    season: Literal["all_year", "summer", "winter"] | None = Field(
        default=None, description="`seasonMenu` 4/S/W(원천 소문자 포함). 값이 없으면 null. 모르는 값이 든 행은 수집에서 빠진다")
    app_listed: bool | None = Field(default=None, description="원천 `app`(의미 미확인 — 걸러 쓰지 않는다)")
    menu_updated_on: date | None = Field(default=None, description="원천 메뉴 수정일 `lastDtime`")


class ExportMenuRecommendation(BaseModel):
    name: str = Field(description="일치하면 도로공사 공식 메뉴명, 미일치하면 웹에서 확인한 음식명")
    matched: bool = Field(description="이 방향의 현행 도로공사 메뉴와 일치하는지 여부")


class ExportRestAreaFood(BaseModel):
    std_rest_code: str = Field(description="한국도로공사 휴게소 표준 코드(6자리, 0615 `svarCd` = 0502 `stdRestCd`). 안정 자연키")
    source: str
    name: str = Field(description="원천 이름. 예: `서울만남(부산)휴게소`, `김제(새만금)주유소`")
    facility_class: Literal["rest_area", "gas_station"] | None = Field(
        default=None, description="0615 `svarGsstClssCd`. 0502에만 있는 코드는 null")
    direction: Literal["up", "down"] | None = Field(default=None, description="0615 `gudClssCd` 상행/하행")
    route_code: str | None = None
    route_name: str | None = Field(default=None, description="0615에 없으면 같은 휴게소 메뉴 행의 노선명")
    service_area_code: str | None = Field(
        default=None, description="다른 KREX 원천의 `serviceAreaCode`와 같은 휴게소 `A…`·주유소 `B…` 코드(일부 쉼터는 표준 코드 반복)")
    address: str | None = None
    phone_number: str | None = None
    first_seen_at: datetime
    last_seen_at: datetime
    menus: list[ExportRestAreaFoodMenu] = Field(description="현재 집합의 메뉴(`seq` 순). 주유소·메뉴 없는 휴게소는 빈 목록")
    menu_recommendations: list[ExportMenuRecommendation] = Field(
        default_factory=list, max_length=3,
        description="월간 웹 검색 추천 순서. 미일치 음식은 현재 판매 여부를 확인할 수 없다.",
    )
    recommended_menus: list[str] = Field(
        default_factory=list, max_length=3,
        description="국내 웹 검색 기반 월간 추천 메뉴명. 이 방향의 현행 판매 메뉴 중 우선순위 순이다. 도로공사 추천 표시와 독립적이다.",
    )


class RestAreaFoodExportPage(BaseModel):
    generated_at: datetime
    collection: ExportCollectionState
    items: list[ExportRestAreaFood]
    next_cursor: str | None = None
    has_more: bool


class ExportHighwayIncident(BaseModel):
    identity_key: str = Field(description="돌발 사건 식별자. 소비자는 불투명한 문자열로 취급한다.")
    source: str
    occurred_date: str | None = None
    occurred_time: str | None = None
    incident_type: str | None = None
    incident_type_code: str | None = None
    direction: str | None = None
    message: str | None = None
    point_name: str | None = None
    route_no: str | None = None
    route_name: str | None = None
    process_status: str | None = None
    process_status_code: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    congestion_length: float | None = None
    series_no: int | None = Field(default=None, description="이 상태를 처음 저장한 KREX 응답 안의 순번")
    observed_at: datetime = Field(description="이 상태를 처음 관측한 시각")
    collected_at: datetime = Field(description="활성 집합의 이 사건을 마지막으로 확인한 시각")
    raw: dict | None = None


class HighwayIncidentActiveSet(BaseModel):
    """마지막 성공 돌발 수집이 본 활성 사건 전체. 여기에 없는 사건은 해소된 것이다."""

    generated_at: datetime
    collection: ExportCollectionState
    collected_at: datetime
    items: list[ExportHighwayIncident]


class ExportAirport(BaseModel):
    code: str = Field(description="IATA 공항 코드. 안정 자연키")
    icao_code: str | None = None
    name_korean: str | None = None
    name_english: str
    municipality: str | None = None
    longitude: float | None = None
    latitude: float | None = None
    airport_type: str | None = None
    metadata_source: str | None = Field(default=None, description="좌표·메타데이터 출처(krairport 번들)")
    has_parking_data: bool = Field(description="forest가 이 공항의 주차 현황을 수집하는지")


class AirportExportResponse(BaseModel):
    generated_at: datetime
    items: list[ExportAirport]


class AddressRefreshSummary(BaseModel):
    total: int
    due: int
    failed: int
    last_resolved_at: str | None
    in_progress: bool
    manual_cycle: bool
    refresh_months: int
    configured: bool
    auto_enabled: bool
    items: list[dict[str, Any]]


class ServiceExportMeta(BaseModel):
    generated_at: datetime
    source_collected_at: datetime | None
    source_status: Literal["ok", "stale", "failed"]
    item_count: int


class ExportPriceHistoryItem(BaseModel):
    product_code: str
    observed_at: datetime
    price: float | None


class FuelPriceHistoryExportPage(BaseModel):
    meta: ServiceExportMeta
    station_key: str
    items: list[ExportPriceHistoryItem]
    next_cursor: str | None = None
    has_more: bool


class ExportFuelStationSummary(BaseModel):
    """상세 시트 머리용 주유소 요약. 필드 뜻은 주유소 export(`ExportFuelStation`)와 같다."""

    name: str
    brand_code: str | None = None
    brand_name: str | None = None
    is_electronic: bool | None = Field(
        default=None, description="오피넷 석유 거래상황 전산보고 주유소 표시(KPETRO_DP_YN). 원천에서 확인되지 않으면 null")
    is_kpetro: bool | None = Field(
        default=None, description="한국석유관리원(KPETRO) 품질인증 프로그램 협약 표시(오피넷 KPETRO_YN). 원천에서 확인되지 않으면 null")


class FuelPriceDistributionExport(BaseModel):
    """주유소 자연키의 가격 등급·지역 비교·시군구 분포(T4). `distribution`은 공개 가격 분포 응답과 같은 schema다."""

    meta: ServiceExportMeta = Field(description=(
        "source_collected_at = 계산에 쓴 공개 유가 통계 세대(distribution.generated_at). source_status는 그 세대가 "
        "24시간을 넘으면 stale. item_count = distribution.station.product_grades 개수"))
    station_key: str = Field(description="요청한 오피넷 주유소 ID(uni_id)")
    station: ExportFuelStationSummary = Field(description="같은 주유소 행 조회에서 읽은 요약(전산보고·품질인증 배지 포함)")
    distribution: FuelPriceDistributionResponse = Field(description=(
        "공개 GET /v1/forest/fuel/price-distribution?station_id= 와 같은 계산(필터 없음). product_code는 실제로 "
        "계산한 유종이다"))


class AirportFlightsExport(BaseModel):
    """공항 하루 출도착(service export). `items`는 공개 `/v1/flights/status`와 같은 schema·같은 계산·같은 캐시다."""

    meta: ServiceExportMeta = Field(description=(
        "source_collected_at = 이 출도착 목록을 제공기관에서 받은 시각(공개 응답 generated_at, 캐시 적중이면 그 캐시의 시각). "
        "source_status는 200이면 언제나 ok. item_count = 방향 필터 뒤 items 수"))
    airport_code: str = Field(description="요청한 IATA 공항 코드(대문자)")
    local_date: date = Field(description="조회한 한국(KST) 날짜")
    direction: Literal["departure", "arrival"] | None = Field(description="방향 필터. 없으면 전체(방향 미확인 편 포함)")
    source: str = Field(description="kac_flight_status_gateway(한국공항공사) · incheon_flight_status(인천공항) · sample_*(시험·키 없음)")
    status: Literal["success", "sample"] = Field(description="sample이면 실제 운항 정보가 아닌 예시다")
    items: list[FlightStatusItem]


class ExportParkingLotTypical(BaseModel):
    """같은 요일·같은 시(KST) 과거 관측 요약. 공개 `/v1/parking/outlook`(입차 시각 = 지금)과 같은 계산이다."""

    sample_days: int
    average_available_spaces: float
    minimum_available_spaces: int
    maximum_available_spaces: int
    full_day_ratio: float = Field(description="표본일 중 그 시간대에 만차(잔여 0)가 한 번이라도 있던 날의 비율(%)")
    capacity: int = Field(description="표본 기간 최대 총면수(참고값)")
    occupancy_ratio: float = Field(description=(
        "평소 점유율(%) = 100 × (1 − 평균 잔여 / 지금의 total_spaces). 지금 총면이 0이면 capacity를 분모로 쓴다"))


class ExportParkingLot(BaseModel):
    parking_lot_id: int = Field(description="forest 내부 주차장 id(같은 공항 안에서 안정)")
    parking_lot_name: str = Field(description="공개 /v1/parking/current의 parking_lot_name과 같은 값")
    terminal: str | None = None
    category: str | None = None
    available_spaces: int
    total_spaces: int
    occupied_spaces: int
    occupancy_ratio: float | None = Field(description="현재 점유율(%). total_spaces가 0이면 null")
    status_level: str = Field(description="공개 주차 현황과 같은 잔여 등급(full·critical·warning·busy·stable)")
    congestion_label: str | None = None
    observed_at: datetime
    fresh: bool = Field(description="관측이 30분 이내인가. false면 totals·평소 비교에서 빠진다")
    typical: ExportParkingLotTypical | None = Field(description="같은 요일·시 과거 관측. 없으면 null")
    comparison: Literal["busier", "usual", "quieter", "insufficient"]


class ExportParkingTotals(BaseModel):
    """신선한(30분 이내) 주차장의 합. 신선한 주차장이 없으면 값이 null이다."""

    lot_count: int
    available_spaces: int | None
    total_spaces: int | None
    occupancy_ratio: float | None
    observed_at: datetime | None = Field(description="합에 든 관측 중 가장 늦은 시각")


class ExportParkingTypicalNow(BaseModel):
    """지금(KST 요일·시)의 공항 점유율과 지난 몇 주 같은 요일·시의 평소 점유율 비교 — "평소보다 붐빔/여유"."""

    weekday: int = Field(description="0=월 … 6=일 (KST)")
    hour: int = Field(description="0~23 (KST)")
    history_days: int
    minimum_sample_days: int
    threshold_points: float = Field(description="차이가 이 %p 이상이면 busier, 이 %p 이하(음수)면 quieter")
    lot_count: int = Field(description="비교에 든 주차장 수(신선한 현재 관측과 표본일 충분한 평소 값이 모두 있는 주차장)")
    occupancy_ratio: float | None
    typical_occupancy_ratio: float | None
    difference_points: float | None = Field(description="occupancy_ratio − typical_occupancy_ratio (%p)")
    comparison: Literal["busier", "usual", "quieter", "insufficient"]
    label: str | None = Field(description="평소보다 붐빔 · 평소와 비슷 · 평소보다 여유 (insufficient면 null)")


class ExportParkingWeekdayRow(BaseModel):
    weekday: int
    weekday_name: str
    observations: int
    average_available_spaces: list[float | None] = Field(description="0~23시(KST) 24칸. 관측이 없는 시는 null")


class ExportParkingWeekdayHour(BaseModel):
    """요일×시 평균 잔여면. 공개 `/v1/parking/analytics/by-weekday-hour`(기본 14일, 대시보드 히트맵)와 같은 값이다.

    값은 그 요일·시 **주차장 관측 하나당** 평균 잔여면이다(공항 합계가 아니다). 같은 공항 안의 상대 비교(어느 요일·시가
    여유로운가)에 쓴다.
    """

    history_days: int
    rows: list[ExportParkingWeekdayRow]


class AirportParkingExport(BaseModel):
    """공항 주차 상세(service export). 현재 주차장별 잔여, 평소 대비, 요일×시 패턴을 한 번에 준다."""

    meta: ServiceExportMeta = Field(description=(
        "source_collected_at = 가장 늦은 주차장 관측 시각. source_status는 그 관측이 30분을 넘으면 stale. "
        "item_count = lots 수"))
    airport_code: str
    airport_name: str
    totals: ExportParkingTotals
    lots: list[ExportParkingLot]
    typical_now: ExportParkingTypicalNow
    weekday_hour_available: bool = Field(description=(
        "요일×시 사전집계가 있는가. false면 weekday_hour는 null이다(요청 경로에서 다시 계산하지 않는다)"))
    weekday_hour: ExportParkingWeekdayHour | None


class ExportRailDestinationGroup(BaseModel):
    """행선지(종착역) 하나의 시간표. 관리 화면 역 상세의 행선지 카드와 같은 묶음이다."""

    destination_name: str | None = Field(description="행선지(종착역) 이름. 원천에 없으면 null")
    arrival_only: bool = Field(description="모든 행이 도착 시각만 있다(종착 도착 열차)")
    first_time: str | None = Field(description="이 묶음의 첫 시각(HHMMSS 또는 HH:MM, 원문 표기)")
    last_time: str | None
    next_departures: list[RailDepartureItem] = Field(description=(
        "지금 이후 예정 최대 3개. next_departures_available=false면 언제나 빈 목록"))
    departures: list[RailDepartureItem] = Field(description="이 행선지의 전체 예정(시각 순)")


class RailStationTimetableExport(BaseModel):
    """도시철도 역 하루 예정 시간표(service export). 공개 `/v1/forest/rail/timetables`와 같은 저장 시간표·같은 계산이다."""

    meta: ServiceExportMeta = Field(description=(
        "source_collected_at = 시간표 저장 시각(없으면 null). source_status: 저장본이 24시간을 넘었으면 stale, 그 밖은 ok "
        "(시간표가 없는 이유는 status가 말한다 — 원천 실패가 아니다). item_count = groups 안 departures 합"))
    identity_key: str = Field(description=(
        "요청한 철도역 키 identity_key(= /rail-stations export item의 natural_key 값)"))
    station_name: str
    line_name: str | None = None
    service_date: date = Field(description="조회한 한국(KST) 운행 날짜")
    day_code: Literal["7", "8", "9"] | None = Field(description="KRIC 운행 요일(7 토요일, 8 평일, 9 휴일). 정하지 못하면 null")
    basis: Literal["calendar", "selected_period", "calendar_unavailable", "overnight_unresolved"] = Field(description=(
        "calendar = 오늘, 공휴일 달력으로 운행 요일 확인 · selected_period = 오늘이 아닌 날짜, 달력의 운행 요일 · "
        "calendar_unavailable = 달력 확인 실패 · overnight_unresolved = 0~4시라 전일 연장 여부 미확인"))
    status: Literal["unlinked", "day_unresolved", "not_collected", "stored"]
    collection_status: Literal["pending", "stored", "no_data", "error"] | None = None
    last_attempt_at: datetime | None = None
    collected_at: datetime | None = None
    stale: bool = False
    source_name: str | None = None
    time_precision: Literal["minute"] | None = None
    served_day_code: Literal["7", "8", "9"] | None = Field(default=None, description=(
        "실제 저장 시간표의 요일 코드. 저장본을 제공하지 않으면 null"))
    day_fallback: Literal["saturday_uses_holiday"] | None = Field(default=None, description=(
        "saturday_uses_holiday = 달력상 토요일에 KRIC 토요일 자료가 없어 휴일표를 참고용으로 표시한다. 다음 열차는 계산하지 않는다"))
    next_departures_available: bool = Field(description=(
        "다음 열차를 계산했는가(basis=calendar, 요일 대체 없음, 저장본 24시간 이내, 최근 수집 정상). false면 전체 시간표만 참고"))
    groups: list[ExportRailDestinationGroup]


class FuelPriceHistoryWindow(BaseModel):
    from_at: datetime
    to_at: datetime
    mode: Literal["rolling"] = "rolling"
    timezone: Literal["Asia/Seoul"] = "Asia/Seoul"


class FuelStationPriceHistoryResponse(BaseModel):
    """공개 저장 이력. 창은 UTC rolling 기간이며 화면 날짜만 KST로 표시한다."""

    meta: ServiceExportMeta
    station_id: int
    source: str
    provider_id: str | None
    brand_code: str | None
    brand_name: str | None
    window: FuelPriceHistoryWindow
    source_last_success_at: datetime
    source_revision: str
    latest: list[FuelPriceItem] = Field(description="현재 저장 가격. 조회 창 밖의 오래된 관측일 수 있어 이력 그래프와 구분합니다.")
    items: list[FuelPriceItem] = Field(description="창 안 실제 관측의 최신순 페이지. null/0은 유효 가격으로 그리지 않습니다.")
    next_cursor: str | None = None
    has_more: bool


class ExportHighwayTrafficCurrent(BaseModel):
    identity_key: str
    source: str
    route_no: str | None
    route_name: str | None
    conzone_id: str | None
    conzone_name: str | None
    direction: str | None
    speed: float | None
    free_flow_speed: float | None
    congestion_level: str | None
    observed_at: datetime
    collected_at: datetime


class HighwayTrafficCurrentExportPage(BaseModel):
    meta: ServiceExportMeta
    snapshot_id: str
    snapshot_expires_at: datetime
    total_count: int
    items: list[ExportHighwayTrafficCurrent]
    next_cursor: str | None
    has_more: bool


class ExportBusTerminalReference(BaseModel):
    natural_key: str
    source: str
    service_type: str
    terminal_id: str
    name: str
    city_name: str | None
    latitude: float | None
    longitude: float | None
    location_source: str | None
    manual_location_revision: str | None
    admin: ExportAdminAddress | None


class BusTerminalExportPage(BaseModel):
    meta: ServiceExportMeta
    snapshot_id: str
    snapshot_expires_at: datetime
    total_count: int
    items: list[ExportBusTerminalReference]
    next_cursor: str | None
    has_more: bool


class ExportFerryPortReference(BaseModel):
    natural_key: str
    source: str
    port_id: str
    name: str
    latitude: float | None
    longitude: float | None
    location_source: str | None
    location_point_count: int
    manual_location_revision: str | None
    admin: ExportAdminAddress | None


class FerryPortExportPage(BaseModel):
    meta: ServiceExportMeta
    snapshot_id: str
    snapshot_expires_at: datetime
    total_count: int
    items: list[ExportFerryPortReference]
    next_cursor: str | None
    has_more: bool


class ExportRailStationReference(BaseModel):
    natural_key: str
    source: str
    name: str
    operator_name: str | None
    line_name: str | None
    station_number: str | None
    latitude: float | None
    longitude: float | None
    operator_code: str | None
    line_code: str | None
    station_code: str | None
    code_station_name: str | None
    code_collected_at: datetime | None
    code_active: bool
    mapping_method: str | None
    mapping_revision: str
    admin: ExportAdminAddress | None


class RailStationExportPage(BaseModel):
    meta: ServiceExportMeta
    snapshot_id: str
    snapshot_expires_at: datetime
    total_count: int
    items: list[ExportRailStationReference]
    next_cursor: str | None
    has_more: bool


class ExportParkingCurrent(BaseModel):
    natural_key: str
    source: str
    airport_code: str
    lot_code: str
    name: str
    latitude: float | None
    longitude: float | None
    location_source: Literal["airport_anchor"]
    total_spaces: int
    occupied_spaces: int
    available_spaces: int
    observed_at: datetime
    collected_at: datetime


class ParkingCurrentExportPage(BaseModel):
    meta: ServiceExportMeta
    snapshot_id: str
    snapshot_expires_at: datetime
    total_count: int
    items: list[ExportParkingCurrent]
    next_cursor: str | None
    has_more: bool


# --- 관리자 설정(provider 키·로그인 기록). 이벤트와 오류 값은 `kortravelcommon.settings`를 따른다. ---

#: 로그 줄·표에 그대로 보여도 안전한 출력 가능 문자(제어 문자 없음).
AdminPrintableText = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[^\x00-\x1f\x7f]*$")]


class SecretStatus(BaseModel):
    """비밀 값 상태(`kortravelcommon.settings.SecretStatus.to_dict()`와 같은 모양). 원문은 내지 않는다 — `hint`는 끝 4자이고
    값이 12자 미만이거나 없으면 null이다."""

    configured: bool
    hint: str | None = None
    error: SecretStatusError | None = Field(default=None, description=(
        "저장한 값은 있는데 지금 읽을 수 없는 이유(공용 `SecretStatusError`, common AC-16). `SECRET_KEY_MISSING`: 암호화 key 없음, "
        "`SECRET_DECRYPT_FAILED`: 지금 key 목록으로 복호화 못 함. 이때 그 키는 env로 넘어가지 않고 비어 있다. 정상이면 null."))


class ProviderKeySetting(BaseModel):
    key: str = Field(description="설정 키(허용 목록). PATCH 본문의 키와 같다.")
    label: str
    env_var: str = Field(description="DB 값이 없을 때 쓰는 env 이름")
    source: Literal["db", "env", "none"] = Field(description="값의 출처. 저장값(db)이 env보다 우선한다(읽지 못하면 `error`).")
    status: SecretStatus
    updated_at: datetime | None = Field(default=None, description="DB 값을 마지막으로 바꾼 시각(UTC). env·none이면 null.")
    updated_by: str | None = None


class AdminSettingsResponse(BaseModel):
    provider_keys: list[ProviderKeySetting]
    writable: bool = Field(description=(
        "DB에 키를 저장할 수 있는가. 암호화 key(`FOREST_CREDENTIAL_ENCRYPTION_KEY`, 공용 `kortravelcommon.secrets`)가 "
        "없거나 틀리면 false이고 PATCH 저장은 503 `SECRET_KEY_MISSING`이다(지우기·상태 조회는 된다)."))


class AdminSettingsUpdate(BaseModel):
    """`provider_keys`의 빈 값은 '유지'다. `clear_provider_keys`는 DB 값을 지워 env로 되돌린다."""

    model_config = ConfigDict(extra="forbid")
    provider_keys: dict[str, str | None] = Field(default_factory=dict, max_length=16)
    clear_provider_keys: list[str] = Field(default_factory=list, max_length=16)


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

    actor: str = Field(description="관리 BFF가 실은 세션 사용자(`x-forest-admin-actor`). 없으면 forest-admin.")
    roles: list[AdminRoleLabel]


class EvCharger(BaseModel):
    id: str
    kind: str | None = Field(pattern=CHARGER_KIND)
    kw: FiniteFloat | None = Field(ge=0)
    status: str | None = Field(pattern=CHARGER_STATUS)
    updated: str | None = Field(description="원천 상태 갱신 시각(KST YYYYMMDDhhmmss)")


class EvStation(BaseModel):
    station_id: str = Field(description="환경공단 statId. 세대가 바뀌어도 같은 충전소의 식별자")
    provider_id: str
    name: str
    address: str | None
    operator: str | None
    hours: str | None
    latitude: FiniteFloat | None = Field(ge=32, le=40)
    longitude: FiniteFloat | None = Field(ge=124, le=132)
    available: int = Field(description="수집 당시 상태 코드 2인 충전기 수. 실시간 보장 없음")
    total: int
    max_kw: FiniteFloat | None
    chargers: list[EvCharger]


class EvGeneration(BaseModel):
    collected_at: datetime
    generation: str


class EvStationPage(EvGeneration):
    items: list[EvStation]
    has_more: bool


class EvStationDetail(EvGeneration):
    item: EvStation


class EvExportCollection(BaseModel):
    """Map이 읽는 참조 집합 상태. EV 원장에는 실패 시도 이력이 없다."""

    source: Literal["keco_ev"] = "keco_ev"
    last_success_at: datetime
    failed: Literal[False] = False
    stale: Literal[False] = False
    full_collected_at: datetime


class ExportEvStation(EvStation):
    natural_key: str
    source: Literal["keco_ev"] = "keco_ev"


class EvStationExportPage(EvGeneration):
    generated_at: datetime
    collection: EvExportCollection
    items: list[ExportEvStation]
    next_cursor: str | None
    has_more: bool
