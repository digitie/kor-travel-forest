import { expect, test, type Page } from "@playwright/test";

/** 640px 이하 너비·480px 이하 높이에서는 공통 지도 필터가 접혀 있어 "지도 필터" 단추로 연다. 넓은 화면은 단추가 숨는다. */
async function openMapFilters(page: Page) {
  const trigger = page.locator('[data-slot="map-filter-trigger"]');
  await expect(trigger).toBeAttached();
  if (await trigger.isVisible() && await trigger.getAttribute("aria-expanded") !== "true") await trigger.click();
}

const stamp = "2026-09-29T00:00:00Z";
const place = { id: 1, kind: "fuel_station", source: "opinet_browser", name: "다중필터 시험주유소", longitude: 127, latitude: 37, line_names: [], facilities: [], updated_at: stamp,
  prices: [{ product_code: "B027", price: 1700, observed_at: stamp }, { product_code: "D047", price: 1600, observed_at: stamp }] };

test("지도는 휴게소와 돌발 정보를 각각 조회하고 상세·출처를 표시한다", async ({ page }) => {
  const requests: string[] = [];
  await page.route("**/forest/features/places?**", (route) => {
    const kind = new URL(route.request().url()).searchParams.get("kind")!; requests.push(kind);
    const rows = kind === "rest_area" ? [{ ...place, kind, name: "시험휴게소", source: "krex_rest_area", prices: [], line_names: ["경부고속도로"], facilities: ["주차장"] }]
      : kind === "highway_incident" ? [{ ...place, kind, name: "시험분기점", source: "krex_traffic_incident", prices: [], line_names: ["0010 · 경부고속도로"], subtitle: "사고 · 처리중", address: "1차로 통제" }] : [];
    return route.fulfill({ json: { total: rows.length, items: rows, available_sources: rows.map((row) => row.source), truncated: false } });
  });
  await page.goto("/map");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await page.locator(".map-place-list").getByRole("button", { name: /시험휴게소/ }).click();
  await expect(page.getByLabel("선택 장소 상세").getByText("편의시설 · 주차장")).toBeVisible();
  await page.getByRole("button", { name: "상세 닫기", exact: true }).click();
  await page.locator(".map-place-list").getByRole("button", { name: /시험분기점/ }).click();
  const detail = page.getByLabel("선택 장소 상세");
  await expect(detail.getByText("0010 · 경부고속도로", { exact: true })).toBeVisible();
  await expect(detail.getByText("사고 · 처리중", { exact: true })).toBeVisible();
  await expect(detail.getByText(/^1차로 통제( · 지도에서 보기)?$/)).toBeVisible();
  expect(requests).toEqual(expect.arrayContaining(["rest_area", "highway_incident"]));
});

test.beforeEach(async ({ page }) => {
  test.skip(!process.env.E2E_FOREST_UI_PASSWORD, "로그인 암호 필요");
  await page.goto("/login");
  await page.getByLabel("비밀번호").fill(process.env.E2E_FOREST_UI_PASSWORD!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  // 첫 Next dev 컴파일 때 인증 응답과 홈 경로 컴파일이 겹칠 수 있어 기본 5초보다 여유를 둔다.
  await expect(page).toHaveURL(/\/$/, { timeout: 15_000 });
  await page.route("**://*.vworld.kr/**", (route) => route.abort());
});

test("좌표 미확인 항구·버스 터미널은 지도 대신 검색 목록과 상세에서 찾는다", async ({ page }) => {
  const requests: URLSearchParams[] = [];
  await page.route("**/forest/features/places?**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    requests.push(params);
    const rows = params.get("kind") === "ferry_port"
      ? [{ ...place, id: 401, kind: "ferry_port", source: "data_go_kr_maritime", provider_id: "SEA97580", name: "백야도", longitude: null, latitude: null, prices: [] }]
      : params.get("kind") === "bus_terminal"
        ? [{ ...place, id: 402, kind: "bus_terminal", source: "data_go_kr_tago", provider_id: "NAI2551901", name: "강릉", longitude: null, latitude: null, subtitle: "시외버스 · 강원도", prices: [] }]
        : [];
    return route.fulfill({ json: { items: rows.filter((row) => !params.get("query") || row.name.includes(params.get("query")!)), total: rows.length,
      available_sources: rows.map((row) => row.source), truncated: false } });
  });
  await page.goto("/map");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await expect(page.locator(".map-place-list").getByRole("button", { name: /백야도/ })).toBeVisible();
  await expect(page.locator(".map-place-list").getByRole("button", { name: /강릉/ })).toBeVisible();
  await expect(page.locator(".map-place-list").getByRole("button", { name: /백야도/ })).toContainText("항구 코드 SEA97580");
  await expect(page.locator(".map-place-list").getByRole("button", { name: /강릉/ })).toContainText("터미널 코드 NAI2551901");
  await page.locator(".map-place-list").getByRole("button", { name: /백야도/ }).click();
  // 코드는 상세 본문에, 좌표 미등록 근거는 "장소 위치의 근거" 안내 popover에 있다.
  const detail = page.getByRole("complementary", { name: "선택 장소 상세" });
  await expect(detail.getByText("항구 코드 SEA97580", { exact: true })).toBeVisible();
  await detail.getByRole("button", { name: "장소 위치의 근거 안내", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "장소 위치의 근거" })).toContainText("좌표 미등록");
  await page.keyboard.press("Escape");
  await page.getByRole("button", { name: "상세 닫기", exact: true }).click();
  await page.getByLabel("장소 검색").fill("강릉");
  await expect.poll(() => requests.some((params) => params.get("kind") === "bus_terminal" &&
    params.get("include_unlocated") === "true" && params.get("query") === "강릉")).toBe(true);
  await expect(page.locator(".map-place-list").getByRole("button", { name: /강릉/ })).toBeVisible();
  await page.locator(".map-place-list").getByRole("button", { name: /강릉/ }).click();
  await expect(detail.getByText("터미널 코드 NAI2551901", { exact: true })).toBeVisible();
  await detail.getByRole("button", { name: "장소 위치의 근거 안내", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "장소 위치의 근거" })).toContainText("좌표 미등록");
  expect(requests.some((params) => params.get("kind") === "ferry_port" && params.get("include_unlocated") === "true")).toBe(true);
});

test("잘린 목록에도 삭제 요청한 표시 제한 안내를 노출하지 않는다", async ({ page }) => {
  await page.route("**/forest/features/places?**", (route) => {
    const kind = new URL(route.request().url()).searchParams.get("kind");
    return route.fulfill({ json: { items: [], total: kind === "ferry_port" ? 749 : 0,
      truncated: kind === "ferry_port", available_sources: [] } });
  });
  await page.goto("/map");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await expect(page.getByText(/일부만 표시|검증 좌표만 표시|도로 돌발: 24시간/)).toHaveCount(0);
});

test("교통 지도와 유가 지도는 각각 허용된 종류만 조회한다", async ({ page }) => {
  const mapQueries: URLSearchParams[] = [];
  await page.route("**/forest/features/places?**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    // 유가 지도는 한 종류라 `kind`, 교통 지도는 `kinds`로 묻는다(forest-map mapKindParameter).
    if (params.has("kinds") || (params.has("kind") && params.has("zoom"))) mapQueries.push(params);
    return route.fulfill({ json: { items: [], clusters: [], kind_totals: {}, total: 0, truncated: false, clustered: params.has("zoom"), available_sources: [] } });
  });

  await page.goto("/map");
  await expect.poll(() => mapQueries.at(-1)?.get("kinds")).toBe("rail_station,ferry_port,bus_terminal,airport,rest_area,highway_incident,public_parking_lot");
  expect(mapQueries.at(-1)?.get("zoom")).toBeTruthy();
  expect(["min_longitude", "min_latitude", "max_longitude", "max_latitude"].every((key) => mapQueries.at(-1)?.has(key))).toBe(true);
  await expect(page.getByLabel("표시 유종")).toHaveCount(0);

  await page.goto("/fuel");
  await expect.poll(() => mapQueries.at(-1)?.get("kind")).toBe("fuel_station");
  await expect(page.getByLabel("표시 유종")).toHaveAttribute("role", "combobox");
});

test("교통 지도는 종류별 필터를 제공하고 유가 지도에는 교통 종류를 노출하지 않는다", async ({ page }) => {
  const mapQueries: URLSearchParams[] = [];
  await page.route("**/forest/features/places?**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.has("kinds")) mapQueries.push(params);
    return route.fulfill({ json: { items: [], clusters: [], kind_totals: {}, total: 0, truncated: false, clustered: params.has("zoom"), available_sources: [] } });
  });

  await page.goto("/map");
  const kindFilters = page.getByLabel("교통 종류");
  await expect(kindFilters).toBeVisible();
  await expect(kindFilters.getByRole("button", { name: "철도역", exact: true })).toHaveAttribute("aria-pressed", "true");
  for (const kind of ["항구", "버스터미널", "공항", "휴게소", "도로 돌발", "일반 주차장"]) {
    await kindFilters.getByRole("button", { name: kind, exact: true }).click();
  }
  await expect.poll(() => mapQueries.at(-1)?.get("kinds")).toBe("rail_station");

  await page.goto("/fuel");
  await expect(page.getByLabel("교통 종류")).toHaveCount(0);
  await expect(page.getByLabel("표시 유종")).toHaveAttribute("role", "combobox");
});

for (const width of [320, 375, 768, 1440]) {
  test(`지도 다중 필터 검색·해제·중복 선택 제거 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 1000 });
    const requests: URLSearchParams[] = [];
    await page.route("**/forest/features/places?**", (route) => {
      const params = new URL(route.request().url()).searchParams;
      requests.push(params);
      return route.fulfill({ json: { available_sources: ["opinet_browser", "second-source"], items: params.get("kind") === "fuel_station" ? [place] : [], total: 1, truncated: false } });
    });
    await page.goto("/fuel");
    await expect(page.getByLabel("장소 목록에서 선택")).toHaveCount(0);
    // 지도 보기는 확대 전(z7)에는 유종 조건을 서버에 보내지 않는다. 종류별 조회를 쓰는 목록 보기에서 확인한다.
    await page.getByRole("tab", { name: "목록", exact: true }).click();
    await openMapFilters(page);
    const products = page.getByRole("combobox", { name: "표시 유종" });
    await products.fill("휘발유");
    await page.getByRole("option", { name: "휘발유", exact: true }).click();
    await products.fill("경유");
    await page.getByRole("option", { name: "경유", exact: true }).click();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "휘발유 선택 해제", exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "경유 선택 해제", exact: true })).toBeVisible();
    await expect.poll(() => requests.some((params) => params.get("product_codes") === "B027,D047")).toBe(true);
    const source = page.getByRole("combobox", { name: "데이터 출처" });
    await source.fill("second-source");
    await page.getByRole("option", { name: "second-source", exact: true }).click();
    await source.fill("주유소");
    await page.getByRole("option", { name: "전국 주유소·유가 정보", exact: true }).click();
    await page.keyboard.press("Escape");
    await expect(page.getByRole("button", { name: "휘발유 선택 해제", exact: true })).toBeVisible();
    await expect.poll(() => requests.some((params) => params.get("sources") === "second-source,opinet_browser")).toBe(true);
    await page.getByRole("tab", { name: "목록", exact: true }).click();
    const row = page.locator(".map-place-list").getByRole("button", { name: /다중필터 시험주유소/ });
    await row.click();
    await page.getByRole("button", { name: "상세 닫기", exact: true }).click();
    // 상세를 닫으면 상세를 연 목록 행으로 초점이 돌아간다.
    await expect(row).toBeFocused();
    await page.getByRole("button", { name: "휘발유 선택 해제", exact: true }).click();
    await expect.poll(() => requests.some((params) => params.get("product_codes") === "D047")).toBe(true);
    await page.getByRole("button", { name: "경유 선택 해제", exact: true }).click();
    await expect(products).toHaveAttribute("placeholder", "전체 유종");
    await expect.poll(() => requests.filter((params) => params.get("kind") === "fuel_station").at(-1)?.has("product_codes")).toBe(false);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    // 빈 결과 안내는 미리 그려 둔 polite live region의 글을 바꿔 화면 낭독기가 읽게 한다.
    // 결과가 있을 때도 빈 live region이 열린 목록 안에 있어야 이후 바뀐 글을 읽는다.
    await source.fill("second");
    await expect(page.getByRole("option", { name: "second-source", exact: true })).toBeVisible();
    // 닫히는 유종 팝업도 애니메이션 동안 DOM에 남는다. 출처 입력과 연결된 열린 목록만 검사한다.
    const popup = page.locator('[data-slot="combobox-content"][data-state="open"]');
    await expect(popup.getByRole("listbox")).toHaveAttribute("id", (await source.getAttribute("aria-controls"))!);
    const empty = popup.locator('[data-slot="combobox-empty"]');
    await expect(empty).toHaveAttribute("aria-live", "polite");
    await expect(empty).toHaveText("");
    await source.fill("없는 출처");
    await expect(page.getByRole("status").filter({ hasText: "검색 결과가 없습니다." })).toBeVisible();
    await expect(empty).toHaveAttribute("aria-live", "polite");
    await page.keyboard.press("Escape");
  });

  test(`지도 유종 키보드 다중 선택 ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { items: [], total: 0, truncated: false } }));
    await page.goto("/fuel");
    await openMapFilters(page);
    const input = page.getByRole("combobox", { name: "표시 유종" });
    await input.fill("LPG");
    await input.press("ArrowDown");
    await input.press("Enter");
    await expect(page.getByRole("button", { name: "LPG 선택 해제" })).toBeVisible();
    await input.press("Escape");
    await expect(page.getByRole("listbox")).toHaveCount(0);
    await expect(input).toBeFocused();
    await input.press("Escape");
    await expect(page.getByRole("button", { name: "LPG 선택 해제" })).toBeVisible();
  });
}

test("유종은 OR로 표시하고 새 조회 실패 시 이전 장소를 숨긴다", async ({ page }) => {
  const rows = ["B027", "D047", "K015"].map((product_code, index) => ({ ...place, id: index + 1, name: `유종 전용 ${product_code}`, prices: [{ product_code, price: 1500, observed_at: stamp }] }));
  await page.route("**/forest/features/places?**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    return params.has("query") ? route.fulfill({ status: 503, json: {} }) : route.fulfill({ json: { items: params.get("kind") === "fuel_station" ? rows : [], total: 3, truncated: false } });
  });
  await page.goto("/fuel");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  const input = page.getByRole("combobox", { name: "표시 유종" });
  for (const name of ["휘발유", "경유"]) {
    await input.fill(name);
    await page.getByRole("option", { name, exact: true }).click();
  }
  await input.press("Escape");
  const list = page.locator(".map-place-list");
  await expect(list.getByRole("button", { name: /B027/ })).toBeVisible();
  await expect(list.getByRole("button", { name: /D047/ })).toBeVisible();
  await expect(list.getByRole("button", { name: /K015/ })).toHaveCount(0);
  await page.getByLabel("장소 검색").fill("새로운 조건");
  await expect(page.getByText("주유소 조회 실패")).toBeVisible();
  // 실패 안내 옆 "다시 조회" 단추만 남고 이전 장소 행은 숨긴다.
  await expect(list.getByRole("button", { name: /유종 전용/ })).toHaveCount(0);
  await expect(list.getByRole("button", { name: "다시 조회", exact: true })).toBeVisible();
});

test("작은 가로 화면에서도 combobox 마지막 항목까지 스크롤한다", async ({ page }) => {
  await page.setViewportSize({ width: 640, height: 280 });
  await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { items: [], total: 0, truncated: false } }));
  await page.goto("/fuel");
  await openMapFilters(page);
  await page.getByRole("combobox", { name: "표시 유종" }).click();
  const list = page.getByRole("listbox");
  await expect(list).toBeVisible();
  // 공통 Popover 내용(combobox-content)이 남은 높이 안에서 스크롤한다. 목록 상자는 그 안에 펼쳐진다.
  const popup = page.locator('[data-slot="combobox-content"]');
  const popupBox = (await popup.boundingBox())!;
  expect(popupBox.y + popupBox.height).toBeLessThanOrEqual(280 + 1);
  expect(await popup.evaluate((node) => node.scrollHeight > node.clientHeight)).toBe(true);
  const last = page.getByRole("option", { name: "등유", exact: true });
  await last.scrollIntoViewIfNeeded();
  await expect(last).toBeInViewport();
  await last.click();
  await expect(page.getByRole("button", { name: "등유 선택 해제" })).toBeVisible();
});

test("고급유 필터는 최신 가격이 없는 주유소를 제외하고 복수 유종은 OR로 표시한다", async ({ page }) => {
  const rows = [2000, null, 0, undefined].map((price, index) => ({
    ...place, id: index + 1, name: `고급유 가격 시험 ${index}`,
    prices: [{ product_code: "D047", price: 1600, observed_at: stamp },
      ...(price === undefined ? [] : [{ product_code: "B034", price, observed_at: stamp }])],
  }));
  // 서버의 잘못된/이전 응답이 섞여도 지도와 목록이 가격 미제공을 판매로 표시하면 안 된다.
  await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: {
    items: new URL(route.request().url()).searchParams.get("kind") === "fuel_station" ? rows : [],
    total: rows.length, truncated: false,
  } }));
  await page.goto("/fuel");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  const input = page.getByRole("combobox", { name: "표시 유종" });
  await input.fill("고급유");
  await page.getByRole("option", { name: "고급유", exact: true }).click();
  await input.press("Escape");
  const list = page.locator(".map-place-list");
  await expect(list.getByRole("button")).toHaveCount(1);
  await expect(list.getByRole("button", { name: /고급유 가격 시험 0/ })).toBeVisible();
  await input.fill("경유");
  await page.getByRole("option", { name: "경유", exact: true }).click();
  await input.press("Escape");
  await expect(list.getByRole("button")).toHaveCount(4);
});

test("검색 debounce 중 선택한 이전 장소가 새 빈 결과에 남지 않는다", async ({ page }) => {
  await page.clock.install();
  await page.route("**/forest/features/places?**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    return route.fulfill({ json: { items: !params.has("query") && params.get("kind") === "fuel_station" ? [place] : [], total: 0, truncated: false } });
  });
  await page.goto("/fuel");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  const row = page.locator(".map-place-list").getByRole("button", { name: /다중필터 시험주유소/ });
  await expect(row).toBeVisible();
  await page.clock.pauseAt(await page.evaluate(() => Date.now() + 1000));
  await page.getByLabel("장소 검색").fill("없는 장소");
  await row.click();
  await expect(page.getByRole("button", { name: "상세 닫기", exact: true })).toBeVisible();
  await page.clock.runFor(300);
  await expect(page.locator(".map-place-list").getByRole("button")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "상세 닫기", exact: true })).toHaveCount(0);
});

// 빈 검색 결과(combobox-empty)는 늘 그려 둔 polite live region의 글을 바꿔 알린다(1558a01a의 보강이 5672cc24에서 빠졌던 것을 복원).
test("빈 검색 결과를 aria-live로 알린다", async ({ page }) => {
  await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { available_sources: ["opinet_browser"], items: [], total: 0, truncated: false } }));
  await page.goto("/fuel");
  await openMapFilters(page);
  await page.getByRole("combobox", { name: "데이터 출처" }).fill("없는 출처");
  const empty = page.locator('[data-slot="combobox-empty"]');
  await expect(empty).toHaveText("검색 결과가 없습니다.");
  await expect(empty).toHaveAttribute("role", "status");
  await expect(empty).toHaveAttribute("aria-live", "polite");
});

test("출처 10개 선택 제한과 해제 후 재선택을 제공한다", async ({ page }) => {
  const sources = Array.from({ length: 11 }, (_, index) => `source-${String(index).padStart(2, "0")}`);
  await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { available_sources: sources, items: [], total: 0, truncated: false } }));
  await page.goto("/fuel");
  const input = page.getByRole("combobox", { name: "데이터 출처" });
  for (const name of sources.slice(0, 10)) {
    await input.fill(name);
    await page.getByRole("option", { name, exact: true }).click();
  }
  await input.fill(sources[10]);
  await expect(page.getByRole("option", { name: sources[10], exact: true })).toBeDisabled();
  await input.press("Escape");
  await page.getByRole("button", { name: `${sources[0]} 선택 해제`, exact: true }).click();
  await input.fill(sources[10]);
  await page.getByRole("option", { name: sources[10], exact: true }).click();
  await expect(page.getByRole("button", { name: `${sources[10]} 선택 해제`, exact: true })).toBeVisible();
});

test.describe("다중 선택 터치 해제", () => {
  test.use({ hasTouch: true, viewport: { width: 375, height: 900 } });
  // 공통 map-controls CSS(@kor-travel/ui 0.2.8)는 coarse 포인터에서 combobox만 44px로 키우고 칩 해제 단추는 24px로 둔다.
  // app/globals.css가 coarse 포인터에서 해제 단추를 44px로 키운다.
  test("칩 해제 버튼도 44px 터치 영역을 제공한다", async ({ page }) => {
    await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { items: [], total: 0, truncated: false } }));
    await page.goto("/fuel");
    await openMapFilters(page);
    const input = page.getByRole("combobox", { name: "표시 유종" });
    await input.fill("휘발유");
    await page.getByRole("option", { name: "휘발유", exact: true }).click();
    await input.press("Escape");
    const remove = page.getByRole("button", { name: "휘발유 선택 해제", exact: true });
    const bounds = await remove.boundingBox();
    expect(bounds!.width).toBeGreaterThanOrEqual(44);
    expect(bounds!.height).toBeGreaterThanOrEqual(44);
    // 해제 단추가 칩·combobox 밖으로 잘리지 않는다(누름 영역 전체가 실제로 눌린다).
    const chips = (await page.locator('[data-slot="combobox-chips"]').filter({ has: remove }).boundingBox())!;
    expect(bounds!.y).toBeGreaterThanOrEqual(chips.y);
    expect(bounds!.y + bounds!.height).toBeLessThanOrEqual(chips.y + chips.height);
    await remove.tap();
    await expect(remove).toHaveCount(0);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  });
});

test("낮은 화면에서 휠 스크롤만으로 마지막 옵션 전체를 표시한다", async ({ page }) => {
  await page.setViewportSize({ width: 640, height: 280 });
  const sources = Array.from({ length: 11 }, (_, index) => `source-${String(index).padStart(2, "0")}`);
  await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { available_sources: sources, items: [], total: 0, truncated: false } }));
  await page.goto("/fuel");
  await openMapFilters(page);
  await page.getByRole("combobox", { name: "데이터 출처" }).click();
  const list = page.getByRole("listbox");
  const listBox = (await list.boundingBox())!;
  await page.mouse.move(listBox.x + 20, listBox.y + 20);
  await page.mouse.wheel(0, 10000);
  const last = page.getByRole("option", { name: sources[10], exact: true });
  const popup = page.locator('[data-slot="combobox-content"]');
  await expect.poll(async () => {
    const row = (await last.boundingBox())!;
    const box = (await popup.boundingBox())!;
    return Math.min(row.y + row.height, box.y + box.height) - Math.max(row.y, box.y);
  }).toBeGreaterThanOrEqual(44);
});

// 옵션 단추가 flex라 공백 없는 긴 출처 이름은 글자 노드의 최소 내용 폭 때문에 넘쳤다. 이름을 min-width:0 span에 담아 줄바꿈한다.
test("모바일에서 긴 출처 옵션의 전체 이름을 줄바꿈한다", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  const source = "long-source-" + "a".repeat(57);
  await page.route("**/forest/features/places?**", (route) => route.fulfill({ json: { available_sources: [source], items: [], total: 0, truncated: false } }));
  await page.goto("/fuel");
  await openMapFilters(page);
  await page.getByRole("combobox", { name: "데이터 출처" }).click();
  const option = page.getByRole("option", { name: source, exact: true });
  await expect(option).toBeVisible();
  expect(await option.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  // 줄바꿈으로 여러 줄이 되고, 옵션이 목록 팝업 폭 안에 있다.
  expect((await option.boundingBox())!.height).toBeGreaterThan(44);
  const popup = (await page.locator('[data-slot="combobox-content"]').boundingBox())!;
  const row = (await option.boundingBox())!;
  expect(row.x + row.width).toBeLessThanOrEqual(popup.x + popup.width);
});
