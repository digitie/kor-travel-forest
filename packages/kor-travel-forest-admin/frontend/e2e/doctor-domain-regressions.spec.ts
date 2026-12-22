import { expect, test, type Page } from "@playwright/test";

async function session(page: Page) {
  await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "isolated-domain-fixture", url: test.info().project.use.baseURL!, httpOnly: true, sameSite: "Strict" }]);
  await page.route("**://*.vworld.kr/**", route => route.abort());
}
const terminals = [
  { id: 1, terminal_id: "SEO", terminal_name: "서울", city_name: "서울", latitude: null, longitude: null, updated_at: "2026-11-11T00:00:00Z" },
  { id: 2, terminal_id: "BUS", terminal_name: "부산", city_name: "부산", latitude: null, longitude: null, updated_at: "2026-11-11T00:00:00Z" },
];

for (const width of [375, 1440]) {
  test(`버스 검색·시간표·날짜 변경 ${width}px`, async ({ page }) => {
    await session(page); await page.setViewportSize({ width, height: 900 });
    await page.route("**/api/forest/**", async route => {
      const url = new URL(route.request().url());
      const data = url.pathname.endsWith("bus/timetable")
        ? { service_date: url.searchParams.get("date"), fetched_at: new Date().toISOString(), items: [{ departure_planned_time: "235900", arrival_planned_time: "275900", departure_terminal_name: "서울", arrival_terminal_name: "검증 도착 터미널", grade_name: "우등", adult_fare: 20000 }] }
        : { items: terminals, next_offset: null };
      await route.fulfill({ json: data });
    });
    await page.goto("/bus/express");
    const filters = page.locator('[data-slot="map-filter-trigger"]');
    // ForestMap의 비동기 로드가 끝난 뒤 모바일 필터 표시 여부를 판정한다.
    await expect(filters).toBeAttached();
    if (await filters.isVisible()) await filters.click();
    await page.getByRole("button", { name: "출발·도착 검색", exact: true }).click();
    await page.getByLabel("출발 터미널", { exact: true }).fill("서울");
    await page.locator('.terminal-search').nth(0).getByRole("button", { name: /^서울/ }).click();
    await page.locator('.terminal-search').nth(1).getByRole("button", { name: /^부산/ }).click();
    await page.getByRole("button", { name: "운행편 조회", exact: true }).click();
    await page.locator('#bus-departures input[type="checkbox"]').uncheck();
    await expect(page.locator('#bus-departures')).toContainText("검증 도착 터미널");
    if (await filters.isVisible() && await filters.getAttribute("aria-expanded") === "false") await filters.click();
    const date = page.getByLabel("출발일", { exact: true });
    const next = new Date(`${await date.inputValue()}T00:00:00Z`); next.setUTCDate(next.getUTCDate() + 1);
    await date.fill(next.toISOString().slice(0, 10));
    await expect(page.locator('#bus-departures')).not.toContainText("검증 도착 터미널");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `test-results/forest-bus-${width}.png`, fullPage: true });
  });
}
