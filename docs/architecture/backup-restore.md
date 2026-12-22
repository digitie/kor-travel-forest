# 백업과 복원

모든 경로는 관리자 토큰(`x-forest-admin-token`, 32자 이상)이 있어야 열린다. 없거나 틀리면 404다([ADR-012](../adr/012-admin-token-for-backup-and-admin-routes.md)).
gateway는 이 경로를 열지 않고 관리 화면에도 백업 메뉴가 없다.

| 경로 | 하는 일 |
|---|---|
| `GET /v1/admin/backups` | 백업 파일 목록 |
| `POST /v1/admin/backups` | `pg_dump --format=custom --no-owner --no-acl` 실행 |
| `GET /v1/admin/backups/{filename}` | 내려받기. 안전한 파일 이름만 받는다 |
| `POST /v1/admin/backups/restore` | 올린 파일로 복원 |

## 제한

- `BACKUP_RETENTION_COUNT`(기본 14)개를 남기고 오래된 파일을 지운다. 전체 크기는 `BACKUP_STORAGE_LIMIT_BYTES`(기본 8GiB)까지다.
- 명령 하나는 `BACKUP_COMMAND_TIMEOUT_SECONDS`(기본 120초), 올리기는 `BACKUP_UPLOAD_TIMEOUT_SECONDS`(기본 600초)에서 끊는다.
- 백업과 복원은 한 번에 하나만 돈다.
- DB 비밀번호는 명령행이 아니라 환경 변수로 넘긴다.

## 복원

1. `ENABLE_SCHEDULER=true`면 409로 거절한다. 운영에서는 수집 일정을 멈춘 점검 시간에만 한다.
2. 올린 파일의 스키마 버전이 지금 코드의 버전과 다르면 거절한다.
3. 지금 DB를 먼저 백업한다.
4. `pg_restore --clean --if-exists --exit-on-error`로 덮어쓴다.
5. 운영 콘솔 원장의 식별자를 새로 만든다. 열려 있던 화면은 처음부터 다시 읽는다.

복원한 뒤 백엔드를 다시 시작하고 `/health`와 데이터셋별 마지막 성공 시각을 확인한다.

## 주기 백업

이 저장소에는 주기 백업이 없다. 주기 백업은 Manager의 백업 기능이 맡는다. Manager에서 forest를 켜기 전에는 자동 백업이 없으므로,
그 전에 중요한 변경을 할 때는 위 API나 `pg_dump`로 직접 만든다. 백업 파일은 Git에 넣지 않는다.
