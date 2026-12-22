# [향후] 숲·산 데이터 이전과 교통 데이터 정리 계획

- **작성일**: 2026-12-22
- **상태**: 계획. 구현하지 않았다.
- **목표**: kor-travel-forest가 숲·산 데이터의 원천이 된다. Map에서 수집을 옮겨 오고, transport에서 복사해 온 교통 데이터는 지운다. 마지막에는 Map에서 숲·산 항목을 지우고 PinVi가 forest를 직접 읽는다.
- **기준 코드**: Map `d2e269f3e`, PinVi `a8b78799`, forest는 transport `bc721730` 복사본

## 전체 순서

| 단계 | 내용 | 끝났다고 보는 기준 |
|---|---|---|
| 0 | 가져오기(#1)와 정리 PR 병합 | 주차·EV가 없고 CI가 통과한다 |
| 1 | 숲·산 수집을 forest에 만든다 | Map과 같은 데이터가 forest에 쌓인다 |
| 2 | 교통 데이터를 지운다 | 교통 제공자를 하나도 부르지 않는다 |
| 3 | n150에 배포한다 | 운영에서 일정 기간 안정적으로 수집한다 |
| 4 | Map이 직접 수집을 멈추고 forest에서 받는다 | Map의 숲·산 개수와 내용이 전과 같다 |
| 5 | PinVi가 forest를 직접 읽는다 | 화면이 전과 같고, 저장된 여행이 깨지지 않는다 |
| 6 | Map에서 숲·산 항목을 지운다 | Map에 관련 수집·데이터·화면이 없다 |

1을 2보다 먼저 한다. 복사해 온 수집 틀(재시도, 원장, 백업, 내보내기)을 숲·산 수집기가 이어받아야 하므로, 쓰는 것을 확인한 뒤에 나머지를 지운다. 3은 1의 첫 수집기가 동작한 뒤부터 할 수 있다. 다만 교통 수집은 끄고 배포한다. 켜 두면 transport와 같은 제공자를 두 곳에서 부르게 된다.

## 1. 옮겨 올 데이터

Map에서 확인한 목록이다. 시작할 때 Map의 등록부와 다시 대조한다.

| Map 데이터셋 | 내용 | 제공자 라이브러리 | 옮길지 |
|---|---|---|---|
| `krforest_recreation_forests` | 자연휴양림 | `python-krforest-api`, 원천 호출은 `python-datagokr-api` | 옮김 |
| `krforest_arboretums` | 수목원 | `python-krforest-api` | 옮김 |
| `krforest_welfare` | 산림복지진흥원 소속 기관 | `python-krforest-api` | 옮김 |
| `krforest_mountain_trails` | 산림청 등산로 | `python-krforest-api` | 옮김 |
| `krforest_dulle_trails` | 산림청 둘레길 | `python-krforest-api` | 옮김 |
| `krforest_landslide_forecast_issues` | 산사태 예보 발령·해제 | `python-krforest-api` | 옮김 |
| `krmount_points`, `krmount_courses` | 숲길 지점과 GPX 코스(100대 명산 포함) | `python-krmount-api` | 옮김 |
| `knps_trails` | 국립공원 탐방로 | `python-knps-api` | 옮김 |
| `knps_protected_areas` | 국립공원 23곳과 보호지역 경계 | `python-knps-api` | 옮김. 아래 주의 |
| `knps_visitor_centers`, `knps_shelters`, `knps_campgrounds`, `knps_restrooms` | 탐방안내소, 대피소, 야영장, 화장실 | `python-knps-api` | 옮김 |
| `knps_cultural_resources` | 국립공원 문화자원 | `python-knps-api` | 옮기지 않음. Map에 둔다 |
| `knps_geosites` | 지질명소 | `python-knps-api` | 옮김 |
| `knps_park_boundaries`, `knps_linear_facilities`, `knps_hazard_zones` | 공원 경계 버퍼, 선형 시설, 위험 지역 | `python-knps-api` | 옮기지 않음. Map도 싣지 않는다 |

**숲·산처럼 보이지만 옮기지 않는 것**
- 산악 기상과 산불 위험 예보: Map ADR-105에 따라 kor-travel-weather가 맡는다. forest는 다시 만들지 않는다.
- 관광공사의 숲·수목원 분류, 고캠핑, 두루누비, 국가유산: 다른 원천이고 숲·산이 일부일 뿐이라 Map에 남긴다.
- 인허가 숙박 데이터 속 자연휴양림: 원천이 다르다. Map의 중복 정리에는 계속 쓰인다.

**옮길 때 함께 가져올 것**

수집 코드만 옮기면 결과가 달라진다. Map이 쌓아 온 다음 처리도 필요하다.
- 구간을 코스로 잇는 계산(`core/route_course.py`). 산림청과 국립공원 원천은 코스가 아니라 구간 단위로 준다.
- 국립공원 안 탐방로가 산림청 등산로와 겹칠 때 국립공원 쪽을 고르는 규칙
- 이름 번역(`knps_name_translations.py`), 경계 도형 보정, 원천에서 사라진 항목을 정리하는 규칙
- 100대 명산에 속한다는 표시. 묶음 자체는 5단계까지 Map이 관리한다.

## 2. 지울 교통 데이터

| 데이터 | 제공자 | 지울 때 확인할 것 |
|---|---|---|
| 항공편·공항 | `python-krairport-api` | 정리 PR이 주차를 지울 때 남긴 `airports` 표 |
| 일반철도·도시철도 | `python-kric-api`, `python-datagokr-api` | 역 정보와 시간표 내보내기 |
| 고속도로 소통·돌발 | `python-krex-api`, `python-krits-api` | 분할 표와 통계, 활성 돌발 내보내기 |
| 휴게소 | `python-krex-api` | 음식·유가 연결 |
| 유가 | `python-opinet-api` | 가장 크다. 공개 웹앱이 이 데이터를 쓴다 |
| 버스·여객선·항만 | `python-vadahub-api` 등 | GDAL을 쓰는 곳이 여기뿐인지 |

- 어느 데이터든 수집, API, 내보내기, 표, 관리 화면, 시험, 경보, 문서를 한 묶음으로 지운다. 데이터 하나에 PR 하나로 나눈다.
- **유가는 마지막에 지운다.** 정리 PR에서 이름을 forest로 바꾼 공개 웹앱이 유가 화면이기 때문이다. 산림 지도와 상세 화면을 먼저 만들어 바꾼 뒤 지운다.
- GDAL은 등산로 GPX와 경계 도형에 필요할 수 있다. 숲·산 수집기가 쓰는지 확인하기 전에는 지우지 않는다. Playwright도 유가 외에 쓰는 곳을 확인한다.
- 남기는 것: 로그인과 역할, 설정과 암호화, 운영 콘솔과 원장, 백업과 복원, 내보내기 틀, Dagster 재시도와 정체 감시, 공휴일, 역주소. 숲·산도 쓰는 공통 기능이다.
- transport에서 복사해 온 `docs/tasks.md`에는 forest와 관계없는 운영 할 일이 많다. 이 단계에서 정리해 forest의 할 일만 남긴다. 다른 문서는 아래 "문서도 코드와 함께 정리"를 따른다.

## 문서도 코드와 함께 정리

소유자 지시(2026-12-22)다. 코드를 지우거나 옮기는 PR에서 그 기능의 문서도 같이 지우거나 옮긴다. 문서만 나중에 따로 하지 않는다.

**forest에서 지울 문서**

복사해 온 문서는 401개, 약 5.3MB다. 대부분 transport의 작업 이력과 교통 기능 설명이라 forest에서는 사실과 다르다.

| 종류 | 예 | 지울 때 |
|---|---|---|
| 작업 이력 | `docs/journal.md`(853KB), `docs/resume.md`(355KB), `docs/tasks-done.md`(139KB), `docs/journal.d/`, 인계 문서 | 단계 2를 시작할 때 한 번에 |
| 조사·리뷰·감사 기록 | `docs/reports/`(96개), `docs/reviews/`(46개), `docs/audits/` | 위와 함께. 지금도 쓰는 공통 기능의 근거는 먼저 가려낸다 |
| 교통 기능 문서 | `docs/fuel-*.md`, `docs/map-*-export.md`, `docs/service-*-detail.md`, KRIC·돌발·주차 관련 문서 | 해당 데이터를 지우는 PR에서 |
| 교통 관련 결정 기록 | `docs/adr/004`, `015`, `019`, `020` 등 | 해당 데이터를 지우는 PR에서 |
| odroid 운영 문서 | `docs/adr/014`, 배포·포트 안내 | n150에 맞춰 고친다. 지우지 않는다 |

- 이력은 지워도 잃지 않는다. 원본이 transport 저장소와 forest의 가져오기 커밋에 그대로 있다. README에 출처(`bc721730`) 한 줄을 남긴다.
- 지우기 전에 코드와 시험이 읽는 문서인지 찾는다. `docs/runbooks/deployment.md`, `docs/architecture/shared-db-dagster.md`, `docs/openapi.json` 등은 시험이 직접 읽는다.
- 남기는 결정 기록의 번호는 바꾸지 않는다. 지운 번호는 목록에 "transport 전용이라 가져오지 않음"으로 적어 다시 쓰지 않는다.
- 이름만 바뀐 문장도 고친다. 예를 들어 "저장소 이름을 forest로 변경"이라고 적힌 결정 기록은 원래 airport에서 transport로 바꾼 기록이다.
- `README.md`, `AGENTS.md`, `SKILL.md`, `docs/project-brief.md`는 숲·산 서비스 설명으로 새로 쓴다.

**Map에서 가져와 forest에 더할 문서**

| Map 문서 | forest에서 |
|---|---|
| `docs/etl/forest-feature-etl.md` | 산림청 수집 설명 |
| `docs/etl/hiking-course-etl.md` | 등산로·둘레길·숲길 코스 계산 |
| `docs/etl/knps-feature-etl.md` | 국립공원 수집 설명 |
| `docs/runbooks/knps-shelters-reimport.md`, `docs/execplan/knps-shelters-source-gap.md` | 대피소 다시 받기와 원천 누락 |
| `docs/etl/upstream-quota.md`, `docs/architecture/provider-contract.md` 안의 산림청·국립공원 부분 | 호출 한도, 제공자 계약 |
| 관련 결정 기록(산사태 알림, 경계 도형, 중복 규칙 등) | 결정은 새 번호로 옮기고 원래 번호를 적는다 |

- 그대로 복사하지 않는다. Map의 표와 화면을 설명한 부분은 빼고 forest 구조에 맞게 고친다.
- 옮긴 문서에는 원본 경로와 커밋을 적는다. Map 쪽 문서는 전환이 끝난 뒤 Map PR에서 지운다. 그전까지는 Map이 정본이다.

## 3. n150 배포

포트, DB, 공용 Dagster, 비밀값은 Manager의 등록 계획을 따른다. forest 쪽 할 일은 다음과 같다.
- [ ] compose 기본 포트를 `12400`번대로 바꾼다. API gateway `12401`, 백엔드 `12402`, Valkey `12404`, 관리 웹 `12405`, Dagster 코드 서버 `12406`, 공개 웹 gateway `12407`, 공개 웹 `12408`이다. 지금은 transport의 값이 남아 있다.
- [ ] odroid와 arm64를 전제로 한 배포 스크립트와 문서를 n150(amd64)에 맞춘다.
- [ ] DB 이름과 역할, 상태 확인, 지표 주소를 Manager에 알린다.

## 4. Map이 forest에서 받기

transport와 같은 방식이다. forest가 서비스용 내보내기를 제공하고 Map이 주기적으로 받아 feature로 만든다.
- [ ] forest에 휴양림·수목원, 탐방로, 경계, 산사태 내보내기를 만든다. 원천의 식별자와 개정 번호를 함께 낸다.
- [ ] **Map의 `feature_id`가 바뀌지 않아야 한다.** Map은 제공자, 데이터셋, 원천 식별자로 id를 만든다. forest를 거치더라도 이 셋을 그대로 쓰게 해야 PinVi에 저장된 여행 장소가 유지된다.
- [ ] 같은 기간을 두 경로로 받아 개수, id, 좌표, 도형, 이름을 비교한다. 차이를 설명할 수 있을 때 바꾼다.
- [ ] 바꾼 뒤 Map의 산림청·국립공원 수집 스케줄을 끈다. 호출 한도를 두 배로 쓰지 않게 비교 기간을 짧게 잡는다.

## 5. PinVi가 forest를 직접 읽기

지금 규칙(PinVi ADR-086, Map ADR-135)은 **목록과 위치는 Map, 깊은 상세만 원천에서 직접** 읽는 것이다. 이번 목표는 목록과 위치까지 forest에서 읽는 것이라 이 규칙을 바꾸는 일이다. 그래서 두 저장소에 새 결정 기록이 필요하다.

두 걸음으로 나눈다.
1. **상세만 직접**: 지금 규칙 안에서 바로 할 수 있다. 탐방로 구간, 휴양림 시설, 통제 정보처럼 열어 보는 내용을 forest에서 읽는다.
2. **지도와 검색도 직접**: 새 결정 뒤에 한다. 다음이 먼저 풀려야 한다.

| 풀어야 할 것 | 이유 |
|---|---|
| 저장된 여행 장소 | PinVi의 `trip_day_pois.feature_id`가 Map의 id를 가리킨다. forest id로 옮기거나 두 id를 이어 주는 표가 필요하다 |
| 통합 검색 | 지금은 Map 한 곳을 검색한다. 두 곳의 결과를 합치고 순서를 정해야 한다 |
| 중복 | 같은 휴양림이 관광공사, 인허가, 산림청에 모두 있다. 지금은 Map이 하나로 합친다. Map에서 산림청 것을 지우면 관광공사 것이 대신 나타날 수 있다 |
| "이 장소는 어느 국립공원 안인가" | Map이 국립공원 경계로 계산해 PinVi에 준다. 경계를 forest로 옮기면 이 계산을 누가 할지 정해야 한다 |
| 추천 여행지·100대 명산 | Map의 큐레이션이 산림 장소를 가리킨다 |
| 지도 표시 | PinVi가 두 서버의 표시를 합치고, 한쪽이 멈춰도 나머지는 보여야 한다 |
| 산사태 예보 | 기상 특보와 함께 보인다. forest와 weather 중 어디서 읽을지 정한다 |

## 6. Map에서 지우기

- [ ] 5의 두 번째 걸음이 운영에서 안정된 뒤에 한다. 그 전에 지우면 저장된 장소가 끊긴다.
- [ ] 수집기, 데이터셋 등록, 스케줄, feature, 원천 기록, 관리 화면, 시험을 지운다.
- [ ] Map을 쓰는 다른 곳(concierge, MCP, 큐레이션, 축제·인허가 중복 정리)이 산림 feature를 쓰는지 먼저 찾는다.
- [ ] 지우기 전에 백업하고, 일정 기간은 숨김으로 두어 되돌릴 수 있게 한다.
- [ ] forest로 옮긴 기능의 문서를 Map에서 지운다. 이미 옮겨 간 transport·weather 문서의 점검과 함께 Map의 할 일로 연다.

## 위험

| 위험 | 대책 |
|---|---|
| 이전 중에 장소 id가 바뀐다 | 4단계에서 id를 모두 비교한다. 하나라도 다르면 바꾸지 않는다 |
| 같은 제공자를 두 곳에서 부른다 | 비교 기간을 정하고, 끝나면 한쪽 스케줄을 끈다 |
| 이용 조건과 출처 표시가 빠진다 | 데이터셋마다 이용 조건을 옮겨 적고 화면의 출처를 확인한다 |
| 공통으로 쓰던 코드까지 지운다 | 데이터 하나씩 지우고 매번 전체 시험을 돌린다 |
| 공개 화면이 빈 채로 나간다 | 산림 화면을 만든 뒤 유가를 지운다 |

## 정한 것 (소유자, 2026-12-22)

1. **지질명소**는 forest로 옮긴다. **국립공원 문화자원**은 Map에 둔다.
2. **100대 명산 묶음**은 5단계까지 Map에서 관리한다.
3. **국립공원 경계 계산**은 PinVi가 지도와 검색을 직접 읽기 전까지 Map에 둔다. 그동안 Map은 경계를 forest에서 받는다.
4. **유가 화면**은 공개하지 않는다. transport가 이미 공개하고 있다.
5. **첫 배포**는 숲·산 수집기가 하나 이상 동작한 뒤에 한다. 포트는 `12400-12499`를 쓰고 transport의 끝자리 규칙을 유지한다.
