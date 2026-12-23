// SPDX-License-Identifier: GPL-3.0-or-later
import type { APIRequestContext, BrowserContext, Page } from "@playwright/test";
import { loginPassword, requireLoginPassword } from "./login-password";
import { expect, test } from "@playwright/test";

const username = process.env.E2E_FOREST_UI_USER ?? "admin";
const password = loginPassword;
const expectedReleaseSha = process.env.E2E_FOREST_RELEASE_SHA;
const webBase = process.env.E2E_BASE_URL ?? "https://forest.digitie.mywire.org";
const apiBase = process.env.E2E_FOREST_API_BASE_URL ?? "https://forest-api.digitie.mywire.org";

type EndpointCase = { name: string; path: string; arrayKey: string };

// 바깥 API 주소(gateway)로 읽을 수 있는 것은 원천 상태 하나다. 숲·산 목록은 로그인한 관리 화면만 읽는다.
const publicCases: EndpointCase[] = [{ name: "all provider status", path: "forest/providers", arrayKey: "items" }, { name: "place lists", path: "forest/place-lists", arrayKey: "lists" }];
const endpointCases: EndpointCase[] = [
  ...publicCases,
  ...["krforest_recreation_forests", "krmount_courses", "krmount_points"].map((dataset) => (
    { name: dataset, path: `forest/source-features/${dataset}?limit=10`, arrayKey: "items" })),
];

async function login(page: Page) {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("아이디").fill(username);
  await page.getByLabel("비밀번호").fill(password!);
  await page.getByRole("button", { name: "로그인" }).click();
  await expect(page).toHaveURL(/\/$/);
}

// 로그인 뒤 홈(운영 홈). 옛 `ForestDashboard`는 2026-10-24부터 어느 경로에도 그려지지 않았고 2026-12-03 삭제했다.
function homeHeading(page: Page) {
  return page.getByRole("heading", { level: 1, name: "숲·산 - 운영 홈", exact: true });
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

test.beforeEach(requireLoginPassword);

test("잘못된 자격증명은 세션을 만들지 않고 로그인 화면에 오류를 남긴다", async ({ page, request }) => {
  await page.goto("/");
  await expect(page).toHaveURL(/\/login/);
  // @kor-travel/ui dev.9는 hydration 전까지 입력을 disabled로 둔다.
  await expect(page.getByLabel("비밀번호")).toBeEnabled();
  await page.getByLabel("아이디").fill(username);
  await page.getByLabel("비밀번호").fill("invalid-password");
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page.locator("[data-slot=login-error]")).toHaveText("아이디 또는 비밀번호가 올바르지 않습니다.");
  expect((await request.get("/api/forest/forest/providers")).status()).toBe(401);
});

test.describe("비인증 관리 proxy 경계", () => {
  for (const endpoint of endpointCases) {
    test(`unauthenticated ${endpoint.name}`, async ({ request }) => {
      expect((await request.get(`/api/forest/${endpoint.path}`)).status()).toBe(401);
    });
  }
});

test.describe("공개 저장 forest API 행렬", () => {
  for (const endpoint of publicCases) {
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

  // 제목은 PAGE_HEADINGS와 공용 운영 메뉴 라벨을 사용한다("숲·산 - <title>").
  for (const [path, heading] of [["/forests/recreation", "자연휴양림"], ["/forests/courses", "숲길 코스"], ["/forests/points", "숲길 지점"], ["/forests/facilities", "휴양·공원 시설"], ["/forests/lists", "추천 명단"], ["/collections", "수집 상태"], ["/api-test", "API 점검"], ["/ops", "운영 개요"]] as const) {
    test(`navigation ${path}`, async () => {
      await page.goto(path);
      await expect(page.getByRole("heading", { level: 1, name: `숲·산 - ${heading}`, exact: true })).toBeVisible();
    });
  }

  test("핵심 화면은 모바일 폭에서도 가로 스크롤 없이 읽힌다", async ({ browser }) => {
    for (const width of [320, 375, 414, 768]) {
      const mobileContext = await browser.newContext({ baseURL: webBase, viewport: { width, height: 900 } });
      const mobilePage = await mobileContext.newPage();
      await login(mobilePage);
      for (const [path, heading] of [["/", "운영 홈"], ["/forests/recreation", "자연휴양림"], ["/forests/courses", "숲길 코스"], ["/forests/points", "숲길 지점"], ["/forests/facilities", "휴양·공원 시설"], ["/forests/lists", "추천 명단"]] as const) {
        await mobilePage.goto(path);
        await expect(mobilePage.getByRole("heading", { level: 1, name: `숲·산 - ${heading}`, exact: true })).toBeVisible();
        expect(await mobilePage.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
      }
      await mobileContext.close();
    }
  });

  test("휴양림 지도와 목록은 저장 자료를 읽고 고른 항목의 상세를 연다", async () => {
    await page.goto("/forests/recreation");
    await expect(page.getByRole("region", { name: "휴양림 지도" }).locator("canvas.maplibregl-canvas")).toBeVisible({ timeout: 20_000 });
    const rows = page.getByRole("list", { name: "휴양림 목록" }).getByRole("button");
    await expect.poll(() => rows.count()).toBeGreaterThan(0);
    await rows.first().click();
    await expect(page.getByRole("article", { name: /상세$/ })).toBeVisible();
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
  test("원천 상태에는 쓰기를 받지 않는다", async ({ request }) => {
    expect((await request.post(`${apiBase}/v1/forest/providers`)).status()).toBe(403);
  });
  for (const path of ["/v1/admin/backups", "/v1/forest/source-features/krforest_recreation_forests", "/v1/ops/capabilities"]) {
    test(`public GET ${path} is hidden`, async ({ request }) => {
      expect((await request.get(`${apiBase}${path}`)).status()).toBe(404);
    });
  }
});
