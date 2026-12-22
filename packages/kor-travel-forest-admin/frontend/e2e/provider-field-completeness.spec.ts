import { expect, test, type Page } from "@playwright/test";
import { withAdminIdentity } from "./admin-identity-route";

// 필드 채움률 게이트(PR #326): 수집·저장은 성공했지만 채워져 있던 원천 필드가 비어 들어온 원천은 운영 상태 목록에서
// 실패(destructive)가 아니라 경고 톤 "품질 확인"이고, 펼치면 degraded 필드와 원천 규격 확인 안내가 보인다. "확인 필요"에는 센다.
// provider 응답은 route로 고정한다(라이브 E2E는 별도).
const providerRow = (page: Page, name: string) =>
  page.locator("details.provider-row").filter({ has: page.locator("summary", { hasText: name }) });

const item = (source: string, name: string, job: string, extra: Record<string, unknown>) => ({
  source, name, job_name: job, job_status: "success", enabled: true, mode: "scheduled", status: "success",
  interval_seconds: 86400, last_started_at: "2026-12-02T18:40:00Z", last_success_at: "2026-12-02T18:41:00Z",
  next_due_at: null, error_code: null, isolated_rows: null, job_isolated_rows: null, ...extra,
});

for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
  test(`필드 채움률 저하를 실패가 아닌 품질 확인으로 보인다 ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "field-completeness-e2e",
      url: process.env.E2E_BASE_URL ?? "http://127.0.0.1:12351", httpOnly: true, sameSite: "Strict" }]);
    await page.route("**://*.vworld.kr/**", (route) => route.abort());
    await page.route("**/api/**", withAdminIdentity(async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/forest/providers")) return route.fulfill({ json: {
        generated_at: "2026-12-02T19:00:00Z", ferry_window_start: "2026-12-03", ferry_window_end: "2026-12-12",
        ferry_expected_snapshots: 0, ferry_stored_snapshots: 0, items: [
          item("krex_rest_area", "휴게소 기준정보", "rest_area_reference_collection_job", {
            error_code: "field_completeness_degraded", field_completeness_status: "degraded",
            degraded_fields: ["route_name:all_null", "direction:all_null", "has_gas_station:all_null"] }),
          item("krex_rest_area_fuel", "휴게소 주유소 유가", "rest_area_fuel_price_collection_job", {
            field_completeness_status: "ok", degraded_fields: null }),
          item("krex_rest_area_food", "휴게소 먹거리(코드·메뉴)", "rest_area_food_collection_job", {
            status: "failed", error_code: "collection_failed" }),
        ] } });
      if (url.pathname === "/api/address-refresh") return route.fulfill({ status: 503, json: {} });
      if (url.pathname === "/api/ops/dagster/diagnostics") return route.fulfill({ json: { data: { recent_runs: [], active_runs: [], active_limit_reached: false, schedules: [] }, meta: {} } });
      return route.fulfill({ json: { items: [] } });
    }));
    await page.goto("/collections");
    const degraded = providerRow(page, "휴게소 기준정보");
    const healthy = providerRow(page, "휴게소 주유소 유가");
    const failed = providerRow(page, "휴게소 먹거리(코드·메뉴)");
    await expect(degraded.locator("summary")).toContainText("품질 확인");
    await expect(degraded.locator("summary")).not.toContainText("부분 완료");
    // 저하 배지는 실패(destructive)가 아니라 경고 톤이다. 진짜 실패는 그대로 destructive다.
    await expect(degraded.locator("summary [data-tone]").first()).toHaveAttribute("data-tone", "warning");
    await expect(failed.locator("summary [data-tone]").first()).toHaveAttribute("data-tone", "destructive");
    await expect(healthy.locator("summary")).not.toContainText("품질 확인");
    await degraded.locator("summary").click();
    await expect(degraded).toContainText("필드 채움률 저하");
    await expect(degraded).toContainText("route_name:all_null, direction:all_null, has_gas_station:all_null");
    await expect(degraded).not.toContainText("수집 실패");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}
