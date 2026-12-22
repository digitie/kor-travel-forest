# 전기차 충전소 공개 지도

Transport #451의 충전소 조회 기능을 공개 웹에 연결한다. Fuel과 같이 기존 API를 사용하는 웹과 읽기 전용 게이트웨이를 별도 Compose 프로젝트로 운영한다.

- https://ev.digitie.mywire.org 는 웹 12310, https://ev-api.digitie.mywire.org 는 API 12309에 연결한다.
- 공개 지도에서 위치·이름·주소와 충전기 구성을 탐색한다. 관측 시각을 표시하며 월간 수집값을 실시간 가용 상태로 단정하지 않는다.
- 게이트웨이는 충전소 조회만 허용한다. 관리자 인증·조작, 서비스 내보내기, 내부 자격은 공개하지 않는다.
- Map용 내보내기는 기존 서비스 인증 경계를 유지한다. Pinvi용 공급은 Forest → Map → Valkey → Map 서비스 API → Pinvi 순서다.
- 지도와 목록, 상세, 좁은 화면, 키보드, 빈 결과·장애, CORS와 비공개 경로 차단을 검증한다. ARM64 이미지는 로컬 WSL에서 빌드해 Odroid에서 검증한다.

## 공개 경계

[Compose](../../docker-compose.ev.yml)의 별도 프로젝트 `kor-travel-forest-ev`는
`ev-api-gateway`와 `ev-web`만 실행한다. Fuel처럼 호스트 네트워크를 사용하므로 두 포트는
선점 여부와 인입 방화벽을 확인한다. 기존 Forest·관리자·Fuel의 Compose 파일과 합치지 않는다.
DB·수집·스케줄·마이그레이션·운영 비밀 파일은 이 구성에 없다.

- 웹은 기존 관리자 웹 Dockerfile로 만들고 실행할 때 `FOREST_UI_MODE=ev`를 지정한다.
  브라우저는 같은 출처의 `/api/public/ev/health`, `/api/public/ev/stations`,
  `/api/public/ev/stations/{station_id}`를 사용한다. BFF의 목적지는 `http://127.0.0.1:12309`로 고정한다.
- [게이트웨이](../../deploy/forest-ev/api-gateway.conf.template)는 `/health`와
  [조회 계약](../design/ev-stations-api.md)의 목록·상세만 기존 12302로 연결한다.
  GET과 HEAD는 GET으로 조회하고 OPTIONS는 허용 출처의 GET·HEAD 사전 요청만 현장에서 처리한다.
  CORS 허용 출처는 공개 웹 하나다. 쿠키·인증·전달 헤더와 요청 본문은 보내지 않고 공개 조회 표지를 새로 붙인다.
  백엔드의 쿠키, CORS 허용값과 내부 처리 시간은 노출하지 않는다. 게이트웨이 접근 로그에는 검색어·좌표·ID를 기록하지 않는다.
- 질의는 URLSearchParams로 인코딩한다. 알 수 없는 키·중복 키·잘못된 세대·페이지 상한 초과·불완전한 경계는 422다.
  검색어 길이와 좌표 범위·순서는 백엔드도 검사한다. 자료 없음과 409·429·503을 구분한다.
  공개용 두 진입점의 동시 조회는 게이트웨이에서 합계 8개까지 허용한다. 초과 시 429다.
  `/health` 성공만으로 충전소 자료 게시를 판단하지 않는다.

## 검증과 인계

1. WSL ext4에서 Docker 기본 소켓과 로컬 캐시를 확인한다. 12301·12302·12307·12309가 비어 있을 때
   `python3 scripts/gateway-probe.py`로 기존 CI와 같은 합성 시험을 실행한다. 실제 nginx 렌더링·원문 전달,
   인증 제거, CORS, 경로 변형 및 쓰기 거부, 장애 전파와 Compose 역할·환경을 검사한다.
2. 승인된 소스에서 `FOREST_EV_RELEASE_SHA`에 전체 커밋, `FOREST_EV_GATEWAY_IMAGE`와
   `FOREST_EV_WEB_IMAGE`에 전용 이미지 참조를 부여한다. Fuel과 같은 빌드 인자 중
   `NEXT_PUBLIC_VWORLD_API_KEY`는 도메인을 제한한 브라우저 공개용 값만 사용한다.
   운영 인증값은 사용하지 않는다. Compose 해석 시에도 입력이 필요하므로 설정 전체를 출력하지 않는다.
   `docker compose -f docker-compose.ev.yml config -q`로 확인한 뒤
   `DOCKER_DEFAULT_PLATFORM=linux/arm64 docker compose -f docker-compose.ev.yml build`는
   로컬 WSL에서만 수행한다. 두 이미지의 아키텍처·리비전·이미지 ID와 전달 파일 해시를 확인한다.
3. **백엔드 로그 보호가 확인되기 전에는 EV 인입을 열지 않는다.** 게이트웨이는 원래 질의를 12302로 전달한다.
   실제 실행 중인 백엔드 이미지가 #451의 Uvicorn 접근 로그 및 오류 경고 보호를 포함하는지 확인한다.
   해당 소스의 `backend/tests/test_ev_access_log.py`에서 h11과 httptools 검사 통과를 확인한다.
   EV 두 역할만 교체해도 기존 백엔드 로그는 바뀌지 않는다.
4. 배포는 별도 승인 대상이다. 기존 백엔드의 게시본부터 확인한다. 대상에서 빌드·재수집 없이 검증된 두 이미지만 사용한다.
   인입을 닫은 상태에서 전용 웹 BFF와 직접 API 양쪽에 합성 검색어·지도 범위·상세 ID로 정상 및 오류 요청을 보낸다.
   해당 시간대 게이트웨이와 백엔드의 상태별 접근 기록을 확인하고 검색어 원문·인코딩값·좌표·상세 ID가
   접근 및 경고 로그에 없음을 확인한다. 검증 결과에는 원문 대신 상태별 건수와 표식 검출 여부만 남긴다.
   외부 연결 전에 웹 루트, BFF, 직접 API 목록과 같은 세대 상세, 관리자·서비스 내보내기 차단을 확인한다.
   실패하면 EV 인입을 닫고 해당 프로젝트의 두 역할만 이전 검증본으로 복구한다. 최초 설치라면 두 역할만 중지한다.
   기존 백엔드·관리자·Fuel·DB·볼륨은 변경하지 않는다.
