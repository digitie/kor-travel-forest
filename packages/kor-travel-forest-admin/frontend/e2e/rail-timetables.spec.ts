import { expect, test, type Page } from "@playwright/test";

const password = process.env.E2E_FOREST_UI_PASSWORD;
// 도시철도 역 정보는 /rail/metro에서 저장 역 목록(forest/rail/stations)을 읽고, 역을 고르면
// 역별 예정 시간표(forest/rail/stations/{id}/timetable)를 상세에 그린다. 시간표 표시 규칙은
// components/metro-station-detail.test.tsx가 검증한다(옛 /rail 체크박스·일괄 timetables 화면은 2026-11 제거).
const place = { id: 71, kind: "rail_station", source: "kric_public_file", provider_id: "0312", name: "불광", subtitle: "서울교통공사", longitude: null, latitude: null, line_names: ["3호선"], facilities: [], prices: [], updated_at: "2026-09-27T00:00:00Z" };
test.beforeEach(async ({ page }) => {
  test.skip(!password, "E2E_FOREST_UI_PASSWORD가 필요합니다.");
  await page.goto("/login");
  await page.getByLabel("아이디").fill(process.env.E2E_FOREST_UI_USER ?? "admin");
  await page.getByLabel("비밀번호").fill(password!);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page).toHaveURL(/\/$/);
});
/** 640px 이하 너비에서는 공통 지도 필터가 접혀 있다. */
async function openMapFilters(page: Page) {
  const trigger = page.locator('[data-slot="map-filter-trigger"]');
  await expect(trigger).toBeAttached();
  if (await trigger.isVisible() && await trigger.getAttribute("aria-expanded") !== "true") await trigger.click();
}

for (const width of [375, 1440]) test(`범위 밖 원본 좌표 역도 검색·시간표 선택 가능 ${width}px`, async ({ page }) => {
  await page.setViewportSize({ width, height: 1000 });
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("**://*.vworld.kr/**", (route) => route.abort());
  // 위경도가 뒤바뀐 원본 좌표(한국 범위 밖)도 지도 엔진을 깨지 않고 목록·상세로 고를 수 있어야 한다.
  await page.route("**/forest/rail/stations", (route) => route.fulfill({ json: { items: [{ ...place, name: "용유", longitude: 37.424805, latitude: 126.423637 }] } }));
  let timetables = 0;
  await page.route("**/forest/rail/stations/71/timetable?**", (route) => { timetables++; return route.fulfill({ json: { generated_at: new Date().toISOString(), day_code: "9", basis: "calendar", items: [] } }); });
  await page.goto("/rail/metro");
  await expect(page.locator("canvas.maplibregl-canvas")).toBeVisible({ timeout: 15_000 });
  await expect(page.locator(".maplibregl-ctrl-zoom-in")).toBeVisible({ timeout: 15_000 });
  // 한국 범위 밖 좌표는 지도에 마커를 만들지 않고 지도 건수에도 넣지 않는다.
  await expect(page.locator(".kt-map-count")).toHaveText("0건 표시");
  await expect(page.locator(".forest-map-marker.rail_station")).toHaveCount(0);
  await openMapFilters(page);
  await page.getByLabel("역 검색", { exact: true }).fill("용유");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await page.locator(".map-place-list").getByRole("button", { name: /용유/ }).click();
  await expect(page.getByRole("region", { name: "용유 역 정보" }).first()).toBeVisible();
  await expect.poll(() => timetables).toBeGreaterThan(0);
  // 지도 상세와 아래 시간표 구획은 같은 역을 그리지만 조회는 한 번만 한다(60초 자동 새로고침 타이머도 하나).
  const regions = page.getByRole("region", { name: "용유 역 정보" });
  await expect(regions).toHaveCount(2);
  for (const region of await regions.all()) await expect(region).toHaveAttribute("aria-busy", "false");
  expect(timetables).toBe(1);
  // 목록 보기에서는 지도 canvas를 내린다. 지도 보기로 돌아가면 엔진이 다시 그린다.
  await page.getByRole("tab", { name: "지도", exact: true }).click();
  await expect(page.locator("canvas.maplibregl-canvas")).toBeVisible({ timeout: 15_000 });
  expect(errors).toEqual([]);
});

test("KRIC 보호 종료 시각은 중지된 스케줄의 실행 예약으로 표시하지 않는다", async ({ page }) => {
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: { data: { capabilities: ["dagster"] } } }));
  await page.route("**/api/ops/dagster/diagnostics", (route) => route.fulfill({ json: { data: {
    recent_runs: [], active_runs: [], active_limit_reached: false, schedules: [{
      name: "kric_timetable_collection_job_schedule", job_key: "kor-travel-forest:kric_timetable_collection_job",
      cron: "0 * * * *", status: "STOPPED",
    }],
  }, meta: {} } }));
  await page.route("**/forest/providers", (route) => route.fulfill({ json: {
    generated_at: "2026-09-27T03:17:00Z", ferry_window_start: "2026-09-27", ferry_window_end: "2026-10-06",
    ferry_expected_snapshots: 0, ferry_stored_snapshots: 0, items: [{
      source: "kric_timetable", name: "KRIC 예정 시간표", job_name: "kric_timetable_collection_job",
      enabled: true, mode: "scheduled", status: "throttled", interval_seconds: 172800,
      last_started_at: null, last_success_at: null, next_due_at: "2026-09-29T03:17:00Z", error_code: null,
    }],
  } }));
  await page.goto("/collections");
  await page.getByText("KRIC 예정 시간표", { exact: true }).click();
  await expect(page.getByText("호출 보호 종료", { exact: true })).toBeVisible();
  await expect(page.getByText("다음 실행 예약", { exact: true })).not.toBeVisible();
  await expect(page.getByText("보호 종료는 실행 예약이 아닙니다.", { exact: false })).toBeVisible();
  await expect(page.getByText("중지", { exact: true })).toBeVisible();
});
test("수집 화면에서 KRIC 부분 적재와 노후 범위를 구분한다", async ({ page }) => {
  await page.route("**/api/forest/forest/providers", (route) => route.fulfill({ json: {
    generated_at: new Date().toISOString(), items: [], ferry_window_start: "2026-09-27", ferry_window_end: "2026-10-06", ferry_expected_snapshots: 10, ferry_stored_snapshots: 2,
    kric_coverage: { station_count: 1108, linked_station_count: 500, expected_snapshots: 3324, stored_snapshots: 1000, fresh_snapshots: 300, oldest_collected_at: "2026-09-20T00:00:00Z" },
  } }));
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: { data: { capabilities: ["dagster"] } } }));
  await page.route("**/api/ops/dagster/diagnostics", (route) => route.fulfill({ status: 503, json: { code: "DAGSTER_UNAVAILABLE" } }));
  await page.goto("/collections");
  const region = page.getByRole("region", { name: "KRIC 시간표 적재 범위" });
  await expect(region.getByText("500 / 1,108역", { exact: true })).toBeVisible();
  await expect(region.getByText("1,000 / 3,324개", { exact: true })).toBeVisible();
  await expect(region.getByText("300개", { exact: true })).toBeVisible();
});
