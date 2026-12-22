## 2026-12-23 — 발행 전 공통 패키지 시험(병합하지 않음)

- 공통 UI·tokens·toast 1.9.0과 Python 1.11.0의 제작본을 발행하기 전에 화면과 백엔드에서 시험한다.
- Node, npm, uv와 화면·백엔드 의존성을 새 공용 기준으로 맞췄다. TypeScript 6에 맞춰 `tsconfig.json`에 `types`를 적고 `baseUrl`을 지웠다.
- FastAPI가 올라가 `docs/openapi.json`의 파일 올리기 요청 하나에 `format: binary`가 붙었다. 경로와 값은 그대로다.
- 다음: 정식 적용은 발행한 뒤 별도 PR에서 한다.
