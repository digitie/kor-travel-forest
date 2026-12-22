import { expect, test, type Page } from "@playwright/test";

import { CENTER, FOREST, GONE, mock, PLACES, SECOND } from "./fixtures";

const PHONE = { width: 390, height: 844 };
const list = (page: Page) => page.getByRole("region", { name: "이 화면의 장소" });
const sheet = (page: Page) => page.locator(".detail");
const row = (page: Page, name: string) => list(page).getByRole("button", { name });
const markers = (page: Page) => page.locator(".maplibregl-marker[role=button]");

async function open(page: Page, query = "") {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto(`/${query}`);
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  return errors;
}

for (const width of [320, 375, 390, 768, 1024, 1440]) test(`${width}px에서 넘치지 않고 목록, 상세, 산길을 연다`, async ({ page }) => {
  await page.setViewportSize({ width, height: width < 700 ? 667 : 900 });
  await mock(page);
  const errors = await open(page);
  const fits = async () => expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  await expect(list(page).getByRole("listitem")).toHaveCount(PLACES.length);
  await fits();
  await row(page, "북한산").click();
  await expect(sheet(page).getByRole("heading", { name: "북한산 산길 2개" })).toBeVisible();
  await fits();
  await sheet(page).getByRole("button", { name: /30번 길/ }).click();
  await expect(sheet(page).getByRole("heading", { name: "정릉탐방안내소 출발" })).toBeVisible();
  await expect(sheet(page).getByText("원본 기록이 2조각으로 끊겨 있습니다.")).toBeVisible();
  await fits();
  for (const button of await sheet(page).locator(".acts > *").all()) expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  expect(errors).toEqual([]);
});

test("목록의 수와 지도의 수가 같고, 종류를 모두 끄면 아무것도 없다", async ({ page }) => {
  const asked = await mock(page);
  await open(page);
  await expect(list(page).getByRole("status")).toHaveText("산길 1, 휴양림·수목원 1, 국립공원 시설 1, 지질명소 2");
  await expect(markers(page)).toHaveCount(PLACES.length - 1); // 둘은 한 묶음이다.
  await expect(page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" })).toBeVisible();
  for (const name of ["산길", "휴양림·수목원", "국립공원 시설", "지질명소"]) await page.getByRole("button", { name, exact: true }).click();
  await expect(markers(page)).toHaveCount(0);
  await expect(list(page).getByRole("listitem")).toHaveCount(0);
  await expect(list(page).getByRole("status")).toHaveText("종류를 골라 주세요.");
  const count = asked.filter(url => url.pathname.endsWith("/map")).length;
  await page.getByRole("button", { name: "화장실", exact: true }).click();
  await expect(list(page).getByText("화장실은 더 확대하면 나옵니다.")).toBeVisible();
  await expect.poll(() => asked.filter(url => url.pathname.endsWith("/map")).length).toBe(count + 1);
  expect(asked.at(-1)!.searchParams.getAll("kinds")).toEqual(["restroom"]);
});

test("지도에 묻는 범위는 시트에 가리지 않은 부분이다", async ({ page }) => {
  await page.setViewportSize(PHONE);
  const asked = await mock(page);
  await open(page);
  await expect(row(page, "북한산")).toBeVisible();
  await expect.poll(async () => {
    const south = Number(asked.filter(url => url.pathname.endsWith("/map")).at(-1)!.searchParams.get("bbox")!.split(",")[1]);
    const edge = (await list(page).boundingBox())!.y;
    return page.evaluate(([latitude, y]) => {
      const map = (document.querySelector(".maplibregl-map") as unknown as { _maplibreMap: { project(point: [number, number]): { y: number } } })._maplibreMap;
      return Math.abs(map.project([127, latitude]).y - y);
    }, [south, edge]);
  }).toBeLessThan(2);
});

test("너무 많으면 목록 대신 확대하라고 알린다", async ({ page }) => {
  await mock(page, data => ({ ...data, truncated: true, counts: { trail: 900 }, items: [], clusters: [{ longitude: 127.5, latitude: 37, count: 900, same_spot: false }] }));
  await open(page);
  await expect(list(page).getByText("확대하면 목록이 나옵니다.")).toBeVisible();
  const zoom = () => page.evaluate(() => (document.querySelector(".maplibregl-map") as unknown as { _maplibreMap: { getZoom(): number } })._maplibreMap.getZoom());
  const before = await zoom();
  await page.getByRole("button", { name: "900곳 묶음, 눌러 확대" }).click();
  await expect.poll(zoom).toBeGreaterThan(before + 2);
});

test("뒤로 가기는 산길, 산, 목록, 지도 순서로 하나씩 닫는다", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await mock(page);
  await open(page);
  await row(page, "북한산").waitFor();
  await page.getByRole("button", { name: "목록 크게 보기" }).click();
  await row(page, "북한산").click();
  await sheet(page).getByRole("button", { name: /30번 길/ }).click();
  await expect(page).toHaveURL(new RegExp(`course=${SECOND}`));
  await page.waitForTimeout(100);
  await page.goBack();
  await expect(sheet(page).getByRole("heading", { name: "북한산 산길 2개" })).toBeVisible();
  await expect(page).not.toHaveURL(/course=/);
  await page.goBack();
  await expect(sheet(page)).toHaveCount(0);
  await expect(page.getByRole("button", { name: "목록 줄이기" })).toBeVisible();
  await expect(page).not.toHaveURL(/trail=/);
  await page.goBack();
  await expect(page.getByRole("button", { name: "목록 크게 보기" })).toBeVisible();
});

test("검색 결과에서 연 장소를 닫으면 결과로 돌아온다", async ({ page }) => {
  await mock(page);
  await open(page);
  await page.getByRole("searchbox").fill("가평");
  const results = page.getByRole("region", { name: "검색 결과" });
  await expect(results.getByRole("status")).toHaveText("1곳");
  await results.getByRole("button", { name: /가평숲자연휴양림/ }).click();
  await expect(sheet(page).getByRole("link", { name: "숲나들e에서 예약" })).toHaveAttribute("rel", /noopener/);
  await expect(page).toHaveTitle("가평숲자연휴양림 | 숲·산 지도");
  await sheet(page).getByRole("button", { name: "닫기" }).click();
  await expect(results.getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
  await page.getByRole("button", { name: "검색 지우기" }).click();
  await expect(results).toHaveCount(0);
  await expect(page.getByRole("searchbox")).toBeFocused();
  await expect(page.getByRole("searchbox")).toHaveValue("");
});

test("키보드만으로 산길을 고르고 닫으면 누른 자리로 돌아온다", async ({ page }) => {
  await mock(page);
  await open(page);
  await row(page, "북한산").focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog", { name: "북한산 산길 2개" });
  await expect(dialog).toBeFocused();
  await dialog.getByRole("radio", { name: "짧은 길" }).focus();
  await page.keyboard.press("Space");
  await expect(dialog.getByRole("listitem").first()).toContainText("북한산 4번 길");
  await expect(dialog.getByRole("listitem").first()).toContainText("내리막 324m");
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(row(page, "북한산")).toBeFocused();
});

test("한자리에 겹친 장소는 목록에서 고른다", async ({ page }) => {
  await mock(page);
  await open(page);
  await page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" }).focus();
  await page.keyboard.press("Enter");
  const picker = page.getByRole("region", { name: "겹친 장소 고르기" });
  await expect(picker.getByRole("button", { name: "석굴" })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(picker).toHaveCount(0);
});

test("받은 주소로 같은 화면을 연다", async ({ page }) => {
  await mock(page);
  await open(page, `?place=${SECOND}`); // 저장된 여행은 산길을 코스 번호로 가리킨다.
  await expect(sheet(page).getByRole("heading", { name: "정릉탐방안내소 출발" })).toBeVisible();
  await expect(sheet(page).getByRole("img", { name: /가장 높은 곳 736m/ })).toBeVisible();
  await open(page, `?place=${GONE}`);
  await expect(sheet(page).getByText("종료된 장소")).toBeVisible();
  await expect(sheet(page).getByRole("link", { name: /예약/ })).toHaveCount(0);
  await open(page, `?place=${CENTER}`);
  await expect(sheet(page).getByText("2014년 자료입니다. 지금과 다를 수 있습니다.")).toBeVisible();
  await open(page, "?place=없음");
  await expect(sheet(page).getByRole("heading", { name: "찾을 수 없습니다" })).toBeVisible();
  await open(page, `?place=${FOREST}`);
  await expect(page.locator(".chosen")).toBeVisible();
});

test("위치 권한이 없으면 까닭을 알린다", async ({ page }) => {
  await mock(page);
  await open(page);
  await page.getByRole("button", { name: "내 위치로" }).click();
  await expect(page.locator(".toast")).toContainText("내 위치를 알 수 없습니다.");
});
