# tasks.md — kor-travel-forest 백로그

진행 중이거나 할 일만 둔다. 한 항목은 `ID / 우선순위 / 담당`과 1~3줄이다. 끝나거나 취소한 것은 [tasks-done.md](tasks-done.md)로 옮긴다
([작성 규칙](tasks-rule.md)). 순서와 근거는 [숲·산 데이터 이전 계획](plans/forest-data-migration.md)에 있다.

## 배포와 수집

- [ ] **FOREST-N150-DEPLOY / P1 / Forest·Manager** — 첫 배포. 포트, 스크립트, amd64 이미지는 준비했다. 선행: 이 저장소의 정리 PR 병합, Manager 등록.
  순서는 [배포 런북](runbooks/deployment.md#첫-배포)에 있다. 공개 웹은 띄우지 않는다. 끝나면 `0001_initial`을 [배포 기록](runbooks/deployment.md#스키마)에 적는다.
- [ ] **FOREST-TRAIL-SOURCES / P1 / Forest** — 배포한 뒤 숲길 지점 두 자료를 한 번씩 끝까지 받은 것을 확인하고 월간 일정을 켠다. 504가 이어지면 다음 실행이
  실패한 페이지부터 받는다([숲·산 원천 수집](architecture/forest-sources.md)).
- [ ] **FOREST-SOURCES-MIGRATION / P1 / Forest·Map** — 다음 수집기를 만든다. 순서는 수목원, 산림복지, 국립공원, 산사태, 등산로·둘레길이다. 코스 계산과
  중복 규칙도 함께 가져온다. 자연휴양림과 숲길은 끝났다.
- [ ] **FOREST-ALERTS / P2 / Forest·Manager** — 일정을 켤 때 데이터셋이 45일 넘게 갱신되지 않으면 알리는 경보를 더한다. 지금은 일정이 정지라 넣지 않았다.

## Map과 PinVi

- [ ] **FOREST-MAP-EXPORT / P2 / Forest·Map** — Map이 forest의 내보내기로 받게 한다. `feature_id`가 그대로인지 전부 비교한 뒤 Map의 직접 수집을 끄고 forest 일정을 켠다.
- [ ] **FOREST-PINVI-DIRECT / P2 / Forest·PinVi** — 상세부터 직접 읽고, 새 결정 기록 뒤 지도와 검색도 직접 읽는다. 저장된 여행 장소의 id 연결이 먼저다.
- [ ] **FOREST-PUBLIC-MAP / P2 / Forest** — 숲·산 공개 지도를 새로 만든다. 포트 12407·12408과 `fr`, `fr-api`를 쓴다. 다시 쓸 수 있는 옛 코드는
  [계획](plans/forest-data-migration.md#다시-쓸-수-있는-코드)에 적었다.
- [ ] **FOREST-MAP-REMOVAL / P3 / Map** — PinVi 직결이 안정된 뒤 Map에서 숲·산 항목과 그 문서를 지운다.

## 저장소 정리

- [ ] **FOREST-HISTORY-PURGE / P2 / 소유자 결정 대기** — `docs/journal.md`, `docs/resume.md`, 옛 `docs/journal.d/` 조각과 이들이 가리키는 보고서는 원본 서비스의
  기록이다. CI가 이 파일들의 삭제를 막으므로 지금은 남겼다. 지우려면 검사를 잠시 끄는 PR이 필요하다. 옛 운영 값의 표시를 바꾸는 일도 같은 검사에 걸려
  이 두 파일과 옛 조각에는 하지 못했다. 다른 문서는 끝났다.
- [ ] **FOREST-COMMON-CONSUMER / P2 / Common** — kor-travel-common의 소비자 목록에 forest를 더하고, 이 저장소의 채택 검사가 `kor-travel-transport` 이름을 쓰는 것을 바꾼다.
- [ ] **FOREST-DEPLOY-MODES / P3 / Forest** — `deploy-prod.sh`의 쓰지 않는 `DEPLOY_MODE=deploy`와 `prepare-shared-dagster-cutover` 경로를 지운다.
- [ ] **FOREST-API-LISTEN / P3 / Forest·Manager** — 백엔드가 듣는 주소를 다시 정한다. Manager의 등록 정보와 함께 바꾼다.
- [ ] **FOREST-MINIMATCH / P3 / Common·Forest** — `minimatch` 보안 수정은 common의 eslint 기준을 올린 뒤 맞춘다. 개발 도구에서만 쓴다.
- [ ] **SECURITY-HEADERS-CHECK-20261117 / P3 / Forest** — 백엔드 응답의 보안 헤더(HSTS 등)를 PinVi와 비교해 빠진 것이 있는지 본다.
