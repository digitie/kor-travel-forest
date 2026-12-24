# 시험 실행

기준 환경은 WSL2(Linux)와 Docker다. 무엇을 확인하는지는 [시험 전략](../test-strategy.md)에 있다.

## 백엔드

```bash
make backend-install
make backend-check          # openapi.json 확인과 전체 시험
```

환경 변수가 없으면 SQLite로 돌고 PostgreSQL 전용 시험은 건너뛴다. 머지하기 전에는 PostgreSQL 18에서도 돌린다. 시험이 표를 비우므로
**반드시 버릴 DB를 쓴다.**

```bash
docker run -d --name forest-test-pg -p 127.0.0.1:25432:5432 \
  -e POSTGRES_USER=forest -e POSTGRES_PASSWORD=forest -e POSTGRES_DB=forest_test postgres:18
export DATABASE_URL=postgresql+asyncpg://forest:forest@127.0.0.1:25432/forest_test
export TEST_DATABASE_URL=$DATABASE_URL KOR_TRAVEL_FOREST_TEST_DATABASE=1
cd backend
uv run --locked alembic upgrade head
uv run --locked alembic check
uv run --locked pytest tests -q
```

- DB 하나에서 시험을 두 벌 돌리지 않는다. 나눠서 돌리려면 DB를 따로 만든다.
- API나 DTO를 바꿨으면 `uv run --locked python ../scripts/export_openapi.py`로 `docs/openapi.json`을 다시 만든다.

## 관리 화면

```bash
nvm use
npm install --global "$(node -p 'require("./packages/kor-travel-forest-admin/frontend/package.json").packageManager')"
make admin-install
make admin-check            # 의존성, doctor, 단위 시험, 타입, 린트, 빌드
```

### 격리 e2e

백엔드 없이 응답을 모의한다. loopback 주소에서만 돈다.

```bash
cd packages/kor-travel-forest-admin/frontend
export E2E_FOREST_UI_PASSWORD=<시험용 비밀번호> FOREST_UI_SESSION_SECRET=<32자 이상 아무 값>
export $(node scripts/e2e-login.mjs)     # 비밀번호 해시와 새 계정 저장소
export E2E_BASE_URL=http://127.0.0.1:12405 FOREST_UI_PUBLIC_ORIGIN=http://127.0.0.1:12405
export FOREST_API_INTERNAL_URL=http://127.0.0.1:9 FOREST_OPS_LIVE_URL=ws://127.0.0.1:12552/v1/ops/live
NEXT_PUBLIC_VWORLD_API_KEY=<아무 값> npm run build
npm run start &
npm run test:e2e
```

`FOREST_OPS_LIVE_URL`이 없으면 실시간 로그 시험이 실패한다.

### 배포 확인 e2e

배포한 화면에 실제로 로그인한다. GitHub Actions의 `forest-admin-live-e2e.yml`을 손으로 실행하거나 `npm run test:e2e:live`를 쓴다. 비밀번호는
환경 변수로만 넘긴다. 관리자 비밀번호를 바꾸면 Actions secret `FOREST_ADMIN_E2E_PASSWORD`도 바꾼다. trace에는 로그인 입력이 남으므로 올리지 않는다.

UI를 바꿨으면 320, 375, 414, 768px와 넓은 화면을 함께 본다.

## 공개 지도

```bash
cd packages/kor-travel-forest-web
npm ci && npm run check:dependencies && npm run doctor && npm run lint && npm run type-check && npm test
npm run image:up            # 배포하는 이미지를 시험용 값으로 만들어 띄운다(Docker, 12407·12408)
npm run test:e2e            # 그 이미지를 연다. API와 지도 타일은 시험이 대신 답한다
npm run image:down
```

`lib/contract.test.ts`가 화면의 타입과 확대 단계를 `docs/openapi.json`, 백엔드 코드와 맞춰 본다. nginx는 `python3 scripts/gateway-probe.py`로 확인한다.

반복해서 보는 시험은 가짜 타일로 한다. VWorld의 실제 타일은 마지막 확인에만 부른다.

## gateway

```bash
python3 scripts/gateway-probe.py
```

실제 nginx 컨테이너에 설정을 넣고 열린 경로와 닫힌 경로, 토큰과 주소 거절을 확인한다.

## 실제 원천으로 수집하기

개발 PC에서 데이터셋 하나를 확인할 때만 한다. 버릴 DB와 `DATA_GO_KR_SERVICE_KEY`(숲길 지점만)를 준비하고 작업을 한 번 실행한다.

```bash
cd backend
uv run --locked dagster job execute -m app.dagster.definitions -j recreation_forest_collection_job
```

받은 수, 저장한 수, 이유별로 뺀 수가 [숲·산 원천 수집](../architecture/forest-sources.md)의 확인한 값과 비슷한지 본다. 키를 화면이나 로그에 남기지 않는다.

## 문서

링크와 운영 주소 가림은 CI의 채택 검사가 본다. 로컬에서는 common 체크아웃의 `tools/consumer_adoption.py`를 같은 인자로 돌린다.
