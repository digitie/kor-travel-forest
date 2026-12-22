from __future__ import annotations

import ipaddress
from functools import lru_cache
from typing import Any, Literal

from pydantic import Field, PrivateAttr, SecretStr, field_validator, model_validator
from kortravelcommon.secrets import SecretCipher, SecretKeyInvalid, credential_key_env_name
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    # 위치별 마지막 확인일 + 달력 6개월. 수동 실행은 기한 전에도 허용한다.
    address_refresh_auto_enabled: bool = True
    address_refresh_batch_size: int = Field(default=50, ge=1, le=500)
    address_refresh_timeout_seconds: float = Field(default=5, gt=0, le=10)

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        # ValidationError가 env 값(키·토큰)을 그대로 옮기지 않게 한다 — 예외 문장은 로그·Dagster로 나간다.
        hide_input_in_errors=True,
    )

    app_name: str = "kor-travel-forest"
    database_url: str = "postgresql+asyncpg://kor_travel_forest:kor_travel_forest@postgres:5432/kor_travel_forest"
    app_timezone: str = "Asia/Seoul"
    enable_scheduler: bool = False
    scheduler_mode: Literal["in_process", "dagster"] = "in_process"
    seed_sample_data: bool = True
    collect_interval_seconds: int = Field(default=300, gt=0)
    scheduler_safety_buffer_seconds: int = Field(default=60, ge=0)
    manual_collect_enabled: bool = False
    manual_collect_min_interval_seconds: int = Field(default=300, ge=0)
    upstream_rate_limit_backoff_seconds: int = Field(default=3600, ge=0)
    api_timeout_seconds: int = Field(default=15, gt=0)
    # ITS 공개 지도는 SDK의 기본 Chromium을 사용한다. 개발/테스트에서만 명시 경로를 지정할 수 있다.
    its_chromium_executable_path: str | None = None
    vadahub_collection_enabled: bool = False
    vadahub_archive_directory: str = "/app/collector-state/vadahub"
    vadahub_chromium_executable_path: str | None = None
    data_go_kr_service_key: str | None = None
    public_parking_collection_enabled: bool = False
    # 기존 TAGO 등의 공통 키는 바꾸지 않는다. 별도 키가 없으면 공통 data.go.kr 키를 쓴다.
    public_parking_service_key: str | None = None
    vworld_api_key: str | None = None
    place_location_collection_enabled: bool = False
    place_location_max_calls_per_day: int = Field(default=10000, ge=1, le=10000)
    place_location_request_interval_seconds: float = Field(default=0.01, ge=0.01, le=60)
    kakao_rest_api_key: str | None = None
    kakao_place_collection_enabled: bool = False
    kakao_place_max_calls_per_day: int = Field(default=5000, ge=1, le=100000)
    kakao_place_max_calls_per_month: int = Field(default=50000, ge=1, le=3000000)
    kakao_place_request_interval_seconds: float = Field(default=0.2, ge=0.1, le=60)
    forest_admin_write_token: str | None = None
    #: 관리자 경로에서 관리 BFF의 역할 헤더(`x-forest-admin-roles`)를 반드시 요구한다(`app/core/admin_roles.py`).
    #: 운영 overlay가 true로 둔다. false면 헤더가 없을 때 예전 단일 관리자(admin)로 본다. 형식이 틀린 헤더는 늘 403이다.
    forest_admin_roles_required: bool = False
    #: 관리 화면 로그인 기록(`admin_auth_events`) 보존 일수. 기록할 때 이보다 오래된 행을 지운다.
    #: 기본 365일(Weather와 같다 — 소유자 최종 결정 대기, 2026-12-18).
    admin_auth_event_retention_days: int = Field(default=365, ge=1, le=3650)
    #: 관리자 설정 provider 키의 저장 시 암호화 key(env `FOREST_CREDENTIAL_ENCRYPTION_KEY` =
    #: `kortravelcommon.secrets.credential_key_env_name("FOREST_")`). 쉼표로 구분한 Fernet key 목록, 첫 key로 암호화한다.
    #: 없으면 키 저장(PATCH)은 503 `SECRET_KEY_MISSING`이고 실효 키는 env다. API·Dagster 둘 다 같은 값이 필요하다.
    forest_credential_encryption_key: SecretStr | None = None
    # kor-travel-map 등 내부 서비스가 `/v1/service/exports/*`를 읽는 토큰(ADR-013). 32자 미만이면
    # 경로 전체가 404다. 허용 Host는 loopback 이름만 — 외부 reverse proxy(pr-api)를 거친 요청은
    # 토큰이 맞아도 닫힌다.
    forest_service_export_token: str | None = None
    forest_fuel_mcp_enabled: bool = False
    forest_fuel_mcp_vworld_browser_key: str | None = None
    #: export에 접속할 수 있는 peer 주소 대역(CIDR). Host 헤더가 아니라 실제 접속 주소로 판정한다.
    service_export_allowed_clients_csv: str = "127.0.0.1/32,::1/128"
    rest_area_collection_enabled: bool = False
    #: 필드 채움률 게이트(`services/field_completeness.py`): 직전 성공 기준선보다 채움률이 이 값(절대 비율)보다 더 떨어진
    #: 필드는 degraded다. 100% null·"채워지던 필드의 붕괴" 규칙은 이 값과 무관하다.
    collection_field_completeness_max_drop: float = Field(default=0.3, gt=0, le=1)
    #: true면 degraded 배치를 저장하지 않고 수집을 실패로 남긴다(직전 집합 유지, export는 실패 상태를 따른다).
    #: 기본 false — 기록·경보만 하고 export는 막지 않는다.
    collection_field_completeness_blocking: bool = False
    #: `collapsed`·`dropped`가 이 횟수만큼 연속되면 그 실행에서 기준선을 새 값으로 옮긴다(재기준선, 로그). `all_null`은 해당 없음.
    collection_field_completeness_rebaseline_runs: int = Field(default=3, ge=2, le=100)
    #: 운영자가 확인한 결측(`원천:필드`, 쉼표 구분). 재기만 하고 판정하지 않는다 — `all_null`을 끄는 유일한 설정 경로.
    collection_field_completeness_acknowledged_csv: str = ""
    kex_ex_api_key: str | None = None
    # 월간 추천 작업에서만 사용한다. 설정 덤프와 문자열 표현에는 포함하지 않는다.
    openai_api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    # KRIC 인증 OpenAPI는 48시간 batch 전용이다. 공개 조회는 DB만 읽는다.
    kric_service_key: str | None = None
    kric_timetable_collection_enabled: bool = False
    kric_timetable_max_calls: int = Field(default=500, ge=1, le=4000)
    kric_timetable_request_interval_seconds: int = Field(default=5, ge=5, le=60)
    forest_collection_enabled: bool = False
    # Map current read model은 비용/완결 수용 전 명시 opt-in만 허용한다.
    forest_map_current_enabled: bool = False
    forest_collect_interval_seconds: int = Field(default=300, ge=300)
    forest_quota_backoff_seconds: int = Field(default=3600, ge=300)
    # 소통 5분 통계 장기 어긋남 복구의 지평(시간). 최근 2시간 창보다 오래된 이 기간을 하루 한 바퀴씩 과거로 걸어가며 원본과
    # 차이 기반으로 재대조한다(가장 오래된 원본보다 앞은 하지 않는다). 0이면 끈다. 최대 90일.
    forest_traffic_statistics_repair_horizon_hours: int = Field(default=168, ge=0, le=2160)
    # 고속도로 관측 이력 보존(`app.services.highway_retention`, 매일 `highway_retention_job`). 소통 원본은 공개
    # `/forest/highways/traffic`(최대 30일)보다 길게, 돌발 원본은 통계 API(최대 90일)가 읽으므로 그보다 길게 둔다.
    # 5분 소통 통계(사전 집계)는 지우지 않는다. 미리 만드는 하루 분할 수는 정리 job이 며칠 멈춰도 수집이 계속되게 한다.
    highway_traffic_retention_days: int = Field(default=35, ge=31, le=3650)
    highway_incident_retention_days: int = Field(default=100, ge=91, le=3650)
    highway_partition_premake_days: int = Field(default=7, ge=3, le=60)
    forest_route_nos_csv: str = ""
    forest_conzone_ids_csv: str = ""
    fuel_refresh_internal_token: str | None = None
    fuel_refresh_daily_limit: int = Field(default=0, ge=0)
    # 가격 이력(T4 export·지도 상세 native) transaction의 SET LOCAL statement_timeout(밀리초). 넘으면 연결을 바로
    # 반환하고 export 503·native 504 + Retry-After로 끝낸다. Map T4 read timeout보다 짧아야 Map이 그 503을 본다.
    fuel_price_history_statement_timeout_ms: int = Field(default=3_000, ge=100, le=30_000)
    opinet_browser_enabled: bool = True
    opinet_query_level: str = "sigungu"
    opinet_browser_channel: str | None = None
    opinet_browser_timeout_ms: int = Field(default=60_000, gt=0)
    opinet_checkpoint_path: str | None = None
    rail_reference_collection_enabled: bool = False
    maritime_reference_collection_enabled: bool = False
    bus_reference_collection_enabled: bool = False
    port_guideline_collection_enabled: bool = True
    ferry_timetable_collection_enabled: bool = False
    # 오늘을 포함해 DB에 유지할 운항일 수다. 예: 10이면 오늘부터 9일 뒤까지다.
    ferry_timetable_storage_days: int = Field(default=10, ge=1, le=31)
    # 호출 속도와 총량은 별개다. 간격을 줄여도 기존 실행당 예산은 늘리지 않는다.
    ferry_timetable_collection_max_provider_calls: int = Field(default=280, ge=1, le=280)
    # 배치는 순차 호출 완료 후 2초를 쉰다. 공식 초당 한도가 아닌 운영 기본값이며,
    # quota 응답 시 즉시 중단한다. 사용자 실시간 조회의 보호 간격과 분리한다.
    ferry_timetable_collection_interval_seconds: int = Field(default=2, ge=1, le=3600)
    ferry_timetable_cache_seconds: int = Field(default=300, ge=30, le=3600)
    ferry_timetable_cache_max_entries: int = Field(default=500, ge=1, le=10_000)
    # 실시간 항구 시간표는 사용자 명시 요청만 허용하며, 서로 다른 항구 요청으로 provider
    # quota를 소진하지 않도록 cache miss 사이에도 전역 간격을 둔다.
    ferry_timetable_min_interval_seconds: int = Field(default=30, ge=1, le=3600)
    ferry_timetable_max_days_ahead: int = Field(default=9, ge=0, le=31)
    bus_timetable_cache_seconds: int = Field(default=900, ge=30, le=3600)
    bus_timetable_cache_max_entries: int = Field(default=500, ge=1, le=10_000)
    # 공개 TAGO 시간표는 인증되지 않은 호출도 받으므로 provider quota를 보호할 수 있게
    # cache miss를 전역적으로 15분마다 한 번으로 제한한다(기본 최대 96회/일).
    bus_timetable_min_interval_seconds: int = Field(default=900, ge=1, le=3600)
    # 저장된 교통 통계는 수집 주기보다 훨씬 짧게만 메모리에 보관한다. 반복되는
    # 대시보드/공개 API 조회가 넓은 집계를 다시 실행하지 않게 하되, 새 수집 결과도
    # 빠르게 반영한다.
    forest_statistics_cache_seconds: int = Field(default=60, ge=0, le=3600)
    forest_statistics_max_concurrent_misses: int = Field(default=2, ge=1, le=8)
    forest_statistics_timeout_seconds: float = Field(default=20, gt=0, le=25)
    # 장소 지도(`/v1/forest/features/places`) 입장 제한(app/services/place_map_admission.py).
    # 동시 계산은 API 풀(5+5)의 다른 경로 몫을 남기고, 시한은 BFF·공개 gateway의 30초보다 짧아야 한다.
    places_max_running: int = Field(default=4, ge=1, le=8)
    places_max_waiting: int = Field(default=8, ge=0, le=64)
    places_deadline_seconds: float = Field(default=25, gt=0, le=25)
    # 관리 화면(BFF → :12302, 관리자 토큰) 몫. 공개 listener(:12301·:12307)는 동시 계산
    # `places_max_running - places_admin_reserved_running`건까지만 쓰고, 대기열은 줄마다 따로 센다.
    places_admin_reserved_running: int = Field(default=1, ge=0, le=7)
    places_admin_max_waiting: int = Field(default=4, ge=0, le=64)
    rustfs_endpoint_url: str | None = None
    rustfs_bucket: str = "kor-travel-forest-raw"
    rustfs_access_key_id: str | None = None
    rustfs_secret_access_key: str | None = None
    rustfs_region_name: str = "us-east-1"
    rustfs_raw_prefix: str = "provider-raw"
    rustfs_allow_insecure_http: bool = False
    enable_flight_status_markers: bool = True
    flight_status_cache_seconds: int = 300
    holiday_cache_seconds: int = 86400
    enable_incheon_collection: bool = True
    enable_incheon_fee_collection: bool = False
    enable_fee_collection: bool = False
    airport_codes_csv: str = "CJJ,CJU,GMP,HIN,ICN,KUV,KWJ,MWX,PUS,RSU,TAE,USN,WJU,YNY"
    cors_origins_csv: str = "http://localhost:3000"
    trusted_hosts_csv: str = "localhost,127.0.0.1,testserver,backend"
    enable_api_docs: bool = True
    # 이 시간(ms) 이상 걸린 요청은 경로와 무관하게 `slow_request` 한 줄을 남긴다(0이면 모든 요청).
    # `/v1/service/exports/*`는 이 값과 무관하게 항상 남긴다(docs/runbooks/request-timing-logs.md).
    slow_request_threshold_ms: int = Field(default=1000, ge=0)
    # `/v1/service/exports/*`는 이 시간(ms) 이상일 때만 `slow_request`, 그 밖은 `export_request`로 남긴다.
    slow_export_threshold_ms: int = Field(default=5000, ge=0)
    api_prefix: str = ""
    use_sample_client_when_no_key: bool = True
    backup_dir: str = "/app/backups"
    backup_retention_count: int = 14
    backup_command_timeout_seconds: int = 120
    backup_upload_timeout_seconds: int = Field(default=600, gt=0)
    backup_storage_limit_bytes: int = Field(default=8 * 1024 * 1024 * 1024, gt=0)
    release_sha: str = "unknown"
    # 공용 운영 콘솔(kor-travel-common ops console, OPS-CONSOLE-ADOPT) 관측 기록 — PostgreSQL에서만 켠다(`app/core/ops_console.py`).
    # 요청 로그(`ops_request_log`)·호출 로그(`ops_call_log`)·system 로그(`ops_log` + 원장 `log.tail`)와 보존 삭제.
    ops_telemetry_enabled: bool = False
    # /v1/ops/metrics만 추가로 허용하는 수집 전용 Bearer. 관리자 권한과 분리한다.
    prometheus_metrics_enabled: bool = False
    forest_valkey_url: SecretStr | None = Field(default=None, repr=False, exclude=True)
    forest_valkey_password: SecretStr | None = Field(default=None, repr=False, exclude=True)
    forest_metrics_token: SecretStr | None = Field(default=None, repr=False, exclude=True)
    #: 기존 단일 관리자 역할은 미설정 시 유지한다. 설정 시 불투명한 세션 sub별로
    #: 열거한 동작만 허용한다. 빈 사전·누락된 주체는 읽기 전용이다.
    forest_ops_action_grants: dict[str, frozenset[str]] | None = None
    #: `ops_log`에 남기는 최저 수준. 기본 WARNING. DEBUG는 받지 않는다(드라이버 로그가 bind 값을 싣는다).
    ops_log_level: Literal["INFO", "WARNING", "ERROR"] = "WARNING"
    #: 성공한 짧은 GET의 요청 로그 표본 비율(오류·1초 이상·쓰기는 늘 남긴다, common 설계 Q8).
    ops_request_log_sample_rate: float = Field(default=0.1, ge=0, le=1)
    #: 보존 삭제 주기(초). 0이면 끈다.
    ops_purge_interval_seconds: int = Field(default=3600, ge=0, le=86_400)
    # 운영 콘솔 실시간 채널·Dagster 브리지·관리자 자원 조회. 공용 `KT_OPS_*` 설정은
    # Manager가 다섯 앱에 같은 이름으로 렌더한다(`ktdctl ops-console env forest`). 접두 없는 `OPS_APP`은 읽지 않는다.
    #: 앱 이름 — ticket `aud`(`<app>-ops-live`)·경보 첫 줄 `[<app>]`. 소문자·숫자·`-`만.
    kt_ops_app: str = Field(default="forest", pattern=r"^[a-z][a-z0-9-]{0,31}$")
    #: 관리자 화면 origin 허용 목록(쉼표). 비면 실시간 채널이 꺼진다(capabilities에 `live` 없음, live 경로 404).
    kt_ops_live_allowed_origins: str = ""
    #: 관리자 자원 화면 전용 Manager Prometheus 게이트웨이 origin. 비어도 DB·Dagster는 조회한다.
    kt_ops_prometheus_url: str | None = Field(default=None, repr=False, exclude=True)
    #: BFF·API가 공유하는 ticket 서명 비밀(32바이트 이상, 쉼표 = 교체 목록 — 첫째로 서명하고 모두로 검증).
    #: 관리자 토큰과 다른 값이어야 한다(관리자 토큰에서 파생하지 않는다). 비거나 거부되면 실시간 채널이 꺼진다.
    kt_ops_live_ticket_secret: str | None = None
    #: 다섯 앱 공용 운영 Telegram bot·그룹(실패 서명 경보). 둘 중 하나라도 없으면 경보 행을 만들지 않는다.
    kt_ops_telegram_bot_token: str | None = None
    kt_ops_telegram_chat_id: str | None = None
    #: Dagster 브리지(leader 하나가 공용 webserver에서 이 코드 위치의 run·step을 원장으로). 기본은 꺼짐 — 운영 compose가
    #: 켠다(개발·시험이 같은 장비의 공용 Dagster를 읽어 시험 DB 원장에 실제 run을 쓰지 않게).
    ops_bridge_enabled: bool = False
    #: 공용 Dagster webserver GraphQL(인증 없는 loopback). 관리 BFF의 `FOREST_DAGSTER_INTERNAL_URL`과 같은 곳.
    ops_dagster_graphql_url: str = "http://127.0.0.1:11002/graphql"
    #: 공용 instance에서 읽을 코드 위치(관리 UI `lib/dagster-scope.ts`의 `DAGSTER_LOCATION_NAME`과 같다).
    ops_dagster_location: str = "kor-travel-forest"
    #: 관리자 설정의 provider 키 덮어쓰기 상태(env 원래 값·마지막 확인 시각). `app.services.runtime_settings`만 쓴다.
    _provider_key_state: Any = PrivateAttr(default=None)

    @field_validator("forest_credential_encryption_key")
    @classmethod
    def validate_credential_key(cls, value: SecretStr | None) -> SecretStr | None:
        """틀린 key 목록은 기동에서 막는다(common AC-16 — "key 없음"으로 넘기지 않는다). 빈 값은 key 없음이다."""
        raw = value.get_secret_value().strip() if value else ""
        if not raw:
            return None
        try:
            SecretCipher.from_value(raw, required=True, env_name=credential_key_env_name("FOREST_"))
        except SecretKeyInvalid as exc:
            # 메시지에는 env 이름과 항목 순번만 있다(hide_input_in_errors로 입력값도 싣지 않는다).
            raise ValueError(str(exc)) from None
        return SecretStr(raw)

    @field_validator("openai_api_key")
    @classmethod
    def normalize_openai_key(cls, value: SecretStr | None) -> SecretStr | None:
        key = value.get_secret_value().strip() if value else ""
        return SecretStr(key) if key else None

    @model_validator(mode="after")
    def validate_bus_timetable_cache_interval(self) -> "Settings":
        """정상 요청도 provider 보호 간격 안에서는 cache hit로 처리한다."""
        if self.bus_timetable_cache_seconds < self.bus_timetable_min_interval_seconds:
            raise ValueError(
                "BUS_TIMETABLE_CACHE_SECONDS must be greater than or equal to "
                "BUS_TIMETABLE_MIN_INTERVAL_SECONDS"
            )
        ferry_collection_runtime_budget_seconds = (
            self.ferry_timetable_collection_max_provider_calls
            * (self.ferry_timetable_collection_interval_seconds + self.api_timeout_seconds)
        )
        if ferry_collection_runtime_budget_seconds > 12_600:
            raise ValueError(
                "FERRY_TIMETABLE_COLLECTION_MAX_PROVIDER_CALLS must fit within the "
                "3.5-hour ferry collection runtime budget including API_TIMEOUT_SECONDS "
                "and FERRY_TIMETABLE_COLLECTION_INTERVAL_SECONDS"
            )
        if self.places_max_running > 1 and self.places_admin_reserved_running >= self.places_max_running:
            # 공개 요청이 한 건도 못 도는 설정은 조용히 줄이지 않고 기동에서 거절한다.
            raise ValueError(
                "PLACES_ADMIN_RESERVED_RUNNING must be smaller than PLACES_MAX_RUNNING "
                "(public places requests need at least one running slot)"
            )
        try:
            self.service_export_allowed_client_networks  # noqa: B018 - 기동 때 CIDR을 검증한다.
        except ValueError as exc:
            raise ValueError("SERVICE_EXPORT_ALLOWED_CLIENTS_CSV must be a comma-separated CIDR list") from exc
        return self

    @property
    def supported_airport_codes(self) -> list[str]:
        return [code.strip().upper() for code in self.airport_codes_csv.split(",") if code.strip()]

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins_csv.split(",") if origin.strip()]

    @property
    def trusted_hosts(self) -> list[str]:
        return [host.strip() for host in self.trusted_hosts_csv.split(",") if host.strip()]

    @property
    def service_export_allowed_client_networks(self) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
        """`SERVICE_EXPORT_ALLOWED_CLIENTS_CSV`의 CIDR 목록. 잘못된 값은 기동 때 거부된다."""
        return tuple(
            ipaddress.ip_network(value.strip(), strict=False)
            for value in self.service_export_allowed_clients_csv.split(",") if value.strip()
        )

    @property
    def forest_route_nos(self) -> list[str]:
        return [value.strip() for value in self.forest_route_nos_csv.split(",") if value.strip()]

    @property
    def forest_conzone_ids(self) -> list[str]:
        return [value.strip() for value in self.forest_conzone_ids_csv.split(",") if value.strip()]

    @property
    def rustfs_is_configured(self) -> bool:
        return bool(
            self.rustfs_endpoint_url
            and self.rustfs_bucket
            and self.rustfs_access_key_id
            and self.rustfs_secret_access_key
        )

    @property
    def effective_collect_interval_seconds(self) -> int:
        return max(1, self.collect_interval_seconds - self.scheduler_safety_buffer_seconds)


@lru_cache
def get_settings() -> Settings:
    return Settings()
