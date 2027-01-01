import { expect, test, type Page } from "@playwright/test";

import { CENTER, FOREST, mock, SECOND, TRAIL } from "./fixtures";
import { list, onMap, open, PHONE, row, sheet } from "./screen";

const PC = { width: 1440, height: 900 };
const SIZES = [["휴대폰", PHONE], ["PC", PC]] as const;
const chip = (page: Page) => page.getByRole("button", { name: "이전 위치로" });
const picker = (page: Page) => page.getByRole("region", { name: "겹친 장소 고르기" });
const results = (page: Page) => page.getByRole("region", { name: "검색 결과" });
const place = (page: Page, name = "가평숲자연휴양림") => sheet(page).getByRole("heading", { name });

/** 멈춘 지도의 자리. */
async function spot(page: Page) {
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  return onMap(page, map => { const { lng, lat } = map.getCenter(); return { lng, lat, zoom: map.getZoom() }; });
}
async function expectSpot(page: Page, wanted: Awaited<ReturnType<typeof spot>>) {
  await expect.poll(async () => { const at = await spot(page); return Math.max(Math.abs(at.lng - wanted.lng), Math.abs(at.lat - wanted.lat), Math.abs(at.zoom - wanted.zoom)); }).toBeLessThan(.001);
}
async function expectMoved(page: Page, from: Awaited<ReturnType<typeof spot>>) {
  await expect.poll(async () => { const at = await spot(page); return Math.abs(at.lng - from.lng) + Math.abs(at.lat - from.lat) + Math.abs(at.zoom - from.zoom); }).toBeGreaterThan(.05);
}
/** 이 화면에서 연 창의 기록 수. 닫은 뒤 빈 기록이 남지 않았는지 본다. */
const records = (page: Page) => page.evaluate(() => (history.state as { ktBack?: { above: number } } | null)?.ktBack?.above ?? 0);
/** 앞 페이지를 하나 두고 지도를 연다. 열린 것이 없을 때의 뒤로 가기가 그리로 가야 한다. */
async function openAfter(page: Page, query = "") {
  await page.route("**/before", route => route.fulfill({ contentType: "text/html; charset=utf-8", body: "<title>앞 페이지</title>" }));
  await page.goto("/before");
  return open(page, query);
}
/** 지도 표식을 누른다. 시트에 가려도 키보드로는 누를 수 있다. */
async function press(page: Page, name: string) {
  await page.locator(`.maplibregl-marker[aria-label^="${name}"]`).focus();
  await page.keyboard.press("Enter");
}
const expectLeft = (page: Page) => expect(page).toHaveTitle("앞 페이지");

for (const [name, size] of SIZES) test.describe(name, () => {
  test.use({ viewport: size });

  for (const [how, close] of [
    ["뒤로 가기", (page: Page) => page.goBack()],
    ["X", (page: Page) => sheet(page).getByRole("button", { name: "닫기" }).click()],
    ["Escape", (page: Page) => page.keyboard.press("Escape")],
  ] as const) test(`목록에서 연 장소를 ${how}로 닫으면 보던 지도로 돌아온다`, async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await onMap(page, map => map.jumpTo({ center: [127.8, 37.2], zoom: 8.5 }));
    const before = await spot(page);
    await row(page, "가평숲자연휴양림").click();
    await expect(place(page)).toBeVisible();
    await expectMoved(page, before);
    // 상세를 연 뒤 지도를 손으로 옮겼어도 열기 직전으로 간다.
    await onMap(page, map => map.jumpTo({ center: [128.9, 35.9], zoom: 10 }));
    await close(page);
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, before);
    await expect(chip(page)).toHaveCount(0);
    await expect.poll(() => records(page)).toBe(0);
    await page.goBack();
    await expectLeft(page);
  });

  test("지도 표식에서 연 장소를 닫으면 보던 지도로 돌아온다", async ({ page }) => {
    await mock(page);
    await open(page);
    const before = await spot(page);
    await press(page, "가평숲자연휴양림");
    await expect(place(page)).toBeVisible();
    await expectMoved(page, before);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, before);
  });

  test("다른 장소로 거듭 바꿔도 한 번에 닫히고 첫 장소를 누르기 전 지도로 돌아온다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await onMap(page, map => map.jumpTo({ center: [127.8, 37.2], zoom: 8.5 }));
    const before = await spot(page);
    for (const name of ["가평숲자연휴양림", "정릉탐방안내소", "가평숲자연휴양림"]) {
      const last = await spot(page);
      await press(page, name);
      await expect(place(page, name)).toBeVisible();
      await expectMoved(page, last);
      await onMap(page, map => map.jumpTo({ center: [128.9, 35.9], zoom: 10 }));
    }
    if (size === PC) {
      await row(page, "북한산").click();
      await expect(place(page, "북한산 산길 2개")).toBeVisible();
    }
    await expect.poll(() => records(page)).toBe(1);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, before);
    await page.goBack();
    await expectLeft(page);
  });

  test("산에서 표식을 거듭 눌러도 하나만 겹치고, 닫으면 산과 첫 표식을 누르기 전 지도로 돌아온다", async ({ page }) => {
    const hut = { ...TRAIL.facilities[0], id: "55555550-5555-4555-8555-555555555555", name: "대피소", longitude: 126.95, latitude: 37.6 };
    await mock(page);
    await page.route("**/v1/public/trails/**", route => route.fulfill({ json: { ...TRAIL, facilities: [hut] } }));
    await page.route("**/v1/public/places/5555*", route => route.fulfill({ json: { ...hut, label: "대피소",
      address: null, phone_number: null, homepage_url: null, operating_status: null, facts: [], source: TRAIL.source, trail_id: null, retired_at: null, nearby_trails: [] } }));
    await openAfter(page);
    const first = await spot(page);
    await row(page, "북한산").click();
    const mountain = place(page, "북한산 산길 2개");
    await expect(mountain).toBeVisible();
    await expectMoved(page, first);
    await onMap(page, map => map.jumpTo({ center: [127.2, 37.7], zoom: 11.5 }));
    const before = await spot(page);
    // 시설을 열면 산의 시설 대신 이 화면의 표식이 나온다.
    for (const name of ["대피소", "가평숲자연휴양림", "정릉탐방안내소"]) {
      const last = await spot(page);
      await press(page, name);
      await expect(place(page, name)).toBeVisible();
      await expectMoved(page, last);
    }
    await expect.poll(() => records(page)).toBe(2);
    await page.goBack();
    await expect(mountain).toBeVisible();
    await expectSpot(page, before);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, first);
    await page.goBack();
    await expectLeft(page);
  });

  test("검색 결과에서 연 장소는 결과로, 검색은 처음 지도로 돌아온다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    const before = await spot(page);
    await page.getByRole("searchbox").fill("가평");
    await results(page).getByRole("button", { name: /가평숲자연휴양림/ }).click();
    await expect(place(page)).toBeVisible();
    await expectMoved(page, before);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expect(results(page).getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
    await expectSpot(page, before);
    await page.goBack();
    await expect(results(page)).toHaveCount(0);
    await expect(page.getByRole("searchbox")).toHaveValue("");
    await expectSpot(page, before);
    await page.goBack();
    await expectLeft(page);
  });

  test("상세를 보다가 한 검색을 닫으면 보던 상세로 돌아온다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await row(page, "북한산").click();
    const mountain = place(page, "북한산 산길 2개");
    await expect(mountain).toBeVisible();
    const before = await spot(page);
    await page.getByRole("searchbox").fill("가평");
    await results(page).getByRole("button", { name: /가평숲자연휴양림/ }).click();
    await expect(place(page)).toBeVisible();
    await page.goBack();
    await expect(place(page)).toHaveCount(0);
    await expect(results(page).getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
    await page.goBack();
    await expect(results(page)).toHaveCount(0);
    await expect(mountain).toBeVisible();
    await expect(page).toHaveURL(/trail=/);
    await expectSpot(page, before);
    // 닫기 X로 돌아오면 초점은 누른 결과 줄에 있다.
    await page.getByRole("searchbox").fill("가평");
    await results(page).getByRole("button", { name: /가평숲자연휴양림/ }).click();
    await sheet(page).getByRole("button", { name: "닫기" }).click();
    if (size === PHONE) await expect(results(page).getByRole("button", { name: /가평숲자연휴양림/ })).toBeFocused();
    await page.goBack();
    await expect(mountain).toBeVisible();
    // 지우기 단추도 같다.
    await page.getByRole("searchbox").fill("가평");
    await page.getByRole("button", { name: "검색 지우기" }).click();
    await expect(mountain).toBeVisible();
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await page.goBack();
    await expectLeft(page);
  });

  test("Escape는 검색 결과를 닫는다", async ({ page }) => {
    await mock(page);
    await open(page);
    await page.getByRole("searchbox").fill("가평");
    await results(page).getByRole("button", { name: /가평숲자연휴양림/ }).focus();
    await page.keyboard.press("Escape");
    await expect(results(page)).toHaveCount(0);
    await expect(page.getByRole("searchbox")).toHaveValue("");
    // 결과에서 상세를 연 뒤 검색칸에서 누르면 상세가 먼저 닫힌다. 브라우저가 글자만 지우지 않는다.
    await page.getByRole("searchbox").fill("가평");
    await results(page).getByRole("button", { name: /가평숲자연휴양림/ }).click();
    await expect(place(page)).toBeVisible();
    await page.getByRole("searchbox").focus();
    await page.keyboard.press("Escape");
    await expect(sheet(page)).toHaveCount(0);
    await expect(page.getByRole("searchbox")).toHaveValue("가평");
    await expect(results(page).getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
    await page.getByRole("searchbox").focus();
    await page.keyboard.press("Escape");
    await expect(results(page)).toHaveCount(0);
    await expect(page.getByRole("searchbox")).toHaveValue("");
  });

  test("고르기 창을 연 채 검색하면 상세, 검색, 고르기 창 순서로 닫힌다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" }).click();
    await expect(picker(page)).toBeVisible();
    await page.getByRole("searchbox").fill("가평");
    await expect(picker(page)).toHaveCount(0);
    await results(page).getByRole("button", { name: /가평숲자연휴양림/ }).click();
    await expect(place(page)).toBeVisible();
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expect(results(page).getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
    await expect(picker(page)).toHaveCount(0);
    await page.keyboard.press("Escape");
    await expect(results(page)).toHaveCount(0);
    await expect(picker(page)).toBeVisible();
    await page.goBack();
    await expect(picker(page)).toHaveCount(0);
    await page.goBack();
    await expectLeft(page);
  });

  for (const how of ["Backspace", "지우기 단추"]) test(`고르기 창을 연 채 쓴 검색을 ${how}로 지워도 이어서 쓸 수 있다`, async ({ page }) => {
    await mock(page);
    await open(page);
    await page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" }).click();
    await expect(picker(page).getByRole("button", { name: "석굴" })).toBeFocused();
    const box = page.getByRole("searchbox");
    await box.click();
    await page.keyboard.insertText("가");
    await expect(picker(page)).toHaveCount(0);
    if (how === "Backspace") await page.keyboard.press("Backspace");
    else await page.getByRole("button", { name: "검색 지우기" }).click();
    await expect(picker(page)).toBeVisible();
    await page.waitForTimeout(300); // 창이 초점을 가져갈 시간을 준다.
    await expect(box).toBeFocused();
    await page.keyboard.insertText("가평");
    await expect(box).toHaveValue("가평");
    await expect(results(page).getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
  });

  test("고르기 창, 내 위치, 다시 고르기 창은 하나씩 돌아간다", async ({ page, context }) => {
    await context.grantPermissions(["geolocation"]);
    await context.setGeolocation({ longitude: 128.05, latitude: 36.02 });
    await mock(page);
    await openAfter(page);
    const first = await spot(page), bunch = page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" });
    await bunch.click();
    await expect(picker(page)).toBeVisible();
    await page.getByRole("button", { name: "내 위치로" }).click();
    await expectMoved(page, first);
    const mine = await spot(page);
    await bunch.focus();
    await page.keyboard.press("Enter");
    await expect.poll(() => records(page)).toBe(2);
    await page.goBack();
    await expect(picker(page)).toHaveCount(0);
    await expectSpot(page, mine);
    await page.goBack();
    await expectSpot(page, first);
    await page.goBack();
    await expectLeft(page);
  });

  test("내 위치로 옮긴 지도를 뒤로 가기와 칩으로 되돌린다", async ({ page, context }) => {
    await context.grantPermissions(["geolocation"]);
    await context.setGeolocation({ longitude: 128.5, latitude: 37 });
    await mock(page);
    await openAfter(page);
    const before = await spot(page);
    const locate = page.getByRole("button", { name: "내 위치로" });
    for (const undo of [() => page.goBack(), () => chip(page).click()]) {
      await locate.click();
      await expectMoved(page, before);
      await expect(chip(page)).toBeVisible();
      expect((await chip(page).boundingBox())!.height).toBeGreaterThanOrEqual(48);
      await locate.click(); // 이미 그 자리이면 단계를 더하지 않는다.
      await expect(locate).toHaveAttribute("aria-busy", "false");
      await undo();
      await expectSpot(page, before);
      await expect(chip(page)).toHaveCount(0);
      await expect.poll(() => records(page)).toBe(0);
    }
    await page.goBack();
    await expectLeft(page);
  });

  test("묶음을 눌러 확대한 만큼 하나씩 되돌린다", async ({ page }) => {
    await mock(page, data => ({ ...data, clusters: data.clusters.map(cluster => ({ ...cluster, same_spot: false })) }));
    await openAfter(page);
    const spots = [await spot(page)];
    for (let step = 0; step < 2; step++) {
      await page.getByRole("button", { name: "2곳 묶음, 눌러 확대" }).click();
      await expect.poll(async () => (await spot(page)).zoom).toBeCloseTo(spots[step].zoom + 3, 1);
      spots.push(await spot(page));
    }
    await page.goBack();
    await expectSpot(page, spots[1]);
    await page.goBack();
    await expectSpot(page, spots[0]);
    await page.goBack();
    await expectLeft(page);
  });

  test("겹친 장소 고르기 창은 뒤로 가기로 닫히고, 고른 상세를 닫으면 다시 열린다", async ({ page }) => {
    await mock(page);
    await page.route("**/v1/public/places/4444*", route => route.fulfill({ json: { id: "44444440-4444-4444-8444-444444444444", kind: "geosite", icon: "geosite", name: "석굴", label: "지질명소", longitude: 128, latitude: 36, caption: "",
      address: null, phone_number: null, homepage_url: null, operating_status: null, facts: [], source: TRAIL.source, trail_id: null, retired_at: null, nearby_trails: [] } }));
    await openAfter(page);
    const before = await spot(page), bunch = page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" });
    await bunch.click();
    await picker(page).getByRole("button", { name: "석굴" }).click();
    await expect(place(page, "석굴")).toBeVisible();
    await expect(picker(page)).toHaveCount(0);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, before);
    await expect(picker(page).getByRole("button", { name: "석굴" })).toBeFocused();
    await page.goBack();
    await expect(picker(page)).toHaveCount(0);
    await expect(bunch).toBeFocused();
    await expectSpot(page, before);
    // 다른 곳을 열면 창이 남지 않는다.
    await bunch.click();
    await expect(picker(page)).toBeVisible();
    await row(page, "가평숲자연휴양림").click();
    await expect(place(page)).toBeVisible();
    await expect(picker(page)).toHaveCount(0);
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await expect(picker(page)).toHaveCount(0);
    await page.goBack();
    await expectLeft(page);
  });

  test("겹쳐 연 산길을 닫으면 산에서 맞춰 둔 지도와 읽던 자리로 돌아온다", async ({ page }) => {
    const courses = [...Array.from({ length: 20 }, (_, index) => ({ ...TRAIL.courses[0], id: `aaaaaaaa-0000-4000-8000-0000000001${String(index).padStart(2, "0")}`, label: `${index + 1}번 길` })), TRAIL.courses[1]];
    await mock(page);
    await page.route("**/v1/public/trails/**", route => route.fulfill({ json: { ...TRAIL, courses } }));
    await open(page);
    await row(page, "북한산").click();
    const body = sheet(page).locator("[data-slot=detail-sheet-body]"), last = sheet(page).getByRole("button", { name: /20번 길/ });
    await expect(sheet(page).getByRole("button", { name: /10번 길/ })).toBeVisible();
    await spot(page);
    await onMap(page, map => map.jumpTo({ center: [127.05, 37.6], zoom: 10.5 }));
    const before = await spot(page);
    await last.scrollIntoViewIfNeeded();
    await last.click({ trial: true }); // 누르기 전에 시험 도구가 더 내리는 만큼을 먼저 끝낸다.
    const top = await body.evaluate(element => element.scrollTop);
    expect(top).toBeGreaterThan(100);
    await last.click();
    await expect(sheet(page).getByRole("button", { name: "뒤로" })).toBeVisible();
    await expect.poll(() => body.evaluate(element => element.scrollTop)).toBe(0);
    await expectMoved(page, before);
    await page.goBack();
    await expect(last).toBeVisible();
    await expect.poll(() => body.evaluate(element => element.scrollTop)).toBeCloseTo(top, -1);
    await expectSpot(page, before);
  });

  test("다른 길로 바꿨다가 돌아온 길은 맨 위부터 읽는다", async ({ page }) => {
    await page.setViewportSize({ ...size, height: 420 + (size === PC ? 80 : 0) }); // 산길 상세가 넘치게 줄인다.
    await mock(page);
    await open(page);
    await row(page, "북한산").click();
    await sheet(page).getByRole("button", { name: /30번 길/ }).click();
    await expect(place(page, "정릉탐방안내소 출발")).toBeVisible();
    const body = sheet(page).locator("[data-slot=detail-sheet-body]"), top = () => body.evaluate(element => element.scrollTop);
    await expect.poll(() => body.evaluate(element => element.scrollTop = 60)).toBe(60);
    for (const name of [/4번 길/, /30번 길/]) {
      const key = await page.evaluate(() => location.search);
      await sheet(page).getByRole("button", { name }).evaluate((button: HTMLElement) => button.click());
      await expect.poll(() => page.evaluate(() => location.search)).not.toBe(key);
      await page.waitForTimeout(300);
      expect(await top()).toBe(0);
    }
  });

  test("겹쳐 연 상세에서 X는 맨 위 하나만 닫는다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    const first = await spot(page), x = sheet(page).getByRole("button", { name: "닫기" });
    await row(page, "북한산").click();
    await expect(place(page, "북한산 산길 2개")).toBeVisible();
    await expectMoved(page, first);
    const before = await spot(page);
    await sheet(page).getByRole("button", { name: /30번 길/ }).click();
    await expect(place(page, "정릉탐방안내소 출발")).toBeVisible();
    await x.click();
    await expect(place(page, "북한산 산길 2개")).toBeVisible();
    await expectSpot(page, before);
    await expect.poll(() => records(page)).toBe(1);
    await x.click();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, first);
    await page.goBack();
    await expectLeft(page);
  });

  test("자료 출처를 닫아도 지도가 움직이지 않는다", async ({ page }) => {
    await mock(page);
    await open(page);
    if (size === PC) { await row(page, "가평숲자연휴양림").click(); await expect(place(page)).toBeVisible(); await spot(page); }
    await onMap(page, map => map.jumpTo({ center: [128.2, 36.4], zoom: 9 }));
    const before = await spot(page);
    await list(page).getByRole("button", { name: "자료 출처 모두 보기" }).click();
    await expect(place(page, "자료 출처")).toBeVisible();
    await page.goBack();
    await expect(place(page, "자료 출처")).toHaveCount(0);
    await page.waitForTimeout(600);
    await expectSpot(page, before);
  });

  for (const from of ["펼친 목록", "검색 결과"]) test(`${from}에서 연 산길은 새로 고쳐도 남고, 빈 기록 없이 닫힌다`, async ({ page }) => {
    test.skip(size === PC && from === "펼친 목록", "넓은 화면에는 펼친 목록이 없다");
    await mock(page);
    await openAfter(page);
    if (from === "펼친 목록") { await page.getByRole("button", { name: "목록 크게 보기" }).click(); await row(page, "북한산").click(); }
    else { await page.getByRole("searchbox").fill("북한산"); await results(page).getByRole("button", { name: /북한산/ }).click(); }
    await sheet(page).getByRole("button", { name: /30번 길/ }).click();
    await expect(place(page, "정릉탐방안내소 출발")).toBeVisible();
    await expect.poll(() => records(page)).toBe(3);
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(place(page, "정릉탐방안내소 출발")).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`course=${SECOND}`));
    await expect.poll(() => records(page)).toBe(2);
    await sheet(page).getByText("가장 높은 곳").click(); // 브라우저가 기록을 건너뛰지 않게 한 번 누른다.
    await page.goBack();
    await expect(place(page, "북한산 산길 2개")).toBeVisible();
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await page.goBack();
    await expectLeft(page);
  });
});

test.describe("휴대폰만", () => {
  test.use({ viewport: PHONE });

  for (const how of ["X", "검색어 고치기"]) test(`상세 위에서 검색해 연 상세를 펼치고 ${how}로 닫아도 뒤로 가기가 헛돌지 않는다`, async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await row(page, "북한산").click();
    await expect(place(page, "북한산 산길 2개")).toBeVisible();
    await page.getByRole("searchbox").fill("가평");
    await results(page).getByRole("button", { name: /가평숲자연휴양림/ }).click();
    await sheet(page).getByRole("button", { name: "상세 크게 보기" }).click();
    await expect(sheet(page).getByRole("button", { name: "상세 줄이기" })).toBeVisible();
    if (how === "X") await sheet(page).getByRole("button", { name: "닫기" }).click();
    else await page.getByRole("searchbox").fill("가평숲");
    await expect(results(page).getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
    await expect.poll(() => records(page)).toBe(2);
    await page.goBack();
    await expect(place(page, "북한산 산길 2개")).toBeVisible();
    await expect(sheet(page).getByRole("button", { name: "상세 크게 보기" })).toBeVisible();
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
    await page.goBack();
    await expectLeft(page);
  });

  test("산길의 장소 번호로 연 뒤 답이 오기 전에 검색해도 결과를 덮지 않는다", async ({ page }) => {
    let answer = () => {};
    const gate = new Promise<void>(resolve => { answer = resolve; });
    await mock(page);
    await page.route(`**/v1/public/places/${SECOND}`, async route => { await gate; await route.fallback(); });
    await openAfter(page, `?place=${SECOND}`);
    await page.getByRole("searchbox").fill("가평");
    const found = results(page).getByRole("button", { name: /가평숲자연휴양림/ });
    await expect(found).toBeVisible();
    const answered = page.waitForResponse(`**/v1/public/places/${SECOND}`);
    answer();
    await answered;
    await page.waitForTimeout(500);
    await expect(found).toBeVisible();
    await expect(sheet(page)).toBeHidden();
    await page.goBack();
    await expect(place(page, "정릉탐방안내소 출발")).toBeVisible();
    await page.goBack();
    await expect(place(page, "북한산 산길 2개")).toBeVisible();
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
  });

  test("Escape는 펼친 목록을 줄인다", async ({ page }) => {
    await mock(page);
    await open(page);
    await page.getByRole("button", { name: "목록 크게 보기" }).click();
    await expect(page.getByRole("button", { name: "목록 줄이기" })).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "목록 크게 보기" })).toBeVisible();
  });

  test("펼친 상세는 뒤로 가기로 줄고, X로는 바로 닫힌다", async ({ page }) => {
    await mock(page);
    await open(page);
    const before = await spot(page);
    await row(page, "북한산").click();
    const larger = sheet(page).getByRole("button", { name: "상세 크게 보기" }), smaller = sheet(page).getByRole("button", { name: "상세 줄이기" });
    await larger.click();
    await expect(smaller).toBeVisible();
    await page.goBack();
    await expect(larger).toBeVisible();
    await larger.click();
    await expect(smaller).toBeVisible();
    await sheet(page).getByRole("button", { name: "닫기" }).click();
    await expect(sheet(page)).toHaveCount(0);
    await expectSpot(page, before);
  });

  test("펼친 목록에서 상세를 연 뒤 화면을 두 번 돌려도 뒤로 가기는 상세부터 닫는다", async ({ page }) => {
    await mock(page);
    await openAfter(page);
    await page.getByRole("button", { name: "목록 크게 보기" }).click();
    await row(page, "가평숲자연휴양림").click();
    await expect(place(page)).toBeVisible();
    await page.setViewportSize({ width: PHONE.height, height: PHONE.width });
    await expect(sheet(page)).toHaveAttribute("data-docked", "true");
    await page.setViewportSize(PHONE);
    await expect(sheet(page)).toHaveAttribute("data-docked", "false");
    await place(page).click();
    await page.goBack();
    await expect(sheet(page)).toHaveCount(0);
  });

  test("상세 시트가 열린 동안에는 이전 위치 칩을 감춘다", async ({ page, context }) => {
    await context.grantPermissions(["geolocation"]);
    await context.setGeolocation({ longitude: 128.5, latitude: 37 });
    await mock(page);
    await open(page);
    await page.getByRole("button", { name: "내 위치로" }).click();
    await expect(chip(page)).toBeVisible();
    await row(page, "가평숲자연휴양림").click();
    await expect(place(page)).toBeVisible();
    await expect(chip(page)).toHaveCount(0);
    await page.goBack();
    await expect(chip(page)).toBeVisible();
  });
});

test("주소로 연 장소를 닫으면 지도는 그대로이고, 다음 뒤로 가기는 앞 페이지로 간다", async ({ page }) => {
  await mock(page);
  await openAfter(page, `?place=${FOREST}`);
  await place(page).click();
  const before = await spot(page);
  await expect.poll(() => records(page)).toBe(1);
  await page.goBack();
  await expect(sheet(page)).toHaveCount(0);
  await expectSpot(page, before);
  await page.goBack();
  await expectLeft(page);
});

test("자료 출처를 겹친 채 새로 고치면 아래 상세가 열린다", async ({ page }) => {
  await page.setViewportSize(PC);
  await mock(page);
  await openAfter(page);
  await row(page, "가평숲자연휴양림").click();
  await expect(place(page)).toBeVisible();
  await list(page).getByRole("button", { name: "자료 출처 모두 보기" }).click();
  await expect(place(page, "자료 출처")).toBeVisible();
  await expect.poll(() => records(page)).toBe(2);
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(place(page)).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`place=${FOREST}`));
  await expect.poll(() => records(page)).toBe(1);
  await place(page).click();
  await page.goBack();
  await expect(sheet(page)).toHaveCount(0);
  await page.goBack();
  await expectLeft(page);
});

test("검색이 덮은 고르기 창과 같은 묶음을 다시 눌러도 창은 하나다", async ({ page }) => {
  await page.setViewportSize(PC);
  await mock(page);
  await openAfter(page);
  const bunch = page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" });
  await bunch.click();
  await expect(picker(page)).toBeVisible();
  await page.getByRole("searchbox").fill("가평");
  await expect(picker(page)).toHaveCount(0);
  await bunch.click();
  await expect(picker(page)).toBeVisible();
  await page.getByRole("button", { name: "검색 지우기" }).click();
  await expect(results(page)).toHaveCount(0);
  await expect(picker(page)).toBeVisible();
  await expect.poll(() => records(page)).toBe(1);
  await page.goBack();
  await expect(picker(page)).toHaveCount(0);
  await page.goBack();
  await expectLeft(page);
});

test("산의 시설 고르기 창을 닫으면 초점이 지도로 간다", async ({ page }) => {
  const hut = (index: number) => ({ ...TRAIL.facilities[0], id: `5555555${index}-5555-4555-8555-555555555555`, name: `대피소${index}`, longitude: 126.99, latitude: 37.63 });
  await page.setViewportSize(PC);
  await mock(page);
  await page.route("**/v1/public/trails/**", route => route.fulfill({ json: { ...TRAIL, facilities: [hut(0), hut(1)] } }));
  await page.route("**/v1/public/places/5555*", route => route.fulfill({ json: { ...hut(0), label: "대피소",
    address: null, phone_number: null, homepage_url: null, operating_status: null, facts: [], source: TRAIL.source, trail_id: null, retired_at: null, nearby_trails: [] } }));
  await open(page);
  await row(page, "북한산").click();
  await expect(place(page, "북한산 산길 2개")).toBeVisible();
  await spot(page);
  await page.locator('.small-bunch').first().evaluate(element => element.closest<HTMLElement>(".maplibregl-marker")!.focus());
  await page.keyboard.press("Enter");
  await picker(page).getByRole("button", { name: "대피소0" }).click();
  await expect(place(page, "대피소0")).toBeVisible();
  await page.goBack();
  await expect(picker(page)).toBeVisible();
  await page.goBack();
  await expect(picker(page)).toHaveCount(0);
  await expect(page.locator("canvas.maplibregl-canvas")).toBeFocused();
});

test("장소에서 연 가까운 산길을 닫으면 장소와 그때의 지도로 돌아온다", async ({ page }) => {
  await page.setViewportSize(PC);
  await mock(page);
  await open(page, `?place=${FOREST}`);
  await expect(place(page)).toBeVisible();
  const before = await spot(page);
  await sheet(page).getByRole("button", { name: /북한산/ }).click();
  await expect(place(page, "북한산 산길 2개")).toBeVisible();
  // 옮기는 도중에 다음 것을 열어도 지나가던 자리로 돌아가지 않는다.
  await sheet(page).getByRole("button", { name: /30번 길/ }).click();
  await expect(place(page, "정릉탐방안내소 출발")).toBeVisible();
  await page.goBack();
  await expect(place(page, "북한산 산길 2개")).toBeVisible();
  expect((await spot(page)).zoom).toBeGreaterThan(before.zoom + 1);
  await page.goBack();
  await expect(place(page)).toBeVisible();
  await expectSpot(page, before);
});

for (const [width, height, root] of [[390, 844, 16], [320, 568, 16], [320, 568, 32], [320, 256, 16], [768, 1024, 16], [667, 375, 16], [667, 375, 32], [844, 390, 16], [1024, 768, 16], [1440, 900, 16], [1440, 900, 32]])
  test(`${width}x${height}, 글자 ${root}px에서 이전 위치 칩이 다른 것과 겹치지 않는다`, async ({ page, context }) => {
    await context.grantPermissions(["geolocation"]);
    await context.setGeolocation({ longitude: 128.5, latitude: 37 });
    await page.setViewportSize({ width, height });
    await page.addInitScript(size => document.addEventListener("DOMContentLoaded", () => { document.documentElement.style.fontSize = `${size}px`; }), root);
    await mock(page);
    await open(page);
    await expect(row(page, "북한산")).toBeAttached();
    const check = async () => {
      await expect(chip(page)).toBeVisible();
      await spot(page);
      const { box, over, top } = await chip(page).evaluate(element => {
        const box = element.getBoundingClientRect();
        const others = document.querySelectorAll(".kt-map-shell-search, .forest-logout, .kt-map-shell-chip, .kt-map-shell-locate, .forest-zoom button, .kt-map-shell-list, .kt-detail-sheet, .maplibregl-ctrl-attrib, .maplibregl-ctrl-scale, .me");
        const over = [...others].filter(other => {
          const at = other.getBoundingClientRect();
          return at.width && at.left < box.right - .5 && at.right > box.left + .5 && at.top < box.bottom - .5 && at.bottom > box.top + .5;
        }).map(other => `${other.className} ${JSON.stringify(other.getBoundingClientRect())}`);
        return { box: box.toJSON() as DOMRect, over, top: element.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2)) };
      });
      expect(over, JSON.stringify(box)).toEqual([]);
      expect(top).toBe(true);
      expect(box.height).toBeGreaterThanOrEqual(48);
      expect(box.right).toBeLessThanOrEqual(width);
      return box;
    };
    await page.getByRole("button", { name: "내 위치로" }).click();
    const box = await check(), map = (await page.locator(".kt-map-shell-map").boundingBox())!;
    const wide = width >= 1024 || (width >= 600 && height <= 480);
    if (wide) expect([Math.round(box.x - map.x), Math.round(box.y - map.y)]).toEqual([12, 12]);
    else {
      expect(Math.round(box.x)).toBe(Math.max(12, (width - 616) / 2));
      const above = (await page.locator(".kt-map-shell-chip").first().boundingBox())!;
      expect(Math.round(box.y - above.y - above.height)).toBeLessThanOrEqual(12);
    }
    if (width < 1200) return;
    await row(page, "가평숲자연휴양림").click();
    await expect(place(page)).toBeVisible();
    await expect(chip(page)).toHaveCount(0);
    await page.getByRole("button", { name: "내 위치로" }).click();
    await check();
  });

test("상세를 연 뒤 내 위치로 옮긴 자리는 상세를 닫으면 함께 버린다", async ({ page, context }) => {
  await context.grantPermissions(["geolocation"]);
  await context.setGeolocation({ longitude: 128.5, latitude: 37 });
  await page.setViewportSize(PC);
  await mock(page);
  await openAfter(page);
  const before = await spot(page);
  for (const show of [() => row(page, "가평숲자연휴양림").click(), () => list(page).getByRole("button", { name: "자료 출처 모두 보기" }).click()]) {
    await show();
    await expect(sheet(page)).toBeVisible();
    await page.getByRole("button", { name: "내 위치로" }).click();
    await expect(chip(page)).toBeVisible();
    await expectMoved(page, before);
    await sheet(page).getByRole("button", { name: "닫기" }).click();
    await expect(sheet(page)).toHaveCount(0);
    await expect(chip(page)).toHaveCount(0);
    await expectSpot(page, before);
    await expect.poll(() => records(page)).toBe(0);
  }
  await page.goBack();
  await expectLeft(page);
});

test("상세 옆에 연 고르기 창을 닫으면 상세와 그때의 지도가 남는다", async ({ page }) => {
  await page.setViewportSize(PC);
  await mock(page);
  await open(page, `?place=${CENTER}`);
  await expect(place(page, "정릉탐방안내소")).toBeVisible();
  await spot(page);
  await onMap(page, map => map.jumpTo({ center: [127.6, 36.3], zoom: 9 }));
  const before = await spot(page);
  await page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" }).focus();
  await page.keyboard.press("Enter");
  await expect(picker(page)).toBeVisible();
  await expectMoved(page, before);
  await page.goBack();
  await expect(picker(page)).toHaveCount(0);
  await expect(place(page, "정릉탐방안내소")).toBeVisible();
  await expectSpot(page, before);
});
