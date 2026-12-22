# 데이터 소스

## 1. 한국공항공사 공항 주차장 정보

- 출처: [https://www.data.go.kr/data/15056803/openapi.do](https://www.data.go.kr/data/15056803/openapi.do)
- 용도:
  - 한국공항공사 계열 공항의 기본 실시간 주차 현황 수집
  - 총 주차면, 현재 주차대수 기반 잔여 주차면 계산
- 수집 주기 기준 스냅샷 저장
- provider 라이브러리: `python-krairport-api`(krairport)의 완결 원시 집합
  `parking_raw_set(provider="kac")`(B551178 `parking-realtime-status/info`, https, 15158681 GW)로 조회하고
  SDK `parse_parking_observation`으로 엄격 해석한다([ADR-004](../adr/004-krairport-provider-library.md),
  2026-12-02 소유자 결정). 공항(`aprKor`) 식별·실시간 명칭의 요금 원천 공식 명칭 정규화도 SDK가 한다.
  Forest(`parking_records.py`)는 DB 주차장 식별자(`source_lot_id`)·이력 관측시각 정밀도·혼잡률만 갖는다.

## 2. 한국공항공사 전국공항 주차장 혼잡도

- 출처: [https://www.data.go.kr/data/15063437/openapi.do](https://www.data.go.kr/data/15063437/openapi.do)
- 용도:
  - 공식 혼잡도 라벨 확인용 후보 소스
  - 현재는 실시간 기본 수집원으로 사용하지 않음

## 3. 인천국제공항공사 주차 정보

- 출처: [https://www.data.go.kr/data/15095047/openapi.do](https://www.data.go.kr/data/15095047/openapi.do)
- 용도:
  - 인천공항 주차장 현황 수집
  - 인천공항은 혼잡도/잔여 면수 조회에는 포함
  - `parking`, `parkingarea`, `floor`, `datetm` 형태의 응답을 파싱
  - `datetm`은 `yyyyMMddHHmmss.SSS` 형태로 내려올 수 있어 KST 관측 시각으로 해석한 뒤 UTC로 저장
- 운영 주의:
  - `.env` 또는 `.env.odroid`에서 `ENABLE_INCHEON_COLLECTION=true`여야 한다.
  - `AIRPORT_CODES_CSV`에 `ICN`이 빠져 있으면 인천공항은 대시보드/수집 대상에서 빠진다.
  - 한국공항공사 `15056803`이 한도 초과 상태여도 인천 전용 API는 별도 기관 API이므로 계속 시도한다.
- provider 라이브러리: krairport `parking_raw_set(provider="iiac")`로 조회하고 `parse_parking_observation`으로
  해석한다. `floor`의 T1/T2 터미널과 단기·장기·예약·화물 종류 분류도 SDK가 하며, 터미널 접두어나 알려진 종류가
  없는 명칭은 그 행의 해석 실패다(예전 T1·`incheon` 대체값 없음). 이력은 분 단위, Map current는 초 단위 KST다.

## 4. 인천국제공항공사 주차요금 정보

- 출처: [https://www.data.go.kr/data/15095053/openapi.do](https://www.data.go.kr/data/15095053/openapi.do)
- 용도:
  - 인천공항 주차요금 계산
  - `charid`, `chardesc`, `datetime` 형태의 응답을 요금 규칙으로 변환
- 현재 매핑:
  - `FB00000001`, `NF00000001`: T1/T2 단기주차장
  - `FB00000002`, `NF00000002`: T1/T2 장기주차장
  - `FB00000003`, `NF00000003`: T1/T2 예약주차장
- 운영 주의:
  - `ENABLE_INCHEON_FEE_COLLECTION=true`일 때만 수집한다.
  - 요금표의 T1/T2와 단기·장기·예약 분류를 실제 주차장 `terminal/category`에 연결한다.
    장기·예약 주차장의 이름은 요금표 접두어와 다를 수 있다. 이름이 매칭되지 않은 특정 규칙을 공항 공통으로 저장하지 않는다.
  - 기본·추가요금과 양의 일 최대요금이 완전해야 저장하며, 소형 요금을 대형에 복제하지 않는다.
- provider 라이브러리: krairport `iiac_parking_fee_raw_set()`(https, 완결성 검증, 형식 변경 감지 `IIAC_PARKING_FEE`)로
  조회하고 `parse_iiac_parking_fees`로 해석한다. 실응답(2026-12-02)은 15개 표 35행이며 단기·장기·예약 3표만 쓴다.
  모르는 문구·중복 행은 건너뛰고 세며(경고), 필수 규칙(추가 단위·일 최대·있는 기본 설명·유효 `datetime`)을 못 찾을 때만
  원문 행이 `parse_status=failed`가 되고 규칙은 저장하지 않는다. 그 실행 결과에는 `error_code=PARKING_FEE_PARSE_FAILED`
  (형식 변경이면 `SOURCE_SCHEMA_DRIFT`)와 `incheon_fee_consecutive_parse_failures`가 실리고, 연속 3회 이상이면 ERROR 로그
  `parking_fee_parse_failed`다. 요금표 `source_updated_at`은 그 표 행들의 `datetime` 중 가장 늦은 값이다(실응답은 분 단위).

## 5. 한국공항공사 전국공항 주차요금

- 출처: [https://www.data.go.kr/data/15038474/openapi.do](https://www.data.go.kr/data/15038474/openapi.do)
- 용도:
  - 한국공항공사 관리 공항의 주차요금 계산
  - 소형/대형, 평일/주말/공휴일 요금 규칙 저장
- provider 라이브러리: krairport의 `parking_fees(airport_code=...)` typed `ParkingFee`를 사용한다.
  형제 SDK PR #13의 머지 commit `e60b5280462803d00575cf9a16911681057d5ea6`에서 실제
  `parkingParkingName`, `parkingMaxAccount`와 소형/대형·평일/휴일의 무료/기본/추가/최대 필드를 보완했다.
  Forest는 정규화된 값을 저장 도메인으로 옮기며 공급자 필드를 재파싱하지 않는다.
  원 항목은 감사용으로 보존한다. 오프라인 fixture 원문은 SDK `parse_kac_parking_fee`로 같은 규칙에 따라 해석한다.
  SDK 해석 오류는 원문 행 `parse_error`에 `kac_fee <공항>: KrairportParseError: <메시지>`로 남는다.
  초기 raw 경로와 대문자 필드명 오해의 이력은 [krairport 전환 이력](#krairport-전환-이력adr-004)에 둔다.
- 운영 주의: `ENABLE_FEE_COLLECTION`을 켜도 요금표는 매5분 재조회하지 않는다.
  기존 공항 job에서 공항별로 성공24시간·실패4시간 뒤에만 다시 시도한다. `RawApiResponse`의
  내부 `fee_refresh_contract=kac_fee_daily:v1`·공항·처리 상태·시각을 재사용하며 새 스케줄/테이블은 없다.
  legacy `received`를 성공으로 추정하지 않고, 유예 tick에서는 이전 실패/확인 시각을 바꾸지 않는다.
  `fee_rule_count=0`은 그 tick의 요금 반영0일 수 있으며 DB 규칙이 없다는 뜻은 아니다.
- 이 간격은 내부 논리 시도 정책이며 제공기관의 실제 키별 허용량 보장이 아니다. KAC 요금 SDK는
  즉시 재시도를0으로 지정하고 기존 전역 quota 유예를 우선한다. 원문 기록용 계약 표지를 provider query에 보내지 않는다.

## 6. 한국공항공사 항공편 출도착(GW)

- 출처: [https://www.data.go.kr/data/15158625/openapi.do](https://www.data.go.kr/data/15158625/openapi.do)
- 호출: `https://apis.data.go.kr/B551178/flight-status/depart`, `/arrival` — `python-krairport-api`의
  `KrairportClient.flight_status(airport_code, searchday)`(→ `client.kac.flight_status()`)가 부른다.
  100행 페이지를 두 방향 끝까지 읽고, 메타데이터·항목 수·중복·공동운항 `fid` 공유 정합성이 맞지 않으면
  부분 결과 대신 예외다. 시각은 KST, 공항명·노선 구분·대표 편명(`master_flight_id`)은 라이브러리가 정규화한다.
- 용도: 선택 공항 하루 출도착을 하루 흐름 오버레이 차트·공항 출도착 export(`/v1/service/exports/airports/{IATA}/flights`)에 표시.
- 재시도 0(엄격한 호출 상한). 주차 현황 수집과 별개이며 `parking_snapshots`에는 저장하지 않는다.
- 옛 ODCloud `FlightStatusListDTL`(15113771)·`openapi.airport.co.kr` `FlightStatusList` XML 경로와 그 자체 파서는
  2026-12-02 삭제했다(이미 운영 경로가 아니었다).

## 7. 인천국제공항공사 여객기 운항 정보

- 출처: [https://www.data.go.kr/data/15112968/openapi.do](https://www.data.go.kr/data/15112968/openapi.do)
- 호출: HTTPS `StatusOfPassengerFlightsDeOdp/getPassengerDeparturesDeOdp`, `getPassengerArrivalsDeOdp` —
  `KrairportClient.flight_status_report(airport_code="ICN", searchday)`(→ `client.iiac.flight_status_report()`)가
  `from_time=0000`·`to_time=2400`·`lang=K`·`inqtimechcd=S`(예정시각 기준)·1000행 페이지로 두 방향 끝까지 읽는다
  (하루 약 4회 GET). 평문 http는 data.go.kr에서 응답이 멈춘다.
- `inqtimechcd`: 두 모드 모두 `searchday`는 예정 날짜로 거른다. E(변경시각 기준)는 변경시각이 조회일 밖인 운항
  (전날 밤에 일찍 떠난 00시대 예정편, 자정을 넘긴 지연편)을 어느 날에도 내지 않아 S로 바꿨다(2026-12-02 실측 비교,
  krairport `docs/iiac-flight-status.md`). 변경시각은 행의 `estimatedDateTime`에 그대로 있어 마커 시각은 같다.
  그래서 인천 마커 몇 개가 조회일 0~24시 밖(전날 23시대·다음 날 0시대)에 놓일 수 있다.
- 하루 규모: 2026-12-02 출발 1,179행·도착 1,166행(공동운항 판매편 포함, 운항편은 544·535).
  2026-12-02 이전 forest는 `numOfRows=500` 한 페이지만 읽어 하루의 앞 500행(출발은 대략 12시대까지)만 보였다.
- 라이브러리가 정규화하는 필드: `flightId`, `airline`, `airport`/`airportCode`(상대 공항),
  `scheduleDateTime`/`estimatedDateTime`(KST), `remark`, `typeOfFlight`, `codeshare`(Master/Slave),
  `masterflightid`, `fid`, `terminalid`, `gatenumber`. 봉투·페이지 이탈과 키 이름 변경(schema drift)은 하루 전체
  실패, 행 하나의 이탈은 그 행만 버리고 센다(forest가 WARNING으로 수만 남긴다). 대표 운항편을 응답 안에서 찾지
  못한 판매편은 자기 마커가 된다.
- 표시 정규화(forest): 출발은 `인천 → 상대 공항`, 도착은 `상대 공항 → 인천`(인천 쪽 이름은 원천에 없어
  `HOME_AIRPORT_LABELS`가 채운다). 주차 스냅샷 수집과 별개이며 `parking_snapshots`에는 저장하지 않는다.
- 공개 조회 경로라 SDK 재시도는 1회, `Retry-After`는 3초까지만 기다린다.
- 호출 보호(KAC·인천 공통, `FlightStatusService`): 공개 경로·export 모두 오늘 ±1일만, 공항·날짜 LRU 캐시(128),
  `upstream_error` 60초 캐시, 서로 다른 조회 동시 4개·프로세스 공유 초당 4호출, 조회 하나 45초 상한. 호출 제한은
  GW 초당 제한(23)이면 30초, 일일 호출량(22)·코드 모름이면 `UPSTREAM_RATE_LIMIT_BACKOFF_SECONDS`(1시간) 보류.

## 공동운항 마커 묶음(forest 정책)

- 라이브러리는 원천 행(판매편 포함)을 그대로 돌려주고 대표 운항편만 알린다. 같은 운항을 마커 하나로 묶는 것은
  화면·export의 표시 정책이라 forest `flight_status_items()`가 한다.
- 묶음 키: (공항, 방향, 예정시각, `master_flight_id` 또는 자기 편명). 대표 행은 운항편이고
  `flight_number`는 편명 정렬 `" / "` 결합, `codeshare_flight_numbers`는 원천 편명 전부다.
- 2026-12-02 이전 인천은 키가 (방향, 변경시각, 출발지, 도착지) 추정이었다. 시각·노선이 같은 다른 운항(예: 06:24
  후쿠오카행 7C1401과 OZ132)을 한 마커로 합쳤고, 이제는 원천의 대표 운항편 관계로만 묶는다.

## 8. 한국천문연구원 특일 정보

- 출처: [https://www.data.go.kr/data/15012690/openapi.do](https://www.data.go.kr/data/15012690/openapi.do)
- 호출 URL: [http://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo](http://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo)
- 용도:
  - 지난주/이번주/다음주 공휴일 문장 표시
  - 최근 7일 시계열 차트의 공휴일/토요일/일요일 날짜 배경 강조
  - 최근 8개 공휴일/토요일/일요일 날짜별 시간대 잔여 주차면 패턴 분석
- 현재 호출 방식:
  - `solYear=YYYY`
  - `solMonth=MM`
  - `numOfRows=50`
- 파싱 필드:
  - `dateName`
  - `isHoliday`
  - `locdate`
- 운영 주의:
  - 공휴일 정보는 주차 스냅샷 수집 대상이 아니다.
  - 백엔드는 월 단위로 조회하고 `HOLIDAY_CACHE_SECONDS` 동안 캐시한다.
  - 호출·파싱은 `python-kasi-api`의 `holiday_month()`(https)만 쓴다. 총건수를 확인할 수 없거나 형식이 어긋난
    행이 있는 달은 빈 달이 아니라 `upstream_error`다.
  - 같은 날짜에 공휴일명이 여러 개 있으면 날짜별 표시에서는 이름을 묶어서 보여준다.
  - 주차 데이터가 없는 미래 특수일은 목록에는 표시될 수 있지만, 공휴일/토/일요일 패턴의 관측값은 비어 있을 수 있다.

## 수집 전략

- 주차 현황 원본은 n150 운영 기준 5분 주기로 수집한다. 외부 API rate limit이 관측되면
  backoff 설정이 우선하며, 실제 관측 시각은 수집 시각과 별도로 기록한다.
- 기본 주기 수집은 `15056803` 기반 `kac_parking`을 사용하고, 설정에 따라 `incheon_parking`, `incheon_fee`, `kac_fee`를 함께 시도한다.
- `15095047`, `15095053`, `15038474`는 별도 플래그를 켰을 때만 시도한다.
- `kac_parking`이 한도 초과 상태이면 한국공항공사 주차/요금 소스는 건너뛰지만, 인천 전용 소스가 켜져 있으면 인천 주차/요금 수집은 계속 진행한다.
- 비행편 API는 주기 수집 대상이 아니라 화면 조회 시 5분 캐시로 호출한다.
- 공휴일 API는 주기 수집 대상이 아니라 화면/분석 조회 시 월 단위로 호출하고 기본 1일 캐시를 사용한다.
- 원본 응답은 필요 시 추적할 수 있도록 저장한다.
- 분석 화면에서는 원본 수집 데이터에서 10분 단위 시계열을 다시 계산해 사용한다.
- 시계열 저장용 별도 테이블을 두기보다, 우선은 `parking_snapshots` 기반 집계를 사용한다.
- 인증키가 없는 개발 모드에서는 샘플 클라이언트가 동작할 수 있으므로, 실데이터 여부는 `client_mode`로 반드시 확인한다.

## krairport 전환 이력(ADR-004)

[ADR-004](../adr/004-krairport-provider-library.md)에서 옮긴 구현 이력이다. 결정 자체는 ADR에 있다.

- **2026-08-23 최초 구현의 raw 경로**: 당시 krairport의 요금 typed model(`ParkingFee`)은 parking-radar가 실제로
  필요한 필드(휴일 요금, 분당 추가요금)를 담지 못하거나 검증된 필드명과 달랐다. 그래서 요금은 typed model 대신
  범용 escape hatch를 썼고, T-030 구현에서 KAC 주차현황/요금·IIAC 주차현황/요금 4개 fetch가 모두
  `kac_raw_items`/`iiac_raw_items`로 원본에 가까운 item dict를 받아 `parsers.py` 자체 파싱을 그대로 썼다.
- **주차 현황·주차요금 전환(T-030)**: `backend/pyproject.toml`에
  `python-krairport-api @ git+https://github.com/digitie/python-krairport-api@<sha>` PEP 508 direct reference로
  의존성을 추가했다(`[tool.uv.sources]`는 Docker 빌드가 plain `pip install -e ".[dev]"`를 써서 인식되지 않아 폐기 —
  direct reference는 pip/uv 양쪽에서 동작한다). `backend/Dockerfile`에 `git`을 추가했다(pip의 git+https 설치용).
  `collection.py`의 `KrairportPublicDataClient`가 4개 fetch를 대체했고 `parsers.py`는 입력 형태만(XML/JSON
  envelope → 사전 추출된 item list) 넓혔다. WSL 1차 72 passed, Docker 2차 69 passed(`test_cutover_guards.py` 3개 제외).
- **비행편 전환(T-029)**: `flight_status.py`의 `LiveFlightStatusClient`를 `KrairportFlightStatusClient`로 교체했다.
  KAC ODCloud(`FlightStatusListDTL`)는 krairport에 없어 `api.odcloud.kr` 호스트를 쓰는
  `KacClient.flight_status_detail_raw_items()`(sync/async)를 라이브러리에 추가하고 facade에
  `kac_flight_status_detail_raw_items()`로 노출했다
  (`python-krairport-api` PR [#7](https://github.com/digitie/python-krairport-api/pull/7), `cbe4d13`). IIAC는 기존
  `iiac_raw_items("StatusOfPassengerFlightsDeOdp", "getPassengerDeparturesDeOdp"/"getPassengerArrivalsDeOdp", ...)`가
  endpoint와 일치해 라이브러리 수정 없이 전환했다. `parse_incheon_flight_status_json`에 사전 추출 item list 분기
  (`_incheon_flight_section_items`)를 더했다. 죽은 코드 `_fetch_legacy_kac_status`·`_raise_for_upstream_status`/
  `MAX_UPSTREAM_ERROR_BODY_LENGTH`를 지웠다. 리뷰(Popper)가 지적한 rate-limit backoff 비대칭(비행편은 페이지 조회마다
  즉시 호출)을 반영해 `KrairportRateLimitError`를 `status: "rate_limited"`로 구분하고
  `Settings.upstream_rate_limit_backoff_seconds` 동안 `FlightStatusService._cache`에 캐시한다(DB 영속화는 없다).
- **live smoke로 찾은 문제 2건(2026-08-23)**: 실제 `DATA_GO_KR_SERVICE_KEY`로 전체 파이프라인을 돌려 fixture로는 못
  잡는 문제를 찾았다.
  1. krairport가 `https://openapi.airport.co.kr`로 호출했는데 이 게이트웨이는 `http://`로만 정상 응답한다(https는 요청과
     무관하게 `resultCode=99 "NO OPENAPI SERVICE ERROR."`). 모든 KAC endpoint가 영향받는 host-level 버그로,
     `python-krairport-api` PR [#6](https://github.com/digitie/python-krairport-api/pull/6)(`88d47ca`)로 고치고 pin을 올렸다.
  2. KAC 요금 파서·`_kac_fee_sample_items`·`tests/fixtures/kac_fee_gmp.xml`이 `PARKING_BASIC_ACCOUNT` 형태를 가정했지만
     실제 API는 `parkingBasicAccount`(camelCase)다. `_append_fee_rule`의 조기 return 때문에 전환 이전부터 KAC 요금 live
     수집이 조용히 빈 배열이었을 가능성이 높다. 실제 필드명으로 파서·sample·fixture를 고쳤다.
  수정 뒤 `CollectionService.collect()` end-to-end: `status=success`, `raw_response_count=6`, `snapshot_count=30`,
  `fee_rule_count=56`, `errors=[]`.
- **함께 발견한 무관한 버그**: `backend/tests/test_cutover_guards.py`의 `Path(__file__).parents[2]`가 로컬 디렉터리
  깊이 기준이라 Docker `/app/tests/`에서 `ModuleNotFoundError: No module named 'observe_cutover'`로 깨졌다(커밋
  `481cb78`부터, 전환과 무관). 당시 별도 task로 넘겼다.
- **2026-10-28 KAC 요금 typed 전환**: 형제 SDK PR #13 머지 commit `e60b5280462803d00575cf9a16911681057d5ea6`의
  `parking_fees(airport_code=...)`와 완전한 nullable `ParkingFee`로 옮겼다(위 5절).

## 접근 상태 확인 메모

최종 수동 확인 기준:

- `2026-05-09`

운영 메모:

- 승인 직후에는 data.go.kr 활용신청 반영이 지연될 수 있다.
- 따라서 "승인됨"과 "즉시 호출 가능"을 같은 뜻으로 보면 안 된다.
- 수집원을 바꾸거나 플래그를 켜기 전에는 실제 호출 결과를 다시 확인한다.
- `2026-05-09` 기준 현재 서비스 키로 `15095047` 인천 주차 정보는 `resultCode=00`, `NORMAL SERVICE.`를 반환했다.
- `2026-05-09` 기준 현재 서비스 키로 `15095053` 인천 주차요금 정보는 `resultCode=00`을 반환했다.
- `2026-05-09` 기준 현재 서비스 키로 `15112968` 인천 여객기 운항 정보의 도착/출발 엔드포인트는 모두 `resultCode=00`을 반환했다.
- `2026-05-09` 기준 현재 서비스 키로 `15113771` 한국공항공사 실시간 항공운항 현황 정보 상세 조회 서비스는 정상 응답을 반환했다.
- 기존 `15000126` 계열 `FlightStatusList/getFlightStatusList`는 현재 서비스 키로 `resultCode=99`, `SERVICE ACCESS DENIED ERROR.`가 반환되어 live 호출에서 사용하지 않는다.

당시 기준 판단:

- `15056803`
  - 한국공항공사 공항 주차장 정보
  - 기본 실시간 수집원으로 사용
- `15063437`
  - 혼잡도 라벨 참고용 후보
  - 기본 수집원으로는 미사용
- `15038474`
  - 요금 데이터 용도
  - 주차 현황 수집과 분리해서 다룬다
- `15095047`
  - 인천공항 전용 소스
  - 기관이 달라 별도 접근 상태를 따로 본다
- `15095053`
  - 인천공항 요금 전용 소스
  - 단기/장기/예약 주차장 접두어 기준으로 요금 규칙을 연결한다
- `15112968`
  - 인천공항 비행편 마커용 조회 소스
  - 도착/출발 엔드포인트를 각각 호출해 하나의 응답으로 정규화한다
- `15113771`
  - 한국공항공사 공항 비행편 마커용 조회 소스
  - ODCloud JSON API이며 날짜/공항 조건으로 필터링해서 사용한다
  - 주차장 수집 제한과 분리해서 본다
- `15012690`
  - 한국천문연구원 특일 정보
  - `2026-05-09` 기준 현재 서비스 키로 `2026년 5월` 조회 시 `resultCode=00`을 반환했다.
  - 응답에는 `20260501 노동절`, `20260505 어린이날`, `20260524 부처님오신날`, `20260525 대체공휴일(부처님오신날)`이 포함되어 있었다.

관련 문서:

- [current-state.md](../current-state.md)
- [collection.md](collection.md)
