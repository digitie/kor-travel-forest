## 2026-12-17 — 관리자 설정 백엔드(provider 키·로그인 기록)

- 소유자 결정(2026-12-17)에 따라 `runtime_settings`·`runtime_setting_audits`·`admin_auth_events`(`0069_admin_settings`)와
  `/v1/admin/settings`(GET·PATCH), `/v1/admin/auth-events`(GET·POST)를 추가했다. 모두 기존 관리자 토큰 경로라 토큰이 없거나 틀리면 404다.
- 실효 provider 키는 DB 값이 env보다 우선한다. API는 기동·30초 주기·PATCH 직후, Dagster는 op 시작 때 읽어 같은 `Settings` 객체에
  제자리 적용한다(재시작 불필요). 응답은 `configured`+`hint`만, 감사는 `***`만 남긴다.
- 관리 BFF login/logout route가 성공·실패(사유 `invalid_credentials`·`rate_limited`·`not_configured`)를 기록한다. 기록 실패는 로그만 남긴다.
- `PUBLIC_PARKING_SERVICE_KEY`는 어느 수집기도 읽지 않아 허용 목록에서 뺐다. Fuel MCP 브라우저 VWorld 키도 뺐다.
- 다음: 공용 `@kor-travel/ui` `./settings`(common 1.5.0) 배포 뒤 설정 화면과 BFF proxy route를 붙인다. `kortravelcommon.settings`
  (common 1.7.0) 배포 뒤 DTO를 공용 타입으로 바꾼다. 로그인 기록 보존 기간을 정한다. 관리 역할(viewer·operator·admin)은 후속 PR이다.
