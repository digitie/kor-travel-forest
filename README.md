# kor-travel-forest

숲·산 데이터(자연휴양림, 숲길 코스와 지점)를 provider 라이브러리로 수집해 PostgreSQL에 저장하고, OpenAPI와 Map·PinVi용
내부 export로 제공하는 서비스다. 유가(오피넷)는 산림 공개 화면이 생길 때까지 함께 둔다. 아직 배포된 적이 없다.

[`kor-travel-transport`](https://github.com/digitie/kor-travel-transport)를 `bc721730`에서 복사해 만들었다. 유가를 뺀 교통 기능과
그 작업 이력은 지웠다. 옛 이력은 transport 저장소와 이 저장소의 가져오기 커밋에서 볼 수 있다.

## 제공하는 것

| 영역 | 내용 |
|---|---|
| 자연휴양림 | 산림청 표준데이터 수집, 목록·지도, export |
| 숲길 코스 | GPX 경로 수집, 거리·고도 계산, 도형, export |
| 숲길 지점 | 100대 명산·오감만족 숲길 지점 수집, export |
| 유가 | 주유소·유가 수집, 통계·이력, 주변 검색, MCP |

원천별 규칙은 [숲·산 원천 수집](docs/architecture/forest-sources.md)에 있다. Map·PinVi용 내부 export는 `/v1/service/*`다.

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
[http://localhost:12402/docs](http://localhost:12402/docs)에서 연다. 기본값은 예시 데이터를 쓰며, 실제 수집에 필요한 값은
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

절차는 [배포 런북](docs/runbooks/deployment.md)에 있다. 포트는 `12401`~`12408`, 대상은 n150(amd64)이다([ADR-021](docs/adr/021-n150-amd64-host.md)).

## 문서

- [현재 상태](docs/current-state.md)
- [아키텍처](docs/architecture/architecture.md) · [데이터 모델](docs/architecture/data-model.md) · [숲·산 원천](docs/architecture/forest-sources.md) · [수집](docs/architecture/collection.md)
- [시험](docs/runbooks/testing.md) · [문제 해결](docs/runbooks/troubleshooting.md)
- [결정 목록](docs/adr/README.md) · [작업 목록](docs/tasks.md)
- [에이전트 규칙](AGENTS.md)
