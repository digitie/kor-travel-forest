## 2026-12-23 — 공용 1.9.0과 의존성 기준 적용

- 두 화면의 공용 UI·tokens·toast를 1.9.0으로, Dagster를 공용 호스트와 같은 1.13.35로 올렸다. FastAPI, SQLAlchemy, uv 0.14.0, Node 26.15.1, npm 12.2.3도 공용 기준에 맞췄다. 봇 PR #28과 #47의 eslint·minimatch가 들어 있다.
- 발행 전 시험(#38)에서 확인한 변경을 가져오고, 그 뒤에 생긴 공개 지도 웹에도 같은 버전을 적용했다. TypeScript 6에 맞춰 `tsconfig.json`에 `types`를 적고 `baseUrl`을 지웠다.
- 스키마 시험이 Dagster 1.13.24에서만 버전 확인을 넘기던 부분을 지웠다.
- 필수 검사의 이름은 그대로 두었다.
