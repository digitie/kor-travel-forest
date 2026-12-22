# ruff: noqa: E501
"""forest의 첫 스키마 전체.

transport에서 물려받은 76단계(0001~0075)를 그 단계들이 만들던 최종 스키마 하나로 합친 것이다. 합친 결과가 같은지는
`pg_dump`로 비교했다(`docs/architecture/data-model.md`).

- 첫 운영 배포 전에 스키마가 바뀌면 이 파일을 고친다. **첫 배포 뒤에는 이 파일을 고치지 않고** 0002부터 새로 만든다.
- PostgreSQL 전용이다. SQLite 시험은 모델의 `create_all`을 쓴다.
- 표 정의는 `app/models.py`와 같아야 한다(`alembic check`). `ops_console` 스키마·분할·trigger는 모델에 없고 여기에만 있다.

Revision ID: 0001_initial
Revises: 없음
"""
from uuid import uuid4

import sqlalchemy as sa
from alembic import op

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None

#: 수집 실행·원본 응답·원천별 수집 상태.
COLLECTION: tuple[str, ...] = (
    """CREATE TABLE collection_runs (
    id serial PRIMARY KEY,
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    status varchar(30) NOT NULL,
    trigger varchar(30) NOT NULL,
    error_message text,
    orchestrator_run_id varchar(255),
    heartbeat_at timestamptz,
    field_completeness jsonb
)""",
    """CREATE INDEX ix_collection_runs_field_completeness
    ON collection_runs (trigger, id)
    WHERE field_completeness IS NOT NULL""",
    "CREATE INDEX ix_collection_runs_orchestrator_run_id ON collection_runs (orchestrator_run_id)",
    "CREATE INDEX ix_collection_runs_started_at ON collection_runs (started_at)",
    "CREATE INDEX ix_collection_runs_status_id ON collection_runs (status, id)",
    "CREATE INDEX ix_collection_runs_trigger_started ON collection_runs (trigger, started_at)",
    """CREATE TABLE raw_api_responses (
    id serial PRIMARY KEY,
    collection_run_id integer,
    source varchar(40) NOT NULL,
    endpoint varchar(255) NOT NULL,
    request_params_json jsonb,
    status_code integer NOT NULL,
    body_text text NOT NULL,
    received_at timestamptz NOT NULL,
    parse_status varchar(30) NOT NULL,
    parse_error text,
    CONSTRAINT raw_api_responses_collection_run_id_fkey FOREIGN KEY (collection_run_id) REFERENCES collection_runs (id) ON DELETE SET NULL
)""",
    "CREATE INDEX ix_raw_api_responses_collection_run_id ON raw_api_responses (collection_run_id)",
    """CREATE INDEX ix_raw_api_responses_source_endpoint_received
    ON raw_api_responses (source, endpoint, received_at DESC, id DESC)""",
    "CREATE INDEX ix_raw_api_responses_source_received ON raw_api_responses (source, received_at)",
    """CREATE TABLE forest_collection_states (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    last_started_at timestamptz,
    last_success_at timestamptz,
    next_due_at timestamptz,
    last_error text,
    updated_at timestamptz NOT NULL,
    CONSTRAINT uq_forest_collection_state_source UNIQUE (source)
)""",
    "CREATE INDEX ix_forest_collection_states_next_due ON forest_collection_states (next_due_at)",
)

#: 숲·산 원천 항목과 이어받기용 응답 페이지.
FOREST_SOURCES: tuple[str, ...] = (
    """CREATE TABLE source_features (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    subset varchar(20),
    source_entity_id text NOT NULL,
    name text NOT NULL,
    latitude double precision,
    longitude double precision,
    region_name varchar(80),
    address text,
    phone_number text,
    homepage_url text,
    operating_status varchar(40),
    attributes_json jsonb NOT NULL,
    raw_item_json jsonb NOT NULL,
    raw_payload_hash varchar(32) NOT NULL,
    provider_item_json jsonb,
    geometry_wkb bytea,
    content_hash varchar(32) NOT NULL,
    revision integer NOT NULL,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    changed_at timestamptz NOT NULL,
    retired_at timestamptz,
    CONSTRAINT ck_source_features_point CHECK ((latitude IS NULL) = (longitude IS NULL)),
    CONSTRAINT uq_source_features_entity UNIQUE (source, source_entity_id)
)""",
    "CREATE INDEX ix_source_features_active ON source_features (source, id) WHERE retired_at IS NULL",
    """CREATE TABLE source_fetch_pages (
    source varchar(40) NOT NULL,
    subset varchar(20) NOT NULL,
    page_size integer NOT NULL,
    page integer NOT NULL,
    body bytea NOT NULL,
    fetched_at timestamptz NOT NULL,
    PRIMARY KEY (source, subset, page_size, page)
)""",
)

#: 역지오코딩 주소 저장소(common `reverse_addresses`의 표).
ADDRESSES: tuple[str, ...] = (
    """CREATE TABLE reverse_address_control (
    provider_id varchar(64) PRIMARY KEY,
    refresh_id varchar(64),
    cursor varchar(240) NOT NULL,
    force_refresh boolean DEFAULT false NOT NULL,
    owner varchar(36),
    lease_until timestamptz
)""",
    """CREATE TABLE reverse_address_entries (
    provider_id varchar(64) NOT NULL,
    target_key varchar(240) NOT NULL,
    coordinate_key varchar(64) NOT NULL,
    longitude double precision NOT NULL,
    latitude double precision NOT NULL,
    refresh_id varchar(64),
    payload json,
    result_hash varchar(64),
    status varchar(20) NOT NULL,
    checked_at timestamptz NOT NULL,
    resolved_at timestamptz,
    next_retry_at timestamptz,
    next_refresh_at timestamptz,
    failures integer NOT NULL,
    error_code varchar(80),
    PRIMARY KEY (provider_id, target_key)
)""",
    "CREATE INDEX ix_reverse_address_entries_coordinate_key ON reverse_address_entries (coordinate_key)",
    "CREATE INDEX ix_reverse_address_entries_next_refresh_at ON reverse_address_entries (next_refresh_at)",
    "CREATE INDEX ix_reverse_address_entries_next_retry_at ON reverse_address_entries (next_retry_at)",
)

#: 철도역·KRIC 역 코드와 시간표·일반철도 조회 보관.
RAIL: tuple[str, ...] = (
    """CREATE TABLE rail_station_references (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    identity_key varchar(400) NOT NULL,
    rail_operator_name varchar(120),
    operating_line_name varchar(160),
    station_type varchar(80),
    station_number varchar(80),
    station_name varchar(160),
    english_name varchar(160),
    longitude double precision,
    latitude double precision,
    lot_address varchar(300),
    road_address varchar(300),
    station_phone_number varchar(80),
    data_reference_date varchar(40),
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_rail_station_reference_identity UNIQUE (source, identity_key)
)""",
    "CREATE INDEX ix_rail_station_reference_last_seen ON rail_station_references (last_seen_at)",
    """CREATE INDEX ix_rail_station_reference_map_coordinates
    ON rail_station_references (longitude, latitude)
    WHERE longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90""",
    """CREATE INDEX ix_rail_station_reference_operator_line
    ON rail_station_references (rail_operator_name, operating_line_name)""",
    """CREATE TABLE kric_station_codes (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    operator_code text NOT NULL,
    line_code text NOT NULL,
    station_code text NOT NULL,
    operator_name text NOT NULL,
    line_name text NOT NULL,
    station_name text NOT NULL,
    rail_station_id integer,
    active boolean NOT NULL,
    last_seen_at timestamptz NOT NULL,
    CONSTRAINT uq_kric_station_code UNIQUE (operator_code, line_code, station_code),
    CONSTRAINT uq_kric_station_place UNIQUE (rail_station_id),
    CONSTRAINT kric_station_codes_rail_station_id_fkey FOREIGN KEY (rail_station_id) REFERENCES rail_station_references (id) ON DELETE SET NULL
)""",
    """CREATE TABLE kric_station_mapping_registry (
    id serial PRIMARY KEY,
    catalog_json jsonb DEFAULT '[]'::jsonb NOT NULL,
    automatic_mappings_json jsonb DEFAULT '[]'::jsonb NOT NULL,
    manual_mappings_json jsonb DEFAULT '[]'::jsonb NOT NULL,
    catalog_sha256 varchar(64),
    catalog_updated_at timestamptz,
    mappings_updated_at timestamptz,
    updated_at timestamptz DEFAULT now() NOT NULL,
    CONSTRAINT ck_kric_station_mapping_registry_singleton CHECK (id = 1)
)""",
    """CREATE TABLE kric_timetable_snapshots (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    station_id bigint NOT NULL,
    day_code text NOT NULL,
    collected_at timestamptz NOT NULL,
    items_json jsonb NOT NULL,
    CONSTRAINT ck_kric_timetable_day CHECK (day_code IN ('7', '8', '9')),
    CONSTRAINT uq_kric_timetable_station_day UNIQUE (station_id, day_code),
    CONSTRAINT kric_timetable_snapshots_station_id_fkey FOREIGN KEY (station_id) REFERENCES kric_station_codes (id) ON DELETE CASCADE
)""",
    "CREATE INDEX ix_kric_timetable_collected ON kric_timetable_snapshots (collected_at)",
    """CREATE TABLE kric_timetable_attempts (
    station_id bigint NOT NULL,
    day_code varchar(1) NOT NULL,
    attempted_at timestamptz NOT NULL,
    outcome varchar(16) NOT NULL,
    provider varchar(24) DEFAULT 'kric' NOT NULL,
    provider_revision varchar(32),
    PRIMARY KEY (station_id, day_code),
    CONSTRAINT ck_kric_attempt_day CHECK (day_code IN ('7', '8', '9')),
    CONSTRAINT ck_kric_attempt_outcome CHECK (outcome IN ('pending', 'stored', 'no_data', 'error')),
    CONSTRAINT ck_rail_attempt_provider CHECK (provider IN ('kric', 'humetro')),
    CONSTRAINT kric_timetable_attempts_station_id_fkey FOREIGN KEY (station_id) REFERENCES kric_station_codes (id) ON DELETE CASCADE
)""",
    """CREATE TABLE rail_service_days (
    service_date date PRIMARY KEY,
    day_code text NOT NULL,
    verified_at timestamptz NOT NULL,
    CONSTRAINT ck_rail_service_day CHECK (day_code IN ('7', '8', '9'))
)""",
    """CREATE TABLE general_rail_query_snapshots (
    operation text NOT NULL,
    request_key text NOT NULL,
    fetched_at timestamptz NOT NULL,
    response_json jsonb NOT NULL,
    PRIMARY KEY (operation, request_key),
    CONSTRAINT ck_general_rail_operation CHECK (operation IN ('catalog', 'stations', 'timetable', 'station_guide'))
)""",
    "CREATE INDEX ix_general_rail_query_fetched ON general_rail_query_snapshots (fetched_at)",
)

#: 버스 터미널·시간표, 여객선 항구·터미널·시간표.
BUS_FERRY: tuple[str, ...] = (
    """CREATE TABLE bus_terminal_references (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    service_type varchar(20) NOT NULL,
    terminal_id varchar(120) NOT NULL,
    terminal_name varchar(200),
    city_name varchar(120),
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    latitude double precision,
    longitude double precision,
    location_source varchar(80),
    CONSTRAINT ck_bus_terminal_reference_coordinates CHECK ((latitude IS NULL AND longitude IS NULL) OR (latitude IS NOT NULL AND longitude IS NOT NULL AND latitude BETWEEN 32 AND 39.5 AND longitude BETWEEN 124 AND 132)),
    CONSTRAINT uq_bus_terminal_reference UNIQUE (source, service_type, terminal_id)
)""",
    "CREATE INDEX ix_bus_terminal_reference_coordinates ON bus_terminal_references (latitude, longitude)",
    "CREATE INDEX ix_bus_terminal_reference_last_seen ON bus_terminal_references (last_seen_at)",
    "CREATE INDEX ix_bus_terminal_reference_lookup ON bus_terminal_references (service_type, terminal_name)",
    """CREATE TABLE bus_timetable_snapshots (
    service_type text NOT NULL,
    departure_terminal_id text NOT NULL,
    arrival_terminal_id text NOT NULL,
    service_date date NOT NULL,
    bus_grade_id text NOT NULL,
    fetched_at timestamptz NOT NULL,
    response_json jsonb NOT NULL,
    PRIMARY KEY (service_type, departure_terminal_id, arrival_terminal_id, service_date, bus_grade_id),
    CONSTRAINT ck_bus_timetable_service_type CHECK (service_type IN ('express', 'intercity'))
)""",
    "CREATE INDEX ix_bus_timetable_service_date ON bus_timetable_snapshots (service_date)",
    """CREATE TABLE ferry_ports (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    port_id varchar(120) NOT NULL,
    port_name varchar(160),
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    latitude double precision,
    longitude double precision,
    location_source varchar(80),
    location_point_count integer NOT NULL,
    CONSTRAINT uq_ferry_port_source_id UNIQUE (source, port_id)
)""",
    "CREATE INDEX ix_ferry_ports_coordinates ON ferry_ports (latitude, longitude)",
    "CREATE INDEX ix_ferry_ports_last_seen ON ferry_ports (last_seen_at)",
    """CREATE TABLE ferry_terminal_references (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    terminal_id varchar(120) NOT NULL,
    terminal_name varchar(200),
    address varchar(300),
    telephone varchar(80),
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_ferry_terminal_source_id UNIQUE (source, terminal_id)
)""",
    """CREATE TABLE ferry_ship_type_references (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    ship_type_id varchar(120) NOT NULL,
    ship_type_name varchar(160),
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_ferry_ship_type_source_id UNIQUE (source, ship_type_id)
)""",
    """CREATE TABLE ferry_timetable_snapshots (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    departure_port_id varchar(120) NOT NULL,
    service_date date NOT NULL,
    collected_at timestamptz NOT NULL,
    items_json jsonb NOT NULL,
    CONSTRAINT uq_ferry_timetable_snapshot_port_date UNIQUE (source, departure_port_id, service_date)
)""",
    """CREATE INDEX ix_ferry_timetable_snapshot_lookup
    ON ferry_timetable_snapshots (source, departure_port_id, service_date)""",
    "CREATE INDEX ix_ferry_timetable_snapshot_service_date ON ferry_timetable_snapshots (service_date)",
    """CREATE TABLE ferry_reference_snapshots (
    dataset text PRIMARY KEY,
    response_json jsonb,
    last_attempt_at timestamptz NOT NULL,
    last_error text,
    CONSTRAINT ck_ferry_reference_dataset CHECK (dataset IN ('passenger_routes', 'ferry_routes', 'ferry_facilities', 'official_terminals'))
)""",
    """CREATE TABLE mobility_records (
    dataset varchar(20) NOT NULL,
    ordinal integer NOT NULL,
    collected_at timestamptz NOT NULL,
    match_key varchar(64),
    search_text text NOT NULL,
    payload json NOT NULL,
    PRIMARY KEY (dataset, ordinal)
)""",
    "CREATE INDEX ix_mobility_match ON mobility_records (dataset, match_key)",
)

#: 고속도로 휴게소·유가·음식.
REST_AREAS: tuple[str, ...] = (
    """CREATE TABLE rest_area_references (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    identity_key varchar(400) NOT NULL,
    name varchar(160) NOT NULL,
    route_name varchar(160),
    direction varchar(80),
    latitude double precision,
    longitude double precision,
    has_gas_station boolean,
    has_lpg_station boolean,
    has_ev_charger boolean,
    phone_number varchar(80),
    data_reference_date varchar(40),
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_rest_area_reference_identity UNIQUE (source, identity_key)
)""",
    "CREATE INDEX ix_rest_area_reference_coordinates ON rest_area_references (latitude, longitude)",
    "CREATE INDEX ix_rest_area_reference_last_seen ON rest_area_references (last_seen_at)",
    "CREATE INDEX ix_rest_area_reference_route ON rest_area_references (route_name, direction)",
    """CREATE TABLE rest_area_codes (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    std_rest_code varchar(20) NOT NULL,
    name varchar(160) NOT NULL,
    facility_class varchar(20),
    direction varchar(10),
    route_code varchar(20),
    route_name varchar(160),
    service_area_code varchar(20),
    address varchar(300),
    phone_number varchar(80),
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_rest_area_code UNIQUE (source, std_rest_code)
)""",
    "CREATE INDEX ix_rest_area_codes_last_seen ON rest_area_codes (last_seen_at)",
    """CREATE TABLE rest_area_fuel_prices (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    service_area_code varchar(40) NOT NULL,
    service_area_code2 varchar(40),
    service_area_name varchar(160),
    route_code varchar(40),
    route_name varchar(160),
    direction varchar(80),
    oil_company varchar(80),
    has_lpg boolean,
    phone_number varchar(80),
    address varchar(300),
    gasoline_price integer,
    diesel_price integer,
    lpg_price integer,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_rest_area_fuel_price_code UNIQUE (source, service_area_code)
)""",
    "CREATE INDEX ix_rest_area_fuel_prices_last_seen ON rest_area_fuel_prices (last_seen_at)",
    """CREATE TABLE rest_area_food_menus (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    std_rest_code varchar(20) NOT NULL,
    seq varchar(20) NOT NULL,
    food_name varchar(200) NOT NULL,
    price integer,
    is_best boolean,
    is_premium boolean,
    is_recommended boolean,
    season varchar(20),
    app_listed boolean,
    menu_updated_on date,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_rest_area_food_menu UNIQUE (source, std_rest_code, seq)
)""",
    "CREATE INDEX ix_rest_area_food_menus_code ON rest_area_food_menus (std_rest_code)",
    "CREATE INDEX ix_rest_area_food_menus_last_seen ON rest_area_food_menus (last_seen_at)",
    """CREATE TABLE rest_area_menu_picks (
    std_rest_code varchar(20) PRIMARY KEY,
    menus jsonb NOT NULL,
    completed_month date,
    claim_month date,
    claimed_at timestamptz NOT NULL
)""",
)

#: 주유소·유가 이력·최신 가격·통계·수동 새로고침. 갱신이 잦은 표만 fillfactor·autovacuum을 따로 둔다.
FUEL: tuple[str, ...] = (
    """CREATE TABLE fuel_stations (
    id serial PRIMARY KEY,
    source varchar(40) NOT NULL,
    identity_key varchar(300) NOT NULL,
    source_station_id varchar(80),
    name varchar(200) NOT NULL,
    brand_code varchar(20),
    brand_name varchar(120),
    phone varchar(40),
    address varchar(300),
    business_number varchar(40),
    cb_code varchar(40),
    station_type varchar(20),
    query_level varchar(20) NOT NULL,
    sido_value varchar(40) NOT NULL,
    sido_name varchar(80) NOT NULL,
    sigungu_value varchar(80) NOT NULL,
    sigungu_name varchar(120) NOT NULL,
    dong_value varchar(80),
    dong_name varchar(120),
    katec_x double precision,
    katec_y double precision,
    longitude double precision,
    latitude double precision,
    source_kinds jsonb NOT NULL,
    is_illegal boolean,
    is_self boolean,
    is_24h boolean,
    is_kpetro boolean,
    is_electronic boolean,
    is_good boolean,
    is_good_strong boolean,
    is_region_franchise boolean,
    has_carwash boolean,
    has_maintenance boolean,
    has_cvs boolean,
    cs_yn boolean,
    discount_info text,
    save_event_info text,
    representative_event_info text,
    on_event_info text,
    other_business_info text,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    raw_item_json jsonb,
    CONSTRAINT uq_fuel_station_identity UNIQUE (source, identity_key)
)""",
    "CREATE INDEX ix_fuel_stations_last_seen ON fuel_stations (last_seen_at)",
    """CREATE INDEX ix_fuel_stations_map_coordinates
    ON fuel_stations (longitude, latitude)
    WHERE longitude BETWEEN -180 AND 180 AND latitude BETWEEN -90 AND 90""",
    "CREATE INDEX ix_fuel_stations_region ON fuel_stations (sido_value, sigungu_value)",
    "CREATE INDEX ix_fuel_stations_seen_id ON fuel_stations (last_seen_at DESC, id DESC)",
    """CREATE TABLE fuel_price_snapshots (
    id serial PRIMARY KEY,
    collection_run_id integer,
    fuel_station_id integer NOT NULL,
    source varchar(40) NOT NULL,
    product_code varchar(20) NOT NULL,
    price numeric(10,2),
    provider_updated_at timestamptz,
    observed_at timestamptz NOT NULL,
    collected_at timestamptz NOT NULL,
    CONSTRAINT ck_fuel_price_nonnegative CHECK (price IS NULL OR price >= 0),
    CONSTRAINT uq_fuel_price_snapshot UNIQUE (fuel_station_id, source, product_code, observed_at),
    CONSTRAINT fuel_price_snapshots_fuel_station_id_fkey FOREIGN KEY (fuel_station_id) REFERENCES fuel_stations (id) ON DELETE CASCADE
) WITH (autovacuum_vacuum_scale_factor=0.02, autovacuum_vacuum_insert_scale_factor=0.02, autovacuum_analyze_scale_factor=0.02)""",
    "CREATE INDEX ix_fuel_prices_station_observed ON fuel_price_snapshots (fuel_station_id, observed_at)",
    """CREATE INDEX ix_fuel_prices_statistics_priced
    ON fuel_price_snapshots (collected_at, product_code, fuel_station_id)
    INCLUDE (price, observed_at)
    WHERE price IS NOT NULL""",
    """CREATE TABLE fuel_latest_prices (
    fuel_station_id integer NOT NULL,
    product_code varchar(20) NOT NULL,
    snapshot_id integer NOT NULL,
    price numeric(10,2),
    provider_updated_at timestamptz,
    observed_at timestamptz NOT NULL,
    collected_at timestamptz NOT NULL,
    PRIMARY KEY (fuel_station_id, product_code),
    CONSTRAINT fuel_latest_prices_fuel_station_id_fkey FOREIGN KEY (fuel_station_id) REFERENCES fuel_stations (id) ON DELETE CASCADE
) WITH (fillfactor=50)""",
    """CREATE TABLE fuel_refresh_prices (
    fuel_station_id integer NOT NULL,
    product_code varchar(20) NOT NULL,
    price numeric(10,2) NOT NULL,
    observed_at timestamptz NOT NULL,
    checked_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY (fuel_station_id, product_code),
    CONSTRAINT fuel_refresh_prices_fuel_station_id_fkey FOREIGN KEY (fuel_station_id) REFERENCES fuel_stations (id) ON DELETE CASCADE
)""",
    "CREATE INDEX ix_fuel_refresh_prices_expires_at ON fuel_refresh_prices (expires_at)",
    """CREATE TABLE fuel_refresh_station_gates (
    fuel_station_id integer PRIMARY KEY,
    allowed_at timestamptz NOT NULL,
    CONSTRAINT fuel_refresh_station_gates_fuel_station_id_fkey FOREIGN KEY (fuel_station_id) REFERENCES fuel_stations (id) ON DELETE CASCADE
)""",
    """CREATE TABLE fuel_refresh_budget (
    id integer PRIMARY KEY,
    day date NOT NULL,
    used integer NOT NULL,
    lease_id varchar(32),
    lease_until timestamptz
)""",
    """CREATE TABLE fuel_statistics_states (
    source varchar(40) PRIMARY KEY,
    generated_at timestamptz NOT NULL,
    day date NOT NULL
)""",
    """CREATE TABLE fuel_statistics_daily (
    source varchar(40) NOT NULL,
    scope varchar(24) NOT NULL,
    scope_key varchar(512) NOT NULL,
    product_code varchar(20) NOT NULL,
    day date NOT NULL,
    generated_at timestamptz NOT NULL,
    label varchar(300) NOT NULL,
    metrics_json jsonb NOT NULL,
    PRIMARY KEY (source, scope, scope_key, product_code, day)
)""",
    "CREATE INDEX ix_fuel_statistics_daily_current ON fuel_statistics_daily (source, scope, day, product_code)",
    """CREATE TABLE fuel_statistics_history (
    source varchar(40) NOT NULL,
    scope varchar(24) NOT NULL,
    scope_key varchar(512) NOT NULL,
    product_code varchar(20) NOT NULL,
    day date NOT NULL,
    generated_at timestamptz NOT NULL,
    label varchar(300) NOT NULL,
    average_price numeric(10,2) NOT NULL,
    minimum_price numeric(10,2),
    maximum_price numeric(10,2),
    station_count integer NOT NULL,
    PRIMARY KEY (source, scope, scope_key, product_code, day),
    CONSTRAINT ck_fuel_statistics_history_values CHECK (station_count > 0 AND average_price > 0)
)""",
    "CREATE INDEX ix_fuel_statistics_history_day ON fuel_statistics_history (source, day)",
    """CREATE TABLE fuel_statistics_points (
    source varchar(40) NOT NULL,
    station_key varchar(80) NOT NULL,
    product_code varchar(20) NOT NULL,
    generated_at timestamptz NOT NULL,
    name varchar(200) NOT NULL,
    address varchar(300),
    brand_name varchar(120),
    longitude double precision,
    latitude double precision,
    price numeric(10,2) NOT NULL,
    fuel_station_id integer GENERATED ALWAYS AS (
        CASE WHEN source = 'opinet_browser' AND length(station_key) BETWEEN 1 AND 9
             AND trim(station_key, '0123456789') = '' THEN CAST(station_key AS INTEGER) END
    ) STORED,
    PRIMARY KEY (source, generated_at, product_code, station_key)
)""",
    "CREATE INDEX ix_fuel_statistics_points_bbox ON fuel_statistics_points (longitude, latitude)",
    """CREATE TABLE fuel_region_summaries (
    source text NOT NULL,
    generated_at timestamptz NOT NULL,
    scope text NOT NULL,
    region_key text NOT NULL,
    product_code text NOT NULL,
    label text NOT NULL,
    longitude double precision,
    latitude double precision,
    average_price numeric(12,4) NOT NULL,
    station_count integer NOT NULL,
    metrics_json jsonb NOT NULL,
    PRIMARY KEY (source, generated_at, scope, region_key, product_code),
    CONSTRAINT ck_fuel_region_scope CHECK (scope IN ('sido', 'sigungu')),
    CONSTRAINT ck_fuel_region_values CHECK (station_count > 0 AND average_price > 0)
)""",
)

#: 고속도로 소통·돌발. 소통 관측 이력(`highway_traffic_snapshots`)은 아래 `_PARTITIONS`가 분할을 붙인다.
HIGHWAY: tuple[str, ...] = (
    """CREATE TABLE highway_traffic_snapshots (
    id serial,
    collection_run_id integer,
    source varchar(40) NOT NULL,
    identity_key varchar(240) NOT NULL,
    observed_at timestamptz NOT NULL,
    collected_at timestamptz NOT NULL,
    route_no varchar(40),
    route_name varchar(120),
    conzone_id varchar(80),
    conzone_name varchar(160),
    direction varchar(20),
    speed double precision,
    free_flow_speed double precision,
    congestion_level varchar(20),
    CONSTRAINT uq_highway_traffic_snapshot UNIQUE (source, observed_at, identity_key)
) PARTITION BY RANGE (observed_at)""",
    """CREATE INDEX ix_highway_traffic_statistics_observed
    ON highway_traffic_snapshots (observed_at, route_no, direction)
    INCLUDE (speed, free_flow_speed)""",
    """CREATE INDEX ix_highway_traffic_statistics_route_observed
    ON highway_traffic_snapshots (route_no, observed_at, direction)
    INCLUDE (speed, free_flow_speed)""",
    """CREATE TABLE highway_traffic_current (
    source varchar(40) NOT NULL,
    scope_key varchar(64) NOT NULL,
    identity_key varchar(240) NOT NULL,
    snapshot_id integer,
    snapshot_order integer NOT NULL,
    observed_at timestamptz NOT NULL,
    collected_at timestamptz NOT NULL,
    route_no varchar(40),
    route_name varchar(120),
    conzone_id varchar(80),
    conzone_name varchar(160),
    direction varchar(20),
    speed double precision,
    free_flow_speed double precision,
    congestion_level varchar(20),
    carried boolean DEFAULT false NOT NULL,
    PRIMARY KEY (source, scope_key, identity_key)
) WITH (fillfactor=70)""",
    """CREATE TABLE highway_traffic_current_states (
    source varchar(40) NOT NULL,
    scope_key varchar(64) NOT NULL,
    generation varchar(36) NOT NULL,
    attempt_started_at timestamptz NOT NULL,
    attempt_order integer NOT NULL,
    confirmed_at timestamptz NOT NULL,
    member_count integer NOT NULL,
    PRIMARY KEY (source, scope_key)
)""",
    """CREATE TABLE highway_traffic_five_minute_statistics (
    id serial PRIMARY KEY,
    bucket_start timestamptz NOT NULL,
    route_no_key varchar(40) DEFAULT '' NOT NULL,
    direction_key varchar(20) DEFAULT '' NOT NULL,
    observations bigint NOT NULL,
    speed_observations bigint NOT NULL,
    speed_sum double precision,
    minimum_speed double precision,
    maximum_speed double precision,
    free_flow_speed_observations bigint NOT NULL,
    free_flow_speed_sum double precision,
    latest_observed_at timestamptz,
    CONSTRAINT uq_highway_traffic_five_minute_statistics UNIQUE (bucket_start, route_no_key, direction_key)
)""",
    """CREATE TABLE highway_incident_snapshots (
    id serial PRIMARY KEY,
    collection_run_id integer,
    source varchar(40) NOT NULL,
    identity_key varchar(240) NOT NULL,
    observed_at timestamptz NOT NULL,
    collected_at timestamptz NOT NULL,
    occurred_date varchar(20),
    occurred_time varchar(20),
    incident_type varchar(120),
    incident_type_code varchar(40),
    direction varchar(120),
    message text,
    point_name varchar(160),
    route_no varchar(40),
    route_name varchar(120),
    process_status varchar(120),
    process_status_code varchar(40),
    latitude double precision,
    longitude double precision,
    congestion_length double precision,
    series_no integer,
    raw_item_json jsonb,
    CONSTRAINT uq_highway_incident_snapshot UNIQUE (source, identity_key, observed_at)
)""",
    "CREATE INDEX ix_highway_incidents_collected_at ON highway_incident_snapshots (collected_at)",
    "CREATE INDEX ix_highway_incidents_route_observed ON highway_incident_snapshots (route_no, observed_at)",
    "CREATE INDEX ix_highway_incidents_statistics_observed ON highway_incident_snapshots (observed_at, route_no)",
    """CREATE TABLE highway_incidents (
    source varchar(40) NOT NULL,
    identity_key varchar(240) NOT NULL,
    route_no varchar(40),
    latest_snapshot_id integer NOT NULL,
    first_seen_at timestamptz NOT NULL,
    last_seen_at timestamptz NOT NULL,
    PRIMARY KEY (source, identity_key)
)""",
    "CREATE INDEX ix_highway_incidents_last_seen_at ON highway_incidents (last_seen_at)",
)

#: 서비스 내보내기의 세대·본문 조각·입력 revision.
EXPORTS: tuple[str, ...] = (
    """CREATE TABLE reference_export_states (
    kind varchar(40) NOT NULL,
    scope_key varchar(80) NOT NULL,
    generation varchar(36) NOT NULL,
    attempt_order integer NOT NULL,
    confirmed_at timestamptz NOT NULL,
    member_ids jsonb NOT NULL,
    proof jsonb NOT NULL,
    last_attempt_at timestamptz NOT NULL,
    last_error varchar(120),
    PRIMARY KEY (kind, scope_key)
)""",
    """CREATE TABLE reference_export_input_revisions (
    component varchar(40) PRIMARY KEY,
    epoch varchar(36) NOT NULL,
    revision bigint DEFAULT '0'::bigint NOT NULL
)""",
    """CREATE TABLE reference_export_revision_memos (
    memo_key varchar(64) PRIMARY KEY,
    kind varchar(40) NOT NULL,
    revision varchar(64) NOT NULL,
    created_at timestamptz NOT NULL
)""",
    """CREATE INDEX ix_reference_export_revision_memos_kind_created
    ON reference_export_revision_memos (kind, created_at)""",
    """CREATE TABLE reference_export_artifacts (
    id varchar(36) PRIMARY KEY,
    kind varchar(40) NOT NULL,
    scope_key varchar(64) NOT NULL,
    input_revision varchar(64) NOT NULL,
    source_collected_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL,
    item_count integer NOT NULL,
    byte_count integer NOT NULL,
    content_digest varchar(64) NOT NULL,
    CONSTRAINT ck_reference_artifact_bytes CHECK (byte_count > 0 AND byte_count <= 16777216),
    CONSTRAINT ck_reference_artifact_count CHECK (item_count > 0 AND item_count <= 20000),
    CONSTRAINT uq_reference_artifact_input UNIQUE (kind, scope_key, input_revision)
)""",
    """CREATE TABLE reference_export_artifact_heads (
    kind varchar(40) NOT NULL,
    scope_key varchar(64) NOT NULL,
    artifact_id varchar(36) NOT NULL,
    PRIMARY KEY (kind, scope_key),
    CONSTRAINT reference_export_artifact_heads_artifact_id_fkey FOREIGN KEY (artifact_id) REFERENCES reference_export_artifacts (id) ON DELETE RESTRICT
)""",
    "CREATE INDEX ix_reference_export_artifact_heads_artifact_id ON reference_export_artifact_heads (artifact_id)",
    """CREATE TABLE reference_export_artifact_items (
    artifact_id varchar(36) NOT NULL,
    ordinal integer NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (artifact_id, ordinal),
    CONSTRAINT ck_reference_artifact_ordinal CHECK (ordinal > 0),
    CONSTRAINT reference_export_artifact_items_artifact_id_fkey FOREIGN KEY (artifact_id) REFERENCES reference_export_artifacts (id) ON DELETE CASCADE
)""",
    """CREATE TABLE service_export_snapshots (
    id varchar(36) PRIMARY KEY,
    kind varchar(40) NOT NULL,
    scope_key varchar(64) NOT NULL,
    generation varchar(36) NOT NULL,
    source_collected_at timestamptz NOT NULL,
    created_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    item_count integer NOT NULL,
    content_digest varchar(64) NOT NULL,
    artifact_id varchar(36),
    CONSTRAINT uq_service_export_snapshot_generation UNIQUE (kind, scope_key, generation),
    CONSTRAINT fk_service_export_snapshot_artifact FOREIGN KEY (artifact_id) REFERENCES reference_export_artifacts (id) ON DELETE RESTRICT
)""",
    "CREATE INDEX ix_service_export_snapshot_expires ON service_export_snapshots (expires_at)",
    """CREATE INDEX ix_service_export_snapshot_generation
    ON service_export_snapshots (kind, scope_key, generation, expires_at)""",
    "CREATE INDEX ix_service_export_snapshots_artifact_id ON service_export_snapshots (artifact_id)",
    """CREATE TABLE service_export_snapshot_items (
    snapshot_id varchar(36) NOT NULL,
    ordinal integer NOT NULL,
    payload jsonb NOT NULL,
    PRIMARY KEY (snapshot_id, ordinal),
    CONSTRAINT service_export_snapshot_items_snapshot_id_fkey FOREIGN KEY (snapshot_id) REFERENCES service_export_snapshots (id) ON DELETE CASCADE
)""",
)

#: 관리 화면 설정과 로그인·설정 변경 기록.
ADMIN: tuple[str, ...] = (
    """CREATE TABLE admin_auth_events (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL,
    event_type varchar(16) NOT NULL,
    outcome varchar(16) NOT NULL,
    username varchar(128),
    reason varchar(64),
    client varchar(128),
    CONSTRAINT ck_admin_auth_events_outcome CHECK (outcome IN ('success', 'failure')),
    CONSTRAINT ck_admin_auth_events_type CHECK (event_type IN ('login', 'logout'))
)""",
    "CREATE INDEX ix_admin_auth_events_at ON admin_auth_events (at)",
    """CREATE TABLE runtime_settings (
    key varchar(64) PRIMARY KEY,
    ciphertext text NOT NULL,
    updated_at timestamptz NOT NULL,
    updated_by varchar(200),
    hint varchar(8),
    CONSTRAINT ck_runtime_settings_ciphertext CHECK (ciphertext LIKE 'gAAAAA%')
)""",
    """CREATE TABLE runtime_setting_audits (
    id bigint GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL,
    actor varchar(200),
    action varchar(40) NOT NULL,
    payload jsonb NOT NULL
)""",
)

#: 설치된 common의 `ledger_upgrade_sql`·`store_upgrade_sql`(설정 `app.core.ops_console.LEDGER`) 출력이다. 손으로 고치지 않는다.
#: `tests/test_ops_console.py`가 생성기 출력과 같은지 본다.
OPS_CONSOLE: tuple[str, ...] = (
    """CREATE TABLE ops_console.ops_event (
  seq        bigint      PRIMARY KEY,
  topic      text        NOT NULL,
  key        text        NOT NULL,
  kind       text        NOT NULL,
  data       jsonb       NOT NULL,
  data_ref   text        NULL,
  dedupe_key text        NULL,
  created_at timestamptz NOT NULL,
  CONSTRAINT ops_event_dedupe_key_key UNIQUE (dedupe_key),
  CONSTRAINT ops_event_data_size CHECK (octet_length(data::text) <= 65536)
)""",
    "CREATE INDEX ops_event_topic_seq_idx ON ops_console.ops_event (topic, seq)",
    "CREATE SEQUENCE ops_console.ops_event_seq AS bigint MINVALUE 1 START 1 CACHE 1 NO CYCLE",
    """CREATE TABLE ops_console.ops_event_watermark (
  id             smallint PRIMARY KEY CHECK (id = 1),
  purged_through bigint   NOT NULL CHECK (purged_through >= 0),
  ledger_id      uuid     NOT NULL
)""",
    "INSERT INTO ops_console.ops_event_watermark (id, purged_through, ledger_id) VALUES (1, 0, gen_random_uuid())",
    """CREATE TABLE ops_console.ops_event_pending (
  txid       bigint NOT NULL,
  ord        bigint GENERATED ALWAYS AS IDENTITY,
  topic      text   NOT NULL,
  key        text   NOT NULL,
  kind       text   NOT NULL,
  data       jsonb  NOT NULL,
  data_ref   text   NULL,
  dedupe_key text   NULL,
  PRIMARY KEY (txid, ord)
) WITH (autovacuum_vacuum_scale_factor = 0.0, autovacuum_vacuum_threshold = 500, autovacuum_vacuum_cost_limit = 2000, autovacuum_vacuum_cost_delay = 0)""",
    """CREATE TABLE ops_console.ops_event_txmark (
  txid          bigint   PRIMARY KEY,
  requeue_count smallint NOT NULL DEFAULT 0
) WITH (autovacuum_vacuum_scale_factor = 0.0, autovacuum_vacuum_threshold = 500, autovacuum_vacuum_cost_limit = 2000, autovacuum_vacuum_cost_delay = 0)""",
    """CREATE TABLE ops_console.ops_live_ticket_claim (
  nonce_sha256 bytea       PRIMARY KEY,
  expires_at   timestamptz NOT NULL
)""",
    "CREATE INDEX ops_live_ticket_claim_expires_idx ON ops_console.ops_live_ticket_claim (expires_at)",
    """CREATE TABLE ops_console.ops_bridge_state (
  id                 smallint    PRIMARY KEY CHECK (id = 1),
  epoch              bigint      NOT NULL DEFAULT 0,
  leader             text        NULL,
  runs_updated_after double precision NULL,
  updated_at         timestamptz NOT NULL DEFAULT now()
)""",
    "INSERT INTO ops_console.ops_bridge_state (id) VALUES (1)",
    """CREATE TABLE ops_console.ops_bridge_run (
  run_id      text             PRIMARY KEY,
  job_key     text             NOT NULL,
  status      text             NOT NULL,
  update_time double precision NULL,
  log_cursor  text             NULL,
  finished    boolean          NOT NULL DEFAULT false,
  updated_at  timestamptz      NOT NULL DEFAULT now()
)""",
    "CREATE INDEX ops_bridge_run_open_idx ON ops_console.ops_bridge_run (run_id) WHERE NOT finished",
    """CREATE FUNCTION ops_console.emit_event(
  p_topic text, p_key text, p_kind text, p_data jsonb,
  p_dedupe_key text DEFAULT NULL, p_data_ref text DEFAULT NULL
) RETURNS void LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
DECLARE
  v_txid bigint := pg_catalog.pg_current_xact_id()::text::bigint;
  v_bytes integer;
  v_data jsonb := p_data;
BEGIN
  IF p_topic IS NULL OR p_key IS NULL OR p_kind IS NULL OR p_data IS NULL THEN
    RAISE EXCEPTION 'emit_event: topic·key·kind·data는 null일 수 없습니다'
      USING ERRCODE = 'null_value_not_allowed';
  END IF;
  v_bytes := pg_catalog.octet_length(p_data::text);
  IF v_bytes > 65536 THEN
    v_data := pg_catalog.jsonb_build_object('truncated', true, 'bytes', v_bytes);
  END IF;
  INSERT INTO ops_console.ops_event_pending (txid, topic, key, kind, data, data_ref, dedupe_key)
  VALUES (v_txid, p_topic, p_key, p_kind, v_data, p_data_ref, p_dedupe_key);
  INSERT INTO ops_console.ops_event_txmark (txid) VALUES (v_txid) ON CONFLICT (txid) DO NOTHING;
END
$fn$""",
    """CREATE FUNCTION ops_console.ops_event_apply() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
DECLARE
  v_constraint text;
  r record;
BEGIN
  -- 두 번 자신을 deferred 줄 맨 뒤로 미룬다: 한 번만 미루는 다른 deferred trigger가 먼저 끝난다.
  IF NEW.requeue_count < 2 THEN
    UPDATE ops_console.ops_event_txmark SET requeue_count = requeue_count + 1 WHERE txid = NEW.txid;
    RETURN NULL;
  END IF;
  PERFORM pg_catalog.set_config('lock_timeout', '30s', true);
  PERFORM pg_catalog.set_config('synchronous_commit', 'on', true);
  PERFORM pg_catalog.pg_advisory_xact_lock(1263817810, 1);
  IF pg_catalog.current_setting('transaction_isolation') = 'read committed' THEN
    INSERT INTO ops_console.ops_event (seq, topic, key, kind, data, data_ref, dedupe_key, created_at)
    SELECT pg_catalog.nextval('ops_console.ops_event_seq'), q.topic, q.key, q.kind, q.data, q.data_ref,
           q.dedupe_key, pg_catalog.clock_timestamp()
    FROM (SELECT p.topic, p.key, p.kind, p.data, p.data_ref, p.dedupe_key
          FROM ops_console.ops_event_pending p WHERE p.txid = NEW.txid ORDER BY p.ord) q
    ON CONFLICT (dedupe_key) DO NOTHING;
  ELSE
    BEGIN
      INSERT INTO ops_console.ops_event (seq, topic, key, kind, data, data_ref, dedupe_key, created_at)
      SELECT pg_catalog.nextval('ops_console.ops_event_seq'), q.topic, q.key, q.kind, q.data, q.data_ref,
             q.dedupe_key, pg_catalog.clock_timestamp()
      FROM (SELECT p.topic, p.key, p.kind, p.data, p.data_ref, p.dedupe_key
            FROM ops_console.ops_event_pending p
            WHERE p.txid = NEW.txid
              AND (p.dedupe_key IS NULL OR NOT EXISTS (
                     SELECT 1 FROM ops_console.ops_event e WHERE e.dedupe_key = p.dedupe_key))
            ORDER BY p.ord) q;
    EXCEPTION WHEN unique_violation THEN
      GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
      IF v_constraint IS DISTINCT FROM 'ops_event_dedupe_key_key' THEN
        RAISE;
      END IF;
      -- 드문 fallback: 내 snapshot에 안 보이는 commit된 충돌. 행 단위로 다시 넣는다.
      FOR r IN SELECT p.topic, p.key, p.kind, p.data, p.data_ref, p.dedupe_key
               FROM ops_console.ops_event_pending p WHERE p.txid = NEW.txid ORDER BY p.ord LOOP
        BEGIN
          INSERT INTO ops_console.ops_event (seq, topic, key, kind, data, data_ref, dedupe_key, created_at)
          VALUES (pg_catalog.nextval('ops_console.ops_event_seq'), r.topic, r.key, r.kind, r.data,
                  r.data_ref, r.dedupe_key, pg_catalog.clock_timestamp());
        EXCEPTION WHEN unique_violation THEN
          GET STACKED DIAGNOSTICS v_constraint = CONSTRAINT_NAME;
          IF v_constraint IS DISTINCT FROM 'ops_event_dedupe_key_key' THEN
            RAISE;
          END IF;
        END;
      END LOOP;
    END;
  END IF;
  DELETE FROM ops_console.ops_event_pending WHERE txid = NEW.txid;
  DELETE FROM ops_console.ops_event_txmark WHERE txid = NEW.txid;
  RETURN NULL;
END
$fn$""",
    """CREATE CONSTRAINT TRIGGER ops_event_txmark_apply
  AFTER INSERT OR UPDATE ON ops_console.ops_event_txmark
  DEFERRABLE INITIALLY DEFERRED
  FOR EACH ROW EXECUTE FUNCTION ops_console.ops_event_apply()""",
    """CREATE FUNCTION ops_console.ops_event_advance_watermark(p_keep interval) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
DECLARE
  v_w bigint;
  v_now bigint;
BEGIN
  -- 보존 하한 1시간: runtime 역할이 음수·0 보존으로 원장 전체를 지우지 못하게 한다.
  SELECT pg_catalog.max(seq) INTO v_w FROM ops_console.ops_event
  WHERE created_at < pg_catalog.now() - GREATEST(p_keep, interval '1 hour');
  UPDATE ops_console.ops_event_watermark
     SET purged_through = GREATEST(purged_through, COALESCE(v_w, 0))
   WHERE id = 1
  RETURNING purged_through INTO v_now;
  RETURN v_now;
END
$fn$""",
    """CREATE FUNCTION ops_console.ops_event_delete_purged(p_batch integer) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $fn$
DECLARE
  v_n integer;
BEGIN
  DELETE FROM ops_console.ops_event WHERE seq IN (
    SELECT e.seq FROM ops_console.ops_event e
    WHERE e.seq <= (SELECT w.purged_through FROM ops_console.ops_event_watermark w WHERE w.id = 1)
    ORDER BY e.seq LIMIT GREATEST(p_batch, 1));
  GET DIAGNOSTICS v_n = ROW_COUNT;
  RETURN v_n;
END
$fn$""",
    "REVOKE ALL ON TABLE ops_console.ops_event FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_event_watermark FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_event_pending FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_event_txmark FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_live_ticket_claim FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_bridge_state FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_bridge_run FROM PUBLIC",
    "REVOKE ALL ON SEQUENCE ops_console.ops_event_seq FROM PUBLIC",
    "REVOKE ALL ON FUNCTION ops_console.emit_event(text, text, text, jsonb, text, text) FROM PUBLIC",
    "REVOKE ALL ON FUNCTION ops_console.ops_event_apply() FROM PUBLIC",
    "REVOKE ALL ON FUNCTION ops_console.ops_event_advance_watermark(interval) FROM PUBLIC",
    "REVOKE ALL ON FUNCTION ops_console.ops_event_delete_purged(integer) FROM PUBLIC",
    """CREATE TABLE ops_console.ops_action (
  id                  bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  actor               text        NOT NULL,
  action_id           uuid        NOT NULL,
  action              text        NOT NULL,
  target_kind         text        NOT NULL,
  target_id           text        NOT NULL,
  tier                smallint    NOT NULL CHECK (tier BETWEEN 0 AND 3),
  reason              text        NULL,
  params              jsonb       NOT NULL DEFAULT '{}'::jsonb,
  dry_run             boolean     NOT NULL DEFAULT false,
  request_fingerprint text        NOT NULL,
  request_id          text        NULL,
  state               text        NOT NULL CHECK (state IN ('in_progress', 'done')),
  result              text        NULL
                      CHECK (result IN ('accepted', 'unchanged', 'blocked', 'unknown')),
  http_status         smallint    NULL,
  effect              jsonb       NULL,
  reason_code         text        NULL,
  lease_until         timestamptz NULL,
  attempt             smallint    NOT NULL DEFAULT 1 CHECK (attempt >= 1),
  attempt_token       uuid        NULL,
  recovered_request_id text       NULL,
  resolved_by         text        NULL
                      CONSTRAINT ops_action_resolved_by_check
                      CHECK (resolved_by IN ('requery', 'operator')),
  resolved_request_id text        NULL,
  resolution_actor    text        NULL,
  resolution_reason   text        NULL,
  created_at          timestamptz NOT NULL DEFAULT now(),
  updated_at          timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT ops_action_actor_key UNIQUE (actor, action_id),
  CONSTRAINT ops_action_done_has_result CHECK (state <> 'done' OR result IS NOT NULL),
  CONSTRAINT ops_action_in_progress_shape CHECK (
    state <> 'in_progress'
    OR (result IS NULL AND lease_until IS NOT NULL AND attempt_token IS NOT NULL)),
  CONSTRAINT ops_action_http_status CHECK (http_status IS NULL OR http_status BETWEEN 200 AND 599),
  CONSTRAINT ops_action_operator_resolution CHECK (
    (resolved_by IS NOT DISTINCT FROM 'operator') = (resolution_actor IS NOT NULL)
    AND (resolution_reason IS NULL OR resolved_by = 'operator'))
)""",
    "CREATE INDEX ops_action_created_idx ON ops_console.ops_action (created_at)",
    "CREATE INDEX ops_action_target_idx ON ops_console.ops_action (target_kind, target_id, created_at DESC, id DESC)",
    """CREATE OR REPLACE FUNCTION ops_console.ops_action_guard() RETURNS trigger LANGUAGE plpgsql
SET search_path = pg_catalog, pg_temp AS $fn$
BEGIN
  IF TG_OP = 'DELETE' THEN
    -- 첫 시도의 진행 중 거절만(lease 안 — 만료된 시도는 효과가 있었을 수 있다)
    IF OLD.state = 'in_progress' AND OLD.attempt = 1 AND OLD.lease_until >= pg_catalog.now() THEN
      RETURN OLD;
    END IF;
    IF OLD.state = 'done' AND ((false) OR pg_catalog.pg_has_role(
         current_user, (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID),
         'MEMBER')) THEN
      RETURN OLD;  -- 보존 삭제(purge_older_than)는 정비 역할만
    END IF;
    RAISE EXCEPTION 'ops_action: 완료된 감사 행은 지울 수 없다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 확정 표시(재조회·운영자)는 unknown → 확정 전이에서만 붙는다(위조·떼기 금지).
  IF (NEW.resolved_by IS DISTINCT FROM OLD.resolved_by
      OR NEW.resolved_request_id IS DISTINCT FROM OLD.resolved_request_id
      OR NEW.resolution_actor IS DISTINCT FROM OLD.resolution_actor
      OR NEW.resolution_reason IS DISTINCT FROM OLD.resolution_reason)
     AND NOT (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done'
              AND NEW.result IS DISTINCT FROM 'unknown'
              AND NEW.resolved_by IN ('requery', 'operator')) THEN
    RAISE EXCEPTION 'ops_action: 확정 표시는 unknown 확정에서만 바꿀 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 정비 역할(표 소유자 아님)은 purge 전 lease 만료 시도를 unknown(202)으로 확정하는 것만 한다.
  IF (false) AND NOT pg_catalog.pg_has_role(current_user,
       (SELECT c.relowner FROM pg_catalog.pg_class c WHERE c.oid = TG_RELID), 'MEMBER') THEN
    IF OLD.state = 'in_progress' AND OLD.lease_until < pg_catalog.now()
       AND NEW.state = 'done' AND NEW.result = 'unknown' AND NEW.http_status = 202
       AND NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
       AND NEW.effect IS NOT DISTINCT FROM OLD.effect
       AND NEW.reason_code IS NOT DISTINCT FROM OLD.reason_code THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'ops_action: 정비 역할은 만료 시도의 unknown 확정만 할 수 있다'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
  -- 같은 시도 안의 전이(renew·완료·lease 만료 확정·같은 시도의 늦은 확정): 시도·토큰 고정
  IF NEW.attempt = OLD.attempt AND NEW.attempt_token IS NOT DISTINCT FROM OLD.attempt_token
     AND ((OLD.state = 'in_progress' AND NEW.state = 'done')
          OR (OLD.state = 'in_progress' AND NEW.state = 'in_progress'
              AND OLD.lease_until >= pg_catalog.now())  -- 만료된 lease는 되살리지 않는다
          OR (OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'done')) THEN
    RETURN NEW;
  END IF;
  -- recover: unknown → 새 시도(시도 +1, 새 토큰)
  IF OLD.state = 'done' AND OLD.result = 'unknown' AND NEW.state = 'in_progress'
     AND NEW.attempt = OLD.attempt + 1
     AND NEW.attempt_token IS DISTINCT FROM OLD.attempt_token THEN
    RETURN NEW;
  END IF;
  RAISE EXCEPTION 'ops_action: 허용되지 않는 상태 전이 % → %', OLD.state, NEW.state
    USING ERRCODE = 'insufficient_privilege';
END
$fn$""",
    """CREATE TRIGGER ops_action_guard BEFORE UPDATE OR DELETE ON ops_console.ops_action
  FOR EACH ROW EXECUTE FUNCTION ops_console.ops_action_guard()""",
    "CREATE INDEX ops_action_request_idx ON ops_console.ops_action (request_id) WHERE request_id IS NOT NULL",
    """CREATE TABLE ops_console.ops_log (
  log_id     text        PRIMARY KEY,
  at         timestamptz NOT NULL,
  level      text        NOT NULL
             CHECK (level IN ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')),
  logger     text        NOT NULL,
  event      text        NULL,
  message    text        NOT NULL,
  request_id text        NULL,
  run_id     text        NULL,
  actor      text        NULL,
  detail     jsonb       NOT NULL DEFAULT '{}'::jsonb
)""",
    "CREATE INDEX ops_log_at_idx ON ops_console.ops_log (at)",
    "CREATE INDEX ops_log_request_idx ON ops_console.ops_log (request_id) WHERE request_id IS NOT NULL",
    """CREATE TABLE ops_console.ops_request_log (
  request_log_id text     PRIMARY KEY,
  request_id  text        NOT NULL,
  at          timestamptz NOT NULL,
  method      text        NOT NULL,
  route       text        NOT NULL,
  status      smallint    NOT NULL,
  duration_ms integer     NOT NULL CHECK (duration_ms >= 0),
  actor       text        NULL,
  client      text        NULL,
  bytes_out   bigint      NULL,
  error_code  text        NULL
)""",
    "CREATE INDEX ops_request_log_at_idx ON ops_console.ops_request_log (at)",
    "CREATE INDEX ops_request_log_request_idx ON ops_console.ops_request_log (request_id)",
    """CREATE TABLE ops_console.ops_call_log (
  call_id     text        PRIMARY KEY,
  direction   text        NOT NULL CHECK (direction IN ('outbound', 'inbound')),
  request_id  text        NULL,
  run_id      text        NULL,
  step_key    text        NULL,
  target      text        NOT NULL,
  operation   text        NULL,
  method      text        NOT NULL,
  url         text        NOT NULL,
  status      smallint    NULL,
  result_code text        NULL,
  duration_ms integer     NOT NULL CHECK (duration_ms >= 0),
  bytes_in    bigint      NULL,
  attempt     smallint    NOT NULL DEFAULT 1,
  error_class text        NULL,
  started_at  timestamptz NOT NULL,
  ended_at    timestamptz NOT NULL
)""",
    "CREATE INDEX ops_call_log_started_idx ON ops_console.ops_call_log (started_at)",
    "CREATE INDEX ops_call_log_request_idx ON ops_console.ops_call_log (request_id) WHERE request_id IS NOT NULL",
    "CREATE INDEX ops_call_log_run_idx ON ops_console.ops_call_log (run_id, step_key) WHERE run_id IS NOT NULL",
    "REVOKE ALL ON TABLE ops_console.ops_action FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_log FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_request_log FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_call_log FROM PUBLIC",
)

#: Dagster 브리지 산출 표. common 생성기에 없어 forest가 가진다(`app/core/ops_bridge.py`).
OPS_BRIDGE: tuple[str, ...] = (
    """CREATE TABLE ops_console.ops_run_summary (
  run_id        text        PRIMARY KEY,
  job_key       text        NOT NULL,
  status        text        NOT NULL,
  trigger_kind  text        NOT NULL CHECK (trigger_kind IN ('schedule', 'sensor', 'action', 'reexecution', 'manual')),
  trigger_name  text        NULL,
  parent_run_id text        NULL,
  started_at    timestamptz NULL,
  ended_at      timestamptz NULL,
  duration_ms   bigint      NULL CHECK (duration_ms IS NULL OR duration_ms >= 0),
  signature     text        NULL,
  max_cpu_pct   double precision NULL,
  max_rss_bytes bigint      NULL,
  recorded_at   timestamptz NOT NULL DEFAULT now()
)""",
    """CREATE TABLE ops_console.ops_failure_signature (
  signature       text        PRIMARY KEY,
  components      jsonb       NOT NULL,
  job_keys        text[]      NOT NULL,
  first_seen_at   timestamptz NOT NULL,
  last_seen_at    timestamptz NOT NULL,
  count_total     bigint      NOT NULL CHECK (count_total >= 1),
  last_run_id     text        NOT NULL,
  sample_message  text        NULL,
  state           text        NOT NULL CHECK (state IN ('open', 'acked', 'resolved')),
  ack_by          text        NULL,
  ack_at          timestamptz NULL,
  ack_memo        text        NULL,
  mute_until      timestamptz NULL,
  last_alerted_at timestamptz NULL
)""",
    """CREATE TABLE ops_console.ops_failure_occurrence (
  run_id    text        PRIMARY KEY,
  signature text        NOT NULL REFERENCES ops_console.ops_failure_signature (signature) ON DELETE CASCADE,
  job_key   text        NOT NULL,
  at        timestamptz NOT NULL
)""",
    """CREATE TABLE ops_console.ops_alert_delivery (
  delivery_id     bigint      GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
  signature       text        NOT NULL REFERENCES ops_console.ops_failure_signature (signature) ON DELETE CASCADE,
  run_id          text        NOT NULL,
  channel         text        NOT NULL,
  status          text        NOT NULL CHECK (status IN ('pending', 'sent', 'failed', 'suppressed')),
  attempts        smallint    NOT NULL DEFAULT 0 CHECK (attempts >= 0),
  error_code      text        NULL,
  next_attempt_at timestamptz NULL,
  created_at      timestamptz NOT NULL DEFAULT now(),
  sent_at         timestamptz NULL,
  CONSTRAINT ops_alert_delivery_once UNIQUE (signature, run_id, channel)
)""",
    "CREATE INDEX ops_run_summary_job_ended_idx ON ops_console.ops_run_summary (job_key, ended_at DESC)",
    "CREATE INDEX ops_run_summary_recorded_idx ON ops_console.ops_run_summary (recorded_at)",
    "CREATE INDEX ops_failure_signature_last_seen_idx ON ops_console.ops_failure_signature (last_seen_at DESC)",
    "CREATE INDEX ops_failure_occurrence_signature_at_idx ON ops_console.ops_failure_occurrence (signature, at DESC)",
    "CREATE INDEX ops_failure_occurrence_at_idx ON ops_console.ops_failure_occurrence (at)",
    """CREATE INDEX ops_alert_delivery_due_idx ON ops_console.ops_alert_delivery (next_attempt_at)
  WHERE status IN ('pending', 'failed')""",
    "CREATE INDEX ops_alert_delivery_created_idx ON ops_console.ops_alert_delivery (created_at)",
    "REVOKE ALL ON TABLE ops_console.ops_run_summary FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_failure_signature FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_failure_occurrence FROM PUBLIC",
    "REVOKE ALL ON TABLE ops_console.ops_alert_delivery FROM PUBLIC",
)

#: 소통 관측 이력의 분할. 지난 관측과 앞으로 나흘은 첫 분할(`_legacy`, 하한 없음) 하나가 받고, 그 뒤 7일치 하루 분할을 미리
#: 만든다. 이후는 매일 `app.services.highway_retention`이 이어 만들고 지난 분할을 지운다. 경계는 UTC 자정이다.
_PARTITIONS = """DO $$
DECLARE
  bound timestamptz := date_trunc('day', (now() AT TIME ZONE 'UTC') + interval '4 days') AT TIME ZONE 'UTC';
  day timestamptz;
BEGIN
  CREATE TABLE highway_traffic_snapshots_legacy (LIKE highway_traffic_snapshots INCLUDING DEFAULTS);
  ALTER TABLE highway_traffic_snapshots_legacy
    ADD CONSTRAINT highway_traffic_snapshots_legacy_pkey PRIMARY KEY (id),
    ADD CONSTRAINT uq_highway_traffic_snapshot_legacy UNIQUE (source, observed_at, identity_key);
  EXECUTE 'ALTER TABLE highway_traffic_snapshots_legacy ADD CONSTRAINT ck_highway_traffic_snapshots_legacy_bound '
          'CHECK (observed_at < ' || quote_literal(bound) || '::timestamptz)';
  CREATE INDEX ix_highway_traffic_statistics_observed_legacy ON highway_traffic_snapshots_legacy
    (observed_at, route_no, direction) INCLUDE (speed, free_flow_speed);
  CREATE INDEX ix_highway_traffic_statistics_route_observed_legacy ON highway_traffic_snapshots_legacy
    (route_no, observed_at, direction) INCLUDE (speed, free_flow_speed);
  EXECUTE 'ALTER TABLE highway_traffic_snapshots ATTACH PARTITION highway_traffic_snapshots_legacy '
          'FOR VALUES FROM (MINVALUE) TO (' || quote_literal(bound) || ')';
  FOR offset_days IN 0..6 LOOP
    day := bound + offset_days * interval '1 day';
    EXECUTE 'CREATE TABLE ' || quote_ident('highway_traffic_snapshots_p' || to_char(day AT TIME ZONE 'UTC', 'YYYYMMDD'))
            || ' PARTITION OF highway_traffic_snapshots FOR VALUES FROM (' || quote_literal(day) || ') TO ('
            || quote_literal(day + interval '1 day') || ')';
  END LOOP;
END $$"""

_ADDRESS_PROVIDER_ID = "vworld-kakao-reverse-v1"

#: 기준정보 내보내기의 입력 revision. 내보내기가 해시하는 열이 바뀐 문장만 같은 transaction에서 그 입력의 revision을 올린다.
#: 이름 → (표, 보는 열, 관리자가 고친 위치의 revision도 보는지).
_COMPONENTS = {
    "bus_source": ("bus_terminal_references", "id source service_type terminal_id terminal_name city_name location_source first_seen_at last_seen_at", True),
    "ferry_source": ("ferry_ports", "id source port_id port_name location_source location_point_count first_seen_at last_seen_at", True),
    "rail_source": ("rail_station_references", "id source identity_key rail_operator_name operating_line_name station_type station_number station_name english_name lot_address road_address station_phone_number data_reference_date first_seen_at last_seen_at", False),
    "rail_codes": ("kric_station_codes", "id operator_code line_code station_code operator_name line_name station_name rail_station_id active last_seen_at", False),
    "rail_registry": ("kric_station_mapping_registry", "id catalog_sha256 automatic_mappings_json manual_mappings_json", False),
}
for _kind in ("bus_terminal", "ferry_port", "rail_station"):
    _COMPONENTS["address_" + _kind] = (
        "reverse_address_entries", "provider_id target_key coordinate_key status payload resolved_at", False)

#: 장소 지도 입력. 어떤 문장이든 그 표의 revision을 올린다(`app.services.place_map_cache.TABLES`와 같다). 수집 상태 표는 모든
#: 수집기가 쓰므로 trigger 대신 내용 digest로 본다.
_PLACES_TABLES = (
    "fuel_stations", "fuel_latest_prices", "fuel_refresh_prices", "rail_station_references", "ferry_ports",
    "bus_terminal_references", "rest_area_references", "highway_incident_snapshots", "highway_incidents",
)


def _projection(component, fields, manual):
    columns = [f't."{name}"::jsonb' if name in {"payload", "automatic_mappings_json", "manual_mappings_json"}
               else f't."{name}"' for name in fields.split()]
    if component in {"bus_source", "ferry_source", "rail_source"}:
        columns += [f"encode(pg_catalog.float8send(t.{name}), 'hex')" for name in ("latitude", "longitude")]
    if manual:
        columns.append("t.raw_item_json #>> '{_manual_location,revision}'")
    return ", ".join(columns)


def _predicate(component):
    if component.startswith("address_"):
        kind = component.removeprefix("address_")
        return (f"t.provider_id = '{_ADDRESS_PROVIDER_ID}' AND t.status IN ('ok', 'error') "
                f"AND left(t.target_key, {len(kind) + 1}) = '{kind}:'")
    if component == "rail_codes":
        return "t.active AND t.rail_station_id IS NOT NULL"
    if component == "rail_registry":
        return "t.id = 1"
    return "TRUE"


def _create_reference_revision_triggers() -> None:
    for component, (table, fields, manual) in sorted(_COMPONENTS.items()):
        projection, predicate = _projection(component, fields, manual), _predicate(component)
        old = f"SELECT {projection} FROM old_rows t WHERE {predicate}"
        new = f"SELECT {projection} FROM new_rows t WHERE {predicate}"
        function = f"kt_reference_revision_{component}"
        op.execute(f"""CREATE FUNCTION public.{function}() RETURNS trigger
            LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
            DECLARE changed boolean; affected integer;
            BEGIN
                IF TG_OP = 'INSERT' THEN
                    SELECT EXISTS(SELECT 1 FROM new_rows t WHERE {predicate}) INTO changed;
                ELSIF TG_OP = 'DELETE' THEN
                    SELECT EXISTS(SELECT 1 FROM old_rows t WHERE {predicate}) INTO changed;
                ELSIF TG_OP = 'UPDATE' THEN
                    SELECT EXISTS(({old} EXCEPT ALL {new}) UNION ALL ({new} EXCEPT ALL {old})) INTO changed;
                ELSE
                    changed := TRUE;
                END IF;
                IF changed THEN
                    UPDATE public.reference_export_input_revisions SET revision = revision + 1
                        WHERE component = '{component}';
                    GET DIAGNOSTICS affected = ROW_COUNT;
                    IF affected <> 1 THEN
                        RAISE EXCEPTION 'reference input revision component missing';
                    END IF;
                END IF;
                RETURN NULL;
            END $$""")
        for action, transition in (
            ("INSERT", "REFERENCING NEW TABLE AS new_rows"),
            ("DELETE", "REFERENCING OLD TABLE AS old_rows"),
            ("UPDATE", "REFERENCING OLD TABLE AS old_rows NEW TABLE AS new_rows"),
            ("TRUNCATE", ""),
        ):
            op.execute(f"CREATE TRIGGER {function}_{action.lower()} AFTER {action} ON public.{table} "
                       f"{transition} FOR EACH STATEMENT EXECUTE FUNCTION public.{function}()")


def _create_places_revision_triggers() -> None:
    op.execute("""CREATE FUNCTION public.kt_places_revision() RETURNS trigger
        LANGUAGE plpgsql SET search_path = pg_catalog, public AS $$
        DECLARE affected integer;
        BEGIN
            UPDATE public.reference_export_input_revisions
                SET revision = revision + 1 WHERE component = 'places.' || TG_TABLE_NAME;
            GET DIAGNOSTICS affected = ROW_COUNT;
            IF affected <> 1 THEN
                RAISE EXCEPTION 'places input revision missing';
            END IF;
            RETURN NULL;
        END $$""")
    for table in _PLACES_TABLES:
        for action in ("INSERT", "UPDATE", "DELETE", "TRUNCATE"):
            op.execute(f"CREATE TRIGGER kt_places_revision_{action.lower()} AFTER {action} "
                       f"ON public.{table} FOR EACH STATEMENT EXECUTE FUNCTION public.kt_places_revision()")


def _seed() -> None:
    """코드가 있다고 보는 행. 입력 revision 카운터와 KRIC 역 연결 저장소의 빈 행이다(`ops_console`의 두 행은 위 문장이 넣는다)."""
    components = [*sorted(_COMPONENTS), *("places." + table for table in _PLACES_TABLES)]
    op.bulk_insert(
        sa.table("reference_export_input_revisions", sa.column("component", sa.String()), sa.column("epoch", sa.String())),
        [{"component": component, "epoch": str(uuid4())} for component in components])
    op.execute("INSERT INTO kric_station_mapping_registry (id) VALUES (1)")


def upgrade() -> None:
    for group in (COLLECTION, FOREST_SOURCES, ADDRESSES, RAIL, BUS_FERRY, REST_AREAS, FUEL, HIGHWAY, EXPORTS, ADMIN):
        for statement in group:
            op.execute(statement)
    op.execute(_PARTITIONS)
    _seed()
    _create_reference_revision_triggers()
    _create_places_revision_triggers()
    op.execute("CREATE SCHEMA ops_console")
    op.execute("REVOKE ALL ON SCHEMA ops_console FROM PUBLIC")
    for statement in (*OPS_CONSOLE, *OPS_BRIDGE):
        op.execute(statement)


def downgrade() -> None:
    """빈 DB로 되돌린다. 모든 자료가 지워진다."""
    op.execute("DROP SCHEMA ops_console CASCADE")
    tables = [statement.split()[2] for group in (COLLECTION, FOREST_SOURCES, ADDRESSES, RAIL, BUS_FERRY, REST_AREAS, FUEL,
                                                 HIGHWAY, EXPORTS, ADMIN)
              for statement in group if statement.startswith("CREATE TABLE ")]
    for table in reversed(tables):
        op.drop_table(table)
    for component in sorted(_COMPONENTS):
        op.execute(f"DROP FUNCTION public.kt_reference_revision_{component}()")
    op.execute("DROP FUNCTION public.kt_places_revision()")
