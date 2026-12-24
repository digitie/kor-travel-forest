import { expect, test, type Page } from "@playwright/test";
import { loginPassword, requireLoginPassword } from "./login-password";

const password = loginPassword;
const now = () => new Date().toISOString();

async function login(page: Page) {
  await page.route("**/forest/providers", (route) => route.fulfill({ json: { generated_at: now(), items: [{ source: "a", name: "정상 소스", mode: "scheduled", enabled: true, status: "success" }] } }));
  await page.route("**/api/ops/dagster/diagnostics", (route) => route.fulfill({ json: { data: { recent_runs: [], active_runs: [], active_limit_reached: false, schedules: [] }, meta: {} } }));
  await page.goto("/login");
  await page.getByLabel("비밀번호").fill(password!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
}

for (const width of [320, 375, 414, 768, 1440]) test(`홈과 주요 메뉴 ${width}px`, async ({ page }) => {
  test.setTimeout(90_000); requireLoginPassword();
  await page.setViewportSize({ width, height: 1000 });
  await login(page);
  await expect(page.getByRole("heading", { level: 1, name: "숲·산 - 홈", exact: true })).toBeVisible();
  await expect(page).toHaveTitle("홈 · kor-travel-forest admin");
  await expect(page.getByTestId("home-stat-sources")).toContainText("1");
  // 공통 AdminShell: 1024px 미만은 주요 메뉴를 "메뉴 열기" drawer에 둔다.
  if (width < 1024) {
    await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
    await expect(page.getByRole("dialog").getByRole("navigation", { name: "주요 메뉴" }).getByRole("link", { name: "자연휴양림", exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("dialog")).toHaveCount(0);
  }
  await expect(page.getByRole("link", { name: "통합", exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});
