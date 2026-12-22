// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { expect, test, type Page } from "@playwright/test";
import { MAP_FALLBACK_IMAGE } from "../lib/map-fallback";

const stamp = "2026-09-28T03:00:00Z";
const base = { source: "opinet_browser", prices: [], facilities: [], line_names: [], latitude: 37.5, longitude: 127, updated_at: stamp };
const fuel = { ...base, id: 4, kind: "fuel_station", name: "시험주유소", brand_name: "시험 브랜드", prices: ["B027", "B034", "D047", "K015", "C004"].map((product_code) => ({ product_code, price: 1700, observed_at: stamp })) };
const others = [2, 3].map((id) => ({ ...fuel, id, name: `이웃주유소${id}` }));

async function selectPlace(page: Page, item: { name: string }) {
  if (!page.url().endsWith("/fuel")) await page.goto("/fuel");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await page.locator(".map-place-list").getByRole("button", { name: new RegExp(item.name) }).click();
  await page.getByRole("tab", { name: "지도", exact: true }).click();
}

async function places(page: Page) {
  await page.route("**://*.vworld.kr/**", (route) => route.abort());
  await page.route("**/forest/features/places?**", (route) => {
    return route.fulfill({ json: { items: [fuel], total: 1, truncated: false } });
  });
}
test.beforeEach(async ({ page }) => {
  test.skip(!process.env.E2E_FOREST_UI_PASSWORD, "운영 로그인 암호 필요");
  await page.goto("/login");
  await page.getByLabel("아이디").fill("admin");
  await page.getByLabel("비밀번호").fill(process.env.E2E_FOREST_UI_PASSWORD!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(/\/$/);
  await places(page);
});

test("간결한 주유소 마커와 상세", async ({ page }) => {
  await selectPlace(page, fuel);
  const marker = page.locator(".forest-map-marker.fuel_station");
  await expect(marker).toBeVisible();
  // Map 가격 마커와 같은 라벨: 짧은 유종 표기 + 가격을 한 줄에 하나씩.
  for (const line of ["휘 1,700", "경 1,700", "고 1,700", "LPG 1,700", "등유 1,700"]) await expect(marker.locator(".map-marker-price")).toContainText(line);
  await expect(marker).toHaveAccessibleName(/휘발유 1,700원, 경유 1,700원, 고급유 1,700원, LPG 1,700원, 등유 1,700원/);
  await expect(marker).not.toContainText("원/L"); await expect(marker).not.toContainText("주유소");
  await expect(page.getByRole("complementary", { name: "선택 장소 상세" })).toContainText("시험 브랜드");
});

const recentRun = {
  run_id: "01a26a53-e1d0-47a2-8619-fc86cfbdfb64", job_key: "kor-travel-forest:trail_point_collection_job",
  status: "SUCCESS", started_at: stamp, ended_at: stamp,
};
const snapshot = { data: { active_runs: [], recent_runs: [recentRun], active_limit_reached: false,
  schedules: [{ name: "trail_point_schedule", job_key: recentRun.job_key, cron: "45 */4 * * *", status: "RUNNING" }],
}, meta: {} };
for (const width of [320, 375, 414, 768, 1440]) test(`수집 실행과 스케줄 · 갱신 실패 ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 1000 });
  let failRefresh = false;
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: { data: { capabilities: ["dagster"] } } }));
  await page.route("**/api/ops/dagster/diagnostics", route => failRefresh
    ? route.fulfill({ status: 503, json: { code: "DAGSTER_UNAVAILABLE" } })
    : route.fulfill({ json: snapshot }));
  await page.goto("/collections");
  const recent = page.getByRole("region", { name: "최근 실행", exact: true });
  await expect(recent).toContainText("성공");
  await expect(recent.getByRole("link", { name: "실행 상세" })).toHaveAttribute("href", `/ops?view=run&id=${recentRun.run_id}`);
  await page.getByRole("region", { name: "스케줄", exact: true }).getByText("숲길 지점", { exact: true }).click();
  await expect(page.getByText("4시간마다 45분 · 한국 시각")).toBeVisible();
  failRefresh = true;
  await page.getByRole("button", { name: "새로고침", exact: true }).click();
  await expect(page.getByRole("alert").filter({ hasText: "DAGSTER_UNAVAILABLE" })).toContainText("마지막 성공 조회");
  await expect(recent).toContainText("성공");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

test("수집 최초 실패를 빈 실행 목록으로 표시하지 않는다", async ({ page }) => {
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: { data: { capabilities: ["dagster"] } } }));
  await page.route("**/api/ops/dagster/diagnostics", route => route.fulfill({ status: 503, json: { code: "DAGSTER_UNAVAILABLE" } }));
  await page.goto("/collections");
  await expect(page.getByRole("alert").filter({ hasText: "DAGSTER_UNAVAILABLE" })).toBeVisible();
  await expect(page.getByText("최근 실행 기록이 없습니다.")).toHaveCount(0);
});

for (const tiles of ["즉시 실패", "지연 실패", "지연 성공"]) test(`리뷰 회귀: 동일 좌표 묶음은 확대 한계 대신 장소 선택을 제공한다 (${tiles})`, async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let tileRequests = 0;
  const decodeErrors: string[] = [];
  page.on("console", (message) => { if (/decode|InvalidStateError/i.test(message.text())) decodeErrors.push(message.text()); });
  await page.route("**://*.vworld.kr/**", async (route) => {
    tileRequests++;
    if (tiles !== "즉시 실패") await new Promise((resolve) => setTimeout(resolve, 500));
    if (tiles === "지연 성공") return route.fulfill({ contentType: "image/png", body: Buffer.from(MAP_FALLBACK_IMAGE.split(",")[1], "base64") });
    return route.abort();
  });
  let placeRequests = 0;
  await page.route("**/forest/features/places?**", (route) => {
    placeRequests++;
    return route.fulfill({ json: { items: [fuel, ...others].map((place) => ({ ...place, latitude: 36.2, longitude: 127.8 })), total: 3, truncated: false } });
  });
  await page.goto("/fuel");
  await page.locator("canvas.maplibregl-canvas").scrollIntoViewIfNeeded();
  // 카메라 이동으로 초기화 결함을 가리지 않는다. 최초 지도에서도 묶음이 보여야 한다.
  await expect(page.getByRole("button", { name: "3곳 묶음 — 겹친 장소 선택", exact: true })).toBeVisible({ timeout: 15_000 });
  // 실제 타일 호출 없이도 카메라 이동으로 지도 viewport 계산을 완료한다.
  await selectPlace(page, others[1]);
  const clusterButton = page.getByRole("button", { name: /^\d+곳 묶음 — 겹친 장소 선택$/ });
  await clusterButton.click();
  expect(tileRequests).toBeGreaterThan(0);
  expect(decodeErrors).toEqual([]);
  // 타일 실패 안내는 지도 위 짧은 경고(공통 문구)다.
  if (tiles !== "지연 성공") await expect(page.getByRole("status").filter({ hasText: "바탕지도 서비스가 일시 중단되었습니다" })).toBeVisible();
  const choices = page.getByRole("region", { name: "겹친 장소 선택" });
  await expect(choices).toBeVisible();
  await expect(choices.getByRole("button").first()).toBeFocused();
  // Escape로 닫으면 포커스가 묶음 원으로 돌아오고, 다시 열 수 있다.
  await page.keyboard.press("Escape");
  await expect(choices).toHaveCount(0);
  await expect(clusterButton).toBeFocused();
  // 닫은 뒤 장소 재조회로 묶음 원이 다시 만들어져도 포커스가 body로 떨어지지 않는다.
  await page.waitForTimeout(1_000);
  await expect(clusterButton).toBeFocused();
  await clusterButton.click();
  await expect(choices.getByRole("button").first()).toBeFocused();
  // 선택 목록이 열린 뒤 viewport 재조회가 끝나도 버튼이 사라지면 안 된다.
  const previousRequests = placeRequests;
  await page.getByRole("button", { name: "Zoom in", exact: true }).click();
  await expect.poll(() => placeRequests).toBeGreaterThan(previousRequests);
  await expect(choices).toBeVisible();
  await choices.getByRole("button", { name: others[0].name, exact: true }).click();
  await expect(page.getByRole("heading", { name: others[0].name, exact: true })).toBeVisible();
  await expect(choices).toHaveCount(0);
});

test("리뷰 회귀: 최근 30건 밖의 장시간 작업도 집계·표시한다", async ({ page }) => {
  const active = { ...recentRun, run_id: "8ca1fef6-377a-4cea-b3a8-0269c14c49b9", status: "STARTED",
    started_at: new Date(Date.now() - 5 * 3600_000).toISOString(), ended_at: null, max_runtime_ms: 4 * 3600_000 };
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: { data: { capabilities: ["dagster"] } } }));
  await page.route("**/api/ops/dagster/diagnostics", route => route.fulfill({ json: {
    ...snapshot, data: { ...snapshot.data, active_runs: [active] },
  } }));
  await page.goto("/collections");
  const runs = page.getByRole("region", { name: "최근 실행", exact: true });
  await expect(runs.getByText(/실행시간 초과 의심/)).toBeVisible();
  await expect(runs.getByRole("link", { name: "실행 상세" }).first()).toHaveAttribute("href", `/ops?view=run&id=${active.run_id}`);
});
