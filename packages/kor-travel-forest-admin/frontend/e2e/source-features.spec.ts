import { expect, test, type Locator, type Page, type Route } from "@playwright/test";
import type { SourceFeature, SourceFeatureList } from "@/lib/source-features";
import { ADMIN_IDENTITY } from "./admin-identity-route";
import { requireLoopbackOrigin } from "./mobile-navigation-fixture";

const NOW = "2026-12-22T05:00:00Z";
const PNG = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGP4+vXrfwAJoQPf1gvoUgAAAABJRU5ErkJggg==", "base64");
const regions: [string, number, number][] = [["강원특별자치도", 128.2, 37.7], ["경상남도", 128.1, 35.3], ["충청북도", 127.8, 36.8]];
const items: SourceFeature[] = Array.from({ length: 40 }, (_, index) => {
  const [region, longitude, latitude] = regions[index % 3];
  return {
    id: index + 1, source_entity_id: `숲${index + 1}::${region}`, name: index ? `${region} 자연휴양림 ${index + 1}` : "춘천숲자연휴양림",
    longitude: longitude + (index % 7) * 0.12, latitude: latitude + (index % 5) * 0.1, region_name: region,
    address: `${region} 산속시 숲길로 ${index + 1}`, phone_number: "033-000-0000", homepage_url: "https://example.invalid/",
    operating_status: index === 1 ? "휴장" : null, revision: 1, changed_at: NOW, last_seen_at: NOW, retired_at: null,
    attributes: { forest_type: "공유림", capacity: "100", entrance_fee: "0", accommodation_available: "Y",
      main_facilities: "숲속의집+산림휴양관+글램핑장+야영장", institution_name: "산속시청", reference_date: "2026-11-10" },
  };
});

const WORKER = "/maplibre/maplibre-gl-worker.mjs";

/** 지도 worker가 죽으면 마커는 보이지만 선과 타일이 그려지지 않는다. worker 파일의 응답과 console 오류를 모은다. */
function watchMap(page: Page) {
  const errors: string[] = [];
  // 모의하지 않은 관리 API는 시험이 스스로 끊는다. 그 요청의 실패 알림만 오류에서 뺀다.
  const blocked = new Set<string>();
  const block = (route: Route) => { blocked.add(route.request().url()); return route.abort(); };
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    const { url } = message.location();
    if (message.type() === "error" && !blocked.has(url)) errors.push(`${message.text()} ${url}`);
  });
  const worker = page.waitForResponse((response) => new URL(response.url()).pathname === WORKER);
  return { errors, worker, block };
}

/** 화면에 코스 선의 색(#b42318)이 몇 픽셀 있는지 센다. 선은 WebGL로 그려 DOM으로는 볼 수 없다. */
async function routePixels(map: Locator): Promise<number> {
  const png = (await map.screenshot()).toString("base64");
  return map.evaluate(async (_, data) => {
    const bitmap = await createImageBitmap(new Blob([Uint8Array.from(atob(data), (char) => char.charCodeAt(0))], { type: "image/png" }));
    const context = new OffscreenCanvas(bitmap.width, bitmap.height).getContext("2d")!;
    context.drawImage(bitmap, 0, 0);
    const { data: rgba } = context.getImageData(0, 0, bitmap.width, bitmap.height);
    let count = 0;
    for (let i = 0; i < rgba.length; i += 4) {
      if (Math.abs(rgba[i] - 180) < 8 && Math.abs(rgba[i + 1] - 35) < 8 && Math.abs(rgba[i + 2] - 24) < 8) count += 1;
    }
    return count;
  }, png);
}

for (const width of [375, 1440]) test(`자연휴양림 지도와 목록이 같은 항목을 보여 준다 ${width}px`, async ({ page, baseURL }, info) => {
  const origin = requireLoopbackOrigin(baseURL);
  const { errors, worker, block } = watchMap(page);
  await page.route((url) => url.origin !== origin, (route) => route.request().resourceType() === "document"
    ? route.abort() : route.fulfill({ contentType: "image/png", body: PNG }));
  await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "isolated-source-features", url: origin, httpOnly: true, sameSite: "Strict" }]);
  // 좌표가 같은 두 곳은 목록에서 고른다(방화동자연휴양림과 방화동가족휴가촌 같은 경우).
  items[3] = { ...items[3], name: "나란한숲", longitude: items[0].longitude, latitude: items[0].latitude };
  const list: SourceFeatureList = { dataset: "krforest_recreation_forests", title: "자연휴양림", attribution: "공공데이터포털 전국휴양림표준데이터",
    source_url: "https://example.invalid/source", reference_date: null, last_success_at: NOW, last_attempt_failed: false, total: items.length, regions: regions.map(([name]) => name), subsets: {}, items };
  const responses: Record<string, unknown> = {
    "/api/admin/me": ADMIN_IDENTITY, "/api/forest/forest/source-features/krforest_recreation_forests": list,
  };
  await page.route((url) => url.origin === origin && url.pathname.startsWith("/api/"), (route) => {
    const json = responses[new URL(route.request().url()).pathname];
    return json ? route.fulfill({ json }) : block(route);
  });
  await page.setViewportSize({ width, height: 900 });
  await page.goto("/forests/recreation");
  await expect(page.getByRole("heading", { level: 1, name: "자연휴양림" })).toBeVisible();
  const listing = page.getByRole("list", { name: "휴양림 목록" });
  await expect(listing.getByRole("listitem")).toHaveCount(40);
  const map = page.getByRole("region", { name: "휴양림 지도" });
  expect((await worker).status()).toBe(200);
  // 묶음을 눌러 확대하면 낱개 표식이 나온다.
  const clusters = map.getByRole("button", { name: /묶음 — 눌러 확대/ });
  await expect(clusters.first()).toBeVisible({ timeout: 20_000 });
  const before = await clusters.count();
  // 키보드로 눌러도 묶음이 풀린 뒤 초점이 지도 캔버스에 남는다.
  await clusters.first().focus();
  await page.keyboard.press("Enter");
  await expect.poll(async () => (await clusters.count()) !== before || await map.locator(".forest-map-marker").count() > 0).toBe(true);
  await expect(map.locator("canvas.maplibregl-canvas")).toBeFocused();
  await listing.getByRole("button", { name: /춘천숲자연휴양림/ }).click();
  await expect(page.getByRole("article", { name: "춘천숲자연휴양림 상세" })).toContainText("숲속의집, 산림휴양관");
  await expect(map.locator('[aria-pressed="true"]')).toHaveAccessibleName("춘천숲자연휴양림");
  await page.getByRole("button", { name: "닫기", exact: true }).click();
  await map.getByRole("button", { name: /2곳 묶음 — 겹친 항목 선택/ }).click();
  await map.getByRole("region", { name: "겹친 항목 선택" }).getByRole("button", { name: "나란한숲" }).click();
  await expect(page.getByRole("article", { name: "나란한숲 상세" })).toBeVisible();
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await page.screenshot({ path: info.outputPath(`source-features-${width}.png`) });
  await page.getByLabel("시도", { exact: true }).selectOption("충청북도");
  await expect(listing.getByRole("listitem")).toHaveCount(13);
  await expect(page.getByRole("article")).toHaveCount(0);
  expect(errors).toEqual([]);
});

for (const width of [375, 1440]) test(`숲길 코스는 고른 코스의 끊어진 선을 그대로 그린다 ${width}px`, async ({ page, baseURL }, info) => {
  const origin = requireLoopbackOrigin(baseURL);
  const { errors, worker, block } = watchMap(page);
  await page.route((url) => url.origin !== origin, (route) => route.request().resourceType() === "document"
    ? route.abort() : route.fulfill({ contentType: "image/png", body: PNG }));
  await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "isolated-source-features", url: origin, httpOnly: true, sameSite: "Strict" }]);
  const courses = items.slice(0, 12).map((item, index) => ({ ...item, subset: "15098177", name: `가리산_${index + 1}`, region_name: null, address: null, operating_status: null,
    attributes: { mountain_name: "가리산", is_representative: index === 0, length_meters: 5400 + index, part_count: 2, member: `100대명산/가리산/가리산_${index + 1}.gpx` } }));
  const start = [courses[0].longitude!, courses[0].latitude!] as const;
  const path = "/api/forest/forest/source-features/krmount_courses";
  const queries: string[] = [];
  await page.route((url) => url.origin === origin && url.pathname.startsWith("/api/"), (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/admin/me") return route.fulfill({ json: ADMIN_IDENTITY });
    if (url.pathname === `${path}/1/geometry`) return route.fulfill({ json: { type: "MultiLineString", coordinates: [
      [start, [start[0] + 0.02, start[1] + 0.015], [start[0] + 0.03, start[1] + 0.01]], [[start[0] + 0.04, start[1] + 0.02], [start[0] + 0.06, start[1] + 0.025]]] } });
    if (url.pathname !== path) return block(route);
    queries.push(url.search);
    const found = url.searchParams.get("q") ? [] : courses;
    return route.fulfill({ json: { dataset: "krmount_courses", title: "숲길 코스", attribution: "한국등산·트레킹지원센터 숲길 GPX", source_url: "https://example.invalid/source",
      last_success_at: NOW, last_attempt_failed: false, total: found.length, regions: [], subsets: { "15098177": "100대 명산", "15098179": "오감만족 숲길" }, items: found } });
  });
  await page.setViewportSize({ width, height: 900 });
  await page.goto("/forests/courses");
  const listing = page.getByRole("list", { name: "숲길 코스 목록" });
  await expect(listing.getByRole("listitem")).toHaveCount(12);
  const map = page.getByRole("region", { name: "숲길 코스 지도" });
  expect((await worker).status()).toBe(200);
  await expect(map.locator(".map-cluster, .forest-map-marker").first()).toBeVisible({ timeout: 20_000 });
  const before = await routePixels(map);
  await listing.getByRole("button", { name: /^가리산_1\s*대표/ }).click();
  await expect(page.getByRole("article", { name: "가리산_1 상세" })).toContainText("2개로 나뉨");
  await expect(map.locator('[aria-pressed="true"]')).toHaveAccessibleName("가리산_1");
  await map.scrollIntoViewIfNeeded();
  await expect.poll(() => routePixels(map), { message: "코스 선이 지도에 그려진다" }).toBeGreaterThan(before + 300);
  await page.screenshot({ path: info.outputPath(`source-courses-${width}.png`) });
  await expect.poll(() => page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await page.getByLabel("코스·산 이름 검색").fill("없는 산");
  await expect(page.getByText("검색 결과 없음")).toBeVisible();
  expect(queries[0]).toContain("subset=15098177");
  expect(errors).toEqual([]);
});
