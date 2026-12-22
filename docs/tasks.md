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
- [ ] **FOREST-SOURCES-MIGRATION / P1 / Forest·Map** — 다음 수집기를 만든다. 순서는 수목원, 산림복지, 국립공원, 산사태, 등산로·둘레길이다. 코스 계산과
  중복 규칙도 함께 가져온다. 자연휴양림과 숲길은 끝났다.
- [ ] **FOREST-SCRIPT-PAGE / P3 / Forest** — HTTP 200으로 `<script>`만 오는 응답도 일시 오류로 다룰지 정한다. 지금은 `<html>`이나 `<!doctype html>`로 시작하는
  본문만 다시 받고, 나머지는 원천 형식 변경으로 멈춘다. 실제로 온 응답을 보고 정한다.
- [ ] **FOREST-ALERTS / P2 / Forest·Manager** — 일정을 켤 때 데이터셋이 45일 넘게 갱신되지 않으면 알리는 경보를 더한다. 지금은 일정이 정지라 넣지 않았다.

## Map과 PinVi

- [ ] **FOREST-MAP-EXPORT / P2 / Forest·Map** — Map이 forest의 내보내기로 받게 한다. `feature_id`가 그대로인지 전부 비교한 뒤 Map의 직접 수집을 끄고 forest 일정을 켠다.
- [ ] **FOREST-PINVI-DIRECT / P2 / Forest·PinVi** — 상세부터 직접 읽고, 새 결정 기록 뒤 지도와 검색도 직접 읽는다. 저장된 여행 장소의 id 연결이 먼저다.
- [ ] **FOREST-PUBLIC-MAP / P2 / Forest** — 숲·산 공개 지도를 새로 만든다. 포트 12407·12408과 `fr`, `fr-api`를 쓴다. 다시 쓸 수 있는 옛 코드는
  [계획](plans/forest-data-migration.md#다시-쓸-수-있는-코드)에 적었다.
- [ ] **FOREST-MAP-REMOVAL / P3 / Map** — PinVi 직결이 안정된 뒤 Map에서 숲·산 항목과 그 문서를 지운다.

## 저장소 정리

- [ ] **FOREST-DEPLOY-MODES / P3 / Forest** — `deploy-prod.sh`의 쓰지 않는 `DEPLOY_MODE=deploy`와 `prepare-shared-dagster-cutover` 경로를 지운다.
- [ ] **FOREST-API-LISTEN / P3 / Forest·Manager** — 백엔드가 듣는 주소를 다시 정한다. Manager의 등록 정보와 함께 바꾼다.
- [ ] **FOREST-MINIMATCH / P3 / Common·Forest** — `minimatch` 보안 수정은 common의 eslint 기준을 올린 뒤 맞춘다. 개발 도구에서만 쓴다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P3 / Forest** — 백엔드 응답의 보안 헤더(HSTS 등)를 PinVi와 비교해 빠진 것이 있는지 본다.
