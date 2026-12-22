import { defineConfig } from "@playwright/test";
import { evServer, LIVE_SPECS, LOOPBACK_HOSTS, shared } from "./playwright.shared";

// 격리 회귀: 응답을 page.route로 모의하는 spec을 로컬 `next start`(loopback)에서 돈다.
// 운영 origin에 돌리면 운영 홈·서버 렌더·실데이터가 모의와 섞여 실패한다(2026-12-03 live run 47010150206, 169 실패).
// 운영 수용 검사는 `npm run test:e2e:live`(playwright.live.config.ts).
const baseURL = new URL(shared.use.baseURL);
if (!LOOPBACK_HOSTS.includes(baseURL.hostname)) {
  throw new Error(`격리 e2e는 loopback 주소만 사용합니다(받은 값 ${baseURL.origin}). 운영·배포 검사는 npm run test:e2e:live를 쓰세요.`);
}

export default defineConfig({
  ...shared,
  testIgnore: LIVE_SPECS,
  webServer: evServer && {
    command: `node node_modules/next/dist/bin/next start --hostname ${evServer.hostname} --port ${evServer.port}`,
    wait: { stdout: /Ready in/ },
    reuseExistingServer: false,
    env: {
      FOREST_UI_MODE: "ev", FOREST_UI_PUBLIC_ORIGIN: evServer.origin,
      BACKEND_INTERNAL_URL: "http://127.0.0.1:9",
    },
  },
  reporter: [["list"], ["json", { outputFile: "test-results/forest-admin-isolated-e2e.json" }]],
});
