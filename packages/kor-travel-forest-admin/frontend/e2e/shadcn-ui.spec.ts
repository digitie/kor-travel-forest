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

  test(`shadcn 지도 필터·보기 선택 유지 ${width}px`, async ({ page }) => {
    test.skip(!process.env.E2E_FOREST_UI_PASSWORD, "로그인 암호 필요");
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/login");
    await page.getByLabel("아이디").fill("admin");
    await page.getByLabel("비밀번호").fill(process.env.E2E_FOREST_UI_PASSWORD!);
    await page.getByRole("button", { name: "로그인", exact: true }).click();
    await expect(page).toHaveURL(/\/$/);
    await page.route("**://*.vworld.kr/**", (route) => route.abort());
    await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { items: [], total: 0, truncated: false } }));
    await page.goto("/fuel");
    await expect(page.getByLabel("장소 검색")).toHaveAttribute("data-slot", "input");
    await expect(page.getByLabel("표시 유종")).toHaveAttribute("role", "combobox");
    const view = page.getByRole("tablist", { name: "장소 보기", exact: true });
    const listTab = view.getByRole("tab", { name: "목록", exact: true });
    const mapTab = view.getByRole("tab", { name: "지도", exact: true });
    await listTab.click();
    await expect(listTab).toHaveAttribute("aria-selected", "true");
    await listTab.press("Space");
    await expect(listTab).toHaveAttribute("aria-selected", "true");
    await mapTab.focus();
    await page.keyboard.press("Enter");
    await expect(mapTab).toHaveAttribute("aria-selected", "true");
    await page.getByLabel("장소 검색").focus();
    const selectedColor = await mapTab.evaluate((node) => getComputedStyle(node).backgroundColor);
    const unselectedColor = await listTab.evaluate((node) => getComputedStyle(node).backgroundColor);
    expect(selectedColor).not.toBe(unselectedColor);
    expect(selectedColor).not.toBe(await page.locator("html").evaluate((node) => getComputedStyle(node).backgroundColor));
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `test-results/shadcn-map-${width}.png`, fullPage: true });
  });
}

test("리뷰 회귀: 긴 항구 이름도 모바일에서 선택 해제할 수 있다", async ({ page }) => {
  test.skip(!process.env.E2E_FOREST_UI_PASSWORD, "로그인 암호 필요");
  await page.setViewportSize({ width: 320, height: 900 });
  await page.goto("/login");
  await page.getByLabel("비밀번호").fill(process.env.E2E_FOREST_UI_PASSWORD!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  const name = "인천국제여객터미널장기주차장교통센터연안항구";
  await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { items: [{ id: 1, kind: "ferry_port", name, provider_id: "PORT1", source: "data_go_kr_maritime", line_names: [], latitude: null, longitude: null }] } }));
  await page.route("**/forest/ports/timetables?**", (route) => route.fulfill({ json: { items: [], missing_port_ids: ["PORT1"] } }));
  await page.goto("/ferry");
  // 항구 선택 체크박스는 지도 작업면의 목록 보기에 있다.
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await page.getByRole("checkbox", { name }).check();
  const remove = page.getByRole("button", { name: `${name} 선택 해제` });
  await expect(remove).toBeVisible();
  expect(await remove.evaluate((node) => { const box = node.getBoundingClientRect(); return box.left >= 0 && box.right <= innerWidth; })).toBe(true);
  expect(await remove.locator("svg").evaluate((node) => node.getBoundingClientRect().right <= innerWidth)).toBe(true);
  await remove.click();
  await expect(page.getByRole("checkbox", { name })).not.toBeChecked();
});
