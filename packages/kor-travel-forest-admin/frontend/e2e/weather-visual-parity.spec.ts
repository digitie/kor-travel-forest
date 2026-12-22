import { expect, test, type Locator, type Page } from "@playwright/test";

const widths = [320, 375, 414, 768, 1440];
const paths = ["/map", "/collections"] as const;
const stamp = "2026-09-28T03:00:00Z";
const dagster = { data: { recent_runs: [{
  run_id: "f74553e4-b136-46f6-a731-42fad6543dfa", job_key: "kor-travel-forest:visual_parity", status: "SUCCESS",
  started_at: stamp, ended_at: stamp,
}], active_runs: [], schedules: [], active_limit_reached: false }, meta: {} };

async function loginWithFixtures(page: Page, pathname: string) {
  const unexpected: string[] = [];
  // 로그인 전에 차단하여 초기 화면·prefetch도 제공자에 도달하지 않는다.
  await page.route("**/*", async (route) => {
    const url = new URL(route.request().url());
    const origin = new URL(page.url()).origin;
    if (origin !== "null" && url.origin !== origin && /^https?:$/.test(url.protocol)) return route.abort();
    if (url.pathname === "/api/ops/capabilities") return route.fulfill({ json: {
      data: { capabilities: ["overview", "dagster"], topics: [], actions: [] },
    } });
    if (url.pathname === "/api/ops/dagster/diagnostics") return route.fulfill({ json: dagster });
    // rail 하단 계정·권한(AdminIdentity) — 공용 역할 라벨 모양.
    if (url.pathname === "/api/admin/me") return route.fulfill({ json: { actor: "admin", roles: [{ key: "admin", label: "관리자" }] } });
    if (url.pathname === "/api/forest/forest/providers") return route.fulfill({ json: {
      items: [], generated_at: stamp, ferry_window_start: "2026-09-28", ferry_window_end: "2026-10-08",
      ferry_expected_snapshots: 0, ferry_stored_snapshots: 0,
    } });
    if (url.pathname === "/api/forest/forest/features/places") {
      return route.fulfill({ json: { items: [], total: 0, truncated: false } });
    }
    if (url.pathname.startsWith("/api/") && !url.pathname.startsWith("/api/auth/")) {
      unexpected.push(url.pathname);
      return route.abort();
    }
    return route.continue();
  });
  await page.goto(`/login?next=${encodeURIComponent(pathname)}`);
  await page.getByLabel("아이디").fill(process.env.E2E_FOREST_UI_USER ?? "admin");
  await page.getByLabel("비밀번호").fill(process.env.E2E_FOREST_UI_PASSWORD!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`${pathname}$`));
  await expect(page.locator('[data-slot="admin-shell-header"] h1')).toBeVisible();
  if (pathname === "/map") {
    await expect(page.locator(".map-workbench")).toBeVisible();
    // 좁은 화면의 map 공용 작업면은 필터를 "지도 필터" 버튼 뒤에 접어 둔다.
    const filterToggle = page.getByRole("button", { name: "지도 필터" });
    await expect(page.locator('[data-slot="admin-shell-rail"] a[href="/ops"]')).toHaveCount(1);
    if (await filterToggle.isVisible()) await filterToggle.click();
    await expect(page.getByLabel("장소 검색")).toBeVisible();
    await expect(page.locator(".map-workbench")).not.toContainText("조회 중");
  } else {
    await expect(page.getByRole("region", { name: "최근 실행", exact: true })).toContainText("visual_parity");
  }
  await page.evaluate(() => document.fonts.ready);
  return unexpected;
}

async function rectangle(locator: Locator) {
  await expect(locator).toBeVisible();
  const box = await locator.boundingBox();
  expect(box).not.toBeNull();
  return box!;
}

async function expectColor(locator: Locator, property: "backgroundColor" | "color", expected: string) {
  const colors = await locator.evaluate((node, args) => {
    // Tailwind의 lab 변환과 브라우저의 oklch 직렬화는 동일 색상을 다르게 표현한다.
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 1;
    const context = canvas.getContext("2d")!;
    const rgba = (color: string) => {
      context.clearRect(0, 0, 1, 1);
      context.fillStyle = color;
      context.fillRect(0, 0, 1, 1);
      return Array.from(context.getImageData(0, 0, 1, 1).data);
    };
    return { actual: rgba(getComputedStyle(node)[args.property]), expected: rgba(args.expected) };
  }, { property, expected });
  for (let channel = 0; channel < 4; channel++) {
    expect(Math.abs(colors.actual[channel] - colors.expected[channel]), `${property} RGBA 채널 ${channel}`).toBeLessThanOrEqual(1);
  }
}

test.beforeEach(() => {
  test.skip(!process.env.E2E_FOREST_UI_PASSWORD, "E2E_FOREST_UI_PASSWORD가 필요합니다.");
});

// 셸은 공통 AdminShell(lg 이상 16rem 세로 레일, 미만은 "메뉴 열기" drawer)이다. Weather 카드형 헤더 검사는 셸 교체로 대체됐다.
/** 1024px 미만은 주요 메뉴·로그아웃이 drawer 안에 있다. 열린 drawer(또는 넓은 화면의 페이지)를 돌려준다. */
async function openShellMenu(page: Page, width: number) {
  if (width >= 1024) return page.locator("body");
  await page.getByRole("button", { name: "메뉴 열기", exact: true }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer).toBeVisible();
  return drawer;
}
for (const width of widths) {
  for (const pathname of paths) {
    test(`map 셸 레일·헤더·본문 패리티 ${pathname} ${width}px`, async ({ page }, testInfo) => {
      await page.setViewportSize({ width, height: 1000 });
      const unexpected = await loginWithFixtures(page, pathname);
      const main = page.locator("main#main-content");
      const rail = page.locator('[data-slot="admin-shell-rail"]');
      const header = page.locator('[data-slot="admin-shell-header"]');

      await expect(header.locator("h1")).toBeVisible();
      await expectColor(page.locator("body"), "backgroundColor", "oklch(97.8% .003 250)");

      const mainBox = await rectangle(main);
      const headerBox = await rectangle(header);
      const content = await rectangle(pathname === "/map" ? page.locator(".map-workbench") : page.getByRole("region", { name: "최근 실행", exact: true }));
      expect(content.y).toBeGreaterThanOrEqual(headerBox.y + headerBox.height - 1);
      expect(content.x).toBeGreaterThanOrEqual(mainBox.x);
      expect(content.x + content.width).toBeLessThanOrEqual(mainBox.x + mainBox.width + 1);

      if (width >= 1024) {
        // 공용 brand rail(AdminShell railTone="brand", common AC-7): 배경은 브랜드 hue에서 만든 어두운 면(`--_kt-rail-bg`)이다.
        const railBg = await rail.evaluate(node => getComputedStyle(node).getPropertyValue("--_kt-rail-bg").trim());
        expect(railBg).not.toBe("");
        await expectColor(rail, "backgroundColor", railBg);
        const [r, g, b] = await rail.evaluate(node => {
          const canvas = document.createElement("canvas"); canvas.width = canvas.height = 1;
          const context = canvas.getContext("2d")!; context.fillStyle = getComputedStyle(node).backgroundColor; context.fillRect(0, 0, 1, 1);
          return Array.from(context.getImageData(0, 0, 1, 1).data);
        });
        expect(Math.max(r, g, b), "brand rail은 어두운 면이다").toBeLessThan(110);
        const railBox = await rectangle(rail);
        expect(railBox.width).toBeCloseTo(256, 0);
        expect(mainBox.x).toBeCloseTo(railBox.x + railBox.width, 0);
      } else {
        // 좁은 화면은 본문이 화면 너비 전체를 쓰고 메뉴는 drawer로 연다.
        expect(mainBox.x).toBeLessThanOrEqual(1);
      }
      const shell = await openShellMenu(page, width);
      const nav = shell.getByRole("navigation", { name: "주요 메뉴" });
      const logout = shell.getByRole("button", { name: "로그아웃", exact: true });
      await expect(nav.locator('[aria-current="page"]')).toHaveCount(1);
      await expect(nav.locator('[aria-current="page"]')).toHaveAttribute("href", pathname === "/collections" ? "/ops/x/collections" : pathname);
      if (width < 1024) {
        await nav.locator("a").last().focus();
        await expect(nav.locator("a").last()).toBeFocused();
      }

      await expect(logout).toBeVisible();
      await logout.focus();
      await expect(logout).toBeFocused();
      await expect(logout).toBeInViewport();
      // 서랍 열림 애니메이션 이후의 실제 누름 영역을 측정한다.
      await logout.click({ trial: true });
      const logoutBox = await rectangle(logout);
      expect(logoutBox.x).toBeGreaterThanOrEqual(0);
      expect(logoutBox.x + logoutBox.width).toBeLessThanOrEqual(width);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(1);
      expect(unexpected).toEqual([]);
      await page.mouse.move(0, 0);
      await page.evaluate(() => { (document.activeElement as HTMLElement | null)?.blur(); window.scrollTo(0, 0); });
      const screenshot = await page.screenshot({ path: testInfo.outputPath(`weather-${pathname.replaceAll("/", "-")}-${width}.png`), fullPage: true, animations: "disabled" });
      await testInfo.attach("map 셸 시각 패리티", { body: screenshot, contentType: "image/png" });
    });
  }
}

test.describe("터치 환경", () => {
  test.use({ hasTouch: true });

  // drawer의 로그아웃(components/admin-shell.tsx ButtonLogout)은 h-control-sm(30px)이라 coarse 포인터에서 pointer-coarse:h-11로 키운다.
  test("coarse 포인터의 drawer 로그아웃도 44px 누름 영역을 가진다", async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 1000 });
    await loginWithFixtures(page, "/map");
    const logout = (await openShellMenu(page, 375)).getByRole("button", { name: "로그아웃", exact: true });
    await expect.poll(async () => (await rectangle(logout)).height).toBeGreaterThanOrEqual(44);
  });

  for (const pathname of paths) test(`coarse 포인터의 컨트롤과 로그아웃 ${pathname}`, async ({ page }) => {
    await page.setViewportSize({ width: 375, height: 1000 });
    const unexpected = await loginWithFixtures(page, pathname);
    expect(await page.evaluate(() => matchMedia("(pointer: coarse)").matches)).toBe(true);
    const controls = pathname === "/map"
      ? [page.getByLabel("장소 검색"), page.locator('[data-slot="combobox-chips"]').last(), page.getByRole("tablist", { name: "장소 보기" }).getByRole("tab").first()]
      : [page.getByRole("button", { name: "새로고침", exact: true })];
    for (const control of controls) await expect.poll(async () => (await rectangle(control)).height).toBeGreaterThanOrEqual(44);
    // 375px에서는 로그아웃이 "메뉴 열기" drawer 안에 있다(누름 높이는 위 drawer 로그아웃 검사).
    const logout = (await openShellMenu(page, 375)).getByRole("button", { name: "로그아웃", exact: true });
    await expect(logout).toBeVisible();

    const request = page.waitForRequest((request) => new URL(request.url()).pathname === "/api/auth/logout");
    await logout.click();
    expect((await request).method()).toBe("POST");
    await expect(page).toHaveURL(/\/login/);
    expect(unexpected).toEqual([]);
  });
});
