## 2026-12-18 — common py 1.8.1·ui 1.6.1·vworld-map 1.1.0 정식 고정과 채택(`claude/commonize-phase2`)

- Python `kor-travel-common[dagster,ops,reverse-address,secrets,web]`를 `py-v1.8.1` 커밋 `ca529b50`에 고정했다. 1.8.1 `secrets`
  extra가 `cryptography<51`로 풀려 임시로 내렸던 cryptography를 공용 정책 값 50.0.2로 되돌렸다(main과 같은 값).
- npm ui·tokens·toast 1.6.1은 Release asset을 받아 카탈로그(common `16147592`, `ops-console-ui-1.6.1-catalog.md`)의 SHA-256·SRI와
  대조한 뒤 common `tools/update_frontend_artifacts.py`로 관리·공개 프런트에 반영했다(공개 `parking-ui` 원본 선언 포함). 유가 MCP
  위젯은 관리 vendor tgz를 같이 쓴다. 프런트 정책 검사·Python 버전 검사·재사용 workflow 핀은 카탈로그 커밋 `16147592`로 맞췄다.
- vworld-map-web·core 1.1.0(release asset, integrity가 common 원장과 같음)과 source submodule `34b6b8be`. 관리 지도·MCP 유가 위젯의
  실패·로딩 표시를 공용 `MapStatusOverlay`·`createMapStatusFallback`(`lib/map-error-fallback.ts`)으로 바꿨다. 원본 오류는 VWorld 키가 URL
  경로에 있어 남기지 않고 code만 남긴다. 다시 시도할 수 없는 실패(키 없음·WebGL)는 목록 보기를 안내한다.
  지도 판은 범위 요약 패널에 가릴 수 있어 예전 상태줄 알림("지도 키 없음·지도 표시 불가 · 목록 보기", `.map-feedback`)을 판의
  `onFailure`로 함께 띄운다(목록 탭에서는 숨김, 지도가 열리면 지움).
- 격리 e2e의 `**/api/**` 일괄 모의가 `/api/admin/me`에도 `{items: []}`를 주어 AC-17 권한 안내가 본문 위에 떠 375px 지도 위치 검사가
  깨졌다. 제품 동작은 계약대로이고(형식 오류 → 안내), 모의를 정상 identity로 고쳤다(`e2e/admin-identity-route.ts`). 기준은 바꾸지 않았다.
- roles fail-closed(common AC-17): rail 계정·설정 구역의 관리자 판정을 공용 `useAdminRoles`·`hasAdminRole`로 바꿨다. 서버 응답은 공용
  `role_labels` 모양(`{key, label}[]`)이라 역할 키만 뽑아 공용 해석기에 넘긴다(검사는 공용). 형식 오류면 rail에 "권한 확인 불가",
  본문 위에 `AdminRolesNotice`, 키 입력 없음. 응답 전·조회 실패에는 관리자를 미리 보이지 않는다. 메뉴·쓰기 버튼은 지금도 역할로
  가리지 않는다(판정은 API 403) — 화면 쪽 메뉴 필터는 후속 과제다.
- 메뉴: 앱 전용 링크 그룹(`ops-extensions`) 이름을 `extensionsLabel` "교통 운영 도구"로 정했다(기본 "운영 도구").
- 배지: 앱 recipe(`badge-variants.ts`)를 지우고 공용 `badgeVariants`(1.6.x 상태 변형·`size`)를 쓴다. 의미가 바뀌는 것은 하나라서 그것만
  대응했다 — 공용 `destructive`는 반투명 배경이라 지도·이미지 위 대비가 바뀌고 design.md(M4/C2)가 alpha 팔레트를 금지하므로 앱의
  `destructive`를 공용 불투명판 `destructive-tint`로 보낸다. 기본 크기는 `md`(24px, 옛 높이와 같음). 모양 차이(모서리 8px·글자 13.5px,
  철도 노선 칩이 brand tint 대신 중립 secondary)는 의미를 바꾸지 않아 공용 값을 따른다. 상태색 토큰은 `--kt-*`가 앱 토큰을 가리켜 같다.
- 신선도(common #260): 운영 콘솔 데이터셋 상태를 공용 `sync_freshness.freshness_state(failing_after_failures=1)`로 바꿨다(유가 읽기
  모델 만료만 stale로 덧씌움). 경계 하나만 다르다 — 다음 예정 시각과 같은 순간은 이제 `due`(예전 `fresh`).
  `database_failure_reason`(저장 원인 코드 계약 `DATABASE_FAILURE_REASONS`)과 recovery `_failure_signature`(`Type:SQLSTATE`)는
  공용 `CauseLabeler` 어휘(`db_transient` 등)와 값이 달라 지표·저장 값이 바뀌므로 옮기지 않았다.
- task 원장: common `templates/task-ledger/forest.toml` → `docs/task-ledger.toml` + 재사용 workflow `task-ledger-check`.
- 고아 run 단일 닫기(`close_orphan_run`)는 앱 코드 변경 없이 heartbeat reaper·recovery sensor가 함께 쓴다.
- BFF(`admin-bff`)·`formatBytes`는 이 앱이 쓰지 않는다. 가림 출력 변화로 깨진 backend 시험은 없었다.
- 로그인 실패 제한(`lib/rate-limit.ts` → 공용 `admin-login-limit`) 이관은 넣지 않았다 — 기다리던 #417이 머지되지 않고 닫혔다. 별도 PR.
- 다음: 로그인 실패 제한 이관, 화면 메뉴·쓰기 버튼의 역할 필터, `proxy.ts` 세션 검증, VWorld 키 실행 시 주입(모두 별도 PR).
