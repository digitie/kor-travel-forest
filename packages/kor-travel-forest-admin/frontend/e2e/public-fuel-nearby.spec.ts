import { expect, test, type Page } from "@playwright/test";
import type { Map as MapLibreMap } from "maplibre-gl";
import { FUEL_PRODUCT_LABELS } from "../lib/forest-presentation";
import { isolatePublicFuel, openFuelMapTools } from "./public-fuel-isolation";

test.skip(process.env.E2E_PUBLIC_FUEL !== "true", "공개 유가 전용 시나리오");

const generated = "2026-12-07T00:00:00Z";
const center = { longitude: 126.9776123, latitude: 37.5523456 };
const flagLabels = {
  open_24h: "'24시' 만", self_only: "'셀프주유' 만", carwash: "'자동세차' 만",
  maintenance: "'경정비' 만", cvs: "'편의점' 만", kpetro: "'품질인증주유소' 만",
};
type RankQuery = typeof center & Partial<Record<keyof typeof flagLabels, boolean>> & {
  product_code: string; search_area: "radius_5km" | "viewport"; offset: number;
  bounds?: { west: number; east: number; south: number; north: number }; brands?: string[]; near_min?: number;
};
type MapElement = HTMLElement & { _maplibreMap: MapLibreMap };
const listOf = (page: Page) => page.getByRole("region", { name: "주유소 목록", exact: true });
const sortOf = (page: Page) => page.getByRole("button", { name: "최저가순", exact: true });
const canvasOf = (page: Page) => page.locator(".maplibregl-map");
const rankRows = (page: Page) => listOf(page).getByRole("button", { name: /^\d+위\s*검증주유소-/ });

// 이름순·거리순·지도 묶음순으로 바꾸면 화면 순서가 달라진다. 같은 가격일 때만 거리가 짧은 곳이 먼저다.
const stations = Array.from({ length: 213 }, (_, i) => ({
  station_key: String(2000 - i), name: `검증주유소-${2000 - i}`, address: `서울 용산구 검증길 ${i + 1}`,
  longitude: center.longitude + (i % 2 ? .0015 : -.001), latitude: center.latitude + .001,
  price: 1500 + Math.floor(i / 2), distance_m: i % 2 ? 850 : 350, is_kpetro: i === 0 || i === 212,
}));

async function setup(page: Page, product = "B027") {
  await isolatePublicFuel(page);
  await page.addInitScript(() => {
    const observeLocation = () => { document.documentElement.dataset.locationRequested = "true"; };
    Object.defineProperty(navigator, "geolocation", { value: { getCurrentPosition: observeLocation, watchPosition: observeLocation } });
    Object.defineProperty(navigator, "share", { value: async (data: ShareData) => {
      document.documentElement.dataset.sharedAddress = data.text;
    } });
  });
  // 개별 장소 조회와 지도 묶음 양쪽 모두 가격 순위 응답과 다르게 둔다.
  await page.route("**/api/public/forest/places?*", route => {
    const query = new URL(route.request().url()).searchParams;
    if (query.get("cluster") === "false" && query.get("zoom") === "19") {
      const last = stations[stations.length - 1];
      const place = { ...last, id: Number(last.station_key), kind: "fuel_station", source: "opinet_browser",
        line_names: [], facilities: ["셀프", "24시간", "세차"], is_electronic: true, phone: "02-1234-5678", updated_at: generated,
        prices: ["B027", "D047"].map(product_code => ({ product_code, price: last.price, observed_at: generated })) };
      return route.fulfill({ json: { items: [place], total: 1, clustered: false } });
    }
    if (Number(query.get("zoom")) >= 14) {
      const visible = { id: 101, kind: "fuel_station", source: "opinet_browser", name: "지도 표시 지점", ...center,
        address: "서울 용산구", line_names: [], facilities: [], updated_at: generated,
        prices: ["B027", "D047"].map(product_code => ({ product_code, price: 1990, observed_at: generated })) };
      return route.fulfill({ json: { items: [visible], total: 1, clustered: false } });
    }
    return route.fulfill({ json: {
      items: [], total: 213, clustered: true, truncated: false, available_sources: ["opinet_browser"],
      clusters: [{ ...center, count: 213, kind_counts: { fuel_station: 213 } }],
      fuel_statistics: [], fuel_prices_stale: false,
    } });
  });
  await page.route("**/api/public/forest/stations/*/price-history?*", route => route.fulfill({ json: {
    station_id: Number(stations.at(-1)!.station_key), source: "opinet_browser",
    window: { from_at: "2026-11-07T00:00:00Z", to_at: generated }, items: [], latest_prices: [], next_cursor: null,
  } }));
  await page.route("**/api/public/forest/price-distribution?*", route => route.fulfill({ status: 404, json: {} }));
  const queries: RankQuery[] = [];
  await page.route("**/api/public/forest/nearby", route => {
    const q = route.request().postDataJSON() as RankQuery;
    queries.push(q);
    const candidates = q.self_only ? stations.slice(-2) : q.search_area === "viewport" ? stations.slice(-13) : stations;
    return route.fulfill({ json: {
      search_area: q.search_area, collection: { status: "ready", stale: false },
      products: [{ product_code: q.product_code, product_name: FUEL_PRODUCT_LABELS[q.product_code], station_count: candidates.length,
        ranked_stations: candidates.slice(q.offset, q.offset + 100) }],
    } });
  });
  await page.goto(`/?latitude=${center.latitude}&longitude=${center.longitude}&product=${product}`);
  await expect(page.getByRole("button", { name: "지도 도구" })).toHaveAttribute("aria-expanded", "false");
  await expect(rankRows(page)).toHaveCount(100);
  return queries;
}

async function camera(page: Page) {
  return canvasOf(page).evaluate(el => {
    const map = (el as MapElement)._maplibreMap;
    const { lng: longitude, lat: latitude } = map.getCenter();
    const bounds = map.getBounds();
    return { longitude, latitude, zoom: map.getZoom(), moving: map.isMoving(),
      bounds: { west: bounds.getWest(), south: bounds.getSouth(), east: bounds.getEast(), north: bounds.getNorth() } };
  });
}

// MapLibre의 실제 캔버스 크기로 긴 축의 반폭을 맞춘다(512px 기준 Mercator 월드).
async function moveMap(page: Page, edgeMeters: number) {
  return canvasOf(page).evaluate((el, meters) => {
    const map = (el as MapElement)._maplibreMap;
    const { width, height } = el.getBoundingClientRect();
    const center: [number, number] = [126.9812345, 37.5567891];
    const zoom = Math.log2(40075017 * Math.cos(center[1] * Math.PI / 180) * Math.max(width, height) / (512 * 2 * meters));
    map.jumpTo({ center, zoom });
    return map.getCenter().distanceTo(map.getBounds().getNorthEast());
  }, edgeMeters);
}

test("기본 최저가순은 묶음과 독립적으로 끝까지 읽고, 마지막 결과도 원래 상세 맨 위에서 주소를 공유한다", async ({ page, context }) => {
  await context.grantPermissions(["clipboard-read", "clipboard-write"]);
  const queries = await setup(page);
  const list = listOf(page);
  const initial = await camera(page);
  expect(queries.at(-1)).toMatchObject({ product_code: "B027", search_area: "radius_5km", offset: 0 });
  expect(queries.at(-1)!.longitude).toBeCloseTo(initial.longitude, 7);
  expect(queries.at(-1)!.latitude).toBeCloseTo(initial.latitude, 7);
  await expect(list).toContainText("213곳");
  await expect(list.getByRole("button", { name: "목록 접기" })).toHaveAttribute("aria-expanded", "true");
  // 목록 끝까지 스크롤하면 다음 페이지를 자동으로 읽고, 마지막 버튼은 즉시 사라진다.
  const more = list.getByRole("button", { name: /더 보기/ });
  await more.scrollIntoViewIfNeeded();
  await expect(rankRows(page)).toHaveCount(200);
  await more.scrollIntoViewIfNeeded();
  await expect(rankRows(page)).toHaveCount(213);
  await expect(more).toHaveCount(0);
  expect(queries.filter(q => q.offset > 0).map(q => q.offset)).toEqual([100, 200]);
  const labels = await rankRows(page).allTextContents();
  for (const [i, label] of labels.entries()) {
    expect(label).toContain(stations[i].name);
    expect(label).toContain(stations[i].price.toLocaleString("ko-KR"));
    expect(label).toMatch(new RegExp(`${stations[i].distance_m}\\s*m`));
  }

  const last = stations[stations.length - 1];
  await rankRows(page).last().click();
  const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
  await expect(detail).toContainText(last.name);
  await expect(detail.locator(".fuel-popup-price-summary")).toHaveText(`휘 ${last.price}원`);
  await expect(detail.getByRole("region", { name: "최근 30일 주유소 가격" })).toBeVisible();
  const actions = detail.getByRole("group", { name: `${last.name} 주소와 길찾기` });
  await expect(actions).toBeVisible();
  // 주소 동작은 상세 본문의 맨 위, 주유소 정보는 맨 아래다.
  const [actionsBox, historyBox, infoBox] = await Promise.all([actions, detail.getByRole("region", { name: "최근 30일 주유소 가격" }),
    detail.getByRole("region", { name: "주유소 정보" })].map(async target => (await target.boundingBox())!));
  expect(actionsBox.y + actionsBox.height).toBeLessThanOrEqual(historyBox.y);
  expect(historyBox.y + historyBox.height).toBeLessThanOrEqual(infoBox.y);
  await expect(detail.getByText(last.address, { exact: true })).toHaveCount(1);
  await expect(rankRows(page).filter({ has: page.getByRole("img", { name: "품질인증" }) })).toHaveCount(2);
  // 품질인증은 이름 옆 아이콘이고, 누르면 이름이 나온다. 주유소 정보에는 품질인증·전산보고가 함께 있다.
  await detail.getByRole("button", { name: "품질인증 안내" }).click();
  const quality = page.getByRole("dialog", { name: "품질인증" });
  await expect(quality.getByRole("heading", { name: "품질인증" })).toBeVisible();
  await quality.getByRole("button", { name: "안내 닫기" }).click();
  const badges = detail.getByRole("region", { name: "주유소 정보" }).getByRole("list", { name: "주유소 인증" });
  await expect(badges).toContainText("품질인증");
  await expect(badges).toContainText("전산보고");
  await expect(detail.locator(".fuel-cert-badge")).toHaveCount(2);
  await expect(detail.getByRole("button", { name: "주소 안내" })).toHaveCount(0);
  const titleBox = (await detail.locator(".kt-map-detail-header").boundingBox())!;
  const pillBox = (await actions.getByRole("button", { name: "주소 공유", exact: true }).boundingBox())!;
  expect(Math.abs(pillBox.y - titleBox.y - titleBox.height - 10)).toBeLessThanOrEqual(1);
  for (const name of ["주소 공유", "주소 복사", "길찾기"]) {
    const pill = actions.getByRole("button", { name, exact: true });
    expect((await pill.boundingBox())!.height).toBe(39);
    await expect(pill.locator("svg")).toHaveCount(1);
  }
  await actions.getByRole("button", { name: "주소 공유", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-shared-address", last.address);
  await actions.getByRole("button", { name: "주소 복사", exact: true }).click();
  await expect.poll(() => page.evaluate(() => navigator.clipboard.readText())).toBe(last.address);
  await actions.getByText("길찾기", { exact: true }).click();
  await expect(actions.locator(".station-routes").getByRole("button", { name: "마이현대", exact: true })).toBeVisible();
  await expect(actions.getByRole("link", { name: "네이버지도" })).toHaveAttribute("href", /^https:\/\/map\.naver\.com\//);
  const coords = `${last.latitude},${last.longitude}`;
  await expect(actions.getByRole("link", { name: "카카오맵" })).toHaveAttribute("href", `https://map.kakao.com/link/to/${encodeURIComponent(last.name)},${coords}`);
  await expect(actions.getByRole("link")).toHaveText(["네이버지도", "카카오맵", "Google 지도"]);
  await detail.getByRole("button", { name: "상세 닫기" }).click();
  await expect(detail).toHaveCount(0);
  await expect(rankRows(page).last()).toBeFocused();
  expect(await camera(page)).toMatchObject({ latitude: initial.latitude, longitude: initial.longitude, zoom: initial.zoom });
  await expect(page.locator("html")).not.toHaveAttribute("data-location-requested", "true");
});

for (const width of [320, 390]) {
  test(`${width}px 순위 행은 가격 아래 거리를 두고, 위치 이동은 24px 동그라미이며 터치 영역 44px을 지킨다`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await setup(page);
    const row = rankRows(page).first();
    const [name, price, distance] = await Promise.all(["strong", "b", "span:not(.rank)"].map(async selector => (await row.locator(selector).boundingBox())!));
    expect(distance.y).toBeGreaterThanOrEqual(price.y + price.height - 1);
    expect(Math.abs(distance.x + distance.width - price.x - price.width)).toBeLessThanOrEqual(1);
    expect(name.x + name.width).toBeLessThanOrEqual(price.x);
    const center = listOf(page).getByRole("button", { name: /지도 위치로 이동$/ }).first();
    expect(await center.evaluate(node => getComputedStyle(node).borderTopColor)).toMatch(/, 0\)$|transparent/);
    const box = (await center.boundingBox())!;
    expect(box.width).toBeGreaterThanOrEqual(44); expect(box.height).toBeGreaterThanOrEqual(44);
    const circle = center.locator("svg");
    expect(await circle.evaluate(node => getComputedStyle(node).borderRadius)).toBe("50%");
    expect((await circle.boundingBox())!.width).toBeCloseTo(24, 0);
    const round = (await circle.boundingBox())!, rank = (await row.locator(".rank").boundingBox())!;
    expect(rank.x - round.x - round.width).toBeGreaterThanOrEqual(2);
    expect(rank.x - round.x - round.width).toBeLessThanOrEqual(8);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
}

for (const width of [320, 390, 1440]) {
  test(`${width}px 출처는 접힌 ⓘ로 시작하고 축척은 그 왼쪽, 현재 위치는 지도 왼쪽 아래에 있다`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    await setup(page);
    const credit = page.locator(".maplibregl-ctrl-attrib"), scale = page.locator(".maplibregl-ctrl-scale");
    const locate = page.getByRole("button", { name: "내 위치 주변 유가 보기" });
    const box = async (target: typeof credit) => (await target.boundingBox())!;
    await expect(credit).not.toHaveClass(/maplibregl-compact-show/);
    const map = await box(canvasOf(page)), info = await box(credit), bar = await box(scale), here = await box(locate);
    expect(info.width).toBeLessThanOrEqual(30);
    expect(bar.x + bar.width).toBeLessThanOrEqual(info.x);
    expect(info.x - bar.x - bar.width).toBeLessThanOrEqual(16);
    expect(Math.abs(bar.y + bar.height - info.y - info.height)).toBeLessThanOrEqual(4);
    expect(here.x - map.x).toBeLessThanOrEqual(16);
    expect(map.y + map.height - here.y - here.height).toBeLessThanOrEqual(16);
    expect(Math.min(here.width, here.height)).toBeGreaterThanOrEqual(44);
    expect(here.x + here.width).toBeLessThanOrEqual(bar.x);
    await locate.click({ trial: true });
    // ⓘ를 누르면 출처가 펼쳐지고 축척은 가리지 않게 위로 비킨다.
    await credit.locator("summary").click();
    await expect(credit).toHaveClass(/maplibregl-compact-show/);
    await expect(credit.locator(".maplibregl-ctrl-attrib-inner")).toBeVisible();
    const raised = await box(scale), open = await box(credit);
    expect(raised.y + raised.height).toBeLessThanOrEqual(open.y);
  });
}

test("목록 접기는 외곽 없는 작은 아이콘이고 44px 영역을 눌러도 접힌다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setup(page);
  const toggle = listOf(page).getByRole("button", { name: "목록 접기" });
  const box = (await toggle.boundingBox())!;
  expect(box.width).toBeCloseTo(20, 0); expect(box.height).toBeCloseTo(20, 0);
  expect(await toggle.evaluate(node => getComputedStyle(node).borderTopWidth)).toBe("0px");
  await page.mouse.click(box.x - 10, box.y - 10);
  await expect(listOf(page).getByRole("button", { name: "목록 펼치기" })).toBeVisible();
});

test("PC 주유소 목록은 720px 폭으로 가운데에 있다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await setup(page);
  for (const part of ["header", ".fuel-station-scroll"]) {
    const box = (await listOf(page).locator(part).first().boundingBox())!;
    expect(box.width).toBeCloseTo(720, 0);
    expect(box.x + box.width / 2).toBeCloseTo(720, 0);
  }
});

test("현위치 점이 화면 안에 있으면 지도 중심 대신 현위치와 주유소를 함께 담는다", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await setup(page);
  await page.evaluate(({ longitude, latitude }) => {
    // setup이 넣은 모의 위치 객체의 동작만 바꾼다.
    Object.assign(navigator.geolocation, {
      getCurrentPosition: (done: (position: unknown) => void) => done({ coords: { longitude, latitude } }),
      watchPosition: () => 1, clearWatch: () => undefined,
    });
  }, center);
  await page.getByRole("button", { name: "내 위치 주변 유가 보기" }).click();
  await expect(page.getByRole("img", { name: "내 위치" })).toBeVisible();
  await expect.poll(() => camera(page)).toMatchObject({ moving: false, zoom: expect.closeTo(14, 6) });
  // 현위치를 왼쪽 가장자리로 밀어, 지도 중심을 담을 때와 결과가 달라지게 한다.
  await canvasOf(page).evaluate(el => (el as MapElement)._maplibreMap.panBy([150, 0], { duration: 0 }));
  await listOf(page).getByRole("button", { name: /지도 위치로 이동$/ }).first().click();
  await expect.poll(async () => {
    const [dot, map] = [(await page.getByRole("img", { name: "내 위치" }).boundingBox())!, (await canvasOf(page).boundingBox())!];
    return Math.abs(dot.x + dot.width / 2 - map.x - map.width / 2);
  }).toBeLessThan(40);
});

for (const width of [390, 1440]) {
  test(`${width}px 주유소의 상세·목록 위치 이동은 직전 위치와 주유소를 함께 보이고 확대하지 않으며 필터를 유지한다`, async ({ page }) => {
    await page.setViewportSize({ width, height: width === 390 ? 844 : 900 });
    const queries = await setup(page, "D047");
    const list = listOf(page);
    const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
    const filterButton = page.getByRole("button", { name: /^유종·필터/ });
    await filterButton.click();
    const menu = page.getByRole("dialog", { name: "유종·필터" });
    await menu.getByRole("checkbox", { name: flagLabels.self_only, exact: true }).check();
    await page.keyboard.press("Escape");
    await expect(rankRows(page)).toHaveCount(2);

    const zoom = (await camera(page)).zoom + 1;
    await canvasOf(page).locator(".maplibregl-ctrl-zoom-in").click();
    await expect.poll(() => camera(page)).toMatchObject({ moving: false, zoom: expect.closeTo(zoom, 6) });
    const initial = await camera(page);
    const position = (target: typeof center) => ({
      longitude: expect.closeTo(target.longitude, 6), latitude: expect.closeTo(target.latitude, 6),
    });
    // 두 점이 모두 지도 안이면서 요약 패널에 가리지 않아야 한다.
    const uncovered = (points: (typeof center)[]) => canvasOf(page).evaluate((el, points) => {
      const map = (el as MapElement)._maplibreMap, box = el.getBoundingClientRect();
      const summary = document.querySelector(".public-fuel-summary")!.getBoundingClientRect();
      return !map.isMoving() && points.every(({ longitude, latitude }) => {
        const { x, y } = map.project([longitude, latitude]);
        const left = box.left + x, top = box.top + y;
        const covered = left >= summary.left && left <= summary.right && top >= summary.top && top <= summary.bottom;
        return x >= 0 && x <= box.width && y >= 0 && y <= box.height && !covered;
      });
    }, points);
    const moveTo = async (target: typeof center, click: () => Promise<void>) => {
      const before = await camera(page);
      await click();
      await expect(detail).toBeHidden();
      await expect.poll(() => uncovered([before, target])).toBe(true);
      expect((await camera(page)).zoom).toBeLessThanOrEqual(before.zoom + 1e-6);
    };
    const expectRanking = async () => {
      const now = await camera(page);
      await expect.poll(() => queries.at(-1)).toMatchObject({ ...position(now), product_code: "D047", self_only: true, offset: 0 });
    };

    // 두 순위 지점과 지도 목록의 지점을 구분해 잘못된 행·기존 선택을 중심으로 쓰는 경우도 잡는다.
    const [rowStation, detailStation] = stations.slice(-2);
    await rankRows(page).last().click();
    await expect(detail.getByRole("heading", { name: detailStation.name, exact: true })).toBeVisible();
    await expect.poll(() => camera(page)).toMatchObject({ ...position(initial), moving: false, zoom: expect.closeTo(zoom, 6) });
    const toMap = detail.getByRole("button", { name: "지도 위치로 이동", exact: true });
    const title = (await detail.getByRole("heading", { name: detailStation.name }).boundingBox())!, icon = (await toMap.boundingBox())!;
    const panel = (await detail.boundingBox())!, circle = (await toMap.locator("svg").boundingBox())!;
    expect((await toMap.innerText()).trim()).toBe("");
    expect(icon.x - panel.x).toBeLessThanOrEqual(12);
    expect(icon.x + icon.width).toBeLessThanOrEqual(title.x);
    expect(icon.width).toBeGreaterThanOrEqual(44);
    expect(circle.width).toBeCloseTo(31, 0);
    await moveTo(detailStation, () => toMap.click());
    await expectRanking();

    await moveTo(rowStation, () => list.getByRole("button", { name: rowStation.name + " 지도 위치로 이동", exact: true }).click());
    await expectRanking();

    // 멀리 떨어진 곳을 보다가 이동하면 둘 다 보이도록 축소한다.
    await canvasOf(page).evaluate(el => (el as MapElement)._maplibreMap.panBy([2500, 600], { duration: 0 }));
    await expect.poll(async () => (await camera(page)).moving).toBe(false);
    const far = await camera(page);
    await moveTo(rowStation, () => list.getByRole("button", { name: rowStation.name + " 지도 위치로 이동", exact: true }).click());
    expect((await camera(page)).zoom).toBeLessThan(far.zoom - .5);
    await canvasOf(page).evaluate((el, at) => (el as MapElement)._maplibreMap.jumpTo(at), { center: [rowStation.longitude, rowStation.latitude] as [number, number], zoom });
    await expect(list.getByRole("button", { name: rowStation.name + " 지도 위치로 이동", exact: true })).toBeVisible();

    // 강조 마커의 실제 화면 좌표를 눌러 아래 캔버스로 클릭이 통과하는 회귀를 잡는다.
    const marker = canvasOf(page).getByRole("button", { name: new RegExp(rowStation.name), pressed: true });
    await expect(marker).toBeVisible();
    const point = await marker.evaluate(element => {
      const box = element.getBoundingClientRect();
      const x = box.left + box.width / 2, y = box.top + box.height / 2;
      return { x, y, hitsMarker: element.contains(document.elementFromPoint(x, y)) };
    });
    expect(point.hitsMarker).toBe(true);
    await page.mouse.click(point.x, point.y);
    await expect(detail.getByRole("heading", { name: rowStation.name, exact: true })).toBeVisible();
    await detail.getByRole("button", { name: "상세 닫기" }).click();

    await openFuelMapTools(page);
    await sortOf(page).click();
    await expect(sortOf(page)).toHaveAttribute("aria-pressed", "false");
    await moveTo(center, () => list.getByRole("button", { name: "지도 표시 지점 지도 위치로 이동", exact: true }).click());
    await expect(sortOf(page)).toHaveAttribute("aria-pressed", "false");
    await filterButton.click();
    await expect(menu.getByRole("checkbox", { name: flagLabels.self_only, exact: true })).toBeChecked();
    await expect(menu.getByRole("checkbox", { name: "경유", exact: true })).toBeChecked();
  });

  test(`${width}px 지도 이동으로 범위·중심이 바뀌고 접기와 정렬 전환은 카메라를 유지한다`, async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    const queries = await setup(page);
    const list = listOf(page);
    const initial = await camera(page);
    await list.getByRole("button", { name: "목록 접기" }).click();
    await openFuelMapTools(page);
    await sortOf(page).click();
    await expect(sortOf(page)).toHaveAttribute("aria-pressed", "false");
    await expect(list.getByRole("button", { name: "목록 펼치기" })).toHaveAttribute("aria-expanded", "false");
    await list.getByRole("button", { name: "목록 펼치기" }).click();
    await expect(list.getByRole("button", { name: "지도 표시 지점 서울 용산구", exact: true })).toBeVisible();
    await expect(rankRows(page)).toHaveCount(0);
    await list.getByRole("button", { name: "목록 접기" }).click();
    await openFuelMapTools(page);
    await sortOf(page).click();
    await expect(list.getByRole("button", { name: "목록 펼치기" })).toHaveAttribute("aria-expanded", "false");
    await list.getByRole("button", { name: "목록 펼치기" }).click();
    await expect(rankRows(page)).toHaveCount(100);
    expect(await camera(page)).toMatchObject({ latitude: initial.latitude, longitude: initial.longitude, zoom: initial.zoom });
    await moveMap(page, 6000);
    await expect(rankRows(page)).toHaveCount(13);
    const moved = await camera(page);
    const latest = queries.at(-1)!;
    expect(latest).toMatchObject({ search_area: "viewport", offset: 0 });
    expect(latest.longitude).toBeCloseTo(moved.longitude, 7);
    expect(latest.latitude).toBeCloseTo(moved.latitude, 7);
    for (const key of ["west", "south", "east", "north"] as const) {
      expect(latest.bounds?.[key]).toBeCloseTo(moved.bounds[key], 7);
    }
    await expect(list).toContainText("13곳");
    await expect(rankRows(page).first()).toContainText(stations.at(-13)!.name);
    // 모서리는 5km 밖이어도 모든 변의 중점이 5km 안이면 반경으로 돌아가야 한다.
    expect(await moveMap(page, 4950)).toBeGreaterThan(5000);
    await expect(rankRows(page)).toHaveCount(100);
    expect(queries.at(-1)).toMatchObject({ search_area: "radius_5km", offset: 0 });
    expect(queries.at(-1)).not.toHaveProperty("bounds");
    await expect(canvasOf(page)).toHaveCount(1);
    await expect(page.locator("html")).not.toHaveAttribute("data-location-requested", "true");
  });
}

test("지도 유종·조건을 그대로 순위 요청에 보내고 새 필터는 첫 페이지에서 시작한다", async ({ page }) => {
  const queries = await setup(page);
  const before = queries.at(-1)!;
  for (const key of [...Object.keys(flagLabels), "brands", "near_min", "bounds"]) expect(before).not.toHaveProperty(key);
  await listOf(page).getByRole("button", { name: /더 보기/ }).press("Enter");
  await expect(rankRows(page)).toHaveCount(200);
  await page.getByRole("button", { name: /^유종·필터/ }).click();
  const menu = page.getByRole("dialog", { name: "유종·필터" });
  for (const label of Object.values(flagLabels)) await menu.getByRole("checkbox", { name: label, exact: true }).check();
  await menu.getByRole("combobox", { name: /지도 최저가/ }).selectOption("70");
  await menu.getByRole("checkbox", { name: /알뜰주유소/ }).uncheck();
  const flags = Object.fromEntries(Object.keys(flagLabels).map(key => [key, true]));
  await expect.poll(() => queries.at(-1)).toMatchObject({ ...flags, product_code: "B027", offset: 0, near_min: 70,
    brands: ["SKE", "GSC", "HDO", "SOL", "NHO", "RTX", "NCO", "ETC"] });
  await menu.getByRole("checkbox", { name: "경유", exact: true }).check();
  await expect.poll(() => queries.at(-1)).not.toHaveProperty("near_min");
  await page.keyboard.press("Escape");
  const product = listOf(page).getByRole("combobox", { name: "정렬 기준 유종" });
  await expect(product.locator("option")).toHaveText(["휘발유", "경유"]);
  await product.selectOption("D047");
  await expect.poll(() => queries.at(-1)).toMatchObject({ ...flags, product_code: "D047", offset: 0 });
  expect(queries.at(-1)).not.toHaveProperty("near_min");
  await expect(rankRows(page)).toHaveCount(2);
  await expect(rankRows(page).first()).toContainText(stations.at(-2)!.name);
});

for (const product of ["D047", "B034", "C004", "K015"]) {
  test(`기존 유종 링크 ${product}로 열면 해당 유종의 순위를 요청한다`, async ({ page }) => {
    const queries = await setup(page, product);
    expect(queries.at(-1)).toMatchObject({ product_code: product, search_area: "radius_5km", offset: 0 });
  });
}
