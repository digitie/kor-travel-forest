## 2026-12-21 — 교통 상태를 Forest 전용 Valkey로 이전

- Map의 교통 상태 6종과 충전소 조회를 Forest가 갱신하고 제공하는 방안을 구현한다. 주유소와 충전소 웹은 동일한 서비스에서 조회하고 원천 이력은 유지한다.
- 전환 전 단계다. 전체 자료의 메모리·갱신 비용과 데이터 불일치, 장애 시 조회 경로를 검증하기 전에는 운영 조회를 전환하지 않는다.
- 다음: 기존 주유소·충전소 목록과 상세, 세대와 경계 검색, 기간 이력, 접근 권한, 성능 및 저장소 장애를 대조한다.

### 저장소 격리

- 공유 배포 API에만 선택 설정을 넣었다. 로컬 인증 연결과 행 서명·크기·만료·시간 제한을 두고, 실패 시 잠시 우회한다. 공용 관측 리더는 상태용이므로 응답 데이터는 별도 클라이언트를 쓴다.
- WSL ext4에서 기존 Python 3.12 시험 환경과 로컬 redis 8.2.1 재사용. backend에서 uv lock --check --offline 및 python -m pytest -q tests/test_forest_valkey.py 성공(각 exit 0, 3건). CodeGraph 대신 rg와 시험 사용. 운영·이미지 빌드 NOT_RUN(범위 밖).
- 다음: 게시 행 투영과 원장 대조를 연결한다.

### 현재 조회 연결

- 충전소 목록·상세와 서비스 공급은 충전기 투영을 공유한다. 주유소 목록·비교·전용 지도와 서비스 공급은 표시명·시설을 공유하고 반경·화면 순위는 통계 세대별 가격을 읽는다. 휴게소·휴게소 유가·음식·돌발은 공급 API, 공항 명칭은 장소 API에 연결했다. 이력과 수동 유가 판정, 좌표·전화·원문, 공항 정적 번들은 원래 경로를 유지한다.
- 기존 환경에서 python -m pytest -q tests/test_forest_valkey.py tests/test_ev_stations.py 변경 전 기준 18건과 추가 충전소 시험 1건 성공. 로컬 한정 pytest fixture로 open_store를 메모리 대역으로 고정해 반경·페이지·공급 5건, 동일 세대 정정·접근 제어·메뉴·비교·지도·공급 본문 일치 13건 성공(각 exit 0). PostgreSQL·실제 Valkey 성능과 운영 대조 NOT_RUN(합성 시험 범위).
- 다음: 사전 적재와 세대 중첩 메모리 예산을 확인하고 전환 조건을 문서화한다.

### 주유소 유효 가격

- 기존 장소 revision 증명에서 주유소·최신 가격·수동 갱신 트리거와 다음 만료 시각을 묶어 지도와 관리자 목록의 유종 전체를 공유한다. 증명 실패 또는 특정 유종 목록은 SQL로 조회한다.
- python -m pytest -q tests/test_forest_valkey.py tests/test_ev_stations.py::test_shared_station_projection tests/test_fuel_viewport_ranking.py::test_shared_rank_keeps_sql_population_and_detects_same_stamp_edits tests/test_service_exports.py::test_station_projection_never_grants_export_or_retains_raw 성공(9건, exit 0). 별도 메모리 대역으로 기존 수동 갱신·이력 분리, 동일 건수 순위 교체와 EV 세대 오류 등 10건 성공(exit 0).
- 다음: 선택형 사전 적재와 메모리 예산을 검증한다.

### 별도 사전 적재와 용량

- backend에서 python -m pytest -q tests/test_forest_valkey.py 성공(7건, exit 0). 쓰기 누락 중단과 적재 뒤 상세 재사용을 대조했다. PYTHONPATH=. python tests/benchmarks/forest_valkey.py 성공(exit 0). 합성 두 세대의 키와 서명 포함 값은 92719442 B다. 서버 메모리 실측은 아니다.
- 다음: docs/architecture/forest-valkey.md의 원장 대조와 부하 검증 및 독립 리뷰 2건이 필요하다. 운영·신규 빌드·소비자 제거 NOT_RUN(범위 밖).

### 교통 직접 공급 계획과 응답 계약

- 소유자 요청으로 Map 중계 의존을 종료한다. 기존 12개 경로와 응답, 휴게소 별칭·방향·메뉴, 세대·접근 경계를 Forest에서 제공한다. 기존 소비 경로의 운영 중지는 새 경로 검증 이후다. 저장 장소 ID는 공용 feature 모듈만 호출하고 구현을 복제하지 않는다.
- backend에서 python -m pytest -q tests/test_forest_ids.py 성공(1건, exit 0). 공용 정식 핀 대조 NOT_RUN(후보 대기).
- 다음: 실제 공급 라우터와 게이트웨이 및 PostgreSQL 읽기를 검증한다.

### 공용 분류와 상태 색인

- Common 1.10.0 후보 소스로 make_feature_id, GeoPoint, 분류표, 공지 유형을 연결했다. 기존 Map 함수와 합성 주유소·휴게소·돌발·공항 ID 4건 대조 일치. 서비스 토큰·좌표·원문은 공유 캐시 키와 값에서 제외한다.
- backend에서 python -m pytest -q tests/test_forest_ids.py tests/test_service_forest.py::test_index_generation_and_bounds tests/test_forest_production_ports.py::test_gateway_and_admin_capability_use_current_api_port 성공(3건, exit 0). 초기 옛 휴게소 시험은 빈 노선·방향 구분자가 없는 잘못된 키로 실패하여 시험값을 수정했다.
- 다음: 직접 공급 통합 시험과 API 정본, 별도 보안 리뷰. 의존성 고정 NOT_RUN(소유자 담당).

### 교통 직접 공급 경로와 접근 경계

- 내부 12개 경로와 게이트웨이를 연결했다. 본문 해석 전 export 토큰과 실제 peer 검사, 쿼리 로그 가림, near-batch만 POST, 별도 읽기 시간 상한을 적용했다. 기존 OpenAPI 경로·스키마 변경 없이 12경로와 43개 스키마를 추가했다.
- WSL ext4 기존 venv와 Common 후보, 합성 SQLite에서 초기 129건 중 128건 성공. 유일한 실패인 구 휴게소 키 시험 수정 후 backend에서 python -m pytest -q tests/test_service_forest.py tests/test_export_openapi.py tests/test_forest_ids.py tests/test_forest_production_ports.py::test_gateway_and_admin_capability_use_current_api_port 성공(9건, exit 0). 교통 경로의 원격 peer 거절 시험도 통과했다.
- python -m pytest -q tests/test_gateway_guard_rails.py tests/test_service_exports.py::test_gateway_requires_consumer_allowlist_for_service_exports tests/test_forest_rest.py tests/test_forest_valkey.py 성공(78건, exit 0). python ../scripts/export_openapi.py --check 성공(exit 0).
- 다음: Common 1.10.0 고정 뒤 CI PostgreSQL·nginx 실제 probe 및 보안·계약 독립 리뷰 필요. Docker·실서비스·운영 전환 NOT_RUN(권한 범위 밖).

### 공용 마커 실연결과 옛 휴게소 추천 보존

- Common 후보의 주유소·공항·돌발·휴게소 마커 필드를 사용한다. 유가는 기존 응답대로 ID만 공용 함수에서 얻는다. 임시 식별자 어댑터를 제거했다. 기존 Map에서 산출한 다섯 종류의 합성 ID와 대조했다.
- 옛 휴게소 ID는 상세 응답의 메뉴 소속에도 적용한다. 정본과 짝 주유소의 데이터는 수정하지 않는다. 추천만 변경되어도 재생성된 색인 세대에 반영한다.
- WSL ext4 기존 환경과 cf322에서 backend 기준 python -m pytest -q tests/test_forest_ids.py tests/test_forest_rest.py tests/test_service_forest.py tests/test_export_openapi.py 성공(18건, exit 0). 추천 단독 변경과 동일 이름 다중 후보 2건 재시험 성공(exit 0). python ../scripts/export_openapi.py --check 성공(exit 0). 응답 스키마 변경 없음.
- 다음: Pinvi와 별칭 교차 검토. 실제 배포·정식 공용 핀 NOT_RUN(소유자 담당).

### 시각이 빠진 서로 다른 돌발 사건

- 같은 날·노선·방향·지점·유형에 시각이 없고 문구만 다른 두 사건으로 전체 목록 503을 재현했다. 활성 집합에서 키가 겹치는 사건만 원장 identity_key의 SHA-256으로 분리한다. 모호한 옛 ID의 상세는 404이고 다시 단독이 되면 원래 ID가 돌아온다. 정상 건·수집·권한·응답 필드는 유지한다.
- WSL ext4 기존 환경과 Common 후보에서 backend 기준 python -m pytest -q tests/test_service_forest.py -k partial_incident 수정 전 1 실패(503), 수정 후 1 성공. 역순·제3 사건·세대 커서 409·두 상세·근처 검색·단독 복귀를 확인했다. 실자료와 운영 전환은 미실행.

- Common Python 1.10.0 제작본 `dae61aeb`과 소비자 정책을 고정했다. 프런트 패키지는 1.7.3을 유지한다.
- 일괄 조회 경로가 nginx 기본 해시 버킷을 초과해 128바이트로 조정했다. 고정 이미지에서 설정 검사를 통과했다.
