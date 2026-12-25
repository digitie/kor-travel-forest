# kor-travel-forest

숲·산 데이터(자연휴양림, 숲길 코스와 지점)를 provider 라이브러리로 수집해 PostgreSQL에 저장하고, Map에 내부 export로
제공하는 서비스다. 관리 화면에서 수집 상태와 자료를 본다. 2026-12-23에 처음 배포했다. 공개 지도는 만들었지만 아직 띄우지 않았다.

[`kor-travel-transport`](https://github.com/digitie/kor-travel-transport)를 `bc721730`에서 복사해 만들었다. 교통·유가 기능은 모두
지웠다. 옛 이력은 transport 저장소와 이 저장소의 가져오기 커밋에서 볼 수 있다.

## 제공하는 것

| 영역 | 내용 |
|---|---|
| 자연휴양림 | 산림청 표준데이터 수집, 목록·지도, export |
| 숲길 코스 | GPX 경로 수집, 거리·고도 계산, 도형, export |
| 숲길 지점 | 100대 명산·오감만족 숲길 지점 수집, export |

원천별 규칙은 [숲·산 원천 수집](docs/architecture/forest-sources.md)에 있다. Map용 내부 export의 계약은 [내부 내보내기](docs/architecture/service-exports.md)에 있다.

## 구성

| 구성 | 위치 | Compose |
|---|---|---|
| 백엔드 API·수집(FastAPI, SQLAlchemy 2, Dagster) | `backend/` | `docker-compose.yml`, `docker-compose.shared.yml` |
| 관리 화면(Next.js) | `packages/kor-travel-forest-admin/frontend` | `docker-compose.forest-admin.yml` |
| 숲·산 공개 지도(Next.js 정적 파일, nginx) | `packages/kor-travel-forest-web` | `docker-compose.forest-public.yml` |
| PostgreSQL(개발용) | — | `docker-compose.db.yml` |

## 빠른 시작

```bash
docker compose -f docker-compose.db.yml up -d
docker compose build
docker compose up -d
```

DB 스택을 먼저 올려야 외부 네트워크 `kor-travel-forest-net`이 생긴다. API 문서는
[http://localhost:12402/docs](http://localhost:12402/docs)에서 연다. 설정 값은
[`.env.example`](.env.example)과 [`.env.prod.example`](.env.prod.example)에 있다.

## 검증

기준 환경은 WSL2와 Docker다. 명령은 [Makefile](Makefile)과 [CI](.github/workflows/ci.yml)에 있다.

```bash
make backend-install admin-install
make backend-check
make admin-check
python3 scripts/gateway-probe.py
```

## API

`/health`, `/readyz`, `/version`을 제외한 모든 경로는 `/v1` 아래에 있고 오류는 RFC 7807 `application/problem+json`이다
([ADR-005](docs/adr/005-versioned-rest-api-contract.md)). 전체 계약은 [`docs/openapi.json`](docs/openapi.json)이다.
백업·복원과 관리 API는 `X-Kor-Travel-Forest-Admin-Proxy-Secret`이 있어야 열린다
([ADR-012](docs/adr/012-admin-token-for-backup-and-admin-routes.md)).

## 배포

절차는 [배포 런북](docs/runbooks/deployment.md)에 있다. 포트는 `12401`~`12408`, 대상은 n150(amd64)이다([ADR-021](docs/adr/021-n150-amd64-host.md)).

## 문서

- [현재 상태](docs/current-state.md)
- [아키텍처](docs/architecture/architecture.md) · [데이터 모델](docs/architecture/data-model.md) · [숲·산 원천](docs/architecture/forest-sources.md) · [수집](docs/architecture/collection.md)
- [시험](docs/runbooks/testing.md) · [문제 해결](docs/runbooks/troubleshooting.md)
- [결정 목록](docs/adr/README.md) · [작업 목록](docs/tasks.md)
- [에이전트 규칙](AGENTS.md)
