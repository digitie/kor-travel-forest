# Forest 운영 관리 UI

## 목적과 경계

`packages/kor-travel-forest-admin/frontend`는 국내 여행 통합 교통정보의 운영 상태를
조회하는 별도 Next.js 관리 UI다. 기존 `frontend/`의 배포 브랜드인 `parking-radar`는
수정하거나 재기동하지 않는다.

관리 UI는 provider API·PostgreSQL·RustFS credential을 받지 않는다. 브라우저 요청은
HttpOnly 서명 세션을 통과한 뒤에만 Next.js server route가 다음의 저장 데이터 읽기 API를
중계한다. 별도 수동 좌표 보정 쓰기 토큰은 서버 측에만 전달하고 브라우저로 보내지 않는다.

- `GET /v1/forest/collector-status`
- `GET /v1/forest/statistics`
- `GET /v1/forest/highways/traffic`
- `GET /v1/forest/highways/incidents`
- `GET /v1/forest/fuel/stations`
- `GET /v1/forest/features/places`

`/v1/forest/statistics`는 PostgreSQL에 저장된 스냅샷만 집계하고, 같은
`route_no`·기간 조합은 기본 60초 동안 backend 메모리에 재사용한다. 이는 반복 대시보드
조회가 집계를 중복 실행하지 않게 하는 성능 경계이며, 수집 원본을 다시 호출하지 않는다.
서로 다른 cache miss도 기본 두 개까지만 동시에 집계해 public 요청이 공용 PostgreSQL을
점유하지 못하게 한다.

cache miss 한 번이 읽는 양은 조회 기간에 비례하지 않는다(2026-12-03,
`backend/app/services/forest_statistics.py`). 유가는 수집 시각별 부분 집계를 "유가 세대"(오피넷 성공 시각 +
원본 최대 id)가 바뀔 때까지 재사용한다(값은 옛 문장과 같다). 5분 교통 통계와 돌발은 3시간보다 오래된 UTC 하루
구간과 오늘의 정시 구간 부분 집계를 재사용하고(최근 8일 10분, 그보다 오래된 구간 6시간), 첫날의 남은 부분과 최근
몇 시간만 직접 읽는다. 3시간보다 오래된 5분 bucket을 고치는 드문 경로(지연 관측의 bucket 재계산·repair)는 그
TTL만큼 늦게 반영되고, 평균 속도는 float 합 순서 때문에 마지막 자리가 다를 수 있다. 비어 있는 구간은 하루 3개·
수집 3회씩 끊어 읽어 시한에 끊겨도 다음 요청이 이어 읽는다. 채우기 잠금은 한 문장(한 묶음)마다 잡아 긴 기간의
채우기 중에도 짧은 요청이 묶음 사이에 끼어들고, 최근 구간부터 채운다. 관리자 백업 복원은 이 캐시와 60초 응답
캐시를 비운다. 운영자가 `reconcile_traffic_statistics_range`로 8일보다 오래된 5분 bucket을 고치면 통계 화면에는
최대 6시간 뒤에 보인다 — 바로 반영하려면 API 컨테이너를 재시작한다(캐시는 프로세스 안 값이다). PostgreSQL에서만 쓰며 SQLite 시험은 옛 문장을 그대로 실행한다. 이 캐시는 프로세스 안
값이라 API uvicorn worker가 하나라는 전제다(늘리면 worker마다 따로 데운다).

수집 실행, 백업, 일반 DB 변경, provider 키는 관리 UI의 읽기 proxy 허용 목록에 없다.
예외는 공식 항구·버스터미널 기존 행의 좌표 수동 보정 BFF 한 경로뿐이다. 이 경계는
`lib/forest.ts` 단위 테스트와 `backend/tests/test_forest_admin_contract.py`가
회귀를 막는다.

## 화면과 지도 데이터 경계

- 섹션 카드는 공용 `AdminSectionCard`에 교통 화면의 기본 크기와 제목 단계 범위를 지정한다.
  주차장과 휴게소 상세는 `OpeningHoursList`에 [원천별 운영시간](collection.md#일반-주차장휴게소-운영시간)을 전달한다.
  조회 시각의 운영 여부는 주차장 상세가 제공할 때만 표시한다.

- 주유소 상세 카드와 공유 링크의 주유소 상세에서 `주소 공유`는 목적지 주소를 텍스트로 보내고
  `주소 복사`는 같은 주소를 클립보드에 담는다. 공유창이 없는 브라우저에서는 복사를 안내하고,
  클립보드 접근이 막히면 주소를 직접 선택해 복사할 수 있다. 주소가 없어도 `길찾기`는 저장된
  좌표로 지도 앱을 연다. 좌표가 없으면 주유소 이름과 제공된 주소로 검색한다.
- 공통 UI는 shadcn/ui(Base UI, base-nova) + Tailwind v4다. 공식 컴포넌트 소스는
  `components/ui/`, 설정은 `components.json`, 의미 색상 연결은 `app/globals.css`에 둔다.
  Weather `c25642099`의 실제 배치·색상·글꼴 fallback을 기준으로 한다. 밝은 17rem
  레일, 파란 강조색, 24px 헤더 제목, 24/16/12px 반응형 여백을 공유한다.
  모바일에서는 가로 메뉴와 로그아웃을 유지한다. legacy 스타일은 별도 CSS 레이어로 분리한다.
  로그인·검색·다중 선택·탭·상태·Dagster 표의 키보드 및 반응형 계약을 E2E로 검증한다.
- `교통·유가`는 고속도로·유가를 한 화면에서 저장된 7일 통계와 함께 보여 준다. 유종·노선·수집
  source 코드는 화면에서 사람이 이해할 수 있는 명칭으로 바꾸며, 비교가 필요한 값은 Apache
  ECharts 막대 그래프로 제공한다.
- `열차·도시철도`와 `배편`은 각각 저장한 장소 기준정보를 별도 탭에서 검색한다. 배편은
  선택 항구·운항일의 DB 시간표를 읽으며 검색/선택으로 provider를 호출하지 않는다.
  지도 우측 상세는 한 항구·하루만 읽고 오늘부터 9일 뒤까지 선택할 수 있다.
- `/map`은 교통 위치, `/fuel`은 주유소·최신 가격만 지도/목록으로 제공하고 `/forest`는
  통합 현황 대시보드로 유지한다. 지도 뷰는 Map feature의 지도/테이블 탭 구조를 따른다.
  지도 종류 선택은 `kinds`로 묶어 현재 bbox/zoom 한 번만 조회하며, 줌 0~11은 DB 셀 집계,
  줌 12 이상은 상세 마커로 전환한다. 확대·이동 시 viewport 밖 지점은 렌더링하지 않는다.
  같은 필터/뷰포트/줌은 20초 동안 최대 8개 응답 LRU로 재사용한다. backend 혼잡(429·503)은 `Retry-After`
  5초 이하(없으면 1초)일 때 같은 조건으로 한 번만 자동 재조회한다. 504는 `Retry-After`가 5초 이하로 있을 때만
  다시 묻는다. 기다리는 동안 이전 결과는 지도 이동(같은 필터) 중일 때만 보이고, 필터를 바꿨거나 목록 보기이면
  이미 비운 상태다. 다시 실패하면 backend 안내를 보이고 `Retry-After`가 지나야 "다시 조회"를 누를 수 있다.
  `/flights` 공항 목록과 역·항구 기준정보 목록도 같은 규칙을 쓴다. 자동 재조회를 기다리는 동안(재조회 응답이 올
  때까지) 관리 화면은 결과 줄(role=status, 지도·목록 공통)의 "조회 중…"을, 공개 유가 지도는 범위 요약 줄의
  "통계 조회 중…"을 "다시 조회 중…"으로 바꿔 알린다(새 요소를 끼우지 않아 화면이 밀리지 않는다). 유가 지도 보기의
  조회 실패는 안내 한 줄 "주유소·범위 통계 조회 실패 · <backend 안내>"(role=alert)로만 알리고(목록 보기는 범위
  통계를 묻지 않으므로 "주유소 조회 실패"), 범위 요약 칸은 "통계를 불러오지 못했습니다"를 글로만 보인다. "다시 조회"
  버튼은 알림 밖에 있어 Retry-After 뒤 버튼 이름이 바뀌어도 알림이 다시 읽히지 않는다.
  관리 BFF는 places 조회에 쓰기 토큰에서 파생한 관리 줄 증명(HMAC)을 붙여 backend 입장 제한의 관리 몫을 쓴다
  (공개 요청과 따로 센다, [성능 기준](performance.md) "관리·공개 몫 나누기").
  관리 BFF는 브라우저 취소를 upstream에 전달하고 backend는 연결 끊김 때 계산을 멈춘다
  ([성능 기준](performance.md)의 "장소 지도 입장 제한·시한·연결 반납" 절).
  공항 상세는 저장 주차를 자동 조회하고 출도착 버튼을 누를 때만 항공편 조회를 수행한다.
  429 보호, 타임아웃, 선택 전환 취소를 적용한다. 역에는 노선, 항구에는 저장된 위치·노선을 표시한다.
- 지도 엔진은 `digitie/maplibre-vworld-react`다(소유자 결정 2026-10-09). `vworld-map-web`/`core` 1.0.0
  vendor tarball(`fb75475`, 해시는 `frontend/vendor/README.md`)을 설치하고 source는
  `third_party/maplibre-vworld-react` submodule로 고정한다. 겉모양은 kor-travel-map admin 지도와 같은
  마커·묶음·팝업·컨트롤이다(2026-10-08 #70/#71, Map `399d6b6a` 기준).
  - 배경지도: 라이브러리 `VWorldMapView`가 VWorld WMTS `Base` raster(256px, 최대 19)를
    `unsupportedTileFallback`의 `vworld://` protocol로 받는다. VWorld는 제공 영역 밖 타일(z5 전부, 먼 바다
    z18·19, 북쪽 끝 행 등)을 `200 application/xml` ExceptionReport("서비스 제공영역이 아닙니다")로 답하는데,
    라이브러리가 이를 대체 이미지(`lib/map-fallback.ts`, 1px PNG)로 바꾼다. 키가 비거나 자리표시자면
    라이브러리 `missing-api-key` 대체 화면이 지도 자리에 목록 보기 안내를 보인다. WebGL이 없으면
    `map-init-error` 대체 화면이다. 둘 다 페이지는 깨지지 않는다.
  - 타일 오류: 타일 하나의 실패는 안내하지 않는다. `components/map-overlays.tsx`의
    `useVWorldBasemapHealth`가 `transformRequest`로 요청한 VWorld 타일을, `onError`로 실패한 타일을 세어
    공용 `mapTileState`로 한 번의 그리기(`idle`)에서 요청한 타일이 모두 실패했을 때만 경고한다.
    요청이 없는 경우는 유지하고 하나라도 성공하면 거둔다. 실패는 키를 가린 요약 한 줄로만 남긴다.
  - 컨트롤: 확대/축소(나침반 없음) 오른쪽 위는 `useMap()`으로 단다(라이브러리 `navigation`은 나침반이
    붙는다). 축척(150px·미터) 오른쪽 아래는 라이브러리 `scale`이다. 출처 표기는 MapLibre 기본이다(좁은
    화면에서 접힌다).
  - 카메라: 라이브러리 `cameraTarget`은 값으로 비교해 손으로 옮긴 뒤 같은 장소를 다시 눌러도 움직이지 않는다.
    `CameraRequest`가 요청 id로 비교해 `useMap()`으로 옮긴다.
  - 마커: `lib/vendor/map-marker-react/`는 Map 공용 `@kor-travel-map/map-marker-react` 소스(MIT)를
    수정 없이 복사한 것이다(npm 게시 금지·Map ADR-043). 장소 종류 → maki·팔레트 매핑은
    `lib/place-marker-style.ts`가 Map provider 상수(OpiNet·KREX·공항)와 category catalog에서 가져온다.
    주유소 가격은 Map 가격 마커 라벨(`휘 1,650` 한 줄씩)로 쓴다. 이름은 배지에 쓰지 않고 hover 제목·접근 이름으로 준다.
    배지·묶음 원은 라이브러리 `Marker`의 children으로 그린다. `aria-pressed`와 선택 마커 포인터 통과는
    라이브러리에 prop이 없어 `MapMarkerButton`이 마커 요소에 직접 단다.
  - 묶음: 라이브러리 `ClusterLayer`(supercluster)로 계산한다. 공용 `sumClusterCounts`로 서버 묶음의
    원래 건수를 더하고 `MapClusterBubble`로 표시한다. 돌발 포함 시 단위는 건이다. 확대 직전에는
    해당 버튼에 초점이 있을 때만 캔버스로 이동한다. 같은 좌표나 확대 한계에서는 라이브러리 `Popup` 안의
    `MapOverlapPicker`로 장소를 고른다. Escape로 닫으면 묶음 원에 초점을 돌려준다.
    열린 팝업은 지도 범위를 재조회해도 닫지 않는다.
- VWorld 브라우저 키는 `NEXT_PUBLIC_VWORLD_API_KEY`로 Docker build 시점에 주입한다
  (`docker-compose.forest-admin.yml`의 `forest-admin-web` build arg → Dockerfile `ARG`/`ENV` →
  `next build`가 번들에 넣는다). compose는 값이 없으면 build를 거부한다(`:?`). 추적 파일에 값을 넣지 않는다.
  기본 `docker-compose.yml`의 `frontend` 서비스에는 지도가 없어 이 키를 받지 않는다.

## 운영 경로

```text
브라우저 ── TLS ── forest.digitie.mywire.org:12305
                         │ 서명 세션 + same-origin API
                         ▼
                 forest-admin-web
                  ├─ 127.0.0.1:12302/v1/forest/* (backend 직접, gateway를 지나지 않는다)
                  └─ 127.0.0.1:11002/graphql (공용 Dagster webserver, location 범위 query만)

외부 OpenAPI ── TLS ── forest-api.digitie.mywire.org:12301
                         ▼
                   forest-api-gateway ── 127.0.0.1:12302 (공개 places limit ≤900)

Dagster 운영 UI ── TLS ── dagster.digitie.mywire.org (Manager 공용 gateway 11001, Basic Auth)
                         ▼
                 공용 Dagster webserver 127.0.0.1:11002 — location `kor-travel-forest`
```

공개 API gateway(12301)는 `GET /v1/forest/features/places`의 `limit`을 900 이하로 고정한다. 생략하면 900,
900 초과 정수는 900으로 낮추고(응답 `truncated`), 1~900 정수가 아니면 gateway가 422 problem+json으로 거절한다.
places 목록 200 응답(`clustered=false`)의 `X-Limit-Applied`가 backend가 실제로 적용한 limit을 알린다. backend가 붙이고
gateway는 바꾸지 않고 통과시킨다(같은 요청이라도 gateway는 900으로 바꾼 값을, 12302 직접은 받은 값·기본 1000을 말한다).
관리 BFF와 공개 유가 BFF도 넘긴다. 12301에는 CORS가 없어 다른 출처 브라우저는 읽을 수 없다.
클라이언트가 요청 header로 보내도 응답 값에는 영향이 없다.
backend 직접(12302) 상한은 5000 그대로라 관리 UI의 목록 검색(5000)은 영향이 없다. 내부 계측 header
`Server-Timing`은 공개 location에서 빼고 export location(Map)에만 남긴다.
자세한 내용은 [요청 소요 시간 로그 읽기](../runbooks/request-timing-logs.md#공개-gateway-가드레일)를 따른다.

두 listener(12301·12305)는 `docker-compose.forest-admin.yml`의 독립
`kor-travel-forest-admin` project에 속한다. host network를 쓰지만 기존
`kor-travel-forest` 서비스의 port·network·lifecycle은 바꾸지 않는다. 두 project는 같은 앱
디렉터리(`/home/digitie/apps/kor-travel-forest`)에서 돈다. 컨테이너 이름 접두어가 겹치므로
(`kor-travel-forest-*`와 `kor-travel-forest-admin-*`) 이름 필터 대신
`com.docker.compose.project` label의 정확한 값으로 찾는다.

## 인증과 CSRF

- `FOREST_UI_PASSWORD`와 32자 이상 `FOREST_UI_SESSION_SECRET`이 없으면
  production 로그인은 fail-closed 한다. 기존 암호 설정에서 `pbkdf2_sha256$` 접두사는
  공용 검증기가 읽는 해시 전용이다. 해당 접두사 뒤에는 반복 횟수(10만~200만), 소금값,
  32바이트 검증값을 달러 기호로 구분한다. 두 이진 값은 패딩 없는 Base64URL 형식이다.
  달러 기호가 환경변수로 치환되지 않도록 설정값을 보존해야 한다. 올바르지 않은 해시나
  해시 문자열 자체로는 로그인할 수 없다. 이 접두사가 없는 기존 설정은 그대로 대조한다.
  관리자 이름·시도 제한·세션 검증과 쿠키 정책은 동일하다.
- Next.js forest proxy는 upstream `Retry-After`를 그대로 전달한다. 항구 시간표 cache
  miss는 provider 전체에서 기본 30초의 보호 간격을 적용하며, 기간 중에는 `429`과 재시도
  초를 반환한다. 따라서 항구 목록을 순회하는 호출도 provider quota를 소진하지 않는다.
- 항구·버스터미널 좌표 수동 보정 POST는 기존 읽기 proxy와 분리한다. 관리자 세션과
  exact origin을 검사한 BFF만 별도 32자 이상 `FOREST_ADMIN_WRITE_TOKEN`을 backend에
  전달한다. 공개 API gateway는 이 경로를 열지 않는다. 토큰이 없는 환경에서는
  쓰기가 비활성화되며 기존 관리자 아이디·비밀번호 초기값은 바꾸지 않는다.
- 로그인·로그아웃과 Dagster GraphQL POST는 `FOREST_UI_PUBLIC_ORIGIN`과 exact
  비교한다. 관리자 요청은 HTTP 또는 HTTPS 출처만 허용한다. 잘못된 포트, 경로, 빈 쿼리,
  비표준 IPv4 주소를 거부하고 명시한 허용 목록이 잘못된 경우 개발용 기본값을 쓰지 않는다.
  실시간 연결의 설정은 공용 출처 검사기를 사용하며 HTTP는 기존 로컬 호스트로 제한한다.
  reverse proxy가 client IP를 재작성하는 계약이 있을 때만
  `FOREST_UI_TRUST_PROXY=true`를 허용한다. 신뢰한 클라이언트 키별로 한 프로세스에서
  10분 창의 로그인 실패와 검증 중인 요청을 합쳐 5회까지 허용한다. 한도를 넘으면 검증 전에
  429로 응답한다. 로그인에 성공해도 다른 요청의 검증 자리는 유지한다. 신뢰할 키가 없으면
  관리자 전체가 공유하는 제한 키를 만들지 않는다.
- Dagster는 Manager의 공용 제어 평면이다(ADR-54). 운영 UI의 `/api/dagster/graphql`은 브라우저의 GraphQL
  문서를 넘기지 않고, 이름 붙은 작업(`ForestDagsterOverview`)을 이 location(`kor-travel-forest`)으로 좁힌
  query로 바꿔 공용 webserver에 보낸다(`lib/dagster-scope.ts`). 외부 Dagster UI는 공용 gateway(Basic Auth,
  same-origin POST, `/health`만 무인증 204)다. 옛 `forest-dagster-gateway`(12302)는 없어졌다(redirect 없음).

## 공용 운영 콘솔 채택 (kor-travel-common ops console, 2026-12-12)

- 실패함은 공용 `useOpsFailurePaging`으로 25건씩 시작하고 필터나 쪽 크기를 바꾸면 첫 쪽으로 돌아간다.
  수동 취소 숨김은 교통 화면에서 적용한다. 숨긴 상태에서는 전체 건수를 단정하지 않고 서버의 다음 커서를 유지한다.

> 정본은 kor-travel-common이다 — 설계 [`docs/architecture/ops-console.md`](https://github.com/digitie/kor-travel-common/blob/main/docs/architecture/ops-console.md)(accepted 2026-12-12, common PR #112),
> 결정 [ADR-022](https://github.com/digitie/kor-travel-common/blob/main/docs/adr/022-ops-live-websocket-protocol-and-fanout.md)(WS 실시간 채널·이벤트 원장·fan-out)·
> [ADR-023](https://github.com/digitie/kor-travel-common/blob/main/docs/adr/023-ops-telemetry-commonization-reopens-adr-020.md)(요청 ID·로그·호출 로그 공통화, common ADR-020 일부 대체).
> 이 절은 forest에 무엇을 뜻하는지만 요약하고 계약을 복사하지 않는다. 채택 작업은 `docs/tasks.md`의 **OPS-CONSOLE-ADOPT**.

- `/ops?view=calls`는 대상별 최근 24시간 상위 200개와 마지막 호출 시각을 표시한다.
  인바운드 건수는 기록한 요청 표본이다. 집계와 표본을 보려면 `calls`, 개별 아웃바운드 호출을 열려면
  `logs`도 필요하다. 호출 URL과 원천 응답 주소는 가리고 요청자의 식별 정보는 표와 JSON에서 제외한다.
- 저장 로그의 커서는 사용자와 검색 조건을 확인하고 첫 조회의 상한을 유지한다. 뒤늦게 저장된 기록은
  첫 쪽부터 다시 확인한다. 배포 전 커서가 거부되면 첫 쪽을 다시 조회한다.
- Forest는 공용 운영 콘솔의 자원 화면을 `/ops?view=resources`에 연결했다. 호스트 지표는 Manager가 제공하는 조회 경로를 사용한다.
- **채택 화면**: 운영 개요·Dagster 카탈로그·job 상세·실행 상세·실패 알림·스케줄·센서·데이터셋 신선도·자원·실시간 지표·API 호출·로그
  (공용 관리자 셸 "운영" 묶음). forest 고유 화면은 확장 칸 `/ops/x/<section>`에 남는다.
- **대체되는 forest 자산**: Next `/api/dagster/graphql`(이름 붙은 작업만 보내는 서버 상수 문서 — `lib/dagster-scope.ts`)과
  `/api/dagster/console`(`catalog`·`detail`·`requestStatus`·`action`, weather와 **중복 구현된** dagster-console)은 공용 명명 operation 레지스트리
  (common `ops.dagster_bridge`)와 `{ops}/dagster/*`·`POST {ops}/actions`로 바뀌고 Next 프록시는 지운다. 결과 5종·상태 확인·파생 제출 키
  (`launchIdempotentRun`)·run tag 방식은 공용 계약이 그대로 받아들인 선례다. 실행 상세 5초·나머지 30~60초 polling은 원장 WS로 바뀐다.
- **`raw_api_responses`는 호출 로그 원천이 아니다**: 원천 응답 본문 보관(파싱 재처리용)으로 남고, 아웃바운드 호출 기록은 공용 `ops_call_log`
  (common `calllog.instrument` httpx 훅)가 맡는다. 화면이 `raw_api_responses`를 호출 로그처럼 읽던 곳은 `ops_call_log`로 옮기고, `ops_call_log`는
  `raw_api_responses`를 참조만 한다.
- **백엔드 계약**: `{ops}` = `/v1/ops`(앱 API). 공용 접미사·envelope·서명 keyset cursor, 쓰기는 `POST {ops}/actions` 하나(`Idempotency-Key`,
  결과 `accepted·unchanged·blocked·unknown·rejected`, 서버가 `allowed_actions`·확인 단계 판정, 감사는 stdout이 아니라 `ops_action` 표).
- **WS `{ops}/live`**: 브라우저가 forest **API origin에 직접** 붙는다(Next BFF 중계 없음 — Next route handler는 WS upgrade를 못 한다). 서버 `Origin`
  허용 목록(관리자 화면 origin만) + 30초 1회용 ticket(`kt1.…`, `Sec-WebSocket-Protocol`로 전달, 서버는 `kt-ops-live.v1`만 되돌림, 세션이 BFF에 있으므로
  BFF `POST /api/ops/live-ticket`이 발급), lease 15분 뒤 `since` 재개. 지금 관리 backend는 외부에 열려 있지 않으므로 채택 PR이 `{ops}/live`를 노출할 API origin과 앞단 proxy(upgrade 허용·idle timeout ≥ 60초)를 정한다.
- **이벤트 원장**: forest DB에 `ops_event`(transactional outbox). 도메인 쓰기와 같은 transaction에서 `emit_event`, commit 순서 `seq`(원장 advisory
  잠금 + `CACHE 1` sequence), 두 번 미루는 deferred trigger로 원장 잠금이 transaction의 마지막 잠금이다. runtime 역할은 `emit_event` EXECUTE만, 보존 24시간.
- **Dagster 브리지**: API 프로세스 중 leader 하나(pooler를 거치지 않는 전용 세션 advisory lock + epoch fencing)가 공용 Dagster webserver를 forest code
  location으로 한정해 2~5초 적응형 polling하고 run·step·schedule·sensor 변화를 원장에 낸다. 
- **자원 화면**(`/ops?view=resources`)은 관리자 세션과 `resources` 기능을 확인한 뒤 Common `ResourceBoard`를 표시한다.
  서버의 `GET /v1/ops/resources`에는 `ops:metrics` 권한이 필요하다. 브라우저에서 쿼리나 주소를 지정할 수 없다.
  Common `read_resources`가 PostgreSQL의 `ops_monitor`, Dagster, Prometheus를 각각 조회한다.
  한 원천에서 실패해도 나머지를 표시한다. 확인할 수 없는 값과 실제 0은 구분한다.
- **Odroid 설정**. 배포할 때 Manager의 `ktdctl ops-console env forest`에서 제공하는 `KT_OPS_PROMETHEUS_URL`을
  `backend` 런타임에만 주입한다. 경로나 인증 정보가 붙지 않은 조회 게이트웨이의 origin을 사용한다.
  기존 호스트 Compose를 유지하는 배포에서는 해당 변수가 실제 API 컨테이너에도 설정됐는지 값 노출 없이 확인한다.
  주소가 비면 호스트·컨테이너는 확인 불가로 나타난다. Dagster는 기존 `OPS_DAGSTER_GRAPHQL_URL`을 사용하며
  대기열 합계와 동시 실행 한도는 공용 인스턴스 기준이다. DB 원천 장애 시 Manager의 `ktdctl ops-monitor verify`로 권한을 확인한다.
- **실측 범위**. N150과 Odroid의 `/`, Odroid의 `/mnt/media`를 구분한다.
  Forest API·웹·코드 서버와 관리자·Fuel 웹 및 각 게이트웨이, 공용 PostgreSQL·Dagster 데몬·웹서버까지 10개를 조회한다.
  호스트 네트워크의 RX/TX를 각 컨테이너에 중복 귀속하지 않는다. Odroid는 커널에서 PSI를 지원하지 않아
  `psi_unsupported_hosts=("odroid",)`를 지정한다. 커널이 바뀌면 네 PSI 시계열을 확인한 뒤 예외를 해제한다.
- **경보**: 다섯 앱 공용 Telegram 운영 bot·그룹 하나(메시지에 앱 이름, 비밀은 Manager 주입).
- **가림·보존**: 가림 규칙 정본은 common `kortravelcommon/ops/redaction.json`(앱은 더할 수만 있다), 저장 전·외부 전송 전·응답 직렬화 전 적용,
  원장에 자유 텍스트 없음. 보존: 원장 24시간·`ops_log` 14일·요청 로그 7일·호출 로그 30일·`ops_action` 400일.

## 배포와 검증

운영 환경값은 n150의 추적하지 않는 `.env.server14`에 둔다. 초기 스택 배포는
`scripts/deploy-forest-admin-server14.sh`를 사용하며, 서비스가 아직 실행 중이지
않은 port에 listener가 있으면 기존 프로세스를 중단하지 않고 실패한다.
공개 API gateway는 bind mount한 allowlist 설정을 쓰므로 배포 때 전용 두 서비스를
강제 재생성하여 변경된 공개 경로가 즉시 적용되게 한다.
수동 좌표 보정 기능이 포함된 관리자 UI는 새 backend를 먼저 배포한다. 전용 관리자
배포 스크립트가 내부 `coordinate-write-v1` capability와 비추적 쓰기 토큰 설정을
사전 확인하므로, 이전 backend와 새 UI의 엇갈린 배포를 성공으로 보지 않는다.

UI만 바뀌는 경우 전체 스택 배포는 하지 않는다. 검증한 UI 이미지만 지정한 뒤
`up -d --no-deps --no-build --force-recreate forest-admin-web`으로 교체한다.
이전 UI 이미지를 보존하고 실패 시 같은 명령으로 복구한다. 전후 API·worker·daemon·
webserver·gateway·기존 parking-radar의 컨테이너 ID와 이미지를 대조한다.
서로 다른 API/worker release를 전체 Compose 명령으로 임의 통일하지 않는다.

포트 전환 같은 공용 인프라 작업은 `kor-travel-docker-manager`가 소유한다. 이 저장소가
cAdvisor, Prometheus, Grafana의 lifecycle을 조작하지 않는다.

live E2E는 n150에서 다음처럼 실행한다. 비밀번호는 shell history에 넣지 않고 안전한
환경변수로 전달한다.

```bash
cd packages/kor-travel-forest-admin/frontend
E2E_BASE_URL=https://forest.digitie.mywire.org \
E2E_FOREST_API_BASE_URL=https://forest-api.digitie.mywire.org \
E2E_FOREST_DAGSTER_BASE_URL=https://dagster.digitie.mywire.org \
E2E_FOREST_UI_PASSWORD="$E2E_FOREST_UI_PASSWORD" \
E2E_VWORLD_TILES=1 \
npm run test:e2e:live
```

`test:e2e:live`는 응답을 모의하지 않는 수용 spec만 돈다(`playwright.shared.ts` `LIVE_SPECS`). 응답 모의 격리 회귀
(`npm run test:e2e`)는 loopback 전용이다 — [testing runbook](../runbooks/testing.md)의 "관리 UI e2e: 배포 수용(live)과 격리(loopback) 분리".

- `/fuel/statistics`의 유가 전용 페이지는 공식 EvilCharts ECharts 기반 30일 평균/최저/최고와 전체 유종, 가격순 최대 10곳을 제공한다. 공용 상세의 유가 엔진은 필요할 때만 적재한다. [집계·과거 누락 계약](../fuel-statistics.md)을 따른다.
