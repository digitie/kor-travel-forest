// SPDX-License-Identifier: GPL-3.0-or-later
import { expect, test } from "@playwright/test";

for (const width of [320, 375, 768, 1440]) test(`공통 RHF 로그인·실패 재시도·폰트 ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 900 });
  await page.goto("/login");
  const form = page.locator('[data-slot="login-form"]');
  const username = page.getByLabel("아이디", { exact: true });
  const password = page.getByLabel("비밀번호", { exact: true });
  await expect(username).toBeEnabled(); await expect(username).toHaveValue("admin");
  let attempts = 0;
  await page.route("**/api/auth/login", async (route) => {
    attempts += 1;
    await route.fulfill({ status: attempts === 1 ? 401 : 429, json: { detail: "서버 원문을 표시하면 안 됩니다." } });
  });
  await password.fill("isolated-invalid-input");
  await password.press("Enter");
  await expect(form.getByRole("alert")).toHaveText("아이디 또는 비밀번호가 올바르지 않습니다.");
  await expect(password).toHaveValue("");
  await password.fill("isolated-retry");
  await password.press("Enter");
  await expect(form.getByRole("alert")).toHaveText("로그인 시도가 너무 많습니다. 잠시 후 다시 시도해 주세요.");
  await expect(password).toHaveValue("");
  expect(attempts).toBe(2);
  await expect(page.getByText("서버 원문을 표시하면 안 됩니다.")).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  expect(await page.locator("body").evaluate((node) => getComputedStyle(node).fontFamily)).toContain("Pretendard");
  await page.screenshot({ path: `test-results/common-login-${width}.png`, fullPage: true });
});
