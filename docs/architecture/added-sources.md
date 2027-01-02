# 숲·산 보강 자료

이미 있는 장소에 설명을 붙이거나 새 장소를 더하는 자료 23종이다. 제공기관 자료 27건을 합쳐 만들었다. 수집, 저장, 실패 처리는
[숲·산 원천 수집](forest-sources.md)과 같다. 코드의 정본은 `backend/app/services/source_features.py`의 `ADDED_DATASETS`다.

호출과 해석은 `python-knps-api`, `python-krforest-api`, `python-krmount-api`가 한다. forest는 저장하고, 잇고, 내보내기만 한다.

## 붙이는 자료

장소 번호를 만들지 않는다. 붙인 장소의 상세에 `supplements`로 나온다([장소 조회](service-exports.md#장소-조회)).

| 데이터셋 | 자료 | 붙이는 곳 | 일정(매월) | 실제 응답 |
|---|---|---|---|---|
| `knps_trail_controls` | 탐방로 통제 이력·공지·계획 [15179686](https://www.data.go.kr/data/15179686/openapi.do) | 국립공원 탐방로, 없으면 국립공원 | **매일** 03:05 | 전체 확인 |
| `knps_visit_courses` | 탐방코스 [15179682](https://www.data.go.kr/data/15179682/openapi.do) | 국립공원 탐방로, 없으면 국립공원 | 5일 03:10 | 확인 |
| `knps_trail_sections` | 탐방로 구간 [15179646](https://www.data.go.kr/data/15179646/openapi.do) | 국립공원 탐방로 | 5일 03:15 | 확인 |
| `knps_camp_shelters` | 야영장·대피소 현황 [15179676](https://www.data.go.kr/data/15179676/openapi.do) | 국립공원 야영장, 대피소 | 5일 03:20 | 확인 |
| `knps_visitor_offices` | 탐방안내소 현황 [15179680](https://www.data.go.kr/data/15179680/openapi.do) | 국립공원 탐방안내소 | 5일 03:25 | 확인 |
| `knps_park_overviews` | 국립공원 개요 [15179630](https://www.data.go.kr/data/15179630/openapi.do) | 국립공원 경계 | 5일 03:30 | 확인 |
| `knps_reservation_units` | 예약시설상세 [15165126](https://www.data.go.kr/data/15165126/fileData.do) | 국립공원 야영장 | 5일 03:35 | 파일 확인 |
| `krforest_recreation_details` | 국립자연휴양림 시설 [15064419](https://www.data.go.kr/data/15064419/fileData.do), 예약 정책 [15064416](https://www.data.go.kr/data/15064416/fileData.do), 홍보 [15064415](https://www.data.go.kr/data/15064415/fileData.do) | 자연휴양림, 수목원·휴양림 위치도 | 6일 03:05 | 파일 확인 |
| `krforest_arboretum_details` | 수목원 관람정보 [15109934](https://www.data.go.kr/data/15109934/fileData.do) | 수목원·휴양림 위치도 | 6일 03:10 | 파일 확인 |
| `krforest_healing_forests` | 치유의숲 [15107928](https://www.data.go.kr/data/15107928/fileData.do) | 산림복지시설 | 6일 03:15 | 파일 확인 |
| `krforest_top_mountains` | 100대 명산 소개 [15112801](https://www.data.go.kr/data/15112801/fileData.do) | 100대 명산 숲길 코스 | 18일 03:15 | 파일 확인 |
| `krforest_trail_grades` | 국가숲길 이용등급 [15110618](https://www.data.go.kr/data/15110618/fileData.do) | 국가숲길 코스 | 18일 03:20 | 파일 확인 |
| `krforest_mountain_infos` | 산 정보 [15158978](https://www.data.go.kr/data/15158978/openapi.do) | 산림청 등산로 | 18일 03:25 | 전체 확인 |
| `krforest_dulle_sections` | 둘레길 구간 [15158968](https://www.data.go.kr/data/15158968/openapi.do) | 국가숲길 코스(지리산둘레길) | 18일 03:45 | **미확인.** 명세와 지어낸 응답으로 시험했다 |

### 붙이는 규칙

- 이름이 비슷하다고 붙이지 않는다. 공원, 시도, 거리 가운데 자료에 있는 것이 함께 맞아야 한다. 한 자료 안에 같은 이름이 둘이면 붙이지 않는다.
- 산 이름은 괄호를 남기고 견준다. `백운산(광양)`, `백운산(정선)`, `백운산(포천)`은 서로 다른 산이다. 100대 명산 소개는 100대 명산 코스의 산 이름과 견준다.
- 산 정보는 이름과 **시군구**가 모두 같은 등산로에 붙인다. 등산로는 산 번호(`mountain_code`)의 앞 다섯 자리가 시군구다. 여러 시군구에 걸친 산은 하나가 맞으면 된다.
  시군구를 모르거나 한 시군구에 이름이 같은 산이 둘이면 붙이지 않는다. 강원과 전북은 옛 코드(42, 45)와 새 코드(51, 52)를 같은 곳으로 읽는다.
- 휴양림과 수목원은 괄호 속 설명이 양쪽에 있고 서로 다르면 붙이지 않는다.
- 탐방로를 짚지 않는 통제 공지는 국립공원에 `park`로 붙인다. 통제 이력과 계획의 탐방로를 찾지 못하면 국립공원에 `trail_unknown`으로 붙인다. 어느 탐방로인지 확인되지 않았다는
  뜻이고, 구간은 `name`에 적혀 있다.
- 짝은 보강 자료나 붙일 곳의 자료를 받을 때마다 다시 만든다. 어느 쪽을 먼저 받아도 결과가 같다. 표는 `source_feature_supplements`다.
- 붙어 있던 짝이 직전보다 크게 줄면 표기가 바뀐 것으로 본다. 상한은 항목이 줄 때와 같은 설정이다.
  탐방로에 붙어 있던 것이 국립공원에만 붙게 된 것도 줄어든 것으로 센다. 줄어든 수는 실행 기록의 `supplements`에 `lost_links`로, 근거별 짝의 수는 지표 `forest_source_links`로 나온다.
  탐방로 통제가 하루 전이나 이레 전보다 20% 넘게 줄면 `KorTravelForestTrailControlLinksDropped`나 `KorTravelForestTrailControlTrailsLost`가 알린다.
  - **탐방로 통제**는 거절하지 않는다. 항상 저장하고, 탐방로를 찾지 못한 것은 `trail_unknown`으로 내린다. 사람이 풀 때까지 새 통제가 막히면 안 되기 때문이다. 번호가 모두 바뀌어도 저장하고
    로그로 알린다. 받은 건수가 직전의 절반보다 적거나, 하나도 오지 않았거나, 전체 건수가 맞지 않으면 원천의 고장으로 보고 거절한다. 그때는 직전 자료를 둔다.
  - 나머지는 보강 자료를 받은 것이면 수집을 거절한다. 붙일 곳의 자료를 받은 것이면 그 자료는 저장하고, 떨어질 짝을 `kept`로 남긴다. `kept`는 다음 비교의 기준이 아니고, 보강 자료를 다시
    받으면 사라진다([할 일](../runbooks/troubleshooting.md#수집이-실패한다)).
- 붙이지 못한 항목도 `source_features`에 남고, 수는 실행 기록의 `supplements`에 `unattached`로 나온다.
- 짝이나 내용이 달라진 장소는 `revision`이 오른다.

### 확인한 값

2027-01-02에 공개 파일을 실제로 받아 시험 DB에 넣어 본 결과다. 누구나 같은 파일로 셀 수 있는 것만 적는다. API 자료는 저장해 둔 표본으로 시험했다. 붙이지 못한 것은 이름이 바뀌었거나
붙일 곳의 자료가 더 오래된 것이다.

| 데이터셋 | 넣은 항목 | 붙음 | 못 붙음 | 붙은 장소 |
|---|---:|---:|---:|---:|
| `knps_reservation_units`(1,890자리) | 43 | 23 | 20 | 23 |
| `krforest_recreation_details`(세 파일) | 140 | 117 | 23 | 48 |
| `krforest_arboretum_details` | 70 | 44 | 26 | 44 |
| `krforest_healing_forests` | 38 | 7 | 31 | 7 |
| `krforest_top_mountains` | 100 | 100 | 0 | 607 |
| `krforest_trail_grades`(2,151구간) | 93 | 55 | 38 | 96 |

새 장소로 저장한 수: 경관자원 1,934(사찰 328, 중복 33을 뺐다), 조망점 402(갈라진 행 셋을 이었다), 무장애나눔길 114, 정원 194(좌표 10), 유아숲 499, 명품숲 50, 생태관광지 119.

### 탐방로 통제

- **지금의 통제 여부가 아니다.** 지난 통제 이력, 공지, 계획을 모은 자료다. "열림"이나 "통제 중"으로 바꾸어 내보내지 않는다. 주의 문장을 `caution`에 함께 낸다.
- 통제는 산불 기간과 날씨에 따라 바뀌어 날마다 받는다. 한 번 실패해도 다음 날 메운다. 이틀 잇따라 놓치면 `KorTravelForestTrailControlStale`이 알린다.
- 상세에는 지금 것, 때를 모르는 것, 계획, 지난 이력 순으로 나온다. 적힌 날짜로 정한 순서이고 `timing`에 적는다. 지금 통제하는지를 뜻하지 않는다.
  - 날짜 하나만 적은 공지는 그날부터 30일까지 지금 것으로 본다. 기간인데 끝이 없거나(`별도 안내 시까지`) 읽지 못하면 계속 지금 것으로 본다.
  - 끝에 해가 없으면 시작의 해로 보고, 시작보다 앞서면 다음 해로 본다. 시각만 적었으면 시작한 날의 시각이다. `적용 종료` 뒤의 날짜도 끝이다.
  - 날짜를 아예 읽지 못하면 `unknown`이다. 지난 것으로 넘기지 않는다. 해는 1900~2100의 정수만 쓴다.
  - `timing`은 조회할 때 계산한다. 날이 지나 바뀌어도 `revision`은 오르지 않는다.
- 상세 하나에 보강 자료는 200건까지다. 넘으면 오래된 통제 이력만 자른다. 전체 수는 `supplements_total`, 잘랐는지는 `supplements_truncated`다.
- 제공기관이 자료를 고치는 주기는 응답에 없다. 공지에만 게시일(`periodText`)이 있고, 이력에는 해(`referenceYear`)와 달만 있다.
- 받은 시각을 `collected_at`으로 낸다. 모든 보강 자료가 같다. 화면은 이 시각을 함께 보여 준다.

## 새 장소

장소 번호를 만들지만 `listed=False`다. 번호로 묻거나 `dataset`을 적어 물을 때만 나온다. 범위 조회, 검색, 공개 지도에는 나오지 않는다. 어디에 보일지는 소유자가 정한다.

| 데이터셋 | 자료 | 위치 | 일정(매월) | 실제 응답 |
|---|---|---|---|---|
| `knps_scenic_resources` | 경관자원 [15107949](https://www.data.go.kr/data/15107949/fileData.do) | 좌표 | 5일 03:40 | 파일 확인 |
| `knps_viewpoints` | 조망점 [15003458](https://www.data.go.kr/data/15003458/fileData.do) | 좌표 | 5일 03:45 | 파일 확인 |
| `krforest_barrier_free_trails` | 무장애나눔길 공간정보 [15163314](https://www.data.go.kr/data/15163314/fileData.do)와 조성정보 [15063418](https://www.data.go.kr/data/15063418/fileData.do) | 선 | 6일 03:20 | 파일 확인 |
| `krforest_gardens` | 정원누리 [15162876](https://www.data.go.kr/data/15162876/fileData.do)과 정원 관람정보 [15109947](https://www.data.go.kr/data/15109947/fileData.do) | 일부만 좌표 | 6일 03:25 | 파일 확인 |
| `krforest_kid_forests` | 유아숲체험원 [15081674](https://www.data.go.kr/data/15081674/fileData.do) | 주소만 | 6일 03:30 | 파일 확인 |
| `krforest_renowned_forests` | 국유림 명품숲 [15038042](https://www.data.go.kr/data/15038042/fileData.do) | 주소만 | 6일 03:35 | 파일 확인 |
| `krforest_ecotour_places` | 생태관광지 [15135097](https://www.data.go.kr/data/15135097/fileData.do) | 좌표 | 6일 03:40 | 파일 확인 |
| `krmount_trail_facilities` | 숲길 편의시설 [15125108](https://www.data.go.kr/data/15125108/openapi.do), 안내시설 [15125106](https://www.data.go.kr/data/15125106/openapi.do), 국가숲길 POI [15108060](https://www.data.go.kr/data/15108060/openapi.do) | 좌표 | 19일 07:10 | 10행씩만 확인 |
| `krmount_peaks` | 100대 명산 봉우리 [15097953](https://www.data.go.kr/data/15097953/openapi.do) | 좌표 | 20일 03:15 | 전체 확인 |

- 원천에 번호가 없는 경관자원과 유아숲체험원은 이름에 좌표나 주소를 붙여 번호를 만든다. 이름이 겹칠 때만 붙이면 같은 이름이 하나 늘 때 먼저 있던 곳의 번호까지 바뀐다.
- 조망점 파일에는 영어 이름 안에서 줄이 바뀌어 둘로 갈라진 행이 있다. 앞뒤를 잇고, 이을 수 없는 조각은 빼고 `broken_line`으로 센다.
- 경관자원에서 사찰은 뺀다. 이미 있는 지질명소와 같은 곳은 `duplicate_of`로 가리킨다.
- 정원은 이름과 시군구가 모두 같을 때만 관람정보의 좌표를 쓴다.
- 주소만 있는 곳은 좌표를 지어내지 않는다.
- 숲길 시설은 `poiId`가 앞선 자료에 있으면 `duplicate_of`를 적는다. 종류는 원천의 코드 그대로 둔다.
- **봉우리**는 같은 봉우리가 조사마다 새 `poiId`로 온다. 2027-01-02 표본 100행은 번호가 모두 다르지만 봉우리로는 55곳이었고, 고당봉은 10행이었다.
  - 모든 행을 저장하고 번호를 지킨다. 덮어쓰거나 지우지 않는다.
  - 같은 산(`frtrlId`)에서 이름이 같고 100m 안이면 같은 봉우리로 보고 `duplicate_of`로 대표를 가리킨다. 표본에서 가장 먼 것이 54m였다. 이름은 띄어쓰기, 앞의 산 이름, 뒤의 "정상"을 빼고 견준다.
  - 이름이 다르면 자리가 같아도 묶지 않는다(`철계단봉`과 `철계다봉`).
  - 대표는 높이가 적힌 것 가운데 번호가 가장 앞선 것이다. 높이 0은 재지 않은 것으로 보고 비운다.
- 숲길 POI는 응답이 불안정하다. 100행을 물어도 1행만 오거나 오래 걸린다. 봉우리는 50행씩 받고, 덜 온 쪽은 그 쪽만 다시 부른다. 모든 쪽을 받지 못하면 앞의 자료를 그대로 둔다.

### 오래 걸리는 숲길 시설

`krmount_trail_facilities`는 200행씩 수백 번을 불러야 한다. 한 번에 다 받으면 몇 시간이 걸리고, 공용 Dagster는 forest의 실행을 하나씩만 돌린다. 그래서 이렇게 나눈다.

- 원천이 06:22쯤 자료를 새로 만든다. 그 전에 받은 쪽은 이어 쓸 수 없어 07:10에 시작한다.
- 한 실행은 한 시간까지다. 다 못 받으면 받은 쪽을 남기고 `RUN_DEADLINE_EXCEEDED`로 끝난다. 6시간 뒤 `forest_collection_rerun`이 남은 쪽부터 받는다. 네 번까지다.
- 그 사이에 매시간 도는 산사태 예보가 돈다. 한 번 밀려도 두 시간을 넘지 않는다.

### 원천이 번호를 겹쳐 쓸 때

목록 API에서 번호가 겹치면 쪽이 밀려 다른 행이 빠진 것일 수 있어 처음부터 다시 받는다. 이때 쪽 크기를 바꾼다. 늘 같은 자리에서
밀린 것이면 겹치는 번호가 달라지기 때문이다. 다시 받아도 똑같이 겹치면 원천이 겹쳐 쓰는 것이다. 내용이 같으면 하나로 합치고, 다르면 번호에 꼬리표를
붙여 모두 저장한다. 수는 실행 기록의 `repeated_same`과 `repeated_different`에 남는다.

산 정보(15158978)는 쪽을 넘기는 동안 순서를 지키지 않는다. 100행씩 받으면 받을 때마다 다른 행이 겹치고 빠졌다. 그래서 API가 허용하는 가장 큰 1,000행씩 받는다.

## 키와 일정

- 키가 필요한 것은 `…/openapi.do` 자료뿐이다. `DATA_GO_KR_SERVICE_KEY` 하나를 쓰고, 자료마다 활용 승인이 있어야 한다. 나머지는 키 없는 파일이다.
- 일정은 모두 정지 상태로 등록한다. 작업을 한 번 끝까지 받아 본 뒤 켠다([켜는 방법](../runbooks/deployment.md#보강-자료-켜기)).
- 재시도 센서 `forest_infra_retry_…`는 두지 않는다. 월 1회 자료라 실행 프로세스가 죽으면 운영자가 다시 실행하고, 날마다 받는 통제는 다음 날 메운다. 죽은 실행은 다른 작업처럼
  `RUN_WORKER_LOST` 실패로 운영 화면에 나온다. 제공기관 장애로 실패한 수집은 `forest_collection_rerun`이 다시 실행한다.
- 오래된 자료의 경보는 기존 자료와 같은 지표를 본다. 한 번도 성공하지 않은 자료는 지표가 없어 울리지 않는다. 한 번 받은 뒤에는 일정이 꺼져 있어도 울린다.

## 이용 조건

경관자원 15107949는 공공누리 제1유형(출처표시)이고 나머지는 "이용허락범위 제한 없음"이다. 출처는 모든 자료의 `attribution`으로 낸다.
