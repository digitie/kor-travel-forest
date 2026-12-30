import { expect, test, type Page } from "@playwright/test";
import { withAdminIdentity } from "./admin-identity-route";
import { requireLoopbackOrigin } from "./mobile-navigation-fixture";
import { signIn } from "./signed-in";

// 필드 채움률 게이트(PR #326): 수집·저장은 성공했지만 채워져 있던 원천 필드가 비어 들어온 원천은 운영 상태 목록에서
// 실패(destructive)가 아니라 경고 톤 "품질 확인"이고, 펼치면 degraded 필드와 원천 규격 확인 안내가 보인다. "확인 필요"에는 센다.
// provider 응답은 route로 고정한다(라이브 E2E는 별도).
const providerRow = (page: Page, name: string) =>
  page.locator("details.provider-row").filter({ has: page.locator("summary", { hasText: name }) });

const item = (source: string, name: string, job: string, extra: Record<string, unknown>) => ({
  source, name, job_name: job, job_status: "success", enabled: true, mode: "scheduled", status: "success",
  interval_seconds: 86400, last_started_at: "2026-12-02T18:40:00Z", last_success_at: "2026-12-02T18:41:00Z",
  error_code: null, ...extra,
});

for (const viewport of [{ width: 390, height: 844 }, { width: 1440, height: 900 }]) {
  test(`필드 채움률 저하를 실패가 아닌 품질 확인으로 보인다 ${viewport.width}px`, async ({ page, baseURL }) => {
    await page.setViewportSize(viewport);
    await signIn(page, requireLoopbackOrigin(baseURL));
    await page.route("**://*.vworld.kr/**", (route) => route.abort());
    let recovered = false;
    await page.route("**/api/**", withAdminIdentity(async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith("/forest/providers")) return route.fulfill({ json: {
        generated_at: "2026-12-02T19:00:00Z", items: [
          item("krforest_recreation_forests", "자연휴양림", "recreation_forest_collection_job", recovered ? {
            field_completeness_status: "ok", degraded_fields: null,
          } : {
            error_code: "field_completeness_degraded", field_completeness_status: "degraded",
            degraded_fields: ["address:all_null", "phone:all_null", "homepage:all_null"] }),
          item("krmount_courses", "숲길 코스", "mountain_course_collection_job", {
            field_completeness_status: "ok", degraded_fields: null }),
          item("krmount_points", "숲길 지점", "trail_point_collection_job", {
            status: "failed", error_code: "collection_failed" }),
        ] } });
      if (url.pathname === "/api/ops/dagster/diagnostics") return route.fulfill({ json: { data: { recent_runs: [], active_runs: [], active_limit_reached: false, schedules: [] }, meta: {} } });
      return route.fulfill({ json: { items: [] } });
    }));
    await page.goto("/collections");
    const degraded = providerRow(page, "자연휴양림");
    const healthy = providerRow(page, "숲길 코스");
    const failed = providerRow(page, "숲길 지점");
    await expect(degraded.locator("summary")).toContainText("품질 확인");
    await expect(degraded.locator("summary")).not.toContainText("부분 완료");
    // 저하 배지는 실패(destructive)가 아니라 경고 톤이다. 진짜 실패는 그대로 destructive다.
    await expect(degraded.locator("summary [data-tone]").first()).toHaveAttribute("data-tone", "warning");
    await expect(failed.locator("summary [data-tone]").first()).toHaveAttribute("data-tone", "destructive");
    await expect(healthy.locator("summary")).not.toContainText("품질 확인");
    await degraded.locator("summary").click();
    await expect(degraded).toContainText("필드 채움률 저하");
    await expect(degraded).toContainText("address:all_null, phone:all_null, homepage:all_null");
    await expect(degraded).not.toContainText("수집 실패");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const search = page.getByRole("searchbox", { name: "제공기관·작업 검색" });
    const originalHeight = (await search.boundingBox())!.height;
    if (viewport.width === 390) {
      await page.evaluate(() => { document.documentElement.style.fontSize = "200%"; });
      await expect.poll(() => search.evaluate(el => el.clientHeight)).toBeGreaterThan(originalHeight);
      await expect.poll(() => search.evaluate(el => {
        const style = getComputedStyle(el);
        return el.clientHeight - parseFloat(style.paddingTop) - parseFloat(style.paddingBottom) >= parseFloat(style.lineHeight) - 1;
      })).toBe(true);
    }
    await search.fill("없는 제공기관");
    await expect(page.getByRole("region", { name: "모든 provider 수집 상태" }).locator("details")).toHaveCount(0);
    await search.fill("KRFOREST");
    await expect(degraded).toBeVisible();
    await expect(healthy).toHaveCount(0);
    await expect(failed).toHaveCount(0);
    recovered = true;
    await page.getByRole("button", { name: "새로고침", exact: true }).click();
    await expect(degraded.locator("summary")).toBeVisible();
    await expect(degraded.locator("summary")).not.toContainText("품질 확인");
    await expect(degraded).not.toContainText("address:all_null");
    await expect(search).toHaveValue("KRFOREST");
    await search.clear();
    await expect(healthy).toBeVisible();
    await expect(failed.locator("summary [data-tone]").first()).toHaveAttribute("data-tone", "destructive");
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  });
}
