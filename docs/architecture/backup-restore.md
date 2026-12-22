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

## 운영 백업

자동 백업은 없다(소유자 결정 2026-12-23). 수집으로 다시 받을 수 있는 자료라 필요할 때 손으로만 뜬다. 배포 전에도 따로 뜨지 않는다.
명령은 Manager의 [forest 등록 문서](https://github.com/digitie/kor-travel-docker-manager/blob/main/docs/forest-onboarding.md) 4절 9번에 있다. 요점은 다음과 같다.

```bash
ktdctl db-backup create forest              # 옛 백업을 지우지 않는다
ktdctl db-backup rehearse-restore forest    # 임시 DB에 복원해 보고 그 DB는 지운다
```

복원 시험은 1분 남짓 디스크를 많이 쓴다. 수집이나 배포, 다른 앱의 백업과 겹치지 않는 때에 한다.
2026-12-23에 세 데이터셋을 모두 받은 DB로 확인했다. 백업은 약 59MB에 7초, 복원은 75초 걸렸다.

백업 파일은 Git에 넣지 않는다.
