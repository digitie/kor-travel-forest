import { devices, type PlaywrightTestConfig } from "@playwright/test";

// 배포 수용(live) spec: 운영 URL·실제 로그인·저장 API로만 확인한다. `playwright.live.config.ts`만 돌리고,
// 격리 회귀(`playwright.config.ts`)에서는 뺀다. 새 live spec은 파일 이름을 `*.live.spec.ts`로 짓는다.
export const LIVE_SPECS = ["forest-admin.spec.ts", /\.live\.spec\.ts$/];

export const LOOPBACK_HOSTS = ["127.0.0.1", "localhost", "[::1]"];

export const shared = {
  testDir: "./e2e",
  timeout: 45_000,
  fullyParallel: false,
  // CI에서 `test.only`가 남아 있으면 나머지 시험이 조용히 빠진다.
  forbidOnly: Boolean(process.env.CI),
  reporter: [["list"], ["json", { outputFile: "test-results/forest-admin-live-e2e.json" }]],
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:12405", trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
  ],
} satisfies PlaywrightTestConfig;
