# 데이터 모델

## 유가·철도0037 downgrade 보호

`fuel_region_summaries` 또는 `kric_timetable_attempts`에 자료가 있으면 downgrade를 거절한다.
PostgreSQL에서는 비AUTOCOMMIT READ COMMITTED transaction 안에서 두 테이블을 고정 순서로
ACCESS EXCLUSIVE 잠근 뒤 검사하며, DROP·Alembic 버전 commit까지 잠금을 유지한다. 잠금 대기는5초다.
격리 수준이나 잠금 조건이 충족되지 않으면 DROP하지 않는다. 정상 upgrade와 수집·조회는 변경하지 않는다.

## 기준정보 본문과 유한 handle (`0042_reference_export_artifacts`, 운영 반영)

`reference_export_artifacts`는 `(kind, scope_key, input_revision)` 고유키의 불변 본문 manifest다.
원천 시각·canonical SHA·항목 수·byte 수를 보존하고 `reference_export_artifact_items`가 ordinal별 JSONB를 저장한다.
현재 종류/범위의 head가 artifact 하나를 pin한다. 기존 `service_export_snapshots`에는 nullable artifact FK만
추가해 새 handle을 발급하며 본문을 복사하지 않는다. NULL인 예전 handle은 기존 items를 읽어 호환한다.

현재 head 또는 하나라도 남은 handle이 참조한 artifact는 GC하지 않는다. 만료 handle 정리는 기존처럼 제한하며
사용되지 않는 본문도 한 번에 하나만 정리한다. FK/key-share/skip-locked가 참조 생성과 삭제 경합을 보호한다.
이 테이블은 원천이나 영구 통계가 아닌 재생성 가능한 파생 본문이다. 주차 원본/영구 통계 정책과 섞지 않는다.
제품7a5d0c4/운영 DB0042에서 실제 수용했다. [결정](../adr/016-reference-export-artifact-lifetime.md)과
[구 cursor·GC·ARM64·실제 HTTP 검산](../reports/2026-11-10-reference-artifact-improvement.md)을 따른다.

## KRIC 일반철도·KTX 역 보강

기존 `rail_station_references`의 `(source, identity_key)` 고유키를 재사용해 `kric_general_portal`과
`kric_general_portal:<공식 연결 식별자>`를 저장한다. KRIC 목록이 연결한 코레일 상세 식별자를 사용하며
기존 도시철도 파일 source와 이름으로 병합하지 않는다. `station_number`의 코레일 코드와
KRIC 도시철도 `station_code`는 별개다.
`reference_export_states`의 `rail-station/kric-general` head에 완결 membership을 별도 게시하고,
Map export는 기존 `rail-station/nationwide`와 함께 읽는다. 소스별 승인 시각·실패·코드를 보존하며
KRIC가 연결한 코레일 검증 좌표만 사용한다. 미제공 좌표는null이고 분류·연결 ID·원문은
`raw_item_json`에 보존한다. 새 테이블·열·index·migration은 없다.
[완결성·실패·운영 수용](../reports/2026-11-09-kric-general-rail-reference.md).
미배포 [TAGO 후보](../reports/2026-11-09-tago-general-rail-reference.md)는 사용자 지시로 대체된 이력이다.

## 전국주차장 기준정보 (`0041_public_parking_lots`)

`public_parking_lots`는 공공데이터포털 전국주차장표준데이터를 Forest가 직접 수집한 기준정보다.
공항 `parking_lots`·`parking_snapshots`의 실시간 잔여면과 분리한다. `capacity`는 정적 총면수다.
안정 내부 ID와 `(source, source_key)` 고유키를 사용하며 공식 번호가 있어도 기관·이름·주소와
함께 식별한다. 번호가 없으면 기관·이름·주소를 사용한다. 같은 식별값의 ID는 보존하고 이름·주소가
바뀐 이전 행도 남긴다. 번호·기관 코드 하나로 여러 주차장을 합치지 않는다. 요금의 무료 0·분수 시간·자유 표기는
각각 숫자와 원문으로 보존하며 좌표가 잘못된 행도 기준정보에는 남긴다.

한 월간 수집의 모든 페이지와 마지막 성공 시각을 한 transaction으로 게시한다. 현재 목록·지도는
`last_seen_at = forest_collection_states.last_success_at`인 완료 집합만 읽는다. 누락·동일 원문의 반복·0건·실패는
이전 완료 집합을 바꾸지 않는다. 사라진 항목의 이전 행과 과거 원문도 삭제하지 않는다.
일반 조회는 큰 `raw_json`을 읽지 않고, 원문은 인증된 서비스 export에서만 제공한다.
같은 식별값의 서로 다른 원문은 공통 항목만 typed 열에 투영하고 충돌 항목은 NULL로 둔다.
비고에 불일치 안내를 넣고 인증 `raw`의 `source_records`·`conflicting_fields`에 모든 원문과
충돌 경로를 보존한다. 전체 원문 수와 고유 시설 수는 다르며 원본 페이지는 축약하지 않는다.
페이지 커서는 완료 세대와 검색 조건에 묶이며 수집 교체 시 409로 첫 페이지 재조회를 요청한다.
수집 후 90일은 월간 기준정보의 신선도 경계이며 제공기관 자료 기준일과 구분한다.
자세한 소유권·API는 [이식 설계](../design/2026-11-03-public-parking-owner.md)를 따른다.

## 주차 영구 통계 (`0036_parking_statistics_archive`, 선행 저장 단계)

`parking_statistics_buckets`는 `(airport_id, bucket_at)` PK의 UTC 10분 영구 통계다.
주차장별 표본 가중 충분통계·용량>0 전망 통계·첫/마지막 추이점·동시각 공항 합산 통계·
원관측 기준 임계 이벤트와 수량/hash 검산을 보존한다. 개별 관측 배열·원천 JSON은 복사하지 않는다.
TTL·자동 삭제가 없으며 데이터가 든 downgrade와 공항 삭제를 거절한다.
원본 48시간 정책의 선행 단계여서 기존 읽기는 아직 원본에 의존하고 삭제는 항상 차단된다.
[보존·해상도·전환 수용 조건](parking-retention.md)을 따른다.

## 주차 전국 통계·보류·현재 요약 (`0037_parking_archive_coverage`)

- `parking_global_statistics_buckets`: UTC10분 PK, 전국의 같은 관측시각 합계 count/sum/min/max와
  raw 수량/hash·공항별 검산 proof를 영구 보존한다. 공항별 min/max 합산으로 대체하지 않는다.
- `parking_archive_issues`: scope/bucket PK의 보류 reason·최초/마지막 발견시각·최대id다.
  관측 원문·배열 없이 sealed 재삽입/검산 실패를 드러내고 다음 실행의 성공 위장을 막는다.
- `parking_latest_states`: lot PK와 RESTRICT lot/airport 복합FK의 작은 현재 파생 상태다.
  기존 public current의 observed/id 선택과 원래 시각·혼잡도를 보존하고, 지연 관측의 수신 watermark는 분리한다.
  snapshot/raw FK나 payload는 없다. reader 전환은2B이며 현재 API는 아직 원본을 읽는다.

세 표의 데이터가 있으면 downgrade를 거절한다. 통계 적재 job은 수동 + 매일 정기 실행(2026-11-24 소유자 결정, 12-01 주 1회 → 매일)이고, 원본 삭제는 없다.
[저장·검산·현재 요약 계약](parking-archive-coverage.md)을 따른다.

## 수집 실행 소유권 (`0024_collection_run_owner`)

`collection_runs.orchestrator_run_id`는 Dagster run UUID이며 nullable index를 갖는다.
`heartbeat_at`은 timezone-aware UTC `TIMESTAMPTZ`다. 기존 API DTO는 변경하지 않는다.
API·legacy 실행의 NULL 소유권은 자동 회수 대상에서 제외한다. migration을 code-server보다
먼저 적용한다. collector의 commit/flush는 status=running과 owner를 잠가 확인하며, terminal
실행의 늦은 게시를 거절한다. metadata 유실은 5시간 heartbeat grace와 CAS로 확인한다.
기존 원천 응답·성공 부분·provider receipt는 삭제하거나 재생성하지 않는다.

## 수집 완료 유가 통계 (`0028_fuel_statistics`)

2026-11-02 사용자가 선택한 오피넷 모집단은 이번 성공 수집분이다. `fuel_latest_prices.collected_at`과 성공 세대가 같은 양수 가격만 point·지역·일별 통계로 발행한다. 이전 가격 원본과 지난 영구 요약은 유지한다. 같은 공개 세대의 구 모집단은 기존 원천 잠금·세대 잠금 및 savepoint로 원자 정정하며, 정상 가격 집합의 재시도는 쓰기 없이 끝난다. 이 기준 변경에는 스키마 migration이 없다.

원천별 발행 포인터 `fuel_statistics_states`, 최신 지도 가격 `fuel_statistics_points`,
KST 일별 범주/유종 집계 `fuel_statistics_daily`를 분리한다. 원본 이력은 보존하고
조회 시에는 읽지 않는다. 지도 가격은 bbox 인덱스를 사용하며 일별 집계는 영구 보존한다.
0060부터 point 기본키는 `(source, generated_at, product_code, station_key)`이고(세대·세대+유종 인덱스 삭제), 주유소 조인은
`fuel_station_id`로 한다 — DB가 `station_key`에서 계산하는 STORED generated 열(오피넷 숫자 키 = `fuel_stations.id`, 그 밖 NULL, FK 없음). 조회 창만 마지막 공개일 포함 30일이다. 원천 잠금·savepoint로 원본 성공과 통계 발행 실패를 분리한다.
지표·원천·초기 기록 기준은 [유가 통계](../fuel-statistics.md)를 따른다.

### 장기 유가 추이 (`0049_fuel_statistics_history`, `0050_fuel_daily_current_index`, 2026-11-26)

`fuel_statistics_history`는 `fuel_statistics_daily`와 같은 기본키 `(source, scope, scope_key, product_code, day)`에
`generated_at`·`label`·`average_price`·`minimum_price`·`maximum_price`(nullable, `NUMERIC(10,2)`)·`station_count`만 typed 열로 둔
좁은 일별 요약이다(CHECK `station_count > 0 AND average_price > 0`). 일별 행의 `metrics_json`(가격순 10곳 포함)을 읽지 않고
몇 년치 추이를 읽기 위한 파생 표이며, 수집 공개가 일별 행·공개 state와 같은 transaction으로 그날 행을 교체하고 영구 보존한다.
값은 같은 날짜 일별 지표와 같다(평균은 소수 둘째 자리 반올림). 0049가 기존 일별 행에서 31일 창씩 backfill한다.
모든 값을 일별 표에서 다시 만들 수 있으므로 downgrade는 자료가 있어도 표를 지운다.

`ix_fuel_statistics_daily_current (source, scope, day, product_code)`(0050, CONCURRENTLY)는 통계 페이지의 "공개 세대 날짜의
모든 범주" 읽기용이다. 기본키는 scope_key가 day보다 앞이라 범주가 많은 시군구에서 모든 날짜의 색인 항목을 범주마다 다시
찾았다(운영 2~3초의 추정 원인). `fuel_statistics_history`에도 그날 행 교체용 `ix_fuel_statistics_history_day (source, day)`가 있다.
0047·0050은 오프라인 `alembic upgrade --sql`도 지원한다(2026-11-27). 연결이 없어 `indisvalid`를 미리 읽지 못하므로 판단을 SQL에 둔다:
(1) migration transaction 안의 `DO` 블록이 invalid 잔재만 `<이름>_invalid`로 이름을 바꾼다(SHARE UPDATE EXCLUSIVE, 읽기·쓰기를 막지
않는다; 유효한 인덱스는 그대로 둬 다시 만들지 않는다), (2) `COMMIT` 뒤 transaction 밖에서 `DROP INDEX CONCURRENTLY IF EXISTS <이름>_invalid`
→ `CREATE INDEX CONCURRENTLY IF NOT EXISTS`, (3) 다시 `BEGIN` 안의 `DO` 블록이 유효한 인덱스가 없으면 예외를 내 같은 transaction의
`alembic_version` UPDATE를 막는다. 반드시 **`psql -v ON_ERROR_STOP=1 -f`**로 실행한다(기본 `ON_ERROR_STOP=off`면 (2)가 실패해도 다음
문장이 이어진다 — 그때도 (3)이 버전 전진은 막는다). 그 전 CONCURRENTLY migration은 오프라인을 지원하지 않으므로(0015·0018·0021은
명시적으로 거절, 0026은 연결을 읽는다) 오프라인 스크립트는 0026 뒤에서 시작하는 범위(`alembic upgrade 0026_forest_map_indexes:head
--sql`)에만 쓴다. PostgreSQL 16·18에서 시험했다. 운영 배포는 지금처럼 온라인 migrate를 쓴다.
회당 지역 요약 `fuel_region_summaries`는 그대로 지도용이며 이력 API로 노출하지 않는다([유가 통계](../fuel-statistics.md#장기-추이)).

### 수집 실행의 필드 채움률 (`0052_run_field_completeness`, 2026-12-02)

- `collection_runs.field_completeness`(JSON/JSONB, nullable): 그 실행이 저장한 배치의 원천별 필드 채움률 보고서(필드별
  `populated`/`total`/`ratio`, `status`, `degraded[]`, 다음 실행의 `baseline`·`streaks`). 게이트를 쓰지 않는 수집·실패 실행은 NULL이다.
- 부분 인덱스 `ix_collection_runs_field_completeness` `(trigger, id) WHERE field_completeness IS NOT NULL`: 기준선·운영 상태가 trigger마다
  보고서 있는 최근 실행만 거꾸로 읽는다(5분 주기 공항 실행 등 보고서 없는 실행을 훑지 않는다).
  판정 규칙·선언 필드·차단 설정은 [collection.md](collection.md#필드-채움률-품질-게이트2026-12-02).

### 휴게소 먹거리 (`0051_rest_area_food`, 2026-11-27)

- `rest_area_codes`: 한국도로공사 0615 휴게소코드정보. `(source, std_rest_code)` 고유. `facility_class`(`rest_area`/`gas_station`),
  `direction`(`up`/`down`), `service_area_code`(`A…`/`B…`). 0502에만 있는 코드는 메뉴 행으로 만든 행이다(분류·방향 null).
- `rest_area_food_menus`: 0502 휴게소 푸드메뉴. `(source, std_rest_code, seq)` 고유. 가격·대표/프리미엄/추천·계절·메뉴 수정일.
- 둘 다 `last_seen_at` = 수집 시각이고, export는 마지막 성공 수집 시각 이후 본 행만 낸다.

### 운영 콘솔 동작 저장소 운영자 확정 (`0070_ops_console_store_parity`, 2026-12-18)

- Common Python 1.7.0의 `ActionStore`는 `ops_console.ops_action.resolution_actor`·`resolution_reason`을 읽는다. 그래서 앱을 올리기
  전에 py-v1.7.0(`ddee2322`)의 `store_patch_sql`을 얼린 문장으로 실행한다(0067과 같은 방식). 바뀌는 내용은 운영자 확정 열 두 개,
  `resolved_by` 허용값 `operator` 추가, 운영자 확정 일관성 검사, 대상별 감사 이력 색인 `ops_action_target_idx`, 감사 보호 함수 교체다.
- downgrade는 먼저 0067의 감사 보호 함수로 되돌린 다음, 열·검사·색인을 지운다. 이미 남은 운영자 확정 행이 있어도 막히지 않도록
  `resolved_by` 검사는 `NOT VALID`로 다시 단다.

### 관리자 설정·로그인 기록 (`0069_admin_settings`, 2026-12-17)

- `runtime_settings`: provider 키 저장(`key` PK, `ciphertext`, `hint`, `updated_at`, `updated_by`). provider 키 허용 목록
  (`app/services/runtime_settings.py`의 `PROVIDER_KEYS`)만 쓴다. 값이 있으면 같은 이름의 env보다 우선하고, 행을 지우면 env로
  돌아간다. `0071_provider_key_ciphertext`(2026-12-18)가 `value`를 `ciphertext`로 바꿨다 — 공용 `kortravelcommon.secrets.SecretCipher`
  (Fernet, key env `FOREST_CREDENTIAL_ENCRYPTION_KEY`)의 암호문만 두고 CHECK `ciphertext LIKE 'gAAAAA%'`로 평문을 막는다.
  `hint`는 저장 때 공용 `SecretStatus.from_value`로 만든 끝 4자(짧으면 null)로, 상태 조회가 복호화하지 않게 한다(common AC-16).
  0069~0070 동안은 값 저장이 꺼져 있어(503) 평문 행이 없었다 — 데이터 이관은 없다.
- `runtime_setting_audits`: 설정 변경 감사(`at`, `actor`, `action`, `payload`). 비밀 값은 `[REDACTED]`로만 남긴다.
- `admin_auth_events`: 관리 BFF가 남기는 로그인·로그아웃(`event_type` login/logout, `outcome` success/failure, 시도한
  `username`, `reason`, `client`). 최신순 조회는 PK 역순이다. 기록할 때 `ADMIN_AUTH_EVENT_RETENTION_DAYS`(기본 365일)보다
  오래된 행을 지운다(`ix_admin_auth_events_at`). 실패 기록은 관리 BFF가 프로세스마다 1분 20건(시도 초과 1건)으로 제한한다.

### 쓰기만 하는 인덱스·FK·중복 열 정리 (`0059_forest_write_diet`, 2026-12-11)

운영 `pg_stat_statements`·`pg_stat_user_indexes` 근거로, 행을 쓸 때마다 비용만 내고 읽는 곳이 없던 것을 지우고 대상별 영수증 조회
인덱스를 만든다(근거·전후 측정은 [journal 2026-12-11](../journal.md)).

- `raw_api_responses`: `(source, endpoint, received_at DESC, id DESC)`·`(source, received_at)`를 만들고 `source` 단독 인덱스를 지운다.
  장소 위치 보강·카카오 장소·항만 호출이 대상마다 마지막 영수증을 찾는 조회(누적 62만 회·평균 36 ms)가 이 인덱스를 쓴다.
- `fuel_price_snapshots`: `raw_item_json` 열을 지운다(그 수집 시점의 주유소 원본 전체를 유종마다 다시 써 행의 92%였고 코드는 읽지
  않았다). **수집별 원본 이력이 없어진다** — `fuel_stations.raw_item_json`은 수집마다 덮어써 마지막 원본만 남고, 오피넷 `raw_api_responses`에는
  본문 대신 건수만 남는다. 소유자가 2026-12-11 이 손실을 받아들였다(내부 시험 단계, 읽는 곳 없음). 열을 지운 뒤 `CLUSTER ... USING fuel_price_snapshots_pkey`로 표를 한 번 다시 써 공간을 돌려받는다. 사용 0~3회인 `ix_fuel_prices_latest_lookup`·`_station_collected`·`_product_collected`·`_product_observed`와
  `_collection_run_id`(저장 전후 개수 세기 전용 — 이제 `RETURNING (xmax = 0)`로 센다), `collection_runs` FK를 지운다.
  남는 인덱스: 기본키, 유일 키 `(fuel_station_id, source, product_code, observed_at)`, `(fuel_station_id, observed_at)`(가격 이력),
  통계 부분 인덱스 `(collected_at, product_code, fuel_station_id) INCLUDE (price, observed_at) WHERE price IS NOT NULL`.
- `fuel_latest_prices`: `snapshot_id` FK(CASCADE)·인덱스를 지우고 `fillfactor=50`. 수집마다 모든 행의 세대 표지(`collected_at`)와
  `snapshot_id`를 바꾸는데, 그 인덱스 때문에 HOT이 될 수 없었다. 원본 유가 행은 지우는 경로가 없다.
- `highway_incident_snapshots`: 같은 첫 열의 인덱스가 있는 `(collected_at)`·`(observed_at)` 단독 인덱스, 사용 0인 `(collection_run_id)`
  인덱스와 `collection_runs` FK를 지운다. 저장은 응답 하나를 묶음 문장 몇 개(최근 행 조회·재관측 `collected_at` 갱신·새 행 삽입)로 쓴다.
- `highway_traffic_five_minute_statistics`: 유일 키와 같은 열의 `ix_highway_traffic_five_minute_statistics_bucket_route`를 지운다.
- 수집 실행(`collection_runs`) 행은 지우지 않으므로 지운 FK의 `ON DELETE SET NULL`은 일한 적이 없다. `collection_run_id` 열은 감사용
  연결로 남는다(정합성은 쓰는 코드가 같은 transaction의 실행 id를 넣는 것으로 지킨다).

## 핵심 테이블

### 지도 좌표·돌발 최신 조회 인덱스 (`0026_forest_map_indexes`)

`fuel_stations`와 `rail_station_references`는 유효한 좌표 쌍만 포함하는 부분 B-tree
인덱스 `(longitude, latitude)`를 둔다. bbox 지도 조회와 저배율 좌표 집계가 상세 행 전체를
읽는 일을 줄인다. PostgreSQL에서는 수집 쓰기를 오래 막지 않도록 `CREATE INDEX CONCURRENTLY`로
추가하고, SQLite 테스트에서는 일반 인덱스로 만든다. 나머지 교통 좌표 테이블은 기존 좌표
인덱스를 사용한다. `highway_incident_snapshots(collected_at)`는 최근 24시간 돌발 관측만
가져오는 지도 쿼리가 오래된 이력을 반복 스캔하지 않도록 한다. 동시 인덱스 생성이 중단돼도
유효한 기존 인덱스는 재사용하고 invalid 인덱스는 제거한 뒤 재시도한다.

### KRIC 역 코드·매핑 JSON (`0027_kric_station_mapping_json`)

`kric_station_mapping_registry`는 `id=1` 단일 행으로 KRIC 코드 파일 전체를 `catalog_json`에,
안전한 자동 연결을 `automatic_mappings_json`에, 관리자 보정을 `manual_mappings_json`에
보관한다. SHA-256 지문에는 코드 카탈로그와 현재 기준 역의 ID·identity·운영기관·노선·역번호·역명이
포함되어, 자료 수집 중 기준 역 목록이 바뀌면 오래 열린 화면의 저장을 거절한다. 자료·매핑 갱신 시각도
함께 제공한다. PostgreSQL에서는 기준 역 수집의 DB 반영과 관리자 매핑 저장이 동일한 트랜잭션 advisory lock을
사용해 동시에 진행되지 않도록 한다. JSON 카탈로그는
운영기관·노선·역 이름과 각 코드를 모두 포함하며, `kric_station_codes`는 API 요청 코드와
시간표 수집에 사용하는 관계형 형태를 유지한다. 0027은 현재 활성 역 코드를 JSON으로 backfill하고
이후 KRIC 자료 수집 때 카탈로그를 갱신한다. 고유 `rail_station_id` 제약은 한 기준 역을
여러 KRIC 코드가 중복 점유하지 못하게 한다. 수동 매핑은 관리 API에서 현재 코드와 기준 역을
확인한 뒤 같은 트랜잭션에서 적용한다. 기준정보 전체를 다시 수집하면 자동 연결은 재계산하고
유효한 수동 연결은 코드 기준으로 다시 적용한다.

### 최신 유가 테이블 (`0022_fuel_latest_prices_table`)

`fuel_latest_prices`는 `(fuel_station_id, product_code)` PK의 일반 테이블이다. 원본
`fuel_price_snapshots`의 주유소·유종별 최신 `collected_at`, 동일 시각이면 최대 `id`
행(`snapshot_id`)과 가격·시각을 담는다. 유가 수집이 원본과 같은 트랜잭션에서 그 배치만
upsert하며, 더 오래된 배치는 기존 행을 덮지 못한다. `0018`~`0020`의 materialized view와
갱신 세대·체크포인트 열은 `0022`가 제거했다(배경은 `performance.md`).

항구 `ferry_ports`와 버스 `bus_terminal_references`의 관리자 좌표 보정은 새 장소를
만들지 않는다. 기존 행의 위도·경도와 `location_source=admin_manual`을 갱신하고
`raw_item_json._manual_location`에 마지막 근거·보정 시간·이전 좌표·수정 버전을 보존한다.
같은 코드·이름·지역의 기준정보 재적재 시 이 값의 우선순위가 높다. 이름·지역이 바뀌면
위치를 재검증하도록 해제한다. 전체 편집 이력은 별도 보관하지 않는다.

### 버스 시간표 저장본 (`0016_bus_timetable_snapshots`)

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
이 migration은 기존 테이블을 변경하지 않는 추가 전용이다. 운영 되돌림은 아래 검증 기록의
스키마 호환 후보를 준비해야 하며, 이전 이미지로 단순 교체하거나 새 저장본을 삭제하지 않는다.

[PR #52 후속 검증·배포 조건](../runbooks/pr52-journey-fixes.md).

운영 DB는 PostgreSQL 18(공용 instance)이며 모든 이벤트 시각은 timezone-aware UTC `TIMESTAMPTZ`로
저장한다. Alembic의 `0001_initial`이 기준 스키마이고, 테스트와 legacy import에서만
SQLite dialect를 허용한다.

### `airports`

- 공항 기본 정보
- 예: `GMP`, `CJU`, `PUS`, `ICN`

### `parking_lots`

- 공항별 주차장 정보
- 터미널, 카테고리, 원본 소스 식별자 포함
- 가능한 한 공항의 실제 사용자용 구획 이름을 그대로 유지한다.
- 예:
  - 김해국제공항: `P1 여객주차장`, `P2 여객주차장`, `P3 여객(화물)주차장`
  - 김포국제공항: `국내선 제1주차장`, `국내선 제2주차장`, `국제선 지하주차장`, `국제선 주차빌딩`

### `parking_snapshots`

- 주차 현황 스냅샷 저장
- 주요 필드:
  - `airport_id`
  - `parking_lot_id`
  - `observed_at`
  - `collected_at`
  - `occupied_spaces`
  - `total_spaces`
  - `available_spaces`
  - `congestion_label`
  - `congestion_ratio`

### `parking_fee_rules`

- 공항별/주차장별 요금 규칙
- 소형/대형, 평일/휴일 요금 계산에 사용
- 이름 있는 원천 규칙은 확인된 주차장에만 저장하며 매칭 실패를 공항 공통(NULL) 규칙으로 승격하지 않는다.
  과거의 이름 있는 공통 행도 계산에서 제외하고 원행은 삭제하지 않는다.
- `source_updated_at`은 KAC typed 요금의 수집 확인 시각이다. 인천은 원천의 게시 시각을 사용하되
  모든 `datetime`이 없거나 12자리 미만이면 수집 확인 시각을 대신 저장한다. 이 대체값을 실제 게시 시각으로 해석하지 않는다.
  API는 선택한 규칙의 최소 시각을 `rule_updated_at`으로 제공한다. 규칙 부재·평일/휴일 불완전,
  인천의 일 최대요금 누락·미지원 차량은 임의 금액 대신 미가용 응답으로 구분한다.

### `collection_runs`

- 수집 실행 단위 기록
- `(status, id)` 인덱스(0053): Dagster 회수·유가 진행 중 확인·교통 상태 실행 중 목록이 실행 중 행만 읽는다.
  질의는 `'running'`을 바인드 변수가 아닌 literal(`app.models.COLLECTION_RUN_RUNNING`)로 내 generic plan에서도 이 인덱스를 쓴다.
- `(trigger, started_at)` 인덱스(0053): trigger별 마지막 시작을 한 항목으로 읽는다(정체 경보·KRIC·일반철도·provider 상태).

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
- `(source, identity_key, observed_at)` unique로 반복 수집 중복을 방지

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
- 유종별 가격과 provider 갱신 시각은 `fuel_price_snapshots`에 저장(0059부터 항목 원본 열이 없다. 마지막 원본만 `fuel_stations.raw_item_json`에 남는다)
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
- 원천이 아닌 원장 행 두 개를 같은 표에 둔다(수집 상태 API의 `sources`에서는 뺀다): 공항 KAC 할당량(`airport_kac_quota`),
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
- `0017_bus_terminal_locations`는 nullable 위도·경도·위치 출처를 추가한다. 좌표쌍과
  국내 범위 제약 및 좌표 인덱스를 둔다. VWorld의 정확한 터미널명·시설 분류·시도
  단일 일치만 채택하고 원문 선택 결과를 `raw_item_json._vworld_place`에 보존한다.
- 도시·등급 목록은 수집 receipt의 수량으로만 남기고, 운행 시간표는 시간 민감 자료이므로
  별도 `bus_timetable_snapshots`에 저장한다.

## 주소·행정구역 값의 출처 — kor-travel-geo 미사용

본 서비스는 kor-travel-geo를 호출하지 않는다(이 절의 file:line은 2026-10-13 head `2b7b6bc` 기준이고,
경로는 `backend/app/` 기준이며 수집 서비스는 `backend/app/services/` 아래다).
`Settings`(`core/config.py:11-184`)에 geo URL·키 필드가 없고 geo 클라이언트도 없다. 좌표는
provider 원본(주유소는 Opinet `katec_x/y`·경위도 `services/forest_collection.py:1252-1255`, 휴게소·돌발은 provider
값 저장 `models.py:475-476`·`:238-239`, 공항은 `airports` 테이블에 좌표 없이 krairport 번들 좌표·소재지를 export
시점에 그대로 실음 `service_exports.py:255-259`)과 버스 터미널·항구 기준정보의 VWorld/Kakao 장소 검색·KOMSA 기항지
조회 보강(`services/place_targets.py:30-38`, `services/place_locations.py:151-154`,
`services/kakao_place_locations.py:207-212`, `services/rail_maritime_collection.py:537-575`; 옛 항만가이드라인
`data_go_kr_port_guideline` 좌표는 지도에서 제외하고 재적재 시 해제)으로만 채운다. 보강·보존·해제 규칙과 출처
표기(`location_source`, `raw_item_json._*`)는 [좌표 운영 규칙](../runbooks/port-coordinates.md)과 위 핵심 테이블
절(`admin_manual`)이 정본이다. 어느 경로도 kor-travel-geo를 거치지 않는다.

주소·소재지는 provider 문자열 그대로이고(`models.py:261,403-404,510,593,638`), geo에서 유도한 행정표준코드
(법정동·행정동·시군구)·PNU·지오코딩 시각·주소 데이터셋 버전 컬럼은 어느 테이블에도 없다(`models.py`;
`fuel_stations.sido_*/sigungu_*/dong_*`(`:266-271`)는 Opinet 검색 문맥이다 — 위 `fuel_stations` 절). 내부 export
응답 스키마(ADR-013, `schemas.py:748-900`의 `Export*`·`*ExportPage`·`AirportExportResponse` = `docs/openapi.json`의
`/v1/service/exports/*` 응답 컴포넌트)에도 행정코드·PNU 필드는 없다(공개 유가 API `FuelStationItem`/
`FuelStationResponse`의 `sido_value/sigungu_value/dong_value`는 위 Opinet 검색 문맥 값이다). 따라서 geo 주소
데이터셋 릴리스는 본 서비스의 저장 데이터·API 계약에 영향을 주지 않는다. Map의 forest place asset(주유소·휴게소·
공항)이 export 좌표를 reverse geocoder로 넘겨 만든 행정코드만 Map ADR-109·geo ADR-069(둘 다 2026-10-13 기준
**proposed, 미구현**)의 재지오코딩 대상이고(price·notice asset은 reverse를 넘기지 않는다 — 어느 asset이 넘기는지의
정본은 Map `dagster/assets.py`), 본 서비스 책임이 아니다 — 그 설계는 그 ADR이 정본이고 여기에 복제하지 않는다.

단, 하드코딩 시도 표 `_province()`(`services/place_locations.py:25-35`)와 KOMSA 대상 표
`PORT_CALL_TARGETS`(`services/rail_maritime_collection.py:51-71`)는 행정구역 개편(시도 명칭·통합) 때 사람이 갱신한다.
geo 릴리스는 이를 알려 주지 않는다.

### 주차 분석 누적 집계 (`0062_parking_analytics_rollup`, 2026-12-11)

공항 수집 run마다 기본 범위 사전집계(`analytics_caches`)를 다시 만들 때 공항별 원본 21일을 다시 읽지 않도록, 바뀐 관측 범위만 다시
계산해 두는 파생 표다(PARKING-ANALYTICS-INCREMENTAL, 근거·측정은 [journal 2026-12-11](../journal.md)). 코드는
`app/services/analytics_rollup.py`. 모든 시각은 UTC이고 22일(`ROLLUP_RETENTION`)보다 오래된 행은 갱신이 지운다.

- `parking_analytics_lot_slots`(주차장 × 10분 UTC 칸): 칸 시각 t의 값은 `[t-10분, t]`의 마지막 관측(시계열 bucket 값과 같은 규칙)과 그
  관측 시각. 창 하한은 "관측 시각 ≥ 하한"으로 거른다 — 하한으로 잘린 원본에서 계산한 값과 같다.
- `parking_analytics_lot_hours`(주차장 × UTC 1시간): 관측 수·잔여면 합·최솟값·최댓값(요일×시간 패턴). 14일 창 앞 1시간 미만 조각은 원본을 읽는다.
- `parking_analytics_observation_crossings`: 한 주차장의 연속한 두 관측 사이 임계치(10·50) 통과. 창 안 판정은 직전 관측 시각 ≥ 하한.
- `parking_analytics_series_crossings`: 10분 합계 시계열(공항 전체 `scope_lot_id=0`, 주차장별)의 하향 통과(임계치 인사이트). 창 하한
  근처 두 칸과 마지막 칸·최신 관측 항목은 갱신 때 직접 계산한다.
- `parking_analytics_dirty`: 다시 계산할 (주차장, 관측 범위). `parking_snapshots`의 문장 단위 trigger(INSERT·UPDATE·DELETE, PostgreSQL은
  TRUNCATE도)가 넣는다. UPDATE는 분석에 쓰는 열이 바뀐 행만 남긴다. `parking_lot_id IS NULL`은 전체 재구성 표지(migration이 하나 넣는다,
  TRUNCATE). 갱신은 공항 수집 advisory lock 아래에서 `DELETE ... RETURNING`으로 꺼내 같은 transaction에서 반영한다. 표지는 관측과 같은
  transaction에서 commit되므로 관측 id·commit 순서에 기대지 않는다. SQLite(개발·시험)는 `create_all` 뒤 같은 trigger를 건다.
- 같은 관측 시각의 중복은 분석과 같은 소스 우선순위로 한 행만 쓴다. 칸·묶음이 UTC 격자라 설정 시간대 오프셋이 정시 단위여야 한다
  (Asia/Seoul). 아니면 갱신이 예전처럼 원본 21일로 계산한다(`rollup_supported`).
- **계산 규칙을 바꾸는 코드 변경은 migration에서 전체 재구성 표지를 넣는다**(`INSERT INTO parking_analytics_dirty (parking_lot_id) VALUES (NULL)`).
  표가 낡아도 스스로 다시 맞추지 않는다.
- `parking_analytics_rollup_state`(한 행): 마지막 갱신이 본 trigger 정의 지문(pg_trigger·함수 xmin). 바뀌면(꺼졌다 켜짐 등) 전체 재구성한다.
  trigger가 없거나 꺼졌거나 갱신 세션이 `session_replication_role <> origin`이면, 시간대가 맞지 않으면, 누적 집계 갱신이 실패하면(PostgreSQL은
  savepoint로 되돌림) 그 갱신은 예전처럼 원본 21일로 계산한다(결과 metadata `analytics_rollup_fallback`). 앞의 둘은 표지를 재구성 표지 하나로 줄인다.
  다른 세션이 trigger를 지나친 쓰기(replica 역할, 데이터만 복원)는 알 수 없으므로 그 뒤에는 재구성 표지를 손으로 넣는다(deployment.md 0062 절).
- `analytics_caches.payload_digest`: 정렬한 JSON의 SHA-256. 갱신은 payload 본문을 읽지 않고(예전에는 갱신마다 전체 payload를 읽었다) 같은
  결과의 재기록을 건너뛴다.

### 7일 시계열을 읽을 때 칸 표에서 (`0063_parking_series_from_slots`, 2026-12-12)

- 사전집계 payload에는 생성 시각(`generated_at`)을 넣지 않는다. 시계열·임계치 인사이트 응답의 `generated_at`은 읽을 때 행을 쓴
  시각(`analytics_caches.updated_at` — 갱신이 `generated_at`과 같은 값으로 쓴다. 예전 payload의 `generated_at`과 같다)으로 채운다 — 내용이 같으면 `payload_digest`가 같아 본문을 다시 쓰지 않는다.
- `parking_analytics_airport_slots`(공항 × 10분 UTC 칸): 그 칸 값이 있는 주차장의 잔여·점유·전체면 합과 주차장 수. 갱신이 주차장 칸을
  다시 계산한 범위(`_recompute_series_crossings`가 이미 읽는 공항 칸 범위)에서 같이 다시 쓴다. 칸 값이 없는 칸은 행이 없다. 22일 보존.
- 누적 집계 경로의 7일 시계열 행(`metric='timeseries'`)은 payload에 범위 정보만 두고 항목(`items`)을 저장하지 않는다. 읽는 쪽
  (`analytics_cache.cached_payload` → `analytics_rollup.load_timeseries_items`)이 칸 합계(공항 전체는 공항 칸 합계 + 창 하한 바로 뒤 칸 하나만
  주차장 칸에서 관측 시각으로 걸러 합한 값, 주차장은 주차장 칸)·주차장별 최신 칸(주차장마다 기본키 역방향 max)과
  `parking_analytics_rollup_state.synced_at`을 한 문장으로 읽고, 행의 `updated_at`과 `synced_at`이 같을 때만 항목을 만든다. 칸 표는 갱신
  transaction 안에서만 바뀌고 그 갱신이 모든 사전집계 행의 `generated_at`·`updated_at`과 `synced_at`을 같은 값으로 쓰므로, 같으면 칸 표가 그 생성 시점
  그대로다(결과는 그때 원본으로 계산한 시계열과 같다). 다르면 행을 다시 고르고(사이에 갱신 commit), 그래도 다르면(갱신에서 빠진 범위 —
  비활성 주차장 등) 사전집계 없음으로 보고 원본으로 계산한다.
- 원본 계산 대체 경로(`analytics_rollup_fallback`)는 예전처럼 항목을 저장한다(칸 표를 믿지 않는다).
- `parking_analytics_rollup_state.lot_count`·`lot_id_sum`: 동기화 때의 `parking_lots` 행 수·id 합. 주차장 삭제(CASCADE)는 갱신 밖에서 주차장 칸을
  지워 공항 칸 합계와 어긋나게 하므로, 읽는 문장이 지금 값과 다르면 칸 표를 쓰지 않는다(다음 갱신까지 원본 계산).
- 0063은 공항 칸 합계를 주차장 칸에서 바로 채우고 재구성 표지를 넣지 않는다. 새 코드는 `synced_at`이 비어 있으면(0063 직후 첫 갱신)
  공항 칸 합계를 주차장 칸에서 통째로 다시 만든다 — migrate와 새 이미지 사이 옛 코드 갱신이 주차장 칸만 바꿨어도 맞춘다.
- 요일×시간(14일)은 그대로 저장한다 — 지금 시각의 묶음이 관측마다 바뀌어 run마다 본문을 다시 쓴다(행 58개 × JSONB 약 3.5 KB).

## 분석 데이터 처리 원칙

- 현재 조회는 원본을 사용한다. `0036`의 영구 10분 통계는 선행 저장이며 아직 조회 전환을 하지 않았다.
- 최근 7일 10분 시계열은 `parking_snapshots`에서 조회 시점에 계산한다.
- 같은 10분 구간 안에서 주차장별 최신 상태를 사용해 공항 합산 값을 만든다.

## Query indexes

Alembic migration이 PostgreSQL 인덱스를 생성한다. SQLite 테스트에서는 같은 모델을
사용하되 dialect 호환 인덱스 생성만 수행한다.

- `parking_snapshots (airport_id, parking_lot_id, observed_at)`은 공항별 이력·분석 범위 조회에 쓴다.
- `parking_snapshots (airport_id, parking_lot_id, observed_at DESC, id DESC)`는 `/v1/parking/current`의 주차장별 최신 행 선택에 쓴다.
- `parking_snapshots (airport_id, observed_at) INCLUDE (parking_lot_id, id, collected_at, source, occupied_spaces, total_spaces, available_spaces)`는 30일 원본 이력의 순위·응답 열을 포함한다.
- `parking_snapshots (collected_at)`은 수집 신선도에 쓴다.
- `parking_snapshots (collection_run_id)`와 `raw_api_responses (collection_run_id)`는 최근 수집 실행 요약에 쓴다.
- `raw_api_responses (source, endpoint, received_at DESC, id DESC)`는 대상별 마지막 영수증, `(source, received_at)`은 원천별 하루 호출 수(0059).

통합 교통정보 조회를 위해 다음 인덱스를 함께 둔다.

- `highway_traffic_snapshots (observed_at, route_no, direction)`·`(route_no, observed_at, direction)` INCLUDE (speed, free_flow_speed).
  `(route_no, observed_at)`·`(conzone_id, observed_at)`는 0053에서 지웠다(운영 사용 0회, 시간 우선이 아닌 키가 5분 묶음 INSERT의 WAL을 키움).
- `highway_incident_snapshots (route_no, observed_at)`·`(observed_at, route_no)`는 이력 읽기, `(collected_at)`은 보존 정리에 쓴다.
  0066은 옛 현재 집합용 `(source, collected_at)`·`(collected_at) INCLUDE (...)`를 제거한다.
- `highway_incidents (last_seen_at)`은 활성 집합·지도·통계에 쓴다.
- `fuel_stations (sido_value, sigungu_value)` 및 `last_seen_at`
- `fuel_price_snapshots (fuel_station_id, observed_at)`과 통계 부분 인덱스(`(product_code, observed_at)` 등 쓰기 전용 넷은 0059에서 지웠다)
- `ferry_timetable_snapshots (source, departure_port_id, service_date)` 및 `service_date`

## Migration and backup contract

- 기존 SQLite를 옮길 때는 `scripts/migrate_sqlite_to_postgres.py`를 n150에서 실행한다.
- exact dump를 얻지 못하면 `scripts/migrate_http_history.py`로 관측 시계열을 먼저
  가져오고, 원본 응답·collection run·fee rule 보존 한계를 `docs/journal.md`에 기록한다.
- 백업은 PostgreSQL custom format(`pg_dump -Fc`)이며 복원 전 자동 pre-restore backup을
  생성한다.

## 좌표 기반 파생 주소

`0025_reverse_addresses`에서 `reverse_address_entries`와 `reverse_address_control`을 추가한다.
`provider_id`·`target_key` 복합 식별자로 현재 좌표의 주소·행정구역·확인일·다음 갱신일과 오류/backoff를 분리 보관하고,
제어 행은 수동 cycle·커서·만료 lease를 보관한다. 원천 주소·좌표·관리자 설정과 과거 관측은 변경하지 않는다.
달력 6개월 갱신, VWorld 우선·Kakao fallback, 수동 실행과 복구 계약은 [구현 가이드](../reverse-address-refresh.md)를 따른다.


## Map T2 교통 current 후보 (0030, 기본 OFF)

`highway_traffic_current_states`는 `(source,scope_key)`별 정상 완결 generation·DB run 순서·확인 시각·member_count를 보존한다. `scope_key`는 route/conzone 설정 fingerprint이며 다른 필터 집합을 섞지 않는다. `highway_traffic_current`는 같은 source/scope/identity의 typed 최신 값과 generation membership을 보존한다. 데이터 winner는 `(observed_at,collected_at,snapshot_order)`다. 같은 관측의 정상 재수집 INSERT0도 확인 generation을 전진시킨다.

현재 표는 raw JSON을 복사하지 않는다. 가변 history가 나중에 정정되더라도 승인 current 값이 바뀌지 않도록 작은 DTO 열을 별도로 보존한다. `snapshot_id`는 nullable FK/SET NULL lineage이고, 원래 PK 순서인 `snapshot_order`는 유지한다. 원본 이력을 정리해도 typed current/membership/성공 개수는 사라지지 않는다. current와 이전 membership의 GC·frozen snapshot 보존은 후속이며 기존 이력 보존 정책을 변경하지 않는다.

수집 raw·성공 상태·history·current·통계는 같은 source transaction에서 확정하고 기존 owned worker fence를 유지한다. 늦은 옛 run의 membership 전진은 DB run ID로 거부한다. 정상0/급감은 T5의 provider 완결 guard를 통과한 경우에만 입력한다. rollback은 head/point도 함께 되돌리고 초도 backfill은 새 정상 수집에서만 만든다. `FOREST_MAP_CURRENT_ENABLED=false`가 기본이며 비용/완결/복구 수용 뒤 명시 opt-in한다. 이 모델은 아직 REST·frozen HTTP 페이지·주차/T3 구현을 뜻하지 않는다.


## Map service export 고정 snapshot (migration0031)

`service_export_snapshots`는 UUID handle·kind/scope/source generation·실제 원천확인시각·
15분TTL·건수·DTO SHA256을 보존한다. `service_export_snapshot_items`의 복합PK는
(snapshot_id,ordinal)이고 payload에는 raw 없이 작은 typed DTO만 저장한다. 부모삭제는
CASCADE이다. 최초 freeze만 typed current를 읽고 이후 페이지는 이 복합PK index를 쓴다.
원천/이력/통계 정본으로 쓰거나 기존 보존정책과 연동하지 않는다.


## 기준정보 성공 membership (migration0032)

`reference_export_states(kind,scope_key)`는 source별 성공 generation·native run 순서·
실제확인시각·작은 member PK 목록과 완결 proof, 최근 실패를 저장한다. 원천 row/upsert와
같은 transaction으로 확정한다. 실패 뒤 성공 집합·확인시각은 유지한다. 초도 backfill 없이
새 완결 수집부터 생성하고 API는 이 목록의 명시된 PK만 읽는다.


## 배편 원천별 정상 저장본 (migration0035)

`ferry_reference_snapshots`는 dataset PK(4개 원천 CHECK), nullable JSONB 정상 응답,
TIMESTAMPTZ 최근 시도, nullable 실패 종류를 보존한다. 원천별 bounded 응답을 원자 교체하며
항구·운항시간표 natural key에 합치지 않는다. 실패와 취소는 이전 성공 응답을 지우지 않는다.
상세는 [VadaHub 통합 계약](../reports/2026-10-24-vadahub-ferry.md)을 따른다.

## 일반철도 조회 캐시 (migration0034)

`general_rail_query_snapshots`는 `(operation,request_key)` PK와 fetched_at index, JSONB 정상 응답을 보존한다.
operation은 catalog/stations/timetable/station_guide CHECK로 제한한다. TAGO와 코레일 공개 안내의
source 식별자를 섞지 않으며 실패·인증키·원문 오류는 저장하지 않는다. 32일 경과 캐시만 정리하고
수집 원천/이력과 분리한다. 주차 패턴 집계는 기존 airport_id/observed_at cover index를 이용해
선택 요일·시간대만 읽는다. 상세 TTL·표본 기준은 [검증 원장](../reports/2026-10-24-forest-user-journeys.md)을 따른다.

## 0037 지역 유가·철도 일일 수집

fuel_region_summaries는 성공 수집 세대별 시도·시군구·유종의 영구 요약이며 공개 포인터와 같은 트랜잭션으로 발행한다. fuel_statistics_daily의 이전 7일 보관 제한은 제거하고 조회 창은 2026-11-13부터 마지막 공개일 포함 30일이다. 일별 metrics_json에는 정상 수집 세대의 최저가 10곳과 이름·주소·좌표를 함께 저장한다. 과거 순위·극값 누락은 재계산하지 않고 미제공으로 구분한다. kric_timetable_attempts는 역/운행 기준별 24시간 요청 원장이며 pending/stored/no_data/error 결과와 호출 시각을 보존한다. 예외로 저장본이 한 번도 없는 역/운행 기준이 KRIC 두 조회 모두 03이면 7일 뒤에 다시 묻고, 그 재확인은 만료된 저장본 갱신보다 뒤에 둔다. 예산 때문에 대체 조회 전에 멈춘 기준은 확정이 아니므로 pending으로 남긴다(2026-12-11). 강제로 다시 물으려면 해당 행의 attempted_at을 7일 전으로 되돌리거나 행을 지운다. 03 응답은 정상 저장 시간표를 덮어쓰지 않는다. [상세 계약](../design/2026-11-01-rail-daily-fuel-summary.md).

## 0038 철도 시간표 원천 구분

`kric_timetable_attempts.provider`는 kric/humetro CHECK와 kric 기본값을 갖는다. 기존 역/요일 PK와 24시간 요청 원장을 유지하며 원천 전환 때만 이전 원천의 자료 없음과 새 요청을 구분한다. 정상 저장본의 24시간 재사용은 원천 전환으로 무효화하지 않는다. 새 원천 이력이 있으면 downgrade로 열을 제거할 수 없다. 부산 공식 분 단위 시간표는 기존 JSONB snapshot에 원천·원문 시각·행선지를 함께 보존하며 초·도착시각·열차번호를 만들어 넣지 않는다.

## 0039 시간표 파서 버전

요청 원장의 nullable `provider_revision`은 SDK의 실제 파서 버전을 보존한다. 기존 행은 NULL로 남긴다. 정상본은 24시간 재사용하고 같은 파서의 실패는 재조회하지 않는다. 파서가 수정됐을 때 이전 파서의 error만 한 번 다시 읽으며 인증·할당량 전역 보호는 유지한다. 원 실패 CollectionRun·RawApiResponse를 삭제하거나 정상으로 바꾸지 않는다. 새 원문 기록에도 파서 버전을 남긴다.

## 참조 export 입력 revision (0043)

`reference_export_input_revisions`는component(PK),epoch(UUID문자열),revision(bigint)의9행이다.
epoch는migration설치별로새로발급하고revision은원본transaction의statement trigger가증가시킨다.
원본삭제나보존정책을바꾸지않는다.7개입력표에9개component별INSERT/UPDATE/DELETE/TRUNCATE
trigger36개를두며,UPDATE전후의export관련투영만비교한다.주소payload의JSON/JSONB와좌표float비트도
원본fingerprint와동일하게비교한다.트리거가 붙은 표와 투영은0043에동결하고계약시험으로모델drift를막는다.

reader는head/release/kind와component별epoch/revision을키로사용한다.
관계없는PG commit은메모를무효화하지않고관련입력변경은다음RR에서즉시감지한다.
revision행누락은503이다.카운터행의UPDATE잠금이생기므로원본collector/API의기존lock/statement상한을
유지하며9행전체를단일전역counter로합치지않는다. [구현·시험·한계](../reports/2026-11-18-read-performance.md).

0061의 `reference_export_revision_memos`(memo_key PK, kind, revision, created_at)는 같은 키(입력별 epoch/revision·코드 지문·종류·head)로
계산한 입력 revision을 프로세스 밖에 둔다. 값은 행 해시 그대로이고 종류마다 최근 16행만 남긴다. 표를 비워도 다음 계산이 다시 채운다.
키에 0043 trigger·함수 정의의 xmin을 넣고, trigger가 모두 켜져 있고 `session_replication_role = origin`일 때만 읽고 쓴다
(trigger 우회 쓰기 뒤에는 표를 비운다 — ADR-016 사실 갱신 2026-12-11).

## 수집 상태 표의 장소 revision (0048)

0045는 장소 입력 표마다 문장 trigger `kt_places_revision`을 달아 `reference_export_input_revisions`의 표별 행을 쓰기 문장마다
올린다. 그 행 잠금은 commit까지 남아 같은 표의 writer를 한 행에 줄 세운다. `forest_collection_states`는 모든 수집기가
claim·성공·실패마다 쓰는 표라 서로 다른 수집기의 상태 쓰기가 직렬화됐다(운영 lock_timeout 38건). 0048은 이 표의 trigger 4개를
지우고, `place_map_cache`는 이 표만 같은 REPEATABLE READ snapshot 안의 내용 digest(`sha256(string_agg(row_to_json))`)를 캐시 키에
넣는다. `places.forest_collection_states` component 행은 옛 이미지 호환을 위해 남긴 죽은 행이다(downgrade는 epoch를 바꾸고
trigger를 되살린다). 다른 입력 표는 0045 그대로다.

## 장소 읽기 정렬·최근 돌발 covering index (0044_places_read_indexes,후보)

fuel_stations의 (last_seen_at DESC,id DESC)는 최신 시각 동률의 ID 정렬까지 지원한다.
highway_incident_snapshots의 collected_at INCLUDE(id,source,identity_key,observed_at)는
최근24시간의 최신 winner 후보를 payload heap 없이 읽을 수 있게 한다. visibility map에 따라
heap fetch가 필요할 수 있었다. ADR-020의 사건 행 도입(0066)으로 돌발 covering index는 제거한다.
최신 상태를 선택한 뒤 위치를 거르는 순서는 유지한다.
0044는 일반 transactional index2개만 생성/삭제하며 PG lock2초·각 statement120초를 적용한다.
부모 SDK pause/drain 뒤 적용할 후보이며 운영 반영은 미실행이다.
[실제 PG 동등성·원복·측정 한계](../reports/2026-11-18-places-read-indexes.md)를 따른다.
