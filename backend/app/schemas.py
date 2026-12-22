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


class ForestPlaceMapItem(BaseModel):
    """kor-travel-map·PinVi가 지도 marker로 바로 소비할 저장 장소 요약."""

    id: int
    kind: Literal["fuel_station", "rest_area", "highway_incident"]
    source: str
    provider_id: str | None = None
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
    line_names: list[str] = Field(default_factory=list)
    address: str | None = None
    updated_at: datetime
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
    #: `collection_failed`·`collection_lost`·`field_completeness_degraded`, 숲·산 원천 축소 가드는 `source_feature_shrink_refused`, 휴게소 가드 실패는 `rest_area_shrink_refused`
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


class ProviderStatusResponse(BaseModel):
    generated_at: datetime
    items: list[ProviderCollectionStatus]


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


class HealthResponse(BaseModel):
    status: str
    database: str
    seeded: bool = Field(description="수집에 한 번이라도 성공한 원천이 있는가")
    release_sha: str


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
    """

    source: str
    last_success_at: datetime | None = None
    failed: bool
    stale: bool
    last_attempt_failed: bool


class ExportSourceDataset(BaseModel):
    """원천 데이터셋의 고정 정보. `provider`·`dataset`·`entity_type`은 kor-travel-map이 쓰는 값과 같다."""

    dataset: str
    title: str
    provider: str
    entity_type: str
    kind: Literal["place", "route", "area", "notice"]
    category: str = Field(description="kor-travel-map 분류 코드")
    attribution: str
    source_url: str
    subsets: dict[str, str] = Field(description="자료 번호와 이름. 자료가 하나뿐이면 비어 있다")


class ExportSourceGeometry(BaseModel):
    """GeoJSON 도형(WGS84 경도, 위도). 구간이 여럿이면 `MultiLineString`이고 구간 사이는 이어지지 않는다."""

    type: Literal["LineString", "MultiLineString"]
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
    last_success_at: datetime | None = None
    last_attempt_failed: bool
    total: int = Field(description="검색 조건에 맞는 전체 항목 수")
    regions: list[str]
    subsets: dict[str, str]
    items: list[SourceFeatureItem]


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
