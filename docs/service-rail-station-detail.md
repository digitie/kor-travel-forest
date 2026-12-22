# 철도역 상세 service export — 도시철도 역 하루 시간표·다음 열차

2026-12-02 추가. 지하철(도시철도) 역 상세 시트(행선지별 다음 열차, 전체 예정 시간표, 첫차·막차)를 철도역 export 키 하나로 채우는
service export다. [주유소 상세 계약](service-fuel-station-detail.md)과 같은 소비자·인증·
오류 봉투·ETag 관례를 따른다. 새 표·migration·원천 조회는 없다 — 공개 `/v1/forest/rail/timetables`와 같은 저장 시간표 조회
(`stored_rail_timetables`)와 다음 열차 규칙(`upcoming_clock`)을 그대로 쓴다. **예정 시간표이며 실시간 도착 정보가 아니다.**

## 소비자·인증·키

- **PinVi 서버**(첫 소비자, 2026-12-02 소유자 결정 — Map ADR-135 / PinVi ADR-086)가 서버 대 서버로 직접 부른다. 시트를 열 때 한 번 부른다.
- 인증·경계는 다른 export와 같다([생산자 운영 계약](architecture/service-exports.md) §1): 토큰
  `X-Kor-Travel-Forest-Service-Token`과 허용 대역 peer가 모두 맞아야 하고, 어긋나면 **code 없는 404**다. 운영은 API gateway
  (12401) export location이 앞단이며 PinVi 호스트가 `FOREST_EXPORT_CONSUMER_CIDR` allowlist에 있어야 한다.
- **gateway 동시 상한**: 상세 시트 경로(역 시간표, 주유소 가격 분포)는 Map 일괄 paging과 **다른 몫**(`forest_export_detail`,
  listener 전체 8)을 쓴다. 넘으면 gateway가 503 problem `code=EXPORT_BUSY`, `Retry-After: 10`을 낸다(backend에 닿지 않는다).
- 응답 공통: weak ETag(`meta.generated_at` 제외 본문) — `If-None-Match` 일치 시 304, 512바이트 이상 gzip, `Cache-Control: private, no-cache`.
  404 problem의 가산 `code`가 "대상 없음"을 가른다(인증 404에는 code가 없다). 503은 모두 `code`와 `Retry-After`가 있다
  ([503 code 표](map-service-exports-handoff.md#503-사유-code와-retry-after-2026-11-24)).
- 키는 Map이 준 forest 철도역 키 **`identity_key`**다(= `/v1/service/exports/rail-stations` item의 `natural_key` 값,
  `rail_station_references.identity_key`). 응답도 같은 이름 `identity_key`로 되돌려 준다.
  - 도시철도(KRIC 공개 파일 `kric_public_file`): `운영기관|노선|역번호|역명`, 예: `서울교통공사|2호선|222|강남`.
  - 일반철도·KTX(`kric_general_portal`): `kric_general_portal:<역 id>`.
- 키는 경로 한 마디로 **URL 인코딩**해서 넣는다(`encodeURIComponent`). `|`는 인코딩하지 않아도 되고 한글·공백·`/`는 인코딩한다.
- **`kric_general_portal:`로 시작하는 키(일반철도·KTX)는 부르지 않는다** — 접두어만으로 시간표가 없다고 정해진다(아래 "일반철도").
  불러도 404 `RAIL_STATION_TIMETABLE_UNSUPPORTED`이고 gateway 상세 몫만 쓴다.
- 키는 철도역 export가 **지금 내는 집합**(승인 head의 membership)에 있어야 한다. 저장돼 있어도 membership에서 빠진 역은
  404 `RAIL_STATION_NOT_FOUND`다(소비자는 그 역을 Map에서 사라진 것처럼 다룬다).

## 시간표

`GET /v1/service/exports/rail-stations/{identity_key}/timetable?date=&direction=`

- `date`(선택): KST 운행 날짜 `YYYY-MM-DD`. 생략하면 오늘. 오늘부터 31일 뒤까지(공휴일 달력이 저장된 범위), 그 밖 422.
  - 오늘: 공개 시간표와 같은 판정 — 공휴일 달력(`rail_service_days`, 확인 48시간 이내)으로 운행 요일을 정하고(`basis=calendar`)
    다음 열차를 계산한다. 0~4시는 전일 운행 연장 여부를 확정하지 않아 `basis=overnight_unresolved`(시간표 없음), 달력이 없거나
    오래됐으면 `calendar_unavailable`(시간표 없음).
  - 오늘이 아닌 날짜: 달력의 그 날짜 운행 요일 시간표(`basis=selected_period`), 다음 열차 없음. 달력에 없으면 `calendar_unavailable`,
    `status=day_unresolved`, `groups=[]` — 다른 요일 시간표를 추정해 내지 않는다.
- `direction`(선택): 행선지(종착역) 이름 하나로 `groups`를 거른다. 값은 응답 `groups[].destination_name`을 그대로 쓴다(모르는 값은 빈 `groups`).
- 본문: `station_name`·`line_name`, `service_date`, `day_code`(7 토요일·8 평일·9 휴일, 못 정하면 null), `basis`, `status`
  (`stored`·`not_collected`·`unlinked`·`day_unresolved`), `collection_status`(최근 수집 결과 `stored`·`no_data`·`error`·`pending`),
  `last_attempt_at`, `collected_at`, `stale`(저장본 24시간 초과), `source_name`(KRIC·부산교통공사), `time_precision`,
  `next_departures_available`, `groups[]`.
- `groups[]`: 관리 화면 역 상세의 행선지 카드와 같은 묶음(행선지 이름별, 첫 시각 순). 각 묶음은 `destination_name`(없으면 null),
  `arrival_only`(도착 시각만 있는 종착 열차), `first_time`·`last_time`(첫차·막차, 원문 표기 `HHMMSS` 또는 `HH:MM`),
  `next_departures`(지금 이후 최대 3개), `departures`(전체 예정, 시각 순). 행은 공개 시간표의 `RailDepartureItem`
  (`train_number`·`departure_time`·`arrival_time`·`origin_name`·`destination_name`)과 같다.
- `next_departures_available=true`는 `basis=calendar`, `status=stored`, 저장본 24시간 이내, 최근 수집이 정상(`collection_status`가 null 또는
  `stored`)일 때만이다. 다음 열차 규칙은 공개 시간표와 같다 — 날짜 없는 계획 시각은 같은 날 05~23시 범위만 다음 열차로 본다.
  false면 `next_departures`는 모두 빈 목록이고 전체 시간표만 참고한다.
- 시간표가 없는 경우도 **200**이다: `status=not_collected`(아직 수집 전), `unlinked`(공식 역 코드와 연결 안 됨), `day_unresolved`.
  `collection_status=no_data`는 "제공기관이 시간표를 주지 않음"이지 운행 없음이 아니다.
- `meta`: `source_collected_at` = 시간표 저장 시각(없으면 null), `source_status` = 저장본이 24시간을 넘었으면 `stale`, 그 밖은 `ok`
  — 시간표가 없는 상태(`not_collected`·`unlinked`·`day_unresolved`)는 원천 실패가 아니라 `status`가 이유를 말한다. `item_count` = `groups`
  안 `departures` 합.

| 상태 | 뜻 |
| --- | --- |
| 200 | 위 본문(시간표 없음 포함) |
| 404 `RAIL_STATION_NOT_FOUND` | 모르는 키, 또는 철도역 export membership에 없는 역 |
| 404 `RAIL_STATION_TIMETABLE_UNSUPPORTED` | 일반철도·KTX 키 — 아래 "일반철도" |
| 422 | `date` 형식·범위, `direction` 길이 |
| 503 `EXPORT_QUERY_TIMEOUT` | 문장 상한 5초 초과(Retry-After 5, `meta` 없음) |
| 503 `TRANSIENT_DB` | 일시 DB 불가·handler 상한 25초 초과 |
| 503 `EXPORT_BUSY` | gateway 상세 몫 동시 상한(8, 주유소 상세와 공유) 초과. Retry-After 10 — 짧게 유한 재시도 |

- **권장 read timeout 10초**(역 1곳 유니크 인덱스 조회 + 저장 시간표 1행, 평소 수십 ms). ETag는 다음 열차가 지나가면 바뀐다.

```json
{"meta":{"generated_at":"2026-12-02T03:00:01Z","source_collected_at":"2026-12-02T02:00:00Z","source_status":"ok","item_count":6},
 "identity_key":"서울교통공사|2호선|222|강남","station_name":"강남","line_name":"2호선","service_date":"2026-12-02",
 "day_code":"8","basis":"calendar","status":"stored","collection_status":"stored","last_attempt_at":"2026-12-02T02:00:00Z",
 "collected_at":"2026-12-02T02:00:00Z","stale":false,"source_name":"KRIC","time_precision":null,"next_departures_available":true,
 "groups":[{"destination_name":"시청","arrival_only":false,"first_time":"053000","last_time":"235800",
   "next_departures":[{"train_number":"2112","departure_time":"121000","arrival_time":null,"origin_name":"성수","destination_name":"시청"},"…"],
   "departures":["…"]},"…"]}
```

## 일반철도·KTX는 역 하나의 시간표가 없다

확인한 원천(2026-12-02): forest의 일반철도 조회는 TAGO 열차정보(`/v1/forest/rail/general/timetable`,
`general_rail_routes.py`)뿐이고 이것은 **출발역·도착역 쌍과 날짜**로만 조회된다(`timetable_list(departure_station_id, arrival_station_id,
departure_date)`). 역 하나의 출발 안내판 API가 없고, 이 경로는 요청 때 제공기관을 부르며 일일 96회 상한으로 보호된다. 키의 역 id
(`kric_general_portal:` 뒤, KRIC 일반철도 역 목록의 id)가 TAGO 역 id(`NAT…`)와 같은 체계라는 연결도 저장돼 있지 않다. KRIC 일반철도 역 목록
(`KricGeneralStationClient`)과 코레일 공개 역 안내(`KorailPublicClient`)는 역 기준정보뿐이다. 그래서 싼 역별 출발 원천이 없어
일반철도 키는 404 `RAIL_STATION_TIMETABLE_UNSUPPORTED`다(키 자체를 모르면 `RAIL_STATION_NOT_FOUND`). 소비자는 접두어로 미리 가려
부르지 않고 시간표 영역을 숨긴다.

검증: `backend/tests/test_service_rail_timetable.py`(행선지 묶음·다음 열차 3개·도착 전용 묶음·공개 시간표와 같은 행·`|` 원문/인코딩 키·
direction 필터·미래 날짜 달력/달력 없음·날짜 범위 422·수집 전 200(`source_status=ok`)·stale·404 code 둘·membership 밖 404·ETag/gzip·인증).
