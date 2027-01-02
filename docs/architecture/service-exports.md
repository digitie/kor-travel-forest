# 내부 내보내기

다른 서비스가 숲·산 자료를 읽는 API다. 전체 집합을 읽는 내보내기와 PinVi가 장소를 찾는 [장소 조회](#장소-조회)가 있다. 결정의 이유는 [ADR-013](../adr/013-internal-service-exports-for-map.md), 데이터셋별 내용과 식별자는
[숲·산 원천 수집](forest-sources.md)에 있다. 필드의 정본은 [openapi.json](../openapi.json)이고 코드의 정본은 `backend/app/service_exports.py`다.

`GET /v1/service/exports/source-features/{dataset}?limit=&cursor=`

## 인증

| 확인 | 설정 | 어긋나면 |
|---|---|---|
| 헤더 `X-Kor-Travel-Forest-Service-Token` | `FOREST_SERVICE_EXPORT_TOKEN`(32자 이상). 바꾸는 동안 `FOREST_SERVICE_EXPORT_TOKEN_NEXT`도 받는다 | 404 |
| 백엔드에 접속한 주소 | `SERVICE_EXPORT_ALLOWED_CLIENTS_CSV`(기본 loopback) | 404 |
| gateway에 접속한 주소 | `FOREST_EXPORT_CONSUMER_CIDR`(비우면 모두 거절) | 403 |

토큰을 설정하지 않으면 이 경로는 없는 것처럼 404다. 짧거나 예시 값이면 백엔드가 뜨지 않는다. 같은 헤더를 둘 보내면 값이 맞아도 404다. gateway는 GET만 넘긴다.

## 응답

- 데이터셋의 현재 집합을 `id` 순서로 준다. `limit`은 1~1000이고 기본은 500이다. 다음 페이지는 응답의 cursor를 그대로 넣어 부른다.
  도형이 큰 자료는 도형의 합이 3MB(WKB)를 넘기 전에 쪽을 나눈다. 받은 수가 `limit`보다 적어도 끝이 아니다. `has_more`를 본다.
- `collection`에 마지막 성공 시각과 `last_attempt_failed`가 있다. 뒤의 값이 참이어도 집합은 마지막 성공 수집 그대로다.
- `partially_unread`가 참이면 원천을 끝까지 받았지만 일부 행을 읽지 못한 집합이다. 지금은 산사태 예보만 그럴 수 있다. 읽은 행은 새것이고, 원천에서 사라진 항목이 남아
  있을 수 있다. `last_applied_at`이 그 수집의 시각이고, 아래 기한은 이 시각부터 센다. 빠짐없이 읽었으면 `last_success_at`과 같다.
- `dataset`에는 제공자, 종류, 분류, 출처가 있다. 항목에는 원천 식별자, 좌표, 속성, 원본 dict와 해시가 있다.
- 한 응답의 상태와 항목은 같은 snapshot에서 읽는다. 페이지마다 따로 판정하므로 중간에 503이 나오면 처음부터 다시 읽는다.
- `Accept-Encoding: gzip`이면 512바이트 이상인 본문을 압축한다.
- 범위를 벗어난 `limit`이나 cursor는 422다.

## 503 응답

200은 "마지막 성공 수집의 현재 집합"이라는 뜻이다. `partially_unread`면 읽은 행까지 반영한 집합이다. 이를 증명할 수 없으면 503과 `code`, `Retry-After`를 준다. 소비자는 503을 받으면 아무것도 지우지 않는다.

| `code` | 뜻 | `Retry-After`(초) |
|---|---|---|
| `EXPORT_NO_HISTORY` | 저장한 집합이 한 번도 없다 | 수집 상태로 계산, 60~3600 |
| `EXPORT_SOURCE_NOT_CURRENT` | `last_applied_at`이 수집 주기의 3배를 넘었다(월간 자료 93일) | 수집 상태로 계산, 60~3600 |
| `EXPORT_BUSY` | DB 잠금이나 본문 만들기 자리를 기다리다 상한을 넘었다 | 10 |
| `EXPORT_PREPARE_TIMEOUT` | 조회나 요청 전체가 시간 상한을 넘었다 | 60 |
| `TRANSIENT_DB` | DB에 잠시 접속할 수 없다 | 15 |
| `PLACE_LISTS_NOT_LOADED` | 추천 명단을 아직 넣지 않았다(명단 조회만). 명단을 넣는 명령을 실행해야 풀린다 | 3600 |

`code`의 뜻이 계약이고 `Retry-After`는 참고값이다.

## 시간과 자원

| 항목 | 값 |
|---|---|
| 조회 문장 | 20초 |
| 잠금 대기 | 3초 |
| 요청 전체 | 25초 |
| 본문 만들기 | 동시에 2개, 자리를 기다리는 시간 5초 |

본문은 마지막 조회가 끝나 DB 연결을 돌려준 뒤 별도 thread에서 만든다. 큰 본문을 만드는 동안 다른 요청과 DB 연결을 막지 않는다.

## 장소 조회

PinVi 서버가 쓴다. 인증과 시간 상한은 위와 같고 코드의 정본은 `backend/app/service_places.py`다. 번호의 뜻은 [ADR-023](../adr/023-forest-owns-place-identity.md)에 있다.

| 경로 | 내용 | 상한 |
|---|---|---|
| `/v1/service/exports/places?min_lon=&min_lat=&max_lon=&max_lat=&dataset=&listed=` | 범위 안의 장소. `listed=true`면 추천 명단에 든 곳만 | 500개 |
| `/v1/service/exports/places/search?q=&dataset=` | 이름 검색 | 2자 이상, 50개 |
| `/v1/service/exports/places/batch?id=&id=` | 번호 여러 개를 한꺼번에 | 100개 |
| `/v1/service/exports/places/containing?lat=&lon=` | 좌표를 덮는 국립공원과 보호지역. 작은 면이 앞이다 | 없음 |
| `/v1/service/exports/places/lists/{list_id}` | 추천 명단 하나와 거기 든 숲·산 장소 전부 | 없음 |
| `/v1/service/exports/places/{place_id}?geometry=true` | 상세. `geometry`를 주면 경로의 선도 낸다 | 1개 |

- **번호 규칙**: forest 번호는 `UUIDv5(6f0c3d0e-5b0f-5c53-9f55-1a7f2a1d7c11, "데이터셋|원천 식별자")`다. DB를 새로 만들어도 같다. 규칙이 바뀌면 저장된 여행이
  장소를 찾지 못하므로 시험 `test_place_numbers_never_change`가 실제 값으로 고정한다. 원천 식별자를 만드는 법은 [숲·산 원천 수집](forest-sources.md)에 있다.
- 옛 이름 `bbox=서,남,동,북`과 `latitude`, `longitude`도 받는다. 새 이름과 함께 보내면 400이다.
- 이어받은 번호와 forest 번호를 모두 받는다. 응답의 `place_id`는 대표 번호다.
- 범위 조회와 검색은 지금 있는 장소만 준다. 상한을 넘으면 자르고 `truncated`를 참으로 준다. 번호로 물으면 은퇴한 장소도 마지막 내용과 은퇴 시각을 함께 준다.
- 장소마다 `lists`(든 추천 명단), `photos`(관광사진과 출처), `map_place_ids`(같은 곳을 가리키는 Map의 다른 자료)를 함께 준다. 없으면 빈 목록이다. 정본은
  `backend/app/services/place_extras.json`이다([고치는 법](../runbooks/deployment.md#추천-명단과-사진)).
- **보강 자료**: 상세의 `supplements`에 [붙인 자료](added-sources.md#붙이는-자료)를 출처(`attribution`), 기준일(`reference_date`), 받은 시각(`collected_at`), 주의(`caution`)와 함께 준다. 화면은 이 값을 함께
  보여 준다. 붙인 근거(`match`)가 `trail_unknown`이면 그 국립공원의 통제인데 어느 탐방로인지 확인되지 않은 것이다. `kept`이면 장소의 이름이 바뀌어 지금 규칙으로는
  붙지 않는 이전의 짝이다. 통제는 지금 것, 때를 모르는 것, 계획, 최근 이력 순이다(`timing`). `timing`은 조회할 때 계산하므로 바뀌어도 `revision`이 오르지 않는다. 200건을 넘으면 오래된 통제 이력만 자른다. 전체 수는 `supplements_total`, 잘랐는지는 `supplements_truncated`다. 원본 목록도 `dataset.caution`에 주의를 준다. 붙이는 자료를 `dataset`으로 물으면 422다. 새 장소 자료는 번호나 `dataset`으로 물을 때만 나온다.
- **명단 조회**(`lists/{list_id}`): 한 명단의 나머지 장소는 kor-travel-map에 있다. 명단 번호, 항목 번호(`item_id`), 순서(`position`)가 Map과 같아 소비자가 하나로 합칠 수 있다.
  숲·산 장소가 없는 명단은 404와 `code: PLACE_LIST_NOT_FOUND`다. `code`가 `ROUTE_NOT_FOUND`인 404는 조회가 꺼졌거나 토큰이 틀린 것이다. 명단을 아직 넣지
  않았으면 404가 아니라 503과 `code: PLACE_LISTS_NOT_LOADED`다. 소비자가 "숲·산 장소가 없다"로 읽지 않게 한다. 은퇴한 장소도 `retired_at`과 함께 준다.
- `map_place_ids`는 이름, 시군구, 주소(주소가 없는 자료는 읍면동)가 맞는 것과 하나씩 확인한 것만 적었다. 큰 산, 섬, 국립공원처럼 한 점으로 나타내기 어려운 곳은 없다. 소비자는
  같은 응답에 forest 장소가 있을 때만 그 Map 장소를 숨긴다.
- **두 자료에 함께 있는 휴양림**: 범위, 검색, 명단 조회는 휴양림표준데이터의 것 하나만 준다([규칙](../design/2026-12-22-forest-public-map.md#보여-주는-규칙)). `lists`, `photos`,
  `map_place_ids`를 합치고 `map_place_ids`에 수목원 자료의 번호도 넣는다. 분류는 대표의 것(휴양림)이다. 비어 있는 전화번호와 누리집은 수목원 자료의 값으로 채운 뒤 `attribution`에 두 출처를 적는다. 수목원 자료의 내용은 `attributes.also_listed`에 있다. 원천에서 빠진 기록에는 `retired_at`이 있고, 그 값은 대표에 채우지 않는다. 수목원
  자료의 번호로 물으면 그 내용이 그대로 나오고 `attributes.duplicate_of`가 대표를 가리킨다. 저장된 번호를 바꿀 필요가 없다. 표준데이터 안에 같은 휴양림이 둘 있을 때도 같다. `dataset`으로 수목원 자료만 물으면 숨기지 않는다.
- 수집이 오래 멈춰도 503으로 막지 않는다. 이 조회는 집합을 맞추는 데 쓰지 않으므로 빠진 장소가 삭제로 이어지지 않는다.

## 배포 뒤 확인

`scripts/post-deploy-warm.sh`가 백엔드 컨테이너 안에서 데이터셋마다 `limit=1`로 한 번씩 부른다. 결과 읽는 법은
[배포 런북](../runbooks/deployment.md#배포-뒤-확인)에 있다.
