# 테스트 전략


## 목표

- 백엔드와 프론트엔드 변경을 함께 검증한다.
- Windows 로컬 테스트는 지양하고, WSL2를 기준으로 검증한다.
- 1차 테스트는 WSL2 셸에서 로컬 런타임으로 실행한다.
- 2차 테스트는 WSL2 Docker 컨테이너 안에서 실제로 실행한다.
- 반응형 UI와 실데이터 수집 흐름을 함께 확인한다.

## 기본 검증 순서

변경 후 검증 순서는 아래를 기본값으로 한다.

1. `WSL2` 셸에서 1차 테스트
2. `WSL2 + Docker`에서 2차 테스트
3. 192.168.1.14 배포
4. 192.168.1.14 스모크 체크

Windows PowerShell에서 실행한 테스트는 참고용으로만 본다. 배포 스크립트 실행, 압축, SSH 상태 확인처럼 Windows 도구가 필요한 작업에는 PowerShell을 사용할 수 있지만, 테스트 통과 기준으로 삼지 않는다.

## WSL 1차 테스트

백엔드:

```bash
python -m pytest backend/tests -q
```

프론트엔드:

```bash
make admin-check
```

1차 테스트는 빠른 피드백을 위한 단계다. 여기서 실패하면 Docker 테스트나 n150 배포로 넘어가지 않는다.

## 백엔드 이미지 의존성 확인

backend Dockerfile은 uv 0.11.21과 backend/uv.lock으로 새 /opt/venv에
dev extra까지 설치한다. uv sync --locked는 pyproject와 lock 불일치를 거절하며,
기존 이미지 site-packages 위에 소스만 덮어 검증하지 않는다. apt·Chromium·entrypoint는 유지한다.
uv sync --no-cache로 다운로드·VCS 캐시를 최종 이미지에 남기지 않는다.

이미지를 검증할 때 후보 소스뿐 아니라 설치된 distribution 버전과 VCS direct_url commit을
lock과 비교한다. 같은 0.1.0 version이라도 provider Git commit이 다를 수 있다.
Common을 wheel로 가져오는 격리 검증은 해당 wheel hash와 실제 설치 소스 바이트도 확인한다.
pip check의 requirement 호환성만으로 lock 전체 일치를 주장하지 않는다.
고속도로 WAF User-Agent 회귀는 MockForest이므로 network=none에서도 검증할 수 있다.

## UI healthcheck 영향 검증

관리자 UI와 공개 유가 화면의 Node core HTTP GET probe는
[판정·시간 제한·redirect 경계](../reviews/2026-10-16-node-healthcheck.md)를 따른다.
변경 시 backend/tests/test_node_healthcheck_contract.py와 실제 Compose config의
기본/override 포트를 확인하고, 동일 Node 템플릿으로 HTTP 불량·전체4초 요청 timer·
Location 없는302도 격리 loopback에서 검증한다. redirect는 fail-closed이며
Node bootstrap을 포함한 전체 상한은 기존 Docker5초가 담당한다.

## 백엔드 테스트

주요 범위: 수집 서비스, 통계, FastAPI API, Dagster 정의, compose·gateway·배포 스크립트 계약.

2차 Docker 실행:

```bash
docker compose run --rm --no-deps -e DATABASE_URL=sqlite+aiosqlite:///:memory: -e KOR_TRAVEL_FOREST_TEST_SQLITE_TEMP=1 backend pytest -q
```

테스트 fixture는 운영 `DATABASE_URL`을 읽지 않으며, 위 명령은 테스트별 임시 SQLite를 강제한다.
PostgreSQL 통합 검증이 필요할 때만 전용 DB DSN과 안전 표지를 모두 명시한다. 운영 DB DSN을
`TEST_DATABASE_URL`에 넣는 행위는 금지한다.

```bash
TEST_DATABASE_URL=postgresql+asyncpg://.../kor_travel_forest_test \
KOR_TRAVEL_FOREST_TEST_DATABASE=1 \
docker compose run --rm --no-deps backend pytest -q
```

## 프론트엔드 테스트

관리 UI(`packages/kor-travel-forest-admin/frontend`)와 MCP UI(`packages/kor-travel-forest-mcp-ui`)의 타입·lint·단위·빌드
검사는 루트 `Makefile`의 `admin-check`·`forest-mcp-ui-check`가 CI와 같은 순서로 실행한다.

### 관리 UI e2e: 배포 수용(live)과 격리(loopback) 분리 (2026-12-03)

`packages/kor-travel-forest-admin/frontend`의 Playwright는 설정이 둘이다. 목록 정본은 `playwright.shared.ts`의 `LIVE_SPECS`.

| 실행 | 설정 | 대상 spec | origin |
|---|---|---|---|
| `npm run test:e2e:live` | `playwright.live.config.ts` | `forest-admin.spec.ts`, `*.live.spec.ts`, `*-live.spec.ts` — 응답을 모의하지 않는 운영 수용 검사 | 운영 URL(`.github/workflows/forest-admin-live-e2e.yml`) |
| `npm run test:e2e` | `playwright.config.ts` | 나머지 전부 — `page.route`로 응답을 모의하는 격리 회귀 | loopback만(아니면 설정이 즉시 오류) |

격리 회귀는 backend 없이 로컬 서버를 띄워 돈다(서버 쪽 조회는 실패하고 브라우저 요청만 모의한다).

```bash
cd packages/kor-travel-forest-admin/frontend
NEXT_PUBLIC_VWORLD_API_KEY=e2e-dummy-key npm run build
FOREST_UI_PASSWORD=e2e-pass FOREST_UI_SESSION_SECRET=<32자 이상 임의값> FOREST_UI_PUBLIC_ORIGIN=http://127.0.0.1:12305 \
  FOREST_API_INTERNAL_URL=http://127.0.0.1:9 BACKEND_INTERNAL_URL=http://127.0.0.1:9 FOREST_DAGSTER_INTERNAL_URL=http://127.0.0.1:9 \
  npm run start &
E2E_FOREST_UI_PASSWORD=e2e-pass npm run test:e2e -- --project=chromium
```

- 이 격리 회귀는 CI job이 없다. 2026-12-03 위 방식으로 돌린 결과 loopback에서도 13개 파일 약 135건이 실패한다(운영과 같은 줄) —
  화면 개편(버스·철도 선택 방식, 지도 필터 패널, 상세 닫기 버튼 이름 등)을 따라가지 못한 낡은 spec이다. 목록은
  [journal 2026-12-03](../journal.md) 항목. live 워크플로는 이 spec을 더 돌리지 않는다.
- VWorld 실제 타일(`vworld-tiles.live.spec.ts`)은 `E2E_VWORLD_TILES=1`일 때만 돈다. GitHub 호스트 러너에서는 타일을 하나도 받지 못했다.

### 공개 유가 격리 e2e (`E2E_PUBLIC_FUEL=true`)

`packages/kor-travel-forest-admin/frontend/e2e/public-fuel-*.spec.ts`는 fuel 실행 서버를 응답 모의로 검사한다.
CI는 `forest-admin-isolated-e2e.yml`이 같은 빌드를 `FOREST_UI_MODE=public`·`--hostname localhost --port 12391`로 한 번 더 띄우고
관리 실행 다음 단계에서 같은 shard 번호로 돈다(2026-12-03, 77건). 갱신 경로(`FUEL_REFRESH_*`)는 주지 않으므로 `E2E_FUEL_REFRESH`
분기는 "이 화면에서는 유가 업데이트를 쓸 수 없습니다" 쪽만 CI에서 확인한다. 로컬 재현:

```bash
cd packages/kor-travel-forest-admin/frontend
NEXT_PUBLIC_VWORLD_API_KEY=e2e-dummy-key npm run build        # 키가 있어야 지도가 만들어진다(아무 값, 타일은 모의)
FOREST_UI_MODE=public BACKEND_INTERNAL_URL=http://127.0.0.1:9 npx next start --hostname localhost --port 12391
E2E_PUBLIC_FUEL=true E2E_BASE_URL=http://localhost:12391 npx playwright test e2e/public-fuel- --project=chromium
```

- 서버는 `--hostname localhost`(또는 운영처럼 `0.0.0.0`)로 띄운다. `npm run start`의 `--hostname 127.0.0.1`이면 Next가 fuel proxy의
  `/`·`/statistics` rewrite(`x-middleware-rewrite: http://localhost:PORT/...`)를 다른 origin으로 보고 자기 자신에게 HTTP로 다시
  보낸다. 병렬 실행 부하에서 그 연결이 `ECONNRESET`으로 끊기면 페이지가 "Internal Server Error"가 된다(2026-11-27, 부하 중
  public-fuel-filters "중심을 정하지 못하면" 새로고침 실패). `0.0.0.0`·`localhost`·생략은 `/public/forest`로 내부 rewrite한다 — 운영
  forest-public-web(`--hostname 0.0.0.0`)은 해당 없다. `curl -sD- -o/dev/null http://localhost:12391/ | grep -i x-middleware-rewrite`가
  `/public/forest`이면 맞다.
- 키 없이 빌드하면 지도를 만들지 않아("지도 키 없음") 마커·지역 칩·지도 이동 시험 20여 건이 실패한다 — 격리 e2e는 키 빌드가 기준이다.
- 외부 요청은 `e2e/public-fuel-isolation.ts`가 막고 VWorld 배경지도 타일만 1px 성공 이미지로 채운다. 타일을 막으면 키로 빌드한
  서버에서 "지도 타일 오류" 알림이 아무 때나 요약 위에 생겨(34.5px) 위치를 재는 검사가 흔들렸다(FUEL-PUBLIC-MAP-RETRY-E2E). 타일 실패는
  `public-fuel-map.spec.ts` "배경지도를 못 그리면"만 일부러 막아 검사한다.

### 주소 갱신 격리 e2e (`ADDRESS_REFRESH_UI_E2E=1`·`ADDRESS_REFRESH_NATIVE_DELAY_E2E=1`)

`e2e/address-refresh.spec.ts`(17건)·`e2e/address-refresh-native-retry.spec.ts`(1건)는 BFF `/api/address-refresh`가 서버에서 부르는
관리 API·Dagster GraphQL까지 쓴다. `page.route`로는 서버 쪽 호출을 못 막으므로 loopback fixture 프로세스를 띄운다.
CI는 `forest-admin-isolated-e2e.yml` shard 1이 같은 빌드를 `127.0.0.1:24305`로 한 번 더 띄우고 worker 1로 순차 실행한다(2026-12-03).

| 프로세스 | 주소 | 역할 |
|---|---|---|
| `e2e/fixtures/address-refresh-fixtures.mjs` | 127.0.0.1:24302 | 가짜 관리 API `GET /v1/forest/admin/address-refresh`(토큰 `FIXTURE_ADMIN_TOKEN` 확인) |
| 〃 | 127.0.0.1:24102 | 가짜 Dagster GraphQL — 주소 갱신 BFF의 고정 문서 3개만 답하고 예약은 QUEUED로 메모리에 남김. `POST /__reset`으로 비움 |
| `e2e/fixtures/native-delay-proxy.mjs` | 127.0.0.1:24602 | `/arm` 뒤 첫 `LaunchAddressRefresh`를 12초 늦춰 24102로 전달(BFF 10초 timeout 재현) |

```bash
cd packages/kor-travel-forest-admin/frontend
NEXT_PUBLIC_VWORLD_API_KEY=e2e-dummy-key npm run build
TOKEN=$(openssl rand -hex 24)
FIXTURE_ADMIN_TOKEN=$TOKEN node e2e/fixtures/address-refresh-fixtures.mjs &
node e2e/fixtures/native-delay-proxy.mjs &
FOREST_UI_PASSWORD=e2e-pass FOREST_UI_SESSION_SECRET=<32자 이상 임의값> FOREST_ADMIN_WRITE_TOKEN=$TOKEN \
  FOREST_UI_PUBLIC_ORIGIN=http://127.0.0.1:24305 FOREST_API_INTERNAL_URL=http://127.0.0.1:24302 \
  FOREST_DAGSTER_INTERNAL_URL=http://127.0.0.1:24602 BACKEND_INTERNAL_URL=http://127.0.0.1:9 \
  npx next start --hostname 127.0.0.1 --port 24305 &
ADDRESS_REFRESH_UI_E2E=1 ADDRESS_REFRESH_NATIVE_DELAY_E2E=1 E2E_BASE_URL=http://127.0.0.1:24305 E2E_FOREST_UI_PASSWORD=e2e-pass \
  npx playwright test e2e/address-refresh --project=chromium --workers 1
```

- 두 spec이 fixture 큐와 지연 proxy를 공유한다. 예약을 만드는 두 시험은 시작할 때 `/__reset`을 부르고, worker 1로 순차 실행한다.
- 가짜 Dagster는 실제 Dagster·daemon이 아니다. 실제 native 실행 하나 공유(멱등 예약)의 원래 근거는
  [reverse-address-refresh.md](../reverse-address-refresh.md) 검증 기록이고, 이 격리 시험은 BFF·화면의 계약(재시도·재조회·중복 409·CSRF)을 지킨다.

## 실데이터 수집 검증

권장 절차:

1. 실데이터용 백엔드를 별도 포트로 띄운다.
2. `ENABLE_SCHEDULER=true`
3. `USE_SAMPLE_CLIENT_WHEN_NO_KEY=false`
4. `DATA_GO_KR_SERVICE_KEY` 설정
5. `GET /v1/forest/collector-status`에서 최근 실행 이력을 본다.
6. 검증이 끝나면 live 검증 스택을 즉시 내린다.

정상 신호:

- `scheduler_enabled=true`
- `client_mode=live`
- `status=success`
- `raw_response_count>=1`

추가 해석:

- 첫 실행에서 `snapshot_count>0`
- 이후 실행에서 `snapshot_count=0`일 수 있음
  - 원본 `observed_at`이 그대로면 중복 저장을 건너뛰기 때문
- `upstream_rate_limited=true`이면 이미 외부 API 쿼터를 소진한 상태다.
- 같은 인증키를 쓰는 live 수집기는 한 번에 하나만 유지한다.

종료 명령:

```bash
docker compose -f docker-compose.live.yml --project-name kor-travel-forest-live down
```

## WSL 테스트 기준

- 모든 테스트의 기준 환경은 `WSL2`이다.
- Windows 로컬 테스트는 지양한다.
- 1차 기준은 `WSL2` 셸에서 실행한 로컬 테스트 결과다.
- 2차 최종 기준은 `WSL2` 안에서 실행한 Docker 테스트 결과다.
- 192.168.1.14 배포는 1차/2차 테스트가 모두 통과한 뒤 진행한다.
- Windows PowerShell은 배포, 압축, 원격 실행 보조 용도로 사용할 수 있지만 테스트 기준 환경으로 보지 않는다.

## WSL Node 런타임 주의

- WSL 1차 프론트 테스트는 WSL 내부에 설치된 `node`와 `npm`으로 실행해야 한다.
- WSL의 `PATH`가 Windows 쪽 `C:\Program Files\nodejs\npm`만 가리키고 WSL 내부 `node`가 없으면 `WSL 1 is not supported. Could not determine Node.js install directory` 오류가 난다.
- 이 오류는 프론트 코드 실패가 아니라 WSL 런타임 구성 문제다.
- 이 경우 WSL 내부 Node 설치를 보완한 뒤 1차 테스트를 다시 실행한다.
