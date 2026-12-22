## 2026-12-22 — 주차·전기차 기능 제거와 공개 유가 웹 이름 변경

- 공항 주차(공개 웹 `frontend/` 포함), 전국 주차장, 전기차 충전소의 수집·API·화면·배포 설정·시험·현행 문서를 지웠다.
  공항 기준정보와 출도착, 고속도로, 휴게소, 철도, 버스, 여객선, 유가는 유지한다.
- 새 마이그레이션 `0073_drop_parking_ev`가 주차·전기차 표 18개와 전용 함수를 지운다. 배포한 적이 없어 되돌리기는 지원하지 않는다.
- 주차 수집이 채우던 `airports`는 API가 시작할 때 krairport 번들로 채운다. 5분 작업은 고속도로 수집과 기준정보 본문 준비만 한다.
- 공개 유가 웹의 앱 이름을 바꿨다. `docker-compose.forest-public.yml`, `forest-public-web`, `forest-public-api-gateway`,
  `deploy/forest-public`, `packages/kor-travel-forest-mcp-ui`, `/public/forest`, `FOREST_UI_MODE=public`이다. 환경변수 접두어는
  `FOREST_PUBLIC_APP_`이다. `FOREST_PUBLIC_API_PORT`와 `FOREST_PUBLIC_WEB_PORT`는 관리 화면이 이미 쓴다.
- 유가 데이터의 이름(`fuel_*` 표와 모듈, `/v1/forest/fuel/*`, `FUEL_REFRESH_*`, `FOREST_FUEL_MCP_*`)은 바꾸지 않았다.
- 공개 gateway는 출처 이름이 길어져 nginx의 기본 map 해시 버킷(64바이트)을 넘었다. 버킷을 128로 늘렸다.
- 주차·전기차만 설명하는 문서와 ADR-002·ADR-015를 지웠다. `journal.md`, `resume.md`, 기존 조각이 링크하는 21개는 본문만 지우고 원본 저장소로 가는 안내를 남겼다.
- 다음: 배포 전에 포트·도메인·DB·Manager 등록(`run_group=realtime` 상한 포함)을 정하고, common 소비자 목록에 forest를 추가한다.
