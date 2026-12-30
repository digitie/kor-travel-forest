# tasks.md — kor-travel-forest 백로그

진행 중이거나 할 일만 둔다. 한 항목은 `ID / 우선순위 / 담당`과 1~3줄이다. 끝나거나 취소한 것은 [tasks-done.md](tasks-done.md)로 옮긴다
([작성 규칙](tasks-rule.md)). 순서와 근거는 [숲·산 데이터 이전 계획](plans/forest-data-migration.md)에 있다.

## 배포와 수집

- [ ] **FOREST-TRUST-PROXY / P2 / Forest** — 앞단 설정을 확인한 뒤 [로그인 제한 설정](runbooks/deployment.md#로그인-제한을-주소별로-바꾸기)을 정한다. 다른 배포와 섞지 않는다.
- [ ] **FOREST-SCRIPT-PAGE / P3 / Forest** — HTTP 200으로 `<script>`만 오는 응답도 일시 오류로 다룰지 정한다. 지금은 `<html>`이나 `<!doctype html>`로 시작하는
  본문만 다시 받고, 나머지는 원천 형식 변경으로 멈춘다. 실제로 온 응답을 보고 정한다.
- [ ] **FOREST-COURSE-SOURCES / P3 / Forest** — 산림청의 다른 등산로와 숲길 자료(`3034022`, `3034163`, `15113562`, `15110618`, `15112801`)를 더할지 정한다. 지금 자료에 없는
  거리, 걸리는 시간, 난이도가 있을 수 있다. 둘레길은 원천 파일에서 이름이 깨져 있어 숲길 API(`15002725`)로 바꿀지 함께 본다. Map의 `T-HIKE-SOURCES`를 옮긴 것이다.
- [ ] **FOREST-ALERTS / P1 / Forest·Manager** — 45일 넘게 갱신되지 않은 데이터셋을 알리는 규칙은 만들었다. 지표 토큰을 넣고 Manager #777을 설치해 첫 정기 수집(2027-01-04) 전에 켠다.

## Map과 PinVi

단계마다의 시작 조건, 확인, 되돌리는 법은 [이관 실행 계획](plans/forest-data-migration.md#이관-실행-계획)에 있다.

- [ ] **FOREST-MIGRATE-4 / P2 / Map** — 배포 뒤 1시간을 보고 [조건](design/2026-12-22-forest-public-map.md#5-map에서-지워도-되는-조건)을 확인한 다음 수집기, 화면, 문서와 자료를 지운다. 되돌릴 수 없다.
- [ ] **FOREST-LANDSLIDE-SHIFT / P3 / Forest** — 산사태 예보를 받는 도중 원천에서 행이 지워지면 쪽이 밀려 한 건이 빠질 수 있다. 다음 수집에서 돌아온다. 막을지 정한다.
- [ ] **FOREST-SAVED-SITE-NUMBERS / P3 / PinVi** — 저장된 여행이 수목원 자료의 번호를 가리킬 때 지도와 추천에서 대표 휴양림과 같은 곳으로 알아보게 한다. 번호로 읽은 응답의
  `attributes.duplicate_of.place_id`가 대표의 번호다. 저장된 번호는 바꾸지 않는다. 검색 결과를 합쳐 순위를 매길 때
  `attributes.also_listed`의 이름도 보게 한다. 지금은 수목원 자료에만 적힌 이름으로 찾으면 대표가 뒤로 밀릴 수 있다. PinVi의 다음 PR에서 한다.
- [ ] **FOREST-MAP-TWIN-FEES / P3 / PinVi** — 저장된 여행에서 Map 쪽 번호로 연 상세에도 forest의 이용료와 숙박 정보를 붙일지 정한다.
- [ ] **FOREST-COMMON-MAP-PARTS / P3 / Common·Forest** — 공개 지도의 부품 가운데 [후보](design/2026-12-22-forest-public-map.md#공용으로-올릴-후보)를 common에 올릴지 정한다.

## 저장소 정리

- [ ] **FOREST-COMMON-118 / P2 / Forest** — Common #371 채택 뒤 휴대폰에서 상세를 밀다가 다른 장소를 고르면 새 상세가 그대로 열려 있는지 확인한다.
- [ ] **FOREST-COMMON-117 / P2 / Forest** — 공용 UI 1.15.1과 Python 1.17.0을 쓴다. 공개 지도 상세의 닫기에 글자를 함께 적는다.
- [ ] **FOREST-HEALTH-LIVENESS / P3 / Manager** — Manager의 forest 준비 확인을 `/readyz`로 옮긴다. forest 쪽은 끝났고, forest가 배포된 뒤에 한다.
- [ ] **FOREST-OLD-NAMES / P3 / Forest** — 옛 관리 헤더 `X-Forest-Admin-…`를 1.16이 두 화면과 백엔드에 배포된 뒤 뺀다. 옛 query `bbox`, `latitude`, `longitude`는 쓰는 곳이 없어진 뒤 뺀다.
- [ ] **FOREST-API-LISTEN / P3 / Forest·Manager** — 백엔드가 듣는 주소를 다시 정한다. Manager의 등록 정보와 함께 바꾼다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P3 / Forest** — 백엔드 응답의 보안 헤더(HSTS 등)를 PinVi와 비교해 빠진 것이 있는지 본다.
