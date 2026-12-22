# 데이터 모델

## 스키마 버전

- Alembic 버전은 **`0001_initial` 하나**다. 빈 PostgreSQL 18 DB에 지금 스키마 전체를 한 transaction으로 만든다. transport에서 물려받은
  76단계(0001~0075)를 합친 것이고, forest는 배포한 DB가 없었으므로 옛 DB를 올리는 경로는 없다. 옛 단계의 배경은 transport 저장소의
  같은 번호 migration에 있다. 다른 문서에 남은 0002~0075는 transport 이력을 가리킨다.
- **첫 운영 배포 전**에 스키마가 바뀌면 `0001_initial.py`를 고친다. 0002를 만들지 않는다.
- **첫 운영 배포 뒤**에는 `0001_initial.py`를 고치거나 지우지 않는다. 0002부터 새 파일을 더하고 `app/db/session.py`의 `ALEMBIC_HEAD`를
  같은 커밋에서 올린다. 큰 운영 표를 바꾸는 단계에는 잠금 상한과 `CREATE INDEX CONCURRENTLY`를 쓴다.
- 모델(`app/models.py`)에 없고 0001에만 있는 것: `ops_console` 스키마, 고속도로 이력의 분할, revision trigger와 함수, 표별
  fillfactor·autovacuum 설정. `tests/test_initial_schema.py`가 모델과의 일치(부분 인덱스 조건·INCLUDE·CHECK 식 포함), 이 설정들,
  downgrade로 빈 DB가 되는지와 다시 올라가는지를 본다. `ops_console`의 원장·저장 표는 설치된 common 생성기의 출력과 같아야 하며
  `tests/test_ops_console.py`가 비교한다.
- 0001이 넣는 행은 입력 revision 카운터 17개, `kric_station_mapping_registry`의 빈 행, `ops_console` 원장·브리지의 상태 행 하나씩이다.
- downgrade(`alembic downgrade base`)는 모든 자료를 지운다. 운영 되돌림은 백업 복원이다.

옛 76단계를 끝까지 올린 DB와 0001만 적용한 DB를 PostgreSQL 18.6에서 `pg_dump --schema-only`와 카탈로그(열 통계·저장 방식, 표
옵션·소유자·권한·주석, 함수 설정·본문)로 비교했다. 남은 차이는 의도한 세 가지다.

1. `ops_console.ops_action`의 열 순서. 옛 이력은 확정 관련 열 네 개를 나중에 끝에 붙였고, 0001은 common이 새 DB에 만드는 순서를 따른다.
2. `runtime_settings.ciphertext`의 NOT NULL 제약 이름. 옛 열 이름(`value`)이 남아 있던 것이 기본 이름으로 바뀌었다.
3. `fuel_price_snapshots`의 `CLUSTER ON` 표시. 옛 이력이 표를 한 번 다시 쓰면서 남긴 것이고, 이를 쓰는 작업이 없다.

초기 행은 `places.forest_collection_states` 카운터 하나만 뺐다. 읽는 코드가 없던 행이다.

## 기준정보 본문과 유한 handle 

`reference_export_artifacts`는 `(kind, scope_key, input_revision)` 고유키의 불변 본문 manifest다.
원천 시각·canonical SHA·항목 수·byte 수를 보존하고 `reference_export_artifact_items`가 ordinal별 JSONB를 저장한다.
현재 종류/범위의 head가 artifact 하나를 pin한다. `service_export_snapshots`는 nullable artifact FK로 본문을 가리키며
복사하지 않는다. NULL인 handle은 자기 items를 읽는다.

현재 head 또는 하나라도 남은 handle이 참조한 artifact는 GC하지 않는다. 만료 handle 정리는 기존처럼 제한하며
사용되지 않는 본문도 한 번에 하나만 정리한다. FK/key-share/skip-locked가 참조 생성과 삭제 경합을 보호한다.
이 테이블은 원천이나 영구 통계가 아닌 재생성 가능한 파생 본문이다.
[결정](../adr/016-reference-export-artifact-lifetime.md)과
[구 cursor·GC·ARM64·실제 HTTP 검산](../reports/2026-11-10-reference-artifact-improvement.md)을 따른다.

## KRIC 일반철도·KTX 역 보강

기존 `rail_station_references`의 `(source, identity_key)` 고유키를 재사용해 `kric_general_portal`과
`kric_general_portal:<공식 연결 식별자>`를 저장한다. KRIC 목록이 연결한 코레일 상세 식별자를 사용하며
기존 도시철도 파일 source와 이름으로 병합하지 않는다. `station_number`의 코레일 코드와
KRIC 도시철도 `station_code`는 별개다.
`reference_export_states`의 `rail-station/kric-general` head에 완결 membership을 별도 게시하고,
Map export는 기존 `rail-station/nationwide`와 함께 읽는다. 소스별 승인 시각·실패·코드를 보존하며
KRIC가 연결한 코레일 검증 좌표만 사용한다. 미제공 좌표는null이고 분류·연결 ID·원문은
`raw_item_json`에 보존한다.
[완결성·실패·운영 수용](../reports/2026-11-09-kric-general-rail-reference.md).
미배포 [TAGO 후보](../reports/2026-11-09-tago-general-rail-reference.md)는 사용자 지시로 대체된 이력이다.

## 수집 실행 소유권

`collection_runs.orchestrator_run_id`는 Dagster run UUID이며 nullable index를 갖는다.
`heartbeat_at`은 timezone-aware UTC `TIMESTAMPTZ`다. 기존 API DTO는 변경하지 않는다.
API 실행의 NULL 소유권은 자동 회수 대상에서 제외한다. collector의 commit/flush는 status=running과 owner를 잠가 확인하며, terminal
실행의 늦은 게시를 거절한다. metadata 유실은 5시간 heartbeat grace와 CAS로 확인한다.
기존 원천 응답·성공 부분·provider receipt는 삭제하거나 재생성하지 않는다.

## 수집 완료 유가 통계

2026-11-02 사용자가 선택한 오피넷 모집단은 이번 성공 수집분이다. `fuel_latest_prices.collected_at`과 성공 세대가 같은 양수 가격만 point·지역·일별 통계로 발행한다. 이전 가격 원본과 지난 영구 요약은 유지한다. 같은 공개 세대의 구 모집단은 기존 원천 잠금·세대 잠금 및 savepoint로 원자 정정하며, 정상 가격 집합의 재시도는 쓰기 없이 끝난다.

원천별 발행 포인터 `fuel_statistics_states`, 최신 지도 가격 `fuel_statistics_points`,
KST 일별 범주/유종 집계 `fuel_statistics_daily`를 분리한다. 원본 이력은 보존하고
조회 시에는 읽지 않는다. 지도 가격은 bbox 인덱스를 사용하며 일별 집계는 영구 보존한다.
point 기본키는 `(source, generated_at, product_code, station_key)`이고, 주유소 조인은
`fuel_station_id`로 한다 — DB가 `station_key`에서 계산하는 STORED generated 열(오피넷 숫자 키 = `fuel_stations.id`, 그 밖 NULL, FK 없음). 조회 창만 마지막 공개일 포함 30일이다. 원천 잠금·savepoint로 원본 성공과 통계 발행 실패를 분리한다.
지표·원천·초기 기록 기준은 [유가 통계](../fuel-statistics.md)를 따른다.

### 장기 유가 추이 

`fuel_statistics_history`는 `fuel_statistics_daily`와 같은 기본키 `(source, scope, scope_key, product_code, day)`에
`generated_at`·`label`·`average_price`·`minimum_price`·`maximum_price`(nullable, `NUMERIC(10,2)`)·`station_count`만 typed 열로 둔
좁은 일별 요약이다(CHECK `station_count > 0 AND average_price > 0`). 일별 행의 `metrics_json`(가격순 10곳 포함)을 읽지 않고
몇 년치 추이를 읽기 위한 파생 표이며, 수집 공개가 일별 행·공개 state와 같은 transaction으로 그날 행을 교체하고 영구 보존한다.
값은 같은 날짜 일별 지표와 같다(평균은 소수 둘째 자리 반올림).
모든 값을 일별 표에서 다시 만들 수 있다.

`ix_fuel_statistics_daily_current (source, scope, day, product_code)`는 통계 페이지의 "공개 세대 날짜의
모든 범주" 읽기용이다. 기본키는 scope_key가 day보다 앞이라 범주가 많은 시군구에서 모든 날짜의 색인 항목을 범주마다 다시
찾는다. `fuel_statistics_history`에도 그날 행 교체용 `ix_fuel_statistics_history_day (source, day)`가 있다.
회당 지역 요약 `fuel_region_summaries`는 그대로 지도용이며 이력 API로 노출하지 않는다([유가 통계](../fuel-statistics.md#장기-추이)).

### 수집 실행의 필드 채움률 

- `collection_runs.field_completeness`(JSON/JSONB, nullable): 그 실행이 저장한 배치의 원천별 필드 채움률 보고서(필드별
  `populated`/`total`/`ratio`, `status`, `degraded[]`, 다음 실행의 `baseline`·`streaks`). 게이트를 쓰지 않는 수집·실패 실행은 NULL이다.
- 부분 인덱스 `ix_collection_runs_field_completeness` `(trigger, id) WHERE field_completeness IS NOT NULL`: 기준선·운영 상태가 trigger마다
  보고서 있는 최근 실행만 거꾸로 읽는다(5분 주기 고속도로 실행 등 보고서 없는 실행을 훑지 않는다).
  판정 규칙·선언 필드·차단 설정은 [collection.md](collection.md#필드-채움률-품질-게이트2026-12-02).

### 휴게소 먹거리 

- `rest_area_codes`: 한국도로공사 0615 휴게소코드정보. `(source, std_rest_code)` 고유. `facility_class`(`rest_area`/`gas_station`),
  `direction`(`up`/`down`), `service_area_code`(`A…`/`B…`). 0502에만 있는 코드는 메뉴 행으로 만든 행이다(분류·방향 null).
- `rest_area_food_menus`: 0502 휴게소 푸드메뉴. `(source, std_rest_code, seq)` 고유. 가격·대표/프리미엄/추천·계절·메뉴 수정일.
- 둘 다 `last_seen_at` = 수집 시각이고, export는 마지막 성공 수집 시각 이후 본 행만 낸다.

### 운영 콘솔 (`ops_console` 스키마)

- common `kortravelcommon.ops`의 원장(`ops_event*`)·감사(`ops_action`)·로그 표와, forest가 가진 Dagster 브리지 표(`ops_run_summary`,
  `ops_failure_signature`, `ops_failure_occurrence`, `ops_alert_delivery`)다. 업무 표(`public`)와 섞지 않는다.
- common을 올려 생성기 출력이 달라지면 첫 배포 전에는 0001의 `OPS_CONSOLE`을, 뒤에는 `store_patch_sql`을 담은 새 migration을 쓴다.

### 관리자 설정·로그인 기록 

- `runtime_settings`: provider 키 저장(`key` PK, `ciphertext`, `hint`, `updated_at`, `updated_by`). provider 키 허용 목록
  (`app/services/runtime_settings.py`의 `PROVIDER_KEYS`)만 쓴다. 값이 있으면 같은 이름의 env보다 우선하고, 행을 지우면 env로
  돌아간다. 공용 `kortravelcommon.secrets.SecretCipher`
  (Fernet, key env `FOREST_CREDENTIAL_ENCRYPTION_KEY`)의 암호문만 두고 CHECK `ciphertext LIKE 'gAAAAA%'`로 평문을 막는다.
  `hint`는 저장 때 공용 `SecretStatus.from_value`로 만든 끝 4자(짧으면 null)로, 상태 조회가 복호화하지 않게 한다(common AC-16).
- `runtime_setting_audits`: 설정 변경 감사(`at`, `actor`, `action`, `payload`). 비밀 값은 `[REDACTED]`로만 남긴다.
- `admin_auth_events`: 관리 BFF가 남기는 로그인·로그아웃(`event_type` login/logout, `outcome` success/failure, 시도한
  `username`, `reason`, `client`). 최신순 조회는 PK 역순이다. 기록할 때 `ADMIN_AUTH_EVENT_RETENTION_DAYS`(기본 365일)보다
  오래된 행을 지운다(`ix_admin_auth_events_at`). 실패 기록은 관리 BFF가 프로세스마다 1분 20건(시도 초과 1건)으로 제한한다.

### 쓰기가 잦은 표의 인덱스와 저장 설정

읽는 곳이 없는 인덱스·FK·중복 열은 두지 않는다. 행을 쓸 때마다 비용만 든다.

- `raw_api_responses`: `(source, endpoint, received_at DESC, id DESC)`가 대상마다 마지막 영수증을 찾는 조회를, `(source, received_at)`이
  원천별 하루 호출 수를 받친다.
- `fuel_price_snapshots`: 항목 원본을 두지 않는다. 마지막 원본만 `fuel_stations.raw_item_json`에 있고 수집별 원본 이력은 없다. 인덱스는
  기본키, 유일 키 `(fuel_station_id, source, product_code, observed_at)`, `(fuel_station_id, observed_at)`(가격 이력), 통계 부분 인덱스
  `(collected_at, product_code, fuel_station_id) INCLUDE (price, observed_at) WHERE price IS NOT NULL`이다. 표가 크므로 autovacuum
  기준을 2%로 둔다.
- `fuel_latest_prices`: 수집마다 모든 행의 `collected_at`과 `snapshot_id`를 바꾼다. HOT 갱신이 되도록 보조 인덱스 없이 `fillfactor=50`이다.
  `highway_traffic_current`도 같은 이유로 `fillfactor=70`이다.
- `collection_run_id` 열은 감사용 연결이라 `raw_api_responses`를 뺀 관측 표에는 FK를 두지 않는다. 수집 실행 행은 지우지 않으며,
  정합성은 쓰는 코드가 같은 transaction의 실행 id를 넣는 것으로 지킨다.

## 핵심 테이블

### 지도 좌표·돌발 최신 조회 인덱스

`fuel_stations`와 `rail_station_references`는 유효한 좌표 쌍만 포함하는 부분 B-tree
인덱스 `(longitude, latitude)`를 둔다. bbox 지도 조회와 저배율 좌표 집계가 상세 행 전체를
읽는 일을 줄인다. 나머지 교통 좌표 테이블은 기존 좌표
인덱스를 사용한다. `highway_incident_snapshots(collected_at)`는 최근 24시간 돌발 관측만
가져오는 지도 쿼리가 오래된 이력을 반복 스캔하지 않도록 한다.

### KRIC 역 코드·매핑 JSON

`kric_station_mapping_registry`는 `id=1` 단일 행으로 KRIC 코드 파일 전체를 `catalog_json`에,
안전한 자동 연결을 `automatic_mappings_json`에, 관리자 보정을 `manual_mappings_json`에
보관한다. SHA-256 지문에는 코드 카탈로그와 현재 기준 역의 ID·identity·운영기관·노선·역번호·역명이
포함되어, 자료 수집 중 기준 역 목록이 바뀌면 오래 열린 화면의 저장을 거절한다. 자료·매핑 갱신 시각도
함께 제공한다. PostgreSQL에서는 기준 역 수집의 DB 반영과 관리자 매핑 저장이 동일한 트랜잭션 advisory lock을
사용해 동시에 진행되지 않도록 한다. JSON 카탈로그는
운영기관·노선·역 이름과 각 코드를 모두 포함하며, `kric_station_codes`는 API 요청 코드와
시간표 수집에 사용하는 관계형 형태를 유지한다. KRIC 자료 수집 때 카탈로그를 갱신한다. 고유 `rail_station_id` 제약은 한 기준 역을
여러 KRIC 코드가 중복 점유하지 못하게 한다. 수동 매핑은 관리 API에서 현재 코드와 기준 역을
확인한 뒤 같은 트랜잭션에서 적용한다. 기준정보 전체를 다시 수집하면 자동 연결은 재계산하고
유효한 수동 연결은 코드 기준으로 다시 적용한다.

### 최신 유가 테이블

`fuel_latest_prices`는 `(fuel_station_id, product_code)` PK의 일반 테이블이다. 원본
`fuel_price_snapshots`의 주유소·유종별 최신 `collected_at`, 동일 시각이면 최대 `id`
행(`snapshot_id`)과 가격·시각을 담는다. 유가 수집이 원본과 같은 트랜잭션에서 그 배치만
upsert하며, 더 오래된 배치는 기존 행을 덮지 못한다. 배경은 `performance.md`에 있다.

항구 `ferry_ports`와 버스 `bus_terminal_references`의 관리자 좌표 보정은 새 장소를
만들지 않는다. 기존 행의 위도·경도와 `location_source=admin_manual`을 갱신하고
`raw_item_json._manual_location`에 마지막 근거·보정 시간·이전 좌표·수정 버전을 보존한다.
같은 코드·이름·지역의 기준정보 재적재 시 이 값의 우선순위가 높다. 이름·지역이 바뀌면
위치를 재검증하도록 해제한다. 전체 편집 이력은 별도 보관하지 않는다.

### 버스 시간표 저장본

`bus_timetable_snapshots`는 TAGO의 정상 시간표 응답을 JSONB로 보관한다. 기본 키는
`(service_type, departure_terminal_id, arrival_terminal_id, service_date, bus_grade_id)`다.
등급 전체 조회는 NULL 대신 빈 문자열로 정규화해 PostgreSQL 중복 키 문제를 막는다.
응답 확인 시각은 `TIMESTAMPTZ`, 운행일은 한국 날짜 기준 `DATE`다. `service_date` 인덱스를 둔다.
동일 키의 오래된 응답이 늦게 도착해 최신 저장본을 덮어쓰지 못하도록 upsert 시각을 비교한다.

정상 빈 응답과 일부 결과의 `total/truncated`도 보존하지만 오류 응답은 저장하지 않는다.
관리자 날짜 선택은 10일 범위이며 시외버스 API는 오늘만 허용한다. 고속버스 API의 기존 날짜
계약은 유지한다. DB 저장본을 키 설정·제공자 호출 보호보다
먼저 읽는다. 유효시간이 지난 저장본은 `stale=true`와 원래 `fetched_at`을 유지하고,
`refresh_status`로 저장 전용·호출 보호·설정 누락·갱신 오류를 구분한다.
`stored_only=true`는 누락 시 404이며 어떤 경우에도 외부 API를 호출하지 않는다.
기존 in-memory 호출 보호가 영속화되거나 다중 프로세스에서 공유되는 것은 아니다.

운영 DB는 PostgreSQL 18(공용 instance)이며 모든 이벤트 시각은 timezone-aware UTC `TIMESTAMPTZ`로
저장한다. SQLite는 시험과 옛 자료 가져오기에서만 쓴다.

### `collection_runs`

- 수집 실행 단위 기록
- `(status, id)` 인덱스: Dagster 회수·유가 진행 중 확인·교통 상태 실행 중 목록이 실행 중 행만 읽는다.
  질의는 `'running'`을 바인드 변수가 아닌 literal(`app.models.COLLECTION_RUN_RUNNING`)로 내 generic plan에서도 이 인덱스를 쓴다.
- `(trigger, started_at)` 인덱스: trigger별 마지막 시작을 한 항목으로 읽는다(정체 경보·KRIC·일반철도·provider 상태).

### `raw_api_responses`

- 외부 API 응답의 수집 실행별 요약/오류 기록
- 파싱 오류 추적과 운영 디버깅에 사용

## 통합 교통정보 테이블

통합 교통정보도 원본과 정규화 데이터를 분리한다. 모든 event time은 UTC
`TIMESTAMPTZ`이고, `raw_item_json`은 provider가 전달한 선택 필드를 보존하는 JSONB다.

### `highway_traffic_snapshots`

- `python-krex-api` `traffic.flow_all`의 고속도로 VDS별 속도 스냅샷
- 노선/콘존/방향/현재속도/자유속도/혼잡도를 저장
- VDS ID가 있으면 `identity_key=vds:<ID>:<방향>`으로 같은 콘존의 여러 검지기를
  보존한다. 없는 provider 표본은 콘존 기반 identity를 사용한다. `S`/`E`는 남/동쪽이
  아니라 기점/종점 방향이다. 속도 결측은 0으로 바꾸지 않고 `NULL`로 보존한다.
- `(source, observed_at, identity_key)` unique로 반복 수집 중복을 방지. `observed_at` UTC 하루 범위 분할 표이며 첫 분할은 하한이 없다

### `highway_incidents`

- [ADR-020](../adr/020-highway-incident-identity.md)의 사건당 한 행. 기본 키는 `(source, identity_key)`다.
- `identity_key`는 `acc:{발생 일자} {발생 시각}|{노선}|{방향}|{유형 코드}`이며 일시 또는 노선 누락 시
  `incident:`에 일자·시각·노선·지점·문구의 SHA-256을 붙인다.
- `route_no`, `first_seen_at`, `last_seen_at`, `latest_snapshot_id`를 저장한다. 최신 상태 포인터에는 FK가 없다.
  상태가 같으면 사건 행의 `last_seen_at`만 갱신한다. 활성 export, 지도 24시간 창과 캐시 경계, 노선별 통계는 이 시각을 읽는다.
- 보존 정리는 마지막 확인이 기준보다 오래된 사건 행을 먼저 지운 다음 오래됐고 포인터가 가리키지 않는 상태 행을 지운다.

### `highway_incident_snapshots`

- `python-krex-api` `traffic.incident`의 상태 이력. 상태가 바뀔 때만 새 행을 추가한다. 발생 일자/시각은
  `occurred_date`/`occurred_time`, 그 상태의 첫 관측은 `observed_at`이다.
- 최신 상태 행의 저장된 `collected_at`은 최초 관측 시각이다. 상태가 바뀌면 직전 상태 행을 사건의 이전
  `last_seen_at`으로 확정한다. 이력 API는 최신 상태의 `collected_at`을 사건 행의 `last_seen_at`으로 내보낸다.
- 상태 행의 `series_no`는 그 상태를 처음 쓴 응답의 순번이다. 원천 행은 `raw_item_json`에 보존한다.

### `fuel_stations` / `fuel_price_snapshots`

- 최신 `python-opinet-api` Playwright collector의 지역, 주유소 식별자, 주소/좌표,
  브랜드, 셀프/24시간/품질인증/세차/정비/편의점/이벤트 플래그를 `fuel_stations`에 저장
- 지도 장소 응답(`ForestPlaceMapItem`)의 `facilities`는 부대시설 라벨(셀프·24시간·세차·정비·편의점)만 담는다.
  품질인증(`is_kpetro`, 오피넷 `KPETRO_YN`)과 거래상황 전산보고(`is_electronic`, `KPETRO_DP_YN`)는
  같은 이름의 typed nullable 필드로 따로 낸다. null은 원천 미확인이며 "아님"으로 바꾸지 않는다.
  유효기간·확인일은 원천이 주지 않으므로 화면은 "오피넷 표시 기준"으로만 안내한다.
- 유종별 가격과 provider 갱신 시각은 `fuel_price_snapshots`에 저장(항목 원본 열이 없다. 마지막 원본만 `fuel_stations.raw_item_json`에 남는다)
- 최신 가격은 해당 원본 upsert의 RETURNING으로 받은 id와 값을 작은 묶음으로 반영한다.
  원본·최신 가격·소스 성공 상태를 같은 transaction에서 commit하며 전체 이력을 재검색하지 않는다.
  Provider 체크포인트는 재생 가능한 외부 조회 임시 상태이며 PostgreSQL 정본·API 원본을 대체하지 않는다.
- 가격은 금액 의미를 보존하기 위해 PostgreSQL `NUMERIC(10,2)`를 사용하고 음수를 막음
- 주유소 identity와 `(station, source, product_code, observed_at)` unique로 upsert/중복 방지
- provider는 서로 다른 검색지역의 동일 UID를 전역 병합한 뒤 저장 계층에 전달한다.
  빈 가격이 유효 가격을 지우지 않으며 가격·갱신 시각은 같은 입력의 쌍으로 선택한다.
  `sido_*`/`sigungu_*`/`dong_*`와 API 지역 필터는 검색 문맥이며 실제 소재지 분류가 아니다.
  새 provider는 최초 검색 문맥을 유지한다. 이 수정 이전 run 13556 자료는 후행 문맥이
  남아 있을 수 있으며, 전체 입력이 없어 이전 덮어쓰기 유무·손실량의 확정 또는 복구를
  주장하지 않는다. 실제 위치는 주소·좌표를 사용한다.

### `forest_collection_states`

- `krex_traffic_flow`, `krex_traffic_incident`, `opinet_browser`별 수집 시작/성공/다음
  예정/마지막 오류를 저장
- 브라우저 수집의 기본 8시간(허용 8~12시간, 24시간 내 최대 3회) 재실행 정책과 고속도로 scheduler 상태를 운영 API에서
  구분해 확인하는 기준 테이블
- 원천이 아닌 원장 행을 같은 표에 둔다(수집 상태 API의 `sources`에서는 뺀다):
  소통 5분 통계 장기 복구 진행 위치(`krex_traffic_statistics_repair` — `next_due_at` = 다음 재대조 구간의 끝, NULL이면
  진행 중인 한 바퀴 없음, `last_started_at`·`last_success_at` = 한 바퀴 시작·완료, `last_error` = 연속 구간 실패 원인
  코드와 횟수 `<원인>;failures=<n>`, `updated_at` = 마지막 실패 시각). 자세히는 [수집 문서](collection.md#고속도로-소통-저장-transaction과-5분-통계2026-11-24-wlh-06) 7번.

### `rail_station_references`

- KRIC 공개 XLSX dataset 1294의 도시·광역철도 역사 기준정보
- `(source, identity_key)`로 운영기관·노선·역번호·역명을 조합한 자연키를 고정
- 좌표, 주소, 전화, 파일의 `data_reference_date`, 최초/최종 확인 시각과 원본 필드를 보존
- 공개 파일 원문 자체는 RustFS object로 보관하며 DB에는 정규화 행과 원본 필드만 둔다

### `ferry_ports` / `ferry_terminal_references` / `ferry_ship_type_references`

- 공공데이터포털 국내선박운항정보의 항구, 여객선 터미널, 선박종류 기준정보
- 원천 ID와 source의 조합으로 중복을 막고 최초/최종 확인 시각을 기록
- 항구 지도 위치는 KOMSA 기항지 코드/행정구역을 정확 대조한 결과 또는 VWorld에서
  이름이 정확히 일치하는 단일 페리/해운 시설만 연결한다. 후자는 승선 장소를 보장하지
  않으므로 출처를 구분한다. 항만가이드라인 항로 안내 점은 지도에서 제외한다. 원문은
  `raw_item_json._komsa_port_call`·`_vworld_place`, 호출 예약/결과/확인 시각은
  `raw_api_responses`에 둔다.
  기존 테이블 스키마는 유지하며 상세는 [좌표 운영 규칙](../runbooks/port-coordinates.md)을 따른다.

### `ferry_timetable_snapshots`

- 출발 항구, 운항일, source를 자연키로 하는 국내 여객선 운항시간표 응답 스냅샷
- 공개 API와 동일한 선박명·출발/도착 항구·계획 시각·운임 JSON 배열과 `collected_at`을 저장
- 오늘을 포함한 10일 범위만 유지한다. Dagster는 한 run에 최대 280건만 적재해 최초 누락
  범위를 재개 가능하게 채우고, 이후에는 새 미래 운항일과 당일만 갱신하므로 항구 화면 반복
  조회나 프로세스 재시작이 provider 재호출로 이어지지 않는다.

### `bus_terminal_references`

- TAGO 고속·시외버스의 터미널 기준정보를 서비스 유형과 터미널 ID의 조합으로 저장한다.
- nullable 위도·경도·위치 출처를 둔다. 좌표쌍과
  국내 범위 제약 및 좌표 인덱스를 둔다. VWorld의 정확한 터미널명·시설 분류·시도
  단일 일치만 채택하고 원문 선택 결과를 `raw_item_json._vworld_place`에 보존한다.
- 도시·등급 목록은 수집 receipt의 수량으로만 남기고, 운행 시간표는 시간 민감 자료이므로
  별도 `bus_timetable_snapshots`에 저장한다.

## 주소·행정구역 값의 출처 — kor-travel-geo 미사용

본 서비스는 kor-travel-geo를 호출하지 않는다(이 절의 file:line은 2026-10-13 head `2b7b6bc` 기준이고,
경로는 `backend/app/` 기준이며 수집 서비스는 `backend/app/services/` 아래다).
`Settings`(`core/config.py:11-184`)에 geo URL·키 필드가 없고 geo 클라이언트도 없다. 좌표는
provider 원본(주유소는 Opinet `katec_x/y`·경위도 `services/forest_collection.py:1252-1255`, 휴게소·돌발은 provider
값 저장 `models.py:475-476`·`:238-239`)과 버스 터미널·항구 기준정보의 VWorld/Kakao 장소 검색·KOMSA 기항지
조회 보강(`services/place_targets.py:30-38`, `services/place_locations.py:151-154`,
`services/kakao_place_locations.py:207-212`, `services/rail_maritime_collection.py:537-575`; 옛 항만가이드라인
`data_go_kr_port_guideline` 좌표는 지도에서 제외하고 재적재 시 해제)으로만 채운다. 보강·보존·해제 규칙과 출처
표기(`location_source`, `raw_item_json._*`)는 [좌표 운영 규칙](../runbooks/port-coordinates.md)과 위 핵심 테이블
절(`admin_manual`)이 정본이다. 어느 경로도 kor-travel-geo를 거치지 않는다.

주소·소재지는 provider 문자열 그대로이고(`models.py:261,403-404,510,593,638`), geo에서 유도한 행정표준코드
(법정동·행정동·시군구)·PNU·지오코딩 시각·주소 데이터셋 버전 컬럼은 어느 테이블에도 없다(`models.py`;
`fuel_stations.sido_*/sigungu_*/dong_*`(`:266-271`)는 Opinet 검색 문맥이다 — 위 `fuel_stations` 절). 내부 export
응답 스키마(ADR-013, `schemas.py:748-900`의 `Export*`·`*ExportPage` = `docs/openapi.json`의
`/v1/service/exports/*` 응답 컴포넌트)에도 행정코드·PNU 필드는 없다(공개 유가 API `FuelStationItem`/
`FuelStationResponse`의 `sido_value/sigungu_value/dong_value`는 위 Opinet 검색 문맥 값이다). 따라서 geo 주소
데이터셋 릴리스는 본 서비스의 저장 데이터·API 계약에 영향을 주지 않는다. Map의 forest place asset(주유소·휴게소)이 export 좌표를 reverse geocoder로 넘겨 만든 행정코드만 Map ADR-109·geo ADR-069(둘 다 2026-10-13 기준
**proposed, 미구현**)의 재지오코딩 대상이고(price·notice asset은 reverse를 넘기지 않는다 — 어느 asset이 넘기는지의
정본은 Map `dagster/assets.py`), 본 서비스 책임이 아니다 — 그 설계는 그 ADR이 정본이고 여기에 복제하지 않는다.

단, 하드코딩 시도 표 `_province()`(`services/place_locations.py:25-35`)와 KOMSA 대상 표
`PORT_CALL_TARGETS`(`services/rail_maritime_collection.py:51-71`)는 행정구역 개편(시도 명칭·통합) 때 사람이 갱신한다.
geo 릴리스는 이를 알려 주지 않는다.

## Query indexes

Alembic migration이 PostgreSQL 인덱스를 생성한다. SQLite 테스트에서는 같은 모델을
사용하되 dialect 호환 인덱스 생성만 수행한다.

- `raw_api_responses (collection_run_id)`는 최근 수집 실행 요약에 쓴다.
- `raw_api_responses (source, endpoint, received_at DESC, id DESC)`는 대상별 마지막 영수증, `(source, received_at)`은 원천별 하루 호출 수.

통합 교통정보 조회를 위해 다음 인덱스를 함께 둔다.

- `highway_traffic_snapshots (observed_at, route_no, direction)`·`(route_no, observed_at, direction)` INCLUDE (speed, free_flow_speed).
  시간이 첫 열이 아닌 인덱스를 더 두지 않는다. 5분 묶음 INSERT의 WAL이 커진다.
- `highway_incident_snapshots (route_no, observed_at)`·`(observed_at, route_no)`는 이력 읽기, `(collected_at)`은 보존 정리에 쓴다.
- `highway_incidents (last_seen_at)`은 활성 집합·지도·통계에 쓴다.
- `fuel_stations (sido_value, sigungu_value)` 및 `last_seen_at`
- `fuel_price_snapshots (fuel_station_id, observed_at)`과 통계 부분 인덱스
- `ferry_timetable_snapshots (source, departure_port_id, service_date)` 및 `service_date`

## Migration and backup contract

- 백업은 PostgreSQL custom format(`pg_dump -Fc`)이며 복원 전 자동 pre-restore backup을
  생성한다.

## 좌표 기반 파생 주소

`reverse_address_entries`와 `reverse_address_control`은 common 주소 저장소의 표다.
`provider_id`·`target_key` 복합 식별자로 현재 좌표의 주소·행정구역·확인일·다음 갱신일과 오류/backoff를 분리 보관하고,
제어 행은 수동 cycle·커서·만료 lease를 보관한다. 원천 주소·좌표·관리자 설정과 과거 관측은 변경하지 않는다.
달력 6개월 갱신, VWorld 우선·Kakao fallback, 수동 실행과 복구 계약은 [구현 가이드](../reverse-address-refresh.md)를 따른다.


## Map T2 교통 current 후보 (기본 OFF)

`highway_traffic_current_states`는 `(source,scope_key)`별 정상 완결 generation·DB run 순서·확인 시각·member_count를 보존한다. `scope_key`는 route/conzone 설정 fingerprint이며 다른 필터 집합을 섞지 않는다. `highway_traffic_current`는 같은 source/scope/identity의 typed 최신 값과 generation membership을 보존한다. 데이터 winner는 `(observed_at,collected_at,snapshot_order)`다. 같은 관측의 정상 재수집 INSERT0도 확인 generation을 전진시킨다.

현재 표는 raw JSON을 복사하지 않는다. 가변 history가 나중에 정정되더라도 승인 current 값이 바뀌지 않도록 작은 DTO 열을 별도로 보존한다. `snapshot_id`는 출처 표시이고(관측 이력이 분할 표라 FK가 없다), 원래 PK 순서인 `snapshot_order`는 유지한다. 원본 이력을 정리해도 typed current/membership/성공 개수는 사라지지 않는다. current와 이전 membership의 GC·frozen snapshot 보존은 후속이며 기존 이력 보존 정책을 변경하지 않는다.

수집 raw·성공 상태·history·current·통계는 같은 source transaction에서 확정하고 기존 owned worker fence를 유지한다. 늦은 옛 run의 membership 전진은 DB run ID로 거부한다. 정상0/급감은 T5의 provider 완결 guard를 통과한 경우에만 입력한다. rollback은 head/point도 함께 되돌리고 초도 backfill은 새 정상 수집에서만 만든다. `FOREST_MAP_CURRENT_ENABLED=false`가 기본이며 비용/완결/복구 수용 뒤 명시 opt-in한다. 이 모델은 아직 REST·frozen HTTP 페이지·주차/T3 구현을 뜻하지 않는다.


## Map service export 고정 snapshot

`service_export_snapshots`는 UUID handle·kind/scope/source generation·실제 원천확인시각·
15분TTL·건수·DTO SHA256을 보존한다. `service_export_snapshot_items`의 복합PK는
(snapshot_id,ordinal)이고 payload에는 raw 없이 작은 typed DTO만 저장한다. 부모삭제는
CASCADE이다. 최초 freeze만 typed current를 읽고 이후 페이지는 이 복합PK index를 쓴다.
원천/이력/통계 정본으로 쓰거나 기존 보존정책과 연동하지 않는다.


## 기준정보 성공 membership

`reference_export_states(kind,scope_key)`는 source별 성공 generation·native run 순서·
실제확인시각·작은 member PK 목록과 완결 proof, 최근 실패를 저장한다. 원천 row/upsert와
같은 transaction으로 확정한다. 실패 뒤 성공 집합·확인시각은 유지한다. 초도 backfill 없이
새 완결 수집부터 생성하고 API는 이 목록의 명시된 PK만 읽는다.


## 배편 원천별 정상 저장본

`ferry_reference_snapshots`는 dataset PK(4개 원천 CHECK), nullable JSONB 정상 응답,
TIMESTAMPTZ 최근 시도, nullable 실패 종류를 보존한다. 원천별 bounded 응답을 원자 교체하며
항구·운항시간표 natural key에 합치지 않는다. 실패와 취소는 이전 성공 응답을 지우지 않는다.
상세는 [VadaHub 통합 계약](../reports/2026-10-24-vadahub-ferry.md)을 따른다.

## 일반철도 조회 캐시

`general_rail_query_snapshots`는 `(operation,request_key)` PK와 fetched_at index, JSONB 정상 응답을 보존한다.
operation은 catalog/stations/timetable/station_guide CHECK로 제한한다. TAGO와 코레일 공개 안내의
source 식별자를 섞지 않으며 실패·인증키·원문 오류는 저장하지 않는다. 32일 경과 캐시만 정리하고
수집 원천/이력과 분리한다. 상세 TTL·표본 기준은 [검증 원장](../reports/2026-10-24-forest-user-journeys.md)을 따른다.

## 지역 유가·철도 일일 수집

fuel_region_summaries는 성공 수집 세대별 시도·시군구·유종의 영구 요약이며 공개 포인터와 같은 트랜잭션으로 발행한다. fuel_statistics_daily의 이전 7일 보관 제한은 제거하고 조회 창은 2026-11-13부터 마지막 공개일 포함 30일이다. 일별 metrics_json에는 정상 수집 세대의 최저가 10곳과 이름·주소·좌표를 함께 저장한다. 과거 순위·극값 누락은 재계산하지 않고 미제공으로 구분한다. kric_timetable_attempts는 역/운행 기준별 24시간 요청 원장이며 pending/stored/no_data/error 결과와 호출 시각을 보존한다. 예외로 저장본이 한 번도 없는 역/운행 기준이 KRIC 두 조회 모두 03이면 7일 뒤에 다시 묻고, 그 재확인은 만료된 저장본 갱신보다 뒤에 둔다. 예산 때문에 대체 조회 전에 멈춘 기준은 확정이 아니므로 pending으로 남긴다(2026-12-11). 강제로 다시 물으려면 해당 행의 attempted_at을 7일 전으로 되돌리거나 행을 지운다. 03 응답은 정상 저장 시간표를 덮어쓰지 않는다. [상세 계약](../design/2026-11-01-rail-daily-fuel-summary.md).

## 철도 시간표 원천 구분

`kric_timetable_attempts.provider`는 kric/humetro CHECK와 kric 기본값을 갖는다. 기존 역/요일 PK와 24시간 요청 원장을 유지하며 원천 전환 때만 이전 원천의 자료 없음과 새 요청을 구분한다. 정상 저장본의 24시간 재사용은 원천 전환으로 무효화하지 않는다. 부산 공식 분 단위 시간표는 기존 JSONB snapshot에 원천·원문 시각·행선지를 함께 보존하며 초·도착시각·열차번호를 만들어 넣지 않는다.

## 시간표 파서 버전

요청 원장의 nullable `provider_revision`은 SDK의 실제 파서 버전을 보존한다. 정상본은 24시간 재사용하고 같은 파서의 실패는 재조회하지 않는다. 파서가 수정됐을 때 이전 파서의 error만 한 번 다시 읽으며 인증·할당량 전역 보호는 유지한다. 원 실패 CollectionRun·RawApiResponse를 삭제하거나 정상으로 바꾸지 않는다. 새 원문 기록에도 파서 버전을 남긴다.

## 참조 export 입력 revision

`reference_export_input_revisions`는 `component`(PK), `epoch`(UUID 문자열), `revision`(bigint)이다. 기준정보 입력 8행과 장소 지도 입력 9행이
있다. `epoch`는 DB를 만들 때 새로 발급하고 `revision`은 원본 transaction의 statement trigger가 올린다.
원본 삭제나 보존 정책을 바꾸지 않는다. 기준정보 입력은 6개 표에 component마다 INSERT/UPDATE/DELETE/TRUNCATE trigger를 두며,
UPDATE 전후의 export 관련 투영만 비교한다. 주소 payload의 JSON/JSONB와 좌표 float 비트도
원본fingerprint와동일하게비교한다.트리거가 붙은 표와 투영은 `0001_initial.py`의 `_COMPONENTS`에 있고 계약 시험이 모델과의 차이를 막는다.

reader는head/release/kind와component별epoch/revision을키로사용한다.
관계없는PG commit은메모를무효화하지않고관련입력변경은다음RR에서즉시감지한다.
revision행누락은503이다.카운터행의UPDATE잠금이생기므로원본collector/API의기존lock/statement상한을
유지하며 행 전체를 단일 전역 counter로합치지않는다. [구현·시험·한계](../reports/2026-11-18-read-performance.md).

`reference_export_revision_memos`(memo_key PK, kind, revision, created_at)는 같은 키(입력별 epoch/revision·코드 지문·종류·head)로
계산한 입력 revision을 프로세스 밖에 둔다. 값은 행 해시 그대로이고 종류마다 최근 16행만 남긴다. 표를 비워도 다음 계산이 다시 채운다.
키에 trigger·함수 정의의 xmin을 넣고, trigger가 모두 켜져 있고 `session_replication_role = origin`일 때만 읽고 쓴다
(trigger 우회 쓰기 뒤에는 표를 비운다 — ADR-016 사실 갱신 2026-12-11).

## 장소 지도 입력 revision

장소 지도 입력 표마다 문장 trigger `kt_places_revision`이 `reference_export_input_revisions`의 표별 행을 쓰기 문장마다 올린다. 그 행
잠금은 commit까지 남아 같은 표의 writer를 한 행에 줄 세운다. `forest_collection_states`는 모든 수집기가 claim·성공·실패마다 쓰는
표라 trigger를 두지 않는다. `place_map_cache`가 이 표만 같은 REPEATABLE READ snapshot 안의 내용
digest(`sha256(string_agg(row_to_json))`)로 캐시 키에 넣는다.

## 장소 읽기 정렬

`fuel_stations (last_seen_at DESC, id DESC)`는 최신 시각이 같을 때의 ID 정렬까지 지원한다. 돌발은 사건 행(ADR-020)의 최신 상태를
고른 뒤 위치를 거른다. 읽기 결과가 참조 계산과 같은지는 `tests/test_places_read_indexes.py`가 본다.
[측정과 한계](../reports/2026-11-18-places-read-indexes.md)를 따른다.
