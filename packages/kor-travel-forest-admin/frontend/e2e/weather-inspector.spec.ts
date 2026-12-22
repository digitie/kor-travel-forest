// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
import { expect, test, type Page } from "@playwright/test";
import { MAP_FALLBACK_IMAGE } from "../lib/map-fallback";

const stamp = "2026-09-28T03:00:00Z";
const base = { source: "data_go_kr_maritime", prices: [], facilities: [], line_names: [], latitude: 37.5, longitude: 127, updated_at: stamp };
const port = { ...base, id: 1, kind: "ferry_port", provider_id: "SEA1", name: "시험항" };
const airport = { ...base, id: 2, kind: "airport", provider_id: "GMP", name: "김포공항" };
const rail = { ...base, id: 3, kind: "rail_station", provider_id: "KRIC3", name: "서울역", line_names: ["1호선"] };
const fuel = { ...base, id: 4, kind: "fuel_station", name: "시험주유소", brand_name: "시험 브랜드", prices: ["B027", "B034", "D047", "K015", "C004"].map((product_code) => ({ product_code, price: 1700, observed_at: stamp })) };

async function selectPlace(page: Page, id: string) {
  const item = [port, airport, rail, fuel].find((place) => `${place.kind}:${place.id}` === id)!;
  if (item.kind === "fuel_station" && !page.url().endsWith("/fuel")) await page.goto("/fuel");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await page.locator(".map-place-list").getByRole("button", { name: new RegExp(item.name) }).click();
  await page.getByRole("tab", { name: "지도", exact: true }).click();
}

async function places(page: Page) {
  await page.route("**://*.vworld.kr/**", (route) => route.abort());
  await page.route("**/forest/features/places?**", (route) => {
    const kind = new URL(route.request().url()).searchParams.get("kind");
    return route.fulfill({ json: { items: [port, airport, rail, fuel].filter((place) => place.kind === kind), total: 1, truncated: false } });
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

for (const width of [320, 375, 414, 768, 1440]) test(`Weather 우측 상세 · 항구 저장 시간표 ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 1000 });
  const provider: string[] = [];
  page.on("request", (request) => { if (/ports\/[^/?]+\/timetable\?/.test(request.url())) provider.push(request.url()); });
  const dates: string[] = [];
  await page.route("**/forest/ports/timetables?**", (route) => {
    const date = new URL(route.request().url()).searchParams.get("date")!; dates.push(date);
    return route.fulfill({ json: { service_date: date, missing_port_ids: [], items: [{ port_id: "SEA1", service_date: date, fetched_at: stamp, items: [{ vessel_name: "시험호", departure_port_name: "시험항", arrival_port_name: "제주항", departure_planned_time: "0900", arrival_planned_time: "1100", fare: "12000" }] }] } });
  });
  await page.goto("/map");
  await selectPlace(page, "ferry_port:1");
  const panel = page.getByRole("complementary", { name: "선택 장소 상세" });
  await expect(panel.getByRole("heading", { name: "시험항", exact: true })).toBeVisible();
  await expect(panel.getByText("시험호", { exact: true })).toBeVisible();
  await expect(panel.getByText("12,000원", { exact: true })).toBeVisible();
  await panel.getByLabel("운항일").selectOption("9");
  // 상세가 첫 운항일을 한 번 넘게 읽을 수 있어 요청 수 대신 "9일 뒤" 날짜 요청이 생겼는지 본다.
  await expect.poll(() => dates.some((date) => (Date.parse(date) - Date.parse(dates[0])) / 86400000 === 9)).toBe(true);
  // 같은 날짜를 다시 읽을 수는 있어도 묻는 날짜는 첫 운항일과 9일 뒤 두 가지뿐이다.
  expect(new Set(dates).size).toBe(2);
  await expect(panel.getByText("시험호", { exact: true })).toBeVisible();
  expect(provider).toEqual([]);
  if (width === 1440) {
    // 지도·목록 보기가 각자 작업면을 그린다. 보이는 지도 작업면만 잰다.
    const map = await page.locator(".map-primary:visible").first().boundingBox(); const detail = await panel.boundingBox();
    expect(detail!.x).toBeGreaterThanOrEqual(map!.x);
    expect(detail!.x + detail!.width).toBeLessThanOrEqual(map!.x + map!.width + 1);
  }
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: `test-results/weather-inspector-${width}.png`, fullPage: true });
  await panel.getByRole("button", { name: "상세 닫기", exact: true }).click();
  // 상세를 닫으면 마지막으로 상세 초점을 옮긴 보이는 컨트롤("지도" 보기 탭)로 돌아간다.
  await expect(page.getByRole("tab", { name: "지도", exact: true })).toBeFocused();
  await expect(panel.getByRole("heading", { name: "시험항", exact: true })).toHaveCount(0);
});

for (const mode of ["missing", "empty", "error"] as const) test(`항구 상세 ${mode} 상태를 구분한다`, async ({ page }) => {
  await page.route("**/forest/ports/timetables?**", (route) => route.fulfill({ status: mode === "error" ? 503 : 200, json: { items: mode === "empty" ? [{ port_id: "SEA1", service_date: "2026-09-28", fetched_at: stamp, items: [] }] : [], missing_port_ids: ["SEA1"] } }));
  await page.goto("/map"); await selectPlace(page, "ferry_port:1");
  await expect(page.getByRole("complementary", { name: "선택 장소 상세" })).toContainText(mode === "missing" ? "아직 저장되지 않았습니다" : mode === "empty" ? "결항을 의미하지는 않습니다" : "시간표를 불러오지 못했습니다");
});

test("공항 선택은 저장 주차만 조회하고 출도착은 클릭 후 호출한다", async ({ page }) => {
  let calls = 0;
  await page.route("**/parking/current?**", (route) => route.fulfill({ json: { items: [{ parking_lot_name: "제1주차장", available_spaces: 123, total_spaces: 500, observed_at: stamp }] } }));
  await page.route("**/flights/status?**", (route) => { calls++; return route.fulfill({ json: { status: "success", error_message: null, items: [{ flight_number: "KE123", direction: "departure", airline: "대한항공", origin_airport: "김포", destination_airport: "제주", scheduled_at: stamp, estimated_at: null, status: "예정" }] } }); });
  await page.goto("/map"); await selectPlace(page, "airport:2");
  const panel = page.getByRole("complementary", { name: "선택 장소 상세" });
  await expect(panel).toContainText("여유 123 / 500면"); expect(calls).toBe(0);
  await panel.getByRole("button", { name: "오늘 출도착 조회" }).click();
  await expect(panel).toContainText("KE123"); expect(calls).toBe(1);
  await panel.getByLabel("운항 방향").selectOption("arrival");
  await expect(panel).not.toContainText("KE123"); expect(calls).toBe(1);
});

test("공항 429는 버튼을 다시 눌러도 즉시 재호출하지 않는다", async ({ page }) => {
  let calls = 0;
  await page.route("**/parking/current?**", (route) => route.fulfill({ json: { items: [] } }));
  await page.route("**/flights/status?**", (route) => { calls++; return route.fulfill({ status: 429, headers: { "retry-after": "60" }, json: {} }); });
  await page.goto("/map"); await selectPlace(page, "airport:2");
  await page.getByRole("button", { name: "오늘 출도착 조회" }).click();
  await expect(page.locator("[data-slot=alert]")).toBeVisible();
  await page.getByRole("button", { name: "오늘 출도착 조회" }).click();
  await expect(page.locator("[data-slot=alert]")).toContainText("다음 조회 가능 시각"); expect(calls).toBe(1);
  await page.getByRole("button", { name: "상세 닫기", exact: true }).click();
  await selectPlace(page, "airport:2");
  await page.getByRole("button", { name: "오늘 출도착 조회" }).click();
  await expect(page.locator("[data-slot=alert]")).toContainText("다음 조회 가능 시각"); expect(calls).toBe(1);
});

test("도시철도 상세 시간표와 간결한 주유소·항구 마커", async ({ page }) => {
  let departures = 0;
  await page.route("**/forest/rail/departures?**", (route) => { departures++; return route.fulfill({ json: {} }); });
  await page.route("**/forest/rail/timetables?**", (route) => route.fulfill({ json: { generated_at: stamp, basis: "calendar", day_code: "8", items: [{ place_id: 3, station_name: "서울역", line_name: "1호선", status: "not_collected", items: [] }] } }));
  await page.goto("/map"); await selectPlace(page, "rail_station:3");
  await expect(page.getByRole("complementary", { name: "선택 장소 상세" })).toContainText("저장 시간표가 아직 없습니다");
  await expect(page.locator(".forest-map-marker.rail_station")).toHaveAccessibleName("철도역 서울역 1호선 상세 보기"); expect(departures).toBe(0);
  await expect(page.locator(".forest-map-marker.rail_station")).toHaveAttribute("aria-pressed", "true");
  await selectPlace(page, "fuel_station:4");
  const marker = page.locator(".forest-map-marker.fuel_station");
  await expect(marker).toBeVisible();
  // Map 가격 마커와 같은 라벨: 짧은 유종 표기 + 가격을 한 줄에 하나씩.
  for (const line of ["휘 1,700", "경 1,700", "고 1,700", "LPG 1,700", "등유 1,700"]) await expect(marker.locator(".map-marker-price")).toContainText(line);
  await expect(marker).toHaveAccessibleName(/휘발유 1,700원, 경유 1,700원, 고급유 1,700원, LPG 1,700원, 등유 1,700원/);
  await expect(marker).not.toContainText("원/L"); await expect(marker).not.toContainText("주유소");
  await expect(page.getByRole("complementary", { name: "선택 장소 상세" })).toContainText("시험 브랜드");
});

const recentRun = {
  run_id: "01a26a53-e1d0-47a2-8619-fc86cfbdfb64", job_key: "kor-travel-forest:ferry_timetable_collection_job",
  status: "SUCCESS", started_at: stamp, ended_at: stamp,
};
const snapshot = { data: { active_runs: [], recent_runs: [recentRun], active_limit_reached: false,
  schedules: [{ name: "ferry_schedule", job_key: recentRun.job_key, cron: "45 */4 * * *", status: "RUNNING" }],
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
  await page.getByRole("region", { name: "스케줄", exact: true }).getByText("여객선 10일 시간표", { exact: true }).click();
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

test("늦게 도착한 항구 시간표가 새로 선택한 공항에 섞이지 않는다", async ({ page }) => {
  await page.route("**/forest/ports/timetables?**", async (route) => {
    await new Promise((resolve) => setTimeout(resolve, 800));
    await route.fulfill({ json: { items: [{ port_id: "SEA1", service_date: "2026-09-28", fetched_at: stamp, items: [{ vessel_name: "늦은 응답호" }] }] } });
  });
  await page.route("**/parking/current?**", (route) => route.fulfill({ json: { items: [] } }));
  await page.goto("/map"); await selectPlace(page, "ferry_port:1");
  await expect(page.getByText("저장 시간표 확인 중…")).toBeVisible();
  await selectPlace(page, "airport:2");
  await expect(page.getByRole("heading", { name: "김포공항", exact: true })).toBeVisible();
  await page.waitForTimeout(900);
  await expect(page.getByText("늦은 응답호")).toHaveCount(0);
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
    // 지도 보기는 여러 종류를 `kinds` 한 번으로, 목록 보기는 종류별 `kind`로 묻는다.
    const params = new URL(route.request().url()).searchParams;
    const kinds = (params.get("kinds") ?? params.get("kind") ?? "").split(",");
    return route.fulfill({ json: { items: [port, airport, rail, fuel].filter((place) => kinds.includes(place.kind)).map((place) => ({ ...place, latitude: 36.2, longitude: 127.8 })), total: 1, truncated: false } });
  });
  await page.route("**/parking/current?**", (route) => route.fulfill({ json: { items: [] } }));
  await page.goto("/map");
  await page.locator("canvas.maplibregl-canvas").scrollIntoViewIfNeeded();
  // 카메라 이동으로 초기화 결함을 가리지 않는다. 최초 지도에서도 묶음이 보여야 한다.
  // 교통 지도(/map)는 주유소를 그리지 않는다(유가 지도 /fuel 전용). 같은 좌표의 항구·공항·철도역 3곳이 묶인다.
  await expect(page.getByRole("button", { name: "3곳 묶음 — 겹친 장소 선택", exact: true })).toBeVisible({ timeout: 15_000 });
  // 실제 타일 호출 없이도 카메라 이동으로 지도 viewport 계산을 완료한다.
  await selectPlace(page, "rail_station:3");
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
  await choices.getByRole("button", { name: "김포공항", exact: true }).click();
  await expect(page.getByRole("heading", { name: "김포공항", exact: true })).toBeVisible();
  await expect(choices).toHaveCount(0);
});

for (const [status, message] of [["disabled", "비활성화"], ["config_error", "설정을 확인"], ["rate_limited", "호출 제한"], ["upstream_error", "확인하지 못했습니다"]]) {
  test(`리뷰 회귀: 항공편 ${status}는 정상 0편이 아니다`, async ({ page }) => {
    let calls = 0;
    await page.route("**/parking/current?**", (route) => route.fulfill({ json: { items: [] } }));
    await page.route("**/flights/status?**", (route) => { calls++; return route.fulfill({ json: { status, error_message: null, items: [] } }); });
    await page.goto("/map");
    await selectPlace(page, "airport:2");
    await page.getByRole("button", { name: "오늘 출도착 조회" }).click();
    await expect(page.locator("[data-slot=alert]")).toContainText(message);
    await expect(page.getByText("등록된 항공편이 없습니다.", { exact: false })).toHaveCount(0);
    if (status === "rate_limited") {
      await page.getByRole("button", { name: "상세 닫기", exact: true }).click();
      await selectPlace(page, "airport:2");
      await page.getByRole("button", { name: "오늘 출도착 조회" }).click();
      await expect(page.locator("[data-slot=alert]")).toContainText("다음 조회 가능 시각");
      expect(calls).toBe(1);
    }
  });
}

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
