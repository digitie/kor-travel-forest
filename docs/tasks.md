# tasks.md — kor-travel-forest 백로그

진행 중이거나 할 일만 둔다. 한 항목은 `ID / 우선순위 / 담당`과 1~3줄이다. 끝나거나 취소한 것은 [tasks-done.md](tasks-done.md)로 옮긴다
([작성 규칙](tasks-rule.md)). 순서와 근거는 [숲·산 데이터 이전 계획](plans/forest-data-migration.md)에 있다.

## 배포와 수집

- [ ] **FOREST-N150-DEPLOY / P1 / Forest·Manager** — 첫 배포를 마무리한다. 컨테이너 네 개는 2026-12-23에 떴고 `0001_initial`을 [배포 기록](runbooks/deployment.md#스키마)에 적었다.
  남은 일은 공개 주소 연결, Manager 등록, 공용 Dagster에 싣기, 백업, 첫 수집이다. 순서는 [배포 런북](runbooks/deployment.md#첫-배포)에 있다. 공개 웹은 띄우지 않는다.
- [ ] **FOREST-TRUST-PROXY / P2 / Forest** — 공개 지도(#36)를 배포하며 관리 화면을 다시 만들 때 로그인 제한을 전체 합산에서 클라이언트 주소별로 바꾼다.
  켜고 확인하고 되돌리는 방법은 [배포 런북](runbooks/deployment.md#로그인-제한을-주소별로-바꾸기)에 있다.
- [ ] **FOREST-TRAIL-SOURCES / P1 / Forest** — 배포한 뒤 숲길 지점 두 자료를 한 번씩 끝까지 받은 것을 확인한다. 월간 일정은 Map이 직접 수집을 끈 뒤 켠다. 504가 이어지면 다음 실행이
  실패한 페이지부터 받는다([숲·산 원천 수집](architecture/forest-sources.md)).
- [ ] **FOREST-LANDSLIDE-LIVE / P2 / Forest** — 산사태 예보를 한 번 받아 실제 API의 건수와 형식을 확인한다. 수집기는 저장된 원천 행으로만 확인했다. **일정을 켜기 전에 소유자
  확인을 받는다.** 하루 약 66번을 부르며, 소유자가 승인한 호출(숲길 지점, 한 달 약 33번)에 들어 있지 않다([호출 수](architecture/forest-sources.md#산사태-예보)).
- [ ] **FOREST-SQLITE-PAGE-AGE / P3 / Forest** — SQLite로 돌리면 `test_collection_guarantees.py`의
  `test_finished_subset_is_checked_against_the_source_before_reuse` 3건이 실패한다. `main`(`fcc83ff`)도 같다. 시험이 SQL에서 날짜를 빼는 방식이 SQLite에서 다르게 동작한다.
  PostgreSQL과 CI에서는 통과한다. 시각을 Python에서 계산해 넣게 고친다.
- [ ] **FOREST-SCRIPT-PAGE / P3 / Forest** — HTTP 200으로 `<script>`만 오는 응답도 일시 오류로 다룰지 정한다. 지금은 `<html>`이나 `<!doctype html>`로 시작하는
  본문만 다시 받고, 나머지는 원천 형식 변경으로 멈춘다. 실제로 온 응답을 보고 정한다.
- [ ] **FOREST-MANAGER-NAMES / P1 / Manager** — 숲·산 이전 PR을 배포하기 전에 늘어나는 일정 12개와 센서 12개의 이름을 Manager가 허용하게 한다
  ([런북](runbooks/deployment.md#일정과-센서가-늘어나는-배포)).
- [ ] **FOREST-ALERTS / P2 / Forest·Manager** — 일정을 켤 때 데이터셋이 45일 넘게 갱신되지 않으면 알리는 경보를 더한다. 지금은 일정이 정지라 넣지 않았다.

## Map과 PinVi

- [ ] **FOREST-PINVI-DIRECT / P2 / Forest·PinVi** — 장소 조회 API와 번호 이어받기는 만들었다. PinVi가 상세, 지도, 검색 순서로 바꾼다([설계](design/2026-12-22-forest-public-map.md#4-pinvi가-직접-읽기)).
- [ ] **FOREST-PUBLIC-MAP / P2 / Forest·Manager** — 숲·산 공개 지도를 띄운다. 코드는 만들었다. 첫 배포와 수집이 끝나고 아래 셋이 갖춰지면
  [런북](runbooks/deployment.md#공개-지도)대로 켠다.
  - [ ] 공개 도메인으로 제한한 VWorld 브라우저 키를 소유자가 발급한다.
  - [ ] 앞단 프록시가 `X-Forwarded-For`에 접속한 사람의 주소를 적는지 확인한다.
  - [ ] 위의 `FOREST-MANAGER-NAMES`를 끝낸다.
- [ ] **FOREST-PLACE-RENAME / P2 / Forest** — 이름이 바뀌면 장소 번호가 끊기는 자료(수목원, 산림복지, 대피소, 지질명소, 탐방로)의 새 항목에 옛 번호를 잇는 절차를 만든다.
  PinVi를 연결하기 전에 필요하다.
- [ ] **FOREST-FORESTS-TERMS / P2 / Forest** — 전국휴양림표준데이터의 이용허락범위를 제공기관에 확인한다. 공개 지도를 띄우기 전에 필요하다([이용 조건](architecture/forest-sources.md#이용-조건)).
- [ ] **FOREST-COMMON-UX-PALETTE / P3 / Common·Forest** — `consumer_adoption.py`에 색 파일을 지정하는 옵션을 더한다. common #308과 #310이 병합된 뒤에 한다. 그 뒤
  `common-adoption.yml`이 `ux_lint.py`를 직접 부르는 단계를 지운다.
- [ ] **FOREST-COMMON-MAP-PARTS / P3 / Common·Forest** — 공개 지도의 부품 가운데 [후보](design/2026-12-22-forest-public-map.md#공용으로-올릴-후보)를 common에 올릴지 정한다.
- [ ] **FOREST-MAP-REMOVAL / P3 / Map** — [조건](design/2026-12-22-forest-public-map.md#5-map에서-지워도-되는-조건)을 모두 확인한 뒤 Map에서 숲·산 항목과 그 문서를 지운다.

## 저장소 정리

- [ ] **FOREST-DEPLOY-MODES / P3 / Forest** — `deploy-prod.sh`의 쓰지 않는 `DEPLOY_MODE=deploy`와 `prepare-shared-dagster-cutover` 경로를 지운다.
- [ ] **FOREST-API-LISTEN / P3 / Forest·Manager** — 백엔드가 듣는 주소를 다시 정한다. Manager의 등록 정보와 함께 바꾼다.
- [ ] **FOREST-MINIMATCH / P3 / Common·Forest** — `minimatch` 보안 수정은 common의 eslint 기준을 올린 뒤 맞춘다. 개발 도구에서만 쓴다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P3 / Forest** — 백엔드 응답의 보안 헤더(HSTS 등)를 PinVi와 비교해 빠진 것이 있는지 본다.
