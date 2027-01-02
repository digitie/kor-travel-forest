import { expect, type Page } from "@playwright/test";

export const PHONE = { width: 390, height: 844 };
export const list = (page: Page) => page.getByRole("region", { name: "이 화면의 장소" });
export const sheet = (page: Page) => page.locator(".kt-detail-sheet");
export const row = (page: Page, name: string) => list(page).getByRole("button", { name });
export const markers = (page: Page) => page.locator(".maplibregl-marker[role=button]");

type TestMap = { getCenter(): { lng: number; lat: number }; unproject(point: [number, number]): { lng: number; lat: number }; getZoom(): number; jumpTo(to: object): void; isMoving(): boolean; queryRenderedFeatures(options: object): unknown[] };
/** 지도에 직접 묻는다. 지도는 자기 컨테이너에 매달려 있다. */
export const onMap = async <T>(page: Page, ask: (map: TestMap) => T) => {
  await page.waitForFunction(() => "_maplibreMap" in (document.querySelector(".maplibregl-map") ?? {}));
  return page.evaluate(`(${ask})(document.querySelector(".maplibregl-map")._maplibreMap)`) as Promise<T>;
};
/** 움직임이 끝난 지도에서 가리지 않은 부분의 가운데. 휴대폰에서는 시트가 가린 만큼 위로 비켜 있어 경도만 견준다. */
export const longitude = async (page: Page) => {
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  return onMap(page, map => {
    const { left, width, height } = document.querySelector(".maplibregl-map")!.getBoundingClientRect();
    // 넓은 화면의 상세 카드는 지도의 왼쪽을 덮는다.
    const card = document.querySelector('.kt-detail-sheet[data-docked="true"]')?.getBoundingClientRect();
    return map.unproject([(width + Math.max(0, (card?.right ?? 0) - left)) / 2, height / 2]).lng;
  });
};

export async function open(page: Page, query = "") {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(`/${query}`);
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  return errors;
}

/** 멈춘 지도의 자리. */
export async function spot(page: Page) {
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  return onMap(page, map => { const { lng, lat } = map.getCenter(); return { lng, lat, zoom: map.getZoom() }; });
}
export async function expectSpot(page: Page, wanted: Awaited<ReturnType<typeof spot>>) {
  await expect.poll(async () => { const at = await spot(page); return Math.max(Math.abs(at.lng - wanted.lng), Math.abs(at.lat - wanted.lat), Math.abs(at.zoom - wanted.zoom)); }).toBeLessThan(.001);
}
export async function expectMoved(page: Page, from: Awaited<ReturnType<typeof spot>>) {
  await expect.poll(async () => { const at = await spot(page); return Math.abs(at.lng - from.lng) + Math.abs(at.lat - from.lat) + Math.abs(at.zoom - from.zoom); }).toBeGreaterThan(.05);
}
/** 이 화면에서 연 창의 기록 수. 닫은 뒤 빈 기록이 남지 않았는지 본다. */
export const records = (page: Page) => page.evaluate(() => (history.state as { ktBack?: { above: number } } | null)?.ktBack?.above ?? 0);
/** 앞 페이지를 하나 두고 지도를 연다. 열린 것이 없을 때의 뒤로 가기가 그리로 가야 한다. */
export async function openAfter(page: Page, query = "") {
  await page.route("**/before", route => route.fulfill({ contentType: "text/html; charset=utf-8", body: "<title>앞 페이지</title>" }));
  await page.goto("/before");
  return open(page, query);
}
/** 지도 표식을 누른다. 시트에 가려도 키보드로는 누를 수 있다. */
export async function press(page: Page, name: string) {
  await page.locator(`.maplibregl-marker[aria-label^="${name}"]`).focus();
  await page.keyboard.press("Enter");
}
export const expectLeft = (page: Page) => expect(page).toHaveTitle("앞 페이지");
