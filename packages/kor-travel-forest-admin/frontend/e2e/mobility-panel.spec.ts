import { expect, test, type Locator } from "@playwright/test";
import { ADMIN_IDENTITY } from "./admin-identity-route";
import type { PublicParkingPage } from "@/lib/public-parking";
import type { HighwayRoadCatalog } from "@/lib/highway-map";
import { requireLoopbackOrigin } from "./mobile-navigation-fixture";

const panels = [
  ["/parking-lots", "parking", "전국 주차시설"],
  ["/parking-lots", "parking-live", "연계 주차장 잔여면"],
  ["/highways", "shelters", "졸음쉼터"],
  ["/fuel", "ev", "전기차 충전소"],
  ["/ferry", "ferry", "여객선 운항 현황"],
  ["/ferry", "forecast", "운항 예보"],
  ["/ferry", "specs", "여객선 제원"],
] as const;

// 문서 폭이 정상이어도 카드 안쪽 격자와 검색 버튼이 넘칠 수 있다.
async function expectFit(card: Locator) {
  await expect.poll(() => card.evaluate(root => {
    const box = root.getBoundingClientRect();
    const nodes = [root, ...root.querySelectorAll<HTMLElement>("[aria-busy], [aria-busy] > *, article p, button, input")];
    return nodes.filter(node => {
      const rect = node.getBoundingClientRect();
      return rect.width === 0 || rect.left < box.left - 1 || rect.right > box.right + 1 ||
        rect.left < -1 || rect.right > window.innerWidth + 1 ||
        (node.tagName !== "INPUT" && node.scrollWidth > node.clientWidth + 1);
    }).map(node => [node.tagName, node.clientWidth, node.scrollWidth]);
  })).toEqual([]);
}

for (const [path, dataset, title] of panels) {
  test(`${title} 긴 이름과 주소, 검색과 페이지 이동이 카드 안에 남는다`, async ({ page, baseURL }) => {
    const origin = requireLoopbackOrigin(baseURL);
    await page.route(url => url.origin !== origin, route => route.abort());
    const errors: string[] = [];
    page.on("pageerror", error => errors.push(error.name));
    await page.context().addCookies([{
      name: "kor_travel_forest_admin_session", value: "isolated-mobile-navigation",
      url: origin, httpOnly: true, sameSite: "Strict",
    }]);
    // 메뉴 공통 모의 응답에는 주차장 수집 상태가 없어 첫 렌더링부터 경로별 응답이 필요하다.
    const collected_at = new Date().toISOString();
    const responses: Record<string, unknown> = {
      "/api/admin/me": ADMIN_IDENTITY,
      "/api/forest/forest/parking-lots": {
        generated_at: collected_at, items: [], has_more: false, next_cursor: null,
        collection: { source: "datagokr_parking_lots", last_success_at: collected_at,
          failed: false, stale: false, last_attempt_failed: false },
      } satisfies PublicParkingPage,
      "/api/forest/forest/highways/roads": {
        fetched_at: collected_at, stale: false, source_url: "https://example.invalid/roads", items: [],
      } satisfies HighwayRoadCatalog,
      "/api/forest/forest/highways/traffic": { items: [] },
      "/api/forest/forest/highways/incidents": { items: [] },
      "/api/forest/forest/ferry/reference": { items: [] },
      "/api/forest/forest/features/places": {
        items: [], total: 0, truncated: false, clustered: false, available_sources: [], fuel_regions: [],
      },
    };
    await page.route(url => url.origin === origin && url.pathname.startsWith("/api/"), route => {
      const json = responses[new URL(route.request().url()).pathname];
      return json ? route.fulfill({ json }) : route.abort();
    });
    await page.setViewportSize({ width: 390, height: 844 });
    const name = "제주여객터미널".repeat(8) + "LongName".repeat(12);
    const address = "SeoulRoad".repeat(12) + "서울특별시".repeat(10);
    await page.route(url => url.origin === origin && url.pathname === `/api/forest/forest/mobility/${dataset}`, route => {
      const params = new URL(route.request().url()).searchParams;
      if (params.get("q")) return route.fulfill({ status: 422, json: { detail: "조회 오류 " + address } });
      const next = params.get("offset") === "5";
      const label = (next ? "후속" : "처음") + name;
      return route.fulfill({ json: {
        collected_at, has_more: !next,
        items: [{
          ...(path === "/ferry" ? { vessel_name: label } : { name: label }),
          address, road_address: address, operating_route_name: address,
          control_reason_name: address, vessel_type_name: address, departure_time: "710",
        }],
      } });
    });
    await page.goto(origin + path);
    const summary = page.locator("summary").filter({ hasText: new RegExp(`^${title}$`) });
    const card = page.locator("details").filter({ has: summary });
    await summary.click();
    const article = card.getByRole("article");
    await expect(article).toContainText("처음" + name);
    await expect(article).toContainText(address);
    if (dataset === "ferry" || dataset === "forecast") {
      await expect(article).toContainText("07:10");
    }
    for (const width of [390, 320, 375, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      await expectFit(card);
    }
    await page.setViewportSize({ width: 320, height: 844 });
    await card.getByRole("button", { name: "다음" }).click();
    await expect(article).toContainText("후속" + name);
    await expectFit(card);
    const search = card.getByRole("textbox");
    await search.fill(name.slice(0, 100));
    await expect(search).toBeFocused();
    await page.keyboard.press("Enter");
    await expect(card.getByRole("status")).toHaveText("조회 오류 " + address);
    await expect(search).toBeFocused();
    await expectFit(card);
    expect(errors).toEqual([]);
  });
}
