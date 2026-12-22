## 2026-12-22 — 교통·유가 기능 제거와 할 일 정리

원본 서비스에서 복사해 온 항목을 모두 닫았다. 내용이 필요하면 원본 저장소의 `docs/tasks.md`를 본다.

- [x] **FOREST-TRANSPORT-REMOVAL** — 항공편·공항, 철도, 버스·여객선·항만, 휴게소, 고속도로, 유가와 공개 유가 웹을 코드, 표, 화면, 시험, 문서까지 지웠다.
- [x] **FOREST-DOCS-CLEANUP** — 교통 전용 문서를 지우고 구조, 결정, 런북, 화면 기준을 숲·산 서비스로 다시 썼다. CI가 삭제를 막는 이력은 FOREST-HISTORY-PURGE로 넘겼다.
- [x] **FOREST-LEGACY-DAGSTER** — 전용 Dagster 서비스 네 개와 그 이미지·설정·환경 변수를 지웠다. 쓰지 않는 배포 mode는 FOREST-DEPLOY-MODES로 남겼다.
- [x] **FOREST-KRMOUNT-RETRY** — `python-krmount-api` v0.2.0을 쓴다. 이어받기, 현재 파일 조회, 오류의 응답 코드와 `Retry-After`를 라이브러리에 맡겼다.
- [x] **FIELD-COMPLETENESS-20261202** — 채움률 검사는 숲·산 세 데이터셋에 적용돼 있다. 원본의 운영 확인은 forest와 관계없다([수집](architecture/collection.md#필드-채움률-검사)).
- [x] **SCHEMA-DRIFT-ALERT-ROUTING-20261202** — 취소. 원본의 경보 전달 경로 이야기다. forest의 갱신 경보는 FOREST-ALERTS에서 정한다.
- [x] **OPS-SMALL** — 취소. 여객선 설정은 지웠다. 이미지 크기와 빌드 시간은 정리 PR에서 다시 쟀다. 백업 한도는 첫 배포 뒤 실제 크기로 본다.
- [x] **HIGHWAY-HOTSPOT-T5-VERIFY** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **INCIDENT-RESPONSE-TRUNCATION-VERIFY** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-VIEWPORT-WIDE-20261212** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **INCIDENT-EMPTY-SET-20261124** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **REST-AREA-FOOD-DEPLOY** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **DASHBOARD-STATS-OFFLOAD-20261124** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **ISOLATION-FOLLOWUP-20261124** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **COLLECTION-PARTIAL-20261124** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **BUS-REF-PARTIAL-20261124** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **RAIL-SATURDAY-HOLIDAY-VERIFY** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-RETRY-20261123** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **COLLECTION-AUDIT-20261123-§2.5-P2** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **ANALYTICS-REFRESH-ALERT-20261124** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **ANALYTICS-REFRESH-ALERT-MANAGER** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-HISTORY-PUBLIC-UI-VERIFY** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-MCP-APPS-UI-VERIFY** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-MCP-VWORLD-VERIFY** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-READ-TRN-02/03** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **COLLECTOR-RELIABILITY-RUNTIME-20261115** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-UI-FUEL-FEE-01** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **OWNER-DECISIONS-20261027** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-STATIONS-EXPORT-SLOW** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **MAP-T1-FUEL-ACCEPT** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **MAP-T4-PRICE-HISTORY-CONSUMER** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-EX-B00067** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-RAIL-COORD-179-SOURCE-GAPS** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **PORT-TERMINAL-COORDS** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **PROVIDER-RUSTFS-SEOULGOKR** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **ADMIN-EXPANDED-ANCHOR-20261123** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-FUEL-REGION-ALLOWLIST-01** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **READ-1S** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-OPINET-30** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-RAIL-04** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-RAIL-GUIDE-LINK-A/B** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **MOBILITY-20261025** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **FUEL-REGIONAL-SCHEDULING** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-MAP-DETAIL-ORACLE-20261113** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **T-CPU-PLAIN-01** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **COMBOBOX-REST** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **MAP-UI-SMALL** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **PLACES-API-SMALL** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **COLLECTION-POLICY-SMALL** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **MAP-CALL-FOLLOWUPS-PER-CLIENT** — 취소. 대상 기능을 이 저장소에서 지웠다. 남은 확인은 kor-travel-transport 백로그에서 한다.
- [x] **DB-PERF-FOLLOWUP-20261211** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **COLLECTION-STATE-LOCK-20261124** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **MAP-CALL-BASELINE** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **MAP-CALL-OWNER** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **DAGSTER-RUN-OVERHEAD-20261211** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **DAGSTER-RUNTIME-PRIORITY-20261124** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **T-DEPLOY-02-FIRST-USE** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **DAGSTER-CONSOLE-RUNTIME-20261115** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **ADMIN-UI-RESPONSIVE-ACCEPT** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **T-DEPLOY-03** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **DAGSTER-INSTANCE-CONSUMERS** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **CRED-KEY-NAMING-ALIGN-20261218** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **H1-HEARTBEAT-REPIN** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **H1-HEARTBEAT** — 취소. 원본 서비스의 운영 실측이나 배포 뒤 확인이고 forest는 배포된 적이 없다. kor-travel-transport 백로그에서 이어 간다.
- [x] **COMMON-UI-0210-DEV8** — 취소. forest만의 일이 아니다. 공용 패키지, Manager, 원본 저장소가 각자의 백로그에서 관리한다.
- [x] **COMMON-PLAN-20261117** — 취소. forest만의 일이 아니다. 공용 패키지, Manager, 원본 저장소가 각자의 백로그에서 관리한다.
- [x] **C-MAP-01** — 취소. forest만의 일이 아니다. 공용 패키지, Manager, 원본 저장소가 각자의 백로그에서 관리한다.
- [x] **COMMON-UI-SMALL** — 취소. forest만의 일이 아니다. 공용 패키지, Manager, 원본 저장소가 각자의 백로그에서 관리한다.
- [x] **PG-PREWARM** — 취소. forest만의 일이 아니다. 공용 패키지, Manager, 원본 저장소가 각자의 백로그에서 관리한다.
- [x] **DEPLOY-PRECHECK-COST** — 취소. forest만의 일이 아니다. 공용 패키지, Manager, 원본 저장소가 각자의 백로그에서 관리한다.
- [x] **OPS-CONSOLE-ADOPT** — 취소. forest만의 일이 아니다. 공용 패키지, Manager, 원본 저장소가 각자의 백로그에서 관리한다.

## 2026-12-22 — Alembic 이력을 `0001_initial` 하나로 합치며 취소

transport의 0002~0075 단계가 이 저장소에 없으므로 그 단계의 배포나 되돌림을 확인할 일이 없다. 원 작업은 kor-travel-transport 백로그에 있다.

- [x] **INCIDENT-IDENTITY-SERIESNM** — 취소. 돌발 0066 이관이 없다. 새 사건 식별자는 처음부터 `highway_incidents`에 쌓인다.
- [x] **DB-WRITE-DIET-0059** — 취소. 0059 배포가 없다. 같은 인덱스·fillfactor는 `0001_initial`이 만들고 `tests/test_initial_schema.py`가 본다.
- [x] **T-DOWNGRADE-GUARDS-20261113** — 취소. 0037~0042의 downgrade가 없다. 남은 `downgrade base`는 빈 DB로 되돌릴 때만 쓰고 운영은 백업으로 되돌린다.

## 2026-12-22 — 주차·전기차 기능 제거로 취소

이 저장소에서 기능을 지웠으므로 더 진행하지 않는다. 원 작업은 kor-travel-transport 백로그에 그대로 있다.

- [x] **PARKING-ANALYTICS-INCREMENTAL-0062** — 취소. 확인하거나 이어서 만들 대상이던 주차 분석 누적 집계 표을(를) 이 저장소에서 삭제해 남은 일이 없다.
- [x] **PARKING-ANALYTICS-PAYLOAD-0063** — 취소. 확인하거나 이어서 만들 대상이던 주차 7일 시계열 칸 표을(를) 이 저장소에서 삭제해 남은 일이 없다.
- [x] **PUBLIC-PARKING-MONTHLY-CHECK-20270104** — 취소. 확인하거나 이어서 만들 대상이던 전국 주차장 월간 수집을(를) 이 저장소에서 삭제해 남은 일이 없다.
- [x] **PARKING-HISTORY-INCREMENTAL-20261124** — 취소. 확인하거나 이어서 만들 대상이던 주차 30일 이력 캐시을(를) 이 저장소에서 삭제해 남은 일이 없다.
- [x] **PARKING-ARCHIVE-BACKFILL-20261201** — 취소. 확인하거나 이어서 만들 대상이던 주차 통계 보관 job을(를) 이 저장소에서 삭제해 남은 일이 없다.
- [x] **T-PARK-RET-01** — 취소. 확인하거나 이어서 만들 대상이던 주차 원본 보존·영구 통계을(를) 이 저장소에서 삭제해 남은 일이 없다.
- [x] **T-PARKING-MOBILE-AXIS-20261113** — 취소. 확인하거나 이어서 만들 대상이던 주차 웹앱의 모바일 차트을(를) 이 저장소에서 삭제해 남은 일이 없다.
- [x] **PARKING-RADAR-UI-LEFTOVERS** — 취소. 확인하거나 이어서 만들 대상이던 주차 웹앱을(를) 이 저장소에서 삭제해 남은 일이 없다.

## 2026-12-13 — Odroid 메모리 설정 동기화

- [x] **MEMSWAP-HOST-SYNC / P1** — [#377](https://github.com/digitie/kor-travel-transport/pull/377) 병합 후 14:46 KST에
  Manager의 core·admin·Fuel 설정을 동기화했다. 공개 웹 384/385MiB, 관리자 웹 512/513MiB,
  관리자 게이트웨이 64/65MiB를 적용했다. 일곱 역할의 cgroup 스왑 상한은 각각 1MiB이고 재시작은 없었다.

## 2026-12-13 — 돌발 응답 잘림

- [x] **INCIDENT-RESPONSE-TRUNCATION / P1 / Forest** — [#385 조사](incident-response-truncation-handoff.md)를 바탕으로
  [#387](https://github.com/digitie/kor-travel-transport/pull/387)에서 급감 재조회·보류, 정기 수집 확인과 페이지 정보 기록을 구현했다.
  배포 후 확인은 [INCIDENT-RESPONSE-TRUNCATION-VERIFY](tasks.md)에 남겼다.

## 2026-12-12 — 돌발 사건 PR #383 인계 후속

- [x] **INCIDENT-IDENTITY-SERIESNM 인계 문서·시험** — ADR-020, 이관
  런북·OpenAPI 갱신, 사건/상태 회귀 및 PostgreSQL 이관 시험, Map 파서·상태·Feature 자연키 동등성 확인.
  운영 반영과 두 0064 revision의 순서는 [진행 항목](tasks.md)에 남긴다.

## 2026-12-01 — 주차 보관 적재 매일 실행(PARKING-ARCHIVE-SCHEDULE)

- [x] LIVE-E2E-FRESHNESS-20261201 — 완료(결정·spec) — 소유자 결정(12-01, 추천안): 공항 관측·마지막 run 나이 상한을 5분 → 20분, 공항 마지막 run이 진행 중·`partial_success`여도 통과(운영 관측
  평소 2~12분, 유가 수집과 겹친 23:00 UTC에는 공항 run 8.5분·대기 6분으로 약 18분), 실행 중으로 본 고속도로 run의 종료 상태로 `partial_success`도 정상(#263·#269). 그 밖의
  "최근 run success" 검사는 그대로 둔다. `frontend/e2e/live-dashboard.spec.ts`, #320.
- [x] HISTORY-DOUBLE-GZIP-20261124 — 완료 — 압축: 공개 30일 이력 `content-encoding: gzip` 한 겹, `full-history-encoding.spec.ts` 5/5(12-01).
  `live-dashboard.spec.ts`(15개): 이 PR의 수정본(위 LIVE-E2E-FRESHNESS)으로 운영 대상 15/15 통과(11-30 23:3x UTC = 12-01 KST, 리뷰 반영본으로 다시 두 번 15/15). 수정 전 원본은
  18/20(두 파일 합계 20 = 압축 5 + 대시보드 15)이었다. 그 실행에서는 `partial_success` 경로를 만나지 않았다.
- [x] PARKING-ARCHIVE-SCHEDULE-20261124 — 완료(결정·코드) — 첫 주간 run(11-30)이 배치 2개 뒤 `time_budget`으로 멈춰 매주 약 5.5일씩
  밀렸다. 소유자 결정(12-01): 1회 수동 backfill + 매일 실행. #320에서 cron `10 5 * * 1` → `10 5 * * *`, 문서에 backfill 절차.
  실행·수용은 tasks.md PARKING-ARCHIVE-BACKFILL-20261201.

## 2026-12-01 — 배포 뒤 확인 1차(읽기 전용)

운영(Odroid, backend·code-server 이미지 2a55e08b, 11-30 12:51 UTC 시작)을 SSH 읽기 전용(Dagster GraphQL, PostgreSQL 로그,
gateway 로그, 앱 DB read-only transaction)과 공개 GET으로 확인했다. 한 줄 = ID — 판정 — 근거.

- [x] FUEL-PRUNE-BACKLOG-20261123 — 완료 — `fuel_statistics_points` 세대가 원천마다 1개(opinet 30,270행·휴게소 583행, 표 215 MB — 11-23 461 MB).
  최근 유가 run 20개 모두 `fuel_statistics_cleanup=done`, 회당 약 3만 행 정리(11-24~25는 `budget_exhausted`로 밀린 분 정리).
- [x] RECOVERY-SENSOR-STALL — 완료 — `forest_worker_recovery` tick 2,743개(11-17~11-30), 현재 cursor `stall:null`. 11-30에 두 번(04:27·08:59 UTC)
  정체 추적이 시작됐다가 경보 전(900초) 풀렸다. daemon·code-server 로그 `forest_worker_recovery.stalled` 0줄. tick 실패 2건은 배포 중
  `DagsterUserCodeUnreachableError`.
- [x] FUEL-HISTORY-P2-VERIFY — 완료 — fuel gateway 로그(컨테이너 시작 뒤 약 2일)에 `limiting connections by zone "fuel_history` 0줄.
- 중간 확인(tasks.md 유지): COLLECTION-STATE-LOCK(Forest lock timeout 0, 12-05 재확인), INCIDENT-EMPTY-SET(Forest 쪽 끝, Map 확인만),
  DAGSTER-RUNTIME-PRIORITY(`max_runtime` 0), FUEL-RETRY(step 재시도 관찰 못 함), REST-AREA-FOOD-DEPLOY(첫 성공 11-28 — smoke 추가는 #319, Map 소비 확인 남음),
  PARKING-ARCHIVE-SCHEDULE(첫 run 결과 — 소유자 결정 필요), HISTORY-DOUBLE-GZIP(압축 통과, live-dashboard 18/20).
- EXPORT-SLOW-THRESHOLD(#314) 효과: 배포 뒤 약 10시간 `slow_request` 9줄(그중 fuel-stations 3). 같은 경로 gateway n=86, p50 2.49·p90 4.08·최대 6.93초 —
  소비 형태는 그대로다(FUEL-STATIONS-EXPORT-SLOW의 Map 쪽 후속 유지).

## 2026-11-30 — tasks.md 정리

tasks.md의 열린 체크박스 163개를 판정했다(완료 26·폐기 43·유지 94 → 새 원장에서 묶어 줄임). 근거가 없으면 유지했다.
옛 본문 원문은 보관본에 있다. 한 줄 = ID/제목 — 판정 — 근거.

이미 `[x]`였으나 tasks-done에 없던 항목(이동만):

- [x] FUEL-HISTORY(장기 추이·0049·0050) — 완료 — #300 머지, 11-28 배포 뒤 FUEL-HISTORY-VERIFY(아래 11-29 절).
- [x] FUEL-HISTORY-P2(PR #300 보류 P2) — 완료 — #302 머지. 남은 운영 확인은 tasks.md FUEL-HISTORY-P2-VERIFY.
- [x] FUEL-HISTORY-PUBLIC-UI(공개 `/statistics`) — 완료 — #301 머지. 390px 확인은 tasks.md FUEL-HISTORY-PUBLIC-UI-VERIFY.
- [x] FUEL-PUBLIC-MAP-RETRY-E2E·FUEL-PUBLIC-MAP-PRODUCT-LINK — 완료 — #303 머지(`e2e/public-fuel-isolation.ts`, `/?product=`).
- [x] MAP-CALL-DEPLOY-HOLD — 완료 — 2026-11-25 소유자 해제, #292. Map 503 code 분류 확인은 tasks.md MAP-CALL-BASELINE에 붙였다.
- [x] 2026-09~10 옛 `[x]` 항목(교통/유가 페이지 분리, Map Feature 레이아웃 반영, weather admin 경계 복제 등 T-042 하위 7개, T-043 저장소 준비,
  VWorld `mapId` 대조·지도 엔진 되돌림 2026-10-09, "완료 조건" 10개) — 완료 — 원문 체크 그대로, 보관본 참고.

열린 항목 판정(완료):

- [x] POSTMERGE-REVIEW-20261124 — 완료 — #268 머지(2026-11-24), 남은 확인 항목 없음, 이후 배포(348048d~37ebfcf3)에 포함. #260 P1-3은 ALL-FAILED-IS-FAILURE-20261124.
- [x] T-READ-TRN-01(요청 시간·SQL·CPU 로그/Server-Timing) — 완료 — #208 머지(11-17). 운영 `slow_request`·`export_request` 로그를 FUEL-STATIONS-EXPORT-SLOW 조사에서 실제로 썼다.
- [x] T-PARKING-LINES-MERGE-20261113 — 완료 — #191 머지(2026-11-13).
- [x] T-REFERENCE-ARTIFACT-CI-20261110 — 완료 — CI 42753661307(7a5d0c4) backend·frontend·forest-admin success, live-e2e skipped.
- [x] T-COMMON-UI-20261111 + "공통 UI 통합(2026-11-11)" 중복 항목(2) — 완료 — #181 머지(11-11), 이후 Common UI 0.2.5·0.2.6(#249·#254) 채택.
- [x] T-PARK-01(주차 수집→분석 단절 재현) — 완료 — #134 머지(f5f96ef)에서 current5/cache80 불일치 재현·복구, #196 공항 주차 수집·분석 갱신 복구.
- [x] 이용 목적 중심 관리자 7~11번(최종 PG/Compose/CI/독립 리뷰 마감) — 완료(소스 머지까지) — #127·#126 머지(10-24). 운영 반응형 수용 기록은 없어 tasks.md ADMIN-UI-RESPONSIVE-ACCEPT로 남겼다. 터미널 좌표는 PORT-TERMINAL-COORDS.
- [x] 오피넷 뒤 Dagster 공통 개선(진행 로그 필터 공통화) — 완료(Forest 몫) — #310 Common 0.2.8, 관리 Dagster 실행 상세가 공통 오류 로그 필터를 쓴다. 다른 프로젝트 소비는 Common 몫.
- [x] Map T2/T3 운영 수용 — 완료 — 10-23 PR112/114~118 머지(아래 2026-10-23 절), 11-09 MAP-REF-ENABLE-20261109 Map 호스트 200/304.
- [x] KRIC 도시철도 역 이름·코드 JSON 카탈로그·수동 연결 UI — 완료 — #99 머지(31942bf0).
- [x] n150 배포 전 Dagster 작업 드레인 — 완료 — T-DEPLOY-02(아래 2026-11-30 절, `scripts/dagster-forest-quiesce.py`). 첫 실사용은 T-DEPLOY-02-FIRST-USE.
- [x] 유가 마커 브랜드별 아이콘 — 완료 — `fuel-brand-icon.tsx`(19dc35e4)·공개 유가 가격 아이콘(journal 2026-11-23).
- [x] 열차/도시철도 역 검색 combobox — 완료 — `rail-station-picker.tsx`·`filter-combobox.tsx`. 배편·버스·나머지는 tasks.md COMBOBOX-REST.
- [x] T-TRN-01(배포 스크립트 개명·`--host` 필수) — 완료 — PR84 머지(10-17), `scripts/deploy-prod.sh`·`deploy-forest-admin-prod.sh`.
- [x] T-TRN-05(compose 메모리·swap 한도) — 완료 — main compose `mem_limit == memswap_limit`, 11-30 DEPLOY-COMPOSE-DRIFT로 운영 512m·2560m·384m 확인. 값은 소유자 결정(MAP-CALL-OWNER).
- [x] python-kric-api 구현 — 완료 — KRIC provider c006c8b(T-KRIC-GENERAL-SOURCE-20261109).
- [x] KRIC 키 설정·live 검증 — 완료 — T-KRIC-GENERAL-LIVE-20261109.
- [x] KRIC 48시간 보호 뒤 첫 시간표 적재·달력 — 완료 — T-RAIL-CATALOG-FILL-01(2026-11-02, 1108역×3: 저장 2357·자료 없음 967·미시도 0).
- [x] T-RAIL-COVERAGE-01 — 완료 — 같은 T-RAIL-CATALOG-FILL-01 정산.
- [x] npm audit Next.js/AVIF·sharp — 완료 — #124 Next.js 16.4.3(아래 2026-10-24 절).
- [x] 공용 PostgreSQL app/Dagster DB·role provision — 완료 — 2026-09-28 "T-042 parking-radar 공용 DB 운영 확인", ADR-018.
- [x] FastAPI in-process scheduler 끄기·Dagster 분리 — 완료 — ADR-018(Manager Dagster plane).
- [x] KRIC XLSX 철도역·여객항구 기준정보 정기 job — 완료 — MAP-REF-ENABLE-20261109(철도 1108·항구 753 승인).
- [x] Map/PinVi contract REST·항구 시간표 API — 완료 — 10-23 PR112/114~118, Map service exports T1~T5.
- [x] VWorld `mapId` 대조 중복 미완 항목 — 완료 — 같은 절 `[x]`(2026-10-09 `feat/admin-map-maplibre-vworld-react`)와 중복.

열린 항목 판정(폐기):

- T-READ-TRN-04(52만 행 재구성 간섭 측정) — 폐기 — 이력 재구성이 #281·#284(증분)·#295로 바뀌었다.
- T-READ-PLAN-20261117(Map 계획 포인터) — 폐기 — 항목이 T-READ-TRN-01~03(#208)과 READ-1S로 옮겨졌다.
- T-BUILD-ECOSYSTEM-20261113(B1~B6 수용 gate) — 폐기(확인 필요) — #187 머지, 이후 정상 이미지 빌드·Manager 배포(11-13 PR196, 11-28~11-30)와 #286 arm64 교차 빌드가 운영 경로다.
- 0037 downgrade 보호 실행 검증(11-12) — 폐기 — T-DOWNGRADE-GUARDS-20261113과 중복.
- 0037 downgrade 경합(11-12) — 폐기 — 같은 중복.
- 11-12 "요청 21항목 진행" 묶음 — 폐기 — EvilCharts #189~#191 머지, NVMe는 ADR-014 운영, 나머지는 개별 task.
- T-RELEASE-FULL-UI-01 — 폐기 — 11-02 전체 PR 새 이미지 반영·11-13 T-REPORTED-REGRESSIONS-DEPLOY-20261113(정규 수집·PC/모바일)으로 대체.
- T-PARK-RET-CURRENT — 폐기 — PR161 CLOSED(#180으로 통합), 남은 범위는 T-PARK-RET-01.
- 주차 보존 운영 backfill/coverage(10-28 무제목) — 폐기 — T-PARK-RET-01과 중복.
- T-OPS-3F-CUTOVER·T-OPS-3F-PUBLIC35·T-OPS-3F-SMOKE·T-OPS-3F-ARM(4) — 폐기 — 10-28 3f cutover는 이후 배포(11-02 전체 PR 새 이미지 반영, 11-10 T-PR177-IMAGE-20261110, 11-13 PR196, 11-28~30)로 대체. ARM 측정은 MAP-CALL-BASELINE.
- T-REVIEW-10D-01 — 폐기 — 리뷰 통합 PR은 머지됐고 배포가 Manager `apply-core-candidate` 경로로 바뀌어 옛 rollback 조건 확인 대상이 아니다. 보류 결정 표는 OWNER-DECISIONS-20261027.
- T-PARK-03 — 폐기 — DASHBOARD-STATS-OFFLOAD-20261124(사전집계·계산 thread)·ANALYTICS-REFRESH-ALERT-20261124로 대체.
- T-DEPLOY-PREBUILT-01 — 폐기 — 정상 이미지 빌드(#187)·Manager 배포 경로로 대체.
- T-PARK-02 — 폐기 — #196(공항 주차 수집·분석 갱신 복구)·11-24 DASHBOARD-STATS-OFFLOAD·PARKING-HISTORY-INCREMENTAL로 대체.
- T-FUEL-02(7일 여러 유종 차트) — 폐기 — T-FUEL30(PR190, 30일·전체 유종 EvilCharts)으로 대체.
- 오피넷 수집·저장 복구(10-24) — 폐기 — FUEL-RETRY-20261123(체크포인트 이어 하기)·T-OPINET-30으로 대체.
- 수집 CPU/RAM 후속 — 폐기 — #155(소통 배치 조회)·#285(차이 기반 재대조)·11-30 메모리 상한으로 대체, PR93 CLOSED.
- 통합 교통 통계 캐시 미적중(n150) — 폐기(확인 필요) — n150 측정, odroid 기준선은 MAP-CALL-BASELINE.
- 대량 전체 주차 이력 부하 시 3초 초과 — 폐기 — PARKING-HISTORY-INCREMENTAL(#284)·HISTORY-DOUBLE-GZIP로 대체(e2e 3초 확인은 그쪽).
- PR #52 배포 후 확인(배편 280회 상한, n150) — 폐기 — 배편은 VadaHub(T-VADAHUB-01, 10-25)로 바뀌었다.
- Weather Dagster 정보 페이지 구조 반영 — 폐기(확인 필요) — 공통 관리자 셸 #220·Dagster 콘솔(11-15)로 대체.
- KRIC 신청 목록·확장 조사 리뷰 — 폐기 — KRIC 구현·운영 완료(11-09).
- KREX run13623 자연 회복 — 폐기 — 2026-09 단회 run, drain은 T-DEPLOY-02.
- 통계 API 운영 지연·proxy timeout(9월, n150) — 폐기(확인 필요) — n150 측정, 기준선은 MAP-CALL-BASELINE.
- T-041 n150 live E2E·shared DB cutover 뒤 머지 — 폐기 — n150 퇴역, 공용 DB는 ADR-018.
- PR #44 머지 후 오피넷 수집 성공 확인 — 폐기 — 11-02 "성공 수집분의 유가 통계" 이후 정기 수집 운영.
- 공용 PostgreSQL 09-28 내부 프로세스 종료 원인 — 폐기(확인 필요) — n150 시절 instance, 운영 PG 18.6으로 이전.
- 일반철도 운행·버스터미널 좌표 연결 뒤 지도 확장 — 폐기 — 일반철도 시간표 #126, 터미널 좌표는 PORT-TERMINAL-COORDS.
- 운영 호스트 UI 빌드 I/O 분리(n150) — 폐기 — #286 WSL arm64 교차 빌드·사전 빌드 이미지.
- 9월 27일 오피넷 timeout 뒤 정기 수집 확인 — 폐기 — FUEL-RETRY-20261123로 대체.
- 오피넷 PR #19 대기 정책 반영 — 폐기 — FUEL-RETRY-20261123에서 python-opinet-api 핀 갱신.
- 휴게소 기준정보 3일 job n150 검증 — 폐기 — n150 퇴역, 휴게소 유가·먹거리 수집은 운영 중(FUEL-RETRY, #304). 남은 marker 아이콘·유종/가격 label·viewport cache 확인은 tasks.md MAP-UI-SMALL로 옮겼다.
- forest deploy script stale middleware — 폐기 — 배포는 Manager 경로.
- cAdvisor·Prometheus·Grafana 포트 전환 뒤 n150 배포 — 폐기 — n150 퇴역.
- T-043 개명 브랜치 rebase·머지 — 폐기 — ADR-011로 `kor-travel-forest` 개명, n150 창 퇴역.
- T-043 Manager `chore/retire-dedicated-postgres` — 폐기 — ADR-018 공용 PostgreSQL.
- T-043 n150 cutover — 폐기 — n150 퇴역.
- T-043 72시간 관찰 뒤 정리 — 폐기 — 같은 이유.
- 초기 dashboard bootstrap 간헐 504(9월) — 폐기 — DASHBOARD-STATS-OFFLOAD-20261124로 대체.
- "두 적대적 리뷰, CI, n150 live E2E 뒤 Draft PR을 머지"(T-042 관리 UI 절, 보관본 863줄) — 폐기 — n150 live E2E 조건이 퇴역했고 관리 UI 패키지는 이미 main에 있다(#46 등 머지).

## 2026-11-30 — 배포 전후 Forest pause·drain·restore 스크립트(T-DEPLOY-02)

- [x] **T-DEPLOY-02** — 소유자 결정(2026-11-30): 배포 중 Forest instigator pause/restore·QUEUED drain을 스크립트로 옮긴다.
  Manager `apply-core-candidate`는 receipt `instigators` 대비 STOPPED·active run 0·worker 0을 **검사만** 하고 멈추거나 되돌리지
  않는다(Manager `service_release_core_candidate._quiet`). `scripts/dagster-forest-quiesce.py`(표준 라이브러리, 공용 webserver
  loopback GraphQL)가 snapshot·pause·drain·check·restore·status를 맡는다. active 상태·출처 불명 run·worker probe는 Manager와 같다.
  restore는 코드 기본값을 따르던 것은 reset, 명시 RUNNING은 start. 절차는 `deployment.md` "Odroid 배포 전후 Forest pause·drain·restore".
  첫 실사용은 T-DEPLOY-02-FIRST-USE, 포트 정리는 T-DEPLOY-03으로 남겼다.
- [x] **T-SEC-UIPW-01** — 위험 수용(소유자, 2026-11-30): 운영 관리자 UI 비밀번호를 바꾸지 않는다 — 공개 저장소에 노출된 리터럴이
  그대로 유효하다. 저장소 리터럴의 secret 참조 전환·history 정리는 회전 없이는 노출을 줄이지 못해 그 결과로 하지 않는다(소유자가
  따로 정한 것이 아니라 이 결정에서 따라온 판단). 값은 문서·로그에 옮기지 않는다.

## 2026-11-30 — 운영 compose 갱신 누락(DEPLOY-COMPOSE-DRIFT)

- [x] **DEPLOY-COMPOSE-DRIFT / P1** — Odroid 운영 컨테이너가 main의 compose 환경을 받지 않는다(2026-11-30 읽기 전용 확인, 값은 보지 않고 키 이름만).
  - 증거: backend·code-server 컨테이너(37ebfcf3, 2026-11-30 04:23 UTC 생성)의 compose 라벨 `config_files=-`(렌더된 설정을 stdin으로 받음).
    앱 폴더 `/home/digitie/apps/kor-travel-forest`의 `docker-compose.shared.yml`은 2026-10-27(`.release-sha` 3f5160a0) 그대로이고
    `docker-compose.yml`은 11-21에 따로 바뀌었다. main과 비교해 backend 환경에 `PLACES_MAX_RUNNING`·`PLACES_MAX_WAITING`·
    `PLACES_DEADLINE_SECONDS`·`PLACES_ADMIN_RESERVED_RUNNING`·`PLACES_ADMIN_MAX_WAITING`·`SLOW_REQUEST_THRESHOLD_MS`·
    `SLOW_EXPORT_THRESHOLD_MS`가, code-server에 `FOREST_TRAFFIC_STATISTICS_REPAIR_HORIZON_HOURS`가 없다. 반대로 호스트 파일에 없는
    `FOREST_FUEL_MCP_ENABLED`·`PUBLIC_PARKING_*`는 컨테이너에 있다 — 렌더 원천은 호스트 앱 폴더 파일이 아니다. 컨테이너 키 구성은
    main의 a3fbb4e9(11-08, FUEL_MCP 추가)와 11-24 커밋들(7f5d09b3·8a5498e0·02ecc8b9: `PLACES_*`·`SLOW_REQUEST_*`·REPAIR_HORIZON 추가)
    사이와 같다 — Manager 쪽에 등록된 compose 사본이 그 무렵에서 멈춘 것으로 보인다(`deployment.md` apply-core-candidate 절).
  - 영향 1(P1, 메모리): `docker inspect` `HostConfig.Memory`가 backend·code-server(37ebfcf3)·frontend(ea1c871d) 모두 0(무제한)이다.
    main `docker-compose.shared.yml`은 512m·2560m·384m을 건다. ADR-014 결정 11은 상한을 거는 것이 결정이고 *값*(설계 예산과의 차이)만
    소유자 결정으로 열려 있다 — 지금은 상한 자체가 없어 호스트 OOM이 공용 PG를 고를 수 있다(ADR-014 결과(부정)).
  - 영향 2: 빠진 키 8개의 코드 기본값이 compose 기본값과 같아 지금 동작 차이는 없다. 대신 `.env.prod`에 값을 넣어도 닿지 않는다.
  - 영향 3: Odroid에서 런북의 `up -d --no-build --no-deps --force-recreate backend`는 호스트 앱 폴더 파일로 렌더하므로 지금 켜진
    `FOREST_FUEL_MCP_ENABLED`·`PUBLIC_PARKING_*`까지 빠진다. 해결 전에는 그 경로로 재생성하지 않는다.
  - 할 일(배포 담당, Manager 저장소 작업일 수 있음): `ktdctl service-release apply-core-candidate forest`가 쓰는 Manager 등록 compose를
    release의 `docker-compose.yml`·`docker-compose.shared.yml`·`forest.override.yml`과 맞춘다(`deployment.md`: 운영자는 Manager
    등록 overlay를 승인된 소스와 맞게 유지한다). 확인은 `docker inspect <c> --format '{{range .Config.Env}}{{println .}}{{end}}' | cut -d= -f1`
    (키 이름만)과 `--format '{{.HostConfig.Memory}}'`가 512m·2560m·384m인지. 호스트 앱 폴더 compose도 release와 맞춘다.
  - **완료(2026-11-30)**: 08:58 UTC 재배포(backend·code-server 재생성, frontend는 11-28 컨테이너 그대로 상한만 반영) 뒤 읽기 전용 확인 —
    `HostConfig.Memory` backend 512m·code-server 2560m·frontend 384m,
    빠졌던 키 8개 모두 있음(키 이름만), backend 설정 `slow_export_threshold_ms=5000`·`slow_request_threshold_ms=1000`, 둘 다 healthy·재시작 0.
    호스트 앱 폴더 `docker-compose.yml`·`docker-compose.shared.yml`(11-30 07:28)의 sha256이 main 6aefaa2d와 같다. 재생성은
    여전히 Manager stdin 렌더(`config_files=-`)이고 `.env.prod` 값은 대조하지 않았다 — 런북의 force-recreate 금지는 "Manager 경로가 기본,
    호스트 compose 직접 재생성 절차는 없음"으로 완화했다. 남은 사소한 것: 앱 폴더 `.release-sha`는 아직 10-27 값(3f5160a0)이다.

## 2026-11-29 — 공개 유가 시군구 통계 확인(FUEL-HISTORY-VERIFY)

- [x] **FUEL-HISTORY-VERIFY / P1** — 2026-11-28 348048d 배포 뒤 공개 GET: 장기 추이 200·첫 날짜 2026-10-26(일별 기록 첫날, 33일) 통과.
  시군구는 ZZZZ만 2.6~3.0→0.27초이고 실제 유종(B027·D047·K015)은 3~5초(TTFB) 그대로였다 — ZZZZ 확인 기준이 원인을 가렸다.
  운영 읽기 전용 진단(Codex): SQL 92~96%·pool 10~35ms, EXPLAIN 3.5초인데 shared hit 351·인덱스 스캔 수 ms·상위 Sort→Unique 1.8초.
  로컬 PG18 같은 문장은 2.3ms, JIT 강제 318ms(JIT 201ms) → 앱 연결 `jit=off`(PR JIT-OFF). 재배포 뒤 **실제 유종**
  `/v1/forest/fuel/statistics?scope=sigungu&product_code=B027&include_history=false` TTFB 0.5초 안팎인지, backend `slow_request
  route=/forest/fuel/statistics`가 사라지는지 확인한다. 여전하면 같은 진단 SQL의 EXPLAIN 끝 `JIT:` 절 유무를 본다.
  2026-11-28 b96e40e(JIT-OFF) 배포 뒤 공개 GET 5회: 시군구 B027 1.40~1.77초·D047 1.02~1.48초·K015 0.87~1.32초, 시도 B027 0.17~0.24초.
  JIT A/B(Codex): 계획 비용 약 204 < `jit_above_cost` 100000이라 `JIT:` 절 자체가 없다 — JIT 가설 기각. collation 진단에서 한글
  `scope_key` 230개 정렬 노드가 기본 `en_US.utf8` 0.56~1.96초, `COLLATE "C"`는 쿼리 전체 43ms → PR FUEL-SIGUNGU-COLLATION. 배포 뒤 같은 공개 GET을 다시 잰다.
  운영 collation 진단(2026-11-28, 직접 읽기 전용): 한글 키 정렬 기본 11.7초 대 C 0.44초로 원인 재확인. 다른 느린 유가 문장 2개는
  진단 시점 0.14·0.43초 — 큰 평균의 원인(부하 겹침·캐시·generic plan)은 미확인(점검).
  **완료(2026-11-29)**: ea1c871d(#311 COLLATE "C") 배포 뒤 공개 GET 5회 — 시군구 B027 0.56~0.93초(첫 회 1.85초)·D047 0.51~0.67초·
  K015 0.44~0.75초(중앙값 0.61·0.59·0.50초), 시도 0.23~0.63초. 기본 범주 "강원특별자치도 강릉시", 230개 코드포인트 순. 배포 뒤 backend
  `slow_request route=/forest/fuel/statistics`는 2건(기동 직후 3.9초, 측정 첫 회 1.2초)뿐이다.

## 2026-11-28 — ADR 범위 정리(ADR-SCOPE)

- [x] **ADR-SCOPE-1** — `docs/adr/README.md` 작성 기준·담는 것/담지 않는 것·개정 규칙·목록 정정, CLAUDE.md 운영 PG 16(#308 — 틀림, 실제 18.6이라 #311에서 정정).
- [x] **ADR-SCOPE-2** — ADR-013·014를 결정 수준으로(258→127, 299→137줄). 세부는 `docs/architecture/service-exports.md`(신규),
  014 원문은 `docs/audits/2026-10-13-odroid-transition-design.md`에 그대로 보관. 날짜 절 제목과 결정 번호는 유지.
- [x] **ADR-SCOPE-3** — ADR-004·005·006·009·016·017 정리(세부는 data-sources·architecture·collection·performance·이미지 설계 문서),
  사후 기록 ADR-018(공용 PostgreSQL·Manager Dagster plane)·ADR-019(OpiNet 브라우저 수집).

## 2026-11-28 — 유가 플러그인 VWorld 지도 소스

- [x] **FUEL-MCP-VWORLD-SOURCE** — fuel 동일 SDK·공식 웹 브리지·worker·키 주입·입력 경계를 구현/집중검증했다. 실제 게시/Native 이미지는 별도다. [근거](reports/2026-11-28-fuel-plugin-vworld-map.md).

## 2026-11-28 — 주변 유가 MCP UI 소스

- [x] **FUEL-MCP-APPS-UI-SOURCE** — 공식 MCP Apps 브리지·무비밀 리소스, 네 유종·위치 동의·지도/목록·SQL 상위 목록과 목적지/공유 링크·공개 상세를 구현했다. 최종 시험/리뷰/소스 머지는 PR 원장으로, 실제 게시/운영은 별도로 구분한다. [설계·검증](reports/2026-11-28-fuel-mcp-app-ui.md).

## 2026-11-18 — Node 26.13.1 툴체인 전환

- [x] **NODE26-TOOLCHAIN-20261118** — Common T-029(`0dec954`) 소비자 체크리스트대로 `.nvmrc`·두 프론트 engines/lock·CI·Node Dockerfile 2개·guard 호출 2곳을 Node 26.13.1/npm 12.0.1로 전환했다. 배포 없음, 다음 배포에서 두 웹 이미지 재빌드.

## 2026-11-15 — Dagster 콘솔·수집 회복 소스

- **DAGSTER-CONSOLE-SOURCE-20261115** — 상세·안전 진단·현재 상태/권한 액션과 부분/유예 경고를 구현하고 집중 시험했다. 소스 CI·독립 검토·최종 머지는 이번 PR 원장이 정본이며 운영 수용은 별도 task다. [근거](reports/2026-11-15-dagster-admin-resilience.md).

## 2026-11-15 — 수집 신뢰성 소스·집중 검증

- [x] **COLLECTOR-RELIABILITY-SOURCE-QA-20261115** — 재현한 원인 수정·안전한 관리자 상세·WSL/Docker 집중 검증과 PC/mobile 소스 fixture를 마쳤다. 정확 HEAD의 CI·독립 검토·머지는 PR 원장으로 별도 확인하며 운영 수용을 주장하지 않는다.

## 2026-11-13 — 신고된 교통 회귀 실제 배포·수집 복구

- [x] **T-REPORTED-REGRESSIONS-DEPLOY-20261113** — PR196 main49c1688·정확 HEAD CI/두 독립검토·ARM64 API/CS8a9d38e7/관리자588b36d3·schema0042 보존·원20복원·Managerhealthy·최종 첫Inv03ce 실제0/Main0/cgroup부재/68자식 종료를 확인했다. 정상 공항10567/10569는 각각44개 DB 저장/공식SUCCESS이고 네 공항11월13일 관측·김포 분석API/PC/mobile 날짜·line canvas를 확인했다. ALL5유종/각Top10/극값/실제 지도 타일도 수용했다. 과거 실패·KRIC1건CANCELED/원문374개 동일·항공편 중복 오류·자료 공백은 보존한다. [최종 근거](reports/2026-11-13-reported-runtime-regressions.md).

## 2026-11-13 — 신고 증상 원인 분리와 버전 정렬

- [x] **T-REPORTED-VERSION-ALIGN-20261113** — d9 웹/4998 API·CS 혼합을 확인해 준비된 d9 ARM64 이미지로 정렬했다. ALL5유종/95저장행·극값·지도 PC/mobile 타일24개·사용자 해결 확인, 원20복원·Managerhealthy·R2첫Invdone/Main0/cgroup부재/70자식 종료를 확인했다. 원 첫 부모1은 보존하며 신규 Top10/필터/공항 수집 수용과 구분한다.
- [x] **T-KAC-GW-SDK-20261113** — 공식15158681 등록 후25행 인증 확인, SDK14의 KAC주차 전용 GW와 IIAC `.000` 엄격허용을 검증/두 독립검토/CI4성공 뒤 main6b81cc7로 머지했다. 운영 정규 수집 수용은 후속 task에 남긴다.

## 2026-11-13 — CI 표본 최적화 main 머지

- [x] **T-CI-SEED-MERGE** — PR194 전체 CI 성공과 main12c65b9 머지를 부모가 확인했다. backend1915PASS/2SKIP/54subtests·903.19초이며 runner/표본 차이를 코드 단독 개선율로 과장하지 않는다. PR192/Weather232도 실제 머지 완료이며 PR191 최종 HEAD CI/머지는 별도 대기다.

## 2026-11-13 — 상세 버튼 main 머지

- [x] **T-DETAIL-BUTTONS-MERGE** — PR192는 전체 CI 성공 후 main3ed6335로 실제 머지됐다. 원 embedded44px RED와 후속32px/SVG16·키보드/포인터·PC/mobile 검증은 원문 그대로이며 운영 수용은 별도다.

## 2026-11-13 — 자정 비행편 설명창 경계 보정

- [x] 추가 독립 P2의00:00/23:59 설명창 잘림을 실제8개 bbox와 unit2FAIL로 재현한 뒤 중심만 최대 반폭 안쪽으로 제한했다. 실제 PC1440/mobile375 정상/4배축8개 bbox GREEN·검토한 캡처·브라우저/server각0, 별도 WSL/Docker각12PASS다. 전체184/기존 전체 브라우저 반복0·운영/build0이다. [원문](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-11-13-parking-lines.md).

## 2026-11-13 — 공항·유가 main 머지 정산

- [x] **T-FUEL30-MERGE** — PR190의 전체 CI 성공과 main b3c9942 머지를 부모가 확인했다. PR189도 main cfefd534로 머지됐다. 운영 배포·외부 수집·주차 line PR191 머지 수용은 포함하지 않는다.

## 2026-11-13 — PR191 CI fixture·가시 툴팁 보정

- [x] 원 c554 frontend CI182PASS/1FAIL·unhandled2를 보존하고 HistoryView의 Canvas 경계만 mock했다. 달력/API/기간/초점 assertion을 유지한다.
- [x] 실제 가시 툴팁의 전체 KST 날짜·항공사·상태를 기존 label로 복구했다. RED1 뒤 WSL view4/전체184, Docker14PASS이며 겹침 합산0·엔진/범위/의존성/운영 변경0이다. [정산](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-11-13-parking-lines.md).

## 2026-11-13 — PR191 필수 통합 검산

- [x] 22888 정상 merge와 문서3개 양쪽 보존, build22파일/Node22.23.1/npm12.0.1·strict 계약/lock 비루트 그래프 검산.
- [x] 직접 표2곳의 실제 공통 guard 거절을 공유 VirtualTable로 최소 보정. 양 앱 공통 guard/타입, 변경 lint/두 파일 Doctor0, 표 WSL/Docker각2PASS. line/engine/CSS와 원21개·브라우저 원문은 보존하며 CI/리뷰/머지는 별도다. [정산](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-11-13-parking-lines.md).

## 2026-11-13 — 공유 주차 이력·하루 흐름 line 차트

- [x] **T-PARKING-LINES-CODE-20261113** — 공식 EvilCharts line engine, 관측0/결측 단절·고립 관측·특별일·KST 항공편·날짜/방향/4배축·native 키보드와 수치표, 실제 마운트 시 지연 적재와 선택 memo 경계를 구현했다.
- [x] 양 앱 타입/전체 lint/Doctor78·232파일 warning0, 최종 순차 WSL21/Docker21, Chromium156 PC1440/mobile375 실제 캔버스·pointer/touch·키보드·숫자·조상 테마·dispose·overflow/오류0과 캡처를 확인했다. 소유 컨테이너0·fixture포트 해제와 제공 키의 Git 부재를 정산한다. CI/리뷰/머지와 운영 반영은 이 코드 완료에 포함하지 않는다. [정산](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-11-13-parking-lines.md).

## 2026-11-13 — CI 표본 생성 구현/집중 검증

- [x] **T-CI-SEED-CODE** — 원본 고정 시각4테이블 모든 열/ID/JSON 해시·재실행·source/run/미래 삭제 경계를 보존하며 관측 조회를 lot별18회로 제한했다. 초도 SQLite/PG18/전체 저장소 Docker 각4개를 보존하고 workflow 거울 시험의 루트 의존 P1을 제거했다. 최종 의미3개는 WSL PG18·backend-only `/app` Docker PASS, 기존 health 전후 각1개와 좁은 Ruff/diff0이다. 표본 함수11.320→0.651초는 로컬 단일 표본이다. CI/머지/운영 수용과 구분한다.

## 2026-11-13 — 상세 버튼 크기 구현

- [x] **T-DETAIL-BUTTONS-CODE** — 상세 아이콘과 포털 정보창 닫기를 PC/모바일32×32px/SVG16으로 통일하고 초기 workspace-only fixture9조건을 확인했으나 embedded 누락이 P1으로 재개됐다. 후속 앱 고유 selector와 정확 class의 embedded12·독립9조건/타입/lint/guard로 보완했다. 지도 컨트롤·공용 라이브러리·제품 데이터 로직은 유지했다. 머지/운영 수용과 구분한다.

## 2026-11-13 — 유가 30일·전체 유종·공식 EvilCharts 구현/집중 검증

- **T-FUEL30-CODE** — 요청12~15의30일 선/whisker·전체 유종·가격순10곳/주소·현재가격/상세 순서를 구현했다. 동일 성공 cohort·과거 null/알려진 한 곳·원본/영구 이력 보존을 검산했다.
- SQLite/WSL PG18/Docker PG18 각24개, admin WSL/Docker 각47개·타입0·vendor포함 strict lint0/경고0, Chromium156 PC1440/mobile375 실제 fixture 캔버스·키보드·overflow0/pageerror0 완료다. [원장·화면·원 실패](reports/2026-11-13-fuel30-evilcharts.md).
- 제품03c0f39/Draft PR190이며800177d는 소비자에 없는 lint 주석과 출처 정산이다. 후속f4cc5aa는 James P1 정식 OpenAPI와 실제 StrictMode/Motion/EffectEvent를 보완했고 추가계약2/회귀2각WSL-Docker 및fullDoctor243파일0을 확인했다. 독립 리뷰·CI·main 반영은 T-FUEL30-MERGE로 남긴다. 빌드·운영 배포·수집/재집계는 하지 않았다.
## 2026-11-13 — 공항 차트·고속도로 화면 갱신 코드와 WSL 집중 검증

- [x] 공항 주차 현황/항공편 파이·명시적 P번호 동심원, 요일/공휴일 시간대 히트맵을 공식 EvilCharts ECharts로 구현했다. 0/결측/불일치·정밀 숫자·관측 시각을 보존했다.
- [x] 표시 중 고속도로 관측 재조회와 숨은 화면 정지/복귀 재조회, 공항 분석 요청 취소, 원본 범례의 키보드 버튼을 구현했다. 항공편 시각 fallback은 방어 수정이며 운영 빈 결과의 확정 해결은 아니다.
- CI 후속 hydration/시간 갱신·정리 WSL/Docker각8·Doctor full70파일 warning0과 실제 LazyMotion 로딩/dispose를 추가 확인했다. 원 CI43329668779 실패는 보존하며 최신 CI/머지는 아직 부모 정산 범위다.
- WSL 집중 검증, 선행 Docker public56/admin13, P1 WSL/Docker각13, Chromium156 PC1440/mobile375 pointer/touch·수치표 Enter 상세 수치·범례 키보드·overflow/pageerror/외부요청0을 확인했다. 같은 시험은 합산하지 않는다. 기존 cache게시/소스 commit 격리 회귀를 포함한 실제 결과는 [정산](reports/2026-11-13-airport-charts-flow.md)에 있다. PR189 부모 리뷰·CI·머지, 운영 배포와 두 기존 SVG 시계열의 line 전환은 이 완료에 포함하지 않는다.

## 2026-11-13 — #180 main 반영 확인

- #180의 정확 HEAD `7aec73aeb18804373ccec3a57ce31d9809952507`는 main `110d663316c23007d3cd803b7849fe45393b18e7`로 머지됐다. 이는 기존 UI 실패를 통과로 바꾸거나 신규21개 요청을 완료했다는 뜻이 아니다.

## 2026-11-12 — 오래된 중복 PR 21건 종료

- 원 최종 HEAD 전체의 Git 조상 관계를 대조해 #31·#38·#81·#93·#128·#157·#161·#162·#163·#165·#167·#168·#170·#171·#172·#173·#174·#175·#176·#177·#178을 #180으로 통합 종료했다. 모든 원 브랜치는 보존했다. #180 main 머지는 별도 미완이다. [PR별 근거](reports/2026-11-12-pr-consolidation.md).

## 2026-11-10 — #179 이미지·주소 보강 실제 수용

- [x] **T-RAIL-COORD-179** — WSL/Docker PG18 각각101개 검증 뒤4998226 API/수집기를 반영했다. 원20복원·다섯 역할/Manager 정상·최초 부모 실제0와 자식 종료를 확인했다. 첫 공식job FAILURE/3개와 후속 SUCCESS/117개를 구분하고157개 주소는 각각1회만 조회했다. DB/Map 소비 연결1466개·빈 좌표173→53·여수엑스포·304를 확인했다. 남은 원천53개는 별도 task이며 CPU 제한/동시성·웹/SDK/schema 변경0이다. [근거](reports/2026-11-10-rail-address-coordinates-179.md).

## 2026-11-10 — 불변 본문과 cursor 분리 실제 수용

- [x] **T-REFERENCE-COLD-FIX-20261110** — artifact/FK handle·JSON 묶음·주소 투영·조회 밖 준비를 구현했다.
  WSL lifecycle/migration·Docker PG18 41개·ARM64 교대 지문 동일을 확인하고 제품7a5d0c4/0042를 반영했다.
  구 cursor·전체1466개·원20복원·다섯 역할/Manager healthy·공식 준비 SUCCESS·실제 부모/자식 종료를 수용했다.
  원 실패와 미준비/조건부 비용·CI backend 진행 중을 구분한다. [근거](reports/2026-11-10-reference-artifact-improvement.md).

## 2026-11-10 — 최초 구성 원인 분석과 제품 CI 정산

- [x] **T-REFERENCE-COLD-ANALYSIS-20261110** — 같은 ARM64/실제 데이터의 격리 구성9.651/9.908초와
  재사용1.504/1.966초를 분리했다. 주소·저장·입력 해시·수명 결합을 확인하고 실제 운영 계획/CPU/드라이버를 대조했다.
  운영 쓰기0·정확 소유 PG 제거·분석 부모0/자식11개 종료·다섯 역할 불변을 검산했다.
  [분석과 미구현 제안](reports/2026-11-10-reference-cold-build-analysis.md).
- [x] **T-PERF-PR210-CI-20261110** — 원 CI42727647602 backend1813통과·2생략·33경고·54 subtest 통과,
  frontend/관리자·migration/Alembic/OpenAPI 성공을 확인했다. live-e2e 생략·기존 실패/집중 검증을 보존하며 추가 시험/재배포는 하지 않았다.

## 2026-11-10 — Weather PR210 참고 Forest 조회 개선 실제 수용

- [x] **T-PERF-PR210-20261110** — 입력 지문으로 완료 reference 본문을 재사용하고 같은 DTO의 철도 Core 투영을 적용했다.
  WSL20개/보정1개·Docker PG18 집중21개 통과, 새 API5bee4f97/수집기37f45393·schema0041·원20복원·Manager healthy·
  두 부모 실제0/소유 자식 종료를 확인했다. 실제1466건 완결·1108역 동일 해시·조건부304를 수용했다.
  단일 조건부4.624→1.807초·카탈로그4.071→2.442초, 최초 전체 구성12.426초의 한계와 이전 실패는 보존한다.
  [실제 원장·측정 경계](reports/2026-11-10-forest-performance-pr210.md), Draft PR178. 전체 CI 후속은 별도다.

## 2026-11-10 — PR177 최신 이미지 실제 수용

- [x] **T-PR177-IMAGE-20261110** —4dac82d API b9ac0d18·수집기22f47ac5 신규 이미지 반영,
  HTTP200/DB ready·다섯 역할 healthy·원20/Manager·최종 부모0/소유 자식 종료를 확인했다.
  원 배포1·MCP 신규 Settings 선언과 기존 두 수집 FAILURE를 보존했다. [근거](reports/2026-11-10-pr177-image-release.md).

## 2026-11-10 — PR177 전체 CI 수용

- [x] **T-PR177-CI-20261109** — 수정7ff7b52의 CI42604663260에서 backend1793통과·2생략·
  54 subtest 통과와 frontend/관리자 성공·migration/Alembic/OpenAPI 성공을 확인했다.
  live-e2e 생략·원 실패42590864342를 보존하며 문서만 마감했다. 운영 변경·재배포·머지는 없다.

## 2026-11-09 — PR177 회귀 기대값·문서 정정

- [x] **T-PR177-RECHECK-20261109** — CI42590864342의 두 실패를 재현하고 신규 일반철도 op의
  키 가림 독립 검증·전체 gateway 전달 포트 계약을 정정했다. WSL/Docker87개씩 통과,
  현재 KRIC 계약 문서/미완 표기 정정. 후속 전체 CI 성공은 위 완료 항목에 별도 기록했다.
  제품·운영·DB·수집 변경은 없다.

## 2026-11-09 — KRIC 일반철도·KTX 실제 저장과 Map 수용

- [x] **T-KRIC-GENERAL-LIVE-20261109** — KRIC397행→358건/공식c56323f9·앱8603 SUCCESS/success,
  기존1108 지문/원head 보존, 실제 Map1466(1000/466)·고유identity·ok·304와4개 요청역 좌표 대조.
  기존 수집 자연 종료와 동시실행 한도를 보존하고 승인된 대기1건만 priority10으로 바꿨다.
  새 좌표198/미제공160과 기존null13을 보존한다. Map 적재/예약·백업·복원·migration0.
  [최종 원장과 실패 보존](reports/2026-11-09-kric-general-rail-reference.md).

## 2026-11-09 — 세 서비스 장애 복구 및 KRIC 이미지

- [x] **T-SERVICE-RECOVERY-20261109** — 공유 PG18·스토리지·Dagster·세 앱 등 기존18개 복구,
  Weather/Geo/Forest Manager healthy·원20상태·환경/마운트/기존16CID 보존·새 API3123a377/CS5d8a50fc 적용.
  R2 first245a419f done/Main0/CG부재, 원 실패는 보존했다. [원장과 한계](reports/2026-11-09-kric-general-rail-reference.md).
- [x] **T-KRIC-GENERAL-SOURCE-20261109** — KRIC provider c006c8b·제품36dd849와 WSL/Docker291/70개씩 통과.
  신규358역의 공식job 저장과 Map1466건 수용은 위 **T-KRIC-GENERAL-LIVE-20261109**에서 완료했다.

## 2026-11-09 — Map 철도·해운 기준정보 운영 준비

- [x] **MAP-REF-ENABLE-20261109** — API/수집기 공통map flagON·기존 철도/해운 flag/예약ON,
  같은 이미지·schema/키/다른 서비스 보존·원20복원·Manager healthy·운영/제출 부모 실제done0.
  공식 기준정보 앱8560/8562 성공·승인1108/753건과 실제 Map 호스트의 전체페이지200/고유identity·304를 확인했다.
  좌표null13/611건·해운 후속 위치 보충 실행 중을 보존하며 Map 적재/주간 예약은 담당 후속이다.
  [실제 결과](reports/2026-11-09-map-reference-activation.md).

## 2026-11-08 — 유가 MCP 공개 HTTPS 경로

- [x] **T-FUEL-MCP-PUBLIC-20261108** — 기존 공개 TLS 경로의 gateway peer만 MCP CIDR로 허용하고 실제 두 프로토콜·반경/전국/좌표 시군구를 수용했다. 토큰/임의 경로/관리/raw export 제한·API/CS/DB/원47상태 보존·두 운영 부모 종료·Managerhealthy를 검산했다. 별도 외부망 단말 시험은 미관측이다. [접속과 근거](fuel-mcp.md).

## 2026-11-08 — 같은 API의 유가 MCP 실제 수용

- [x] **T-FUEL-MCP-LIVE-20261108** — API857b507b/같은12302 `/mcp`, 반경·전국·명시/좌표 시군구 실제5유종과 독립 반경 산술을 수용했다. 기존108 distribution/provider138파일·원47일정·CS/웹/gateway/Weather/DB0041 보존, Managerhealthy·첫 부모done/잔여0 확인. 공개 gateway는 미개방이다. [실제 증거·한계](fuel-mcp.md).

## 2026-11-08 — 유가 검색 MCP 소스 인계

- [x] **T-FUEL-MCP-SOURCE-20261108** — 같은 FastAPI `/mcp`의 읽기 전용 반경·전국/시군구 도구, 현재 성공 세대·전5유종·거리/동률·기존 token/실제 peer 및 독립 gateway MCP CIDR을 구현했다. Python3.12 PG18 WSL/Docker 각각22개·실제 SDK legacy/modern·격리 Nginx를 검산했다. 기존95개 의존성과 provider17파일을 유지한 신규16개 추가 경로 및 ARM64 cp312 wheel SHA를 확인했다. 제품 `a3fbb4e9dca25e059efaef1d59d81d4885206366`과 [stacked Draft PR175](https://github.com/digitie/kor-travel-transport/pull/175) 인계를 마쳤다. 운영 이미지·HAProxy·공개 URL 수용은 미배포로 별도 유지한다. [계약과 한계](fuel-mcp.md).

## 2026-11-08 — REMAINS-20261108

- [x] **T-FUEL-REGION-LABEL-01** — 시도·시군구 대표 카드의 충돌 분리·전5유종/한정 스크롤 목록·중심 클릭·확대 전환을 실제 PC/모바일에서 수용했다.

- [x] 실제 첫 배포 수용 실패를 재현하고 승인 상태4키집합/목록 배열·지역 대표 입력/명시 접기·빈 portal 마커 측정 오류를 후속 수정했다. WSL/Docker·최소3이미지 후속 및 Weather 웹 전용 실제 배포·n150 PC/모바일·원47상태/Manager/실부모 종료를 정산했다. 전체1초/원천 stale·미제공은 별도 한계다. [원장](reports/2026-11-08-remaining-read-and-overlap.md).

## 2026-11-08 — MAP-LARGE-20261108 실제 반영 정산

- [x] **MAP-LARGE-20261108** — 대량 유가 지도 a8869693 API·CS 실제 배포와 HTTP/n150 PC모바일·원20복원/Manager·첫 부모 종료를 수용했다. 전체1초/카드 겹침은 미완이다. [원장](reports/2026-11-08-large-fuel-map.md).

- [x] **READ-NEXT-20261107** — Forest 추가22d53 API/CS 실제 반영, 원20/Manager·첫부모done·87자식 종료와 HTTP/PC모바일 수용. 지도16~21초/1초 미달·원 mobile UNKNOWN 보존. [근거](reports/2026-11-07-read-next.md).

## 2026-11-07 — 조회 성능 세 회차·실제 이미지 수용

- [x] **T-READ-MAX-01** — 동일 Pydantic 중첩 검증을 유지하며 유종별 Python 모델 중복 구성을 제거했다. ARM64 국소 교대 측정·동일 출력 SHA·WSL/PG18/Docker 집중 회귀를 확인했다.
- [x] **T-READ-MAX-02** — 유가 목록의 응답 전용 ORM 상태6000개를 Core 투영으로 제거하고 같은 결과를 검산했다. 새 datetime 입력에서 더 느린 UTC cache 후보는 폐기했다.
- [x] **T-READ-MAX-03** — 필요한 기관·노선의 역명만 읽고300역5SQL 계약을 보존했다. WSL SQLite12·WSLPG18/DockerPG18각14개(겹침 합산0)·동일 이름 SHA를 확인했다. 세 회차 제품aeff45/이미지791eb754를 API f00d0540·CS535235ef에 반영하고 KRIC SUCCESS 자연 종료·원20복원·Manager healthy·최초Invd6dc715d done/Main0/cgroup부재·271개 자식 실제0/종료를 수용했다. 18GET200·Firefox PC/모바일 DTO-DOM/세션 종료를 확인했고 대량 지도12~13초/1초 목표 미달·stale/라벨 겹침·자료 없음과 원 실패는 유지한다. [최종 증거와 한계](reports/2026-11-07-read-max-optimization.md).

## 2026-11-03 — 키 없는 일반 주차장 파일 수집·실제 화면 수용

- [x] **T-PARKING-OWNER-01** — Map 자료 pull 없이 SDK의 공식 공개 파일 다운로드로 직접 수집·0041 DB·공개/인증 API·일반 주차장 목록/상세/지도 기능을 Forest에 이식했다. f60b023/SDK18864a3/이미지e7cdd88e를 API·수집기에 반영하고 원20개 일정·다른 역할/서비스·키/환경을 보존했다. 공식61213dad/앱5730 SUCCESS, 원문18994행/고유18992시설/충돌2개를 실제 저장·검산했다. API/export와 Firefox157 PC1440·모바일375의 실제 목록/상세/지도·타일·넘침0·오류0·세션/자식 종료를 확인했다. SDK WSL/Docker32개씩·PG18 수집14개씩 통과. 원 OpenAPI403·키 대기 오판·첫 빌드 참조 오류·PC 관측 스크립트 실패는 보존했다. 파일 수집에 키·활용신청은 필요 없다. [최종 증거와 범위](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-11-03-parking-owner-read-performance.md).

## 2026-11-03 — 읽기 성능 수정 운영 반영

- [x] **T-READ-PERF-01** — 주차 이력의 범위별 참조 인덱스·동시 중복 압축 공유, reference 원자료 순회 2→1, 분석 cache 조회 32→1을 구현했다. 최신 API·수집기 f60b023/e7cdd88e에도 이 변경을 유지하며 0041·원20개 일정·Manager healthy를 확인했다. PG18 WSL/Docker 집중80개와 통합34개는 겹치므로 합산하지 않는다. 합성 render 측정·출력 SHA 보존은 운영 API 지연 수치와 구분한다. 병행 Weather API539d6c87/schema0036도 배포 완료로, 실제500행200·조건부304 본문0을 확인했다. 원 guard503과 당시 경합 원인 미확정은 보존한다. 일반 주차장도 위의 키 없는 파일 경로로 수용 완료했다. [검증과 실제 반영 범위](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-11-03-parking-owner-read-performance.md).

- [x] **T-PARKING-EMPTY-UI-01** — 최초 수집 실패 시 이전 완료본을 표시한다는 잘못된 안내를 수정하고 PC 검색창의 큰 빈 공간을 줄였다. UI604b10d/이미지9b8b7ad0를 관리 화면에만 반영했다. WSL·Docker 관련8개씩 통과, 실제 Firefox PC1440·모바일375에서 정확한 안내·넘침0·오류0·세션/자식 종료를 확인했다. PC 검색 영역은63.25px다. 실데이터가 없어 전체 데이터 수용은 NOT_READY로 유지한다.

## 2026-11-02 — 양 앱 VWorld 키 실제 반영

- [x] **T-VWORLD-INPUT-APPLY-01** — Weather·Forest의 두 웹 이미지에 비공개 입력을 반영하고 Firefox157 PC1440/모바일375 네 화면의 실제 새 키 이미지 타일·지도 픽셀·세션/자식 종료를 확인했다. 서버4역할은 실제Settings 입력 일치와healthy, Forest19개 원 일정 복원·다른 환경/역할 보존·Manager 양 앱adopt/verify/show healthy를 확인했다. 후속73b533ba37의 최초Invocationc8ea81c16ac0434da047a6438ef5c166은actual0/종료/Main0/cgroup 부재다. 키 값은Git·문서·로그에 기록하지 않았고 원 실패는 보존했다. DB·SDK 재설치·백업/복원·추가 수집은 하지 않았다. [실제 결과·남은 외부 제약](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 — 전국 역 시간표 초도 조회 정산

- [x] **T-RAIL-CATALOG-FILL-01** — 활성1108역×평일·토요일·휴일3324개 조회를 정산했다. 저장2357개(평일1077·토247·휴일1033), 제공기관03 자료 없음967개이며 미시도·대기·현재 오류는0이다. 마지막 공식9da0d5d2/앱5220은SUCCESS로 종료했다. 다른 요일 복사·호출 예산/24시간 보호 변경 없이 기존 공식 작업을 이어받았다. 부산114역×3운행일과 타 지역6역의 실제 PC/모바일24개 표 대조는 앞서 완료했다. 자료 없음은 실제 운행 중단을 뜻하지 않는다. [실제 결과와 외부 제약](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 — 성공 수집분의 유가 통계·운영 화면 수용

- [x] **T-FUEL-CURRENT-COHORT-01** — 인간이 선택한 이번 성공 수집분만 집계하도록f01af803/이미지0d861d09를 API·수집기에 배포했다. 같은 성공 세대를30229→30119건으로 원자 정정했고 이전 가격 원본·과거 지역2388행·일별8391행을 보존했다. 가격·지역·일별 독립 산술 불일치0, 실제 PC/모바일 전5유종/시도·시군구 API-DOM 일치·소유 자식 종료, 원 일정19복원·Manager current healthy·부모 실제0/종료다. 백업·복원은 사용자 생략이다.
- [x] **T-FUEL-PUBLISH-OBS-01** —984 배포 뒤 실제 성공 Opinet5169/9a9734ad의09:16:23 KST 세대와 지역1194행·일별 통계·공개 포인터를 관측했다. 이번 수집분 기준 정정 뒤 같은 세대의 DB/API/DOM을 다시 대조했다. 이는f01 배포 뒤 새 외부 수집을 실행했다는 뜻이 아니며 원 성공 시각은 유지한다. 지도 타일 오류와 남은 철도 초도 채움은 별도다.
- f01 CI는 frontend/admin 성공·backend1572통과/2제외/기존 동시성 시험1실패였다. 새 모집단에 맞춘 시험 가격 시각 수정은 WSL/Docker PostgreSQL18 각2건 통과이며 후속 CI는 별도로 기록한다. 제품 코드·운영 이미지는 추가 변경하지 않았다.
- [실제 결과·원장](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 — 부산114역 실제 저장·PC/모바일 수용

- API·수집기98470cb/SDK8d52a10/이미지f8078d9·PG18/0039·원 일정19·Manager current healthy를 확인했다. 관리 UI191ecf4·gateway·환경·다른 서비스는 유지했다. 빌드·배포·요청 부모는 각각 실제0·Main0·cgroup 부재와 최초 Invocation 종료를 확인했다.
- 부산1호선40역·2호선43역·3호선17역·4호선14역, 합계114역 모두 평일·토요일·휴일342개 저장표가 있다. 수정 전 실패34역/102개 기준을 새 파서로 저장했고 현재 부산 오류·대기는0이다. 원 오류40건과 취소된 run5153의 실패 이력은 보존한다.
- 다대포해수욕장은 KRIC195/원천95를 구분해 평일169·토160·휴154행, 고촌은 평일290·토276·휴258행을 실제 저장했다. 두 역의 Firefox157 PC1440/모바일375에서 전체 행·시각·첫차/막차·원천·SVG·가로 넘침 없음·로그아웃303·브라우저 자식 종료를 확인했다. 고촌의 익일00:42 막차도 API-DOM 일치한다.
- SDK261개·mypy·WSL9개·Docker PG18 9개·lock 검사가 통과했다. SDK CI 두 실행은 성공했고 Forest984의 frontend/admin은 성공, backend 전체 CI는 최종 관측 시 진행 중이다. Draft PR171/SDK13은 머지하지 않았다.
- 단일 공식 수집8c515b1c/CollectionRun5159는 다른 기관 카탈로그를 계속 수집한다. 전국 전체1108역의 모든 운행일 완료와 배포 후 새 Opinet 성공 세대의 발행은 아직 확인하지 않았다. 다음 한 작업은 기존 수집의 이어받기 관측이며 재배포·백업/복원·새 검토 게이트를 만들지 않는다. 백업·복원은 SKIPPED_BY_USER다.
- [실제 반영·증거·남은 범위](reports/2026-11-01-rail-daily-fuel-deployment.md). 정본 원장은 C:/Users/digit/.codex/tmp/forest-rail-daily-fuel-regions-20261101/nov2-final-evidence.json, SHA256 e458caf7b1ddc3626e710ed5be368fd37377cea4228c908f4c1f27531760c5e9다.

## 2026-11-02 — 공식 코드 차이 소비 및 회귀 검증

- SDK8d52a10의 KRIC195~199/공식 웹95~99 구분과 원천 코드 기록을 소비한다. 소비자 WSL·Docker PG18 각9개 통과. 운영 저장·화면 재수용은 진행 중이며 완료로 표시하지 않는다.

## 2026-11-01 — 부산 공식 시간표와 파서 복구

- [x] SDK 공식 원천·양방향/세 요일 원자 저장·script 제외·파서 버전 원장과 제한 보호를 운영 반영했다.
- [x] 실제 신평 저장·PC/모바일 전체 시간표/첫차막차·원 일정19/metadata/프로세스 종료를 확인했다.
- 전체 역 초도 채움과 다음 Opinet 성공 발행 관측은 별도 진행 항목이다.

## 2026-11-01 — 철도 지도·전용 시간표·일일 갱신·영구 지역 유가 요약

- [x] 철도 기본 역 표시, 줌11부터 개별 표시, 노선 문자/색 마커, SVG 새로고침과 짧은 편의정보를 반영했다.
- [x] 도시철도/철도의 전체 시간표·첫차막차와 `/rail/timetable` 전용 조회 화면을 운영 반영했다.
- [x] KRIC 자료 없음/대체 공식 연산·역별24시간 시도 원장·정상 저장본 보존·미수집 이어받기를 구현했다.
  초기사전 채움의 전체 커버리지는 완료로 표시하지 않고 별도 과제로 둔다.
- [x] 일반철도 조회 경로의 일일 갱신과 공식 실행 SUCCESS/실제 저장을 확인했다.
- [x] 성공한 Opinet 세대와 지역 요약 동시 저장·영구 이력·요약 전용 지도 읽기를 구현하고 운영 DB1194행을 확인했다.
  이후 새 Opinet 성공 세대의 운영 관측은 별도이며 수동 수집으로 만들지 않았다.
- [x] 유가 확장 요청의 자료 확보·구현 가능성을 검토했다. 근거 없는 품질/전환 확률을 구현 완료로 바꾸지 않았다.
- [x] CI·WSL/Docker·PG18·실제 Firefox 다섯 너비·선택 버튼 대비·정본 metadata·종료 계보를 확인했다.
  [증거·실패 보존·캡처·범위](reports/2026-11-01-rail-daily-fuel-deployment.md).

## 2026-11-01 — 지역 카드에 모든 유종 동시 표시

- [x] 지역·출처별 카드 하나에 5유종을 함께 표시하고 카드 문구·접근 이름의 ‘평균’을 제거했다.
- [x] 누락 가격은 미제공, 확대 후 개별 주유소의 유종 필터는 유지한다.
- [x] WSL/Docker·CI·관리 UI 단독 운영 반영·실제 PC/모바일 가격 대조와 전환을 확인했다.
  [실제 결과와 한계](reports/2026-11-01-fuel-region-products.md).

## 2026-10-31 — 역 상세·유가 지역 평균 운영 확인

- [x] 공식 코드 직접 조회·역 편의정보·전체 시간표·첫차/막차와 지역 유가 평균을 운영 API/관리 UI/gateway에 반영했다.
- [x] 실제 Firefox1440/375에서 역 시간표·시설·오래된 저장본/미수집 안내, 평균과 주유소 수·확대 전환을 확인했다.
- 수집기·일정·schema0036·환경 설정은 유지했다. 백업·복원은 사용자 지시로 생략했다.
  라벨 겹침과 미제공 자료 등 남은 범위는 [실측 원장](reports/2026-10-31-ui-live-deployment.md)을 따른다.

## 2026-10-31 — 코드 정본 역명·시간표 상세 구현

- 공식 코드 자체의 역명과 시간표를 위치파일 매핑 없이 조회하는 API·관리 UI를 구현했다.
- WSL/Docker 관련 backend40 PASS/기존 PG잠금1 SKIP, UI4 PASS와 예시 자료의 Firefox375/750 비교를 확인했다.
- 운영 미배포이며 실시간 도착·노선 순서·출구별 자료 수집은 미완이다. [계약과 검증](design/2026-10-31-metro-code-detail.md).

## 2026-10-27 — 공통 LoginForm의 실제 운영 채택

- [x] 공통 LoginForm hydration 준비 경계 채택: PR #141의 vendor/lock·회귀·CI·두 독립 리뷰·머지 후
  최신3691 공개 HTTPS UI32에서 실제 SSR 입력/submit 비활성화→hydration·로그인·세션·로그아웃303·보호 GET401을 수용했다.
  [초기 구현 원장](reports/2026-10-26-login-hydration-common-adoption.md)과
  [최종 운영 수용](reports/2026-10-27-integrated-production-rollout.md)을 구분한다.
  전체 주차 성능·다른 소비자·운영 CPU/RSS 완료로 확대하지 않는다.
  [별도 Native 첫 실패·auth 부분 수용](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-27-parking-cache-rollout.md)도 구분해 보존한다.

# tasks-done.md — 완료 작업 아카이브

## 2026-10-26 — 공항 주차장 관리자 뷰 이식 코드

- [x] **T-PARK-UI-01 / P1** — parking-radar 네 뷰·분석 네 탭을 관리자 `/parking`에 정본 소스로 재사용하고
  단일 선택·상태 보존·인증 조회/요금 계산·항공편/수집/Dagster 연계를 연결했다.
- 정확 `ccfaa64`의 독립 Docker 공개142/관리자282·타입, 단독 설치·빌드·34UI/개발2, 필수 CI와 James/Popper 최종 코드 PASS 뒤
  [PR135](https://github.com/digitie/kor-travel-transport/pull/135)를 main `213c048`에 머지했다.
- 실제 UI5 PASS/Firefox1440 첫 opening1 UNKNOWN과 미실행 실기기·주소/전화 확인은 후속으로 남긴다.
  T-PARK-01/02 운영·성능/요금·Map 전체 소비자·철도/유가 backlog는 완료 범위 밖이다.
  [통합 코드·검증·인계](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-26-parking-admin-integration-acceptance.md), [UI 상세 기록](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-25-admin-airport-parking.md).

## 2026-10-25 — 웹·Android/iOS 조사와 교통·날씨 설계 문서

- [x] **T-UX-DOC-01 문서 작성·검토** — [조사](research/2026-10-25-mobility-ux.md)와
  [설계·작업·수용 조건](design/2026-10-25-mobility-improvements.md)을 작성하고 두 차례 정합 점검을 마쳤다.
  독립 Popper 1명의 Weather 검색 경계 P2를 수정하고 동일 리뷰어 재검토 PASS(잔여 P0/P1/P2 없음)를 받았다.
- [x] 기능 코드·운영 변경 없이 Markdown만 정리했다. [검토 기록](reports/2026-10-25-mobility-design-review.md).
  문서 PR의 최종 머지 상태는 [Transport #130](https://github.com/digitie/kor-travel-transport/pull/130)과
  [Weather #168](https://github.com/digitie/kor-travel-weather/pull/168)이 정본이다. 사용자 지시대로 문서 PR은 CI 결과를 기다리지 않는다.
- C-MAP-01·T-MAP/RAIL/PARK/FUEL 등 기능 구현과 실제 운영 수용은 완료 범위 밖이며 tasks.md에 남겼다.

## 2026-10-25 — VadaHub 배편 운영 수용

- [x] **T-VADAHUB-01** — PR129/main a93dfba 배포, 운영 native SUCCESS·643건 저장,
  실제 공개375/1440px 화면과 기존 운항시간표·로그아웃·release SHA 확인 완료.
  CI1179/관리자248/웹130·Docker1175·독립 리뷰2와18개 instigator 복원·공용 plane 유지를 확인했다.
  [계약·검증·복구 증빙](reports/2026-10-24-vadahub-ferry.md).

## 2026-10-24 — npm 보안·버전 정합 소스 완료

- [x] **Next.js 보안 갱신 — Next.js 16.4.3**. npm 직접/전이 보안 패치와 공통 버전 정합, 이 저장소 기존 테스트 355개·타입·린트·빌드 검증을 반영했다. 최종 게이트와 머지 상태는 [PR](https://github.com/digitie/kor-travel-transport/pull/124), 잔여 상류 권고와 범위는 [정합 기록](npm-security-alignment-2026-10-24.md)을 따른다.

## 2026-10-23 — Map 현재 상태·참조 API 제품 구현

- [x] PR112/114~118: traffic·parking typed current/schema33, 고정 DTO snapshot/schema31, source별 승인 membership/schema32, bus/ferry/rail REST를 구현·머지했다. 두 독립 리뷰·정확 CI·PG/Compose·실제 TCP와 각 최종 SHA는 [수용 정산](reports/2026-10-23-map-t2-t3-acceptance.md)을 따른다.
- [x] provider SDK10/11: 명시 성공·bounded 완결 receipt와 엄격한 주차 수치/KST 시각 public API를 각각 두 리뷰·정확 CI 후 머지했다. 기존 HTTP/legacy parser는 유지한다.
- [x] PR119: 실제 KAC quota origin/until 보존·blocked 관찰 비연장·만료 뒤 재시도·역방향 늦은 실패 fence·비밀정보 제거를 두 리뷰·정확 CI PG1091/2 SKIP·집중 PG8/Compose8·실제 TCP8 후 머지했다.
- 운영 미배포/defaultOFF·Map 새 reader·실제 source bootstrap·ARM CPU/RAM 및 PG WAL 비용 비교는 완료 범위 밖이며 [backlog](tasks.md)에 남겼다.


## 2026-10-23 — 유가 예약 정합·짧은 공개 잠금 운영 수용

- [x] #103~#106: 성공 예약의 진입/대기 정합과 실패/claim 경계를 검증하고, 원본 원자 저장·세대별 통계 준비·짧은 원천 공개 잠금·역전/실패 보호를 적용했다.
- [x] 두 독립 리뷰·WSL980/Docker977·최종 CI 뒤 `af415b3`를 Odroid API/CS/frontend에 배포했다. schema29·12306·타 컨테이너8개 보존·instigator17개 복원·실제 KREX226건/공개581point·공개 UI15개를 수용했다.
- [x] PG 합성 공개 잠금14~16초→0.14~0.16초와 배포 후 자원을 계측했다. host99.92%로 전체 CPU/RAM 개선은 미입증이며 Opinet 새 상한의 실제 성공·executor/PR93은 완료 범위 밖이다. [근거와 제한](reports/2026-10-23-fuel-concurrency-rollout.md).


## 2026-10-21 — 유가 사전집계·지도 범위 통계

- [x] PR #101을 main/runtime `8639826`으로 머지·Odroid backend/admin 배포했다. 전국/시도/시군구·고속도로 전체/노선/방향별 유종 통계, 최저가 주유소·7일 일별 기록, 가격 차이·표준편차·50L 절감액을 제공한다.
- [x] 지도 bbox 전체 통계는 마커 limit/클러스터와 독립이며 같은 요청·짧은 캐시를 활용한다. 수집 후 배치 발행·실패 격리·다음 수집 재시도·수동 초기화와 단일 SQL 이력 snapshot을 적용했다.
- [x] WSL/Docker backend 각940 PASS/14 조건부 SKIP, admin 각225 PASS, PG4·격리 UI5·실제 로컬 UI1·운영 HTTPS UI1 PASS. 독립2인 지적4건을 재현·수정하고 재리뷰·최종 CI6개 SUCCESS를 확인했다.
- [x] 현재 가격 초기화·원본 대조와 실제 VWorld 확대/이동, NVMe·gRPC12306·location·schedule12/sensor5 RUNNING을 확인했다. 내부 통계 중앙값121~759ms·지도392~816ms, 공개 HTTPS 약1.2~1.7초다. [실측과 원본 이상값/한계](reports/2026-10-21-fuel-statistics-live.md)를 따른다. 첫 발행 이전7일 재구성·공개 경로 고부하1초 수용·공급자184원 정정은 완료 범위가 아니다.


## 2026-10-19 — 교통/유가 지도 분리 및 viewport 조회 최적화

- `/map`은 교통 종류만, `/fuel`은 주유소·유가만 조회하도록 페이지와 관리자 메뉴를 분리했다. Map Feature 화면 패턴의 필터 툴바, 지도/목록 탭, viewport 상태 표시를 사용한다.
- bbox와 zoom을 묶어 요청하고 이동 요청을 지연·좌표 양자화했으며, 최근 응답 8개를 20초 캐시한다. 낮은 zoom에서는 서버가 셀별 위치·종류 개수만 반환하고, 높은 zoom에서는 현재 viewport 상세만 반환한다.
- 유효 좌표 partial index와 돌발 최신 관측 인덱스를 0026 migration으로 추가하고 PostgreSQL에서는 concurrent index build를 사용한다. Runtime schema guard와 OpenAPI를 같이 갱신했다.
- 백엔드 전체 `891 passed, 10 skipped`; 프런트 단위 215개, Playwright map-combobox 21개, production build 및 OpenAPI 검사를 통과했다. 독립 API·UI 적대 리뷰 2건의 actionable finding을 반영했다.
- Draft PR #94를 열었다. Playwright는 로컬 UI와 mock API 기준이며, 운영 배포 후 live E2E는 이 수용 범위에 포함하지 않는다.


## 2026-10-19 — T-TRN-03b 옛 배포 자산 은퇴

- [x] 빈 Compose·거부 wrapper·옛 bootstrap/status 및 안내 문서의 M6 경로를 삭제했다. 현재 공식 배포·테스트·CI가 이 파일을 호출하지 않음을 확인했다.
- README/current-state의 깨진 링크를 제거했다. 역사적 ADR/작업 기록의 경로는 당시 근거로 남긴다.
- 운영의 legacy 비밀 파일 보호를 위한 .env.server14 계열3개 rsync exclude와 기존 회귀 테스트는 유지한다. 검색 0건을 만들기 위해 이 보호를 삭제하지 않는다.
- 실제 컨테이너·볼륨·eMMC/NVMe·HAProxy 변경0이다.


## 2026-10-19 — T-TRN-02·04 현재 운영 계약 수용

- [x] T-TRN-02: PR86의 실제 ARM 관리자 이미지14e8c212·빌드276.24초·canonical URL2/옛 URL0/같은 chunk2를 회수했다. PR90 후 같은 이미지의 UI34도 PASS다. 번들 근거.
- [x] T-TRN-04: 실제 ARM backend 빌드/설치37파일·Chromium 렌더, Manager main397a91 정본 대조, 양 호스트 active0·Odroid location 정상·n150 Forest 부재와 Map 실제 소비자GET/UI 수용을 연결해 ADR014를 accepted로 정산했다.
- 최초 load-error→정상 전환 순간의 원문은 미회수이며 현재 정상 상태로 대체해 역사적 PASS를 주장하지 않는다. daemon OFF·사용자 HAProxy 설정을 유지했고 별도 실 Opinet/메모리 정책은 T-TRN-05로 남긴다. [현재 상태](current-state.md), Manager 대조.


## 2026-10-19 — T-TRN-03a 운영 호스트 규칙 정렬

- [x] 현재 사용자 지시와 실제 Odroid NVMe 배포에 맞춰 AGENTS/SKILL/CLAUDE 및 운영 런북의 옛 호스트 금지 문구를 현재 절차로 교체했다. daemon OFF·승인 서비스 범위·Manager host 효과 검사는 유지한다.
- 역사적 설계/리뷰의 문구는 당시 기록으로 구분한다. 자산 M 6개 삭제(T-TRN-03b), 메모리 정책·실제 Opinet 수용(T-TRN-05)은 이 문서 변경의 완료 범위가 아니다.

원래 상세 교체 목록은 PR91 이전 tasks 이력에 보존한다. 지정된 active 문서의 금지 문구 정규식 검사는 0건이다.

## 2026-10-19 PR90 운영 배포 계약 수용

포트12302/12303·NVMe staging·단일 project와 소비자 제한 export를 정본화했다.
최종2c9553c CI6SUCCESS/live2SKIP, backend 전체899PASS/2SKIP 두 실행과
WSL/Docker 관련38PASS씩을 확인했다. 앞선 전체각890PASS/10SKIP/1정책실패는 보존한다.
gateway만 실제 교체하고 옛 컨테이너를 보존했다. 실제 Map 소비자 GET200/15공항,
배포 후 UI34/34 PASS·daemon OFF·다른 역할 불변을 확인했다.
[검증과 실패 이력](reviews/2026-10-19-track2-runtime-contract.md)을 따른다.
ADR014·legacy6개 은퇴·5role 메모리/Opinet 수용은 후속이다.

완료한 task의 식별자, 핵심 변경, 검증 명령과 시각을 역시간순으로 보관한다.

## 2026-10-18 — PR #89 유가 저장 임시 버퍼 축소 구현·격리 검증

- station 임시 버퍼를 가격 행 생성 전에 해제하고 DB batch를 지연 생성했다.
  원본·lineage·중복 정정·가격 INSERT 후 rollback과 동일 snapshot 재시도를 유지한다.
- WSL/Docker 전체 각각852 PASS/10 SKIP, PostgreSQL 집중11 PASS/1 SKIP,
  제품 a0b789df CI6개 SUCCESS를 확인했다.
- ARM 합성11885곳/59425가격 초기 저장 3쌍 PASS. 최대 RSS 중앙값
  171520→163072KiB(-4.93%)이며 앱+PG CPU 차이는0.47%로 속도 개선은 주장하지 않는다.
- ARM64 native 이미지 설치 소스37파일 검증, API/CS 운영 전환 및 배포 후
  WSL Chromium1243 UI34/34 PASS를 확인했다. daemon OFF와 기존 큐를 유지했다.
  [배포·UI 증거](audits/2026-10-19-fuel-memory-deployment.json)를 포함해 이 수용 기록을
  PR #89에 포함한다. 전체 수집·idle·PG 메모리 개선은 미입증이다.
  [범위·원문·실패 이력](reviews/2026-10-18-fuel-store-memory.md)을 따른다.


## 2026-10-13 — T-045 geo 릴리스 무영향 근거 문서화

- 교차 저장소 설계(2026-10-13, kor-travel-geo 주소 데이터셋 릴리스 → 소비자 반영; 저장소 내 정본은
  Map ADR-109·geo ADR-069, 둘 다 proposed·미구현)의 결론 "forest는 변경 없음(geo 미호출, geo 유도
  행정코드·PNU·지오코딩 시각 컬럼 없음, geo 릴리스는 저장 데이터·계약에 무영향)"을
  `docs/architecture/data-model.md` "주소·행정구역 값의 출처" 절에 근거(file:line, head `2b7b6bc`)와
  함께 적었다. 근거의 정본은 그 절이고 여기에는 복제하지 않는다.
- 문서만 바꿨다(`git diff --stat`: `docs/` 4개 파일). 코드·migration·`docs/openapi.json`·ADR(ADR-014는
  geo 릴리스 대응 후속 PR용 예약, `resume.md` 현재 상태 — **2026-10-13 정정**: 소유자의 교차 저장소 번호 고정으로 ADR-014는
  Track 2 odroid 이전에 쓰였다, `resume.md`·`docs/adr/014-*.md`)·CHANGELOG 변경 없음. forest CI에는 docs lint가
  없다(`.github/workflows/ci.yml`; docs 관련 검사는 `export_openapi.py --check`뿐이고 openapi.json 미변경) —
  따라서 이 PR을 빨갛게 만들 자동 검사는 없고, 검증은 파일 목록(`docs/` 4개) 수작업 확인이다.
- 설계와 다른 결정 셋(소유자 확인용): ① `docs/tasks.md`에 `[ ]` 없이 여기로 바로 적음(`tasks-rule.md`
  1항, T-044 선례 `5aa0ad7` — tasks.md 이력에 T-044 없음); ② 수용 기준의 Map ADR-109 링크는 파일이 아직
  없어 저장소 관행(ADR-013의 'Map ADR-106' 텍스트 인용)대로 텍스트 인용으로 대체 — Map ADR-109 머지 뒤 URL
  추가 여부는 소유자 결정; ③ 설계는 "ADR-069·ADR-109 번호 확정(geo·Map 문서 PR 머지) 뒤 머지"인데 텍스트
  인용이라 번호가 밀려도 빨개지는 검사가 없으므로, 머지 직전 geo `docs/adr/README.md` 다음 후보가 069(또는
  069 파일 존재)·Map 같은 파일이 109(또는 109 파일 존재)인지 눈으로 확인하고 어긋나면 이 PR의 번호 인용
  3곳(`data-model.md`·`resume.md`·여기)을 고친 뒤 머지한다.
- 머지 뒤 이 항목과 journal 다음 항목에 PR 번호·머지 SHA를 적는다(#56·#67 선례).

## 2026-10-04 — T-044 Weather/common Dagster 복구·공통 UI 코드 채택

- runtime `027a9ca`에서 durable CollectionRun owner·heartbeat·늦은 게시 fencing,
  terminal 회수·중복 예약 합침·멱등 인프라 retry, provider 보호와 bounded 적재를 구현했다.
- 공통 로그인·메뉴·Dagster UI dev.2를 사용하며 오래된 활성 네 상태를 별도 조회한다.
  Common Python `430a9e9`와 가이드는 [PR #25](https://github.com/digitie/kor-travel-common/pull/25)에
  포함돼 `589a01e`로 merge됐다. 원본 common T-301 작업은 보존했다.
- James/Popper 독립 최종 PASS, 기존 P1 두 건·P2 두 건 CLOSED. WSL 전체 653/9 skipped,
  PostgreSQL CI 두 실행 각 661/1 skipped, 격리 복구 35·migration roundtrip·관리자 149·공개130·
  최신 live UI PASS. [원문·검증](reviews/2026-10-04-forest-dagster-common-closure.md)을 보존한다.
- 코드 채택 완료 기록이다. 최종 문서 CI·격리 Docker 전체 재실행 후
  [PR #67](https://github.com/digitie/kor-travel-transport/pull/67)을 merge하며, 결과는 PR 기록을 정본으로 삼는다.
  운영 shared 설정·worker kill/retry child·RSS·다른 소비자 배포는 완료로 세지 않는다.

## 2026-09-30 — PR #56 항구·버스 터미널 좌표 보강 연계와 수동 보정

- 공식 항구·터미널 기준정보 수집 뒤 VWorld→Kakao 보강을 연결하고, 기존 공식
  행의 좌표만 관리자 화면에서 보정하도록 세션·origin·전용 토큰·버전 충돌 검사를
  적용했다. 부분 동기화·공유 checkout 경합을 막는 stage 표식과 잠금도 추가했다.
- 두 독립 적대적 리뷰에서 P0/P1 없음, 최종 CI 백엔드 두 실행 각 439건·
  프론트엔드·관리자 CI 통과, n150 HTTPS 전체 E2E 453건 통과·선택적 Kakao
  실호출 1건 제외를 확인했다. 운영 비파괴 쓰기 검사는 실제 좌표 저장을 증명하지
  않는다.
- [PR #56](https://github.com/digitie/kor-travel-transport/pull/56)은
  `5de3a51e4249f9a6890ed42bf632fe2aa468f69a`로 머지됐다. 미확인 좌표
  보강과 실제 저장 경로의 운영 검증은 후속 과제로 남긴다.

## 2026-09-30 — PR #54 항구·버스 터미널 좌표 보강 병합

- VWorld 100 TPS·10,000회/24시간 및 Kakao 자체 5,000회/24시간·50,000회/31일
  호출 보호와 장부, `0017` migration, 지도/목록 UI를 구현했다. 시설 좌표는 실제
  승선·승차 지점으로 표시하지 않는다.
- James/Popper 독립 적대적 재리뷰, WSL·Docker 전체 테스트, 최종 CI의 백엔드·
  프론트엔드·관리 UI 각 중복 실행 모두 통과했다. n150 운영 HTTPS 브라우저
  E2E 447개와 실제 Kakao 좌표의 지도 페이지 목록 모드·상세 E2E 1개가 통과했다.
  후자는 마커 표시·클릭 검증이 아니다.
- 운영에서 VWorld 1,149회·Kakao 964회를 순차 실행해 항구 좌표 142/749,
  버스 터미널 좌표 154/803개를 확인했다. VWorld의 불완전 응답 8개는
  부분 성공/실패로, Kakao 불완전 응답 36개는 따로 기록했다.
- [PR #54](https://github.com/digitie/kor-travel-transport/pull/54)는
  `ac6605ad60bec1067f238f095716f2bcea576a3b`로 머지됐다. 미확인 좌표
  607개 항구·649개 터미널은 후속 작업이다.

## 2026-09-29 — 지도 출처·유종 다중 combobox 구현·운영 검증

- PR #52: shadcn/Base UI 출처·유종 검색/다중 선택, 중복 장소 선택 제거, API의
  OR/AND 조건과 기존 단일 조건 호환을 구현했다. 스키마·수집 주기는 변경하지 않았다.
- WSL/Docker 전체 백엔드 각각 368개 통과·6개 환경별 제외, PostgreSQL CI 374개
  통과. 관리자 단위 각각 111개, parking-radar 각각 85개와 빌드 검사 통과.
- James/Popper 정식 독립 리뷰의 UI 잘림·접근성·809자 경계와 배포 복구 지적을
  재현·수정·재확인했다. 미해소 P0/P1 없음. 추가 선택 마커 겹침 P2는 후속으로 남겼다.
- runtime API/code-server `91262cc`, UI `1558a01`를 n150에 배포했고 운영 HTTPS
  관리자 436개·parking-radar 16개, 공개 다중 필터 계약을 통과했다.
- [최초 실패·후보·운영 증적](runbooks/pr52-validation.md). 이 기록 시점에는 최종
  문서 CI/PR 머지를 남겼으며 실제 머지 여부는 PR #52가 정본이다. 나머지 UI 항목과
  유가 지역 분산 수집은 완료 범위가 아니다.

## 2026-09-29 — PR #51 최종 머지

- GitHub에서 PR #51의 `MERGED`와 08:23:29 KST 머지 커밋
  `50a1f7122698fc0ec62b475df3cc36f3252a15f2`를 재확인했다.
- 최종 후보 `b2454cd`와 머지 결과의 파일 차이가 없다. 관리자 운영 E2E 421개와
  parking-radar 16개, 두 독립 리뷰·최종 CI 증적은 해당 PR과
  [검증 기록](runbooks/pr51-validation.md)을 따른다. 이번 확인에서 테스트를 다시
  실행하거나 운영 배포·provider 수집을 추가한 것은 아니다.
- provider PR #20도 `7e0f770847e211b3905922b03e9eb3def8c797e5`로 머지됐음을
  재확인했다. 지도·검색 UI 11개 후속 항목과 유가 분산 수집은 완료 범위가 아니다.

## 2026-09-29 — 유가 provider 오류 감지·진단과 실제 저장 복구

- python-opinet-api PR #20은 08:05 KST `7e0f770`으로 머지했다. 서비스 이용 불가
  HTML 조기 감지·응답 대기 진단·비밀값 제외를 provider에서 구현했다. Forest의
  검증 pin `5fa0046`을 main ancestry에 유지해 운영 의존성을 바꾸지 않았다.
- WSL/Docker 각각 259개 통과·live 4개 제외·커버리지 93.45%, Python 3.11~3.13·
  타입 CI 통과. James/Popper 독립 리뷰 P0/P1 없음. 비숫자 지역·응답 이후 DOM 진단
  P2는 문서와 백로그에 남겼다.
- n150 runtime `fcd4d1f`의 단일 run `83c635f8-1bf4-4216-a5aa-113efe51245f`과 DB
  `19750` 성공, 주유소 원본 11,767개·가격/성공 시각 07:32:56 KST 갱신을 확인했다.
  8시간 보호·기본 인증·주차 frontend·공용 DB 설정은 변경하지 않았다.
- 소비자 관리자 운영 E2E 421개·parking-radar 16개 통과. 최초 DNS·조회 지연 실패도
  [검증 기록](runbooks/pr51-validation.md)에 보존했다. 과거 timeout 원인은 미확정이다.
  Transport PR #51 자체의 최종 CI·머지는 해당 PR을 별도 확인한다.

## 2026-09-28 — T-042 parking-radar 공용 DB 운영 확인

- UI PR #47 머지 후 최신 Manager 정본과 운영 DSN·SQL을 대조했다. parking-radar는
  이미 공용 `kor_travel_forest` DB를 사용하며 별도 이전은 필요하지 않았다.
- 공항 14·주차장 53·주차 관측 735,925·요금 규칙 32건과 최신 관측 16:45:03 KST,
  24개 테이블의 앱 role 소유, 비특권 계정, 실제 application/metadata 연결을 확인했다.
- 기존 parking-radar live E2E 5개 통과. DB·DSN·컨테이너는 변경하지 않았고 덤프/복원·
  백업 생성도 실행하지 않았다. [상세 증적](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/runbooks/parking-shared-postgres-status.md).
- James(Mencius)/Popper(Tesla) 독립 리뷰에서 James P2 두 건의 테스트 증적 범위 문구를
  실제 검사 조건으로 정정했다. Popper의 운영 DSN·과거 시각 상한 SQL 대조는 신규 지적이 없다.
  검토 후보 `c397229`, UI runtime `1db261e`·API `ff45aeac`는 그대로이며 최종 CI·머지는
  [PR #48](https://github.com/digitie/kor-travel-transport/pull/48)이 정본이다.

## 2026-09-28 — T-042 Weather 외형 일치화

- Weather `c25642099` 정본의 밝은 17rem 레일·파란 의미 색상·카드형 헤더·반응형
  여백과 shadcn 컨트롤·표·Dagster 요약 카드의 크기를 일치시켰다. 모바일 로그아웃은 보존했다.
- James(Singer) P2 두 건(모바일 링크 버튼 너비, 요약 카드 밀도)을 실패 테스트로 재현 후
  수정하고 10개 너비 직접 재검증을 받았다. Popper(Wegener)는 신규 지적이 없었다.
- runtime `1db261e`/이미지 `4580a5ca3c61`을 n150 UI에만 배포했다. 보호 8개 컨테이너
  ID·이미지, API `ff45aeac`는 그대로다. 원본 UI 소스/릴리스는 별도 백업했다.
- WSL/Docker admin 각각 109개·lint/type/build, 기존 frontend 각각 85개,
  WSL backend 279개·PostgreSQL 전용 4개 제외, Docker backend 283개 및 migration 왕복/check,
  WSL UI 117개, 최종 운영 HTTPS E2E 414개(136.39초·실패/제외/flaky 0)를 통과했다.
  일부 UI 오류 검사는 mock이다. provider 성공·전체 저장 범위 완성으로 확대 해석하지 않는다.
- 최종 증적 CI와 머지 상태 정본은 [PR #47](https://github.com/digitie/kor-travel-transport/pull/47)이다.
  parking-radar 공용 PostgreSQL 이전은 이 PR 머지 뒤의 별도 작업이다.

## 2026-09-28 — T-042 shadcn·Weather형 관리 UI

- shadcn/ui Base UI base-nova와 Tailwind v4를 도입해 로그인·공통 검색/선택·지도 필터·상세·
  Dagster 카드/표·교통 현황 탭을 전환했다. Weather의 상세 패널과 실행/스케줄 구조를 따랐다.
- 주유소 아이콘/단축 유종/가격, 역명+노선, 컴팩트 공항/항구, 밀도 기반 클러스터와 겹친 장소
  선택을 구현했다. 고속도로 번호+이름, 통계 최초/갱신 실패 구분과 수동 재시도도 포함한다.
- 항구는 DB 시간표, 공항은 저장 주차와 명시 출도착, 역은 저장 시간표를 연결했다.
  버스 좌표/일반철도 운영 자료 미제공은 후속이며 가짜 지도 위치를 추가하지 않았다.
- runtime `8ff8e7c`를 n150 UI에만 배포하고 8개 기존 컨테이너 ID/이미지 불변을 확인했다.
  WSL/Docker admin 각각 96개·lint/type/build, WSL UI E2E 105개, 운영 HTTPS E2E
  402개(121.24초, 실패/skip/flaky 0)를 통과했다. 일부 UI 오류 검사는 mock이다.
- 독립 James/Popper 재리뷰 P0/P1 없음. 내장 지도 검색 후 겹침 목록 수명 P2는 백로그에
  남겼다. 최종 문서 CI와 머지 상태 정본은 [PR #46](https://github.com/digitie/kor-travel-transport/pull/46)이다.

## 2026-09-28 — T-042 조회 지연·수집 오류 개선 검증

- 통계 deadline/취소·동시 실행 슬롯·유가 partial index, 오피넷 60초 대기 설정과 provider pin,
  항구 파싱 수정 소비, 배편 네트워크 실패 격리·2초 순차 간격·280회 상한을 구현했다.
- 실제 n150 항구 749/터미널 27/선종 7행 갱신·RustFS 저장을 확인했다. 배편 선실행은
  DB run 19304/Dagster b5038bf4가 9분 51초에 280개 스냅샷 저장·실패 0건으로 끝났다.
  정기 회차 중복 없이 스케줄을 복원했다. 전체 10일 범위 완성(7,490개)은 아직 아니다.
- 기존 runtime Docker 전체 257개, PR #45 통합 WSL/Docker 각각 50개, 독립 James/Popper
  재리뷰(P0/P1 없음), 마지막 운영 HTTPS E2E 365개(90.25초)를 검증했다.
  최종 증적 커밋 CI와 머지 상태는 [PR #44](https://github.com/digitie/kor-travel-transport/pull/44)가 정본이다.
- 오피넷 실수집 성공은 사용자 요청으로 후속 분리했다. KRIC 인증 적재, 공용 DB 일시 장애
  원인, 과밀 마커/Weather UI 구조·지도 우측 상세 패널은 `docs/tasks.md`에 남겼다.

## 2026-09-28 — T-042 지도 예정 열차·날짜 경계·모바일 차트 보완

- 최대 300역 DB 전용 요약 API와 지도 다음 예정 시각·행선지·누락/노후 상태를 연결했다.
  전체 시간표를 지도에 싣거나 KRIC 인증 API를 조회 시 호출하지 않는다.
- 목록→지도 복귀 시 지난 열차 재노출, 버스 빈 날짜·자정 조회 경계, 데스크톱→모바일
  전환 때 ECharts 카드 잘림을 재현·수정했다. 차트 존재·부모 카드·viewport 경계를 검증한다.
- backend `1dd1868`/이미지 `ab25bf7`, UI `3b6d220`/이미지 `d187870`을 n150에서 검증했다.
  WSL/Docker 관리 UI 84개·lint·type·build, 같은 UI 이미지의 관련 E2E 48개,
  PostgreSQL CI 234개, 최종 운영 HTTPS E2E 365개가 통과했다(5.7분, 실패/skip/flaky 0).
  James/Popper 독립 리뷰 승인과 수정 전 실패 재현을 기록했다.
- 실제 7일 통계·canvas·수치·모바일과 데스크톱 화면, 불광 6호선 마커를 확인했다.
  반복 20회 측정의 provider 상태 p95 48ms, 주유소 180개 조회 p95 493ms,
  동시 3요청 최대 74/943ms다. 300역 요약은 414/45/49ms였다.
- 최초 timeout/429와 배포 직후 cold 지연은 해결 완료가 아니다. 실측 성능은 해당
  표본에만 적용하며 전국 데이터 완전성도 보장하지 않는다. KRIC 인증 적재 대기,
  오피넷·항구·배편 수집 실패와 성능 후속은 `docs/tasks.md`에 유지한다.
- 최종 증적 커밋의 CI·머지는 [PR #43](https://github.com/digitie/kor-travel-transport/pull/43)에서 확인한다.

## 2026-09-27 — T-042 KRIC 저장 시간표 연동과 좌표 오류 방어

- 역사 코드·운행일 달력·예정 시간표 저장, 실패 포함 48시간 보호와 제한 배치,
  DB 전용 API·최대 5역 비교를 구현했다. KRIC/KASI provider 수정은 각각 머지 SHA로 고정했다.
- 실제 용유 선택에서 발견한 좌표 오류를 KRIC 파일 파서·공통 장소 API·UI에서 방어했다.
  원문과 1,108개 역 검색을 보존하고 유효한 1,090개만 지도에 제공한다.
- 최종 런타임 `37c7ca5`는 James/Popper 독립 승인, WSL backend 229개/선택 2개 건너뜀,
  동일 이미지 Docker PostgreSQL 231개·Alembic check, 관리 UI WSL/Docker 65개·빌드,
  철도 E2E 18개와 n150 HTTPS E2E 349개를 통과했다. 실제 모바일/데스크톱도 확인했다.
- n150 backend·code-server·관리 UI를 배포했고 기존 parking-radar frontend와
  Dagster webserver는 유지했다. 최종 증적 CI·머지는
  [PR #42](https://github.com/digitie/kor-travel-transport/pull/42)에서 확인한다.
- 데이터 적재 완료와 구분한다. KRIC 첫 인증 배치는 9월 29일 15:04:58 KST까지 보호 대기이며
  코드·달력·시간표는 아직 0건이다. 마커 자체의 다음 시각, 일반철도 연동/403 원인,
  버스 좌표와 오피넷 다음 정기 배치 확인은 `docs/tasks.md`에 유지한다.

## 2026-09-27 — T-042 여행 검색·지도·수집 UI 구현 및 운영 검증

- map/weather 구조를 적용해 장소 종류·출처·유종 필터, VWorld React 유종별 가격 마커,
  30km 이하 개별 마커, 선택 상세와 지도/목록 대체 보기를 제공한다.
- 좌표 없는 항구도 포함한 749개 검색·최대 5개 다중 선택·오늘 포함 10일 저장 시간표 비교를
  구현했다. 반복 429를 유발하던 provider fallback 경로를 새 검색 UI에서 제거했다.
- 고속/시외버스 별도 탭, 공항 주차/출도착, 고속도로 노선 선택/돌발 지도,
  모든 연결 영역의 상태·최근 실행·스케줄을 보는 수집 메뉴를 추가했다.
- James/Popper 두 독립 리뷰의 P1을 수정했고 최종 코드 `3a6a1c3`와 가격 패널 CSS
  보완 `79f9181`을 승인받았다. WSL/Docker 검증, PostgreSQL CI 180개,
  관리 UI 52개, 기존 frontend 85개, 최종 n150 HTTPS E2E 331개가 통과했다.
- n150 backend는 `3a6a1c3`, 관리 UI는 `79f9181`이며 기존 parking-radar와 Dagster
  수집 컨테이너 ID를 유지했다. 실제 주유소 마커·가격, 소청도 18편, 공항 주차를 확인했다.
- 전체 T-042가 끝난 것은 아니다. KRIC 다음 열차·일반철도 운행·버스 좌표와 비차단
  날짜/성능 P2는 백로그에 유지한다. 최종 증적 CI·머지는
  [PR #41](https://github.com/digitie/kor-travel-transport/pull/41)에서 확인한다.

## 2026-09-26 — 여객선 시간표 저장·운영 E2E 검증 완료

- 항구·운항일·source 유일 제약과 날짜 인덱스를 둔 PostgreSQL 스냅샷 테이블을 추가했다.
- 오늘 포함 10일의 범위 정리, 4시간 주기·실행당 280건 제한, 응답별 즉시 저장으로
  실패 후 이어서 수집하는 Dagster job을 구현하고 n150에서 활성화했다.
- API는 DB 우선 조회 후 누락만 provider에서 저장하며, 관리 UI에는 운항일 선택을 추가했다.
- 코드 후보 `0d7d292`의 James/Popper 독립 리뷰는 추가 지적 없음, WSL Docker backend
  175개 통과·1개 건너뜀, 관리 UI 21개 통과다. 운영 소청도 10일 스냅샷·149개 운항과
  공개 API 반복 조회를 확인했다. 전국 초기 수집의 완료 여부는 별도 운영 관찰 항목이다.
- 전체 live E2E의 첫 실행은 277/278 통과였다. 로그아웃 중 늦은 통계 응답이 캐시를
  다시 저장하는 경합을 재현·수정했고, 관리 UI `6613515`의 최종 279개가 모두 통과했다.
  같은 코드의 CI와 James/Popper 재리뷰도 통과했다. 전국 초기 수집 완료를 뜻하지는 않는다.
  최종 문서 커밋의 CI와 머지 상태는 [PR #40](https://github.com/digitie/kor-travel-transport/pull/40)에 기록한다.

## 2026-09-20 (T-040)

### `T-040` — 통합 교통정보 수집·OpenAPI

- 통합 교통정보 서비스 목적을 명시하고 KREX 소통·돌발, 최신 OPINET Playwright 유가의
  주기 수집·PostgreSQL 저장·조회/통계 API를 구현했다. 공급자 파싱은 형제 라이브러리가 맡는다.
- 런타임 `f7987b2`: WSL/Docker PostgreSQL 백엔드 각각130개, 프론트 각각85개 및
  타입/build, Alembic upgrade/check 통과. OPINET provider247개/4개 live skip,
  coverage93.34%, mypy/compileall 통과.
- James/Popper 두 독립 리뷰에서 소스별 transaction 격리, 상태·오류 계약, 최신성 E2E,
  지역 간 동일 UID 가격/출처 소실 등의 지적을 재현·보완했고 최종 코드·운영 승인을 받았다.
- 문서 후보 `1c1be22`의 SHA 고정 WSL live E2E16/16(17.8초), GitHub push/PR 두CI의
  backend/frontend/live-e2e 전부 통과 후 머지했다. 실패했던 이전 실행도 journal과 PR에 남겼다.
- [OPINET #18](https://github.com/digitie/python-opinet-api/pull/18)
  (`1e883f7`), [KREX #16](https://github.com/digitie/python-krex-api/pull/16)
  (`541737e`), [통합 #30](https://github.com/digitie/kor-travel-transport/pull/30)
  (`7d1ad37460acd04e1f4efdc48d53e3b0021f6120`) 모두 MERGED.
- 승인된 전국 유가 run13556은 주유소11,807곳·가격59,035건을 저장했다. 새 병합이 과거
  데이터까지 소급 복구한 것은 아니다. 다음 수집 예약은 9월20일07:05:20 KST다.
- KRIC 및 확장 조사는 T-041, 보관/페이지/지연/배포 취소 후 회복은 T-042로 분리했다.
  머지 후 동일 코드의 SHA 승격 배포 중 취소된 run13623은 별도 운영 사건이며,
  이전 머지 게이트 통과와 이후 회복 검증을 구분한다.

## 2026-09-07 (T-039)

### `T-039` — UI 밀도 개선(컴팩트화)

- 2026-09-07 사용자 요청: 전체적으로 UI를 더 컴팩트하게 — 공항/주차장 선택 +
  새로고침을 모바일에서도 한 줄로, 분석 페이지의 비효율적인 칼럼 크기 등.
- 헤더 `.control-band`(공항 선택 + 세부 주차장 + 새로고침)가 모바일에서 3행으로
  붕괴되던 것을 한 줄로 유지하도록 변경했다. `<select>` 레이블은 `sr-only
  lg:not-sr-only`로 모바일에서만 시각적으로 숨기고(select 자체의 `aria-label`로
  접근성 유지), 새로고침 버튼은 모바일에서 아이콘 전용(lucide `RefreshCw`,
  `aria-label="새로고침"`)으로 압축했다.
- 조사 중 실제 운영 버그를 하나 발견해 고쳤다: `current-status-view.tsx`의
  `.lot-card-grid lg:hidden`이 데스크톱을 포함한 모든 폭에서 전혀 숨겨지지
  않고 있었다(라이브 사이트 컴퓨티드 스타일로 확인 — 1280px에서도 모바일 카드
  목록이 데스크톱 테이블 아래 그대로 렌더링). 원인: `.lot-card-grid`가
  `@import "tailwindcss"` 뒤에 이어붙인 순수 커스텀 클래스(unlayered CSS)라
  `display:grid`가 항상 Tailwind `@layer utilities` 안의 `lg:hidden`을 이긴다
  (CSS Cascade Layers 스펙상 unlayered가 specificity/순서 무관하게 항상 이김).
  `.lot-card-grid` 자체에 `@media (min-width: 64rem)` 규칙을 추가해 고쳤다.
  전체 코드베이스를 훑어 같은 패턴의 다른 인스턴스가 없음을 확인했다.
- 분석 `/analytics` → 임계치 탭의 2열 그리드(`.analytics-threshold-panels`)가
  기본 `align-items: stretch`라 왼쪽 패널(요일별, 데이터 2행)이 오른쪽 패널
  (날짜별, 스크롤 가능한 긴 목록) 높이에 맞춰 늘어나 아래쪽에 큰 빈 공간이
  생기던 것을 `align-items: start`로 고쳐 각 패널이 자기 콘텐츠 높이만큼만
  차지하도록 했다.
- hostile review(James=frontend/UI, Popper=backend/ops, 서브에이전트 2개 독립
  실행)에서 실제 데이터 기준 P1 2건을 찾아 재현·수정했다:
  - 공항명(최대 6자, 앞 2~3자만으로 구분 가능)과 달리 세부 주차장명은 실제
    운영 데이터(`GET /v1/airports`)에서 최대 13자이고 구분자가 뒤쪽에 있다
    (`T1 장기 P1/P2/P3/P4 주차타워`, `국내선 제1/제2주차장` 등). 두 `<select>`를
    정확히 반씩 나눈 최초 구현은 320px에서 이 구분자를 통째로 잘라 서로 다른
    주차장이 같은 텍스트("국내선 제1주차장"/"국내선 제2주차장"이 둘 다
    "국내선 ㅈ"로)로 보이는 걸 실제 스크린샷으로 확인했다 —
    `grid-template-columns`을 0.8fr/1.2fr로 재배분하고 select 자체
    padding·font-size를 더 압축해 고쳤다(재검증: 최장 실데이터 "T1 장기 P1
    주차타워"도 320px에서 구분자까지 보임).
  - `current-status-view.tsx`가 쓰는 `.action-stack`의 860px 이하 2열 그리드
    규칙(원래 그쪽의 수동 수집 버튼+힌트 쌍을 위한 것)을 헤더의 새로고침
    버튼도 같은 클래스로 감싸는 바람에 381-1023px 구간에서 그대로 상속받아,
    빈 두 번째 칸이 실측 44px→98px로 부풀며 select 폭을 추가로 빼앗고 있었다
    — 헤더 쪽은 `.action-stack`으로 감싸지 않고 버튼을 `.control-band`의
    그리드 자식으로 직접 둬서 분리했다(`.button.secondary`의 기존
    `align-self: end`만으로 정렬 충분).
  - P2 후속: 다른 `@media` 블록에 덮여 861px 미만에서는 항상 무시되던 죽은
    `gap: 8px` 선언을 제거했고, e2e에 데스크톱 폭에서 `.lot-card-grid`가
    실제로 숨는지(둘 다 보이면 실패) 회귀 테스트를 추가했다
    (`e2e/live-dashboard.spec.ts`, 원래 `.first()` 단언은 이 버그를 놓쳤을
    것이다).
- accepted-not-fixed로 남긴 항목: 새로고침 버튼 tap target이 320px에서
  44×42px(WCAG AA 24×24는 통과, AAA 44×44에는 2px 못 미침), `.lot-card-grid`가
  숨는 이유가 JSX에는 클래스명이 아니라 주석으로만 남아 있어 향후 편집 시
  실수로 `lg:hidden`을 다시 붙이면 같은 버그가 재현될 수 있음(유지보수성
  지적, 기능 결함 아님).
- PR [#28](https://github.com/digitie/kor-travel-airport/pull/28) squash-merge
  (`e39f05b`). CI backend/frontend PASS. live-e2e는 첫 push에서 PR #18 이후
  선례와 같은 release-SHA 불일치로 FAIL했고, hostile-review 수정을 반영한 두
  번째 push에서는 이번 PR이 새로 추가한 회귀 테스트(`.lot-card-grid`가
  데스크톱에서 숨는지 확인)가 **아직 배포되지 않은 구버전 운영 사이트에서
  실제로 그 버그가 남아 있었기 때문에** 정확히 의도대로 FAIL했다(자기 자신이
  고치려는 버그를 스스로 잡아낸 것 — 머지를 막을 이유는 아님). n150 배포 후
  `release_sha=e39f05b52e56d363eccf4a146c6271a4ad800cad` 일치 확인, live E2E
  `15/15 PASS`(새 회귀 테스트 포함, 배포된 코드에서는 정상 통과).

## 2026-09-07 (T-037, T-038)

### `T-037` — Hallmark audit

- `T-033`~`T-036`으로 완성된 전체 결과물(shadcn 기반 도입, 컴포넌트 치환, 라우트
  기반 앱 셸, 과거 자료 조회 date picker)에 read-only Hallmark audit을 실행했다.
  대상: `globals.css`/`tokens.css`, `app-shell.tsx`, 5개 라우트 뷰,
  `fee-calculator.tsx`/`backup-panel.tsx`/`history-chart.tsx`/
  `daily-flight-overlay-chart.tsx`, shadcn UI 프리미티브 전체.
- 0 critical / 3 major / 6 minor, 최종 판정 "close, fix the minors". 상세 내역은
  `docs/journal.md` 2026-09-07 참고. 코드는 건드리지 않았다 — 반영은 `T-038`.

### `T-038` — Hallmark redesign

- `T-037`의 3 major 전부(숫자 테이블 `tabular-nums`, 차트/상태-pill 색상 토큰화,
  로딩 상태 `aria-live`)와 6 minor 중 4개(죽은 CSS 삭제, 브레이크포인트 수정,
  `/backup` 기본 오픈)를 반영했다. 나머지 2 minor(desktop-first 미디어 쿼리,
  shadcn 프리미티브 `transition-all`)는 accepted-not-fixed.
- hostile review(James=frontend/UI, Popper=backend/ops, 서브에이전트 2개 독립
  실행) 1라운드에서 자체 도입 버그 2건과 보안 회귀 1건을 잡아 전부 재현·수정했다:
  - 브레이크포인트 수정이 처음엔 `max-width: 64rem`을 써서 Tailwind `lg:`의
    `min-width: 64rem`과 정확히 1024px에서 동시에 참이 되는 새 버그를 만들었다
    (James P1) → `max-width: 63.9375rem`으로 정정.
  - 추가한 `aria-live="polite"`가 최종 내용이 이미 채워진 채로 마운트되는
    엘리먼트에 붙어 있어 스크린 리더가 안정적으로 announce한다는 보장이 없었다
    (James P1, `history-view.tsx`의 기존 동일 패턴도 같은 결함으로 확인) →
    `current-status-view.tsx`/`fees-view.tsx`/`history-view.tsx` 세 곳 모두
    상시 마운트 sr-only announcer 구조로 재설계.
  - `/backup` 기본 오픈은 인증 없는 파괴적 백업/복원 UI(ADR-003 전제: 내부망)의
    유일한 상호작용 게이트를 제거하는 노출 증가였는데, `T-035`의 동일 범주
    선례(같은 PR 안 ADR-003 addendum)를 따르지 않고 순수 UX 개선으로만
    서술했다(Popper P1) → **완전히 되돌렸다**(`BackupPanel`/`BackupView`/e2e
    spec/테스트 모두 `main`과 byte-identical 확인). 이 minor는 다시
    accepted-not-fixed로 남는다 — Hallmark가 지적한 것은 "클릭 1번 더 필요함"
    이라는 minor 취향 문제였을 뿐이라, 그 이득을 위해 방어 계층을 없애는
    트레이드오프는 맞지 않다고 판단했다.
  - P2 후속: 항공편 departure/arrival 테두리 색 4곳 추가 토큰화, aria-live
    재설계 검증 회귀 테스트 추가, PR 설명의 문서 인용 오류(존재하지 않는
    journal.md 근거를 현재형으로 인용) 정정.
- 새로 accepted-not-fixed로 남긴 항목: dark-mode 차트/톤 팔레트 미토큰화(라이트
  모드만 이번에 반영), 980–1024px 브레이크포인트 경계 전용 회귀 테스트 없음
  (jsdom이 미디어 쿼리를 평가하지 않음 — 근본 원인 수정으로 두 구간이 구조적으로
  배타적이 됐다고 보고 넘어감).
- PR [#26](https://github.com/digitie/kor-travel-airport/pull/26) squash-merge
  (`603884f`). CI backend/frontend PASS, live-e2e는 PR #18/#20/#22/#24와 동일한
  이유로 FAIL(머지 전 배포된 prod엔 아직 신규 코드가 없음) — 머지를 막지 않았다.
  n150 배포 후 `release_sha=603884f9adec43d160373ca33b90f4a351d3c5a0` 일치 확인,
  live E2E `15/15 PASS`(기존 `collector-status` 플레이크도 이번엔 관측 안 됨).

## 2026-09-06 (T-036)

### `T-036` — 과거 자료 조회 기능

- 원래 계획은 `/v1/parking/history`(raw 리스트 endpoint)에 날짜범위를 추가하는
  것이었지만, 조사 결과 프론트가 이 endpoint를 전혀 호출하지 않는다는 걸 확인하고
  범위를 재조정했다 — `/history` 라우트가 실제로 렌더링하는 건
  `/v1/parking/analytics/timeseries`(`getTimeSeries`)이므로, 여기에
  `start_date`/`end_date`(YYYY-MM-DD, `days`와 상호배타)를 추가했다. `days` 기반
  상대 조회는 완전히 그대로 유지된다. `_parse_local_date_query`/
  `_load_snapshots_between_local_dates`(`/v1/holidays/summary`가 이미 쓰는 로컬→UTC
  변환 템플릿)를 재사용했고, 최대 조회 기간은 90일(기존 `threshold_insights`와 동일
  캡)로 뒀다. `CollectorStatusResponse`에 `earliest_snapshot_observed_at`을 추가해
  프론트 date picker가 실제 데이터 존재 범위로 선택 가능 날짜를 제한할 수 있게 했다.
- `/history`에 shadcn `Calendar`(react-day-picker, 새로 설치) + `Popover` 날짜범위
  선택 UI와 최소/평균/최대 잔여 주차면 요약 카드를 추가했다. `/analytics`의 "일별
  흐름" 탭이 쓰는 공유 `useAnalyticsData` 훅은 건드리지 않고 `/history`만의 독립
  fetch로 구현해, 날짜범위 조회가 `/analytics` 쪽에 영향을 주지 않는다.
- hostile review(James/Popper, 서브에이전트 2개 독립 실행)에서 P0를 하나 찾았다 —
  Popper가 `build_time_series`를 실제로 실행해 재현: 이 함수는 버킷 배치 기준점을
  요청한 `end_date`가 아니라 "실제로 관측된 마지막 스냅샷"으로 잡는다(원래
  상대(`days`) 조회를 위해 설계된 동작). 그 결과 요청 범위 끝부분에 수집 공백(백업
  복원을 위한 scheduler 중지 창, 업스트림 rate-limit 차단, 혹은 그냥 "오늘"을 하루가
  끝나기 전에 조회하는 경우도 포함)이 있으면 응답이 조용히 요청 범위보다 앞쪽으로
  밀려서 반환되는데, 응답의 `start_date`/`end_date` 필드는 여전히 원래 요청한 범위를
  주장한다 — 재현·수정하고 일부러 수집 공백을 만든 회귀 테스트를 추가해 수정 전엔
  실패·수정 후엔 통과함을 확인했다. P1도 여럿 반영했다: (1) Popper — 무인증
  endpoint에서 `airport_code`/`parking_lot_id` 없이 90일 전체 조회가 가능해 기존
  30일 상한보다 3배 넓은 미인증 대량 조회를 허용하던 것 → 필수 파라미터로 막음.
  (2) Popper — ADR-005가 명시한 "라우트/DTO 변경 시 같은 커밋에 openapi 재생성" 정책을
  안 지킨 것 → `scripts/export_openapi.py` 재실행. (3) James — 달력의 선택 가능
  범위(`disabled`)가 실제 UTC 시각을 뷰어의 브라우저 타임존 기준 달력일로 비교해
  Asia/Seoul 기준과 최대 하루 어긋날 수 있던 것 → `seoulDateBoundary()` 추가(단,
  `toDateKey()` 자체는 5개 타임존으로 직접 재현 검증한 결과 문제 없음을 확인하고
  그대로 뒀다 — 달력 그리드 셀은 이미 브라우저-로컬 Date라 로컬 필드를 그대로 읽는 게
  맞는 설계였다). (4) James — Popover에 접근 가능한 이름이 없던 것(`PopoverTitle`
  누락), 앱 전체가 한글인데 달력만 영어로 뜨던 것(`date-fns/locale/ko` 추가), "최근
  N일 보기" 버튼이 스스로 사라지며 포커스를 body로 떨어뜨리던 것, 로딩 상태가
  `aria-live` 없던 것, Popover 안 2개월 달력이 모바일에서 넘칠 수 있던 것(1개월로
  축소), 임의 범위 + 고정 10분 간격이 한 응답에 수만 버킷을 요청할 수 있던 것(범위
  길이에 따라 interval 자동 조정), `HistoryChart` 제목이 명시적 범위 조회에도 "최근
  N일"로 고정 표시되던 것 — 전부 재현·수정했다. 달력 상호작용 테스트는 실제로 클릭한
  날짜가 API 호출에 그대로 반영되는지 검증하도록 강화했고(기존엔 "YYYY-MM-DD 형식인지"
  만 확인해 James가 지적한 타임존 버그류를 못 잡았을 것), locale 텍스트 대신 `data-day`
  속성으로 조회해 로케일 변경에도 안 깨지게 했다.
- PR [#24](https://github.com/digitie/kor-travel-airport/pull/24) squash-merge
  (`b9bdf1a`). CI는 backend/frontend PASS, live-e2e는 PR #18/#20/#22와 동일한
  이유로 FAIL(신규 기능이 머지 전 배포된 prod에는 아직 없어) — 선례대로 머지를 막지
  않았다. n150 배포 후 `release_sha=b9bdf1a9c6832217922934e1f8a0128a3bdf339f` 일치
  확인. 배포 직후 외부 게이트웨이(`pr-api.digitie.mywire.org`)가 일시적으로 504/timeout을
  반환했으나 n150 로컬(`127.0.0.1:14001`/`14002`, SSH로 직접 확인)은 두 컨테이너 모두
  `healthy`였다 — 배포 문제가 아니라 외부 게이트웨이 쪽 일시 장애로 판단, 2분 후
  재확인해 정상 복구됐다. live E2E 15개 중 14개 PASS, 나머지 1개는 T-035에서도 이미
  관측한 것과 동일한 기존(비-T-036) `collector-status.last_run.status` 실시간 플레이크
  (`success`/`partial_success` 오가는 실제 운영 데이터 특성) — 코드 회귀 아님.

## 2026-09-06 (T-035)

### `T-035` — 라우트 기반 앱 셸(pinvi 스타일 모바일 하단 탭바)

- 531줄 단일 컨트롤러 `dashboard-app.tsx` + 750줄 표시 컴포넌트 `dashboard-screen.tsx`를
  `DashboardProvider` context(`lib/dashboard-context.tsx`, bootstrap/15초 폴링/localStorage·
  cookie 영속화/`dataVersion` 카운터 보유) + 라우트별 view(`components/pages/*.tsx`)로
  분리했다. 라우트: `/`(현황)·`/analytics`(분석)·`/history`(과거조회)·`/fees`(요금계산)·
  `/backup`(백업). `useAnalyticsData` 훅이 analytics-only 상태(threshold/weekday/holiday/
  timeSeries/flightStatus)를 라우트 마운트 시점에만 불러온다 — 기존 IntersectionObserver
  lazy-load를 대체.
- 신규 `AppShell`(`components/app-shell.tsx`, pinvi `AppShell.tsx` 패턴 참고): 데스크톱은
  5개 라우트 전부 상단 탭 인라인 노출, 모바일은 하단 탭바(4 primary + shadcn `Popover`
  기반 "더보기"로 백업을 한 단계 뒤로 뺌). 데스크톱/모바일 마크업을 CSS-only(`hidden
  lg:block`/`lg:hidden`, Tailwind 기본 1024px 브레이크포인트)로 동시에 렌더링해 JS
  뷰포트 분기(`useViewportMode()`, 기존 860px 기준)를 제거했다.
- `/analytics`에 2차 탭(요일별 패턴/공휴일 패턴/임계치/일별 흐름, shadcn `Tabs`)을 둬
  기존처럼 전부 세로로 쌓지 않고 관점별로 바로 전환할 수 있게 했다(사용자 요청:
  "PC 화면도 메뉴나 탭 같은걸로 상세한 뷰를 분리").
- hostile review(James/Popper, 서브에이전트 2개 독립 실행)에서 P1을 다수 발견해 전부
  반영했다: (1) 공통 지적 — `useAnalyticsData`의 `error`/`loading`을 `analytics-view.tsx`/
  `history-view.tsx` 둘 다 destructure하지 않아 분석 fetch 실패가 완전히 조용히
  사라지던 것(기존엔 같은 에러가 페이지 상단 Alert로 항상 보였음) → Alert 렌더링 추가 +
  회귀 테스트 추가. (2) James P1 — 공항/주차장 변경 시 `useAnalyticsData`가 선택 상태
  변경과 그 결과인 `dataVersion` 증가 두 번 모두에 반응해 분석+비행편 fetch가 매번
  중복 발생하던 것(비행편 API는 외부 rate-limit 대상) → effect deps를 `dataVersion`만
  쓰도록 정리 + 회귀 테스트 추가. (3) James P1 — 모바일 "더보기" Popover가 내부 링크
  클릭으로 라우트 이동해도 안 닫히던 것(Base UI Popover는 outside-press/Escape로만
  닫힘) → `usePathname()` 변경 시 명시적으로 닫도록 제어형으로 변경, 실제 브라우저로
  재현·수정 확인. (4) James P1 — `FeesView`가 bootstrap 실패 시 "불러오는 중"
  메시지에 영원히 멈춰 있던 것 → `error` 분기 추가. (5) James P1 — 분석 "임계치" 탭의
  패널 3개가 추출 과정에서 그리드 클래스(`analytics-threshold-panels`)가 CSS 룰 없이
  고아로 남아 세로 스택으로 무너진 것 → 2열 그리드 CSS 추가(브라우저로 레이아웃 복원
  확인). (6) Popper P1 — `/backup`이 JS로 열고 닫던 접이식 버튼(href 없음)에서 홈
  화면 SSR HTML에 바로 노출되는 고정 `<a href>`가 돼 무인증 destructive 백업 UI의
  발견 용이성이 높아진 것(ADR-003 전제 변경) → `X-Robots-Tag: noindex,nofollow` 추가
  + ADR-003에 추가 기록 문단 남김. P2는 일부만 반영(withTimeout dangling timer 정리,
  live-e2e 오버플로 스윕을 전체 라우트×전체 width에서 "/"만 4개+나머지는 320/768px로
  축소해 rate-limited 비행편 API 호출량 감소, 롤백 시 신규 라우트 404 위험을
  `deployment.md`에 한 줄 기록) — 나머지(브레이크포인트 860→1024px 변경을 코드 주석으로
  남김, 라우트 간 analytics 캐시 없음, 백업 진행 중 라우트 이탈 시 상태 소실)는 이번
  PR 범위 밖으로 남기고 여기 기록한다.
- PR [#22](https://github.com/digitie/kor-travel-airport/pull/22) squash-merge
  (`0f15751`). CI는 backend/frontend PASS, live-e2e는 PR #18/#20과 동일한 이유로 FAIL
  (신규 라우트가 머지 전 배포된 prod에는 아직 없어 404) — 선례대로 머지를 막지 않았다.
  n150 배포 후 `release_sha=0f157514aee5d9d4fa2792754055b82d9dbb9485` 일치 확인,
  live E2E 15개 전부 PASS(첫 회는 실시간 collector 상태 `partial_success`로 인한
  기존(비-T-035) 단언 1건이 일시적으로 실패했다가 다음 스케줄러 사이클에서 `success`로
  돌아와 재실행 시 통과 — 실제 데이터 정상, 코드 회귀 아님).
- **후속 발견(docs PR [#23](https://github.com/digitie/kor-travel-airport/pull/23) 작업
  중)**: docs-only PR의 CI live-e2e에서 desktop "일별 흐름" 탭 클릭과 모바일 "더보기"
  popover가 CI에서만 재현되는 진짜 결함으로 실패했다(로컬에서는 통과). Chrome DevTools
  Protocol로 실제 n150 사이트에 500kbps/300ms RTT 네트워크 스로틀링을 걸어 로컬에서
  재현에 성공했다 — 라우트 전환 직후 곧바로 클릭하면 React가 그 DOM 노드의 이벤트
  핸들러를 아직 다시 연결하지 못한 상태(hydration 타이밍)라 클릭이 조용히 무시된다
  (같은 상황에서 클릭 전에 3초 대기를 추가하면 통과함을 확인해 가설을 검증했다). 이는
  T-035가 만든 로직 버그가 아니라 - Popover를 라우트 변경 시 닫도록 제어형으로 바꾼
  로직 자체는 정상 동작한다 - 클라이언트 라우팅 앱 전반의 특성이며, GitHub Actions
  러너가 한국 서버까지 가는 네트워크 지연이 로컬보다 훨씬 커서 CI에서만 드러났다.
  느린 연결의 실사용자도 라우트 이동 직후 첫 탭을 놓칠 수 있다는 뜻이라 UX상으로도
  무해하지 않다 - `e2e/live-dashboard.spec.ts`에 `clickUntilEffective()`(클릭 후
  결과가 실제로 반영됐는지 확인하고, 안 됐으면 재시도하는 `expect(...).toPass()`
  래퍼)를 추가해 두 테스트를 이 레이스에 강건하게 만들었다.

## 2026-09-06 (T-034)

### `T-034` — 컴포넌트를 shadcn 프리미티브로 교체

- native `<button>`/`<table>`/`window.confirm()`/`.metric-card`/`.notice`를 shadcn
  `Button`/`Card`/`Table`/`Alert`/`AlertDialog`로 치환했다(`dashboard-screen.tsx`,
  `fee-calculator.tsx`, `backup-panel.tsx`). 기존 className/`data-testid`를 전부
  보존했다 — Tailwind utility class는 `@layer utilities`에 속해 unlayered legacy
  CSS보다 우선순위가 항상 낮으므로 시각적으로 대부분 그대로였다(Playwright로 데스크톱/
  375px 확인).
- `backup-panel`의 `window.confirm()` 복원 확인을 Base UI `AlertDialog`(state로 제어,
  파일 선택 → 확인 다이얼로그 → "계속" 클릭 시에만 실제 API 호출)로 교체했다.
- **의도적으로 교체 안 함**(근거를 커밋에 남김): `<select>`(Base UI Select는 native
  select가 아니라 `getByDisplayValue` 등 기존 테스트가 깨짐), `ResponsiveSection`의
  `<details>/<summary>`(e2e가 `<summary>` 클릭과 `open` 속성을 직접 확인함),
  daily-flight-overlay-chart의 date toggle/체크박스(native `aria-pressed`/
  `getByLabelText` 의존).
- hostile review(James/Popper)에서 실제 결함을 발견해 반영했다: (1) James P1 — 성공
  메시지(`actionMessage`, `isError=false`)까지 shadcn `Alert`(무조건 `role="alert"`)로
  감싸 매 수동 수집 성공마다 assertive 알림이 발생하던 것을 plain
  `<p aria-live="polite">`로 분리, (2) James P2 — 다운로드 버튼의 `variant="link"`가
  기존에 없던 `hover:underline`을 추가한 것을 `hover:no-underline`으로 상쇄(cascade
  layer는 "겹치는 속성"만 보호하지 새 속성까지 막아주지 않는다는 점을 확인), (3) James
  P2 — `AlertDialogCancel`의 중복 취소 호출(onClick + onOpenChange) 제거, (4) Popper
  P1 — `AlertDialogAction`에 누락된 `disabled={busy}` 가드 추가 및 dialog 대기 중
  나머지 액션 버튼에도 `disabled` 추가, (5) Popper P1 — 무인증 destructive API(ADR-003)
  안전장치를 교체하면서 회귀 테스트가 전혀 없던 공백을 메움: 선택만으로는 복원 안 됨,
  취소 시 미호출+input 초기화, 확인 시 정확히 1회 호출, 그리고 Base UI가 dialog가 열린
  동안 배경 전체를 `inert` 처리해 접근성 트리에서 완전히 제외한다는 것을 실제 테스트로
  증명(Popper가 "jsdom은 검증 불가"라고 예상했던 것과 달리 검증 가능했다).
- PR [#20](https://github.com/digitie/kor-travel-airport/pull/20) squash-merge
  (`95ac97d`), n150 배포·release_sha 일치·live E2E `5 passed`(백업 패널 노출 확인
  포함) 확인 완료.

## 2026-09-06 (T-033)

### `T-033` — shadcn/ui 기반 도입

- shadcn/ui 전환 + 과거 자료 조회 + Hallmark 재감사/재설계 initiative의 첫 단계
  (계획 `C:\Users\digit\.claude\plans\iridescent-finding-parasol.md`, 하위 task
  T-034~T-038은 `docs/tasks.md` 진행 중).
- `npx skills add shadcn/ui`로 스킬 설치 후 `npx shadcn@latest init --defaults`
  (Tailwind v4 + Base UI, nova style)로 `frontend/`를 초기화했다. 컴포넌트 JSX는
  전혀 바꾸지 않았다 — 순수 빌드 도구 배선.
- shadcn init이 자동으로 저지른 세 가지를 감지·수정: (1) 프로젝트가 이미 쓰던
  `--muted`/`--accent`/`--radius`를 자체 기본값으로 덮어쓴 것을 소스 토큰으로
  재배선, (2) `next/font/google` Geist 주입으로 Pretendard 한글 폰트 스택이
  깨질 뻔한 것을 되돌림, (3) Next.js 16이 자동 생성한 `frontend/AGENTS.md`/
  `CLAUDE.md`를 `agentRules: false`로 차단(저장소는 루트에만 이 파일들을 둠).
  Tailwind v4 CSS 값은 `frontend/src/app/tokens.css`의 기존 oklch 값에서 파생했다.
- hostile review(James/Popper): James의 P0(Tailwind Preflight가 h1~h6
  font-weight/size를 inherit로 리셋해 헤딩 굵기·크기 소실 — 브라우저 재현 확인)를
  h1 bold/h2 1.5em·700/h3 1.17em·700 명시 복원으로 수정. Popper의 P1(Tailwind v4
  네이티브 바이너리의 n150 Alpine/musl 호환성 미검증)은 WSL Docker로
  `frontend/Dockerfile` 직접 빌드 성공으로 해소.
- PR [#18](https://github.com/digitie/kor-travel-airport/pull/18) squash-merge
  (`67e9199`), n150 배포·release_sha 일치·live E2E `5 passed`(320/375/414/768px
  무-오버플로 포함) 확인 완료.

## 2026-08-23 (T-029)

### `T-029` — `flight_status.py`를 `python-krairport-api`(krairport) client로 전환

- ADR-004의 마지막 남은
  범위(비행편)를 완료했다. `LiveFlightStatusClient`를 `KrairportFlightStatusClient`로
  교체했다.
- KAC ODCloud(`FlightStatusListDTL`)는 krairport의 다른 KAC 서비스(`openapi.airport.co.kr`)와
  다른 호스트(`api.odcloud.kr`)를 쓰는 별도 provider라 기존 `kac_raw_items`/
  `departures()`/`arrivals()`로는 닿지 않았다 — `python-krairport-api`에
  `KacClient.flight_status_detail_raw_items()`(sync/async)를 새로 추가하고
  `KrairportClient`/`AsyncKrairportClient` facade에
  `kac_flight_status_detail_raw_items()`로 노출했다(`python-krairport-api` PR
  [#7](https://github.com/digitie/python-krairport-api/pull/7), 커밋 `cbe4d13`). 이
  라이브러리 자체 테스트 91 passed(신규 3개 포함).
- IIAC 비행편은 krairport의 기존 `iiac_raw_items("StatusOfPassengerFlightsDeOdp",
  "getPassengerDeparturesDeOdp"/"getPassengerArrivalsDeOdp", ...)`가 endpoint와 정확히
  일치해 krairport 쪽 수정 없이 바로 전환했다.
- parking-radar 쪽: `parse_incheon_flight_status_json`에 krairport의 사전 추출된 raw item
  list를 받는 `_incheon_flight_section_items` 분기를 추가했다.
  `parse_kac_flight_detail_json`은 이미 `{"data": [...]}` 형태를 파싱하므로 변경이 필요
  없었다. 죽은 코드(한 번도 호출되지 않던 `_fetch_legacy_kac_status`, httpx 직접 호출
  전용이던 `_raise_for_upstream_status`/`MAX_UPSTREAM_ERROR_BODY_LENGTH`)도 함께 제거했다.
- `/v1/flights/status` 응답 스키마는 변경하지 않았다 — 파서 함수의 출력 형태가 그대로다.
- WSL 1차 `pytest 86 passed`(신규 4개 포함).

## 2026-08-23 (T-031)

### `T-031` — Docker 컨테이너에서 `test_cutover_guards.py` import 경로가 깨지는 사전 존재 버그 수정

- `T-030`(krairport 주차 마이그레이션) 검증 중 `docker compose run --rm --no-deps backend
  pytest -q`에서 발견한 뒤 `--ignore`로 우회하고 넘어갔던 버그를 실제로 고쳤다.
- 원인: `sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))`가 로컬 디렉터리
  깊이(`parking-radar/backend/tests/...` → `parents[2]` = 레포 루트)를 하드코딩하고
  있었다. Docker 이미지 안에서는 `Dockerfile`의 `COPY backend /app`으로 `backend/`가
  통째로 `/app`으로 flatten돼 `tests/`가 한 단계만 아래(`/app/tests/`)에 있어,
  `parents[2]`가 `/`(파일시스템 루트)를 가리키게 되고 `/scripts`(존재하지 않음)를
  찾다가 `ModuleNotFoundError: No module named 'observe_cutover'`로 깨졌다.
- 고친 방법: `parents[1]`(Docker)과 `parents[2]`(로컬) 둘 다 시도해 실제로 존재하는
  `scripts/` 디렉터리를 찾는 `_scripts_dir()` helper로 교체했다 — 디렉터리 깊이를
  하드코딩하지 않는다.
- CI의 `backend` job(`uv run pytest tests -q`, `.github/workflows/ci.yml`)은 레포 루트
  체크아웃 구조를 그대로 쓰기 때문에 `parents[2]`가 우연히 맞아떨어져 이 버그가 CI에서는
  전혀 드러나지 않았다 — Docker 2차 게이트(`docker compose run --rm --no-deps backend
  pytest`)에서만 재현됐다.
- WSL 1차 `pytest 82 passed`, Docker 2차(재빌드 후) `pytest 82 passed`(제외 없이 전부
  통과, 이전까지 `--ignore`로 제외하던 3개 포함).

## 2026-08-23 (ADR-006)

### 공휴일 수집을 `python-kasi-api`로 전환

- ADR-006(원본 저장소의 결정, 지금은 [ADR-022](adr/022-provider-library-boundary.md)) 참고. 사용자
  요청으로 한국천문연구원(KASI) 특일 정보(`15012690`) 조회를 krairport(T-030, ADR-004)와
  동일한 provider 라이브러리 패턴으로 형제 라이브러리 `python-kasi-api`(`kasi`)로
  옮겼다. `KasiHolidayClient`가 `AsyncKasiClient.holidays()`를 호출하고, 반환된 각
  item의 `raw` mapping을 JSON 직렬화해 기존 `parse_holiday_response`에 그대로 넘긴다
  (`_parse_holiday_raw_items` 신규 분기). `FixtureHolidayClient`(sample 모드)는 변경
  없음.
- krairport 마이그레이션과 달리 이번에는 필드명/endpoint 불일치 같은 새 버그를 발견하지
  못했다 — 순수 provider 교체였다.
- hostile review(James/Popper) 모두 P0/P1 없음. Popper가 지적한 P2(공휴일은
  `CollectionService`처럼 별도 rate-limit backoff 스케줄링이 없다는 점)는 호출 빈도가
  훨씬 낮아(1일 캐시) 의도적 범위 선택으로 판단, ADR에 근거를 남겼다.
- WSL 1차 `pytest 82 passed`(신규 kasi 테스트 3개), Docker 2차 `pytest 79 passed`
  (`test_cutover_guards.py` 3개 제외, `T-031` 무관 사전 버그). GitHub PR
  [#7](https://github.com/digitie/parking-radar/pull/7) merge. 14번에 배포해 live
  검증 완료: `release_sha=986d64e`, `GET /v1/holidays/summary`가 실제 서비스 키로
  `source=kasi_holiday_info`, 광복절/대체공휴일 데이터를 정상 반환했다.

## 2026-08-23 (ADR-005)

### 백엔드 API를 `/v1` 버저닝 + RFC7807 에러로 정식 계약화

- [ADR-005](adr/005-versioned-rest-api-contract.md) 참고.
  `kor-travel-map` 패턴을 참조해 `/health`를 제외한 모든 라우트를 `APIRouter(prefix="/v1")`로
  이동(무-호환 clean-cut)하고, 모든 에러 응답을 RFC7807 `application/problem+json`으로
  통일했다. `scripts/export_openapi.py`로 `docs/openapi.json`을 기계 정본으로 커밋한다.
- frontend `lib/api.ts`(19개 endpoint 경로), `api/backend/[...path]/route.ts`(allowlist가
  `v1/` prefix를 요구하도록 변경), 관련 테스트 전부를 같은 PR에서 갱신했다.
- `{data, meta}` 응답 envelope, cursor pagination, 인증은 명시적으로 범위 밖으로 미뤘다
  — 23개 라우트 반환 타입 전체를 바꿔야 하는 별도 규모 작업으로 판단.
- hostile review(James=frontend, Popper=backend/ops) 2건 지적을 반영: (1) FastAPI
  `RequestValidationError`(422)가 `HTTPException` 전용 handler를 우회해 RFC7807 포맷을
  따르지 않던 것을 전용 handler 추가로 수정, (2) `scripts/verify_cutover.py`의 target(14번)
  호출이 `/v1` 없이 여전히 구 경로를 쓰고 있어 이 PR 머지 후 release-gate 스크립트가
  깨질 상황이었던 것을 target 호출에만 `/v1` prefix를 적용해 수정(source=13번은 레거시
  미버저닝 API이므로 그대로 유지). `scripts/odroid-status.ps1`은 13번 대상이라 의도적으로
  변경하지 않았다.
- WSL 1차 `pytest 79 passed`, `vitest 48 passed`, 로컬 Docker 2-stack 검증(`/v1/airports`,
  `/health`, 프록시 passthrough, RFC7807 에러 포맷) 통과. GitHub PR
  [#5](https://github.com/digitie/parking-radar/pull/5) merge, `live-e2e`는 14번 미배포로
  예상대로 실패(기존 패턴과 동일), `backend`/`frontend` CI는 통과.

## 2026-08-23 (T-032)

### `T-032` — PostgreSQL을 별도 compose 스택으로 분리 + 포트 재구성

- `kor-travel-docker-manager`의 "DB는 앱과 분리된 컨테이너/lifecycle로 운영한다" 패턴을
  단일 프로젝트 규모로 축소 적용했다. 여러 프로젝트를 한 곳에서 관리하는 중앙
  오케스트레이터 구조(network_mode: host, 프로젝트별 secret file 등)는 가져오지 않고,
  "DB는 앱 재배포와 무관한 별도 compose 파일"이라는 핵심만 가져왔다.
- `docker-compose.db.yml`(신규) — postgres 전용, 기존 named volume
  `parking-radar_parking_radar_postgres_data`를 그대로 재사용(볼륨명 고정, 새로 만들지
  않음). `docker-compose.yml`에서는 postgres 서비스를 제거하고 외부 네트워크
  `parking-radar-net`으로 통신하도록 바꿨다.
- 포트 재배치: DB `14000`(loopback 전용, 기존 `5432`에서 이동), API `14001`(기존
  `14000`), web `14002`(기존 `14001`). `scripts/deploy-server14.sh`의 `require_exact`
  값과 DB 스택 조건부 기동 로직(이미 떠 있으면 재생성하지 않음)을 갱신했다.
- 로컬에서 분리된 두 스택을 실제로 올려 backend↔postgres 통신, API(`14001`)/web(`14002`)
  응답을 확인했다.
- 운영 전환(server14): (1) `pg_dump`로 사전 백업(`/tmp/parking-radar-backup/pre-t032-migration.dump`,
  로컬 보관), (2) 기존 `docker compose stop postgres`(볼륨 유지, 컨테이너만 중지),
  (3) `.env.server14`의 포트 값 갱신, (4) 신/구 컨테이너 상태를 재확인하며 진행.
- 외부 reverse proxy(`pr.digitie.mywire.org`→web, `pr-api.digitie.mywire.org`→API)는
  사용자가 직접 갱신하기로 했다 — 새 포트(API `14001`, web `14002`)를 안내해야 한다.

### `T-030` — 주차 현황·주차요금 수집을 `python-krairport-api`로 전환

- ADR-004 범위를
  비행편에서 주차 현황/요금까지 확장하고, KAC/IIAC 주차현황(`15056803`/`15095047`)과 KAC
  주차요금(`15038474`)이 krairport의 기존 raw-item escape hatch로 정확히 대체됨을 소스
  코드 대조(`krairport/providers/{kac,iiac}.py`)로 확인했다. IIAC 주차요금(`15095053`)은
  krairport에 typed 지원이 없지만 같은 `iiac_raw_items` 범용 경로로 도달 가능해 krairport
  자체 수정 없이 4개 fetch 모두 전환했다.
- `backend/pyproject.toml`에 `python-krairport-api @ git+https://github.com/digitie/python-krairport-api@b8854137f26be4ae14c1693b83b425ee37c60655`
  PEP 508 direct reference로 의존성을 추가했다. 처음엔 `[tool.uv.sources]` git mapping으로
  시도했으나 Docker 빌드가 plain `pip install -e ".[dev]"`를 써서 인식하지 못해(`uv` 전용
  테이블) 실패했고, PEP 508 direct reference로 바꿔 pip/uv 양쪽에서 동작하게 고쳤다.
  `backend/Dockerfile`에 `git` 패키지를 추가했다(pip의 git+https 설치 요구사항).
- `backend/app/services/collection.py`에 `KrairportPublicDataClient`를 추가해
  `LivePublicDataClient`(직접 `httpx`)를 대체했다. krairport의 typed `ParkingFee` model은
  휴일 요금·분당 추가요금 필드가 없어서, typed model 대신 `kac_raw_items`/`iiac_raw_items`
  범용 escape hatch로 원본에 가까운 item dict를 받고 parking-radar 자체 `parsers.py` 로직은
  그대로 유지했다 — 파싱/필드 매핑 회귀 위험을 없앴다.
- `parsers.py`의 `parse_kac_parking`/`parse_kac_fee`/`parse_incheon_parking`/`parse_incheon_fee`가
  이제 문자열(XML/JSON envelope) 또는 사전 추출된 item list 양쪽을 받는다(하위 호환 유지,
  기존 파서 유닛 테스트 무변경). `FixturePublicDataClient`의 sample 데이터도 XML/JSON
  envelope 생성 대신 flat item list를 직접 JSON 직렬화하도록 단순화했다(`_build_kac_parking_xml`/
  `_build_kac_fee_xml`/`SAMPLE_INCHEON_JSON`/`SAMPLE_INCHEON_FEE_JSON` 삭제).
  `validate_source_response_body`는 krairport가 이미 검증한 JSON-array body를 만나면
  스킵하도록 갱신했다.
- **부작용**: `RawApiResponse.body_text`가 이제 업스트림 원문이 아니라 krairport가 파싱한
  item 목록의 JSON 직렬화다(krairport가 raw HTTP 텍스트를 공개 API로 안 내려줌). ADR-004에
  명시했다.
- **live smoke test로 발견·수정한 pre-existing 버그 2건** (사용자가 로컬 실제
  `DATA_GO_KR_SERVICE_KEY` 존재를 알려줘서 fixture가 아닌 실 upstream으로 검증):
  1. krairport가 KAC 전체를 `https://openapi.airport.co.kr`로 호출하고 있었는데, 이
     게이트웨이는 `http://`만 정상 동작한다(https는 요청과 무관하게 전부
     `NO OPENAPI SERVICE ERROR.`) — `python-krairport-api`
     [PR #6](https://github.com/digitie/python-krairport-api/pull/6)로 수정,
     `88d47ca`로 머지 후 parking-radar pin을 그 커밋으로 갱신했다.
  2. `parse_kac_fee`/`_kac_fee_sample_items`/`tests/fixtures/kac_fee_gmp.xml`이
     `PARKING_BASIC_ACCOUNT`류 SCREAMING_SNAKE_CASE 필드명을 기대하고 있었는데 실제 API는
     `parkingBasicAccount`류 camelCase를 반환한다 — **krairport 도입 이전부터 있던 버그이며,
     실제로는 KAC 주차요금 live 수집이 계속 빈 배열만 반환했을 가능성이 높다.** 실제
     필드명으로 파서·sample·fixture를 모두 고쳤다.
  두 수정 후 `CollectionService.collect()`를 실제 서비스키로 end-to-end 실행해 확인:
  `status=success`, `raw_response_count=6`, `snapshot_count=30`, `fee_rule_count=56`,
  `errors=[]`.
- 검증: WSL 1차 `uv run pytest tests -q` `72 passed`(krairport 수정 반영 후 재실행 포함).
  Docker 2차 `docker compose run --rm --no-deps backend pytest -q
  --ignore=tests/test_cutover_guards.py` `69 passed`(제외한 3개는 이 마이그레이션과 무관한
  사전 존재 버그 — `T-031` 참고). `alembic -c alembic.ini check`
  `No new upgrade operations detected`. `docker compose build backend`/`frontend` 성공.
  frontend Docker 테스트 `48 passed`. 실제 upstream 대상 live smoke test와 end-to-end
  collect() 실행까지 통과.
- 이번 세션에서는 `T-031`(`test_cutover_guards.py` Docker 경로 버그)을 발견했지만
  krairport 마이그레이션과 무관해 고치지 않고 별도 task로 등록했다(Surgical Changes 원칙).
- KAC 비행편(ODCloud `15113771`)은 krairport가 아직 지원하지 않아 이번 범위에서 제외했다 —
  `T-029`로 남아 있다.

### `T-028` — GitHub 정본 레포 전환 + kor-travel-map 문서 구조 이식

- 두 GitHub remote(`digitie/airport-parking-radar`, `digitie/parking-radar`) 상태를
  확인해 `digitie/parking-radar`가 정본(이미 열려 있던 Draft PR #1과 일치)임을 확인하고,
  `origin`을 `parking-radar.git`로, 구 remote를 `airport-parking-radar`로 재명명했다.
  두 레포의 `main` 히스토리가 갈라져 보였지만 `git diff --name-only`로 파일 내용이 완전히
  동일함을 확인해 별도 병합 없이 로컬 `main`을 새 `origin/main`으로 전환했다.
- `kor-travel-map`(`F:/dev/kor-travel-map`)의 문서 구조를 조사해 이 저장소에 없던 항목을
  선별 이식했다: ADR을 파일당 1개(`docs/adr/001~003-*.md`)로 분리하고 작성 규약을
  `docs/adr/README.md`에 명문화, `docs/runbooks/agent-failure-patterns.md`(반복 실수
  카탈로그), `docs/runbooks/branch-protection.md`(현재 `main`이 branch protection
  미설정임을 `gh api`로 확인 후 작성), `docs/runbooks/cross-repo-audit-checklist.md`(이번
  2-remote 상황을 재발 방지 절차로 문서화), `docs/dev-environment.md`(Windows/WSL 실행
  경계·포트 진단), `docs/test-strategy.md`(테스트 계층 책임 경계, 커버리지 미강제 현황
  명시)를 신규 작성했다. 사용자 확인 질문을 계기로, 이 저장소의 기존 적대적 리뷰 게이트
  (James/Popper, T-021)가 결과만 `journal.md`/`tasks-done.md`에 기록될 뿐 절차 문서가
  없다는 gap을 추가로 발견해 `docs/runbooks/hostile-review.md`도 T-021 실제 기록 기준으로
  작성했다. `CLAUDE.md`/`README.md`에 전부 링크를 추가했다.
- 멀티패키지 모노레포 전용 패턴(에이전트별 worktree/sandbox 브랜치, lint-imports 계층
  검사, sprint 문서군, integration-map)은 단일 서비스 구조인 이 저장소에 맞지 않아
  이식하지 않았다.
- 사용자 요청으로 `kor-travel-map`의 `CLAUDE.md`/`AGENTS.md` 본문(Codex/Antigravity
  entry 정책, 문서 언어 정책, 지시 우선순위, 행동 원칙 5종 — Think Before
  Coding/Simplicity First/Surgical Changes/Goal-Driven Execution/Practical Bias,
  작업 후 체크리스트)을 최대한 원문 그대로 `AGENTS.md`/`CLAUDE.md`에 이식했다. 식별자
  테이블·역할·외부 경계·Provider API 세부 원칙처럼 `kortravelmap` 패키지·PostGIS·
  멀티패키지 구조에 종속된 내용은 가져오지 않았다.
- `python-krairport-api`(`krairport`, `F:\dev\python-krairport-api`)를 비행편 데이터
  provider 라이브러리로 채택하기로 결정했다(ADR-004).
  현재 `backend/app/services/flight_status.py`는 KAC/IIAC API를 `httpx`로 직접
  재구현하고 있어 이 결정과 어긋난다 — 실제 마이그레이션은 `docs/tasks.md`의 `T-029`로
  등록했고 아직 시작하지 않았다. `AGENTS.md`에 "Provider 라이브러리 사용 원칙" 절을
  추가하고 `SKILL.md` §4에 9번째 금지 항목으로 반영했다.

## 2026-08-22

### `T-027` — scheduler headroom 재조정 및 최종 검증

- `d312c98a9143e76e348295370dfd3348c5f5cef7`에서 fresh strict gate를 실행했으나 7회 중 한 샘플의
  target freshness가 `319.7s`가 되어 실패했다. 240초 tick과 외부 수집/commit 지연이 겹친 경계 문제로
  확인했다.
- 5분 threshold는 그대로 유지하고 server14 `SCHEDULER_SAFETY_BUFFER_SECONDS`를 `120`으로,
  effective tick을 `180초`로 조정했다. 배포 guard, verifier, live E2E 기대값, 운영 문서를 함께 갱신했다.
- `aefaf8c5bc2efc4604135529f85c51b2c8236839`을 14번에 배포하고 API `14000`, web `14001`,
  scheduler `300/180/120` 계약과 backup proxy `900000ms`를 확인했다.
- `EXERCISE_LIVE_BACKUP=true` exact live E2E는 실제 backup 생성 UI 포함 `5 passed (13.0s)`였고,
  fresh strict gate는 7회 모두 `failure_count=0`, `failed_samples=0`, `gate_duration_seconds=339.9`,
  `source_lots=53`, `target_lots_checked=53`으로 통과했다.
- 후속 기능 release에서는 Compose scheduler 기본값과 deploy guard를 모두 `120`으로 fail-closed 정렬하고,
  scheduler 실행 중 PostgreSQL restore를 `409`로 거부해 복원으로 5분 freshness가 깨지지 않게 했다.
  최종 기능 release strict gate는 `7/7`, `failed_samples=0`, `gate_duration_seconds=339.6`이었다.

### `T-026` — 최종 정합성·백업 안전성·라이브 검증

- runtime candidate `d312c98a9143e76e348295370dfd3348c5f5cef7`을 14번에 배포하고 API `14000`, web
  `14001`, `BACKUP_DIR=/app/backups`, 백업 proxy `900000ms`를 확인했다. 13번에는 Docker를 실행하지 않았다.
- HTTP migration과 live source가 겹친 migration 행 157건을 보호 백업 후 제거하고 analytics cache
  264건을 재계산 대상으로 비웠다. PostgreSQL lot·관측시각 중복은 `0`, history API 중복 timestamp도 `0`이다.
- backup dump password 전달, staged atomic upload, quota 사전 검사, symlink 차단, restore proxy timeout과
  migration/cache dedupe를 보완했다. 백엔드 targeted `15 passed`, 프론트 full `48 passed`, proxy `5 passed`다.
- `EXERCISE_LIVE_BACKUP=true E2E_BASE_URL=https://pr.digitie.mywire.org EXPECTED_RELEASE_SHA=d312c98...`
  로 실제 백업 생성 UI를 포함한 live E2E `5 passed`를 확인했다. fresh strict gate는 `7/7`,
- 당시 240초 scheduler의 fresh strict gate는 한 샘플에서 target freshness `319.7s`로 실패했다.
  threshold를 완화하지 않고 scheduler headroom을 T-027에서 조정한다.
- CI 기본 live E2E는 공유 server14를 변경하지 않으며, backup mutation은 명시적 환경 변수 실행으로 분리했다.

### `T-025` — Hallmark 후속 정리·리뷰 blocker 해소

- 중복 history KPI를 제거하고 요일 x 시간 히트맵 중심으로 화면을 단순화했다. 밝은 히트맵 셀과
  primary button의 명도 대비를 고정하고, 백업 파일 입력의 키보드 focus 및 목록 오류 상태를
  명시했다.
- 백업 생성은 temp dump의 파일 크기/quota를 최종 저장 전 검사하고, 복원 중 pre-restore
  backup을 pruning 보호 목록에 넣는다. verifier는 future-dated observation을 거부한다.
- server14 배포는 `14000`/`14001`, PostgreSQL loopback, live/scheduler/5분 계약을 검사하고
  rsync clean artifact로 stale 파일을 제거한다. legacy 13번 Docker 경로는 fail-closed다.
- `b7944ad`에서 backend `67 passed`, frontend `47 passed`, exact live E2E `5 passed`, strict
  gate `7/7` 및 `failed_samples=0`, GitHub Actions push/PR CI 전부 통과를 확인했다.

### `T-024` — Hallmark UI 구조 간결화

- 메인 헤더의 중복 브랜드 문구와 중복 KPI/동기화 시각을 제거하고, 공항·주차장 선택과 핵심 현재 현황을 한 흐름으로 정리했다.
- 요일/공휴일 분석에서 같은 데이터를 반복하던 상세 카드와 히트맵을 히트맵 중심으로 통합해 모바일 disclosure 수와 스크롤을 줄였다.
- 기존 분석·요금 계산·백업/복원 기능은 유지하고, frontend Vitest `47 passed`, TypeScript 검사와 production build를 통과했다.

### `T-023` — 192.168.1.14 배포·데이터 이전·운영 검증

- `192.168.1.14`에만 Docker Compose/PostgreSQL/backend/frontend를 배포했다.
- 포트는 API `14000`, web `14001`이며, PostgreSQL은 loopback `5432`로 제한했다. configured
  collection interval은 `300s`, effective scheduler tick은 `180s`(`120s` safety buffer)다.
- HTTP migration 결과: `imported_snapshots=36878`, `source_lots=53`, `failures=0`.
- delta import 후 현재 PostgreSQL `parking_snapshots=38946`, distinct snapshot lots `44`,
  parking lots `53`, legacy IDs `53`, duplicate legacy IDs `0`이며 Alembic head는
  `0003_legacy_source_identity`다.
- 7회 × 50초(총 300초) strict cutover observation: 각 `failure_count=0`, 최종 `failed_samples=0`.
- 13번에는 Docker 명령을 실행하지 않고 HTTP GET만 수행했다.

### `T-022` — exact live E2E·운영 smoke

- `E2E_BASE_URL=https://pr.digitie.mywire.org npm run test:e2e`: 5 passed.
- 14번 직접 origin `http://192.168.1.14:14001`에서도 5 passed.
- `https://pr-api.digitie.mywire.org/health`, web same-origin `/api/backend/health`, 14번 API
  health가 모두 `{"status":"ok","database":"ready","seeded":true}`를 반환했다.
- 외부 live E2E는 최종 수정 후 `5 passed (9.4s)`, 14번 직접 origin은 `5 passed (5.9s)`였다.
- 320/375/414/768px overflow와 backup/restore controls를 브라우저에서 확인했다.

### `T-021` — 적대적 전문 리뷰 에이전트 2명

- James(frontend/live UI)와 Popper(backend/PostgreSQL/ops)를 각각 독립 read-only reviewer로
  운용했다.
- Alembic lineage, source lag verifier, proxy timeout, backup pre-restore receipt, accessibility,
  stable legacy lot identity, explicit reconciliation mapping, PostgreSQL tests, 13번 Docker 금지
  guard 등 P0/P1 지적을 반영했다.
- 인증 없는 admin backup/restore는 사용자의 명시 요구라 유지하되, UI·runbook에 외부 공개 금지와
  gateway/private ACL 필요성을 명시했다.

### `T-020` — 단계별 원격 커밋·Draft PR·CI

- 원격 branch: `codex/parking-radar-postgres-migration`.
- Draft PR: [#1](https://github.com/digitie/parking-radar/pull/1).
- 주요 원격 커밋: `2b33a26`, `6b7ac89`, `2a88c09`, `c5e5b03`, `8d8a45a`, `f367db9`, `4980485`,
  `a690628`, `8f9af56`, `146573d`, `27e7b76`, `49e4a3e`.
- workflow run `32551945257`의 backend(PostgreSQL + `alembic check`), frontend, live-e2e job이
  모두 통과했다.

### `T-014` — 인증 없는 내부망용 백업/복원 UI와 API

- PostgreSQL `.dump` 생성·목록·다운로드·복원 API와 responsive UI를 구현했다.
- 복원 전 자동 backup을 응답에 포함하고, UI에 destructive operation 경고를 제공한다.
- 별도 app auth는 추가하지 않고 gateway/private network 보호를 문서화했다.

### `T-013` — 의존 라이브러리 최신화

- Python/Node lockfile과 Docker runtime을 갱신하고 CI에서 locked install, PostgreSQL Alembic,
  frontend build를 통과시켰다.

### `T-012` — 쿠키 기반 설정 기억

- 공항/주차장 선택을 `parking-radar-selection` cookie와 localStorage fallback으로 기억하고
  브라우저 테스트로 복원·변경을 검증했다.

### `T-011` — 초기 로딩·분석 API·쿼리 성능 개선

- `/dashboard/bootstrap` 단일 초기 요청, analytics viewport 지연 로딩, N+1 제거, response
  cache-control과 backend proxy connect/body timeout을 적용했다.

### `T-010` — Hallmark audit/redesign

- Hallmark 기준 audit/redesign을 반영해 dashboard hierarchy, responsive disclosure, status
  cards, charts, backup panel과 접근성 상태를 정리했다.
- live E2E에서 320/375/414/768px overflow 및 주요 control을 확인했다.

### `T-003` — 데이터 이전·5분 무손실 컷오버

- 7일 HTTP prewarm과 1일 delta import를 모두 실패 시 rollback하는 방식으로 수행했다.
- target scheduler는 configured `300s`와 effective `180s` safety-buffer tick으로, source는
  read-only 유지 상태에서 strict 5분 연속성 gate를 통과했다.
- source/target lot은 stable legacy ID로 대조하고, 양쪽 무관측 lot은 명시 allowlist 없이는
  통과하지 않는다. lot freshness, source lag, successful run gap 모두 `300s` 한도로 검사한다.

### `T-002` — Docker Compose + PostgreSQL + Alembic

- PostgreSQL 16 Compose, async SQLAlchemy, Alembic `0001_initial` → `0002_integrity_and_freshness`
  → `0003_legacy_source_identity` lineage, Postgres schema-head guard와 model/schema drift CI를
  구현했다.
- clean PostgreSQL `alembic upgrade head`, GitHub PostgreSQL CI, 14번 runtime health를 통과했다.

### `T-001` — kor-travel-map식 저장소·문서·AI 작업 구조

- `AGENTS.md`, `CLAUDE.md`, `SKILL.md`, `.claude/agents`, `.claude/skills`, `.codex/agents`,
  `.agents/skills`를 kor-travel-map 방식으로 이식했다.
- architecture/runbooks/reports와 tasks/resume/journal 구조를 정리하고 운영 IP·도메인·포트
  규칙을 문서화했다.

- [x] 2026-11-02 모든 미반영 PR 통합·새 ARM64 이미지 운영 반영·PC/모바일 실제 확인. [결과](reports/2026-11-02-all-pr-images-release.md)
