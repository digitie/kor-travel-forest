import { defineConfig } from "@playwright/test";
import { LIVE_SPECS, shared } from "./playwright.shared";

// 배포 수용(live) E2E: 운영 URL·실제 로그인·저장 API로만 확인하는 spec만 돈다
// (.github/workflows/forest-admin-live-e2e.yml). 목록은 playwright.shared.ts `LIVE_SPECS`.
// Firefox project는 VWorld 실제 타일 spec 전용이고 그 spec은 E2E_VWORLD_TILES=1에서만 돈다. 꺼져 있으면 project를 빼서
// Firefox 설치 없이 돌 수 있게 한다(본문 test.skip 전에 page fixture가 브라우저를 띄우기 때문).
const vworldTiles = process.env.E2E_VWORLD_TILES === "1";

export default defineConfig({
  ...shared,
  testMatch: LIVE_SPECS,
  projects: shared.projects.filter((project) => vworldTiles || project.name !== "firefox"),
});
