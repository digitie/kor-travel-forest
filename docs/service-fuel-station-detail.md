# 주유소 상세 service export — 가격 등급·지역 비교(T4)와 30일 가격 이력 사용법

2026-12-02 추가. 주유소 상세 시트가 fuel web(공개 유가 지도)과 같은 내용 — 전산보고·품질인증 배지, 유종별 등급 배지
("B+ 조금 싸요"), 시군구·시도·전국 평균 대비 링 게이지, 시군구 가격 분포, 30일 차트 — 를 오피넷 uni_id 하나로 채우는
service export다. 가격 이력(T4, [가격 이력 계약](map-service-price-history.md))과 같은 자연키·인증·오류 봉투·ETag 관례를
따른다. 새 표·사전집계·원천 조회는 없다.

## 소비자와 인증

service export 토큰(`X-Kor-Travel-Forest-Service-Token`)을 가진 내부 소비자가 부른다. 특정 소비자 전용이 아니다.

- **PinVi 서버**(이 경로의 첫 소비자, 2026-12-02 소유자 결정): 주유소 상세를 Map을 거치지 않고 forest에
  **서버 대 서버로 직접** 부른다(ADR-013의 내부 service 채널). PinVi는 주유소의 오피넷 uni_id를 알고 있다. 시트를 열 때
  아래 두 요청을 (병렬로) 한 번씩 보낸다. 공개 유가 API(fuel-api gateway 12307)를 쓰지 않는 이유는 그 gateway의 동시 요청
  상한이 브라우저용이고 fuel web 사용자와 나눠 쓰기 때문이다.
- **Map**도 같은 토큰으로 같은 경로를 부를 수 있다(요청 때 프록시, 저장하지 않음). 지금 Map은 이 경로를 쓰지 않는다.

인증·경계는 다른 export와 같다([생산자 운영 계약](architecture/service-exports.md) §1): 토큰이 맞고 접속 주소가 허용 대역
안이어야 하며, 하나라도 어긋나면 code 없는 404다. 운영(odroid)에서는 API gateway(12301)의 export location이 앞단이고
`FOREST_EXPORT_CONSUMER_CIDR` allowlist 밖이면 403이다 — **PinVi가 직접 부르려면 PinVi 호스트(서버)가 그 allowlist에
있어야 하고 토큰을 서버 쪽에만 둔다**(브라우저·앱에 토큰을 싣지 않는다). allowlist·토큰 배포는 이 PR이 바꾸지 않는
운영 작업이다. gateway 동시 상한 초과는 503 problem `code=EXPORT_BUSY`, `Retry-After: 10`이다(backend에 닿지 않는다). 몫은 경로마다 다르다
— price-distribution은 상세 시트 몫(`forest_export_detail`, 8, 공항·역 상세와 공유), price-history는 Map 일괄 paging 몫
(`forest_export`, 6)이다. 같은 요청을 Retry-After 뒤 짧게 유한 재시도한다.

| 시트 요소 | 요청 | 쓰는 필드 |
| --- | --- | --- |
| 이름·상표·전산보고·품질인증 배지 | price-distribution | `station.name`·`brand_code`·`brand_name`·`is_electronic`·`is_kpetro` |
| 유종별 등급 배지 | price-distribution | `distribution.station.product_grades[]` |
| 링 게이지(시군구·시도·전국) | price-distribution | `distribution.station.comparisons[]` |
| 시군구 가격 분포 다이얼로그 | price-distribution | `distribution.sigungu`(`histogram`·`quantiles`·`sufficient`) |
| 30일 차트 | price-history | `items[]` |

## 가격 등급·지역 비교

`GET /v1/service/exports/fuel-stations/{station_key}/price-distribution?product_code=`

- `station_key`는 주유소 export의 `natural_key`(오피넷 uni_id, 선행 0 유지)이고 가격 이력 export와 같은 키·같은 조회다
  (`identity_key = 'station:' + station_key`, 유니크 인덱스 1행). 인증은 상위 service router(토큰 + peer CIDR)를 상속한다.
  미인증·허용 대역 밖은 code 없는 404(경로를 숨긴다)다. 그 밖의 404 problem은 가산 `code`로 가른다
  (모두 `Cache-Control: private, no-cache`):

  | code | 뜻 | 소비자 처리 |
  | --- | --- | --- |
  | `STATION_NOT_FOUND` | 모르는 자연키(안정 ID 없는 주유소 포함) | 비교 영역을 숨긴다 |
  | `STATION_REGION_UNKNOWN` | 주유소는 있으나 시도·시군구 정보가 없어 지역 비교를 못 한다 | 비교 영역을 숨긴다(다음 수집이 고칠 수 있다) |
  | `STATION_NOT_PRICED` | 주유소는 있으나 현재 공개 세대에 이 주유소의 가격이 하나도 없다(폐업·이번 세대 미수집) | 비교 영역을 숨긴다. 다음 세대에서 풀릴 수 있어 오래 캐시하지 않는다 |

  `STATION_NOT_PRICED`는 200 "등급 없음"(빈 `product_grades`)으로 주지 않는다 — 소비자가 그 200을 정상 결과로 캐시하지
  않게 하려는 것으로, 공개 세대 없음 503과 같은 이유다.
- `product_code`(선택): 비교·분포를 계산할 유종 하나. **다섯 값만 받는다** — B027 휘발유, D047 경유, B034 고급휘발유,
  K015 LPG, C004 등유. 그 밖의 값은 소문자(`b027`)·앞뒤 공백·빈 값(`product_code=`)까지 모두 422다(빈 값을 생략으로
  보지 않는다 — 기본 유종을 원하면 매개변수를 빼고 보낸다). 아무 문자열이나 받으면 공유 전국 가격 색인 cache(16칸)를
  밀어낸다.
  생략하면 B027이고, 그 주유소가 현재 공개 세대에서 휘발유를 팔지 않으면 경유→고급휘발유→LPG→등유 순으로 처음 파는
  유종이다. 이 선택은 계산 전에 그 주유소의 공개 세대 유종을 한 번 읽어(기본키 앞부분 조회) 정하므로 계산은 한 번이다.
  명시한 유종은 바꾸지 않는다(팔지 않으면 아래 `sells_product=false`). 실제로 계산한 유종은 `distribution.product_code`다.
- 본문 `distribution`은 공개 `GET /v1/forest/fuel/price-distribution?station_id=&product_code=`와 **같은 함수·같은 schema**
  (`FuelPriceDistributionResponse`)다. 필터는 없음(공개 화면 기본)이다. 두 경로가 어긋날 수 없게 schema를 새로 만들지 않았다.
  `distribution.station.station_id`는 forest 내부 정수 id라 Map은 쓰지 않는다(키는 `station_key`).
- `station`(최상위): 같은 주유소 행 조회(유니크 인덱스 1행, 추가 조회 없음)에서 읽은 시트 머리 요약 —
  `name`(문자열), `brand_code`·`brand_name`(nullable 문자열), `is_electronic`·`is_kpetro`(nullable bool, 아래 "station 요약의
  인증 표시" — false는 확인된 아님, null은 미확인).
- 한 시트에 필요한 것을 한 번에 준다.
  - `station.product_grades[]`: 이 주유소가 파는 **모든 유종**의 같은 시군구 안 위치(`price`, `percentile`, `grade`, `grade_label`,
    `sufficient`, 시군구 `station_count`·최저·평균·최고). 고른 유종이 먼저다. 유종 배지용.
  - `station.comparisons[]`: 고른 유종의 시군구·시도·전국(`scope` = `sigungu`/`sido`/`nationwide`) 비교 — 평균 대비 `difference`(원),
    `percentile`, `grade`. 링 게이지용.
  - `sigungu`: 고른 유종의 시군구 분포(`histogram[]` 1·2·5×10^k원 폭 반열린 구간, `quantiles[]` 0~100% 10단위, `bin_width`). 분포 다이얼로그용.
  - `grade_rule[]`, `minimum_sample`(3): 등급 표. 규칙 정본은 `backend/app/services/fuel_price_distribution.py` `GRADE_RULE`이다.
- **표본 부족은 200이다.** 범위의 주유소가 `minimum_sample` 미만이면 그 비교는 `sufficient=false`, `grade=null`,
  `grade_label=null`(백분위·평균은 그대로)이고 `sigungu.sufficient=false`면 분포 그래프를 그리지 않는다.
  고른 유종을 팔지 않거나 이번 세대에 가격이 없으면 `station.sells_product=false`, `price=null`, `comparisons=[]`이며
  `product_grades`는 그대로 준다.
- 공개 유가 통계 세대가 아직 한 번도 없으면 503 problem **`code=EXPORT_NO_PUBLISHED_STATISTICS`**,
  `detail="공개된 유가 통계 세대가 없습니다."`, `Retry-After: 3600`이다. 이 503에는 **`meta`가 없다**(가격 이력의
  `EXPORT_NO_HISTORY` 503이 싣는 `meta.source_status=failed`와 다른 code다). 소비자는 일시 상태로 다루고(시트의 비교 영역을 숨김) Retry-After 뒤
  다시 묻는다. 일시 DB 불가는 다른 export처럼 503 `TRANSIENT_DB`, handler 전체 상한(25초)
  초과도 503이다.
- **시간 상한**: 한 요청은 REPEATABLE READ 한 snapshot에서 읽고(유종 선택과 계산이 같은 세대를 본다) 문장마다
  `SET LOCAL statement_timeout = 12000`(12초, `DISTRIBUTION_STATEMENT_TIMEOUT_MS`)을 건다. 가격 이력(3초)보다 긴 것은 전국 가격
  색인 첫 적재(유종당 약 1.1만 행, 세대·유종별 10분 프로세스 cache)를 덮기 위해서다. 넘으면(운영자 취소 57014 포함) rollback 뒤
  503 `EXPORT_QUERY_TIMEOUT`, `Retry-After: 5`, `meta` 없음이다(로그 `price distribution query canceled …`). 요청 전체는 handler 상한
  25초가 끊는다. **소비자(PinVi·Map)의 이 경로 read timeout은 30초로 둔다**(최소 15초) — 가격 이력용 짧은 timeout을 그대로 쓰면 cache가 식은
  첫 요청이 forest의 code 있는 503 대신 소비자 쪽 timeout으로 끝난다. cache가 데워진 요청은 수십 ms다.
- `meta`: `generated_at`(응답 생성), `source_collected_at`(계산에 쓴 공개 세대 = `distribution.generated_at`), `source_status`
  (세대가 24시간을 넘으면 `stale`, 아니면 `ok`), `item_count`(= `product_grades` 개수). 새 수집이 공개 대기 중이면
  `distribution.update_pending=true`다.
- weak ETag(`meta.generated_at` 제외한 본문), `If-None-Match` 일치 시 304, 512바이트 이상 gzip(level 1), `Cache-Control: private, no-cache`,
  DB 연결 반납 뒤 JSON/gzip 구성 — 가격 이력과 같은 `_response`다. 계산은 같은 공개 세대 안에서는 결정적이라 세대가 바뀌기 전에는 304다
  (세대가 바뀌거나 `source_status`가 바뀌면 200·새 ETag). **304도 계산 비용은 같다** — ETag는 계산 결과에서 만들므로 서버는 매번
  조회·계산하고 본문 직렬화·전송만 아낀다. 서버 부하를 줄이려면 Map이 공개 세대 주기(약 8시간) 안에서 짧게 캐시한다.

```json
{"meta":{"generated_at":"2026-12-02T03:00:01Z","source_collected_at":"2026-12-02T01:10:00Z","source_status":"ok","item_count":2},
 "station_key":"A0000104",
 "station":{"name":"주유소104","brand_code":"SKE","brand_name":"SK에너지","is_electronic":true,"is_kpetro":false},
 "distribution":{"product_code":"B027","generated_at":"2026-12-02T01:10:00Z","update_pending":false,"minimum_sample":3,
  "sido_value":"01","sigungu_value":"0101","sido_name":"서울","sigungu_name":"종로구",
  "grade_rule":[{"grade":"A+","label":"제일싸요","percentile_below":10.0},"…",{"grade":"D","label":"제일 비싸요","percentile_below":null}],
  "filters_applied":[],
  "sigungu":{"scope":"sigungu","label":"종로구","station_count":5,"minimum_price":1600.0,"average_price":1690.0,"maximum_price":1800.0,
   "sufficient":true,"bin_width":20.0,"histogram":[{"start":1600.0,"end":1620.0,"count":1},"…"],"quantiles":[{"percent":0,"price":1600.0},"…"]},
  "sido":{"scope":"sido","label":"서울","station_count":7,"minimum_price":1600.0,"average_price":1764.29,"maximum_price":2000.0},
  "nationwide":{"scope":"nationwide","label":"전국","station_count":10,"minimum_price":1500.0,"average_price":1700.0,"maximum_price":2000.0},
  "station":{"station_id":104,"name":"주유소104","price":1700.0,"sells_product":true,"products":["B027","D047"],
   "comparisons":[{"scope":"sigungu","label":"종로구","station_count":5,"minimum_price":1600.0,"average_price":1690.0,"maximum_price":1800.0,
     "price":1700.0,"difference":10.0,"percentile":60.0,"grade":"C+","grade_label":"조금 비싸요","sufficient":true},"…sido","…nationwide"],
   "product_grades":[{"product_code":"B027","scope":"sigungu","percentile":60.0,"grade":"C+","grade_label":"조금 비싸요","…":"…"},
     {"product_code":"D047","scope":"sigungu","percentile":50.0,"grade":"B","grade_label":"평범해요","…":"…"}]}}}
```

## 30일 차트 — 가격 이력 export 사용법

`GET /v1/service/exports/fuel-stations/{station_key}/price-history?product=&from=&to=&limit=&cursor=`
(정본: [가격 이력 계약](map-service-price-history.md)). price-distribution과 **같은 uni_id를 경로에 그대로** 넣는다
(같은 `identity_key` 조회, 모르는 키는 404 — 이 경로의 404에는 code가 없다).

- `items[]`는 `{product_code, observed_at, price}`이고 **최신순**(`observed_at` 내림차순, 같은 시각은 행 id 내림차순)이다.
  차트는 뒤집어 오래된 것부터 그린다. `price`는 null일 수 있다(그대로 둔다).
- `product`는 **선택**이다. 생략하면 모든 유종이 한 목록에 섞여 온다(`product_code`로 나눈다). 한 유종만 그리면
  `product=B027`처럼 준다.
- `from`/`to`(timezone 있는 ISO 시각)를 생략하면 **최근 30일**(요청 시각 기준 rolling)이다. 최대 창 366일, 미래 불가.
- `limit`은 모든 유종을 합친 한 페이지 행 수, 기본 1000·최대 5000. 30일 × 유종 몇 개는 보통 한 페이지라 `has_more=false`다.
  `has_more=true`면 `next_cursor`를 그대로 보내 이어 받는다(15분 유효, 수집 상태가 바뀌면 409 → 첫 페이지부터).
- 성공한 유가 수집이 한 번도 없으면 503 `EXPORT_NO_HISTORY` + `meta`(source_status=failed), 문장 상한(3초) 초과는 503
  `EXPORT_QUERY_TIMEOUT`이다. 이 경로의 권장 read timeout은 10초다(문장 상한 3초 + 연결 대기 여유, Map은 5초를 쓴다). 가격 분포는 위의 30초.

## station 요약의 인증 표시

공개 지도 장소 응답(`ForestPlaceMapItem`)의 같은 이름 필드와 같은 원천·같은 뜻이다. 일괄 주유소 export
(`/v1/service/exports/fuel-stations`)에는 이 두 필드를 넣지 않았다 — Map이 쓰지 않는다.

- `is_electronic`: 오피넷 석유 거래상황 **전산보고** 주유소 표시(`KPETRO_DP_YN`). fuel web의 "전산보고" 배지.
- `is_kpetro`: 한국석유관리원(KPETRO) **품질인증** 프로그램 협약 표시(`KPETRO_YN`). fuel web의 "품질인증" 배지.

둘 다 원천에서 확인되지 않으면 null이다. false(확인된 아님)와 null(미확인)을 구분한다. 품질인증은 검사 성적·무위험 보증이 아니다
([타당성 보고서](reports/2026-11-01-fuel-analysis-feasibility.md)).

검증: `backend/tests/test_service_price_distribution.py`(`station` 요약·같은 uni_id의 가격 이력·공개 응답과 동일·유종 선택·휘발유 미판매 fallback과 계산 1회·표본 부족·
ETag/gzip·세대 교체 시 ETag 변경·stale·404 code 셋·422(모르는 값·소문자·빈 값·공백)·세대 없음 503·인증). PinVi 쪽 호출(직접 호출·allowlist·토큰 배포)과 Map 쪽 프록시는 각 소비자 소유 후속이다.
