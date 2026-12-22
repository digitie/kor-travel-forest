import { defineConfig } from "@playwright/test";
import { LIVE_SPECS, shared } from "./playwright.shared";

// 배포 수용(live) E2E: 운영 URL·실제 로그인·저장 API로만 확인하는 spec만 돈다
// (.github/workflows/forest-admin-live-e2e.yml). 목록은 playwright.shared.ts `LIVE_SPECS`.
export default defineConfig({ ...shared, testMatch: LIVE_SPECS });
