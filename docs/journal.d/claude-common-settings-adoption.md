## 2026-12-17 — 공용 설정 구역·관리 메뉴 채택(common UI 1.5.0·Python 1.7.0 후보)

- 관리 화면에 `/settings`를 추가했다. 로그인 기록은 `AuthEventTable`, 제공기관 키 상태는 읽기 전용 `SecretSettingsForm`, 키 변경은 관리자 전용 `SecretSettingsForm`으로 구성한다. 셋 다 `@kor-travel/ui/settings`의 구역이다. BFF route `/api/admin/{settings,auth-events,me}`가 세션 사용자·세션 역할·관리자 토큰을 직접 붙이고, 브라우저가 보낸 같은 이름의 헤더는 전달하지 않는다.
- 메뉴는 공용 `buildAdminMenu` 순서(홈 → 도메인 7개 → 수집 파이프라인 → 모니터링 → 앱 확장 칸 → 시스템)로 바꿨다. `운영 > API 점검`은 `시스템 > API 점검`으로 옮기고 `시스템 > 설정`을 더했다. rail은 `railTone="brand"`(자홍 330 기반 어두운 면)이고, 하단에는 `/v1/admin/me` 기반 `AdminIdentity`와 로그아웃을 둔다.
- 백엔드의 로컬 사본을 common 1.7.0 이름으로 맞췄다. `admin_roles`는 `parse_session_roles`·`parse_roles_header`·`has_role`·`role_labels`, 설정은 `secret_hint`(끝 4자, 12자 미만이면 null)과 감사 가림 `[REDACTED]`를 쓴다. 로그인 기록 id는 문자열이다. 역할 env는 `FOREST_ADMIN_SESSION_ROLES`(`roles_env_name("FOREST_")`)로 바꿨다. `/v1/admin/me`의 roles는 `{key,label}`로 응답한다.
- 다음: common UI 1.5.0·Python 1.7.0이 정식 발행되면 vendor tgz·lock 무결성·`common-artifacts.json`·Python tag pin을 바꾸고, 로컬 사본을 `kortravelcommon.admin_roles`·`kortravelcommon.settings` import로 교체한다(PR 본문 체크리스트).
