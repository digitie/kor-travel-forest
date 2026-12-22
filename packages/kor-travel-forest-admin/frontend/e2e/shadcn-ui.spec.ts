// SPDX-License-Identifier: GPL-3.0-or-later
import { expect, test } from "@playwright/test";

for (const width of [320, 375, 768, 1440]) {
  test(`공통 로그인 필드와 키보드 제출 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/login");
    await expect(page.locator("[data-slot=login-form]")).toBeVisible();
    const username = page.getByLabel("아이디");
    const password = page.getByLabel("비밀번호");
    await expect(username).toHaveAttribute("data-slot", "login-username");
    await expect(password).toHaveAttribute("data-slot", "login-password");
    // @kor-travel/ui dev.9는 hydration으로 handler가 준비될 때까지 입력을 disabled로 둔다.
    await expect(password).toBeEnabled();
    await page.route("**/api/auth/login", (route) => route.fulfill({ status: 401, json: { detail: "아이디 또는 비밀번호가 올바르지 않습니다." } }));
    await password.fill("invalid-test-only");
    await password.press("Enter");
    const error = page.locator("[data-slot=login-error]");
    await expect(error).toHaveText("아이디 또는 비밀번호가 올바르지 않습니다.");
    await expect(password).toHaveAttribute("aria-describedby", (await error.getAttribute("id"))!);
    await expect(password).toHaveValue("");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}
