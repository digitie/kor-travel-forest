# 데이터 소스

## 1. 한국공항공사 항공편 출도착(GW)

- 출처: [https://www.data.go.kr/data/15158625/openapi.do](https://www.data.go.kr/data/15158625/openapi.do)
- 호출: `https://apis.data.go.kr/B551178/flight-status/depart`, `/arrival` — `python-krairport-api`의
  `KrairportClient.flight_status(airport_code, searchday)`(→ `client.kac.flight_status()`)가 부른다.
  100행 페이지를 두 방향 끝까지 읽고, 메타데이터·항목 수·중복·공동운항 `fid` 공유 정합성이 맞지 않으면
  부분 결과 대신 예외다. 시각은 KST, 공항명·노선 구분·대표 편명(`master_flight_id`)은 라이브러리가 정규화한다.
- 용도: 선택 공항 하루 출도착을 공항 출도착 화면·공항 출도착 export(`/v1/service/exports/airports/{IATA}/flights`)에 표시.
- 재시도 0(엄격한 호출 상한). DB에 저장하지 않는다.
- 옛 ODCloud `FlightStatusListDTL`(15113771)·`openapi.airport.co.kr` `FlightStatusList` XML 경로와 그 자체 파서는
  2026-12-02 삭제했다(이미 운영 경로가 아니었다).

## 2. 인천국제공항공사 여객기 운항 정보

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
  `HOME_AIRPORT_LABELS`가 채운다). DB에 저장하지 않는다.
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

## 3. 한국천문연구원 특일 정보

- 출처: [https://www.data.go.kr/data/15012690/openapi.do](https://www.data.go.kr/data/15012690/openapi.do)
- 호출 URL: [http://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo](http://apis.data.go.kr/B090041/openapi/service/SpcdeInfoService/getRestDeInfo)
- 용도:
  - 지난주/이번주/다음주 공휴일 조회(`/v1/holidays/summary`)
- 현재 호출 방식:
  - `solYear=YYYY`
  - `solMonth=MM`
  - `numOfRows=50`
- 파싱 필드:
  - `dateName`
  - `isHoliday`
  - `locdate`
- 운영 주의:
  - 백엔드는 월 단위로 조회하고 `HOLIDAY_CACHE_SECONDS` 동안 캐시한다.
  - 호출·파싱은 `python-kasi-api`의 `holiday_month()`(https)만 쓴다. 총건수를 확인할 수 없거나 형식이 어긋난
    행이 있는 달은 빈 달이 아니라 `upstream_error`다.
  - 같은 날짜에 공휴일명이 여러 개 있으면 날짜별 표시에서는 이름을 묶어서 보여준다.

## 수집 전략

- 비행편 API는 주기 수집 대상이 아니라 화면 조회 시 5분 캐시로 호출한다.
- 공휴일 API는 주기 수집 대상이 아니라 조회 시 월 단위로 호출하고 기본 1일 캐시를 사용한다.
- 원본 응답은 필요 시 추적할 수 있도록 저장한다.
- 인증키가 없는 개발 모드에서는 샘플 클라이언트가 동작할 수 있으므로, 실데이터 여부는 `client_mode`로 반드시 확인한다.

## krairport 전환 이력(ADR-004)

[ADR-004](../adr/004-krairport-provider-library.md)에서 옮긴 구현 이력이다. 결정 자체는 ADR에 있다.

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

## 접근 상태 확인 메모

최종 수동 확인 기준:

- `2026-05-09`

운영 메모:

- 승인 직후에는 data.go.kr 활용신청 반영이 지연될 수 있다.
- 따라서 "승인됨"과 "즉시 호출 가능"을 같은 뜻으로 보면 안 된다.
- 수집원을 바꾸거나 플래그를 켜기 전에는 실제 호출 결과를 다시 확인한다.
- `2026-05-09` 기준 현재 서비스 키로 `15112968` 인천 여객기 운항 정보의 도착/출발 엔드포인트는 모두 `resultCode=00`을 반환했다.
- `2026-05-09` 기준 현재 서비스 키로 `15113771` 한국공항공사 실시간 항공운항 현황 정보 상세 조회 서비스는 정상 응답을 반환했다.
- 기존 `15000126` 계열 `FlightStatusList/getFlightStatusList`는 현재 서비스 키로 `resultCode=99`, `SERVICE ACCESS DENIED ERROR.`가 반환되어 live 호출에서 사용하지 않는다.

당시 기준 판단:

- `15112968`
  - 인천공항 비행편 마커용 조회 소스
  - 도착/출발 엔드포인트를 각각 호출해 하나의 응답으로 정규화한다
- `15113771`
  - 한국공항공사 공항 비행편 마커용 조회 소스
  - ODCloud JSON API이며 날짜/공항 조건으로 필터링해서 사용한다
- `15012690`
  - 한국천문연구원 특일 정보
  - `2026-05-09` 기준 현재 서비스 키로 `2026년 5월` 조회 시 `resultCode=00`을 반환했다.
  - 응답에는 `20260501 노동절`, `20260505 어린이날`, `20260524 부처님오신날`, `20260525 대체공휴일(부처님오신날)`이 포함되어 있었다.

관련 문서:

- [current-state.md](../current-state.md)
- [collection.md](collection.md)
