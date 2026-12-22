import { expect, test, type Page } from "@playwright/test";
import { evServer } from "../playwright.shared";
import { MAP_FALLBACK_IMAGE } from "../lib/map-fallback";

if (evServer) test.use({ baseURL: evServer.origin });
test.skip(!evServer && process.env.E2E_PUBLIC_EV !== "true", "공개 충전소 지도 격리 서버 전용");

const station = {
  station_id: "A01", provider_id: "A01", name: "시청 공영주차장", address: "서울 중구 시험로 1",
  operator: "공공 충전망", hours: "24시간", latitude: 37.5665, longitude: 126.978,
  total: 2, available: 1, max_kw: 50,
  chargers: [
    { id: "01", status: "2", kind: "02", kw: 50, updated: "20261221091000" },
    { id: "02", status: null, kind: null, kw: null, updated: null },
  ],
};
const snapshot = { generation: "a".repeat(64), collected_at: "2026-12-21T00:15:00Z" };
const list = { ...snapshot, items: [station], has_more: false };

async function isolate(page: Page) {
  await page.route(url => url.hostname !== "127.0.0.1" && url.hostname !== "localhost", route => route.abort());
  await page.route("https://api.vworld.kr/req/wmts/**", route => route.fulfill({
    contentType: "image/png", headers: { "access-control-allow-origin": "*" },
    body: Buffer.from(MAP_FALLBACK_IMAGE.split(",")[1], "base64"),
  }));
}

for (const width of [390, 1440]) {
  test(width + "px 지도·충전기 상세·키보드·범위 조회", async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    await isolate(page);
    const queries: URLSearchParams[] = [];
    await page.route("**/api/public/ev/**", route => {
      const url = new URL(route.request().url());
      queries.push(url.searchParams);
      return route.fulfill({ json: url.pathname.endsWith("/A01") ? { ...snapshot, item: station } : list });
    });
    await page.goto("/");
    await expect(page.getByRole("heading", { name: "전기차 충전소 지도" })).toBeVisible();
    const row = page.getByRole("button", { name: /시청 공영주차장 서울/ });
    await expect(row).toBeVisible();
    await expect(page.getByText("실시간 아님", { exact: false })).toBeVisible();
    await row.focus();
    await page.keyboard.press("Enter");
    await page.getByText("충전기 상세", { exact: false }).click();
    await expect(page.getByText("상태 미확인", { exact: false })).toBeVisible();
    expect(queries.at(-1)?.get("generation")).toBe(snapshot.generation);
    await page.getByRole("button", { name: "목록으로" }).click();
    await expect(row).toBeFocused();
    await page.getByRole("button", { name: /시청 공영주차장, 수집 당시/ }).click({ timeout: 15000 });
    await expect(page.getByRole("region", { name: "충전소 상세" })).toBeVisible();
    await page.getByRole("button", { name: "이 지도에서 찾기" }).click();
    await expect(page.getByText("선택한 지도 범위")).toBeVisible();
    for (const key of ["min_latitude", "min_longitude", "max_latitude", "max_longitude"]) {
      expect(queries.at(-1)?.has(key)).toBe(true);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(width);
  });
}

test("전국 검색, 409 재시작, 미게시·혼잡과 재시도를 구분한다", async ({ page }) => {
  await isolate(page);
  let attempts = 0;
  const queries: URLSearchParams[] = [];
  await page.route("**/api/public/ev/**", route => {
    const params = new URL(route.request().url()).searchParams;
    queries.push(params);
    if (params.get("q") === "없음") return route.fulfill({ json: { ...list, items: [] } });
    if (params.get("q") !== "시청") return route.fulfill({ json: list });
    attempts++;
    if (attempts === 1) return route.fulfill({ json: { ...list, has_more: true } });
    if (attempts === 2) return route.fulfill({ status: 409 });
    if (attempts === 3) return route.fulfill({ status: 503, json: { code: "EXPORT_NO_HISTORY" } });
    if (attempts === 4) return route.fulfill({ status: 429 });
    return route.fulfill({ json: { ...list, generation: "b".repeat(64) } });
  });
  await page.goto("/");
  const input = page.getByRole("searchbox");
  await input.fill("없음");
  await input.press("Enter");
  await expect(page.getByText(/검색 결과가 없습니다/)).toBeVisible();
  await input.fill("시청");
  await input.press("Enter");
  await expect(page.getByRole("button", { name: "다음" })).toBeEnabled();
  await input.fill("작성 중");
  await page.getByRole("button", { name: "다음" }).click();
  await expect(page.getByRole("region", { name: "충전소 목록" }).getByRole("alert")).toContainText("아직 공개된");
  expect(queries.at(-2)?.get("generation")).toBe(snapshot.generation);
  expect(queries.at(-1)?.get("offset")).toBe("0");
  expect(queries.at(-1)?.has("generation")).toBe(false);
  expect(queries.at(-1)?.has("min_longitude")).toBe(false);
  await page.getByRole("button", { name: "다시 조회" }).click();
  await expect(page.getByRole("region", { name: "충전소 목록" }).getByRole("alert")).toContainText("몰리고");
  await page.getByRole("button", { name: "다시 조회" }).click();
  await expect(page.getByText(/자료가 갱신되어/)).toBeVisible();
  await expect(input).toHaveValue("작성 중");
});

test("관리자·유가 및 내부 API는 도달할 수 없다", async ({ request }) => {
  for (const path of ["/login", "/settings", "/api/auth/login", "/ev-stations", "/api/forest/forest/ev/stations",
    "/api/public/fuel/places", "/v1/service/exports/ev-stations"]) {
    expect((await request.get(path, { maxRedirects: 0 })).status()).toBe(404);
  }
  expect((await request.post("/api/public/ev/stations")).status()).toBe(405);
  expect((await request.get("/api/public/ev/stations?limit=1001")).status()).toBe(422);
});

async function loadMap(page: Page, clustered = false) {
  await isolate(page);
  const items = clustered ? [station, { ...station, name: "시청 별관", station_id: "B02", provider_id: "B02", longitude: 126.9785 }] : [station];
  await page.route("**/api/public/ev/**", route => route.fulfill({ json: new URL(route.request().url()).pathname.endsWith("/A01")
    ? { ...snapshot, item: station } : { ...list, items } }));
  await page.goto("/");
  const locate = page.getByRole("button", { name: "내 위치로 이동" });
  await expect(locate).toBeVisible({ timeout: 15_000 });
  return locate;
}

test("가로 화면과 확대된 화면에서 지도·위치 버튼·목록이 겹치지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 667, height: 375 });
  const locate = await loadMap(page);
  for (const [width, height] of [[667, 375], [334, 188]]) {
    await page.setViewportSize({ width, height });
    await locate.focus();
    await expect(locate).toBeFocused();
    await expect(locate).toBeInViewport({ ratio: 1 });
    const map = await page.getByRole("region", { name: "충전소 지도" }).boundingBox();
    const listBox = await page.getByRole("region", { name: "충전소 목록" }).boundingBox();
    const button = await locate.boundingBox();
    expect(map!.y + map!.height).toBeLessThanOrEqual(listBox!.y + 0.5);
    expect(button!.y + button!.height).toBeLessThanOrEqual(listBox!.y);
    await locate.click({ trial: true, timeout: 3000 });
    const row = page.locator(".ev-row").first();
    await row.focus();
    await expect(row).toBeInViewport();
    await expect(row).toBeFocused();
  }
});

for (const key of ["Enter", "Space"]) {
  test("묶음 숫자의 명암비와 키보드 확대 " + key, async ({ page }) => {
    await loadMap(page, true);
    const cluster = page.getByRole("button", { name: "2개 위치 묶음 펼치기" });
    await expect(cluster).toBeVisible();
    const contrast = await cluster.getByText("2", { exact: true }).evaluate(element => {
      const context = document.createElement("canvas").getContext("2d")!;
      function luminance(color: string) {
        context.fillStyle = color;
        context.fillRect(0, 0, 1, 1);
        const [r, g, b] = Array.from(context.getImageData(0, 0, 1, 1).data, v => v / 255)
          .map(v => v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4);
        return r * 0.2126 + g * 0.7152 + b * 0.0722;
      }
      const style = getComputedStyle(element);
      const a = luminance(style.color);
      const b = luminance(style.backgroundColor);
      return (Math.max(a, b) + 0.05) / (Math.min(a, b) + 0.05);
    });
    expect(contrast).toBeGreaterThanOrEqual(4.5);
    await cluster.press(key);
    await expect(page.locator(".ev-pin")).toHaveCount(2);
  });
}

test("늦은 위치 성공·거부가 충전소 선택, 검색과 직접 이동을 덮지 않는다", async ({ page }) => {
  await page.addInitScript(() => {
    Object.defineProperty(navigator, "geolocation", { value: {
      getCurrentPosition(success: PositionCallback, failure: PositionErrorCallback) {
        window.addEventListener("ev-position", event => {
          if ((event as CustomEvent).detail) success({ coords: { longitude: 129, latitude: 35 } } as GeolocationPosition);
          else failure({ code: 1 } as GeolocationPositionError);
        }, { once: true });
      },
    } });
  });
  const locate = await loadMap(page);
  const respond = (success: boolean) => page.evaluate(value => window.dispatchEvent(new CustomEvent("ev-position", { detail: value })), success);
  await locate.click();
  await page.locator(".ev-row").first().click();
  await expect(page.getByRole("region", { name: "충전소 상세" })).toBeVisible();
  await respond(true);
  await expect(locate).toBeEnabled();
  await expect(page.locator(".user-location-marker")).toHaveCount(0);
  await expect(page.locator('.ev-pin[aria-pressed="true"]')).toBeInViewport();
  await locate.click();
  await page.getByRole("searchbox").fill("시청");
  await page.getByRole("searchbox").press("Enter");
  await expect(page.getByText(/전국 검색/)).toBeVisible();
  await respond(false);
  await expect(locate).toBeEnabled();
  await expect(page.getByText(/위치 권한/)).toHaveCount(0);
  await locate.click();
  await page.locator(".maplibregl-ctrl-zoom-in").click();
  await expect(locate).toBeEnabled();
  await respond(true);
  await expect(page.locator(".user-location-marker")).toHaveCount(0);
});

for (const [width, height] of [[334, 188], [667, 375]]) {
  test(width + "px 검색 직후 빈 결과에 초점이 있고 안내가 보인다", async ({ page }) => {
    await page.setViewportSize({ width, height });
    await loadMap(page);
    await page.route("**/api/public/ev/stations?*", route => route.fulfill({ json: { ...list, items: [] } }));
    const input = page.getByRole("searchbox");
    await input.fill("없는 충전소");
    await input.press("Enter");
    const results = page.getByRole("region", { name: "충전소 목록" });
    const message = results.getByText(/검색 결과가 없습니다/);
    await expect(message).toBeVisible();
    await expect(results).toBeFocused();
    await expect(results).toBeInViewport();
    await expect(message).toBeInViewport({ ratio: 1 });
  });

  test(width + "px 마커 선택 직후 상세의 목록 복귀 버튼이 보인다", async ({ page }) => {
    await page.setViewportSize({ width, height });
    await loadMap(page);
    await page.getByRole("button", { name: /시청 공영주차장, 수집 당시/ }).click();
    const detail = page.getByRole("region", { name: "충전소 상세" });
    await expect(detail.getByText("충전기 상세", { exact: false })).toBeVisible();
    await expect(detail).toBeFocused();
    const back = detail.getByRole("button", { name: "목록으로" });
    await expect(back).toBeInViewport({ ratio: 1 });
    await back.click();
    const row = page.getByRole("button", { name: /시청 공영주차장 서울/ });
    await expect(row).toBeFocused();
    await expect(row).toBeInViewport();
  });
}
