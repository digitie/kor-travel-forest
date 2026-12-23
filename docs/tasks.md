# tasks.md — kor-travel-forest 백로그

진행 중이거나 할 일만 둔다. 한 항목은 `ID / 우선순위 / 담당`과 1~3줄이다. 끝나거나 취소한 것은 [tasks-done.md](tasks-done.md)로 옮긴다
([작성 규칙](tasks-rule.md)). 순서와 근거는 [숲·산 데이터 이전 계획](plans/forest-data-migration.md)에 있다.

## 배포와 수집

- [ ] **FOREST-TRUST-PROXY / P2 / Forest** — 앞단 설정을 확인한 뒤 [로그인 제한 설정](runbooks/deployment.md#로그인-제한을-주소별로-바꾸기)을 정한다. 다른 배포와 섞지 않는다.
- [ ] **FOREST-SCRIPT-PAGE / P3 / Forest** — HTTP 200으로 `<script>`만 오는 응답도 일시 오류로 다룰지 정한다. 지금은 `<html>`이나 `<!doctype html>`로 시작하는
  본문만 다시 받고, 나머지는 원천 형식 변경으로 멈춘다. 실제로 온 응답을 보고 정한다.
- [ ] **FOREST-COURSE-SOURCES / P3 / Forest** — 산림청의 다른 등산로와 숲길 자료(`3034022`, `3034163`, `15113562`, `15110618`, `15112801`)를 더할지 정한다. 지금 자료에 없는
  거리, 걸리는 시간, 난이도가 있을 수 있다. 둘레길은 원천 파일에서 이름이 깨져 있어 숲길 API(`15002725`)로 바꿀지 함께 본다. Map의 `T-HIKE-SOURCES`를 옮긴 것이다.
- [ ] **FOREST-SCHEDULES / P1 / Forest** — 수집 일정 세 개와 재실행 센서를 함께 켠다. 방법은 [배포 런북](runbooks/deployment.md#수집-일정-켜기)에 있다.
- [ ] **FOREST-ALERTS / P1 / Forest·Manager** — 45일 넘게 갱신되지 않은 데이터셋을 알리는 규칙은 만들었다. 지표 토큰을 넣고 Manager #777을 설치해 첫 정기 수집(2027-01-04) 전에 켠다.

## Map과 PinVi

단계마다의 시작 조건, 확인, 되돌리는 법은 [이관 실행 계획](plans/forest-data-migration.md#이관-실행-계획)에 있다.

- [ ] **FOREST-MIGRATE-1 / P1 / Forest** — 서비스 토큰을 넣어 배포하고, 남은 자료 네 가지를 받아 Map 번호를 [이어받는다](runbooks/deployment.md#장소-번호).
  이어서 [추천 명단과 사진](runbooks/deployment.md#추천-명단과-사진)을 넣는다. 끝나기 전에는 Map에서 지우지 않는다.
- [ ] **FOREST-MIGRATE-2 / P1 / Forest·Map** — 산사태 예보를 [옮긴다](plans/forest-data-migration.md#산사태-예보를-옮기는-순서). 소유자가 승인했다. 실제 API의 건수와 형식은
  2026-12-23에 확인했다. 첫 수집에 성공하면 경보가 나이를 재기 시작하므로 같은 날 일정을 켠다.
- [ ] **FOREST-MIGRATE-3 / P1 / Forest·PinVi** — PinVi가 상세, 지도, 검색, 추천, 저장된 여행을 [직접 읽는다](design/2026-12-22-forest-public-map.md#4-pinvi가-직접-읽기).
- [ ] **FOREST-MIGRATE-4 / P2 / Map** — 배포 뒤 1시간을 보고 [조건](design/2026-12-22-forest-public-map.md#5-map에서-지워도-되는-조건)을 확인한 다음 수집기, 화면, 문서와 자료를 지운다. 되돌릴 수 없다.
- [ ] **FOREST-LANDSLIDE-SHIFT / P3 / Forest** — 산사태 예보를 받는 도중 원천에서 행이 지워지면 쪽이 밀려 한 건이 빠질 수 있다. 다음 수집에서 돌아온다. 막을지 정한다.
- [ ] **FOREST-SAME-PLACE-PAIRS / P3 / Forest** — 휴양림 자료와 수목원 자료에 함께 있는 약 112곳을 하나로 보일지 정한다. 지금은 Map에서처럼 둘 다 나온다.
- [ ] **FOREST-MAP-TWIN-FEES / P3 / PinVi** — 저장된 여행에서 Map 쪽 번호로 연 상세에도 forest의 이용료와 숙박 정보를 붙일지 정한다.
- [ ] **FOREST-COMMON-UX-PALETTE / P3 / Common·Forest** — `consumer_adoption.py`에 색 파일을 지정하는 옵션을 더한다. common #308과 #310이 병합된 뒤에 한다. 그 뒤
  `common-adoption.yml`이 `ux_lint.py`를 직접 부르는 단계를 지운다.
- [ ] **FOREST-COMMON-MAP-PARTS / P3 / Common·Forest** — 공개 지도의 부품 가운데 [후보](design/2026-12-22-forest-public-map.md#공용으로-올릴-후보)를 common에 올릴지 정한다.

## 저장소 정리

- [ ] **FOREST-DEPLOY-MODES / P3 / Forest** — `deploy-prod.sh`의 쓰지 않는 `DEPLOY_MODE=deploy`와 `prepare-shared-dagster-cutover` 경로를 지운다.
- [ ] **FOREST-API-LISTEN / P3 / Forest·Manager** — 백엔드가 듣는 주소를 다시 정한다. Manager의 등록 정보와 함께 바꾼다.
- [ ] **FOREST-DAGSTER-HOST / P3 / Forest·Manager** — 공용 Dagster 호스트를 1.13.35로 올릴 때 forest도 함께 올리고, `test_ops_rest.py`에서 버전 확인을 넘기는 부분을 지운다.
- [ ] **FOREST-MINIMATCH / P3 / Common·Forest** — `minimatch` 보안 수정은 common의 eslint 기준을 올린 뒤 맞춘다. 개발 도구에서만 쓴다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P3 / Forest** — 백엔드 응답의 보안 헤더(HSTS 등)를 PinVi와 비교해 빠진 것이 있는지 본다.
