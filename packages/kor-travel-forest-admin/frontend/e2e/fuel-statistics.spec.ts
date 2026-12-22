import { disableWebGL } from "./map-initialization";
import { expect, test, type Locator, type Page } from "@playwright/test";

async function openFilters(page: Page) {
  const trigger = page.locator('[data-slot="map-filter-trigger"]');
  if (await trigger.isVisible() && await trigger.getAttribute("aria-expanded") === "false") await trigger.click();
}

// 상세에는 가격 이력 조회 상태("가격 이력 불러오는 중…", role=status)도 함께 있다. 이력 요청은 이 격리 서버에서 끝나는
// 시점이 일정하지 않아 둘 다 보이는 순간이 있다(strict mode 위반·375px 간헐 실패). 가격 갱신 상태만 고른다.
const priceStatus = (detail: Locator) => detail.getByRole("status").filter({ hasText: "갱신" });

const metrics = { station_count: 12000, average_price: 1700, minimum_price: 1600, maximum_price: 1800,
  price_spread: 200, standard_deviation: 45, saving_50l: 5000, cheapest_station_count: 1,
  generated_at: "2026-10-21T01:00:00Z", cheapest_station: { name: "최저가 시험주유소", address: "서울" } };

test.beforeEach(async ({ page }) => {
  test.skip(process.env.E2E_FUEL_STATISTICS !== "true", "격리 유가 통계 UI 테스트");
  await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "isolated-e2e",
    url: process.env.E2E_BASE_URL ?? "http://127.0.0.1:12405", httpOnly: true, sameSite: "Strict" }]);
});

for (const width of [390, 1440]) {
  test(`${width}px 통계 범주·전체 유종 전환과 30일 추이`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    await page.route("**/api/forest/forest/fuel/statistics?*", async (route) => {
      const url = new URL(route.request().url());
      const label = url.searchParams.get("scope") === "highway_direction" ? "경부선 · 상행" : "전국";
      const products = url.searchParams.get("product_code") === "ALL" ? ["B027", "D047", "B034", "K015", "C004"] : [url.searchParams.get("product_code") ?? "B027"];
      await route.fulfill({ json: { generated_at: metrics.generated_at, update_pending: false,
        history_scope_key: "all", items: products.map(product_code => ({ ...metrics, product_code, scope_key: "all", label })),
        history: products.flatMap(product_code => Array.from({ length: 30 }, (_, i) => ({ product_code, day: new Date(Date.UTC(2026, 9, 1 + i)).toISOString().slice(0, 10), generated_at: metrics.generated_at, average_price: 1700 + i, minimum_price: 1600, maximum_price: 1800, station_count: 12000 }))) } });
    });
    await page.goto("/fuel/statistics");
    await expect(page.getByRole("heading", { name: "최근 30일 평균 유가 · 전국" })).toBeVisible();
    await expect(page.getByLabel("유종", { exact: true })).toHaveValue("ALL");
    await expect(page.getByRole("group", { name: /최근 30일 유종별 평균·최저·최고 유가/ })).toBeVisible();
    await expect(page.getByLabel("주유량(L)", { exact: true })).not.toBeVisible();
    await page.locator(".fuel-driving-details > summary").click();
    await expect(page.getByLabel("주유량(L)", { exact: true })).toBeVisible();
    await page.getByLabel("범위", { exact: true }).selectOption("highway_direction");
    await page.getByLabel("유종", { exact: true }).selectOption("D047");
    await expect(page.getByRole("heading", { name: "최근 30일 평균 유가 · 경부선 · 상행" })).toBeVisible();
    await expect(page.getByRole("heading", { name: "경유 · 최저가 주유소", exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}

/** 30일 페이지(2유종)와 장기 추이 API(90일·1년 day, 전체 auto→week)를 흉내 낸다. 받은 추이 query를 돌려준다. */
async function routeLongTrend(page: Page) {
  await page.route("**/api/forest/forest/fuel/statistics?*", route => route.fulfill({ json: {
    generated_at: "2026-11-26T00:17:00Z", update_pending: false, history_scope_key: "all",
    items: ["B027", "D047"].map(product_code => ({ ...metrics, product_code, scope_key: "all", label: "전국" })),
    history: [{ product_code: "B027", day: "2026-11-26", generated_at: "2026-11-26T00:17:00Z", average_price: 1700, minimum_price: 1600, maximum_price: 1800, station_count: 12000 }] } }));
  const requests: URLSearchParams[] = [];
  await page.route("**/api/forest/forest/fuel/statistics/history?*", async route => {
    const search = new URL(route.request().url()).searchParams; requests.push(search);
    const bucket = search.get("bucket") === "auto" ? "week" : "day";
    const step = bucket === "week" ? 7 : 1;
    const count = bucket === "week" ? 60 : Number(search.get("from") === "2026-08-29" ? 90 : 365);
    // 주 버킷 시작(day)은 API처럼 월요일이다. 마지막 주(2026-11-23 월)는 화요일부터 공개일(목)까지만 기록이 있다:
    // x 위치(버킷 시작)와 first_day가 다르다.
    const end = bucket === "week" ? Date.UTC(2026, 10, 23) : Date.UTC(2026, 10, 26);
    const start = end - (count - 1) * step * 86_400_000;
    const points = ["B027", "D047"].flatMap(product_code => Array.from({ length: count }, (_, i) => {
      const day = new Date(start + i * step * 86_400_000).toISOString().slice(0, 10);
      const first = bucket === "week" && i === count - 1 ? "2026-11-24" : day;
      const last = [new Date(start + (i * step + step - 1) * 86_400_000).toISOString().slice(0, 10), "2026-11-26"].sort()[0];
      const days = Math.round((Date.parse(last) - Date.parse(first)) / 86_400_000) + 1;
      return { product_code, day, first_day: first, last_day: last, day_count: days, generated_at: `${last}T00:17:00Z`,
        average_price: (product_code === "B027" ? 1700 : 1600) + Math.sin(i / 9) * 40, minimum_price: 1500, maximum_price: 1900, station_count: 12000 };
    }));
    await route.fulfill({ json: { scope: "nationwide", scope_key: "all", product_code: "ALL", source: "opinet_browser", label: "전국",
      bucket, average_method: "mean_of_daily_averages", max_points: 400, from_day: points[0].day, to_day: "2026-11-26",
      generated_at: "2026-11-26T00:17:00Z", update_pending: false, points } });
  });
  return requests;
}

for (const width of [390, 1440]) {
  test(`${width}px 기간 선택(90일·1년·전체)은 장기 추이 API를 읽어 같은 차트로 보인다`, async ({ page }) => {
    // 세 기간·표 쪽 이동·차트 hover까지 한 흐름이라 기본 45초보다 길게 둔다(부하 중 CI·WSL).
    test.setTimeout(90_000);
    await page.setViewportSize({ width, height: 1000 });
    const requests = await routeLongTrend(page);
    await page.goto("/fuel/statistics");
    await expect(page.getByRole("heading", { name: "최근 30일 평균 유가 · 전국" })).toBeVisible();
    const period = page.getByLabel("기간", { exact: true });
    if (width >= 1024) {
      // 데스크톱은 범위·유종·기간·추이 범주·새로고침이 한 줄이다(새로고침이 다음 줄로 밀리지 않는다).
      const [select, refresh] = await Promise.all([period.boundingBox(), page.getByRole("button", { name: "새로고침", exact: true }).boundingBox()]);
      expect(Math.abs((select!.y + select!.height / 2) - (refresh!.y + refresh!.height / 2))).toBeLessThan(8);
    }
    await period.selectOption("90");
    await expect(page.getByRole("heading", { name: "최근 90일 평균 유가 · 전국" })).toBeVisible();
    await expect(page.getByRole("group", { name: /최근 90일 유종별 평균·최저·최고 유가/ })).toBeVisible();
    await period.selectOption("365");
    await expect(page.getByRole("group", { name: /최근 1년 유종별 평균·최저·최고 유가/ })).toBeVisible();
    // 1년 × 2유종 = 730건은 최신 날짜부터 60행씩 쪽으로 나눈다(표준 pager는 표 위, 쪽 번호가 표 이름에 붙는다).
    await page.getByText("일별 가격 표 · 730건", { exact: true }).click();
    const yearTable = page.getByRole("table", { name: "최근 1년 유가 일별 관측값 1/13쪽" });
    await expect(yearTable.locator("tbody tr")).toHaveCount(60);
    await expect(yearTable.locator("tbody tr").first()).toContainText("2026-11-26휘발유");
    const next = page.getByRole("button", { name: "일별 가격 표 다음 페이지" });
    await next.click();
    const second = page.getByRole("table", { name: "최근 1년 유가 일별 관측값 2/13쪽" });
    await expect(second.locator("tbody tr")).toHaveCount(60);
    await expect(second.locator("tbody tr").first()).toContainText("2026-10-27휘발유");
    await expect(next).toBeFocused();
    // 넘긴 뒤 새 첫 행이 화면 안(pager 바로 아래)에 있다.
    await expect(second.locator("tbody tr").first()).toBeInViewport();
    const last = page.getByRole("button", { name: "일별 가격 표 마지막 페이지" });
    await last.click();
    await expect(page.getByRole("table", { name: "최근 1년 유가 일별 관측값 13/13쪽" }).locator("tbody tr")).toHaveCount(10);
    // 마지막 쪽에서 누른 버튼이 disabled가 되면 초점은 같은 pager의 첫 페이지 버튼으로 옮긴다(body로 떨어지지 않는다).
    await expect(page.getByRole("button", { name: "일별 가격 표 첫 페이지" })).toBeFocused();
    // 좁은 화면에서 표를 옆으로 밀어도 pager는 가로 스크롤 밖이라 제자리다.
    const scroller = page.locator(".fuel-long-trend-table .fuel-stat-table");
    // 표는 안쪽 세로 스크롤 상자에 갇히지 않는다(60행이 다 펼쳐진다).
    expect(await page.locator('.fuel-long-trend-table [data-slot="table-container"]').evaluate(element => element.scrollHeight - element.clientHeight)).toBeLessThanOrEqual(1);
    const before = (await page.getByRole("navigation", { name: "일별 가격 표 pagination" }).boundingBox())!;
    await scroller.evaluate(element => { element.scrollLeft = element.scrollWidth; });
    const after = (await page.getByRole("navigation", { name: "일별 가격 표 pagination" }).boundingBox())!;
    expect(after.x).toBe(before.x);
    // pager 버튼은 링크처럼 밑줄을 긋지 않는다(.fuel-stat-table button 규칙 밖).
    expect(await page.getByRole("button", { name: "일별 가격 표 첫 페이지" }).evaluate(element => getComputedStyle(element).textDecorationLine)).toBe("none");
    await page.getByRole("navigation", { name: "일별 가격 표 pagination" }).scrollIntoViewIfNeeded();
    await page.screenshot({ path: `test-results/fuel-statistics-table-${width}.png`, fullPage: false });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await period.selectOption("all");
    await expect(page.getByRole("heading", { name: "전체 기간 평균 유가 · 전국" })).toBeVisible();
    await expect(page.getByText("주 단위(월요일 시작)", { exact: false })).toBeVisible();
    await expect(page.getByRole("group", { name: /전체 기간 유종별 평균·최저·최고 유가/ }).locator("canvas")).toBeVisible();
    // 주 단위 점은 시작일 하루가 아니라 기록 범위·일수를 안내한다(키보드 선택 = 툴팁과 같은 문구).
    const keyboard = page.getByRole("button", { name: "전체 기간 유종별 평균·최저·최고 유가 날짜 선택" });
    await keyboard.focus();
    await keyboard.press("End");
    const chosen = page.locator(".fuel-echarts-block [role=status]").first();
    await expect(chosen).toContainText("휘발유 · 2026-11-24 → 2026-11-26 KST · 기록 3일");
    await expect(chosen).not.toContainText("2026-11-23");
    await keyboard.press("ArrowLeft");
    await expect(chosen).toContainText("휘발유 · 2026-11-16 → 2026-11-22 KST · 기록 7일");
    // 차트 위 마우스 툴팁도 같은 범위를 보인다. 마지막 점은 plot 오른쪽 끝(grid right 18px)에 있다.
    const canvas = page.getByRole("group", { name: /전체 기간 유종별 평균·최저·최고 유가/ }).locator("canvas").first();
    await canvas.scrollIntoViewIfNeeded();
    const box = (await canvas.boundingBox())!;
    await page.mouse.move(box.x + box.width - 18, box.y + box.height / 2);
    await expect(page.locator(".fuel-chart-tooltip").first()).toContainText("2026-11-24 → 2026-11-26 KST · 기록 3일");
    expect(requests.map(search => [search.get("from"), search.get("to"), search.get("bucket")])).toEqual([
      ["2026-08-29", "2026-11-26", "day"], ["2025-11-27", "2026-11-26", "day"], [null, "2026-11-26", "auto"]]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: `test-results/fuel-statistics-period-${width}.png`, fullPage: false });
  });
}

test("조회 실패와 재시도", async ({ page }) => {
  let fail = true;
  await page.route("**/api/forest/forest/fuel/statistics?*", async (route) => {
    if (fail) return route.fulfill({ status: 503, json: { detail: "unavailable" } });
    return route.fulfill({ json: { generated_at: null, update_pending: true, history_scope_key: null, items: [], history: [] } });
  });
  await page.goto("/fuel/statistics");
  await expect(page.getByRole("region", { name: "유가 통계", exact: true }).getByRole("alert")).toContainText("불러오지 못했습니다");
  fail = false;
  await page.getByRole("button", { name: "새로고침", exact: true }).click();
  await expect(page.getByText("첫 수집 완료 후 통계가 생성됩니다.", { exact: false })).toBeVisible();
});

test("지도 요약 마커 수와 독립된 범위 통계를 같은 요청으로 표시한다", async ({ page }) => {
  await page.route("**/api/forest/forest/features/places?*", async (route) => {
    expect(new URL(route.request().url()).searchParams.get("include_fuel_statistics")).toBe("true");
    return route.fulfill({ json: { items: [], total: 12000, truncated: false, clustered: true,
      kind_totals: { fuel_station: 12000 }, available_sources: ["opinet_browser"],
      clusters: [{ id: "test", longitude: 127, latitude: 37, count: 12000, kind_counts: { fuel_station: 12000 } }],
      fuel_statistics: [{ ...metrics, product_code: "B027" }] } });
  });
  await page.goto("/fuel");
  const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
  await expect(summary).toContainText("1,700");
  await summary.getByRole("button", { name: "지도 범위 유가 통계 안내" }).click();
  await expect(page.getByRole("dialog")).toContainText("12,000개 주유소");
  await expect(page.getByRole("dialog").getByText("최저가 시험주유소", { exact: true })).toBeVisible();
});

test("지도 초기화 오류는 범위 요약 바깥 위에 표시하고 목록에서는 숨긴다", async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 375, height: 812 });
  await disableWebGL(page);
  await page.route("**/api/forest/forest/features/places?*", (route) => route.fulfill({ json: { items: [], total: 0, truncated: false, fuel_statistics: [{ ...metrics, product_code: "B027" }] } }));
  await page.goto("/fuel");
  const error = page.locator(".map-feedback").getByRole("alert");
  const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
  await expect(error).toHaveText(/^지도 (키 없음|표시 불가) · 목록 보기$/);
  await expect(summary).toContainText("1,700");
  const errorBounds = await error.boundingBox();
  const summaryBounds = await summary.boundingBox();
  expect(errorBounds!.y + errorBounds!.height).toBeLessThanOrEqual(summaryBounds!.y);
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await expect(error).toHaveCount(0);
  await expect(summary).toHaveCount(0);
  await page.getByRole("tab", { name: "지도", exact: true }).click();
  await expect(error).toHaveCount(1);
  await expect(error).toBeVisible();
  await expect(summary).toBeVisible();
  await page.screenshot({ path: `test-results/compact-fuel-${testInfo.project.name}-fallback-375.png`, fullPage: true, animations: "disabled" });
});

for (const width of [375, 1440]) test(`${width}px 가격 갱신 지연은 요약 옆에 남고 재조회·실패·빈 시각을 구분한다`, async ({ page }, testInfo) => {
  await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
  const priceAt = "2026-10-20T03:10:00Z";
  const place = { id: 42, kind: "fuel_station", source: "opinet_browser", name: "지연 시험주유소", latitude: 37.5, longitude: 127.1,
    prices: [{ product_code: "B027", price: 1705, observed_at: priceAt }], line_names: [], facilities: [], updated_at: metrics.generated_at };
  let release = () => {};
  let markRequested = () => {};
  const requested = new Promise<void>((resolve) => { markRequested = resolve; });
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/forest/forest/features/places?*", async (route) => {
    const query = new URL(route.request().url()).searchParams.get("query");
    if (query === "pending") { markRequested(); await gate; return route.fulfill({ status: 503, json: { detail: "fixture failure" } }); }
    return route.fulfill({ json: { items: [place], total: 1, truncated: false,
      fuel_prices_stale: query !== "fresh", fuel_prices_last_refreshed_at: query === "unknown" ? null : priceAt,
      fuel_statistics: [{ ...metrics, product_code: "B027", generated_at: query === "unknown" ? "" : metrics.generated_at }] } });
  });
  try {
    await page.goto("/fuel");
    const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
    const stale = summary.getByRole("status");
    await expect(stale).toHaveText("갱신 지연 26.10.20 12:10 KST");
    await expect(page.locator(".map-guidance")).toHaveCount(0);
    for (const theme of ["light", "dark"]) {
      await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
      // 테마를 바꾸면 요약이 잠깐 다시 그려져(숨김) boundingBox가 null인 순간이 있다(375px 간헐). 배치가 맞을 때까지 다시 잰다.
      await expect.poll(async () => {
        const priceBounds = await summary.locator("dl").boundingBox();
        const warningBounds = await stale.boundingBox();
        if (!priceBounds || !warningBounds) return null;
        const gap = warningBounds.y - priceBounds.y - priceBounds.height;
        return { belowPrices: gap >= 0, nearPrices: gap < 10, insideViewport: warningBounds.y + warningBounds.height <= (width === 375 ? 812 : 900) };
      }).toEqual({ belowPrices: true, nearPrices: true, insideViewport: true });
      await page.screenshot({ path: `test-results/compact-fuel-${testInfo.project.name}-stale-${width}-${theme}.png`, fullPage: false, animations: "disabled" });
    }
    await summary.getByRole("button", { name: "지도 범위 유가 통계 안내" }).click();
    await expect(page.getByRole("dialog")).toContainText("판매 여부");
    await expect(page.getByRole("dialog").getByText(/^수집 기준/)).toContainText("26. 10. 21.");
    await page.keyboard.press("Escape");
    await page.getByRole("tab", { name: "목록", exact: true }).click();
    await expect(summary).toHaveCount(0);
    await expect(page.locator(".map-guidance")).toContainText("유가 갱신 지연");
    await page.locator(".map-place-list").getByRole("button", { name: /지연 시험주유소/ }).click();
    const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
    await expect(priceStatus(detail)).toHaveText("갱신 지연 26.10.20 12:10 KST");
    await page.getByRole("tab", { name: "지도", exact: true }).click();
    await expect(priceStatus(detail)).toContainText("갱신 지연");
    await openFilters(page);
    await page.getByLabel("장소 검색", { exact: true }).fill("pending");
    await requested;
    await expect(summary).toContainText("통계 조회 중");
    await expect(summary).not.toContainText("1,700");
    await expect(summary).not.toContainText("갱신 지연");
    release();
    // 한 실패는 지도 안내 하나로만 알린다(범위 요약은 글만 보인다).
    await expect(summary).toContainText("통계를 불러오지 못했습니다");
    await expect(summary.getByRole("alert")).toHaveCount(0);
    await expect(page.getByRole("alert").filter({ hasText: "조회 실패" })).toHaveCount(1);
    await expect(page.getByRole("alert").filter({ hasText: "조회 실패" })).toContainText("주유소·범위 통계 조회 실패");
    await expect(summary).not.toContainText("갱신 지연");
    await page.getByLabel("장소 검색", { exact: true }).fill("unknown");
    await expect(stale).toHaveText("갱신 지연 시각 미확인");
    await summary.getByRole("button", { name: "지도 범위 유가 통계 안내" }).click();
    await expect(page.getByRole("dialog").getByText(/^수집 기준/)).toHaveText("수집 기준 확인되지 않음");
    await page.keyboard.press("Escape");
    await page.getByLabel("장소 검색", { exact: true }).fill("fresh");
    await expect(summary).toContainText("1,700");
    await expect(summary).not.toContainText("갱신 지연");
  } finally { release(); }
});

for (const width of [375, 1440]) test(`${width}px 가격 있는 장소와 빈 통계가 함께 와도 갱신 지연을 표시한다`, async ({ page }, testInfo) => {
  await page.setViewportSize({ width, height: width === 375 ? 812 : 900 });
  const priceAt = "2026-10-20T03:10:00Z";
  const place = { id: 43, kind: "fuel_station", source: "opinet_browser", name: "통계 대기 시험주유소", latitude: 37.5, longitude: 127.1,
    prices: [{ product_code: "B027", price: 1705, observed_at: priceAt }], line_names: [], facilities: [], updated_at: priceAt };
  await page.route("**/api/forest/forest/features/places?*", (route) => route.fulfill({ json: {
    items: [place], total: 1, truncated: false, clustered: false, fuel_statistics: [], fuel_prices_stale: true,
    fuel_prices_last_refreshed_at: new URL(route.request().url()).searchParams.get("query") === "unknown" ? null : priceAt,
  } }));
  await page.goto("/fuel");
  const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
  const stale = summary.getByRole("status");
  await expect(summary).toContainText("통계 없음 · 수집 완료 후 반영됩니다.");
  await expect(stale).toHaveText("갱신 지연 26.10.20 12:10 KST");
  await expect(page.locator(".kt-map-count")).toHaveText("1건 표시");
  await expect(summary.locator("dl")).toHaveCount(0);
  for (const theme of ["light", "dark"]) {
    await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
    // 테마를 바꾸면 요약이 잠깐 다시 그려져(숨김) boundingBox가 null인 순간이 있다(375px 간헐). 다시 보일 때까지 잰다.
    await expect.poll(async () => { const bounds = await stale.boundingBox(); return bounds ? bounds.y + bounds.height : null; })
      .toBeLessThanOrEqual(width === 375 ? 812 : 900);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `test-results/compact-fuel-${testInfo.project.name}-empty-stale-${width}-${theme}.png`, fullPage: false, animations: "disabled" });
  }
  await summary.getByRole("button", { name: "지도 범위 유가 통계 안내" }).click();
  await expect(page.getByRole("dialog")).toContainText("판매 여부");
  await expect(page.getByRole("dialog")).toContainText("통계 없음");
  await page.keyboard.press("Escape");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await expect(summary).toHaveCount(0);
  await expect(page.locator(".map-guidance")).toContainText("유가 갱신 지연");
  await page.locator(".map-place-list").getByRole("button", { name: /통계 대기 시험주유소/ }).click();
  const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
  await expect(detail).toContainText("1,705원/L");
  await expect(priceStatus(detail)).toContainText("갱신 지연");
  await page.getByRole("tab", { name: "지도", exact: true }).click();
  await expect(summary.locator("dl")).not.toBeVisible();
  await expect(priceStatus(detail)).toContainText("갱신 지연");
  await openFilters(page);
  await page.getByLabel("장소 검색", { exact: true }).fill("unknown");
  await expect(stale).toHaveText("갱신 지연 시각 미확인");
  await expect(summary).toContainText("통계 없음");
  await expect(summary).not.toContainText("통계 기준");
});

test("안내를 키보드로 연 뒤 재조회·실패·성공에도 초점과 새 내용만 유지한다", async ({ page }) => {
  let release = () => {};
  let markRequested = () => {};
  const requested = new Promise<void>((resolve) => { markRequested = resolve; });
  const gate = new Promise<void>((resolve) => { release = resolve; });
  await page.route("**/api/forest/forest/features/places?*", async (route) => {
    const query = new URL(route.request().url()).searchParams.get("query");
    if (query === "pending") { markRequested(); await gate; return route.fulfill({ status: 503, json: { detail: "fixture failure" } }); }
    return route.fulfill({ json: { items: [], total: 0, fuel_statistics: [{ ...metrics, product_code: "B027", average_price: query === "success" ? 1800 : 1700 }] } });
  });
  const changeQueryWithoutMovingFocus = (value: string) => page.getByLabel("장소 검색", { exact: true }).evaluate((input, next) => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!.call(input, next);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  }, value);
  try {
    await page.goto("/fuel");
    const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
    await expect(summary).toContainText("1,700");
    const info = summary.getByRole("button", { name: "지도 범위 유가 통계 안내" });
    await info.focus(); await page.keyboard.press("Enter");
    const popup = page.getByRole("dialog");
    await popup.getByRole("link", { name: "지역·기간별 유가 통계" }).focus();
    await changeQueryWithoutMovingFocus("pending");
    await requested;
    await expect(popup).toContainText("통계 조회 중");
    await expect(popup).not.toContainText("1,700");
    const close = popup.getByRole("button", { name: "안내 닫기" });
    await expect(close).toBeFocused();
    release();
    await expect(popup).toContainText("통계를 불러오지 못했습니다");
    await expect(popup.getByRole("alert")).toHaveCount(0);
    // 한 실패는 페이지 전체에서 알림 하나다. 초점은 안내 닫기에 그대로 있다.
    await expect(page.getByRole("alert").filter({ hasText: "조회 실패" })).toHaveCount(1);
    await expect(page.getByRole("alert").filter({ hasText: "조회 실패" })).toContainText("주유소·범위 통계 조회 실패");
    await expect(popup).not.toContainText("1,700");
    await expect(close).toBeFocused();
    await changeQueryWithoutMovingFocus("success");
    await expect(popup).toContainText("1,800");
    await expect(popup).not.toContainText("1,700");
    await expect(close).toBeFocused();
    await page.keyboard.press("Escape");
    await expect(info).toBeFocused();
  } finally { release(); }
});

test.describe("터치 장기 추이 표", () => {
  test.use({ hasTouch: true });
  test("390px 장기 추이 표 pager 버튼은 44px 높이다", async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await routeLongTrend(page);
    await page.goto("/fuel/statistics");
    expect(await page.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
    await page.getByLabel("기간", { exact: true }).selectOption("365");
    await page.getByText("일별 가격 표 · 730건", { exact: true }).click();
    const nav = page.getByRole("navigation", { name: "일별 가격 표 pagination" });
    await nav.scrollIntoViewIfNeeded();
    expect((await page.locator(".fuel-long-trend-table > summary").boundingBox())!.height).toBeGreaterThanOrEqual(44);
    for (const name of ["첫 페이지", "이전 페이지", "다음 페이지", "마지막 페이지"]) {
      const box = await page.getByRole("button", { name: `일별 가격 표 ${name}` }).boundingBox();
      expect(box!.height, name).toBeGreaterThanOrEqual(44);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
});

test.describe("터치 지도 범위 요약", () => {
  test.use({ hasTouch: true });
  for (const width of [320, 375]) test(`${width}px 유종 선택은 44px이며 제목·안내와 겹치지 않는다`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width, height: 812 });
    await page.route("**/api/forest/forest/features/places?*", (route) => route.fulfill({ json: { items: [], total: 0, fuel_statistics: ["B027", "D047"].map((product_code) => ({ ...metrics, product_code })) } }));
    await page.goto("/fuel");
    const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
    const select = page.getByLabel("지도 통계 유종");
    await expect(select).toBeVisible();
    expect(await page.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
    // 재조회 중 유종 선택이 빠지면 제목 너비가 변한다. 한 프레임의 세 요소를 함께 잰다.
    const controls = summary.getByRole("heading").or(select).or(summary.getByRole("button", { name: "지도 범위 유가 통계 안내" }));
    const measure = () => controls.evaluateAll(nodes => nodes.map(node => {
      const { x, width, height } = node.getBoundingClientRect();
      return { x, width, height };
    }));
    let boxes: Awaited<ReturnType<typeof measure>> = [];
    await expect.poll(async () => {
      boxes = await measure();
      return boxes.length === 3 && boxes.every(box => box.width > 0 && box.height > 0);
    }).toBe(true);
    const [titleBox, selectBox, infoBox] = boxes;
    expect(selectBox.height).toBeGreaterThanOrEqual(44);
    expect(infoBox.width).toBeGreaterThanOrEqual(44); expect(infoBox.height).toBeGreaterThanOrEqual(44);
    expect(titleBox.x + titleBox.width).toBeLessThanOrEqual(selectBox.x);
    expect(selectBox.x + selectBox.width).toBeLessThanOrEqual(infoBox.x);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    await page.screenshot({ path: `test-results/compact-fuel-${testInfo.project.name}-touch-${width}.png`, fullPage: false, animations: "disabled" });
  });
});

for (const width of [320, 375, 1440]) test(`${width}px 지도 상부 유가 요약·메타 팝업·프로젝트 톤`, async ({ page }, testInfo) => {
  await page.setViewportSize({ width, height: 812 });
  const place = { id: 1, kind: "fuel_station", source: "opinet_browser", name: "압축 시험주유소", brand_name: "시험 브랜드", address: "서울 시험 주소", latitude: 37.5, longitude: 127.1,
    prices: [{ product_code: "B027", price: 1705, observed_at: metrics.generated_at }], line_names: [], facilities: ["셀프"], updated_at: metrics.generated_at };
  await page.route("**/api/forest/forest/features/places?*", (route) => route.fulfill({ json: { items: [place], total: 1, truncated: false, clustered: false, available_sources: [place.source],
    fuel_statistics: [{ ...metrics, product_code: "B027" }, { ...metrics, product_code: "D047", average_price: 1550 }] } }));
  await page.goto("/fuel");
  const summary = page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
  await expect(summary).toContainText("1,700");
  await page.getByLabel("지도 통계 유종").selectOption("D047");
  await expect(summary).toContainText("1,550");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await expect(summary).toHaveCount(0);
  await page.locator(".map-place-list").getByRole("button", { name: /압축 시험주유소/ }).click();
  const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
  await expect(detail).toContainText("1,705원/L");
  const address = detail.getByRole("button", { name: "주소 안내", exact: true });
  await address.click();
  await expect(page.getByRole("dialog")).toContainText("서울 시험 주소");
  await page.getByRole("dialog").getByRole("button", { name: /서울 시험 주소/ }).click();
  await expect(page.getByRole("tab", { name: "지도", exact: true })).toHaveAttribute("aria-selected", "true");
  // 주소의 지도 전환으로 목록 상세가 교체되므로 새 지도 상세의 팝업을 다시 연다.
  await expect(detail).toBeVisible();
  await address.click();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(detail).toBeVisible();
  await expect(address).toBeFocused();
  const source = detail.getByRole("button", { name: "데이터 출처 안내", exact: true });
  await source.click();
  await expect(page.getByRole("dialog")).toContainText("기준정보 반영");
  await page.keyboard.press("Escape");
  await expect(source).toBeFocused();
  const stage = page.locator(".fuel-map-stage");
  const bounds = await stage.boundingBox();
  const summaryBounds = await summary.boundingBox();
  const detailBounds = await detail.boundingBox();
  expect(summaryBounds!.y).toBeGreaterThanOrEqual(bounds!.y);
  expect(summaryBounds!.y + summaryBounds!.height).toBeLessThanOrEqual(detailBounds!.y);
  expect(detailBounds!.y + detailBounds!.height).toBeLessThanOrEqual(bounds!.y + bounds!.height);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  for (const theme of ["light", "dark"]) {
    await page.evaluate((dark) => document.documentElement.classList.toggle("dark", dark), theme === "dark");
    const palette = await page.evaluate(() => { const style = getComputedStyle(document.documentElement); return { brand: style.getPropertyValue("--brand").trim(), commonBrand: style.getPropertyValue("--kt-brand").trim(), card: style.getPropertyValue("--card").trim(), commonCard: style.getPropertyValue("--kt-surface-card").trim() }; });
    expect(palette.commonBrand).toBe(palette.brand);
    expect(palette.commonCard).toBe(palette.card);
    const expectedSurface = await page.evaluate(() => { const probe = document.createElement("span"); probe.style.backgroundColor = "var(--kt-surface-card)"; document.body.append(probe); const color = getComputedStyle(probe).backgroundColor; probe.remove(); return color; });
    await expect(page.getByLabel("장소 검색", { exact: true })).toHaveCSS("background-color", expectedSurface);
    await page.screenshot({ path: `test-results/compact-fuel-${testInfo.project.name}-${width}-${theme}.png`, fullPage: true, animations: "disabled" });
  }
});

test("추이 범주와 비교표는 지연 응답 중에도 키보드 포커스를 유지한다", async ({ page }) => {
  let gate: Promise<void> | null = null;
  let release = () => {};
  let started = () => {};
  let requested: Promise<void>;
  const hold = () => {
    gate = new Promise<void>((resolve) => { release = resolve; });
    requested = new Promise<void>((resolve) => { started = resolve; });
  };
  await page.route("**/api/forest/forest/fuel/statistics?*", async (route) => {
    const selected = new URL(route.request().url()).searchParams.get("scope_key") ?? "first";
    if (gate) { const waiting = gate; started(); await waiting; }
    return route.fulfill({ json: { generated_at: metrics.generated_at, update_pending: false,
      history_scope_key: selected, items: ["first", "second"].map((scope_key, i) => ({ ...metrics, scope_key, label: i ? "둘째" : "첫째" })),
      history: [{ day: "2026-10-21", average_price: 1700, station_count: 12000 }] } });
  });
  await page.goto("/fuel/statistics");
  const category = page.getByLabel("추이 범주", { exact: true });
  await expect(category).toBeVisible();
  hold();
  await category.focus();
  await category.selectOption("second");
  await requested!;
  await expect(category).toBeFocused();
  gate = null; release();
  await expect(page.getByRole("heading", { name: "최근 30일 평균 유가 · 둘째" })).toBeVisible();
  await expect(category).toBeFocused();
  hold();
  const row = page.getByRole("button", { name: "첫째 · 휘발유", exact: true });
  await row.click();
  await requested!;
  await expect(row).toBeFocused();
  gate = null; release();
  await expect(page.getByRole("heading", { name: "최근 30일 평균 유가 · 첫째" })).toBeVisible();
  await expect(row).toBeFocused();
});
