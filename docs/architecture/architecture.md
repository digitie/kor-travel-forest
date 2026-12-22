# 아키텍처

관리 Dagster 화면의 실행 상세에서 공통 **오류 로그만 보기**를 켜면 현재 불러온 실행 실패·단계 실패 내역이 표시된다. 다음 내역을 불러와도 필터가 유지된다.


## 통합 교통정보 목표

`kor-travel-forest`는 국내 여행에 필요한 교통정보를 provider 라이브러리로 주기적으로
수집하고 PostgreSQL에 원본과 정규화 스냅샷으로 보존한 뒤, 외부 OpenAPI와 저장 데이터
기반 내부 통계로 즉시 제공하는 통합 라이브러리/API다. 공항 주차는 기존 사용자 화면을
제공하는 한 영역일 뿐이며, 고속도로·철도·도시철도·여객항구·배편을 같은 수집/저장/조회
경계에 단계적으로 추가한다.

## 구성

### 백엔드

- FastAPI API 서버
- 무제한 주차 이력은 PostgreSQL 원본의 재생성 가능한 읽기 캐시를 사용한다.
  최대 30초 반영 지연을 허용하며, 확인이 오래되면 직접 조회로 돌아간다.
- SQLAlchemy 2 기반 비동기 데이터 접근
- PostgreSQL 18 저장(운영 공용 instance, 2026-11-28 운영 forest DB에서 `version()` 18.6 aarch64 확인; CI도 18), Alembic migration
- SQLite는 legacy import와 빠른 단위 테스트에만 사용
- 수집, 분석, 요금 계산, 비행편 마커, 통합 교통정보 API 제공

### 프론트엔드

- Next.js App Router
- React + TypeScript
- 모바일 / 데스크톱 반응형 대시보드

공항 주차장 관리자의 `/parking`은 기존 `frontend/src`를 내부 `@kor-travel/parking-ui` file 패키지로 설치해
같은 뷰·차트·API를 재사용한다. 공개 앱의 네 라우트는 유지하며, 인증 프록시·설치/스타일 경계는
[공항 주차장 뷰 이식 원장](../reports/2026-10-25-admin-airport-parking.md)을 따른다.
관리자·캐시 갱신·공동운항 SDK 소비의 최종 소스와 검증/운영 인계는
[2026-10-26 통합 수용 기록](../reports/2026-10-26-parking-admin-integration-acceptance.md)에 모은다.

2026-10-25 [웹·Android/iOS 조사](../research/2026-10-25-mobility-ux.md)와
[지도·이용 흐름 설계](../design/2026-10-25-mobility-improvements.md)는 후속 계획이다.
작은 UI 부분은 [첫 수정 묶음](../reports/2026-10-25-admin-ui-compact-batch.md)에서 적용하며,
가용 지도 높이·철도/주차 데이터·개별 주유소 이력 등의 전체 수용은 미완이다.
기존 admin 메뉴/조회 구조를 유지하고 공용 Map 작업면·프로젝트 톤·필요한 API를 보완한다.
소스 머지 이력과 실제 시간표/주차 데이터·운영 화면 수용을 구분한다.

### 실행 환경

- Docker Compose 기준
- 개발 검증: WSL2 + Docker
- 운영: `digitie@192.168.1.14`에서만 Docker/PostgreSQL 실행
  - PostgreSQL은 `docker-compose.db.yml`로 앱과 분리된 독립 컨테이너에서 운영(T-032)
  - Manager 공용 PostgreSQL `127.0.0.1:11000`, RustFS `127.0.0.1:12101`
  - public web `14002`, public API `14001`; backend는 host-network에서 `14001`을 직접 수신
  - Dagster code-server `127.0.0.1:14005`(location `kor-travel-forest`). schedule·queue·UI는 Manager 공용 Dagster
    제어 평면(webserver `127.0.0.1:11002`, gateway `https://dagster.digitie.mywire.org`)이 맡는다. 옛 전용 webserver
    `14004`·gateway `14003`은 `legacy-dagster` profile(되돌리기용)이다 — [shared-db-dagster.md](shared-db-dagster.md)
- live E2E 기준 origin: `https://pr.digitie.mywire.org`
- 외부 API 기준 origin: `https://pr-api.digitie.mywire.org`
- 현재 Forest는 Manager의 Odroid 대상과 NVMe 정본을 사용한다. 과거 n150 배포는 이력이며 현재 절차는 배포 런북·ADR-014를 따른다.

## 수집 흐름

1. `CollectionService`가 공공데이터 API를 호출한다.
2. 원본 응답은 `raw_api_responses`에 저장한다.
3. 파싱 결과는 `airports`, `parking_lots`, `parking_snapshots`에 반영한다.
4. 분석 API는 `parking_snapshots`를 기반으로 계산한다.

주차 원본 48시간·통계 영구 보존 정책을 위해 `parking_statistics_archive_job`이
별도 10분 영구 통계를 검산해 보관하는 선행 경로를 추가했다. 적재는 매일 자동(05:10 KST, 2026-12-01까지 주 1회)이고 원본 삭제는 없으며,
기존 분석 읽기·API 계약 전환 후에만 정리를 열 수 있다. [설계·수용 범위](parking-retention.md).

공항 Dagster 수집도 원본 commit 뒤 기존 기본 분석 캐시를 갱신한다. 부분 성공분은 유지하고
캐시 실패는 원본과 별도 transaction으로 처리한다. 캐시는 scope별 새 적재가 있거나 생성10분을
넘으면 직접 계산으로 돌아간다. 재집계는 기존 airport advisory key와 첫 조회 전 watermark를
사용한다. [재현·동시 적재·검증 범위](../reports/2026-10-25-parking-analytics-refresh.md).

통합 교통정보 흐름은 별도 `ForestCollectionService`가 담당한다.

1. `python-krex-api`로 고속도로 소통(`traffic.flow`)과 돌발(`traffic.incident`)을
   조회한다.
2. 최신 `python-opinet-api`의 `OpinetBrowserCollector`로 지역별 주유소/유가 화면을
   수집한다. Playwright가 수집한 지역·주유소·유종·편의정보와 행 단위 원본 필드를 PostgreSQL에
   저장한다.
3. 실행 단위는 `collection_runs`에 `forest_dagster_highway` 또는
   `forest_dagster_fuel`로 기록하고, 원본 요약은
   `raw_api_responses`, 정규화 결과는 `highway_*_snapshots`, `fuel_*` 테이블에 저장한다.
4. 소스별 시작/성공/다음 예정/오류 상태는 `forest_collection_states`에 남긴다.
5. 조회 API는 저장된 스냅샷만 읽으며 `/v1/forest/statistics`는 같은 원본 스냅샷에서
   기간별 속도·돌발·유가 통계를 계산한다.

수집 소스는 기관별로 분리한다.

- `kac_parking`: 한국공항공사 `15056803`
- `kac_fee`: 한국공항공사 `15038474`
- `incheon_parking`: 인천국제공항공사 `15095047`
- `incheon_fee`: 인천국제공항공사 `15095053`

한국공항공사 주차 API가 한도 초과 상태이면 한국공항공사 주차/요금 소스는 건너뛰지만, 인천공항 전용 소스가 활성화되어 있으면 같은 수집 실행에서 계속 호출한다.

비행편 운항 정보는 주차장 스냅샷 수집 흐름과 분리한다. `/v1/flights/status` 호출 시 공항 코드에 따라 한국공항공사 `15158625` GW 또는 인천국제공항공사 `15112968` 도착/출발 엔드포인트를 조회한다. 응답은 짧게 캐시해 하루 흐름 오버레이와 교통 관리자 출도착 정보로 제공한다.

## 스케줄러

- n150 운영에서 `SCHEDULER_MODE=dagster`와 `ENABLE_SCHEDULER=true`는 FastAPI 내부 task를
  시작하지 않고 Dagster daemon의 schedule을 활성화한다.
- `realtime_collection_job`은 5분마다(KST 1·6…56분) 고속도로 소통·돌발 → 공항 주차·요금을 **한 run·한 프로세스**에서 차례로
  수집한다(두 사슬은 독립이라 한쪽의 예외가 다른 쪽을 막지 않지만, 느림·프로세스 장애는 두 원천이 함께 겪는다 —
  [run 기동 비용 보고서](../reports/2026-12-11-dagster-run-overhead.md)). forest job은 `in_process` executor다(step마다 자식
  프로세스를 띄우지 않는다). 재시도 대기가 있는 유가 두 job만 multiprocess다(대기 중 종료 요청을 바로 처리). `fuel_collection_job`은
  8시간마다 실행한다. KRIC 공개 XLSX를 읽는 `rail_reference_collection_job`은 제공기관
  요청에 맞춰 마지막 성공 후 실제 48시간 간격, `maritime_reference_collection_job`은 3일
  주기로 실행한다. `ferry_timetable_collection_job`은 4시간마다 오늘을 포함한 10일 운항일
  DB 범위를 보충한다. 한 run의 provider 호출은 280건으로 제한하고, 배치 전용 2초 간격과 최대 15초
  요청 timeout을 포함해 3시간 30분 예산 안에서 Dagster 4시간 상한보다 여유 있게 중단 없이
  재개하며, 최초 누락 범위 외에는 당일과 새 미래 운항일만 provider에서 갱신한다.
  `bus_reference_collection_job`은 매일 실행을 평가하되 마지막 성공 뒤
  실제 72시간이 지나기 전에는 provider를 호출하지 않는다.
- FastAPI는 읽기 API만 제공하며 manual collection은 운영에서 비활성화한다.

통합 교통정보 수집은 Dagster code-server의 job으로 실행된다. 주차 수집과 같은 프로세스에
있지 않으며 lock·실행 기록·API 상태를 분리한다.
유가·고속도로의 `failed`/`partial_success` 결과는 저장 커밋과 provider 종료 후
Dagster 실패로 전파한다. 성공분과 호출 유예를 보존하며 자동 재시도하지 않는다.
고속도로와 유가도 별도 세션/트랜잭션과 PostgreSQL advisory lock(420040/420041)을
사용하므로 전국 브라우저 탐색이 고속도로 저장을 막지 않는다. 잠금은 예약과 유가 저장
트랜잭션에 사용하며 완료 체크포인트 재개도 최신 source 확인 뒤 직렬 저장한다. 외부 조회 중에는 DB 연결과
트랜잭션을 점유하지 않는다. 전체 수동 실행은 두 잠금을 같은 순서로 잡는다.
고속도로 조회는 소스별 최대 120초(전체 안전 상한 240초), 전국 유가 조회는 최대 3.5시간(12,600초, 2026-10-23 상향) 후 취소한다. 예약 기간은 조회
제한보다 길게 두며, 취소·재시작에도 유가의 최소 8시간 예약을 유지한다. 고속도로 다음
예정 시각은 성공 시 시작 시각에 설정 주기를 더해 계산하고(정기 schedule tick이 띄운 Dagster run은 시작 대신 tick 시각 +
주기 − 30초 — 기동 지연의 흔들림으로 다음 tick을 건너뛰지 않게, 2026-11-24),
scheduler는 DB의 남은 대기 시간을 사용해 미세한 tick 차이로 한 주기를 건너뛰지 않는다.
유가도 성공 시 다음 예정을 수집 **시작** 시각 + 주기 - 15분으로 잡아(2026-10-23) 수집이 1~2시간 걸려도
다음 8시간 tick을 건너뛰지 않는다. 실패 시에도 외부 조회 전 확정한 시작 기준 예약을 유지하며
실패 완료 시각에서 주기를 다시 더하지 않는다. 정상 실패에도 같은 15분 tick 여유를 두며
in-process는 이를 되돌려 실제 시작 간격을 보존한다. 주기는 pin된 provider의 기본값(8시간,
`sample_run_interval`)을 쓰지만 forest는 `collect_once`를 직접 부르므로 provider의 24시간 3회 throttle은
적용되지 않는다. 하루 3회는 Dagster의 8시간 tick이 지키고(실패 뒤 자동·관리자 재시도는 더할 수 있다 — [수집](collection.md); 연속 24시간 창으로는 최대 45분 안쪽 네 번째 시작
가능, [service export 계약 §4](service-exports.md#4-유가-수집-주기와-export-유예)), in-process scheduler는 15분을 되돌려 기다려 시작 간격 8시간 이상을 지킨다.
유가 scheduler는 다음 예정 시각까지 기다리므로 5분마다 불필요한 skipped 실행을 만들지 않는다.
결과(성공·실패)를 남기지 못하고 끝난 Dagster 유가 시도(op 밖 프로세스 종료·실패 기록 commit 실패)는 회수 sensor가
회수 직후 상태 행에 `실행 소실` `last_error`만 남긴다(성공 시각·예약 불변, 2026-11-24 감사 G1-F5). 관리자 재시도는 같은
규칙(`lost_fuel_claim_owner`)으로 그 시도를 실패로 보고 예약을 옮기지 않은 채 이어 한다(sensor 기록 전이어도). 같은 sensor
tick이 오피넷·휴게소 유가의 신선도 경고·위험·만료 줄(`forest_fuel_freshness.*`)을 남긴다(G1-F6). 경보로 유가 run을 더
띄우지는 않는다 — `docs/runbooks/dagster-recovery.md`.

Provider의 영속 체크포인트는 완료 지역과 요청 예산을 보존해 미완료 지역부터 재개한다.
완료된 결과의 저장만 실패했으면 외부 조회 없이 원래 시각의 스냅샷 저장을 재개한다.
최신 유가는 원본 upsert의 RETURNING 값으로 작은 묶음씩 갱신하며, 원본·최신 가격·성공
상태의 같은 transaction commit 뒤에만 체크포인트 소비 완료를 기록한다.
진행 INFO는 유가 op 안에서만 허용하고 원래 로거 수준을 복구한다. 저장 DB의 정본은
PostgreSQL이며 provider의 재생 가능한 로컬 체크포인트를 API·통계 원본으로 조회하지 않는다.
[상세 실패·재개 계약](../reports/2026-10-24-opinet-resume-review.md).

주의:

- 저장 중복 기준은 `parking_lot_id + observed_at + source`다.
- 따라서 수집 호출은 정상이어도 원본 `observed_at`이 변하지 않으면 `snapshot_count=0`이 나올 수 있다.
- 이 경우는 실패가 아니라 중복 방지 동작이다.

## 시각 처리와 수동 수집

- DB 저장 기준은 UTC다.
- API 응답 시각도 UTC ISO 8601 문자열로 내려준다.
- 프론트엔드는 이를 KST로 변환해 표시한다.

화면에서 구분해 봐야 하는 시각:

- `데이터 기준 시각`
  - 원본 데이터가 실제로 관측된 시각(`observed_at`)
- 수집기 동기화 시각
  - 전체 시스템 기준 가장 최근 저장 시각(`latest_snapshot_collected_at`)
  - API/운영 점검 전용이며 메인 화면에는 표시하지 않는다.

수동 수집 규칙 (로컬 개발 전용):

- `ENABLE_MANUAL_COLLECT=true`일 때만 `POST /v1/admin/collect`가 열리고, 관리자 토큰을 아는 운영자가
  호스트에서 직접 호출한다. 공개 웹 UI에는 수동 수집 버튼이 없다(ADR-012). public n150에서는 endpoint도 비활성화된다.
- 수동 수집 제한은 `manual_collect_min_interval_seconds`를 따른다.
- 운영에서는 마지막 적재 후 `MANUAL_COLLECT_MIN_INTERVAL_SECONDS`가 지나지 않았으면
  백엔드가 수동 수집을 막는다.

관련 문서:

- [collection.md](collection.md)
- [current-state.md](../current-state.md)

## 주요 백엔드 모듈

- `backend/app/main.py`
  - FastAPI 앱과 라우트
- `backend/app/services/collection.py`
  - 수집 실행과 저장
  - KAC/IIAC 주차 현황·주차요금의 조회와 원천 해석은 모두 형제 라이브러리 `python-krairport-api`(`krairport`)가
    한다([ADR-004](../adr/004-krairport-provider-library.md), 2026-12-02). `_safe_fetch`가 원문을
    `RawApiResponse`로 남긴 뒤 SDK parser로 해석하고, `KrairportParseError`는 그 원문의
    `parse_status=failed`·`parse_error`와 실행 오류(`CollectionRun.error_message`)로 남는다.
- `backend/app/services/parking_records.py`
  - SDK가 해석한 주차 관측·요금표를 저장 도메인(`ParsedParkingObservation`·`ParsedFeeRule`)으로 옮긴다
  - DB 주차장 식별자(`KAC_LOT_SOURCE_IDS`·명칭 slug), 이력 관측시각 정밀도(IIAC 분 단위), KAC 혼잡률
  - 원천 필드는 읽지 않는다
- `backend/app/services/analytics.py`
  - 시계열, 요일 x 시간, 임계치 집계
- `backend/app/services/fee_calculator.py`
  - 주차 요금 계산
- `backend/app/services/flight_status.py`
  - 한국공항공사 `15158625` / 인천공항공사 `15112968` 비행편 출도착 조회, 정규화, 캐시
  - `KrairportFlightStatusClient`가 형제 라이브러리 `python-krairport-api`(`krairport`)를
    통해 fetch를 수행한다(`T-029`,
    [ADR-004](../adr/004-krairport-provider-library.md)). KAC·IIAC 모두
    `KrairportClient.flight_status()`의 typed `Flight`를 사용한다(자체 HTTP·파서 없음). 필드·시간·페이지·
    공동운항 관계 파싱과 검증은 provider가 담당하며 소비자는 대표 편명·방향·예정시각으로 공동운항 마커를 묶는다.
    라이브러리 예외(구조 이탈 `KrairportParseError` 포함)는 `upstream_error`, 호출 제한은 `rate_limited`다.
- `backend/app/services/holidays.py`
  - 한국천문연구원(KASI) 특일 정보(`15012690`) 조회, 월별 캐시
  - `KasiHolidayClient`가 형제 라이브러리 `python-kasi-api`(`kasi`)의 `KasiClient.holiday_month()`로
    한 달을 조회한다([ADR-006](../adr/006-kasi-provider-library.md)). HTTP·결과코드·페이지 순회·
    `totalCount` 완전성·행 형식 검증은 kasi가 맡고, forest는 `Holiday`를 `HolidayItem`으로 옮긴다.
    `KasiError`(형식 어긋남 `KasiParseError` 포함)는 그 달을 `upstream_error`로 기록한다.

## 분석 API

모든 경로는 `/health`를 제외하고 `/v1` 아래에 있다([ADR-005](../adr/005-versioned-rest-api-contract.md)).
에러 응답은 RFC7807 `application/problem+json`이다([에러 응답 계약](#에러-응답-계약problemjson)). 기계 정본은
`docs/openapi.json`(`scripts/export_openapi.py`로 재생성).

- `GET /health` — 비버저닝 고정
- `GET /v1/parking/current`
  - 현재 주차 현황
- `GET /v1/parking/analytics/timeseries`
  - 최근 N일과 `start_date`/`end_date` 범위 조회의 기본 간격은 모두 10분이다.
    `interval_minutes`를 명시하면 그 값(10~60분)을 그대로 사용한다.
- `GET /v1/parking/analytics/by-hour`
  - 시간대별 단순 평균
- `GET /v1/parking/analytics/by-weekday`
  - 요일별 단순 평균
- `GET /v1/parking/analytics/by-weekday-hour`
  - 요일 x 시간 상세 평균
- `GET /v1/parking/analytics/threshold-events`
  - 10대 / 50대 임계치 진입 / 회복
- `GET /v1/parking/analytics/threshold-insights`
  - 요일별 대표 임계 진입 시각 / 날짜별 진입 히스토리
- `GET /v1/dashboard/bootstrap`
  - 공항·현재 현황·수집기·공휴일 요약을 초기 화면용으로 묶어 반환
- `GET /v1/dashboard/analytics`
  - 주차 분석 응답을 한 번에 반환. 비행편은 별도 `/v1/flights/status`로 유지
- `GET /v1/admin/backups`, `POST /v1/admin/backups`
  - 내부망 전제의 PostgreSQL custom-format 백업 목록/생성
- `GET /v1/admin/backups/{filename}`, `POST /v1/admin/backups/restore`
  - 백업 다운로드와 확인 후 복원
- `GET /v1/flights/status`
  - 선택 공항의 당일 출도착 비행편 마커
- `GET /v1/forest/highways/traffic`
  - PostgreSQL에 저장된 고속도로 소통 스냅샷
- `GET /v1/forest/highways/incidents`
  - PostgreSQL에 저장된 고속도로 돌발 스냅샷
- `GET /v1/forest/fuel/stations`
  - 최신 Playwright 오피넷 주유소·유가·편의정보
- `GET /v1/forest/statistics`
  - 저장 데이터 기반 고속도로 속도/돌발/유가 통계
- `GET /v1/forest/collector-status`
  - 통합 교통정보 scheduler와 소스별 수집 상태
- `GET /v1/forest/bus/terminals`
  - 3일 주기로 저장한 고속·시외버스 터미널 기준정보
- `GET /v1/forest/bus/timetable`
  - TAGO 시간표를 PostgreSQL 조회 조건별 snapshot으로 저장한다. 갱신 오류나 호출 보호 중에는
    기존 저장본과 갱신 상태를 반환한다. 시외버스는 한국 시간 당일만 제공한다.
  - 여객선과 함께 TTL·LRU 항목 상한을 둔 프로세스 cache를 사용해 장기 실행 중에도 무한히 쌓이지 않게 한다.

### 에러 응답 계약(problem+json)

원칙은 [ADR-005](../adr/005-versioned-rest-api-contract.md) 결정 2·5다. 아래는 2026-11-24 ADR-005에서 옮긴 세부다.

- **배경**: kor-travel-common 표준 `docs/standards/openapi.md` M3는 모든 4xx/5xx problem 본문에 확장 멤버
  `code`(UPPER_SNAKE)·`request_id`·`errors[]`를 두는 것을 생태계 표준으로 정했다(Forest는 Common task T-482,
  additive). 같은 날 Map 호출 감사(G1-F3·MC-01)는 `/v1/service/exports/*` 503이 사유를 한국어 `detail` 문장으로만
  실어 소비자가 수 시간짜리 stale과 수 초짜리 경합을 가르지 못한다고 지적했다.
- **형태**: RFC 7807 본문(`type`/`title`/`status`/`detail`/`instance`)과 한국어 `detail`은 그대로다. 기계 판독 사유가
  있는 응답에만 `code`(패턴 `^[A-Z][A-Z0-9_]*$`)를 더한다. 사유가 "잠시 뒤 다시"인 503은 HTTP `Retry-After: <정수 초>`를
  함께 준다.
- **구현**: `backend/app/core/problems.py`(`CodedHTTPException`, `problem_body`). 공용 `HTTPException` handler는 `code`가
  있을 때만 본문에 더한다 — `code`가 없는 응답은 키 집합까지 예전과 같다. `docs/openapi.json`의 `ProblemDetails`에 선택
  속성 `code`를 선언하고, 내부 export 경로의 503에 `Retry-After` 헤더를 선언한다.
- **현재 `code`를 내는 곳**: `/v1/service/exports/*` 503뿐이다. code 사전과 의미·`Retry-After` 힌트는
  [Map 인계 문서](../map-service-exports-handoff.md)와 [ADR-013](../adr/013-internal-service-exports-for-map.md)이 정본이다.
- **소비자 규칙**: `code`가 없거나, 모르는 값이거나, 공통 사전의 기본값(예: `SERVICE_UNAVAILABLE`)이면 상태 코드만의
  뜻으로 다룬다. 새 code 추가는 가산, 있는 code의 뜻 변경은 계약 변경이다.
- **프록시 `code`와 충돌 없음**: parking-radar 웹의 Next.js 프록시는 소문자 `code`(`backend_busy`·`backend_timeout`·
  `backend_unavailable`, `frontend/src/lib/full-history-proxy.ts`)를 낸다. 프록시가 만든 본문이고 값 공간(소문자 vs
  UPPER_SNAKE)이 겹치지 않으므로 건드리지 않았다.
- **남은 정렬(Common T-482)**: 모든 4xx/5xx의 기본 `code`(공통 S7.1 사전), `request_id`, `errors[]{field,message}`,
  `HTTPValidationError` 제거, `default` 응답 선언.

## 프론트 화면 구조

- 간결한 상단 헤더
- 공항 / 세부 주차장 / 새로고침 / 수동 수집 제어 영역
- 현재 주차 현황 표 또는 카드
- 최근 7일 시계열 차트
- 하루 흐름과 비행편 오버레이 차트
- 하루 흐름 오버레이 차트의 선택 공항 비행편 출도착 마커
- 요일 x 시간 평균 잔여 주차면 히트맵
- 요일 x 시간 평균 잔여 주차면 히트맵과 최고/최저 혼잡 시간 요약
- 요일별 임계 달성 시간 표
- 날짜별 임계 달성 시간 히스토리
- 스크롤 가능한 임계치 이벤트 목록
- 주차 요금 계산기

## 프론트 데이터 흐름

1. 초기 진입 시 `GET /v1/dashboard/bootstrap` 호출
2. 마지막으로 본 `공항 / 세부 주차장`을 localStorage와 cookie에서 복원
3. 현재 현황이 먼저 렌더링된 뒤 `GET /v1/dashboard/analytics`를 지연 호출
4. 비행편은 별도 요청으로 유지해 주차 화면을 막지 않는다.
5. 선택 공항 변경 시 설정을 1년 만료 cookie와 localStorage에 함께 저장한다.

기존 개별 분석 경로는 API 호환성을 위해 유지한다.

legacy 병렬 요청 경로:
   - `GET /v1/parking/current`
   - `GET /v1/parking/analytics/timeseries`
   - `GET /v1/parking/analytics/by-weekday-hour`
   - `GET /v1/parking/analytics/threshold-insights`
   - `GET /v1/parking/analytics/threshold-events`
   - `GET /v1/flights/status`
   - `GET /v1/admin/collector-status`
4. 세부 주차장 선택 시 같은 공항 코드에 `parking_lot_id`를 붙여 재호출

## 운영용 API 주소 처리

- 프론트는 `NEXT_PUBLIC_API_BASE_URL`이 설정되어 있으면 그 값을 사용한다.
- 값이 비어 있으면 같은 origin의 `/api/backend`를 호출한다.
- Next.js 서버는 `/api/backend/*` 라우트에서 허용된 백엔드 경로만 `BACKEND_INTERNAL_URL`로 프록시한다.
- JSON 응답은 최대 16 MiB와 본문 수신 기한 내에서 버퍼링한다. 본문 timeout은 RFC7807
  504, 크기 초과·수신 오류는 502로 반환한다. 백업 파일 등 비JSON 응답은 스트리밍하며,
  전송 시작 후 timeout은 상태 코드를 504로 바꾸지 않고 본문 읽기 실패로 처리한다.
- Docker/n150 운영값은 `BACKEND_INTERNAL_URL=http://127.0.0.1:14001`이다. 이는
  Manager의 Weather 정본과 동일한 host-network 계약이며, 개발의 bridge compose 기본값과
  혼동하지 않는다.
- 이 방식은 LAN IP와 `https://pr.digitie.mywire.org/` 외부 도메인을 같은 빌드로 처리하고, 외부 HTTPS 페이지가 HTTP API 포트를 직접 호출하는 문제를 피하기 위한 기본값이다.

## 관리자 설정(provider 키·로그인 기록)

소유자 결정(2026-12-17)에 따라 관리 화면에 설정 영역을 둔다. 공용 UI는 `@kor-travel/ui` `./settings`(common 1.5.0),
공용 Python 계약은 `kortravelcommon.settings`(common 1.7.0, 미배포)이며 그 전까지 같은 모양을 이 저장소에 둔다.

- API(모두 `/v1/admin/*` — 관리자 토큰 미들웨어가 먼저 닫는다. 토큰 미설정·32바이트 미만·불일치면 404):
  - `GET /v1/admin/settings` → `{provider_keys: [{key, label, env_var, source: db|env|none, status: {configured, hint},
    updated_at, updated_by}]}`. 원문은 내지 않는다(`hint`는 끝 4자, 12자 미만이거나 값이 없으면 null — common `secret_hint`).
  - `PATCH /v1/admin/settings` ← `{provider_keys: {key: value}, clear_provider_keys: [key]}`. 허용 목록 밖 키·형식 오류는
    아무것도 쓰지 않고 422. 빈 값은 유지, clear는 DB 값을 지워 env로 되돌린다. `runtime_setting_audits`에 `[REDACTED]`로 감사한다.
    행위자는 토큰이 맞은 요청의 `x-forest-admin-actor`다.
  - `GET /v1/admin/auth-events?limit=&before_id=` → `{items: [{id, at, type, outcome, username?, reason?, client?}],
    next_before_id}`(최신순). `POST /v1/admin/auth-events`는 관리 BFF의 login/logout route만 부른다(시각은 API가 정한다).
- DB 키 저장은 공용 `kortravelcommon.secrets.SecretCipher`로 암호화한다(common AC-16). key는 env `FOREST_CREDENTIAL_ENCRYPTION_KEY`
  (`credential_key_env_name("FOREST_")`, 쉼표로 구분한 Fernet key 목록 — 첫 key로 암호화, 모두로 복호화)이고 `Settings`가
  `.env`로도 받으므로 `SecretCipher.from_value`로 읽는다. API·Dagster code-server 둘 다 같은 값이 필요하다.
  - key 없음: PATCH 값 저장은 503 `SECRET_KEY_MISSING`(`secret_key_missing_problem()`, 아무것도 쓰지 않고 감사도 없다), 응답은
    `writable=false`, 화면은 읽기 전용 안내. 지우기와 상태 조회는 된다.
  - 틀린 key 목록: `Settings` 검증이 기동을 막는다("key 없음"으로 넘기지 않는다).
  - 저장값을 읽지 못함(key 없음·다른 key): 그 키는 env로 넘어가지 않고 비운다(수집기·API provider 호출도 env로 대체하지 않는다).
    상태 응답은 공용 `SecretStatus.unreadable` — `status.error`가 `SECRET_KEY_MISSING`·`SECRET_DECRYPT_FAILED`다(500 아님, 값·암호문
    없음). 공용 설정 구역이 "읽을 수 없음"과 사유를 보이고 그 칸은 저장에서 뺀다. key 목록을 맞추거나 값을 지우면(`clear_provider_keys`) 풀린다.
  - key 교체: ① 새 key를 맨 뒤에 더해 API·Dagster에 배포 → ② 새 key를 맨 앞으로 → ③ API 컨테이너에서
    `python -m app.services.runtime_settings rotate` → ④ 옛 key 제거.
- 실효 provider 키 = DB 값이 있으면 그 값, 없으면 env. 허용 목록은 `DATA_GO_KR_SERVICE_KEY`, `KEX_EX_API_KEY`,
  `KRIC_SERVICE_KEY`, `VWORLD_API_KEY`, `KAKAO_REST_API_KEY`, `OPENAI_API_KEY`다(`app/services/runtime_settings.py`).
  모든 소비자가 `Settings` 필드를 호출 때 읽으므로 그 객체의 필드를 제자리에서 바꿔 적용한다.
  - API: 기동 때(서비스 생성 전), 30초마다, PATCH 직후 즉시. 공공데이터 키가 없다가 생기면(또는 반대) sample/실제 client를
    생성 때 고르는 서비스(주차 수집·비행편·공휴일)만 다시 만든다. 가림 목록(예외 로그·운영 콘솔)에 새 값을 더한다.
  - Dagster: op 시작 때 `_settings()`가 읽는다(같은 프로세스 30초 캐시, PostgreSQL만, 5초 상한). 주소 갱신 sensor·추천 메뉴
    schedule의 실행 판정도 같은 값을 본다. 다만 추천 메뉴 schedule 등록 자체는 코드 서버 기동 때 env 키 기준이다.
  - 읽기 실패는 마지막 값(처음이면 env)을 유지한다.
- 관리 BFF `app/api/auth/login`·`logout`이 결과를 기록한다(`lib/admin-auth-events.ts`, 2초 상한). 기록 실패는 경고 로그만
  남기고 로그인·로그아웃 결과를 바꾸지 않는다. 비밀번호는 보내지 않는다.

## 관리 메뉴·설정 화면(공용 채택)

- 메뉴: `components/admin-shell.tsx`의 `forestMenuGroups`가 공용 `buildAdminMenu`(common AC-1)로 만든다. 순서는 홈 →
  도메인(교통·고속도로·유가·주차장·기차·버스·항공·여객선) → 수집 파이프라인 → 모니터링 → 앱 전용 링크 그룹 "교통 운영 도구"(common `extensionsLabel`) → 시스템(설정·API 점검)이다.
  운영 메뉴 조회 실패 안내 그룹은 시스템 앞에 둔다.
- rail: `railTone="brand"`(브랜드 자홍 hue 330의 어두운 면). rail 안에는 `kt-` 토큰만 쓰고, 조정은 `--kt-rail-*`로 한다.
  `app/admin-polish.css`의 rail 열 연장 배경도 같은 식을 쓴다. 하단은 `AdminIdentity`(`/api/admin/me` → `/v1/admin/me`)와 로그아웃이다.
- 설정 화면 `/settings`(`app/settings/`): 로그인 기록 `AuthEventTable`(최신순, 더 보기), 제공기관 키 상태(읽기 전용
  `SecretSettingsForm`), 제공기관 키 변경(`SecretSettingsForm`, `admin`만 편집 — API도 admin을 요구한다).
  BFF `/api/admin/{settings,auth-events,me}`는 `lib/admin-api.ts`가 세션 사용자·세션 역할·관리자 토큰을 직접 싣는다.

## 관리 역할(viewer·operator·admin)

소유자 결정(2026-12-17). 공용 모델은 kor-travel-common에서 정의 중이다(미배포 — 같은 모양을 `backend/app/core/admin_roles.py`와
관리 BFF `lib/admin-roles.ts`에 두고 배포 뒤 import만 바꾼다). 위계는 `admin ⊇ operator ⊇ viewer`다.

- 세션 역할: 관리 BFF env `FOREST_ADMIN_SESSION_ROLES`(쉼표 구분, 기본 `admin` — 예전 단일 관리자). 모르는 값이 섞이거나 비면
  빈 헤더를 실어 API가 403으로 닫는다.
- 전달: 관리 API 호출마다 `x-forest-admin-roles`(관리자 토큰 `x-forest-admin-token`·행위자 `x-forest-admin-actor`와
  같은 신뢰 경로). API는 토큰이 맞은 요청에서만 이 헤더를 본다(토큰이 틀리면 지금처럼 404).
- 강제: API env `FOREST_ADMIN_ROLES_REQUIRED`(운영 overlay `docker-compose.shared.yml`이 `true`). true면 헤더 누락도 403,
  false(개발·시험)면 누락을 `admin`으로 본다. 형식이 틀린 헤더는 늘 403(`code=ADMIN_ROLE_REQUIRED`)이다.
- 경로별 최소 역할(`required_role`, 첫 일치. 모르는 쓰기는 admin):

  | 요청 | 최소 역할 |
  | --- | --- |
  | 관리 GET 전체(`/v1/admin/*`, `/v1/forest/admin/*`, `/v1/ops/*`, `/v1/admin/me`) | viewer |
  | `GET /v1/admin/backups/{filename}`(DB 덤프 — provider 키 포함) | admin |
  | `POST /v1/admin/collect`, `POST /v1/admin/backups`, `POST /v1/forest/admin/*`(좌표 보정·역 매핑) | operator |
  | `POST /v1/ops/actions`, `.../recover` | operator(동작별: `run.force_terminate`만 admin) |
  | `PATCH /v1/admin/settings`, `POST /v1/admin/backups/restore`, 그 밖의 쓰기 | admin |
  | `POST /v1/admin/auth-events`(로그인 전 BFF 시스템 기록) | 토큰만 |

- 운영 콘솔: `AdminPrincipal.roles`로 허용 동작을 줄인다. 그래서 `/v1/ops/capabilities`의 허용 동작도 역할을 따른다.
  `FOREST_OPS_ACTION_GRANTS`가 있으면 그 역할 안에서 다시 줄인다.
- BFF가 Dagster에 직접 예약하는 주소 갱신 실행(`POST /api/address-refresh`)은 BFF가 operator 이상인지 확인한다.
- AdminIdentity 표시: `GET /v1/admin/me` → `{actor, roles}`.

## 운영상 주의할 점

- PostgreSQL 런타임 데이터는 공용 PostgreSQL(`127.0.0.1:11000`)의 `kor_travel_forest`에 있다. 쉬는
  `docker-compose.db.yml` 스택의 volume은 `kor-travel-forest_postgres_data`다(ADR-011).
- 백업 파일은 `./backups:/app/backups` bind mount로 별도 보존하며 git에 넣지 않는다.
- 실데이터 모드로 컨테이너를 띄울 때는 같은 환경 변수를 유지한 상태로 재기동해야 한다.
- 프론트 이미지를 새로 빌드한 뒤 컨테이너를 재생성하지 않으면 이전 UI가 계속 보일 수 있다.
- `client_mode=sample`이면 수집기 버튼과 시각 표시는 정상이어도 실데이터는 아니다.
