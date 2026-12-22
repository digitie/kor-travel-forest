## 2026-12-17 — 관리 역할(viewer·operator·admin)

- 소유자 추가 결정(2026-12-17)에 따라 관리 경로에 역할을 더했다. 관리 BFF가 `FOREST_ADMIN_SESSION_ROLES`(기본 `admin`)를 `x-forest-admin-roles`로 싣는다. API는 토큰 판정 뒤 경로별 최소 역할을 확인하고, 부족하면 403(`ADMIN_ROLE_REQUIRED`)을 반환한다.
- 운영 overlay는 `FOREST_ADMIN_ROLES_REQUIRED=true`로 헤더 누락을 403으로 닫는다. 개발·시험은 누락을 예전 단일 관리자로 본다.
- 읽기는 viewer, 수집·보정·백업 생성·운영 콘솔 동작은 operator, 설정 쓰기·복원·백업 내려받기·강제 종료는 admin 이상을 요구한다. 로그인 기록 POST만 토큰으로 판정한다. `GET /v1/admin/me`를 추가했다.
- 다음: 공용 역할 모델(kor-travel-common) 배포 뒤 import를 바꾼다. 공용 AdminIdentity footer를 붙일 때 BFF route로 `/v1/admin/me`를 중계한다. 사용자별 역할이 필요하면 세션에 역할을 싣는다(지금은 단일 계정 env).
