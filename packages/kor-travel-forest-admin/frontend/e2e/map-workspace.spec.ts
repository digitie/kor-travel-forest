import { disableWebGL } from "./map-initialization";
import { expect, test, type Locator, type Page } from "@playwright/test";
import { withAdminIdentity } from "./admin-identity-route";

const observedAt = "2026-10-25T01:00:00Z";
const fuel = { id: 71, kind: "fuel_station", source: "opinet_browser", provider_id: "S1", name: "시험주유소", line_names: [], address: "시험 주소", phone: "031-000-0000", latitude: 37.3, longitude: 127.1, facilities: [], updated_at: observedAt, prices: [{ product_code: "B027", price: 1705, observed_at: observedAt }] };
const metrics = { product_code: "B027", station_count: 10, average_price: 1700, minimum_price: 1600, maximum_price: 1800, price_spread: 200, standard_deviation: 50, saving_50l: 5000, cheapest_station_count: 1, cheapest_station: { name: "시험주유소", address: "시험 주소" }, generated_at: observedAt };

async function fixture(page: Page) {
  await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "isolated-e2e", url: process.env.E2E_BASE_URL ?? "http://127.0.0.1:12351", httpOnly: true, sameSite: "Strict" }]);
  await page.route("**/api/**", withAdminIdentity(async (route) => {
    const url = new URL(route.request().url()); let body: unknown = { items: [] };
    if (url.pathname.endsWith("/features/places")) {
      const items = url.searchParams.get("kind") === "fuel_station" ? [fuel] : [];
      body = { items, total: items.length, truncated: false, fuel_statistics: [metrics], fuel_prices_stale: true, fuel_prices_last_refreshed_at: observedAt };
    }
    await route.fulfill({ json: body });
  }));
}

async function clipping(locator: Locator) {
  return locator.evaluate((element) => {
    const rect = element.getBoundingClientRect();
    const visible = { left: 0, top: 0, right: innerWidth, bottom: innerHeight };
    for (let parent = element.parentElement; parent; parent = parent.parentElement) {
      const style = getComputedStyle(parent), bounds = parent.getBoundingClientRect();
      if (/auto|scroll|hidden|clip/.test(style.overflowY)) { visible.top = Math.max(visible.top, bounds.top); visible.bottom = Math.min(visible.bottom, bounds.bottom); }
      if (/auto|scroll|hidden|clip/.test(style.overflowX)) { visible.left = Math.max(visible.left, bounds.left); visible.right = Math.min(visible.right, bounds.right); }
    }
    return { fullyVisible: rect.top >= visible.top - 1 && rect.bottom <= visible.bottom + 1 && rect.left >= visible.left - 1 && rect.right <= visible.right + 1, top: rect.top, bottom: rect.bottom, clipTop: visible.top, clipBottom: visible.bottom };
  });
}

test.beforeEach(async ({ page }) => {
  test.skip(process.env.E2E_MAP_WORKSPACE !== "true", "격리 지도 작업면 UI 테스트");
  await fixture(page);
});

const routes = ["/fuel"];
for (const width of [320, 375, 1440]) for (const path of routes) test(`${path} ${width}px 남은 높이와 지도·목록 작업면`, async ({ page }, testInfo) => {
  const height = width === 320 ? 568 : width === 375 ? 812 : 900;
  await page.setViewportSize({ width, height });
  // 지도 초기화 실패 안내까지 포함한 높이를 검사한다.
  if (path === "/fuel") await disableWebGL(page);
  await page.goto(path);
  const stage = page.locator('[data-slot="map-stage"]:visible');
  await expect(stage).toBeVisible();
  const bounds = (await stage.boundingBox())!;
  await testInfo.attach("작업면 치수", { body: JSON.stringify({ path, width, height, stage: bounds }), contentType: "application/json" });
  expect(bounds.height).toBeGreaterThan(180);
  if (width === 375) expect(bounds.y).toBeLessThanOrEqual(240);
  // 남은 높이는 작업면(테두리 포함) 아래를 잰다. 작업면은 자기 1px 테두리 안에 stage가 있다.
  const workspaceBounds = (await page.locator('[data-slot="map-workspace"]:visible').boundingBox())!;
  if (width === 1440) expect(height - workspaceBounds.y - workspaceBounds.height).toBeLessThanOrEqual(24);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  if (width < 640) await expect(page.locator('[data-slot="map-filter-trigger"]')).toHaveAttribute("aria-expanded", "false");
  if (path === "/fuel") {
    const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
    await expect(summary).toContainText("1,700");
    for (const node of [summary.locator("header"), summary.locator("dl"), summary.getByRole("status"), page.locator(".map-feedback").getByRole("alert")]) {
      const bounds = await clipping(node);
      expect(bounds, JSON.stringify({ text: await node.textContent(), ...bounds })).toMatchObject({ fullyVisible: true });
    }
  }
  await page.screenshot({ path: `test-results/workspace-${testInfo.project.name}-${path.replaceAll("/", "-")}-${width}.png`, fullPage: false, animations: "disabled" });
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await expect(page.locator('[data-slot="map-stage"][data-view="list"]')).toBeVisible();
  await page.getByRole("tab", { name: "지도", exact: true }).click();
  await expect(page.locator('[data-slot="map-stage"][data-view="map"]')).toBeVisible();
});

for (const width of [414, 768]) for (const path of routes) test(`${path} ${width}px 중간 폭 치수와 대표 상세 닫기`, async ({ page }, testInfo) => {
  await page.setViewportSize({ width, height: 900 });
  await page.goto(path);
  const stage = page.locator('[data-slot="map-stage"]:visible');
  await expect(stage).toBeVisible();
  const bounds = (await stage.boundingBox())!;
  expect(bounds.height).toBeGreaterThan(300);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await testInfo.attach("작업면 치수", { body: JSON.stringify({ path, width, stage: bounds }), contentType: "application/json" });
  if (path === "/fuel") {
    await page.getByRole("tab", { name: "목록", exact: true }).click();
    const opener = page.locator(".map-place-list").getByRole("button", { name: /시험주유소/ }).first();
    await opener.click();
    const close = page.getByRole("button", { name: "상세 닫기", exact: true });
    await expect(close).toBeVisible();
    expect(await clipping(close)).toMatchObject({ fullyVisible: true });
    await close.click();
    await expect(page.getByRole("complementary", { name: "선택 장소 상세" })).toHaveCount(0);
    await expect(opener).toBeFocused();
  }
});

test.describe("터치 지도 접근", () => {
  test.use({ hasTouch: true });
  for (const width of [320, 375]) test(`유가 ${width}px 터치 컨트롤과 필수 정보`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 320 ? 568 : 812 });
    await disableWebGL(page);
    await page.goto("/fuel");
    const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
    await expect(summary).toContainText("1,700");
    if (width === 375) expect((await page.locator('[data-slot="map-stage"]:visible').boundingBox())!.y).toBeLessThanOrEqual(240);
    for (const node of [summary.locator("header"), summary.locator("dl"), summary.getByRole("status"), page.locator(".map-feedback").getByRole("alert")]) expect(await clipping(node)).toMatchObject({ fullyVisible: true });
    for (const control of [page.locator('[data-slot="map-filter-trigger"]'), page.locator('[data-slot="map-workspace-expand"]'), page.getByRole("tab", { name: "지도", exact: true }), summary.getByRole("button", { name: "지도 범위 유가 통계 안내" })]) expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });

  for (const variant of ["landscape", "text200"]) test(`유가 ${variant} 명시 확장으로 필수 정보·상세 접근`, async ({ page }, testInfo) => {
    await page.setViewportSize(variant === "landscape" ? { width: 812, height: 375 } : { width: 320, height: 568 });
    await disableWebGL(page);
    await page.goto("/fuel");
    const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
    await expect(summary).toContainText("1,700");
    if (variant === "text200") await page.addStyleTag({ content: "html { font-size: 200% !important; }" });
    const expand = page.getByRole("button", { name: "지도 크게 보기", exact: true });
    expect(await clipping(expand)).toMatchObject({ fullyVisible: true });
    await expand.click();
    const workspace = page.locator('[data-slot="map-workspace"]');
    await expect(workspace).toHaveAttribute("data-expanded", "true");
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - 유가 지도", exact: true })).not.toBeVisible();
    const essentials = [summary.locator("header"), summary.locator("dl"), summary.getByRole("status"), page.locator(".map-feedback").getByRole("alert")];
    for (const node of essentials) expect(await clipping(node), await node.textContent() ?? "").toMatchObject({ fullyVisible: true });
    await page.getByRole("tab", { name: "목록", exact: true }).click();
    await page.locator(".map-place-list").getByRole("button", { name: /시험주유소/ }).click();
    await page.getByRole("tab", { name: "지도", exact: true }).click();
    await expect(summary.getByRole("button", { name: "현재 지도 범위", exact: true })).toHaveAttribute("aria-expanded", "false");
    await expect(summary.locator("dl")).not.toBeVisible();
    for (const node of [summary.getByRole("button", { name: "현재 지도 범위", exact: true }), page.locator(".map-feedback").getByRole("alert"), page.getByRole("button", { name: "상세 닫기", exact: true })]) expect(await clipping(node), await node.textContent() ?? "").toMatchObject({ fullyVisible: true });
    const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
    // 가격 이력 조회 상태(role=status)와 함께 있을 수 있어 가격 갱신 상태만 고른다.
    const priceStatus = detail.getByRole("status").filter({ hasText: "갱신" });
    await expect(priceStatus).toContainText("26.10.25 10:00 KST");
    expect(await clipping(priceStatus)).toMatchObject({ fullyVisible: true });
    const price = detail.locator(".price-grid dd");
    await price.scrollIntoViewIfNeeded();
    expect(await clipping(price)).toMatchObject({ fullyVisible: true });
    expect(await clipping(page.getByRole("button", { name: "상세 닫기", exact: true }))).toMatchObject({ fullyVisible: true });
    await testInfo.attach("확장 작업면 치수", { body: JSON.stringify({ variant, stage: await page.locator('[data-slot="map-stage"]:visible').boundingBox(), summary: await summary.boundingBox() }), contentType: "application/json" });
    await page.screenshot({ path: `test-results/workspace-${testInfo.project.name}-${variant}-expanded.png`, animations: "disabled" });
    await detail.focus();
    await page.keyboard.press("Escape");
    await expect(detail).toHaveCount(0);
    await expect(summary.locator("dl")).toBeVisible();
    for (const node of essentials) expect(await clipping(node), await node.textContent() ?? "").toMatchObject({ fullyVisible: true });
    await expect(workspace).toHaveAttribute("data-expanded", "true");
    await page.getByRole("button", { name: "원래 화면으로", exact: true }).focus();
    await page.keyboard.press("Escape");
    await expect(workspace).toHaveAttribute("data-expanded", "false");
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - 유가 지도", exact: true })).toBeVisible();
    await expect(expand).toBeFocused();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
});

test("출처 팝업을 연 채 모바일로 바꾸면 숨은 필터에 팝업과 초점을 남기지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/fuel");
  await expect(page.getByRole("region", { name: "현재 지도 범위 유가 통계" })).toContainText("1,700");
  const source = page.getByLabel("데이터 출처", { exact: true });
  await source.click();
  await expect(page.getByRole("listbox")).toBeVisible();
  await page.setViewportSize({ width: 375, height: 812 });
  const trigger = page.locator('[data-slot="map-filter-trigger"]');
  await expect(trigger).toHaveAttribute("aria-expanded", "false");
  await expect(page.getByRole("listbox")).not.toBeVisible();
  await expect(trigger).toBeFocused();
  await trigger.click();
  await source.click();
  await expect(page.getByRole("listbox")).toBeVisible();
});
