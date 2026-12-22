// SPDX-License-Identifier: GPL-3.0-or-later
import type { APIRequestContext, BrowserContext, Page } from "@playwright/test";
import { expect, test } from "@playwright/test";

const username = process.env.E2E_FOREST_UI_USER ?? "admin";
const password = process.env.E2E_FOREST_UI_PASSWORD;
const expectedReleaseSha = process.env.E2E_FOREST_RELEASE_SHA;
const webBase = process.env.E2E_BASE_URL ?? "https://forest.digitie.mywire.org";
const apiBase = process.env.E2E_FOREST_API_BASE_URL ?? "https://forest-api.digitie.mywire.org";
const dagsterBase = process.env.E2E_FOREST_DAGSTER_BASE_URL ?? "https://dagster.digitie.mywire.org";

type EndpointCase = { name: string; path: string; arrayKey: string };

const statisticsCases: EndpointCase[] = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10].flatMap((days) => [
  { name: `statistics all ${days}d`, path: `forest/statistics?days=${days}`, arrayKey: "traffic" },
  { name: `statistics route 0010 ${days}d`, path: `forest/statistics?days=${days}&route_no=0010`, arrayKey: "traffic" },
]);
const trafficCases: EndpointCase[] = [1, 2, 3, 4, 5].flatMap((days) => [1, 10, 50, 200].map((limit, index) => ({
  name: `traffic ${days}d limit ${limit}`,
  path: `forest/highways/traffic?days=${days}&limit=${limit}${index % 2 ? "&route_no=0010" : ""}`,
  arrayKey: "items",
})));
const incidentCases: EndpointCase[] = [1, 2, 3, 4, 5].flatMap((days) => [1, 10, 50, 200].map((limit, index) => ({
  name: `incidents ${days}d limit ${limit}`,
  path: `forest/highways/incidents?days=${days}&limit=${limit}${index % 2 ? "&route_no=0010" : ""}`,
  arrayKey: "items",
})));
const fuelCases: EndpointCase[] = [1, 2, 3, 7].flatMap((days) => ["B027", "D047", "B034", "C004", "K015"].map((productCode, index) => ({
  name: `fuel ${productCode} ${days}d`,
  path: `forest/fuel/stations?days=${days}&limit=10&product_code=${productCode}&sido_value=${["11", "26", "27", "28", "41"][index]}`,
  arrayKey: "items",
})));
const endpointCases: EndpointCase[] = [
  { name: "collector status", path: "forest/collector-status", arrayKey: "sources" },
  { name: "saved map places", path: "forest/features/places?limit=10", arrayKey: "items" },
  { name: "saved bus terminals", path: "forest/bus/terminals?service_type=express&limit=10", arrayKey: "items" },
  { name: "all provider status", path: "forest/providers", arrayKey: "items" },
  ...["airport", "rest_area", "ferry_port", "rail_station", "fuel_station"].map((kind) => ({ name: `map ${kind}`, path: `forest/features/places?kind=${kind}&include_unlocated=true&limit=10`, arrayKey: "items" })),
  ...statisticsCases,
  ...trafficCases,
  ...incidentCases,
  ...fuelCases,
];

async function login(page: Page) {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("아이디").fill(username);
  await page.getByLabel("비밀번호").fill(password!);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page).toHaveURL(/\/$/);
}

// 로그인 뒤 홈(운영 홈). 옛 `ForestDashboard`("교통정보 찾아보기")는 2026-10-24부터 어느 경로에도 그려지지 않았고 2026-12-03 삭제했다.
function homeHeading(page: Page) {
  return page.getByRole("heading", { level: 1, name: "교통 - 운영 홈", exact: true });
}

// 시간표 API 호출만 센다. Next.js가 메뉴 링크 `/rail/timetable`을 RSC로 미리 읽는 요청은 제외한다.
function isTimetableApi(url: string) {
  return new URL(url).pathname.startsWith("/api/forest/") && url.includes("/timetable");
}

async function expectJsonArray(request: APIRequestContext, url: string, arrayKey: string) {
  let response = await request.get(url);
  for (let attempt = 0; attempt < 2 && [502, 503, 504].includes(response.status()); attempt += 1) {
    await response.dispose();
    await new Promise((resolve) => setTimeout(resolve, (attempt + 1) * 1_000));
    response = await request.get(url);
  }
  expect(response.status()).toBe(200);
  const body = await response.json() as Record<string, unknown>;
  expect(Array.isArray(body[arrayKey])).toBe(true);
}

test.beforeEach(() => { test.skip(!password, "E2E_FOREST_UI_PASSWORD가 필요합니다."); });

test("잘못된 자격증명은 세션을 만들지 않고 로그인 화면에 오류를 남긴다", async ({ page, request }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  // @kor-travel/ui dev.9는 hydration 전까지 입력을 disabled로 둔다.
  await expect(page.getByLabel("비밀번호")).toBeEnabled();
  await page.getByLabel("아이디").fill(username);
  await page.getByLabel("비밀번호").fill("invalid-password");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.locator("[data-slot=login-error]")).toHaveText("아이디 또는 비밀번호가 올바르지 않습니다.");
  expect((await request.get("/api/forest/forest/statistics?days=1")).status()).toBe(401);
});

test.describe("비인증 관리 proxy 경계", () => {
  for (const endpoint of endpointCases) {
    test(`unauthenticated ${endpoint.name}`, async ({ request }) => {
      expect((await request.get(`/api/forest/${endpoint.path}`)).status()).toBe(401);
    });
  }
});

test.describe("공개 저장 forest API 행렬", () => {
  for (const endpoint of endpointCases) {
    test(`public ${endpoint.name}`, async ({ request }) => {
      await expectJsonArray(request, `${apiBase}/v1/${endpoint.path}`, endpoint.arrayKey);
    });
  }
});

test.describe("인증된 관리 proxy 행렬과 UI", () => {
  // 순서는 지키되(로그아웃 시험이 마지막) 한 시험이 실패해도 뒤 시험을 건너뛰지 않는다. serial이던 2026-12-03 run에서
  // 첫 시험의 낡은 제목 하나 때문에 private 행렬·화면 102건이 "did not run"이었다. 실패 뒤 beforeAll이 다시 로그인한다.
  test.describe.configure({ mode: "default" });
  let context: BrowserContext;
  let page: Page;

  test.beforeAll(async ({ browser }) => {
    if (!password) return;
    context = await browser.newContext({ baseURL: webBase });
    page = await context.newPage();
    await login(page);
  });
  test.afterAll(async () => { await context?.close(); });

  test("release SHA와 운영 홈을 표시한다", async () => {
    if (expectedReleaseSha) {
      const release = await page.request.get("/api/release");
      expect(release.status()).toBe(200);
      expect((await release.json()).releaseSha).toBe(expectedReleaseSha);
    }
    await page.goto("/");
    await expect(homeHeading(page)).toBeVisible({ timeout: 20_000 });
  });

  for (const endpoint of endpointCases) {
    test(`private ${endpoint.name}`, async () => {
      await expectJsonArray(page.request, `/api/forest/${endpoint.path}`, endpoint.arrayKey);
    });
  }

  // 제목은 PAGE_HEADINGS와 공용 운영 메뉴 라벨을 사용한다("교통 - <title>"). /forest는 홈으로 redirect한다.
  for (const [path, heading] of [["/fuel", "유가 지도"], ["/rail", "철도"], ["/ferry", "배편"], ["/map", "교통 지도"], ["/collections", "수집 상태"], ["/api-test", "API 점검"], ["/ops", "운영 개요"]] as const) {
    test(`navigation ${path}`, async () => {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: `교통 - ${heading}`, exact: true })).toBeVisible();
    });
  }

  test("핵심 교통 화면은 모바일 폭에서도 가로 스크롤 없이 읽힌다", async ({ browser }) => {
    for (const width of [320, 375, 414, 768]) {
      const mobileContext = await browser.newContext({ baseURL: webBase, viewport: { width, height: 900 } });
      const mobilePage = await mobileContext.newPage();
      await login(mobilePage);
      for (const [path, heading] of [["/", "운영 홈"], ["/rail", "철도"], ["/ferry", "배편"], ["/map", "교통 지도"], ["/fuel", "유가 지도"]] as const) {
        await mobilePage.goto(path);
        await expect(mobilePage.getByRole("heading", { level: 1, name: `교통 - ${heading}`, exact: true })).toBeVisible();
        expect(await mobilePage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      }
      await mobileContext.close();
    }
  });

  test("지도는 저장 장소 API를 읽고, 타일 실패를 목록 보기로 안내하며 실시간 항구 시간표를 자동 호출하지 않는다", async ({ browser }) => {
    const mapContext = await browser.newContext({ baseURL: webBase });
    const mapPage = await mapContext.newPage();
    await login(mapPage);
    const timetableRequests: string[] = [];
    const mapPlaceRequests = new Map<string, URL>();
    mapPage.on("request", (request) => {
      if (isTimetableApi(request.url())) timetableRequests.push(request.url());
      if (request.url().includes("/api/forest/forest/features/places?kinds=")) {
        const url = new URL(request.url());
        mapPlaceRequests.set(url.searchParams.get("kinds") ?? "", url);
      }
    });
    await mapPage.goto("/map");
    await expect(mapPage.getByLabel("교통 장소 지도")).toBeVisible();
    await expect(mapPage.getByText("지도나 목록에서 장소를 선택하면 가격·노선·출도착·편의정보를 확인할 수 있습니다.", { exact: true })).toHaveCount(0);
    await expect(mapPage.getByRole("combobox", { name: "데이터 출처" })).toBeVisible();
    await expect(mapPage.getByLabel("장소 목록에서 선택")).toHaveCount(0);
    await expect(mapPage.locator("canvas.maplibregl-canvas")).toBeVisible({ timeout: 20_000 });
    await expect.poll(() => mapPlaceRequests.size).toBe(1);
    const mapRequest = [...mapPlaceRequests.values()][0];
    expect(mapRequest.searchParams.get("kinds")).toBe("rail_station,ferry_port,bus_terminal,airport,rest_area,highway_incident,public_parking_lot");
    expect(mapRequest.searchParams.get("zoom")).toBeTruthy();
    // 합계 상한은 종류별 상한 × 종류 수(최대 900, 공개 gateway 상한). 7종이면 896이다.
    expect(Number(mapRequest.searchParams.get("limit"))).toBeGreaterThan(0);
    expect(Number(mapRequest.searchParams.get("limit"))).toBeLessThanOrEqual(900);
    expect(["min_longitude", "min_latitude", "max_longitude", "max_latitude"].every((key) => mapRequest.searchParams.has(key))).toBe(true);
    await mapPage.waitForTimeout(2_000);
    // 배경지도 타일이 모두 실패하면(국외 러너 등) 지도 대신 목록 보기로 안내해야 한다(forest-map basemapNotices).
    const tileError = mapPage.getByRole("status").filter({ hasText: "바탕지도 서비스가 일시 중단되었습니다" }).first();
    if (await tileError.isVisible()) await expect(tileError).toContainText("지도 위 정보는 계속 볼 수 있습니다");
    await expect.poll(() => timetableRequests).toEqual([]);
    await mapPage.getByRole("tab", { name: "목록", exact: true }).click();
    // 장소 행만 센다(목록 영역의 재조회·안내 버튼 제외). 상세 제목은 선택한 장소 이름이다.
    const placeRows = mapPage.locator(".map-place-list button.place-row");
    await expect.poll(() => placeRows.count()).toBeGreaterThan(0);
    const firstName = (await placeRows.first().locator("strong").textContent())?.trim();
    await placeRows.first().click();
    await expect(mapPage.getByLabel("선택 장소 상세").getByRole("heading", { level: 2 }).first()).toHaveText(firstName!);
    await mapContext.close();
  });

  test("배편 탭은 항구 시간표를 자동 호출하지 않는다", async () => {
    const timetableRequests: string[] = [];
    page.on("request", (request) => { if (isTimetableApi(request.url())) timetableRequests.push(request.url()); });
    await page.goto("/ferry");
    // 항구 검색은 "목록" 보기에 있다.
    await page.getByRole("tab", { name: "목록", exact: true }).click();
    await expect(page.getByLabel("항구 검색", { exact: true })).toBeVisible();
    await expect.poll(() => timetableRequests).toEqual([]);
  });

  test("allowlist 밖의 관리 proxy 경로는 숨긴다", async () => {
    expect((await page.request.get("/api/forest/admin/backups")).status()).toBe(404);
    expect((await page.request.get("/api/forest/forest/unknown")).status()).toBe(404);
  });

  test("로그아웃 뒤에는 HTTPS origin을 유지한 로그인 화면으로 돌아간다", async () => {
    await page.goto("/");
    await page.getByRole("button", { name: "로그아웃" }).click();
    await expect(page).toHaveURL(/\/login/);
  });
});

test.describe("공개 gateway 쓰기·비허용 경계", () => {
  for (const path of ["forest/collector-status", "forest/statistics?days=1", "forest/highways/traffic?days=1", "forest/highways/incidents?days=1", "forest/fuel/stations?days=1", "forest/features/places", "forest/bus/terminals?service_type=express", "forest/bus/timetable", "forest/ports/test-port/timetable"]) {
    test(`public POST ${path} is denied`, async ({ request }) => {
      expect((await request.post(`${apiBase}/v1/${path}`)).status()).toBe(403);
    });
  }
  for (const path of ["/v1/admin/backups", "/v1/forest/admin/collect", "/v1/parking/airports"]) {
    test(`public GET ${path} is hidden`, async ({ request }) => {
      expect((await request.get(`${apiBase}${path}`)).status()).toBe(404);
    });
  }
});

test("Dagster health는 공개하되 cross-origin GraphQL POST는 CSRF로 차단한다", async ({ request }) => {
  expect((await request.get(`${dagsterBase}/health`)).status()).toBe(204);
  expect((await request.post(`${dagsterBase}/graphql`, {
    data: { query: "{ __typename }" },
    headers: { Origin: "https://evil.example" },
  })).status()).toBe(403);
});
