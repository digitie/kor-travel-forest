# tasks.md — kor-travel-forest 백로그

진행 중이거나 할 일만 둔다. 한 항목은 `ID / 우선순위 / 담당`과 1~3줄이다. 끝나거나 취소한 것은 [tasks-done.md](tasks-done.md)로 옮긴다
([작성 규칙](tasks-rule.md)). 순서와 근거는 [숲·산 데이터 이전 계획](plans/forest-data-migration.md)에 있다.

## 배포와 수집

- [ ] **FOREST-TRUST-PROXY / P2 / Forest** — 앞단 설정을 확인한 뒤 [로그인 제한 설정](runbooks/deployment.md#로그인-제한을-주소별로-바꾸기)을 정한다. 다른 배포와 섞지 않는다.
- [ ] **FOREST-LANDSLIDE-LIVE / P2 / Forest** — 산사태 예보를 한 번 받아 실제 API의 건수와 형식을 확인한다. 수집기는 저장된 원천 행으로만 확인했다. **일정을 켜기 전에 소유자
  확인을 받는다.** 하루 약 66번을 부르며, 소유자가 승인한 호출(숲길 지점, 한 달 약 33번)에 들어 있지 않다([호출 수](architecture/forest-sources.md#산사태-예보)).
  켜기 전에 경보 기준도 고친다. 지금은 모든 데이터셋이 45일이라 하루 여섯 번 받는 예보가 멈춰도 오래 모른다.
- [ ] **FOREST-SCRIPT-PAGE / P3 / Forest** — HTTP 200으로 `<script>`만 오는 응답도 일시 오류로 다룰지 정한다. 지금은 `<html>`이나 `<!doctype html>`로 시작하는
  본문만 다시 받고, 나머지는 원천 형식 변경으로 멈춘다. 실제로 온 응답을 보고 정한다.
- [ ] **FOREST-SCHEDULES / P1 / Forest** — 수집 일정 세 개와 재실행 센서를 함께 켠다. 방법은 [배포 런북](runbooks/deployment.md#수집-일정-켜기)에 있다.
- [ ] **FOREST-ALERTS / P1 / Forest·Manager** — 45일 넘게 갱신되지 않은 데이터셋을 알리는 규칙은 만들었다. 지표 토큰을 넣고 Manager #777을 설치해 첫 정기 수집(2027-01-04) 전에 켠다.

## Map과 PinVi

- [ ] **FOREST-PINVI-DIRECT / P2 / Forest·PinVi** — 장소 조회 API와 번호 이어받기는 만들었다. PinVi가 상세, 지도, 검색 순서로 바꾼다([설계](design/2026-12-22-forest-public-map.md#4-pinvi가-직접-읽기)).
- [ ] **FOREST-PUBLIC-MAP / P2 / Forest·Manager** — 숲·산 이전을 배포하고 공개 지도를 띄운다. 코드는 만들었다.
  [배포 순서](runbooks/deployment.md#일정과-센서가-늘어나는-배포)를 따른다. 먼저 필요한 것은 아래 둘이다.
  - [ ] 늘어나는 일정과 센서를 받는 Manager #777을 설치한다.
  - [ ] 공개하는 자료의 첫 수집을 끝내고 Map 번호를 이어받는다.
- [ ] **FOREST-PLACE-RENAME / P2 / Forest** — 이름이 바뀌면 장소 번호가 끊기는 자료(수목원, 산림복지, 대피소, 지질명소, 탐방로)의 새 항목에 옛 번호를 잇는 절차를 만든다.
  PinVi를 연결하기 전에 필요하다.
- [ ] **FOREST-COMMON-UX-PALETTE / P3 / Common·Forest** — `consumer_adoption.py`에 색 파일을 지정하는 옵션을 더한다. common #308과 #310이 병합된 뒤에 한다. 그 뒤
  `common-adoption.yml`이 `ux_lint.py`를 직접 부르는 단계를 지운다.
- [ ] **FOREST-COMMON-MAP-PARTS / P3 / Common·Forest** — 공개 지도의 부품 가운데 [후보](design/2026-12-22-forest-public-map.md#공용으로-올릴-후보)를 common에 올릴지 정한다.
- [ ] **FOREST-MAP-REMOVAL / P3 / Map** — [조건](design/2026-12-22-forest-public-map.md#5-map에서-지워도-되는-조건)을 모두 확인한 뒤 Map에서 숲·산 항목과 그 문서를 지운다.
  - [ ] **그 전에** 산림청 등산로를 수집하고 그 자료의 Map 번호를 이어받는다. 저장된 여행의 등산로 20곳이 여기서 이어진다. 끝나기 전에는 Map에서 지우지 않는다.

## 저장소 정리

- [ ] **FOREST-DEPLOY-MODES / P3 / Forest** — `deploy-prod.sh`의 쓰지 않는 `DEPLOY_MODE=deploy`와 `prepare-shared-dagster-cutover` 경로를 지운다.
- [ ] **FOREST-API-LISTEN / P3 / Forest·Manager** — 백엔드가 듣는 주소를 다시 정한다. Manager의 등록 정보와 함께 바꾼다.
- [ ] **FOREST-DAGSTER-HOST / P3 / Forest·Manager** — 공용 Dagster 호스트를 1.13.35로 올릴 때 forest도 함께 올리고, `test_ops_rest.py`에서 버전 확인을 넘기는 부분을 지운다.
- [ ] **FOREST-MINIMATCH / P3 / Common·Forest** — `minimatch` 보안 수정은 common의 eslint 기준을 올린 뒤 맞춘다. 개발 도구에서만 쓴다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P3 / Forest** — 백엔드 응답의 보안 헤더(HSTS 등)를 PinVi와 비교해 빠진 것이 있는지 본다.
