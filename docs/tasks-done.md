# 완료한 할 일

새것부터 적는다. 규칙은 [tasks-rule.md](tasks-rule.md)에 있다.

## 2026-12-26 — 공용 버전

- [x] **FOREST-COMMON-116** — 공용 UI 1.14.0과 Python 1.16.0을 쓴다. API 계약을 규약(M8)과 대조해 맞췄다.

## 2026-12-25 — 공용 버전

- [x] **FOREST-DEPLOY-MODES** — 운영 서버에서 이미지를 만들던 배포 모드를 지웠다. `deploy-prod.sh`는 소스만 옮긴다.
- [x] **FOREST-COMMON-UX-PALETTE** — 두 화면의 규칙 검사를 `consumer_adoption.py` 한 번으로 합쳤다.
- [x] **FOREST-COMMON-115** — 공용 UI 1.13.1과 Python 1.15.0을 쓴다. 공개 지도의 배치는 공용 틀이고, 장소 상세를 아래로 밀어 닫는다.

## 2026-12-25 — 같은 휴양림

- [x] **FOREST-STANDARD-TWICE** — 휴양림표준데이터 안에 같은 휴양림의 기록이 둘 있으면 기준일이 새로운 것 하나만 보인다. 두 번호 모두 열린다.

## 2026-12-24 — 숲·산 이전

- [x] **FOREST-SAME-PLACE-PAIRS** — 휴양림 자료와 수목원 자료에 함께 있는 곳은 하나로 보인다. 대표는 휴양림표준데이터의 것이고 두 번호 모두 열린다.
- [x] **FOREST-SCHEDULES** — 수집 15개의 일정과 재시도, 재실행 센서를 모두 켰다. 산사태 예보만 자주 받고 나머지는 월 1회다.
- [x] **FOREST-MIGRATE-1** — 남은 자료를 받고 Map의 번호, 추천 명단, 관광사진을 이어받았다.
- [x] **FOREST-MIGRATE-2** — 산사태 예보를 Map 대신 forest가 받는다. 일정을 켰고 5~10월에는 한 시간, 나머지 달에는 네 시간마다 받는다.
- [x] **FOREST-MIGRATE-3** — PinVi가 검색, 상세, 지도, 추천, 저장된 여행을 forest에서 읽는다. Map에서 지우는 일은 FOREST-MIGRATE-4에 남았다.

## 2026-12-23 — 공용 기준에 맞춘 버전

- [x] **FOREST-DAGSTER-HOST** — Dagster를 공용 호스트와 같은 1.13.35로 올렸다. 스키마 시험에서 버전 확인을 넘기던 부분을 지웠다.
- [x] **FOREST-MINIMATCH** — 두 화면의 eslint를 10.17.0으로 올려 `minimatch` 11을 쓴다.

## 2026-12-23 — 숲·산 수집기와 공개 지도

- [x] **FOREST-PUBLIC-MAP** — 공개 지도를 띄웠다. 새 자료 7종을 처음 받았고(1,264곳), 그 자료의 Map 번호를 모두 이어받았다. 실제 주소에서
  PC와 휴대폰 화면, 배경 지도, 콘솔 오류 0건을 확인했다.
- [x] **FOREST-PLACE-RENAME** — 이름이 바뀐 장소를 찾아 보여 주고, 확인한 것의 옛 번호를 새 장소로 옮기는 명령을 만들었다.
- [x] **FOREST-LANDSLIDE-LIVE** — FOREST-MIGRATE-2로 합쳤다. 주기와 켜는 것은 소유자가 정했고, 이 자료만의 경보 기준을 넣었다. 실제 API의 확인은 그 항목에서 한다.
- [x] **FOREST-PINVI-DIRECT** — forest 쪽 장소 조회, 번호 이어받기, 추천 명단과 사진을 만들었다. PinVi의 전환은 FOREST-MIGRATE-3으로 합쳤다.
- [x] **FOREST-MAP-REMOVAL** — FOREST-MIGRATE-1(등산로 번호 이어받기)과 FOREST-MIGRATE-4(지우기)로 나눴다.
- [x] **FOREST-MANAGER-NAMES** — FOREST-PUBLIC-MAP으로 합쳤다. 늘어나는 일정과 센서를 받는 Manager 변경의 설치는 그 항목에서 확인한다.
- [x] **FOREST-SOURCES-MIGRATION** — 수목원, 산림복지, 국립공원 시설·탐방로·경계, 산림청 등산로·둘레길, 산사태 수집기를 만들었다. 코스를 잇는 계산과 겹침 규칙을 함께 옮겼다.

## 2026-12-23 — 첫 배포와 첫 수집

- [x] **FOREST-N150-DEPLOY** — 첫 배포, 공개 주소 연결, Manager 등록, 공용 Dagster 연결, 첫 수집을 마쳤다. 일정은 모두 정지 상태다.
- [x] **FOREST-TRAIL-SOURCES** — 배포한 서버에서 숲길 지점 두 자료를 한 실행에 끝까지 받았다. 월간 일정은 FOREST-SCHEDULES에서 켠다.

## 2026-12-22 — 숲·산 이전 순서 변경

- [x] **FOREST-MAP-EXPORT** — 취소. 소유자가 순서를 공개 지도, PinVi 직결, Map 삭제로 정했다. Map이 forest에서 받는 단계는 만들지 않는다.

## 2026-12-22 — 공용 등록부 이름

- [x] **FOREST-COMMON-CONSUMER** — kor-travel-common이 forest를 소비자로 등록했다(UI 1.8.0). 채택 검사와 메뉴 색이 forest 이름을 쓴다.

## 2026-12-22 — 원본 서비스의 기록 삭제

- [x] **FOREST-HISTORY-PURGE** — 원본 서비스에서 복사해 온 작업 기록, 완료 목록, 보고서, 리뷰, 조사, 한 줄 안내 문서를 지웠다(소유자 승인). 기록 규칙 검사 하나를 잠시 끄고 지운 뒤 다시 켰다.

## 2026-12-22 — 교통·유가 기능 제거와 할 일 정리

원본 서비스에서 복사해 온 할 일은 모두 닫았다. 지운 기능의 일과 원본의 운영 확인 75건은 취소했다. 내용은 원본 저장소의 `docs/tasks.md`에 있다.

- [x] **FOREST-TRANSPORT-REMOVAL** — 항공편·공항, 철도, 버스·여객선·항만, 휴게소, 고속도로, 유가와 공개 유가 웹을 코드, 표, 화면, 시험, 문서까지 지웠다.
- [x] **FOREST-DOCS-CLEANUP** — 교통 전용 문서를 지우고 구조, 결정, 런북, 화면 기준을 숲·산 서비스로 다시 썼다.
- [x] **FOREST-LEGACY-DAGSTER** — 전용 Dagster 서비스 네 개와 그 이미지·설정·환경 변수를 지웠다. 쓰지 않는 배포 mode는 FOREST-DEPLOY-MODES로 남겼다.
- [x] **FOREST-KRMOUNT-RETRY** — `python-krmount-api` v0.2.0을 쓴다. 이어받기, 현재 파일 조회, 오류의 응답 코드와 `Retry-After`를 라이브러리에 맡겼다.
- [x] **FIELD-COMPLETENESS-20261202** — 채움률 검사는 숲·산 세 데이터셋에 적용돼 있다. 원본의 운영 확인은 forest와 관계없다([수집](architecture/collection.md#필드-채움률-검사)).
- [x] **SCHEMA-DRIFT-ALERT-ROUTING-20261202** — 취소. 원본의 경보 전달 경로 이야기다. forest의 갱신 경보는 FOREST-ALERTS에서 정한다.
- [x] **OPS-SMALL** — 취소. 여객선 설정은 지웠다. 이미지 크기와 빌드 시간은 정리 PR에서 다시 쟀다. 백업 한도는 첫 배포 뒤 실제 크기로 본다.
