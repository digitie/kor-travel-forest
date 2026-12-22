# kor-travel-forest

국내 여행에 필요한 교통정보를 provider 라이브러리로 수집해 PostgreSQL에 저장하고, OpenAPI와 통계로 제공하는 서비스다.
[`kor-travel-transport`](https://github.com/digitie/kor-travel-transport)를 `bc721730`에서 복사해 만들었고, 공항 주차와
전기차 충전소 기능은 뺐다. 아직 배포된 적이 없다.

## 제공하는 것

| 영역 | 내용 |
|---|---|
| 항공 | 국내 공항 기준정보, 하루 출도착(실시간 조회) |
| 고속도로 | 소통·돌발 수집, 5분 통계, 지도 |
| 휴게소·졸음쉼터 | 기준정보, 유가, 음식, 추천 메뉴 |
| 철도 | 일반철도·도시철도 역, 시간표, 역 코드 매핑 |
| 버스 | 고속·시외버스 터미널과 시간표 |
| 여객선 | 항구, 시간표, 운항 상태·예보, 선박 제원 |
| 유가 | 주유소·유가 수집, 통계·이력, 주변 검색, MCP |

공휴일 조회(`/v1/holidays/summary`)와 Map·PinVi용 내부 export(`/v1/service/*`)도 제공한다.

## 구성

| 구성 | 위치 | Compose |
|---|---|---|
| 백엔드 API·수집(FastAPI, SQLAlchemy 2, Dagster) | `backend/` | `docker-compose.yml`, `docker-compose.shared.yml` |
| 관리 화면(Next.js) | `packages/kor-travel-forest-admin/frontend` | `docker-compose.forest-admin.yml` |
| 공개 유가 웹 | 위 관리 화면과 같은 이미지를 `FOREST_UI_MODE=public`으로 실행 | `docker-compose.forest-public.yml` |
| MCP 화면 | `packages/kor-travel-forest-mcp-ui` | 백엔드 이미지에 포함 |
| PostgreSQL(개발용) | — | `docker-compose.db.yml` |

공개 유가 웹은 앱 이름만 forest-public이다. 주유소·유가 데이터의 이름(`fuel_*` 표, `/v1/forest/fuel/*`)은 그대로다.

## 빠른 시작

```bash
docker compose -f docker-compose.db.yml up -d
docker compose build
docker compose up -d
```

DB 스택을 먼저 올려야 외부 네트워크 `kor-travel-forest-net`이 생긴다. API 문서는
[http://localhost:14001/docs](http://localhost:14001/docs)에서 연다. 기본값은 예시 데이터를 쓰며, 실제 수집에 필요한 값은
[`.env.example`](.env.example)과 [`.env.prod.example`](.env.prod.example)에 있다.

## 검증

기준 환경은 WSL2와 Docker다. 명령은 [Makefile](Makefile)과 [CI](.github/workflows/ci.yml)에 있다.

```bash
make backend-install forest-mcp-ui-install admin-install
make backend-check
make admin-check
python3 scripts/gateway-probe.py
```

## API

`/health`를 제외한 모든 경로는 `/v1` 아래에 있고 오류는 RFC 7807 `application/problem+json`이다
([ADR-005](docs/adr/005-versioned-rest-api-contract.md)). 전체 계약은 [`docs/openapi.json`](docs/openapi.json)이다.
백업·복원과 관리 API는 `x-forest-admin-token`이 있어야 열린다
([ADR-012](docs/adr/012-admin-token-for-backup-and-admin-routes.md)).

## 배포

절차는 [배포 런북](docs/runbooks/deployment.md)에 있다. compose의 포트는 아직 원본 `kor-travel-transport`와 같다. 같은 호스트에
올리려면 포트·도메인·DB·Manager 등록을 먼저 새로 정해야 한다.

## 문서

- [현재 상태](docs/current-state.md)
- [아키텍처](docs/architecture/architecture.md) · [데이터 모델](docs/architecture/data-model.md) · [데이터 소스](docs/architecture/data-sources.md) · [수집](docs/architecture/collection.md)
- [시험](docs/runbooks/testing.md) · [문제 해결](docs/runbooks/troubleshooting.md)
- [결정 목록](docs/adr/README.md) · [작업 목록](docs/tasks.md)
- [에이전트 규칙](AGENTS.md)
