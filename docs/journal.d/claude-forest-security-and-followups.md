## 2026-12-22 — 첫 배포 전 보안 갱신과 수집 후속 수정

- Next.js를 16.5.3, 공용 UI·토큰·토스트를 1.7.4, 공용 정책 기준을 common `8e981143`으로 맞췄다. cross-spawn, filelock, sharp, semver도 보안 수정 버전이다.
  Common Python은 이미 1.10.0이라 그대로다. `minimatch`는 common의 eslint 기준을 먼저 올려야 해서 남겼다. 개발 도구에서만 쓴다.
- Dependabot `ignore`의 major 제외를 `update-types`로 바꿔 보안 수정 PR을 막지 않게 했다. Next.js의 `AGENTS.md` 자동 기록과 자동 업그레이드 안내는 껐다.
