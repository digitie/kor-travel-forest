import { devices, type PlaywrightTestConfig } from "@playwright/test";

// 배포 수용(live) spec: 운영 URL·실제 로그인·저장 API로만 확인한다. `playwright.live.config.ts`만 돌리고,
// 격리 회귀(`playwright.config.ts`)에서는 뺀다. 새 live spec은 파일 이름을 `*.live.spec.ts`로 짓는다.
// 실제 외부 API를 따로 지정해야 하는 live spec(general-rail·highway-map·kakao·fuel-statistics)은 각자 환경변수가 없으면 skip한다.
export const LIVE_SPECS = ["forest-admin.spec.ts", /\.live\.spec\.ts$/, /-live\.spec\.ts$/];

export const LOOPBACK_HOSTS = ["127.0.0.1", "localhost", "[::1]"];

// 격리 CI의 지도 SDK 실행은 관리자와 같은 빌드를 별도 EV 포트에서 사용한다.
// 개별 EV 실행의 명시적 loopback 주소와 별도 Fuel 실행은 그대로 둔다.
export const evServer = process.env.E2E_MAP_SDK === "true" && process.env.E2E_PUBLIC_EV !== "true"
  && process.env.E2E_PUBLIC_FUEL !== "true" && !process.env.ADDRESS_REFRESH_UI_E2E
  ? new URL("http://127.0.0.1:19290") : undefined;

export const shared = {
  testDir: "./e2e",
  timeout: 45_000,
  fullyParallel: false,
  reporter: [["list"], ["json", { outputFile: "test-results/forest-admin-live-e2e.json" }]],
  use: { baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:12305", trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [
    { name: "chromium", use: { ...devices["Desktop Chrome"] } },
    { name: "firefox", testMatch: "vworld-tiles.live.spec.ts", use: { ...devices["Desktop Firefox"] } },
  ],
} satisfies PlaywrightTestConfig;
