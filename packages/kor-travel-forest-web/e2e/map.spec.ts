import { expect, test, type Page } from "@playwright/test";

import { CENTER, FIRST, FOREST, GONE, mock, PLACES, SECOND, TRAIL } from "./fixtures";

const PHONE = { width: 390, height: 844 };
const list = (page: Page) => page.getByRole("region", { name: "이 화면의 장소" });
const sheet = (page: Page) => page.locator(".kt-detail-sheet");
const row = (page: Page, name: string) => list(page).getByRole("button", { name });
const markers = (page: Page) => page.locator(".maplibregl-marker[role=button]");

type TestMap = { getCenter(): { lng: number; lat: number }; unproject(point: [number, number]): { lng: number; lat: number }; getZoom(): number; jumpTo(to: object): void; isMoving(): boolean; queryRenderedFeatures(options: object): unknown[] };
/** 지도에 직접 묻는다. 지도는 자기 컨테이너에 매달려 있다. */
const onMap = async <T>(page: Page, ask: (map: TestMap) => T) => {
  await page.waitForFunction(() => "_maplibreMap" in (document.querySelector(".maplibregl-map") ?? {}));
  return page.evaluate(`(${ask})(document.querySelector(".maplibregl-map")._maplibreMap)`) as Promise<T>;
};
/** 움직임이 끝난 지도에서 가리지 않은 부분의 가운데. 휴대폰에서는 시트가 가린 만큼 위로 비켜 있어 경도만 견준다. */
const longitude = async (page: Page) => {
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  return onMap(page, map => {
    const { left, width, height } = document.querySelector(".maplibregl-map")!.getBoundingClientRect();
    // 넓은 화면의 상세 카드는 지도의 왼쪽을 덮는다.
    const card = document.querySelector('.kt-detail-sheet[data-docked="true"]')?.getBoundingClientRect();
    return map.unproject([(width + Math.max(0, (card?.right ?? 0) - left)) / 2, height / 2]).lng;
  });
};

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
  for (const button of await sheet(page).locator(".kt-map-actions > *").all()) expect((await button.boundingBox())!.height).toBeGreaterThanOrEqual(44);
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
    const south = Number(asked.filter(url => url.pathname.endsWith("/map")).at(-1)!.searchParams.get("min_lat"));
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

test.describe("손가락", () => {
  test.use({ viewport: PHONE, hasTouch: true });
  /** 진짜 터치 입력으로 민다. */
  async function swipe(page: Page, x: number, y: number, dy: number, options: {
    beforeRelease?: () => Promise<void>; cancel?: boolean;
  } = {}) {
    const session = await page.context().newCDPSession(page);
    const send = (type: "touchStart" | "touchMove" | "touchEnd" | "touchCancel", at?: number) =>
      session.send("Input.dispatchTouchEvent", { type, touchPoints: at === undefined ? [] : [{ x, y: at }] });
    try {
      await send("touchStart", y);
      for (let step = 1; step <= 10; step++) {
        await send("touchMove", y + dy * step / 10);
        await page.waitForTimeout(16);
      }
      await options.beforeRelease?.();
      await send(options.cancel ? "touchCancel" : "touchEnd");
    } finally {
      await session.detach();
    }
  }
  const height = async (page: Page) => Math.round((await sheet(page).boundingBox())!.height);

  test("상세는 위로 밀면 펼쳐지고, 내용이 맨 위일 때 아래로 밀면 닫힌다", async ({ page }) => {
    await mock(page);
    await open(page, `?place=${FOREST}`);
    await expect(sheet(page).getByRole("heading", { name: "가평숲자연휴양림" })).toBeVisible();
    const peek = await height(page);
    await swipe(page, 200, PHONE.height - 150, -260);
    await expect(sheet(page).getByRole("button", { name: "상세 줄이기" })).toBeVisible();
    await expect.poll(() => height(page)).toBeGreaterThan(peek + 100);
    await swipe(page, 200, 400, 320);
    await expect(sheet(page)).toHaveCount(0);
    await expect(row(page, "북한산")).toBeVisible();
    await row(page, "가평숲자연휴양림").click();
    await expect.poll(() => height(page)).toBe(peek);
  });

  test("산길을 밀던 중 뒤로 가면 손을 떼어도 산이 남고 다른 길을 다시 열 수 있다", async ({ page }) => {
    await mock(page);
    const errors = await open(page);
    await row(page, "북한산").click();
    const panel = sheet(page);
    const mountain = panel.getByRole("heading", { name: "북한산 산길 2개" });
    await panel.getByRole("button", { name: /30번 길/ }).click();
    await expect(panel.getByRole("heading", { name: "정릉탐방안내소 출발" })).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`course=${SECOND}`));
    const back = panel.getByRole("button", { name: "뒤로" });
    await expect(back).toBeVisible();
    await swipe(page, 200, (await back.boundingBox())!.y + 60, 180, {
      beforeRelease: async () => {
        // 실제로 닫힘 거리까지 움직인 상태에서 이력으로 상세 대상을 바꾼다.
        await expect.poll(() => panel.evaluate(el => new DOMMatrix(getComputedStyle(el).transform).m42)).toBeGreaterThan(120);
        await page.goBack();
        await expect(mountain).toBeVisible();
        await expect(panel).toHaveCSS("transform", "none");
      },
    });
    await expect(page).not.toHaveURL(/course=/);
    await panel.getByRole("button", { name: /4번 길/ }).click();
    await expect(page).toHaveURL(new RegExp(`course=${FIRST}`));
    await back.click();
    await expect(mountain).toBeVisible();
    await panel.getByRole("button", { name: "닫기" }).click();
    await expect(panel).toHaveCount(0);
    await expect(row(page, "북한산")).toBeVisible();
    expect(errors).toEqual([]);
  });

  test("휴양림 닫기 거리가 넘어도 터치 취소는 위치를 복원하고 다음 손짓은 처리한다", async ({ page }) => {
    await mock(page);
    await open(page, `?place=${FOREST}`);
    const panel = sheet(page);
    const heading = panel.getByRole("heading", { name: "가평숲자연휴양림" });
    await expect(heading).toBeVisible();
    const top = (await panel.boundingBox())!.y;
    await swipe(page, 200, top + 70, 160, {
      cancel: true,
      beforeRelease: async () => {
        await expect.poll(async () => (await panel.boundingBox())!.y - top).toBeGreaterThan(120);
      },
    });
    await expect.poll(() => panel.evaluate(el => el.style.transform)).toBe("");
    await expect.poll(async () => (await panel.boundingBox())!.y).toBeCloseTo(top, 0);
    await expect(heading).toBeVisible();
    await expect(page).toHaveURL(new RegExp(`place=${FOREST}`));
    await swipe(page, 200, top + 70, 160);
    await expect(panel).toHaveCount(0);
    await expect(page).not.toHaveURL(/place=/);
  });

  test("내용을 내려 읽는 중에는 아래로 밀어도 닫히지 않는다", async ({ page }) => {
    const courses = Array.from({ length: 20 }, (_, index) => ({ ...TRAIL.courses[0], id: `aaaaaaaa-0000-4000-8000-0000000001${String(index).padStart(2, "0")}`, label: `${index + 1}번 길` }));
    await mock(page);
    await page.route("**/v1/public/trails/**", route => route.fulfill({ json: { ...TRAIL, courses } }));
    await open(page, `?trail=${encodeURIComponent("북한산")}`);
    const body = sheet(page).locator("[data-slot=detail-sheet-body]");
    await expect(body.getByRole("button", { name: /^1번 길|북한산 1번 길/ })).toBeVisible();
    await body.evaluate(element => { element.scrollTop = 300; });
    await swipe(page, 200, 620, 150);
    await page.waitForTimeout(400);
    await expect(sheet(page)).toHaveCount(1);
    await expect.poll(() => body.evaluate(element => element.scrollTop)).toBeLessThan(300);
  });

  test("산 위에 연 산길을 밀어 닫으면 산으로 돌아온다. 뒤로 단추는 손잡이에 가리지 않는다", async ({ page }) => {
    await mock(page);
    await open(page, `?trail=${encodeURIComponent("북한산")}&course=${SECOND}`);
    const back = sheet(page).getByRole("button", { name: "뒤로" });
    await expect(back).toBeVisible();
    const box = (await back.boundingBox())!;
    expect(Math.min(box.width, box.height)).toBeGreaterThanOrEqual(44);
    // 단추의 네 귀퉁이 어디를 눌러도 단추가 받는다.
    expect(await back.evaluate((button, { x, y, width, height }) => [[2, 2], [width - 2, 2], [2, height - 2], [width - 2, height - 2]]
      .every(([dx, dy]) => button.contains(document.elementFromPoint(x + dx, y + dy))), box)).toBe(true);
    await swipe(page, 200, box.y + 60, 260);
    await expect(sheet(page).getByRole("heading", { name: "북한산 산길 2개" })).toBeVisible();
    await expect(sheet(page)).toHaveCSS("transform", "none");
  });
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

test("끝까지 확대해도 묶여 있으면 고르는 목록이 열린다", async ({ page }) => {
  await mock(page, data => ({ ...data, clusters: data.clusters.map(cluster => ({ ...cluster, same_spot: false })) }));
  await open(page);
  for (let step = 0; step < 4; step++) {
    const zoom = await onMap(page, map => map.getZoom());
    await page.getByRole("button", { name: "2곳 묶음, 눌러 확대" }).click();
    await expect.poll(() => onMap(page, map => map.isMoving() ? 0 : map.getZoom())).toBeCloseTo(Math.min(18, zoom + 3), 1);
  }
  await page.getByRole("button", { name: "2곳 묶음, 눌러 고르기" }).click();
  await expect(page.getByRole("region", { name: "겹친 장소 고르기" }).getByRole("button", { name: "석굴" })).toBeVisible();
});

test("산길 화면의 겹친 시설은 묶고, 누르면 확대해 풀린다", async ({ page }) => {
  await mock(page);
  await page.route("**/v1/public/trails/**", async route => {
    const near = [0, 1, 2].map(index => ({ ...TRAIL.facilities[0], id: `5555555${index}-5555-4555-8555-555555555555`, name: `대피소${index}`, longitude: 127 + index * .0004, latitude: 37.63 }));
    await route.fulfill({ headers: { "access-control-allow-origin": "*" }, json: { ...TRAIL, facilities: near } });
  });
  await open(page, "?trail=북한산");
  const bunch = page.getByRole("button", { name: "3곳 묶음, 눌러 확대" });
  await expect(bunch.locator(".kt-map-mark-shape")).toHaveCSS("width", "22px");
  await bunch.click();
  await expect(page.getByRole("button", { name: /^대피소\d, 국립공원 시설$/ })).toHaveCount(3);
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
  await expect(page.locator("[data-size=chosen]")).toBeVisible();
});

test("위치 권한이 없으면 까닭을 알린다", async ({ page }) => {
  await mock(page);
  await open(page);
  await page.getByRole("button", { name: "내 위치로" }).click();
  await expect(page.locator(".toast")).toContainText("내 위치를 알 수 없습니다.");
});

test("내 위치를 찾는 동안 기다린다고 알린다", async ({ page }) => {
  await page.addInitScript(() => {
    navigator.geolocation.getCurrentPosition = (_found, failed) => { Object.assign(window, { giveUp: () => failed?.({ code: 2 } as GeolocationPositionError) }); };
  });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await mock(page);
  await open(page);
  const locate = page.getByRole("button", { name: "내 위치로" }), waiting = page.getByText("내 위치를 찾는 중입니다.");
  await expect(locate).toHaveAttribute("aria-busy", "false");
  await locate.click();
  await expect(locate).toHaveAttribute("aria-busy", "true");
  await expect(waiting).toBeAttached();
  // 움직임을 줄인 화면에서도 기다리는 표시는 돈다.
  await expect(locate.locator("svg")).toHaveCSS("animation-iteration-count", "infinite");
  await locate.click(); // 다시 눌러도 새로 기다릴 뿐 멈추지 않는다.
  await expect(locate).toHaveAttribute("aria-busy", "true");
  // 정확한 위치를 못 찾으면 대략의 위치를 한 번 더 묻는다. 답할 때까지 되풀이한다.
  await expect(async () => {
    await page.evaluate(() => (window as unknown as { giveUp: () => void }).giveUp());
    await expect(locate).toHaveAttribute("aria-busy", "false", { timeout: 300 });
  }).toPass();
  await expect(waiting).toHaveCount(0);
  await expect(page.locator(".toast")).toContainText("내 위치를 알 수 없습니다.");
});

test("검색이 실패하면 요청 번호를 보이고 다시 찾는다", async ({ page }) => {
  await mock(page);
  await open(page);
  const headers = { "access-control-allow-origin": "*", "access-control-expose-headers": "X-Request-ID", "x-request-id": "req-search-1" };
  await page.route(/\/search\?/, route => route.fulfill({ status: 502, headers, json: {} }));
  await page.getByRole("searchbox").fill("가평");
  const results = page.getByRole("region", { name: "검색 결과" });
  await expect(results.getByText("req-search-1")).toBeVisible();
  await page.unroute(/\/search\?/);
  await results.getByRole("button", { name: "다시 시도" }).click();
  await expect(results.getByRole("status")).toHaveText("1곳");
  await expect(results.getByText("req-search-1")).toHaveCount(0);
});

test.describe("손가락으로 누르는 화면", () => {
  test.use({ viewport: PHONE, hasTouch: true, isMobile: true });
  test("작은 단추도 48px로 누른다", async ({ page }) => {
    const tall = async (target: ReturnType<Page["locator"]>) => expect((await target.boundingBox())!.height).toBeGreaterThanOrEqual(48);
    await mock(page);
    await open(page);
    await page.getByRole("button", { name: "목록 크게 보기" }).click();
    await tall(page.getByRole("button", { name: "자료 출처 모두 보기" }));
    await open(page, "?trail=북한산");
    for (const label of await sheet(page).locator(".sorts label").all()) await tall(label);
    await page.route(/\/map\?/, route => route.fulfill({ status: 503, json: {} }));
    await open(page);
    await tall(page.getByRole("button", { name: "다시 시도" }));
    await expect(page.getByRole("button", { name: "다시 시도" })).toHaveCSS("font-size", "14px");
  });
});

test("배포하는 이미지에서 산길 선이 그려진다", async ({ page }) => {
  await mock(page);
  const worker = page.waitForResponse(/maplibre-gl-worker\.mjs$/);
  await open(page, "?trail=북한산");
  expect((await worker).headers()["content-type"]).toContain("text/javascript");
  await expect.poll(() => onMap(page, map => map.queryRenderedFeatures({ layers: ["trail-line"] }).length)).toBeGreaterThan(0);
});

test("묶음을 누른 뒤 검색으로 고르면 고른 곳으로 간다", async ({ page }) => {
  await mock(page, data => ({ ...data, truncated: true, items: [], clusters: [{ longitude: 129, latitude: 36, count: 900, same_spot: false }] }));
  await open(page);
  await page.getByRole("button", { name: "900곳 묶음, 눌러 확대" }).click();
  await expect.poll(() => longitude(page)).toBeCloseTo(129, 1);
  await page.getByRole("searchbox").fill("가평");
  await page.getByRole("button", { name: /가평숲자연휴양림/ }).click();
  await expect.poll(() => longitude(page)).toBeCloseTo(127.4, 1);
});

test("닫은 곳을 다시 열면 지도가 다시 그곳으로 간다", async ({ page }) => {
  await mock(page);
  await open(page);
  await page.getByRole("searchbox").fill("가평");
  const found = page.getByRole("region", { name: "검색 결과" }).getByRole("button", { name: /가평숲자연휴양림/ });
  await found.click();
  await expect.poll(() => longitude(page)).toBeCloseTo(127.4, 1);
  await sheet(page).getByRole("button", { name: "닫기" }).click();
  await onMap(page, map => map.jumpTo({ center: [129, 35.5] }));
  await found.click();
  await expect.poll(() => longitude(page)).toBeCloseTo(127.4, 1);
});

test("내 위치를 쓴 뒤 상세를 닫아도 지도는 보던 자리에 있다", async ({ page, context }) => {
  await context.grantPermissions(["geolocation"]);
  await context.setGeolocation({ longitude: 128.5, latitude: 37 });
  await mock(page);
  await open(page);
  await page.getByRole("button", { name: "내 위치로" }).click();
  await expect.poll(() => longitude(page)).toBeCloseTo(128.5, 1);
  await row(page, "가평숲자연휴양림").click();
  await expect.poll(() => longitude(page)).toBeCloseTo(127.4, 1);
  const before = await onMap(page, map => map.getCenter());
  await sheet(page).getByRole("button", { name: "닫기" }).click();
  await expect(sheet(page)).toHaveCount(0);
  await page.waitForTimeout(600);
  const after = await onMap(page, map => map.getCenter());
  expect(after.lng).toBeCloseTo(before.lng, 4);
  expect(after.lat).toBeCloseTo(before.lat, 4);
});

test("상세를 연 채 검색하면 상세를 닫고 결과를 보인다", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await mock(page);
  await open(page);
  await row(page, "북한산").click();
  await expect(sheet(page)).toBeVisible();
  await page.getByRole("searchbox").fill("가");
  await expect(sheet(page)).toHaveCount(0);
  const results = page.getByRole("region", { name: "검색 결과" });
  await expect(results.getByRole("status")).toHaveText("두 글자부터 찾습니다.");
  await page.getByRole("searchbox").fill("가평");
  await expect(results.getByRole("button", { name: /가평숲자연휴양림/ })).toBeVisible();
  await expect(page).not.toHaveURL(/trail=/);
});

for (const [width, height, text] of [[360, 740, 100], [375, 667, 100], [390, 844, 150], [390, 844, 200]]) for (const many of [false, true])
  test(`${width}px, 글자 ${text}%, ${many ? "너무 많을 때" : "목록이 있을 때"} 지도 출처와 자료 출처가 보인다`, async ({ page }) => {
    await page.setViewportSize({ width, height });
    await page.addInitScript(size => document.addEventListener("DOMContentLoaded", () => { document.documentElement.style.fontSize = `${size}%`; }), text);
    await mock(page, data => many ? { ...data, truncated: true, items: [], clusters: [] } : data);
    await open(page);
    await expect(list(page).getByRole("listitem")).toHaveCount(many ? 0 : PLACES.length);
    const box = async (selector: string) => (await page.locator(selector).boundingBox())!;
    await expect.poll(async () => {
      const [home, foot, credit, head] = [await box(".kt-map-shell-list"), await box(".kt-map-shell-list .kt-map-shell-foot"), await box(".maplibregl-ctrl-attrib"), await box(".kt-map-shell-head")];
      return { foot: foot.y + foot.height <= height + 1, credit: credit.y + credit.height <= home.y + 1, head: head.y + head.height <= foot.y + 1, map: home.y > height * .3 };
    }).toEqual({ foot: true, credit: true, head: true, map: true });
    if (!many) expect((await box(".kt-map-shell-list .kt-map-shell-scroll")).height).toBeGreaterThan(60);
    expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(0);
  });

test("표식이 지도 출처를 덮지 않는다", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await mock(page);
  await open(page);
  const credit = page.locator(".maplibregl-ctrl-attrib"), pin = page.getByRole("button", { name: /^가평숲자연휴양림/ }).and(markers(page));
  await expect(pin).toBeVisible();
  const box = (await credit.boundingBox())!;
  // 표식을 출처 글자 위로 옮겨 놓고 누가 위에 있는지 본다.
  await page.evaluate(([x, y]) => {
    const map = (document.querySelector(".maplibregl-map") as unknown as { _maplibreMap: { project(at: number[]): { x: number; y: number }; panBy(by: number[], options: object): void } })._maplibreMap;
    const at = map.project([127.4, 37.8]);
    map.panBy([at.x - x, at.y - y], { animate: false });
  }, [box.x + 60, box.y + box.height / 2]);
  expect(await page.evaluate(([x, y]) => Boolean(document.elementFromPoint(x, y)?.closest(".maplibregl-ctrl-attrib")), [box.x + 60, box.y + box.height / 2])).toBe(true);
});

test("가로로 눕힌 휴대폰은 패널과 지도를 나란히 둔다", async ({ page }) => {
  await page.setViewportSize({ width: 667, height: 375 });
  await mock(page);
  await open(page);
  await expect(list(page).getByRole("listitem")).toHaveCount(PLACES.length);
  const panel = (await page.locator(".kt-map-shell-panel").boundingBox())!, map = (await page.locator(".maplibregl-map").boundingBox())!;
  expect(panel.x + panel.width).toBeLessThanOrEqual(map.x + 1);
  expect(map.width).toBeGreaterThan(300);
  expect((await page.locator(".kt-map-shell-list .kt-map-shell-scroll").boundingBox())!.height).toBeGreaterThan(80);
  await row(page, "북한산").click();
  await expect(sheet(page).getByRole("button", { name: /30번 길/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "내 위치로" })).toBeInViewport({ ratio: 1 });
  // 상세는 아래 출처 줄에 가리지 않고 끝까지 내려간다.
  await sheet(page).getByRole("button", { name: /30번 길/ }).click();
  const body = (await sheet(page).locator("[data-slot=detail-sheet-body]").boundingBox())!;
  for (const target of [sheet(page).locator(".kt-map-actions > *").first(), sheet(page).getByRole("button", { name: /4번 길/ })]) {
    await target.scrollIntoViewIfNeeded();
    const box = (await target.boundingBox())!;
    expect(box.y).toBeGreaterThanOrEqual(body.y - 1);
    expect(box.y + box.height).toBeLessThanOrEqual(body.y + body.height + 1);
  }
});

for (const [width, height] of [[360, 640], [360, 740], [390, 844], [667, 375], [1440, 900]]) test(`${width}x${height} 첫 화면에 수도권 북쪽부터 제주까지 가리지 않고 들어온다`, async ({ page }) => {
  await page.setViewportSize({ width, height });
  await mock(page, data => ({ ...data, truncated: true, counts: { trail: 107, forest: 268, park: 181, geosite: 203 }, items: [],
    clusters: [[127, 38.2], [128.4, 38.2], [126.5, 33.35], [129.3, 35.5], [126.3, 34.7]].map(([longitude, latitude]) => ({ longitude, latitude, count: 41, same_spot: false })) }));
  await open(page);
  await expect(markers(page)).toHaveCount(5);
  // 묶음마다 위아래 끝에 다른 것이 덮고 있으면 그것의 이름을 낸다.
  await expect.poll(() => page.locator(".maplibregl-marker[role=button] .kt-map-mark-shape").evaluateAll(all => all.flatMap(mark => {
    const { x, y, width, height: tall } = mark.getBoundingClientRect();
    return [y + 2, y + tall - 2].map(at => document.elementFromPoint(x + width / 2, at)).filter(top => !top?.closest(".maplibregl-marker")).map(top => `${top?.className ?? "화면 밖"} ${Math.round(x)},${Math.round(y)}`);
  }))).toEqual([]);
});

test("휴대폰을 돌려도 보던 곳에 있다", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await mock(page);
  await open(page);
  await expect(row(page, "북한산")).toBeVisible();
  await onMap(page, map => map.jumpTo({ center: [129, 35.5], zoom: 9 }));
  await page.setViewportSize({ width: 844, height: 390 });
  await page.waitForTimeout(600);
  expect(await longitude(page)).toBeCloseTo(129, 1);
});

test("새 자료가 늦으면 앞의 목록을 흐리게 하고 알린다", async ({ page }) => {
  await mock(page);
  await open(page);
  await expect(list(page).getByRole("listitem")).toHaveCount(PLACES.length);
  await page.route("**/v1/public/map?**", async route => { await new Promise(done => setTimeout(done, 3000)); await route.fallback(); });
  await onMap(page, map => map.jumpTo({ center: [127.5, 36.8] }));
  await expect(list(page).getByRole("status")).toHaveText("불러오는 중입니다.");
  await expect(list(page).getByRole("status")).toHaveText(/산길 1/);
});

test("화면이 깨지면 다시 시도하는 안내를 보인다", async ({ page }) => {
  await mock(page);
  // 지도 조각을 받지 못하게 한다. 한 번은 스스로 새로고침하고, 또 실패하면 안내한다.
  let broken = true;
  await page.route("**/_next/static/chunks/*.js", async route => {
    const response = await route.fetch();
    if (broken && (await response.text()).includes("_maplibreMap")) return route.abort();
    return route.fulfill({ response });
  });
  let opened = 0;
  page.on("domcontentloaded", () => { opened += 1; });
  await page.goto("/");
  await expect.poll(() => opened).toBe(2);
  await expect(page.getByRole("heading", { name: "페이지를 다시 불러오지 못했습니다" })).toBeVisible();
  await expect(page.getByText(/at .*\.js/)).toHaveCount(0);
  broken = false;
  await page.getByRole("button", { name: "다시 시도" }).click();
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
});

const box = async (target: ReturnType<Page["locator"]>) => (await target.boundingBox())!;

for (const [width, height] of [[1200, 700], [1440, 900], [1920, 1080]]) test(`${width}px에서 상세가 목록 옆에 열리고 목록에서 바로 바꾼다`, async ({ page }) => {
  await page.setViewportSize({ width, height });
  await mock(page);
  await open(page);
  await row(page, "가평숲자연휴양림").click();
  await expect(sheet(page).getByRole("heading", { name: "가평숲자연휴양림" })).toBeVisible();
  const panel = await box(page.locator(".kt-map-shell-panel")), card = await box(sheet(page));
  expect(card.x).toBeGreaterThanOrEqual(panel.x + panel.width + 8);
  expect(card.width).toBeCloseTo(390, 0);
  expect(card.y + card.height).toBeLessThanOrEqual(height - 8);
  // 카드가 지도 위에 있고 목록과 칩은 그대로 쓸 수 있다.
  expect(await page.evaluate(([x, y]) => Boolean(document.elementFromPoint(x, y)?.closest(".kt-detail-sheet")), [card.x + card.width / 2, card.y + card.height / 2])).toBe(true);
  await expect(page.getByRole("button", { name: "산길", exact: true })).toBeVisible();
  await expect(row(page, "가평숲자연휴양림")).toHaveCSS("background-color", "rgb(237, 243, 230)");
  await row(page, "북한산").click();
  await expect(sheet(page).getByRole("heading", { name: "북한산 산길 2개" })).toBeVisible();
  await expect(sheet(page).getByRole("button", { name: "뒤로" })).toHaveCount(0);
  await expect(row(page, "가평숲자연휴양림")).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  await sheet(page).getByRole("button", { name: /30번 길/ }).click();
  await expect(row(page, "북한산")).toHaveCSS("background-color", "rgb(237, 243, 230)");
  // 산길 전체가 카드에 가리지 않는다.
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  const start = await box(page.locator(".start-mark > span")), now = await box(sheet(page));
  expect(start.x).toBeGreaterThanOrEqual(now.x + now.width);
  await page.goBack();
  await page.goBack();
  await expect(sheet(page)).toHaveCount(0);
});

test("목록에서 상세를 보는 동안 목록의 순서를 지키고, 지도를 직접 움직이면 새로 고친다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mock(page);
  await open(page);
  await expect(list(page).getByRole("listitem")).toHaveCount(PLACES.length);
  await expect(list(page).getByRole("heading", { name: `이 화면 ${PLACES.length}곳` })).toBeVisible();
  const names = () => list(page).getByRole("listitem").locator("strong").allTextContents();
  const before = await names();
  expect(before[0]).not.toBe("가평숲자연휴양림");
  for (const name of ["가평숲자연휴양림", "북한산"]) {
    await row(page, name).click();
    await expect(sheet(page).getByRole("heading", { name: new RegExp(name) })).toBeVisible();
    await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
    await page.waitForTimeout(500);
    expect(await names()).toEqual(before);
  }
  await page.mouse.move(1150, 700);
  await page.mouse.down();
  await page.mouse.move(1160, 690, { steps: 4 });
  await page.mouse.up();
  await expect.poll(names).not.toEqual(before);
  // 지도를 움직인 뒤 고른 것도 새 순서를 지킨다.
  const moved = await names();
  const from = await onMap(page, map => map.getCenter());
  await row(page, "가평숲자연휴양림").click();
  await expect(sheet(page).getByRole("heading", { name: "가평숲자연휴양림" })).toBeVisible();
  await expect.poll(() => onMap(page, map => map.getCenter()).then(at => Math.abs(at.lng - from.lng) + Math.abs(at.lat - from.lat))).toBeGreaterThan(.1);
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  await page.waitForTimeout(500);
  expect(await names()).toEqual(moved);
});

test("새 자료를 받는 중에 고르면 앞 화면의 목록을 붙들지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  let few = false;
  await mock(page, data => few ? { ...data, counts: { forest: 1 }, items: data.items.filter(item => item.kind === "forest"), clusters: [] } : data);
  await open(page);
  await expect(list(page).getByRole("listitem")).toHaveCount(PLACES.length);
  few = true;
  await page.route(/\/map\?/, async route => { await new Promise(done => setTimeout(done, 700)); await route.fallback(); });
  await page.getByRole("button", { name: "확대", exact: true }).click();
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  await row(page, "가평숲자연휴양림").click();
  await expect(sheet(page).getByRole("heading", { name: "가평숲자연휴양림" })).toBeVisible();
  await expect(list(page).getByRole("heading", { name: "이 화면 1곳" })).toBeVisible();
});

test("상세를 연 채 확대해도 고른 곳이 그 자리에 있다", async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 800 });
  await mock(page);
  await open(page);
  await row(page, "가평숲자연휴양림").click();
  await expect.poll(() => longitude(page)).toBeCloseTo(127.4, 1);
  const pin = page.locator('.maplibregl-marker[aria-label^="가평숲자연휴양림"]'), before = await box(pin);
  for (const level of [1, 2, 3]) {
    const zoom = await onMap(page, map => map.getZoom());
    await page.getByRole("button", { name: "확대", exact: true }).click();
    await expect.poll(() => onMap(page, map => map.getZoom()), `${level}번째`).toBeCloseTo(zoom + 1, 2);
  }
  const after = await box(pin);
  expect(Math.abs(after.x - before.x)).toBeLessThan(8);
  expect(Math.abs(after.y - before.y)).toBeLessThan(8);
});

test("목록 옆에서 자료 출처를 거듭 눌러도 한 번만 열린다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mock(page);
  await open(page);
  const all = page.getByRole("button", { name: "자료 출처 모두 보기" });
  await all.click();
  await expect(sheet(page)).toBeVisible();
  await all.click();
  await all.click();
  await expect(sheet(page).getByRole("button", { name: "뒤로" })).toHaveCount(0);
  await page.goBack();
  await expect(sheet(page)).toHaveCount(0);
});

test("상세를 연 채 겹친 곳을 고르면 고르는 창이 카드에 가리지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 1200, height: 700 });
  await mock(page);
  await open(page);
  await row(page, "가평숲자연휴양림").click();
  await expect.poll(() => longitude(page)).toBeCloseTo(127.4, 1);
  // 묶음이 카드 바로 오른쪽에 오게 둔다.
  await onMap(page, map => map.jumpTo({ center: [128, 36], zoom: 14 }));
  await onMap(page, map => (map as unknown as { panBy(by: number[], options: object): void }).panBy([-50, 0], { animate: false }));
  await page.getByRole("button", { name: /2곳 묶음/ }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".maplibregl-popup")).toBeVisible();
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  const card = await box(sheet(page)), popup = await box(page.locator(".maplibregl-popup"));
  expect(popup.x).toBeGreaterThanOrEqual(card.x + card.width);
});

test("카드에 가린 표식에 키보드 초점이 가면 카드 밖으로 나온다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mock(page);
  await open(page, `?place=${FOREST}`);
  await expect(sheet(page).getByRole("heading", { name: "가평숲자연휴양림" })).toBeVisible();
  const pin = page.getByRole("button", { name: /^정릉탐방안내소/ }).and(markers(page));
  await expect(pin).toBeAttached();
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  const card = await box(sheet(page)), at = await box(pin);
  await page.evaluate(([dx, dy]) => (document.querySelector(".maplibregl-map") as unknown as { _maplibreMap: { panBy(by: number[], options: object): void } })._maplibreMap.panBy([dx, dy], { animate: false }), [at.x - card.x - 100, at.y - card.y - 100]);
  expect((await box(pin)).x).toBeLessThan(card.x + card.width);
  await page.getByRole("button", { name: "내 위치로" }).focus();
  for (let step = 0; step < 14 && !await pin.evaluate(element => element === document.activeElement); step++) await page.keyboard.press("Shift+Tab");
  await expect(pin).toBeFocused();
  await expect.poll(async () => (await box(pin)).x).toBeGreaterThanOrEqual(card.x + card.width);
});

for (const [width, height] of [[1280, 500], [667, 375]]) test(`${width}x${height}에서 출발 표시와 축척이 겹치지 않는다`, async ({ page }) => {
  await page.setViewportSize({ width, height });
  await mock(page);
  await open(page, "?trail=북한산");
  await sheet(page).getByRole("button", { name: /30번 길/ }).click();
  await expect.poll(() => onMap(page, map => map.isMoving())).toBe(false);
  const start = await box(page.locator(".start-mark"));
  expect(start.y + start.height).toBeLessThanOrEqual(height - 66);
  await expect(page.locator(".maplibregl-ctrl-scale")).toHaveCount(width < 1024 ? 0 : 1);
});

test("768px의 검색 결과가 검색칸과 줄을 맞춘다", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await mock(page);
  await open(page);
  await page.getByRole("searchbox").fill("가평");
  const { x, width } = await box(page.getByRole("region", { name: "검색 결과" }).getByRole("listitem").first());
  expect(x).toBeCloseTo(64, 0);
  expect(width).toBeCloseTo(640, 0);
});

for (const [height, size] of [[568, 16], [568, 32], [256, 16]]) test(`320x${height}, 글자 ${size}px에서 내 위치 단추가 다른 것과 겹치지 않는다`, async ({ page }) => {
  await page.setViewportSize({ width: 320, height });
  await page.addInitScript(root => document.addEventListener("DOMContentLoaded", () => { document.documentElement.style.fontSize = `${root}px`; }), size);
  await mock(page);
  await open(page);
  await expect(list(page).getByRole("listitem")).toHaveCount(PLACES.length);
  const locate = page.getByRole("button", { name: "내 위치로" });
  for (const other of [page.getByRole("button", { name: "로그아웃" }), page.locator(".maplibregl-ctrl-attrib"), page.locator(".kt-map-shell-list")]) await expect.poll(async () => {
    const one = await box(locate), two = await box(other);
    return Math.max(two.y - one.y - one.height, one.y - two.y - two.height, two.x - one.x - one.width, one.x - two.x - two.width);
  }).toBeGreaterThanOrEqual(0);
  await locate.click({ trial: true });
});

test("상세 본문이 길면 카드 안에서 스크롤한다", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 500 });
  await mock(page);
  await open(page, "?trail=북한산");
  await sheet(page).getByRole("button", { name: /30번 길/ }).click();
  await sheet(page).getByRole("button", { name: /4번 길/ }).scrollIntoViewIfNeeded();
  await expect(sheet(page).getByRole("button", { name: /4번 길/ })).toBeInViewport({ ratio: 1 });
  await expect(sheet(page).getByRole("button", { name: "닫기" })).toBeInViewport({ ratio: 1 });
});

test("1024px에서는 상세가 목록 자리에 열리고 닫으면 목록으로 돌아온다", async ({ page }) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await mock(page);
  await open(page);
  await row(page, "북한산").click();
  const panel = await box(page.locator(".kt-map-shell-panel")), card = await box(sheet(page));
  expect(card.x + card.width).toBeLessThanOrEqual(panel.x + panel.width + 1);
  await expect(page.locator(".kt-map-shell-list")).toBeHidden();
  await sheet(page).getByRole("button", { name: "닫기" }).click();
  await expect(row(page, "북한산")).toBeVisible();
});

for (const height of [360, 400, 440, 451]) test(`320x${height}에서도 내 위치 단추의 가운데를 누를 수 있다`, async ({ page }) => {
  await page.setViewportSize({ width: 320, height });
  await mock(page);
  await open(page);
  await expect(list(page).getByRole("listitem")).toHaveCount(PLACES.length);
  await page.getByRole("button", { name: "내 위치로" }).click({ trial: true, timeout: 5000 });
});

test("768px의 시트는 640px을 넘지 않고 가운데 있다", async ({ page }) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  await mock(page);
  await open(page);
  for (const opened of [false, true]) {
    if (opened) await row(page, "북한산").click();
    const { x, width } = await box(opened ? sheet(page) : page.locator(".kt-map-shell-list"));
    expect(width).toBeCloseTo(640, 0);
    expect(x).toBeCloseTo(64, 0);
  }
});

test("확대와 축소는 넓은 화면에만 있고 한 단계씩 움직인다", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  await mock(page);
  await open(page);
  await onMap(page, map => map.jumpTo({ center: [127.5, 36.8], zoom: 9 }));
  const zoom = () => onMap(page, map => map.getZoom());
  await page.getByRole("button", { name: "확대", exact: true }).click();
  await expect.poll(zoom).toBeCloseTo(10, 2);
  await page.getByRole("button", { name: "축소", exact: true }).click();
  await expect.poll(zoom).toBeCloseTo(9, 2);
  await expect(page.locator(".maplibregl-ctrl-scale")).toBeVisible();
  await page.setViewportSize(PHONE);
  await expect(page.getByRole("button", { name: "확대", exact: true })).toHaveCount(0);
  await expect(page.locator(".maplibregl-ctrl-scale")).toHaveCount(0);
});

for (const [width, height] of [[390, 844], [1024, 768], [1440, 900]]) test(`${width}px에서 화면의 단추는 48px이고 서로 겹치지 않는다`, async ({ page }) => {
  await page.setViewportSize({ width, height });
  await mock(page);
  await open(page);
  const floating = ["로그아웃", "내 위치로", ...width < 1024 ? [] : ["확대", "축소"]].map(name => page.getByRole("button", { name, exact: true }));
  const boxes = [];
  for (const target of floating) boxes.push(await box(target));
  for (const { width: wide, height: tall } of boxes) expect([Math.round(wide), Math.round(tall)]).toEqual([48, 48]);
  for (const [index, one] of boxes.entries()) for (const other of boxes.slice(index + 1))
    expect(Math.max(Math.abs(one.x - other.x), Math.abs(one.y - other.y))).toBeGreaterThanOrEqual(56);
  const field = await box(page.getByRole("searchbox"));
  expect(Math.max(field.x - boxes[0].x - 48, boxes[0].x - field.x - field.width, field.y - boxes[0].y - 48)).toBeGreaterThanOrEqual(8);
  if (width >= 1024) {
    const credit = await box(page.locator(".maplibregl-ctrl-bottom-right")), locate = await box(page.getByRole("button", { name: "내 위치로" }));
    expect(locate.y + locate.height).toBeLessThanOrEqual(credit.y + 1);
    expect((await box(page.locator(".maplibregl-ctrl-scale"))).y - locate.y - locate.height).toBeGreaterThanOrEqual(8);
  }
  await row(page, "가평숲자연휴양림").click();
  for (const target of [sheet(page).getByRole("button", { name: "닫기" }), ...await sheet(page).locator(".kt-map-actions > *").all()]) expect(Math.round((await box(target)).height)).toBeGreaterThanOrEqual(48);
});
