# 공항 상세 service export — 하루 출도착과 주차 현황·평소 대비

2026-12-02 추가. 공항 상세 시트(오늘 출발·도착, 주차장별 잔여, "평소보다 붐빔/여유", 요일×시 패턴)를 공항 IATA 코드 하나로
채우는 service export 두 경로다. [주유소 상세 계약](service-fuel-station-detail.md)과 같은 소비자·인증·오류 봉투·ETag 관례를
따른다. 새 표·migration·사전집계·원천 수집은 없다 — 공개 경로가 이미 쓰는 서비스 함수를 그대로 부른다.

## 소비자와 인증

- **PinVi 서버**(첫 소비자, 2026-12-02 소유자 결정 — Map ADR-135 / PinVi ADR-086): forest가 원천인 상세 정보는 PinVi 서버가
  forest service export를 **서버 대 서버로 직접** 부른다. 공항 키는 Map이 준 IATA 코드(`/v1/service/exports/airports`의
  `code`)다. 시트를 열 때 두 경로를 병렬로 한 번씩 부른다.
- 인증·경계는 다른 export와 같다([생산자 운영 계약](architecture/service-exports.md) §1): 토큰
  `X-Kor-Travel-Forest-Service-Token`과 허용 대역 peer가 모두 맞아야 하고, 어긋나면 **code 없는 404**다. 운영은 API gateway
  (12301) export location이 앞단이며 PinVi 호스트가 `FOREST_EXPORT_CONSUMER_CIDR` allowlist에 있어야 한다(운영 작업, 이 변경 밖).
- **gateway 동시 상한**: 상세 시트 경로(이 두 경로, 역 시간표, 주유소 가격 분포)는 운영 API gateway(12301)에서 Map 일괄 paging과
  **다른 몫**(`forest_export_detail`, listener 전체 8)을 쓴다. 넘으면 gateway가 503 problem `code=EXPORT_BUSY`, `Retry-After: 10`을
  낸다(backend에 닿지 않는다). 같은 요청을 Retry-After 뒤 짧게 유한 재시도한다.
- 응답 공통: weak ETag(`meta.generated_at` 제외 본문) — `If-None-Match` 일치 시 304, 512바이트 이상 gzip, `Cache-Control: private, no-cache`.
  404 problem의 가산 `code`가 "대상 없음"을 가른다(인증 404에는 code가 없다). 503은 모두 `code`와 `Retry-After`가 있다
  ([503 code 표](map-service-exports-handoff.md#503-사유-code와-retry-after-2026-11-24)).

| 시트 요소 | 요청 | 쓰는 필드 |
| --- | --- | --- |
| 오늘 출발·도착 목록, 방향 탭 | flights | `items[]`(`direction`·`scheduled_at`·`estimated_at`·`status`) |
| 주차장별 잔여 / 총면, 관측 시각 | parking | `lots[]`, `totals` |
| "평소보다 붐빔·평소와 비슷·평소보다 여유" | parking | `typical_now.label`·`comparison`, 주차장별 `lots[].comparison` |
| 요일×시 히트맵(오늘 행 = 오늘 남은 시간 전망) | parking | `weekday_hour.rows[]` |

## 출도착

`GET /v1/service/exports/airports/{iata}/flights?local_date=&direction=`

- `iata`: 3글자 IATA(대소문자 무관, 그 밖 422). `local_date`: KST `YYYY-MM-DD`, 생략하면 오늘, **오늘 ±1일만**(그 밖 422 — 공개 경로의
  프로세스 캐시가 공항·날짜 키라 임의 날짜를 받지 않는다). `direction`: `departure`·`arrival`, 생략하면 전체(방향 미확인 편 포함).
- 본문 `items[]`는 공개 `GET /v1/flights/status`의 `FlightStatusItem`과 같은 schema·같은 계산(코드셰어 합침 포함)이다. 공개 경로와
  **같은 `FlightStatusService`**의 캐시와 single-flight를 공유하므로 공개 화면과 이 export가 제공기관을 따로 부르지 않는다.
  - 캐시: 성공·빈 결과·설정 오류는 오늘 `FLIGHT_STATUS_CACHE_SECONDS`(기본 300초), **오늘이 아닌 날짜는 최소 1800초**
    (`NON_TODAY_CACHE_SECONDS` — 어제는 끝났고 내일은 계획이라 덜 바뀐다). 호출 제한은 제공기관 Retry-After만큼(최소 30초·최대
    `UPSTREAM_RATE_LIMIT_BACKOFF_SECONDS`). `upstream_error`는 캐시하지 않는다(공개 화면의 다음 방문이 다시 시도한다).
  - single-flight(공개 경로 포함): 같은 공항·날짜의 동시 요청은 진행 중인 제공기관 조회 하나를 기다린다. 기다리던 요청이 끊겨도
    조회는 끝까지 돌아 캐시를 채운다(앱 종료 때는 취소한다).
- **이 경로의 실패 보류**: 실패(`upstream_error`·예상 밖 예외) 뒤 **60초**(`FLIGHT_FAILURE_HOLD_SECONDS`) 동안 같은 공항·날짜로 제공기관을
  다시 부르지 않고 503을 낸다. 단, 그동안 공개 경로가 캐시를 다시 채웠으면 보류보다 **캐시를 먼저** 낸다. 대기 상한 20초
  (`FLIGHT_WAIT_SECONDS`)를 넘으면 503(Retry-After 15)이지만 조회는 끊지 않아, 끝나면 캐시가 채워진다(실패로 보류하지 않는다).
- **공유 키 호출량**: 출도착은 공개 앱과 같은 data.go.kr 키를 쓰고, 호출 제한에 걸리면 그 보류가 공개 화면에도 적용된다. 소비자는
  **시트를 열 때 오늘 날짜만** 부르고(미리 데우기·전 공항 순회 금지), 어제·내일은 이용자가 고를 때만 부른다. 위 캐시·single-flight가
  같은 공항·날짜의 반복 호출을 흡수한다.
- **응답 크기**: 하루 전체 한 응답이다(페이지·`since` 없음). 인천 하루 약 1천 편이면 평문 수백 KB, gzip 수십 KB다. `direction`으로
  반을 줄일 수 있다. 시각 필터는 필요해지면 가산한다.
- 출도착 제공기관: krairport `Provider`가 `kac`(한국공항공사 GW, 14개 공항)·`iiac`(인천공항)인 운영 공항. 2026-12-02 기준 운영 중인
  국내 공항 15곳 전부가 해당한다.

| 상태 | 뜻 | 소비자 처리 |
| --- | --- | --- |
| 200 | `status`가 `success`(실제) 또는 `sample`(키 없는 시험 환경의 예시 — 운영에는 없다). 빈 `items`는 "등록된 편 없음"이지 미운항 확정이 아니다 | 목록 표시 |
| 404 `AIRPORT_NOT_FOUND` | 운영 중인 국내 공항 IATA가 아니다 | 출도착 영역 숨김 |
| 404 `AIRPORT_FLIGHTS_UNSUPPORTED` | 공항은 있으나 출도착 제공기관이 없다(현재 해당 공항 없음) | 출도착 영역 숨김 |
| 503 `FLIGHTS_UPSTREAM_UNAVAILABLE` | 제공기관 실패·예상 밖 오류(Retry-After = 실패 보류의 남은 초, 최대 60) 또는 20초 대기 초과(Retry-After 15) | "잠시 후 다시" — Retry-After 뒤 재시도 |
| 503 `FLIGHTS_RATE_LIMITED` | 제공기관 호출 제한 보류 중. Retry-After = 보류가 풀리는 때까지(공개 캐시 남은 시간) | 그때까지 다시 묻지 않는다 |
| 503 `EXPORT_DISABLED` | 운영 설정으로 꺼짐(`ENABLE_FLIGHT_STATUS_MARKERS=false`) 또는 서비스 키 없음. Retry-After 3600 | 출도착 영역 숨김, 경보 |
| 503 `EXPORT_BUSY` | gateway 상세 몫 동시 상한(8) 초과. Retry-After 10 | 짧게 유한 재시도 |
| 503 `TRANSIENT_DB` | handler 전체 상한 25초 초과 등 | Retry-After 뒤 재시도 |

- `meta`: `source_collected_at` = 그 목록을 제공기관에서 받은 시각(캐시 적중이면 캐시의 시각), `source_status` 언제나 `ok`(실패는 503),
  `item_count` = 방향 필터 뒤 수. ETag는 목록이 같아도 캐시가 새로 채워지면(`source_collected_at`) 바뀐다.
- **권장 read timeout 30초** — backend handler 상한 25초보다 길게 둬야 code 있는 503이 소비자에게 닿는다.

```json
{"meta":{"generated_at":"2026-12-02T03:00:01Z","source_collected_at":"2026-12-02T02:58:40Z","source_status":"ok","item_count":1},
 "airport_code":"GMP","local_date":"2026-12-02","direction":"departure","source":"kac_flight_status_gateway","status":"success",
 "items":[{"airport_code":"GMP","direction":"departure","flight_number":"KE1101","codeshare_flight_numbers":["KE1101"],
   "airline":"대한항공","scheduled_at":"2026-12-01T23:30:00Z","estimated_at":"2026-12-01T23:40:00Z","marker_at":"2026-12-01T23:40:00Z",
   "origin_airport":"김포","destination_airport":"제주","status":"출발","line_type":"국내"}]}
```

## 주차

`GET /v1/service/exports/airports/{iata}/parking`

한 번의 호출로 시트 전체를 채운다. 한 요청은 REPEATABLE READ 한 snapshot에서 읽고 문장마다 `statement_timeout` 10초를 건다
(`PARKING_STATEMENT_TIMEOUT_MS`). 세 부분은 공개 경로와 같은 함수다.

- `lots[]` — 공개 `/v1/parking/current`(`latest_parking_statuses`): 주차장마다 마지막 관측(`parking_lot_name`(공개 응답과 같은 이름)·
  `available_spaces`·`total_spaces`·
  `occupied_spaces`·`observed_at`·`status_level`·`congestion_label`), 잔여면 오름차순. 더해 `occupancy_ratio`(%), `fresh`(관측 30분
  이내), `typical`, `comparison`. `parking_lot_id`는 forest 내부 id다(같은 공항 안에서 안정, 키로 저장하지 않는다).
- `lots[].typical` — 공개 `/v1/parking/outlook`(입차 시각 = 지금, 지난 28일)과 같은 계산: 같은 요일·같은 시(KST) 과거 관측의
  `sample_days`·평균/최소/최대 잔여·`full_day_ratio`(그 시간대 만차가 있던 날 %)·`capacity`(표본 기간 최대 총면, 참고값) +
  `occupancy_ratio` = 100 × (1 − 평균 잔여 / **지금의 `total_spaces`**). 분모를 지금 총면으로 두는 것은 일부 구역 폐쇄로 총면이 줄었을 때
  평소를 실제보다 한가하게 보는 치우침을 막기 위해서다(지금 총면이 0이면 `capacity`). 표본이 없으면 null.
- `typical_now` — 공항 단위 평소 대비. **비교에 드는 주차장** = 관측이 30분 이내이고 평소 표본일이 2일 이상(`minimum_sample_days`)인
  주차장. 그 주차장들의 합(분모는 모두 지금의 총면)으로 현재 점유율과 평소 점유율을 내고 `difference_points` = 현재 − 평소(%p).
  `threshold_points`(10) 이상이면 `busier`/"평소보다 붐빔", −10 이하면 `quieter`/"평소보다 여유", 그 사이는 `usual`/"평소와 비슷".
  비교할 주차장이 없으면 `insufficient`, `label=null`(200이다 — 비교 배지만 숨긴다). 주차장별 `lots[].comparison`도 같은 규칙이다.
- `weekday_hour` — 공개 `/v1/parking/analytics/by-weekday-hour`(기본 14일, 대시보드 히트맵)의 **사전집계**(`analytics_caches`, 갱신 대기
  중인 직전 값 최대 2시간 포함). 사전집계가 없으면 `weekday_hour=null`, `weekday_hour_available=false`다 — 요청 경로(단일 worker의
  event loop)에서 14일 원본을 다시 계산하지 않는다. 소비자는 히트맵만 숨긴다(정기 갱신 뒤 채워진다). `rows[]`는 관측이 있는 요일만(0=월…6=일), 각
  `average_available_spaces`는 0~23시 24칸(관측 없는 시 null). **단위 주의**: 칸 값은 그 요일·시 **주차장 관측 하나당** 평균 잔여면이다
  (공항 합계 아님). 같은 공항 안의 상대 비교(어느 요일·시가 여유로운가)에 쓴다. 오늘 요일 행의 지금 이후 칸이 "오늘 남은 시간 전망"이다.
- `totals` — 신선한(30분 이내) 주차장의 합(`lot_count`·잔여·총면·점유율·가장 늦은 관측). 신선한 주차장이 없으면 값이 null.
- `meta`: `source_collected_at` = 가장 늦은 주차장 관측, `source_status` = 그 관측이 30분을 넘으면 `stale`(수집 지연 — 시트는 관측 시각을
  함께 보여 준다), `item_count` = `lots` 수.

| 상태 | 뜻 |
| --- | --- |
| 200 | 위 본문. 표본 부족은 200(`insufficient`) |
| 404 `AIRPORT_NOT_FOUND` | 운영 중인 국내 공항 IATA가 아니다(저장된 공항도 아님) |
| 404 `AIRPORT_NO_PARKING_DATA` | 공항은 있으나 저장된 주차 관측이 없다 — `/airports` export의 `has_parking_data=false`와 같은 뜻. 주차 영역을 숨긴다 |
| 503 `EXPORT_QUERY_TIMEOUT` | 문장 상한 10초 초과(57014). Retry-After 5, `meta` 없음 |
| 503 `TRANSIENT_DB` | 일시 DB 불가·handler 상한 25초 초과 |
| 503 `EXPORT_BUSY` | gateway 상세 몫 동시 상한(8) 초과. Retry-After 10 |

- **권장 read timeout 30초**(backend handler 상한 25초보다 길게 — code 있는 503이 닿게). 평소 수십~수백 ms다.

```json
{"meta":{"generated_at":"2026-12-02T03:00:01Z","source_collected_at":"2026-12-02T02:55:00Z","source_status":"ok","item_count":2},
 "airport_code":"GMP","airport_name":"김포국제공항",
 "totals":{"lot_count":2,"available_spaces":310,"total_spaces":2400,"occupancy_ratio":87.1,"observed_at":"2026-12-02T02:55:00Z"},
 "lots":[{"parking_lot_id":3,"parking_lot_name":"국내선 제1주차장","terminal":"국내선","category":"단기","available_spaces":27,"total_spaces":1200,
   "occupied_spaces":1173,"occupancy_ratio":97.8,"status_level":"warning","congestion_label":"혼잡","observed_at":"2026-12-02T02:55:00Z",
   "fresh":true,"typical":{"sample_days":4,"average_available_spaces":180.5,"minimum_available_spaces":40,"maximum_available_spaces":320,
   "full_day_ratio":0.0,"capacity":1200,"occupancy_ratio":85.0},"comparison":"busier"},"…"],"weekday_hour_available":true,
 "typical_now":{"weekday":2,"hour":12,"history_days":28,"minimum_sample_days":2,"threshold_points":10.0,"lot_count":2,
   "occupancy_ratio":87.1,"typical_occupancy_ratio":74.6,"difference_points":12.5,"comparison":"busier","label":"평소보다 붐빔"},
 "weekday_hour":{"history_days":14,"rows":[{"weekday":0,"weekday_name":"월","observations":2016,
   "average_available_spaces":[412.5,430.0,"…",null]},"…"]}}
```

검증: `backend/tests/test_service_airport_detail.py`(공개 비행편과 같은 items·방향 필터·ETag·404 code 둘·날짜 창·제공기관 실패 503과 보류 중
무호출·예상 밖 예외 503·보류 중 공개 경로가 채운 캐시 제공·호출 제한·설정 꺼짐·공유 single-flight와 대기 상한 뒤 이어받기·종료 취소·
오늘 아닌 날짜 긴 캐시·인증; 주차 공개 current/outlook/요일×시와 같은 값·사전집계 없음 null(요청 경로 계산 금지)·지금 총면 분모·
평소 비교 임계·표본 부족·stale·404 code 둘·ETag/gzip·인증), gateway 몫은 `test_gateway_guard_rails.py`·`scripts/gateway-probe.py`. PinVi 쪽 호출·allowlist·토큰 배포는 소비자·운영 소유 후속이다.
