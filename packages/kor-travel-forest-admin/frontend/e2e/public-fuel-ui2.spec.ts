import { expect, test, type Page, type Request, type Route } from "@playwright/test";
import { isolatePublicFuel, openFuelMapTools } from "./public-fuel-isolation";

// 공개 유가(FOREST_UI_MODE=public) 소유자 요청 2026-11-23 묶음(격리 응답):
// 1) "오래됨"·"업데이트"를 유종·필터 옆 아이콘 하나로(오래됨=빨간 ClockAlert·누르면 업데이트, 최신·불가=포커스 가능한 비활성+툴팁 이유·시각)
// 2) 장소 정보 영역을 낮게, 사용자가 고른 지역 칩은 brand 색, 통계 대화상자·지역 이동 대화상자의 "해제"
// 3) 주유소 상세를 지도·목록 위에, 여러 유종이면 유종마다 시군구 등급 안내(한 번의 요청 product_grades)
// 업데이트 버튼을 누를 수 있는 경우는 서버가 갱신 경로를 설정했을 때만이다(E2E_FUEL_REFRESH=true: 하네스가 FUEL_REFRESH_* 를 준다).
// 스크린샷은 E2E_SCREENSHOT_DIR이 있으면 그곳에도 저장한다(ui2- 접두어).
const generated = "2026-11-21T22:00:00Z";
const CENTER = { longitude: 126.978, latitude: 37.5665 };
const metrics = { station_count: 29, average_price: 1883, minimum_price: 1819, maximum_price: 1998, price_spread: 179,
  standard_deviation: 40, saving_50l: 3200, cheapest_station_count: 1, generated_at: generated, cheapest_station: { name: "최저", address: "서울" } };
const catalog = { items: [
  { sido_value: "강원", sido_name: "강원", sigungu: [{ sigungu_value: "강릉시", sigungu_name: "강릉시", station_count: 87, bounds: [128.8, 37.61, 129.04, 37.9] }] },
  { sido_value: "서울", sido_name: "서울", sigungu: [
    { sigungu_value: "종로구", sigungu_name: "종로구", station_count: 20, bounds: [126.95, 37.57, 127.02, 37.6] },
    { sigungu_value: "중구", sigungu_name: "중구", station_count: 12, bounds: [126.96, 37.54, 127.02, 37.57] },
  ] },
] };
const CENTER_CHIP = { sido_value: "서울", sido_name: "서울", sigungu_value: "중구", sigungu_name: "중구", method: "nearest_station", distance_m: 200 };
const station = { id: 7, kind: "fuel_station", source: "opinet_browser", name: "중구시험주유소", brand_code: "SKE", brand_name: "SK에너지",
  latitude: CENTER.latitude, longitude: CENTER.longitude, address: "서울 중구", phone: null, line_names: [], facilities: [],
  prices: [{ product_code: "B027", price: 1819, observed_at: generated }, { product_code: "D047", price: 1760, observed_at: generated }],
  updated_at: generated };
const comparison = (scope: string, label: string, grade: string | null, gradeLabel: string | null, difference: number, price = 1819) => ({
  scope, label, station_count: scope === "sigungu" ? 29 : 500, minimum_price: 1700, average_price: price - difference, maximum_price: 2000,
  price, difference, percentile: 40, grade, grade_label: gradeLabel, sufficient: grade !== null });
const distribution = (product: string) => ({
  product_code: product, generated_at: generated, update_pending: false, minimum_sample: 3,
  sido_value: "서울", sigungu_value: "중구", sido_name: "서울", sigungu_name: "중구",
  grade_rule: [{ grade: "A+", label: "제일싸요", percentile_below: 10 }], filters_applied: [],
  sigungu: { scope: "sigungu", label: "서울 중구", station_count: 29, minimum_price: 1700, average_price: 1883, maximum_price: 2000,
    sufficient: true, bin_width: 50, histogram: [{ start: 1700, end: 1750, count: 3 }, { start: 1750, end: 1800, count: 10 }, { start: 1800, end: 2000, count: 16 }],
    quantiles: [0, 50, 100].map(percent => ({ percent, price: 1700 + percent * 3 })) },
  sido: { scope: "sido", label: "서울", station_count: 500, minimum_price: 1650, average_price: 1870, maximum_price: 2300 },
  nationwide: { scope: "nationwide", label: "전국", station_count: 10900, minimum_price: 1600, average_price: 1854, maximum_price: 2549 },
  station: { station_id: 7, name: station.name, price: product === "D047" ? 1760 : 1819, sells_product: true, products: ["B027", "D047"],
    comparisons: [comparison("sigungu", "서울 중구", "A", "저렴해요", -64), comparison("sido", "서울", "B", "평범해요", -51), comparison("nationwide", "전국", "B+", "조금 싸요", -35)],
    product_grades: [
      { ...comparison("sigungu", "서울 중구", "A", "저렴해요", -64), product_code: "B027" },
      { ...comparison("sigungu", "서울 중구", "C+", "조금 비싸요", 40, 1760), product_code: "D047" },
    ].sort((left, right) => Number(left.product_code !== product) - Number(right.product_code !== product)) },
});

async function shot(page: Page, name: string, testInfo: { outputPath: (name: string) => string }) {
  await page.screenshot({ path: testInfo.outputPath(name), animations: "disabled" });
  if (process.env.E2E_SCREENSHOT_DIR) await page.screenshot({ path: `${process.env.E2E_SCREENSHOT_DIR}/${name}`, animations: "disabled" });
}
const summaryOf = (page: Page) => page.getByRole("region", { name: "현재 지도 범위 유가 통계" });
const priceButton = (page: Page) => summaryOf(page).locator(".public-fuel-price-button");
const chip = (page: Page) => summaryOf(page).locator(".fuel-sigungu-chips .fuel-sigungu-chip:not(.fuel-sigungu-clear)");
// 칩 안에는 지역 이름과 주유소 수(small)가 있다. 이름만 본다.
const chipName = (page: Page) => chip(page).locator("> span");
// 색 토큰(--danger·--text-secondary·--brand)이 지금 화면에서 계산되는 값. 계산 색은 lab()처럼 형식이 바뀔 수 있어 같은 방식으로 계산해 비교한다.
const tokenColor = (page: Page, token: string) => page.evaluate(name => {
  const probe = document.createElement("span");
  probe.style.color = `var(${name})`;
  document.querySelector(".public-fuel-summary")!.append(probe);
  const value = getComputedStyle(probe).color;
  probe.remove();
  return value;
}, token);
const noHorizontalScroll = (page: Page) => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth);
const isDistribution = (request: Request) => new URL(request.url()).pathname.endsWith("/api/public/forest/price-distribution");

type Options = { stale?: boolean; stations?: boolean; statisticsProducts?: string[] };
async function mockFuel(page: Page, { stale = false, stations = false, statisticsProducts = ["B027", "D047"] }: Options = {}) {
  const refreshes: unknown[] = [];
  await page.route("**/api/public/forest/places?*", (route: Route) => {
    const url = new URL(route.request().url());
    const detailed = Number(url.searchParams.get("zoom")) >= 10;
    return route.fulfill({ json: {
      items: stations && detailed ? [station] : [], total: stations && detailed ? 1 : 0, truncated: false, clustered: false, available_sources: [],
      fuel_statistics: statisticsProducts.map(product_code => ({ ...metrics, product_code,
        ...(product_code === "D047" && { average_price: 1760, minimum_price: 1700 }),
      })),
      fuel_prices_stale: stale, fuel_prices_last_refreshed_at: generated,
      fuel_viewport_sigungu: [{ sido_value: "서울", sido_name: "서울", sigungu_value: "중구", sigungu_name: "중구", station_count: 1 }],
      fuel_viewport_sigungu_total: 1,
      ...(url.searchParams.has("center_longitude") ? { fuel_center_sigungu: CENTER_CHIP } : {}),
    } });
  });
  await page.route("**/api/public/forest/area-catalog", (route: Route) => route.fulfill({ json: catalog }));
  await page.route("**/api/public/forest/price-distribution?*", (route: Route) =>
    route.fulfill({ json: distribution(new URL(route.request().url()).searchParams.get("product_code") ?? "B027") }));
  await page.route("**/api/public/forest/stations/*/price-history?*", (route: Route) => route.fulfill({ json: {
    station_id: 7, source: "opinet_browser", window: { from_at: "2026-10-23T00:00:00Z", to_at: generated }, items: [], latest_prices: [], next_cursor: null,
  } }));
  await page.route("**/api/public/forest/refresh", (route: Route) => {
    refreshes.push(route.request().postDataJSON());
    return route.fulfill({ json: { results: [{ station_id: 7, status: "updated" }] } });
  });
  return refreshes;
}

test.beforeEach(async ({ page }) => {
  test.skip(process.env.E2E_PUBLIC_FUEL !== "true", "공개 유가(FOREST_UI_MODE=public) 격리 UI 테스트");
  await isolatePublicFuel(page);
});

const at = (width: number) => ({ width, height: width < 1000 ? 844 : 900 });
const STATION_VIEW = `/?longitude=${CENTER.longitude}&latitude=${CENTER.latitude}`;

for (const width of [320, 390, 1440]) {
  test(`${width}px 가격 아이콘 하나: 오래됨은 빨간 시계로 유종·필터 옆에서 눌러 업데이트한다`, async ({ page }, testInfo) => {
    const refreshes = await mockFuel(page, { stale: true, stations: true });
    await page.setViewportSize(at(width));
    await page.goto(STATION_VIEW);
    const summary = summaryOf(page);
    await expect(summary).toContainText("1,883");
    // 따로 있던 "오래됨" 글자·"업데이트" 버튼·지도 위 업데이트 버튼은 없다.
    await expect(summary.getByText("오래됨", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "업데이트", exact: true })).toHaveCount(0);
    await expect(page.locator(".public-fuel-map-refresh")).toHaveCount(0);
    const button = priceButton(page);
    await expect(button).toHaveCount(1);
    await expect(button).toHaveAttribute("data-stale", "true");
    // 빨간(--danger) 아이콘.
    expect(await button.evaluate(node => getComputedStyle(node).color)).toBe(await tokenColor(page, "--danger"));
    // 유종·필터와 같은 줄 오른쪽에 붙어 있다.
    const [buttonBox, filterBox, summaryBox] = [(await button.boundingBox())!, (await summary.locator(".public-fuel-filter-trigger").boundingBox())!, (await summary.boundingBox())!];
    expect(Math.abs((buttonBox.y + buttonBox.height / 2) - (filterBox.y + filterBox.height / 2))).toBeLessThanOrEqual(2);
    expect(buttonBox.x).toBeGreaterThanOrEqual(filterBox.x + filterBox.width);
    expect(buttonBox.x - (filterBox.x + filterBox.width)).toBeLessThanOrEqual(12);
    expect(buttonBox.x + buttonBox.width).toBeLessThanOrEqual(summaryBox.x + summaryBox.width);
    expect(buttonBox.width).toBeGreaterThanOrEqual(44); expect(buttonBox.height).toBeGreaterThanOrEqual(44);
    expect(await noHorizontalScroll(page)).toBe(true);
    if (process.env.E2E_FUEL_REFRESH === "true") {
      await expect(button).toHaveAccessibleName("가격 오래됨 · 지도 범위 유가 업데이트");
      await button.hover();
      await expect(page.getByRole("tooltip")).toContainText("마지막 가격 갱신 26.11.22 07:00 KST");
      await shot(page, `ui2-price-stale-${width}.png`, testInfo);
      await button.click();
      await expect.poll(() => refreshes.length).toBe(1);
      expect(refreshes[0]).toMatchObject({ viewport: { product_codes: [] } });
    } else {
      await expect(button).toHaveAttribute("aria-disabled", "true");
      await shot(page, `ui2-price-stale-${width}.png`, testInfo);
    }
  });

  test(`${width}px 가격이 최신이면 회색 시계의 비활성 단추: 포커스·툴팁으로 이유와 갱신 시각을 알린다`, async ({ page }, testInfo) => {
    const refreshes = await mockFuel(page, { stale: false, stations: true });
    await page.setViewportSize(at(width));
    await page.goto(STATION_VIEW);
    const button = priceButton(page);
    await expect(button).toHaveAttribute("aria-disabled", "true");
    await expect(button).not.toHaveAttribute("data-stale");
    await expect(button).toHaveAccessibleName("가격 최신 · 업데이트할 수 없음: 가격이 최신이라 업데이트할 필요가 없습니다");
    // 회색(--text-secondary) 아이콘.
    expect(await button.evaluate(node => getComputedStyle(node).color)).toBe(await tokenColor(page, "--text-secondary"));
    // 키보드로 닿는다(native disabled가 아님). 포커스하면 툴팁에 이유와 마지막 가격 갱신 시각.
    await button.focus();
    await expect(button).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(page.getByRole("tooltip")).toContainText("가격이 최신이라 업데이트할 필요가 없습니다");
    await expect(page.getByRole("tooltip")).toContainText("마지막 가격 갱신 26.11.22 07:00 KST");
    expect(refreshes).toHaveLength(0);
    // 툴팁은 열린 채 화면에 보인다(누른 뒤 바로 닫히지 않는다: 두 프레임 뒤에도 보인다).
    await expect(page.locator('[data-slot="tooltip-content"]')).toBeVisible();
    await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
    await expect(page.locator('[data-slot="tooltip-content"]')).toBeVisible();
    await shot(page, `ui2-price-fresh-tip-${width}.png`, testInfo);
    // 마우스로 눌러도 업데이트하지 않는다(aria-disabled라 Playwright 활성 검사를 건너뛰고 누른다).
    await button.click({ force: true });
    expect(refreshes).toHaveLength(0);
  });

  test(`${width}px 장소 정보 영역은 낮고, 고른 지역 칩은 brand 색이며 통계·지역 이동 대화상자의 '해제'로 자동 지역으로 돌아간다`, async ({ page }, testInfo) => {
    await mockFuel(page);
    await page.setViewportSize(at(width));
    await page.goto(STATION_VIEW);
    const summary = summaryOf(page);
    await expect(chipName(page)).toHaveText("서울 중구");
    await expect(summary.locator(".fuel-sigungu-chips")).toHaveAttribute("aria-label", "지도 중심 지역 가격 통계");
    // 유종마다 이름·평균·최저를 한 덩어리로: PC·390px은 한 줄, 더 좁은 화면도 두 줄을 넘지 않는다(예전: 이름 줄 + 값 줄 + 여백).
    // 지도가 첫 이동을 알리면 같은 화면을 다시 조회한다(그동안 "통계 조회 중"). 값이 그려진 한 순간에 행과 요약 높이를 함께 잰다.
    let measured = { rows: [] as number[], summary: 0 };
    await expect.poll(async () => {
      measured = await summary.evaluate(node => ({
        rows: [...node.querySelectorAll(".public-fuel-summary-product")].map(row => row.getBoundingClientRect().height),
        summary: node.getBoundingClientRect().height,
      }));
      return measured.rows.length;
    }, { timeout: 15_000 }).toBe(2);
    for (const height of measured.rows) expect(height).toBeLessThanOrEqual(width >= 1024 || width === 390 ? 28 : 48);
    const summaryHeight = measured.summary;
    expect(summaryHeight, `요약 높이 ${summaryHeight}`).toBeLessThanOrEqual(width <= 320 ? 230 : 190);
    const autoBackground = await chip(page).evaluate(node => getComputedStyle(node).backgroundColor);
    await shot(page, `ui2-summary-auto-chip-${width}.png`, testInfo);
    // 지역 이동: 고른 지역이 없으면 해제가 없다.
    const opener = page.getByRole("button", { name: "지역 이동" });
    await openFuelMapTools(page);
    await opener.click();
    const picker = page.getByRole("dialog", { name: "지역 이동" });
    await expect(picker.getByRole("button", { name: /해제/ })).toHaveCount(0);
    await picker.getByRole("radio", { name: "종로구" }).check();
    await picker.getByRole("button", { name: "서울 종로구 지역으로 이동" }).click();
    await expect(picker).toHaveCount(0);
    // 고른 지역 칩은 brand 색(채움·테두리)으로 자동 칩과 다르다.
    await expect(chipName(page)).toHaveText("서울 종로구");
    await expect(chip(page)).toHaveAttribute("data-basis", "selected");
    const [selectedBackground, selectedColor, selectedBorder] = await chip(page).evaluate(node => {
      const style = getComputedStyle(node);
      return [style.backgroundColor, style.color, style.borderTopColor];
    });
    expect(selectedBackground).not.toBe(autoBackground);
    expect(selectedColor).toBe(await tokenColor(page, "--brand"));
    expect(selectedBorder).toBe(selectedColor);
    await shot(page, `ui2-summary-selected-chip-${width}.png`, testInfo);
    // 통계 대화상자의 해제: 선택을 풀고 닫힌다(자동 지도 중심 칩으로).
    await chip(page).click();
    const stats = page.getByRole("dialog", { name: /서울 종로구/ });
    const release = stats.getByRole("button", { name: /해제/ });
    await expect(release).toHaveText("해제");
    await shot(page, `ui2-stats-dialog-release-${width}.png`, testInfo);
    await release.click();
    await expect(stats).toHaveCount(0);
    await expect(chipName(page)).toHaveText("서울 중구");
    await expect(summary.locator(".fuel-sigungu-chips")).toHaveAttribute("aria-label", "지도 중심 지역 가격 통계");
    // 지역 이동 대화상자의 해제: 고른 지역이 있을 때만 확인 버튼 바로 옆.
    await openFuelMapTools(page);
    await opener.click();
    await picker.getByRole("radio", { name: "종로구" }).check();
    await picker.getByRole("button", { name: "서울 종로구 지역으로 이동" }).click();
    await expect(chipName(page)).toHaveText("서울 종로구");
    await openFuelMapTools(page);
    await opener.click();
    const pickerRelease = picker.getByRole("button", { name: /해제/ });
    await expect(pickerRelease).toBeVisible();
    const confirm = picker.getByRole("button", { name: "서울 종로구 지역으로 이동" });
    // 확인 버튼 바로 앞(같은 묶음, DOM 순서로 이웃)이고 화면에서도 확인 버튼 옆(같은 줄 왼쪽, 또는 줄이 바뀌면 바로 위 줄 끝)이다.
    expect(await picker.locator(".fuel-region-actions > button").evaluateAll(nodes => nodes.map(node => node.textContent))).toEqual(["취소", "해제", "서울 종로구"]);
    expect(await pickerRelease.evaluate(node => node.nextElementSibling?.textContent)).toBe("서울 종로구");
    const [releaseBox, confirmBox] = [(await pickerRelease.boundingBox())!, (await confirm.boundingBox())!];
    const sameRow = Math.abs(releaseBox.y - confirmBox.y) <= 2;
    expect(sameRow ? confirmBox.x - (releaseBox.x + releaseBox.width) : confirmBox.y - (releaseBox.y + releaseBox.height)).toBeLessThanOrEqual(12);
    expect(sameRow ? releaseBox.x < confirmBox.x : releaseBox.y < confirmBox.y).toBe(true);
    await picker.evaluate(node => Promise.all(node.getAnimations({ subtree: true }).map(animation => animation.finished)));
    await shot(page, `ui2-picker-release-${width}.png`, testInfo);
    await pickerRelease.click();
    await expect(picker).toHaveCount(0);
    await expect(chipName(page)).toHaveText("서울 중구");
    await expect(chip(page)).toHaveAttribute("data-basis", "center");
    expect(await noHorizontalScroll(page)).toBe(true);
  });

  test(`${width}px 주유소 상세: 지도·목록·확대 버튼 위에 표시, 유종마다 가격과 시군구 등급 안내(요청 한 번)`, async ({ page }, testInfo) => {
    await mockFuel(page, { stations: true });
    await page.setViewportSize(at(width));
    const distributionRequests: string[] = [];
    page.on("request", request => { if (isDistribution(request)) distributionRequests.push(request.url()); });
    await page.goto(STATION_VIEW);
    const marker = page.getByRole("button", { name: /중구시험주유소.*상세 보기/ });
    await expect(marker).toBeVisible({ timeout: 20_000 });
    await marker.click();
    const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
    await expect(detail).toBeVisible();
    const prices = detail.locator(".public-fuel-current-prices");
    await expect(prices.locator("> div")).toHaveCount(2);
    await expect(prices.locator("> div").nth(0)).toContainText("휘발유");
    await expect(prices.locator("> div").nth(0).locator(".fuel-product-grade")).toContainText("A 저렴해요");
    await expect(prices.locator("> div").nth(1)).toContainText("경유");
    await expect(prices.locator("> div").nth(1).locator(".fuel-product-grade")).toContainText("C+ 조금 비싸요");
    // 지금 유종(휘발유)은 시군구·시도·전국 상세 등급을 그대로 보인다.
    const grades = detail.getByRole("region", { name: "휘발유 가격 비교" });
    await expect(grades.locator(".fuel-grade[data-scope]")).toHaveCount(3);
    // 유종별 등급 때문에 요청을 늘리지 않는다: 가격 분포는 주유소당 한 번.
    expect(distributionRequests.filter(url => url.includes("station_id=7"))).toHaveLength(1);
    const logo = (await detail.locator(".fuel-detail-heading .fuel-brand-icon").boundingBox())!;
    expect([logo.width, logo.height]).toEqual([40, 24]);
    const name = detail.getByRole("heading", { name: station.name, exact: true });
    const price = detail.locator(".fuel-popup-price-summary");
    await expect(price).toHaveText("휘 1819원 (A)");
    const titleBox = (await name.boundingBox())!;
    const priceBox = (await price.boundingBox())!;
    expect(priceBox.y).toBeGreaterThanOrEqual(titleBox.y + titleBox.height - 1);
    expect(priceBox.y - (titleBox.y + titleBox.height)).toBeLessThan(12);
    const lineCount = await price.evaluate(el => {
      const range = document.createRange();
      range.selectNodeContents(el);
      return new Set(Array.from(range.getClientRects(), rect => Math.round(rect.y + rect.height / 2))).size;
    });
    expect(lineCount).toBe(1);
    // 가장 긴 가격 표기(LPG·A+)도 닫기 버튼과 겹치지 않고, 긴 지역 이름의 가격 분포 버튼도 상세를 넘지 않는다.
    const fits = await detail.evaluate(panel => {
      const price = panel.querySelector<HTMLElement>(".fuel-popup-price-summary")!, pill = panel.querySelector<HTMLElement>(".fuel-grade-open")!;
      const label = [...pill.querySelectorAll("*")].flatMap(node => [...node.childNodes]).concat([...pill.childNodes]).find(node => node.nodeType === Node.TEXT_NODE && node.textContent!.trim())!;
      const before = [price.innerHTML, label.textContent] as const;
      price.textContent = "LPG 1099원 (A+)"; label.textContent = "창원시 마산합포구 가격 분포";
      const range = document.createRange(); range.selectNodeContents(price);
      const closeLeft = panel.querySelector('button[aria-label="상세 닫기"]')!.getBoundingClientRect().left;
      const body = panel.querySelector(".kt-map-detail-body")!;
      const result = { price: range.getBoundingClientRect().right <= closeLeft, pill: pill.getBoundingClientRect().right <= body.getBoundingClientRect().right && body.scrollWidth <= body.clientWidth };
      price.innerHTML = before[0]; label.textContent = before[1];
      return result;
    });
    expect(fits).toEqual({ price: true, pill: true });
    // 실제로 겹치는 픽셀에서 상세가 지도의 확대 단추와 목록보다 앞에 그려지고 입력을 받는다.
    // PC 상세는 내용 높이만큼이라, 낮은 창에서 실제로 겹치게 한 뒤 확인한다.
    if (width >= 1024) await page.setViewportSize({ width, height: 600 });
    for (const underneath of [".maplibregl-ctrl-zoom-in", ".fuel-station-panel"]) {
      await expect.poll(() => detail.evaluate((panel, selector) => {
        const rect = panel.getBoundingClientRect();
        const other = document.querySelector(selector)?.getBoundingClientRect();
        if (!other) return false;
        const left = Math.max(rect.left, other.left), right = Math.min(rect.right, other.right);
        const top = Math.max(rect.top, other.top), bottom = Math.min(rect.bottom, other.bottom);
        return right > left && bottom > top && panel.contains(document.elementFromPoint((left + right) / 2, (top + bottom) / 2));
      }, underneath), { message: `상세가 ${underneath} 위에 있어야 합니다` }).toBe(true);
    }
    expect(await noHorizontalScroll(page)).toBe(true);
    await shot(page, `ui2-station-detail-${width}.png`, testInfo);
    await page.keyboard.press("Escape");
    await expect(detail).toHaveCount(0);
    await expect(marker).toBeFocused();
  });
}

test.describe("320×568 주유소 위치 이동", () => {
  test.use({ viewport: { width: 320, height: 568 }, hasTouch: true, reducedMotion: "reduce" });

  test("전체 유종 통계를 표시한 지도에서 이동한 마커를 한 번 탭하면 상세가 열린다", async ({ page }) => {
    await mockFuel(page, { stations: true, statisticsProducts: ["B027", "D047", "B034", "K015", "C004"] });
    await page.route("**/api/public/forest/nearby", route => route.fulfill({ json: {
      collection: { status: "ready", stale: false },
      products: [{ product_code: "B027", station_count: 1, ranked_stations: [{
        station_key: String(station.id), name: station.name, address: station.address, ...CENTER, price: 1819, distance_m: 180,
      }] }],
    } }));
    await page.goto(`/?longitude=${CENTER.longitude + 0.002}&latitude=${CENTER.latitude}`);
    await expect(summaryOf(page).locator(".public-fuel-summary-product")).toHaveCount(5);

    const centerAction = page.getByRole("button", { name: `${station.name} 지도 위치로 이동`, exact: true });
    const centeredRanking = page.waitForResponse(response => {
      if (!response.url().endsWith("/api/public/forest/nearby")) return false;
      // 직전 위치(경도 +0.002)와 주유소를 함께 담으므로 중심은 둘 사이다.
      const query = response.request().postDataJSON();
      return Math.abs(query.longitude - CENTER.longitude - 0.001) < 0.0001;
    });
    await Promise.all([centeredRanking, centerAction.tap()]);

    const marker = page.getByRole("button", { name: /중구시험주유소.*상세 보기/ });
    await expect(marker).toHaveAttribute("aria-pressed", "true");
    const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
    await expect(detail).toHaveCount(0);
    // 마커의 DOM 위치가 유효해도 통계 패널이 같은 픽셀을 덮으면 실제 터치는 패널에 전달된다.
    const point = await marker.evaluate(node => {
      const rect = node.getBoundingClientRect();
      const x = rect.left + rect.width / 2, y = rect.top + rect.height / 2;
      return { x, y, receivesPointer: node.contains(document.elementFromPoint(x, y)) };
    });
    expect(point.receivesPointer, "이동한 마커의 중앙이 통계 패널에 가려지지 않아야 합니다").toBe(true);
    await page.touchscreen.tap(point.x, point.y);
    await expect(detail.getByRole("heading", { name: station.name, exact: true })).toBeVisible();
  });
});

test("활성 유종이 경유이면 이름 아래에 경유 가격과 경유의 시군구 등급만 표시한다", async ({ page }) => {
  await mockFuel(page, { stations: true });
  await page.setViewportSize(at(390));
  await page.goto(`${STATION_VIEW}&product=D047`);
  await page.getByRole("button", { name: /중구시험주유소.*상세 보기/ }).click();
  const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
  await expect(detail.locator(".fuel-popup-price-summary")).toHaveText("경 1760원 (C+)");
});

test("390px 필터를 켠 동안 오래된 가격 아이콘은 비활성이고 이유를 알린다", async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem("forest.public-fuel.filters", JSON.stringify({ self_only: true })));
  const refreshes = await mockFuel(page, { stale: true, stations: true });
  await page.setViewportSize(at(390));
  await page.goto(STATION_VIEW);
  const button = priceButton(page);
  await expect(button).toHaveAttribute("data-stale", "true");
  await expect(button).toHaveAttribute("aria-disabled", "true");
  const expected = process.env.E2E_FUEL_REFRESH === "true" ? "필터를 켠 동안은 지도 범위 업데이트를 할 수 없습니다" : "이 화면에서는 유가 업데이트를 쓸 수 없습니다";
  await expect(button).toHaveAccessibleName(new RegExp(`가격 오래됨 · 업데이트할 수 없음: ${expected}`));
  // 조회가 끝나 요약 높이가 바뀌는 동안(요약 영역 스크롤)에는 Radix가 툴팁을 닫는다. 조회가 끝나 값이 그려진 뒤에 누른다.
  await expect(summaryOf(page)).toHaveAttribute("aria-busy", "false");
  await expect(summaryOf(page)).toContainText("1,760");
  await expect(summaryOf(page).getByRole("group", { name: "지도 중심 지역 가격 통계" })).toBeVisible();
  // aria-disabled 단추라 force 클릭(좌표)이다. 머리 줄이 자리를 잡는 순간에 누르면 빗나갈 수 있어, 툴팁이 없을 때만 다시 누른다
  // (열린 툴팁은 고정이라 다시 누르면 닫힌다).
  await expect(async () => {
    if (!(await page.getByRole("tooltip").isVisible())) await button.click({ force: true });
    await expect(page.getByRole("tooltip")).toContainText(expected, { timeout: 1500 });
  }).toPass({ timeout: 10_000 });
  await expect(page.getByRole("tooltip")).toContainText("마지막 가격 갱신");
  expect(refreshes).toHaveLength(0);
  // 눌러서 연 이유 툴팁은 고정된다: 요약·지도 쪽 스크롤(재조회 중 흔함)로 닫히지 않고, Escape로 닫힌다.
  await summaryOf(page).evaluate(node => node.dispatchEvent(new Event("scroll", { bubbles: true })));
  await page.evaluate(() => window.dispatchEvent(new Event("scroll")));
  await expect(page.getByRole("tooltip")).toContainText(expected);
  await shot(page, "ui2-price-stale-filters-390.png", testInfo);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("tooltip")).toHaveCount(0);
});

for (const width of [320, 390, 1440] as const) for (const state of ["failed", "pending"] as const) {
  test(`${width}px 가격 상태를 아직 모르면(places ${state === "failed" ? "실패" : "대기"}) 가격 아이콘은 회색 '최신'·비활성 모양이 아니다`, async ({ page }, testInfo) => {
    await mockFuel(page);
    // 나중에 등록한 route가 먼저 처리된다.
    await page.route("**/api/public/forest/places?*", (route: Route) => state === "failed"
      ? route.fulfill({ status: 503, json: { detail: "unavailable" } })
      : new Promise<void>(() => { /* 응답하지 않는다(대기) */ }));
    await page.setViewportSize(at(width));
    await page.goto(STATION_VIEW);
    const button = priceButton(page);
    const expected = state === "failed"
      ? "가격 상태 확인 못 함 · 업데이트할 수 없음: 가격 상태를 확인하지 못했습니다"
      : "가격 상태 확인 중 · 업데이트할 수 없음: 가격 상태를 확인하는 중입니다";
    await expect(button).toHaveAccessibleName(expected);
    await expect(button).not.toHaveAccessibleName(/가격 최신/);
    await expect(button).toHaveAttribute("data-state-kind", state === "failed" ? "unknown" : "checking");
    // 비활성 모양(aria-disabled → 아이콘 55% 흐림, not-allowed 커서)과 회색 시계를 쓰지 않는다.
    await expect(button).not.toHaveAttribute("aria-disabled", "true");
    await expect(button).not.toHaveAttribute("data-stale");
    const icon = button.locator("svg").first();
    await expect(icon).toHaveClass(state === "failed" ? /lucide-circle-question-mark|lucide-circle-help/ : /lucide-loader-circle|lucide-loader/);
    await expect(icon).not.toHaveClass(/lucide-clock(\s|$)/);
    const look = await button.evaluate(node => ({
      cursor: getComputedStyle(node).cursor,
      opacity: Number(getComputedStyle(node.querySelector("svg")!).opacity),
      busy: node.getAttribute("aria-busy"),
    }));
    expect(look.cursor).toBe(state === "failed" ? "help" : "progress");
    expect(look.opacity).toBe(1);
    expect(look.busy).toBe(state === "pending" ? "true" : null);
    // 누르면 이유 툴팁만 연다(업데이트 요청 없음).
    await button.click();
    await expect(page.getByRole("tooltip")).toContainText(state === "failed" ? "확인하지 못했습니다" : "확인하는 중입니다");
    await shot(page, `ui2-price-${state === "failed" ? "unknown" : "checking"}-${width}.png`, testInfo);
  });
}

test("390px 오래된 가격에서 유종을 바꿔 재조회하는 동안에도 아이콘은 빨강(오래됨)을 유지하고 이유는 '불러오는 중'", async ({ page }) => {
  await mockFuel(page, { stale: true, stations: true });
  await page.setViewportSize(at(390));
  await page.goto(STATION_VIEW);
  const button = priceButton(page);
  await expect(button).toHaveAttribute("data-stale", "true");
  await expect(page.locator(".public-fuel-price-status")).toHaveText("가격이 오래됐습니다");
  // 경유로 바꾼 재조회는 응답을 붙잡아 둔다.
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/public/forest/places?*", async (route: Route) => {
    if (new URL(route.request().url()).searchParams.get("product_codes") !== "D047") return route.fallback();
    await held;
    return route.fallback();
  });
  const states: (string | null)[] = [];
  await page.exposeFunction("recordPriceState", (value: string | null) => { states.push(value); });
  await button.evaluate(node => new MutationObserver(() => (window as unknown as { recordPriceState: (value: string | null) => void })
    .recordPriceState(node.getAttribute("data-state-kind"))).observe(node, { attributes: true, attributeFilter: ["data-state-kind"] }));
  await summaryOf(page).getByRole("button", { name: /^유종·필터/ }).click();
  await page.getByRole("dialog", { name: "유종·필터" }).getByRole("checkbox", { name: "경유", exact: true }).check();
  await page.keyboard.press("Escape");
  await expect(summaryOf(page)).toHaveAttribute("aria-busy", "true");
  await expect(button).toHaveAttribute("data-stale", "true");
  await expect(button).toHaveAccessibleName(process.env.E2E_FUEL_REFRESH === "true" ? /지도 범위 가격을 불러오는 중입니다/ : /이 화면에서는 유가 업데이트를 쓸 수 없습니다/);
  release();
  await expect(summaryOf(page)).toHaveAttribute("aria-busy", "false");
  await expect(button).toHaveAttribute("data-stale", "true");
  // 재조회 동안 한 번도 회색(최신)·확인 중으로 바뀌지 않았다.
  expect(states.filter(value => value !== "stale")).toEqual([]);
});
