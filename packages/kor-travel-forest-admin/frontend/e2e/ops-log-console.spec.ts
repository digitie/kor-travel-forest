import { expect, test, type Page } from "@playwright/test";
import { captureLogSearchPosition, expectLogControls, expectMobileLogDetail } from "@kor-travel/ui/ops-browser-test";
import { LOOPBACK_HOSTS, shared } from "../playwright.shared";

const origin = new URL(shared.use.baseURL);
if (!LOOPBACK_HOSTS.includes(origin.hostname)) throw new Error("격리 시험은 loopback에서만 실행합니다.");
const id = "12e45678-1234-4234-9234-123456789012";
const trace = "22e45678-1234-4234-9234-123456789012";
const at = "2026-12-14T00:30:00.000Z";
const meta = { request_id: trace, duration_ms: 2, generated_at: at };
const long = "X".repeat(256);
const row = { source: "request", app: "forest", log_id: "r_test", request_id: id,
  at, level: "ERROR", message: "요청 지연 " + long };

async function fixtures(page: Page, allowed = true) {
  const calls: string[] = [];
  await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "isolated-e2e",
    url: origin.origin, httpOnly: true, sameSite: "Strict" }]);
  await page.route("**/api/ops/**", route => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/ops/capabilities") {
      return route.fulfill({ json: { data: { capabilities: allowed ? ["logs"] : ["overview"], topics: [] }, meta } });
    }
    calls.push(url.pathname + url.search);
    if (url.pathname === "/api/ops/logs/console") {
      const next = url.searchParams.get("cursor") === "p2";
      const items = next ? [{ ...row, source: "system", log_id: "l_test", message: "요청 없는 행", request_id: null }] : [row];
      return route.fulfill({ json: { data: { items, first_cursor: "p1" },
        meta: { ...meta, page: { page_size: 9, next_cursor: next ? null : "p2" } } } });
    }
    if (url.pathname === "/api/ops/timeline/" + id) {
      return route.fulfill({ json: { data: { request_id: id, items: [
        { app: "forest", at, kind: "request", ref: id, summary: "GET /test/" + long },
      ] }, meta: { ...meta, sources: [{ name: "forest", status: "ok", checked_at: at }] } } });
    }
    return route.abort();
  });
  return calls;
}

async function fits(page: Page) {
  await expect.poll(() => page.evaluate(() => [document.documentElement,
    ...document.querySelectorAll<HTMLElement>('[data-slot="ops-log-console"],dialog[open]')]
    .every(element => element.scrollWidth <= element.clientWidth + 1))).toBe(true);
}

for (const width of [320, 390, 414, 768, 1099, 1100, 1440]) {
  test("저장 로그 조회와 선택 복귀 " + width + "px", async ({ page }) => {
    await page.setViewportSize({ width, height: 844 });
    const calls = await fixtures(page);
    await page.goto("/ops?view=logs");
    await expect(page.getByRole("heading", { level: 1, name: "교통 - 로그·요청 타임라인" })).toBeVisible();
    await expect(page.getByRole("heading", { level: 2, name: "로그·요청 타임라인" })).toBeVisible();
    const trigger = page.getByRole("button", { name: /요청 지연/ });
    await expect(trigger).toBeVisible();
    await expectLogControls(page);
    const sources = page.getByRole("group", { name: "로그 원천" }).getByRole("button");
    await expect(sources).toHaveCount(5);
    const targets = await sources.evaluateAll((buttons) =>
      buttons.map((button) => {
        const { width, height } = button.getBoundingClientRect();
        return Math.min(width, height);
      }),
    );
    expect(Math.min(...targets)).toBeGreaterThanOrEqual(44);
    const searchBox = page.getByRole("textbox", { name: "로그 검색" });
    await expect(searchBox).toBeVisible();
    expect(await searchBox.evaluate((input) => input.getBoundingClientRect().height)).toBeGreaterThanOrEqual(36);
    const params = new URL(calls[0], origin).searchParams;
    expect(Object.fromEntries(params)).toEqual({ source: "all", minutes: "60", page_size: "9" });
    await fits(page);
    const sheet = page.getByRole("dialog", { name: "선택 로그 상세" });
    if (width <= 1099) {
      expect(calls.filter(url => url.includes("/timeline/"))).toHaveLength(0);
      for (const close of ["escape", "button", "back"]) {
        await trigger.press("Enter");
        await expectMobileLogDetail(page);
        await expect(sheet.getByText("선택한 로그")).toBeVisible();
        await expect(sheet.getByText(id, { exact: true }).first()).toBeVisible();
        await fits(page);
        await sheet.getByRole("button", { name: "로그 상세", exact: true }).click();
        await expect(sheet.getByRole("heading", { name: /요청 지연/ })).toBeVisible();
        await fits(page);
        if (close === "escape") await page.keyboard.press("Escape");
        else if (close === "button") await sheet.getByRole("button", { name: "상세 닫기" }).click();
        else await page.goBack();
        await expect(sheet).toHaveCount(0);
        await expect(trigger).toBeFocused();
        await expect(page).toHaveURL(/\/ops\?view=logs$/);
      }
    } else {
      await expect(sheet).toHaveCount(0);
      await expect(page.getByRole("region", { name: "선택 로그" }).getByText("선택한 로그")).toBeVisible();
    }
    const count = calls.filter(path => path.includes("/timeline/")).length;
    await page.getByRole("button", { name: "다음 페이지" }).click();
    const second = page.getByRole("button", { name: /요청 없는 행/ });
    await second.press("Enter");
    await expect(page.getByRole("heading", { name: "요청 없는 행" })).toBeVisible();
    expect(calls.filter(path => path.includes("/timeline/"))).toHaveLength(count);
    if (width <= 1099) await page.keyboard.press("Escape");
    await page.getByRole("button", { name: "이전 페이지" }).click();
    await expect(trigger).toBeVisible();
    expect(calls.some(path => path.includes("cursor=p1"))).toBe(true);
  });
}

test("로그 권한 없는 직접 링크는 목록·타임라인·실시간을 요청하지 않는다", async ({ page }) => {
  const calls = await fixtures(page, false);
  await page.goto("/ops?view=logs&id=" + id);
  await expect(page.getByText("이 운영 화면을 사용할 수 없습니다.")).toBeVisible();
  expect(calls).toEqual([]);
});

test("검색·기간·수준·원천을 바꾸면 커서가 초기화되고 부분 조회와 실패를 구별한다", async ({ page }) => {
  await fixtures(page);
  const term = "교통 & IC 50%_+";
  const queries: URLSearchParams[] = [];
  let fail = false;
  await page.route("**/api/ops/logs/console?**", route => {
    const query = new URL(route.request().url()).searchParams;
    queries.push(query);
    if (fail) return route.fulfill({ status: 503, json: { code: "OPS_UNAVAILABLE" } });
    const partial = query.has("q");
    return route.fulfill({ json: {
      data: { first_cursor: "first", items: partial ? [] : [{ ...row, source: "run", request_id: null, run_id: id,
        message: "실행 기록", detail: { password: "fixture-hidden-value", state: "completed" } }] },
      meta: { ...meta, page: { page_size: 9, next_cursor: query.has("cursor") || partial ? null : "next" },
        sources: partial ? [{ name: "forest", status: "stale", checked_at: at }] : [] },
    } });
  });
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ops?view=logs");
  const consoleView = page.getByRole("region", { name: "로그·요청 타임라인" });
  await expect(consoleView.locator("pre")).toContainText("실행 기록");
  await expect(consoleView.locator("pre")).not.toContainText("completed");
  await expect(consoleView).not.toContainText("fixture-hidden-value");
  await consoleView.getByRole("button", { name: "다음 페이지" }).click();
  await expect(consoleView.getByRole("button", { name: "이전 페이지" })).toBeEnabled();
  await consoleView.getByRole("button", { name: "실행", exact: true }).click();
  await consoleView.getByLabel("조회 기간").selectOption("15");
  await consoleView.getByLabel("최소 로그 수준").selectOption("ERROR");
  const search = consoleView.getByRole("textbox", { name: "로그 검색" });
  await search.fill(term);
  await expect(consoleView.getByText(/현재 받은 기록에서 일치/)).toBeVisible();
  expect(Object.fromEntries(queries.at(-1)!)).toEqual({
    source: "run", minutes: "15", min_level: "ERROR", page_size: "9", q: term,
  });
  await expect(consoleView.getByRole("button", { name: "이전 페이지" })).toBeDisabled();
  fail = true;
  await consoleView.getByRole("button", { name: "로그 새로고침" }).click();
  await expect(consoleView.getByRole("alert")).toContainText("로그를 불러오지 못했습니다");
  fail = false;
  await consoleView.getByRole("button", { name: "다시 조회" }).click();
  await expect(consoleView.getByText(/현재 받은 기록에서 일치/)).toBeVisible();
  await search.fill(id);
  await search.press("Enter");
  await expect(consoleView.getByText("요청 흐름", { exact: true })).toBeVisible();
  await expect(consoleView.getByText(id, { exact: true }).first()).toBeVisible();
});

test("모바일에서 요청 ID 검색 시 잘림과 HTTP 결측을 알린다", async ({ page }) => {
  const calls = await fixtures(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/ops/timeline/" + id, route => route.fulfill({ json: {
    data: { request_id: id, items: [{ app: "forest", at, kind: "log", ref: "l_test", summary: "기록 시작" }] },
    meta: { ...meta, sources: [{ name: "forest", checked_at: at, status: "stale", reason: "TIMELINE_TRUNCATED" }] },
  } }));
  await page.goto("/ops?view=logs");
  const search = page.getByRole("textbox", { name: "로그 검색" });
  await search.fill(id);
  await search.press("Enter");
  const sheet = page.getByRole("dialog", { name: "선택 로그 상세" });
  await expect(sheet.getByText(id, { exact: true })).toBeVisible();
  await expect(sheet.getByText(/이후 이벤트는 생략했습니다/)).toBeVisible();
  await expect(sheet.getByText("응답 시간", { exact: false })).toHaveText("응답 시간—");
  await expect.poll(() => calls.some(path => new URL(path, origin).searchParams.get("q") === id)).toBe(true);
  await page.keyboard.press("Escape");
  await expect(page.getByRole("textbox", { name: "로그 검색" })).toHaveValue(id);
});

test("직접 링크의 요청 ID를 검증하고 확정된 HTTP 요약만 표시한다", async ({ page }) => {
  const calls = await fixtures(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ops?view=logs&id=invalid");
  await expect(page.getByText("요청 ID 형식을 확인해 주세요.")).toBeVisible();
  expect(calls).toEqual([]);
  await page.route("**/api/ops/timeline/" + id, route => route.fulfill({ json: {
    data: { request_id: id, items: [{ app: "forest", at, kind: "request", ref: id, summary: "조회 완료" }],
      http: { method: "GET", route: "/test/route", status: 200, duration_ms: 123 } },
    meta: { ...meta, sources: [{ name: "forest", checked_at: at, status: "ok" }] },
  } }));
  await page.goto("/ops?view=logs&id=" + id);
  const panel = page.getByRole("region", { name: "선택 로그" });
  await expect(panel.getByText("/test/route")).toBeVisible();
  await expect(panel.getByText("123 ms")).toBeVisible();
  await expect(panel.getByText(id, { exact: true }).first()).toBeVisible();
  await expect(page.getByRole("textbox", { name: "로그 검색" })).toHaveValue(id);
});

test("복원된 로그 화면은 다시 권한을 확인하고 거절되면 이전 상세를 버린다", async ({ page }) => {
  const calls = await fixtures(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ops?view=logs");
  await expect(page.getByText("선택한 로그", { exact: true })).toBeVisible();
  const before = calls.length;
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: {
    data: { capabilities: ["overview"], topics: [] }, meta,
  } }));
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })));
  await expect(page.getByText("이 운영 화면을 사용할 수 없습니다.")).toBeVisible();
  await expect(page.getByText("선택한 로그", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "로그·요청 타임라인" })).toHaveCount(0);
  expect(calls).toHaveLength(before);
});

test("다른 탭의 로그아웃은 즉시 상세를 비우고 재인증 전까지 이전 검색을 복원하지 않는다", async ({ page, context }) => {
  const calls = await fixtures(page);
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/ops?view=logs");
  const search = page.getByRole("textbox", { name: "로그 검색" });
  await search.fill("이전 사용자");
  await expect.poll(() => calls.some(path => new URL(path, origin).searchParams.get("q") === "이전 사용자")).toBe(true);
  await expect(page.getByText("선택한 로그", { exact: true })).toBeVisible();
  const other = await context.newPage();
  await other.setViewportSize({ width: 1440, height: 900 });
  await fixtures(other);
  await other.route("**/api/auth/logout", route => route.fulfill({ contentType: "text/html", body: "signed out" }));
  await other.goto("/ops?view=request");
  await other.getByRole("button", { name: "로그아웃" }).click();
  await expect(other.getByText("signed out")).toBeVisible();
  await expect(page.getByText(/세션 또는 권한을 확인할 수 없습니다/)).toBeAttached();
  await expect(page.getByText("선택한 로그", { exact: true })).toHaveCount(0);
  await expect(search).toHaveCount(0);
  const previous = calls.length;
  let release!: () => void;
  const pending = new Promise<void>(resolve => { release = resolve; });
  await page.route("**/api/ops/capabilities", async route => {
    await pending;
    await route.fulfill({ status: 401, json: { code: "SESSION_REQUIRED" } });
  });
  const checking = page.waitForRequest("**/api/ops/capabilities");
  await page.bringToFront();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await checking;
  const loading = page.locator('[data-slot="forest-ops-loading"][aria-busy="true"]');
  await expect(loading).toBeVisible();
  await expect(loading).toHaveText("불러오는 중…");
  await expect(page.getByText("선택한 로그", { exact: true })).toHaveCount(0);
  await expect(search).toHaveCount(0);
  expect(calls).toHaveLength(previous);
  const denied = page.waitForResponse("**/api/ops/capabilities");
  release();
  expect((await denied).status()).toBe(401);
  await expect(page.getByText("세션 또는 권한을 확인할 수 없습니다.")).toBeVisible();
  await expect(page.getByText("선택한 로그", { exact: true })).toHaveCount(0);
  await expect(search).toHaveCount(0);
  expect(calls).toHaveLength(previous);
  await page.unroute("**/api/ops/capabilities");
  await page.getByRole("button", { name: "세션 다시 확인", exact: true }).click();
  await expect(search).toHaveValue("");
  await expect.poll(() => calls.slice(previous).some(path => path.includes("logs/console"))).toBe(true);
  expect(calls.slice(previous).some(path => new URL(path, origin).searchParams.has("q"))).toBe(false);
});

test.describe("모바일 로그 검색", () => {
  test.use({ hasTouch: true, viewport: { width: 390, height: 850 } });

  test("스크롤한 검색 입력 위치는 조회 중·상한 안내·초기화 뒤에도 유지된다", async ({ page }) => {
    await fixtures(page);
    let release!: () => void;
    const gate = new Promise<void>(resolve => { release = resolve; });
    const items = Array.from({ length: 9 }, (_, index) => ({
      ...row, log_id: "r_" + index, message: "스크롤 검사 " + index, request_id: null,
    }));
    await page.route("**/api/ops/logs/console?**", async route => {
      const searching = new URL(route.request().url()).searchParams.has("q");
      if (searching) await gate;
      await route.fulfill({ json: {
        data: { first_cursor: "first", items: searching ? [] : items },
        meta: { ...meta, page: { page_size: 9 }, sources: searching
          ? [{ name: "forest", checked_at: at, status: "stale", reason: "LOG_SEARCH_TRUNCATED" }] : [] },
      } });
    });
    await page.goto("/ops?view=logs");
    const rows = page.getByRole("button", { name: /스크롤 검사/ });
    await expect(rows).toHaveCount(9);
    await page.evaluate(() => document.fonts.ready);
    const stable = await captureLogSearchPosition(page, 100);
    const search = page.getByRole("textbox", { name: "로그 검색" });
    const pending = page.waitForRequest(request => new URL(request.url()).searchParams.get("q") === "지연");
    await search.fill("지연");
    await pending;
    try {
      await expect(rows).toHaveCount(0);
      await stable();
    } finally {
      release();
    }
    await expect(page.getByText(/검색 후보 1만 건/)).toBeVisible();
    await expect(page.getByText("조건에 맞는 기록이 없습니다.")).toHaveCount(0);
    await stable();
    await page.getByRole("button", { name: "필터 초기화" }).tap();
    await expect(rows).toHaveCount(9);
    await expect(search).toHaveValue("");
    await stable();
  });
});

test("타임라인 권한이 회수되면 저장 로그와 상세가 함께 사라진다", async ({ page }) => {
  await fixtures(page);
  await page.setViewportSize({ width: 390, height: 850 });
  await page.route("**/api/ops/timeline/**", route => route.fulfill({ status: 403, json: { code: "LOG_SCOPE_REQUIRED" } }));
  await page.goto("/ops?view=logs");
  await page.getByRole("button", { name: /요청 지연/ }).click();
  await expect(page.getByText(/세션 또는 권한을 확인할 수 없습니다/)).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /요청 지연/ })).toHaveCount(0);
});
