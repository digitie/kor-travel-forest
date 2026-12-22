# SKILL — kor-travel-forest 에이전트 매뉴얼

## 1. 작업 원칙

- 사용자 요청과 `AGENTS.md`를 최우선으로 따른다.
- 기존 동작·API·테스트를 먼저 확인하고, 변경 범위를 작게 유지한다.
- 운영 데이터와 비밀값을 커밋하지 않는다.
- PostgreSQL 스키마 변경은 Alembic migration, 테스트, 데이터 모델 문서를 함께 바꾼다. 첫 운영 배포 전에는 `0001_initial.py`를 고치고,
  배포 뒤에는 0001을 고치지 않고 0002부터 더한다([스키마 버전](docs/architecture/data-model.md#스키마-버전)).
- UI 변경은 모바일/데스크톱 상태와 loading/empty/error/focus 상태를 테스트한다.
- n150 작업은 `docs/runbooks/deployment.md` 현재 절차와 ADR-021을 따른다.

## 2. 계층과 책임

```text
관리 화면 (Next.js) → backend API (FastAPI) → services → SQLAlchemy → PostgreSQL
                                             └─ Dagster code-server: 정기 수집
```

- `backend/app/schemas.py`: API 계약
- `backend/app/services/source_features.py`: 데이터셋 등록과 수집 흐름
- `backend/app/services/{recreation_forests,mountain_courses,trail_points}.py`: 데이터셋별 받기와 고르기
- `backend/app/service_exports.py`: Map용 내부 내보내기
- `backend/app/services/backup_restore.py`: 백업/복원
- `backend/app/dagster/definitions.py`: 수집 일정
- `packages/kor-travel-forest-admin/frontend/lib/`: 화면의 API 호출과 데이터 변환

## 3. 데이터·시간 규칙

- DB event time은 `TIMESTAMPTZ`/SQLAlchemy timezone-aware datetime을 사용한다.
- API는 UTC ISO-8601로 응답하고 UI만 `Asia/Seoul`로 표시한다.
- 항목은 `(source, source_entity_id)`로 구분한다. 식별자와 제공자·데이터셋 이름은 Map과 같아야 한다([숲·산 원천 수집](docs/architecture/forest-sources.md)).

## 4. 구현·검증 금지 목록

1. main 직접 push 금지. feature branch + Draft PR + CI + 리뷰 후 머지한다.
2. n150 작업은 현재 배포 런북과 ADR-021의 대상·저장소·소유 범위 검사를 먼저 통과한다.
3. 백업 파일·SQLite·`.env`·API key를 git에 추가하지 않는다.
4. 무관한 파일을 `git add -A`로 stage하지 않는다.
5. API 호출을 컴포넌트에 직접 흩뿌리지 않고 화면 패키지의 `lib/` 모듈을 통한다.
6. 모바일에서 `overflow-x: hidden`을 쓰지 않는다. 필요한 영역만 `overflow-x: auto`,
   루트는 `overflow-x: clip`으로 둔다.
7. Hallmark 토큰 밖의 임의 색상·폰트·spacing을 CSS에 추가하지 않는다.
8. 관리 경로와 백업은 관리자 토큰 없이 열지 않는다([ADR-012](docs/adr/012-admin-token-for-backup-and-admin-routes.md)).
9. `python-krforest-api` 등 형제 provider 라이브러리가 이미 있는 기능을 backend 안에
   wrapper/adapter로 다시 만들지 않는다. 부족한 기능은 해당 라이브러리를 직접 고친다
   ([ADR-006](docs/adr/006-provider-library-boundary.md)).

## 5. 검증 게이트

```bash
make backend-check
make admin-check
docker compose config
python3 scripts/gateway-probe.py
```

UI를 바꿨으면 320/375/414/768px 화면도 확인한다. 실패·미검증 항목은 `docs/journal.d/<브랜치>.md`에 기록한다.

