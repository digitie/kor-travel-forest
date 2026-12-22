## 2026-12-12 memswap = mem + 1m(`claude/memswap-plus-1m`)

Manager #690에 따라 세 Compose 파일에서 메모리와 스왑의 총한도를 메모리보다 1MiB 크게 지정했다.
12월 13일 Odroid에서 관리자 웹과 게이트웨이는 한도가 없고 공개 웹은 스왑 여유가 0이었다.
머지 뒤 세 서비스와 Fuel 구성 원천을 함께 점검한다. [MEMSWAP-HOST-SYNC](tasks.md) 참고.

## 2026-12-12 공용 운영 콘솔 채택 PR①(OPS-CONSOLE-ADOPT, 진행 중)

`claude/ops-console-ledger`: Common py dev8 `[ops]` 핀, migration `0064_ops_console`(원장·저장 표, 얼린 DDL), 요청 ID·요청 로그·system 로그·
호출 로그(httpx 기본 transport 훅)·보존 loop. #381 스택은 `{ops}/live`·capabilities·Dagster 브리지·실패 서명·Telegram을 준비한다.
다음은 PR③ `{ops}` REST·동작과 수집 상태 이벤트다. 이후 BFF ticket·관리 UI·Next `/api/dagster/*` 퇴역과 라이브 E2E를
진행한다(Common py dev9·UI 0.2.11 발행 뒤 UI 재핀). 근거는 [journal 2026-12-12](journal.md).
호출 로그는 본문 수신 시간과 부분 읽기 실패를 기록하며, 요청 로그와 500 운영 로그는 같은 요청 ID를 쓴다.

## 2026-12-12 Common py 0.1.0.dev8·UI 0.2.10 핀

`claude/common-ui-0.2.10-dev8`: guard·정책 checkout ref를 Common #119 릴리스 기록 `02d08af`로, 두 frontend의 vendored UI 0.2.10·Tokens 0.1.11, backend 핀을 py 0.1.0.dev8(`060ee844`)로 옮겼다. 화면 코드 변경 없음. 배포는 frontend·admin-web·backend 이미지 재빌드(다음 정기 배포에 함께). [journal 2026-12-12](journal.md).

## 2026-12-12 code server healthcheck heartbeat(H1 2단계)

`claude/h1-code-server-heartbeat`: code server healthcheck이 점검마다 Python+grpc를 띄우던 것을 Common heartbeat 래퍼(같은 프로세스) +
`find -mmin` 신선도 점검으로 바꿨다(판정 규칙 같음). Common py-v0.1.0.dev7(`088fa94`, 앞 컨테이너 실행·앞 부팅 파일로는 escalation하지 않는 수정 + 운영 콘솔 P0)로 고정했다(policy ref는 dev7 릴리스 기록).
배포는 backend 이미지 재빌드 + code server 재생성(`forest.override.yml` 함께). 근거는 [journal 2026-12-12](journal.md).

## 2026-12-13 돌발 응답 잘림 조사 정리(#385)

#383과 #387이 main에 병합됐고 급감 보류와 정상 복구를 회귀 시험으로 확인했다.
다음은 배포 후 3~7일간 [조사 문서의 조회 절차](incident-response-truncation-handoff.md)로 활성 집합의 일시적인 누락을 확인하는 일이다.

## 2026-12-12 돌발 사건 identity(INCIDENT-IDENTITY-SERIESNM) — PR #383 병합

사건 행·상태 이력 이관 `0066_highway_incident_identity`를 Console 원장 0064와 브리지 0065 뒤에 연결했다.
Map의 활성 export 파서는 Forest ID를 읽지 않으며 자체 자연키를 계산한다. 12월 13일 운영 이관 전후 활성 사건은 각각 107건이었다.
 자세한 제약은 [런북](runbooks/deployment.md#돌발-사건-이력-재구성-pr-383)을 따른다.

## 2026-12-12 HTTP healthcheck curl exec(H1 1단계)

`claude/h1-http-probes`: backend·frontend·admin-web·fuel-web·gateway healthcheck이 점검마다 Python/Node를 띄우던 것을 같은 curl argv(exec)로
바꿨다(판정 같음, UI runner 이미지 +5.4MB). 근거·검증은 [journal 2026-12-12](journal.md). 배포는 frontend·admin/fuel web 이미지 재빌드와
compose 재적용(backend는 compose만). **UI 이미지보다 compose가 먼저 올라가면 curl이 없어 unhealthy** — 같은 배포에서 함께 올린다.
2단계(code server heartbeat)는 Common 릴리스 뒤(tasks H1-HEARTBEAT).

## 2026-12-12 고속도로 돌발 최근 행·교통 이력 쌍 조회(T5)

`claude/t5-highway-db-hotspots`: 배포 직후 forest DB 시간 1~3위 정리. 돌발 저장의 최근 행 조회가 identity 전체 이력을 window로 읽던 것(운영
20~34초·호출당 약 550 MiB — KREX `seriesNM`이 응답 안 순번이라 identity당 이력 수천 행)을 identity마다 유일 키 인덱스 `LATERAL … LIMIT 1`로,
교통 이력 `(identity_key, observed_at) IN (400쌍)` 조회(계획 60~90 ms·6번째 실행 일반 계획 생성 약 2.6초, 분할 11개 × 400갈래 OR)를 관측 시각마다
`observed_at = $t AND identity_key = ANY($keys)`(시각 4개 이하, 운영 보통 1개) 또는 배열 `unnest` 조인으로 바꿨다. 운영 이득: 돌발 약 1,500~2,500배
(12~14 ms), 교통은 계획 시간·스파이크 제거 + 버퍼 1,600 → 253(시각 묶음). 스키마 변경 없음(이미지 배포만). `highway_traffic_current`에는 FK가 없다(0059가 정리). 근거·전후
측정은 [journal 2026-12-12](journal.md). 남은 것: identity 설계(INCIDENT-IDENTITY-SERIESNM), 배포 뒤 확인(HIGHWAY-HOTSPOT-T5-VERIFY).

## 2026-12-12 7일 시계열 칸 표 읽기(0063)·범위 통계 후보 문장(T4)

`claude/t4-analytics-payload-fuel-plan`: 공항 run마다 사전집계 payload 본문을 약 172행 다시 쓰던 것(운영 10.8 ms × 74만 회, 7일 시계열 9 KB
TOAST + `generated_at` 때문에 늘 다른 digest)을 줄였다 — 7일 시계열은 항목을 저장하지 않고 읽을 때 칸 표(새 공항 칸 합계 표)에서 만들고,
payload에서 생성 시각을 뺐다(응답은 행을 쓴 시각). 응답 JSON은 같다(무작위 동등성 + 로컬 before/after 바이트 비교). 범위 통계·화면 최저가
·필터 지역 카드 문장은 공개 세대를 고정 매개변수로 읽는다(0060 뒤 실제 계획 문제는 없음 — 중립 변경). 근거·전후 측정은 [journal 2026-12-12](journal.md),
배포는 [deployment.md](runbooks/deployment.md) "0063 단독 배포"(운영은 0062 — 2026-12-12 배포, quiesce 필수). 배포 뒤 확인: 첫 공항 run
`rollup.airport_slots_backfilled: true`, payload UPDATE run당 약 60회.

## 2026-12-12 Dagster 런타임 kortravelcommon 이관(py 0.1.0.dev5)

`claude/common-dagster-runtime`: `app/dagster/runtime.py`를 지우고 `kortravelcommon.dagster_runtime`을 쓴다(같은 이름·의미, 공용 판은 job 수준
`op_retry_policy` 대기도 `RETRY_WAIT_EXECUTOR`로 보낸다 — forest job에는 그런 정책이 없어 executor는 같다). 이미지 앱 소스 컴파일은
`kortravelcommon.build_bytecode --stdlib --source /app/app`(checked-hash, 결과 같음). admin 실패 진단의 stale 단계 이름
`weather_short_forecast_retention`(weather #345가 job 제거)을 지웠다. 핀은 `py-v0.1.0.dev5`(common #109 병합 커밋 `8216eeb`),
policy ref는 발행 기록 병합 커밋 `f300405`. 다음 한 작업: PR 병합 → 이미지 재빌드·배포. [상세](journal.md)

## 2026-12-13 토요일 KRIC 시간표 누락(SRCH-058, #384)

토요일 저장본이 없는 역은 기본적으로 미수집을 유지한다. 대체 안내가 가능한 소비자가 `allow_holiday_fallback=true`를 요청하고
달력상 토요일에 같은 역의 KRIC 시도가 `no_data`이면 휴일표를 참고용으로 제공한다. PinVi는 별도 지원 전까지 기본값을 유지한다.
공개 API와 service export의 `day_code=7`은 유지한다. 대체 시 `served_day_code=9`, `day_fallback=saturday_uses_holiday`이며
다음 열차는 계산하지 않는다. 관리 화면에서도 휴일표임을 안내한다. DB 변경은 없다.
후속 확인은 [RAIL-SATURDAY-HOLIDAY-VERIFY](tasks.md), 판정 규칙은 [시간표 계약](architecture/kric-timetable.md)을 따른다.

## 2026-12-11 주차 분석 사전집계 누적 집계(0062)

`claude/parking-analytics-incremental`: 공항 수집 run마다 공항별 원본 21일을 다시 읽던 사전집계 갱신(forest DB 누적 4위 22,093초 + 캐시 UPDATE
7,958초)을 바뀐 관측 범위만 다시 계산하는 누적 집계 표로 바꿨다. API 출력은 같다(무작위 동등성 시험). 근거·전후 측정은 [journal 2026-12-11](journal.md),
배포·롤백은 [deployment.md](runbooks/deployment.md) "0059~0062 묶음 배포"(2026-12-12 운영 반영, 0062 단계 요약은 "주차 분석 누적 집계" 절, 첫 갱신 한 번이 22일 재구성).
배포 뒤 확인: `pg_stat_statements`에서 21일 원본 조회 호출이 0, 갱신 첫머리 `analytics_caches` SELECT 평균, `parking_analytics_dirty` 행 수.

## 2026-12-11 유가 통계 조인·point 인덱스·기준정보 지문(0060·0061)

`claude/fuel-stats-perf`(#369): `fuel_statistics_points.fuel_station_id`(DB 계산 STORED 열) 조인으로 공개 가격 분포 시군구 등급 문장의
곱 조인(운영 37.8초) 제거, point 기본키를 (source, generated_at, product_code, station_key)로 바꾸고 세대 인덱스 둘 삭제(4 → 2), point
INSERT를 배열 `unnest` 묶음(세대당 3만 → 31문장), 기준정보 입력 revision 공유 memo 표 `reference_export_revision_memos`(5분 준비 op가
run마다 철도·버스·여객선 입력 전부를 다시 해시하던 것; trigger가 모두 켜져 있을 때만 쓴다). alembic은 이제 버전마다 commit한다.
근거·전후 측정은 [journal 2026-12-11](journal.md). **운영은 0058이라 0059·0060·0061을 한 번에 올린다** — [deployment.md](runbooks/deployment.md)
"0059·0060·0061 묶음 배포"(전부 quiesce, 다시 실행·0058 롤백 절차). 배포 뒤 확인: point 인덱스 크기, `pg_stat_statements`의 등급 문장·지문
문장 평균·호출 수, 범위 통계 후보 문장(tasks DB-PERF-FOLLOWUP).

## 2026-12-11 DB 불합리 쓰기 정리(0059)

(운영 반영은 0060·0061과 묶는다 — 위.) `claude/db-perf`: 영수증 대상별 조회 인덱스, 유가 원본 행의 원본 JSON 열(수집별 원본 이력 — 소유자가 2026-12-11 손실 수용)·쓰기 전용 인덱스·FK 삭제와 표 재작성, 최신 유가 HOT, 돌발 저장 묶음
처리(근거·전후 측정은 [journal 2026-12-11](journal.md)). 배포·롤백 절차는 [deployment.md](runbooks/deployment.md) "0059" 절(유가 수집 밖 시간, forest 전부 `pause`→`drain`, 롤백은
반드시 downgrade 0058 뒤 옛 이미지). 배포 뒤 확인: `pg_stat_user_tables`에서 `fuel_latest_prices` HOT 비율, `fuel_price_snapshots` 크기, `pg_stat_statements`의
`raw_api_responses` 대상 조회 평균.

## 2026-12-11 전국주차장 수집 점검 — 장애 아님

`datagokr_parking_lots`의 마지막 성공 2026-12-03 20:24 UTC는 월 1회 schedule(매월 4일 04:45 KST)의 정상 결과다(`claude/t3-public-parking-collection`). schedule `RUNNING`, 다음 실행 2027-01-04 04:45 KST. 코드 변경은 run group 고정 시험과 문서뿐이고 배포 필요 없음. 근거는 [journal](journal.md).

## 2026-12-11 Dagster run당 프로세스 줄이기·5분 수집 통합

모든 forest job이 `in_process` executor이고, 공항·고속도로 5분 수집은 `realtime_collection_job` 한 run에서 독립 사슬로 돈다(`claude/dagster-run-overhead`). 배포는 backend·dagster code server·관리 웹 재빌드, 마이그레이션 없음. 옛 job 이름의 Dagster 실행 이력은 새 job 아래로 이어지지 않는다(내부 시험 단계라 이관하지 않음). 배포 순서는 transport #366 → Manager #682(watchdog job 이름). 배포 후 확인: `realtime_collection_job` 하루 run(상한 288), run 생성 → 끝 p50, odroid 부하 평균. 근거는 [보고서](reports/2026-12-11-dagster-run-overhead.md).

## 2026-12-11 일반 주차장 지도 화면 범위 조회

관리 화면 일반 주차장 첫 지도가 목록 첫 페이지 100곳(대구) 대신 화면 범위의 저장 주차장을 보인다(`claude/parking-map-viewport`). 배포는 관리 웹(forest-admin-web) 재빌드, backend 변경·마이그레이션 없음.

## 2026-12-11 KRIC "데이터 없음" 역 7일 보류

저장본 없는 역·요일이 KRIC 두 조회 모두 03이면 7일 뒤에 다시 묻고, 그 재확인은 만료된 저장본 갱신 뒤로 미룬다(`claude/kric-no-data-backoff`). 배포는 backend·dagster code server 재빌드, 마이그레이션 없음. 배포 후 확인: 다음 실행들의 `stored_snapshot_count`가 0보다 크고 저장본 2,015개의 `collected_at`이 다시 24시간 안으로 들어오는지 본다.

## 2026-12-10 고속도로 소통 집합 급감 방어

KREX 0405가 count 일치 1~3행 응답을 내면 current 소통 집합을 지우지 않고 실패로 남긴다(`claude/krex-flow-shrink-guard`). 배포는 backend·dagster code server 재빌드, 마이그레이션 없음. 소통이 6시간 넘게 실패하면 급감도 재조회 두 번이 같은 건수일 때 받으므로 실제 집합 감소는 스스로 풀린다. 배포 후 수집 상태에서 `flow set shrank` 실패 빈도를 본다.

## 2026-12-10 KRIC 시간표·김포 비행편 수집 복구

python-kric-api #17·python-krairport-api #19 머지 후 backend 핀을 올린다(`claude/kric-kac-collection-fix`). 배포는 backend·dagster code server 이미지 재빌드만 필요하고 마이그레이션은 없다. 배포 후 확인: KRIC는 첫 실행이 12-03 이후 미저장 역에 예산을 먼저 쓰므로 실행 상태 `success`만으로는 부족하다. 2~3회 실행에 걸쳐 `stored_snapshot_count`(또는 `alternate_stored_snapshot_count`)가 0보다 크고 48시간 커버리지가 오르는지 본다. 비행편은 `/v1/flights/status?airport_code=GMP`가 `success`인지와 첫 조회 소요 시간(45초 상한, 김포 약 8회 호출)을 기록한다.

## 2026-12-09 공개 주유소 상세 재배치

운영 반영 대상은 backend와 fuel-web이다. DB 마이그레이션은 없다. 내용은 [journal 2026-12-09](journal.md).

## 2026-12-07 공개 유가 지도 조작 버튼과 주유소 상세

현재 위치는 지도 왼쪽 아래, 통계·최저가순·지역 이동은 접을 수 있는 왼쪽 위 도구에 있다(2026-12-08). 지도 오른쪽 아래의 확대·축소 버튼은 각 22px다. 지도와 목록에서 같은 상세를 열고 주유소 이름 아래 한 줄에서 가격과 등급을 확인한다.

목록 행의 동그라미 버튼과 주유소 상세 머리글 맨 왼쪽의 위치 아이콘은 직전 위치(화면 안에 현위치 점이 있으면 현위치)와 주유소가 함께 보이도록 옮기고, 필요할 때만 축소한다. 목록에서 이름을 누르면 상세를 열고, 상세에서 이동하면 팝업이 닫혀 지도가 보인다.

## 2026-12-07 공개 유가 지도 최저가순 정렬

기본 지도에서 최저가순 목록을 열어 둔다. 목록은 따로 접을 수 있고, 주유소를 선택하면 기본 상세 맨 위에서 주소 공유·복사와 길찾기를 이용한다. 가까운 화면은 지도 중심 반경 5km, 가로 또는 세로의 중심에서 가장자리까지 5km가 넘는 화면은 보이는 영역 전체를 조회한다. 지도 묶음 개수와 무관하게 유종별 가격, 같은 가격에서는 중심과의 직선거리 순으로 모든 결과를 페이지로 읽는다.

## 2026-12-06 공개 유가 지도 주변 최저가

공개 Fuel에서 현재 위치 반경 10km의 유종별 가격순 10곳을 조회한다. 동률은 직선거리순이다. 운영 반영 대상은 backend, 공개 Fuel API gateway, fuel-web이다. DB 마이그레이션은 없다.

## 현재 상태 — 2026-12-04 고속도로 반복 관측 무쓰기·current 집합 표(0058)

- `claude/highway-unchanged-no-rewrite`: 원천이 멈춘 주기의 이력 UPDATE와 current 전 행 재기록을 없앤다. 근거·WAL 계산은
  [journal 2026-12-04](journal.md). 배포(Codex): 고속도로 짧은 quiesce → one-shot `migrate`(0058, 수 초) → 곧바로 `deploy-prebuilt`
  → restore(그 수 초 동안 옛 API의 T2 `/highway-traffic/current`는 500). 롤백은 quiesce → `downgrade 0057_highway_partition_cutover`
  → 옛 이미지(새 수집기가 도는 동안 downgrade하면 NOT NULL `generation`에 INSERT가 막힌다). 공개 이력 `collected_at`은 처음 저장·정정 시각.
- 원천 정체(배포 뒤 약 1시간 같은 관측)는 KREX 응답 자체였다(본문 `updated_at` 한 값) — 수집기 문제 아님.

## 현재 상태 — 2026-12-04 Common py 0.1.0.dev4 핀(주소 갱신 sensor)

Common `has_work` count 전환(#107, `ebae0766`)으로 핀을 올린다(코드 변경 없음). 남은 일: Common #108 병합 뒤 CI Python policy ref를 그 병합 커밋으로 바꾸고 병합·배포, 배포 뒤 T3 reference 산출물 1회 재생성 확인, `pg_stat_statements`로 `has_work` 회당 약 8.5천 블록 확인.

## 현재 상태 — 2026-12-04 고속도로 관측 이력 분할·보존(0056·0057)

- `claude/highway-traffic-partitions`(0055 PR 위에 쌓음): 0056이 기존 표에 전환 시각 CHECK를 달고 검증(온라인), 0057이 FK를 짧게 지우고
  기존 표를 첫 분할로 붙인다. 매일 `highway_retention_job`이 분할을 미리 만들고 35일 지난 분할(기존 표 포함)을 떼어 지운다. 돌발·고속도로
  원본 응답도 보존 기간(100·35일) 뒤 지운다. 근거는 [journal 2026-12-04](journal.md), 묶음 배포 계획(창 A→B→C)은 PR #351 본문.
- 다음 한 작업: 배포(Codex) — [runbook](runbooks/deployment.md) "고속도로 이력 … 배포". 창 B 이미지는 main HEAD(0055)가 아니라
  `5835aa81`(head 0054)로 빌드한다. C0(`4e262235`, 0055, 짧은 quiesce) → C1(#351 이미지로 `alembic upgrade
  0056_highway_partition_bound`만 온라인, 10~40분, 그 사이 backend 재시작 금지) → C2(48시간 안, forest 수집기 전부 짧은 quiesce,
  0057 + `deploy-prebuilt`). 롤백은 하루 분할 `(id)` CIC + DEFAULT 분할 + stamp 0055. T+35일에 기존 표 약 37 GB가 빠진다.

## 현재 상태 — 2026-12-04 고속도로 관측 행 원본 제거(0055)

- `claude/highway-drop-raw-item-json`(0054 PR 위에 쌓음): `highway_traffic_snapshots.raw_item_json`을 지운다. 원본은 실행마다
  `raw_api_responses` 응답 본문에 있다. 근거·운영 대조는 [journal 2026-12-04](journal.md).
- 다음 한 작업: 창 C(0054 배포 24시간 이상 뒤, #351과 함께)에서 배포(Codex). 직전에 PR 본문의 전수 대조 질의를 다시 돌린다(실행 응답
  없는 관측 0이어야 함). quiesce(고속도로 수집 정지) → 새 이미지 one-shot `migrate`(즉시, 잠금 5초 × 재시도) → `deploy-prebuilt` → restore.
  migrate와 교체 사이에는 옛 backend의 `/forest/highways/traffic`이 실패한다. 롤백은 `alembic downgrade 0054_highway_uq_time_first`(빈 열
  추가, 즉시) 뒤 옛 이미지.

## 현재 상태 — 2026-12-04 고속도로 유일 키 시간 우선(0054)

- `claude/highway-unique-reorder`: `uq_highway_traffic_snapshot`을 `(source, observed_at, identity_key)`로 CONCURRENTLY 재생성·교체하고
  `ix_highway_traffic_observed`를 지운다. 근거·합성은 [journal 2026-12-04](journal.md), 배포 절차는 PR 본문.
- 다음 한 작업: #345~#348 배포 창 A에서 24시간 이상 지난 뒤 배포(Codex, 창 B). 새 이미지 one-shot `migrate`(운영 CIC 40~120분·
  임시 최대 약 7 GB(남은 190 GB), 수집은 계속, `pg_stat_progress_create_index`로 진행 확인, 그동안 backend 재시작 금지) 직후
  `deploy-prebuilt`. 제약 교체는 잠금 5초 × 최대 24번 재시도. 끊기면 invalid `uq_highway_traffic_snapshot_tf`를 `DROP INDEX
  CONCURRENTLY` 뒤 재실행. 롤백은 `alembic stamp 0053_hot_scan_indexes`(downgrade 금지). 배포 뒤 `kor_travel_geo`의
  `pg_stat_statements`(forest dbid)로 고속도로 INSERT의 행당 WAL(기준 6.95 KB)·FPI(0.89)를 잰다. 후속: 원본 열 제거, 보존(분할).

## 현재 상태 — 2026-12-03 HOT-SCAN 인덱스 정리(0053)

- `claude/hot-seqscan-indexes`: `collection_runs (status, id)`·`(trigger, started_at)` 추가, 고속도로 스냅샷의 쓰지 않는 인덱스 2개 삭제
  (모두 CONCURRENTLY). 근거·합성 전후·후속 제안은 [journal 2026-12-03 HOT-SCAN](journal.md).
- 다음 한 작업: 배포(Codex). 한가한 창에 one-shot `migrate`를 새 이미지로 돌린 직후 `deploy-prebuilt`. 롤백은 새 인덱스 2개 DROP
  CONCURRENTLY + `alembic stamp 0052_run_field_completeness`(downgrade 금지, PR #345 본문). 배포 뒤 `pg_stat_user_tables`의
  `collection_runs.seq_scan` 증가가 멈췄는지, 새 인덱스 idx_scan, 고속도로 WAL 증가율을 본다(forest DB에는 pg_stat_statements 없음). 후속: 유일 키 시간 우선 재생성, `fuel_price_snapshots.raw_item_json` 중복 제거, common `has_work`.

## 현재 상태 — 2026-12-03 admin 격리 E2E 갱신 + PR CI

- 격리 spec(`npm run test:e2e`)을 현재 UI로 갱신했다: loopback에서 206 통과·0 실패(223 skip = env gate 시험 + 알려진 UI 결함 fixme 4).
  `forest-admin-isolated-e2e.yml`이 admin frontend·parking-ui 변경 PR마다 2 shard로 돈다(`claude/admin-isolated-e2e-ci`, PR #336).
- 다음 한 작업: #336 CI 녹색 → 머지(#333은 main 머지됨, base를 main으로 바꿈). fixme 4건(coarse 칩 해제 24px·drawer 로그아웃 30px·빈 검색 결과 aria-live·긴 출처
  옵션 줄바꿈)은 UI 수정 거리([journal 2026-12-03](journal.md)).

## 현재 상태 — 2026-12-03 통합 교통 통계 미적중 상한(`perf/forest-statistics-days`)

- `GET /v1/forest/statistics` 캐시 미적중이 기간 전체를 다시 집계하던 것을 부분 집계 재사용으로 바꿨다(유가: 유가 세대 안
  수집 시각별, 교통·돌발: 3시간 넘은 하루·오늘 정시 구간, TTL 10분/6시간). 계약·OpenAPI·migration 변경 없음. PR #335 열림
  (머지·배포 안 함), 적대 리뷰 2인 반영.
- 다음 한 작업: CI → 리뷰 → 배포(Codex) 뒤 공개 `days=1..10` 재측정. 운영 `fuel_price_snapshots` VM 상태(`relallvisible/relpages`) 확인.

## 현재 상태 — 2026-12-03 휴게소 기준정보 축소·자연키 붕괴 가드

- `claude/rest-area-reference-keep-guard`: 90% 미만 축소(36시간 해제)·노선/방향 붕괴(확인 설정 전까지) 실행을 거부해 지도 집합을 지킨다.
- 다음 한 작업: CI → 머지 → backend·code-server 배포. 원천이 정말 노선·방향을 없애면 acknowledged 설정으로 받는다.

## 현재 상태 — 2026-12-03 admin live E2E 수용 spec만으로

- live 워크플로가 `npm run test:e2e:live`(수용 spec 7파일 304건)만 돈다. 격리 회귀는 loopback 전용(`npm run test:e2e`).
- 다음 한 작업: 머지 뒤 배포 SHA로 `forest-admin-live-e2e.yml` 수동 실행 → 녹색 확인. 이어서 격리 spec 129건 갱신과
  격리 e2e CI job 추가([journal 2026-12-03](journal.md)).

## 현재 상태 — 2026-12-03 지도 휴게소 중복(옛 키) 제거

- 지도·목록 휴게소를 마지막 성공 수집 세대만으로 제한(`claude/rest-area-map-current-set`). 운영 공개 지도는 지금 430행(215곳 중복).
- 다음 한 작업: CI → 머지 → backend 배포 → `GET /v1/forest/features/places?kind=rest_area&limit=900`의 `total`이 215인지 확인.

## 현재 상태 — 2026-12-02 공항 주차 해석을 python-krairport-api로

- `refactor/parking-via-krairport` PR #330 열림(머지·배포 안 함). python-krairport-api main `debdd64`(#18 머지 포함)에 핀.
  `parsers.py` 삭제, `parking_records.py`는 저장 도메인만. migration·API 계약·frontend 없음.
- 다음 한 작업: #330 CI → 머지(#327과 같은 krairport SHA, 나중에 머지되는 쪽이 lock 재생성). 배포 뒤 첫 `incheon_fee` `parse_status` 확인.
  인천 요금 실응답 표본이 없다(로컬 키 미승인) — 운영 첫 수집에서 `incheon_fee` `parse_status`를 확인할 것.

## 2026-11-28 — Common 0.2.8·Python dev3 반영

- 공개·관리 UI의 Common 배포 산출물과 백엔드 Common 핀을 맞췄다. 관리 Dagster 실행 상세는 공통 오류 로그 필터를 사용하고 기존 처리 내역 조회와 취소·재시도 계약을 유지한다.
- 다음 작업은 운영 배포 전 사용자 일정 확인 및 별도 배포 검증이다.

## 2026-11-28 — 개인 유가 플러그인 VWorld 지도

웹 루트의 목록 전용 연결 누락을 수정하고 공식 AppBridge로 같은 위젯을 연결했다. fuel과 동일한 maplibre-vworld-react로 교체해 실제 PC/모바일 VWorld 지도·반경·가격 마커를 확인했다. WSL/Docker 집중검증·독립 재확인 완료, Native CI/이미지 적용과 Site 게시 결과는 별도다. [원인·검증·범위](reports/2026-11-28-fuel-plugin-vworld-map.md). Forest 운영 변경0.

## 2026-11-28 — 주변 유가 MCP Apps UI와 주유소 공유

네 유종 UI(등유 제외), 위치 동의·반경·가격/거리 정렬·지도/목록·지역 비교와 목적지 링크·공유를 구현했다. 로그인 없는 주유소 상세는 기존 fuel web의 고정 BFF 읽기와 저장 행 검증을 사용한다. 마이현대는 OS 장소 공유이며 차량 API·임의 deep link는 없고 실제 앱 수신은 미검증이다. WSL/Docker 집중시험과 두 독립 리뷰 수정·재확인, n150 PC/모바일 캡처를 마쳤다. [계약·검증·제한](reports/2026-11-28-fuel-mcp-app-ui.md). 다음은 최종 CI·소스 머지와 기존 개인 플러그인 게시 정산이다. Forest 운영 이미지·DB·수집·환경은 바꾸지 않았다.

## 현재 상태 — 2026-12-02 비행편을 python-krairport-api로만(자체 HTTP·파서 제거)

- KAC·인천 모두 `KrairportClient.flight_status()`의 typed `Flight`를 쓴다. 인천 자체 파서·옛 KAC XML/ODCloud 파서·샘플 XML 빌더 삭제.
  공개 `/v1/flights/status`와 `/v1/service/exports/airports/{IATA}/flights` 계약(필드·source·status)은 그대로다.
- 값이 바뀌는 곳(인천): 하루 전체(전에는 첫 500행만 — 대략 정오까지), 공동운항 묶음이 원천 대표 운항편 기준(전에는 시각·노선 추정으로
  다른 운항을 합쳤다), 행 하나의 구조 이탈도 `upstream_error`(전에는 그 행만 조용히 버렸다), 인천 호출이 하루 2회 → 약 4회.
- 적대 리뷰 2인 반영(같은 PR): 행 이탈은 라이브러리가 그 행만 버리고 세며(forest는 WARNING), `upstream_error` 60초 캐시,
  공개 경로도 오늘 ±1일, 캐시 LRU 128, 동시 4·초당 4 공유 한도, 조회 45초 상한, GW 23(초당)은 30초·22(일일)는 1시간 보류.
  인천은 `inqtimechcd=S`(예정시각 기준)로 바꿔 전날 밤 일찍 떠난·자정 넘긴 지연편도 들어온다.
- 머지 순서: krairport #17(drift guard) → #16(비행편) → #18(주차·요금)이 모두 머지됐고, transport #327은 그 셋을 담은 krairport main
  `debdd64`로 다시 핀했다(임시 핀 없음).
- 다음 한 작업: #327 live E2E(인천 오버레이 마커 약 500 → 약 1,079) → 머지·배포(Codex).
## 현재 상태 — 2026-12-02 수집 필드 채움률 품질 게이트

- 휴게소 3종·전국주차장·KRIC 역사 위치파일 수집이 저장 배치의 선언 필드 채움률을 `collection_runs.field_completeness`에 남기고
  degraded(100% null·붕괴·설정값 초과 하락)를 `/v1/forest/providers`·Dagster metadata/태그/경보 줄로 올린다. 기본은 export를 막지 않는다.
  migration `0052_run_field_completeness`(열 + 부분 인덱스), 설정 `COLLECTION_FIELD_COMPLETENESS_MAX_DROP`(0.3)·`_BLOCKING`(false)·
  `_REBASELINE_RUNS`(3)·`_ACKNOWLEDGED_CSV`. 적대 리뷰 2인 반영 완료, PR #326 Draft. 라이브 E2E는 조정자가 준비.
  [collection.md](architecture/collection.md#필드-채움률-품질-게이트2026-12-02).
- 다음 한 작업: 배포 전 Codex가 collection.md의 읽기 전용 SQL(전국주차장·KRIC 역사)을 운영에서 확인 → 라이브 E2E → 머지 →
  배포(backend·code-server 이미지, migration 0052) → 첫 실행 뒤 각 원천 보고서 확인. PR #324(krex 핀)가
  먼저 들어가지 않았다면 휴게소 기준정보가 첫 실행부터 `degraded`로 보이는 것이 정상이다.

## 현재 상태 — 2026-12-02 공휴일을 kasi `holiday_month()`로만 조회

- forest 자체 공휴일 파서를 지우고 kasi `holiday_month()`(kasi main `132ff7c2`, main 핀과 같음)를 쓴다(PR #325
  `refactor/holidays-via-kasi`). migration·API 계약·frontend 없음.
- 다음 한 작업: PR #325 적대 리뷰 2인·머지 → backend·code-server 이미지 배포(배포는 별도 지시).

## 현재 상태 — 2026-12-02 원천 형식 변경(schema drift) 감지

- forest가 직접 읽는 VWorld 응답 키 검사, SDK 모델 → DB 매핑의 조용한 null 제거(KRIC 시간표 실패, 휴게소 미매핑 코드는 표시·집계), 수집 실행 기록에
  라이브러리 `*SchemaDriftError` 메시지. migration·API·frontend 없음. **PR 열림**(`fix/parser-schema-drift`).
- 다음 한 작업: PR CI·리뷰 → 머지. 라이브러리별 drift PR이 머지되면 핀 올림 때 수집 실패 메시지 확인.

## 현재 상태 — 2026-12-02 공항 상세·도시철도 역 시간표 service export

- `/v1/service/exports/airports/{iata}/flights`·`/airports/{iata}/parking`·`/rail-stations/{identity_key}/timetable`. 첫 소비자
  PinVi 서버(직접). 계약 [service-airport-detail.md](service-airport-detail.md)·[service-rail-station-detail.md](service-rail-station-detail.md).
  migration·frontend 없음. **PR #323 열림**(`feat/airport-rail-detail-exports`). 적대 리뷰 2인 APPROVE_WITH_CHANGES 반영 커밋:
  gateway 상세 시트 몫(`forest_export_detail` 8, 중첩 location — Map paging 몫 6과 분리), 요일×시는 사전집계만(없으면 null),
  비행편 single-flight를 서비스로 옮겨 공개 경로와 공유·오늘 아닌 날짜 30분 캐시·예상 밖 예외 503·종료 때 취소, 역은 membership 확인.
- 다음 한 작업: PR #323 CI·머지 → backend 이미지 + API gateway(12301 template) 배포 → PinVi 서버 호출(allowlist·토큰 배포는 운영).

## 현재 상태 — 2026-12-02 Map용 주유소 가격 등급·지역 비교 export

- `/v1/service/exports/fuel-stations/{station_key}/price-distribution`(T4, 주유소 요약 포함). 첫 소비자 PinVi 서버(직접).
  계약 [service-fuel-station-detail.md](service-fuel-station-detail.md)(PinVi 직접 호출 포함). migration·gateway(접두어 location 그대로)·frontend 없음.
- 다음 한 작업: PR #322 CI·머지 → backend 이미지 배포 → PinVi 서버 호출(allowlist·토큰 배포는 운영, 호출 구현은 PinVi 소유).

## 현재 상태 — 2026-12-01 주차 보관 적재 매일 실행

- 배포(Codex 담당): code-server 이미지(`parking_statistics_archive_job_schedule` cron만 바뀜, instigator 집합은 같아 T-DEPLOY-02 절차 사용 가능).
  migration·backend API·gateway·frontend 없음.
- 배포 뒤 운영 담당: 새벽에 1회 수동 backfill(`parking-retention.md` "1회 수동 backfill"). tasks.md PARKING-ARCHIVE-BACKFILL-20261201.

## 현재 상태 — 2026-12-01 배포 뒤 확인 1차

- 읽기 전용 확인으로 3개 완료(FUEL-PRUNE-BACKLOG·RECOVERY-SENSOR-STALL·FUEL-HISTORY-P2-VERIFY), 나머지는 중간 결과를 tasks.md에 적었다.
- 배포(Codex 담당): backend 이미지만 — `export_smoke.py` T1에 `/rest-area-food`가 들어간다. 휴게소 먹거리 수집이 실패·stale이면 이 경로가
  503이고 smoke가 T1 미가용(5) 경고를 낸다(배포 성공·롤백과 무관). migration·gateway·frontend 없음.
- 소유자 결정 2건 반영(PARKING-ARCHIVE 매일, LIVE-E2E 신선도 20분·`partial_success` 수용 — #320).
- 다음 한 작업: 12-05 COLLECTION-STATE-LOCK·DAGSTER-RUNTIME-PRIORITY 1주 재확인, P1 MAP-CALL-BASELINE·DASHBOARD-STATS-OFFLOAD 측정.

## 현재 상태 — 2026-11-30 배포 전후 pause·drain·restore 스크립트(T-DEPLOY-02)

- 배포 담당은 Odroid 배포 때 `scripts/dagster-forest-quiesce.py` snapshot→pause→drain→apply→restore를 쓴다(`deployment.md`).
  snapshot의 `instigators`가 Manager receipt 값이다. 첫 실사용 결과는 T-DEPLOY-02-FIRST-USE로 받는다.
- 관리자 UI 비밀번호는 바꾸지 않는다(소유자 위험 수용, T-SEC-UIPW-01 종료). 이 절차는 release의 instigator 집합이 운영과 같을 때만 쓴다.

## 현재 상태 — 2026-11-30 DEPLOY-COMPOSE-DRIFT 해소

- 08:58 UTC 재배포(frontend는 재생성 없이 상한만) 뒤 운영 컨테이너 메모리 상한(512m·2560m·384m)과 빠졌던 환경 키 8개가 main과 같다. 호스트 앱 폴더 compose도 main과
  같다. 재생성은 계속 Manager stdin 렌더(`config_files=-`)라 런북 금지는 "Manager 경로가 기본"으로 완화했다(`.release-sha`만 10-27 값).
- 다음 한 작업: FUEL-STATIONS-EXPORT-SLOW 소비자 쪽 후속(Map 저장소), 하루 뒤 fuel-stations `slow_request` 비율 재확인.

## 현재 상태 — 2026-11-30 export 전용 느린 요청 임계(EXPORT-SLOW-THRESHOLD)

- backend `ReadTimingMiddleware`: `/v1/service/exports/*`는 `SLOW_EXPORT_THRESHOLD_MS`(기본 5000) 이상만 `slow_request`. 화면 경로는 1000 그대로.
- 배포(Codex 담당): backend 이미지와 `docker-compose.shared.yml` 동기화(`deploy-prod.sh` 소스 동기화 포함). 운영 `.env.prod`에 값이 없어도
  기본 5000이 쓰인다. 값을 바꾸려면 새 compose가 호스트에 있어야 env가 컨테이너에 닿는다. migration·gateway·frontend 없음.
- 다음 한 작업: FUEL-STATIONS-EXPORT-SLOW의 소비자 쪽 후속(Map으로 추정, 수집 세대가 바뀔 때만 전수 — 수집 시각 대조 미확인).

## 현재 상태 — 2026-11-29 FUEL-HISTORY-VERIFY 완료

- 시군구 통계(실제 유종) 공개 GET 중앙값 0.5~0.6초, 배포 뒤 유가 통계 `slow_request` 2건(기동 직후·첫 회).
- 다음 한 작업: FUEL-STATIONS-EXPORT-SLOW(`/service/exports/fuel-stations` 중앙 2.7초·최대 11.8초, slow_request 285/342건).

## 현재 상태 — 2026-11-28 공개 유가 시군구 통계: 한글 키 정렬 collation(FUEL-SIGUNGU-COLLATION)

- backend `fuel_statistics_page`만: 범주 키 정렬·기본 범주 최솟값을 `COLLATE "C"`로, CTE `DISTINCT` 제거. migration·gateway·frontend 없음.
  응답 목록·기본 범주가 가나다(코드포인트)순으로 바뀐다. 운영 PG 버전 문서 오류(16 → 실제 18.6) 정정 포함.
- 배포(Codex 담당): backend 이미지. 다음 한 작업: 배포 뒤 FUEL-HISTORY-VERIFY(시군구 실제 유종 TTFB 0.5초 안팎).

## 현재 상태 — 2026-11-28 ADR 범위 정리(ADR-SCOPE, 문서만)

- 1/3(#308) 기준·개정 규칙, 2·3/3 ADR-013·014 등 세부 이전과 사후 기록 ADR-018·019. 새 export 운영 계약 정본은
  `docs/architecture/service-exports.md`. 배포 없음(문서·주석만).
- 다음 한 작업: JIT-OFF 배포 뒤 FUEL-HISTORY-VERIFY.

## 현재 상태 — 2026-11-28 앱 DB 연결 PostgreSQL JIT 끔(JIT-OFF)

- backend `app/db/session.py`: API·수집 엔진 연결 `server_settings`에 `jit=off`. 공개 유가 시군구 통계 3~5초의 운영 진단(상위 노드 CPU,
  shared hit 351)과 로컬 JIT 재현(2.3ms→318ms)에 따른 것. migration·gateway·frontend 없음.
- 배포(Codex 담당): backend 이미지와 Dagster code-server 이미지(수집 엔진도 같은 모듈). DB 서버 설정은 바꾸지 않는다.
- 다음 한 작업: FUEL-HISTORY-VERIFY(tasks.md) — 실제 유종 시군구 통계 TTFB와 `slow_request` 소멸 확인.

## 현재 상태 — 2026-11-27 공개 유가 지도 잔여 2건(FUEL-PUBLIC-MAP-RETRY-E2E·지도 유종 링크)

- forest-admin(fuel web)만: 공개 지도 `?product=` 유종 링크와 통계 화면 링크, 공개 지도 배경지도 알림에서 "· 목록 보기" 제거,
  공개 유가 격리 e2e 공용 격리(`e2e/public-fuel-isolation.ts`). backend·gateway·migration 없음.
- 배포(Codex 담당): fuel web 이미지(forest-admin과 같은 artifact) 재빌드. 관리 화면은 문구·동작 변화 없음.
- 다음 한 작업: FUEL-HISTORY-PUBLIC-UI-VERIFY(tasks.md) — 배포 뒤 통계 화면에서 LPG를 고르고 "지도에서 보기"가 LPG 지도로 열리는지도 본다.

## 현재 상태 — 2026-11-27 유가 장기 추이 보류 P2 정리(FUEL-HISTORY-P2)

- 관리 `/fuel/statistics`: 주·월 툴팁·키보드 안내에 기록 범위·일수, 장기 추이 표 60행 쪽 나눔. 공유 차트(`fuel-price-chart`)는 점에
  선택 필드 `span`만 더했다(기존 호출 그대로 — 공개 `/statistics`(#301)도 이 차트를 쓰지만 span을 주지 않아 출력이 같다).
- 두 공개 gateway의 `/v1/forest/fuel/statistics/history` 동시 상한(backend 줄별 공개 6·내부 2, 12307 BFF·직접 합계 4, 12301 2)과 429 + Retry-After 2 problem+json,
  `scripts/gateway-probe.py` 확장. 0047·0050 오프라인 `--sql` 지원. 휴게소 가격은 수집 저장 경계(정수 아님·1억 이상·-2^31 미만 → null)와 통계 공개에서 걸러 경고(수집·공개 실패 방지).
- migration 없음(0047·0050 파일은 오프라인 분기만 바뀌고 온라인 동작·revision은 같다).
- 배포(Codex 담당): fuel gateway 이미지 재빌드(12307), 12301 gateway 재생성(template bind mount), backend·Dagster code-server 이미지
  (휴게소 가격 저장 경계·통계 상한, 추이 줄별 상한), forest-admin 이미지(관리 UI). 순서 무관.
- 다음 한 작업: FUEL-HISTORY-P2-VERIFY, 그 뒤 FUEL-HISTORY-VERIFY(tasks.md).

## 현재 상태 — 2026-11-27 공개 유가 지역별 통계 화면(FUEL-HISTORY-PUBLIC-UI)

- forest-admin(fuel web): `/statistics` 공개 화면, 지도 "통계" 단추, proxy rewrite, 공개 reader 경로·Retry-After 날짜 형식.
  backend: `GET /v1/forest/fuel/statistics?include_history=false`(추가 query, 기본 동작 불변), OpenAPI. gateway·migration 없음.
- 배포(Codex 담당): backend 이미지, fuel web 이미지(forest-admin과 같은 artifact) 재빌드. 순서 무관(옛 backend는 query를 무시하고
  30일 이력을 더 줄 뿐이다). #300(0049·0050·장기 추이 API·gateway)이 먼저 배포돼 있어야 추이가 보인다.
- 다음 한 작업: FUEL-HISTORY-PUBLIC-UI-VERIFY(tasks.md).

## 현재 상태 — 2026-11-26 유가 통계 장기 추이(FUEL-HISTORY-20261126)

- backend(0049 `fuel_statistics_history` 표+backfill, 0050 `ix_fuel_statistics_daily_current` CONCURRENTLY, 공개 transaction 쓰기, 새 API,
  OpenAPI) + 두 gateway template(경로 추가) + forest-admin(관리 `/fuel/statistics` 기간 선택, 공개 유가 BFF 경로).
- 배포(Codex 담당): migrate(0049는 일반 transaction·`lock_timeout 5s`, 0050은 CONCURRENTLY) → backend·Dagster code-server 이미지(공개 쓰기),
  forest-admin·fuel web 이미지, fuel gateway 이미지 재빌드(12307), 12301 gateway 설정. 옛 code-server가 migration 뒤 공개해도
  새 이미지의 다음 공개가 직전 공개일·전날을 맞춘다.
- 주의: 0049는 commit된 뒤 0050(CONCURRENTLY, statement_timeout 없음 — 오래된 snapshot을 기다린다)이 실패·취소되면 DB가 0049에 남고
  옛·새 이미지 모두 head 불일치로 기동하지 않는다. 그때는 migrate를 다시 돌린다(0050은 invalid 인덱스를 지우고 다시 만든다).
- 다음 한 작업: FUEL-HISTORY-VERIFY(tasks.md) — 시군구 통계 공개 GET 시간과 장기 추이 첫 날짜 확인.

## 현재 상태 — 2026-11-25 places `X-Limit-Applied`(MAP-CALL-FOLLOWUPS)

- backend(places 200 header, OpenAPI) + fuel gateway template(CORS Expose-Headers) + forest-admin 공개 유가 BFF(header 전달). migration 없음.
- 배포(Codex 담당): backend 이미지, fuel gateway 이미지 재빌드(12307), forest-admin(fuel web) 이미지. 순서 무관(header는 추가 정보).
- 다음 한 작업: 배포 뒤 `curl -sI 'https://fuel-api.../v1/forest/fuel/places?limit=5000'`에 `x-limit-applied: 900`과
  `access-control-expose-headers`의 `X-Limit-Applied` 확인. per-client 제한은 tasks.md의 HAProxy 운영 확인이 먼저다.

## 현재 상태 — 2026-11-24 Map 호출 속도·실패 방지 개선(MAP-CALL-REVIEW-20261124)

- 머지: #273 #274 #275 #276 #277 #278 #279 #280 #281 #285 #289, 후속 #292 #293 #294 #295(2026-11-25). 정산 표는 [보고서 §8.0](reports/2026-11-24-map-call-performance-reliability.md).
- 배포(Codex 담당): backend·Dagster code-server 이미지, forest-admin·fuel web 이미지, 두 gateway(fuel gateway는 이미지 재빌드).
  관리 웹은 backend와 함께 배포한다(#289 관리 몫). 배포 직후 warm은 Manager v2가 자동 실행한다(Manager#651, JSON `post_deploy_warm.clean` 확인;
  건너뛰었거나 `clean: false`면 `scripts/post-deploy-warm.sh` 수동 실행, deployment.md).
- #294가 들어간 첫 배포는 T3 본문을 한 번 모두 다시 만든다. code-server와 API를 함께 배포한다(지문이 다르면 warm 스크립트 exit 4).
  #293은 fuel gateway 이미지 재빌드가 필요하다.
- #277의 export 500→503 변경 배포 보류는 2026-11-25 소유자가 해제했다(Map #1542 e2e7e66 머지). 배포 뒤 Map 상태 job의 503 code 분류를 확인한다.
- 다음 한 작업: 배포 뒤 `export_request` 로그·Server-Timing으로 T1·T3 지연 기준선, `traffic_statistics_seconds`·`repair_drift_rows`,
  `places_deadline_exceeded`의 `proxy_margin_ms`, 이력 재구성 `peak_rss_kib`를 odroid에서 읽어 보고서 §4.4 기준선을 채운다.

## 현재 상태 — 2026-11-24 전량 실패는 부분 성공이 아니다(ALL-FAILED-IS-FAILURE-20261124)

- Dagster code-server 판정(좌표 보강·공항 주차) + backend 수집 서비스(원천 수, 카카오 실패 지수 대기) + forest-admin(진단 문구).
  migration·OpenAPI 없음(API 응답 모델 불변).
- 배포(Codex 담당): forest backend 이미지(Dagster code-server·API 같은 소스)와 forest-admin 이미지. 순서 무관(관리 화면은 새 코드가
  없으면 예전 문구일 뿐이다).
- 다음 한 작업: 배포 뒤 bus_reference·place_location·kakao run이 호출 전량 실패일 때만 FAILURE인지, 공항 run metadata의
  `parking_sources_failed`가 평소 0인지, 실패 run 상세가 `ALL_SOURCES_FAILED`로 보이는지 확인.

## 현재 상태 — 2026-11-24 주차 통계 보관 적재 주 1회 정기 실행(PARKING-ARCHIVE-WEEKLY-20261124)

- Dagster code-server만(새 schedule `parking_statistics_archive_job_schedule`, 보관 op 배치 이음). migration·UI·OpenAPI·공항 수집 코드
  변경 없음. 정리·원본 삭제 자동화 없음.
- 배포(Codex 담당): forest backend 이미지(Dagster code-server). 새 schedule은 `default_status=RUNNING`으로 올라온다. Manager 설정
  변경 불필요(run group `parking` 상한 그대로).
- 주의: 첫 월요일 run은 운영 최초 backfill(비가역 sealed 버킷)이다. 소유자 결정으로 켰지만 2A 결합 수용은 별도로 남는다.
- 다음 한 작업: 첫 월요일 05:10 run의 `stop_reason`·`batches`·`max_batch_seconds`·`oldest_pending_at`과 같은 시간 공항 run 지연을
  본다. 매주 부분 완료(`time_budget`)이고 `oldest_pending_at`이 앞으로 가지 않으면 주기·탐색 watermark를 다시 정한다.

## 현재 상태 — 2026-11-24 공항 통계 사전집계 갱신 지연 경보(ANALYTICS-REFRESH-ALERT-20261124)

- backend(판정·providers 필드, OpenAPI 추가) + Dagster code-server(공항 수집 op가 판정·태그) + forest-admin(홈 경보·운영 상태 행). migration 없음.
- 배포(Codex 담당): backend(API)·Dagster code-server 이미지(같은 backend 소스)와 forest-admin 이미지. 순서 무관(필드는 선택).
- 다음 한 작업: 배포 뒤 공항 run 결과 metadata에 `analytics_refresh_status=ok`가 붙는지, 관리 화면 홈 운영 상태에 "공항 통계 사전집계 정상"이
  보이는지 확인한다. Manager 경보 규칙(run 태그 `kortravel/analytics-refresh` 또는 providers `alerting`)은 소유자·Manager 후속.
- 위험: 그 규칙 전에는 밀려도 자동 알림이 없다(관리 화면 홈을 열어야 보이고, Dagster 로그·metadata에만 남는다).

## 현재 상태 — 2026-11-24 30일 주차 이력 캐시 증분 갱신(PARKING-HISTORY-INCREMENTAL-20261124)

- backend만(API 프로세스 안 이력 캐시). migration·UI·OpenAPI 없음.
- 배포(Codex 담당): backend 이미지(API).
- 다음 한 작업: 배포 뒤 odroid API 로그에서 `event=parking_history_rebuild`의 `mode=incremental`·`outcome=published`·`duration_ms`(수 초 이하 기대)와
  `reason`이 `cold`(기동)·`periodic`(새벽) 말고 `late_commit_or_delete`가 잦지 않은지 본다. 수집 직후 ICN·GMP `/v1/dashboard/analytics` p95·504를 다시 잰다.

## 현재 상태 — 2026-11-24 공개 분석 화면 기준 시각(ANALYTICS-BASIS-TIME-20261124)

- backend(`DashboardAnalyticsResponse.analytics_generated_at`·`analytics_age_seconds` 선택 필드, OpenAPI 추가) + 공개 웹(`/analytics` 제목 곁 분석 기준 시각). migration 없음.
- 배포(Codex 담당): backend 이미지(API)와 공개 웹(parking-radar frontend) 이미지. 웹만 먼저 나가면 줄이 안 보일 뿐 깨지지 않는다.
- 다음 한 작업: 배포 뒤 공개 `/analytics`에서 "분석 기준 MM.DD HH:MM KST"가 보이고, 평소에는 경고 톤이 아닌지(30분 미만) 확인한다.

## 현재 상태 — 2026-11-24 수집 직후 대시보드 통계 504 수정(DASHBOARD-STATS-OFFLOAD-20261124)

- backend만. migration·UI 없음.
- 배포(Codex 담당): backend 이미지(API). Dagster code-server는 같은 소스지만 이 변경과 무관(갱신 건너뜀 경고 로그만).
- 다음 한 작업: 배포 뒤 odroid에서 수집 주기 3회 이상 ICN·GMP 대시보드 p95·504와 `X-Analytics-Source`를 잰다.

## 현재 상태 — 2026-11-24 전체 이력 프록시 이중 gzip 수정(HISTORY-DOUBLE-GZIP-20261124)

- 공개 웹(parking-radar frontend)만. backend·migration 없음.
- 배포(Codex 담당): frontend(공개 웹) 이미지.
- 무제한 이력은 next.config rewrite → pages API(`src/pages/api/full-history.ts`)가 backend 압축 본문을 그대로 넘긴다. App Router는 fallback.
- 다음 한 작업: 배포 뒤 공개 URL에서 `days=30` 전체 이력이 br/gzip 한 겹인지, e2e `full-history-encoding.spec.ts`·`live-dashboard.spec.ts` 통과를 확인한다.
## 현재 상태 — 2026-11-24 #263 사후 리뷰 후속(ISOLATION-FOLLOWUP-20261124)

- backend(상태 판정·재조회·주차 넘김) + forest-admin(상태 문구). migration 없음. OpenAPI에 `ProviderCollectionStatus.isolated_rows`(선택) 추가.
- 배포(Codex 담당): backend 이미지와 forest-admin 이미지.
- 다음 한 작업: 배포 뒤 `/collections`에서 격리 상태 문구와 공개 collector-status의 `rows_isolated` 확인.

## 현재 상태 — 2026-11-24 고속도로·공항 무효 행 격리(COLLECTION-PARTIAL-20261124)

- 고속도로 0405 무효 행 5% 이하·공항 원천 무효 행 20% 이하는 그 행만 격리하고 저장, run은 부분 성공(`INVALID_ROWS_ISOLATED`).
  결정적 파싱 오류는 재호출하지 않는다. 격리로 빠진 직전 current 행은 1시간 안 관측만 유지. krex 핀 `6646be5`(PR #20).
- 배포(Codex 담당): backend(API) 이미지 + Dagster code-server 이미지(같은 backend 소스), forest-admin(콘솔 사유·라벨). migration 없음.
- 다음 한 작업: 배포 뒤 odroid에서 고속도로·공항 run의 `isolated_rows`·`INVALID_ROWS_ISOLATED`가 나오면 원천 행 결함을 확인하고,
  비율 상한에 걸린 실패(`TRAFFIC_FLOW_INVALID_RECORDS`/"무효 행 비율")가 다시 늘지 않는지 본다.

## 현재 상태 — 2026-11-24 #262·#260 사후 리뷰 P1 수정(POSTMERGE-REVIEW-20261124)

- backend만. migration·UI 없음.
- 배포(Codex 담당): backend 이미지(API·Dagster code-server 공용).
- 다음 한 작업: 배포 뒤 KAC 429가 나면 같은 실행의 요금 호출이 없는지, VWorld 키 문제 뒤 다음 날 대상이 다시 호출되는지 확인.

## 현재 상태 — 2026-11-24 고속도로 돌발 0건 집합 거부(INCIDENT-EMPTY-SET-20261124)

- backend만(수집 판정). migration·UI 없음. export 계약: 돌발 0건은 이제 200 빈 목록 대신 503(not-ready)이다.
- 배포(Codex 담당): backend 이미지(API·Dagster code-server 공용).
- 다음 한 작업: 배포 뒤 Map의 0건 집합 교체 0회, 돌발 `empty incident set after one re-fetch` 실패 빈도 확인.

## 현재 상태 — 2026-11-24 좌표 보강 일부 실패 = 부분 성공(BUS-REF-PARTIAL-20261124)

- bus_reference·maritime·place_location·kakao job: 좌표 호출 몇 건의 실패는 run SUCCESS + partial 태그, export 준비 계속.
  VWorld 수집은 실패 대상을 건너뛰고(연속 3건·인증·쿼터에만 멈춤) 실패 대상을 지수 대기로 다시 본다. 철도 주소는 첫 줄만 검색한다.
- 배포(Codex 담당): forest backend 이미지(Dagster code server·backend 같은 이미지). migration·gateway·UI 변경 없음.
- 다음 한 작업: 배포 다음 날 03:30 KST bus_reference run이 SUCCESS(필요하면 partial)이고 `prepare_reference_exports`까지 도는지,
  철도역 1096의 VWorld 영수증이 새 검색어(`서울시 강서구 방화동 886`)로 성공하는지 확인한다.

## 현재 상태 — 2026-11-24 5분 job 실행 상한·우선순위·고속도로 tick 기준 예약(DAGSTER-RUNTIME-PRIORITY-20261124)

- backend만(Dagster job 태그·op deadline·고속도로 예약 계산). migration·UI 없음. 공개 `/forest/providers`·`collector-status`의
  고속도로 `next_due_at`은 정기 run 성공 뒤 tick + 270초로 보인다(예전 시작 + 300초).
- 배포(Codex 담당): backend 이미지(API·Dagster code-server 공용). code-server 재기동 뒤 job 태그가 바뀐다.
- 다음 한 작업: 배포 뒤 고속도로 `skipped` run 비율·실효 주기, 공항·고속도로 `max_runtime` 실패 유무를 확인한다.

## 현재 상태 — 2026-11-24 상태 행 쓰기의 전역 직렬화 제거(COLLECTION-STATE-LOCK-20261124)

- backend + migration 0048(상태 표 trigger 4개 DROP, `lock_timeout` 2초; component 행은 남김). API·UI 계약 변경 없음.
- 배포(Codex 담당): backend 이미지(API·Dagster code-server 공용). 운영은 `migrate` one-shot이 0048을 적용한다(backend는
  `RUN_DB_MIGRATIONS=false`). `DROP TRIGGER`가 AccessExclusive 잠금이라 Dagster drain 뒤 적용하고, 55P03이면 다시 돌린다(부분 적용 없음).
  옛 이미지는 0048 DB에서도 캐시만 끄고 정답을 낸다. 롤백은 **새 이미지로** `alembic downgrade 0047_fuel_points_gen_product`(drain 뒤)
  후 이전 이미지 — 옛 이미지에는 0048 스크립트가 없다.
- 다음 한 작업: 배포 뒤 상태 UPDATE lock timeout 0건, 공개 장소(places) 응답·캐시 재사용이 그대로인지 확인한다.

## 현재 상태 — 2026-11-24 KAC 429 backoff·유가 통계 정리 가시화(COLLECTION-AUDIT-20261123 §2.5 P2)

- krairport 핀 `9ea20ef`(429·5xx backoff + jitter, Retry-After 존중), KAC quota 예약에 Retry-After 반영, 정리 결과 metadata·경고·관리자 안내.
  migration·OpenAPI·gateway 변경 없음.
- 배포(Codex 담당): backend(API·Dagster code-server 같은 이미지)와 forest-admin.
- 다음 한 작업: 배포 뒤 유가 run metadata의 `fuel_statistics_cleanup` 값과 관리자 실행 상세 안내를 확인한다.

## 현재 상태 — 2026-11-23 공개 parking-radar 비율·관리자 look

- 공개 앱(`frontend/`)만 바뀐다: 토큰·셸·현황 배치. backend·gateway·forest-admin 코드 불변(공유 `parking.css`는 쓰지 않던 규칙만 삭제).
- 배포(Codex 담당): 공개 parking 웹 이미지(`frontend/Dockerfile`)만.
- 다음 한 작업: 배포 뒤 실제 화면 320/390/1440에서 도넛 카드·요약·필터 한 줄을 확인한다.
## 현재 상태 — 2026-11-23 공항주차장 통계 속도(PARKING-STATS-SPEED-20261123)

- 특수일 패턴 DB 집계, 대시보드 묶음 miss 1회 읽기 + 프로세스 memo, compact 행·시계열 루프 정리. 응답 동일(n150 A/B 31종).
  migration·gateway·UI 변경 없음 — backend 이미지만.
- 배포(Codex 담당): backend만 재배포. 다음 한 작업: 배포 뒤 공개 `dashboard/analytics`(ICN·GMP)와 `holiday-patterns`를 다시 잰다
  ([보고서](reports/2026-11-23-airport-parking-statistics-speed.md)).

## 현재 상태 — 2026-11-23 공개 유가 places 504·가격 분포 지연 수정(PR #247)

- 운영 읽기 전용 점검 결함 1·2·3: 새 공개 세대 1행 추정 + 문자열 id 조인 → 정수 기본키 조인, InitPlan 세대(`fixed_generation`),
  0047 `(source, generated_at, product_code)` 인덱스(CONCURRENTLY), 분포 세대 가격 색인. 시도 화면 이름 통일.
- 배포(Codex 담당): backend(entrypoint가 0047 적용, 인덱스 빌드 동안 기동 대기) → fuel-web(UI PR). gateway·forest-admin 불변.
  롤백은 `alembic downgrade 0046_fuel_manual_refresh` 후 이전 이미지.
- 다음 한 작업: 배포 뒤 504였던 URL을 3회 다시 재고(각 ~1초 이내), UI PR(결함 4 + 소유자 추가 요청) 머지.

## 현재 상태 — 2026-11-22 공개 유가 지역 칩 = 지도 중심 시군구(PR4)

- PR243~245 머지 뒤 소유자 후속: 지역 칩 기본값을 지도 중심 시군구(가장 가까운 오피넷 주유소 근사, places opt-in
  `center_longitude/center_latitude` → `fuel_center_sigungu`)로, 유종·필터를 바꾸면 열린 주유소 상세를 닫는다.
  backend 추가 전용(migration·새 공개 경로·gateway 변경 없음), forest-admin 불변.
- 배포(Codex 담당): backend API → fuel-web. gateway는 PR244 템플릿이면 충분(이번 변경 없음). 옛 API에서도 fuel-web은 대체 경로로 동작.
- 다음 한 작업: Codex 배포 뒤 실제 fuel 화면 320/390/1440에서 지도를 옮기며 칩이 중심 시군구를 따르는지 확인한다.

## 현재 상태 — 2026-11-22 공개 유가 맨 위 유종·필터 한 곳(PR3)

- PR243·PR244 머지 뒤 소유자 후속 요청: 필터 버튼·서랍 제거 → 맨 위 유종·필터 팝오버 하나, "지도 범위" 글씨 제거, 지역 버튼은
  아이콘으로 맨 위 줄, 지역 칩은 고른 곳 하나(고르기 전 화면 대표 시군구). fuel-web만 바뀐다(backend·gateway·forest-admin 불변).
- 배포(Codex 담당): fuel-web 이미지만. PR244의 API·gateway가 이미 배포돼 있어야 한다(미배포면 API → gateway → fuel-web).
- 다음 한 작업: Codex 배포 뒤 실제 fuel 화면 320/390/1440에서 맨 위 줄·팝오버·지역 칩을 확인한다.

## 현재 상태 — 2026-11-22 공개 유가 가격 분포(PR243 머지)·지역 이동/필터(PR2)

- PR243(머지 fcd05a5): 공개 유가 화면 전용 시군구 칩·가격 분포 대화상자·주유소 등급. 새 API `price-distribution`, places
  `include_viewport_sigungu`(opt-in). migration 없음.
- PR2: "이동하세요…" 지역 이동(`area-catalog`)과 필터 서랍(셀프·24시·세차·경정비·편의점·품질인증·상표·지도 최저가 ~N원, 서버 적용).
  직영·면세유·화물차 우대는 근거 필드가 없어 제외, 믿음·스마트·테마 선택은 소유자 지시로 제외.
- 배포(Codex 담당): backend API + fuel-api-gateway(nginx 허용 경로 `price-distribution`, `area-catalog`) + fuel-web.
  forest-admin UI 이미지는 재배포 불필요. 순서 API → gateway → fuel-web.
- 다음 한 작업: Codex 배포 뒤 실제 fuel 화면에서 칩·대화상자·필터·지역 이동을 확인한다.

## 현재 상태 — 2026-11-21 공개 유가 지도 정리(PR239)

- 범위 토글·상세 차트 절반·내 위치 점·품질인증/전산보고 표시를 PR239에서 진행한다. 인증은 지도 응답 typed 필드
  `is_kpetro`·`is_electronic`(nullable)으로 내고 `facilities`에는 넣지 않는다. 적대적 리뷰(James·Popper) 반영 후 CI·머지 대기.
- 배포는 backend(지도 응답 필드)와 fuel-web(UI)이 모두 필요하다. 필드는 추가만이라 어느 쪽이 먼저 배포돼도 깨지지 않는다.
- `KPETRO_DP_YN`은 사용자 결정(2026-11-21)에 따라 화면에서 "전산보고"로 표시한다. "믿음주유소"라는 공식 근거는 확인되지 않았다.

## 2026-11-20 — 버튼 테두리 회귀·유가 지역 카드 목록 삭제·셸 제목 잔여분

## 2026-11-20 진행 — Fuel portal host 측정 오류 수정

실제 live-upstream `b750` UI의 지역 카드 전이 예외를 앱 소유 hook의 작은 guard와 host/측정값 연결로 수정했다. 회귀 RED→GREEN 및 관련 13개 테스트·타입/lint·Doctor 0건을 확인했다. 다음 작업은 이 좁은 변경의 PR/CI 및 사용자 지정 한 번의 리뷰이며, 실제 새 UI normal/native/배포와 오류 없는 브라우저 확인은 이후 별도 증거가 필요하다. 기존 `b750` SDK 입력과 backend/core 배포는 유지한다.


## 2026-11-20 공개 유가 지도 통합 후보

fuel.digitie.mywire.org는 Odroid12308, fuel-api.digitie.mywire.org는12307을 사용하는
별도 fuel-web·fuel-api-gateway 쌍으로 구성한다. 기존 Forest DB·읽기 API12302와
관리자 지도 컴포넌트를 재사용하고 DB·수집기·migration은 추가하지 않는다.
FOREST_UI_MODE=fuel은 첫 서버 렌더부터 제목·관리 메뉴를 제외하고 전체 화면
지도와 내 위치·범위 유가·유종 필터·주유소 상세 및 저장 가격 이력을 제공한다.
위치 권한 거절·시간 초과·서비스 범위 밖에서는 현재 지도 범위를 계속 표시한다.

유가 단독 상세 경계는 실제 줌10이다. 다른 교통 종류는 기존12 경계를 유지하며
희소한 유가 마커는 더 낮은 축척에서 개별 표시하되 같은 좌표의 선택 경로와 밀도
제어를 보존한다. 공개 BFF와 nginx는 유가 읽기 경로만 허용하고 관리자 인증 정보나
쓰기 요청을 전달하지 않는다. 의존 버전·lock·공통 UI/tokens 산출물은 바꾸지 않는다.

소스 검증: backend 실제 PostgreSQL42건·실제 nginx39사례(상류 stub)·BFF8건 통과.
UI lint·typecheck와 새 위치·클러스터 시험을 확인했으며, 공유 심볼릭 링크 캐시의
기존 React 중복11실패는 원문을 보존하고 통합 후보의 깨끗한 locked 설치에서 검증한다.
깨끗한 설치에서 관리자 전체690건(83파일)을 통과했고 React Doctor0이슈를 확인했다.
실제 지도 query와 gateway의 종류 지정이 충돌하는 422를 재현해 fuel 단독을 kind로
맞췄으며 수정 전 실패·수정 후 통과와 실제 PostgreSQL parser 추가2건을 확인했다.
기존 Escape 시험은 포커스 복원의 비동기 완료를 기다리도록 고쳤다. 공개 지도는
목록 전환·불필요한 전체 화면 전환을 제외하고 필터·요약·상세 닫기의 겹침을 조정했다.
정확한 최종 CI·정상 이미지·ARM 검증·공식 적용·실제 tile decode 및 외부 HAProxy
연결은 이후 증거로 확정한다. 아직 운영 배포 완료를 주장하지 않는다.


- 로컬 Button 래퍼의 `outline-solid`(쉬는 상태 3px outline) 제거, 유가 지도 지역 카드 목록 토글 삭제, 셸 첫 렌더 제목·설명 정본(`PAGE_HEADINGS`)과 앱 설명 문구 제거. 근거는 [journal](journal.md) 같은 날짜 항목.
- 다음 한 작업: 머지 후 Codex가 odroid admin(과 달력이 바뀐 공개 web) 이미지를 재배포하고 PC/모바일 버튼 포커스·유가 지도 마커를 확인한다.

## 현재 후보 — 2026-11-20 fullshared Python

## 2026-11-20 앱 pip cache 소스 준비

두 앱 pip RUN의 cache disable만 해제하고 SOABI/glibc/GDAL별 locked cache를 사용한다. 버전·lock·GDAL/Playwright 설치·애플리케이션 코드는 바꾸지 않는다. focused shell/음성 제어와 기존 순서 검증을 완료했으며, 실제 캐시 hit/빌드·런타임 적용은 후속 영수증 전까지 미완료다. 진행 중 e908 및 검증된 후속 병합 소스 배포를 막지 않는다.

4a801 기반에서 사용95 shared lock과 실제 설치본을 Common75 immutable8a0ec23에
정렬했다. HTTPX2/HTTPCore2는2.16.2, Opinet11f·Dagster1.13.24·Python>=3.12·UI
정본은 유지한다. VadaHub filelock4 허용은 SDK20/169f 후보로 먼저 검증했으며
그 canonical merge와 소비자 exact CI/검토가 모두 필요하다. 실제PG 집중89 PASS
(57.63초), strict191개/0fail·pip/lock/Alembic/OpenAPI PASS. F 환경 중단/-11은
보존하고 같은 source/lock의 ext4 환경에서 검증했다. 운영/build/apply는 하지 않았다.
다음 한 작업은 SDK20 편입·필요시 Common76 최종 policy ref와 소비자 exact CI 정산이다.

## 2026-11-20 — USED 백엔드 라이브러리 exact 정렬 후보

Opinet PR224 검증 tree 위에서 실제 앱 의존성9축과 Common Python e289를 정렬한다.
공유 Dagster/호스트 profile·GDAL·UI·데이터 계약은 유지한다. 실제PG migration/drift/OpenAPI와
4,099행 Core stream의 최대ID/live 우선/전체 JSON 회귀는 PASS이며 기존 COPY/HTTP 집중 고유105개도 정산 PASS다(원 timeout 보존, 통과분 반복 없음).
운영 rail cold1초는 여전히 미달이다. 다음은 최종 집중 결과·Common strict app guard·정확 CI와 두 좁은 검토를 정산하고 canonical merge 후 새 runtime 수용이다.
[검증 범위](reports/2026-11-20-used-backend-stack.md).

## 2026-11-20 — Opinet 자동 조회 대기 수정 pin 후보

실제 Opinet PR28 merge11f1a874를 backend 선언·lock에 고정했다. 기존 f58→d3b 전체 tree 동등 확인 뒤 작은 producer 수정만 소비한다. 앱 코드·UI·제한 정책은 그대로이며127패키지 metadata 중 이 Git SHA만 다르다. 새 모듈 바이트를 사용한 consumer13 PASS·offline lock 검사 PASS. 다음은 정확 consumer CI·부모 단일 pin 검토·머지와223 SDK terminal 뒤 정상 캐시/native/SDK 배포다. Weather274 실제 병합 시 우선하며 운영 수집 시간 개선은 아직 미측정이다.

## 2026-11-19 — 기준정보 artifact COPY 후속

- 기준 df878에서 검증된 canonical 본문을 같은 AsyncSession의 asyncpg COPY로 저장한다.400행·16MiB·15초 예산·실패/취소 원자성·SQLSTATE 재시도를 유지하고 논리 COPY 요청 비용을 계측한다.
- 실제PG 집중10PASS, 최종 함수 각3교대 쌍의 본문/ETag·14guard 동일과 wall31.68%/28.29% 감소를 확인했다. 로컬 결과이며 운영1초·query count 감소 주장으로 쓰지 않는다. [기록](reports/2026-11-19-reference-artifact-copy.md).
- 다음 한 작업은 정확 CI 후 캐시 정상 빌드/native·SDK621 적용과 실제 첫/조건부 응답 검증이다. CI 순서 감사는 마지막에 수행한다.

## 2026-11-19 — 주차 이력 DB 수신의 event loop 점유 축소 후보

- PR220 mergeabbf 기준으로 load_snapshot만 공개 SQLAlchemy stream/2,048행 partitions를 사용한다. stdlib NamedTuple·이번 구성의 공항 코드 재사용으로 일반 streaming의 메모리 증가를 줄이고, 실패·취소 시 cursor/session을 닫아 부분 게시를 막는다. SQL·순서·필터·최대 ID·신선도/폴링 계약은 유지한다.
- 로컬 관련21PASS·PG1SKIP. 격리 실제PG50만+중복1천 행의 최종 import 코드와 기준 함수는 두 SQLAlchemy shape·70.86MB 전체 본문이 같았다. 새 프로세스 한 쌍의 event loop 최대981→114ms·RSS498.0→475.4MiB이며 HTTP p95/운영 첫1초 완료를 뜻하지 않는다. [원인·검증·한계](reports/2026-11-19-history-fetch-yield.md).
- 다음 한 작업은 두 집중 독립 리뷰·정확 CI 후 정상 캐시/native·SDK·실제 응답 수용이다. 현재220의 배포/기존 영수증은 보존한다.

## 2026-11-19 — 공통 관리자 셸 정본 채택 후속

- 현재 수용 운영은 main5a28/SDK618/schema45·원20 복원이며 Common UI0.2.2/tokens0.1.3이다. rail 최초3237.456ms는1초 미달, 304 p95 89.557ms는300ms 통과다.
- 이 후보는 producer0e2의 정본 UI0.2.3/tokens0.1.4와 catalog/guardd644를 양쪽 UI에 맞춘다. 관리자 공통 세로 레일·모바일 drawer·단일 제목을 연결하며 기존19경로·입력·POST 로그아웃을 유지한다. 팩121개 검산은 후속 이미지 수용에 연결한다.
- 다음 한 작업: 정확 CI/두 focused 검토 후 기존 캐시의 정상 빌드/native와 최신 SDK620 불변 wheel·실제 baseline에 바인딩한다. 현재219/SDK618 영수증은 수정하지 않는다. 이후 자연 재시작의 첫 rail200과5초 프로파일을 함께 관측하며 그 전 cold성능 완료를 주장하지 않는다. 자세한 출처·로컬 검증은 [journal](journal.md)과 각 vendor의 COMMON-RELEASE.md를 따른다.

## 2026-11-19 — 이력 생성 중 API 실행 기회 후속

- 기준은 PR218이 병합된 main3af다. 이름 있는400행 단위로 sleep(0)을 호출하는 후보이며, TTL·폴링·원본 SQL은 유지한다.
- 로컬3쌍 최초 rail63.13%감소/background CPU+7.25%·wall+10.83%, 최종 정확 코드 rail59.28%감소/CPU+5.59%·wall+8.75%다. 출력·ETag·artifact·history 인덱스 동등을 확인했고 운영1초 수용은 미검증이다.
- 다음은 정확 후보의 CI·부모/독립 검토다. 기존218 정상 빌드/영수증/cache는 보존하고 최종 merged SHA로 부모가 배포 순서를 조정한다. [설계와 한계](architecture/performance.md#주차-이력-변환-중-api-스레드-실행-기회-2026-11-19)를 따른다.

## 2026-11-19 — 주차 이력 CPU 경합 후속

- 기준 운영은c43/PR217이다. 별도 주차 이력 생성 스레드의 반복 UTC 변환을 프로파일에서 확인하고 `from_rows`만 좁게 개선했다. 동일10만 SQLAlchemy Row 교대 측정 생성 CPU25.22%감소와 전체 바이트/필터/index 동등, 집중23PASS/PG전용1SKIP이다.
- 다음 한 작업: 정확 후보 CI·컨테이너·독립 두 집중 리뷰 후 정상 캐시 이미지에 반영하고 실제 경합/조회 지연을 다시 검증한다. 폴링/신선도/원본 SQL은 유지하며 철도역 cold 목표와 TRN04 미해결을 완료로 표시하지 않는다.

## 2026-11-19 — 완전한 장소 입력 revision과 조기 bytes 재사용

- 0045는10개 입력 표의 모든 statement 변경을 기존 counter 표의 표별 vector로 추적한다.
  같은 RR·실제 trigger/관계·조회조건·provider·시간 경계를 확인한 뒤 기존 검증 완료 bytes를
  DB payload/DTO 구성 전에 재사용하며 generated_at은 매번 새로 만든다.
- 로컬4379개/2835863바이트에서 full SQL6/page_builds1 → warm SQL1/page_builds0,
  warm5개 중앙38.98ms·CPU16.33ms·전체 본문 동등이다.
  실제 운영1초 수용은 미입증이며 현재 defc 운영을 바꾸지 않았다.
- 관련158개+lifespan8개 PASS(중복 없는166개), Alembic/OpenAPI PASS.
  실제 mutation/시간/RR race/trigger 정의/DDL 원복·독립 writer를 검증했다.
  [입력 감사·작업량·한계](reports/2026-11-19-places-price-projection-cpu.md)를 따른다.
- 다음은 정확 PR217 CI와 부모/Banach delta 수용이다. efda root에 바인딩한 정상 캐시
  빌드의 역할별 source 증거를 사용하며 운영 DDL/배포는 아직 실행하지 않았다.

## 2026-11-19 — 호환 lock 정렬 후보

- MapLibre GL6.17의 geojson-vt를 호환 범위 안의 6.3.1로 고정하고 기존 Concierge와 registry SRI를 맞췄다. Common/RN exact pin은 유지하며 canonical guard 통과, 실제 빌드·운영 수용은 후속 PR CI/소유자 단계다.

## 2026-11-18 — 공통 표 수정 산출물 채택 후속

Common main `706aaa7821588dfca72f660c9161f56be2d0445f`의 UI0.2.2·tokens0.1.3(Geo toast0.1.2)을 vendor·원장·npm lock에 맞추고 canonical guard를 통과했다. 출처·검증 경계는 [최신 journal](journal.md)에 기록했다. catalog `5c1b3857e9af060d30ec776157760fb9e9c13ded`의 main 편입 확인, PR CI, 정상 캐시/native 이미지와 실제 화면 수용을 이어간다. Forest는 3c20ab35 최신 이미지 적용과 화면 검증을 완료했다. rail304 p95 120.999ms·요청별 payload build 0은 확인했으며 places 중앙값2633.468ms와 TRN04 INCONCLUSIVE는 후속 과제다. 내부 parking-ui의 Common exact version과 npm file 의존성 lock metadata도 함께 갱신했다.

## 2026-11-18 — 장소 읽기 정렬·covering index 후보

- 기준3c20에서 주유소(last_seen_at DESC,id DESC)와 돌발 최근 후보의 covering index만 추가했다.
  ORM·0044 migration·기동 head를 맞추고 조회/DTO/cache/최근24시간 의미는 유지한다.
- 실제 PG의9개 동등성+2개 잠금/원복 시험11개 PASS. 생성 중앙33.82ms·삭제30.98ms,
  두 번째 index 잠금 실패 약2.05초에서 첫 index와 version도 원복했다. 일반 transactional DDL,
  lock2초/각 statement120초이며 부모 SDK pause/drain 후 적용한다.
- [원인·검증·한계](reports/2026-11-18-places-read-indexes.md). 운영 DDL/HTTP/빌드/배포는 하지 않았다.
  관련 PG 집중84+lifespan8=92개 PASS·alembic upgrade/check PASS. 운영1초 수용은 미완이며 다음은 정확 CI와 부모의 두 독립 검토다.

## 2026-11-18 — 돌발 전체 이력 출처의 index walk

- 부모의 실제 cold 계획에서 출처 옵션 조회가 돌발 전체 이력을 순회하는 비용을 확인했다. PostgreSQL 돌발 분기만 기존 source 선두 index의 recursive CTE 탐색으로 바꿨고 과거 전체 출처·NULL·빈 표·Unicode·즉시 갱신 계약을 보존했다. DDL·TTL·다른 종류 변경은 없다.
- 기존 로컬 이력355,935행의 source 조회는25.60→8.51ms·동일 출처 SHA, 돌발 index처리tuple355,935→1개+종료 탐색이다. 운영/HTTP 개선율과1초 달성은 미입증이며 [별도 SQL 후속 근거](reports/2026-11-18-places-runtime-followup.md)를 따른다.

## 2026-11-18 — 장소 입력 일치 검증 재사용과 TRN03 비용 계수

- 다중 장소도 기존 바이트 일치 검증 결과를 재사용한다. 합성 교대 중앙값 277.5→256.7ms·CPU 98.5→73.6ms·SQL6·데이터 SHA 동일이며 cold CPU 약10ms 증가는 남는다. 운영1초는 미입증이다.
- 요청별 ContextVar에 페이지 구성·큰 지문 계산 계수만 추가했다. 작은 ETag hash는 제외하고 기존 신선도·JSON·손상 검증을 유지한다. [범위·시험·다음 수용](reports/2026-11-18-places-runtime-followup.md). 운영 실행과 TRN04 변경은 없다.

## 2026-11-18 — 실제 2146 읽기 성능 후속 후보

- 기준2146을 유지한 별도 후보에서 places 돌발 window 중복과 warm304 metadata 중복을 줄였다. 로컬 합성 응답은 동등하고 WSL/Docker PG 집중 각각70개가 통과했다. [근거·CPU 한계](reports/2026-11-18-runtime-read-2146.md).
- 다음 한 작업: Draft PR의 정확 CI와 부모 검토를 정산한다. 운영1초/300ms 수용은 미완이며 배포·TRN04 변경은 하지 않는다. PR198의 과거 수용 정리는 별도 작업이다.

## 2026-11-18 — PR198 과거 수용 정리와 현재 운영 수용 경계

- PR198의 11월13일 최종 기록을 main2146 문서와 통합했다. 당시 정규 수집10567/10569·각44개 저장과 최종 Invocation03ce 성공은 역사적 수용이며, 11월15일 기록·운영 미완 task와 11월18일 읽기 성능 수용 대기는 그대로 유지한다.
- 부모의 별도 운영 실행은 05:48:29 UTC에 최신2146 core·관리자·verify가 모두 PASS로 끝났다. Backend·Dagster·공개 웹·Admin 모두 healthy, schema42→43·원20복원·비선택 컨테이너 보존이다. 로그인·PC 세로 메뉴·모바일375·공개5개 폭·실제 주차 수치/그래프·로그아웃401을 검증했다.
- 다음 한 작업: 운영 성능 미달을 고친다. all-kinds/limit5000의 같은 데이터3개 응답은8.27/4.56/6.96초·SQL6회이며 철도304 p95는410.85ms다. 이전 운영과 데이터 집합이 달라 개선율을 계산하지 않는다. 재구성 p95 게이트는 marker 부재로 INCONCLUSIVE이며 완료나 미발동으로 처리하지 않는다. PR198 과거 성공과 이번 이미지·기능 수용을 성능 성공으로 소급하지 않는다.

## 2026-11-18 — TRN03 입력 revision과 CI 계측 경계 보정

공용PG의무관commit으로MVCC메모가6회모두무효화된부모운영증거를반영했다.
0043의입력별transactional epoch/revision과statement trigger로교체하고자기TX미메모·누락503을유지한다.
실제PG에서다른DB commit뒤fingerprint0,head/source변경뒤1→0과기존주소/코드/registry회귀를확인했다.
9dfea9b CI의fake sync_engine=None 4FAIL도실엔진계측을보존하는경계수정과집중6PASS로보정했다.
다음은새HEAD exact CI와부모Weather선행뒤Forest43migration/01~03배포·rebuild계측관측이다.
운영변경0,TRN04미연결초안은별도branch로유지한다. [정본보고서](reports/2026-11-18-read-performance.md).

## 2026-11-18 — Forest 읽기 관측·다중 지도·조건부 export

Map PR1505의 T-READ-TRN-01~03을 별도 `codex/forest-read-performance-20261118`에서 구현했다.
합성 전체 지도 SQL26→6·CPU697→166ms, 본문 동등, warm304 42.5ms/페이지읽기0이다.
운영 성능과 혼동하지 않으며 [보고서](reports/2026-11-18-read-performance.md)에 표본·원실패·한계를 적었다.
T-READ-TRN-04는 로컬 52만 행 간섭을 관측했지만 운영 p95 조건 전 구조를 바꾸지 않는다.
다음 한 작업은 정확 CI와 부모의 운영 bounded 관측·Weather 뒤 Forest 병합/배포 순서 결정이다.
운영·계정·DB 스키마·Map/N150·GDAL 캐시 변경0이다.

## 2026-11-17 — 공통화 재조사 계획 포인터

kor-travel-common이 다섯 저장소를 다시 조사해 계획을 냈다(Common `docs/plan/commonization-plan-2026-11-17.md`, 적대 리뷰 2회 반영, Forest 조사 기준 `60095379`). Forest 몫은 Common `T-434`·`T-435`·`T-436`·`T-437`·`T-482a`·`T-482b`이며 `docs/tasks.md`에 포인터 한 항목과, 공통화와 별개인 보안 헤더 점검 항목 하나를 뒀다. 현재 상태와 다음 한 작업은 바뀌지 않는다. 문서 전용이고 코드·운영 변경은 0이다.

## 2026-11-15 — 독립 검토의 통계 경고·예약 복구 보정

전체 CI43675611381이 성공한 후보 `893a2694ebb0e7d6cbfcb4edf0993ec84c85a2c0`을 James·Popper가 독립 검토했다. P0/P1은 없고 James의 공통 시각·미해결 예약 두 건과 두 리뷰어가 확인한 유가 통계 게시 경고 누락을 수정했다. 원본 성공 상태를 유지하며 게시 지연만 경고한다. 실제 경계 WSL/Docker·원 모집단 보존을 확인했고 최종 정확 CI·두 delta 검토·머지는 [PR204](https://github.com/digitie/kor-travel-transport/pull/204)와 [보고서](reports/2026-11-15-dagster-admin-resilience.md)에 정산한다. 이미지·실제 수집/액션·환경·스키마 변경0이다.

## 2026-11-15 — Dagster 상세·액션과 부분 장애 회복

실행·단계·처리 건수·안전 원인과 상태별 액션을 관리자에 연결했다. 부분 저장과 다음 주기 대기를 전체 실패로 증폭하지 않고 경고로 구분하며 전체 원천·저장 장애는 실제 실패로 보존한다. 선택적 분석 캐시와 완전한 고속도로 응답의 중복 조회도 정리했다. [계약·검증·한계](reports/2026-11-15-dagster-admin-resilience.md). 정확 CI·독립2검토·머지는 이번 PR 원장을 따르며 빌드·운영 배포·실제 액션 실행0이다.

## 2026-11-15 — 수집 반복 실패 복구·관리자 원인 상세

실제8352행 중 방향 공백1행의 전체 파싱 거부를 공급자 PR19/main894ea64로 해결하고 검증 제품af045fa를 정확 pin했다. 실제 SDK→DB 저장과 안전 Dagster metadata·관리자 상세를 통합한다. 바다허브 공식 파일 첨부 metadata 부재는 이전 정상본을 유지하는 별도 외부 계약 문제다. 정확 최종 CI/머지는 이번 PR 원장을 따르며 운영 이미지·서비스·DB·스케줄 변경0이다. [근거와 한계](reports/2026-11-15-collector-reliability.md).

## 현재 상태 — 2026-11-14 관리 UI map 공용 셸 정렬(PR201)

- 사용자 지시("map 최신 UI로 이식, 메뉴 구조 포함")에 따라 관리 UI 셸을 map 공용 셸로 바꿨다. lg 이상은 16rem 세로 레일(4rem 접힘 저장), 미만은 상단 가로 메뉴 띠다. 아래 2026-11-12 "Geo와 같은 모바일 드로어" 결정은 이 지시로 대체됐고 당시 이력으로만 남긴다.
- PR200은 main과 충돌해 최신 main 위 새 브랜치 `codex/forest-map-ui-20261114`(PR201)로 다시 적용했다. PR201 머지 뒤 PR200은 닫는다.
- 적대적 리뷰(James·Popper)의 P1(legacy CSS 변수 별칭 누락, 로그인 이동 경로 `//` 정규화, 로그아웃 일반 폼 POST 복구, 모바일 로그아웃 44px, 시각 패리티 스펙, 모바일 작업면 높이, 이 문서 갱신)을 반영했다. n150 live E2E는 이 후보에서 아직 실행하지 않았다.

## 과거 수용 — 2026-11-13 신고된 교통 회귀 후속

아래는 PR198이 기록한 11월13일 당시의 수용이다. 이후 관리자·수집 신뢰성·읽기 성능 변경의 운영 수용 근거로 사용하지 않는다.

- 기존 웹d9/API·CS4998 혼합을 실제 d9로 맞춰 ALL·극값을 복구했다. PC/mobile 지도 타일24개와 사용자의 해결 확인, 원20일정 복원·Managerhealthy·실제 부모종료를 완료했다. 이 배포를 반복하지 않는다.
- Top10/필터/분석 재조회와 공급자b146 소비는 PR196 main49c1688로 머지하고 API·CS8a9d38e7/관리자588b36d3에 실제 반영했다. 원20복원·5역할/Manager healthy·최종 첫Inv실제0/Main0/cgroup부재/68자식 종료다. 선행 부모1과 KRIC1건 공식 CANCELED/원문374개 동일은 보존한다.
- 정상 공항 수집10567/10569가 각각44개를 저장하고 공식 SUCCESS였다. 김포·김해·제주·인천의11월13일 실제 관측과 김포 분석API/PC1440·모바일375 날짜·line canvas를 확인했다. ALL5유종·각Top10·극값과 지도 타일도 실제 수용했다. 이 신고 후속은 완료이며 재배포/재수집하지 않는다.
- 남은 별도 한계: 항공편 출도착 중복 오류, 과거 지역 순위 membership 부재·저장 공백, 최대 응답1초 미달과 별도 터치375 차트 폭/스크롤 문제다. 수동 수집/원본삭제/과거 자료 추정0, 백업복원 사용자 생략. [정본](reports/2026-11-13-reported-runtime-regressions.md).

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

## 통합 후속 — 2026-11-13 PR191

- 22888 부모 빌드 계약을 정상 merge하고 기존6e0 line/engine/CSS/의존성 그래프를 보존했다. 새 수치표2곳만 공유 VirtualTable로 보정해 공통 guard 누락을 해결했다.
- 양 앱 공통 guard/타입·변경 lint/Doctor0, 표 전용 WSL/Docker각2PASS다. 원21개·1440/375 그래프 관측은 코드 동일 범위의 원 수용으로 보존하며 반복하지 않았다. [근거/원실패](reports/2026-11-13-parking-lines.md).
- 다음은 부모의 최신 우선 작업 완료 뒤 PR191 CI/두 독립 리뷰/머지 정산이다. 새 운영/생산 빌드/리뷰 확장은 하지 않는다.

## 현재 후속 — 2026-11-13 주차 이력·하루 흐름 line 차트

- 최근 주차 이력/날짜별 하루 흐름의 실제 데이터 plot도 공식 EvilCharts ECharts line으로 바꿨다. daily 명시적 결측 단절, 관측0, KST marker_at, 특별일·날짜·방향·키보드·포인터/터치 계약을 확인했다.
- 최종 순차 WSL/Docker각21·양 앱 타입/전체 lint/Doctor78·232파일0·Chromium1440/375 fixture·dispose와 캡처 검토가 완료됐다. [검증/원실패/한계](reports/2026-11-13-parking-lines.md).
- 다음 한 작업은 이 후속 Draft PR의 부모 CI/두 독립 리뷰/머지다. 기존 PR189에 쌓아 차이만 공개하며 운영 배포·생산 빌드·외부 수집은 하지 않는다.

## 현재 후속 — 2026-11-13 CI 표본 생성 비용

- 같은 health 시험에서 sample seed11.320→0.651초, setup11.799→1.220초를 관측했다. 전체4테이블 해시/ID/시각/원문과 기존 표본·요금·범위를 보존한다. 초도4개를 보존하고 리뷰 P1의 workflow 소스 루트 의존 시험만 제거해 최종 의미 회귀3개를 WSL PG18·backend-only `/app` Docker에서 확인했다.
- 다음 한 작업: 이 별도 후보의 exact commit을 부모에 전달해 독립 리뷰·실제 CI·머지를 정산한다. main push+PR/기존 job·전체 시험을 유지하며 기능 push 중복만 제거했다. 전체CI65분의 개선율·운영 배포로 과장하지 않는다. [근거](reports/2026-11-13-ci-sample-seed.md).

## 현재 우선 후속 — 2026-11-13 상세 버튼 P1

- PR192의 workspace-only 누락을 앱 고유 forest-map-detail 범위로 수정했다. 실제 embedded-map/coarse RED44px를 보존하고 embedded12·독립9조건32px/SVG16·pointer/keyboard/overflow0을 확인했다. 타입/lint/guard0이다.
- 다음 한 작업: 같은 PR192 후속 exact head를 독립 재확인·CI/머지한다. 원b5의9조건은 embedded 페이지 증거가 아니라는 한계를 [보고서](reports/2026-11-13-detail-buttons.md)에 명시했다. 전체 로그인 E2E/빌드·운영은0이다.

## 현재 우선 작업 — 2026-11-13 상세 버튼 크기

- Forest 상세 아이콘32×32/SVG16px 통일을 별도 codex/forest-detail-buttons-20261113에서 완료했다. PC/모바일/320font200·철도/유가/공공주차9조건 실브라우저와 타입/lint/의존성 guard0이다. 공용 설치본/데이터/차트·운영 변경0이다.
- 다음 한 작업: 이 작은 CSS·E2E·문서 후보를 Root에 인계해 Weather의 같은32px와 함께 exact CI/리뷰·머지를 정산한다. [원장](reports/2026-11-13-detail-buttons.md). 기존47c70 통합 CI는 별개로 보존한다.

## 현재 상태 — 2026-11-13 유가·main 빌드 계약 통합

- 유가 후보2da65ed와 main PR187 merge4b24e0d를 정상 merge해 문서3개 충돌에서 양쪽 기록을 보존했다. 유가 제품f4cc5aa와67경로 API는 그대로다. Node22.23.1/npm12.0.1·strict 설치·non-root 계약과 ECharts6.1.0/Motion14.12.0을 함께 유지한다.
- 사양 --check·타입·공통 의존성 guard0, 빌드 계약4개·runtime fixture19개가 통과했다. 제품/사양 diff0·lock 비root 그래프 동일이다. 다음 한 작업: 정상 merge의 exact CI·Root 독립 리뷰/머지를 정산한다. 기존 완료 시험은 반복하지 않으며 빌드·운영·수집0이다. 과거 빌드 후보 이력의 미완 실제 이미지/운영 수용을 완료로 바꾸지 않는다.

## 유가 분담 인계 — 2026-11-13

- 요청12~15의 유가 30일·전체 유종·EvilCharts·Top10/주소·상세 순서를 구현하고 집중 DB/프론트/실제 fixture 화면을 확인했다. 과거 누락 순위는 미제공으로 남기고 알려진 최저가 한 곳을 보존한다. [정본](reports/2026-11-13-fuel30-evilcharts.md).
- 다음 한 작업: Draft PR190의 후속f4cc5aa 사양/공식 helper를 Root에 전달하고 새 CI·독립 리뷰·통합/머지를 정산한다. 기존47개와 별도 OpenAPI 계약2개/StrictMode 회귀2개는 각WSL/Docker PASS, full Doctor243파일0·타입/lint0이다. 원 CI의 backend사양/adminDoctor 실패는 보존했다. 빌드·운영·수집/재집계는 하지 않는다.
- 다른 Weather/공항/항공편/고속도로/캐시 요청은 병행 범위이며 이 유가 분담으로 완료 처리하지 않는다.

## 이전 빌드 후보 인계 — 2026-11-13 main 충돌 해소 통합 후보
## 통합 현재 상태 — 2026-11-13 공항 기능과 main 빌드 계약

- PR189 공항 소스 cf905와 main4b24e0d(#187)의 빌드 계약을 통합한다. 양쪽 코드/기록을 보존하며 package의 ECharts/Motion과 Node/npm/strict 계약이 함께 남는다. 기능 검증 원문은 아래 공항 기록이고 새 통합 CI/머지 수용은 아직 미완이다.
- #187의 코드 main 머지와 실제 새 이미지/운영 수용은 다르다. 아래 과거 후보 기록과 미완 gate는 이력으로 유지한다. 0037은 #188로 수정·별도 WSL/Docker6개씩 검증됐으며 다른 destructive downgrade까지 완료한 것은 아니다.

## 현재 후속 — 2026-11-13 공항 주차 차트·통계 화면

- 공항 주차 파이/명시적 P번호 동심원과 요일·특수일 ECharts 히트맵, 탭 변경 시 분석 요청 취소, 열린 고속도로 통계의 저장 자료 갱신을 구현했다.
- 운영 조회/제공기관 재호출 없이 코드·격리 회귀로 확인한다. 항공편 잘못된 변경 시각 방어는 실제 제공기관 빈 응답의 해결 증거가 아니다.
- 검증과 남은 한계: [작업 정산](reports/2026-11-13-airport-charts-flow.md). 다음 한 작업은 PR189의 부모 두 리뷰/CI/머지 정산이다. P1 WSL/Docker각13, CI 후속 WSL/Docker각8·타입/lint·Doctor full70파일 warning0·PC1440/mobile375 숫자/Enter/로딩/dispose fixture가 완료됐고 선행 Docker56/13도 완료다. 원 frontend CI 실패는 보존하며 새 HEAD의 실제 CI 수용을 확인해야 한다. 운영 수용과 기존 두 SVG 시계열의 line 전환은 별도다. 새 이미지/운영 변경은 하지 않는다.

## 현재 상태 — 2026-11-13 코드 수정과 머지만 수행

## 현재 상태 — 2026-11-13 main 충돌 해소 통합 후보

빌드6a0fc0fa와 PR188 main e88f5b73를 격리 worktree에서 통합했다. 충돌은 문서3개였으며 main의 코드·시험과 빌드 코드·C11 bytes는 각 원본 그대로다.
순수 계약119PASS(기존115+main mock-only4)이며 실제 DB/DDL·이미지/브라우저는 미실행이다.
main의 기존 Ruff 스타일3개는 별도 관측으로 남겼고 전체 backend lint 성공을 주장하지 않는다.
다음은 통합 head의 원2 bounded 재검토·push/PR exact CI다. 6a와 모든 과거 원문을 유지하며 운영 변경0이다.

## 이전 빌드 후보 인계 — 2026-11-13 관리자 startup directory-mode 후속 후보

startup-only 진단은 기본 USER/CMD에서 EACCES scandir /app/public/fuel-brands, PID1 exit1·OOMKilled=false였다.
원 archive0775 대비 producer context0700을 확인해 data_filter의 directory-mode 생략과 umask077 상호작용을 수정했다.
파일/소유자 보호와 private root0700은 유지하고 하위 directory만 안전한 archive0755로 추출한다.
회귀 전1FAIL·작은 전체115PASS이며 새 image/runtime/HTTP/browser는 아직 미실행이다.
d65/source2·15da 실제 이미지·원124/R2 실패를 유지한다. 다음은 source3 원2 재검토·exact CI·새 정상 이미지 QA다.

## 이전 빌드 후보 인계 — 2026-11-13 OCI exporter CSV 경계 후속 후보

B-TRBUILD-P2-01을 stdlib CSV 직렬화로 수정했다. 정상/쉼표/quote/중복 dest 회귀 전3FAIL/1PASS,
후 전체 작은 계약114PASS이며 실제 Buildx bake --print의 네 dest도 모두 경계 안에 보존됐다.
print-only 검사는 daemon 없이 실행했고 실제 OCI image export/ABI 수용은 아니다.
15da Docker 후보 normal build PASS·원 runtime124 NOTPASS/Node 미시작·cleanup0을 보존한다.
다음은 원2 bounded 재확인·새 exact CI와 IO 회복 후 실제 UID/worker/auth/지도 수용이다. blind retry·새 build/apply0이다.

## 이전 빌드 후보 인계 — 2026-11-13 취소 처리 후속과 최종 Common ref 연결

bdb2 불변 후보에서 EOF 최종 wait 취소 회수와 redacted log flush를 보강했다.
회귀 전2FAIL/1PASS·후3PASS, 작성자 격리 Python110PASS이며 실제 Docker 취소 검증은 미완이다.
Common 실제 merge36e4d285ea926b9d8c20da4221ade86ebf74c04d의 도구 guard와 두 생산 Node Dockerfile을 연결했다.
공개 bdb2 이미지 R2 PASS와 원124 NOTPASS를 별도 보존하며 후속 이미지의 PASS로 소급하지 않는다.
다음 한 작업은 원2 bounded 재검토와 최종 exact CI, 새 역할 이미지/ARM 수용이다. 새 build/apply는 아직 실행하지 않는다.

## 이전 빌드 후보 인계 — 2026-11-13 빌드 생태계 소스 후보

PR180 merge110d(tree389164) 기반 build-only delta를 구현 중이다.
7aec와 동일 tree여서 dirty B1을 보존한 fast-forward로 정렬했다.
Node/npm·Make·불변 normal image wrapper·기존 prebuilt 재사용·지도 E2E oracle 교정 후보와
WSL 격리 unit100PASS가 있다. 실제 image/운영/SDK/SSH/DB/Map 작업은 실행하지 않았다.

다음 한 작업은 후보를 고정해 Python3.12/fresh Linux full gate·browser QA·원2리뷰로 넘기는 것이다.
Common 실제 toolchain guard ref 이전 publish는 보류한다.
B4 웹 runner/USER node·cache/probe도 구현했고 작은 계약 Python107/Node19PASS다.
실제 새 image QA는 미완이다. archive LF/production target 음성 대조와
현재 외부 API gateway 대 비활성 legacy build 역할 구분도 소스에 반영했다.
backend/CS/gateway UID는 ADR-017 역할별 예외로 보존하고 T-DOWNGRADE-GUARDS-20261113은 P2 OPEN이다.
과거 FAIL을 현재 PASS로 바꾸지 않는다.
[계약·남은 gate](design/2026-11-13-normal-image-build.md), [task](tasks.md).

## 인계 이력 — 2026-11-13 코드 수정과 머지만 수행

- #180은 main `110d663316c23007d3cd803b7849fe45393b18e7`로 머지 완료됐다. 별도 빌드 작업자의 #187은 이번 수정에 포함하지 않는다.
- 남은0037 원장 downgrade 경합 보호를 구현하고 회귀 코드를 추가했다. 두 독립 정적 리뷰에서 확정 지적 없음이다. 사용자 지시로 빌드·테스트·실화면·운영 실행은 하지 않았으며 새 통과 결과는 없다.
- 당시 다음 작업은 보호 수정 PR 머지였으며 이후 #188/e88f5b73에 반영됐다. 실행 검증은 별도 미완이다. 앞서 요청한 Weather/Forest21개 개선사항은 별도 미완이며 이 수정으로 완료 처리하지 않는다.

## 과거 상태 — 2026-11-12 장기 미처리 PR 우선 정리

- 오래된21건은 #180의 전체 Git 조상으로 확인해 중복 종료했다. main 반영 완료를 뜻하지 않으며 #180을 최신 main과 통합한4c06으로 갱신했다. #186은 별도 작업으로 유지한다. 원 브랜치·실패·검증 이력과 타 작업자는 보존했다.
- 다음 한 작업: #180 통합 후보의 백엔드 CI·격리 UI·두 독립 리뷰를 정산하고 실제 검증 결과로 main 반영한다. 이후 사용자 차트·지도·반경 API·통계·KMA·NVMe21개 요청을 이어간다.
- 세부 근거: [장기 PR 정리](reports/2026-11-12-pr-consolidation.md). 운영 변경0/백업·복원 생략/prune OFF.

## 2026-11-10 — 현재: #179 배포·120개 보강·실제 소비 수용

운영 API/수집기는4998226의1688e6ad/64ec62a2이며 다섯 역할·Manager healthy, 원20복원·schema0042·키/환경/다른 서비스 보존이다.
기존 KRIC 자연 종료와 배포 최초1be6ea1d 실제0/done·소유 자식326개 종료를 확인했다. 공식 첫 job은 제공자 응답 예외로
FAILURE/3개 저장, 별도 후속은 실패 주소 재조회 없이 SUCCESS/117개 추가 저장이다. 일반116·도시4, 총120개를 보강했다.
Map용1466개 두 페이지의 빈 좌표173→53·여수엑스포 실제 좌표·DB/항목 SHA 동일·조건부304를 Map의 기존 소비 연결로 확인했다.
Map 적재/스케줄은 변경하지 않았다. CPU는 서버 본체5%대·주요 자식58~59%의 제한된 표본이며 최적화 완료로 쓰지 않는다.
Weather main3bcda7e1과 API64MiB/8192개·Dagster4MiB/1024개 캐시는 PR221에서 실제 완료했다.

다음 한 작업은 남은53개의 원천 주소·미제공/불일치·제공자 오류·부분/범위 좌표를 구분해 보완하는 것이다.
같은 실패/미일치 주소를 즉시 재조회하거나 기존 원천 좌표를 추정값으로 대체하지 않는다. [운영·실패·잔여 근거](reports/2026-11-10-rail-address-coordinates-179.md).
아래 구현/배포 전 기록은 이력이다. 제품 CI42819606265·42819855014는 모두 backend/frontend/관리자 SUCCESS이며 live-e2e는 생략이다.

## 2026-11-10 — #179 주소 기반 역 좌표 보강 구현

기존 장소 수집기에 원천 상세 주소가 일치하는 역 좌표 보강과 철도 전용 op config를 추가했다. WSL/Docker PG18 각각101개·새 lint0을 확인했고 재수집 보존·새 export/구 cursor 경계를 검사했다. 새 이미지와 실제 보강 job은 아직 미완이다. CPU는 서버 본체5%대·주요 자식58~59%의 제한된 표본이며 quota/worker를 바꾸지 않았다. [근거와 다음 단계](reports/2026-11-10-rail-address-coordinates-179.md).

## 2026-11-10 — 본문 개선 새 이미지·0042 실제 수용

제품7a5d0c4의 API74e235b7·수집기89b77f19와0042를 반영했다. 원 수집 자연 종료·구 cursor466개 동일·
원20복원·다섯 역할/Manager healthy·정식 준비job SUCCESS·HTTP200/304와 전체1466개 지문을 확인했다.
운영 첫 수용 GET3.9575초/3044.0156초이며, 격리 유휴1.179/1.464초·준비 후1.382/1.200초와 구분한다.
미준비7.556~8.903초·조건부 비용은 남는다. 원 배포 부모1은 보존하고 재교체 없는 completion firstad793607 실제0으로 정산했다.
전체 CI backend는 최신 관측에서 진행 중이며 두 UI job은 성공이다. [실측·실패·정본 SHA](reports/2026-11-10-reference-artifact-improvement.md).

## 2026-11-10 — 최초 본문 구성 지연 상세 분석 완료

최신 사용자는 추가 수정 전에12.43초의 이유부터 상세 분석하라고 지시했다. 제품 코드는 바꾸지 않고
같은 ARM64/운영 데이터의 격리 snapshot 쓰기를 측정했다. 최초9.651/9.908초 중 전체 구성8.746/8.950초,
주소1.769~2.893초·항목 저장2.663~3.458초·입력 지문0.716~1.095초를 확인했다. 주소는 원천 조립 시간에 포함된다.
장기 유휴 뒤에도 본문을 재생성하는 cursor/본문 수명 결합이 핵심 구조적 원인이다.
[상세 원인·계획·측정 한계](reports/2026-11-10-reference-cold-build-analysis.md). 분석 부모/전용 PG 정산·운영 다섯 역할 불변 완료.
다음 한 작업은 불변 본문과 짧은 cursor의 수명을 분리하는 후속 구현이다. 이번 분석에서는 제품 수정/재배포0이다.

## 2026-11-10 — Weather PR210 참고 Forest 성능 개선·운영 반영 완료

별도 branch `codex/forest-performance-pr210-20261110`에서 Map 기준정보 반복 구성과
철도 카탈로그 비용을 줄였다. PR210은 제품 코드가 아닌 문서다. 실제 입력 지문과 완료 본문을
분리하며 새 상태 TTL·SDK·웹·migration은 추가하지 않았다. [실측·설계·원장](reports/2026-11-10-forest-performance-pr210.md).
WSL20개/보정1개·Docker PG18 21개 통과 뒤 제품d0c9010의 API5bee4f97·수집기37f45393를 반영했다.
다섯 역할 healthy·원20복원·Manager healthy·두 부모 실제0/자식 종료까지 확인했다.
단일 HTTP는 조건부4.624→1.807초·카탈로그4.071→2.442초이며 최초 전체 구성12.426초는 남는다.
PR178은 Draft다. 제품 CI42727647602는 backend1813통과·2생략·54 subtest 통과와 frontend/관리자 성공으로 완료했다.
위 상세 분석은 이 제품의 최초 구성 한계를 더 조사한 후속이며 기존 배포를 반복하지 않았다. 아래 PR177 이미지는 이전 운영 이력이다.

## 2026-11-10 — PR177 최신 새 이미지 반영 완료

사용자 지시로4dac82d의 새 API b9ac0d18·수집기22f47ac5를 반영했다. 다섯 역할 healthy·
새 release/DB ready·철도/유가 HTTP200·원20복원·Forest location·Manager healthy를 확인했다.
수집기 Settings 신규 MCP 필드 때문에 원 배포 부모1이 된 이력을 보존하고, 기존 필드/환경 동일성을
검산한 completion first67dcc9b3 실제0/Main0/cgroup부재로 재교체 없이 마감했다.
기존 유가 수집 SUCCESS·공항/고속도로 FAILURE는 별개로 보존한다. [실제 원장과 경계](reports/2026-11-10-pr177-image-release.md).
PR177은 Draft이며 이 배포의 추가 이미지 작업은 없다.

## 2026-11-10 — PR177 후속 전체 CI 성공

수정 커밋7ff7b52의 [CI42604663260](https://github.com/digitie/kor-travel-transport/actions/runs/42604663260)는
backend/frontend/관리자 모두 성공했다. Backend1793통과·2생략·54 subtest 통과이며 migration·
Alembic/OpenAPI 검산도 성공이다. live-e2e는 생략이므로 기존 실제 운영 수용과 구분한다.
원 CI42590864342의 두 실패는 이력으로 보존했고 CI 대기 항목은 완료 목록으로 옮겼다.
이번 마감은 문서만 변경하며 운영 제품36dd849와 이미지·DB·수집 상태는 바꾸지 않는다. PR177은 Draft다.

## 2026-11-09 — PR177 재확인·CI 회귀 기대값 정정

문서 HEAD b9a4e28의 CI42590864342는 frontend/관리자 성공, backend1790통과·2실패·2생략이었다.
새 일반철도 op가 추가된 job을 단일 실패 op로 가정한 시험과 MCP 추가 전 gateway 개수 기대값을
WSL에서 그대로 재현했다. 각 수집 op의 키 가림을 독립 검증하고 모든 전달 경로의12302 포트를
검사하도록 고친 뒤 WSL/Docker 각각87개가 통과했다. 현재 계약 문서의 TAGO source도 KRIC으로 정정했다.
원 CI 실패는 보존하며 집중 검증과 후속 전체 CI 성공은 위 최신 정산에서 구분한다.
제품36dd849·기존 이미지/DB/수집 상태는 이 테스트·문서 수정으로 바꾸지 않았다.

## 2026-11-09 — KRIC 일반철도358건·Map1466건과 세 서비스 복구 완료

제품36dd849의 API3123a377/CS5d8a50fc를 적용하고 기존18개 서비스/원20상태를 복구했다.
Weather/Geo/Forest Manager healthy다. 정식 c56323f9/앱8603 성공·신규358건과 기존1108행 지문 동일,
실제 Map peer1466건 두 페이지200/304·전주/순천/익산/안동 DB/API 좌표를 검산했다.
사용자가 승인한 대기1건만 priority0→10으로 바꿨고 기존 KRIC 시간표의 자연 종료·그룹1을 보존했다.
새358건의 좌표 미제공160건·기존13건을 보존하며 Map 적재/주간 예약은 담당 후속이다.
Docker daemon nil-pointer panic 뒤 systemd 재시작이 동시 중단의 직접 원인이었고 촉발 경로는 미확정이다.
[최종 원장·실패 이력](reports/2026-11-09-kric-general-rail-reference.md), Draft PR177/SDK14. 추가 재빌드·수집·main merge0.

## 2026-11-09 — 이전 진행 기록: 서비스 복구 수용·수집 대기

아래 세 절은 완료 전의 관측 이력이다. 현재 상태는 위 최종 수용과 PR 재확인이 우선한다.

새 API3123a377/CS5d8a50fc(제품36dd849) 적용과 기존18개 서비스 복구를 완료했다.
세 앱 Manager healthy·원20일정·기존 도시철도1108 지문/원16CID·환경/마운트가 같다.
R2 first245a419f는done/Main0/CG부재, 원 두 종류의 실패도 보존한다.
공식 rail_reference_collection_job c56323f9는 기존 순서로QUEUED이며 제출0을 저장 성공으로 바꾸지 않는다.
다음은 같은job358역 저장/Map 대조다. [정본](reports/2026-11-09-kric-general-rail-reference.md).

## 2026-11-09 — 이전 진행 기록: KRIC 일반철도·KTX와 서비스 복구

최신 인간 지시로 TAGO 미배포 후보를 KRIC으로 대체했다. 공식397행/358역·좌표198역과 목표4역을 확인했고 provider WSL/Docker291개·mypy 통과다. 공유서비스18개 중지는 장애이며 복구가 승인됐다. 다음은 최소 API/CS 이미지 적용 뒤 기존서비스 복구·공식수집·Map 수용이다. [상세](reports/2026-11-09-kric-general-rail-reference.md).

## 2026-11-09 — 대체된 이력: 미배포 TAGO 일반철도 후보

현재 `codex/forest-tago-stations-20261109`에서 일반철도 source·합성 export를 구현했다.
기존 TAGO API의 실제 catalog200/지역16개를 확인했고 새 키·SDK·migration은 필요하지 않다.
KRIC1108건과 미제공 좌표·기존 코드/cursor를 보존한다. 다음은 최종 소유권 세션 검증과
최소 API/CS 이미지 반영·공식 최초 수집·Map peer의 전주/순천/익산/안동 대조다.
[상세](reports/2026-11-09-tago-general-rail-reference.md), 정본 `forest-tago-stations-20261109/plan.json`.

최종 소유권 집중11개는 WSL/Docker PG18에서 각각 통과했다. 첫 빌드는 Docker 자식1, R2는
사전 healthy 검사 실패로 실제 종료했고 원 실패를 보존한다. 04:45 UTC Docker 재시작 뒤 공유 DB·
Dagster·세 앱 등18개 컨테이너의 중지를 관측했다. 별도 점검 여부·기존 동일 컨테이너 복구 범위의
사용자 응답을 기다린다. 새 배포·TAGO 수집·다른 앱 재가동은 아직 실행하지 않았다.

## 2026-11-09 — Map 철도·해운 적재 준비 완료

운영 API·수집기의 공통map flag를ON했고 철도·해운 수집 flag/예약은 기존ON을 유지했다.
같은 API/CS 이미지·schema0041·환경·다른 서비스를 보존하고 원20복원·Manager healthy·운영 부모 종료를 확인했다.
공식 최초 기준정보는 철도1108·항구753건이며 실제 Map n150에서 완결200/304를 확인했다.
좌표null13/611건과 해운 후속 위치 보충job 실행 중을 보존한다. [운영 정산](reports/2026-11-09-map-reference-activation.md).
다음 담당 작업은 Map의 새 T3 reader 적재1회와 주간 예약 활성화다. Forest에서 Map 작업을 실행하지 않았다.

## 2026-11-08 — 유가 MCP 외부 HTTPS 연결 수용

`https://forest-api.digitie.mywire.org/mcp`를 기존 서비스 토큰으로 연결할 수 있게 반영했다. 기존 gateway 이미지만 재사용해 gateway역할만 교체했고 API/수집기/Weather/DB·원47일정과 raw export 제한은 유지했다. 실제 TLS·두 프로토콜/도구2개·반경/전국/좌표 시군구를 검산했으며 토큰 없음/오류404·기타 쓰기/관리/raw export 차단도 확인했다. WSL/Docker gateway39개씩·원source권한 정산·두 첫 부모done/Main0/cgroup부재·Managerhealthy를 기록했다. 토큰 값은 문서/Git에 넣지 않는다. [연결법과 실제 한계](fuel-mcp.md).

## 2026-11-08 — 같은 API의 유가 검색 MCP 실제 반영

제품a3fbb4e/API857b507b를 같은12302 `/mcp`에 반영했다. 반경·전국·좌표 시군구5유종과 독립 반경 산술 PASS, 기존108 distribution/provider138파일·CS/웹/gateway/Weather/원47일정·DB0041을 보존했다. 공개 gateway는 미개방이다. [실제 계약과 한계](fuel-mcp.md). 원장SHA 5ae25e420f2e850d0495604fab09f065fcf19152b8c509f03cfd14a3c703deb9.

## 2026-11-08 — 유가 검색 MCP 소스·집중 검증·Draft PR 인계 완료

같은 API process/port의 opt-in `/mcp`에 반경 최저가·평균과 전국/현재 위치 시군구의 영구 통계를 제공한다.
전5유종·이번 성공 수집분·동률·시각/미제공을 보존하고 GPS/IP나 가까운 주유소로 위치를 추정하지 않는다.
Python3.12 PG18 WSL/Docker22개씩·실제 SDK 두 프로토콜·격리 gateway·신규16개만 추가/기존 의존성 보존을
검산했다. 기존 SDK 재설치·schema/수집·운영 변경은 0이다. [MCP 안내](fuel-mcp.md).
제품 `a3fbb4e9dca25e059efaef1d59d81d4885206366`은 [stacked Draft PR175](https://github.com/digitie/kor-travel-transport/pull/175)로 인계했다.
ARM64 cp312 신규16 wheel 검산을 마쳤고 `forest-fuel-mcp-20261108/root/runtime-handoff.json`에 실행 경계를 기록했다.
다음 한 작업인 실제 API 이미지·gateway MCP CIDR/HAProxy·공개 URL 수용은 Root가 별도로 수행한다.
기본 활성화 false·gateway MCP CIDR empty deny를 유지한다.

## 2026-11-08 — 남은 조회 지연·대표 카드 겹침 수정

2026-11-08 남은 조회·대표 카드 후속3이미지와 마지막 Weather 웹 전용 수정을 실제 배포하고 n150 PC/모바일·Manager/원47상태/첫 부모 종료로 수용했다. [보고서](reports/2026-11-08-remaining-read-and-overlap.md)에 실제 HTTP/이전 실패·한계를 정산했다. 정본 SHA 04a0622ca18995913794218d73ed0591040c532e1978fe8bd6a46ddb71502786. 전체1초/원천 stale는 남는다.

2026-11-08 첫3역할 배포는 실제0으로 완료했으나 HTTP current503/일부 카드 입력·복합 모바일 수용 실패를 보존했다. 실제 재현에 따른4키집합 조회/배열 목록·summary 입력/명시 접기 후속을 검증했으며 새 이미지 반영이 남았다. [원장](reports/2026-11-08-remaining-read-and-overlap.md).

대표 카드의 원 좌표·전5유종을 보존하며 화면상 충돌을 분리했다. 공간 부족 시 지도 내부의 한정된 스크롤 목록으로 모든 대표를 읽고 선택한다. 원점 연결·키보드 접근을 보존하며 WSL/Docker37개씩·타입/린트·실제저장DTO15지역 Firefox fixture를 검산했다. 아직 새 UI 이미지 배포 전이다.

실제 새 이미지·Manager/일정·HTTP·n150 PC/모바일 결과는 배포 뒤 별도로 정산한다. 기존 실패와 속도 목표 미달은 유지한다. 원장 weather-forest-remains-20261108/plan.json, UI 원문 fuel-region-overlap-20261108/manifest.json. 새 리뷰/SDK설치/백업복원 게이트는 추가하지 않는다.

## 2026-11-08 — 대량 유가 지도 새 이미지 실제 반영

최종 n150 Firefox157 PC/모바일 지도·확대 경로·선택 가격/그래프·logout303·자식 종료를 수용했고 실제 캡처를 검토했다. MAP-LARGE-20261108은 완료 목록으로 이동했다. 남은 전체1초/카드 겹침은 보고서에 유지한다.

제품 a8869693b84bf615007c17efb60e47b7a13984bf를 API·수집기 이미지11418aa1에 반영했다. API67e9174c/수집기dee4b424 healthy·포트12302/12306·schema0041/SDK18864a3/키·다른 환경·웹/다른 서비스 보존·원20일정 복원·Manager healthy를 확인했다. 첫Inv3cad34a9fdb7423b96c7bfa9d29d283e는 실제done/Main0/cgroup부재이고 전체84자식 종료0이다. 실제5,000곳7.36MB HTTP는12.79→4.36/4.03초, 화면 범위756곳은3.89→1.31/0.93초이며 각각 항목 SHA가 같았다. 이는 단일 순차 표본이며 cache hit/cold/p95/코드 단독 개선율로 해석하지 않는다. 1초 전체 응답 목표와 기존 카드 겹침/신선도 지연은 남는다. PC·모바일 최종 관측은 아래 보고서에 별도 정산한다. [실제 결과](reports/2026-11-08-large-fuel-map.md).

## 2026-11-08 — 대량 유가 지도 집합 투영·완료 검증 재사용 구현

사용자 추가 지시로 실제16~21초인5천 장소 경로를 개선했다. 단일 fuel PG 요청은 집합 JSON 투영과 같은 전체 DTO 검증을 사용하고, 실제 DB JSON 전체 바이트가 같을 때만 완료 검증 결과를 재사용한다. source 읽기/metadata 갱신은 매 요청 유지해 TTL/반영 지연이 없다. 필드·좌표/시각/NULL·유종 필터·schema·SDK·웹은 유지한다. codec은 최대2건/worker에서 실행하며 WSL/Docker PG18각36·후속5 통과와 전체 바이트 SHA 동일을 확인했다. Native 구간 재사용1.8~2.3초는 운영 HTTP/p95가 아니다. 아직 새 이미지 반영 전이며 기존 Weather Root의 자연 종료 뒤 이어간다. [구현·검산·한계](reports/2026-11-08-large-fuel-map.md).

## 2026-11-08 — Forest 추가 조회 개선 이미지 배포·실제 수용

제품22d53a4를 API/수집기eb0d0392에 반영하고 원20복원·Manager healthy·schema0041/SDK/환경·다른 역할 보존·첫Inv6ece 실제done/Main0/cgroup부재·전체87자식 종료0을 확인했다. HTTP8요청200과 PC1440/모바일375 대표 카드·선택 가격·overflow/로그아웃을 수용했다. 모바일 원 assertion 실패 원인은UNKNOWN으로 보존하고 같은 이미지의 별도R2 PASS를 구분했다. 실제 지도5,000곳16.22/20.86초는 기존12~13초보다 느렸고 국소 CPU 개선을 HTTP 개선으로 과장하지 않는다. 1초 목표와 카드 겹침/갱신 지연은 미완이다. 정본 SHAb6922904182173e4c8cc8fe6300243a40ce5ff86b1d1a993bb31396b28fac286. [결과·한계](reports/2026-11-07-read-next.md).

다음 운영 작업은 Weather 기존 수집 자연 종료 후 승인 최대60초 reader 캐시의 API 배포다. Forest는 완료분을 재빌드·재검증하지 않는다.

## 2026-11-07 — 추가 조회 개선 구현·집중 검증, 새 배포 진행

사용자 추가 요청으로 Forest의 부모/장소 좌표 이중 검증 구성과 Weather의 JSON UTF-8 크기 중복 계산을 줄였다. 값·검증·상태/신선도·예산을 보존한 국소 전후 검산과 Forest WSL/Docker PG18각26개·Weather각40개를 통과했다. 겹침은 합산하지 않는다. Weather5초 초과 원 관측과 wall이 좋아지지 않은 cohort batch 후보를 보존했고 timeout 확대/추정 index 변경은 하지 않았다. 새 이미지·실제 배포는 아직 완료 전이며 기존 수집 자연 종료 정책을 유지한다. [근거와 남은 실제 단계](reports/2026-11-07-read-next.md).

## 2026-11-07 — 조회 성능 세 회차 실제 배포·수용 완료

제품aeff45/API·수집기 이미지791eb754를 실제 반영했다. 기존 KRIC f124dfa4의 공식 SUCCESS 자연 종료·worker 부재 후 수집기를 교체했고 다섯 역할 healthy·원20일정 복원·schema0041·SDK/키/환경/다른 서비스 보존·Manager healthy를 확인했다. 첫Invd6dc715d는 실제 done/Main0/cgroup부재, 전체271개 소유 자식도 실제0·종료다. Weather 세 회차 완료 원장과 함께 최종 정산했으며 새 리뷰/머지·백업·복원·migration·prune는 없다.

실제18GET200·Firefox157 PC1440/375의 선택 평일 시간표488행/첫막차·유가 전유종 대표값/선택 가격 DTO-DOM·overflow0·로그아웃303·브라우저 종료를 수용했다. 대량 지도12.28/12.90초는1초 목표 미달이며 p95/cold·코드 단독 개선율 보장은 아니다. 갱신 지연/대표 카드 겹침·기관 자료 없음·Weather stale/미제공과 원 실패는 유지한다. 유가 이력 로딩 중 PNG를 새 그래프 완료 증거로 쓰지 않는다.

정본 final-acceptance.json SHA `d6babc0574fa684e525aa166249d9f6c7c2ee2bf49dcca3dac1cb4ad1294caab`. 승인된 세 회차 후속의 다음 운영 작업은 없고 자동 후속을 종료한다. [최종 결과·한계](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 세 회차 새 이미지·API 반영, 수집기 자연 종료 대기

제품aeff45의 API/수집기 공용 이미지791eb754를 실제 빌드하고 API CIDf00d0540에 우선 반영했다. 원 첫 보조 빌드의 Docker 실행 전 경로 표현 오류·failed 종료를 보존했으며 별도R2는 done/Main0/cgroup부재·native/SDK/키 검산을 마쳤다. 새 API의18GET200·유가 목록1,000곳3.90/1.87초·지도5,000곳12.28/12.90초를 관측했다. 수집 정지/부하 상태가 달라 코드 단독 개선율·p95로 과장하지 않고1초 목표 미달을 유지한다.

Firefox157 PC1440/375에서 선택 평일 서울역488행·첫차/막차 API-DOM·overflow0·로그아웃303·브라우저 종료를 확인했다. 유가 화면도 PC/모바일 대표 카드15/12개의 전유종·선택 주유소 가격을 DTO-DOM으로 대조했고 잘못된 role locator의 원 FAIL을 별도 보존했다. 단일 Root1577adcb3e/첫Invd6dc715d는 원20 pause 후 기존KRIC의 자연 종료를 기다린다. CS 교체·원20복원·Manager·최초 부모 실제 종료 전이므로 전체 배포는 아직 수용하지 않는다. [실제 결과와 한계](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 조회 성능 세 회차 구현·집중 검증 완료

3회차는 시간표를 읽을 때 전체 active1,108코드 ORM을 만들던 것을 필요한 기관·노선의 Core 투영으로 줄였다. 특정 노선14개 이름의 같은 SHA에서 조회 wall290→15ms·CPU120→10ms였으며 전체 HTTP 보장은 아니다. WSL SQLite12·격리PG18 WSL14·Docker14개를 통과했고300역5개 SQL·행선지·부산 시각·달력/stale 규칙을 보존했다. 전용 PG는 종료·제거했다.

앞선 중첩 가격 모델·목록 Core 투영까지 세 회차 코드는 완료했다. 다음은 같은 SDK/의존성·schema0041·웹/환경/다른 서비스를 보존하는 최소 새 API/수집기 이미지와 실제 운영 수용이다. 아직 운영 반영 완료가 아니며 기존 수집은 자연 종료를 기다린다. [전후 검산과 폐기한 후보](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 조회 성능 2회차 Core 투영 검증

유가 목록의 응답 전용 주유소/가격 ORM 객체6,000개를 열 투영으로 제거했다. 실제 READ ONLY PG18 교대 검산은 같은1,000곳/5,000가격·같은 SHA에서 identity map6,000→0·CPU867→775ms였다. WSL SQLite·WSL PG18·Docker PG18의 API 회귀2개씩과 ORM 재생성 방지 검사를 통과했고 소유 PG를 정산했다. 국소 측정이며 운영 HTTP 수용은 아직이다.

UTC LRU 후보는 새 datetime 객체의 hash 비용을 포함하니 더 느려 채택하지 않았다. 인라인 후보도 차이가 없어 원 helper를 유지했다. 다음은3회차의 역 시간표 이름 조회 범위 개선이며 새로운 리뷰/백업/SDK 설치를 추가하지 않는다. [근거와 폐기한 후보](reports/2026-11-07-read-max-optimization.md).

## 2026-11-07 — 조회 성능 세 회차 시작·1회차 가격 모델 개선

Weather 세 회차 실제 배포 수용 뒤 Forest를 시작했다. 운영 기준 유가 목록1,000곳7.00~7.64초·지도5,000곳20.74~22.19초, 역 카탈로그2.37~2.94초·일반 주차장1,000곳3.09~3.82초를 확인했다. READ ONLY 프로파일에서 SQL5회 약2.18초와 Python 모델 생성30,001호출4.79초를 분리했다.

첫 개선은 유가 중첩 모델의 Python 생성 반복을 없애고 부모의 같은 C validator를 쓰는 것이다. 고정 ARM64 DTO5,000×5 교대 측정의 wall2678→2292ms·CPU1861→1698ms와 출력 SHA 동일을 확인했다. WSL SQLite·WSL PG18·Docker PG18의 동일 API 회귀2개씩·새 Ruff 진단0을 확인했다. 운영 HTTP 개선율이나 최종 배포 성공으로 표현하지 않는다. 다음은 나머지 병목을 측정·개선하는2·3회차이며 원본·기존 통계·키·일정/다른 서비스는 유지한다. [측정과 선택지](reports/2026-11-07-read-max-optimization.md).

## 2026-11-03 — 양 앱 성능·키 없는 주차장 파일 수집 운영 수용 완료

Map의 주차장 기능을 Forest 직접 SDK 수집·0041 DB·공개/인증 API·일반 주차장 화면으로 이식했다. Map 데이터 pull은 없다. 원자 게시·미완 수집 보존과 PG18 WSL/Docker 집중 회귀, 프런트 집중 검증을 통과했다. [검증 범위와 측정](reports/2026-11-03-parking-owner-read-performance.md)을 따른다.

Weather·Forest의 읽기 성능 수정은 운영 반영 완료다. 최신 Forest API·수집기는 f60b023/SDK18864a3/이미지e7cdd88e, 관리 화면은604b10d/이미지9b8b7ad0이며 다섯 역할 healthy·PG18/0041·원20개 일정 복원·Manager 정산을 확인했다. 기존 수집은 자연 종료했고 취소하지 않았다. 키·환경·스키마·관리 화면·다른 서비스는 이번 파일 경로 반영에서 바꾸지 않았다.

사용자의 “파일이라 key 불필요” 지적 뒤 공식 공개 다운로드 경로를 SDK에서 구현했다. WSL/Docker SDK32개씩·PG18 수집14개씩을 통과했고 빌드R2 e33427a3·배포7805f2ba09/2f2d4c04는 실제0/Main0/cgroup부재·자식 종료다. 공식 수집61213dad/앱5730은 SUCCESS로 끝나 원문18994행을 보존하고18992시설을 저장했다. 독립 건수·충돌2개·0면18곳·좌표 미제공751곳과 DB/API/export를 검산했고 Firefox157 PC1440·모바일375의 목록/상세/지도·타일·넘침0·오류0·인증 정리·자식 종료를 확인했다. PC의 숨겨진 모바일 토글을 기다린 첫 관측 실패는 보존하고 PC 조회와 렌더 완료 지도 캡처만 보정했다. 추가 앱 배포·재수집은 없다.

이 승인 범위의 다음 운영 작업은 없다. 월간 일정은 같은 키 없는 파일 경로로 유지한다. 기존 OpenAPI403·실패·NOT_READY와 별도 최초 빌드 BASE 참조 오류도 이력으로 보존하며 키 등록 입력 요구는 철회했다. 원본 삭제·백업/복원·새 리뷰·PR 머지를 추가하지 않는다. CI의 backend 전체 실행은 최종 관측에서 진행 중이며 focused 시험·실제 수용과 구분한다. [최종 기록](reports/2026-11-03-parking-owner-read-performance.md)을 따른다.

Map의 legacy 변수와 원 라이브러리 로컬 .env에서 찾은 키가 기존 Forest 키와 같고 OpenAPI 조회가403이었던 이력도 남긴다. 이 결과는 키 없는 파일 다운로드의 사용 불가를 뜻하지 않는다.

## 2026-11-02 — 철도·유가·양 앱 VWorld 후속 완료

## 2026-11-02 전체 PR 새 이미지 반영 완료

제품 소스 `f22364dc08c94c4be88ade88cf635728d94c8272`의 새 이미지를 운영에 반영했다. 웹부터 교체한 뒤 수집 자연 종료·migration·API/수집 서버 교체·원 일정 복원·Manager metadata 정산을 마쳤다. Firefox PC/모바일 실제 결과와 범위는 [통합 배포 기록](reports/2026-11-02-all-pr-images-release.md)에 정리했다. 백업·복원과 추가 독립 리뷰는 사용자 지시로 생략했다.


- 철도1108역×3운행일3324개 초도 조회를 정산했다. 평일1077·토247·휴일1033개 표가 저장됐으며967개는 실제 제공기관03 자료 없음이다. 미시도·대기·현재 오류0, 마지막9da0d5d2/앱5220 SUCCESS다. 다른 요일 복사나 추가 수집은 하지 않는다.
- 이번 성공 수집분30119개 유가 통계와 CIb328 성공은 완료다. 새 UI 이미지Forest1b6f803b·Weather4908a0d9를 반영했고 Firefox157 PC1440/모바일375의 두 앱 모두 새 키 타일 이미지 응답·지도 픽셀·오류 배너 없음·세션/자식 종료를 확인했다. 키 값은 Git·문서·로그에 기록하지 않았다.
- 서버4역할의실제Settings 입력 일치·healthy와Forest19개원일정복원·기존웹/다른환경/다른서비스보존을확인했다. 후속73b533ba37/최초Invocationc8ea81c16ac0434da047a6438ef5c166은실제0/종료/Main0/cgroup부재다. Forest API61804a5c/CS676d3580은같은0d861d09, Weather API19ba900f/3f1236bf·CS4a48f58a/739b1b77을유지한다.
- 양앱Manager adopt/verify/show가healthy로일치했다. 웹부모와첫서버부모실패는보존하고중복교체하지않았다. Weather의새일정카탈로그는그대로보존했다. 키소비검증과외부주소수집성공은구분하며새수집을실행하지않았다.
- 이승인후속의추가운영작업은없다. 남은범위는제공기관자료없음967개·별도시설세부정보·유가지역라벨겹침등기존미완과제다. 새릴리스/원본삭제/백업·복원게이트를추가하지않는다. Draft PR171/SDK13은유지한다.
- [실제 결과와 외부 제약](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 — 이번 수집분 유가 통계 운영 수용 완료

- API·수집기f01af803/SDK8d52/이미지0d861d09, PG18/0039, 원 일정19복원·Manager current healthy·최초 Invocation 실제0/종료/Main0/cgroup 부재를 확인했다. 관리자 UI·gateway CID·환경·다른 서비스는 보존했다.
- 원 Opinet 성공 세대를30119개 이번 수집 가격으로 정정했다. 가격30119·지역1194·일별 통계의 독립 계산 불일치0, PC/모바일 전5유종 API-DOM 일치·소유 브라우저 종료다. 이전110개 가격 원본·과거 지역2388행·일별8391행은 보존했다. 외부 재수집/cleanup/백업·복원0이다.
- f01 CI의 backend1건 실패는 새 세대에 가격 시각을 맞추지 않은 기존 동시성 시험 자료였다. 실제 재현 후 시험만 수정해 WSL/Docker PostgreSQL18 각2건을 통과했다. 후속b328a73의 CI41394935767에서 backend·frontend·forest-admin이 모두SUCCESS다. CI live-e2e는SKIPPED이며 실제 Firefox 수용은 별도다. 운영 제품 소스는f01 그대로다.
- 철도81b79292/앱5209 SUCCESS, 평일1077·토234·휴일749역 저장, 미시도638운행일이 남았다. 다음 한 작업은 기존 정기 초도 채움의 이어받기 관측이다. 완료된 유가 배포/수용은 반복하지 않고, read-regions-current.py의 새 CID/image 검사를 사용한다. 양 앱 VWorld 입력은 이 정산 뒤 적용한다.
- [결과·증거·남은 범위](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 13:20 KST — 이번 수집분 집계 이미지 완료·배포 진행

- 소스f01af803/SDK8d52/새 ARM64 이미지0d861d09는 실제 빌드0·최초 Invocation 종료·Main0·cgroup 부재다. 첫 빌드의 Docker 레이어 한도 실패는 별도 보존했다. 새 리뷰·SDK 재설치·관리 UI 재빌드는 하지 않았다.
- 단일 배포fabb1f0d62/첫 Invocation730db3e27cfb4a479ea372e5cb692a2a가 정상 G→Forest R에서 원 일정19를 일시 중지하고 기존 수집의 자연 종료를 기다린다. 운영 적용·통계 정정·일정 복원·metadata 성공은 아직 미확인이다. 중복 배포/worker 종료를 하지 않는다.
- 철도39dccec5/앱5199는SUCCESS로 종료했다. 평일1077·토234·휴일651역 저장, 초도 미시도937개 운행일이 남았다. 기존 대표6역의 실제24개 운행일 UI 대조는 재시험하지 않는다.
- 다음 한 작업은 기존 배포 status/원문 관측 뒤 새 기준 통계 DB/API/DOM과 원본·과거 세대 보존을 확인하는 것이다. VWorld 입력은 비공개로 보관 중이며 철도/유가 정산 뒤에만 적용한다. [진행 원문](reports/2026-11-02-rail-opinet-vworld-followup.md).

## 2026-11-02 — 다른 지역 저장 관측·오피넷 이번 수집분 집계 수정

- 다른 지역의 평일 저장은1108역 중1077역,31역은 제공기관 자료 없음이었다. 토요일/휴일 초도 조회는 기존 정기 run39dccec5/앱5199가 이어받고 있어 전체 완료로 표시하지 않는다. 대구94역·광주20역은 세 운행일 저장됐다.
- 서울역·수원·반월당·녹동·판암·개화6역의 실제 PC1440/모바일375,24개 운행일 API-DOM 행/시각/첫차·막차가 통과했고 세션/자식 종료를 확인했다.
- Opinet09:16 KST의 실제 성공5169/공식9a9734ad에서 보유 최신가격30229건·지역1194행·일별 통계·공개 포인터·지도 API-DOM은 기존 정의로 일치했다. 추가 감사에서110건이 이전 관측값임을 확인했고 인간은 이번 성공 수집분만 집계를 선택했다.
- 새 기준은 collected_at=성공 세대만 포함한다. 같은 세대의 구 모집단은 원자 정정하고 정상 재시도는 쓰지 않는다. 원본·지난 세대는 유지하며 migration·외부 재수집·cleanup을 추가하지 않는다. WSL/Docker PostgreSQL18 관련9개씩과 현재 세대 정정 실패/보존/재시도2개씩을 통과했다. 운영은 아직984/f807이며 새 소스는 배포 전이다.
- 다음 한 작업은 새 백엔드 이미지를 빌드하고 기존 worker의 정상 종료 뒤 API·수집기에 반영해 현재 성공 세대를 정정·검산하는 것이다. 원 일정19·환경·다른 서비스는 보존하고 새 리뷰/백업·복원 게이트를 만들지 않는다.
- VWorld 입력은 비공개로 보관했으며 값은 Git·문서·로그에 쓰지 않았다. 시간표/Opinet 작업을 마친 뒤 Weather·Forest에 적용하고 실제 타일을 확인한다. 현재 지도 타일 오류와 통계 수치 대조 통과는 구분한다. 자동후속이15분 간격으로 이 채팅에서 이어받는다.

## 2026-11-02 — 부산114역 실제 저장·PC/모바일 수용

- API·수집기98470cb/SDK8d52a10/이미지f8078d9·PG18/0039·원 일정19·Manager current healthy를 확인했다. 관리 UI191ecf4·gateway·환경·다른 서비스는 유지했다. 빌드·배포·요청 부모는 각각 실제0·Main0·cgroup 부재와 최초 Invocation 종료를 확인했다.
- 부산1호선40역·2호선43역·3호선17역·4호선14역, 합계114역 모두 평일·토요일·휴일342개 저장표가 있다. 수정 전 실패34역/102개 기준을 새 파서로 저장했고 현재 부산 오류·대기는0이다. 원 오류40건과 취소된 run5153의 실패 이력은 보존한다.
- 다대포해수욕장은 KRIC195/원천95를 구분해 평일169·토160·휴154행, 고촌은 평일290·토276·휴258행을 실제 저장했다. 두 역의 Firefox157 PC1440/모바일375에서 전체 행·시각·첫차/막차·원천·SVG·가로 넘침 없음·로그아웃303·브라우저 자식 종료를 확인했다. 고촌의 익일00:42 막차도 API-DOM 일치한다.
- SDK261개·mypy·WSL9개·Docker PG18 9개·lock 검사가 통과했다. SDK CI 두 실행은 성공했고 Forest984의 frontend/admin은 성공, backend 전체 CI는 최종 관측 시 진행 중이다. Draft PR171/SDK13은 머지하지 않았다.
- 단일 공식 수집8c515b1c/CollectionRun5159는 다른 기관 카탈로그를 계속 수집한다. 전국 전체1108역의 모든 운행일 완료와 배포 후 새 Opinet 성공 세대의 발행은 아직 확인하지 않았다. 다음 한 작업은 기존 수집의 이어받기 관측이며 재배포·백업/복원·새 검토 게이트를 만들지 않는다. 백업·복원은 SKIPPED_BY_USER다.
- [실제 반영·증거·남은 범위](reports/2026-11-01-rail-daily-fuel-deployment.md). 정본 원장은 C:/Users/digit/.codex/tmp/forest-rail-daily-fuel-regions-20261101/nov2-final-evidence.json, SHA256 e458caf7b1ddc3626e710ed5be368fd37377cea4228c908f4c1f27531760c5e9다.

## 2026-11-02 — 부산 연장역 공식 코드 구분

- KRIC195~199와 부산교통공사 웹95~99의 다섯 역명을 양쪽 공식 자료로 확인했다. SDK8d52a10의 명시적인 KRIC 조회를 소비하며 저장 키·행선지 코드는 KRIC로 보존하고 원천 웹 코드를 수집 원문에 따로 기록한다.
- 같은 페이지 범례에만 있는 행선지와 막차 안내 script 제외도 유지한다. 기존 시간표와 실패 이력은 보존한다.
- SDK261개·mypy·파서100%, 소비자 WSL9개·Docker PostgreSQL18 9개·lock 검사가 통과했다. 실제 다대포해수욕장 공개 원천은 웹95/참조195로 평일169·토요일160·휴일154행이며 제공된 한 방향만 읽었다. 운영 저장·화면 결과는 배포 뒤 별도 기록한다.
- 사용자는 기존 수집a8f5eb04 한 건의 정식 취소를 허용했다. SAFE_TERMINATE 요청은 한 번 접수됐고, 다른 작업에는 종료 권한을 확대하지 않는다. 백업·복원은 생략한다.

## 2026-11-02 — 남은 공식 시간표 범례 오류 보완

- 기존 지도·전용 조회 UI·일일 저장·영구 지역 유가 요약은 유지한다. 전체 CI69bcead 두 실행이 성공했다.
- 후속 실제 관측은 부산80역/세 운행일 저장, 나머지34역의102개 운행 기준 오류를 보였다. 일부 방향의 행선지가 빈 접근성 글자로 오고 같은 페이지 범례에만 있다.
- SDK의 정확한 course-mark 범례 연결을 pin2b140fb로 소비하며, parser_revision으로 기존 실패만 한 번 복구한다. 운영 DB 초기화·새 migration·환경/일정 변경은 필요 없다. 진행 중 수집a8f5eb04는 중단하거나 중복하지 않는다.
- 유가 요약은2세대2388행 보존과 공개 포인터를 확인했다. 수집 세대 시각과 배포 이후 수집 성공 여부는 구분한다.

## 2026-11-01 — 최종 철도 저장·UI 운영 확인

- API/수집기 c378338·SDKb05e454·관리 UI191ecf4·PG18/schema0039·원 일정19·Manager current 정상.
- 부산 공식 시간표와 막차 script 처리·파서 버전별 복구를 실제 저장으로 확인했다. 신평 평일 368행·토요일 342행·휴일 327행, 실제1440/375 화면 대조·캡처·자식 종료를 통과했다.
- 전체 역 초도 채움과 다음 성공 Opinet 세대의 실제 발행 관측은 진행 항목이다. 백업·복원은 사용자 지시로 생략했다.
- [실제 증거·현재 이미지·미완 범위](reports/2026-11-01-rail-daily-fuel-deployment.md).

## 2026-11-01 — 공식 막차 안내 파서 수정

- 신평·하단·당리의 원 실패와 동매의 정상 저장은 구분해 보존한다. SDK에서 막차 안내용 script/style의 본문을 시간표 글자에서 제외하며 실행하지 않는다.
- migration0039의 nullable provider_revision은 기존 실패를 초기화하지 않고 수정 전 파서 오류만 새 파서로 한 번 다시 조회하게 한다. 같은 파서 실패의 24시간 보호·원천 인증/할당량 오류 24시간 보호·정상 저장본 24시간 재사용을 유지한다.
- WSL SDK248개·mypy, 소비자 회귀8개를 통과했다. 운영 UI·공식 저장 재확인은 새 백엔드 적용 뒤 정산한다. 관리 UI 코드는 같아서 이미지 재빌드는 하지 않는다.

## 2026-11-01 — 부산 공식 시간표 저장 보완

- KRIC가 자료 없음(03)을 반환한 부산 역은 SDK의 부산교통공사 공식 원천으로 조회한다. 인증키와 HTML 파서는 backend에 재구현하지 않는다.
- 한 역의 양방향을 모두 받은 뒤 평일·토요일·공휴일을 원자 저장한다. 각 HTTP를 기존 500회/5초/3시간 예산에 포함하고 24시간 재사용한다. 실패는 이전 정상 시간표를 보존한다.
- migration0038의 원천 구분 기본값은 kric다. 기존 자료 없음 이력을 삭제하지 않으며 새로운 원천의 첫 조회만 허용한다. 저장된 분 단위 출발시각과 24시 이후 서비스 시각을 API·화면에서 유지한다.
- SDK WSL 247개·mypy, 소비자 WSL 관련 49개와 Docker PostgreSQL18 관련 7개·UI 6개가 통과했다. 채워진 schema37→38과 기존 no_data 보존·Alembic check도 확인했다.
- 운영 이미지와 실제 부산 DB 저장·화면은 다음 배포에서 확인한다. 현재 수집 worker는 중단하지 않는다.

## 2026-11-01 — 철도 지도·전용 시간표·영구 지역 유가 통계 운영 반영

철도 묶음 해제 줌·노선 문자/색 마커·기본 역 표시·SVG 새로고침·간결한 시설 표시를 수정하고
별도 시간표 조회 화면을 추가했다. KRIC 역별 24시간 호출 원장과 이어받기, 조회 경로의 일반철도
일일 갱신, 수집 성공 세대의 지역 유가 요약·영구 이력을 구현했다.

API/수집기0593577·SDKec185/이미지4b7f, 관리 UI4f407cd/이미지4a939를 반영했다.
같은 DB0037·네 역할 healthy·원 일정18개 복구/새 일일 일정 추가·Manager current healthy를 확인했다.
실제 Firefox1440/375/320/414/768에서 저장표·전용 페이지·현재일87편/첫차막차·노선 색/문자·지역5유종 카드를 확인했다.
공개 세대의 영구 지역 요약1194행과 일반철도 일일 작업 SUCCESS/저장을 확인했다.
도시철도 초기사전 채움은 실행 중이며 자료 없음과 전체 역의 저장 성공을 구분한다.

CI8a02024 백엔드1561건/2skip·프론트엔드/관리 UI 성공, Docker UI371건·PG18 관련118건/3skip,
최종 수정 범위45건, SDK210건/2skip·92%를 확인했다. 원 시험·배포 실패는 지우지 않았다.
증분 이미지의 이전 SDK 잔존·복구 원 일정 연결·게이트웨이 준비 대기 실패와 선택 버튼 대비 보정을
[실제 반영 원장](reports/2026-11-01-rail-daily-fuel-deployment.md)에 기록했다.
백업·복원은 사용자 지시로 생략했다. [계약](design/2026-11-01-rail-daily-fuel-summary.md),
[유가 확장 검토](reports/2026-11-01-fuel-analysis-feasibility.md).

다음 한 작업: 실행 중인 도시철도 초기사전 채움의 실제 커버리지를 정산한다. 끝난 이미지 교체·백업·검토를 반복하지 않는다.
## 2026-11-01 — 지역 유가 카드 모든 유종 동시 표시 운영 반영

관리 UI add7dea/이미지14423b95/CIDb76f485a만 반영했다. 시도·시군구 카드마다 휘발유·경유·고급유·등유·LPG를
함께 표시하고 카드의 ‘평균’ 문구를 제거했다. 실제 PC1440/모바일375에서 가격 DTO/DOM·고배율 전환을 확인했다.
CI 성공·별도 반영 unit0·Manager healthy이며 API·수집기·다른 서비스·환경·DB 마이그레이션은 유지했다.
[실제 이미지·캡처·원 실패·범위](reports/2026-11-01-fuel-region-products.md).
다음 한 작업: 기존 인접 지역 라벨 충돌 개선. 분석·범위 통계의 평균 지표와 미제공 자료는 별도로 유지한다.

## 2026-10-31 — 역 상세·지역 유가 평균 운영 반영과 실제 화면 확인

API `67bfb215`(최종 `e7407c95`와 실행 코드 동일)·관리 UI/gateway `e7407c95`를 운영 반영했다.
수집기·공개 프론트엔드·schema0036·원래 18개 일정·환경 설정은 유지했다.
정본 Manager 등록·검증과 실제 Firefox1440/375 역 상세·전체 시간표·첫차/막차·유가 평균/확대 전환을 확인했다.
Weather API/웹 `e8733c5e`의 실제 상세·지도 검사도 통과했다. 백업·복원은 사용자 지시로 생략했다.
[실제 이미지·실패 보존·캡처·미제공 경계](reports/2026-10-31-ui-live-deployment.md).

다음 한 작업: 지역 라벨 겹침과 불필요한 `fuel/regions` 허용 경로를 별도로 정리한다.
역 실시간·시설 상세 위치·미수집/오래된 시간표 자료는 별도 미완이며 이번 화면 성공으로 확대하지 않는다.

## 2026-10-31 — 역 편의정보와 시간표 펼침 화면

노선도는 생략하고 출구정보 대신 확인된 시설별 상세·주소·전화 안내를 표시했다.
기존 SDK의 저장 파일 시설 파서를 공식 코드 목록에 연결했으며 미기재를 시설 없음으로 확정하지 않는다.
Firefox375/750에서 전체 시간표/첫차·막차 버튼을 실제 클릭한 상태로 비교용 예시 화면을 캡처했다.
[변경 범위와 캡처](design/2026-10-31-metro-code-detail.md#추가-반영--편의정보와-시간표-펼침-캡처). 운영 변경은 없다.

## 2026-10-31 — 공식 코드 정본 역명·도시철도 상세

KRIC 코드 파일과 역사 응답에 역명이 함께 있음을 확인했다. 코드 행 ID로 저장 시간표를 읽는 API와
첨부 화면의 행선지별 예정·전체 시간표·첫차/막차 상세를 추가해 위치파일 매핑이 없어도 조회한다.
실시간 도착·노선 순서·출구별 미저장 자료는 만들어 내지 않는다. 기존 위치 매핑은 좌표 보조 자료로 보존한다.
WSL/Docker backend40 PASS/기존 PG잠금1 SKIP, UI4 PASS와 타입·lint·Next 빌드·Firefox375/750 예시 캡처를 확인했다.
[데이터소스·계약·미완 경계](design/2026-10-31-metro-code-detail.md). 운영 반영은 없다.

다음 한 작업: 이 Draft PR의 CI를 확인한다. 실시간·노선 순서·출구 수집은 별도 미완이다.
## 2026-11-12 — 지도 로딩 문구의 작업면 내부 배치

- M9(9aebd199)와 같은 tree의 실제 NoJS 관측에서 기존 p.loading은 y887·높이110.5px였고, 높이를 모두 쓰는 지도 div 뒤에서 부모 overflow clip과의 교집합이0이었다. Playwright isVisible은 true였다. 근거는 비공개 validation/forest-M9aeb-map-loader-nojs-r2-20261112/final-receipt.json(SHA256 6a10df33c1a92dc6c0cba701b584716a5fe86cf2b1a638254935f67aed835609)이다. 별도 CommonMapReadout의 실제 대체 안내는 측정하지 않아 전체 피드백 부재로 확대하지 않는다.
- sealed vworld-map-web1.0.3의 loadingSkeleton 주석은 overlay라고 설명하지만 실제 구현은 높이100%인 지도 div 뒤에 전달받은 ReactNode를 sibling으로 반환한다. 자동 배치 계약이 모호한 상태에서 앱이 제공한 일반 문단의 배치를 앱 통합 책임으로 교정하며 upstream 버그로 단정하지 않는다.
- 기존 공통 MapStage 안의 map-primary를 기준으로 전용 status 문구를 절대 배치하고 기존 공통 색상·간격 토큰을 사용한다. 전역 .loading·공통 패키지·SSR 작업면·메뉴·키·env·인증·backend·Map 앱은 변경하지 않는다. 지도 초기화 시간이 개선됐다는 주장은 하지 않는다.
- 기존 PC1280·모바일375 NoJS 회귀에 실제 문구의 Range text rect와 viewport·overflow 조상 padding-box 교집합을 기록하고 99% 이상 노출 및 role=status를 검사한다. SDK mock이나 가짜 초기 상태를 추가하지 않는다.
- 실행 전59a에서 색상 별칭의 의미가 혼동될 수 있어 로딩 문구를 명시적인 --color-muted-foreground로 정리했다. app/tokens.css의 :root 재정의도 있으므로59a의 실제 전경·배경 동색을 재현한 것은 아니다. NoJS 첨부에 computed color/backgroundColor를 함께 기록하고 두 값이 다름을 검사한다. 이는 동일색 회귀 검사이며 실제 4.5:1 대비 증명이 아니다. 실제 PNG·전후 실행 검증은 대기다.
- 검증 상태: 구현·diff 검토와 git diff --check를 완료했다. 로컬 설치·빌드·테스트는 실행하지 않았으며 N150 기존 warm NoJS baseline의 전후 검사와 새 정확 소스 QA는 부모/Mendel 후속 실행 대기다. 새 소스의 성공·독립 리뷰·CI·배포 수용을 이전 결과로 소급하지 않는다.

## 2026-11-12 — 늦은 역 목록 응답의 상세 초점 탈취 교정 중

- PR185의 첫 후보 bf937d1은 단위453·관리자/공개 프런트 CI·정책 검사·원 두 소스 리뷰를 통과했다. 초기 작업면 회귀는 기존 코드2건 실패, 새 native/Alpine 각2건 통과이며 PC 높이832px·모바일783px를 확인했다.
- 첫 브라우저 결과는 native43 PASS, Alpine42 PASS/1 FAIL이다. Alpine375px의 주소 지도 이동 후 상세 초점 단언이 실패했다. 첫 실패 원문과 원래5000ms 단언을 보존한다.
- 관측 하네스의 최초 실행은 대상 선택식 오류로0건 수집이었다. 선택식만 교정한 원래375px 단독 검사1회는 통과했으나, 기록에서 상세 초점967ms 뒤 출발역 입력칸이1161ms에 초점을 가져가는 현상을 확인했다. 단독 통과로 앞선 실패를 소거하거나 최초 운영 지도 높이0의 원인을 확정하지 않는다.
- 초기 검색어 채움은 자동 초점 요청과 구분한다. initialDepartureName만 revision0으로 두고 명시적인 initialStationIntent와 사용자의 재지정 요청은 기존 양수 revision을 유지한다. 실제 공통 Combobox를 사용하는 지연 catalog·재마운트 회귀2건은 기존 코드에서 실패했고, 수정 후에는 이2건과 명시적 출발/도착·동일 역 재지정3건이 모두 통과했다.
- 새 정확 소스의 전체 검사·native/Alpine·원 두 재검토·CI·머지·새 ARM 이미지·정상 실제 수용은 미완이다. 기존 M885의8 PASS/1 FAIL과 별도 운영 진단 실패를 보존하며 Common/Geo 최종 출판은 후속 수용 뒤 진행한다.
- 공통 패키지·lock·vendor·공개 웹·backend·인증·키·DB 및 Map 앱은 변경하지 않는다. 이번 수정은 앱의 초기 렌더링과 초점 의도 교정이며 라이브러리 버그로 판정하지 않는다.

## 2026-11-12 — 역 지도 초기 작업면의 서버 렌더링 검증 중

- Geo형 메뉴 PR184는88566f7d로 머지했고 ARM image5ffe49를 공식 SDK508의 관리자 단독 dry-run1·confirm1 healthy/current/postproof로 적용했다. 공개936·backend499/schema0042·비선택54와 기존 인증·키를 보존했다.
- 새 메뉴의 실제9개 폭·11개 전환/메뉴 Pretendard11표본·높이/스크롤·지도 PNG40(20+20, 실제 디코딩2+2·줌7→8)·표·업무·정상 로그아웃401은 통과했다. 첫 정상 세션은8 PASS/1 FAIL이며 전체 수용 완료가 아니다.
- 별도 역 연락처 검사는 역 지도 region의 가시성 선행조건에서 실패했다. 원래 단언 그대로 한 번 더 진단하여 API200/65건·region1개의976×0px 상태를 확인했다. 공식 링크·전화 href 단언에는 아직 도달하지 못했다. 최초 실패 원인은 미확정으로 보존한다.
- x64 native/Alpine에서는 동적 지도 child가 표시됐다. 운영에서 확인한 JS13·CSS1은 이미지와 동일했으며 라이브러리 결함으로 확정하지 않는다. 같은 ARM 이미지의 격리 cold/warm 비교는 별도 진행한다.
- 기본 교통 지도와 같은 ForestMap의 일반 import로 역 지도도 서버 HTML에서 작업면을 구성하는 최소 수정 후보를 만든다. JavaScript 실행 전 PC/모바일의 지도 영역·지도/목록 탭을 검사하는 회귀를 추가한다. 새 후보의 실행·원 두 리뷰·정확 CI·머지·이미지·정상 실제 수용은 아직 미완이다.
- 이전 모든 실패·리뷰·영수증과 키 입력 이력은 보존한다. Common/Geo 최종 출판은 이 후속 수용 이후이며 패키지·lock·vendor·backend·인증·DB·지도 키와 Map 앱은 변경하지 않는다.

## 2026-11-12 — Geo와 같은 모바일 드로어·PC 세로 메뉴 적용 중

- 사용자 후속 지시에 따라 1024px 미만에서는 Geo와 같은 햄버거 버튼·왼쪽 드로어, 그 이상에서는 16rem 세로 레일과 4rem 접힘 선택을 사용한다. 앞선 가로 strip은 당시 검증 이력으로 남긴다.
- 기존 공통 AppMenu의 19개 경로·그룹·활성 상태를 두 레이아웃이 공유한다. 모바일에서는 PC 접힘 선택과 관계없이 모든 메뉴 이름을 표시한다.
- 모바일 모달은 기존 공통 shadcn/Radix Dialog를 사용한다. Escape·배경 클릭·초점 가두기·닫기 후 초점 복귀와 스크롤 잠금을 라이브러리에 맡기며, 경로·PC/모바일 전환 시 드로어를 닫는다.
- POST 로그아웃·세션 캐시 정리·공개936·backend499/schema0042 및 공통 라이브러리 버전·lock·vendor를 보존한다. 승인된 Geo 웹 키를 다시 변경하지 않는다.
- 소스의 단위·타입·lint·React Doctor·native/Alpine 브라우저·독립 원 A/B 검토·정확 CI·머지·새 ARM 이미지·실제 운영 수용은 이 후보에서 아직 검증 전이다.
- 0aae의 관리자 CI452·공개164·양쪽 Doctor0은 통과했지만 원 두 소스 리뷰가 잔존 62rem 가로 메뉴 CSS 충돌을 찾았다. 해당 규칙을 제거하고 992/993px 경계·짧은 화면 말단 링크/로그아웃·역방향 초점·배경 스크롤 회귀를 추가했다. 수정 소스의 새 실행·재검토·CI는 별도 미완이며 이전 결과로 대체하지 않는다.
- 이전47a/image3f207의 실제 지도 PNG36·디코딩2+2·줌7→8과 단일 정상 세션9 PASS는 당시 소스의 완료 증거다. 새 드로어 후보의 수용으로 소급하지 않는다. Common/Geo 최종 문서 출판은 새 메뉴의 수용 이후 재개한다.

## 2026-11-12 — 공통 모바일 상단 메뉴 일치 검증 중

- 공통 규약의 기본인 1024px 미만 상단 가로 메뉴와 그 이상 데스크톱 레일에 맞춘다. Forest의 개별 모바일 팝업은 제거하고 공통 AppMenu의 19개 링크·그룹·활성 경로를 유지한다.
- 좁은 화면에서는 활성 항목을 가운데로 이동하고 reduced-motion을 따른다. 데스크톱 접힘 선택은 인스턴스별 Zustand와 앱 전용 localStorage 키로 유지하며, 아이콘 링크의 이름·title과 POST 로그아웃을 보존한다.
- Geo의 기존 드로어는 규약상 허용 옵션이다. 다른 앱의 실제 머지 소스와 공통 UI 산출물을 대조했으며 Map 소스·빌드·운영 변경은 하지 않는다.
- 라이브러리 버전·lock·공통 vendor와 backend·인증·DB 스키마는 변경하지 않는다. 현재 소스의 전체 QA·독립 2인 리뷰·정확 CI·새 이미지 배포와 실제 수용은 미완이다.
- 이전 실제 관리자 수용에서 타일 응답이 XML/InvalidParameterValue·locator=key였던 실패를 보존한다. 사용자 지시로 Geo 실사용 웹 키를 찾아 Forest에 적용하는 조사를 별도로 진행하며, 키 값은 소스나 문서에 기록하지 않는다.
- 원 두 리뷰의 P2인 문서 세로 스크롤 범위와 실제 caller baseURL 검증 경계를 수정했다. 가로 컨테이너만 이동하고 폰트 로드·컨테이너 폭 변경을 반영하며, 실제 loopback origin 검증이 모의 인증·route·탐색보다 앞선다. 이 수정의 실행·원 재검토는 아직 미완이다.
- db58 검증은 단위451·린트·Doctor0·의존성 검사 통과 후 Playwright route 모의 반환값의 타입 오류로 중단됐다. 실제 Disposable 계약에 맞게 테스트 대역을 수정하며 native/Alpine·브라우저는 미실행 상태로 보존한다.
- ee45의 native39개는 통과했으나 스크린샷에서 일반 화면의 메뉴 높이 확장을 추가 발견했다. 격리 브라우저에서 768px·높이900→1100 시 메뉴282.75→382.75px를 재현했고 한 CSS override로171px 불변을 확인했다. 모바일 전체의 행 구성을 고쳐 지도 외 화면도 메뉴 고유 높이를 유지하며 같은 높이 변경을 회귀 검사에 추가한다. 새 소스 빌드·브라우저 검증은 별도 진행한다.
- 다음 작업은 이 소스의 단위·타입·린트·Doctor·native/Alpine·브라우저 회귀를 검증하고 원 두 리뷰어의 검토를 받는 것이다.

## 2026-11-12 — 관리자 운영 기능과 리뷰 회귀 보존

- 공통 C11 위에 일반 주차장·독립 철도 시간표·역 선택·유가 지역 카드와 기존 지도 동작을 함께 보존했다.
- 일반철도 상세의 공식 역 안내·정제된 전화 연결·주소 지도 이동과 수집 작업의 한국어 표시명을 복원했다.
- 클러스터 집계가 갱신되어도 같은 좌표의 DOM·키보드 초점이 유지되도록 정체성을 고정하고, 근접 좌표를 반올림해 합치지 않는다.
- 격리된 회귀 테스트에 공식 안내·전화·지도 이동, 집계 갱신과 포커스를 추가했다. 모의 세션·API 응답은 loopback 테스트 서버로 제한하며 운영 수용은 정상 인증으로 별도 검증한다.
- 원 독립 리뷰 2인의 최초 BLOCK과 수정 전후 증거는 보존한다. 수정 전후 동일 집중 검사에서는 25통과·4실패에서 29통과로 바뀌었으며, 이는 tree b962의 집중 검증이고 이후 소스의 전체 CI를 대신하지 않는다.
- 정확한 소스·CI·재리뷰·머지 상태는 [PR182](https://github.com/digitie/kor-travel-transport/pull/182)에서 확인한다. 전체 운영 수용 전 관리자936 이미지는 적용하지 않는다.

## 2026-11-12 — Forest C11·Scope2 새 native/Alpine gate 수용

## 2026-11-12 — 운영 관리자 기능 보존 후보 검증 중

- 베이스936 위에 실제 운영6bd의 관리자 UI 기능을 합성했다. 주차장/철도 시간표 독립 경로와 기존 C11 지도·앵커·취소 계약을 함께 유지한다.
- 공통 C11 package/lock/vendor 및 backend·인증·DB 스키마는 그대로다. 공통 Select·Input·Radix combobox, RHF+Zod 검색을 실제 연결했다.
- 현재 검증은 N150 격리 소스에서 진행한다. 두 번째 후보 타입/lint/집중38개 통과 후 Doctor6건 분리를 반영했으며, 최종 전체 검증과 정확 CI·독립2리뷰는 미완이다.
- 다음 작업: 고정한 새 소스의 전체 gate와 A/B 검토를 병행하고, 머지된 새 SHA로 관리자 이미지를 다시 빌드·공식 SDK로 적용한다. 기존936 admin은 캐시 전용이며 적용 금지다.

- Fresh native public4/admin18, 별도 Alpine public4/admin18 모두 PASS·skip/flaky0.
  실제 이미지153/263파일 exact, 소유 서버/컨테이너 종료·active0을 확인해 N150 슬롯1을 반환했다.
- 원 admin17/1은 dynamic ForestMap 마운트 전 isVisible=false로 모바일 필터 열기를 생략한 E2E race다.
  기존 분기 앞에 toBeAttached assertion1개를 보강한 뒤 전체18을 두 경로에서 통과했다.
  제품 runtime·기존 assertion·timeout·retry는 그대로이며 첫 실패/trace를 보존했다.
- 기준 ef7 원A/B source/package PASS·신규0, 일반/중앙 CI SUCCESS.
  실제 backend CI1548PASS/2SKIP는 기존 WSL1511/39·Docker1508/42와 구분한다.
- 추가 test/docs 커밋 CI·리뷰 delta·부모 PR181 merge 뒤 기존 공식 배포로 새 이미지를 반영한다.
  필요한 own backend/code/gateway 재시작은 source/locks/same-schema 조건 아래 승인 범위다.
  G/current receipt/pin·secret을 보존하며 DB/RustFS/global daemon lifecycle·새 migration은 제외한다.
- [최종 실행 검증](reports/2026-11-12-forest-c11-validation.md). 현재 운영 변경0.

## 2026-11-12 — Forest C11 인수·설치 동일성 확인

- 부모의 C11 manifests/lock/UI/tokens/Scope2 변경을 인수했다. public153/admin263 파일이 원본 tgz와
  exact이며 installed/external canonical guard를 다시 통과했다. 미사용 fix1 vendor는 참조 부재 확인 후 제거했다.
- 부모 최신 전체 public164/admin356·type/lint·Doctor0/0 및 최종 guard PASS 원문 해시를 기록했다.
  초기 harness 실패도 보존했다. common PR49 최초 릴리스 bytes는 변경하거나 다시 pack하지 않았다.
- 중앙 workflow exact55 pin을 포함한다. 새 Scope2 native/Alpine build·각 경로 browser4/18은 N150 슬롯 대기,
  현재 PR181 CI·독립 리뷰 delta·merge·부모 go 이후 배포는 남는다. backend 전체는 source 불변이라 반복하지 않았다.
- [C11 검증 원장](reports/2026-11-12-forest-c11-validation.md). symlink와 다른 작업자 프로세스·cache·DB/RustFS를 보존했다.

## 2026-11-12 — Forest 최종 c9 로컬 gate 통과

- 부모 c9 source2c1182e의 UI/tokens·원장·lock·실제 설치를 맞췄다. CSSfix4 직접dev+루트override와
  관리자 core1.0.1/web1.0.3은 유지했다. 양쪽 installed/external canonical guard PASS, 금지 source 차단10개 PASS다.
- c8→c9 shared checker만 다르고 앱 runtime 소스 차이0건이다. c8의 WSL/Docker unit164/356·타입/lint·Doctor0/0,
  양쪽 n150 native/Alpine production build·각 CSS 경로의 Chromium4/18·실제 WOFF2 로드 PASS를 연결한다.
  관리자 guard에는 lib source를 추가했다. c9 때문에 전체 UI build/browser를 반복하지 않았다.
- backend 전체 WSL1511PASS/39SKIP·Docker1508PASS/42SKIP, 각각 exit0. backend205파일 해시/mtime은 그대로다.
  이전 실패/중단은 별도 보존했다. 완료된 본인 QA 서버/tunnel만 정리하고 image와 로그는 남겼다.
- 다음 한 작업: 부모 통합·독립2리뷰·원격CI·PRmerge 뒤 부모go로 공식 새 image 배포·실제 로그인/health/대표화면 smoke.
  부모 workflow는 보존·커밋 제외다. DB/RustFS lifecycle은 변경하지 않는다.
- [최종 검증·구체 배포 계획](reports/2026-11-11-common-ui-validation.md), [인계](../AGENT-HANDOFF-forest-doctor-20261111.md).
  로컬 소비자 gate 통과이며 전체 프로젝트 릴리스/배포 완료를 뜻하지 않는다.

## 2026-11-12 — Forest c8 실제 설치·native 검증

- 부모 단일c8 UI/tokens/CSSfix4와 관리자 core/web을 vendor/원장/lock/실제 설치까지 대조했다.
  CSS 직접 devDependency+루트 `$lightningcss` override, 양쪽 canonical/source guard PASS다.
- WSL unit164/356·lint/type·Doctor0/0, n150 clean install·production build 양쪽 PASS다.
  실제 native Chromium 공개4/관리자18(추가 Dialog2 포함)·WOFF2 200/loaded face도 PASS다.
- backend WSL 수정본 전체1511PASS/39SKIP·exit0. Docker 수정본 전체도1508PASS/42SKIP·exit0으로 종료했다.
  backend205파일 해시/mtime은 유지했다. 완료된 본인 fixture만 정리했다.
- 다음 작업: 진행 중 c8 Docker frontend build/unit/browser 결과 회수.
  준비된 부모 c9는 tar 비교로 checker-only임을 확인했다. c8 runtime 뒤 vendor/lock/실제 설치·새 guard만 갱신한다.
  checker만 바뀌면 UI build/browser 전체를 반복하지 않는다. 부모 소유 workflow는 커밋에서 제외한다.
- [검증 원장·구체 배포 계획](reports/2026-11-11-common-ui-validation.md).
  독립2리뷰·CI·PRmerge·부모go 이후 새 이미지 배포까지 남아 있어 전체 태스크는 미완이다.

## 2026-11-11 — Forest Doctor 개선 재개 후보

- 공개/관리자 Doctor full warning0, WSL/Docker unit164/356, 타입·lint 및 관리자 Chromium16개·공개4개 통과.
  상태 소유권·요청 취소·표현 분리를 구현하고 모바일 빈 상세 오버레이와 느린 독립 조회 회귀를 수정했다.
- 미완: backend 전체 WSL/Docker 진행 중, c7 pack 동기화 및 독립 Forest 리뷰2건·CI·머지·배포.
  최신 canonical은c7, root pack과 설치본은c6이므로 현재 canonical guard의 해시 차단을 통과로 보고하지 않는다.
- 부모 소유 `.github/workflows/common-frontend-policy.yml`은 보존하고 worker 커밋에서 제외한다.
- backend 중간 실패1건은 지도 패키지의 이전 버전을 기대한 계약 테스트다. 기대값2개만 현재 버전으로 갱신하고
  별도 WSL/Docker 각각1PASS를 확인했다. 수정 전 WSL 전체는1510PASS/39skip/1FAIL로 종료했고 수정본 전체를 새로 시작했다. Docker 전체도 진행 중으로 PASS 아님.
- 다음 작업: 진행 중 backend 결과를 회수하고 부모 단일 pack 후 동일 tgz/원장/lock으로 앱 gate를 재검증한다.
  운영 배포는 전체 필수 gate·독립2리뷰·원격CI·PRmerge와 부모go 이후다. DB/RustFS lifecycle은 변경하지 않는다.
- [검증 원장·배포 계획](reports/2026-11-11-common-ui-validation.md), [Doctor 개선](reports/2026-11-11-react-doctor-findings.md).

## 2026-11-11 — 공통 UI 통합 소비자 후보

- 현재: 지정 clone·`agent/codex-common-unification-20261111` 유지. 공개/공유/관리자 UI를 부모 common 후보4로 이관했다.
  모든 자체 표는 VirtualTable, 기본 부품은 공통 Radix export를 사용하고 RHF/Zod/Zustand/Pretendard를 실제 적용했다.
  ESLint10 exact 지원 조합과 guard·Doctor 전체 warning gate를 CI에 연결했다.
- 현재 blocker: common Tabs 방향/활성 속성 불일치와 MapTabPanel 비활성 forceMount 표시 회귀,
  Doctor 공개6/관리자48 잔여 경고. 후보3 Chromium 로그인/필터6개는 통과했다.
- 다음 한 작업: 부모 공통 수정 후보·최종 hash를 동기화하고 전체 앱 gate를 재검증한다. 두 독립 리뷰·CI·PRmerge와
  부모go 전 운영 배포는 하지 않는다. DB/RustFS lifecycle은 변경하지 않는다.
- [검증 원장·구체 배포 계획](reports/2026-11-11-common-ui-validation.md), [Doctor 진단](reports/2026-11-11-react-doctor-findings.md).

## 2026-10-28 — 전체 UI 보완 후 새 릴리스 준비

- 사용자 결정: 이전 후보의 유가 UI 미완을 유예하지 않고 전체 UI를 보완한 새 릴리스로 진행한다.
  이전 배포 실패·복구 원장은 보존하며 현재 Forest의 새 운영 배포는 미완이다. Weather 완료분은 재배포하지 않는다.
- 보완 코드: 주유소 실제 브랜드·최근168시간 다중 유종 차트, 같은 공개 API/BFF/gateway 경로,
  주차장별 정확 요금 연결·미지원 사유·무료 회차/24시간 경계 계산과 형제 공항 SDK의 typed 요금 필드.
- 완료: SDK PR #13의 CI·두 독립 리뷰·머지와 정확 `e60b528` pin/lock, 두 프론트 WSL/Docker·타입·Next 빌드.
  Forest Draft PR #169의 요금 원천 파싱 실패 격리·24/4시간 갱신 간격 사전 검토와
  로컬 실제 PG18/API/BFF·Firefox375/1440 유가/요금 통합6항목은 통과했다.
  기존 WSL 전체1527개와 최신 PG18 증분·Docker 전체·CI를 구분해 검증 중이다.
- 다음 한 작업: 원 전체 스냅샷을 보존하면서 최종 요금·설정 백업 보존 delta의 독립 검토·변경 영향 시험,
  Docker 전수·새 CI와 두 적대적 리뷰·실제 Firefox를 결합한다. 운영 수집 플래그·일정·이미지 변경과 원본 삭제는 아직0이다.
- [설계·조사·수용 조건](design/2026-10-28-fuel-history-fee-completion.md).

## 2026-10-28 — 철도 안내 역의 출발·도착 지정 단계 A

- 안내의 provider/provider_id를 지도 선택 참조로 유지하고, 상세의 작은 출발/도착 지정 버튼으로 기존 TAGO 이름 검색에 연결했다.
  지역/실제 후보는 직접 확인하며 같은 이름·유일 후보도 자동 확정하지 않는다. 반대역·날짜·차종·지도 상태를 유지한다.
- 원본 RED5실패를 보존한 뒤 WSL/Docker 각각14통과와 WSL 타입·린트·빌드 exit0을 회수했다.
  첫 Docker QA 포장 실패와 새 QA전용 ignore 보완을 구분한다. 제품 의존성·backend·SDK·DB·운영 변경0이다.
- 실제 Next/Firefox의1440/375 대역 미리보기32항목을 통과하고 세션·소유 자식을 정리했다. 운영/API 성공과 구분한다.
  독립 두 리뷰·최종 CI·실제 VWorld/운영 데이터 수용은 미완이다. 단계 B·시설 데이터도 별도 미완으로 유지한다.
  [변경·반례·실행 원장](reports/2026-10-28-rail-guide-station-intent.md).
- 다음 한 작업: 정확한 구현 head의 독립 두 리뷰·CI와 실제 VWorld/운영 데이터 수용을 마감한다.

## 2026-10-28 — 철도 지도 역→시간표 연결 사전 조사 문서

- source3f/실SDK pin의 안내·예정표/시설 범위와 공식 웹·Android/iOS 설명을 대조했다.
  이름/거리 자동 매핑 대신 기존 TAGO 후보의 명시 확인과 외부 API의 같은 확정ID 검증을 설계했다.
- 비재진입 TAGO 공용lock의 dependency 순서·누적 시간 예산 P2를 별도 문서 packet에서 보완했다.
  원R1 조사/리뷰를 보존했고 새 정합성2회를 수행했다. 정확dfd7de5의 독립 SOURCE_PASS를 회수했다.
- 후속은 작은A/B 구현이며 현재 코드·provider·DB·운영 변경0이다.
  [조사](research/2026-10-28-rail-guide-connection.md),
  [설계](design/2026-10-28-rail-guide-timetable-connection.md),
  [검증 경계](reports/2026-10-28-rail-guide-research-validation.md).

## 2026-10-28 — 0037 격리 수준 P1 보완 후보

- 현재 상태: d733의12집중·CI40610095559 SUCCESS 이후 RR/SERIALIZABLE snapshot의 추가 P1을 확인했다.
  원 d733/원장/리뷰는 보존했고 별도 WT에서 실제6행 소실 반례→최소 READ COMMITTED guard를 검증했다.
- 새 집중은 WSL21/Docker21 PASS·actual0·독립wait0·source/runtime 동일·자식 종료다.4dump와 volume을
  보존하고 소유 PG/network만 정리했다. [정확 범위·원 실패](reports/2026-10-28-parking-0037-isolation-guard.md).
- 다음 한 작업: 새 정확 head CI와 두 독립 증분 리뷰를 수용한다. main의 철도문서PR166은 이후 통합 시
  양쪽 이력을 보존해야 한다. 현재 source/운영 배포 입력을 덮거나 main push/merge하지 않았다.
  API reader/backfill/coverage·복원/검산 후 prune가 연결되기 전 정책은 미완이며 운영/prune0이다.

## 2026-10-28 — 0037 downgrade P1 보완 후보

- 현재 상태: 원833 main3f 통합의 두 CI와 WSL/Docker 각310PASS+6subtests는 회수했다.
  독립 리뷰에서 빈 검사 후 concurrent INSERT·COMMIT→DROP 행 소실을 발견했고 새 PG18.6 RED2로 확정했다.
  원833/WT/원장과 첫 fixture 실패를 보존했다.
- 최소 수정:0037의 세 표를 같은 transaction에서 먼저 ACCESS EXCLUSIVE 잠그고 빈 상태를 재검사한다.
  새 집중 WSL12/Docker12 PASS·actual0·wait0·자식 종료와 네 dump/소유 자원 정리를 회수했다.
  [경합 증거와 범위](reports/2026-10-28-parking-0037-downgrade-lock.md).
- 다음 한 작업: 수정 정확 head CI와 두 독립 증분 리뷰를 수용한다. 새 전체/UI/운영 검증은 수행하지 않았다.
  PR162/163 reader 실제 연결·backfill/coverage·history48h·복원 보호·검산 후 정리 전까지 정책은 미완이다.
  prune OFF·main push/머지·운영 변경0이다. 아래 “다음/미완”은 작성 당시 이력과 구분한다.

## 2026-10-28 — 주차 보존 현재 수용과 main3f 통합 후보

- PR161 c763의 정확 CI와 James/Popper SOURCE_PASS, 원 d2 전체의 정상 종료를 회수했다.
  원 c763/WT/실패·집중·전체 원장은 보존하고 새 전용 branch에 main3f516을 합친다.
  문서 충돌은 양쪽 정책·이력을 보존했으며 collection/Dagster 자동병합은 새 결합 검증·두 증분 리뷰 전이다.
- 162 pure pattern/163 단일snapshot DB adapter의 CI와 집중은 성공했지만 실제 API/cache/outlook는
  아직 이 reader를 호출하지 않는다. 새 통합 source의 집중/CI·두 리뷰와 후속 reader 전환이 남는다.
- 원본48시간·통계영구는 미완이다. backfill/coverage·history48h/cursor410·정밀도·현재/Map export·복원
  gate와 검산 후 정리가 모두 필요하며 prune/자동 schedule/운영 변경은0이다.
  [재개 감사와 다음 순서](reports/2026-10-28-parking-retention-resume.md).
- 아래 기록은 각 작성 시점 이력이다. “회수 중/다음 한 작업/미검증”을 현재 정산과 혼동하지 않는다.

## 2026-10-28 — 3f 후보 빌드 수용·기존 운영 복구·cutover 미완

- source: 관측한 main 8d80과 검증 빌드3f의 문서 밖 629항목은 같다. 이미지·stage·격리 UI39·CI를 8d80의 새 실행으로 바꾸어 쓰지 않는다.
- 완료: 세 ARM64 후보 불변 이미지 계약·backend 96개 파일/의존성·소유 빌드/probe 정리. 별도 공식 공용 plane 수렴은 두 서비스 healthy·drift 0이다. 기존 원 aggregate timeout과 준비 실패는 보존했다.
- cutover: 29f 원인 UNKNOWN, 8b36 FD9 prebaseline 실패, c051 Forest 18 pause→PG drain 실패→18 restore 뒤 부모 복구 후 검증의 ContractError/native_restored=false를 구분한다. 세부 발생 지점은 UNKNOWN이다. 별도95c18 두 관측은 전체 47 원 ID/상태·기존 5개 역할 healthy·DB35 보존을 수용했다.
- 후속: r9/r10 사전 검사의 pg_command_contract 거절과 55aa/30f5 launch0을 보존한다. 실제 GUC 분류ce00 뒤 r11에 pg_stat_statements.max 한 이름만 추가했고 순수65개·두 소스 리뷰를 수용했다.
- 최근 사전 검사: r11 fresh 검사는 02:21:06–11Z canonical G에서 ManagerMutationActiveError로 차단됐다. PG·원47 현재 검사 본문 미진입·4999 launch/root/unit 및 native/DDL/runtime 변경0이며 당시 owner는 UNKNOWN·강제 해제0이었다. 후속 읽기로 별도 이미지 검증 unit의 G 소유를 확인했으나 그때 담당자·진척·결과는 미확정이었다. 02:24:58–25:12Z에는 기존 4d 다섯 역할 CID/image/start·healthy/DB35와 plane 두 CID/image/start·healthy 유지가 확인됐지만 inside/env 전수·원47 현재 재검산은 아니다. 우리4999는 launch0/HOLD로 중복 배포를 대기하며 이전95c18을 새 fresh PASS로 확대하지 않는다. 공개35·수집/백업 smoke·ARM 전체 job 비용은 미완이다.
- 다음 한 작업: 명시 승인된 조율과 상대 응답으로 확정한 단일 담당의 실제 배포·원47 복원·UI 결과를 별도 수용한다. 이쪽4999는 미실행/HOLD이고 G 해제 후에도 경쟁 실행하지 않는다. 상대 SDK/web 검증 보고를 우리 독립 운영 수용으로 확대하지 않는다.
- PR155 약 93%는 격리 amd64 저장·commit CPU/wall이며 표본 RSS는약 3 MiB 증가했다. [현재 근거·미완 경계](reports/2026-10-28-production-3f-rollout.md)를 따른다. 이번 문서 작업의 운영 호출은0이다. 아래 절은 각 작성 당시 이력이다.

## 2026-10-27 — 지난 10일 Codex PR 리뷰의 통합 수정 PR

- 현재 상태: 리뷰에서 나온 수정 20건(T01~T20)을 `review/codex-10d-forest` PR 하나로 구현했다. 운영 배포와
  플래그 변경은 없다. 설계 변경은 T04(snapshot 만료 epoch 끝+15분·GC SKIP LOCKED)와 T05(자동 code-server
  rollback 범위 축소)다.
- 소유자 머지 승인으로 PR #154를 main에 반영했다(#146·#158·#152·#153·#159·#160·#156·#155·#164 뒤 merge, 운영 미배포).
- 다음 한 작업: 배포 때 T01 앵커와 T05 rollback 정책이 같은 release로 들어가는지 확인한다. 보류 19건은
  [tasks.md](tasks.md)의 2026-10-27 절과 PR 본문 순서로 진행한다.

## 2026-10-28 — 소통 배치 PR155 코드 검증 완료·운영 수용 대기

- 완료: exact65a/main8bc CI6 SUCCESS·두 제품 리뷰·PG18/schema36의 실제 후보 UI39를 수용하고
  PR155를 main c19d6bc로 정상 머지했다. 기존 Next의 입력244개 동등/새source 복사 영수증을 검증했으며 새 컴파일0이다.
- 실측: amd64 PG18·동일 frozen106/Common c289의 AB/BA/AB에서8,300행의 구간별 원본·후보6회 digest가 일치했다(총18측정).
  저장·commit wall/client CPU 중앙값은 약93% 감소했지만 표본 RSS는약2.90/3.35/3.25MiB 증가했다.
  서버 RSS·운영 ARM 전체 수집 성능은 미측정이다. [수치·범위·원 실패](reports/2026-10-27-traffic-store-batched-prefetch.md).
- 보존: 첫 prebrowser mux/API 종료 기록 누락과 첫 성능 SDK import 준비 실패, 이후 두 리뷰·제어된 새 UUID 수용을 구분한다.
  소유 PG/volume/자식/API·Next·터널/C7 정리·환경 불변을 수용했다. 후보 API의16개 수집 관련 설정은 OFF로
  격리했으며 제품 current 기본값·기존 lock/fence·운영 설정은 변경하지 않았다.
- 다음 한 작업: 담당자의 최신 운영 상태·부하·NVMe·정본 배포/원 instigator 상태 및 실제 run/worker/PG drain을
  확인한 뒤 승인된 공식 배포와 자연 수집·공개 UI를 수용한다. 현재 운영 배포·원본 삭제는0이다. 아래는 당시 이력이다.

## 2026-10-28 — 소통 배치 후보를 준비 main8bc/PG18/schema36으로 합성

- 현재 상태: main8bc의 PG18/schema36·주차 통계 선행 저장/삭제 차단·prebuilt 계약을 그대로 채택했다.
  batch/UTC 회귀·Common c289/lock·프론트 입력은 동일하다. [수용 이력과 남은 gate](reports/2026-10-27-traffic-store-batched-prefetch.md).
- 직전3bf CI6 SUCCESS와 b2fbb fresh Next build/정리는 수용했다. PG/API/browser는 기동하지 않았다.
- 다음 한 작업: 새 source/lab의 Git 전수·frontend 입력 동등과 기존 Next 복사 영수증, PG18/schema36의
  최소 하네스 두 리뷰·실제 UI/PG 수용을 진행한다. 원래 source/backend 덮기·무조건 재빌드·운영·CPU 실험·원본 삭제는0이다.
- 준비 기준8bc는 동결하고 최종 머지 전 upstream 진전을 확인한다. 아래는 각 작성 당시 이력이다.

## 2026-10-27 — 소통 배치 후보에 준비 시점 main5c823 합성

- 현재 상태: main5c823의 자동 역 연결 API/UI6개 런타임 파일을 그대로 합쳤다. 배치 제품/UTC 회귀·Common c289/lock/schema35는 유지했다.
  journal·resume의 양쪽 기록과 main 본문을 보존했다. [동결 기준·검증 범위](reports/2026-10-27-traffic-store-batched-prefetch.md).
- 직전 수용:516의 CI6 SUCCESS/live2 SKIPPED·c289 SQLite32통과다. 후보 Next/PG/API/browser는 기동하지 않았다.
- 다음 한 작업: 새 합성 HEAD의 정확 CI·두 리뷰와 fresh Next/동일 API39 UI를 결박한다. 원 venv를 보존하며
  새 환경9425/106·Common19는 재검산 후 재사용한다. CPU/RSS·운영 배포·이미지 변경은0이다.
- 이번 build의 main 기준은 준비 시점5c823으로 동결하며 최종 머지 전 upstream 진전을 다시 확인한다. 아래 절은 각각 작성 당시 이력이다.

## 2026-10-27 — 소통 배치 후보와 최신 Common pin 합성

- 현재 상태: 최신 main `abd4084b`의 Common c289 핀·lock·핀 회귀를 정상 합성하고 journal 양쪽 기록을 보존했다.
  기존400개 exact pair 배치 제품은103a와 동일하다. [원장·검증 환경·한계](reports/2026-10-27-traffic-store-batched-prefetch.md).
- 기존 수용: 제품1788/문서103a의 Common e746 환경에서 SQLite84통과/1건너뜀·PG15통과 및
  801/8,300전체 행3단계 동등·Docker15통과/소유 자원 정리를 확인했다. c289 실행 결과로 바꾸지 않는다.
- 다음 한 작업: 새 exact head/c289 환경·CI·두 리뷰와 fresh Next/same-head API/유가 통계 UI를 수용한다.
  기존 venv를 보존한다. CPU/RSS·운영 ARM 절감은 미측정이며 운영 이미지·설정·스키마 변경은0이다.

## 2026-10-28 — 2B 단일 snapshot DB 어댑터 후보

첫 내부 pattern reader(PR162)를 유지하며 별도 WT에서 DB 입력 어댑터를 추가한다. archive와 raw를
별도 SQL로 읽을 때 중간 backfill 발행으로 양쪽에서 관측이 빠질 수 있어 한 UNION ALL statement로
읽는다. 전국도 공항별 PK 시간 범위·seal PK 등가 LATERAL/OFFSET0 탐색을 사용하며 새 index/DDL은 없다.
raw 원문은 archive가 있는 요청 절단 경계에만 반환하고 그 외 미봉인·새 id 후보는 compact 필드다.
980의 실제 PG8회귀는8 PASS/actual0·9.19초다. 제품이 같은a0의 reader/query2파일은 WSL/Docker
각20 PASS+48 subtests·F/E/skip0·actual0·독립wait0(14.40초/11.98초)이다.3만 요청 밖 stat의
ANALYZE 전후×literal/일반준비4계획에서 실제 PK 조건·행/불필요필터 제한을 검산했다.
834 LF파일/106패키지·Git10 전후 동일·원 child/CID 잔여0·두 DB schema37/client0·PG OOM/max0·
OpenAPI check0이다. 최종 집중 원장 SHA `d1d8fd5d76d708b86b4ef1c6fcd6d135dd55e3e31ad1f9f6fbb127c9a944f390`.
이것은 전체·실제 API/cache/bundle/history/calendar/outlook의 수용이 아니며 독립 리뷰도 미완이다.
원본 삭제/운영 전환0이다. 기존 caller transaction·격리수준·commit/lease를 바꾸지 않는다.

## 2026-10-28 — 2B 첫 pattern reader 순수 동등성 후보

별도2B WT에서 P1/P2 수정350을 기반으로 내부 pattern reader와11개 DB 없는 회귀를 추가했다.
archive의 count/sum/min/max와 최근 raw를 배타 병합하며7/14/21/28/90일의 세 scope·archive-only/
혼합/중복 포함45경우 및 가중치/KST/경계/변조/재수신을 기존 세 분석과 비교해 통과했다.
복구할 원본이 없는10분 내부 절단은 사유·해상도를 가진 명시 예외이며 정확값이나 빈 성공으로
숨기지 않는다. 기간 coverage는 unknown이다. 제품/회귀가 같은b8의 LF Docker 네트워크 없는 순수
회귀도11 PASS·actual0·독립wait0이며832파일/106패키지·Git10·원자식/CID 종료를 확인했다.
WSL0.602초·Docker0.748초이고 실제 DB/API/캐시/묶음 응답 연결은 미검증이다. API reader/history·
캘린더·outlook·원본 삭제/자동 schedule/운영 변경은0이다.
[범위·후속](reports/2026-10-28-parking-reader-transition-review.md).

## 2026-10-28 — 161 독립 리뷰의 최초 최신 요약 P1·전국 membership P2

원 d2 전체는 별도 동결 소스/DB에서 변경 없이 회수 중이다. 별도 수정 WT와 private PG16
(2GiB/1CPU·disk volume·internal subnet/ports0)의 새 DB에서 d2제품+새10회귀는6 FAIL/4 PASS,
actual1·F만6/E0/skip0으로 재현했다. 원 RED source/DB/JUnit·자식 종료를 보존한다.

최초 summary가 없는 lot의 지연 수집은 기존 raw의 더 최신 observed/id를 가리지 않도록 전체 raw의
current 승자와 최대 collected watermark를 읽어 초기화한다. 동일시각 id/source·seed/수집 lease의
양순서·512 범위 밖 lot을 검증한다. 첫 global seal은 bucket의 기존 공항 proof 전체를 읽고
proof가 있는데 raw가 사라진 공항은 airport_raw_missing blocked로 남긴다. 미집계 proof 대기는 유지한다.
수정 d0e43ee의 같은10회귀는10 PASS·actual0·skip0, JUnit `3ca17afba27eb62423c696fa5f44293902bbba454e59a75713ae638dc80fc4b2`이며
원 자식 종료를 확인했다. 최신 main8bc를 별도 수정 WT에 합친26b92b5는 CI PostgreSQL18/server·client
관련 두 파일만 추가됐고 앱/의존성/DDL은 d0와 같다. 정확350의 넓은16파일 집중은 WSL/Docker
각277 PASS+6 subtests·F/E/skip0·actual0, Docker wait0으로 끝났다. WSL649.13초·Docker740.41초,
830파일/106패키지·Git10/CLI 전후 동일·원 child/CID 잔여0·두 DB schema37/client0·PG OOM/max0이다.
OpenAPI check0이며 집중 최종 원장 SHA는 `fbdaacba7c8fdb863b47537194b3ef5690cf639b297e21ef5e916440f53037b5`다.
이는 PG16/native QA이고 main Dockerfile의 PG18 client 이미지 빌드 수용과 다르다. 새 head CI/독립 리뷰는 미완이다.
원 d2 WSL 전체는1466 PASS+6 subtests/2skip·actual0으로 종료했고 같은 d2 Docker 전체는 순차 회수 중이다.
원본 삭제·reader/운영 변경0이며 d2 whole은 이 수정이나 PG18 이미지의 검증이 아니다.

## 2026-10-28 — 2A 현재 후보와 다음 검증

- 현재:99de06f는 공항/전국 seal EXISTS의 전역 hash P2를 최소 OFFSET0로 보완했다. WSL/Docker
  각152 PASS+6 subtests·actual0, 새 plan DB10000/900의 구간별 PK와 세 유데이터 downgrade 거절을
  확인했다. 기존707의 넓은 집중237+6 및9fb 실패·707 plan RED는 원래 범위로 각각 보존한다.
- 다음 한 작업: docs-only 정산의 제품 blob 동일성·최종 원장과 stacked Draft PR을 고정하고,
  새 전체 필요 범위·CI·두 독립 리뷰를 수용한다. 전체는 별도 GO 전 시작하지 않는다.
- 원본48시간 정책 전체는 미완이다. API reader/history/cursor/해상도·복원 guard·실제 prune 및
  운영 수용은 후속이다. [2A 경계](architecture/parking-archive-coverage.md).

## 2026-10-28 — 2A 707 집중 회수와 영구 seal 전역 스캔 P2

정확707의 두 집중은 각237 PASS+6 subtests PASS(JUnit tests243/testcase237), F/E/skip0·actual0,
WSL208.34초·Docker304.69초와 독립 Docker wait0을 회수했다. 소스829/locked106·Git10 및
실행 중 Docker 지문을 검산했고 자식·컨테이너는 종료했다. 기존9fb 실패는 별도로 보존한다.

이후10000개 영구 통계/900개 원본의 소유 DB EXPLAIN에서 적격 후보의 sealed EXISTS가
hash용 전체 PK Index Only Scan(10000행/loops1)으로 바뀌는 실제 P2를 확인했다. SQL의 PK
등가 조건만으로 bounded 실행을 보장하지 못했다. 원707 source/계획/DB/집중 원장은 보존한다.
공항·전국의 해당 EXISTS에 OFFSET0만 추가하고 통계 유무/두 scope의 실제 계획 회귀를 추가했다.
새 수정 소스 집중·실제 계획 GREEN/유데이터 downgrade 검산은 아직 미완이다. 새whole/운영/삭제0이다.

## 2026-10-28 — 2A 초기 집중 실패 보존과 관측·최신 main 통합

2A의9fb 집중은166 PASS/7 FAIL·actual1이며 성공으로 수용하지 않는다. 기존 fixture가 새 전국/보류
테이블을 초기화하지 않아6실패·job action 기대1실패였고, 통과한 사례도 잔존 상태 영향을 배제하지
못하므로 수정한 최종 소스를 새 nonce DB에서 관련 집중 전체로 다시 검증해야 한다. 9fb source·로그·
JUnit/DB는 보존했다. c7/a1a/40f 및 최신main 통합70a의 통과 결과와 혼합하지 않는다.

40f 관측 보완과 통합70a를 별도2A WT에 병합하며 공항/전국의 status·선택 창·검산/발행 extrema를 구분한다.
전체 결과가 전국 no_new_rows로 덮이지 않게 하고 blocked는 commit 뒤 Dagster 실패 metadata로 남긴다.
이 병합 후 새 소스 QA는 미완이며 원본 삭제·API reader 전환·자동 schedule·운영 변경0이다.

## 2026-10-28 — 주차 보존 c7 회수와 별도2A 후보

- 현재 상태: c7 WSL1334 PASS/2 SKIP·Docker1330 PASS/6 SKIP, 두 actual exit0·원 child/컨테이너 잔여0,
  소스804/locked106/Git10·PG OOM/max0을 회수했다. c7 CI 양 실행의 backend/frontend/admin은 success다.
  초기 UNKNOWN/OOM 실행·old tmpfs/세 dump는 보존하며 c7 독립 리뷰 최종 정산·운영 수용은 별도다.
- 후속: 별도 c7 기반2A WT에서0037 전국 동시각 통계·coverage/seal/보류·작은 latest 상태를 준비했다.
  오래된 보류 bucket 정체와 UTC offset floor의 P2는 c7 RED2개를 보존하고 후속에서 수정한다.
- 다음 한 작업:2A 새 소스·nonce DB에서 migration/집중 회귀·멱등/late/lease·후보 조회계획을 검증한다.
  새 전체는 별도 검토 전 시작하지 않는다. 모든 reader/history48h·기존cursor·해상도/current/export·복원/정리는 남는다.
  [2A 모델](architecture/parking-archive-coverage.md), [실제 소비 경로와 반례](reports/2026-10-28-parking-reader-transition-review.md).

## 2026-10-28 — 주차 PR156 최신 main 통합

- 현재: 정확40f CI backend/frontend/admin SUCCESS·live-e2e skipped를 회수했다. 별도 WT에서
  main f647411과 병합하고 충돌 문서3개의 양쪽 기록을 보존한다. c7 전체/a1a 집중을 새 head의
  전체 검증으로 확대하지 않는다. 2A 제품/시험은 별도 WT에 보존하며 이 통합에 넣지 않는다.
- 다음 한 작업: 제품 blob 보존과 필요한 집중·새 CI·두 증분 리뷰를 수용한다. 원본 삭제/운영0,
  영구통계 읽기/history48시간/실제 prune 및 정책 전체 수용은 계속 미완이다.

## 2026-10-28 — c7 전체 회수 뒤 최소 관측 보완

- 현재: 정확c7 WSL1334 PASS/2 SKIP·Docker1330 PASS/6 SKIP, 실제 exit0·원 child/컨테이너 잔여0,
  source804/locked106·Git10 동일·PG OOM/max0을 회수했다. c7 CI 두 실행도 backend/frontend/admin 성공이다.
- 우선 보완: 별도c7 WT에서 Dagster 결과관측 P1을 고친다. 업무상 busy/not_audited/부분 보류가 SUCCESS 속에
  숨지 않도록 metadata·scalar 로그와 선택/검산/신규 발행 범위·cutoff를 남긴다. 실제 Dagster5 RED→GREEN과
  a1a의 WSL119/Docker119 PASS·F/E/skip0·actual exit0·양쪽 migration/check0을 회수했다.
- 다음 한 작업: 코드/시험 blob 동일인 문서 정산 뒤 PR156 FF·새 CI·증분 리뷰를 수용한다. 기존 전체는 c7 증거로만 유지한다.
  2A의 새 모델·reader 전환·UTC/starvation P2를 이 관측 commit에 섞지 않는다. 원본48시간 정책 전체는 미완이다.

## 2026-10-27 — 주차 보존 선행 저장의 최신 검증 상태

- 현재 상태: 589/새 Common의 전체 WSL·Docker는 QA512MiB/tmpfs DB OOM으로 무효화했고 통과로 세지 않는다.
  본인 실행만 중단·회수해 실제 exit/JUnit·잔여0을 확인했고 기존 PG/세 dump·실패 입력을 보존했다.
- 보완: 영구 통계가 있는 DB의 legacy 덮어쓰기를 거절한다. HTTP preflight와 첫 쓰기 재검사,
  SQLite sequence까지 같은 transaction lease를 유지한다. 새 디스크2GiB DB에서 집중52개 통과·기존589 scripts3개 RED다.
- 다음 한 작업: 최종 소스·새 runtime/DB·메모리/manifest를 사전 확인한 뒤 전체 R2와 CI·두 리뷰를 수용한다.
  현재 원본 삭제/운영 변경0이며 읽기/해상도·커서/current/export·복원 guard와 실제48시간 정리는 남아 있다.
- [검증 원장](reports/2026-10-27-parking-statistics-archive.md). 아래의 이전 검증 문구는 당시 범위다.

## 2026-10-27 — 주차 보존 정책 선행 저장 후보

- 현재 상태: 사용자 정책은 주차 원본48시간·통계영구다. 추가 전용0036·수동 DB backfill과
  검산/충돌/삭제 차단을 구현 중이며 운영 변경0이다. 현재 분석·API/UI는 여전히 원본을 읽는다.
- 검증: 전용 PostgreSQL migration/check·집중22개, SQLite 초기21개/1건너뜀,
  PK 등가 탐색 계획·데이터가 든 downgrade 차단을 확인했다. 전체 WSL/Docker·CI·두 리뷰는 별도다.
- 다음 한 작업: 이 선행 저장 후보를 검토하고 기존 분석/전망/현재/Map export 읽기를 영구 통계로 전환한다.
  원본 history48시간·해상도/coverage·오래된 커서·수동 삭제/백업 복원 계약을 검증한 뒤에만 정리를 열고,
  모든 단계가 붙기 전 정책 전체 완료라고 보고하지 않는다.
- [설계](architecture/parking-retention.md), [검증 원장](reports/2026-10-27-parking-statistics-archive.md).

## 2026-10-27 — strict 배포 handoff 현재 상태

현재 상태: main `5c823c4` 기반 배포 도구만 변경했다. backend 공식 자식의 중첩
재빌드/1800초 drain과 관리자 `up --build`를 없애는 외부 controller 전용
`deploy-prebuilt`가 WSL158·Docker157/rsync부재1skip을 통과했다. 기존 deploy/prepare는
보존했다. child의 실제 교체 전 거절과 최신 source fingerprint·고정 image ID를 검사한다.
운영 호출·merge·배포0이며 기존 철도/유가 준비본은 수정하지 않았다.

다음 한 작업: Draft [PR #159](https://github.com/digitie/kor-travel-transport/pull/159)의
정확 head CI와 독립 James/Popper를 정산하고 새 controller가
checksum receipt·copy 전후 fingerprint·실제 child 종료/교체0의 현재 state 보존 계약을
소비하도록 별도 검토한다. 승인된 운영 실행은 그 뒤다. 마지막 probe→up은 원자적
fence가 아니다. [입력·복구 설계](design/2026-10-27-prebuilt-deploy-handoff.md),
[검증·미완 범위](reports/2026-10-27-prebuilt-deploy-handoff.md).

## 2026-10-27 — 자동 역 연결 후보의 최신 main 통합 검증 중

API 후보 `875ed9a`와 최신 main `abd4084`를 별도 작업트리에서 통합한다. API 서비스·DTO·route·
회귀·OpenAPI와 PR151의 운영 정산 및 PR146의 Common pin `c289b462` 변경을 보존했다.
그 뒤 Popper P2의 없는 target을 거짓 연결로 세는 손상 입력을 재현해 automatic/manual 모두
기존503으로 거절하는 최소 보강과4개 RED→GREEN을 추가했다. 기존 Common `e746e4b8`의875
전체 R2는 WSL1344/2skip·Docker1340/6skip의 실제 exit0과 자식 종료를 회수했다. 이 결과를
새 pin 검증으로 확대하지 않으며 최초 전체 exit UNKNOWN도 별도 보존한다.

관리자 UI PR153의 `d36fb53`는 초안 충돌 복구·목록 재조회 중 편집 보호를 포함한다. UI317개·
WSL/Docker 타입/lint/빌드·375/1440 화면과 backend875를 쓴 실제 로컬 통합3개는 통과했다.
이는 운영 적용이나 새 Common pin 검증이 아니다. 다음 한 작업은 새 c289 runtime의 설치 pin·
집중60/health 회귀·전체 R3 준비 조건을 확인하는 것이다. 이후 CI·수정 delta 두 리뷰가 필요하다. UI PR은 별도이며
자동 매핑 운영 preview/적용·저장 FK/요일별 시간표 수용은 미완이다. 운영·provider·수집/job 변경0.
[API 설계·기존 검증](reports/2026-10-27-rail-automatic-refresh.md).

## 2026-10-27 — 현재 운영4d의 항공편 지연 성공·자연 통계 갱신 수용

- 현재 상태: PR147 검토 소스 `95f86b2d6d93f3655dbd79af9001ac5869fb8536`의 merge
  `4d49610b2083fd0a30bc5e6afcca0036889044d4`를 배포했다. 다섯 역할 healthy·API/admin 동일 SHA·
  schema35·정본 a7 단일 read-only bind를 확인했고, 새 상태12,628개를 검산해 복원했다.
  Forest18 RUNNING/0 STOPPED·builder STOPPED·공유 daemon RUNNING·보호 파일/외부 컨테이너 보존과
  정확 invocation의 성공 deactivation·부모/자식 cgroup 소멸·G 해제를 확인했다.
- 실제 수용: Native/Firefox×375/1440의 실제 항공편200과 API365=DOM365를 확인했다.
  Native375는7.986초의 늦은 성공이고365는 그룹 마커 수다. 별도8초 재생은6.2초 이후 pending→성공을
  추가 flight GET0으로 확인했다. Firefox375 map/fuel 타일18/18·38/38과 지도565px·핵심 조작도 통과했다.
  map401 원인 미확정·fuel 최종 PNG의 선택 후 조회 중 상태·응답 본문 계측 한계는 함께 보존한다.
- 통계: 새 baseline 뒤 자연 예약 SUCCESS3개와 김포 새15행/6범위24cache 갱신을 확인했다.
  최종10:00:05 UTC의14공항/58범위/232행은 TTL과 최신 원본 반영을 모두 통과했다.
  중간232행은 TTL유효·3181세대 반영 상태였지만 최신3182세대를 반영한 공항은0/14여서 그 표본을 삭제하지 않는다.
- main/운영 구분: PR150의 exact `19e35fd1e5f30c3ba69c2b82434b6c236748150b`는10:02 UTC에
  main `a15e08b3103c6e4afd7adf3c34b924c60b38a38b`로 머지했지만 이번 운영에는 없다.
  PR149 exact `536a3288b13d83e03a2f9fc15086d32df8b74094`도 전체 WSL1314통과/2건너뜀·Docker1310통과/6건너뜀,
  794파일 불일치0·CI6개·두 SOURCE 재확인 뒤10:14 UTC에 main
  `ca59458b3276a9f80284c3e086f902fa66e5e64f`로 머지했다. 149·150 모두 운영 미포함이다.
  별도 자동 참조 preview/apply core는 설계/개발 중·운영0이며 FK/시간표 전체 수용은 남아 있다.
- 다음 한 작업: T-PARK-02의 최초 분석 콜드 지연을 원본/cache/API/화면 시각으로 분리해 최소 수정 범위를
  정한다. 기존 최초12.971초·후속0.876초와 CPU/RSS 한계는 해결 완료가 아니다.
  PR150 운영 수용·T-FUEL-04·모든 지도/철도/버스·outlook은 별도 미완으로 유지한다.
- [배포·화면·통계 정본과 한계](reports/2026-10-27-flight4d-production-acceptance.md).
  이 항목 아래의 과거 다음 작업·미배포 문장은 각 작성 당시 이력이다.

## 2026-10-27 — 경의중앙선 복합키 표기 차이의 작은 후속 당시 이력

아래는 PR149 후보 작성 당시 기록이다. 전체 검증·머지는 위10:14 UTC 정산으로 갱신했고 운영/FK/시간표 수용은 미완이다.

KR/K4 범위에서만 코레일/경의중앙선과 한국철도공사/경의중앙 표기를 비교키로 묶는 후보를 만들었다.
원문·번호·SDK 핀·수집은 유지하며 양쪽 유일성·수동 우선·중복 점유 거절을 회귀로 확인한다.
직접1251↔P313 공식 대응 행은 없고, 실제 FK·저장 시간표 수용도 미완이다.
집중 Docker65통과/1건너뜀을 확인했다. 다음 한 작업은 소스 동결 뒤 WSL/Docker 전체 backend·
정확 head의 전체 CI·두 독립 리뷰다. 머지·운영 변경은 하지 않았다.
[근거·검증·운영 경계](reports/2026-10-27-rail-composite-alias.md).

## 2026-10-27 — 주차 최초 UI와 전국 캐시의 추가 수용

3691 운영 배포의 별도 최초 Native375 분석은 HTTP200/12.971초, 후속 Firefox375는0.876초였다.
비행편365개 마커의14.767초 성공 응답을6초 client 제한이 버리는 결함을 재현해 PR147로 분리했다.
공개 HTTPS UI32의 성공은 이 별도 최초 Native 시나리오의 실패를 덮지 않는다.
새 baseline 이후 네 예약 run의 원본 저장→job 종료는105.370/86.421/95.672/87.484초였고,
최종14공항·58범위·232개 캐시가 최신 원본을 반영했음을 확인했다. 중간 계산 중 표본도 보존했다.
다음 한 작업은 PR147의 검증·머지·배포와 실제 늦은 성공 표시 수용이다. Weather는 정기 수집 자연 종료를
기다리며 교체·일정 복원·실제 지도 수용을 이어간다. 전체 철도·유가·지도 과제는 열어 둔다.
[추가 배포·최초 UI·전국 갱신 원장](reports/2026-10-27-parking-cache-rollout.md),
[철도 연결 읽기 조사](reports/2026-10-27-rail-flow-audit.md).

## 2026-10-27 — 최신3691 운영·공개 UI32와 자연 수집 갱신 수용

#141·#138·#139와 #144를 포함한 최신 main3691을 공식 배포했다. Forest18일정만
일시 중지·자연 drain 후 다섯 역할 healthy·schema35·API/admin full SHA·실제 CS a7 정본
read-only·설치 원본 해시를 확인했고 일정과 builder STOPPED를 복원했다. Weather/공용
plane은 그대로다. 공개 HTTPS UI32는90.054초에 통과했다(보호 GET401·소유 자원 정리 포함).
로그인 공통 dev.9의 실제 SSR/hydration 수용과 코드 CI·두 리뷰·머지를 완료했다.
첫 자연 run3080/2713b386의14공항44개와 김포24cache 관측 뒤, baseline 후의 자연
두 실행3082/3084와 새 김포10개·기본4metric24cache·6범위 갱신을 엄격 검산했다.
첫 비교 incomplete는 보존했고 실제 cron은5분/KST/RUNNING이다. 첫 CPU30초 시도는
이미 완료된 job이라 측정0회였다. 후속 자연 실행 중에는 고정 API/CS/공용 daemon의
실 counter36.10~36.14초 CPU·cache 포함 메모리 현재값을 관측했다. RSS·peak·전후 감소율과
개별 job 원인 귀속은 미확정이다. 다음 한 작업은 같은 조건의 효과 비교와 별도 주차 UI 성능 수용이다.
analytics 표시와 flight 대기 분리 후보를 기록했으며 이번 소스는 바꾸지 않았다.
[배포·UI·관측 원장](reports/2026-10-27-integrated-production-rollout.md). 아래 진행 중 절은 당시 이력이다.

## 2026-10-27 — Manager caller 합성 CI의 명령별 기한 검증 정정

최신 main의 registry 검증 기한60초를 #139에 합치면서 기존 회귀가15·30초만 허용해
CI가1실패/1273통과/2건너뜀으로 종료했다. 같은 실패를 격리 재현했고, 허용값 나열 대신
hostname15초·registry60초·show30초를 각 정확한 명령과 함께 검증하도록 고친다.
제품 코드·기한·응답 상한은 바꾸지 않는다. 새 정확 head의 CI와 두 리뷰를 다시 확인한 뒤
머지하며 원실패와 운영미배포 상태를 보존한다.

## 2026-10-27 — VadaHub 기존 수용 기록의 문서 복구

원 Draft133의 미흡수 기록을 최신 main에 정렬했다. 아래 VadaHub 완료는 2026-10-25 PR129/main a93dfba의 역사적 수용이며 현재 후보의 새 배포 완료가 아니다. [운영·복구 원장](reports/2026-10-24-vadahub-ferry.md)과 T-OPINET-30의 당시 약62분/30분 목표 미달을 보존한다. 현재 다른 배포·기능 과제 상태는 변경하지 않았다.

## 2026-10-27 — 실제 배포 완료와 화면·통계 수용 진행

- 현재 운영: full `7f01b0133dad73843ce61444830b1020cfd32f0a`, schema `0035_ferry_reference`다.
  06:59:52 KST 공식 전환 성공 뒤 다섯 역할 healthy·Forest18 RUNNING/0 STOPPED·소유 builder STOPPED를 확인했다.
  상태10,509개를 검증해 보존했고 공용 daemon·환경·다른 서비스는 유지했다.
- 실제 검증: 관리자 주차 네 뷰/분석 네 탭·비행편365마커와 Firefox 지도 타일을 확인했다.
  최초 Firefox375 분석504/30초는 후속 성공과 분리한다. 자연 job은07:13:29 KST SUCCESS로 종료됐고
  원본14공항44개·김포 기본 캐시0→24행 갱신을 확인했다. 원본 수집 약25초 이후 분석 약9분은 성능 결함으로 남긴다.
  두 번째 자연 run3023도 새 원본과24행 캐시의 watermark 갱신을 통과했지만 파생 계산 약395초로5분을 넘는다.
- 다음 한 작업: 중복 원본 조회·계산을 최소 수정하고 수정 후 자연 tick의 원본/cache/API 시각을 다시 대조해
  5분 주기·실제 모바일 분석을 다시 검증한다. Weather는 사용자가 시작한 수집의 자연 종료 전 이미지 교체를 하지 않는다.
  별도 Weather 마커 배치504/미확인 날씨의 구름 오표시는 격리 수정 중이다.
- [전환 실패·복구·최종 배포와 수용 원장](reports/2026-10-26-parking-production-rollout.md).
  이전 약15시간 수집 중지 구간은 새 적재로 소급 복구되지 않는다. 철도·유가·실기기 등 전체 backlog는 열어 둔다.

# 2026-10-26 — instance path 정규성 경계 보강

- 선행 `//` 회귀1실패를 보존한 뒤 caller에서 거부했다. 최종 집중122개20.89초·Ruff 통과이며
  [이전121개와 새 경계](reports/2026-10-26-manager-host-instance-caller.md)를 구분한다. 실제 운영 변경은0이다.

# 2026-10-26 — Manager instance 정본 caller 구현, 운영 미실행

- 공식 remote 배포가 Manager show 네 필드를 검증해 기존 instance 환경변수에 전달하도록 연결했다.
  독립 경로/미준비 실패를 거부하고 cutover·교체·rollback 전에 같은 정본인지 다시 확인한다.
- 합성 집중121개20.42초·Ruff를 통과했다. 전체 앱/정확 lock·독립 리뷰2·두 호스트 effective
  mount/digest 운영 수용은 별도 미완이며 Draft 상태다. [상태와 한계](reports/2026-10-26-manager-host-instance-caller.md).
- Forest138/원본 dirty를 보존했고 설치·SSH·PG·build·서비스·수집은0이다.

# 2026-10-26 — Manager 호스트별 instance 소비 연동 설계

- Manager559의 읽기 전용 `dagster-instance-config show --json` 네 필드 계약을 외부 Forest
  공식 배포 caller에 전달하는 작은 후속 작업을 분리했다. n150 6 / Odroid 5의 기존 상한을 보존한다.
- [접점·실패 경계·검증 계획](reports/2026-10-26-manager-host-instance-caller.md)을 기록했다.
  제품은 아직 변경하지 않았고 기존138·원본 미커밋 변경을 보존했다.
- Manager 준비/CLI 최종 핀·파일 권한/동시성 계약 확정 뒤 구현한다. SSH·PG·build·서비스·배포 0이다.

## 2026-10-26 — 원본 JSON scalar CPU 후보 PR #138

- 현재 상태: 정확 builtin terminal6줄만 추가하고 source 전체 inverse/원본·후보 module31PASS를 확인했다.
  국소 합성 CPU/bytes 결과와 로컬 구 의존성 한계는 [원장](reports/2026-10-26-plain-json-scalar-cpu.md)에 구분했다.
- 다음 한 작업: 두 독립 적대리뷰와 정확 lock CI를 수용한다. 전체 수집·운영 CPU/RSS 효과 및
  기존 PG/Docker·live UI·머지/배포는 미완이며 원래 실패와 원본 checkout의 dirty를 보존한다.

## 2026-10-26 — 원본 JSON 변환 국소 CPU 후보 준비

- 현재 상태: 정확 builtin scalar만 대상으로 `_plain_json` 기존 계약과 국소 비용을 조사한다.
  [초안](reports/2026-10-26-plain-json-scalar-cpu.md). 제품·SQL/API/DTO·운영은 변경하지 않았다.
- 다음 한 작업: 기존 SDK payload·subclass/Enum/시간/Decimal/Mapping 계약과 전후 bytes를 고정하고
  별도 프로세스 CPU/RSS를 비교한다. 효과 확인 전 제품화하지 않으며 CI·두 리뷰·live UI는 미완이다.

## 2026-10-26 — 로그인 dev.9 소비자 후보 고정

[채택 보고서](reports/2026-10-26-login-hydration-common-adoption.md)의 정규 vendor/lock과 실제 앱 회귀를 구현했다.
frontend284/타입/lint는 PASS, 원실패는 보존한다. 다음은 독립 두 리뷰·소비자 CI와 Root 소유 실제 Next 후보 UI다. main merge/운영은 하지 않았다.

## 2026-10-26 — 로그인 공통 준비 경계 후속

[Common47 채택](reports/2026-10-26-login-hydration-common-adoption.md)을 격리 branch로 준비한다.
다음은 정규 dev.9 vendor/lock과 앱 callback 경계 회귀이며 독립 두 리뷰·CI·공개 UI는 미완이다.

## 2026-10-26 당시 — 공항 주차장 통합 빌드·배포 진행

- 현재 상태: 사용자 지시로 `71a551ef7fa29957be018294363063e1870be011`의 세 이미지를 빌드해 모두 exit0을 확인했다.
  운영 API/CS/admin은 기존 `a93dfba`이며 다섯 역할이 healthy다. schema는 실제 조회한 `0035_ferry_reference`다.
  첫 실행은 CRLF/LF guard에서 staging 전 중단했고, 39회귀·James/Popper PASS 뒤 새 `-r2` unit을 실행했다.
  `-r2`는 이미지 빌드 후 계약 확인에서 `UNKNOWN_NO_PAUSE_PERFORMED`로 종료했다. 일정 중지·교체는 시작하지 않았고,
  child 종료와 원본 소스 복구는 확인됐다. 마운트 순서 guard 수정본 `-r3`도 호스트 검증 exit2 뒤 중단돼 운영은 그대로다.
  PR140 `d4166e8`의 Manager 기한30→60초 최소 수정은 WSL/Docker각107개·두 코드 리뷰·필수 CI를 통과했다.
  새 배포 후보는 머지된 main `7f01b0133dad73843ce61444830b1020cfd32f0a`다. PR 전체backend1203통과·2건 건너뜀이다.
  Weather171의 기존 잠금·자식 종료 뒤 새 cleanup-r2가 05:56:29 UTC에 builder 원래 STOPPED 복원을 완료했다.
  다섯 역할·환경·복구 자료·fresh foreign53개 전후 불변과 일정 변경0건을 확인했다. 타 작업은 중지하지 않았다.
- 실행 정본: `/mnt/media/kor-travel/build/forest/parking-release-71a551ef-20261026-r2`의 기록과
  `kt-forest-parking-71a551ef-20261026-r2` unit이다. 이전 증거를 재사용하거나 실행을 겹치지 않는다.
- 다음 한 작업: 새 후보를 새 입력·원장·unit의 정식 절차로 빌드·배포한다.
  fresh Forest 일정 snapshot·pause·자연 drain·공식 교체·원상복원을
  확인하고 실제 관리자 네 뷰/지도/Firefox와 자연 tick의 raw/cache/API 시각을 대조한다.
  성공 전에는 배포/운영 task를 완료하지 않는다. [실행 원장](reports/2026-10-26-parking-production-rollout.md).

## 2026-10-26 — 공항 주차장 통합 코드 수용과 운영 인계

- 현재 코드: SDK PR12와 Forest PR134·135·136은 정확 소스의 필수 CI·James/Popper 최종 코드 PASS 뒤 머지됐다.
  통합 main은 `1e50dbc93a86818285a9de22a983d9fb5aa7fb9d`, SDK pin은 `d6a1285111883f6942ba2cedafd2efcdcbef037b`다.
  관리자 네 뷰/분석 네 탭·기존5분 job의 분석 갱신·공동운항 보존을 포함한다.
- 검증: [통합 원장](reports/2026-10-26-parking-admin-integration-acceptance.md)에서 각 소스의 전체/집중 검증을 구분한다.
  소비자 PG 전체1182통과/2실패/6건 건너뜀·exit1과 같은2개 pycache 경로 격리2통과를 모두 보존했다.
  캐시 PG 전체의 독립 exit0/최종 건수 미회수도 별개다. 실제 UI5 PASS/Firefox1440 첫 opening1 UNKNOWN은 그대로 추적한다.
- 다음 한 작업: 통합 소스를 빌드 담당에게 인계하고 자연5분 tick의 원본/run/cache/API 시각과 실제 항공편 성공 마커를 대조한다.
  성능·공식 요금·실기기/주소·전화와 T-PARK-01/02 운영 수용은 미완이다. 실제 배포 SHA·DB·instigator 기록은 유지한다.
  T-PARK-UI-01 코드 이식만 완료 아카이브로 이동했으며 Map 전체 소비자·철도·유가 등 backlog는 열린 상태다.

## 2026-10-26 — 공용 지도 작업면 코드 정산

- 현재 코드: Common46 main `b7ef286`의 dev.8 정규 tarball, Weather170 main `5d7a6e1`,
  Forest132 정확 `6553168`→main `1d807fd`는 필수 CI와 두 독립 최종 코드 리뷰 뒤 머지됐다.
- 검증: Forest275단위·작성자 UI74·실제 API/타일8·좌표 없는 항구2, Weather253단위와 실제 API/provider/browser를 확인했다.
  과거268/272단위·190UI는 중간 후보의 이력이며 [최종 지도 원장](reports/2026-10-25-map-workspace-layout.md)과 분리한다.
- 다음 한 작업: Map 본체/다른 소비자·실기기·운영 배포 후 작업면 계약을 수용한다. C-MAP-01/T-MAP-01 상위 task와
  실제 철도 시간표·주차 운영·주유소 이력/브랜드·선호 조건은 미완 상태를 유지한다.

## 2026-10-25 — 관리자 UI 작은 수정 첫 묶음

- 현재 상태: [PR131](https://github.com/digitie/kor-travel-transport/pull/131)에서 공용 토큰의 navy/light·dark 연결,
  단일 지도 stage 테두리, 유가 상부 요약·주소/출처 팝업, 실제 유가 추이 우선 배치를 적용했다.
  [작업/로컬 검증 기록](reports/2026-10-25-admin-ui-compact-batch.md).
- 머지 상태: 최종 PR Checks·독립 리뷰 뒤 main `c027aceacc865ebee09258b5feb87e7aa5ee2b08`에 머지했다.
  Common 가용 지도 높이는 위 다음 묶음에서 진행하며, 철도/주차 데이터·주유소별 이력·브랜드 조건은 별도 후속이다.

## 2026-10-25 — 웹·Android/iOS 조사와 후속 설계 문서

- 현재 상태: 기존 admin 구조를 유지하는 범위로 [조사](research/2026-10-25-mobility-ux.md)와
  [설계](design/2026-10-25-mobility-improvements.md)를 작성했다. 소비자처럼 조회하는 경험과 필요한 API 보완을 함께 다룬다.
  overlay·주차 job·품질 필드·주유소 서비스 이력은 이미 있는 구현을 재사용하고, 실제 시간표·주차 데이터 단절은 별도 재현한다.
- 문서 검토 상태: 두 차례 정합 점검과 독립 Popper 1명의 P2 수정 재검토 PASS를 마쳤다.
  [검토 기록](reports/2026-10-25-mobility-design-review.md). 최종 머지 상태는
  [Transport #130](https://github.com/digitie/kor-travel-transport/pull/130)·[Weather #168](https://github.com/digitie/kor-travel-weather/pull/168)이 정본이다.
- 다음 구현의 선행 작업: C-MAP-01의 실제 레이아웃/토큰 대조와 T-RAIL-01·T-PARK-01의 실패/데이터 단절 재현이다.
  이번 문서 작업에서 기능 코드·스키마·운영·빌드·배포는 변경하지 않았다.
- 기능 구현은 새 작업 ID C-MAP-01/T-MAP-01·T-RAIL·T-PARK·T-FUEL 등으로 추적한다. 아래 10/12지표·실시간표 등의
  과거 기록은 당시 구현/검증 이력이며, 실제 운영의 현재 유용성·정상 동작을 보장하지 않는다.

## 2026-10-25 — VadaHub 운영 수집·배편 화면 확인 완료

PR129/main `a93dfba27283224e1cf091865f2c08d40cdd9dc3`를 배포했다.
native run `c8b70929-ba1a-4528-a662-b9b744f4bb9d`에서 실제643건 저장·SUCCESS를 확인했다.
오늘 정기 실행도 성공했으며 공개 [배편 화면](https://forest.digitie.mywire.org/ferry)의
375/1440px·검색·출처·기존 인천 시간표·로그아웃·release SHA 검증을 통과했다.
5개 역할 healthy·schema0035·18개 instigator 복원·공용 plane 유지도 확인했다.
[계약·CI·독립 리뷰·배포/복구 증빙](reports/2026-10-24-vadahub-ferry.md).

다음 한 작업은 클릭150~850ms가 적용된 오피넷의 전국 수집 추가 병목 확인이다.
2026-10-25 실제08:03~09:05 KST 실행은 약62분으로30분 목표는 아직 미달이다.

## 2026-10-24 — 일부 목록 조회 상한 안내 복구

- 독립 UI 리뷰의 목록 상한 누락을 수정한다. 목록 모드의 현재 선택 응답이 `truncated=true`일 때만 기존 건수 옆 안내 버튼으로 해당 종류·상한을 확인한다. 긴 상시 문단·중복 건수·지도 안내는 추가하지 않고 API 조회도 늘리지 않는다.
- [검증과 범위](reports/2026-10-24-list-truncation-notice.md). 원본/운영 배포 작업 트리는 보존하고 별도 feature에서 검증한다. 최신 main PR126을 통합하고 목록 추가 건수·focus·controlled view를 보존했다. 관리자 248건·타입·lint·build·backend 계약11건 PASS이며 통합 exact CI·두 리뷰·schema0034 운영 UI/배포는 대기다.

## 2026-10-24 — 홈·교통 이용 흐름과 최종 UI 점검

`codex/forest-user-journeys`에서 운영 홈·분류 메뉴·고속도로/유가12지표·노선/역 지도·일반철도 실시간표·
버스 저장 연결·공항 주차 패턴을 구현했다. [구현·검증·남은 범위](reports/2026-10-24-forest-user-journeys.md).
제목 옆 정보 버튼, 모바일 접는 메뉴와 큰 지도, 주소/실행/스케줄 링크를 추가했다.
기존 키의 TAGO 승인 뒤 도시·열차종류·서울→부산89편 정상과 실제 새 API/DB/UI를 확인했다.
코레일 경부선19역 주소·전화와18좌표도 확인했다. SDK PR11/12가 필요하며 migration0034는 운영 미적용이다.

ITS 선택 도로 선형 소통 지도는 python-krits-api PR4의 경로/속도로 연결했고 실제 API73도로·경부361경로,
375/1440px 실제 UI2개·관리자235개·ITS/철도/startup17개 검증을 통과했다. 전국 완전성은 보장하지 않는다.
다음 한 작업은 최종 검증을 마감하고 통합 후보를 main에 반영하는 것이다. 전국 버스 연결/미확인 좌표는 미완료다.
순수 UI는 격리 worktree에서 기존 운영 API 호환분을 선별해 완료했다.
ITS API·schema0034·수집기는 UI PR127에 포함하지 않는다.

사용자가 main 머지를 먼저 요청해 순수 UI PR127은 main `34f8fab120dc5013a74c4b8759883e8357ba86e9`에 머지했다.
빌드 담당은 이 SHA를 사용한다. 현재 branch의 신규 backend/ITS는 PR126에서 별도 검증·통합한다.
보안 의존성 정합 후 관리자242·실제ITS UI2·기존여정UI7, 격리PostgreSQL23개가 통과했다.
최신 main 통합 후 관리자 타입/lint·243개와 ITS API6개가 통과했다. 이전 CI의 router 순서 회귀를 수정했고,
Firefox 수정본1.0.1을 소비하면서 옛1.0.0을 요구하던 계약 테스트를 갱신했다. 전체 CI는 재검증 대상이다.
실행 소스19cabb8의 최종CI40058502811은 backend1108개·2skip과 기존 웹/관리자까지 모두 통과했다.
James/Popper 최종 독립 리뷰의 잔여 P0/P1/P2는 없다. Common PR45/krits PR4도 main에 머지했다.
이후 문서 증빙 변경은 실행 소스를 바꾸지 않는다. 실제 운영 수용과 미완료 범위는 [정산](reports/2026-10-24-forest-user-journeys.md)을 따른다.

# 현재 상태 — 2026-10-24 오피넷 수집·저장 재개 보완 중

43b20f1은 main PR126/fbdcd98의 ITS·철도와 schema0034를 보존한 통합 후보다.
집중 검증은 고정 archive에서 다시 실행하며 최종 결과·두 재리뷰는 PR123에서 확인한다.

**배포 대기:** 사용자 지시로 운영 staging·빌드·컨테이너·스케줄 변경을 수행하지 않는다.
다른 에이전트가 일괄 배포한다. [최종 SHA·설정·운영 확인 인계](reports/2026-10-24-opinet-deployment-handoff.md).

43bde97 전체 CI1140 PASS/2 SKIP 뒤 공식 리뷰에서 source 잠금 timeout이 자기 실행
종료까지 막는P2가 재현됐다. 원래 취소가 후행 DB 오류로 바뀌는 경계도 추가 확인했다.
b089c26은 실행 원장 종료를 먼저 확정하고 source fencing·원래 취소·완료 결과를 보존한다.
실제 PostgreSQL의 다른 세션 advisory lock 보유를 포함한8 FAIL→8 PASS다.
이전 후보의 리뷰 통과를 새 후보의 승인으로 세지 않으며 최종 정본은 PR123이다.

운영 run1645의 약3시간 브라우저 수집 뒤 최신 가격 SQL timeout과 실패 뒤8시간 유예
재설정을 확인했다. Provider PR24의 지역별 영속 체크포인트·시군구 탐색 최적화와
Forest의 RETURNING 기반 최신 가격 갱신·외부 조회 없는 저장 재개를 검증 중이다.
사용자 최종 요청에 따라 클릭별 랜덤 지연은0.15~0.85초(평균0.50초)로 조정한다.
시군구 선택의 자동 결과를 검증해 중복 조회를 줄인다. 문서 완료 검증은 유지하고
image/font/media만 제외한다. 후속 Provider PR27의f58a879는 Chromium CDP로 시각 자원만
차단해 HTTP 캐시를 유지한다. WSL355 PASS/4 live SKIP·coverage93.96%·mypy·CI5개 PASS이며
실제 Chromium의 반복 POST 캐시와 종료 경합을 검증했다. 실제 SQLite 작성자 경합은
별도 타입으로 구분한다(PR26 머지). 경합은 기존 원천 성공·오류·예약을 바꾸지 않고
skipped로 남긴다. 앱7d254cc 집중 SQLite141·PostgreSQL141 PASS, 직전361후보 Docker128·UI12 PASS다.
150~850ms 최종 지연과 무응답 CDP 종료5초 상한·원래 취소/인증 오류 보존을 포함한
f58a879를 고정한다. 반복 수집기도 취소 뒤 일반 실패 대기로 넘어가지 않고 종료한다.
Provider 최종 CI와 James/Popper 독립 재리뷰를 통과해 PR27을 머지했다.
이후 코드7d254cc에서 실제 수집 진입의 작성자 경합·완료 결과 반환 전 취소 경쟁도 보완했다.
자기 unused claim만 비교 후 복원하고 다른 실행의 성공을 유지한다. unhealthy busy의
Failure metadata와 in-process backoff를 보완했다. 최종 Docker·CI·공식 리뷰 정본은 PR123이다.
전국30분은 실측 전 목표다.
다음 한 작업은 최종 CI·앱 독립 리뷰·격리 UI 검증을 마치고 PR123을 정산하는 것이다.
운영 정상 소스·export200·전국 시간 수용은 일괄 배포 담당자에게 인계한다.
[점검·검증 상태](reports/2026-10-24-opinet-resume-review.md).
운영은11:33 KST 기준 API/CS e01f8e9이며 staging50537f6과 다르다. 다른 작업이 남긴
Forest instigator17개 STOPPED와 활성 run/worker0을 확인했으며 임의 복원하지 않았다.

# 현재 상태 — 2026-10-23 Map T2/T3 제품 수용 정산

## 2026-10-24 — 공통 지도 UI와 이용 목적 개선

Firefox 타일 긴급 수정은 운영 관리자 healthy·운영 Firefox 실제 교통/유가 타일·확대 PASS다. 공용 지도 UI는 Common PR45 후보를 Map/Forest/Weather가 채택한다. Forest225·공용UI54·Weather250/종류PG12·Forest375/1440px UI2 PASS를 확보했다. [검증](reports/2026-10-24-shared-map-ui.md).

다음은 사용자 6~11번의 홈/메뉴·실제 이용 목적 중심 철도/버스/공항·지도 결합 고속도로 개선이다. [범위 원장](forest-user-journeys-2026-10-24.md). 빌드/배포는 다른 통합 에이전트가 담당하므로 자체 배포용 빌드를 재개하지 않는다.

PR114~119는 고정 snapshot·traffic/parking 현재 상태·bus/ferry/rail 참조와 KAC quota 복구를 구현·머지했다. 최종 main은 `a0f9b72325281fdba3c0644b0592426e70afce86`이다.
정확 최종 SHA의 두 적대 리뷰·CI·격리 PG/Compose·실제 TCP 근거와 머지 상태는
[수용 정산](reports/2026-10-23-map-t2-t3-acceptance.md)에 모은다.

다음 작업은 운영 수집 run drain과 조율한 schema0030~0033/API·CS 배포, source별 정상 head
bootstrap, 새 T2/T3 reader를 통한 Map 소비자 수용이다. 새 API는 아직 운영 미배포/defaultOFF이며
CPU/RAM 저감도 미입증이다. 아래 구현 중·대기·과거 운영 release 표시는 당시 기록이다.

---

## 운영 rollout 전 필수 — KAC quota 원래 deadline 보존

`codex/parking-quota-deadline`는 PR118 고정 리뷰와 별도 후속이다. 기존 source next_due_at을
활용하여 blocked run의 대기기간 연장을 막고 원래 만료 뒤 재시도한다. 회귀/PG/CI/두 리뷰
마감 전 완료 처리하지 않는다. [설계·수용](airport-quota-deadline.md).

## 현재 작업 — Map T2 parking/current

PR117 후속으로 SDK10 public완결receipt/typed current/schema33/REST를 구현중이다.
SQLite집중28PASS·OpenAPI/TS갱신, PG/Compose/API/CI/두리뷰는 진행중이다.
[인계·운영경계](map-parking-current-export.md). 다음작업은 정확SHA검증과남은gate마감이다.

## 2026-10-23 — Map T3 철도 참조 구현 중

`codex/map-rail-reference-export`는 PR116 후속이다. 검증XLSX/성공membership와
active persisted FK/registry를 같은RR로내보낸다. admin순수reader추출·원천/매핑역할을구분한다.
[계약·미완gate](map-rail-reference-export.md).

## 2026-10-23 — Map T3 항구 참조 구현 중

`codex/map-ferry-reference-export`는 PR115 위의 별도후속이다. core 항구와 부차좌표 성공을
분리하고 bounded 공통snapshot/기존인증을 사용한다. 운영OFF·검증진행중이다.
[계약·검증한계](map-ferry-reference-export.md).

## 2026-10-23 — Map T3 bus 구현 중

`codex/map-bus-export-proof`는 PR114 위의 별도 후속이다. source proof·membership·고정 bus route, WSL 집중14 PASS. 전체 gate/운영은 아직 진행 중이다.
[계약과 미완 gate](map-bus-reference-export.md).

## 2026-10-23 — Map T2 traffic 고정 snapshot 구현 중

`codex/map-current-reference-api`: PR112 typed current를 bounded DTO snapshot으로 동결하는
실제 service route·migration0031·cursor/TTL/ETag/gzip을 구현 중이다. 기본OFF 유지.
[계약과 미완 gate](map-traffic-current-export.md). parking/T3는 후속이며 전체 완료가 아니다.

# resume.md — 현재 인수인계

## 2026-10-23 — Map T1/T4/T5 배포·T2 포인터 머지 정산

- 운영 e01f8e9는 schema29/API·CS/gRPC12306/location·기존instigator복원/공용daemonON·다른8container보존 및 UI16 PASS. API계약7 PASS지만 오래된 OpiNet 주유소참조503으로 fresh-readiness는false다. 정규유가복구job1회 등록은 수집성공이 아니다. [배포·원천미완·후속](reports/2026-10-23-map-exports-deployment.md).
- PR112는 최종9da49c58의2리뷰/정확CI·새PG전체1041/2skip·격리API10/UI9 후 main1a62c748에 머지했다. schema30/defaultOFF이며 이번운영에포함하지않았다. T2/T3 REST/frozen/비용/GC·CPU/RAM 실측은 남았다.

## 2026-10-23 — Map T2 교통 current 선행 구현 중

- 기본OFF의 작은 source/filter current head와 typed 최신 pointer를 같은 source transaction에서 갱신한다. 이력 backfill·raw 복사·T2 REST 활성화는 없다. [설계·검증 범위](reports/2026-10-23-traffic-current-pointer.md).
- 수정 집중 PG10·Docker10 PASS, 새 전용 DB의 schema roundtrip/check PASS. 제품 수정5f76195의 독립 두 리뷰 PASS. 전체 회귀·최종 통합 CI/리뷰·비용·운영은 진행 중이다. 별도 schema0030 후보로 T1/T4/T5 배포(schema29)에 섞지 않는다.

## 2026-10-23 — Map API 머지 상태와 다음 구현(당시 정산, 최신 T2 진척은 위 절)

- T5 PR108, T1 PR109, T4 PR110은 main `e01f8e9c12929d226872ac4b44996a89d603e9f7`에 머지됐다. 최종 각 두 적대 리뷰·CI와 격리 HTTP 검증을 통과했다. 아래 구현 중/CI 대기 절은 당시 기록이다.
- T1 전체 PG1010 PASS/2 SKIP·Docker993 PASS/19 SKIP·격리 HTTP8 PASS, T4 집중 PG21 및 최종503 delta PG/Docker 각1·격리 HTTP9 PASS다. T4 Docker의 Vary exact 비교 실패1은 정당한 Origin을 허용해 해당1 PASS로 정정했다. CI live-e2e SKIPPED를 PASS로 세지 않는다.
- 새 T1/T4/T5 운영 배포·실제 API/UI 수용은 진행 중이며 아직 완료가 아니다. schema29에 새 migration은 없고 daemon ON·NVMe·gRPC12306을 보존한다.
- T2/T3는 여전히 설계만 있다. 다음 작은 제품 PR은 traffic latest pointer·같은 source transaction hook·replay/rollback/fencing 검증이다. 이후 parking 완결 증거·pointer → frozen snapshot/status/cursor → T2 API → T3 참조를 분리한다.
- CPU/RAM 저감 완료나 실제 Opinet 새 상한 완주를 선언하지 않는다. [T2/T3 설계·비용·수용 gate](design/map-current-reference-exports.md).

## 2026-10-23 — Map 가격 이력 API T4 구현 중

- 기존 주유소 이력에 station/기간·최대5000 제한, keyset cursor·revision 충돌409, 공통meta·ETag·gzip을 추가한다. 원천·기존이력/수집/통계는 변경하지 않는다. 휴게소 이력은501이며 표를 만들지 않는다.
- T1 PR109 위의 별도 변경이다. [계약·예시·미완 gate](map-service-price-history.md). 검증 중이며 운영 적용/완료를 선언하지 않는다.

## 2026-10-23 — Map T2/T3 구현 선행 조사

- 현재/참조 export의 pointer·source완결·고정HTTP snapshot·기관/노선/수동좌표·매핑/주소 revision 경계를 조사했다. [구현 순서·회귀·실측 gate](design/map-current-reference-exports.md). 문서만으로 T2/T3 구현·운영 완료를 선언하지 않는다.
- T5 PR108 main567fa6a 머지(검토·CI·WSL996/Docker979·격리실제HTTP7·기존운영UI14 PASS), 아직 새배포 전이다. T1PR109와 T4PR110은 각 최종 통합 검증/CI 진행 중이며 이 문서는 제품 변경을 포함하지 않는다.

## 2026-10-23 — Map service API 우선: T5 빈 응답 보호 구현 중

- 사용자 최신 우선순위로 Weather·Forest service API를 먼저 진행한다. T5는 빈/이전 성공25% 미만 응답을 source별로 한 번 재확인하고, 완결 확인이 안 되면 이전 성공 집합·시각을 유지한다. 명시 총건수와 전체 페이지의 완결 증거가 반복 확인된 정상0건은 허용한다.
- 기존 legacy export의 실패503 의미와 유가#103~#106을 유지한다. schema 변경0, 새 원천/이력 전체 조회0, 정상 응답 추가 HTTP0이다. 최종 테스트·2리뷰·CI·live·배포는 아직 대기다.
- [설계·검증 범위](reports/2026-10-23-map-export-empty-guard.md). T1/admin·T2/현재 상태·T3/참조·T4/이력과 snapshot/ETag/gzip은 후속이다.


## 2026-10-23 — Map service API T1 행정주소 가산 구현 중

- 주유소·휴게소 export에 현재 exact 좌표와 일치하는 Common 파생주소의 `admin` 블록을 붙인다. 한 페이지를 async DB snapshot 안에서 일괄 읽고 외부 주소 API를 호출하지 않는다. 새 field 외 기존 인증/필드/실패 의미는 유지한다.
- 집중SQLite12 PASS. OpenAPI·TS를 함께 갱신한다. 전체PG/CI/2리뷰/live/운영 수용은 아직 대기다. [계약·예시](map-service-admin-address.md). T5 guard PR108과 분리했으며 T3는 이후 같은 helper를 사용한다.


## 2026-10-23 — 유가 통합 개선 운영 수용 완료

- #103~#106 통합 source `af415b3`: 두 독립 제품 리뷰·WSL980/Docker977·최종 CI를 통과해 Odroid NVMe에 배포했다. API/CS release·schema29·gRPC12306·location·frontend 정상, 타 컨테이너8개 보존·schedule12/sensor5 복원을 확인했다.
- 실제 KREX Dagster run SUCCESS: 원본226건·공개 point581개·자기 세대 일치, 서비스10.35초. 공개 HTTPS UI14개와 발행 후 새 세대 표시1개, 합계15개 PASS다.
- 빌더 중지 후 host CPU15.81초 표본99.92%: 전체 CPU/RAM 감소는 미입증이다. 새12,600초 상한의 Opinet 성공도 아직 미검증이며 구 상한7,200초 실패와 구분한다.
- 공용 PG의 원인 미확인 pause는 같은 container unpause만으로 복구했다. 현재 공용 daemon RUNNING을 유지하며 과거 OFF 관측은 당시 기록이다.
- [배포 재시도·실측·수용 근거와 한계](reports/2026-10-23-fuel-concurrency-rollout.md). 다음 우선 작업은 Weather·Forest의 Map service API이며 전체 Track1·2와 CPU/RAM 후속을 일괄 완료 처리하지 않는다.

## 2026-10-23 — 유가 대체 scheduler의 진입·대기 예정 정합 (검증 중)

- PR #104 머지 직전 main에 합류한 #105를 통합 리뷰해, 성공 tick 여유를 실패 예약에도 더하고
  앱 재기동의 수집 진입에서는 되돌리지 않는 두 경계를 재현했다. Dagster 정기 운영 경로에는 영향이 없다.
- `_effective_fuel_due_at`을 진입·대기가 함께 사용한다. in-process에서 확인된 성공 예약만 15분을
  되돌리며 실패/claim/옛 완료 기준 예약은 유지한다. 원천 수집 시각이 재생 시작보다 이를 수도 있다.
- 실제 SQLite의 두 mode·다섯 예약 경계와 기존 주기 회귀 14개 PASS. 전체 CI·독립 2리뷰·배포는 대기다.
- ADR-013의 연속 24시간 네 번째 시작 당김 한계를 15분에서 45분으로 바로잡았다.

## 2026-10-23 — 유가 저장·공개 분리 (검증 중)

원본의 원자적 저장을 유지하고 통계 point를 세대별로 준비한 뒤 짧은 원천 잠금으로 공개한다.
중복/역전/실패·실측과 두 리뷰·live UI·배포는 아직 진행 중이다.
[설계와 수용 기준](architecture/fuel-publication-concurrency.md).



## 2026-10-23 유가 수집 상한·진행 로그·참조 export 유예 (PR 진행 중)

`fix/fuel-timeout-and-export-grace`: 유가 수집 상한 12,600초, 단계별 진행 로그(python-opinet-api 재핀),
참조 export는 마지막 성공이 stale 기준 안이면 실패 뒤에도 200(`last_attempt_failed`). ADR-013 개정.
배포는 하지 않았다 — 다음 odroid 배포에서 함께 나간다. 상세는 journal 같은 날.

## 2026-10-21 유가 통계 (PR #101)

PR #101은 main `8639826`으로 머지했다. 수집 완료 사전집계, bbox 전체 통계,
`/fuel/statistics`를 제공한다. [분석 기준/초기화](fuel-statistics.md).
WSL/Docker backend 각각940 PASS·14 조건부 SKIP, admin 각각225 PASS, production build,
PostgreSQL 집중4 PASS, 격리 UI5와 실제 로컬 PG/API/BFF/로그인 UI1 PASS다.
최종 CI 6개 SUCCESS와 James/Popper 독립 재리뷰(추가 P0/P1/P2 없음)를 확인했다.
Odroid backend·admin 배포와 현재 가격 초기화·원본 대조를 완료했다. 공개 HTTPS 실제 UI1 PASS
(로그인·6범주·390/1440px·VWorld 확대2회·키보드 이동)다. 내부 통계 중앙값121~759ms,
지도392~816ms이며 공개 HTTPS는약1.2~1.7초로 고부하 지연을 별도로 기록했다.
[운영 근거/제한](reports/2026-10-21-fuel-statistics-live.md). 7일 추이는 최초 발행부터 누적하고,
EX 원본184원 이상값은 임의 보정하지 않는다. 후속 문서 PR #102는 사용자 지시대로 CI를 생략한다.

## 2026-10-21 회수 sensor tick 예산·정체 경보 (PR #100 머지·배포 대기)

`feat/recovery-sensor-budget-stall`: Common pin `e746e4b8`, `forest_worker_recovery`에 tick 예산 45초·
프로세스 내 keyset 위치·정체 경보(`forest_worker_recovery.stalled`)·5분 수집 신선도 판정, PostgreSQL
서버 `statement_timeout`(수집 60초·API 120초·회수 5초). PR #100은 main `1b0d719`에 머지되었다. 다음은 유가 통계와 함께 odroid
재배포(codex). 재배포 Compose에는 `/opt/kor-travel-odroid/forest/forest.override.yml`를 반드시
포함한다(code-server gRPC 12306). 상세는 journal 2026-10-21 항목.


## 2026-10-20 KRIC 역 코드·이름 매핑 (진행 중)

`codex/rail-station-code-mapping`에서 KRIC 자료실 역 코드와 위치 파일을 번호·역명으로
보수적으로 연결하고, 전체 코드/이름과 자동·수동 연결을 DB JSONB로 저장한다. 관리자
`/rail/mapping`에서 미연결 역 검색, 수동 연결/해제, JSON 내보내기를 제공한다. 표본 1,108개 중
자동 연결 923개, 미연결 185개 기준을 만들었다. backend API, Alembic 0027, BFF, UI와 집중
테스트를 구현 중이다. 다음은 WSL backend/frontend 테스트, OpenAPI/docs 갱신, 전체 테스트,
Draft PR, CI와 독립 적대 리뷰 2명, live UI E2E 순이다. 제품 변경은 아직 merge/deploy하지 않았다.


## 2026-10-20 Odroid Dagster override 누락 복구

Forest release `rel-5916b0a8` 배포에서 공식 Compose 호출에
`/opt/kor-travel-odroid/forest/forest.override.yml`가 빠져 code-server가
기본 14005로 뜨고 Manager workspace가 `kor-travel-forest` location을 불러오지
못했다. 포트 전용 tracked overlay를 추가하고 archive·stage·NVMe 원자 설치·최종 Compose
command/healthcheck 12306 효과 검사를 배포 도구에 넣었다. 기존 앱 release의 override에는
오래된 `codex-local` image pin이 있어 재사용하지 않았다.

운영은 release SHA `5916b0a8bde7057dd108680345051131cfe29dc3`를 유지해 code-server만
12306으로 복구했다. Dagster location은 `RepositoryLocation`으로 로드되고 12 schedules와
5 sensors가 모두 `RUNNING`이다. 집중 WSL 검증은 57 PASS, Ruff·shell syntax도 통과했다.
Draft PR, CI, 독립 적대 리뷰 2건, 공개 UI 확인, 공식 merged-release 배포가 남아 있다.
복구 중 stale override로 `latest` migrate가 실패한 기록이 있으나 DB migration은 재실행하지
않았고, 현재 app `/health` release SHA와 DB schema는 그대로다. 상세는 다음 journal 항목을 따른다.


## 2026-10-19 Forest 교통/유가 지도 분리

`codex/forest-map-viewport-20261019`에서 `/map`은 교통 6종만, `/fuel`은 주유소·유가만 조회하도록 분리했다. Map Feature 구조의 필터 툴바·지도/목록 탭·viewport 정보를 반영했다. API는 bbox·zoom 일괄 요청, debounce/양자화, 20초·8개 응답 캐시, 저배율 서버 셀 요약, 좌표/돌발 인덱스 migration 0026을 사용한다.

검증은 backend 891 PASS/10 SKIP(lock 정합 venv), frontend unit 215 PASS, map-combobox Chromium E2E 21/21, production build, OpenAPI check, Ruff F 검사 PASS다. 독립 API/UI 적대 리뷰 2건 반영 완료. E2E는 로컬 UI/mock API 기준이며 아직 운영 배포/live E2E가 아니다. Draft PR #94가 열려 있으며 CI 결과 확인이 다음 단계다.


## 2026-10-19 M6 은퇴 후 다음 작업

T-TRN-03b는 소스6개 삭제 및 참조 정리로 완료했다. 현재 공식 배포 도구·비밀 보존
exclude는 유지하며 운영 서비스를 재배포하지 않는다. 다음은 T-TRN-05의 실제 Opinet
계측과5role memory==memswap 정책 수용이다. daemon OFF는 유지한다.


## 2026-10-19 T-TRN-05 진행

5역할 memory==memswap 합계4032MiB 후보를 준비한다. 실제 cap 적용 후 CS native fuel1회 수용이 남았다.
[검증 순서](reviews/2026-10-19-runtime-memory.md)를 따른다. daemon OFF를 유지한다.


## 2026-10-19 현재 Track2 다음 작업

PR90은 cbbfb840으로 머지되었고 gateway 전환·실제 Map GET15·UI34를 통과했다.
PR91은 문서 전용으로 T-TRN-02/03a/04를 현재 운영 근거와 정렬한다. ADR014 accepted는
역사적 최초 load-error 증거를 회수했다는 뜻이 아니며 현재 정상 location·중복 실행 없음과
실제 소비자 수용에 근거한다. 다음은 M6 자산 은퇴(03b)와 실 Opinet 계측 후5role
memory==memswap 수용(05)이다. daemon OFF를 유지하며 아래 과거 상태는 당시 기록이다.


## 2026-10-19 PR90 운영 배포 계약 수용

포트12302/12303·NVMe staging·단일 project와 소비자 제한 export를 정본화했다.
최종2c9553c CI6SUCCESS/live2SKIP, backend 전체899PASS/2SKIP 두 실행과
WSL/Docker 관련38PASS씩을 확인했다. 앞선 전체각890PASS/10SKIP/1정책실패는 보존한다.
gateway만 실제 교체하고 옛 컨테이너를 보존했다. 실제 Map 소비자 GET200/15공항,
배포 후 UI34/34 PASS·daemon OFF·다른 역할 불변을 확인했다.
[검증과 실패 이력](reviews/2026-10-19-track2-runtime-contract.md)을 따른다.
ADR014·legacy6개 은퇴·5role 메모리/Opinet 수용은 후속이다.

## 2026-10-18 유가 저장 메모리 축소 후보

주유소 임시 원본 버퍼를 가격 생성 전에 해제하고 배치를 지연 생성한다.
로컬 합성11885곳/59425가격 저장 RSS 중앙값173920→165556KiB이며 원본·DB digest와
rollback 재시도를 검증했다. 전체 job·DB 서버 메모리 개선은 미입증이다.
WSL/Docker 전체 각각852 PASS/10 SKIP, PostgreSQL 집중11 PASS/1 SKIP를 확인했다.
ARM 합성11885곳/59425가격 초기 저장의 3쌍도 PASS했다. RSS 중앙값171520→163072KiB
(-4.93%), worker cgroup peak164491264→154791936bytes(-5.90%)다.
앱+전용 PG CPU90.986→90.562초(-0.47%), wall153.867→153.285초로 속도 개선은 주장하지 않는다.
제품 a0b789df CI6개 SUCCESS, ARM64 native 이미지의 설치 소스37파일 검증 및
API/CS 운영 배포가 완료됐다. 배포 후 WSL Chromium1243 UI34/34 PASS이며 daemon OFF다.
[배포·UI 증거](audits/2026-10-19-fuel-memory-deployment.json)를 따른다.
[검증 범위와 남은 게이트](reviews/2026-10-18-fuel-store-memory.md)를 따른다.


## 2026-10-18 수집 공항 조회 비용 개선 후보

최신 main f3be717에서 공항 조회를 저장 호출별로 재사용했다. 신규/기존 공항,
중복 관측 메타데이터 정정과 실패 rollback 뒤 재호출을 검증한다.
[실측 및 한계](architecture/performance.md#공항-주차-수집의-반복-조회-감소-2026-10-18)를 참고한다.
집중 Python23 PASS(snapshot savepoint 충돌 후 같은 공항 재사용 포함).
Odroid ARM 격리 실측은 기준·후보 각3회 PASS: helper CPU 중앙값15.2357→7.7411초,
SELECT1000→3/UPDATE1000 유지, RSS는 사실상 동일하다. 운영 job 전체 감소율이 아니다.
[실측 이력과 아직 남은 검증](reviews/2026-10-18-collector-airport-cpu.md)을 따른다.
최초 전체 Python 실행은 종료 요약 없이 중단되어 NOT_COMPLETED 이력으로 보존한다.
root 재실행은846 PASS/10 SKIP/6 warnings,1846.29초,exit0이며 ARM 집중23 PASS(12.37초)다.
제품 e487ca16 CI는6 SUCCESS/live2 SKIPPED다. SKIP를 live 통과로 취급하지 않는다.
API/CS 운영 전환 attempt297a1d36은 PASS, 배포 후 공개 UI34/34 PASS(WSL Chromium1243)다.
WSL Docker 전체2차는 e487 소스605개를 고정해839 PASS/7 FAIL/10 SKIP로 완주했다.
1GiB 임시FS가2GiB 여유 공간 검사를 충족하지 못한7실패는 충분한 공간의 소유
임시FS로 바꾼 관련 모듈52 PASS에서 모두 해소했다. 단일 전체 PASS로 합산하지 않는다.
James/Popper의 독립 소스·최종 검증 리뷰는 미해소 P0/P1/P2 0건이며,
실패군 전체 재검증으로 수용했다. 이 기록을 PR #88에 포함한다.
다음 작업은 전체 수집 경로의 CPU·메모리 실측과 병목 개선이다.
전체 수집 RSS·idle 개선은 아직 증명하지 않았다. daemon OFF다.


## 2026-10-18 주소 갱신 운영 배포·UI 수용 진행

#86 source2c9b416c/네 역할 배포와 migration0025, 실제 VWorld 단일 대상 및 원천 5표 보존을 확인했다.
Dagster 링크 origin 수정·관리자 단독 교체 후 최종 UI34/34와 주소 UI10/10이 통과했다. 시험용 실행은 취소했고 기존 큐 3개는 보존했다.
[운영 결과와 남은 검증](reviews/2026-10-18-address-live-deployment.md)을 따른다. Daemon OFF를 유지한다.


## 2026-10-18 주소 갱신 최종 소스 검증

최신 Common pin은 89291f36d731ab906161b96757522e1cd833b4ef다.
[최종 리뷰·검증 범위](reviews/2026-10-18-native-address-final.md)에 두 독립 PASS와
집중23개·Docker23개·실제 native 연동 UI17개 및 지연 재시도1개 통과를 정리했다.
아래 이전 날짜의 a68·보류 판정은 당시 이력이며 최신 상태는 이 항목을 따른다.
최종 CI 6 SUCCESS·조건부 live 2 SKIP를 확인했다. 운영 배포·Track1/2 수용은 후속이다. Daemon OFF를 유지한다.

## 2026-10-18 영속 예약의 잠금 연결 장애 보강

현재 Common pin은 a68d0495acc38906c31b95b1d0db163bd8f96f5b다.
동일 요청 ID와 NOT_STARTED 제출 복구를 유지하며, PostgreSQL 잠금 연결이 끊긴 뒤
늦은 제출이 STARTED를 QUEUED로 되돌리지 않도록 native run 저장도 같은 연결에 묶는다.
이전 23e4775의 동시 제출 문제와 2704830의 잠금 연결 소실 반례는 이력으로 보존한다.
새 pin에서 실제 native 지연 요청·재시도 시험은 앱별 1건 통과했다. 전체 Python·UI
회귀와 두 독립 최종 리뷰는 진행 중이며, 이 기록은 운영 수용 완료가 아니다.
공용 webserver를 먼저 배포하고 소비자 Admin을 갱신한다. Daemon OFF를 유지한다.


## 2026-10-18 주소 확인 시각 공통 후속

[r2 원문과 판정](reviews/2026-10-18-address-refresh-r2.md): A SOURCE PASS, B REQUEST_CHANGES다.
원 legacy admission P2는 CLOSED지만 현재 원천에서 제외한 결과의 정상 확인 시각이 남는 새
T86-B-P2-02가 발견됐다. 공통 엔진에서 반례5개를 재현한 Common40의 522525a로 pin을 갱신하고,
Forest legacy-only 결과의 확인 시각 반례1 FAIL을 추가했다. 새 CI·두 독립 재검토로
consumer closure를 확인한다. 운영·수집기 CPU/RSS 완료로 표시하지 않으며 Daemon OFF다.

## 2026-10-18 주소 갱신 구현·로컬 검증

VWorld 우선·Kakao fallback, 위치별 달력 6개월 자동 갱신과 Admin 수동 실행을 구현했다. 두 앱은 같은 Common Python 엔진을 고정 commit으로 사용한다. [설계·설정 및 검증 범위](reverse-address-refresh.md)를 참조한다. 원천 주소·좌표는 보존한다.

로컬 실브라우저 최종 재검증은 앱별 13개(합계 26개) 통과했고 실제 인증·상태 API·Dagster 큐 예약·중복 차단·모바일/키보드·오류 복구를 포함한다. 제공자는 주입 fixture다. Python 전체 검증은 Common 509개, Weather 658개, Forest 838개 통과·환경 조건 10개 skip이다. Draft PR과 독립 리뷰를 진행하며 운영 migration·실제 제공자 실호출·배포·운영 UI 수용은 미실행이다. Daemon은 중지 상태를 유지한다.

2026-10-18 추가 리뷰: James r1 SOURCE PASS/P3 문구1, Popper r1 REQUEST_CHANGES/P2 legacy 항구 좌표 admission1.
기준 f8e5dd06f8bfe478fdb57785e70b2304958333ad에서 두 원문을 확정한 뒤 기존 지도와 같은 제외 조건을 적용했다.
작성자 SQLite 2 FAIL→PASS, 주소/health 집중21 PASS 및 소유 PostgreSQL17 실제 모델·공통엔진에서
legacy 제외·NULL/수동 좌표 유지·이전 파생 결과 숨김·원천 불변을 확인했다. 수정 후 최종 CI/두 리뷰는 별도다.
[최초 리뷰 원문](reviews/2026-10-18-address-refresh-r1.md)을 보존한다.

사용자 작업 순서: Track1·2 관련 작업을 먼저 모두 완료하고, 그 뒤 Forest·Weather 수집기의 CPU·메모리를
같은 workload에서 실측해 개선한다. 이 주소 기능 검증을 수집기 최적화나 Track1·2 전체 수용으로 대신하지 않는다.
Daemon OFF는 계속 유지한다.

> **2026-10-17 최신 main 감사:** PR84 MERGED d1593ecc(11:03:25 UTC), PR84 CI6 SUCCESS/live2 SKIP·main CI SUCCESS. root의11:58:07 UTC 조회는77/16·14healthy2noHC·daemon OFF이며 native sourceGit06d025a와 main tree는 같다. RELEASE_SHA40f6349는 낡은 metadata이고 기존 ac57 native 파일 검증과 별개다. label만으로 미배포/최신을 판정하지 않는다. [남은 작업·우선순위·실측 한계](audits/2026-10-17-remaining-work.md)가 최신 요약이다.

> **다음 한 작업:** 코드 중복 구현 대신 T01/02/04의 공식 ARM/browser·새 bundle 수용과 T05 메모리 제한 source 계획을 준비한다. 수집 부하 CPU/RSS·provider 완주/복구는 사용자 재개 승인 후에만 검증한다. OPEN81/38/31은 옛 HEAD/중복 구현 여부를 재정산할 대상이며 무검토 머지하지 않는다. T03 정책 문서와 legacy M 삭제는 별개이며 전체 전환 수용 전 M을 보존한다.


> 2026-10-17 PR84 이번 범위 수용 완료: 제품 af8a source CI6 SUCCESS/live2 SKIP·A/C 독립 리뷰·WSL95 PASS·로컬 Docker95 PASS/0 SKIP. root는 tracked source만 전진(.git/backups/추가 파일 보존), 중앙 env와 동일한 .env.prod0600/UID1001, 공식 Manager530 제품의 실제 CLI 진입점 및 승인0/비로컬2/env없음2 효과 검사를 확인했다. Manager530 PR은 아직 미머지다. 기존34 live UI는 새 namespace r3 34 PASS(10:32:03–31 UTC), 전후 native 동일·77/16·보호 파일11·daemon OFF 유지. r1/r2 각31P3F와 최초 CLI 부재 실패는 보존했다. 자세한 정산은 journal 같은 날짜.

> 다음 범위: 실제 runtime build/recreate0이므로 전체 ARM 빌드·새 env로 만든 bundle 검증·첫 full cutover는 NOT_RUN이다. T-TRN-01/02 전체 task는 unchecked, T-TRN-03 이후와 ADR014 accepted는 미정산이다. 아래 예전 대기/NOT_RUN 문장은 당시 이력이며 최신 이번 범위 판단은 이 머리말을 따른다. Manager530 머지/별도 UI 수용 및 전체 전환 게이트는 후속이며 daemon을 자동 복구하지 않는다.

> PR84 보완: 구 env3개 exact exclude 보존 P2를 실제 임시 rsync 1RED→전체95PASS로 수정했다. 구 runtime fallback은 없으며 원 결과/백업을 보존한다. 독립 closure·CI·운영 수용 대기다.

> 2026-10-17 PR84 source: prod 이름3script/필수 --host/Manager530 addr 효과/.env.prod 정렬. 신규·기존 배포 순수계약94PASS/Ruff·Bash·diff PASS. Manager530 미머지·미설치 의존, 전체suite/Docker/live/실제env개명은 NOT_RUN. 독립2리뷰·CI 뒤 root 수용이 남아 있다.

> 2026-10-17 T-TRN-01 착수: 필수 --host/Manager530 addr 효과 검증/.env.prod 명명 정합을 별도 feature에서 구현한다. 운영 변경0이며 Manager530 머지·CI·독립 리뷰·실제 적용은 후속이다.

> 2026-10-17 PR83 후속: 제품2a6e9ba는 FE/admin Compose Test3곳만 core HTTP로 보강했다. 로컬 Node37+기존 health17 PASS/Ruff·syntax PASS. runtime imageac57과 deployment config2a6 분리. 전체 backend/DB/Docker/운영 재실행0; 최종 CI·독립2리뷰·native strict probe/live/CPU는 후속이다. [계약](runbooks/health-cpu-bytecode.md#feadmin-core-http-점검-2026-10-17).

> 2026-10-16 PR83: runtime d797은 PR82를 보존한 점검 CPU 개선이며 A/C SOURCE_PASS OPEN0다. host754P10S/집중49P1S, Docker745P13S7F와 용량조건만 보정한 동일image7P를 [정산·실패 이력](reviews/2026-10-16-health-bytecode-closure.md)에 구분했다. exactd797 CI6SUCCESS/live2SKIPPED. 다음은 ARM/운영 cold HC·live/CPU gate이며 배포 완료가 아니다.


## 현재 상태

- **2026-10-16 PR82 /health seeded EXISTS 소스 검증 완료.** COUNT만 존재 조회로 바꿔 DTO/DB장애/readiness를 보존한다. OLD3RED→focused4PASS, 로컬 전체738 PASS·10 SKIP, PostgreSQL CI746 PASS·2 SKIP, 격리Docker 신규4 PASS·독립 A/C SOURCE_PASS OPEN0. runtime bde6120 불변/이후 docs-only이며 증거 head CI를 별도 추적한다. 운영 적용·실제 CPU 개선은 NOT_RUN, PR81/Common pin/HC주기와 분리한다. [검증 범위·원문](reviews/2026-10-16-health-presence.md).

- **2026-10-16 두 Node core HTTP healthcheck 후보.** wget의302/noLocation거짓양성을확정해폐기하고 두운영UI의동일coreGET/strict2xx/4초전체요청timer로보강한다. redirect는failclosed, 원URL/주기/5초Docker상한보존. exact실제각1회CPU0.535/0.558초·CLI1.91/2.46초exit0(비통제표본). 다음은최종소스계약/새ARM/CI/독립2리뷰이며서비스변경0. [검증 경계](reviews/2026-10-16-node-healthcheck.md).

- **2026-10-16 Forest81 backend lock 빌드 보강 중.** Docker의 pip 설치가 lock을 소비하지 않아 base provider commit과 registry 버전이 달랐다. 실제 Dockerfile을 uv0.11.21·새 전용환경의 locked dev 설치로 바꾼다. 새 빈 native 환경104개/Common7파일 parity와 KREX WAF·cadence·retry28 PASS, lock drift 사전거절을 확인했다. 실제9c ARM의 uv캐시413266264B를 확인해 원no-cache footprint도 복구한다. 9c 증거는 보존하며 새HEAD image를 별도 고정한다. 다음은 새HEAD의 ARM/Python3.12 설치 parity·산출물·CI·두 독립 delta 리뷰다. 기존f42b Docker757/13/1 및 제품086 native759 결과는 보존하며 merge/deploy는 하지 않는다.

- **2026-10-15 공항·고속도로 phase 분산 후보 구현 중.** Common Python41b pin/lock과 공항phase1·고속도로phase3을 적용해 예약 총량288회/일·5분 간격을 보존한다. OLD 달력3 FAIL/계약10 PASS, NEW 최초 표적25 PASS. 제품086에서 native 전체759 PASS·10 SKIP, 후속 retry14 PASS와 lock/OpenAPI 확인을 마쳤다. 최종HEAD CI·Docker·frontend·2인 독립 리뷰는 별도 후속이다. 다음은 결과 고정·초안 PR·독립 적대 리뷰이며 배포/merge는 하지 않는다. [검증 기록](reviews/2026-10-15-forest-cadence-common.md).

- **2026-10-15 적대 리뷰 A-P2-01 보강.** 긴 단일 오류 토큰의 clipping을 Common 상세 본문 클래스 재사용으로 수정했다. 로컬 Chromium375/1440px OLD RED→NEW GREEN을 확인했다. 다음은 후속 커밋의 독립 재리뷰·CI·live UI이며 운영 완료로 표시하지 않는다. [검증 기록](reviews/2026-10-15-forest-dagster-on-demand-detail.md).

- **2026-10-15 Dagster 실패 상세 선택 조회 구현.** main38eafb1에서 시작했고 초기 fanout OLD4회→NEW1회 회귀를 확인했다. 기존15초/20page/2000자·진행 중1000건을 보존한다. 관리자 frontend202·type/lint/build PASS. 다음은 Draft PR·CI·독립 적대 리뷰2인·Docker2차와 운영 live UI이며 아직 완료로 표시하지 않는다. [검증 기록](reviews/2026-10-15-forest-dagster-on-demand-detail.md).

- **2026-10-15 공통 Dagster UI dev.6 적용 중.** 운영 검색 입력 부재를 재현했다. Geo와 동일한 vendor 의존성으로 올리고 인증·조회 계약을 유지한다. 로컬/CI·2인 리뷰·운영 live UI는 아직 NOT_RUN. 다음 작업은 검증 및 관리자 UI만 재빌드·배포다. [검증 기록](reviews/2026-10-15-common-dagster-ui.md).

- **2026-10-14 T-TRN-02 부분 구현 중.** 공개 Dagster URL의 Compose/Docker 빌드 전달과 계약 회귀를 구현했다. 기존 env 파일명은 유지하고 Manager 계약·최소 배포 인수 뒤 후속 호스트 변경과 운영 live UI를 진행한다. native 전체 backend 732 PASS·10 SKIP, 최종 계약 11 PASS·UI Docker 빌드 PASS·두 소스 리뷰 OPEN 0. 다음 작업은 최소 배포 인수 뒤 운영 링크·live E2E/UI·backend Docker gate다. journal 같은 날짜.

- **2026-10-13 `docs/adr-014-odroid-host-move` 작성 중(커밋 전), 문서만.** 교차 저장소 Track 2(geo·weather·forest를
  odroid `192.168.1.13`으로)의 forest 몫: `docs/adr/014-odroid-host-and-deploy-host-flag.md`(proposed, 미구현),
  README 인덱스(다음 015), `docs/runbooks/deployment.md` "odroid 배포 계획(ADR-014)" 절, `shared-db-dagster.md`·
  `current-state.md`·`README.md` 계획 단락, `docs/tasks.md` T-046(T-TRN-01~05). journal 같은 날.
  **다음 한 작업:** 파일 목록이 docs(+README.md)뿐임을 `git status --short`로 확인 → 커밋·푸시 → PR → doc-only 즉시 머지 →
  T-046은 T-TRN-02/03a/05(소유자 확인 뒤 즉시)와 T-TRN-01(Manager T-MGR-01a `ktdctl targets validate --json` 머지 뒤); T-TRN-03a
  (금지 문구 교체, 문서만)는 소유자 §14-2 결정 직후·odroid 배포 전, T-TRN-03b(legacy 자산 M 삭제)·04는 게이트 초록 뒤. 1차 리뷰
  (2명, 21건) 전부 반영 — 핵심은 Opinet fallback 토글이 `FOREST_COLLECTION_ENABLED`가 아니라 `OPINET_BROWSER_ENABLED`라는 정정
  (journal ⑦). 2차 리뷰(2명, 17건) 반영 — 핵심 둘: `targets validate --json`의 `host`는 주소가 아니라 **hosts 키**라 효과 검사를
  `hosts.<k>.addr == addr`로 고치고 Manager T-MGR-01a에 그 필드를 요구(교차 저장소 계약); `.env.prod`는 root 0600이 아니라
  **digitie 0600**(배포 기제가 digitie로 돈다 — 설계 §7.5·§11.3 이탈, 열린 결정 A). 3차 리뷰(2명, 18건) 반영 17·기각 1 — 핵심 셋:
  원격 스크립트의 plane 합류 가드(`remote.sh:222-226`) 때문에 **odroid `ensure dagster`를 4a 끝(배포 전)으로**(결정 10); 5단계는
  **HAProxy 선전환 → n150 `compose stop backend frontend` → Map export 게이트**(결정 8); forest compose 메모리·swap 한도
  **T-TRN-05** 신설(결정 11). 그 밖에 호스트별 비밀 2쌍·DHCP 전제·NTP 게이트 결박·해상 주기·M 분류 정정(journal 3차 항목).
  열린 소유자 결정(Manager ADR-58 "열린 결정" — 번호는 설계 §14): 2 legacy 폐기 범위, 4 odroid plane 공개 host 이름, 7 백업 대상,
  12 이전 순서, 13 수집 공백 수용, **20 odroid IP 고정(DHCP 예약 — `.13` 리터럴 전부의 전제)**, 26 compose major, 28 방화벽 정책;
  추가로 ADR-014의 설계 이탈 확인 — Dagster 링크 변수 `NEXT_PUBLIC_FOREST_DAGSTER_URL` build arg, `.env.prod` digitie 0600(열린
  결정 A), 수용 기반 bats → pytest, 4a `ensure dagster` 선행, HAProxy 선전환, T-TRN-05 한도 값(설계 §3.2 그대로).
  **Manager 쪽에 전할 것**: `targets validate --json`에 `hosts.<키>.addr` 포함 + `targets.<id>.host`는 default target도 resolve된 키
  (`docs/docker-management.md` 초안 갱신); `prod-deployment.md` §9.2 ②에 forest는 odroid `ensure dagster`가 `ensure <target>`보다
  앞(결정 10), ④는 forest에 한해 HAProxy 선전환(결정 8); §9.5 SMB 게이트 행에서 forest `.env.prod` 제외(열린 결정 A 승인 시).

- **2026-10-13 `docs/t045-geo-release-no-impact` — #76으로 머지됨(`eb40e3b`).** T-045 문서만(`docs/` 4개 파일, journal 같은
  날; 근거는 `docs/architecture/data-model.md` "주소·행정구역 값의 출처" 절). **ADR-014 예약 정정**: 그 PR이 적은 "geo 릴리스
  대응 후속용 예약"은 소유자의 교차 저장소 번호 고정(Track 2 = forest ADR-014)으로 대체됐다 — Track 1의 forest 몫은 ADR
  없이 T-045로 끝났고, geo 릴리스 대응에 ADR이 필요해지면 다음 번호를 쓴다.
  **다음 한 작업:** `tasks-done.md` T-045 항목에 PR 번호 #76·머지 SHA `eb40e3b` 기입(이 PR에서는 하지 않았다 — T-045 항목의
  "머지 뒤 기입" 규칙대로 별도 doc PR 또는 다음 doc PR에 묶는다).

- **2026-10-12 `perf/fuel-store-batched` — #75로 머지됨(`2b7b6bc`, 2026-10-13 확인), 배포 여부 미확인.** 유가 저장을 집합 upsert로 바꿨다(DB 호출 약 14만 → 59,
  의미 동등성은 옛 구현 오라클 비교, journal 같은 날). python-opinet-api는 PR #21 머지 커밋 `4654310`에 핀.
  **다음 한 작업:** 배포 → 첫 유가 run의 저장 단계
  (`collected_at`→종료) 시간과 지역 검색 실패 문구(`region=…:attempt=N`) 확인.

- **2026-10-12 `fix/fuel-failure-cause-and-place-deferral` 푸시, PR 미생성·미배포.** 유가 FAILURE 5/25의 원인을 규명했다
  (상류 Opinet 검색 시간 초과 3, 저장 단계 asyncpg 시간 초과 2 — journal 같은 날). 저장 단계 일시적 DB 오류에 저장만 한 번 재시도,
  메시지 없는 예외에 발생 위치, highway/fuel Failure 설명에 가린 원인. 장소 좌표 job 2개와 maritime 기항지 조회는 유예만이면 성공.
  **다음 한 작업:** 리뷰 → PR → CI → 머지 → 배포 → 다음 유가 실패의 Dagster 설명에 원인이 보이는지, place/kakao job이 유예일에
  SUCCESS + metadata인지 확인.

- **2026-10-10 `fix/dagster-highway-runid-krex-block` 푸시, PR 미생성·미배포.** highway job 실패를 가리던
  `KeyError: 'run_id'`(실제 키 `collection_run_id`), data.ex.co.kr WAF의 라이브러리 기본 UA 차단(2026-10-08~,
  python-krex-api #17 핀으로 기본 UA), 좌표 보강의 오류 없는 유예가 bus_reference job을 매일 실패로 만들던 것을 고쳤다
  (journal 같은 날). krex 핀은 PR #17 머지 커밋 `1a37a01`. **다음 한 작업:** 리뷰 뒤 PR → CI → 머지 → 배포 → highway·휴게소 유가 run이 성공하는지,
  bus_reference가 유예 metadata로 성공하는지 확인. weather `krex_restarea_sync`도 같은 차단이다(같은 라이브러리 핀 갱신으로 풀린다).

- **2026-10-09 `feat/admin-map-maplibre-vworld-react` 푸시, PR 미생성·미배포.** 소유자 결정에 따라 교통 지도 엔진을
  `digitie/maplibre-vworld-react`(vendor tarball + submodule `fb75475`)로 되돌리고 #70/#71의 Map 마커 겉모양은 유지했다.
  #70 운영 화면의 타일 오류 안내 원인(제공 영역 밖 `200/XML` 타일을 직접 디코드, 한 번 뜨면 안 거둠)과 검증은 journal
  같은 날. **다음 한 작업:** 리뷰 뒤 PR → CI → 머지 → forest-admin 재build·배포 → 운영 `/map`에서 섬·항구 묶음을
  펼쳐 바다 위로 확대해도 안내가 뜨지 않는지 확인.

- **2026-10-08 `feat/mapview-map-look` 푸시, PR 미생성·미배포.** 교통 지도(forest-admin)를 Map 지도와 같은
  마커·VWorld 배경지도·컨트롤로 바꿨다(journal 같은 날). **다음 한 작업:** 리뷰 뒤 PR → CI → 머지 →
  forest-admin 재build·배포(키는 이미 `.env.server14`에 있다) → 운영 `/map`에서 VWorld 타일·마커 확인.

- **2026-10-04 T-044 코드·리뷰·live 검증 완료**: 최신 main `e00e634`에서 구현한 runtime
  `027a9ca`를 James/Popper가 각각 PASS했다. 기존 P1 두 건·P2 두 건은 CLOSED다.
  Weather `8ed94e7`·common Python `430a9e9`·공통 UI dev.2를 채택했다.
  WSL 전체 653 passed·9 skipped, 두 PostgreSQL CI 각 661 passed·1 skipped,
  격리 PostgreSQL 복구 35, 관리자 149/type/build·Docker, 공개 130/type/build·Docker PASS.
  migration roundtrip·최신 live UI·두 원문은 [최종 판정](reviews/2026-10-04-forest-dagster-common-closure.md)에 있다.
  Common PR #25는 `589a01e`로 merge됐다. 최종 문서 CI·격리 Docker 전체 재실행 뒤 PR #67을 merge한다.
  원본 `.pytest-tmp-7949477`과 common T-301 변경을 보존한다. 운영 shared 설정·worker kill/RSS는 미실행이다.
  다음 작업: PR #67의 최종 merge gate 확인. 이후 운영 확산은 [복구 절차](runbooks/dagster-recovery.md)를 따른다.

- **2026-10-02 공용 Dagster 제어 평면 합류 준비(브랜치 `feat/shared-dagster-plane`, 미배포).** code-server만
  남기고 옛 webserver·daemon·gateway를 `legacy-dagster`로 내렸고, 운영 UI는 공용 webserver에 location 범위의
  이름 붙은 query만 보낸다. 짝 Manager 브랜치 `feat/forest-shared-dagster`(prep·flip). 전환 순서는
  `docs/architecture/shared-db-dagster.md` "공용 Dagster 제어 평면".
  **다음 한 작업:** 리뷰 뒤 두 저장소 PR 머지 → `.env.server14`에 공용 비밀번호 → prepare → Manager 설치·
  `dagster-shared-cutover.sh forest forward` → 일반 배포 → 운영 UI 배포.

- **2026-10-02 `feat/map-service-exports`(ADR-013) 푸시, PR 미생성(`fix/fuel-latest-prices-incremental` 위에 쌓임).**
  Map 이관용 내부 export와 휴게소 수집기. 배포 때 n150 `.env.server14`에 `FOREST_SERVICE_EXPORT_TOKEN`(Map의
  `KOR_TRAVEL_MAP_KOR_TRAVEL_FOREST_SERVICE_TOKEN`과 같은 값)과 `REST_AREA_COLLECTION_ENABLED=true`를 넣는다(Manager
  `docs/docker-management.md` §7.3). 후속: 관리자 UI의 옛 `fuel_latest_prices` 읽기 모델 경고 코드 정리.
- **2026-10-02 `fix/fuel-latest-prices-incremental` 푸시, PR 미생성.** 최신 유가 MV가 60초 timeout으로
  영구 stale이던 문제를 `0022` 증분 테이블로 고쳤다(journal 같은 날). 배포는 migration 1회 backfill(약 60초)
  뒤 다음 유가 수집부터 정상 갱신. Map 이관(`feat/map-service-exports`)이 이 브랜치 위에 쌓인다.
- **2026-10-02 보안 hotfix `hotfix/public-backup-exposure`(ADR-012) 푸시, PR 미생성.** 공개로 열려 있던
  `/v1/admin/backups*`를 관리자 토큰(`x-forest-admin-token`)으로 닫고 공개 웹의 백업 UI·프록시 경로를
  제거했다. n150에는 소유자가 건 iptables 임시 차단(14001 비-loopback DROP, loopback 백업 경로 REJECT)이
  남아 있다. **다음 한 작업:** 소유자가 배포한 뒤 `pr-api.../v1/admin/backups`와
  `pr.../api/backend/v1/admin/backups`가 404인지 확인하고 iptables 임시 차단을 푼다. 14001 `0.0.0.0` 바인딩·
  `pr-api` 유지 여부는 journal 2026-10-02 권고를 따라 결정한다.

- **2026-10-02 `chore/retire-airport-parking-radar-names`(ADR-011) 푸시, PR 미생성.** 옛 서비스 이름
  정리. 머지 뒤 배포는 deployment.md "백엔드 내부 식별자 개명 배포 (ADR-011)"를 따른다(배포 직후
  n150 백업 dump 이름 변경). Manager `docs/forest-dump-prefix`도 같이 머지한다.
- **2026-10-02 PR #59 최종 운영 검증 중.** 후보 `7949477`의 WSL 백엔드
  491건 통과/23건 제외, 프론트 94건과 빌드, GitHub 백엔드/프론트/관리자 CI,
  n150 격리 Docker 백엔드 491건 통과/23건 제외·프론트 96건이 통과했다.
  James/Popper의 독립 재리뷰에서 남은 P0/P1은 없다. n150 메인 서비스를 같은 SHA로
  배포했고 30일 전체 이력은 공개 HTTPS 완전 본문 5회 1.13~1.57초,
  브라우저 2.0초였다. 메인 live E2E는 최종 재실행 19/19건 통과했다.
  통합 통계의 미적중 요청이 일시적으로 프록시 10초 제한에 걸린 사례는
  이력 변경과 별개인 후속 성능 작업으로 `docs/tasks.md`에 남긴다.
  관리자 전용 서비스도 같은 SHA로 배포했고 운영 HTTPS 브라우저 테스트는
  457건 통과·의도적 2건 제외(실제 Kakao 재적재/운영 좌표 쓰기)였다.
  단일 브라우저 10회 반복은 10/10건 3초 이내였으나, 관리자 E2E 직후
  공개 호출 2/5건과 동시 8 worker 부하 시험 8/10건은 3초를 초과했다.
  단일 조회 목표와 동시 대량 다운로드 한계를 구분해 후속 작업으로 남겼다.
  **다음 한 작업:** 검증 기록을 커밋·푸시하고 최종 CI와 운영 SHA를 확인한 뒤
  PR #59를 머지한다.

- **2026-10-01 PR #59 공개 3초 목표 재검증 중.** `11387dd`는 WSL·CI·n150
  Docker 전체 테스트와 n150 배포를 통과했다. 내부 30일 전체 응답은 0.71초,
  공개 웹 프록시는 5.4MB gzip 본문 수신에 3.03~3.96초로 목표에 미달했다.
  현재 작업 트리에서 2.7MB Brotli 사전 압축·반복 응답 재사용과 프록시 전달을
  추가하고 있다. 새 후보의 전체 WSL/CI/Docker, 두 독립 적대적 재리뷰,
  n150 재배포 및 공개 3초 실측·live E2E가 남았다.
  **다음 한 작업:** 압축 후보 전체 검증을 마친 뒤 n150에 재배포하고 공개
  경로의 완전한 30일 본문 수신을 반복 측정한다.

- **2026-10-01 PR #59 최대 30초 읽기 캐시 최종 보강 중.** 사용자는 구형 무제한
  주차 이력의 전체·정렬 계약을 유지하면서 최대 30초 지난 사전 생성 결과를
  승인했다. PostgreSQL API의 30일 전체 읽기 캐시, 5초 원본 변경 확인,
  gzip 전송, 30초 미확인 시 직접 SQL fallback을 구현했다. `132ac25`는
  WSL 백엔드 487건/프론트 89건·빌드, PostgreSQL CI 510건을 통과했다.
  James/Popper의 2차 적대적 리뷰에서 전송 중단·취소 및 공개 프록시 전체
  타이머 P1을 찾아 현재 작업 트리에 수정·표적 테스트를 추가했다. 최신
  전체 WSL 테스트와 3차 재리뷰가 진행 중이며, 새 후보 CI/n150 Docker·
  3초 HTTP 실측·live E2E는 남았다. n150 운영 런타임은 여전히 `7bc074e`이다.
  **다음 한 작업:** 최신 수정의 전체 테스트·리뷰 후 커밋·CI/Docker를 통과시켜
  배포하고 공개 API/프록시 본문 완료 시간을 측정한다.

- **2026-10-01 PR #59 전체 이력 3초 목표 미달.** 사용자 결정에 따라 구형
  `/v1/parking/history`의 전체·오래된 순서 계약을 보존하고 이 호출만
  본문 완료 3초, 나머지 저장 API와 명시적 커서 페이지는 1초를 목표로 한다.
  30일 운영 표본 약 52만 건·75MB에서 단일 `DISTINCT ON`도 반복 계측
  4.7~5.5초이므로 캐시 허용 범위를 사용자에게 확인 중이다. 커서는 최대
  원본 ID를 고정해 늦은 백필을 제외하고, Dagster orphan worker 감사 회귀도
  수정했다. WSL 프론트엔드 87건·타입 검사·Next.js 빌드와 WSL 백엔드
  480건 통과(22건 제외)를 확인했다. 중간 후보 Docker 백엔드 전체 실행은
  43%에서 중단했고 전용 컨테이너 제거를 확인했다. 최종 변경 뒤 재실행한다.
  n150은 여전히 옛 `7bc074e` 런타임이며 새 코드 E2E는 미실행이다.
  **다음 한 작업:** 대량 응답 3초를 실제로 달성할 수 있는 읽기 전략을 확정·구현하고
  WSL/Docker·CI·두 독립 재리뷰·n150 실측/E2E 게이트를 모두 통과시킨 뒤 머지한다.

- **2026-10-01 PR #59 적대적 리뷰 보강 검증 중.** `c815e59`의 PR/push CI는
  모두 통과했으나 James/Popper가 이력·시계열 계약, Dagster 배포/정리 경합을
  지적했다. 현재 작업 트리에 구형 이력의 전체·시간순 복원과 서명된
  페이지 커서, 날짜 범위 기본 10분 복원, 수집 공백 보존, 배포 실패 시 혼합
  릴리스 차단을 수정했다. `13a0ca0` 독립 재리뷰의 경계 관측·worker 잔존
  P1도 추가 보강했으며 구형 이력의 대량 전체 반환을 복원했다. n150 실제
  데이터의 90일·10분 결과 12,960행은
  새 단일 스캔 SQL과 기존 SQL이 모두 일치하며 DB 쿼리는 0.12~0.42초다.
  WSL 프론트엔드 87건·빌드, Docker 프론트엔드 87건, 최신 백엔드 표적
  49건은 통과했다. n150 운영 런타임은 여전히 이전 `7bc074e`이며, 새 코드의 HTTP
  1초 목표·E2E는 미검증이다. **다음 한 작업:** 백엔드 나머지 테스트와
  WSL/Docker 전체 게이트를 통과시켜 새 SHA를 CI·두 독립 재리뷰에 제출한 뒤
  n150에 배포·엄격 1초 재계측·live E2E를 통과해야 머지한다.

- **2026-10-01 PR #59 운영 배포·계측 뒤 이력 API 추가 보강 중.**
  후보 `7bc074e`는 n150에 배포됐고 릴리스 SHA·헬스를 확인했다.
  Docker 백엔드 459건(22건 제외), 메인 운영 브라우저 E2E 16건은
  통과했다. Dagster 고아 실행 10건은 검증 후 실패 종료로 정리했으며
  worker/앱 실행 재대조는 0/0건으로 통과했다. 저장 API 22개 경로의
  엄격 1초 측정은 52MB 전체 30일 이력이 최대 10.698초라 실패했다.
  이력을 1,000건 커서 페이지로 변경한 코드·테스트·OpenAPI가 현재
  작업 트리에 있고 WSL 백엔드/프론트엔드 전체 테스트를 실행 중이다.
  **다음 한 작업:** 테스트·CI·두 독립 적대적 리뷰를 다시 통과시키고
  새 후보를 n150에 배포해 22개 경로를 재측정한다. 1초 미달이면
  머지하지 않고 추가 최적화한다.

- **2026-10-01 PR #59 최종 Docker 재검증 중.** 후보 `d3a0c1d`는
  CI 두 실행의 백엔드·프론트·관리 UI, WSL 백엔드 458건(22건 제외),
  WSL/Docker 프론트엔드 87건과 Next.js 빌드가 통과했다. James/Popper
  독립 적대적 재리뷰도 남은 P1/P2 없음으로 통과했다. Docker 백엔드
  전체에서 서비스 테스트 453건은 통과했으나 감사 스크립트 테스트 6건의
  Docker 경로 오류를 발견해 수정했고 WSL/Docker 표적 각 6건을 재통과했다.
  **다음 한 작업:** 수정 후보의 CI·Docker 백엔드 전체를 통과시킨 뒤
  n150에 배포해 SQL 계획, 저장 API 1초 목표, worker 감사·브라우저 E2E를
  실측한다. 목표 초과 시 머지하지 않는다.

- **2026-09-30 저장 데이터 API 성능 개선 진행 중 (`codex/forest-db-latency-under-1s`).**
  운영 변경 전 유가 목록 1,000곳 3.84~4.67초, 유가 지도 5,000곳 1.78~4.09초,
  GMP 주차 통합 분석 1.57~2.28초, 주차 30일 이력 2.90초였다.
  유가 최신 가격 MV/원본 JSONB 조회 제거/가격 조립 선형화, 주차 공휴일 선택
  날짜·30일 이력 투영 조회를 구현했다. n150에 첫 후보 `70ac9b8`을 배포했고
  배포 전 DB 백업을 확인했다. 첫 운영 측정에서 30일 이력·5,000곳 지도·90일
  기본 API 시계열이 목표를 넘어서 후속 패치로 JSON 이중 직렬화 제거와
  PostgreSQL LATERAL 시계열 집계를 추가했다. 적대적 재리뷰의 MV 실패 시
  원본 유실 문제도 원본 먼저 커밋·5분 후 MV 재시도로 수정했다. 후속 리뷰의
  동시성 지적을 반영해 `0019` 세대값 조건부 예약 해제를 추가했다. 전용 로컬
  PostgreSQL 약 20만 주차 행의 90일 시계열 0.32초, 12,000 주유소의 5,000곳
  지도 0.81초 이하를 확인했다. 화면은 이미 90일 조회를 60분 간격으로
  요청하므로 기본 API의 과한 10분 간격과 구분했다. `820df07` CI와 WSL
  PostgreSQL 449건·SQLite 438건·Docker 438건이 통과했다. 이후 독립 적대적
  리뷰에서 상태 행 없는 첫 MV 갱신과 실패 기록이 새 원본의 즉시 예약을
  덮는 경합을 지적해 수정·표적 테스트를 통과시켰다. 추가 재리뷰의
  구버전 수집기 늦은 커밋은 `0020` 원본 ID 체크포인트로 감지하며, 저장
  OpenAPI 계약을 재생성하고 MV 지연 시 지도 가격 경고를 추가했다. 후속
  재리뷰에서 ID/커밋 순서 역전, 상태 행 동시 생성, 실패 상태 누락을 짚어
  5분 작업의 원본-MV 대조와 충돌 안전한 상태 생성·실패 기록을 보강했다.
  공개 유가 API와 제공기관 현황도 지도와 같은 신선도 상태를 표시한다. 후속
  독립 리뷰는 낮은 ID 대조 갱신 실패의 상태 누락을 찾아 수정했고, 해당
  PostgreSQL 표적 5건이 통과했다. 공개 계약은 `false`가 즉시 일치 보증이
  아님을 명시하며 마지막 MV 성공 시각을 제공한다. 최종 재리뷰는 대조 SQL
  자체의 실패 누락과 첫 작업 전 `/fuel` 경고 누락을 추가로 찾아 보강했다.
  최신 후보 `0a9a1dd`의 CI·WSL·Docker와 독립 적대적 재리뷰 2건은
  통과했고, n150 메인·관리 서비스를 배포했다. 운영 HTTPS E2E는 관리자
  457건 통과·선택 2건 제외, 메인 웹 16건 통과했다. 배포로 중단된 고속도로
  Dagster 실행과 수집 기록의 고아 상태를 확인·복구했고 후속 저장 성공을
  확인했다. 테스트 코드 수정은 아직 새 CI 전이다. 저장 API 엄격 1초 계측은
  실패했으며, 유가 지도 5,000곳 5회 중앙값도 1.330초다.
  **다음 한 작업:** 운영 대용량 응답·동시 작업 지연을 분리해 병목을 줄이고
  1초 목표를 재검증한다. 배포 전 Dagster 실행 드레인 가드를 보강하고,
  새 CI·적대적 리뷰·운영 E2E가 모두 통과한 뒤 PR #59를 머지한다.

- **2026-09-30 운영 항구·버스 기준정보 및 좌표 보강 재실행 완료.** n150 Dagster의
  `bus_reference_collection_job`(run `81f9e031-fb09-4731-a30e-d2e5f24389ae`)과
  `maritime_reference_collection_job`(run `251477cb-3d0e-46a0-91f2-b8f5aa0db97a`)이
  모두 성공했다. 각 작업의 VWorld→Kakao 보강도 성공했으나 최근 조회 영수증이
  재사용돼 신규 외부 요청과 신규 좌표는 0건이다(정상 응답은 30일, 불완전 응답은
  1일 유예). 운영 DB에는 항구 142/749곳,
  버스 터미널 154/803곳의 검증 좌표가 유지된다. 미확인 1,256곳의 코드·이름·
  제공자별 검색 결과는 [좌표 미확보 CSV](reports/unlocated-port-terminals-2026-09-30.csv)에
  기록했다. **다음 한 작업:** 자동 검색 제외 행과 모호한 장소를 공식 시설 교차표로
  확인하고, 검증된 실좌표만 관리자 보정 경로로 저장한다. 전국 버스정류장
  위치 CSV의 `NODE_ID`는 현 터미널 ID와 직접 일치하지 않는다(0건). 좌표 없는
  터미널 649곳 중 이름 일치 후보 203곳, 도시명도 일치하는 후보 41곳,
  그중 단일 좌표 후보 7곳이므로 시설명·주소 검증 없는 일괄 입력은 하지 않는다.
  현재 캐시를 초기화하거나 같은 후보를 대량 재호출하지 않는다.

- **2026-09-30 항구·터미널 좌표 보정 PR #56 머지 완료.** 공식 기준정보 적재 직후
  VWorld→Kakao 보강, 기존 공식 행만 수정하는 관리자 좌표 폼·분리된 쓰기 경로를
  구현했다. 두 독립 적대적 리뷰에서 P0/P1 없음, 최종 SHA `78aa77d`의 백엔드
  CI 두 실행 각 439건 및 프론트엔드·관리자 CI 통과를 확인했다. n150 운영 HTTPS
  전체 E2E는 453건 통과·선택적 Kakao 실호출 1건 제외·실패 0건이다. 비파괴
  BFF 검사는 존재하지 않는 공식 장소의 404까지이며 실제 좌표 저장 성공 검사는
  아니다. [PR #56](https://github.com/digitie/kor-travel-transport/pull/56)은
  `5de3a51e4249f9a6890ed42bf632fe2aa468f69a`로 머지됐다. 운영 API·관리 UI는
  기능 코드 후보 `5c65169`로 healthy이고, 최종 `78aa77d`는 배포 스크립트·테스트·
  문서만 달라 n150에 stage-only로 올렸다. `.staged-release-sha`는 최종 후보,
  `/health.release_sha`는 실행 중인 기능 코드 SHA를 뜻한다. 공식 기준정보→좌표
  보강의 운영 연결은 위의 단회 실행으로 확인했다.

- **2026-09-30 PR #54 n150 배포·실수집·live E2E·최종 CI·머지 완료.**
  `codex/port-bus-map-locations`의 코드 후보 `643b97e`가 운영 API·관리 UI·Dagster에
  배포됐고 Alembic `0017_bus_terminal_locations`가 적용됐다. 두 DB는 배포 전
  별도 백업했으나 실제 복원 시험은 하지 않았다. James/Popper 독립 적대적 재리뷰,
  WSL·Docker 전체 테스트, 해당 코드 CI와 운영 HTTPS 브라우저 E2E 447개가 통과했다.
  실제 Kakao 저장 좌표의 지도 페이지 목록 모드·상세 검증 E2E 1개도 통과했다.
  이 검증은 지도 마커 표시·클릭을 포함하지 않는다.
  VWorld 1,149회(불완전 8건)와 Kakao 964회(불완전 36건)를 순차 실행해 항구
  142/749, 버스 터미널 154/803곳의 검증 좌표를 저장했다. VWorld의 부분 성공은
  Dagster 실패로 명시하고 재호출하지 않았다. Kakao run은 성공이며 429가 없었다.
  카카오 키는 Git 제외 로컬 파일, n150 0600 비추적 환경파일 및 n150의 0600
  설정 백업(`/home/digitie/backups/forest-config/`)에 저장된다. 키 회전·폐기 시
  해당 백업도 점검해야 한다.
  자체 호출 예산은 최근 24시간 5,000회·31일 50,000회이며 제공기관 월간
  3,000,000회보다 보수적이다. 최종 CI의 백엔드·프론트엔드·관리 UI가 모두
  통과했고 [PR #54](https://github.com/digitie/kor-travel-transport/pull/54)는
  `ac6605ad60bec1067f238f095716f2bcea576a3b`로 머지됐다. 운영 런타임은
  병합 전 검증한 동일 코드 `643b97e`를 배포 중이다. 미확인 항구 607곳·터미널
  649곳은 공식 교차표·실제 시설명 검증으로 별도 보강한다.


- **2026-09-29 18:17 KST PR #52 머지·n150 배포 완료.** KAC SDK #9, KRIC SDK #10,
  transport #52의 최신 CI를 확인하고 순서대로 머지했다. forest 머지·배포 SHA는
  `683752b599154680b91b89912b4b0625d6af5c7a`다. 배포 전 forest 본 DB와
  Dagster 메타데이터 DB를 각각 백업하고 실행 중인 Dagster 작업 0건에서 daemon을 비웠다.
  두 백업은 서로 다른 시점의 비조정 백업이며 복원 시험은 하지 않았다.
  새 API·code-server·웹·관리 UI·게이트웨이는 healthy, 공개 `/health.release_sha`는
  배포 SHA와 일치하며 Alembic은 `0016_bus_timetable_snapshots`다.
  KRIC provider로 저장 raw만 재파싱해 자기부상 6역의 NULL 좌표를 보정했고 지도 API에서
  6역 모두 확인했다. 항구 749개와 동명 9쌍의 개별 코드·저장 시간표 이름 연결,
  청주 공항편 105건, 공개 API health·관리자 로그인 페이지 응답을 확인했다.
  **바로 다음 작업:** 새 날짜 우선 배편 수집의 다음 자연 정기 run을 확인한다. 현재 10일
  저장 3,452건·오늘 출발 항구 346/749개는 배포 전 수치여서 전국 완료가 아니다.
  이후 별도 잔여 작업인 인증 후 관리자·지도 브라우저 live E2E도 완료해야 한다.
  브라우저 live E2E는 이전 명령의 실행 정책 거부를 우회하지 않아 미실시다.
  이번 머지는 사용자의 최신 `CI 후 머지` 지시에 따라 live E2E를 게이트로 삼지 않았다.
  [운영 증적](runbooks/pr52-journey-fixes.md)을 참고한다.

- **2026-09-29 17:00 KST 운영 읽기 전용 확인.** n150 API는 여전히 `91262cc`, 스키마
  `0015`; 디스크 115 GiB 사용 가능. 자기부상 6역의 저장 좌표는 모두 NULL이며
  원본 6행은 KRIC PR #10의 검증 대상과 일치한다. 배포 전 DB를 임의로 고치면 구
  provider의 다음 수집이 덮어쓸 수 있어 배포 단계에서 6행만 복구한다.
  배편은 항구 749개 중 오늘 346개 출발 항구의 시간표가 저장됐다. 최신 정기 run은
  제공기관 280회·실패 0·보류 4,038건으로 성공했으나 전국 적재는 아니다.
  세부 수치와 복구 조건은 [PR52 기록](runbooks/pr52-journey-fixes.md)에 남겼다.

- **2026-09-29 실행 차단 재확인.** 사용자 재확인·진행 요청 후 같은 도구/복합 명령으로
  최신 UI 이미지 `c4eef6c`를 한 번 재시도했으나 프로세스 생성 전에 다시
  `blocked by policy`로 거부됐다. 대상 컨테이너 미생성, 다른 실행 경로로 우회하지 않았다.
  Docker 전체가 차단된 것은 아니며 정확한 거부 규칙은 응답에 없다. 실행 환경에서 이
  UI 명령의 허용 여부가 해결돼야 새 이미지 UI/n150 live 검증을 완료할 수 있다.
- 백엔드 `c4eef6c` 전체 WSL/Docker 각각387개 통과·6개 환경별 제외. 최종 코드
  `b80faf9`는 WSL 공항/주차26개와 실제 이미지 PostgreSQL36개·Alembic check 통과.
  James/Popper 코드셰어/의존성 P1 해소 재확인, SDK `63d4db0` CI8개 성공.
  forest 코드 후보 `b80faf9`의 push/PR backend·frontend·admin CI 모두 성공,
  live E2E job은 제외 상태이며 운영 검증 성공을 뜻하지 않는다.
  이전 기능+0016 호환 이미지 시작/health와 버스 시험 데이터 보존도 전용 DB에서 통과.
  최종 후보 전체 검증·n150 신규 배포/live·머지는 여전히 미완료다.

- **2026-09-29 코드셰어 추가 수정.** James/Popper가 모두 GW 마커 중복 집계 P1을
  확인해 provider `master_flight_id`와 소비자 명시적 공동운항 묶음으로 수정했다.
  SDK 후보 `63d4db0`, 전체179개·하위14개·커버리지92.10%, 소비자26개 통과.
  기존 `c4eef6c` 전체 검증과 신규 수정 재리뷰/CI는 별개로 추적한다.
  UI 실제 이미지 검증·n150 재배포/live·머지는 아직 미완료다.

- **2026-09-29 16시대 적대적 리뷰 후속 수정.** 버스 JSON/Unicode/ValueError 저장본 fallback,
  장기 돌발 재관측 시각, 철도 검색 문구를 수정했다. 공항 신규 활용신청 후 HTTP 200·00,
  새 SDK/forest 연결부에서 청주 출발·도착 105건 실제 조회 성공. SDK PR #9는
  `908b660`, WSL 179개·하위14개·커버리지92.09%, 재리뷰/CI 대기다.
  forest 관련62개·공항/주차25개, UI120개·타입·린트·빌드 통과.
  최종 전체 검증/배포/live/머지는 미완료이며 이전 UI 이미지 실행 정책 거부를 우회하지 않는다.
  자세한 남은 게이트는 [PR52 기록](runbooks/pr52-journey-fixes.md).

- **2026-09-29 13시대 후속 수정 로컬 검증.** 항구 동명 9쌍을 코드별로 구분하고 API에
  `port_name`을 추가했다. 버스 DB 저장 migration `0016`, 배편 오늘 우선 수집,
  최신 양수 유종 필터, 지도 휴게소/돌발 및 항공편 오류 표시를 수정했다.
  로컬 UI E2E 61개·WSL/Docker 단위 118개·타입·린트·빌드, 백엔드 관련 19개·PG 4개 통과.
  버스 검증 오류 fallback·배편 잔여 수 사전 리뷰 2건을 재현/수정, 관련 WSL 28개 통과.
  전체 WSL은 `/tmp` 용량 안전 기준 실패로 중단해 전용 임시 경로에서 재실행한다.
  KRIC 자기부상 보정 PR #10 `07d91ca`는 CI green, 독립 리뷰 P0/P1 없음·파일 live 통과다.
  KAC 새 서비스 `15158625`는 단일 실제 요청 403으로 정상 사용이 미확인이다.
  [새 검증/배포 전제](runbooks/pr52-journey-fixes.md). 신규 수정은 미배포·미머지다.

- **2026-09-29 사용자 운영 오류 추가 보고로 PR #52 머지 보류·Draft 복귀.** 앞 절의
  436개/16개 통과는 기존 후보에 한정되며 새 보고를 해결했다는 뜻이 아니다.
  공항 출도착·배편 수집·버스 보호 시 저장본·자기부상철도 좌표·고급유 필터·항구
  이름/코드 매핑을 조사·수정하고 지도 휴게소/돌발 표시도 추가한다.
  고급유 응답 100개 중 실제 양수 가격은 3개였다. NULL 유종 행을 판매로 간주하던
  조건을 최신 양수 가격 기준으로 로컬 수정해 WSL/PostgreSQL 회귀를 통과했다.
  새 수정은 아직 미배포다. 현재 운영 API `91262cc`, UI `1558a01`와 수집 보호를
  유지한다. 새 최종 후보의 독립 리뷰·전체 검증·제한 재배포 뒤에만 머지한다.

- **2026-09-29 PR #52 지도 다중 필터 배포·운영 검증 완료, 머지 게이트 대기.** `codex/map-search-combobox`에서
  지도 출처/유종을 shadcn/Base UI 다중 combobox로 전환하고 중복 장소 선택을 제거했다.
  장소 API는 `sources`(최대 10개), `product_codes`(최대 5개)를 지원한다. 같은 필터
  안은 OR, 서로 다른 필터 사이는 AND이며 기존 단일 조건도 유지한다. WSL/Docker
  전체 백엔드 각각 368개 통과·6개 환경별 제외, PR CI PostgreSQL 374개 통과다.
  관리자 WSL/Docker 각각 단위 111개·린트·타입·빌드, 최종 이미지 로컬 HTTPS
  27개 통과. James/Popper 독립 리뷰와 지적 재현·수정·재확인 완료, 미해소 P0/P1 없음.
  12:42 KST n150 API/code-server `91262cc`, UI `1558a01` 배포 후 healthy·재시작 0.
  원래 daemon 재개, parking-radar/공유 DB/포트/인증 불변을 확인했다. 공개 다중 조건
  API와 parking-radar 운영 E2E 16개, 관리자 전체 436개(4.6분) 통과했다.
  James의 실제 지도 시각 점검도 완료됐고 마커 이름 겹침 P2는 후속 백로그에 남겼다.
  [최초 실패와 최종 증적·되돌림 자료](runbooks/pr52-validation.md).
  스키마·수집 주기 변경과 강제 재수집은 없으며, 머지와 다른 UI 10개 항목 및 유가
  분산 수집은 미완료다.

- **2026-09-29 PR #51·provider #20 머지 재확인, 후속 준비.** GitHub 기준 Forest
  #51은 08:23:29 KST `50a1f71`, provider #20은 08:05:10 KST `7e0f770`으로
  머지됐다. 깨끗한 작업 트리에서 최신 `origin/main` 기반
  `codex/fuel-regional-scheduling`을 만들었다. 이번 변경은 문서 준비뿐이며 새 수집,
  배포, 테스트 실행은 하지 않았다. 사용자가 1번을 선택해 유가 간격은 같은 시군구의
  수집 완료 후 재수집까지의 대기로 확정됐다. 다른 지역은 그 사이 분산 처리한다.
  확정 계약과 남은 검증 계획은
  [유가 지역 분산 수집 준비](plans/fuel-regional-scheduling.md)에 기록했다.
  지도·검색 UI 후속 11개도 아직 백로그이며 모두 완료로 간주하지 않는다.

- **2026-09-29 유가 복구 범위 승인 후 진행.** Dagster의 실패/부분 성공 은폐를 재현해
  commit·provider 종료 뒤 실패를 전파하도록 수정했다. WSL/Docker 관련 55개씩 통과.
  provider PR #20은 서비스 이용 불가 화면 조기 감지와 비밀값 없는 응답 대기 단계
  진단을 추가했고 자체 최종 CI·독립 리뷰·운영 수집 검증 후 08:05 KST `7e0f770`으로
  머지됐다. 검증한 `5fa0046`이 main 이력에 보존돼 소비자 pin은 그대로다.
  WSL/Docker 각각 259개·Chromium 모의 응답 검증 포함 통과,
  live API 4개 제외, 커버리지 93.45%·타입 검사 통과. Forest 후보 `fcd4d1f`는
  WSL/Docker 전체 각각 356개·6개 환경별 제외, GitHub PostgreSQL 362개 통과다.
  과거 timeout 근본 원인은 아직 미확정이다. n150 API/code-server `fcd4d1f` 배포 후
  healthy·재시작 0, 원래 daemon 재개·보호 서비스 불변을 확인했다. 8시간 보호가 열린
  상태에서 단일 유가 run `83c635f8-1bf4-4216-a5aa-113efe51245f`을 실행했고
  Dagster SUCCESS·DB `19750` success로 07:48 KST에 종료됐다. 이번 원본은 주유소
  11,767개, DB 전체 주유소는 11,846개다. 마지막 성공·가격 저장 시각 07:32:56 KST,
  오류 해제·다음 허용 15:32:56 KST를 확인했다. 추가 유가 호출은 하지 않는다.
  운영 관리자 HTTPS E2E는 421개 통과했다(최초 DNS 실패 4개 기록 보존 후 재검증).
  종료 직후 parking-radar live는 14개 통과·2개 실패(주차 목록 20초 지연, 마지막
  고속도로 run의 running 상태 유지)였다. 최초 실패를 보존하고,
  고속도로 run `19774`의 07:59:56 KST 성공과 주차 약 0.01초 응답을 확인한 뒤
  같은 live 16개 전체를 재실행해 **16개 통과**(24.4초)했다. 최초 실패 기록을 보존하고
  테스트 코드·기준·timeout을 변경하지 않았다. 최종 CI·머지 정본은 각 PR이다.

### 이전 진행 기록 (각 시점의 상태이며 현재 지시가 아님)

- **2026-09-29 유가 복구 전 PR #51 배포 완료·머지 보류.** API/code-server `840f585`, UI `55148d2`로
  n150 healthy·재시작 0. VWorld 로컬 키 반영, 탭·겹침 목록·타일 실패·최초 마커 문제를
  수정했고 두 독립 리뷰 완료. 운영 관리자 UI 421개 통과(4.1분). 항구 공식 좌표는
  749개 중 10개이며 한도 오류 5개는 24시간 신규 호출 유예로 보호한다. 추가 실수집 없음.
  기존 parking-radar 추가 검사에서 15개 통과·오피넷 약 48시간 노후로 1개 실패했다.
  최신성 기준을 낮추거나 제외하지 않았으며 유가 복구 범위 확대 여부를 사용자에게 물었다.
  읽기 전용 진단에서 기존 Playwright timeout 반복과 실패 뒤 8시간 유예로 9/29 00시
  수집이 건너뛰어진 것을 확인했다. 다음 정기는 08시 KST이며 성공을 보장하지 않는다.
  DB 수집 실패가 Dagster SUCCESS로 표시되는 기존 문제도 발견했다. timeout의 근본
  원인과 이번 지도 변경의 인과관계는 확인되지 않았다. 복구 작업은 아직 하지 않았다.
  [상세 검증·운영 지문·되돌림 자료](runbooks/pr51-validation.md). 아래는 이전 진행 기록이다.

- 2026-09-29 PR #51 재검증: WSL/Docker 전체 백엔드는 각각 340개 통과·4개 제외,
  후속 좌표 재검증 수정 범위는 각각 44개 통과·2개 PostgreSQL 전용 제외다. 전용
  PostgreSQL 28개는 모두 통과했다. Popper의 정상 무결과 좌표 잔존 문제를 `dc6ba5f`로
  수정했다. UI 전체 HTTPS E2E는 418개 통과·묶음 마커 1개 간헐 실패로 조사 중이며,
  배포 이미지의 탭/상세 32개는 통과했다. 운영 교체·live·머지는 아직 남았다.

- 2026-09-28 VWorld 키: 로컬 `kor-travel-map/.env`의 키를 forest 관리자 UI의
  Git 제외 `.env.local`과 WSL 검증 환경에 반영했다. 실제 키로 Next.js 빌드 성공,
  VWorld 타일 12개 `200 image/png`와 배경 지도 렌더링을 확인했다. 탭/상세 E2E는
  최초 31개 통과·1개 실패였다. 재조회가 열린 겹친 장소 목록을 닫는 원인을 수정한 뒤
  32개 모두 통과했다. 키 값은 출력하거나 커밋하지 않았다. 운영 재배포는 아직 미완료다.

- **2026-09-28 12:24~12:33Z ADR-010 운영 식별자 개명 cutover 완료.** R=`b75fca1c`(#49).
  - 운영은 이제 project `kor-travel-forest`, 디렉터리 `/home/digitie/apps/kor-travel-forest`, 컨테이너
    `kor-travel-forest-<service>-1`이다. 여섯 서비스와 관리 스택 세 서비스 모두 healthy, daemon 1개.
    공개 URL 다섯 개 정상, `/health.release_sha`=R. #45의 Dagster healthcheck·`init`도 이 배포로 나갔다.
  - 옛 컨테이너 다섯 개는 `*-retired-20260928`(restart=no), 옛 daemon은 삭제, 옛 디렉터리는
    `/home/digitie/apps/kor-travel-airport.retired-20260928`. 옛 `n150-backup-cron.sh` crontab 줄은 지웠다(forest
    백업은 Manager standalone role `forest`·`forest_dagster`, 16:50·17:15 UTC).
  - Manager 개명 release(Manager #432 `e2d45d65`, target `forest`)를 설치했다. 옛 별칭 `airport`는 없다.
  - **배포는 새 디렉터리·project로만 된다.** 옛 이름을 쓰는 브랜치·손 스크립트는 main으로 rebase한 뒤 쓴다.
    retired 컨테이너를 `docker start`하거나 `-p kor-travel-airport`로 올리지 않는다.
  - 72시간 관찰 뒤 runbook "관찰과 정리"를 한다(그때까지 n150 prune 금지 — rollback 태그·retired 컨테이너가
    되돌리기 재료다). 되돌리기는 `rename-deploy-identity-server14.sh rollback`과 Manager 이전 release(`68cc1a93`) 재설치.

- 2026-09-28 `codex/port-coordinates-button-scroll`: 승인된 KOMSA 기항지 API를 주요 항구
  19개 명시 대상·지역/이름 정확 대조·DB 호출 예약/캐시로 연결 중이다. 항로 안내 점을
  항구로 쓰던 오류와 교통 탭 36px/버튼 44px 충돌을 수정했다. provider PR #9는 CI·
  두 독립 리뷰·live 확인 후 `2690f35`로 머지했고 의존성을 고정했다. admin WSL 단위
  111개·린트·타입·빌드·탭/상세 E2E 32개가 통과했다.
  Forest 전체 WSL/Docker·운영 검증·머지는 미완료다. 후속 지도/combobox/Map·Weather
  일치화 11개 항목은 현재 PR 완료 뒤 진행하도록 tasks에 기록했다.

- 2026-09-28 `chore/rename-deploy-identity-forest`: n150 운영 식별자 개명(ADR-010) 저장소 준비를
  푸시했다(PR은 아직 없음). PR #44(`835c0ec`)·#46(`50215b3`)·#47(`bdc9c02`)·#48(`a6edbd5`) 머지 위로 rebase했다. main이 더 움직이면 다시
  rebase한 뒤 PR·CI·두 적대적 리뷰를 거쳐 창 직전에 머지한다. n150 cutover는
  `scripts/rename-deploy-identity-server14.sh`와 `docs/runbooks/deployment.md` "운영 식별자 개명
  cutover"를 따른다. 창 전까지 옛 이름(`kor-travel-airport`, `/home/digitie/apps/kor-travel-airport`)이
  운영이다. 이 브랜치가 머지된 뒤에는 새 스크립트가 옛 디렉터리로 배포하지 않으므로 머지와 cutover
  사이에 다른 배포를 하지 않는다. `2da0579` 적대 검토(MED 1·LOW 7)를 반영했다: 창이 옛 스택을 멈추기
  전에 다시 빌드·Dagster gate하고 새 컨테이너가 같은 이미지 층으로 떴는지 본다(이미지는 `uv.lock`이
  아니라 빌드 시점 PyPI 최신을 받는다. containerd store에서는 cache hit 재빌드도 ID가 바뀌어 층으로 본다). 정리 단계까지 n150 prune 금지. 창 직전 PyPI에 운영(1.13.24)보다 새
  Dagster가 나오면 gate가 멈추고, 그때는 runbook "Dagster 버전이 다를 때"대로 고정한 새 R이 필요하다.
  3차 검토(`fdf6bee`·`a1e8e5f`, rebase 뒤 `16c3b01`·`237d37f`) 반영: 빌드 확인이 `… up -d --build`도 잡고, backups 목록을 못 읽으면
  멈추고, 대상 경로·URL을 셸 env에서 받지 않는다. **R 머지부터 `finish`까지 n150 freeze**(forest·
  관리 UI 배포, Map·Manager 빌드·rebind, prune 금지). 관리 UI는 #47 이미지
  `4580a5ca3c61`로 돈다. 공용 PostgreSQL prewarm(소유자 요구: 모든 DB)은 이 창 밖의 Manager 변경이다
  (runbook 전제, ADR-010 후속).

- 2026-09-28 16:49 KST: PR #47은 `bdc9c02`로 머지됐다. 후속 parking-radar DB 점검에서
  이미 공용 PostgreSQL `:11000/kor_travel_forest`를 사용함을 운영 DSN·SQL·웹앱으로
  확인했다. 공항 14·주차장 53·주차 관측 735,925·요금 규칙 32건, 최신 관측 16:45:03 KST다.
  기존 parking-radar live E2E 5개도 통과했다. 추가 DB 이전이나 복원·재시작은 하지 않았다.
  상세는 [공용 DB 운영 확인](runbooks/parking-shared-postgres-status.md)을 따른다.

- 2026-09-28 PR #47: Weather 정본 `c25642099`의 밝은 17rem 레일·파란 토큰·카드형
  헤더·컨트롤/표 밀도와 Dagster 요약 카드 치수를 적용했다. runtime 후보 `1db261e`를
  16:24 KST n150 UI에만 배포했다. 이미지 `4580a5ca3c61`, 컨테이너 `fa1001e6f2b3`는
  healthy/재시작 0/host network이며 보호 8개 컨테이너 ID·이미지는 불변이다.
  WSL/Docker admin 각각 109개·린트·타입·빌드, WSL UI 117개, Docker backend 283개를
  통과했다. James의 P2 두 건은 재현·수정·직접 재검증 완료, Popper 신규 지적 없음이다.
  운영 HTTPS E2E 414개가 136.39초에 통과했다(실패/제외/flaky 0). 일부 오류 UI는 mock이다.
  UI 소스도 백업 후 동기화했고 최종 증적 CI 통과 후 PR #47을 머지했다.
  후속 parking-radar 점검에서 공용 PostgreSQL 사용을 확인해 추가 이전은 하지 않았다.
  이번 UI PR에서는 DB·DSN·API·worker를 변경하지 않았다.

- 2026-09-28 14:35 KST PR #46 후보 `8ff8e7c541d05f46c5736a6f97edd762f2d7da9a`의
  shadcn/Weather형 관리 UI를 n150에 배포했다. 공식 Dockerfile 이미지 `cda9a4d83c3d`,
  UI 컨테이너 `efadbf197aca`가 healthy/재시작 0/host network다. API·worker·legacy
  frontend·gateway 등 보호 대상 8개의 ID/이미지는 불변이다. UI 소스도 백업 후 동기화했다.
  WSL/Docker admin 단위 각각 96개, WSL UI E2E 105개, 운영 HTTPS E2E 402개가 통과했다.
  live 결과는 121.24초, 실패·제외·flaky 0이며 일부 오류 상태 검증은 mock이다.
  James/Popper 독립 재리뷰 P0/P1은 없다. 최종 문서 CI와 PR #46 머지 상태는 GitHub에서
  확인한다. 버스 좌표·일반철도 운영 자료·오피넷/KRIC 실제 성공을 완료로 바꾸지 않는다.
  아래 기록은 단계별 이전 상태이며 이 항목이 최신이다.

- PR #46 James/Popper 독립 리뷰의 지적을 반영했다. 최대 확대에서도 겹친 장소는 선택
  목록으로 열고, 필터 선택 색·긴 항구 이름의 모바일 삭제 버튼을 보완했다. 항공편의 HTTP 200
  비정상 상태를 0편으로 표시하지 않으며 패널 재선택에도 호출 제한을 보존한다.
  장기 수집이 최근 30건 밖으로 밀려도 별도 STARTED 조회로 집계한다. 운영 Dagster 읽기 전용
  쿼리 응답을 확인했고 WSL 단위 96개·린트·타입·빌드가 통과했다. 수정 후 재리뷰·최종
  Docker·CI·n150 UI 전용 배포·live E2E는 진행 중이며 아직 머지하지 않았다.

- 2026-09-28 추가 요청으로 PR #46에 shadcn/ui(Base UI, base-nova)를 적용한다.
  로그인·지도 검색/필터·공통 다중 선택·보기 전환·상세 패널·Dagster·교통 현황을 전환했다.
  Tailwind v4를 기존 토큰에 연결하며 legacy parking-radar는 변경하지 않는다.
  WSL 단위 94개가 통과했고 운영 의존성 audit은 0건이다. 최신 E2E/리뷰/배포는 진행 중이다.
  WSL 전체 백엔드 최초 272 통과·7 실패·4 제외 중 7 실패는 `/tmp` 여유 공간 부족으로,
  전용 디스크 경로로 옮긴 백업 테스트 9개 재실행이 통과했다. Docker 백엔드는 283개 통과했다.

- 2026-09-28 후속 UI 작업 `codex/weather-inspector-markers` 진행 중이다. PR #44는
  `835c0ec`으로 머지 완료했다. Weather Dagster의 요약·실행 표·스케줄 펼치기와 지도
  우측 inspector를 적용 중이며 항구 DB 시간표·공항 명시 출도착·저장 주차를 연결했다.
  마커 단순화와 화면 밀도 기반 묶음, 노선 번호+이름, 통계 최초 실패 구분을 포함한다.
  초기 WSL 단위 90개·린트·빌드는 통과했다. 새 E2E·Docker·독립 리뷰·운영 배포·머지는
  아직 미완료다. 버스터미널 좌표는 없으므로 가짜 지도 위치를 만들지 않는다.
  이전 배편 수집/운영 worker와 공유 DB는 변경하지 않는다.

- 2026-09-28 12:48:45 KST 앞당긴 배편 수집 완료: Dagster
  `b5038bf4-698d-43d3-9ac4-2e8a4a54afde` SUCCESS, DB run 19304 success다.
  12:38:54~12:48:45 KST(591.20초)에 호출 280회·스냅샷 280개 저장·실패 0건을 확인했다.
  건별 저장 간격 중앙값 2.146초(최소 2.039/최대 2.674초)다. 10일 범위 저장은
  1,697→1,977/7,490 스냅샷이며 미수집 5,513개는 다음 배치로 남는다. 스냅샷은 운항 편수가 아니다.
  12:45 정기 회차는 대체했고 12:46에 원래 `45 */4 * * *` RUNNING으로 복원했다.
  원래 주기와 280회 상한은 그대로다. 오피넷 실제 성공은 사용자 지시로 이번 머지 범위에서 제외했다.
  main PR #45 통합 `c606505`의 독립 James/Popper 재리뷰는 P0/P1 없이 끝났고, WSL/Docker
  통합 50개씩·운영 HTTPS E2E 365개(90.25초)가 통과했다. 최종 문서 커밋 CI와 머지 상태는
  [PR #44](https://github.com/digitie/kor-travel-transport/pull/44)를 정본으로 확인한다.
  공용 DB 일시 장애 원인·오피넷·KRIC 인증·UI 변경은 후속이며 완료로 보고하지 않는다.

- 2026-09-28 12:33 KST 재확인에서 `/health` HTTP 200(약 0.495초), API·gateway healthy,
  컨테이너 재시작 0을 확인했다. 공용 DB는 별도 조치 없이 자동 복구됐으며 장애 전 run 19269와
  항구 749·터미널 27·선종 7행의 갱신 데이터·성공 summary가 모두 보존됐다.
  로그상 12:28:57 내부 서버 프로세스 종료, 12:29:12 재초기화, 12:30:56 redo 시작,
  12:31:02 redo 완료가 관측됐다. 최초 장애 원인은 미확인이고 장기 안정 검증은 남았다.

- 2026-09-28 12:29~12:33 KST 후속 상태 확인에서 새 운영 문제가 발생했다.
  `/health`가 40초 timeout 후 재확인에서 HTTP 500을 반환했고 API 로그의
  `CannotConnectNowError`와 공용 PostgreSQL 로그의 `database system is in recovery mode`,
  `redo starts at`를 확인했다. backend·API gateway는 unhealthy다. API와 공용 DB의
  컨테이너 재시작 횟수는 0이며 OOMKilled=false지만 DB 내부 프로세스 장애 여부까지
  부정하는 증거는 아니다. 초기 원인은 아직 미확인이다. 컨테이너 healthy만으로 복구됐다고
  판단하지 않는다. 공유 DB/다른 프로젝트는 변경·재시작하지 않았고 머지도 하지 않는다.
  아래 항구 수집 성공은 이 장애 **이전** 검증이다. DB 복구 후 영속성·API 응답을 다시 확인한다.

- 2026-09-28 12:27 KST 항구 기준정보 복구 검증 완료: Dagster
  `e0faedee-deb2-40e3-9080-4db5d92bd074` SUCCESS, DB run 19269 success다.
  12:27:13~12:27:21 KST에 항구 749·터미널 27·선박 종류 7행이 전부 갱신됐으며
  성공 summary의 파일 RustFS 저장 플래그도 1이다. 위치 파일의 대표 항구명 12개는
  전체 749항구의 좌표 확보를 뜻하지 않는다. 이 단회 검증은 끝났으므로 재실행하지 않는다.
  고속도로·주차와 별도 reference 그룹 1개/전체 최대 3개라는 기존 Dagster 동시 실행
  계약에 맞춰 helper의 모든 활성 작업 차단을 기준정보·유가 충돌 차단으로 좁혔다.
  요청 응답은 25초 timeout이었으나 고유 tag 조회로 생성된 작업을 찾아 재요청하지 않았다.
  최신 `f5e9bca` CI backend/frontend/admin도 통과했다. 배편 12:45·오피넷 16:00 검증은 남았다.

- 2026-09-28 12:07~12:12 KST 확인: API/worker를 포함한 8개 컨테이너와 8개 job이
  정상이며 `e04356a`의 backend/frontend/admin CI가 통과했다. 항구 기준정보는 여전히
  DB run 19085 failed이며 항구 749·터미널 27·선박 종류 7행의 마지막 갱신은
  09-25 03:01 KST다. 수정 후 실제 기준정보 수집 성공은 아직 확인하지 않았다.
  단회 Dagster 검증 helper를 준비했으나 첫 요청은 지원하지 않는 executionMetadata.runId로
  작업 생성 전 거부됐다. 스키마 확인 후 고유 tag 기반 중복 방지로 수정했으며,
  정기 고속도로 작업 실행 중에는 안전 검사로 시작하지 않았다. 항구 작업은 아직 미실행이다.
  배편 12:45 실행은 기다린다. 오피넷의 13:10:46은 보호 해제 시각이며, 현재 정기 cron
  `0 */8 * * *`의 다음 실행은 **16:00 KST**다. 보호 해제 직후 자동 실행으로 오인하지 않는다.

- 2026-09-28 11:29 KST 배치 2초 설정을 n150 worker에 적용했다. 코드 후보 `be85eac`,
  이미지 `9067afc613eb`, code-server ID `c504c2673e02`다. 실제 Settings에서 배치 2초,
  호출 상한 280, 공개 조회 30초, 오피넷 60초를 확인했다. API는 기존 `ff45aea`/`3b77ac7`,
  UI는 기존 `3b6d220`을 유지한다. API/UI/기타 제어부 ID·이미지·재시작 횟수·시작 시각 불변.
  daemon Compose start는 완료 후 제거된 dagster-migrate 의존성 검사로 실패했으며,
  기존 ID `0c29730d59e8`를 직접 start해 healthy로 복구했다. 8개 job과 전체 health 정상.
  WSL 전체 253/선택 PG 4 skip, 최종 변경 WSL·Docker 24개씩, 최종 이미지 Docker 전체
  257개와 migration 왕복/check, CI를 통과했다. James/Popper가 최종 후보를 승인했다.
  새 간격의 실제 정기 수집은 아직 시작 전이며 다음 12:45 KST 배편 실행에서 확인한다.
  운영 HTTPS E2E 365개가 모두 통과했다(실패·skip·flaky 0, 약 1.9분). 일부 UI 상태 검사는 mock이며
  이는 새 간격의 실제 provider 수집 성공을 뜻하지 않는다. 오피넷 성공은 여전히 미확인이고
  보호 해제는 13:10:46 KST다. PR #44 머지는 이 실제 수집 검증 이후 판단한다.
  `forest-pr44` 자동 확인은 배포 재실행이 아닌 수집 검증 단계로 갱신해 ACTIVE로 재개했다.

- 2026-09-28 배편 간격 조정: 사용자 승인으로 배치 전용
  `FERRY_TIMETABLE_COLLECTION_INTERVAL_SECONDS=2`를 도입했다. 사용자 실시간 조회 30초,
  배치당 280회·4시간 주기, quota 즉시 중단은 유지한다. 기존 배편 run 19180은 11:06 KST에
  280개 스냅샷 저장 후 success로 끝났다. 새 후보는 아직 운영 미반영이며 전체 WSL/Docker
  테스트와 독립 재리뷰를 진행 중이다. 이전 ff45 후보 worker 배포 스크립트는 새 후보에 맞춰
  갱신하기 전 실행하지 않는다. `forest-pr44` 자동화는 이 작업 동안 PAUSED다.

- 2026-09-28 10:53~10:55 KST 사용자 요청으로 배편의 실제 진행을 재검증했다.
  DB run 19180 저장 스냅샷이 253→256→257개로 증가했고 전부 해당 배치의 동일
  `collected_at=2026-09-27T23:45:50.634951Z`다. 구 worker의 실제 코드가 배치 시작
  시각을 각 스냅샷에 재사용하며 건별 commit함을 확인했다. 정지 상태가 아니라 실제
  저장 중이다. 실제 설정은 호출 상한 280회·최소 간격 30초·요청 timeout 15초·10일분이다.
  08:45 KST에 시작한 이번 배치는 간격만 약 2시간 20분이 필요하다. 257개 시점에서
  호출 예산은 최대 23회 남지만 종료 시각을 확정하지 않는다. 스냅샷 수는 운항 편수가 아니다.
  앞선 STARTED만 확인한 모니터링은 실제 진행 증명이 아니며 이후에는 저장 증가도 대조한다.

- 2026-09-28 10:46 KST 자동 확인: 배편 `6ec8cc3c-eefc-42f6-b567-6a189b5afa8c`가
  STARTED다. 다른 활성 실행은 없고 API/worker 모두 healthy,
  이미지·컨테이너는 기존 상태를 유지한다. 배포·수집 중단·추가 수집·머지는 하지 않았다.
  `forest-pr44` 자동 확인은 15분 간격으로 유지한다.

- 2026-09-28 09:26 KST PR #44 API 선배포를 완료했다. runtime `ff45aea`, n150 이미지
  `3b77ac7d588e`이며 운영 스키마는 `0015_fuel_statistics_priced`다. 전체 backend 소스
  체크섬과 provider pin을 검증했다. 기존 UI `3b6d220`, parking frontend와 Dagster 실행부·
  제어부는 컨테이너 ID/이미지/재시작 횟수/시작 시각까지 보존했다.
  09:27 HTTPS E2E **365개 통과**(127.8초, 실패·건너뜀·flaky 0). 별도 무재시도 실데이터
  통계 2/7/10일은 8.067/10.179/1.792초, 로그인부터 통계 표시까지 4.593초였다.
  320/375/414/768/1440px 실화면 차트와 넘침을 확인했다. 유가 7일 SQL은 partial index를
  사용해 heap fetch 0·235ms였으나 전체 API 조회의 지연이 모두 해소된 것은 아니다.
  **worker 교체·실수집 검증·PR 머지는 아직 미완료**다. 배편 Dagster run
  `6ec8cc3c-eefc-42f6-b567-6a189b5afa8c`/DB run 19180이 실행 중이고 스냅샷 완료 수가
  75→82로 증가했다. 이 실행을 중단하지 않는다. code-server는 기존 `148a471`이며
  실행부의 오피넷 60초 설정과 새 KRIC pin은 아직 반영되지 않았다.
  `.playwright-mcp/pr44-deploy-worker.sh`와 `pr44-deploy-worker-remote.sh`는 미실행 상태다.
  업로드 전과 daemon 중지 후 활성 실행을 각각 확인하고 없을 때만 worker를 교체한다.
  추가 리뷰 Gauss의 daemon 정지 실패 시 복구 누락·재개 health 미확인 P1 두 건을 수정했고
  모의 실행 8건을 통과했다. 운영 적용·실수집 검증을 뜻하지 않는다. API 선배포 복구는
  별도 모의 실행 3건을 통과했다. 아래 08시 배포 차단 기록은 과거 상태다.

- 2026-09-28 PR #44 `codex/query-collection-reliability`의 코드 후보는 `ff45aea`다.
  KRIC provider PR #6은 count 없는 실제 터미널 27/선박종류 7행 계약으로 범위를 제한한 뒤
  독립 두 리뷰·WSL 117개·CI를 통과해 `2cbe443`으로 머지했다. 소비 pin을 갱신했다.
  통계 deadline/lock, 유가 부분 index·정비 정책, 오피넷 60초 설정 정렬, 배편 개별 네트워크
  실패 격리를 구현했다. CI backend 253/admin 84/frontend 85, WSL 전체 244(선택 PG 3 skip),
  Docker PG 전체 247과 최종 수정분 67, UI Docker 84/85개를 통과했다. 최종 수정의 WSL
  추가 검사는 16개 통과/PG 2개 skip이며 PG 취소·DDL 잠금/복구는 Docker에서 통과했다.
  James(Halley)/Popper(Arendt)는 `ff45aea`를 P0/P1 잔여 없이 재승인했다.
  **n150 배포·live E2E·머지는 미완료다.** 이미지 적재가 300초 상한을 초과해 해당
  `docker load` 클라이언트 PID 1072812만 정확한 명령 확인 후 중단했다. 이미 적재된
  `85ff755` 기반 1.3MB 소스만 얹는 경량 빌드도 120초 상한 내 완료되지 않았다.
  08:18 KST에는 두 작업 프로세스가 없고 최종 운영 이미지도 없는 것을 확인했다.
  I/O pressure full avg10 약 46%, load average 최대 19.54로 공유 서버 부하가 높다.
  API는 기존 `1dd1868`의 정상 응답을 유지한다. daemon 중지·서비스 교체·0015 운영
  migration은 실행하지 않았다. 다른 프로젝트 컨테이너는 변경하지 않았다.
  n150 유가 일반 VACUUM은 180초 상한으로 중단됐고 index cleanup 없는 visibility/analyze는
  10.3초에 완료했다. heap fetch 244,958→36,917이며 전체 index 정비 완료나 안정적 지연 개선을
  뜻하지 않는다. KRIC 48시간·오피넷 8시간 보호는 그대로다.

### PR #45의 별도 Dagster 개선 기록(수집 배포 상태는 위 최신 기록 우선)

- 2026-09-28 `fix/dagster-healthcheck-exec-form`에서 Dagster 세 서비스의 healthcheck를
  exec 형식·`python -I`·`init: true` 계약으로 바꾸고, command에서 Dagster 서비스를 유도하는
  계약 테스트를 추가했다. 아직 미배포다. 반영은 `scripts/redeploy-dagster-services-server14.sh`로
  한다(`docs/runbooks/deployment.md` "Dagster healthcheck·init만 바뀐 반영"). 스크립트는 이미지
  고정 → 렌더링 비교·drift gate → GraphQL 확인 → daemon 정지 → in-flight run 대기(상한 1800초) →
  비교·gate·컨테이너 ID·daemon 정지 재확인 → 파일 교체 → Dagster 세 서비스
  `up -d --no-deps --no-build` 순서로 진행한다. 어디서 멈추든(SSH 끊김·출력 pipe 닫힘 포함) daemon
  컨테이너를 `docker start`로 되살린다. 되돌리기도 같은 스크립트에 옛 파일을 준다.
  당시 `.env.server14`의 `BACKEND_RUNTIME_IMAGE`는 PR #43 배포가 `ab25bf7b`로 바꿔 두었다
  (PR #43은 2026-09-28 `8a34f77`로 main에 머지됐다).
  전체 배포는 지금 대안이 아니다. `deploy-server14-remote.sh`의 `DAGSTER_POSTGRES_URL` 검사
  (`^postgresql://`)가 지금 env 파일(`postgresql+psycopg2://`)을 거부한다.
  forest-admin 배포도 `docker-compose.shared.yml`을 덮어쓴다. 이 브랜치는 #43 머지 뒤 main을
  merge했으므로, 이 변경이 머지된 뒤의 main에서 나온 배포는 새 probe를 유지한다. 그 전의 트리에서
  배포하면 옛 probe로 되돌아간다.
  2026-09-27 11:46Z~19:51Z code-server 정지 조사는 `docs/journal.md` 같은 날짜 항목을 본다.

- 2026-09-28 PR #43 `codex/forest-followups`는 backend `1dd1868`/이미지 `ab25bf7`,
  관리 UI `3b6d220`/이미지 `d187870`으로 n150에 배포됐다. DB 전용 최대 300역 다음 예정
  마커, 버스 빈 날짜/자정 경계, 모바일 전환 시 통계 차트 잘림을 수정했다.
  WSL/Docker·CI·두 독립 적대 리뷰와 최종 HTTPS E2E 365개가 통과했다(5.7분,
  실패·건너뜀·테스트 재시도 0). 실제 통계 수치·canvas, 1440/375px 화면과 불광역
  마커를 확인했다. 최종 증적 커밋 CI·머지 상태는 [PR #43](https://github.com/digitie/kor-travel-transport/pull/43)가 정본이다.
  최초 통계 timeout/429 실패 기록은 보존하며 원인 해결로 취급하지 않는다. 배포 직후
  일부 장소 목록 17~30초, 통계 13~21초 지연과 UI 교체 중 일시 중단은 후속 과제다.
  KRIC 실제 시간표 적재는 아직 0건이며 48시간·오피넷 8시간 보호를 유지한다.

- 같은 날 먼저 n150
  code-server의 709회 연속 health timeout과 repository RPC timeout을 확인했다.
  Dagster의 STARTED/STARTING/CANCELING 작업은 0개이며 실행 subprocess도 없다.
  같은 이미지·컨테이너 복구를 우선하고 KRIC 48시간 보호와 오피넷 8시간 제한은 유지한다.
  같은 이미지·컨테이너로 code-server를 복구해 8개 job과 daemon 정상 상태를 확인했다.
  오피넷 05:10 KST 배치는 화면 데이터 대기 timeout, 항구 기준정보는 `totalCount` 누락,
  배편은 네트워크 오류로 실패했다. 수집 복구와 제공기관 데이터 수집 성공을 구분한다.

- 2026-09-27 `codex/rail-timetable-integration` PR #42의 최종 런타임 `37c7ca5`를
  n150에 배포하고 HTTPS E2E 349개를 모두 통과했다(실패·재시도·건너뜀 0개).
  제공기관 실제 `body` 배열 파싱은 `python-kric-api` PR #7(`7af9f237`)로 수정·머지했다.
  역사 34행/휴일 시간표 344행의 인증 응답을 확인했고 추가 인증 재호출은 하지 않았다.
  forest에는 코드·시간표·운행일 테이블, 48시간 시도 제한, DB 전용 조회와 역 비교
  화면을 추가했다. 위치 파일과 정확히 연결되는 역은 500/1,108개다. 이 변경의
  1차 운영 후보 `66038ad`/UI `b22affb`는 배포·347개 HTTPS E2E를 통과했다.
  추가 실화면에서 역 17곳의 범위 밖 좌표로 용유 선택이 실패해 머지를 보류했다.
  KRIC provider PR #8(`edf6ba49`), 장소 API·UI 방어를 반영한 최종 후보는 `37c7ca5`다.
  공개 파일 1,108행, UI 65개 단위/18개 철도 E2E, 두 리뷰어 승인을 확인했다.
  최종 WSL backend 229개/선택 PostgreSQL 2개 건너뜀, 동일 배포 이미지의 Docker
  PostgreSQL 231개·Alembic check도 통과했다. 실제 용유 선택을 세 번 재검증하고
  1440/375px 화면에서 오류와 가로 넘침이 없음을 확인했다. 최종 증적 커밋의
  CI·머지 여부는 [PR #42](https://github.com/digitie/kor-travel-transport/pull/42)가 정본이다.
  운영 스키마는 `0014`이고 KRIC 인증 배치는 9월 29일 15:04:58 KST까지 보호 대기다.
  시간표·달력·코드 테이블은 아직 비어 있으며 현재 다음 예정 열차가 실제 적재된 것은 아니다.
  일반철도 TAGO provider PR #20(`9ed221e3`)은 머지했으나 현재 키 단일 진단이 HTTP 403이다.
  이용 신청 승인 또는 다른 원인 확인이 필요하며 추가 인증 재시도는 하지 않았다.
  16시 오피넷 정기 수집은 시작 페이지 시간 초과로 실패했다. 빌드 종료 후 같은
  운영 브라우저의 공개 시작 페이지는 2.37초에 복구됐지만 유가 재수집 성공은 아니다.
  8시간 보호를 유지하며 다음 정기 배치 결과를 확인한다.

- 2026-09-27 PR #41의 검색·지도·수집 화면을 n150에 배포했다. backend는 `3a6a1c3`,
  관리 UI는 `79f9181`이다. 배편 DB 전용 5항구 비교, 좌표 없는 항구 검색,
  유종별 가격 마커, 고속/시외버스 2탭·공항·고속도로·16개 수집 영역 메뉴를 추가했다.
  James/Popper는 P0/P1 없이 승인했고, 최종 운영 HTTPS E2E 331개(2.1분),
  WSL/Docker 관리 UI 52개·타입·빌드, PostgreSQL CI 180개가 통과했다.
  실제 가격 패널의 잘림은 운영 화면에서 발견해 별도 재현·회귀 테스트로 고쳤다.
  기존 parking-radar frontend와 Dagster 수집 컨테이너는 재기동하지 않았다.
  최종 증적 커밋의 CI·머지 상태는 [PR #41](https://github.com/digitie/kor-travel-transport/pull/41)이 정본이다.
  도시철도 다음 열차, 일반철도 운행편, 버스 지도 좌표는 아직 미연결이며
  전체 데이터 연동 완료로 취급하지 않는다. 상세 계약은 `docs/architecture/forest-journey-ui.md`를 참고한다.

- 2026-09-26 여객선 운항시간표의 PostgreSQL 저장 전환을 n150에 적용했다. 실행 코드
  후보는 `0d7d292`, Alembic head는 `0013_ferry_timetable_snapshots`다. 오늘 포함 10일을
  유지하고 4시간마다 최대 280건, 호출 간격 30초로 누락 날짜와 당일을 보충한다. 항구
  API는 저장 스냅샷을 먼저 반환한다. 수집 활성화·이미지·release 설정은 운영 환경 파일에
  영구 반영했다. 초기 Dagster run은 `16d839e6-e0e4-4d61-ad35-7d2a5c739614`다.
  749개 항구 전체 수집은 진행 중이며, 소청도(`SEA10010`)의 9월 26일~10월 5일 스냅샷
  10개와 실제 운항 149건을 확인했다. 마지막 날의 제공기관 빈 응답도 저장되므로
  빈 응답과 미수집은 구별해야 한다. 관리 UI는 로그아웃 캐시 경합을 보완한 `6613515`로
  배포했고, 이 버전의 CI와 James/Popper 재리뷰 및 n150 HTTPS live E2E 279개가 모두
  통과했다. 최종 문서 커밋의 CI·머지 상태는 PR #40에서 확인한다. 다음 운영 작업은
  전국 10일 범위의 누락 수와 수집 실행 결과 확인이며, 호출 제한을 낮춰 초기 수집을 가속하지 않는다.

- 2026-09-25 TAGO 고속·시외버스 provider(`python-datagokr-api` PR #18)는 두 독립 적대 리뷰의
  P1/P2를 모두 해소한 뒤 `472c353`으로 병합됐다. transport PR #39는 터미널 기준정보
  `bus_terminal_references`, 72시간 provider 호출 guard를 둔 Dagster 수집, 저장하지 않는
  실시간 시간표 API를 추가했다. 공개 backend에도 `DATA_GO_KR_SERVICE_KEY`를 전달하고
  여객선·버스 시간표 cache의 TTL/LRU 상한을 고정했다. 최신 James/Popper 재리뷰는 모두
  `APPROVE`다. 다음 게이트는 최신 CI와 n150 live E2E, PR 머지다.

- 2026-09-23 `codex/map-marker-density`에서 운영 저장량 확인 뒤 지도 marker 밀도·표현과
  휴게소 기준정보 수집을 보완 중이다. 운영 DB의 주유소는 11,829건(좌표 11,823건), 유가
  스냅샷은 258,247건이다. 마지막 유가 수집 실패는 Playwright 응답 30초 timeout이었고,
  `python-opinet-api#19`의 60초 대기 provider pin 및 forest 기본/예제 설정으로 보완했다.
  shared Compose fallback도 60초로 고쳐 code default가 환경변수에 의해 다시 덮이지 않도록
  contract test를 추가했다. Popper 리뷰 P1에 따라 n150 배포도 stage-only 뒤 backend·Dagster
  네 서비스만 재생성하는 전용 경로로 분리해 parking-radar frontend를 건드리지 않는다.
  이 경로는 candidate image의 Alembic `migrate`와 `current=head` 확인을 먼저 통과해야 한다.
  이 변경은 재시도·수집 빈도를 늘리지 않는다. 철도 기준정보 flag를 활성화하고 즉시 실행해 1,108건(좌표
  1,107건)을 적재했다. 공항은 기존 5분 주기 수집이 14곳을 저장하고 있었지만 지도 좌표
  결합 경로가 없어 표시되지 않았으므로, `python-krairport-api`의 번들 WGS84 좌표와
  결합한 저장 장소 응답·전용 SVG marker를 추가했다. 공항 marker/popup은 최신 주차장 수,
  가용면·전체면·관측시각도 저장 snapshot에서 즉시 읽는다. 항구는 TAGO가 `totalCount` 없이
  전량을 반환하는 정상 응답을 주므로 `python-kric-api` provider 보완을 pin 한 뒤 재수집한다.
  휴게소도 기존에는 저장 table이 없었다. `rest_area_references` migration과
  `rest_area_reference_collection_job`을 추가해 `python-krex-api` async 기준정보를 3일
  간격으로 저장하며, 설정 flag를 켜기 전에는 provider 호출을 하지 않는다. 지도는
  종류별 400/750/1,000곳, 60초 viewport cache, 중복 viewport request 차단으로 전환했고,
  주유소에는 유종·가격 label, 네 장소 종류에는 개별 SVG marker를 제공한다. backend
  계약·수집·Dagster WSL 테스트 7건은 통과했다. 다음 한 작업은 frontend type/build,
  Docker 검증과 n150의 기준정보 flag·수집 상태 확인이다.

- 2026-09-22 `codex/forest-experience`는 병합된 PR #36 (`46f29da`)에서 분기했다.
  교통·유가를 하나의 저장 통계 화면으로 통합하고, 고속도로·유가·수집 source 코드를
  사람이 읽는 명칭과 Apache ECharts 그래프로 바꿨다. 열차·도시철도와 배편을 독립 화면으로
  분리했고 배편 시간표는 사용자가 항구를 선택할 때만 실시간으로 읽는다. 지도는
  `digitie/maplibre-vworld-react@69abf9c`의 선언형 VWorld React 컴포넌트로 전환했으며,
  local tarball과 submodule revision을 함께 고정했다. Next.js 16.3.5/React 19.3.0
  migration, WSL lint·19개 단위 테스트·production build, backend 관리 API 계약 5건,
  깨끗한 Docker image build를 통과했다. James/Popper 적대 리뷰의 P1(통계 loading E2E
  문구, 지도 키보드 marker, 전체 철도 검색, 항구 요청 경쟁 상태)을 보완했다. 마지막
  Popper P1인 지도 기본 1,000건 공평 분배도 종류별 명시 요청으로 제거했다. 최종 재리뷰가
  지적한 넓은 범위의 대량 렌더링은 viewport bbox API와 `total`·`truncated` 안내, zoom별
  종류당 100/200/300개 예산(전체 최대 900개)으로 보완했고, VWorld 타일 오류는 장소 선택
  상태와 무관하게 화면 오류 상태로 노출한다. 항구 시간표의 서로 다른
  cache miss는 기본 30초 provider 보호 간격을 적용하며, 관리 proxy는 `Retry-After`를
  보존한다. API 39개, 관리 경계 5개, frontend 단위 19개, lint·type-check·production build,
  clean Docker build가 통과했다. keyboard marker provider 변경은 병합된
  `maplibre-vworld-react` PR #27에 포함됐다. Popper P2인 numeric 좌표 bbox index와 legacy
  `kind` 없는 목록의 균등 반환은 별도 성능/API 계약 task로 남겼다. 다음 순서는 수정 CI·최종
  재리뷰, n150 HTTPS live E2E, forest PR 머지다. n150의 오래된 checkout에는 Next 16
  `proxy.ts`와 충돌하는 legacy `middleware.ts`가 남아 있었고 첫 Docker build는 재기동 전
  안전하게 중단했다. deploy script가 archive에 없는 정확한 stale path만 제거하도록 보완한
  후보로 다시 CI·배포를 수행한다. 첫 live E2E는 Windows CRLF browser key의 trailing
  carriage return로 VWorld custom protocol이 fallback을 사용한 것을 발견했다. n150 env의
  line ending을 정규화해 WMTS HTTP 200을 확인했고, 느린 통계 E2E는 실사용 hydration을
  고려한 상태 기반 계약으로 보완 중이다. provider custom protocol의 fallback 오류도
  `vworld-tile-error` event로 화면에 표시해 타일 실패가 숨지 않도록 보완했다. n150의
  273건 live E2E가 발견한 제공 영역 밖 `200/XML FileNotFound`는 provider PR #28에서
  정상 fallback으로 분리했고, submodule·vendor tarball·SRI까지 새 revision으로 고정했다.
  실제 `200 image/png`가 로드돼도 MapLibre가 source-level error event를 내는 경우는
  provider의 fetch 실패 event와 구분해, HTTP status가 확인된 native 오류만 UI banner로
  올리도록 보완했다.
  `67d17a3` n150 배포본의 live E2E는 외부 VWorld tile 접근 실패 경고와 통계 6일 cold
  request의 단발 504로 267/273만 통과했다. 전자는 외부 공급자 접근 불가에도 fallback과
  명시 경고를 허용하는 지도 E2E 계약으로, 후자는 502/503/504의 제한 재시도로 보완했다.
  type-check와 frontend unit 19건은 재통과했고, 다음 순서는 수정 CI·n150 동일 SHA
  live E2E 재실행·PR 머지다.
  frontend clean install, type-check, 19개 unit test, Next production build가 통과했으며,
  다음 순서는 이 후보 CI·James/Popper 재리뷰·n150 273건 live E2E·PR 머지다.

- 2026-09-22 `codex/forest-map-view`의 Draft PR #36은 최신 원격 후보를 기준으로
  n150 live E2E에서 발견한 공개 gateway 재생성·통계 cache 후속 보완 중이다. 공개 268건
  HTTPS E2E는 전체 3일 통계의 cold read 504와 순간 DNS 해석 실패 2건으로 265건만
  통과했다. 원본 고속도로 관측을 5분 사전 집계로 읽고 시작 경계만 원본으로 정확히 보정하는
  migration `0010_forest_five_minute_stats`를 추가했다. 고속도로 수집은 최근 두 시간
  bucket과 이번 수집의 오래된 정정 bucket을 재구축하며 SQLite 테스트는 빈 집계에서 원본
  fallback을 사용한다. James/Popper
  적대 리뷰의 P1에 따라 cache miss를 키별 single-flight와 LRU 128개 상한으로 보완했고,
  정적 OpenAPI도 재생성했다. 서로 다른 cache key의 90일 집계 병렬 폭주는 전역 semaphore
  두 개로 제한했다.
  KRIC 철도 기준정보는 Dagster의 매일 03:00 KST due 평가와 마지막 성공 기준 48시간
  gate로 제한했고, 항구 시간표는 KST 날짜 범위·요청 병합·제공기관 429 음성 캐시를
  적용한 실시간 전용 조회로 유지한다. Docker 회귀 fixture는 운영 `DATABASE_URL`을
  읽지 않고, 명시적 `TEST_DATABASE_URL`과 안전 표지 없이는 PostgreSQL을 사용하지 않는다
  (운영 경로는 PostgreSQL 전용). 지도는 MapLibre 레이어·클러스터만 사용해 대량 DOM
  marker를 만들지 않으며, native 장소 목록으로 키보드·스크린리더 선택 경로도 제공한다.
  항구 전환은 진행 중 시간표 요청을 취소한다. 공개 gateway는 bind mount allowlist 변경 때
  전용 세 서비스만 강제 재생성하고, 저장 통계는 기본 60초 cache를 사용한다. 다음 순서는
  최신 SHA의 CI와 James/Popper 독립 재리뷰 → n150 재배포·268건 HTTPS live E2E → PR
  머지다.

- 2026-09-22 KRIC 인증키를 수령했고, 제공기관 권고에 맞춰 rail reference Dagster schedule을
  매일 03:00 KST due 평가와 마지막 성공 뒤 실제 48시간 gate로 변경 중이다. 인증 OpenAPI는
  전국 역·열차 반복 수집에 넣지 않는다. 공식 역사 코드 XLSX로 최소 파라미터를 확인했으며,
  오늘의 승인 operation 검증은 오류 envelope로 끝나 추가 재시도를 중단했다. 다음 허용
  시점에는 공식 sample 코드(`KR/1/135`, `01/A1`)로 operation별 한 번씩 재검증하고
  provider 오류 분류를 보완한다.

- 2026-09-22 `codex/forest-map-view`에서 주유소·역·항구 지도와 저장 장소 API를 구현 중이다.
  항구 좌표는 키 없는 해양수산부 항만가이드라인 CSV에서 RustFS 보관 후 연결하고, 시간표는
  실시간 요청만 허용한다. 다음 단계는 Docker/HTTPS UI 검증, 적대적 리뷰, provider와 forest
  PR의 CI·머지다.

- 2026-09-22 `codex/forest-dashboard-performance`은 n150에서 7일 통계가 약 3.9초,
  수집 상태가 30ms인 것을 측정했다. 대시보드는 빠른 저장 상태·돌발을 먼저 표시하고,
  통계는 독립 패널로 늦게 반영하며 60초 session cache를 사용하도록 보완했다. 느린 통계가
  수집 상태 화면을 가로막지 않는 Playwright 계약을 추가했다. Docker build와 n150 live
  E2E, CI·적대 리뷰 뒤 별도 PR로 머지한다.

- 2026-09-22 `codex/forest-admin-e2e-expansion`은 병합 뒤 n150 HTTPS UI E2E를
  260개 운영 행렬로 확장 중이다. 재현된 관리 proxy 10초 abort/`502`를 공개 gateway와
  같은 30초 timeout으로 보완했다. route-filter 통계의 public `504`에는 covering index
  migration `0008`을 추가했다. 두 적대 리뷰는 P0/P1 없음으로 결론냈고, P2로 받은
  공격 Origin CSRF 검증과 invalid concurrent index 복구 문서를 반영했다. n150 backend
  migration 배포와 260개 HTTPS live E2E(260/260, 2분 18초), backend/frontend/admin CI를
  모두 통과했다. 별도 PR #34는 Draft 해제·squash merge만 남았다.

- 2026-09-22 `codex/forest-admin` PR #33 후보 `92cb128`은 n150에 전용 API
  `12301`, Dagster `12302`, UI `12305`로 배포됐다. backend health SHA 일치와
  7일 통계 `2.50초`를 확인했다. HTTPS browser E2E가 발견한 로그아웃의 internal HTTP
  redirect와 Dagster CSRF 기대값을 보완 중이므로, 이 후속 패치를 CI·두 적대적 리뷰·live
  E2E에 다시 통과시킨 뒤에만 머지한다.

- 2026-09-22 `codex/forest-admin`에서 weather admin과 같은 인증된 server-side proxy
  구조의 forest 전용 운영 UI를 구현 중이다. 기존 `parking-radar` frontend/Compose는
  변경하지 않는다. 새 독립 Compose project는 public API `12301`, Dagster `12302`, UI
  `12305`를 사용한다. Manager ADR-48의 사전 정의된 monitoring 포트는 Prometheus
  `12102`, cAdvisor `12103`, Grafana `12104`이며, 이 전환과 n150 live E2E가 다음
  배포 게이트다.

- 2026-09-22 현재 `codex/shared-db-dagster`의 PR #32는 최신 후보를 n150에 배포한 상태다.
  외부 live E2E가 KREX 동일 관측 시각의 행에서 과거 `collected_at`을 읽는 정합성 문제를
  발견했다. 수집 성공 때 동일 행의 수집 run·원본 값·수집 시각을 갱신하도록 보완하고,
  WSL 회귀 검증을 통과했다. 이 후속 커밋의 CI, James/Popper 재리뷰, live E2E를 모두
  통과한 뒤에만 PR을 머지한다.

- 현재 후보는 `e8ad95f` 이후 적대적 리뷰 P0/P1을 보완하는 후속 커밋이다. Manager bootstrap PR #381이 병합·n150 재설치됐고,
  forest application/Dagster 전용 shared DB와 RustFS raw bucket이 준비됐다. legacy
  history의 final dump/restore·count/watermark 검증도 끝났으며 receipt가 배포 전제조건으로
  남아 있다. runtime은 Manager Weather 정본과 동일한 host-network로
  `127.0.0.1:11000` PostgreSQL과 `127.0.0.1:12101` RustFS에 접근한다.
- n150에 `e8ad95f`을 배포해 application/Dagster metadata migration, backend, code-server,
  webserver, daemon, gateway, frontend가 모두 정상 기동한 것을 확인했다. `/health`의
  release SHA가 후보와 일치하고, code-server/webserver는 loopback 전용, gateway는
  무인증 요청에 401을 반환한다. 이번 보완은 cutover candidate staging/n150 direct deploy,
  legacy rollback env 보존, gateway loopback bind, 공항 수집 advisory lock의 전용 connection
  소유권을 추가한다. 다음 한 작업은 이 후보를 배포한 뒤 CI·두 적대적 리뷰·live E2E를
  통과시켜 PR #32를 머지하는 것이다.
- 현재 브랜치는 `codex/shared-db-dagster`다. 운영 scheduler 분리, 3일 주기 철도·여객항구
  기준정보 Dagster job, RustFS 원본 참조, shared PostgreSQL compose overlay를 구현했다.
  `python-kric-api#3`은 CI와 두 적대적 리뷰를 통과해 `6ed5ace`로 병합됐고, pagination 보강 PR #4의
  `cd01fbc`를 forest가 고정한다. 그
  commit을 고정한다. 항구 시간표는 DB·raw response에 저장하지 않는 실시간 조회 계약이다.
  `python-kric-api#4`의 bounded pagination 병합 SHA `cd01fbc`를 고정했다. 여객항구 기준정보 job은
  Manager RustFS/DB bootstrap이 준비된 뒤에만 활성화할 수 있다.
- 최신 검증은 새 `python-kric-api@cd01fbc` 환경의 WSL backend 138개 통과/1개 live skip, 새 image와
  `0006` migration을 적용한 Docker backend 139개 통과다. shared overlay `docker compose config`와
  shell syntax 검사는 통과했다. 공용 DB 전환은 검증 없는 기동을
  금지하며, legacy history final dump/restore·count/watermark 검증과 Dagster metadata migration
  one-shot을 요구한다. 다음 작업은 provider PR #4 병합·pin 갱신, Manager의 forest app/Dagster
  전용 role·DB와 RustFS bucket bootstrap PR, 이어서 feature REST와 항구 실시간 시간표 endpoint 구현이다.

- 이 작업의 목표는 `kor-travel-forest`를 국내 여행용 통합 교통정보 라이브러리/API로
  운영하는 것이다. provider에서 데이터를 주기적으로 수집해 PostgreSQL에 저장하고,
  저장 자료를 외부 OpenAPI와 내부 통계로 즉시 제공한다.
- T-040에서 `python-krex-api` 고속도로 소통·돌발과 최신
  `python-opinet-api` Playwright 주유소·유가 수집/저장/API/통계를 구현했다. WSL2
  백엔드 전체 테스트는 통과했다. 최신 보강에서는 DB 실패 실행의 durable 상태,
  RFC7807 OpenAPI 계약, 활성 live 소스의 실제 저장·최신성 E2E 검증을 추가했다.

- 기준일: 2026-09-20
- PR #30은 `7d1ad37460acd04e1f4efdc48d53e3b0021f6120`으로 머지·배포됐다.
  OPINET #18/KREX #16도 머지 완료. 구현·머지 완료 항목은 T-040으로 보관하고
  KRIC/확장 조사(T-041), 운영 후속(T-042)을 분리했다. 아래 미머지 표현은 과거 이력이다.
  머지 SHA 승격 배포 시 소통 run13623이 `collection cancelled`로 종료돼, 19분 안전
  예약(00:30:36 KST)을 보존한 자연 회복 확인이 남았다. 이 상태의 E2E는15개통과/1개실패다.
  KRIC 공식 목록·상세 명세와 신청 보고서/확장 조사 초안을 작성했다. KRIC 로컬 clone은
  끝났지만 라이브러리는 아직 미구현이며 승인 키 실검증도 하지 않았다.
- 최신 검증: 런타임 `f7987b2d8858e83b2a602ac70cdcd5b5a4902d6b`의 WSL/Docker
  PostgreSQL 백엔드 각각 130개, 프론트 각각 85개와 타입/build가 통과했다. n150 배포와
  공개 health SHA 일치, 설치 OPINET `39e7acc`의 초기 탐색/종료(지역 조회 0회)를 확인했다.
  유가 59,035건과 다음 07:05:20 KST 예약은 보존됐다. 배포 직후 WSL E2E 첫 주차 표시의
  timeout 실패(15개 통과/1개 실패)를 보존했으며, 이후 동일 SHA GitHub push/PR CI의
  backend/frontend/live-e2e는 모두 통과했다. 아래는 이 최종 검증에 이른 진행 이력이다.
- 작업 브랜치: `codex/forest-collection-openapi`, Draft PR #30.
  기존 검증 런타임은 `50c9cd42d2f7a071f216d815e9bbce94546383ca`이며 현재 후보는
  후속 OPINET `39e7acc` pin과 검색 문맥 API 설명·통합 회귀를 추가한 상태다.
  n150 최종 배포는 `15d46a9a223827c7732d984f73822fbe7e15712e`이며 공개 `/health`의
  SHA 일치와 DB 정상 상태를 확인했다. 이 배포의 런타임은 위 `50c9cd4`와 동일하다.
  형제 provider 수정 PR은 KREX #16(`adda287`), OPINET #18(`39e7acc`)이다. 앞선
  `1601ef3`의 실제 수집 후 최종 리뷰에서 지역 간 동일 UID 가격 소실 경로를 재현해
  provider의 전역 병합으로 보완했고 통합 의존성을 새 SHA로 고정했다. 통합 최종 리뷰의
  추가 P1을 `af26362`/`02545fe`에서 보완했으며, 소스별 DB transaction 격리를 추가해
  검증을 완료했다. 기존 candidate의 WSL 백엔드 전체 125개가 통과했고 격리 보완 후에는
  실제 PostgreSQL NOT NULL 오류를 이용한 집중 테스트 4개 및 최종 전체 128개가 통과했다.
  고속도로 소통/돌발의 독립 성공·backoff, skip 기록의 실패 은폐 방지, 유효 가격 없는
  OPINET 실패 처리, RFC7807 500 및 JSON 프록시 body timeout을 보강한다.
  수정 프론트 WSL 전체 80개/타입 검사/build와 Docker 80개 통과. 두 reviewer가
  `50c9cd4` 코드의 P0/P1 없음으로 판정했다. James는 코드 승인, Popper는 전국 유가
  운영 게이트 미완료로 최종 승인을 보류했다. Docker 백엔드 128개도 통과했으며
  해당 런타임의 최종 n150 배포도 완료했다. 배포 SHA를 고정한 WSL 공개 live E2E는
  15개 통과/1개 실패했다. 실패는 `opinet_browser.last_error=collection_failed`로,
  소스 준비 상태 검증에서 멈춰 후속 교통/유가 조회·통계 검증에는 도달하지 않았다.
  이후 승인된 복구 실행과 강화 E2E는 아래와 같이 성공했다. 최종 후보 배포/CI 검증 전으로
  PR은 아직 미머지다.
  n150 실제 첫 KREX 성공은 소통 8,370건·돌발 80건이고, 다음 주기 수집과 공개 통계까지
  확인했다. 이는 전국 OPINET 성공 증적과 별개다.
  사용자 승인으로 22:23:21 KST에 예외 OPINET 전국 수집 run 13556을 1회 시작했다.
  기존 상태는 보호 receipt로 백업했고 기존 오류를 삭제하지 않았다. run 13556은
  23:12:02 KST에 success 완료, DB 기준정보 11,807곳/가격 59,035건/양수 29,426건을
  새 세션에서 확인했다. 다음 예정은 9월 20일 07:05:20 KST로 확정됐다.
  강화 E2E `308b278`을 배포 SHA `15d46a9`에 고정한 실행도 16개 모두 통과했다.
  별도 최신성 점검에서 20:31 KST 공개 소통 API의 최신 관측은 19:52 KST로 남아 있었다.
  새 공급자 연결에서도 같은 응답 시각을 확인했다. 수집 성공만으로 실시간 자료가
  갱신됐다고 간주하지 않는다. 22:25 KST에는 관측이 22:20 KST로 갱신됨을 확인했다.
  추가 E2E 보강은 관측/저장 시각 모두 15분 이내·미래 60초 이내를 요구한다. 회귀를
  포함한 프론트 WSL/Docker 85개, 타입/build와 두 코드 재리뷰를 통과했다.
- 다음 한 작업: main 배포 후 소통 수집의 자연 회복과 최종 E2E/CI를 확인한다.
  이후 KRIC provider 구현과 확장 조사 문서 리뷰를 이어간다.
- `digitie/kor-travel-airport`(구 `digitie/parking-radar`) PR #2~#28 모두 **MERGED**
  상태다. 이 세션에서 다룬 마지막 코드/운영 PR은
  [#28](https://github.com/digitie/kor-travel-airport/pull/28)(UI 밀도 개선,
  T-039)이다.
- **완료된 initiative**: shadcn/ui 전환 + 과거 자료 조회 기능 + Hallmark
  재감사/재설계(계획 `C:\Users\digit\.claude\plans\iridescent-finding-parasol.md`)
  + UI 밀도 개선(T-039, 별도 계획 문서 없이 직접 요청).
  T-033(shadcn 기반 도입)·T-034(button/card/table/alert/confirm-dialog 치환)·
  T-035(라우트 기반 앱 셸)·T-036(과거 자료 조회 기능)·T-037(Hallmark audit)·
  T-038(Hallmark redesign)·T-039(UI 밀도 개선) 전부 완료·배포·live E2E 검증까지
  끝났다. 현재 진행 중인 작업은 `docs/tasks.md`의 T-041/T-042다.
  - **T-039에서 새로 배운 것**: (1) "레이아웃이 비효율적"처럼 모호한 사용자
    피드백은 코드만 읽어서는 특정하기 어렵다 — 브라우저 확장이 연결 안 될 때는
    Playwright를 라이브 사이트에 직접 붙여 스크린샷으로 확인하는 게 코드
    추측보다 훨씬 빠르고 정확했다(이번 세션 내내 `mcp__claude-in-chrome__*`가
    연결되지 않은 상태였다). (2) 좁은 화면에 여러 텍스트 필드를 압축할 때는
    테스트에 쓴 표본 데이터가 아니라 실제 운영 데이터의 최댓값(길이·구분자
    위치)을 반드시 확인할 것 — 청주공항의 짧은 이름으로 검증하고 끝냈다면
    인천공항의 13자 주차장명(`T1 장기 P1/P2/P3/P4 주차타워`)에서 서로 다른
    주차장이 구분 안 되는 실사용 버그를 놓쳤을 것이다(hostile review가 잡음).
    (3) 새 UI가 기존 공유 CSS 클래스(`.action-stack`)를 재사용하면 그 클래스가
    다른 컨텍스트에서 이미 갖고 있는 반응형 규칙까지 같이 상속된다 — 공유
    클래스에 새 용도를 얹기 전에 기존 모든 사용처와 각자의 breakpoint 규칙을
    확인할 것.
  - **T-038에서 새로 배운 것**: (1) Hallmark 감사 지적을 그대로 코드로 옮길 때도
    새 버그를 만들 수 있다 — `.control-band` 브레이크포인트를
    `max-width: 64rem`으로 고쳤다가 Tailwind `lg:`의 `min-width: 64rem`과
    정확히 1024px에서 겹치는 새 overlap 버그를 만들었다(둘 다 경계값 포함이라
    같은 값을 쓰면 항상 겹친다) — `63.9375rem`처럼 한 스텝 아래 값을 써야
    진짜 배타적 구간이 된다. (2) `aria-live`는 "속성을 붙이는 것"이 아니라
    "상시 마운트된 엘리먼트의 내용을 바꾸는 것"이 핵심이다 — 이미 최종 내용을
    가진 채로 마운트되는 엘리먼트에 `aria-live="polite"`를 붙이는 건 스크린
    리더 announce를 보장하지 않는다(브라우저/AT마다 다름). 이 실수는
    `history-view.tsx`의 기존(이미 hostile-review를 거친) 패턴을 그대로 베낀
    데서 나왔다 — "이미 리뷰를 거친 기존 코드"도 검증 없이 복제하면 안 된다.
    (3) 디자인 감사가 지적한 minor(예: "클릭이 하나 더 필요함")를 고치기 전에
    그 UI가 무엇을 보호하는지 확인할 것 — `/backup`의 기본-접힘은 UX 결함이
    아니라 인증 없는 파괴적 관리 UI의 유일한 상호작용 게이트였다. 이 세션은
    hostile review가 지적하기 전까지 이걸 놓쳤다.
  - **T-036에서 새로 배운 것**: (1) 계획서에 적힌 API 대상(`/v1/parking/history`)이
    실제로 프론트에서 전혀 안 쓰이는 걸 조사로 발견했다 — task를 시작하기 전에 항상
    "이 endpoint를 실제로 누가 호출하는지" 먼저 확인할 것, 계획 문서가 최신이라고
    가정하지 말 것. (2) hostile review 지적을 무조건 수용하지 말고 재현해서 검증할
    것 — Popper의 P0(`build_time_series` 앵커 버그)는 직접 재현해 실제 버그로
    확인했지만, James가 같이 지적한 `toDateKey()` 자체의 타임존 버그 주장은 5개
    타임존으로 직접 재현 시도한 결과 사실이 아님을 확인하고 그 부분은 고치지
    않았다(반대로 James가 지적한 `disabled` 범위 비교 쪽 타임존 버그는 진짜였다 —
    같은 리뷰 안에서도 finding별로 따로 검증해야 한다). (3) 상대(`days`) 조회용으로
    설계된 시계열 버킷 함수(`build_time_series`)를 명시적 날짜범위 조회에 재사용할
    때는 "버킷 배치 기준점"이 암묵적으로 "최신 관측 시각"에 고정돼 있는지부터
    확인할 것 — 수집 공백이 있으면 조용히 잘못된 기간의 데이터를 반환할 수 있다.
    (4) react-day-picker(mode="range")는 클릭 1번으로 `{from, to}`를 모두 채운다
    (같은 날짜로) — "선택 완료 시 자동 닫기" 같은 로직을 짤 때 `from !== to`까지
    확인하지 않으면 첫 클릭만으로 팝오버가 닫혀버린다(실제로 이 버그를 만들었다가
    되돌렸다). 또한 react-day-picker는 선택이 바뀔 때마다 day-grid DOM 노드를
    리마운트하므로, 첫 클릭 전에 캡처해둔 두 번째 버튼 참조는 첫 클릭 후 detached된다
    — 테스트에서 두 번째 요소는 항상 재조회해야 한다.
  - **T-034에서 `<select>`/`ResponsiveSection`의 `<details>`/daily-flight-overlay의
    토글·체크박스는 의도적으로 안 건드렸다** — 기존 테스트가 native DOM 구조
    (`getByDisplayValue`, `<summary>` 클릭+`open` 속성, `aria-pressed`)에 의존해서다.
    T-035에서 라우팅이 실제로 바뀌었고 `ResponsiveSection`/`mobile-disclosure`
    패턴 자체가 없어졌지만(각 라우트가 자기 콘텐츠만 보여주므로 접이식 섹션이 불필요),
    `<select>`는 여전히 native로 남아 있다(AppShell의 공항/주차장 선택) — 그대로 유효한
    판단이다.
  - **로컬 검증 시 반드시 `npx tsc -p tsconfig.test.json --noEmit`도 같이 돌릴 것**
    (기본 `tsc --noEmit`은 `tests/`를 제외해서 안 잡힘) — T-034에서 이걸 놓쳐 CI에서
    한 번 걸렸다(`frontend` job이 정확히 이 명령을 실행함).
  - shadcn CLI(`init`/`add`)가 `globals.css`/`layout.tsx`를 자동 편집할 수 있으니
    (T-033에서 겪음: 기존 `--muted`/`--accent`/`--radius` 덮어쓰기, Geist 폰트 주입,
    Tailwind Preflight의 헤딩 bold 제거) 새 컴포넌트 추가 때마다 diff를 재확인할 것.
  - **T-035에서 새로 배운 것**: (1) 데스크톱/모바일을 CSS-only 동시 렌더링(`hidden
    lg:block`/`lg:hidden`)으로 바꾸면 RTL 테스트의 singular 쿼리(`getByRole`/
    `findByText`)가 "여러 개 찾음"으로 깨진다 — `getAllBy*`/`findAllBy*`로 바꾸거나
    `within()`으로 특정 nav를 스코프해야 한다. (2) 이 저장소의 `live-e2e` CI job은
    PR별 preview가 아니라 **실제 n150 운영 배포**(`pr.digitie.mywire.org`)를 대상으로
    돈다 — 새 라우트를 추가하는 PR은 머지 전 CI에서 항상 404로 실패한다(PR #18/#20/#22
    전부 동일 패턴, backend/frontend만 통과하면 머지 진행). (3) live E2E의
    `collector-status.last_run.status`를 `"success"`로 단언하는 기존 테스트는 실제
    운영 스케줄러가 `success`/`partial_success`를 주기적으로 오가서 실패할 수 있다 —
    코드 문제가 아니라 실시간 외부 API(KAC/인천) 특성이다. 보통 다음 스케줄러 사이클
    (3분 이내)에 `success`로 돌아오지만, 2026-09-06 재검증 때는 13분·5사이클 연속
    `partial_success`가 관측된 적도 있다(`raw_response_count`는 3으로 정상 — 소스
    자체는 다 응답하지만 그 중 일부 lot이 간헐적으로 실패). 여러 번 재시도해도 계속
    실패하면 코드 회귀가 아니라 실시간 데이터 상태이니 이 단언을 느슨하게(예:
    `["success","partial_success"]`에 포함되는지) 바꾸는 걸 별도 task로 고려할 만하다
    — 지금은 손대지 않았다. (4) **hydration 타이밍 레이스**: 클라이언트 라우트 전환
    직후 곧바로 다른 요소를 클릭하면(예: 탭 전환 직후 "더보기" 클릭) 로컬의 빠른
    연결에서는 안 드러나다가 CI 러너처럼 지연이 큰 환경에서만 클릭이 조용히
    무시되는 경우가 있다 — Chrome DevTools Protocol
    (`context.newCDPSession(page)` + `Network.emulateNetworkConditions`)로 실제
    네트워크를 로컬에서 스로틀링해 재현할 수 있다. 이런 클릭은
    `expect(async () => { await el.click(); await expect(result).toBe(...); }).toPass()`
    로 감싸 "효과가 실제로 나타날 때까지 클릭 자체를 재시도"하게 만들어야 한다(단순
    `.click()` 뒤 단언만 재시도하는 것으로는 해결 안 됨 — 클릭 자체가 무효였으므로).
- 저장소 식별자가 `parking-radar` → `kor-travel-airport`로 개명됐다(PR
  [#15](https://github.com/digitie/kor-travel-airport/pull/15), ADR-007). 배포되는
  웹앱 브랜드/백업 파일명/쿠키 키는 계속 `parking-radar`다 — `CLAUDE.md` §1 참고.
  n150 앱 디렉터리도 `/home/digitie/apps/kor-travel-airport`로 이미 이동 완료됐고,
  이 세션에서 n150 컨테이너 실사(`docker compose ps`)로 재확인했다.
- n150 SSH 접근: 이 저장소를 여는 Windows 로컬 세션(Git Bash)에는 n150용 SSH 키가
  등록돼 있지 않다. **WSL(`wsl.exe -e bash -lc '...'`)에는 `digitie@192.168.1.14`
  접근이 이미 되어 있으므로, `scripts/deploy-server14.sh`를 포함한 모든 n150 SSH
  작업은 WSL을 경유해서 실행한다.**
- `docs/tasks.md`의 진행 중 백로그: `T-037`~`T-038`(Hallmark audit → redesign, 위
  initiative 참고). `T-029`/`T-031` 등 이전 세션 항목은 모두 완료·머지·live 검증까지
  끝나 있다.
- 운영 호스트 `192.168.1.14`의 별칭을 "server14"/"14번"에서 "n150"으로 통일했다(PR
  [#12](https://github.com/digitie/parking-radar/pull/12)). IP·실제 파일명은 그대로다.
- n150에 `vm.swappiness=10`을 영구 적용했다(`/etc/sysctl.d/99-parking-radar-swappiness.conf`).
  4코어에 load average 30대, swap 거의 꽉 참, 컨테이너 42개(대부분 다른 프로젝트) 상태였고,
  parking-radar 자체 문제가 아니라 호스트 공유 용량 초과로 판단했다. 근본 해결(코어
  증설/다른 프로젝트와 용량 조정)은 여전히 미해결.
- `scripts/n150-backup-cron.sh`를 n150의 crontab에 등록해(3일마다 03:00 KST) PostgreSQL
  dump 자동 생성을 활성화했다. dry-run으로 실제 백업 생성 확인 완료.
- PR #3(`T-030`) 검증 중 발견한 두 버그(krairport의 KAC HTTPS 스킴 버그,
  `parse_kac_fee`의 SCREAMING_SNAKE_CASE 필드명 버그)는 모두 수정·머지 완료.
  `docs/adr/004-*.md` "후속" 참고.
- PR #4(`T-032`)로 PostgreSQL이 `docker-compose.db.yml` 별도 스택으로 분리됐고, n150
  운영 데이터도 기존 named volume을 재사용해 실제로 마이그레이션 완료했다(백업 확보 후
  무손실 전환, `parking_snapshots` 56,039건 확인).
- PR #5(ADR-005)로 `/health`를 제외한 모든 백엔드 라우트가 `/v1` prefix로 이동했다
  (무-호환 clean-cut). RFC7807 에러 포맷 통일, `scripts/export_openapi.py` →
  `docs/openapi.json` 기계 정본 추가. hostile review(Popper)에서 발견한
  `RequestValidationError` RFC7807 미적용, `scripts/verify_cutover.py`의 target(n150)
  호출 버저닝 누락도 같은 PR에서 수정했다. `{data, meta}` envelope는 명시적으로 범위
  밖(ADR-005 "후속"). n150 배포·live 검증 완료(`release_sha=03bd6f3`).
- PR #7(ADR-006)로 공휴일 수집을 `python-kasi-api`(`kasi`)로 옮겼다. hostile review
  P0/P1 없음. n150 배포·live 검증 완료(`release_sha=986d64e`,
  `GET /v1/holidays/summary` 실 KASI 데이터 확인).
- PR #9(`T-031`)로 `test_cutover_guards.py`가 Docker 컨테이너 안에서
  `ModuleNotFoundError`로 깨지던 사전 버그를 고쳤다(`sys.path` 계산이 로컬 repo-root
  깊이를 하드코딩한 것이 원인). WSL/Docker 양쪽 `82 passed`.
- PR #10(`T-029`)으로 ADR-004의 마지막 범위(비행편)를 완료했다. KAC ODCloud
  (`FlightStatusListDTL`)는 krairport에 없던 endpoint라, 형제 저장소
  `python-krairport-api`에 `KacClient.flight_status_detail_raw_items()`를 새로
  추가했다(별도 PR [python-krairport-api#7](https://github.com/digitie/python-krairport-api/pull/7),
  커밋 `cbe4d13`). IIAC는 krairport의 기존 `iiac_raw_items`가 endpoint와 정확히
  일치해 라이브러리 수정 없이 전환했다. hostile review(Popper)가 지적한 rate-limit
  backoff 비대칭(비행편은 페이지 조회마다 즉시 호출되므로 5분 주기 수집보다 위험도가
  높음)을 반영해 `KrairportRateLimitError`를 `status: "rate_limited"`로 구분하고
  `upstream_rate_limit_backoff_seconds` 동안 캐시하도록 고쳤다. n150 배포·live 검증
  완료(`release_sha=9961579`, KAC(`GMP`)/IIAC(`ICN`) 양쪽 `/v1/flights/status`가 실
  서비스 키로 `status=success` 반환).
- 운영 원본(레거시, 재배포 금지): `digitie@192.168.1.13:/home/digitie/apps/parking-radar`
  — 여전히 구 unversioned API를 서비스한다. `scripts/odroid-status.ps1`은 의도적으로
  버저닝하지 않았다.
- 운영 대상: `digitie@192.168.1.14`
- n150 공개 포트 (T-032 이후): API `14001`, web `14002`, DB `14000`(loopback 전용, 별도
  컨테이너). live E2E 기준 URL: `https://pr.digitie.mywire.org`
- n150 외부 API URL: `https://pr-api.digitie.mywire.org`
- (해결됨, PR #15/#16) 예전에는 Windows 로컬 체크아웃의 `core.autocrlf`가 배포 스크립트를
  CRLF로 깨뜨려 매 배포마다 `sed 's/\r$//'`로 우회해야 했고, git이 두 스크립트를
  100644(non-executable)로 추적해 재배포 때마다 실행 권한이 초기화되는 문제도 있었다.
  PR #15가 `.gitattributes`(`*.sh eol=lf`)를, PR #16이 파일모드(100755)를 고쳐 지금은
  `scripts/deploy-server14.sh`/`scripts/n150-backup-cron.sh` 모두 추가 우회 없이
  그대로 실행된다 — 2026-09-06 세션에서 n150 재배포 후 `stat -c '%a'`로 `775` 확인,
  `n150-backup-cron.sh` 직접 실행으로 exit `0` + 실제 dump 생성까지 재검증했다.

## 다음 한 작업

공항·고속도로 phase/Common 후보의 전체 검증 결과와 HEAD를 고정하고 초안 PR에서
두 독립 적대 리뷰를 받는다. 운영 반영·merge는 별도 승인 범위다.

항구 607곳과 버스 터미널 649곳의 미확인 좌표를 공식 코드·주소·시설명 교차표로
검증한다. 장소 중심점이나 항로 안내 점을 실제 승선·승차 지점으로 대체하지 않는다.
PR #54의 운영 관리자·지도 E2E는 완료했지만 실제 Kakao 마커 클릭 검증은 별도다.
PR #52의 새 날짜 우선 배편 수집 자연 정기 run 범위 확인과 유가 지역 분산 수집은
`docs/tasks.md`에 남긴 독립 후속 작업이다. 완료한 머지·수집·배포를 반복하지 않는다.
`tasks.md`의 나머지 지도 정보·검색 컨트롤·
Map/Weather 일치화 항목은 별도 후속으로 유지한다.
사용자가 추가한 유가 지역 분산·순서 무작위화·주야간 간격 변경도 현재 모든 작업
머지 후 별도 PR에서 진행하며, 최종 간격은 `tasks.md`에 기록했다.

ADR-010 개명과 #45 운영 반영은 완료됐다. 새 디렉터리·project만 사용하고 72시간
관찰 전 n150 prune은 하지 않는다. parking-radar DB도 이미 공용 PostgreSQL이므로
추가 이전하지 않는다. 공유 DB 장애 원인, TAGO 일반철도 HTTP 403, 버스 좌표 및
배편 전체 저장 범위 등 나머지 이슈는 백로그를 따른다.

T-040/PR #30의 머지는 끝났다. main 승격 배포로 취소된 소통 수집의 자연 회복과
E2E/CI를 확인한 뒤, T-041 KRIC provider 구현 및 확장 조사 반영을 이어간다.
비활성/샘플 데이터는 최종 운영 승인으로 인정하지 않는다.

## 확인된 사실

- forest는 kor-travel-geo를 호출하지 않으며 geo 주소 데이터셋 릴리스는 저장 데이터·계약에 영향이
  없다(2026-10-13 확인, head `2b7b6bc`). Map이 export 좌표에서 geo로 행정코드를 유도하는 경우는 Map ADR-109
  (proposed, 미구현)의 책임이다 — 근거(file:line)는 `docs/architecture/data-model.md` "주소·행정구역 값의 출처"
  절이 정본(T-045).
- 13번의 현재 서비스는 프론트 `:3000`, 백엔드 `:8000`에서 응답한다.
- 13번은 Docker를 조작하지 않고 `http://192.168.1.13:3000/api/backend` HTTP GET만 사용했다.
- 13번 수집기는 10분 주기, n150 scheduler는 configured 300초/effective 180초로 운영 중이며
  최신 strict 검증에서는 run `86`, `2026-08-22T07:21:03Z` 관측까지 성공했다.
- n150 PostgreSQL은 Alembic `0005_forest_query_indexes (head)`이고 n150은 Docker Compose로
  API `14001`, web `14002`를 제공한다. 주차 configured scheduler는 300초, effective tick은
  180초 tick과 120초 safety buffer다.
- HTTP fallback migration은 snapshots 38,946건/lot 44개 관측, reference lot 53개/legacy ID
  53개 상태로 운영되고, duplicate legacy ID는 0개다.
- 이전 T-039 검증 당시 n150 runtime은 배포 Git full SHA와 `/health`의 release SHA가 일치하며 API/web 포트 계약
  (`14001`/`14002`)을 지킨다. 2026-09-07 기준 `release_sha=e39f05b52e56d363eccf4a146c6271a4ad800cad`
  (=`main` HEAD, PR #28 squash-merge 커밋, T-039)이고, 외부 게이트웨이(`pr-api`/`pr.digitie.mywire.org`)
  양쪽에서 이 값과 정상 응답을 재확인했다(live E2E `15/15 PASS`, 새로 추가한
  `.lot-card-grid` 데스크톱-숨김 회귀 테스트 포함). 외부 게이트웨이가 응답하지 않을 때는 항상 먼저
  n150에 SSH로 직접 접속해 로컬 포트(`14001`/`14002`)를 확인해 "배포가 실패했는지" vs
  "게이트웨이만 문제인지"를 구분할 것(T-036 배포 때 실제로 겪은 패턴).

## 남은 운영 확인

- exact SQLite dump는 사용하지 않았으므로 raw response와 기존 collection run ID 보존이 필요하면
  별도 운영 export를 제공한다.
- 백업/복원은 별도 app auth가 없으므로 `pr.digitie.mywire.org` gateway/private ACL의 외부
  노출 제한을 유지한다.
- scheduler 실행 중 restore는 `409` 유지보수 창 응답으로 제한하고, n150 scheduler는
  `300/180/120` 계약으로 운영한다. 마지막 기능 release의 strict gate는 `7/7` 통과했다.


## 2026-11-13 — PR193 source5 실제 충돌 해소

source4 de6079f를 동결한 뒤 main에 PR191 b353a44가 머지돼 실제 문서 충돌과 CI 미등록이 발생했다. 요청된 예외에 따라 정상 merge로 journal/resume 양쪽 기록을 보존하고 PR191의 주차 이력·하루 흐름 line 코드·시험·보고서·원본 원장을 그대로 가져왔다. 실질 충돌 없이 main을 계속 따라잡는 작업은 하지 않는다.
Ruff3 두 파일과 Motion14.13 공개/관리자/공유 UI 선언·lock은 source4 그대로다. parking-lines 원장의 현재 소비 버전도14.13.0으로 맞췄고 이전14.12 선택은 명시적인 이전_소비_버전과 소비자_버전_재정의 기록에 보존했다. 원본 revision/source hash/license 및 코드·두 lock은 변경하지 않았다. backend 전체는 source4와 같아 해당469→466 기준선·mock4PASS/DB2deselected·원문을 동일 입력 증거로 연결하고 새 실행으로 표기하지 않는다.
다음은 정확 source5의 원2 리뷰·실제 CI·최종 main 머지 후 정상 제품3종 빌드다. Common36 refs를 유지하고 미래 Common ref는 이 앱 수용 대기 조건이 아니다. 최종 codepin 전파와 workflow 최적화는 마지막 별도 workflow-only PR이다. downgrade P2 OPEN·제품 HOLD·Geo confirm 우선/Weather R4 대기·Map0을 유지한다.

## 2026-11-13 — PR193 source4 최신 main 통합과 최종 앱 수용 순서

Ruff3·Motion14.13 source3 a92f31f에 실제 main12c65b9(PR194)를 정상 merge했다. 양쪽 journal/resume 기록을 보존하고 main의 sample-data 코드/시험·workflow·task는 원본 blob 그대로 가져왔다. 본 작업에서 CI 순서 감사/재배치는 수행하지 않았다.
두 migration 스타일 파일과 Motion14.13 선언/lock/원장은 source3 그대로다. 기존 full Ruff465는 이전 source의 관측이며 새 main을 검사한 성공으로 표기하지 않는다. 실제 DB/DDL/이미지/운영/Map 실행0이다.
다음은 원2의 Ruff3+Motion+통합 검토와 정확 최종 앱 SHA CI·실제 main 머지·정상 제품3종 빌드다. 기존 Common36 refs를 유지하며 미래 Common ref는 앱 머지/빌드의 대기 조건이 아니다. 최종 codepin 전파와 workflow 최적화는 마지막 별도 workflow-only PR이며 그 변경만으로 앱 코드/lock·이미지를 다시 만들지 않는다.
T-DOWNGRADE-GUARDS-20261113 P2 OPEN과 최종 reviewed actual merged SHA/tree 전 제품 HOLD는 유지한다.

## 현재 라이브러리 후속 — 2026-11-13 Motion14.13.0

SOURCE2 89c06a0은 PR193에 push·CI 진행 중인 불변 이력으로 보존한다. 별도 후속에서 공개/관리자/공유 UI의 Motion을14.13.0 exact로 맞췄고 canonical Node22.23.1/npm12.0.1 lock-only 명령으로 관련3패키지만 갱신했다. app 설치/빌드·런타임은 아직 미실행이다.
다음은 실제 Common optional 정책 merged ref 연결·정확한 최종 source의 원2 리뷰/CI·머지다. 이 로컬 후속을 먼저 push해 장시간 CI를 중복 실행하지 않는다. 기존 새 main의 CSS/E2E/모든 기능과 Ruff3 수정·downgrade P2 OPEN·Forest 제품 HOLD는 유지한다.

## 2026-11-13 — Ruff3 source2 최신 main 정상 통합

source1 121e001에 actual main3ed6335(PR192)를 정상 merge했다. 충돌 문서2곳은 양쪽 앞삽입 기록과 공통 이력을 모두 보존했다. 외부 상세32px CSS·E2E·보고서/PNG·task는 최신 main blob 그대로이며 PR191은 이 시점 미병합이다.
backend 두 스타일 파일은 source1 그대로다. 기존 Ruff 대상0/전체465잔존·mock4PASS/DB2deselected·AST/CodeGraph 검증은 동일 backend 입력 증거로 연결하며 새 전체 시험으로 표기하지 않는다.
다음은 PR193 정확 source2의 원2 리뷰·새 CI·최종 main 머지다. T-DOWNGRADE-GUARDS-20261113 P2 OPEN과 제품3종 HOLD를 유지한다. DB/DDL/이미지/운영/Map/CI 순서 감사 실행0이다.

## 현재 후속 — 2026-11-13 PR188 Ruff 스타일 3건 한정 정리

실제 main b3c9942의 새 기능 계보를 보존한 별도 브랜치다. 대상 두 파일의 I001/SIM117/PIE807만 수정했고 SQL·migration guard·revision·제품/의존성/producer는 그대로다.
대상 Ruff0건, 전체 backend468→465건(나머지 동일), mock4PASS/DB시험2개 deselected와 AST 동등성·CodeGraph backend249파일 검산을 정산했다. 전체 lint나 실제 두 세션 DDL 수용을 주장하지 않는다.
다음 한 작업은 이 정확한 source의 원2 리뷰·Draft PR·CI·최종 main 머지다. T-DOWNGRADE-GUARDS-20261113 OPEN과 기존 운영 제한을 유지한다. Forest 제품3종은 새 실제 merged SHA/tree 확정 전 HOLD이며 Map·CI 순서 감사는 미실행이다.


2026-11-20 최종 contract cut: Common76 frozen694b814(tree8d5ced2)를 기존 정책 checkout에 연결하고, 포착된 동일 batch의 AWS SDK/core 두 lock 노드만1.44.6→1.44.7로 맞췄다. 그 밖의 package entry와 앱/테스트/UI 바이트는 이전02ce0da와 같다. 실제 ext4 설치의 strict source/installed profile과 pip check를 다시 확인했고, 앱89 PASS 증거는 상속하며 새 앱 시험이나 추가 PyPI 최신 추적은 하지 않았다. Common76·SDK20의 검토/정확 CI/canonical main 편입과 소비자 새 head CI를 확인하기 전 배포하지 않는다.
