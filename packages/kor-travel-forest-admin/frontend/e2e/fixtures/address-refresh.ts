import { expect, type Page } from "@playwright/test";

const base = process.env.E2E_BASE_URL ?? "http://localhost:24305";

async function login(page: Page) {
  await page.goto("/login?next=/ops/x/address-refresh");
  await page.locator('input[name="username"]').fill(process.env.E2E_UI_USER ?? "admin");
  await page.locator('input[name="password"]').fill(process.env.E2E_FOREST_UI_PASSWORD ?? "");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await page.waitForURL("**/ops/x/address-refresh");
  await expect(page.getByRole("heading", { name: "주소 갱신", exact: true })).toBeVisible();
}

// 메모리 Dagster가 이전 시험에서 남긴 대기 실행만 비운다.
async function resetQueue(page: Page) {
  const response = await page.request.post("http://127.0.0.1:24102/__reset", { maxRedirects: 0 });
  expect(response.ok()).toBe(true);
}

export const addressRefresh = { base, login, resetQueue };
