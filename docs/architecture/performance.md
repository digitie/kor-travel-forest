# 성능 기준

## 통합 조회 지연 목표

- 저장 데이터 기반 API의 요청부터 본문 수신 완료까지 1초 이내를 목표로 한다. 운영의
  DB·애플리케이션·응답 직렬화 시간을 함께 측정하며, 기본값뿐 아니라 허용된 큰
  `limit`와 유종 필터도 점검한다. 외부 제공기관을 실시간 호출하는 비행편·누락
  배편은 별도로 계측하고 이 DB 목표 달성으로 오인하지 않는다.
- 2026-09-30 변경 전 n150 단건 기준: `/v1/forest/fuel/stations?days=7&limit=1000`
  3.84~4.67초, 유가 지도 `limit=5000` 1.78~4.09초였다.
  고속도로 1,000건과 다른 장소 기준정보는 1초 이내였다. 동시
  요청 시 수치는 더 나빠질 수 있으므로 배포 뒤 냉·온 조회와 반복 표본을 다시 남긴다.
- 원인 분리: 운영 DB의 유가 1,000곳 최신 가격 window 쿼리는 `EXPLAIN ANALYZE`
  약 83ms였지만 Python이 각 주유소마다 전체 가격 목록을 재순회하고 원본 JSONB까지
  ORM으로 읽었다. 고속도로 원본 약 1,241만 행은 기존 5분 집계를 사용해 현 조회
  지연의 주원인이 아니므로 무근거로 삭제하거나 재적재하지 않는다.

## 최신 유가 테이블 (`0022_fuel_latest_prices_table`, 이전 `0018` MV)

- `fuel_price_snapshots`는 이력 원본으로 유지한다. `fuel_latest_prices`는 일반 테이블로,
  `(fuel_station_id, product_code)` PK별 `collected_at DESC, id DESC` 한 행(`snapshot_id`)을
  보존한다. 가격 NULL도 최신 행이면 그대로 보존하며, 지도 유종 필터는 현재
  `price > 0`인 장소만 포함한다. 유가 목록은 요청 `days` 내 마지막 수집 가격만
  보여주는 기존 계약을 유지한다.
- 유가 수집이 원본 행을 쓴 **같은 트랜잭션**에서 그 배치(`collected_at`)의 행만 읽어
  upsert한다(`upsert_latest_fuel_prices`). 기존 행보다 `(collected_at, id)`가 작은 늦은
  배치는 덮어쓰지 않고, 제자리 재수집(가격 정정)은 반영한다. 원본과 최신 행이
  어긋날 수 없으므로 MV 시절의 세대(`0019`)·체크포인트(`0020`)·원본 대조와 고속도로
  job의 재시도는 모두 없앴다. SQLite 테스트도 같은 테이블·같은 upsert를 쓴다.
- **바꾼 이유(2026-10-02 n150).** 원본이 73만 행·987MB가 되자 MV `REFRESH ... CONCURRENTLY`와
  원본 대조 SQL이 모두 60초 statement timeout을 넘겼다(대조 SQL 단독 실측 61.2초). 매 5분
  고속도로 job이 실패를 기록해 `fuel_prices_stale=true`가 영구히 굳었다(실제 차이는 0행).
  둘 다 이력 전체를 읽으므로 수집할수록 더 느려지는 구조였다. 증분 upsert는 수집 한 번
  크기(약 6만 행)만 읽는다.
- `fuel_prices_stale`은 이제 오피넷 수집 상태만 본다: 저장된 가격이 있는데 마지막 성공이
  없거나, 마지막 수집이 실패했거나, 마지막 성공이 24시간(정기 수집 약 3회)보다 오래되면
  참이다. `fuel_prices_last_refreshed_at`은 마지막 오피넷 수집 성공 시각이다.
  `/v1/forest/providers`의 별도 `fuel_latest_prices` 상태 행은 없어졌다.
- `0022` upgrade는 MV를 지우고 테이블을 만든 뒤 전 이력에서 한 번 채운다(문장 상한 900초,
  n150 약 60초 예상). 당시 `ix_fuel_prices_latest_lookup`(0018)이 이 backfill을 받쳤다. 그 인덱스는 0059에서 지웠다(운영 사용 0회,
  347 MB) — 전 이력 재계산(`upsert_latest_fuel_prices(collected_at=None)`, 수동 backfill)은 이제 그만큼 느리다(로컬 188만 행 284 → 961 ms,
  운영 542만 행이면 수 초~수십 초).
- 조회는 원본 `raw_item_json`을 가져오지 않고, 가격 응답은 주유소 ID로 한 번만
  그룹화한다. 전용 로컬 PostgreSQL 12,000곳·12만 가격 이력 표본에서 유가 목록
  1,000곳 약 0.10초였다. 지도는 5,000개 주유소의 30여 ORM 필드와 25,000개
  최신 가격 ORM 객체를 만들지 않고 표시 필드만 투영한다. 같은 로컬 표본의
  5,000곳 응답 10회 중앙값은 0.53초·최대 0.65초였다. 이는 운영 달성 수치가 아니다.

## PostgreSQL 인덱스

- `highway_traffic_snapshots (route_no, observed_at, direction) INCLUDE (speed, free_flow_speed)` —
  노선 동일성·기간 범위로 좁혀진 고속도로 통계의 index-only 집계

- `collection_runs (status, id)`·`(trigger, started_at)` — 실행 중 행·trigger별 마지막 시작(0053, 표 전체 순차 탐색 제거)

`highway_traffic_snapshots`처럼 5분마다 수천 행이 들어오는 표는 **첫 열이 시간이 아닌 인덱스**마다 묶음의 행이 서로 다른 leaf에 흩어져
checkpoint 뒤 첫 수정마다 full-page image(8 KB)를 쓴다. 운영 16일 WAL 103 GB(행당 7.1 KB)의 대부분이 이것이다. 0053이 쓰지 않는 두 인덱스를
지웠고(합성 4,000행 묶음: FPI 6.2~6.7천→4.2천, WAL 행당 10.8→7.5 KB, 230~258→125~169 ms), 남은 주 원인은 유일 키
`(source, identity_key, observed_at)`다 — `(source, observed_at, identity_key)`로 바꾸면 같은 합성에서 행당 1.1 KB·FPI 십여 개(후속 제안,
journal 2026-12-03 HOT-SCAN).

운영에서는 `EXPLAIN (ANALYZE, BUFFERS)`로 7일 시계열과 current query를 확인하고, 임의로 인덱스를 추가하지 말고 `docs/journal.md`에 근거를 기록한다.

`0008_forest_route_stats`는 `CREATE INDEX CONCURRENTLY`를 사용한다. 배포가 DDL 수행 중
중단되면 PostgreSQL은 같은 이름의 invalid index를 남길 수 있으며 `IF NOT EXISTS`는 그 index를
수리하지 않고 생성을 건너뛴다. 다음 배포 전 운영자가 `pg_index.indisvalid`를 확인하고, invalid이면
해당 index만 `DROP INDEX CONCURRENTLY`한 뒤 migration을 재실행한다. 이 절차는 정상 index를
무단 삭제하거나 전체 schema를 되돌리지 않는다.

## 교통 통계의 집계 상한과 유가 정비

- 통계 cache miss는 `FOREST_STATISTICS_TIMEOUT_SECONDS=20` 안에 집계를 마치며,
  같은 키 대기 시간도 포함한다. 초과 시 실제 쿼리를 취소·rollback하고 슬롯을 반환한 뒤
  504를 반환한다. 실패 결과는 캐시하지 않고 대기자가 남아 있는 lock은 유지한다.
  설정 상한은 25초로 제한해 관리 UI의 30초 upstream 제한보다 먼저 종료한다.
- `0015_fuel_statistics_priced`는 가격 없는 행을 제외한 covering index를 concurrent로
  생성한 뒤 기존 전체 가격 통계 index만 제거한다. 관측 원본·유일 키·응답 계산은 유지한다.
  n150 7일 표본의 유효 행은 141,776개인데 이전 index는 NULL 가격 176,419개도 읽었다.
  DDL 연결에 잠금 3초·문장 180초 제한을 직접 적용한다. asyncpg에는 `PGOPTIONS`가
  적용되지 않는다. invalid index 실검증이 필요하므로 이 revision은 온라인 실행만
  지원하며 `--sql`은 명시적인 오류로 중단한다.
- 가격 테이블의 auto vacuum/analyze scale factor를 0.02로 조정한다. 전체 PostgreSQL
  설정이나 다른 앱 테이블은 변경하지 않는다. 중단된 DDL의 invalid index는 자동으로
  정상 취급하지 않으며 이름을 확인한 뒤 그 index만 정리하고 migration을 재실행한다.
- 테이블 복원·대량 적재 뒤에는 `EXPLAIN (ANALYZE, BUFFERS)`와 `relallvisible`을 확인한다.
  일반 `VACUUM (ANALYZE, TRUNCATE FALSE, PARALLEL 0)`는 데이터를 삭제하거나 파일을
  재작성하지 않는다. 공유 서버에서는 lock/statement timeout·cost delay를 지정한다.
  긴 index cleanup이 상한을 넘으면 visibility 정비만 별도로 하고, index 정리를 완료했다고
  보고하지 않는다. [`PostgreSQL 정기 정비`](https://www.postgresql.org/docs/17/routine-vacuuming.html) 참조.

### 배포 전후 확인

1. 유가 2/7/10일 cold·warm 계획/응답 시간, heap fetch, 버린 NULL 가격 행 수를 구분한다.
2. 실제 PostgreSQL `pg_sleep` 취소 뒤 같은 session의 후속 조회와 집계 슬롯 반환을 검사한다.
3. concurrent index 생성 성공/valid를 확인한 뒤만 구 index를 제거한다. rollback은 새 runtime을
   내리기 전에 `0014_kric_timetables`로 downgrade하고 이전 이미지를 재기동한다.

## 수용 기준

- 모바일에서 page-level 가로 스크롤은 없고, 큰 테이블/차트만 자체 스크롤한다.
- 14 운영에서 `/health` 200, `/v1/forest/statistics`가 정상 응답한다.

## 2026-11-18 다중 지도와 조건부 참조 읽기

다중 종류 PostgreSQL 장소 조회는 정확한 총계와 제한 투영을 한 왕복에 받으며 출처도 한 UNION으로 읽는다.
일반 요청의 SQL 수는 전체 종류·기본 출처 포함 6개다. `raw_item_json`은 필요한 시설/수동 revision 키만
투영한다. 요청 관측은 query string 없는 느린 요청 로그와 Server-Timing을 사용한다.
CPU는 프로세스 누적 CPU 차이이므로 동시 작업의 영향을 포함한다.
2026-11-24부터 이벤트 루프 thread CPU(`loop_cpu`)·풀 대기(`pool`)를 함께 남기고, 임계는
`SLOW_REQUEST_THRESHOLD_MS`(기본 1000)이며 `/v1/service/exports/*`는 모두 기록한다(export의 `slow_request` 임계는
`SLOW_EXPORT_THRESHOLD_MS`, 기본 5000 — 2026-11-29부터). gateway access log도
소요 시간을 남긴다. 필드와 지연 분해 순서는 [요청 소요 시간 로그 읽기](../runbooks/request-timing-logs.md)를 따른다.

참조 304는 불변 content digest·handle·만료·페이지·상태로 payload 읽기 전에 판정한다.
입력 지문은 head와실제입력별transactional `(component,epoch,revision)`이같을때만최대64개재사용한다.
공용PG의다른DB/다른표commit은무효화하지않는다.자기transaction쓰기때는항상재계산하고저장하지않는다.
0043의9component/36statement trigger가원본과함께증가하며무변경투영은제외한다.
revision구성누락은503이고MVCC/TTLfallback은없다.자세한측정·미완운영수용은
[보고서](../reports/2026-11-18-read-performance.md)를따른다.

## 철도 내보내기 기동 시 입력 지문 준비

> 2026-11-24부터 기동 warm은 철도역·여객선 두 종류와 풀 채우기·이력 캐시 지연 시작을 함께 한다 —
> 아래 [API 기동 warmup](#api-기동-warmup2026-11-24)을 따른다. 이 절은 철도 한 종류였던 때의 설계와 측정 기록이다.

PostgreSQL API에서 Map current가 활성화되고 배포 revision이 설정돼 있으면(2026-11-25부터는 배포 revision 대신 본문
코드 지문이 있으면 — [본문 코드 지문](#기준정보-본문-코드-지문2026-11-25)),
워커가 기동할 때 철도 입력 지문을 한 번 읽는다. 같은 session factory와
repeatable-read 조회를 사용하므로 첫 페이지가 기존 워커 캐시를 재사용할 수 있다.
조회 전용 트랜잭션으로 최대 10초 동안 실행한다. 작업 완료를 readiness에서
기다리지 않으며, 종료 시 실행 중인 작업을 취소하고 세션이 닫힌 뒤 엔진을 정리한다.

주소나 역·매핑 입력이 갱신되면 기존 revision 검사로 새 지문을 구한다.
HTTP 인증·본문·cursor 계약을 유지하며, 본문과 snapshot의 준비·저장은 기존
경로에서 수행한다. 워밍이 끝나기 전에 도착한 요청은 기존 조회 경로로 처리된다.

격리 PostgreSQL 18의 합성 역 1,466건에서 워밍 완료 후 실제 HTTP 200을
각 6쌍 비교했다. 시험 앱을 매번 띄우기 전에 Python GC 상태를 정리한 비교에서
기존 본문과 snapshot이 있으면 응답 중앙값 196→129ms(6/6 개선), 둘 다 없으면
463→397ms(5/6 개선)였다. 시험 프로세스의 GC 상태를 따로 정리하지 않은 순차 비교에서는
기존 본문이 있을 때 154→103ms, 본문이 없을 때 354→367ms였다. 두 비교에서
첫 요청의 입력 지문 계산과 SQL이 각각 1회 감소했다. 운영 ARM 첫 요청 지연과
기동부터 첫 응답까지 걸리는 총 시간은 별도 측정이 필요하다.

## Map T1 export 본문 구성과 연결 반납 (2026-11-24)

`/v1/service/exports/{fuel-stations,rest-areas,rest-area-fuel-prices,highway-incidents/active,airports}`(T1)는
마지막 SQL 뒤 읽기 transaction을 rollback해 pool 연결과 RR snapshot을 먼저 돌려준다. 그다음 DTO 구성·JSON
직렬화·gzip을 export 전용 `CapacityLimiter(2)` 아래 worker thread에서 한다. 전에는 같은 작업을 단일 uvicorn
event loop에서 했고, request-scope `get_db`라 snapshot과 연결을 응답 송신이 끝날 때까지 쥐었다
(감사 T1-03·T1-04·RT-08). rollback은 세션의 ORM 객체를 만료시키므로, 데이터는 필요한 열만 Core select로
읽고(T1-05) 응답에 쓸 수집 상태는 반납 전에 만든다. 만료된 속성을 반납 뒤 읽으면 `MissingGreenlet`이 나며,
기존 돌발 export 시험이 그 순서 변경을 잡는 것을 확인했다.

thread로 옮겨도 GIL을 오래 쥐는 단일 호출은 event loop를 그대로 멈춘다. 그래서 두 가지를 더 했다.

- 원본 행(`raw_item_json`, JSONB)은 `CAST(... AS TEXT)`로 받아 worker thread에서 `json.loads`한다. asyncpg는
  JSONB를 fetch 중(loop)에 풀며, 합성 500행에서 약 16ms였다. jsonb text 출력은 asyncpg가 받는 문자열과 같은
  정규형이라 풀린 값도 같다.
- pydantic-core `dump_json`은 직렬화 동안 GIL을 놓지 않는다(합성 500행 1.7MB 약 19~30ms). 봉투와 item 25개
  묶음을 따로 직렬화해 한 번의 `b"".join`으로 이어 붙여 한 번에 쥐는 시간을 약 5ms 이하로 줄였다. 전체 직렬화
  시간은 비슷했고 최대 메모리는 본문의 약 2배다. 봉투의 `"items":[]`가 정확히 한 번이 아니면 한 번에 직렬화한다.

본문 바이트는 FastAPI 기본 경로(`TypeAdapter(response_model).dump_json(by_alias=True)`)와 같다.
`tests/test_service_exports_render.py`가 바뀌기 전 핸들러를 그대로 옮긴 legacy router와 5종·여러 limit의
모든 페이지를 바이트 단위로 비교한다. `response_model`은 그대로라 OpenAPI 문서는 바뀌지 않는다.

- gzip: `Accept-Encoding`이 gzip을 허용하고(q=0은 거절) 본문이 512B 이상이면 level 1로 압축하고
  `Vary: Accept-Encoding`을 둔다(T4 가격 이력과 같은 규칙, 감사 T1-06). Map httpx는 기본으로 gzip을 받는다.
- snapshot: `BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY` + transaction 범위
  `statement_timeout='20s'`·`lock_timeout='3s'`(`set_config(..., true)` 한 왕복). 문장 상한은 문장마다라
  주유소 페이지(문장 4개)는 이것만으로 최악 80초가 될 수 있다. 그래서 handler 전체(DB 단계 + 본문 구성 slot
  대기·구성)에 `asyncio.timeout(25초)`를 따로 둬 Map read timeout 30초 안에 응답이나 503이 닿게 한다(감사 RT-04).
  이미 시작한 본문 구성 thread는 끊지 못해 그 경우 구성이 끝난 뒤 503이 된다. migration DDL의 AccessExclusive
  대기 뒤에는 3초까지만 줄 선다. 연결이 pool로 돌아가면 격리 수준·READ ONLY·transaction 범위 설정은 모두
  원래 값이다 — 정상 반납, begin과 end 사이의 HTTP 오류, deadline 취소, 57014 뒤 모두 연결 1개짜리 pool에서
  쓰기로 확인한다(PostgreSQL 전용 시험).
- 503: 잠금 대기(55P03)와 본문 구성 slot(`CapacityLimiter(2)`) 대기 5초 초과는 503 `Retry-After: 10`,
  문장 상한(57014)과 요청 전체 상한은 503 `Retry-After: 60`이다. 그 밖의 DB 오류와 이 deadline이 아닌
  `TimeoutError`는 예전처럼 올린다. slot을 얻었을 때 소비자가 이미 끊었으면 본문을 만들지 않는다(499).
- rollback 실패: 행을 다 읽은 뒤 `_end_snapshot`의 rollback이 연결 오류로 실패하면 연결을 버리고(`invalidate`)
  페이지는 그대로 낸다.
- `/airports`는 요청마다 `KrairportClient`(httpx 클라이언트 2개)를 만들지 않고 공개 `list_airports(active=True)`를
  쓴다(T1-08, ADR-004의 공개 API 사용).
- cursor가 int4 PK 범위(0..2^31-1) 밖이면 DB bind 오류(500) 대신 422다(T1-09).

로컬 측정(Windows dev, PostgreSQL 18 container, 합성 주유소 1,000곳·유종 5개·원본 약 1.5KB, 같은 프로세스에서
옛 구현과 번갈아 `limit=500` 요청 15~20회, 다른 작업이 CPU를 많이 쓰던 상태라 절대값의 편차가 크다)에서
요청 중앙값은 285~420ms → 237~356ms, 동시에 돈 1ms ticker로 잰 event loop 최대 정지의 중앙값은 88~145ms →
31~46ms였다. 본문은 1,741,856B이고 gzip level 1이면 122,5xxB였다(합성 원본이 반복적이라 실데이터 압축률은
더 낮을 것이다). 운영 ARM 수치는 배포 후 Server-Timing으로 따로 확인해야 한다.

T1의 55P03·57014·요청 상한 503은 이 경로가 직접 낸다(`Retry-After`만). 503 사유 `code`와 일시 DB 불가(pool·접속)
503은 export 실패 계약 작업의 몫이다. 계약은 [ADR-013 개정 2026-11-24 (T1 전송)](../adr/013-internal-service-exports-for-map.md)이다.

## 장소 지도 입장 제한·시한·연결 반납 (2026-11-24 감사 MUI-02·04)

`/v1/forest/features/places`(관리 `/map`·`/fuel`·`/flights` 공항 목록·역/항구 목록, 공개 유가 gateway)는
`app/services/place_map_admission.py`의 `PlaceMapGate`를 거친다.

- 동시에 DB 계산을 하는 요청은 `PLACES_MAX_RUNNING`(기본 4)건이다. 슬롯을 기다리는 요청은 첫 SQL 전이라 풀 연결을
  쥐지 않는다. 대기열이 `PLACES_MAX_WAITING`(기본 8)건으로 차면 기다리게 하지 않고 즉시 429 + `Retry-After: 2`를
  낸다(교통 통계 입장 거절과 같은 코드). 거절 경고 로그는 10초에 한 줄이며 그 사이 거절 건수를 함께 남긴다.
- 같은 정규화 요청(FastAPI가 해석한 query 값 전체)은 리더가 **아직 슬롯을 기다리는 동안에만** 합류해 결과를
  함께 받는다. 이미 읽기를 시작한 계산에는 합류하지 않으므로, 합류한 요청도 자기 도착 시각 이후의 snapshot을 본다.
- 도착부터 `PLACES_DEADLINE_SECONDS`(기본·상한 25초, gateway·관리 BFF 30초보다 짧다) 안에 끝내지 못하면 계산을
  취소·rollback하고 504 + `Retry-After: 10`을 낸다. 리더가 슬롯을 기다리다(계산 시작 전) 시한을 넘기면 합류한
  요청은 리더의 504를 받지 않고 자기 시한으로 다시 판단한다. 리더가 계산 중에 시한을 넘기면 같은 계산을 기다린
  요청도 같은 504를 받는다.
- 서버 쪽에도 transaction마다 `SET LOCAL statement_timeout`을 두며 값은 transaction 시작 때 남은 시한(ms)이다.
  PostgreSQL은 이 상한을 문장마다 그 문장의 시작부터 재므로, 첫 문장은 전체 시한에 끝나고 같은 transaction의
  뒤 문장은 transaction 시작 뒤 흐른 시간만큼 넘길 수 있다. 전체 시한은 asyncio 시한이 문장을 클라이언트 쪽에서
  취소해 지키고, 서버 상한은 그 취소가 닿지 않을 때의 안전판이다. 다른 경로의 엔진 상한(120초)은 바꾸지 않는다.
- 클라이언트(관리 BFF·공개 gateway)가 연결을 닫으면 `receive()`의 `http.disconnect`로 알아채 대기열 자리나 계산을
  취소한다. 기록 상태는 499다. 합류한 다른 요청이 결과를 기다리는 리더는 계산을 이어 가되, 합류한 요청까지
  모두 떠나면 그때 취소한다. 관리 BFF는 브라우저의 `request.signal`을 upstream fetch에 전달한다(공개 유가 BFF와 같다).
- 유가 단독·다중 종류 PostgreSQL 경로는 모든 SQL을 끝낸 뒤 `session.close()`로 연결을 반납하고 나서
  `fuel_map_limiter`(2)를 기다려 thread 검증한다. 이전에는 limiter를 기다리는 동안과 검증하는 동안 연결을
  idle-in-transaction으로 쥐었다. 검증 중 요청이 끊기거나 시한을 넘겨도 thread는 멈출 수 없으므로 limiter 토큰은
  thread가 끝날 때 반납한다(`run_in_thread_holding`, 결과는 버린다). 끊김이 잦아도 동시 검증 thread는 2개를 넘지
  않는다. 이때 gate 슬롯은 먼저 풀려 다음 요청이 DB 읽기를 시작할 수 있다(연결은 이미 반납했다).
- 검증 항목 LRU(8개·8MiB)와 revision 증명 페이지 LRU(16개·24MiB)는 예산을 따로 쓴다. 공개 유가 검증 항목이
  관리 `/map` 페이지를 밀어내지 않는다. 항목 예산을 넘는 큰 입력(limit 5000 공개 유가 등)은 저장하지 않는다.
- OpenAPI는 places의 429·504에 `Retry-After` header를 적고, 공개 fuel gateway는 다른 출처 화면이 읽을 수 있게
  `Access-Control-Expose-Headers`에 `Retry-After`를 둔다.

### 화면의 재조회 (관리 `/map`·`/fuel`·`/flights`·역/항구 목록, 공개 유가)

- `lib/place-retry.ts`: 429·503은 `Retry-After`가 5초 이하일 때(없으면 1초) 같은 범위·필터로 한 번만 자동
  재조회한다. 504는 `Retry-After`가 5초 이하로 있을 때만 다시 묻는다. `Retry-After` 없는 504는 BFF·gateway가 30초를
  기다린 끝이고, backend 시한 초과(`Retry-After: 10`)는 25초를 쓴 계산이라 자동으로 되풀이하지 않는다. 대기는
  `Retry-After`를 최소로 지키고 그 절반까지 비례해 흩뜨린다. 범위·필터가 바뀌거나 화면을 떠나면 재조회하지 않는다.
- 재조회를 기다리는 동안 지도는 "조회 중"이다. **지도 이동(같은 필터)** 중이면 이전 범위 결과가 그대로 보이지만,
  필터·종류를 바꿨거나 목록 보기이면 이전 결과는 이미 비운 상태다.
- 두 번째 실패와 시한 초과는 실패 안내에 backend의 한국어 안내(혼잡·범위를 좁히라는 안내)를 함께 보이고,
  `Retry-After`가 지나기 전에는 "다시 조회"(공항 목록 다시 조회·저장 정보 새로고침)를 막는다.

입장 제한 값은 운영 동시성 측정 없이 풀 크기(5+5)와 다른 경로 몫을 기준으로 정한 초기값이다. 거절·시한·끊김은
`places_admission_rejected`·`places_deadline_exceeded`·`places_client_disconnected` 로그로 남는다. 운영 적용 뒤
이 로그와 Server-Timing으로 값을 다시 판단한다.

### 관리·공개 몫 나누기 (2026-11-24 PR #273 후속)

공개 요청과 관리 화면이 gate 하나를 나눠 쓰면 익명 공개 요청이 관리 `/map`을 굶길 수 있었다. 이제 `PlaceMapGate`는
요청을 `admin`·`public` 두 줄로 나눈다.

- **관리 판정의 진짜 문은 파생 증명이다.** 관리 BFF(`app/api/forest/[...path]/route.ts`)는 places GET에만
  `x-forest-places-lane: HMAC-SHA256(FOREST_ADMIN_WRITE_TOKEN, "places-admin-lane")`(hex)을 붙여 loopback
  backend(:12302)로 보낸다. 쓰기 토큰(백업 복원까지 할 수 있다) 자체는 지도 조회 경로에 싣지 않는다. 토큰이 32자
  미만이면 BFF는 아무것도 보내지 않는다(다른 관리 경로와 같은 조건). backend는 같은 값을 계산해 상수 시간으로
  비교한다. 증명은 새 env 없이 쓰기 토큰에서 만든다.
- **함께 요구하는 조건**(공개로 내리기만 한다): ASGI peer가 loopback이고, `Forwarded`·`X-Forwarded-For` header가
  없고(gateway를 거치지 않은 직접 호출 — `fuel_manual_refresh.py`의 private access와 같은 방식), `x-forest-listener`
  표지가 없어야 한다. 공개 forest gateway(:12301 → `X-Forwarded-For` 추가), 공개 fuel gateway(:12307)는 모두 `x-forest-listener: public`을
  덮어쓴다(nginx `proxy_set_header`). 이 표지·forwarded header는 공개로
  내리기만 하므로 클라이언트가 꾸며도 얻는 것이 없다. 증명 없이 :12302를 직접 부르는 요청도 공개다.
- **몫**: 동시 계산 전체 `PLACES_MAX_RUNNING`(4) 가운데 공개는 `PLACES_MAX_RUNNING - PLACES_ADMIN_RESERVED_RUNNING`
  (기본 3)건까지 쓴다. 관리는 공개가 기다리지 않으면 `PLACES_MAX_RUNNING - 1`(3)건까지, **공개가 기다리는 동안에는
  `PLACES_ADMIN_RESERVED_RUNNING`(1)건까지만 새로 시작한다.** 그래서 어느 쪽이 몰려도 다른 쪽은 최소 한 슬롯으로
  나아간다(관리 목록 8건 폭주에도 기다리는 공개 요청이 관리 두 물결을 기다려 시한을 넘기지 않는다 —
  `test_admin_burst_does_not_starve_waiting_public_requests_past_the_deadline`). 대기열은 줄마다 따로 센다 — 공개
  `PLACES_MAX_WAITING`(8), 관리 `PLACES_ADMIN_MAX_WAITING`(4). 슬롯이 비면 위 상한 안에서 관리 대기 요청을 먼저
  깨운다(줄 안에서는 도착 순). 대기 중 합치기는 줄 안에서만 한다.
- **설정 경계**: `PLACES_ADMIN_RESERVED_RUNNING >= PLACES_MAX_RUNNING`(동시 2건 이상일 때)은 조용히 줄이지 않고
  설정 검증이 기동을 거절한다. 동시 1건 설정이면 몫을 남기지 않고 관리·공개가 한 슬롯을 나눈다. 토큰을 설정하지
  않았거나 32자 미만이면 관리 줄이 없고 남겨 둔 몫도 0이다(공개가 4건 모두 쓴다). 기동 때
  `places_admission_configured max_running=… public_max_running=… admin_reserved=… admin_lane=enabled|disabled …`
  한 줄로 실제 적용된 값을 남긴다.
- **배포 순서**: backend가 먼저 새 판정으로 올라가고 관리 웹(forest-admin-web)이 아직 옛 이미지면 관리 화면은 증명을
  보내지 않아 공개 몫을 쓰고, 남겨 둔 1슬롯은 그동안 쉰다(공개는 3건). 관리 웹을 backend와 같은 배포(또는 바로 뒤)에
  올린다. 관리 웹만 먼저 올라가면 옛 backend가 모르는 header라 무시한다(지금과 같다).
- **로그**: `places_admission_rejected`·`places_deadline_exceeded`·`places_client_disconnected`에 `lane=`이 붙는다.
  거절 경고 간격(10초)은 줄마다 잰다 — 공개 거절이 쏟아져도 관리 거절 한 줄은 바로 남는다.
- **공개 쪽 클라이언트별 공정성은 하지 않았다.** nginx `limit_conn`을 IP별로 두려면 진짜 클라이언트 IP가 필요한데,
  공개 gateway 앞에는 HAProxy(OPNsense)가 있어 `$remote_addr`가 모든 클라이언트에 같고, fuel gateway는
  `X-Forwarded-For`를 비운다. `real_ip`로 HAProxy의 XFF를 믿으려면 HAProxy 주소·XFF 설정을 운영에서 확인해야 해서
  이 변경에 넣지 않았다. 그 확인 없이 `$remote_addr` 기준으로 걸면 모든 공개 사용자를 연결 몇 개로 묶는다.
  공개 줄 안의 공정성은 지금 대기열 상한(8)과 대기 중 동일 요청 합치기가 맡는다.
  2026-11-25 재조사(MAP-CALL-FOLLOWUPS): HAProxy 설정은 어느 저장소에도 없다(Manager `prod-deployment.md` §9.4
  "OPNsense, 저장소 밖", `multi-host.md` "저장소 밖 손 설정"). 버전 관리되는 근거는 관측된 peer `192.168.1.1`
  (`docs/fuel-mcp.md`, `runbooks/request-timing-logs.md` 로그 예)과 Manager 문서의 한 줄 전제("weather web은 HAProxy의 XFF strip+append 전제")뿐이다.
  forest·fuel frontend의 `option forwardfor`·기존 XFF 제거 여부, `send-proxy` 사용 여부, `192.168.1.1`에서 XFF 없이 오는
  다른 트래픽(NAT reflection 등)이 있는지는 운영 확인이 필요하다. 그래서 `real_ip_from`·IP별 `limit_conn`/`limit_req`는
  넣지 않았다. 운영자 확인 절차는 `docs/tasks.md` MAP-CALL-FOLLOWUPS 항목에 있다.

### 25초 시한과 앞단 30초 여유

관리 BFF(`lib/upstream.ts` 30초)와 공개 gateway(`proxy_read_timeout 30s`)보다 backend 504가 먼저 나가야 화면이
backend 안내(`Retry-After: 10`)를 받는다. 여유를 깨뜨릴 수 있는 것과 처리:

- **thread 검증**: 멈출 수 없지만 `run_in_thread_holding`이 thread 완료를 `asyncio.shield`로 기다리므로 시한 취소는
  thread를 기다리지 않는다. 504는 시한에 바로 나가고 thread는 limiter 토큰을 쥔 채 끝까지 돈 뒤 반납한다
  (`tests/test_places_lanes_and_deadline.py`: 시한 0.05초 전에 시작한 thread가 시한을 넘겨 돌아도 504가 시한 +
  0.35초 안에 나온다).
- **시한·끊김 뒤 rollback**: 서버가 응답하지 않으면 끝없이 기다릴 수 있었다. 이제 시한 경로와 끊김(499) 경로 모두
  `TIMEOUT_CLEANUP_GRACE_SECONDS`(2초) 상한을 두고, 시한 경로는 넘기면 `places_timeout_cleanup_slow`를 남기고 504를
  낸다. 최악은 25 + 2 = 27초다. 문장 도중 취소된 연결은 SQLAlchemy가 무효화해 풀에 되돌리지 않는다(실제 풀 1개
  PostgreSQL 시험: 시한·끊김·rollback 상한 세 경로 모두 무효화 1회, 다음 요청은 새 연결로 성공, `checkedout() == 0`).
- **event loop 위 동기 작업**: 시한 취소는 loop가 돌아야 실행된다. places 본문의 `to_json`·pydantic 직렬화와 다른
  요청의 동기 작업은 그만큼 504를 늦춘다. 이 몫은 측정으로만 확인할 수 있어 아래 로그를 둔다.
- `places_deadline_exceeded`의 `elapsed_ms`는 **handler 진입**(입장 장식자가 시한을 정한 순간)부터 504를 정한
  순간(rollback 포함)까지다. 미들웨어·의존성 해석·응답 직렬화·앞단까지의 시간은 빠지므로 `proxy_margin_ms`(30초까지
  남은 여유)는 **가장 좋은 경우**의 값이다. 끝단 전체 시간은 응답의 `Server-Timing: app;dur=`와
  `slow_request ... status=504 duration_ms=`(미들웨어 기준)로 본다.

**운영 확인(읽기 전용, Odroid)** — 배포·재기동 없이 로그만 읽는다(`docs/runbooks/remote-command-safety.md`):

```bash
# 최근 하루 시한 초과의 lane·경과·여유(handler 진입 기준, 가장 좋은 경우). 여유가 2000 아래면 시한·상한을 다시 본다.
docker logs --since 24h kor-travel-forest-backend-1 2>&1 \
  | grep places_deadline_exceeded \
  | sed -E 's/.*lane=([a-z]+).*elapsed_ms=([0-9]+) proxy_margin_ms=(-?[0-9]+).*/\1 \2 \3/' \
  | sort -k2 -n | tail -5
# 미들웨어 기준 places 504 응답 시간(앞단 30초에 가까우면 gateway가 먼저 502/504를 냈을 수 있다)
docker logs --since 24h kor-travel-forest-backend-1 2>&1 \
  | grep -E 'slow_request route=/v1/forest/features/places status=504' \
  | grep -oE 'duration_ms=[0-9.]+' | sort -t= -k2 -n | tail -5
# rollback 상한을 넘긴 횟수와 줄별 거절 수, 기동 때 적용된 몫
docker logs --since 24h kor-travel-forest-backend-1 2>&1 | grep -c places_timeout_cleanup_slow
docker logs --since 24h kor-travel-forest-backend-1 2>&1 | grep places_admission_rejected \
  | grep -oE 'lane=[a-z]+' | sort | uniq -c
docker logs kor-travel-forest-backend-1 2>&1 | grep places_admission_configured | tail -1
```

판단: `elapsed_ms`가 25,000 근처(± 수백 ms)이고 504 `duration_ms`도 그 근처이며 `places_timeout_cleanup_slow`가 0이면
여유(약 5초)가 지켜진다. `duration_ms`가 27,000을 넘거나 gateway access log에 places 504/502가 backend 기록 없이
보이면 loop 정체를 의심하고 `PLACES_DEADLINE_SECONDS`를 낮춘다. `admin_lane=disabled`이면 운영
`FOREST_ADMIN_WRITE_TOKEN`(32자 이상)을 확인한다.

## API 기동 warmup(2026-11-24)

감사 RT-06·RT-13·G2-09·G3-10. 기동 warmup은 `app/services/startup_warmup.py` 한 task로 순서를 둔다. lifespan은
yield 전에 task만 만들고 아무것도 기다리지 않는다(포트 개방을 늦추지 않는다).

1. 풀 채우기 — `pool_size` 중 비어 있는 만큼 **동시에** checkout해 `SELECT 1`을 하고, 모두 checkout(또는 실패)할
   때까지 쥔 뒤 함께 돌려준다. 하나씩 열고 바로 돌려주면 같은 연결을 재사용해 풀에 하나만 남는다. 3초 상한, 실패는
   무시한다. 이미 요청이 연결을 쓰고 있으면(기동 직후 burst) 아무것도 하지 않는다. 쥐는 시간은 보통 수십 ms이고,
   그동안 들어온 요청은 overflow 연결(`max_overflow` 5)을 쓴다. 시험 DB 모드 엔진(NullPool)에서는 no-op이다.
2. 입력 지문 memo — Map이 읽는 T3인 철도역 → 여객선 터미널을 하나씩(종류별 10초, 읽기 전용 RR).
   bus-terminals는 Map 소비자가 없어 데우지 않는다.

끝나면 `{"event": "startup_warmup", "pool_prefilled": n, "kinds": [{kind, status, duration_ms}], ...}` 한 줄을
**WARNING**으로 남긴다(성공도 남겨 'warm 실패'와 'warm 전 도착'을 가른다). API는 app logger에 handler·level을 두지
않고(uvicorn은 자기 logger만 설정) Python 기본 lastResort가 WARNING 이상만 내므로, INFO로는 운영 로그에 남지 않는다.
배포 직후 본문 자체의 준비와 서빙 프로세스의 loopback warm은
[배포 런북](../runbooks/deployment.md#배포-직후-best-effort-warm기준정보-본문-준비loopback-export-확인-2026-11-24)을 따른다.

## 기준정보 본문 오프라인 준비의 격리·상한·정리(2026-11-24)

`prepare_reference_exports`(수집 job 꼬리의 op, 전용 준비 job, 주소 갱신 뒤, 배포 직후)는 HTTP 첫 페이지의 대체
경로다 — 준비가 없거나 실패해도 첫 페이지가 같은 입력으로 같은 본문을 만든다. 그래서(감사 T23-04·T23-05·T23-12·
WLH-04):

- **종류별 격리와 순서** — Map이 읽는 철도역·여객선을 먼저, 이어 버스 순으로 한다. 한 종류의 실패
  (membership 불일치·상한 초과·DB 오류)가 다른 종류의 준비를 막지 않는다. 결과는 종류별
  `{kind, status, duration_ms, item_count, error_type, sqlstate, reason}`이다.
- **전체 예산 하나** — 모든 종류·경합 재시도·정리가 예산 하나를 나눠 쓴다(종류·재시도마다 새로 시작하지 않는다).
  전용 job·배포 직후·주소 갱신 뒤는 120초, 수집 job 꼬리(5분 공항 수집 등)는 60초다 — 꼬리가 길면 run이 STARTED로
  남아 coalescing schedule이 실시간 수집 tick을 버린다. 호출자는 run deadline(전용 job은 180−60초)보다 10초 먼저 끝나게
  더 줄인다. 남은 예산이 5초 미만이면 그 종류는 시작하지 않고 `deferred`, 예산 끝에서 난 구성 상한·statement
  timeout도 `deferred`다. 문장·잠금 상한(60초·5초)도 남은 예산보다 길지 않게 줄인다. HTTP 첫 페이지는 그대로
  15초·10초·2초다(Map 응답 시간).
- **경합은 실패가 아니다** — 같은 본문을 다른 준비(배포 직후 준비·다른 수집 job)나 첫 HTTP 페이지가 만들고 있으면
  잠금 대기(55P03)·교착(40P01)·RR 직렬화 실패(40001)·admission/head CAS 경합(SnapshotRace)이 난다. 0.3~1초 뒤 새
  transaction으로 한 번 다시 보고(대개 그사이 끝난 본문을 재사용한다), 그래도 겹치면 그 종류는 `busy`다. busy는
  실패·부분 완료가 아니라 이월(`REFERENCE_EXPORT_BUSY`)로 남기고 run 태그 `kortravel/reference-export-busy`에 종류를
  적는다. 같은 job에서 같은 종류가 **연속 3회** busy면(5분 공항 수집이면 약 15분) 버려진 잠금(idle in transaction 세션
  등)을 의심해 실패로 올린다.
- **결과 표시** — Dagster metadata는 `reference_status`(최상위 `status`는 쓰지 않는다 — 관리 콘솔이 "저장 결과: 실패"로
  읽는다)와 `failed_kinds`·`busy_kinds`·`deferred_kinds`, 수, `error_code`를 남긴다. 일부 실패는 부분 완료
  (`REFERENCE_EXPORT_PARTIAL`), 전부 실패는 전용 `reference_export_prepare_job`에서만 run 실패이고 수집 job 꼬리·주소
  갱신 뒤에서는 부분 완료(`REFERENCE_EXPORT_FAILED`)다 — 수집은 이미 commit됐고 첫 export 요청이 본문을 직접
  구성한다. 예산 소진·원천 미완결은 이월(`REFERENCE_EXPORT_DEFERRED`). 관리 콘솔은 이 코드들과 종류 이름을 고정 문구로
  보인다. 회수된 실행(`CollectionLeaseLost`)·run 상한·취소는 그대로 step을 끝낸다.
- **제한 정리** — 준비 뒤 남은 예산 안에서 만료 handle을 먼저(그 handle이 붙든 옛 본문을 풀어 준다), 이어 미사용
  본문을 묶음마다 commit하며 최대 50개·10초까지 지운다. 정리 실패·경합은 준비 결과를 바꾸지 않는다(`gc_error_type`·
  `gc_busy`·`gc_skipped` metadata).
- **요청 경로 정리는 읽기를 실패시키지 않는다** — HTTP 첫 페이지의 GC(`expire_snapshots`·`collect_unused_artifact`)는
  savepoint 안에서 돈다(`export_current.gc_quietly`). 요청이 RR snapshot을 잡은 뒤 준비의 대량 정리가 같은 만료
  handle을 지우고 commit하면 `FOR UPDATE`가 40001을 내는데, 그 정리만 되돌리고 읽기·handle 발급을 잇는다.

관리자 좌표 보정·KRIC 매핑 저장 뒤 영향 종류를 API 프로세스에서 즉시 준비하는 것은 하지 않는다. 본문 구성은 CPU
작업이라 API event loop를 수 초 막고, 5분 공항 수집의 준비 step이 다음 주기에 같은 본문을 만든다.

## 기준정보 본문 코드 지문(2026-11-25)

ADR-016 결정 갱신. 입력 revision namespace의 배포 식별자가 `RELEASE_SHA`에서 본문 코드 지문
(`export_references.REFERENCE_PAYLOAD_FINGERPRINT`, `app/services/reference_payload_fingerprint.py`)으로 바뀌었다.

- **무효화 범위** — 전에는 배포마다(같은 코드의 재배포·문서만 바뀐 배포 포함) rail·ferry·bus 본문이 모두
  무효가 되어, 배포 직후 준비나 첫 Map 페이지가 전체를 다시 구성했다(감사 WLH-03·MC-07). 이제는 `PAYLOAD_CODE` 모듈
  (`export_references`·`export_addresses`·`rail_station_mapping`·`app.core.time_utils`·`reference_artifacts`·
  `reference_export_revision`)의 전체 소스, builder 모듈의 단순 상수, 네 page model의 JSON schema, 형제 라이브러리·
  pydantic·pydantic-core·SQLAlchemy·asyncpg 버전/commit, Python major.minor 중 하나가 바뀐 배포만 무효로 만든다. 그 밖의
  배포에서 배포 직후 준비는 `reused`이고 첫 Map 페이지는 기존 본문의 새 handle만 발급한다. 모듈 단위라 조회 경로만 바뀐
  배포도 다시 만든다(덜 무효화되어 낡은 본문을 내는 것보다 싸다). builder에서 닿는 `app.*` 코드가 지문 밖이면 시험이
  실패한다(ADR-016 범위 가드).
- **조건부 응답** — ETag semantic(`reference-page-v3`)에 지문 구성 방식과 지문을 넣어, 지문이 바뀐 배포에서 옛 ETag로
  304를 내지 않는다.
- **skew** — API와 code-server의 `RELEASE_SHA`가 달라도(한쪽만 `unknown` 등) 코드가 같으면 같은 namespace라 head를
  서로 덮어쓰지 않는다. `RELEASE_SHA` 없이 띄운 컨테이너도 artifact 경로·기동 warmup(`main.py`의 조건은 Map current
  활성 + 지문 있음)·오프라인 준비를 쓴다.
- **비용** — 지문은 import 때 한 번 계산한다(소스 읽기 + schema 4개 + metadata 6개, 수십 ms). 요청 경로 비용은 그대로다
  (입력 지문 memo 키의 한 값이 바뀌었을 뿐이다).
- **이전** — 처음 배포될 때 namespace 값(`reference-input-v2`)이 한 번 바뀌어 모든 본문을 한 번 다시 만든다(배포 직후 준비,
  다음 공항 수집 준비, 첫 Map 페이지 중 하나). 옛 본문은
  남은 handle이 만료된 뒤 기존 GC가 지운다.
- **안전장치·저하 표시** — 지문을 만들 수 없으면(소스 없는 이미지) artifact 없는 완전 구성 경로로 간다(정확하지만 느리다).
  `/health`의 `reference_artifacts: "disabled"`·`reference_payload_fingerprint: null`, 기동 WARNING 로그로 드러난다. 읽을
  때의 page model 재검증은 그대로다.
- **해시 입력의 세부(ADR-016에서 옮김)** — import 때 한 번 sha256으로 계산한다. 모듈은 함수 단위 허용 목록이 아니라
  전체 소스(`export_references.PAYLOAD_CODE`)다. 단순 상수는 `export_references`의 source 이름·batch 크기 등 유한 float만
  (dunder 제외), page model schema는 `BusTerminalExportPage`·`FerryPortExportPage`·`RailStationExportPage`·
  `ParkingCurrentExportPage`의 `model_json_schema()`(중첩 `ExportAdminAddress`·`ServiceExportMeta` 포함)다. 의존성은
  `kor-travel-common`·`python-krairport-api`·`pydantic`·`pydantic-core`·`sqlalchemy`·`asyncpg`의 설치 버전과 VCS commit
  (`direct_url.json`)이고, commit이 없는 경로/editable 설치(개발 환경)는 형제 라이브러리의 해당 모듈 소스를 해시한다.
  소스는 `inspect.getsource`(universal newline)로 읽어 설치 경로·줄바꿈·hash seed와 무관하다. namespace 표지는
  `reference-input-v2`, 지문 구성 방식은 `FINGERPRINT_SCHEME`(`reference-payload-code-v2`)이다.
- **범위 가드 세부** — `test_reference_payload_fingerprint.py`가 각 `reference_specs()`의 `payload_batches`·
  `prepare_artifact`·`reference_payload_revision`에서 `co_names`를 따라 닿는 `app.*` 함수·모듈을 재귀로 모아,
  `PAYLOAD_CODE`에 없고 사유가 적힌 제외 목록(`app.models`=열 값은 DB 입력 revision이 봄, `app.schemas`=page schema로 봄,
  `app.core.problems`·`app.core.read_timing`·`app.services.export_current`=오류·계측·배관)에도 없으면 실패한다. 모든
  spec의 builder 모듈과 page model이 지문 안에 있는지도 확인한다. 지문 입력 밖에서 envelope를 바꾸면
  `reference-page-vN`을 올린다.
- **배포 직후 준비의 대조** — `/health`의 `reference_payload_fingerprint`를 `scripts/post-deploy-warm.sh`가
  `app.deploy.prepare_references --expect-payload-fingerprint`로 넘긴다. code-server 지문이 다르면 exit 4
  (`fingerprint_mismatch`), 지문을 못 만들면 exit 6(`fingerprint_unavailable`), 플래그를 모르는 옛 code-server 이미지는
  argparse exit 2다. `RELEASE_SHA` 대조는 없앴다(운영 절차는 배포 런북).
- **v1/v2 공존** — 옛 code-server(v1)와 새 API(v2)가 잠깐 함께 돌면 서로 다른 namespace로 head를 짧게 주고받을 수 있다
  (정합성은 그대로, 두 쪽이 같은 이미지가 되면 멈춘다).
- **검증** — `tests/test_reference_payload_fingerprint.py`: builder·모듈 소스·schema·의존성 버전/commit·editable 소스·
  Python 버전·상수가 바뀌면 지문이 바뀐다. 다른 프로세스·hash seed·`RELEASE_SHA`에서 같은 값이다. 지문이 다르면
  artifact를 재사용하지 않고 ETag도 바뀐다. 같은 지문이면 `RELEASE_SHA`가 달라도 재사용한다.

## 유가 통계 시군구 페이지와 장기 추이(2026-11-26)

`/v1/forest/fuel/statistics?scope=sigungu`는 운영 공개 GET에서 1.7~3.4초였다(응답 없는 유종도 2.6~3.0초). 현재 범주 읽기가 기본키
skip scan으로 230개 범주마다 색인을 다시 찾는 것이 원인이라고 추정한다(운영 EXPLAIN 미확인, 배포 뒤 확인). 0050 인덱스 `(source, scope, day, product_code)` 뒤 400일 합성 데이터에서 Index Searches
461→1, 공유 버퍼 3,494→361(B027). 장기 추이는 좁은 표 `fuel_statistics_history`만 읽는다(유종당 최대 400점, 로컬 16~29ms). 측정·원인·한계는
[유가 통계](../fuel-statistics.md#통계-페이지-시군구-읽기-2026-11-26), 측정 스크립트 `backend/tests/benchmarks/fuel_statistics_page.py`.

### 한글 범주 키 정렬 collation(2026-11-28)

0050 뒤에도 실제 유종(B027·D047·K015) 시군구는 0.9~1.8초(TTFB)였다. 운영 forest DB(PostgreSQL 18.6 aarch64, 기본 collation
libc `en_US.utf8`)의 읽기 전용 진단에서 인덱스 스캔은 캐시가 따뜻하면 1~25ms(첫 실행 180~400ms)인데, 한글 JSON 배열 `scope_key`
230개를 정렬하는 노드(`DISTINCT`의 Sort→Unique, `min()`, 최종 `ORDER BY`)가 대부분이었다. 같은 세션에서 정렬 노드만 기본 collation
0.56~1.96초, `COLLATE "C"`는 쿼리 전체 43ms였다. 같은 인덱스 스캔도 0.8~182ms로 흔들려 호스트 부하가 절대값을 부풀렸지만 15배 이상 차이는 같은 조건의 비교다.
계획 비용은 약 204라 `jit_above_cost`(100000)에 한참 못 미치고 EXPLAIN에 `JIT:` 절이 없었다. JIT는 원인이 아니었다(JIT-OFF는
무해해서 그대로 둔다). 페이지 쿼리는 정렬과 기본 범주 최솟값만 `COLLATE "C"`로 하고 `DISTINCT`를 없앴다. 같음 비교는 기본
collation 그대로라 색인 사용은 같다. 한글 음절은 코드포인트가 가나다순이라 목록·기본 범주가 가나다순이 된다(예전 en_US 순서는
"전남광주통합특별시 강진군"이 맨 앞이었다). 다른 쿼리도 한글 텍스트를 대량 정렬하면 같은 처리를 검토한다.
