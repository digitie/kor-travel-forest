# 전기차 충전소 조회와 Map 공급

Forest는 [월간 전량 수집과 상태 증분](2026-12-20-mobility.md)이 게시한 충전소만 읽는다.
조회는 공급자를 호출하거나 요청 예산을 차감하지 않는다. 관리자와 [공개 웹](../plans/public-ev-12310.md)이 같은 조회 계약을 사용한다.
Map 수신기·Valkey 게시·Pinvi 표시는 후속 작업이다.
응답의 이름과 주소 등은 일반 문자열로 표시한다. HTML이나 링크로 해석하지 않는다.

## 관리자와 공개 웹

| GET 경로 | 용도 | 응답 |
|---|---|---|
| `/v1/forest/ev/stations` | 목록·검색·지도 범위 | `{collected_at, generation, items, has_more}` |
| `/v1/forest/ev/stations/{station_id}` | 충전소 한 곳 | `{collected_at, generation, item}` |

- 관리자 BFF는 로그인과 기존 권한 확인 뒤 내부 API 목록을 호출한다. 목록에도 충전기 상세가 있다.
  공개 웹은 주유소처럼 별도 공개 게이트웨이에서 필요한 읽기 경로만 연다. 서비스 인증 정보는 브라우저로 보내지 않는다.
- 목록의 `q`는 최대 100자다. 충전소 ID·명칭·주소·운영사에서 문자열을 찾는다. `%`와 `_`도 문자로 찾는다.
  `offset`은 0부터 최대 10000000, `limit`은 기본 100, 범위 1~1000이다. 게시 순서로 읽고
  `has_more`가 참일 때만 다음 페이지로 간다. 현재 페이지 건수를 전국 통계로 사용하지 않는다.
- 지도는 주유소 장소 조회와 같은 WGS84 경계 네 개를 모두 지정한다. 예를 들어
  `?min_longitude=126.9&min_latitude=37.4&max_longitude=127.2&max_latitude=37.7`이다.
  경계 위 지점도 포함한다. 좌표가 빠진 곳은 범위 없는 목록과 상세에서 확인할 수 있다.
- `generation`은 게시 세대를 식별하는 불투명 문자열이다. 다음 페이지와 상세에 첫 응답의 값을 그대로 보낸다.
  409이면 앞서 받은 결과를 버리고 처음부터 읽는다. 목록과 상세의 `collected_at`은 최신 게시 작업의 수집 시작 시각(UTC)이다.
- 충전소 `station_id`와 `provider_id`는 환경공단 `statId`다. 대소문자와 앞자리 0을 보존한다.
  `name`, `address`, `operator`, `hours`, `latitude`, `longitude`를 사용한다. 이름 외에는 누락될 수 있다.
  `chargers`의 `id`는 충전소 안에서만 유일하다. `kind`는 종류 코드, `kw`는 출력,
  `status`는 원천 코드, `updated`는 원천의 한국 시각(YYYYMMDDhhmmss)이다.
  유효한 시각이 없는 상태나 같은 시각의 모순은 미확인으로 처리한다. `total`은 충전기 수,
  `available`은 관측 당시 코드 2인 수, `max_kw`는 알려진 최대 출력이다.
  미확인만 있어도 대기 수는 0이며 실시간 이용 가능 여부는 알 수 없다.
- 기존 `/v1/forest/mobility/ev`와 인증된 `/v1/service/exports/mobility/ev`의 페이지 형식은 유지한다.
  원문·연락처·인증 정보·비공개 필드는 충전기 내부까지 제외한다.

## Forest → Map → Valkey → Pinvi

Map은 주유소와 같은 [서비스 공급 계약](../architecture/service-exports.md)의 참조 집합 방식으로
`GET /v1/service/exports/ev-stations`를 읽는다. 기존 게이트웨이 소비자 허용 대역과 백엔드의 실제 접속 주소 검증,
`X-Kor-Travel-Forest-Service-Token` 검증을 함께 거친다. 인증 실패 시 404다. Pinvi가 Forest를 직접 호출하지 않는다.

1. Map의 `providers/kor_travel_forest.py`에 EV 전용 항목 파서를 연결할 때 주유소의
   `fetch_forest_fuel_stations`처럼 `_iter_forest_export`를 사용한다. 기본 500, 최대 1000의 `limit`과
   다음 페이지부터 `cursor`를 보낸다. URL의 범위 조건이나 검색어는 일괄 공급 계약에 없다.
2. `parse_export_page`와 `require_current_collection`으로 매 페이지의
   `{generated_at, collection, collected_at, generation, items, next_cursor, has_more}`를 검사한다.
   `generated_at`은 응답 생성 시각이다. `collection.source`와 항목의 `source`는 `keco_ev`다.
   `collection.last_success_at`은 `collected_at`과 같으며 Map의 동일 세대 생략과 Valkey 기준 시각에 사용한다.
   성공 응답의 `failed`와 `stale`은 모두 거짓이다. EV는 실패 시도 원장이 없어 `last_attempt_failed`는 제공하지 않는다.
3. `collection.full_collected_at`은 전량 수집 시작 시각이다. 새 전량 게시본은 이를 보존하므로 증분으로 전량 유효 기간을
   연장하지 않는다. 구형 원장은 증분 때 바뀌지 않는 1번 이후 행의 시각이 모두 같을 때만 이를 전량 시각으로
   복원한다. 빈 증분에도 이 값을 보존한다. 단일 행 등 근거가 부족하면 새 전량 게시 전까지 Map 공급만 보류한다.
   참조 집합의 세 주기 기준을 월 최대 31일에
   적용해 93일 초과 시 서비스 공급은 503으로 중단한다. 관리자에서는 마지막 게시본과 시각을 계속 볼 수 있다.
4. 항목은 공개 DTO에 `natural_key`(충전소 ID)와 `source`를 더한다. 이름·좌표·페이지 순번으로 병합하지 않는다.
   `has_more`가 참일 때만 `next_cursor` 전체를 그대로 전달한다. 마지막은 거짓과 null이다.
   페이지 시각·세대 불일치, 중복 자연키, 커서 반복, 0건, 오류 시 기존 Valkey 세대를 유지한다.
   끝까지 받은 뒤에만 Map이 새 세대를 게시하고 Pinvi는 Map에서 읽는다. EV 전용 ID 공간·월간 유효 기간·급감 기준을
   정해야 한다. 주유소 가격·유종 파서나 주유소의 48시간·최소 1만 건 기준을 충전소에 적용하지 않는다.
   좌표가 없는 곳도 목록과 상세의 구성원으로 보존한다. 지도 지점은 좌표가 있을 때만 만든다.

## 오류와 확인

- 200 빈 목록은 게시본 안에서 일치하는 항목이 없는 경우다. 상세에 없는 ID는 404, 잘못된 인자·커서는 422다.
- 503 `EXPORT_NO_HISTORY`는 미게시, `EXPORT_SOURCE_INCONSISTENT`는 원장 불일치,
  `EXPORT_SOURCE_NOT_CURRENT`는 서비스 공급 유효 기간 초과다. 그 밖의 DB·시간 제한 오류를 미게시로 해석하지 않는다.
  409는 세대 변경이다. 429·504는 장소 조회 제한이며 `Retry-After`가 있으면 따른다.
- `backend/tests/test_ev_stations.py`에서 합성 전량·증분, 불완전 전량 거부, 노출 필드, 지도 경계와 세대 교체,
  Map 페이지를 검사한다. 주유소와 같은 접속 주소·인증 검사는 `test_service_exports.py`,
  서비스 제한과 오류 계약은 `test_export_problem_codes.py`에서 확인한다.

## 이전 게시본을 이용할 때

기존 전량 게시본은 충전소와 충전기 ID, 유형·상태 코드 검증이 더 느슨하다.
전환 전에 승인된 읽기 전용 경로에서 다음처럼 **건수만** 확인한다. 부적합 건이 있으면 실제 형식과 계약을
먼저 대조한다. 원장 수정이나 자동 재수집은 하지 않는다. 새 전량은 중복 충전기·총건수 변동·잘못된 ID나 코드를
거부하고 기존 세대를 유지한다. 새 게시본은 충전소 수까지 보존해 마지막 페이지의 누락을 감지한다.
이전 게시본에서는 끝부분 손실을 원래 건수와 대조할 근거가 없다.

~~~sql
WITH ev AS (
  SELECT ordinal, match_key, collected_at, payload
  FROM mobility_records WHERE dataset = 'ev'
), bad AS (
  SELECT ordinal FROM ev
  WHERE match_key IS NULL OR match_key !~ '^[A-Za-z0-9_-]{1,64}$'
     OR payload->>'provider_id' IS DISTINCT FROM match_key
     OR json_typeof(payload->'chargers') IS DISTINCT FROM 'array'
     OR EXISTS (
       SELECT 1 FROM json_array_elements(
         CASE WHEN json_typeof(payload->'chargers') = 'array'
              THEN payload->'chargers' ELSE '[]'::json END
       ) c
       WHERE coalesce(c->>'id','') !~ '^[A-Za-z0-9_-]{1,64}$'
          OR coalesce(c->>'kind','') !~ '^[0-9]{0,3}$'
          OR coalesce(c->>'status','') !~ '^[0-9]{0,2}$'
     )
)
SELECT count(*) AS stations, count(DISTINCT match_key) AS unique_ids,
       count(*) FILTER (WHERE ordinal = 0) AS heads,
       count(DISTINCT collected_at) FILTER (WHERE ordinal > 0) AS full_times,
       (SELECT count(*) FROM bad) AS incompatible
FROM ev;
~~~

백엔드의 새 경로를 먼저 확인한 뒤 관리자 화면을 연결한다. 기존 공개 게이트웨이에서 EV 경로가
404인 상태와 관리자 내부 경로의 미게시 503을 구별한다.
