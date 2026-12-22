import { expectAdminShellWidth } from "@kor-travel/ui/ops-browser-test";
import { expect, test } from "@playwright/test";
import { ADMIN_IDENTITY } from "./admin-identity-route";
import { requireLoopbackOrigin } from "./mobile-navigation-fixture";

const station = {
  station_id: "EV001", provider_id: "EV001", name: "한빛도서관", address: "한빛로 12",
  operator: "한빛에너지", hours: "24시간", latitude: 37.55, longitude: 126.98,
  available: 1, total: 1, max_kw: 100,
  chargers: [{ id: "01", kind: "04", kw: 100, status: "2", updated: "20261119095803" }],
};

for (const width of [320, 390, 1440]) {
  test("충전소 메뉴·키보드 상세·지도 목적지와 검색 " + width + "px", async ({ page, baseURL }) => {
    const origin = requireLoopbackOrigin(baseURL);
    await page.setViewportSize({ width, height: width === 320 ? 568 : 900 });
    await page.context().addCookies([{
      name: "kor_travel_forest_admin_session", value: "isolated-mobile-navigation",
      url: origin, httpOnly: true, sameSite: "Strict",
    }]);
    await page.route(url => url.origin !== origin, route => route.abort());
    const pages: string[] = [];
    await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), route => {
      const url = new URL(route.request().url());
      if (url.pathname === "/api/admin/me") return route.fulfill({ json: ADMIN_IDENTITY });
      if (url.pathname !== "/api/forest/forest/ev/stations") return route.abort();
      const q = url.searchParams.get("q");
      if (q === "도서관") {
        const offset = url.searchParams.get("offset");
        pages.push(offset + "/" + (url.searchParams.get("generation") ?? "-"));
        if (pages.length === 2) return route.fulfill({ status: 503, json: {} });
        return route.fulfill({ json: {
          collected_at: "2026-11-19T01:00:00Z", generation: "a".repeat(64), has_more: offset === "0",
          items: Array.from({ length: offset === "0" ? 10 : 1 }, (_, i) => {
            const id = "EV" + (Number(offset) + i);
            return { ...station, name: station.name + id, station_id: id, provider_id: id };
          }),
        } });
      }
      if (q === "준비") return route.fulfill({ status: 503, json: { code: "EXPORT_NO_HISTORY" } });
      return route.fulfill({ json: {
        collected_at: "2026-11-19T01:00:00Z", generation: "a".repeat(64), has_more: false,
        items: q === "빈 검색" ? [] : [station, { ...station, station_id: "EV002", provider_id: "EV002",
          name: "긴이름".repeat(30), address: "LongAddress".repeat(12), longitude: null }],
      } });
    });
    await page.goto("/ev-stations");
    if (width < 1024) await page.getByRole("button", { name: "메뉴 열기" }).click();
    const link = page.getByRole("link", { name: "전기차 충전소", exact: true });
    await expect(link).toHaveAttribute("href", "/ev-stations");
    await expect(link).toHaveAttribute("aria-current", "page");
    if (width < 1024) await page.keyboard.press("Escape");
    const main = page.getByRole("main");
    await expect(main.getByText(/실시간과 다를 수/)).toBeVisible();
    const detail = main.locator("summary").first();
    await detail.focus();
    await detail.press("Enter");
    await expect(main.getByText("상태 갱신 2026-11-19 09:58:03").first()).toBeVisible();
    const map = main.getByRole("link", { name: /카카오맵/ });
    await expect(map).toHaveCount(1);
    await expect(map).toHaveAttribute("href", "https://map.kakao.com/link/map/" + encodeURIComponent(station.name) + ",37.55,126.98");
    await expectAdminShellWidth(page, { tolerance: 1 });
    const box = main.getByRole("searchbox");
    for (const target of [box, main.getByRole("button", { name: "검색", exact: true }), detail, map]) {
      expect(await target.evaluate(node => node.getBoundingClientRect().height)).toBeGreaterThanOrEqual(44);
    }
    await box.fill("도서관");
    await box.press("Enter");
    const next = main.getByRole("button", { name: "다음", exact: true });
    await expect(next).toBeVisible();
    await box.fill("작성 중인 새 검색어");
    const heading = main.getByRole("heading", { level: 2 });
    for (const [action, number] of [["다음", 2], ["다시 조회", 2], ["이전", 1]] as const) {
      await main.getByRole("button", { name: action, exact: true }).click();
      await expect(heading).toHaveText("‘도서관’ 검색 결과 · " + number + "페이지");
      await expect(heading).toBeFocused();
      await expect(heading).toBeInViewport();
      await expect(box).toHaveValue("작성 중인 새 검색어");
    }
    await expect(next).toBeVisible();
    const generation = "a".repeat(64);
    expect(pages).toEqual(["0/-", "10/" + generation, "10/" + generation, "0/" + generation]);
    await box.fill("준비");
    await box.press("Enter");
    await expect(main.getByText("아직 공개된 충전소 자료가 없습니다.")).toBeVisible();
    await expect(main.getByRole("article")).toHaveCount(0);
    await box.fill("빈 검색");
    await box.press("Enter");
    await expect(main.getByText(/검색 결과가 없습니다/)).toBeVisible();
    await expect(main.locator("time")).toHaveAttribute("datetime", "2026-11-19T01:00:00Z");
  });
}
