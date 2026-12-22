# tasks.md — kor-travel-forest 백로그

진행 중·예정(`[ ]`) task만 둔다. 한 항목은 `ID / 우선순위 / 담당` + 1~3줄, 자세한 내용은 링크로 본다. 완료·폐기는
[`tasks-done.md`](tasks-done.md)로, 현재 진척은 [`resume.md`](resume.md)에 쓴다(규칙 [`tasks-rule.md`](tasks-rule.md)).
2026-11-30 정리 전 원문(긴 본문·옛 정산 절)은 [보관본](audits/2026-11-30-tasks-ledger-archive.md)에 그대로 있고, 항목별 판정은
tasks-done "2026-11-30 — tasks.md 정리"에 있다. 운영은 Odroid(n150 퇴역)다. 2026-11-28 348048d 배포부터 11-24~11-27 코드가
운영에 들어가 있으므로(tasks-done FUEL-HISTORY-VERIFY) "배포 뒤 확인" 항목은 지금 확인할 수 있다.

## Forest 전환 — 숲·산 데이터의 원천으로

자세한 순서와 근거는 [숲·산 데이터 이전과 교통 데이터 정리 계획](plans/forest-data-migration.md)이 정본이다. 이 절 아래의 나머지 항목은
transport에서 복사해 온 것이며 FOREST-TRANSPORT-REMOVAL에서 정리한다.

- [ ] **FOREST-SOURCES-MIGRATION / P1 / Forest·Map** — Map의 숲·산 수집(휴양림·수목원·산림복지, 등산로·둘레길·숲길, 국립공원, 산사태)을 옮긴다.
  코스 계산과 중복 규칙도 함께 가져온다. 선행: 가져오기·정리 PR 병합.
- [ ] **FOREST-TRAIL-SOURCES / P1 / Forest** — 숲길 지점과 GPX 코스를 처음부터 forest에서 수집한다(Map #1709에서 옮긴 과제). 페이지 이어받기,
  504 대기, 주소 재조회 방지, 100대 명산 대표 코스 유지가 핵심이다. Map 운영에는 데이터가 없어 이전 작업은 없다.
- [ ] **FOREST-TRANSPORT-REMOVAL / P1 / Forest** — 남은 교통 데이터(항공, 철도, 고속도로, 휴게소, 유가, 버스, 여객선)를 하나씩 지운다. 유가는
  산림 공개 화면을 만든 뒤 마지막에 지운다. 선행: FOREST-SOURCES-MIGRATION의 첫 수집기.
- [ ] **FOREST-DOCS-CLEANUP / P1 / Forest** — transport의 작업 이력과 교통 전용 문서를 코드 삭제에 맞춰 지우고, Map에서 옮겨 오는 기능의
  문서를 forest에 맞게 더한다. 코드와 시험이 읽는 문서를 먼저 확인한다.
- [ ] **FOREST-N150-DEPLOY / P1 / Forest·Manager** — 포트와 배포 스크립트를 n150(amd64)에 맞추고 배포한다. 포트는 `12400`번대(transport와 같은 끝자리). 선행: 숲·산 수집기 하나 이상, 교통 수집 중단, Manager 등록.
- [ ] **FOREST-MAP-EXPORT / P2 / Forest·Map** — Map이 forest의 내보내기로 받게 한다. `feature_id`가 그대로인지 전부 비교한 뒤 Map의 직접 수집을 끈다.
- [ ] **FOREST-PINVI-DIRECT / P2 / Forest·PinVi** — 상세부터 직접 읽고, 새 결정 기록 뒤 지도와 검색도 직접 읽는다. 저장된 여행 장소의 id 연결이 먼저다.
- [ ] **FOREST-MAP-REMOVAL / P3 / Map** — PinVi 직결이 안정된 뒤 Map에서 숲·산 항목과 그 문서를 지운다.

## P0/P1 — 지금 할 일

- [ ] **PARKING-ANALYTICS-INCREMENTAL-0062 / P1 / 배포 담당** — 0062 배포(0059~0062 묶음 배포의 마지막 버전). 첫 공항 갱신이 22일
  재구성(운영 30~120초 예상). 배포 뒤 1주: 21일 원본 조회 0회, 공항 run의 사전집계 갱신 시간·DB 시간, 사전집계 경보 `ok`. [journal](journal.md) 2026-12-11.
  후속 시계열 payload UPDATE는 0063(아래)에서 고쳤다.
- [ ] **PARKING-ANALYTICS-PAYLOAD-0063 / P1 / 배포 담당** — 0063 단독 배포(운영은 0062, 2026-12-12 배포; T4·#374, deployment.md "0063 단독 배포" —
  quiesce 필수). 7일 시계열을 읽을 때 칸 표에서 만들고 payload에서 생성 시각을 뺐다. 첫 공항 run `rollup.airport_slots_backfilled: true`. 배포 뒤 하루: `UPDATE analytics_caches ... payload_json=` 공항 run당 약 172 → 약 60회(요일×시간 58행이
  남는다 — 지금 시각 묶음이 관측마다 바뀐다), 공개 `/v1/dashboard/analytics` p95가 배포 전과 같은 범위, 칸 표 읽기 문장 평균.
  [journal](journal.md) 2026-12-12. 남은 것(선택): 요일×시간 payload(행당 JSONB 3.5 KB)도 1시간 묶음 표에서 읽을 때 만들 수 있으나 창 앞 1시간
  미만 원본 조각을 읽는 시점 일관성이 필요하다.
- [ ] **HIGHWAY-HOTSPOT-T5-VERIFY / P1 / 배포 담당** — T5(`claude/t5-highway-db-hotspots`, 스키마 변경 없음) 배포 뒤 하루: `pg_stat_statements`에서
  돌발 최근 행 문장(`unnest … JOIN LATERAL … highway_incident_snapshots`) 평균이 수 ms·읽기 블록 ≈0(이전 20~34초), 교통 이력 쌍 문장(`observed_at = $2 AND identity_key = ANY ($3::VARCHAR[])`,
  드물게 `JOIN unnest(…)`) 평균·계획 시간(이전 0.56~1.08초, 6번째 실행 일반 계획 생성 약 2.6초). 당일 분할 통계가 지금 시각을 몰라 묶음 문장이
  `(observed_at, route_no, direction)` 인덱스를 고른다(버퍼 253) — 유일 키보다 나쁘면 당일 분할 analyze 주기를 본다, forest DB 시간 비중. [journal](journal.md) 2026-12-12.
- [ ] **INCIDENT-IDENTITY-SERIESNM / P1 / Forest·Map** — [#383 병합](https://github.com/digitie/kor-travel-transport/pull/383).
  사건 identity·상태 이력과 이관, 시험·문서 및 Map 계약을 확인했다. 계보는 Console 원장 #380 0064 → 브리지 #381 0065 → 돌발 0066이다.
  병합된 소스의 CI·리뷰·복원본 이관을 확인한다. 운영 적용과 배포 뒤 활성 집합 검증은
  [0066 런북](runbooks/deployment.md#돌발-사건-이력-재구성-pr-383)을 따른다.
- [ ] **INCIDENT-RESPONSE-TRUNCATION-VERIFY / P1 / Forest·Map** — [#387](https://github.com/digitie/kor-travel-transport/pull/387)
  배포 후 3~7일간 [승인·보류·실패를 구분](incident-response-truncation-handoff.md)해 급감 뒤 재등장 사례를 점검한다.
  활성 export 503 빈도와 Map의 해소 후 재등장 건수를 배포 전과 비교한다.
- [ ] **DB-WRITE-DIET-0059 / P1 / 배포 담당** — 0059 배포(유가 수집 밖 시간, 짧은 quiesce). 배포 뒤 1주: `fuel_latest_prices` HOT 비율 ≥ 90%,
  유가 수집 WAL·시간, `raw_api_responses` 대상 조회 평균(36 ms → 1 ms 미만 예상). [journal](journal.md) 2026-12-11.
- [ ] **DB-PERF-FOLLOWUP-20261211 / P2 / Forest** — 0059 조사에서 남긴 것:
  역주소 대상 bbox 4.1초(kor-travel-common 소유). 공개 유가 통계 CASE 조인·`fuel_statistics_points` 인덱스 팽창·행 단위 INSERT·
  기준정보 sha256 지문은 0060·0061(`claude/fuel-stats-perf`, #369), 주차 21일 원본 재계산은 0062에서 고쳤다 — 배포·운영 확인 남음. [journal](journal.md) 2026-12-11.
  공개 지도 범위 통계 후보 문장(`viewport_fuel_statistics`의 `fuel_candidates` CTE·`resolve_price_ceiling`, 운영 703회 평균 1.12초·최대 49.9초,
  유종 필터 판 695회 평균 0.98초·최대 104초)은 2026-12-12 계획을 봤다(T4, [journal](journal.md) 2026-12-12): 0058 운영 계획은 상태 표 조인 때문에
  세대를 병합 조인 조건으로 두고 `source` 전체(남은 지난 세대 전부)를 훑었다 — 지금 운영(세대 1개)은 콜드 126 ms·웜 59 ms, 54세대 적체 + 호스트
  과부하 때 평균 1초대. 0060 뒤 로컬(54세대)은 main도 세대를 색인 조건으로 써 10~25 ms — 실제 계획 문제는 없다(0060은 2026-12-12 배포).
  방어로 범위 통계·화면 최저가·필터 지역 카드가 공개 세대를 `fixed_generation`으로 읽는다(중립 변경). **다시 잴 것**: 0060 배포 뒤 하루치
  `pg_stat_statements`의 두 문장 평균(세대 관련 비용은 없어야 한다).
- [ ] **FUEL-VIEWPORT-WIDE-20261212 / P2 / Forest** — 적대 리뷰(#374) 운영 측정: 넓은 화면(전국 가까운 범위) 범위 통계가 0060 뒤에도 약 370 ms.
  세대와 무관(공개 세대 하나 3만 point를 화면·유종으로 거르고 CTE를 세 번 읽는 모양) — 계획·집계 방식을 따로 본다(예: 넓은 화면은 지역 사전집계로).

- [ ] **INCIDENT-EMPTY-SET-20261124 / P0 / Map** — Forest 쪽은 12-01 확인(아래 tasks-done): 빈 집합 실패 8일 6건(`collection_runs`, 같은
  기간 Dagster 고속도로 run은 7일 1,244개), export `EXPORT_EMPTY_SET` 0건 — python-krex-api로 넘길 빈도가 아니다. 남은 것: Map `forest_state_highway_incidents`에서
  0건 집합 교체가 사라졌는지(Map 저장소). [journal](journal.md) 2026-11-24.
- [ ] **COLLECTION-STATE-LOCK-20261124 / P0 / Forest** — 0048 배포(11-28) 뒤 1주가 차는 **12-05**에 PostgreSQL 로그를 한 번 더 본다.
  12-01 중간 확인: 11-23 22:40~12-01 로그 lock timeout 6건이 모두 weather 표(`weather_export_*`·`weather_source_records`), Forest
  (`forest_collection_states`·`kt_places_revision`·`reference_export_input_revisions`) 0건. [journal](journal.md) 2026-11-24.
- [ ] **REST-AREA-FOOD-DEPLOY / P1 / 배포 담당·Map** — 12-01 확인: `rest_area_food_collection_job` 첫 성공 11-28 00:40 UTC(이후 매일 성공,
  최근 11-30 18:50 UTC), 현재 집합 표준 코드 586·메뉴 7,293행, gateway 로그 export 200 24건(11-28~30 UTC, 내부 소비자 한 곳 — Map으로 추정).
  T1 smoke 추가는 #319에서 했다 — 원래 조건 "Map 소비 PR 머지·배포 뒤"는 Map 쪽 확인 없이 완화했다(조건의 이유였던 첫 성공 전
  EXPORT_NO_HISTORY가 사라졌고 smoke 실패는 경고뿐이다). 남은 것: 다음 배포 smoke 줄 `GET .../rest-area-food 200`, Map 소비 PR 확인.
- [ ] **MAP-CALL-BASELINE / P1 / Forest** — odroid 운영 기준선([보고서](reports/2026-11-24-map-call-performance-reliability.md) §4.4):
  T1·T3 첫·warm 지연, places `proxy_margin_ms`, 통계 재대조·장기 복구 시간, 이력 재구성 `peak_rss_kib`(512MiB 한도 판단, §9 #4).
  함께: Map 상태 job의 export 503 code 분류 1~2주기(#277, MAP-CALL-DEPLOY-HOLD 해제 조건).
- [ ] **DASHBOARD-STATS-OFFLOAD-20261124 / P1 / Forest** — odroid에서 ICN·GMP·소형 공항 `/v1/dashboard/analytics`를 15~30초 간격으로
  수집 주기 3회 이상 호출해 p95·504·`X-Analytics-Source`(backend 직접 요청에서만 보임)를 Dagster 갱신 시각과 대조(평일·주말 각 1회).
  운영 측정 전에는 목표 달성을 선언하지 않는다. 남은 P2 코드: 단독 timeseries route 계산 thread화, `X-Analytics-Source`의 memo 구분.

- [ ] **DAGSTER-RUN-OVERHEAD-20261211 / P1 / 배포 담당·Forest** — `in_process` executor·`realtime_collection_job` 배포 뒤 24시간:
  run 수(상한 288)·tick 합침 비율, run 생성 → 끝 p50·p90, odroid 부하 평균·code-server health. **배포 순서**: transport #366 →
  Manager #682(plane-watchdog `analytics_refresh_lag` job 이름·`run_group=highway` 상한 제거). 그 사이 그 규칙은 "해당 없음"이다. 옛
  schedule의 STOPPED 상태는 이어지지 않는다. kortravelcommon 이관은 `claude/common-dagster-runtime`(py 0.1.0.dev5 `kortravelcommon.dagster_runtime`)에서 했다. [보고서](reports/2026-12-11-dagster-run-overhead.md) §5.

- [ ] **FIELD-COMPLETENESS-20261202 / P1 / Forest** — 채움률 게이트([collection.md](architecture/collection.md#필드-채움률-품질-게이트2026-12-02)).
  배포 뒤: 원천별 첫 보고서에서 선언 필드가 운영 값으로 `ok`인지(아니면 선언을 고치거나 원천을 고친다). 후속: 공항 주차·고속도로·오피넷·버스·항구에
  게이트 확장, Manager가 `kortravel/field-completeness` 태그·`field_completeness_degraded`를 경보로 읽는 규칙, 전국주차장을 providers 목록에 추가할지.

- [ ] **SCHEMA-DRIFT-ALERT-ROUTING-20261202 / P1 / Forest** — #329 뒤 원천 형식 변경은 Dagster failure metadata
  `error_code=SOURCE_SCHEMA_DRIFT`(KRIC 시간표·일반철도·VWorld 좌표·고속도로/유가 실패 분류)로 남는다. 이 code를 운영 경보(Manager/텔레그램)로
  따로 보내 "제공기관 형식 변경 — 라이브러리 alias 확인" 대응으로 묶는 경로가 없다. 경보 규칙·수신자·중복 억제(24시간 차단 중 반복)를 정한다.
  VadaHub(`VADAHUB_SCHEMA_CHANGED`)·KOMSA(`port_location_drift`)·휴게소 먹거리(`unmapped_code_count`)는 부분 성공 metadata라 함께 본다.

## 배포 뒤 확인(배포 담당·읽기 전용 검증)

- [ ] **T-DEPLOY-02-FIRST-USE / P2 / 배포 담당** — 다음 Odroid 배포에서 `scripts/dagster-forest-quiesce.py`의
  snapshot→pause-long→drain-long→pause→drain→apply-core-candidate→restore(2단계 drain, 2026-12-03)를 처음 실제로 쓰고 결과(1단계에
  남은 짧은 주기 schedule, drain-long·drain 시간, 5분 주기 tick 공백, restore 뒤 `status`)를 기록.
  2026-11-30에는 읽기 전용 `status`만 확인(Forest schedule 17·sensor 6, 모두 명시 RUNNING). 절차는 [deployment.md](runbooks/deployment.md).
- [ ] **PUBLIC-PARKING-MONTHLY-CHECK-20270104 / P2** — 전국주차장 월 1회 수집(매월 4일 04:45 KST)이 2027-01-04 KST 안에
  `forest_collection_states.source='datagokr_parking_lots'`의 `last_success_at`을 옮기는지. 2026-12-11 점검에서 장애 아님 확인
  ([journal](journal.md) 2026-12-11 전국주차장 점검).
- [ ] **PARKING-HISTORY-INCREMENTAL-20261124 / P1** — #284. odroid 로그 `parking_history_rebuild mode=incremental` 시간과 수집 직후
  ICN·GMP p95·504. 공개 전체 이력이 br 대신 gzip(약 1.7배)인 것은 소유자 확인. [journal](journal.md) 2026-11-24.
- [ ] **ISOLATION-FOLLOWUP-20261124 / P1** — #269. 관리 화면에서 격리만 있는 공항·고속도로가 "부분 성공(격리 N건)"으로 보이는지,
  같은 주차장이 계속 격리되는지.
- [ ] **COLLECTION-PARTIAL-20261124 / P1** — #263. 격리 건수 metadata·실패율 운영 수용.
- [ ] **BUS-REF-PARTIAL-20261124 / P1** — #260. bus_reference run SUCCESS·export 준비 실행, 철도역 1096 영수증 성공. 그날 호출이 한
  대상뿐이고 실패하면 FAILURE가 맞다(ALL-FAILED-IS-FAILURE-20261124).
- [ ] **RAIL-SATURDAY-HOLIDAY-VERIFY / P2 / 배포 담당** — #384 배포 후 첫 토요일에 서울역 5개 노선 중 KRIC 토요일 자료가 없는 역을 확인한다.
  기본 service export는 `not_collected`·빈 `groups`, `allow_holiday_fallback=true`는 휴일표가 있는 경우에만 `served_day_code=9`·
  `day_fallback=saturday_uses_holiday`·`next_departures_available=false`다. PinVi SRCH-058은 두 필드를 보존하고 첫차·막차·전체표에
  대체 안내를 추가한 뒤 명시적으로 요청하는 별도 후속이다. [journal](journal.md) 2026-12-13.
- [ ] **DAGSTER-RUNTIME-PRIORITY-20261124 / P1** — 12-05(배포 뒤 1주)에 다시 본다. 12-01 중간: 최근 7일 `max_runtime` 종료 0건
  (공항 p95 371·최대 672초, 고속도로 p95 376·최대 705초 — 상한 1,800·1,200초), 고속도로 run 하루 약 180개(실효 주기 약 8분, 이전 약 9분).
  남은 것: 고속도로 `skipped` 수의 원천별 집계(이전 14일 498).
- [ ] **FUEL-RETRY-20261123 / P1** — 12-01 확인: 최근 7일 유가 run 20개에 `resource policy failed` 0건, PostgreSQL
  `reference_export_input_revisions` lock timeout 0건. 남은 것: 같은 run 안 step 재시도(`FUEL_RETRY_POLICY`)가 체크포인트에서 이어 하는지 —
  7일 동안 step 재시도 요청은 11-27 23:00 UTC run의 1건뿐이고 배포 중 run 취소로 생긴 것이라 재시도 전에 run이 끝났다(관찰 못 함).
  [journal](journal.md) 2026-11-23.
- [ ] **COLLECTION-AUDIT-20261123-§2.5-P2 / P2** — #262. KAC 429 시 `airport_kac_quota.last_error`가 `HTTP 429: Retry-After Ns`이고
  그 전에는 KAC를 부르지 않는지, 휴게소 유가 run metadata의 `fuel_statistics_cleanup`·`fuel_statistics_pruned_rows`, 실패 시 경고 안내.
  유가(opinet) run metadata 두 키는 12-01 확인(최근 20 run 모두 기록).
- [ ] **PARKING-ARCHIVE-BACKFILL-20261201 / P2 / 운영 담당** — 소유자 결정(12-01): 밀린 보관분(10-15부터, 12-01 기준 약 45일)을 새벽에 1회 수동 backfill하고
  정기 적재는 매일(05:10 KST, #320)로 바꾼다. 실행 설정·예상 시간(약 1.5~2.5시간, 그동안 공항 실시간 관측 공백 감수)·결과 판정은
  [parking-retention](architecture/parking-retention.md) "1회 수동 backfill". 수용: 그 run의 `stop_reason`이 `no_new_rows`/`deferred`, 이후 1주 동안 매일 run의
  `oldest_pending_at`(없으면 따라잡음)이 그날 기준 약 3일 안에 머무는지 — 대기 시간 차이로 작은 둘째 배치가 생겨 `time_budget`·부분 완료로
  끝나는 날은 남은 양이 없으면 정상이다. backfill 전까지 매일 run은 부분 완료 태그·경고를 남긴다(예상된 것). 후속 경보·원본 정리 자동화는 소유자·Manager.
- [ ] **ANALYTICS-REFRESH-ALERT-20261124 / P2** — #283 배포 뒤 확인(공항 run 태그·metadata, 관리 홈 경보, providers
  `airport_analytics_cache.alerting`). Manager 경보 규칙은 아래 Manager 의존 항목.
- [ ] **FUEL-HISTORY-PUBLIC-UI-VERIFY / P2** — 1440px는 11-28 통과. 남은 것: https://fuel.digitie.mywire.org/statistics 390px에서
  전국·시군구·고속도로 LPG, 1년·전체 추이, "지도에서 보기"가 고른 유종으로 열리는지.
- [ ] **FUEL-MCP-APPS-UI-VERIFY / P2** — 개인 플러그인 UI 게시·기존 공개 범위 유지, 새 API 이미지 뒤 native 목록/리소스, fuel web 이미지 뒤
  공유 상세 확인. Android/iOS 마이현대 실제 위치 수신은 실기기 후속. [구현 경계](reports/2026-11-28-fuel-mcp-app-ui.md).
- [ ] **T-READ-TRN-02/03 / P2** — #208 머지·배포됨. 다중 종류 조회(SQL 26→6) 본문 동등성과 참조 304(운영 300ms) 운영 수용.
  [증거](reports/2026-11-18-read-performance.md).
- [ ] **DAGSTER-CONSOLE-RUNTIME-20261115 / P2** — 관리 Dagster 콘솔 상세·경고 표시와 권한/상태별 실제 액션 수용(모의·schema 검증을
  실제 성공으로 소급하지 않는다). [근거](reports/2026-11-15-dagster-admin-resilience.md).
- [ ] **COLLECTOR-RELIABILITY-RUNTIME-20261115 / P2** — 정규 고속도로 수집과 관리자 상세의 실제 수용. 공식 터미널 첨부 metadata 부재는
  공급자 규격 과제로 둔다.
- [ ] **T-UI-FUEL-FEE-01 / P2** — 브랜드·개별 주유소 최근 168시간 차트와 공개 API/BFF/gateway, 주차장 요금 수집/선택·무료 회차/24시간 경계·
  미지원 사유. 코드는 main 19dc35e4(2026-10-28). 남은 수용: 형제 SDK typed 필드·정확 pin 확인, CI·두 리뷰, 375/1440 Firefox 실제 화면.
  이전 후보 UI 실패를 통과로 바꾸지 않는다. [설계·범위](design/2026-10-28-fuel-history-fee-completion.md).
- [ ] **ADMIN-UI-RESPONSIVE-ACCEPT / P2** — 2026-10-24 UI 선행 반영(#127 머지, 관리자 웹 배포)의 운영 반응형 수용(375/1440) 기록이 없다.
  실제 운영 관리자 UI에서 확인한다. [범위](reports/2026-10-24-ui-first-release.md).

- [ ] **FUEL-MCP-VWORLD-VERIFY / P2** — 개인 Site 게시 상태와 새 Forest API 이미지의 Native 인라인 리소스를 확인한다. [근거](reports/2026-11-28-fuel-plugin-vworld-map.md).

## 소유자 결정 대기

- [ ] **MAP-CALL-OWNER / 소유자** — [보고서](reports/2026-11-24-map-call-performance-reliability.md) §9: 돌발 유예, T1 stale 200, 원본 보존
  기한(디스크 고갈 P1), API 메모리 한도 값(ADR-014 결정 11 — 상한은 11-30 적용), Manager 협의(`cpu_shares`·`log_lock_waits`·디스크 경보),
  유가 신선도 보호 재시도, 고속도로 창 busy를 partial로 둘지, drift 자동 경보 기준, 이력 재구성 중 이전 캐시 30초 초과 제공.
- [ ] **OWNER-DECISIONS-20261027 / 소유자** — KRIC 계획 시간표 48시간 신선도와 수집 예산, 고속도로 통계 전체 주기 서버 집계(새 API),
  Map T2~T4 `last_attempt_failed`·급감 override·parking 신선도 기준, 일반철도·ITS 결정적 오류의 provider 실패 분류. 세부는 리뷰 통합 PR
  (`review/codex-10d-forest`) 본문의 보류 표.

## 다른 저장소·Common·Manager 의존

- [ ] **COMMON-UI-0210-DEV8 / P2 / Forest·Common** — guard·정책 ref를 Common #119 릴리스 기록 `02d08af`로, vendored UI 0.2.10·Tokens 0.1.11, backend 핀 py 0.1.0.dev8(`060ee844`) — PR(`claude/common-ui-0.2.10-dev8`) 병합 뒤 frontend·admin-web·backend 이미지 재빌드를 다음 배포에 함께 올린다.

- [ ] **H1-HEARTBEAT-REPIN / P1 / Forest·Common** — code server healthcheck heartbeat 전환 PR(`claude/h1-code-server-heartbeat`)을
  Common py-v0.1.0.dev7(`088fa94`, 앞 컨테이너 실행·앞 부팅 파일로는 escalation하지 않는 수정 + 운영 콘솔 P0)로 재핀 완료 — 병합·배포. 배포 뒤 odroid `docker inspect` Health 로그가 `find` 한 줄인지, `/tmp/kt-heartbeat`
  mtime이 30초 간격으로 움직이는지, 컨테이너 로그에 `heartbeat: serving path healthy`가 있는지 본다.

- [ ] **H1-HEARTBEAT / P1 / Forest·Common** — Dagster code server healthcheck(90초마다 Python + grpc import, 고아 run 정리 포함)을
  heartbeat 파일 방식으로: 프로세스가 자기 gRPC serving 경로를 주기적으로 점검해 파일을 갱신하고 Docker는 `find -mmin`으로 신선도만 본다.
  Common 새 Python 릴리스(heartbeat 모듈) 병합 커밋을 핀한 뒤. HTTP 점검 curl 전환(1단계)은 [journal](journal.md) 2026-12-12.
  → 구현은 2단계 PR(`claude/h1-code-server-heartbeat`, Common py-v0.1.0.dev7 핀) — 아래 H1-HEARTBEAT-REPIN 항목.
- [ ] **FUEL-STATIONS-EXPORT-SLOW / P2 / Map** — `/service/exports/fuel-stations`가 `slow_request` 342건 중 285건(11-28 09:44~11-29 23:25 UTC:
  최소 1.08·중앙 2.72·p90 4.62·최대 11.8초, UTC 20시대 25건). 같은 경로 전체 n=342 중앙 2.74·SQL 0.86·CPU 0.78초. 매시 1건 + 하루 약
  8번 24쪽 연속(쪽당 500행 약 1.7MB, `raw` 포함, 한 차례 약 1분) — 배치 소비, 소비자가 Map이라는 것은 추정. 휴게소·사고 export는 중앙 0.5초.
  - [x] export 전용 임계 `SLOW_EXPORT_THRESHOLD_MS`(기본 5000) — #314.
  - [ ] Map 쪽: 응답 `collection`(마지막 성공·세대)이 바뀔 때만 전수(유가 수집 하루 약 3회 대 전수 약 8회 — 수집 시각 대조 미확인).
    Map 저장소 작업이며 이 저장소 계약은 바꾸지 않는다.
  - [ ] (선택) 쪽 ETag/304. 가격이 수집 밖(refresh)에서도 바뀌므로 기준 설계가 먼저다.
- [ ] **T-DEPLOY-03 / P2 / Manager** — code-server 정본 포트 14005→12306 정리(옛 T-DEPLOY-02 후반). Manager의 odroid override 소비 확인 뒤.
- [ ] **ANALYTICS-REFRESH-ALERT-MANAGER / P2 / Manager** — `cache_refresh_failed`·lock 경합 건너뜀 경보 규칙(run 태그 또는 providers 필드를
  읽기), PARKING-ARCHIVE `blocked` 경보(12-01부터 매일 schedule — `schedule_no_success`가 다음 성공까지 남는다)와 해소 절차.
- [ ] **MAP-CALL-FOLLOWUPS-PER-CLIENT / P2 / 운영자(OPNsense)** — 공개 places per-client 제한은 운영 확인 선행(코드 보류). 확인 3가지:
  ① HAProxy `forest-api.`·`fuel-api.`의 `option forwardfor`·XFF 제거·`send-proxy`, ② gateway peer가 `192.168.1.1`·`127.0.0.1`뿐인지,
  ③ XFF 없는 `192.168.1.1` 트래픽 없음. 셋 다 맞으면 places location 안에만 `real_ip`+IP별 `limit_conn`(server 단위 금지 — `/mcp`·
  export allow-list가 깨진다). 명령·주의는 [보관본](audits/2026-11-30-tasks-ledger-archive.md) MAP-CALL-FOLLOWUPS, [journal](journal.md) 2026-11-25.
- [ ] **OPS-CONSOLE-ADOPT / P2 / Codex(2026-12-12 Claude에서 인계)** — 공용 운영 콘솔 채택. 인계 가이드 [ops-console-adoption-guide.md](ops-console-adoption-guide.md), draft #380(데이터 평면)·#381(live WIP). common `docs/architecture/ops-console.md` §13.1 앱 채택 체크리스트 15항(common py `ops` extra 핀, 원장·로그 표 migration과 runtime `emit_event` EXECUTE만·CI `SET CONSTRAINTS ALL` grep, `{ops}`·capabilities, ticket·`Origin` 허용 목록, API origin WS 직결, 명명 operation 레지스트리, `emit_event` 생산 지점, Dagster tag·`application_name`, `calllog.instrument`, `RequestIdMiddleware`·`OpsLogHandler`, Manager `ops_monitor` 함수(외부 선행), 공용 Telegram 비밀, `purge_older_than`, 공용 화면, 라이브 e2e)을 끝낸다.
  forest 고유: Next `/api/dagster/{graphql,console}` 프록시 삭제(weather와 중복된 dagster-console), stdout 감사 → `ops_action`, `raw_api_responses`를
  호출 로그 원천으로 쓰지 않고 `ops_call_log`가 참조만. 요약 [forest-admin.md](architecture/forest-admin.md#공용-운영-콘솔-채택-kor-travel-common-ops-console-2026-12-12).
- [ ] **COMMON-PLAN-20261117 / P2 / Common** — kor-travel-common 공통화 계획(`docs/plan/commonization-plan-2026-11-17.md`)
  중 Forest 몫. 선행 없음: `T-437`(`components/ui/*` 재수출 shim → 직접 import), `T-434`(`lib/navigation.ts` → 공통 `sanitizeLocalPath`,
  `%20` 경로 차이 먼저 결정), `T-482b`(인프라 재시도 sensor 3개 → 1개). Common 뒤: `T-435`(admin-kit, `T-221` 뒤), `T-482a`(`T-313` 뒤).
  `T-436`(guard 호출 SHA)은 #209로 반영. 범위·수용 기준 정본은 Common `docs/tasks/`.
- [ ] **C-MAP-01 / P2 / Common** — Map 기준 외곽/가용 높이·상세 슬롯·프로젝트 테마 계약과 Map 회귀·패키지 인계(원래 P0, 2026-10-25 설계).
  우선순위 조정(근거: 공통 작업면·상세 슬롯은 PR131·PR132로 Forest에 적용됐고 남은 것은 Common 쪽 계약·인계라 지금 막힌 일이 없다), 착수 전 소유자 재평가.
- [ ] **COMMON-UI-SMALL / P3 / Common** — reverse_address keep 규칙, MapReadout 좌표 live region.
- [ ] **PG-PREWARM / P3 / Manager·소유자** — 공용 PostgreSQL `pg_prewarm` preload·`autoprewarm=on`·`shared_buffers` 크기. instance 재시작이 필요하다.
- [ ] **DEPLOY-PRECHECK-COST / P3 / Manager** — Manager CLI 약 28초 startup/검증 비용과 30초 제한의 여유 계측(검증 우회 금지).
- [ ] **MAP-T1-FUEL-ACCEPT / P2 / Map·Forest** — Map service T1 유가: 오래된 OpiNet 시기의 T1 fuel 200/admin 정상 자료·최신 수집·
  Map 소비자 수용이 미완으로 남았다. 운영 `/service/exports/fuel-stations` 요청(11-28~29 n=342)은 소비가 있다는 것만 보여 준다.
  [Map 인계](map-service-exports-handoff.md).
- [ ] **DAGSTER-INSTANCE-CONSUMERS / P3 / Manager** — T-DAGSTER-INSTANCE-01 남은 부분: Odroid Forest CS의 정본 a7 소비·공용 plane 수렴은
  수용됐다. 다른 소비자의 effective instance 전체 일치는 별도 미완(원문 "다른 소비자/호스트" — n150 호스트는 퇴역). [범위](reports/2026-10-27-integrated-production-rollout.md).
- [ ] **MAP-T4-PRICE-HISTORY-CONSUMER / P3 / Map** — PR110 운영 수용 완료. Map 소비자 수용 확인만 남음. [계약](map-service-price-history.md).
- [ ] **FUEL-EX-B00067 / P3 / 공급자** — EX `B00067` 사천(부산)주유소 휘발유 184원(원본 `"184원"`). 공급자 정정 확인 뒤 최저가·절감액 재대조.
  임의 보정·근거 없는 제외는 하지 않는다.
- [ ] **T-RAIL-COORD-179-SOURCE-GAPS / P3 / 공급자** — 남은 53개(주소 부족 14·미제공/불일치 36·응답 오류 1·까치산 부분 좌표 1·한대앞 범위 오류 1).
  추정 좌표·즉시 재조회로 채우지 않는다. [원장](reports/2026-11-10-rail-address-coordinates-179.md).
- [ ] **PORT-TERMINAL-COORDS / P3 / 공급자** — 항구 607/749·터미널 649/803 좌표 없음(2026-09-30 기준). 공식 교차표·원자료로만 푼다.
  [미확보 CSV](reports/unlocated-port-terminals-2026-09-30.csv). 버스정류장 파일 이름 후보는 검증 전 자동 적용 금지.
- [ ] **PROVIDER-RUSTFS-SEOULGOKR / P3 / provider** — 공개 파일 RustFS 저장 async provider 계약(`python-*-api`), `python-seoulgokr-api`
  기능·quota 확인. 2026-09 계획 항목으로 현재 필요성 재확인 필요.

## P2·백로그

- [ ] **CRED-KEY-NAMING-ALIGN-20261218 / P3 / 저장소 구현됨(#422), 호스트 작업 남음** — **결정(2026-12-18, 소유자 결정): 1번** —
  컨테이너 안 이름 `FOREST_CREDENTIAL_ENCRYPTION_KEY` 유지, compose가 새 호스트 이름 `KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY`에서
  매핑(concierge 방식). 위치는 `forest.env`에서 weather 키와 같은 odroid 공용 `/opt/kor-travel-odroid/.env`로. **키 하나만 옮긴다**
  (다른 forest 설정 이전은 소유자가 따로 정하지 않는 한 범위 밖). **키 재생성 금지**(같은 값 이전·값 출력 금지·env 3종 백업).
  릴리스 N(#422에 합침, 구현됨): compose `${KOR_TRAVEL_FOREST_CREDENTIAL_ENCRYPTION_KEY:-${FOREST_CREDENTIAL_ENCRYPTION_KEY:-}}`,
  `deploy-prod-remote.sh`는 공용 `.env`에서 **이 한 줄만** `sudo -n`으로 읽어 셸 env로 전달(공용 `.env` 전체를 `--env-file`로 넘기면 `KT_OPS_*` 5개가
  새로 들어가고 3개 이름이 겹친다 — 금지). 남음: odroid 값 이전·bringup.sh 같은 변경(배포 담당), 릴리스 N+1에서 옛 줄과 대체 구문 제거.
  [계획](plans/credential-key-naming-alignment.md).
- [ ] **T-DOWNGRADE-GUARDS-20261113 / P2 / maintainer** — **어떤 downgrade/DB rollback보다 먼저.** fuel 0037(#188 보호, 실행 검증 미완)·
  0038/0039/0041/0042의 destructive downgrade 빈 상태 검사와 DDL 사이 race. RC 격리 확인 + 배타 잠금 + 실제 두 세션 경합 시험 전에는
  downgrade/DB rollback 금지. [스키마 인계 계약](design/2026-10-27-prebuilt-deploy-handoff.md).
- [ ] **ADMIN-EXPANDED-ANCHOR-20261123 / P2** — 관리 지도 명시 확장 중 시간표·비교 anchor(`/rail`·`/rail/metro`·`/bus/express`·`/ferry`) 대상이
  고정 작업면 뒤에 깔린다(`html{overflow:hidden}`, #220 뒤). e2e `map-workspace.spec.ts` 4건 실패. anchor가 확장을 접을지 정한 뒤 고친다.
  관리자 e2e 정비도 여기서 함께 본다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P2** — backend HSTS 발급 조건이 PinVi #344 방식과 다르다(Common 계획 §3.2 K-25). 점검.
- [ ] **T-FUEL-REGION-ALLOWLIST-01 / P2** — backend에 없는 `fuel/regions`의 BFF 허용 항목(`lib/forest.ts`)과 mock 시험 정리. 실제 지역 평균은
  `features/places`의 `fuel_regions`.
- [ ] **READ-1S / P2** — 저장 데이터 API 1초 목표(무제한 주차 이력만 3초): 유가 목록·지도 최대 `limit`, 유종 필터, 주차 통합 분석·30일 이력·
  90일 시계열의 odroid 냉·온 측정. 초과 경로는 원인 분석 없이 완료하지 않는다. T-READ-TRN-02와 한 작업.
- [ ] **T-PARK-RET-01 / P2** — 주차 원본 48시간·통계 영구. 지금은 적재만 매일(12-01부터), prune OFF·운영 삭제 0. reader 전환(분석/전망/현재/Map export),
  raw 48h·커서·해상도·coverage, 검산 후 bounded prune·자연 실행 수용 전에는 완료로 옮기지 않는다.
  [설계](architecture/parking-retention.md), [검증 원장](reports/2026-10-27-parking-statistics-archive.md),
  [현행 감사](reports/2026-10-28-parking-retention-resume.md), [0037 격리](reports/2026-10-28-parking-0037-isolation-guard.md).
- [ ] **T-OPINET-30 / P2** — 전국 오피넷 수집 약 62분(2026-10-25)의 추가 병목 확인과 30분 목표 검증. [원장](reports/2026-10-24-vadahub-ferry.md).
- [ ] **T-RAIL-04 / P3** — 퇴역한 `rail_station_references` 행의 현재 집합 정의·수동 매핑 의미·FK 재계산·Map 철도 export 정합(별도 PR).
- [ ] **T-RAIL-GUIDE-LINK-A/B / P3** — 단계 A(Guide 출발/도착 의도→이름 hint→TAGO 실제 후보 명시 확인): 원장은 WSL/Docker 14·타입·린트·
  빌드·375/1440 Next/Firefox 대역 32항목 통과라 적었으나 main에서 구현 커밋은 확인되지 않았다(시험 파일 `general-rail-station-intent.test.tsx`만 있음).
  남은 것: 구현 위치 확인, 독립 두 리뷰·최종 CI·실제 VWorld/운영 데이터 수용. 단계 B: 비재진입 lock·총 deadline·API 확정 ID/city
  검증·시설 범위/미확인 상태. KRIC 시설 대입·이름·거리 자동 매핑 금지. [설계](design/2026-10-28-rail-guide-timetable-connection.md),
  [조사](research/2026-10-28-rail-guide-connection.md), [검증 원장](reports/2026-10-28-rail-guide-station-intent.md).
- [ ] **MOBILITY-20261025 / P3(원래 P0~P2) / 착수 전 재평가** — [설계](design/2026-10-25-mobility-improvements.md)·[조사](research/2026-10-25-mobility-ux.md)의
  상위 범위. 우선순위 조정(근거: P0의 직접 장애였던 철도 시간표 초도 조회·KRIC 일반철도·주차 분석 단절은 T-RAIL-CATALOG-FILL-01(11-02)·
  T-KRIC-GENERAL-LIVE-20261109·#134/#196으로 해소됐고, 남은 것은 이용 흐름 개선 범위다), 착수 전 소유자 재평가.
  - T-MAP-01: Map 본체 소비자·실기기 수용([4d 수용](reports/2026-10-27-flight4d-production-acceptance.md), [치수](reports/2026-10-25-map-workspace-layout.md)).
  - T-RAIL-01~03: 일반/도시철도 시간표 실패 분리·역→시간표 연결·도시철도 매핑/방향([10-27 조사](reports/2026-10-27-rail-flow-audit.md),
    [자동 재계산 후보](reports/2026-10-27-rail-automatic-refresh.md)). 초도 조회 정산(T-RAIL-CATALOG-FILL-01)·KRIC 일반철도(11-09)는 완료.
  - T-FUEL-01(bbox 요약·compact 상세), T-FUEL-03(품질/시설 flag·필터·선호 저장), T-FUEL-04(브랜드/관심 후보 추이, 운영비 계산 후순위).
  - T-HWY-01(krits 방향·구간·사고/CCTV), T-BUS-01(양방향 연결·고속/시외 시간표), T-AIR-01(마중/출국 항공편·터미널 주차 연결과 관측 패턴·상태/시각·요금,
    공항 마커에 주차 현황과 현재 기준 ±10분~±1시간 출도착/비행편 표시), T-ACCESS-01(역/휴게소/항구 접근·시설 자료).
- [ ] **FUEL-REGIONAL-SCHEDULING / P3** — [준비 메모](plans/fuel-regional-scheduling.md)의 시군구별 무작위 간격(주간 30분~2시간·최하위 2~90초,
  20:00~06:00 KST 60~180분·10~120초, 순서 무작위), 진행 위치·다음 허용 시각 영속화. 아직 운영 미적용, 호출 제한 우회 금지.
- [ ] **T-PARKING-MOBILE-AXIS-20261113 / P3** — 11-13 실제 터치 375에서 차트 shell 1180px/scrollLeft 0. 이후 화면 변경(#191 등)으로
  해결됐는지 확인하고 필요하면 조상 폭·축/컨트롤 가시성을 보정.
- [ ] **T-MAP-DETAIL-ORACLE-20261113 / P3** — shared-map-ui 상세 overlay의 panel bbox·제목·overflow·Escape·목록 opener focus QA. 과거 7aec
  geometry/focus FAIL은 PASS로 소급하지 않는다.
- [ ] **T-CPU-PLAIN-01 / P3** — #138 머지됨. 전체 수집 CPU/RSS 효과의 실제 비교만 남음. [원장](reports/2026-10-26-plain-json-scalar-cpu.md).
- [ ] **COMBOBOX-REST / P3** — 철도역 picker는 combobox로 전환됨. 배편·고속/시외버스(출발지 선택 시 실제 연결된 도착지만)·나머지 select 전환.
- [ ] **MAP-UI-SMALL / P3** — 선택한 주유소/충전소 이름이 주변 마커에 가려짐(PR #52 운영 점검), 고속도로 노선별 돌발 지도 마커,
  예정 열차 마커 301역 절단·늦은 응답 취소·숨김 탭·클러스터 왕복 자동 검증, map event seam으로 zoom 8·10 종류당 200/300개 예산과
  타일 오류 회복 E2E, `NEXT_PUBLIC_VWORLD_API_KEY` 없는 fallback의 장소 목록 문구, PR #46 Popper P2(내장 지도 이전 겹침 선택 목록 정리),
  지도 목록의 일부 조회 상한 안내(옛 #128, CLOSED), 휴게소 marker의 장소별 아이콘·주유소 유종/가격 label·viewport cache 확인(옛 n150 검증 항목의 남은 부분).
- [ ] **PLACES-API-SMALL / P3** — fuel/rail 좌표 bbox 복합 index(`EXPLAIN (ANALYZE, BUFFERS)` 측정 뒤), `kind` 없는 legacy 장소 목록의 작은
  `limit` 공정성.
- [ ] **COLLECTION-POLICY-SMALL / P3** — provider 인증/영구 파싱 오류의 장기 backoff·fail-stop 정책, KREX `FlowDirection` 노출과 소통 대량 저장
  보관 기간(2026-09-19 추정 약 2.18 GiB/일 — 결정 전 임의 삭제 금지), 통계 deadline 경계(요청별 예산·만료 예산으로 handler 진입,
  [기록](runbooks/pr52-validation.md)), provider 브라우저 진단(비숫자 지역 순번, DOM/파싱·초기 navigation 오류).
- [ ] **OPS-SMALL / P3** — `.env.example` `FERRY_TIMETABLE_MAX_DAYS_AHEAD=7`을 `.env.prod.example`의 9와 정렬하고 10일 조회 계약 검증,
  API 백업 `BACKUP_COMMAND_TIMEOUT_SECONDS`·`BACKUP_STORAGE_LIMIT_BYTES`를 실제 dump 크기에 맞춰 검토, 이미지 크기·빌드 시간(옛 #81).
- [ ] **PARKING-RADAR-UI-LEFTOVERS / P3** — T-035~T-039가 남긴 사소한 UI 후속(analytics 라우트 간 캐시 없음, 백업 진행 상태 소실, 날짜범위
  팝오버 자동 닫힘, dark-mode 차트 팔레트, `transition-all` 3곳, 980–1024px 경계 시험, 320px 새로고침 tap target 등). 목록은 보관본 끝 절과
  tasks-done T-035~T-039.

## 참고 — 운영 제약 및 미해결 위험

- Odroid 작업은 [배포 런북](runbooks/deployment.md)·[ADR-014](adr/014-odroid-host-and-deploy-host-flag.md)를 따른다. 재생성은 Manager 경로가 기본이다.
- 백업/복원 API에는 인증이 없다. 내부망 또는 외부 게이트웨이에서 접근을 제한한다([ADR-003](adr/003-unauthenticated-backup-network-restriction.md)).
- 옛 SQLite → PostgreSQL HTTP fallback은 raw response와 옛 collection run ID를 복원하지 않았다. exact dump가 필요하면 운영자가 별도로 제공해야 한다.
- 수집 주기·rate limit·실제 응답 시각은 `docs/architecture/collection.md`에 기록한다.
- 완료 처리 기준: 코드·문서·테스트·운영 검증이 모두 끝난 뒤 완료로 옮긴다. Draft PR은 CI와 필요한 live 검증 뒤에만 머지한다.
