# 주차 이력·하루 흐름 ECharts 전환

## 범위와 계약

공유 주차 UI의 `history-chart.tsx`, `daily-flight-overlay-chart.tsx`의 실제 SVG 데이터 선을 공식 EvilCharts Apache ECharts line 엔진으로 바꾼다. 원 공항 PR189의 제품은 수정하지 않은 별도 후속이며 운영 API·수집·스키마·배포·생산 빌드·키 설정 변경은 없다.

- 최근 주차 이력은 API가 준 버킷 범위만 그린다. 새 미래 축이나 항공편을 섞지 않는다. 6시간 KST 눈금, 실제 마지막 관측 시각, 공휴일/토·일요일 띠를 유지한다.
- `lot_observations <= 0`인 버킷은 `null`로 전달해 선/면을 끊는다. 관측된 잔여 0대는 유효한 0이다. 원 history의 고립 관측점을 유지한다. 원 daily는 결측 버킷을 제거해 이웃 선을 연결했으므로, 이번에는 명시적인 null 단절로 고친다. API에 없는 버킷을 생성하거나 다른 날의 수치를 복사하지 않는다.
- 하루 흐름은 KST 0~24시의 고정 축과 최근 7개 관측 날짜를 유지한다. 날짜별 토글/고정 색, 휴일 점선과 말단 표시, 4배 확대, 출발·도착 토글을 유지한다. 비행편은 `scheduled_at`/`estimated_at`으로 다시 추측하지 않고 원 DTO의 `marker_at`을 KST로 배치한다.
- 항공편 hover/click은 ECharts Graphic의 실제 이벤트와 기존 native 비행편 버튼을 연결한다. 버튼은 포커스/Enter/터치로 같은 선택 정보를 제공한다. history의 native range에는 현재 시각·잔여/결측을 `aria-valuetext`로 제공하고 선택 위치로 스크롤한다.
- 두 native 수치표는 details를 열 때만 행을 생성한다. 이력의 빈 화면은 엔진을 마운트하지 않으며 Canvas 모듈은 실제 그림이 필요할 때만 동적 적재한다. history 포인터/키보드 선택은 DOM cursor/tooltip만 이동하며 memo 경계의 시계열 전체를 다시 게시하지 않는다.
- 새 CSS 변수 해석은 실제 차트 조상에서 읽어 공개/관리자 주차 테마를 모두 존중한다. 수치 형식과 제공 상태의 의미를 바꾸지 않는다.

## 원천

공식 저장소/registry와 MIT 라이선스, 재사용 commit `f4cc5aad07ce2650fc74366622d5081d16f02667`, 원문·설치 SHA와 상대 import 변형은 [별도 provenance](../../frontend/vendor/evilcharts-parking-lines.json)에 고정했다. ECharts6.1.0/Motion14.12.0/React와 기존 공통 chart·tooltip·legend는 유지한다. 패키지/lockfile/SDK 설치 규약을 바꾸지 않는다.

## 검증 기록

원문은 Git 밖 `C:/Users/digit/.codex/tmp/weather-forest-evilcharts-20261112/parking-lines-*`에 보존한다. 서로 겹치는 반복 시험을 합산하지 않는다.

- 공개 UI `parking-lines-qa-r7`: TypeScript, 전체 ESLint, full/no-cache Doctor78파일 warning0. 관리자 `parking-lines-admin-qa-r2`: TypeScript, 전체 ESLint, full/no-cache Doctor232파일 warning0. Next typegen만 실행했으며 생산 빌드는 없다.
- 최종 `parking-lines-final-tests-r3`는 WSL 21개 실제0 뒤 network:none Docker 21개 실제0으로 순서대로 통과했다. 선행 반복 결과와 합산하지 않는다. 소유 QA 컨테이너 잔여0, 자기 이름/label/연결0을 확인한 빈 시험 network만 제거했고 fixture12383포트도 비어 있다.
- Chromium156.0.8078.4 `parking-lines-browser-r6` PC1440/mobile375: 실제 canvas 높이280/320, 336개 버킷과 명시적 null/관측0, 공휴일·주말3개 띠, 실제 KST 0~1440축/7개 날짜, keyboard/hover/click/mobile tap/날짜·방향·4배축, 조상 CSS 변수 갱신, 표 DOM의 지연 생성, 실제 unmount dispose를 확인했다. history 키보드 선택 동안 전체 시계열 `setOption` 호출0도 검산했다. 두 캡처를 직접 검토했고 페이지 오류/console warning/외부 요청/문서 가로 overflow0, browser/server/부모0이다. 제조한 fixture이며 운영 데이터/운영 화면 수용은 아니다.
- 관리자는 `npm ci` 때 복사한 옛 `file:` 패키지를 계속 보유해 최초 타입 검사에서 옛 `findLast` 오류가 나왔다. 현재43파일을 `npm pack`해 이 작업 소유 node_modules만 갱신했고 주요5파일의 source/installed bytes 동일을 확인했다. archive SHA `e39d4b3425717489f50c9378b6c5e4fab7c7a4f345d513aba1b9f3fe3df1cc8c`; 다른 의존성/lockfile 변경과 SDK 재설치는 없다.

## 보존한 실패와 보정

- 최초 WSL21 통과 후 타입 검사에서 CSS module 선언/ES2023 `findLast` 호환성 오류가 드러났다. 기존 ES2022 계약을 유지해 reverse/find와 해당 CSS module 선언으로 고쳤다. 치환 보조 스크립트의 잘못된 `line.[...points]` 구문도 타입/Vite 원문을 보존하고 고쳤다.
- 최초 fixture 엔진 높이0: 부모 높이뿐 아니라 공유 컴포넌트 내부 mount의 height도 CSS module에서 보장했다. 실제 DOM은 부모280/320인데 Tailwind `h-full` mount가0인 상태였으므로 소비 앱의 utility 탐색 범위에 기대지 않도록 했다.
- actual Graphic hover 실패: ZRender hit가 flight circle 대신 series path에 잡히고 callback이 호출되지 않는 상태를 재현했다. group의 z만 믿지 않고 line/circle primitive의 z10/11을 명시했다. 선택 상태는 DOM overlay로 표현하고 stable 옵션/memo 경계로 포인터 아래 Graphic을 재게시하지 않는다.
- full Doctor의 history/daily 제어 흐름 복잡도 경고는 작은 native 컨트롤/표 표현으로 분리했다. 미사용 padding 상수 lint 오류는 제거했다. 전역/vendor 제외나 gate 예외 추가는 없다.
- fixture favicon404는 시험 HTML에 data favicon을 넣어 해결했다. console error를 필터링해 통과시키지 않았다.
- `final-tests-r2` Docker는 컨테이너/시험 시작 전에 address pool 고갈로 실제1이었다. 공용 network/daemon/prune를 변경하지 않고 외부 통신이 필요 없는 후속 QA만 Compose `network_mode:none`으로 격리했다. 이 실패를 제품 테스트 실패/성공으로 바꾸지 않는다.
- jsdom SSR 경로는 native canvas text metric 미구현 경고를 남긴다. 실제 픽셀/hover/touch 증거는 별도 실제 Chromium fixture다. 기존 Vitest native config-loader 권고도 원문에 보존한다.

## PR189 부모 통합과 공통 표 누락 보정

- 22888cae(PR189의 cf905 + main4b24e0d 빌드 계약)를 정상 merge `e3d1cf83d28613e126f4856b9080aa7fc923f607`로 받았다. rebase/force 없이 journal/resume/tasks3개 충돌의 양쪽 문서를 보존했다. 빌드/workflow/strict 설치 등22개 파일은22888 bytes이고 Node22.23.1/npm12.0.1·두 lock의 비루트 설치 그래프·직접 의존성은 각각 부모/6e0와 같다.
- 통합 첫 공통 guard는6e0의 새 직접 작성 `<table>` 두 곳을 거절했다(실제1). 해당 누락을 인정하고 history/daily 수치표만 기존 공유 VirtualTable로 최소 교체했다. `virtualized=false`와 details 열기 전 DOM0, 시각·0·결측·관측 수·키보드 시점 선택을 유지한다. 안정된 원 자료와 열 정의를 전달하며 renderer/line 옵션/CSS/lock/다른 제품은 바꾸지 않는다.
- 동일 Node와 task-local npm12.0.1을 확인한 뒤 공개/관리자 공통 guard와 타입 검사가 모두 실제0이다. 바뀐 두 TSX와 새 표 시험 lint0, 명시적 두 파일 Doctor warning0이다. 파일 인자와 `--scope full`을 함께 준 첫 CLI1은 원문 보존했고 지원되는 `--scope files`로 정확히 두 파일만 검사했다. 규칙/전역 설정을 낮추지 않았다.
- 새 표 전용 WSL2개→network:none Docker2개가 모두 통과했다. 이전21개/픽셀 브라우저/full Doctor를 반복하거나 새 HEAD에서 재수행한 것으로 표기하지 않는다. 순수 plot prefix와 모든 엔진/옵션/CSS는6e0와 같고 새 표는 이 추가 회귀로 확인했다.
- npm12 `pack --json`은 패키지명을 키로 갖는 객체였다. 배열로 읽은 최초 보조 스크립트1은 보존하고 이미 생성된 같은 archive를 올바르게 읽어 npm의 pacote.extract로 이 작업 소유 관리자 설치본만 갱신했다. archive SHA `da90ecf8f3fcd63bfa12d0882525e78c2a044646c000875d5396f02a2aefe1f9`, 양 컴포넌트 source/installed bytes 일치, 의존성 재설치0이다.
- 전체 incoming diff에는 부모의 airport 정산 파일 EOF 빈 줄 경고가 이미 있다. 해당 파일은22888과 동일하게 보존했고22888 기준 새 diff 검사0이다. 원1과 동일성 근거를 남기며 부모 문서를 임의 포맷하지 않았다.
- 통합 근거는 Git 밖 `parking-lines-main-integration-structure-r3.json`, `parking-lines-table-integration-qa-r1`, `parking-lines-table-impact-qa-r2`, `parking-lines-table-package-r2`다. 원6e0 수용 원장과 그 키 감사 파일/지문은 별도 그대로 보존한다. 운영·생산 빌드·새 브라우저·다른 작업자 변경0이다.

## 남은 수용

소유 QA와 실제 반환값을 정산했다. PR191은 PR189 머지 뒤 main 대상으로 전환됐다. CI/두 독립 리뷰/머지는 부모 범위다. 운영 배포·수집 최신화·제공기관 응답 정상화·성능 p95/전국 보장으로 확대하지 않는다.

## c554 CI 원문과 툴팁 후속

- 정확한 c554의 frontend job131632199668/run43348090150와 job131632175342/run43348082818은 모두 183개 중182PASS/1FAIL, unhandled2였다. 원문 SHA는 각각 `dcc0bee58e84497d76136e0654cb21354f6dd74a06ccfad249a6f7fad22f4416`, `8526c08116433e79b6be4ac66db92fb72c080e0be59a10d6d7955b33f1ab9e71`이며 Git 밖 `parking-lines-ci-c554-diagnosis-20261113`에 보존한다. 원 실패를 새 성공으로 소급하지 않는다.
- HistoryView의 달력 시험에서 실제 Canvas 엔진이 jsdom에 마운트돼 제공되지 않는 ResizeObserver/matchMedia 때문에 React 트리가 사라졌다. 화면 달력/API 오류로 단정하지 않는다. view 시험의 ParkingLineCanvas 경계만 mock하고 원 날짜 선택·기간·요약·오류·초점 검증은 유지했다. 전역 API 위조나 assertion/시간 제한 완화는 없다.
- 독립 리뷰의 별도 제품 P2는 가시 항공편 툴팁에서 날짜·항공사·상태가 빠진 것이었다. 새 실제 가시 DOM 회귀가 `04.24 03:00` 부재로1FAIL인 원문을 보존했다. 기존 buildFlightLabel의 전체 KST 날짜·대한항공·지연을 React 텍스트로 표시하고 hover 해제/click 선택까지 검증한다. aria-label만 검사해 통과시키지 않으며 HTML 삽입·marker_at/시간 범위·엔진 변경은 없다.
- 후속은 순차 WSL HistoryView4PASS, 공개 전체184PASS/21파일, network:none Docker HistoryView/항공편14PASS다. 서로 겹치는 시험은 합산하지 않는다. 기존 브라우저21개/픽셀·전체 Doctor를 반복한 기록이 아니며 운영/생산 빌드0이다. 공개 타입·변경3파일 lint도 실제0이다. 최종 main 통합 검산은 별도 원장으로 정산한다.
- sourcefix43038e1 뒤 공항189/유가190이 머지된 main b3c9942를 정상 merge했다. 충돌은 문서4개뿐이며 양쪽 기록을 보존했다. 공개 frontend 전체는43038과 diff0, backend·admin 전체는b3c994와 diff0이다. 양 앱 공통 의존성 guard·타입도 실제0이다. `parking-lines-main-r2-structure.json`과 `parking-lines-main-r2-impact/results.json`에 근거를 보존한다. 끝난 전체 시험·브라우저·전체 backend 검사를 반복하지 않았다.

## 자정 경계 툴팁 후속

- 5b28168에 대한 추가 독립 P2는00:00 비행편의 x42px를 설명창 중심으로 써 최대240px 폭의 왼쪽78px가 잘리는 문제였다. 실제 Chromium156의 PC1440/mobile375, 정상/4배축00:00·23:59의8개 bbox가 모두 차트 범위를 벗어나는 RED를 `parking-lines-flight-edge-red`에 보존했다. 모바일00:00은 실제 x=-47px였다. browser1/server0을 정산했으며10개 건너뛴 unit을 성공으로 합산하지 않는 별도 경계 unit2FAIL도 보존했다.
- 설명창 중심만 `[120, chartWidth-120]`으로 제한한다. CSS 최대 폭240px와 연결한 상수 외 엔진/helper/의존성/marker 좌표·marker_at/시간 범위·원 label/hover·선택 동작을 바꾸지 않는다.
- `parking-lines-flight-edge-green`의 같은8개 실제 bbox는 차트와 양 끝 스크롤 화면 안에 모두 들어온다. KST 날짜·대한항공·지연의 가시 DOM과 PC/mobile 캡처를 직접 확인했고 오류·외부 요청·문서 overflow0, browser/server각0이다. 기존 브라우저 전체 시나리오를 반복하거나 운영 화면 증거로 쓰지 않는다.
- 경계 보정은 순차 WSL daily12→network:none Docker daily12, 공개 타입·변경2파일 lint가 모두 실제0이다. 겹치는 선행184/14/21개와 합산하지 않는다. 소유 컨테이너0·키의 Git/staged/새 메시지 부재를 검산하고 추가 delta의 두 독립 리뷰·exact CI·머지는 부모에 전달한다.
