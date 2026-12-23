import {
  expectAdminDrawerClosed,
  expectAdminDrawerLeft,
  expectAdminShellNavigation,
  expectAdminShellWidth,
} from "@kor-travel/ui/ops-browser-test";
import { expect, test, type Page } from "@playwright/test";
import { openIsolatedMenuPage, requireLoopbackOrigin } from "./mobile-navigation-fixture";

const pageErrors = new WeakMap<Page, string[]>();
test.beforeEach(({ page, baseURL }) => {
  requireLoopbackOrigin(baseURL);
  const errors: string[] = [];
  pageErrors.set(page, errors);
  page.on("pageerror", (error) => errors.push(error.name));
});
test.afterEach(({ page }) => { expect(pageErrors.get(page)).toEqual([]); });
async function isolatedPage(page: Page, baseURL: string | undefined, path = "/forests/recreation") {
  await openIsolatedMenuPage(page, baseURL, path);
  await expect(page.locator("main")).toBeVisible();
}
// 공통 AdminShell: 1024px 미만은 focus-trapped drawer, 이상은 저장 가능한 세로 레일.
const nav = (page: Page) => page.getByRole("navigation", { name: "주요 메뉴", exact: true });
for (const width of [320, 375, 414, 768, 1023]) {
  test("좁은 화면은 공통 drawer에서 운영 콘솔과 숲길 지점으로 이동한다 " + width + "px", async ({ page, baseURL }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.route("**/api/ops/capabilities", route => route.fulfill({ json: {
      data: { capabilities: ["overview"], topics: [], actions: [] },
    } }));
    await isolatedPage(page, baseURL);
    const trigger = page.getByRole("button", { name: "메뉴 열기", exact: true });
    await expectAdminShellNavigation(page, "mobile", trigger);
    await expect(page.getByRole("dialog")).toHaveCount(0);
    await expectAdminShellWidth(page, { tolerance: 1 });
    await trigger.click();
    const drawer = page.getByRole("dialog");
    await expect(drawer).toBeVisible();
    await expectAdminDrawerLeft(drawer);
    await expect(drawer.getByRole("link")).toHaveCount(14); // 브랜드 링크 + 메뉴 13개(시스템 > 설정 포함)
    await expect(drawer.getByRole("button", { name: "로그아웃", exact: true })).toBeVisible();
    const menu = drawer.getByRole("navigation", { name: "주요 메뉴", exact: true });
    await expect(menu.getByRole("link")).toHaveCount(13);
    const ops = menu.getByRole("link", { name: "운영 개요", exact: true });
    await expect(ops).toHaveAttribute("href", "/ops");
    await expect(menu.locator('[aria-current="page"]')).toHaveAttribute("href", "/forests/recreation");
    const target = menu.getByRole("link", { name: "숲길 지점", exact: true });
    await expect(target).toHaveAttribute("href", "/forests/points");
    await target.focus();
    await expect(target).toBeInViewport();
    if (width === 375 || width === 768) await page.screenshot({ path: test.info().outputPath("common-drawer-" + width + ".png") });
    await target.click();
    await expect(page).toHaveURL(/\/forests\/points$/);
    await expectAdminDrawerClosed(drawer, "absent", page.locator("main"));
    await trigger.click();
    await expect(page.getByRole("dialog").locator('[aria-current="page"]')).toHaveAttribute("href", "/forests/points");
    await page.keyboard.press("Escape");
    await expectAdminDrawerClosed(drawer, "absent", trigger);
    await trigger.click();
    await page.route("**/api/ops/overview", route => route.fulfill({ json: {
      data: { provided: [], recent_actions: [] }, meta: { request_id: "menu", duration_ms: 1 },
    } }));
    await ops.click();
    await expect(page).toHaveURL(/\/ops$/);
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - 운영 개요", exact: true })).toBeVisible();
    await expect(page.locator('[data-slot="ops-dashboard"]')).toBeVisible();
    await expect(page.locator("main")).toBeFocused();
    await expectAdminShellWidth(page, { width });
    await expectAdminDrawerClosed(drawer, "absent");
    await trigger.click();
    await expect(ops).toHaveAttribute("aria-current", "page");
  });
}
test("PC 세로 레일 접힘은 저장되고 접힌 링크도 이름과 툴팁을 가진다", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1024, height: 900 });
  await isolatedPage(page, baseURL);
  const { rail } = await expectAdminShellNavigation(page, "desktop");
  await expect(rail).toHaveCSS("width", "256px");
  await page.getByRole("button", { name: "좌측 메뉴 접기", exact: true }).click();
  await expect(rail).toHaveCSS("width", "64px");
  const forests = nav(page).getByRole("link", { name: "자연휴양림", exact: true });
  await expect(forests).toHaveAttribute("title", "자연휴양림");
  await page.reload();
  await expect(rail).toHaveCSS("width", "64px");
  await page.setViewportSize({ width: 375, height: 900 });
  await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  await expect(page.getByRole("dialog").getByRole("link", { name: "자연휴양림", exact: true }).getByText("자연휴양림", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(rail).toHaveCSS("width", "64px");
  await page.getByRole("button", { name: "좌측 메뉴 펼치기", exact: true }).click();
  await expect(rail).toHaveCSS("width", "256px");
  await expect(nav(page).getByRole("link", { name: "자연휴양림", exact: true })).not.toHaveAttribute("title", "자연휴양림");
});
test("로그인 화면은 관리 메뉴 없이 공통 로그인 폼만 표시한다", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 375, height: 900 });
  await page.goto(requireLoopbackOrigin(baseURL) + "/login");
  await expect(page.locator('[data-slot="login-form"]')).toBeVisible();
  await expect(page.getByRole("navigation")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "메뉴 열기", exact: true })).toHaveCount(0);
});
test("화면 높이만 바뀌어도 문서 위치와 입력 초점을 유지한다", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 375, height: 300 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await isolatedPage(page, baseURL);
  await page.evaluate(() => document.fonts.ready.then(() => undefined));
  const control = page.locator("main select").last();
  await control.focus();
  const maxScroll = await page.evaluate(() => document.documentElement.scrollHeight - innerHeight);
  expect(maxScroll).toBeGreaterThan(0);
  await page.evaluate(() => window.scrollTo({ top: Math.min(document.documentElement.scrollHeight - innerHeight, 100), behavior: "instant" }));
  const before = await page.evaluate(() => window.scrollY);
  await expect(control).toBeFocused();
  await page.setViewportSize({ width: 375, height: 280 });
  await page.evaluate(() => new Promise<void>((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve()))));
  expect(await page.evaluate(() => window.scrollY)).toBe(before);
  await expect(control).toBeFocused();
});

test("역할 응답 오류 뒤 재시도하면 조회자 표시와 본문 초점을 복구한다", async ({ page, baseURL }) => {
  const origin = requireLoopbackOrigin(baseURL);
  await page.setViewportSize({ width: 1280, height: 800 });
  let role: "admin" | "viewer" | null = "admin";
  await page.route(url => url.origin === origin && url.pathname === "/api/admin/me", route =>
    route.fulfill({ json: { actor: "fixture", roles: role ? [{ key: role }] : null } }));
  await isolatedPage(page, baseURL);
  const identity = page.getByTestId("admin-identity");
  await expect(identity).toContainText("관리자");

  role = null;
  await page.reload();
  const notice = page.getByTestId("admin-roles-notice");
  await expect(notice).toBeVisible();
  await expect(identity).toContainText("권한 확인 불가");
  await expect(identity).not.toContainText("관리자");

  role = "viewer";
  await notice.getByRole("button", { name: "다시 시도" }).press("Enter");
  await expect(identity).toContainText("조회자");
  await expect(identity).not.toContainText("관리자");
  await expect(notice).toHaveCount(0);
  await expect(page.locator("main")).toBeFocused();
});
