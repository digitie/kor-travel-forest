import { expect, test, type Page } from "@playwright/test";

import { KIDS, LODGE, mock, NEW_PLACES, PARK, PEAK_TRAIL, ROUTE, UNPLACED } from "./fixtures";
import { expectLeft, expectMoved, expectSpot, list, onMap, open, openAfter, PHONE, press, records, row, sheet, spot } from "./screen";

const PC = { width: 1440, height: 900 };
const heading = (page: Page, name: string) => sheet(page).getByRole("heading", { name, exact: true });
const line = (page: Page, name: string | RegExp) => sheet(page).getByRole("button", { name });
const scroll = (page: Page) => sheet(page).locator(".kt-detail-sheet-body");
/** 지도에 새 장소를 더한다. */
const withNew = (page: Page) => mock(page, data => ({ ...data, items: [...data.items, ...NEW_PLACES] }));
const ways = [
  ["뒤로 가기", (page: Page) => page.goBack()],
  ["X", (page: Page) => sheet(page).getByRole("button", { name: "닫기" }).click()],
  ["Escape", (page: Page) => page.keyboard.press("Escape")],
] as const;

test("새 장소는 제 그림으로 나오고, 확대해야 나오는 종류를 알린다", async ({ page }) => {
  await mock(page, data => ({ ...data, items: [...data.items, ...NEW_PLACES], hidden: [{ kind: "trail", label: "봉우리", min_zoom: 11 }, { kind: "geosite", label: "경관자원", min_zoom: 11 }] }));
  await open(page);
  await expect(list(page).getByText("봉우리, 경관자원은 더 확대하면 나옵니다.")).toBeVisible();
  await expect(row(page, "새솔 무장애나눔길")).toContainText("무장애나눔길, 1.2km");
  // 산길 단추에 들지만 산이 아니므로 장소로 연다.
  await row(page, "새솔 무장애나눔길").click();
  await expect(page).toHaveURL(/\?place=00000000-0000-4000-8000-000000000001$/);
});

test("통제 공지를 네 가지로 나누고 지난 이력은 접는다", async ({ page }) => {
  await mock(page);
  await open(page, `?place=${ROUTE.id}`);
  await expect(sheet(page)).toContainText("지금 통제하는지는 이 자료로 알 수 없습니다.");
  for (const name of ["아직 끝나지 않았을 수 있음 1", "날짜를 알 수 없음 1"]) await expect(heading(page, name)).toBeVisible();
  await expect(sheet(page)).not.toContainText("앞으로의 계획");
  await expect(sheet(page)).not.toContainText(/통제 중|열림|개방/);
  const past = line(page, /^지난 이력 1건/);
  await expect(past).toHaveAttribute("aria-expanded", "false");
  await expect(sheet(page).getByText("2025년, 7월 (3일), 호우")).toBeHidden();
  const before = await records(page);
  await past.click();
  await expect(sheet(page).getByText("2025년, 7월 (3일), 호우")).toBeVisible();
  expect(await records(page)).toBe(before);
  await open(page, `?place=${PARK.id}`);
  await expect(heading(page, "앞으로의 계획 1")).toBeVisible();
  await expect(sheet(page).getByText("어느 탐방로인지 확인하지 못함").first()).toBeVisible();
});

test("통제 자료를 받은 적이 없는 것과 받았는데 없는 것을 다르게 적는다", async ({ page }) => {
  await mock(page);
  let controls: typeof ROUTE.controls = null;
  await page.route(`**/v1/public/places/${ROUTE.id}`, route => route.fulfill({ json: { ...ROUTE, controls } }));
  await open(page, `?place=${ROUTE.id}`);
  await expect(sheet(page)).toContainText("통제 자료를 아직 받지 못했습니다. 가기 전에 국립공원공단 공지를 확인하세요.");
  controls = { ...ROUTE.controls!, items: [], total: 0, park_only_count: 0 };
  await open(page, `?place=${ROUTE.id}`);
  await expect(sheet(page)).toContainText("받은 자료에 공지와 이력이 없습니다. 지금 통제하는지는 이 자료로 알 수 없습니다.");
  await expect(line(page, /공지 \d+건/)).toHaveCount(0);
});

test("주소로 찾은 위치와 찾지 못한 위치를 다르게 적는다", async ({ page }) => {
  await mock(page);
  await open(page, `?place=${KIDS.id}`);
  await expect(sheet(page).getByText("주소로 찾은 위치입니다.")).toBeVisible();
  await expect(sheet(page).getByRole("link", { name: "길찾기" })).toBeVisible();
  await open(page, `?place=${UNPLACED.id}`);
  await expect(sheet(page).getByText("위치를 알 수 없어 지도에는 표시하지 않습니다.")).toBeVisible();
  await expect(sheet(page).getByRole("link", { name: "길찾기" })).toHaveCount(0);
});

test("탐방로의 선을 지도에 그린다", async ({ page }) => {
  await mock(page);
  await open(page, `?place=${ROUTE.id}`);
  await expect(heading(page, ROUTE.name)).toBeVisible();
  await expect.poll(() => onMap(page, map => map.queryRenderedFeatures({ layers: ["chosen-line"] }).length)).toBeGreaterThan(0);
});

test("출처를 기관별로 묶는다", async ({ page }) => {
  await mock(page);
  await open(page);
  await page.getByRole("button", { name: "자료 출처 모두 보기" }).click();
  await expect(sheet(page).getByRole("heading", { level: 3 })).toHaveText(["산림청", "국립공원공단", "산림청과 산하 기관"]);
  const left = async (role: "heading" | "link", name: string) => (await sheet(page).getByRole(role, { name, exact: true }).boundingBox())!.x;
  expect(await left("heading", "국립공원공단")).toBe(await left("link", "국립공원 탐방로 통제"));
  await expect(sheet(page)).toContainText("브이월드의 주소 좌표를 씁니다.");
});

for (const [name, size] of [["휴대폰", PHONE], ["PC", PC]] as const) test.describe(name, () => {
  test.use({ viewport: size });

  for (const [how, close] of ways) test(`산, 국립공원, 탐방로를 차례로 열고 ${how}로 하나씩 닫는다`, async ({ page }) => {
    await withNew(page);
    await openAfter(page);
    const first = await spot(page);
    await row(page, "가람산").first().click();
    await expect(sheet(page)).toContainText("산길 1개");
    await expectMoved(page, first);
    const mountain = await spot(page);
    await line(page, /^가람산 국립공원/).click();
    await expect(heading(page, PARK.name)).toBeVisible();
    await line(page, /^지난 이력 1건/).click();
    await expect(sheet(page).getByText("2025년, 11월~12월 (29일), 탐방로 정비")).toBeVisible();
    // 누르려고 화면을 내리는 만큼까지 읽던 자리로 본다.
    await line(page, /^솔고개 ~ 가람봉/).scrollIntoViewIfNeeded();
    const top = await scroll(page).evaluate(element => element.scrollTop);
    await onMap(page, map => map.jumpTo({ center: [127.3, 37.4], zoom: 9 }));
    const park = await spot(page);
    await line(page, /^솔고개 ~ 가람봉/).click();
    await expect(heading(page, ROUTE.name)).toBeVisible();
    await expectMoved(page, park);
    await close(page);
    await expect(heading(page, PARK.name)).toBeVisible();
    await expectSpot(page, park);
    // 펼쳐 둔 줄과 읽던 자리가 그대로다.
    await expect(line(page, /^지난 이력 1건/)).toHaveAttribute("aria-expanded", "true");
    await expect.poll(() => scroll(page).evaluate(element => element.scrollTop)).toBe(top);
    await close(page);
    await expect(sheet(page)).toContainText("산길 1개");
    await expectSpot(page, mountain);
    await close(page);
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, first);
    await expect.poll(() => records(page)).toBe(0);
    await page.goBack();
    await expectLeft(page);
  });

  test("국립공원에서 연 탐방로의 공원 줄은 새로 쌓지 않고 그 공원으로 돌아간다", async ({ page }) => {
    await withNew(page);
    await openAfter(page);
    await press(page, PARK.name);
    await expect(heading(page, PARK.name)).toBeVisible();
    const park = await spot(page), before = await records(page);
    await line(page, /^솔고개 ~ 가람봉/).click();
    await expect(heading(page, ROUTE.name)).toBeVisible();
    await line(page, "가람산 국립공원 공지 4건").click();
    await expect(heading(page, PARK.name)).toBeVisible();
    await expectSpot(page, park);
    await expect.poll(() => records(page)).toBe(before);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await page.goBack();
    await expectLeft(page);
  });

  test("검색에서 연 탐방로에서 공원을 열면 탐방로, 검색 결과 순서로 돌아온다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await page.getByRole("searchbox").fill("솔고개");
    await page.getByRole("region", { name: "검색 결과" }).getByRole("button", { name: /^솔고개/ }).click();
    await expect(heading(page, ROUTE.name)).toBeVisible();
    const route = await spot(page);
    await line(page, "가람산 국립공원 공지 4건").click();
    await expect(heading(page, PARK.name)).toBeVisible();
    await page.goBack();
    await expect(heading(page, ROUTE.name)).toBeVisible();
    await expectSpot(page, route);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expect(page.getByRole("region", { name: "검색 결과" })).toBeVisible();
    await page.goBack();
    await expect(page.getByRole("searchbox")).toHaveValue("");
    await page.goBack();
    await expectLeft(page);
  });

  test("주소로 연 탐방로를 닫으면 지도는 그대로이고, 다음 뒤로 가기는 앞 페이지로 간다", async ({ page }) => {
    await mock(page);
    await openAfter(page, `?place=${ROUTE.id}`);
    await expect(heading(page, ROUTE.name)).toBeVisible();
    await expect.poll(() => onMap(page, map => map.getZoom())).toBeGreaterThan(9);
    const at = await spot(page);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, at);
    await page.goBack();
    await expectLeft(page);
  });

  test("지도에 없는 곳을 검색에서 열어도 지도가 움직이지 않는다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await page.getByRole("searchbox").fill("잣나무");
    const before = await spot(page);
    await page.getByRole("region", { name: "검색 결과" }).getByRole("button", { name: /^새솔재/ }).click();
    await expect(heading(page, UNPLACED.name)).toBeVisible();
    await expectSpot(page, before);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, before);
  });
});

for (const [width, root] of [[320, 16], [320, 32], [390, 16], [390, 32], [1440, 16], [1440, 32]] as const) test(`${width}px, 글자 ${root}px에서 새 자료가 넘치지 않는다`, async ({ page }) => {
  await page.setViewportSize({ width, height: width === 1440 ? 900 : 844 });
  await mock(page);
  await page.addInitScript(size => document.addEventListener("DOMContentLoaded", () => { document.documentElement.style.fontSize = `${size}px`; }), root);
  const queries = [PARK, ROUTE, LODGE, KIDS, UNPLACED].map(({ id }) => `?place=${id}`);
  for (const query of [...queries, `?trail=${encodeURIComponent(PEAK_TRAIL.id)}`, `?trail=${encodeURIComponent(PEAK_TRAIL.id)}&course=${PEAK_TRAIL.courses[0].id}`]) {
    await open(page, query);
    await expect(sheet(page).locator(".kt-map-shell-foot")).toBeVisible();
    for (const fold of await sheet(page).locator(".fold").all()) await fold.click();
    const wide = await sheet(page).evaluate(panel => [panel, ...panel.querySelectorAll<HTMLElement>("*")].filter(element => {
      const { left, right, width: size } = element.getBoundingClientRect(), box = panel.getBoundingClientRect();
      return size > 1 && !element.closest(".sr-only") && (left < box.left - 1 || right > box.right + 1);
    }).map(element => element.outerHTML.slice(0, 120)));
    expect(wide, query).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);
    for (const button of await sheet(page).locator(".fold, .more, .outlink, .intro button").all()) expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  }
});
