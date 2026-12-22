# tasks.md 보관본(2026-11-30 정리 직전)

> 2026-11-30 `docs/tasks.md` 정리 직전 원문이다. `docs/audits/`에서 열리도록 본문 상대 링크 앞에 `../`만 붙였다(링크 경로만 보정, 나머지는 원문 그대로). 판정 목록은 [tasks-done.md](../tasks-done.md) "2026-11-30 — tasks.md 정리", 현재 원장은 [tasks.md](../tasks.md).

---

## 2026-11-30 — 배포 전후 Forest pause·drain·restore 스크립트(T-DEPLOY-02)

- [ ] **T-DEPLOY-02-FIRST-USE / P2** — 다음 Odroid 배포에서 배포 담당이 `scripts/dagster-forest-quiesce.py`의
  snapshot→pause→drain→apply-core-candidate→restore를 처음 실제로 쓰고 결과(멈춘 개수, drain 시간, restore 뒤 `status`)를
  기록한다. 2026-11-30에는 운영에서 읽기 전용 `status`만 확인했다(Forest schedule 17·sensor 6, 모두 명시 RUNNING).
- [ ] **T-DEPLOY-03** — code-server 정본 포트 14005→12306 정리(옛 T-DEPLOY-02 후반). Manager의 odroid override 소비 확인 뒤 한다.

## 2026-11-29 — fuel-stations export 느린 요청(FUEL-STATIONS-EXPORT-SLOW)

- [ ] **FUEL-STATIONS-EXPORT-SLOW / P2** — ea1c871d 배포 이후 backend `slow_request` 342건 중 285건이 `/service/exports/fuel-stations`다
  (`slow_request` 285건, 2026-11-28 09:44~11-29 23:25 UTC: 최소 1.08·중앙 2.72·p90 4.62·최대 11.8초, UTC 20시대 25건처럼 몰린다).
  조사(2026-11-30, 운영 로그 읽기 전용, 같은 경로 전체 요청 n=342 — `slow_request`+`export_request`): 최소 0.68·중앙 2.74·p90 4.58·
  최대 11.8초, 중앙 SQL 0.86·CPU 0.78초. 매시 1건 + 하루 몇 차례(약 8번) 24쪽 연속(쪽당 500행 약 1.7MB, `raw` 포함), 한 차례 약 1분
  (24 × 2.7초 추정). 화면 문제가 아니라 배치 소비로 보인다 — 소비자가 Map이라는 것은 요청 모양에서의 추정이다.
  휴게소·고속도로 사고 export 중앙 0.51·0.52초.
  - [x] export 전용 `slow_request` 임계 `SLOW_EXPORT_THRESHOLD_MS`(기본 5000) — PR EXPORT-SLOW-THRESHOLD. 1~5초는 `export_request`로 본다.
  - [ ] Map 쪽: 응답 `collection`(마지막 성공·세대)이 바뀔 때만 전수를 받는다(유가 수집 하루 약 3회 대 전수 약 8회 — 수집 시각
    대조는 미확인). Map 저장소 작업이며 이 저장소 계약은 바꾸지 않는다.
  - [ ] (선택) 쪽 ETag/304. 가격이 수집 밖(refresh)에서도 바뀌므로 기준 설계가 먼저다.

## 2026-11-28 — 주변 유가 MCP UI 운영 수용

- [ ] **FUEL-MCP-APPS-UI-VERIFY** — 개인 플러그인 UI 게시·기존 공개 범위 유지, 별도 새 API 이미지 뒤 native 목록/리소스와 fuel web 이미지 뒤 공유 상세를 확인한다. Android/iOS 마이현대의 실제 위치 수신은 실기기 후속이다. [구현 경계](../reports/2026-11-28-fuel-mcp-app-ui.md).

## 2026-11-27 — 휴게소 먹거리(REST-AREA-FOOD)

- [ ] **REST-AREA-FOOD-DEPLOY / P1** — odroid 배포(migration `0051`) 뒤 `rest_area_food_collection_job`을 한 번 수동 실행하고
  `GET /v1/service/exports/rest-area-food`가 200·표준 코드 약 585행·메뉴 약 7,291행인지 확인. Map 소비 PR 머지·배포는 그다음이다.
  그 뒤에만 `app/deploy/export_smoke.py` T1_ROUTES에 `/rest-area-food`를 넣는다(첫 성공 전에는 EXPORT_NO_HISTORY 503으로 smoke가 실패).

## 2026-11-26 — 유가 통계 장기 추이(FUEL-HISTORY-20261126)

- [x] **FUEL-HISTORY / P1** — 수집 완료 시 일별 지역 통계를 좁은 표(`fuel_statistics_history`, 0049)에 같은 transaction으로 저장·영구 보존,
  `GET /v1/forest/fuel/statistics/history`(일·주·월·auto, 유종당 400점, ETag), 관리 `/fuel/statistics` 기간 30일·90일·1년·전체.
  시군구 통계 페이지 2~3초는 0050 인덱스로 공개일 항목만 읽게 했다([유가 통계](../fuel-statistics.md#장기-추이)).
- [x] **FUEL-HISTORY-P2 / P2** — PR #300 보류 P2 정리(2026-11-27): 주·월 툴팁에 기록 범위·일수(James#6), 장기 추이 표 60행 쪽 나눔
  (James#12, 표준 `OffsetPager`·터치 44px), 동시 상한(Popper#10: backend 줄별 공개 6·내부 2 + 12307 BFF·직접 합계 4, 12301 2, 429 + Retry-After 2
  problem+json, probe 확장), 0047·0050 오프라인 `--sql`(Popper#9, transaction 밖 DROP/CREATE CONCURRENTLY, PG 시험), 휴게소 1억 이상
  가격이 공개를 막던 문제(Popper#3, 수집 저장 경계·통계에서 저장할 수 없는 값만 빼고 경고).
- [ ] **FUEL-HISTORY-P2-VERIFY / P2** — (2026-11-28 공개 GET: 이력 API 200·ETag·CORS 노출 헤더 통과. 남은 것은 운영 로그 zone 횟수) 배포(fuel gateway 이미지 재빌드, 12301 재생성) 뒤 `curl -sI 'https://fuel-api.../v1/forest/fuel/statistics/history?bucket=auto'`
  200과 `docker logs ... | grep -c 'limiting connections by zone "fuel_history'`가 평소 0인지 확인.
- [x] **FUEL-HISTORY-PUBLIC-UI / P3** — 2026-11-27 공개 유가 웹 `/statistics`(지역별 유가 통계): 전국·시도·시군구·고속도로(노선),
  유종, 현재 평균·최저·최고·주유소 수·최저가 주유소(공개 지도 링크)·통계 기준 시각·반영 대기·오래됨, 30일·90일·1년·전체 추이와 기간 요약,
  혼잡(429·503 Retry-After) 자동 1회·대기 후 다시 조회, 이상 최저·최고 제외, 없는 지역 안내, 1분 재사용·ETag 재검증,
  backend `statistics?include_history=false`. 지도 왼쪽 아래 "통계" 단추가 입구다([공개 유가 서비스](../design/2026-11-20-public-fuel-service.md#지역별-유가-통계-statistics)).
- [x] **FUEL-PUBLIC-MAP-RETRY-E2E / P2** — 2026-11-27 해결. 제품 배치 회귀가 아니라 시험 격리 문제였다: 외부 요청을 모두 막아
  VWorld 키로 빌드한 서버에서는 지도 첫 idle 뒤 "지도 타일 오류" 알림이 요약 위 줄(34.5px)에 생겨 재조회 전후 측정 사이에 요약을 밀었다
  (키 없이 빌드하면 "지도 키 없음"이 처음부터 있어 통과). `e2e/public-fuel-isolation.ts`가 타일만 성공 이미지로 채운다. 부하 중
  public-fuel-ui2 "가격 아이콘 하나"의 34.5px도 같은 원인이었고, 공개 지도 알림의 없는 "· 목록 보기" 안내를 지웠다
  ([testing.md](../runbooks/testing.md#공개-유가-격리-e2e-e2e_public_fueltrue)).
- [x] **FUEL-PUBLIC-MAP-PRODUCT-LINK / P2** — 2026-11-27 통계 화면 "지도에서 보기"(그 가격의 유종)·"유가 지도"(링크가 정했거나 고른 유종)가
  그 유종으로 지도를 연다(`/?product=`). 저장한 유종 선택은 덮어쓰지 않고(트리거 "링크" 표시·"저장한 유종으로 보기"), 지도에서 유종을 고르면
  저장하고 주소의 `product`를 지운다([공개 유가 서비스](../design/2026-11-20-public-fuel-service.md#지역별-유가-통계-statistics)).
- [ ] **FUEL-HISTORY-PUBLIC-UI-VERIFY / P2** — (2026-11-28 1440px 통과: 시군구 서울 강남구 LPG 전체 33일, "지도에서 보기"→`/?product=K015`·"통계" 표시·LPG 고정. 390px 남음) fuel web 이미지 배포 뒤 https://fuel.digitie.mywire.org/statistics 를 390·1440px에서 열어
  전국·시군구·고속도로 LPG와 1년·전체 추이가 보이는지, 지도 아이콘·"지도에서 보기"가 지도로 돌아가는지(통계에서 고른 유종으로 열리는지) 확인.

## 2026-11-24 — Map 호출 개선 후속(MAP-CALL-REVIEW-20261124)

- [x] **MAP-CALL-DEPLOY-HOLD / P1** — 2026-11-25 소유자 해제. Map #1542(e2e7e66)가 #1549 분류·나이 기준 혼합 흡수. 남은 것: 배포 뒤 Map 상태 job의 503 code 분류 1~2주기 확인.
- [ ] **MAP-CALL-BASELINE / P1** — 배포 뒤 odroid 운영 기준선 측정(보고서 §4.4): T1·T3 첫·warm 지연, places `proxy_margin_ms`, 통계 재대조·장기 복구 시간,
  이력 재구성 `peak_rss_kib`(512MiB 한도 판단, 보고서 §9 #4).
- [ ] **MAP-CALL-OWNER / 소유자 결정** — 보고서 §9: 돌발 유예, T1 stale 200, 원본 보존 기한(디스크 고갈 P1), API 메모리 한도, Manager 협의
  (`cpu_shares`·`log_lock_waits`·디스크 경보), 유가 신선도 보호 재시도. 추가: 고속도로 창 busy를 partial로 둘지, drift 자동 경보 기준,
  이력 재구성 중 이전 캐시 30초 초과 제공.
- [ ] **MAP-CALL-FOLLOWUPS / P2** — 2026-11-25 처리: ADR-016 artifact identity를 본문 코드 지문으로(#294, code-server `RELEASE_SHA`
  빌드 전달 필요성 해소), CI에서 nginx `-t`·stub 시험과 12307 places 버퍼·동시 상한(#293), 이력 full rebuild 결과의 증분 기준 채택(#295).
  `X-Limit-Applied`(places 200에 backend가 적용 limit을 붙이고 12307 CORS로 노출)는 2026-11-25 처리.
  Manager v2 `post-deploy-warm.sh` 자동 호출(kor-travel-docker-manager#651, 소유자 결정: 일정 복원 전 자동 실행 기본)과 Common
  `openapi-exceptions.yaml` airport 항목 정정(kor-travel-common#92)도 2026-11-25 처리.
  **남은 것**:   공개 places per-client 제한 — **운영 확인 선행(코드 보류)**. 2026-11-25 조사: HAProxy 설정은 버전 관리되지 않는다
  (OPNsense, Manager `prod-deployment.md` §9.4 "저장소 밖"). 근거는 관측 peer `192.168.1.1`(`fuel-mcp.md`)과 Manager 문서의
  "weather web은 HAProxy XFF strip+append 전제" 한 줄뿐이다. 운영자 확인(읽기 전용): ① OPNsense `/usr/local/etc/haproxy.conf`에서
  `forest-api.`·`fuel-api.` frontend/backend의 `mode http`, `option forwardfor`, XFF 제거(`http-request del-header X-Forwarded-For`
  또는 set-header), `send-proxy` 유무를 `grep -nE 'forwardfor|send-proxy|X-Forwarded-For|^\s*mode'`로 확인; ② odroid gateway access log의
  peer 분포(`docker logs --since 24h <gateway> | awk '{print $2}' | sort | uniq -c`)가 `192.168.1.1`·`127.0.0.1`·n150뿐인지;
  ③ `192.168.1.1`에서 XFF 없이 오는 트래픽(NAT reflection 등)이 없는지(`tcpdump -A 'tcp dst port 12307'`로 XFF 존재 확인).
  셋 다 확인되면 `set_real_ip_from 192.168.1.1/32; real_ip_header X-Forwarded-For; real_ip_recursive off;`(HAProxy가 붙인 마지막 값)와
  모바일 NAT를 감안한 넉넉한 IP별 `limit_conn`을 places location **안에만** 두고 gateway-probe에 XFF 위조·다른 peer 시험을 더한다.
  server 단위에 두면 `$remote_addr`가 모든 location에서 바뀌어 `/mcp`(`192.168.1.1/32` 허용)·export allow-list가 깨진다.
  12307의 공개 지도 BFF 몫(127.0.0.1)은 fuel-web BFF가 브라우저 주소를 넘기지 않으므로 IP별로 나누려면 BFF도 바꿔야 한다.
  [journal](../journal.md) 2026-11-25.

## 2026-11-24 — 수집 실패 감사 후속

- [ ] **DASHBOARD-STATS-OFFLOAD-20261124 / P1** — 수집 직후 대시보드 통계 504(갱신 유예 사전집계·계산 thread·특수일 보관). **남은 것**: backend 배포 뒤
  odroid에서 ICN·GMP·소형 공항 `/v1/dashboard/analytics`를 15~30초 간격으로 수집 주기 3회 이상 호출해 p95·504와 `X-Analytics-Source`(backend 직접 요청에서만
  보인다 — 공개 프록시는 넘기지 않는다)를 Dagster 갱신 시각과
  대조(평일·주말 각 1회). 로컬 0.25 CPU 벤치는 운영(ICN 25~30초)보다 약 3배 관대하므로 운영 측정 전에는 목표 달성을 선언하지 않는다.
  남은 P2: 단독 timeseries route의 계산 thread화, `X-Analytics-Source`의 memo 구분. (화면의 사전집계 시각 표시는 ANALYTICS-BASIS-TIME-20261124로 반영.)
- [ ] **PARKING-HISTORY-INCREMENTAL-20261124 / P1** — 30일 주차 이력 읽기 캐시를 증분 갱신(새 행이 닿은 키만, 날짜 조각·gzip 조각 재사용)으로 바꿨다.
  코드 머지됨(로컬 0.25 CPU: 갱신 66~104초 → 0.4~1.1초, 다른 공항 p95 6.8~9.1 → 0.42초). **남은 것**: backend 배포 뒤 odroid 로그의
  `parking_history_rebuild` `mode=incremental` 시간과 수집 직후 ICN·GMP p95·504 운영 측정. 공개 전체 이력이 br 대신 gzip(약 1.7배 크기)인 것 소유자 확인.
  [journal](../journal.md) 2026-11-24.
- [ ] **ANALYTICS-REFRESH-ALERT-20261124 / P2** — 공항 job의 사전집계 갱신이 연속 실패(`cache_refresh_failed`)하거나 lock 경합으로 건너뛰면(경고 로그) 경보.
  40분을 넘기면 대시보드가 다시 원본 계산(운영 25~30초)으로 떨어진다. 코드 머지됨(미반영 적재 15분 → 공항 run 태그·metadata·로그, 관리 화면 홈 경보,
  providers `airport_analytics_cache.alerting`; run은 SUCCESS). **남은 것**: 배포 뒤 확인, Manager 경보 규칙(태그 또는 providers 필드를 읽기)은
  소유자·Manager 후속. [journal](../journal.md) 2026-11-24.
- [ ] **HISTORY-DOUBLE-GZIP-20261124 / P1** — 전체 이력 프록시 이중 gzip 수정(pages API가 backend 압축 본문을 그대로 넘김). **남은 것**: frontend 배포 뒤
  운영에서 `curl -H 'Accept-Encoding: br, gzip' .../api/backend/v1/parking/history?days=30`이 한 겹 압축(PARKING-HISTORY-INCREMENTAL 뒤로는 `content-encoding: gzip`, br 2.7MB의 약 1.7배 추정)이고,
  `E2E_BASE_URL=<공개 URL> npx playwright test e2e/full-history-encoding.spec.ts e2e/live-dashboard.spec.ts`가 통과(전체 이력 3초 포함)하는지 확인.
- [ ] **ISOLATION-FOLLOWUP-20261124 / P1** — #263 사후 리뷰 후속(격리 상태 표시 일관화, 일시적 파싱 오류 재조회, 주차 넘김 식별자 기준).
  **남은 것**: 배포 뒤 관리 화면에서 격리만 있는 공항·고속도로가 "부분 성공(격리 N건)"으로 보이는지, 같은 주차장이 계속 격리되는지 확인.
  [journal](../journal.md) 2026-11-24.

- [ ] **COLLECTION-PARTIAL-20261124 / P1** — 고속도로·공항 수집의 무효 행 격리·부분 성공, 결정적 파싱 오류 재호출 제거(감사 §2.5 P1 #4·P2).
  코드 머지됨. **남은 것**: Codex 배포 뒤 운영 수용(격리 건수 metadata, 실패율). [journal](../journal.md) 2026-11-24.

- [ ] **POSTMERGE-REVIEW-20261124 / P1** — #262·#260 사후 리뷰 P1 수정(KAC 429 뒤 요금 호출 중단, 공개 인천 조회 대기 상한, 키 전체·장애
  실패를 대상 지수 대기에서 제외). #260 P1-3은 소유자 결정(2026-11-24: 호출 전량 실패 = 건수와 무관하게 FAILURE)으로
  ALL-FAILED-IS-FAILURE-20261124에서 반영.
  [journal](../journal.md) 2026-11-24.

- [ ] **INCIDENT-EMPTY-SET-20261124 / P0** — 돌발 0건(완결 증거 포함)을 성공으로 받지 않고 export는 503. **남은 것**: 배포 뒤
  Map `forest_state_highway_incidents`에서 0건 집합 교체가 사라졌는지, 0건 응답이 얼마나 자주 오는지(`empty incident set after one re-fetch` 실패 수)
  확인 — 잦으면 KREX 측 원인(python-krex-api)으로 넘긴다. [journal](../journal.md) 2026-11-24.

- [ ] **BUS-REF-PARTIAL-20261124 / P1** — 좌표 보강(VWorld·카카오)의 일부 호출 실패를 부분 성공으로, VWorld 수집이 실패 대상 하나에
  멈추지 않게, 실패 대상 지수 대기, 철도 주소 첫 줄 검색(감사 2026-11-23 §2.2 bus_reference). **남은 것**: 배포 뒤 운영에서
  bus_reference run SUCCESS·export 준비 실행, 철도역 1096 영수증 성공 수용. (2026-11-24부터 그날 호출이 그 대상 하나뿐이고 실패하면
  run은 FAILURE다 — ALL-FAILED-IS-FAILURE-20261124.) [journal](../journal.md) 2026-11-24.

- [ ] **DAGSTER-RUNTIME-PRIORITY-20261124 / P1** — 5분 job 실행 상한 주기 비례(공항 1,800·고속도로 1,200초, run 시작 기준 deadline),
  `dagster/priority`(실시간 10·유가 5·나머지 0), 고속도로 성공 예약을 tick 시각 기준으로. **남은 것**: 배포 뒤 odroid에서 고속도로 `skipped` run 수(이전 14일 498)와 실효 주기(이전 약 9분)를
  다시 재고, 공항·고속도로 run이 새 상한에 걸려 끊기는 일이 없는지(`max_runtime` 실패) 1주 확인. [journal](../journal.md) 2026-11-24.

- [ ] **COLLECTION-STATE-LOCK-20261124 / P0** — 0045 문장 trigger가 만든 상태 행 쓰기의 전역 직렬화를 0048로 제거(상태 표는
  캐시가 내용 digest로 본다). **남은 것**: 배포(migrate one-shot이 0048 적용) 뒤 odroid PostgreSQL 로그·Dagster에서
  `UPDATE forest_collection_states`와 `kt_places_revision` 문맥의 lock timeout이 0건인지 1주 확인. [journal](../journal.md) 2026-11-24.

- [ ] **PARKING-ARCHIVE-SCHEDULE-20261124 / 배포 뒤 확인** — 소유자 결정(2026-11-24)으로 보관 **적재만** 주 1회(월 05:10 KST) 자동,
  정리·원본 삭제는 수동. [parking-retention](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/architecture/parking-retention.md) "1단계 의도와 주 1회 자동 적재". **남은 것**: 배포 뒤
  첫 월요일 run의 `stop_reason`·`batches`·`max_batch_seconds`·`oldest_pending_at`(밀린 분량을 몇 주에 따라잡는지)과 그 시간 공항 run
  지연·관측 공백 확인. 배치(하루치)가 평균 약 34초를 넘거나 매주 부분 완료면 주기(매일)나 미보관 탐색 시작점 watermark(탐색 비용이
  보관 이력에 비례)를 정한다. 후속(소유자·Manager):
  `blocked` 경보 규칙(주 1회 schedule은 `schedule_no_success`가 하루 뒤 풀림)과 해소 절차(후속 수용 목록 4), 원본 정리 자동화.

## 2026-11-23 — 공개 유가 places 504 후속

- [ ] **COLLECTION-AUDIT-20261123 §2.5 P2(krairport 429·prune 가시화)** — 배포 뒤 수용: (1) KAC 429가 나면 quota 상태
  `airport_kac_quota.last_error`가 `HTTP 429: Retry-After Ns`이고 그 시각 전에는 KAC를 부르지 않는지, (2) 유가·휴게소 유가 run 결과
  metadata에 `fuel_statistics_cleanup`·`fuel_statistics_pruned_rows`가 실리는지, 실패 시 관리자 실행 상세의 경고 안내. [journal](../journal.md) 2026-11-24.

- [ ] **FUEL-RETRY-20261123 / P1** — 유가 수집 실패(11-11~23 정기 run 36건 중 15건)의 두 원인 수정과 자동 재시도. 오피넷 CDP
  `Invalid InterceptionId`는 python-opinet-api에서 고치고 핀을 올렸고, 상태 claim `lock_timeout`은 고속도로 성공 표시를 commit 직전으로
  옮겼다. 유가·휴게소 유가 op에 일시 오류 한정 RetryPolicy, 관리자 재시도 태그는 실패 직후에만 예약을 앞당긴다. **남은 것**: 배포 뒤
  운영에서 (1) 유가 run이 `resource policy failed` 없이 끝나는지(남으면 실패 문장의 `reason=`), (2) PostgreSQL 로그의
  `reference_export_input_revisions` lock timeout이 사라지는지, (3) 재시도 run이 체크포인트에서 이어 하는지 수용. [journal](../journal.md) 2026-11-23.

- [ ] **FUEL-PRUNE-BACKLOG-20261123 / P2** — `prune_fuel_statistics`(15초·2,000행 배치)가 오피넷 세대 생성(세대당 약 3만 행)을 못 따라가
  운영 `fuel_statistics_points`에 지난 세대 54개(1.56M 행, 461 MB)가 남았다(2026-11-23 읽기 전용 측정). 원인: 키 2,000개를 다시 보내는
  `(4열) IN ((...), ...)` DELETE의 계획만 3.2초(ARM)라 첫 배치가 15초 예산을 거의 다 써 수집마다 1배치만 지웠다(pg_stat_statements:
  11-17 이후 오피넷 정리 SELECT·DELETE가 수집마다 1회씩). 수정 PR: 후보 선택+삭제 한 문장(하위 질의 IN, 계획 88 ms), 5,000행 배치,
  수집당 60초 예산, 일회 따라잡기 `scripts/prune-fuel-statistics.py`. **남은 것**: 배포 뒤 운영에서 세대 수가 1(공개 세대)로 줄어드는지
  수용. [유가 통계](../fuel-statistics.md) "이전 세대 정리".

- [ ] **ADMIN-EXPANDED-ANCHOR-20261123 / P2** — 관리 지도 명시 확장 중 필터의 시간표·비교 anchor(`/rail`·`/rail/metro`·`/bus/express`·
  `/ferry`)를 누르면 대상이 고정 작업면 뒤에 깔리고 스크롤되지 않는다(`html{overflow:hidden}`, 공용 셸 #220 이후 main 스크롤 없음).
  e2e `map-workspace.spec.ts` "확장 지도에서도 시간표·비교와 native anchor 왕복" 4건이 이것으로 실패한다. anchor가 확장을 접을지,
  확장 안에서 보일지 정한 뒤 고친다. text200 확장 1건은 n150 VWorld 자리표시자 키의 타일 오류 경보 때문(환경)이다.

## 2026-11-17 — 공통화 재조사 계획 포인터

- [ ] **COMMON-PLAN-20261117 / P2** — kor-travel-common의 공통화 재조사 계획(`docs/plan/commonization-plan-2026-11-17.md`) 가운데 Forest가 실행하는 task를 추적한다. 선행 없음: Common `T-437`(`components/ui/*` 순수 재수출 shim 13개를 공통 경로 직접 import로, 릴리스 불필요), `T-434`(관리자 프론트 `lib/navigation.ts`의 판정 본체를 공통 `sanitizeLocalPath` 호출로 바꾸는 중복 제거. `%20`이 든 경로처럼 결과가 달라지는 입력이 있어 받아들일지 먼저 정한다), `T-482b`(job별 인프라 재시도 sensor 3개를 다중 job sensor 1개로. 합친 sensor는 tick당 RunRequest 하나, 급하지 않다). Common 작업 뒤: `T-436`(guard 호출 SHA를 Common이 지정한 채택 커밋으로, `T-024` 뒤), `T-435`(선택형 패키지 `@kor-travel/admin-kit` 채택, `T-221` 뒤), `T-482a`(로컬 수집 결과 tag 함수를 공통 구현으로, `T-313` 뒤, 급하지 않다). Common `T-025`(ui·tokens patch 릴리스) 전에 `T-436`이 병합되지 않으면 그날 ui·tokens를 재vendor해야 한다(Common은 릴리스 전에 이 팀의 확인을 받는다). `T-435`은 새 guard를 쓰고 있으면 첫 단계로 호출 SHA를 Common이 지정한 admin-kit 채택 커밋으로 올리고 ui·tokens를 재vendor한다. 범위·수용 기준·되돌리기는 Common `docs/tasks/`의 상세 파일이 정본이며 여기 복제하지 않는다. 시점은 Forest 유지 팀이 정한다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P2** — 공통화 항목은 아니다. 조사 중 백엔드 보안 헤더의 HSTS 발급 조건이 PinVi가 #344에서 정한 방식과 다르다는 것을 봤다. Forest 유지 팀이 점검한다(Common 계획 §3.2 K-25).

## 2026-11-18 — 읽기 성능 구현·운영 수용

- [ ] **T-READ-TRN-01** — 요청 시간·SQL 수/시간·프로세스 CPU와 안전한 route template 로그/Server-Timing 구현. draft 검증 중. [증거](../reports/2026-11-18-read-performance.md).
- [ ] **T-READ-TRN-02** — 다중 종류 조회 SQL 26→6·CPU 697→166ms와 본문 동등성 확인. 기존 저장 데이터 API 1초 backlog와 통합하며 운영 수용 대기.
- [ ] **T-READ-TRN-03** — payload 조회 전 304와 0043 입력별 transactional revision 구현. 무관 DB commit 뒤 fingerprint 0, head/source 변경 뒤 1→0. 합성 42.5ms·페이지 읽기 0. 새 exact CI와 운영 300ms 검증 대기.
- [ ] **T-READ-TRN-04** — 합성 52만 행 재구성 간섭 측정. 운영 p95 2배 조건의 확인 전에는 구조를 변경하지 않는다. 부모의 bounded 관측·배포 순서 대기.

## 2026-11-17 — 읽기 성능 계획(세 서비스 공통)

- [ ] **T-READ-PLAN-20261117** — Map 저장소의 [읽기 성능 계획](https://github.com/digitie/kor-travel-map/blob/main/docs/reports/2026-11-17-read-performance-plan.md) §8(단계 순 작업 목록)이 forest 쪽 요청 `T-READ-TRN-01`~`04`(요청 시간·SQL 문장 수 기록, `features/places`의 왕복 축소, 참조 export의 싼 조건부 응답, 주차 이력 캐시 재구성을 읽기 프로세스 밖으로)의 정본이다. PinVi는 교통을 Map `/v1/service/forest/*`(Map Valkey)로만 읽으므로 이 저장소의 읽기 소비자는 관리·주차 화면과 Map 적재(`/v1/service/exports/*`)다. 계획이 적은 forest 수치는 기존 보고서의 인용이고 다시 재지 않았다. 계획은 이 저장소의 기존 작업(`T-READ-MAX-01`~`03`, 2026-11-08 대량 유가 지도)을 정본으로 보고 그 위에 얹는다 — `T-READ-TRN-02`는 여러 종류를 함께 받는 요청으로 좁혔고 저장 데이터 API 1초 목표 backlog와 한 작업으로 합친다. 착수할 때 항목마다 이 원장에 개별 task로 옮긴다. Map PR이 머지되기 전에는 Map 브랜치 `docs/read-performance-plan-20261117`에서 읽는다.

## 2026-11-15 — Dagster 운영 수용 후속

- [ ] **DAGSTER-CONSOLE-RUNTIME-20261115** — 별도 배포 담당이 머지 소스로 이미지 적용 뒤 상세·경고 표시와 권한/상태별 실제 액션을 수용한다. 모의 요청·읽기 전용 schema 검증을 실제 액션 성공으로 소급하지 않는다. 공식 터미널 첨부 부재와 원천별 신선도는 별도 확인한다.

## 2026-11-15 — 수집 신뢰성 후속

- [ ] **COLLECTOR-RELIABILITY-RUNTIME-20261115** — 배포 담당이 새 SDK·소스 이미지 적용 뒤 정규 고속도로 수집과 관리자 상세를 실제 수용한다. 공식 터미널 첨부 metadata 부재는 별도 공급자 규격 과제로 보존한다. 이 작업은 테스트·머지 범위다.

## 2026-11-13 — 신고된 운영 회귀 마감

- T-REPORTED-REGRESSIONS-DEPLOY-20261113은 11월13일 당시 PR196 머지·신규 API/CS/관리자·정규44개 수집2회·DB/API/실제 PC/모바일 날짜와 유가 Top10·원20/Manager/실제 부모종료까지 수용해 [완료 목록](../tasks-done.md)으로 옮겼다. 기존 실패·미제공 자료·항공편 오류는 보존한다. [근거](../reports/2026-11-13-reported-runtime-regressions.md).
- [ ] **T-PARKING-MOBILE-AXIS-20261113** — 11월13일 최신 날짜 복구 후 별도 실제 터치375 문맥에서 차트 shell1180px/자체 scrollLeft0을 관측했다. 이후 화면 변경에서 해결됐는지는 별도 확인한다. 문서 overflow0과 구분해 조상 폭·축/컨트롤 가시성·스크롤을 보정한다. 원문은 Git 밖 `live-fixed-parking-mobile-detail/results.json`이며 새 날짜 수용을 되돌리거나 데이터 재수집하지 않는다.

## 현재 정산 — 2026-11-13 CI 최적화 main 반영과 PR191 마감

- Forest PR192는 main3ed6335, Weather PR232는 부모가 관측한 실제 머지 완료다. Forest PR194도 전체 CI 성공 뒤04:00UTC에 main `12c65b95143369032dda434b6c79c18db25cbdfc`로 실제 머지됐다. PR194 backend는1915PASS/2SKIP/54subtests,903.19초(15분03초)다. 표본·runner 상태가 달라 코드 단독 개선율로 해석하지 않는다.
- 검토·검증된 PR191 차트 frontend는03d9/9510 bytes를 그대로 보존하고 backend/admin/CI는 최신 main194와 동일하게 정상 merge했다. 충돌은 문서4개뿐이며 양쪽 기록과 완료/미완 상태를 보존했다. 기존 시험·브라우저·새 빌드·운영을 반복하지 않는다.
- 다음은 이 통합 HEAD의 공식 PR191 CI·main 머지를 Root가 마감한다. PR194 성공을 PR191 최종 HEAD 성공으로 소급하지 않는다. 공식 workflow는 기능 push 중복 없이 PR에서 전체 시험을 그대로 실행한다.

## 현재 정산 — 2026-11-13 PR192 머지와 PR191 마감

- 상세32px/SVG16px의 PR192는 전체 CI 성공 뒤 main `3ed6335dbbcf4fab8e000be3691a40ad32640c83`로 실제 머지됐다. 아래192 머지 대기는 과거 이력이며 T-DETAIL-BUTTONS-MERGE는 완료다. 운영/이미지 수용으로 확대하지 않는다.
- PR191의 자정 설명창 후속9510c68은 두 독립 delta 리뷰 문제0과 집중 WSL/Docker각12·타입/lint·실제8개 경계 bbox를 정산한 뒤 정상 push했다. 최신 main 충돌은 문서4개뿐으로 양쪽 이력을 보존했다. 공개 제품은9510, backend/admin은3ed6335와 동일하다. 이미 끝난 시험·브라우저·빌드/운영을 반복하지 않는다.
- 다음은 PR191의 정확 통합 HEAD CI·main 머지를 Root가 마감한다. 원9510 push CI43359111183은 그 원 HEAD의 진행 기록으로 보존하고 새 통합 HEAD 성공으로 소급하지 않는다.

## 현재 정산 — 2026-11-13 main 공항·유가와 PR191 후속

- 공항 PR189는 main `cfefd5344532cbbdf74c5c03a641f8c5b1b887eb`, 유가 PR190은 전체 CI 성공 뒤 main `b3c9942d99065731f890376a6653bafd57a58cc3`로 실제 머지됐다. 아래 머지 대기 문구는 과거 후보 이력이며 T-FUEL30-MERGE는 완료다. 운영 배포·수집 최신화 성공을 뜻하지 않는다.
- PR191의 CI fixture/가시 툴팁 후속은 별도43038e1로 고정했다. HistoryView4/공개 전체184/Docker14와 공개 타입·변경 lint가 실제0이다. 최신 main을 정상 merge한5b28168은 양 앱 통합 guard/타입0·공개 frontend=43038/backend·admin=b3c994 diff0으로 정산했다.
- 추가 독립 P2의 자정 설명창 잘림은 중심 위치만 제한해 보정했다. 실제00:00/23:59·PC/mobile·정상/4배축8개 bbox RED→GREEN과 캡처를 확인했다. 기존 전체184/브라우저 전체를 반복하지 않으며 별도 집중 WSL/Docker각12PASS로 정산한다.
- PR192는 소스 검증·두 독립 리뷰 완료 후 CI 대기다. PR191 자체의 최종 delta 리뷰·exact CI·main 머지는 아직 부모 정산 범위다. 끝난 전체 시험/브라우저를 반복하거나 운영/build를 실행하지 않는다.

## 2026-11-13 — 주차 line 차트 후속

- [ ] **T-PARKING-LINES-MERGE-20261113** — history/daily line 전환의 부모 CI/두 독립 리뷰/머지. 6e0의 코드·양 앱 정적 검사·순차 WSL/Docker각21·1440/375 fixture를 보존한다. 22888 통합과 공통 표2곳 보정은 새 공통 guard/타입·변경 검사·WSL/Docker각2로 확인했으며 부모 우선 작업 완료 뒤 CI/리뷰/머지가 남았다. 운영 수용은 별도다. [근거](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-11-13-parking-lines.md).

## 2026-11-13 — 통합 상태 정정

## 2026-11-13 — CI 표본 생성 후속


## 2026-11-13 — 상세 버튼 우선 반영


## 2026-11-13 — 두 차트 후보의 소스 통합

- PR189의 공항 파이/히트맵·고속도로 화면 갱신과 PR190의 유가30일·전체 유종 코드를 정상 병합했다. 제품 파일 충돌0이며 문서4개에서 양쪽 이력과 미완 과제를 보존했다. 각 원 시험·리뷰는 그대로이고 조합 CI는 별도 정산한다.
- PR189/190 실제 CI·main 머지는 아직 대기다. 운영 배포·수집 검증과 주차 history/daily line 후속은 별도다. [공항](../reports/2026-11-13-airport-charts-flow.md), [유가](../reports/2026-11-13-fuel30-evilcharts.md).
- 0037 보호는 #188과 별도 WSL/Docker각6PASS 완료다. 다른0038/0039/0041/0042 downgrade 위험은 미완이며 이번 소스 통합은 downgrade/DB rollback을 실행하지 않는다.

## 2026-11-13 — 유가 차트 후속


## 2026-11-13 — main PR187 소스 반영·별도 운영 수용 gate

- [ ] **T-BUILD-ECOSYSTEM-20261113 / 소스 main 반영·실제 수용 별도** — B1~B6 후보를
  [정상 이미지 빌드 계약](../design/2026-11-13-normal-image-build.md)과 연결한다.
  - B1: Node22.23.1/npm12.0.1 metadata·selector·strict install·Make 구현.
    Common guard ref의 소스 연결은 main에 반영됐다. fresh Linux full gate의 원문 수용은 별도 빌드 담당 범위다.
  - B2: clean HEAD/tree archive·gitlink·COPY/input hash·이동/변조 차단 구현.
    실제 image build/source proof는 별도 GO 후다.
  - B3: amd64/arm64·docker/OCI·역할별 ID 검사 구현. 실제 양 architecture의
    C11 bytes·native worker/ABI·entrypoint 검증은 미실행이다.
  - B4: 공개·관리자 production runner/USER node·이미지 내부 cache 소유권을 구현했다.
    full node_modules/start 계약과 backend/CS/gateway의 기존 UID는 역할별로 보존한다.
    [ADR-017](../adr/017-web-production-runner-non-root.md). 실제 새 이미지의 기본 사용자·
    config/cache·start·로그인fixture·worker·routes·SSR/readiness 수용은 미실행, 적용 전 필수다.
  - B5: 기존 prebuilt validator 재사용·normal build 의미·원본 receipt hash 연결 구현.
    기존 handoff가 live-state 정본이며 새 build receipt는 적용 권한을 주지 않는다.
  - B6: SDK508의 기존 core/public/admin 경로 재사용. 현재 API gateway는 외부 nginx ID와
    merged-source template hash의 paired-role receipt이며 비활성 LEGACY Dagster gateway 산출물과 구분한다.
    원2리뷰·exact CI·역할별 QA/공식 인계는 미완이다.
- [ ] **T-MAP-DETAIL-ORACLE-20261113 / 소스 수정·QA 대기** — tracked shared-map-ui의
  absolute 대상은 C11 overlay wrapper다. panel bbox·제목·overflow·Escape·실제 목록 opener
  focus를 검사한다. 과거7aec geometry/focus FAIL은 보존하며 PASS로 소급하지 않는다.
- [ ] **T-DOWNGRADE-GUARDS-20261113 / P2 OPEN** — 소유자: maintainer/Codex integration.
  **목표: BEFORE ANY downgrade/DB rollback.** fuel0037 및0038/0039/0041/0042의
  destructive downgrade 빈 상태 검사와 DDL 사이 race가 열려 있다.
  기존 운영499의 동일 파일에도 있던 위험이며 이번 forward42의 새 회귀가 아니다.
  RC 격리 확인 + 배타 잠금 + 실제 두 세션 경합 시험이 모두 검증되기 전에는
  downgrade/DB rollback gate를 금지한다. FIXED 또는 DEFERRED_DONE으로 쓰지 않는다.
  이 build patch의 DDL 수정·DB 시험·downgrade 실행은0이다.
  정상 merged-source build/controller도 downgrade를 호출하지 않는다.
  기존 prebuilt revision drift 차단을 유지한다.
  [스키마 인계 계약](../design/2026-10-27-prebuilt-deploy-handoff.md).

## 2026-11-12 — 우선순위

- [ ] 유가·철도0037 downgrade 보호의 실행 검증. source PR188/e88f5b73는 main 반영됐고 코드·회귀 시험 작성과 두 독립 정적 리뷰는 완료했다. 빌드·시험 실행은 사용자 지시로 외부에서 수행한다. Alembic 버전/부분 DDL rollback·빈 검사 이후 writer 경합의 별도 실행 검증은 미완이다.
- [ ] 유가 통계0037 downgrade 경합은 위 T-DOWNGRADE-GUARDS-20261113 P2 OPEN으로 추적한다. 정상 배포/이번 운영에서는 downgrade0.
- [ ] 이후 Weather/Forest EvilCharts·날씨 상세·지역 대표/반경/경계·주차/유가 차트·수집/통계 누락·전반 조회/수집 성능과 Odroid eMMC 캐시의 NVMe 이전 요청21항목 진행.
- 근거와 보존할 실패: [장기 PR 정리](../reports/2026-11-12-pr-consolidation.md).

## 2026-11-10 — #179 남은 원천 자료

- [ ] **T-RAIL-COORD-179-SOURCE-GAPS** — 새 이미지·120개 보강·DB/Map export 수용은 완료했다. 남은53개는 주소 부족14·미제공/불일치36·제공자 응답 오류1·까치산 부분 좌표1·한대앞 범위 오류1이다. 원천 보완·제공자 정상화 없이 추정 좌표나 즉시 재조회로 채우지 않는다. [원장](../reports/2026-11-10-rail-address-coordinates-179.md).

## 2026-11-10 — 본문 개선 실제 수용 후 CI 정산

- [ ] **T-REFERENCE-ARTIFACT-CI-20261110** — 제품7a5d0c4의 CI42753661307 backend 결과를 읽어 정산한다.
  04:44UTC는 진행 중이며 frontend/관리자는 성공, live-e2e는 생략이다. 새 전수 시험·이미지·배포를 반복하지 않는다.
  본문 개선의 구현/집중 검증/운영 수용 T-REFERENCE-COLD-FIX-20261110은 [완료 목록](../tasks-done.md)으로 옮겼다.

T-PERF-PR210-CI-20261110은 backend1813통과와 전체 CI 성공을 확인해 완료 목록에 정산했다.

## 2026-11-10 — PR177 최신 이미지 완료

T-PR177-IMAGE-20261110은 새 API/수집기·원20복원·Manager/최종 부모 실제 종료를 확인해
[완료 목록](../tasks-done.md)으로 정산했다. 기존 공항/고속도로 수집 실패는 이미지 수용과 구분한다.

## 2026-11-10 — PR177 후속 CI 완료

수정7ff7b52의 CI42604663260이 backend/frontend/관리자 모두 성공해 T-PR177-CI-20261109를
[완료 목록](../tasks-done.md)으로 옮겼다. 이 후속에서 필요한 추가 코드·배포 작업은 없다.

## 2026-11-09 — KRIC 일반철도·KTX 보강 완료

T-KRIC-GENERAL-LIVE-20261109는 신규358건/Map1466건 실제 수용으로 [완료 목록](../tasks-done.md)에 이동했다.
좌표 미제공160건은 추정하지 않으며 Map 적재/예약은 담당 후속이다.

## 2026-11-09 — Map 철도·해운 기준정보 준비

운영map flag·수집 활성화와 철도1108/항구753건의 실제 Map 호스트 완결200/304를
[완료 목록](../tasks-done.md)에 정산했다. 해운 후속 위치 보충은 실행 중이며 Map 적재·주간 예약은 Map 담당 후속이다.

## 2026-11-08 — 유가 검색 MCP 병행

소스·집중 검증·같은 API 실제 반영과 공개 HTTPS 경로 수용을 [완료 목록](../tasks-done.md)에 기록했다. [Draft PR175](https://github.com/digitie/kor-travel-transport/pull/175), [연결법과 계약](../fuel-mcp.md).



## 2026-11-07 — 조회 성능 세 회차 완료

T-READ-MAX-01·02·03은 실제 배포·원20복원·부모 종료까지 수용해 [완료 목록](../tasks-done.md)으로 이동했다. 1초 목표 미달·갱신 지연 등 [한계](../reports/2026-11-07-read-max-optimization.md)는 유지한다. 완료된 회차를 새 시험/배포 게이트로 반복하지 않는다.

## 2026-11-03 — 주차장 소유권·읽기 비용 개선 완료

T-PARKING-OWNER-01·T-READ-PERF-01은 [완료 목록](../tasks-done.md)에 이동했다. 공식 키 없는 파일 수집61213dad/앱5730 SUCCESS·18992시설 저장·DB/API/export·실제 PC/모바일 목록/상세/지도 수용을 확인했다. 키 등록 입력 요구는 철회했으며 원 OpenAPI403과 실패 이력은 보존한다. 이 항목을 이유로 재배포·재수집·새 리뷰·백업/복원 게이트를 반복하지 않는다.

## 2026-11-03 — 전체 PR 새 이미지 반영 정산

새 이미지 반영·원 일정 복원·Manager 표식·PC/모바일 실제 검사는 [완료 목록](../tasks-done.md)과 [배포 기록](../reports/2026-11-02-all-pr-images-release.md)에 기록했다. 아래 미제공 자료·주차 보존 등의 별도 기능 과제를 이번 배포 성공으로 완료 처리하지 않는다.

철도 초도 조회·이번 수집분 유가 통계·양 앱 VWorld 키 반영과 실제 화면 수용은 [완료 목록](../tasks-done.md)에 기록했다. 아래 과거 백업/복원 요구를 새 게이트로 재적용하지 않는다. 사용자가 생략을 명시했다.

## 2026-10-31 — 운영 화면 관측 후속

- [ ] **T-FUEL-REGION-ALLOWLIST-01 / P2** — backend에 없는 `fuel/regions`의 불필요한 BFF/gateway 허용 항목과
  mock 시험을 정리한다. 실제 지역 평균 경로는 `features/places`의 `fuel_regions`다.

운영 반영·실제 역 상세/유가 지도 검사는 [완료 목록](../tasks-done.md)과
[실측 원장](../reports/2026-10-31-ui-live-deployment.md)에 기록했다. 아래의 다른 주차·수집 과제는 완료로 바꾸지 않는다.

## 2026-10-31 — 역 상세의 미제공 자료

공식 코드의 역명·저장 시간표 조회는 구현했다. 실시간 도착과 세부 편의시설 위치·이용시간은 아직 수집/저장 자료가 없다. 노선도는 사용자 요청으로 표시 범위에서 제외했다.
명시된 긍정 시설은 저장 파일의 기존 SDK 파서로 연결했다. 별도 시설 계약과 원 코드를 검증해 세부 자료를 수집·저장한 뒤 확장한다.
[현재 API와 구현 범위](../design/2026-10-31-metro-code-detail.md).
## 2026-11-11 — 공통 UI 소비자 통합 후보

- [ ] **T-COMMON-UI-20261111** — 공개·공유 parking-ui·관리자 Radix/VirtualTable/버전/상태/폼/폰트 이관 후보를 검증한다.
  최종c9 실제 설치·양쪽 installed/external canonical·새 금지 source 차단10개를 통과했다.
  runtime/CSS가 같은 c8의 WSL/Docker unit164/356·타입/lint/Doctor0/0·native/Alpine build와 각 browser4/18을 연결한다.
  backend WSL1511PASS/39SKIP·Docker1508PASS/42SKIP·각 exit0도 확인했다.
  Forest 독립2리뷰·CI·PRmerge·부모go·새 image 배포는 남아 태스크는 열어 둔다.
  [검증·배포 계획](../reports/2026-11-11-common-ui-validation.md), [Doctor 진단](../reports/2026-11-11-react-doctor-findings.md).

## 2026-10-28 — 전체 UI 보완 후 새 릴리스

- [ ] **T-UI-FUEL-FEE-01** — 브랜드·개별 주유소 최근168시간 차트와 공개 API/BFF/gateway,
  실제 주차장 요금 수집/선택·무료 회차/24시간 경계·미지원 사유를 완성한다.
  형제 SDK의 typed 필드·정확 pin, WSL/Docker·CI·두 리뷰·375/1440 Firefox를 새 소스에 결합한다.
  이전 후보 UI 실패를 통과로 바꾸지 않는다. [설계·범위](../design/2026-10-28-fuel-history-fee-completion.md).
- [ ] **T-RELEASE-FULL-UI-01** — 새 릴리스 운영 반영 후 전체 UI와 자연 주차 관측 두 번,
  정기 `airport_collection_job SUCCESS`, 순수 요금 계산 및 PG18 앱 내부 백업 한 번을 검증한다.
  수집 플래그 OFF 안내와 실제 계산 성공은 별개다. 주차 원본 삭제는 보존 정책의 선행 게이트 전까지 차단한다.

## 2026-10-28 — 철도 안내와 시간표의 확정 참조 연결

- [ ] **T-RAIL-GUIDE-LINK-A/B** — [고정source·공식 앱 조사](../research/2026-10-28-rail-guide-connection.md)와
  [최소 설계](../design/2026-10-28-rail-guide-timetable-connection.md)의 독립 문서 리뷰 후,
  Guide의 출발/도착 의도→TAGO 실제 후보 명시 확인→API확정ID/city 검증을 작은 단계로 구현한다.
  단계 A의 안내 의도→이름 hint→실제 후보 명시 확인은 구현했고 WSL/Docker14와 타입·린트·빌드가 통과했다.
  [검증 원장](../reports/2026-10-28-rail-guide-station-intent.md)의375/1440 실제 Next/Firefox 대역 미리보기32항목은 통과했다.
  독립 두 리뷰·최종 CI·실제 VWorld/운영 데이터 수용 전이므로 체크는 유지한다.
  단계 B의 비재진입lock·총deadline·API 확정ID/city 검증·시설범위/미확인상태는 별도 미완이며 운영 변경0이다.
  KRIC 시설을 일반철도/SRT에 대입하거나 이름·거리 자동 매핑을 추가하지 않는다.

## 2026-10-28 — 주차 보존 미완 gate와 새 통합

- [ ] **T-PARK-RET-CURRENT** — PR161 main3f 통합833의 PG18 집중 각310+6와 두 CI 성공을 회수했다.
  독립 리뷰의0037 downgrade 경쟁 P1은 실제 RED2 3FAIL→최소 잠금 보완의 WSL12/Docker12PASS로 확인했다.
  d733 CI는 SUCCESS였으나 RR/SERIALIZABLE의 추가P1을 실제6건으로 재현해 최소 격리 guard를 보완했다.
  새 WSL21/Docker21 PASS와 이전 결과를 분리하며 새 정확 head CI·두 증분 리뷰와 결합 리뷰는 남는다.
  [격리 보완](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-28-parking-0037-isolation-guard.md). 162/163 내부 reader/DB 입력은
  실제 API/cold/cache/bundle/outlook/history/current/Map export에 미연결이다.
  [0037 경합·검증 경계](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-28-parking-0037-downgrade-lock.md).
- [ ] 운영 backfill/완전 coverage·동일schema 구dump 복원 보호·raw48h/cursor410·해상도·검산 후
  bounded prune와 자연 실행 수용을 마치기 전 원본48시간·통계영구 완료로 옮기지 않는다.
  prune OFF·운영 삭제 0이다(적재 job은 2026-11-24부터 주 1회 정기 실행 — PARKING-ARCHIVE-SCHEDULE-20261124). [현행 감사](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-28-parking-retention-resume.md).

아래 항목의 과거 “회수 중/리뷰 미완”은 작성 당시 이력이며 현재 수용은 이 절과 감사 보고서가 정본이다.

## 2026-10-28 — 최신3f 운영 수용 잔여

세 후보 ARM64 이미지 계약·backend 내용 검증·빌드/probe 종료와 정리는 수용했다. 원 aggregate timeout과 완료 backend/frontend 재사용·admin 후속 빌드를 구분하며, 운영 교체 완료로 세지 않는다.

- [ ] T-OPS-3F-CUTOVER — 29f 원인 UNKNOWN·8b36 FD9·c051 PG drain 실패를 보존한다. 별도 전체 47 원복95c18/DB35·기존 5개 역할 보존은 수용했지만 r9 소스 두 리뷰·순수 44개는 실행 성공이 아니다. 후속 fresh 사전 검사366d47ec가 `pg_command_contract`로 차단해 55aa launch·root·unit 생성0·native/DDL/runtime 변경0이다. r10도 사전 검사 거절·30f5 launch0이었다. r11은 실제 GUC 이름 한 개 보완·순수65개·두 소스 리뷰를 수용했지만 fresh23b695의 canonical G 경합으로 PG/원47 현재 검사 전 차단됐다. 4999 launch/root/unit·native/DDL/runtime 변경0·강제 해제0을 유지한다. 후속 관측은 별도 이미지 검증 unit의 G 소유와 기존 4d 다섯 역할·DB35·plane healthy 유지를 확인했지만 내부 파일/env 전수·원47 현재 재검산은 아니다. 그 관측 당시 별도 작업 담당자·진척·결과는 미확정이었다. 이후 명시 승인된 조율과 상대 응답으로 단일 최종 배포 담당을 확정했다. 이쪽4999는 미실행/HOLD·G 해제 뒤에도 경쟁 실행 금지로 두고, 단일 담당의 실제 cutover·호환 health·원47 복원·UI 결과를 별도 수용한다. 상대 SDK/web 검증은 우리 독립 수용이 아니다. 이전95c18은 새 fresh PASS가 아니다.
- [ ] T-OPS-3F-PUBLIC35 — 실제 운영 공개35개를 수용한다. 격리39의 고정 합성 가격·D-1/D-6 oracle는 운영에 승계하지 않는다.
- [ ] T-OPS-3F-SMOKE — 기존 필수 수집/백업 smoke를 실제 결과로 수용한다. 이미지 내용 검증·소스 리뷰로 대체하지 않는다.
- [ ] T-OPS-3F-ARM — 자연 수집과 비교 가능한 ARM 전체 job CPU·메모리/PG 전후를 측정한다. PR155의 약 93% 저장 CPU 감소·약 3 MiB RSS 증가와 별도다.

[완료된 main3f 동등 tree의 CI·fresh39·Manager와 남은 운영 경계](../reports/2026-10-28-production-3f-rollout.md)를 구분한다. 아래 기존 미완 task도 이번 체크포인트로 자동 완료하지 않는다.

## 2026-10-27 — 지난 10일 Codex PR 리뷰 후속

- [ ] T-REVIEW-10D-01 — 리뷰 통합 수정 PR(`review/codex-10d-forest`, T01~T20): 소유자 승인으로 머지했다(운영 미배포).
  운영 배포 때 T01 compose 앵커(API·code-server 같은 플래그·범위)와 T05 rollback 정책(스키마 불변·code-server
  단계 실패에서만 자동 rollback)이 같은 release로 들어가는지 확인한다. 외부 운영 controller도 같은 두 조건을 따른다.
- [ ] T-PARK-03 — #144 반영 뒤 공항 op의 분석 캐시 재계산 주기·watermark 기준·직접 계산 fallback single-flight를
  재측정한다. 여전히 5분을 넘으면 별도 job/sensor 분리를 설계한다.
- [ ] T-RAIL-04 — 퇴역한 `rail_station_references` 행의 현재 집합 정의·수동 매핑 의미·FK 재계산·Map 철도 export 정합을
  함께 정하는 별도 PR.
- [ ] 소유자·설계 결정 대기: KRIC 계획 시간표 48시간
  신선도와 수집 예산, 고속도로 통계의 전체 주기 서버 집계(새 API), Map T2~T4 `last_attempt_failed`·급감 override·
  parking 신선도 기준, 일반철도·ITS 결정적 오류의 provider 실패 분류. 세부는 리뷰 통합 PR 본문의 보류 표를 따른다.
- [ ] Common·별도 PR 대기: reverse_address keep 규칙(Common), MapReadout 좌표 live region(Common), 관리자 e2e 정비,
  메모리 한도(#93), 이미지 크기·빌드 시간(#81), 목록 상한 안내(#128).

## 2026-10-27 — 주차 보존 수명 분리

- [ ] **T-PARK-RET-01** — 주차 원본48시간·통계영구. 선행0036 영구통계/수동 backfill·검산·삭제 차단 후보는
  c7 전체 WSL1334/Docker1330 PASS와 최소 Dagster 결과관측의 a1a WSL119/Docker119 PASS를 회수했다.
  정확40f CI3개 성공 뒤 최신main 통합70a는 WSL153/Docker153 PASS·새 CI/리뷰 수용 중이다.
  별도2A의0037 전국/보류/latest·UTC offset floor·오래된 보류 정체 보완은9fb 집중7실패를 보존했다.
  fixture/action/관측 통합707의 두 집중237 PASS+6 subtests를 회수했지만 실제 eligible seal 전역 스캔 P2를 확인했다.
  99의 최소 OFFSET0 보완은 두 집중152 PASS+6 subtests·실제 plan GREEN·세 유데이터 downgrade거절을 확인했다.
  원707/9fb 증거를 보존하며 d2 동결 전체는 별도 회수 중이다. PR156은8bc에 머지했지만0036은 운영 미배포다.
  PR161 독립 리뷰의 최초 latest 초기화P1·최초 전국 membership P2는 독립 PG16의 실제6 FAIL→10 PASS로 보완했다.
  수정350의16파일 집중은 WSL/Docker 각277 PASS+6 subtests·actual0·Docker wait0/OpenAPI check0이다.
  원 d2 WSL 전체1466 PASS+6 subtests/2skip·actual0과 진행 중 d2 Docker 전체는 수정350 전체 수용과 다르다.
  PG16 집중·main의 PG18 CI/client delta를 구분하며 새 head CI/두 독립 리뷰는 미완이다.
  다음 내부 DB 입력 어댑터는 WSL/Docker 각20 PASS+48 subtests·actual0·독립wait0/실제 PK계획4종을 확인했다.
  첫2B 내부 pattern reader의 DB 없는11순수 회귀는 WSL/Docker actual0·독립wait0이다. 실제 API/cache/bundle·DB 조회·리뷰는 미완이다.
  모든 분석/전망/현재/Map export 읽기 전환, 원본 history48시간·커서/해상도/coverage,
  원본 검산 후 정리·보류 상태·백업/참조·자연 실행 수용 전에는 완료로 옮기지 않는다.
  [설계와 단계](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/architecture/parking-retention.md), [검증 원장](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-27-parking-statistics-archive.md).
  [2A 저장 보완](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/architecture/parking-archive-coverage.md), [실제 경로와 반례18개](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-28-parking-reader-transition-review.md).

## 2026-10-27 — 공식 배포 자식 handoff

- [ ] **T-DEPLOY-PREBUILT-01** — 공식 backend/admin의 strict 사전 빌드 경로 구현과
  WSL158·Docker157/rsync부재1skip을 확인했다. 정확 head CI·독립 두 리뷰·새 controller
  receipt/종료/복구 소비와 운영 수용은 미완이므로 완료 목록으로 옮기지 않는다.
  [설계](../design/2026-10-27-prebuilt-deploy-handoff.md),
  [검증·고정 소스·경계](../reports/2026-10-27-prebuilt-deploy-handoff.md).

## 원본 JSON 변환 국소 CPU 후속

- [ ] T-CPU-PLAIN-01: `_plain_json` 정확 builtin scalar 조기 반환 후보의 결과·오류·identity를
  보존하고 scalar/중첩 bulk CPU·RSS·bytes를 대조한다. 정확 builtin6줄과 원본/후보31회귀·
  국소 합성 계량을 확인한 PR #138은 최종 CI·두 독립 리뷰·머지와3691 운영 소스·공개 UI32를 수용했다.
  전체 수집 CPU/RSS 효과의 실제 비교는 남아 있어 후속 과제는 열어 둔다.
  [설계·검증 원장](../reports/2026-10-26-plain-json-scalar-cpu.md).

# tasks.md — parking-radar 백로그


## 2026-10-26 — Manager instance 정본 전달

- [ ] **T-DAGSTER-INSTANCE-01** — #139의 CI·두 리뷰·머지와 Odroid Forest CS의 정본 a7 read-only 소비·운영 복구 계약은 수용했다. 이후 Odroid 공용 plane c444→a7 공식 수렴은 두 healthy·drift0/보호 대상 보존으로 수용했다. 다른 소비자/호스트의 effective 전체 일치는 별도 미완이다. [소비·복구 범위](../reports/2026-10-27-integrated-production-rollout.md).


## 2026-10-25 — 조사 기반 지도·이용 흐름 후속

[사전 조사](../research/2026-10-25-mobility-ux.md)와 [설계·선행 관계·수용 조건](../design/2026-10-25-mobility-improvements.md)을 따른다.
아래는 문서 PR에서 구현 완료로 세지 않는다. 과거 10/12지표 목록보다 이번의 이용 결정·실제 동작 수용을 우선한다.

- [ ] **C-MAP-01 / P0** — Common 담당: Map 기준 외곽/가용 높이·상세 슬롯·프로젝트 테마 계약과 Map 회귀·패키지 인계.
- [ ] **T-MAP-01 / P0** — 모든 Forest 지도에 동일 작업면 적용, 모바일 접근·반복 안내·주소/외부 복귀·프로젝트 톤 수용.
  첫 작은 묶음에서 공용 navy/dark 토큰·단일 stage 테두리와 유가 요약/메타를 적용했다([PR131](https://github.com/digitie/kor-travel-transport/pull/131)).
  Common dev.8·9경로 작업면/상세 슬롯은 [PR132](https://github.com/digitie/kor-travel-transport/pull/132)의 main `1d807fd`에 머지했다.
  275단위·74UI·실제 API/타일8개+무좌표2개·두 독립 리뷰와 전체 CI를 수용했다. PR132 당시 운영 배포는 미완이었다.
  Map 본체 소비자·실기기 수용은 계속 미완이며 Forest 운영 배포는 아래10월27일 기록에서 완료했다.
  10월27일 `7f01b013` 배포 뒤375/1440의9경로 외곽과 Firefox map/fuel 실제 타일을 확인했다.
  초기 유가 로딩 중30px 변화·고속도로roads429는 보존하고, 모든 지도 데이터/전체 소비자 성공으로 확대하지 않는다.
  4d 운영의 Firefox375 map/fuel은 실제 타일18/18·38/38·565px stage와 핵심 조작을 수용했다.
  map401 원인·map 상세 NOT_RUN·fuel 명시 선택 후 PNG 조회 중과 실기기/다른 소비자 한계는 남긴다.
  [4d 수용 범위](../reports/2026-10-27-flight4d-production-acceptance.md).
  [전후 치수·검증 원장](../reports/2026-10-25-map-workspace-layout.md). 최종 모든 소비자 수용 전까지 완료 처리하지 않는다.
- [ ] **T-RAIL-01 / P0** — 일반/도시철도 실제 시간표 실패를 코드 연결·권한·참조·수집·요일·신선도로 분리 재현.
- [ ] **T-RAIL-02 / P0** — 일반철도 참조 준비/정상 ID 조회와 지도 역→시간표 선택 연결, 실제 지원 구간·차종 수용.
  [10월27일 읽기 조사](../reports/2026-10-27-rail-flow-audit.md)는 기존 구현·당시89편 성공과 현재 cold 참조/선택 연결 단절을 구분했다. 운영 재현·복구 완료가 아니다.
  별도 자동 참조 갱신의 provider 없는 preview/apply는 설계·순수 core 개발 중이며 운영0이다.
  참조 준비·일반철도 실제 시간표 전체 수용을 이번4d 운영으로 완료 처리하지 않는다.
- [ ] **T-RAIL-03 / P0** — 도시철도 매핑·달력·저장/이후 편·방향 복구 및 실제 두 노선/기관 수용.
  KR/K4 복합 이름의 표기 차이만 정규화하는 [작은 수정](../reports/2026-10-27-rail-composite-alias.md)은
  실제 FK·요일별 저장 시간표 수용과 분리한다. 직접1251↔P313 공식 대응 행은 없으며 task는 계속 열어 둔다.
  PR149 exact536a328은 전체 WSL1314통과/2건너뜀·Docker1310통과/6건너뜀·794파일 불일치0·CI6개·두 SOURCE
  재확인 뒤10:14 UTC main ca59458에 머지했다. 150도 포함한 이 main은 운영4d와 다르며149·150은 미배포다.
  [최종 소스/운영 경계](../reports/2026-10-27-flight4d-production-acceptance.md). 초기93%/머지 미완 기록은 당시 이력이다.
  별도 [저장 자동 재계산 API 후보](../reports/2026-10-27-rail-automatic-refresh.md)는875의 집중56개·CI와
  UI153/d36의317개·실제 로컬 통합3개를 확보했다. 기존875/e746 전체R2의WSL1344/2skip·Docker1340/6skip는
  실제 exit0을 회수했다. 최신main/c289 통합 위에는 없는 저장 target을503으로 거절하는P2 보강과4회귀를
  추가했다. 새 후보 집중60/health·전체R3·수정 delta 리뷰·CI·운영 적용·FK/시간표 수용은 미완이다.
- [ ] **T-PARK-01 / P0** — 기존 job/run·원본·이력·cache·outlook/API 시각 대조, 원시/파생 정지 원인 재현.
- [ ] **T-PARK-02 / P0** — 확인된 수집→분석 단절 복구, watermark·부분 성공·멱등/재시작·캐시 신선도 수용.
  기존 Dagster 경로에서 current5/cache80 불일치를 정상·부분 성공으로 재현하고 원본 commit 뒤 갱신·신선도 검증을
  적용한 PR134는 main `f5f96ef`에 머지했다. 소스별 전체/집중 검증·CI·두 코드 리뷰는 완료했으나 운영 자연5분 tick의
  원본/run/cache/API 시각·값 대조는 미완이다. 성능·공식 요금·Firefox 첫 opening UNKNOWN/실기기 확인도
  [통합 인계](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-26-parking-admin-integration-acceptance.md)에 남겼다. [복구 검증 원장](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-25-parking-analytics-refresh.md).
  10월27일 자연 job SUCCESS와14공항44개·김포 기본 캐시0→24행을 확인했으나,
  분석 순차 계산 약9분이5분 주기를 넘고 최초 모바일 분석은504였다. 새 관측·신선도·성능 수용 뒤 닫는다.
  이후 엄격한 두 관측에서는 자연 run3023·새 적재·기본 캐시24행의 시각과 watermark 갱신이 통과했다.
  파생 구간 약395초로5분 주기 초과가 남아 이 task 전체를 닫지 않는다.
  [실제 배포·수용 기록](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-26-parking-production-rollout.md).
  #144/3691에서는 baseline 뒤 자연 두 실행과 새 김포10개·기본24cache·6범위 갱신을 수용했다.
  실제 cron은5분이다. 첫 모바일 주차 UI·HTTP 값/응답 성능과 CPU/RSS 효과는 별도 미완이며,
  analytics ready와 flight 대기 분리 후보를 남긴다. [최신 수용](../reports/2026-10-27-integrated-production-rollout.md).
  별도 최초 모바일200/12.971초·후속Firefox0.876초, 이후 네 run의 원본 저장→종료105.370/86.421/95.672/87.484초와
  전공항14/58범위/232행의 최신 원본 반영도 확인했다. 콜드 지연과 늦은 비행편 응답 UI 후속이 남아 전체 task는 열어 둔다.
  [추가 검증·현재 한계](https://github.com/digitie/kor-travel-transport/blob/bc721730a8fed32053fe32f21ac202d7f5503222/docs/reports/2026-10-27-parking-cache-rollout.md).
  앞 문단들은 PR134/144 당시의 수용·미완 이력이다. 이후 PR147/4d 운영 뒤 자연 예약 SUCCESS3개·
  김포 새15행/6범위24cache 갱신, 최종14공항/58범위/232행의
  TTL과 최신 원본 반영을 함께 수용했다. 중간 TTL유효·3181세대 반영 상태에서 최신3182세대를 반영한 공항0/14도 보존했다.
  원본 finish→job end74.552/75.936/83.055초는 정확 캐시 commit 시각이 아니다.
  Native/Firefox 네 화면의 늦은 항공편 성공 복구와 최초 주차 분석 콜드12.971초/CPU 한계는 별개다.
  [4d 배포·실제 화면·자연 갱신 정본](../reports/2026-10-27-flight4d-production-acceptance.md). 상위 task는 계속 열어 둔다.

- [ ] **T-FUEL-01 / P1** — 지도 상부 작은 bbox 요약·compact 주유소 상세·주소/출처 i·동일 필터 집계.
- [ ] **T-FUEL-02 / P1** — 기존 저장 이력 기반 7일 여러 유종 차트·최신 가격 직접 표시·결측/효력/모바일 표, 휴게소 이력 공백 별도 수용.
- [ ] **T-FUEL-03 / P1** — 기존 품질/시설 flag 의미 확인·API 필터/투영·선호 저장·공식 조건에 맞는 브랜드 마커/상세 자산.
- [ ] **T-FUEL-04 / P1** — 유가·변화·지역/관심 후보 추이 우선 통계, 가정 운영비 계산 후순위.
  PR150 exact19e35fd의 저장 history 비교일·평균 변화 UI는 WSL/Docker291·fixture375/1440·두 SOURCE 리뷰와
  PR CI를 수용해 main a15에 머지했다. 별도 push workflow backend pending 이력과 실제 운영 미포함을 구분한다.
  브랜드/관심 후보·운영 가격 수용은 남아 전체 task를 닫지 않는다.
  [비교 계약](../reports/2026-10-27-fuel-history-comparison.md), [main/운영 구분](../reports/2026-10-27-flight4d-production-acceptance.md).
- [ ] **T-HWY-01 / P1** — krits SDK 우선 도로 방향·구간·사고/CCTV 연결과 실제 범위/시점 수용.
- [ ] **T-BUS-01 / P1** — 양방향 연결 후보·미조회/전체 검색·고속/시외 실제 시간표 및 경쟁 응답 수용.
- [ ] **T-AIR-01 / P1** — 마중/출국의 항공편·터미널 주차 연결과 관측 패턴·상태/시각·요금 수용.
  PR147/4d의 실제 늦은 항공편 응답·365그룹마커/DOM과 별도8초 대기 재생은 수용했다.
  outlook은 현재 화면에 없어 NOT_APPLICABLE이며 구현/수용 완료가 아니다. 연결·패턴·요금 상위 범위는 미완이다.
- [ ] **T-ACCESS-01 / P2** — 확보된 역/휴게소/항구 접근·시설 자료의 시점/범위와 공식 안내 연결.

- [ ] **T-OPINET-30** — 클릭150~850ms 적용 후 전국 수집 약62분(2026-10-25 08:03~09:05 KST)의 추가 병목을 확인하고30분 목표를 검증한다. [관측·운영 원장](../reports/2026-10-24-vadahub-ferry.md).

진행 중/예정(`[ ]`) task만 두는 백로그다. 완료 항목은
[`docs/tasks-done.md`](../tasks-done.md)에 이동하고, 현재 진척과 다음 작업은
[`docs/resume.md`](../resume.md)에 기록한다. 작성 규칙은 [`docs/tasks-rule.md`](../tasks-rule.md)를
따른다. 2026-09-06에 사용자 요청으로 shadcn/ui 전환 + 과거 자료 조회 + Hallmark
재감사/재설계 initiative(T-033~T-038)가 추가됐고, 2026-09-07 `T-038`(마지막 phase)
완료로 이 initiative 전체가 끝났다. 계획 전체는
`C:\Users\digit\.claude\plans\iridescent-finding-parasol.md`에 있다.

## 진행 중인 작업 인덱스

- [ ] 이용 목적 중심 관리자 7~11번 수용: 홈/분류 메뉴·12지표·일반/도시철도·버스·공항·정보 버튼/모바일 지도·ITS 선택 노선 선형 지도 구현의 최종 PG/Compose/CI/독립 리뷰를 마감한다. 전국 버스 전체 연결·미확인 터미널 좌표는 별도 미완료다. 순수 UI 호환분은 PR127로 main34f8fab에 머지했고 빌드·배포는 다른 담당이 진행한다. API/schema/ITS는 PR126에서 별도 검증한다. [검증 원장](../reports/2026-10-24-forest-user-journeys.md).


- [ ] 오피넷 수집·저장 복구: 지역별 체크포인트·완료 결과 저장 재개·최신 가격 SQL 병목·실패 뒤 예약·진행 로그 필터를 검증한다. 배포는 사용자 지시로 대기하고 다른 에이전트의 일괄 배포에 [인계](../reports/2026-10-24-opinet-deployment-handoff.md)한다. 새 후보의 실제 최신 source·export200·전국30분 실측은 운영 수용 후 정산한다. [상세 점검](../reports/2026-10-24-opinet-resume-review.md).

- [ ] 오피넷 작업 완료 뒤 Dagster 공통 개선: 사용자 2026-10-24 지시에 따라 진행 로그 필터·가림·op 범위 복구를 공통 라이브러리/Manager 계약으로 옮기고 모든 프로젝트 소비를 검증한다. 공용 daemon과 다른 실행은 유지한다.

- [ ] Map T2/T3 운영 수용: schema0030~0033와 API/CS를 승인된 drain 뒤 배포하고 source별 정상 성공 head를 준비한다. API·CS의 단일 defaultOFF flag를 일치시켜 활성화하고 승인된 수집 순서로 bootstrap한 뒤 실제 HTTPS·Map 새 frozen reader·UI·TTL/실패 복구를 검증한다. KAC quota PR119를 배포에 포함하며 원래 deadline 만료 뒤 재시도를 확인한다. [구현·검증 정산](../reports/2026-10-23-map-t2-t3-acceptance.md).




- [ ] Map service API 후속: T1/T4/T5 PR108~110은 운영 배포·계약7/기존UI16 수용을 마쳤다. 오래된 OpiNet의 T1 fuel200/admin·최신 수집·Map 소비자 수용은 별도 미완이다. T2/T3 제품 구현은 PR112/114~118로 정산하고, 운영 수용은 위 별도 task에서 추적한다. [Map 인계](../map-service-exports-handoff.md).


- [ ] 수집 CPU/RAM 후속: 기존 Track 1·2 수용 뒤 동일 입력으로 fetch/raw 변환/traffic 저장/통계/commit을 계측한다. 현재 traffic 8,300개에 약16,600개 SELECT·write 문장이 필요한 구조와 매번 최근2시간 재집계는 코드 조사 결과이며 실측 기여율은 미확인이다. bounded 배치 저장→변경 bucket만 재집계→incident 배치 저장을 각각 작은 PR로 검증하고, 원본·정정·삽입 수·소유권·통계 동등성을 보존한다. 단일 op executor의 프로세스 절감과 draft PR93 메모리 수용도 실제 run 증거 전에는 완료 처리하지 않는다.

- [ ] 배포 사전 검증·캐시 후속: Manager CLI의 약28초 startup/검증 비용과 현재30초 제한을 계측해 안정 여유를 정하고, 사전/공식 staging의 파일 metadata를 일치시킨다. 검증 우회나 실행 중 context 변경으로 해결하지 않는다.

- [ ] EX 유가 원천 이상값 정정 추적: 2026-10-21 `B00067` 사천(부산)주유소의 휘발유 저장값184와 원본 `gasolinePrice="184원"`이 일치한다. 공급자 정정 여부를 확인하고 최신 정상 수집 뒤 최저가·절감액을 재대조한다. 임의의1840원 보정이나 통계에서의 무근거 제외는 하지 않는다.


- [ ] 회수 sensor tick 예산·정체 경보·서버 statement_timeout(`feat/recovery-sensor-budget-stall`,
  Map ADR-112 교훈 적용): PR CI green 뒤 머지, 그 다음 odroid 재배포(codex 소유). 재배포 Compose
  호출에 `/opt/kor-travel-odroid/forest/forest.override.yml`를 반드시 포함해 code-server gRPC
  12306을 유지한다. 배포 뒤 sensor tick 로그에 `forest_worker_recovery.stalled`가 없는지와
  cursor가 `stall:null`인지 확인한다.

2026-10-20 KRIC 역 이름·코드 crosswalk 기능을 진행한다. KRIC 파일의 역 코드와 위치 파일의
역 번호를 확인하고 이름을 보수적으로 정규화해 자동 연결하며, 모호한 항목은 관리 UI 수동
보정 대상으로 남긴다. 데이터 모델·검증·Draft PR 후속은 `docs/resume.md`를 따른다.

- [ ] KRIC 모든 도시철도 역 이름·코드를 JSON 카탈로그로 저장하고, 역 번호와 정규화 이름의
      유일 대조로 안전한 항목을 자동 연결한다. 미연결은 관리자 UI에서 수동 연결·해제하고
      JSON으로 내보낼 수 있게 한다. 현재 1,108행 표본의 923개 자동·185개 수동 검토 후보를
      테스트·CI·두 독립 적대 리뷰·live UI E2E·배포로 검증한다.

2026-10-19 PR90의 포트/NVMe/project/export 정본과 실제 gateway 전환·Map GET·UI34는
수용했다. 실패·수정 집중검증은 [기록](../reviews/2026-10-19-track2-runtime-contract.md)을 따른다.
전체 T-TRN-01~05를 일괄 완료 처리하지 않으며 03/04 문서·legacy와05 메모리 수용은 후속이다.

> **2026-10-17 당시 정산:** [Forest 남은 작업 감사](../audits/2026-10-17-remaining-work.md)가 source 완료·실환경 잔여·낡은 체크박스를 구분한다. PR84는 main d1593ecc로 머지됐고 기존 UI34/호스트 효과/Docker95는 수용됐다. 전체 ARM build·새 URL bundle·첫 전체 cutover/T05는 별개라 T-TRN-01/02 전체 체크는 유지한다. 당시 daemon OFF 기록은 현재 지시가 아니다. 현재 사용자 정책은 공용 daemon RUNNING이며 배포 시 Forest instigator만 일시 pause/drain/원상 복원한다. T-040/041/043의 오래된 묶음 체크는 새 제품 구현 목록으로 그대로 재실행하지 않는다.

- [ ] 통합 교통 통계 캐시 미적중 지연 조사: n150 운영에서
      `/v1/forest/statistics?days=2` 공개 요청이 간헐적으로 10초 프록시
      제한에 걸려 504를 반환했다. `days=3` 내부 미적중 0.69초 및 `days=4`
      공개 미적중 0.75초와 대조해, 수집 실행 중 PostgreSQL 대기·CPU·락과
      집계 단계별 시간을 관측한다. 30초 이내 사전 생성 결과 허용 범위에서
      냉/온 모두 3초 이내로 만들고, 별도 회귀·live 부하 검증을 추가한다.

- [ ] 대량 전체 주차 이력의 부하 시 3초 초과: 정상 단일 브라우저 10/10건은
      3초 이내이나 관리자 E2E 직후 공개 요청 2/5건과 동시 8 worker 시험
      8/10건이 초과했다. 현재 전송 슬롯 2개·압축 본문 약 2.7MB·공개 경로
      전송량을 함께 측정해, 대량 응답의 동시성 상한과 지연 목표를 명시하고
      요구되면 네트워크 용량/전송 모델을 별도 설계한다. 무제한 JSON 계약은
      사용자 확인 없이 바꾸지 않는다.

- [ ] n150 배포 전 Dagster 작업 드레인: 배포 도중 새 고속도로 작업이 시작돼
      code-server 교체 후 Dagster 실행과 `collection_runs`가 running으로
      남았다. 이미지 빌드 후 스케줄 실행을 멈추고 기존 worker의 정상 종료를
      기다린 뒤 서비스 전환하며, 시간 초과 시 배포를 중단하고 스케줄을
      복구하는 보호·회귀 테스트를 추가한다. 2026-10-01의 단회 고아 실행
      복구는 자동 예방이 아니다.

- [ ] 저장 데이터 API 1초 지연 목표(기존 무제한 주차 이력만 3초): 운영 냉·온 반복 측정으로 유가 목록·지도
      최대 허용 `limit`, 유종 필터, 주차 통합 분석·30일 이력·실제 이력 화면의
      90일 시계열을 모두 확인한다. 관리자 HTTPS 프록시와 지도 동시 요청의
      전체 로딩 시간도 별도로 측정한다.
      `0018_fuel_latest_prices` MV/이력 인덱스, `0019` 원본·읽기 모델 세대값과
      공휴일 날짜 선택 조회를
      전용 PostgreSQL·WSL Docker·n150에 검증하고, 목표 초과 경로는
      별도 원인 분석 없이 완료로 표시하지 않는다.

- [ ] 항구·터미널 미확인 좌표 후속: 운영 적재 후 항구 607/749곳과 터미널
      649/803곳은 좌표가 없다. 자동 보류 시설은 코드·주소·시설명 공식 교차표로
      풀고, 결과 없음·모호·불완전 페이지(VWorld 8건·Kakao 36건)는 제공기관
      원자료와 실제 승선/승차 시설을 대조한다. 동명 장소에 섬 중심점·항로
      안내 점을 넣지 않는다. 실좌표의 지도 마커 표시·클릭은 아직 전용 live E2E로
      검증하지 않았으므로 별도로 확인한다. 2026-09-30 운영 재수집 뒤의
      [미확보 시설별 CSV](../reports/unlocated-port-terminals-2026-09-30.csv)를
      검증 대상 목록으로 사용한다. 해당 재수집은 정상 완료됐으나 캐시 보호로
      신규 외부 호출·좌표 증가가 없었다.
      전국 버스정류장 파일은 정류장 독립 좌표 원천으로 검토하되 터미널 ID와
      직접 일치 0건, 이름 후보 203건·도시 확인 41건·단일 좌표 7건은
      시설명·주소·실제 승차 위치 검증 전에는 자동 적용하지 않는다.

- [ ] PR #52 배포 후 확인: 코드·두 적대적 리뷰·CI·머지·n150 배포·`0016` 적용,
      자기부상 6역 저장 좌표 복구는 완료했다. 새 날짜 우선 배편 수집의 다음 자연
      정기 run에서 제공기관 호출 280회 상한·실패·보류 수와 오늘 출발 항구 적재 범위를
      기존 346/749와 비교한다. 개선되지 않으면 원인을 조사한다. PR #52 당시
      배편 10일 snapshot 3,452개·오늘 출발 항구 346/749개는 과거 기준이며
      전국 완료로 표시하지 않는다.
      PR #54의 운영 관리자·지도 브라우저 E2E 447개와 실제 Kakao 장소 목록·상세
      1개는 통과했다. PR #52 당시 미완료였다는 기록은 이 검증으로 갱신한다.
      [진행 기록](../runbooks/pr52-journey-fixes.md).

- [ ] 통계 deadline 후속(P2): 동시 대기 테스트의 전체 `calls == 1` 가정은
      PR #56에서 최대 동시 집계 1·슬롯/lock 반환 검증으로 교체했다. 남은 일은
      요청별 예산과 이미 만료된 예산으로 handler가 진입하는 경계를 별도 보강하는 것이다.
      PR #52 최초 CI·독립 재현 근거는
      [검증 기록](../runbooks/pr52-validation.md)에 남겼다. 지도 변경과 분리한다.

- [ ] provider 브라우저 진단 후속(P2): 비숫자 지역은 안전한 순번으로 구분하고,
      응답 이후 DOM/파싱 및 초기 navigation 오류의 안전 진단도 별도로 보강한다.
      현재 응답 대기 구간 진단을 전체 오류 정제나 timeout 근본 해결로 해석하지 않는다.

### 후속: 유가 지역 분산 수집 (현재 모든 작업 머지 후 별도 PR)

- [ ] [준비 메모](../plans/fuel-regional-scheduling.md)의 지역별 재수집 계약으로 처리량을
      검증한다. 사용자가 1번을 선택했으므로 같은 시군구의 수집 완료 후 재수집까지의
      간격이다. 다른 시군구는 그 사이 분산 처리하며 전역 이동 대기로 구현하지 않는다.
      요청한 지도·검색 UI 후속 작업과 분리하며, 아직 운영에 적용하지 않았다.
- [ ] 시군구별 수집 간격을 30분~2시간 범위의 무작위 간격으로 변경한다.
- [ ] 시군구 순서와 하위 주소체계의 수집 순서를 각각 무작위화한다.
- [ ] 최하위 주소체계 수집 간격을 2~90초 범위에서 무작위화한다.
- [ ] `Asia/Seoul` 06:00 이상~20:00 미만에는 위 주간 간격을 적용하고, 20:00~다음 날
      06:00에는 시군구 60~180분, 최하위 주소 10~120초의 무작위 간격을 적용한다.
      사용자의 최종 수정에 따라 기존 야간 3배 규칙은 폐기한다. 순서 무작위화는
      양쪽 시간대에 유지한다. 시간대 경계·자정·재시작 회귀를 포함한다.
- [ ] 주소 단계별 실제 provider 지원 범위를 먼저 확인하고, 진행 위치·다음 허용 시각을
      영속화해 Dagster 재시작/중복 실행에 안전하도록 설계한다. 제공기관 호출 제한과
      차단·한도 오류의 유예를 우회하지 않는다. 현재 단일 검증 run에는 적용하지 않는다.

### 후속: 지도 정보·검색 컨트롤 개선 (현재 기항지/버튼 PR 완료 후)

- [ ] 유가 마커를 주유소 브랜드별 아이콘으로 표시
- [ ] PR #52 운영 시각 점검 P2: 선택한 주유소/충전소 이름이 주변 가격·묶음 마커에
      가려지지 않도록 선택 마커의 겹침/표시 순서를 보강한다. 1440px·375px에서
      확인했으며 상세 조회는 정상이다. 새 회귀 여부는 미확정이다.
- [ ] 공항 마커에 주차 현황과 현재 기준 ±10분~±1시간 출도착/비행편 정보 표시
- [ ] 고속도로 노선별 돌발 현황을 지도 마커로 표시
- [x] 교통/유가 페이지를 분리하고 각각 교통 종류/유가만 표시하는 지도 뷰 추가
- [ ] 열차/도시철도 역·노선 검색/선택을 shadcn multiselect combobox로 전환하고 칼럼 폭 축소
- [ ] 배편 검색도 같은 combobox·좁은 칼럼 구성 적용
- [ ] 고속/시외버스 출발·도착을 shadcn combobox로 전환하고 출발지 선택 시 실제 연결된 도착지만 제공
- [ ] 나머지 select도 단일/다중 shadcn combobox로 전환

- [x] Map Feature 지도 페이지의 탭·viewport 상태·필터 중심 레이아웃을 교통/유가 지도에 반영
- [ ] Weather Dagster 정보 페이지의 색상 외 구조·상호작용·페이지별 링크를 최대한 동일하게 반영

현재 진행 중 task는 `T-042`, `T-043`(운영 식별자 개명)이다. 예정: `T-046`(ADR-014 odroid 이전 — T-TRN-02/03a/05는 소유자
확인 뒤 즉시, T-TRN-01은 Manager T-MGR-01a 머지 뒤, T-TRN-03b/04는 배포 게이트 뒤). `T-033`~`T-039`(shadcn/ui 전환 + 과거 자료 조회 +
Hallmark 재감사/재설계 + UI 밀도 개선) 전체가 완료돼 `docs/tasks-done.md`로
이동했다.

### T-046 odroid 호스트 이전(ADR-014, 교차 저장소 Track 2 설계 2026-10-13의 T-TRN-01~04 + 저장소 추가 T-TRN-05)

정본은 [ADR-014](../adr/014-odroid-host-and-deploy-host-flag.md)(accepted, 현재 운영 수용)와 Manager ADR-58. T-TRN-03a 외에는 **코드 T**이며 이
문서 PR(`docs/adr-014-odroid-host-move`)에서는 하지 않았다. 의존: T-TRN-01만 Manager T-MGR-01a(`hosts:`·`ktdctl targets validate
--json` — 출력에 `targets.<id>.host`(hosts **키**, `host:` 생략 target도 resolve된 키)와 **`hosts.<키>.addr`**가 함께 실려야 한다,
ADR-014 "후속" 교차 저장소 계약) 머지 뒤; T-TRN-02·05는 소유자 확인(변수명 이탈·한도 값) 뒤 바로; T-TRN-03a는 소유자 §14-2
(legacy 폐기 범위) 결정 직후·odroid 배포 4b **전**; T-TRN-03b는 odroid 배포 게이트 초록 뒤. 수용 기준은 "빨갛게 만드는 입력"을
하나씩 포함한다. file:line은 head `eb40e3b`(원문이 정본, 줄은 참고 — 이 PR 머지 뒤 README 줄이 밀린다). **legacy 자산 집합 M**
(ADR-014 결정 6) = `docker-compose.odroid.yml`, `deploy/odroid/README.md`, `deploy/odroid/remote-deploy.sh`,
`deploy/odroid/bootstrap-docker.sh`, `scripts/deploy-odroid.ps1`, `scripts/odroid-status.ps1`(그중 fail-closed 마커는
`docker-compose.odroid.yml`·`remote-deploy.sh`·`deploy-odroid.ps1` 셋; 나머지는 n150 전용 설치 스크립트·legacy 상태 프로브·README) —
T-TRN-01은 M을 건드리지 않고(제외), T-TRN-03b가 M 부재를 단언한다.

> 2026-10-20 Dagster override 운영 장애 후속: release `5916b0a8`의 배포에서 Compose가 tracked override를 읽지 않아 14005로 기동했고 Manager registry의 12306 location이 unavailable 상태가 됐다. 포트 전용 overlay와 archive/stage/NVMe atomic install/Compose effect guard를 추가했다. 현 운영 code-server·location·12 schedules·5 sensors는 복구됐다. 테스트·review·live UI·공식 merged-release 배포가 끝나면 이 후속을 `tasks-done.md`로 옮긴다.

> 2026-10-17 PR84 이번 범위 수용: 필수 --host/Manager530 addr 효과/.env.prod source 정렬, 독립 A/C 리뷰, af8a source CI 6 SUCCESS·live 2 SKIP, WSL 배포 계약 95 PASS와 로컬 Docker 95 PASS·0 SKIP를 확인했다. root는 운영 tracked source를 af8a로 전진시키고 중앙 env와 동일한 .env.prod(0600/UID1001), 실제 승인/비로컬/env 없음 3종 효과 검사 및 기존 34개 live UI 기준 34 PASS를 확인했다. 77개 컨테이너·16 running·보호 파일11개·daemon OFF를 보존했고 build/recreate는 0이다. Manager530 제품의 설치 수용과 PR530의 머지는 별개이며 PR530은 아직 미머지다. 전체 ARM 빌드·새 번들의 env 전달 재현·첫 전체 cutover는 NOT_RUN이므로 T-TRN-01/02 전체 체크와 T-TRN-03 이후 항목은 유지한다. 자세한 실패 이력·범위는 journal 같은 날짜.

- [ ] **T-TRN-01** 배포 스크립트 두 개 개명 + `--host <addr>` 필수(기본값·host 목록 파일·스크립트 안 키→주소 표 없음):
      `scripts/deploy-server14.sh`·`deploy-server14-remote.sh` → `scripts/deploy-prod.sh`(+`deploy-prod-remote.sh`),
      `scripts/deploy-forest-admin-server14.sh` → `scripts/deploy-forest-admin-prod.sh`(운영 UI 12301/12305, Dagster 링크
      build arg는 T-TRN-02). 효과 검사(둘 다, 거부 = exit 2) = 원격 IPv4 집합 ∋ addr ∧ Manager 설치 ∧ 원격 `sudo -n ktdctl targets
      validate --json`에서 `k = targets.forest.host`(두 스크립트 같은 키 — registry에 `forest-admin` target은 없고 만들지 않는다;
      `k`가 비어 있어도 거부)를 읽어
      `hosts.<k>.addr == addr`(`sudo -n` 불가·`hosts` 필드 부재·`k` 없음도 거부) ∧ env 파일을 호출 사용자가 읽을 수 있음(`remote.sh:25`의
      `-f`에 `-r` 추가 — `.env.prod`는 n150과 같이 `digitie:digitie 0600`, ADR-014 결정 1; 원격 단계 실행 사용자는 digitie 그대로
      `deploy-server14.sh:5`, `remote.sh:43-44,91,121`, admin `:23-51,114`, 토큰 `set-forest-admin-write-token.py:14,41-48` 무변경).
      `.14` 리터럴 거부(`deploy-server14.sh:18-21`, `deploy-forest-admin-server14.sh:13`)·`REMOTE_HOST` 기본값(`:4`, `:6`) 삭제;
      app dir·env 파일명·project명 **대조는 유지하되 env 승인 값을 `.env.server14` → `.env.prod`로**(`deploy-server14.sh:26-29`,
      `deploy-forest-admin-server14.sh:9,15`); DSN `require`/regex(`remote.sh:71,77-84`)·plane 버전 동등(`:145-150`)은 유지.
      이름 추종 변경(ADR-014 B1′): `.env.server14.example` → `.env.prod.example`, `backend/Dockerfile:25` COPY·compose-contract 경로,
      `deploy-server14-remote.sh:86` mktemp 접두, `.gitignore:18`, `.dockerignore:13`, `docker-compose.shared.yml:24` 주석,
      `scripts/set-forest-admin-write-token.py:14,41`, `scripts/verify-release-stage.sh:4`, `.env.example:38`,
      `packages/kor-travel-forest-admin/frontend/.env.example:11`, 계약 테스트 5개(`backend/tests/test_deploy_server14_remote_guard.py`,
      `test_shared_db_deploy_contract.py`, `test_shared_dagster_cutover_guards.py`, `test_dagster_runtime_dependencies.py`,
      `test_admin_write_token_script.py` — 새 이름·새 검사를 단언하도록 갱신, 옛 이름을 흉내내는 대역은 함께 고친다).
      수용: **pytest 계약 테스트**(저장소에 bats 없음, CI `ci.yml:49-70`은 pytest·vitest·tsc만 — 설계 §13의 "bats"는 이 저장소
      규약으로 바꾼다; `test_deploy_server14_remote_guard.py`가 `docker`를 PATH 스텁으로 바꿔 진짜 스크립트를 돌리는 패턴을 `ssh`·
      `sudo` 스텁으로 확장) — `--host` 없음·원격 IPv4에 없는 addr·Manager 미설치·sudo 불가·`hosts.<k>.addr` 불일치(또는 `hosts`
      부재·`k` 빈 값)·env 읽기 불가 각각 exit 2(두 스크립트 모두); DSN을 `.13`으로 바꾸면 거부; `DAGSTER_POSTGRES_URL` 모양만 요구(DB 존재
      검사 없음); **plane 합류 가드 불변**(ADR-014 결정 10·B10): `remote.sh:222-226`은 그대로 두고, 스텁 webserver 응답으로
      "location `absent` → exit 2"·"location load error(`PythonError`) → 통과해 `wait_location_loaded`로 진행"을 각각 단언(빈 workspace
      plane + fresh DB 호스트의 첫 배포 모양); 첫 odroid 배포에서 결정 10 전제 ①(4a 뒤 `location_state` ≠ `absent`)·②(code-server
      healthy 뒤 3분 안에 `RepositoryLocation`) 실측값을 journal에 기록; `pytest -q backend/tests` 초록; 효과 게이트 `rg -n "deploy-server14|env\.server14" --glob '!docs/**'
      --glob '!deploy/odroid/**' --glob '!scripts/deploy-odroid.ps1' --glob '!scripts/odroid-status.ps1'` 보호용 구 env3개 exact exclude와 해당 보존 회귀를 제외하고 0건(M 제외 — head에서는
      `scripts/deploy-odroid.ps1:6`이 걸리므로 제외 없이는 T-TRN-03b 전에 초록이 될 수 없다). 문서: `docs/runbooks/deployment.md`
      (계획 절 → 현재 절차), `README.md`·`docs/current-state.md` 배포 명령.
- [ ] **T-TRN-05** compose 메모리·swap 한도(ADR-014 결정 11·B11, 설계 §3.2·실측 반영 #20; 규모 S). 수정 파일: `docker-compose.shared.yml`
      (`backend` `mem_limit: 0.8g`, `dagster-code-server` `mem_limit: 1g`, `frontend`), `docker-compose.forest-admin.yml`
      (`forest-admin-web`, `forest-api-gateway`) — frontend·admin web·gateway는 합 0.3g를 n150 `docker stats` 실측으로 분배;
      **다섯 서비스 모두 `memswap_limit == mem_limit`**(리터럴, 두 호스트 동일 — odroid cgroup v1 swap accounting on에서는 기본 swap 2×가
      실제 적용되고 n150 cgroup v2에서는 `memory.swap.max=0`과 같은 뜻); `oom_score_adj`·`pids_limit`은 두지 않는다. 계약 테스트
      (`backend/tests/test_shared_db_deploy_contract.py` 또는 새 파일): 두 compose 파일을 파싱해 "`mem_limit` 있는 서비스마다
      `memswap_limit == mem_limit`"와 "다섯 서비스에 `mem_limit` 존재"를 단언 — 하나를 빼거나 값을 다르게 하면 빨강. 수용(효과):
      `docker compose --env-file .env.example -f docker-compose.yml -f docker-compose.shared.yml config`·운영 UI compose `config` 렌더에
      다섯 서비스의 메모리 한도가 있다(렌더 키는 compose major에 따라 `mem_limit` 또는 `deploy.resources.limits.memory` — 테스트는 둘 다
      수용); n150 배포 뒤 `docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.MemorySwap}}'`가 다섯 컨테이너에서 같은 두 값;
      Opinet run ≥1회 포함 창에서 OOM-kill 0(cs 한도 도달 시 한도를 올리지 않고 Opinet 배치 크기를 먼저 본다). 소유자 확인: 설계
      §3.2 값 그대로(backend 0.8g·cs 1.0g·나머지 합 0.3g).

### T-040 통합 교통정보 수집·OpenAPI

현재 진행 중 task는 `T-041`과 `T-042`다. `T-033`~`T-039`(shadcn/ui 전환 + 과거 자료 조회 +
Hallmark 재감사/재설계 + UI 밀도 개선) 전체가 완료돼 `docs/tasks-done.md`로
이동했다.

### T-041 KRIC provider와 교통정보 확장 조사

- [ ] [KRIC 신청 목록·구현 계획](../research/kric-api-applications.md) 및
      [교통정보 확장 조사](../research/forest-data-gaps.md)를 리뷰하고 반영한다.
- [ ] `F:/dev/python-kric-api`에 작업 문서·패키지 구조, 파일/API 파서, 테스트를 구현한다.
      현재 GitHub 저장소를 clone했으며 원래 내용은 README/LICENSE뿐이다.
- [ ] 사용자의 KRIC 신청 후 키를 안전하게 설정하고 최소 live 검증을 수행한다.
- [ ] `python-seoulgokr-api`의 현재 기능·quota와 통합 앱 저장 연결 범위를 확인한다.

### T-042 수집·조회 운영 후속

- [ ] 머지 커밋 재배포 중 취소된 KREX run13623의 자연 회복을 확인한다. 00:30:36 KST
      예약을 보존하며 강제 재시도하지 않는다. 배포 전 수집 drain 절차를 보완한다.
- [ ] 후속 P2: KREX 공통 코드 조회의 `FlowDirection` 노출, 대량 저장 데이터의 보관 기간과
      외부 목록 API 커서 페이지 정책을 정의한다. 현재 목록 조회는 최대 1,000건으로 제한한다.
      2026-09-19 운영 측정은 소통 16,740행/16,228,352바이트(인덱스 포함)다. 매 5분
      8,370개 신규 관측을 저장한다고 가정하면 소통 테이블만 약 2.18 GiB/일이다.
      실제 중복 관측은 저장하지 않으며 원본·백업 용량은 별도다. 보관 기간 결정 전
      데이터를 임의 삭제하지 않는다.
- [ ] 별도 보안 후속: `npm audit --omit=dev`가 보고한 Next.js/AVIF·sharp 취약점의 영향
      검토와 의존성 패치, WSL/Docker/live E2E 검증을 수행한다.
- [ ] 후속 P2: provider 인증/영구 파싱 오류의 장기 backoff·fail-stop 정책을 정의한다.
      현재 quota는 별도 backoff, 그 밖의 고속도로 오류는 기본 5분 주기로 재시도한다.
- [ ] 후속 P2: 통계 API의 운영 지연과 proxy timeout 여유를 측정하고 보완한다.
      9월 19일 공개 proxy에서 간헐 504 후 재조회 성공을 확인했다. 전국 데이터 증가 시
      쿼리 계획/응답량/호스트 I/O를 분리해 확인하며 단순 timeout 완화로 숨기지 않는다.
      9월 28일 이미지 적재·배포 후 첫 E2E에서 45초 timeout과 내부 집계 슬롯 포화 429가
      발생했다. 후속 2/7/10일 조회는 각각 1.85/5.10/16.65초에 성공했지만 최초 원인은
      미확정이다. 장기 집계의 유가 heap fetch·원본 경계 읽기, DB 조회 제한 시간과
      클라이언트 이탈 후 취소/슬롯 해제를 재현해 검증한다. 단순 재시도로 해결 처리하지 않는다.

### T-041 공용 DB·Dagster와 철도·여객항구 기준정보

- [ ] `kor-travel-docker-manager` 공용 PostgreSQL의 app/Dagster metadata 전용 DB·role provision
- [ ] FastAPI의 in-process scheduler를 운영에서 끄고 code-server/webserver/daemon/gateway 분리
- [ ] KRIC XLSX 철도 역사 및 여객항구 기준정보를 매 3일 Dagster job으로 저장
- [ ] 공개 파일을 공용 RustFS에 저장하는 async provider 계약을 `python-*-api`에 추가
- [ ] Map/PinVi `place`·`notice`·`price` contract REST와 항구 실시간 시간표 API 구현
- [ ] WSL/Docker, 적대적 리뷰 2명, n150 live E2E와 shared DB cutover 검증 후 PR 머지

### T-042 Forest 전용 운영 관리 UI

- [ ] PR #46 Popper P2: 내장 지도에서 검색 조건/전달 장소 목록이 바뀌면 이전 겹침 선택
      목록을 제거하거나 현재 결과로 제한한다. 전용 지도는 조회 변경 시 제거되지만 내장 지도는
      이전 실제 장소를 선택할 수 있다. 닫기/재선택이 가능해 후속으로 분리하며 회귀 테스트를 추가한다.

- [ ] PR #44 머지 후 오피넷 실제 수집 성공을 확인한다. 사용자 요청으로 배편 선실행 검증까지를
      이번 머지 범위로 정했으며, 오피넷 8시간 보호와 16:00 KST 정기 실행은 변경하지 않는다.
- [ ] 공용 PostgreSQL의 09-28 12:28~12:33 KST 내부 프로세스 종료·복구 모드 원인을 조사한다.
      자동 복구 후 API 200·항구 데이터 영속성은 확인했지만 초기 원인은 확정하지 않았다.
      다른 프로젝트/공용 DB 변경은 영향 범위와 권한을 별도로 확인한다.
- [ ] Popper 통합 리뷰 P2: 기존 `.env.example`의 `FERRY_TIMETABLE_MAX_DAYS_AHEAD=7`을
      코드/운영 예제의 9와 정렬하고 10일 조회 계약을 검증한다. origin/main에도 있던 불일치이며
      운영 설정에는 영향이 없다. PR #44의 배치 간격 변경과 분리한다.

- [ ] KRIC 48시간 보호 종료 이후 첫 실제 시간표 적재·공휴일 달력·정확 연결 범위를 확인한다.
      보호 종료는 9월 29일 15:04:58 KST이며 매시간 due 평가가 실행을 결정한다.
      API·역 비교 UI 구현과 실제 운영 데이터 적재 완료를 구분한다.
- [ ] 일반철도 운행 데이터 및 버스터미널 좌표 제공자를 연결한 뒤 동일 지도 검색 UI를 확장한다.
- [ ] 운영 호스트의 UI 빌드·이미지 적재 I/O를 분리한다. 9월 27일 n150에서 빌드 중
      CPU I/O wait 48~64%와 일시적인 Dagster 시작 timeout을 확인했다. 사전 빌드 이미지
      승격·레이어 전송 방식과 배포 시간대를 검토하며 health timeout만 늘려 숨기지 않는다.
      PR #43은 사전 빌드로 바꿨지만 9월 28일 UI 교체·첫 페이지 준비에도 수분이 걸렸다.
      직후 첫 공개 장소 목록은 29.7초, 주유소 목록은 17.4초였다. warm 반복 측정의
      p95 개선과 cold 응답·무중단 배포는 별개이며 완료 처리하지 않는다.
- [ ] 9월 27일 16시 오피넷 `Page.goto`/DOMContentLoaded 시간 초과 뒤 다음 정기 수집을
      확인한다. 마지막 성공 00:36 KST와 Dagster 작업 종료/실제 provider 실패를 구분한다.
      인증·호출 제한을 우회하거나 근거 없이 timeout만 늘리지 않는다.
- [ ] 오피넷 최신 병합 PR #19(`8708f10`, 기본 대기 60초)와 forest 고정 버전
      `39e7acc`의 차이를 반영한다. forest가 `opinet_browser_timeout_ms=30000`을
      명시 전달하므로 의존성 버전만 올려도 대기 정책은 바뀌지 않는다. 9월 28일 배치의
      화면 데이터 대기 실패와 호스트 I/O를 함께 재현·검증하고 수집 성공을 별도로 확인한다.

- [x] weather admin의 인증·server-side proxy·Dagster GraphQL 경계를 forest 전용
      Next.js 패키지로 복제
- [x] 기존 `parking-radar`와 독립된 API/Dagster/UI gateway Compose project 추가
- [x] 고속도로·유가 저장 스냅샷, 수집 상태, Dagster 상태, 허용 경로/세션/CSRF 단위·계약 테스트 추가
- [x] 교통·유가 통합 저장 통계 화면, Apache ECharts 비교 그래프, 열차·도시철도·배편 분리 화면 추가
- [x] `digitie/maplibre-vworld-react` 고정 revision을 사용하는 VWorld React 지도와 항구 시간표 명시 호출 계약 추가
- [x] bbox 기반 저장 장소 지도 요청·절단 안내, 실제 VWorld 타일·모바일 viewport live E2E 계약, vendor tarball provenance 기록
- [x] VWorld 제공 영역 밖 `200/XML FileNotFound`를 공통 provider fallback으로 분리하고,
      submodule·vendor tarball·SRI를 병합된 provider revision으로 동기화
- [ ] 휴게소 기준정보를 3일 Dagster job으로 적재하고 지도 marker의 장소별 아이콘·주유소
      유종/가격 label·viewport cache를 n150에서 검증
- [ ] 후속 P2: 수집량 증가 전 fuel/rail numeric 좌표 bbox 복합 index를 `EXPLAIN (ANALYZE,
      BUFFERS)` 측정으로 설계한다. 현재 지도는 zoom별 전체 최대 900개를 요청하므로 즉시
      PostGIS migration을 강제하지 않는다.
- [ ] 후속 P2: `kind` 없는 legacy 장소 목록의 작은 `limit`에서 세 종류가 공정하게
      반환되도록 API 계약을 별도 버전으로 정리한다. 지도는 종류별 bbox 요청만 사용한다.
- [ ] 후속 P2: 지도 map event test seam으로 zoom 8·10의 종류당 200/300개 예산과, 타일
      오류 뒤 회복 시 안내 해제를 E2E로 고정한다. 현재 initial zoom 7의 종류당 100개,
      선택 중 오류 가시성, 성공 타일은 live E2E가 확인한다.
- [x] ~~후속 P2: VWorld `vworld-tile-error`의 `mapId`를 forest 지도 identity와 대조~~ —
      2026-10-09 `feat/admin-map-maplibre-vworld-react`에서 `vworld-map-web`을 되살렸다. 라이브러리
      `VWorldMapView`가 window `vworld-tile-error`의 `detail.mapId`를 자기 인스턴스 id와 대조한 뒤에만
      `onError`로 넘기므로 지도 사이 혼선이 없다. 회복 시 안내 해제는 `map-overlays.test.tsx`가 단위로 고정한다.
- [x] 2026-10-09 교통 지도 엔진을 `digitie/maplibre-vworld-react`로 되돌리고(#70의 손으로 쓴 셸·style builder 제거)
      Map 마커 겉모양은 유지. #70이 라이브러리 fallback을 우회해 제공 영역 밖 `200/XML` 타일 하나에도
      "타일을 불러오지 못했습니다"를 띄우고 거두지 않던 회귀를 닫았다.
- [ ] P2: 예정 열차 마커의 301역 viewport 절단·늦은 응답 취소·숨김 탭·클러스터 왕복
      조합을 자동 검증한다. PR #43은 목록 왕복에서 지난 열차 숨김과 DB 300역 조회를
      검증하지만 모든 지도 이벤트 조합을 포괄하지 않는다.

- [ ] 후속 P2: VWorld `vworld-tile-error`의 `mapId`를 forest 지도 identity와 대조하고,
      fallback 오류·정상 회복 event를 자동 검증한다. 현재 단일 map instance의 listener
      cleanup과 오류 배너 가시성은 확인됐다.
- [ ] 후속 P2: `NEXT_PUBLIC_VWORLD_API_KEY`가 없는 fallback에서도 저장된 장소 목록을
      실제로 조회·표시하거나, 목록을 표시한다는 문구를 제거한다. 현재 provider fallback은
      map `onLoad`와 children을 mount하지 않아 장소 조회가 시작되지 않는다.
- [ ] 후속 P2: forest deploy script의 stale middleware 보존/제거 조건을 mock으로
      검증하고, versioned release directory의 atomic switch와 remote checkout canonical path
      검증을 설계한다. 현재 build 실패는 `up --force-recreate` 전에 끝나 기존 서비스는 유지된다.
- [ ] cAdvisor `12103`, Prometheus `12102`, Grafana `12104` 전환 후 n150에서 forest
      12301/12302/12305를 배포
- [ ] 두 적대적 리뷰, CI, n150 live E2E 뒤 Draft PR을 머지

### T-043 n150 운영 식별자 개명(airport → forest, ADR-010)

- [x] 저장소 준비(`chore/rename-deploy-identity-forest`): compose `name:`·network·이미지 fallback,
      배포 스크립트 allowlist, Dagster DSN `postgresql+psycopg2://` 허용, release 태그 export,
      임시 개명 guard, 저장소 백업 cron 제거, cutover 스크립트와 가짜 docker 테스트, runbook·ADR-010
- [ ] PR #44 머지 뒤 origin/main으로 rebase, CI, 두 적대적 리뷰, 머지(창 직전)
- [ ] Manager `chore/retire-dedicated-postgres` release를 따로 설치·검증하고 Manager 개명 PR을 준비
- [ ] n150 cutover: `prepare` → `restore-point` → stage → `prebuild` → `window` → `admin` → Manager 설치
      → `finish`(runbook `deployment.md` "운영 식별자 개명 cutover")
- [ ] 72시간 관찰 뒤 정리(은퇴 컨테이너·옛 network·옛 이미지·rollback 태그·은퇴 디렉터리), 후속 PR로
      임시 guard 제거
- [ ] 후속: API 백업 `BACKUP_COMMAND_TIMEOUT_SECONDS`·`BACKUP_STORAGE_LIMIT_BYTES`를 785 MB dump(약 8분)
      DB에 맞춰 검토. Manager forest 백업 역할은 #430으로 설치됐다(16:50·17:15 UTC).
- [ ] 후속(소유자 요구, Manager 변경): 공용 PostgreSQL의 모든 DB에 prewarm — `pg_prewarm`
      preload·`pg_prewarm.autoprewarm=on`·`shared_buffers`(지금 128 MB) 크기. instance 재시작이라
      개명 창과 따로 한다(ADR-010 후속, runbook 전제).

- [ ] 초기 dashboard bootstrap의 간헐 504를 계측한다. 9월 20일 배포 직후 trace에서
      10.232초 timeout을 확인했지만 DB/공휴일/호스트 중 근본 지연 원인은 미확정이다.

`T-034`에서는 `<select>`/`ResponsiveSection`의 `<details>`/
daily-flight-overlay-chart의 토글·체크박스는 테스트 호환성 위험 때문에 의도적으로
native 구현을 유지했다 — `T-035`에서 라우트 구조가 바뀌었지만 이 판단은 그대로
유효하다(재검토 결과 변경 없음). `T-035`가 남긴 후속 미해결 항목(`docs/tasks-done.md`
T-035 참고): 분석 뷰의 브레이크포인트가 860px→1024px(Tailwind 기본값)로 바뀐 것은
의도적이나 별도 공지·테스트는 없음, 라우트 전환 시 analytics 데이터가 캐시되지 않아
`/analytics`↔`/history` 왕복마다 재요청됨, 백업 생성/복원 진행 중 다른 라우트로
이동하면 진행 상태가 사라짐(백엔드 `operation_lock`이 데이터 손상은 막지만 사용자
피드백은 소실). `T-036`이 남긴 후속 미해결 항목(`docs/tasks-done.md` T-036 참고):
라우트 간 analytics 데이터가 캐시되지 않는 문제가 `/history`에도 동일하게 있음(같은
근본 원인, T-035와 동일), 날짜범위 선택 팝오버가 선택 완료 후 자동으로 안 닫힘(수동
닫기만 가능). `T-038`이 남긴 후속 미해결 항목(`docs/tasks-done.md` T-038 참고):
dark-mode 차트/톤 팔레트 미토큰화, `globals.css` 전반의 desktop-first 미디어 쿼리
구조, stock shadcn 프리미티브 3곳의 `transition-all`, 980–1024px 브레이크포인트
경계 전용 회귀 테스트 없음, `/backup`이 여전히 클릭 1번으로 열림(의도적 유지 —
아래 참고). `T-039`가 남긴 후속 미해결 항목(`docs/tasks-done.md` T-039 참고):
새로고침 버튼 tap target이 320px에서 44×42px(WCAG AA 24×24는 통과, AAA
44×44에는 2px 못 미침 — 사소함), `.lot-card-grid`가 숨는 이유(64rem 미디어
쿼리)가 JSX에는 클래스명이 아니라 주석으로만 남아 있어 향후 편집 시 실수로
`lg:hidden`을 다시 붙이면 같은 버그가 재현될 수 있음.

## 완료 조건

이 백로그는 코드·문서·테스트·운영 검증이 모두 끝난 뒤 각 항목을 완료 처리한다.

- [x] PostgreSQL 컨테이너가 healthcheck를 통과하고 애플리케이션이 기동된다.
- [x] 기존 SQLite 테스트와 PostgreSQL Docker 테스트가 모두 통과한다.
- [x] 최근 주차 관측 구간과 마지막 수집 시각이 이전 시스템보다 늦지 않다.
- [x] n150에서 연속 수집이 시작되고 5분 간격의 관측 공백이 발생하지 않는다.
- [x] n150 공개 포트는 API `14000`, web `14001`이며 live E2E는
  `https://pr.digitie.mywire.org`에서 실행한다.
- [x] API 외부 주소는 `https://pr-api.digitie.mywire.org`로 smoke 검증한다.
- [x] 백업 생성·다운로드·복원 UI를 실제 브라우저에서 확인한다. 실제 운영 DB를 덮어쓰는 복원 실행은
  pre-restore backup 보호를 확인한 뒤 별도 운영 승인으로 남긴다.
- [x] 모바일 320/375/414px와 데스크톱 768px 이상에서 가로 스크롤·접근성 회귀가 없다.
- [x] 두 리뷰 에이전트의 critical/major 지적이 해소되거나 근거와 함께 기록된다.
- [x] Draft PR이 CI와 live E2E를 통과한 뒤에만 머지한다.

## 운영 제약 및 미해결 위험

- 현재 Odroid 작업은 배포 런북·ADR-014를 따른다. 과거 SQLite 원본은 전용 내부 API를
  HTTP GET으로만 읽었고, 외부 원본 주소 `https://pr2.digitie.mywire.org`는 cutover 당시
  parking-radar가 아닌 Home Assistant 응답을 보여 원본 검증에 사용하지 않았다.
- HTTP fallback은 공항·주차장·관측 시계열을 보존했지만 raw response와 기존 collection run ID를
  복원하지 않는다. exact SQLite dump가 필요하면 운영자 권한으로 별도 파일을 제공해야 한다.
- 13번의 현재 수집기는 10분 주기로 동작 중이다. n150은 configured 5분 계약과 120초 safety
  buffer(실제 tick 180초)로 운영하며, 공공데이터 API rate limit과 실제 응답 시각은
  `docs/architecture/collection.md`에 기록한다.
- 백업/복원 API에는 별도 인증이 없다. 인터넷에 직접 노출하지 않고 내부망 또는 외부
  게이트웨이에서 접근을 제한해야 한다.

- [ ] Map T4 가격 이력: PR110 구현·검증·머지 완료(주유소 bounded 조회·공통meta·ETag/gzip·cursor/revision, 휴게소501). 운영배포·stale 이력/304/gzip/페이지 계약·기존UI16 수용은 완료다. Map 예시 인계 댓글은 게시했고 소비자 수용·실수집 최신성 회복 뒤 추가 확인이 남았다. T1fuel200/admin 정상자료도 별도 미완이다. [계약](../map-service-price-history.md).

## UI 선행 반영(2026-10-24)

- [ ] 기존 API 호환 관리자 UI의 검증·두 독립 리뷰·관리자 웹 단독 배포와 운영 반응형 수용. [범위](../reports/2026-10-24-ui-first-release.md).

## 2026-11-01 철도·유가 후속

부산 공식 원천·막차 script 파서·파서 버전 복구와 실제 신평 세 운행 기준/PC·모바일 확인은 완료했다. 전체 역 초도 채움은 공식 batch529dd7ef의 이어받기이며 전체 성공으로 바꾸지 않는다. 다음 Opinet 성공 세대 발행 관측도 미완이다.

- [ ] **T-RAIL-COVERAGE-01** — 운영 반영된 도시철도 일일 원장·이어받기의 초기사전 채움 커버리지를
  실제 저장·자료 없음·실패로 정산한다. 일반철도 일일 SUCCESS와 도시철도 전체 저장 완료를 구분한다.
  최초 실행 `926afc53-817a-49ee-be7d-b63c34f013b3`를 중복 실행하거나 중단하지 않는다.
  [운영 결과와 범위](../reports/2026-11-01-rail-daily-fuel-deployment.md).
## 공통 UI 통합 (2026-11-11)

- [ ] 공통 Radix·VirtualTable·LoginForm·상태/폼/폰트 실사용·Doctor 개선과 c8 native/Docker runtime·c9 checker 검증을 통과했다. 통합·리뷰·CI·머지·배포까지 열어 둔다. 검증 원장은 journal과 reports에 기록한다.
