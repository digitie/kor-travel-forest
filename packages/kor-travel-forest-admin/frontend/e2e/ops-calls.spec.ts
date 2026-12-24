import { expectCallTimeline, expectInboundCall } from "@kor-travel/ui/ops-browser-test";
import { expect, test, type Page } from "@playwright/test";
import { LOOPBACK_HOSTS, shared } from "../playwright.shared";
import { signIn } from "./signed-in";

const origin = new URL(shared.use.baseURL);
if (!LOOPBACK_HOSTS.includes(origin.hostname)) throw new Error("격리 시험은 loopback에서만 실행합니다.");
const at = "2026-12-14T00:30:00Z";
const id = "12e45678-1234-4234-9234-123456789012";
const trace = "22e45678-1234-4234-9234-123456789012";
const meta = { request_id: trace, duration_ms: 1, generated_at: at };
const target = "long-" + "a".repeat(95) + ".example";
const path = "/v1/" + "route".repeat(32);
const inbound = { request_log_id: "r_1", request_id: id, at, method: "GET", route: path + "?q=hidden-query",
  status: 200, duration_ms: 34, actor: "hidden-actor", client: "hidden-client", bytes_out: 54321 };
const call = { call_id: "c_1", method: "GET", target, started_at: at, ended_at: at, request_id: id, run_id: trace,
  duration_ms: 34, status: 200, url: "https://hidden-url.example", operation: path + "#hidden-fragment" };
const aggregate = { window_from: "2026-12-13T00:30:00Z", window_to: at,
  items: [{ target, calls: 10, errors: 1, p95_ms: 120, last_call_at: at }] };

async function setup(page: Page, capabilities = ["calls", "logs", "dagster"]) {
  const reads: URL[] = [];
  await signIn(page, origin.origin);
  await page.route("**/api/ops/**", route => {
    const url = new URL(route.request().url());
    const name = url.pathname.slice("/api/ops/".length);
    if (name === "capabilities") return route.fulfill({ json: { data: { capabilities, topics: [] }, meta } });
    reads.push(url);
    if (name === "calls/outbound") return route.fulfill({ json: { data: aggregate,
      meta: { ...meta, sources: [{ name: "ops_call_log", checked_at: at, status: "stale", reason: "CALL_TARGETS_TRUNCATED" }] },
    } });
    if (name === "calls/c_1") return route.fulfill({ json: {
      data: { ...call, raw_responses: [{ id: 4, source: "provider", received_at: at,
        parse_status: "received", endpoint: "https://hidden-receipt.example" }] }, meta,
    } });
    if (name === "timeline/" + id) return route.fulfill({ json: { data: { request_id: id,
      items: [{ app: "forest", kind: "request", at, ref: id, summary: "요청 추적 결과" }] }, meta } });
    if (name !== "calls/inbound" && name !== "calls/outbound/list") return route.abort();
    const next = url.searchParams.has("cursor");
    const items = name === "calls/inbound" ? [{ ...inbound, request_id: next ? trace : id }] : [call];
    return route.fulfill({ json: { data: { items },
      meta: { ...meta, page: { page_size: Number(url.searchParams.get("page_size")), next_cursor: next ? null : "next+/=" } } } });
  });
  return reads;
}

async function fits(page: Page) {
  await expect.poll(() => page.evaluate(() => [document.documentElement,
    ...document.querySelectorAll<HTMLElement>('main [data-slot="ops-call-explorer"], main [data-slot="table-container"], main td, [role="dialog"]')]
    .filter(element => element.clientWidth && element.scrollWidth > element.clientWidth + 1)
    .map(element => [element.tagName, element.dataset.slot, element.clientWidth, element.scrollWidth]))).toEqual([]);
}

for (const width of [320, 390, 414, 768, 1100, 1440]) {
  test("호출 집계·대상 필터·요청 표본과 가린 JSON " + width + "px", async ({ page }) => {
    await page.setViewportSize({ width, height: 850 });
    const reads = await setup(page);
    await page.goto("/ops?view=calls");
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - API 호출" })).toBeVisible();
    await expect(page.getByText(/저장된 표본/)).toBeVisible();
    const explorer = page.getByRole("region", { name: "API 호출", exact: true });
    const choose = explorer.getByRole("button", { name: target });
    await expect(choose).toBeVisible();
    await expect(explorer.getByRole("note")).toContainText("불완전");
    expect([...new Set(reads.map(url => url.pathname))]).toEqual(["/api/ops/calls/outbound"]);
    await expect(explorer.locator("td time")).toHaveAttribute("datetime", "2026-12-14T00:30:00.000Z");
    const compact = (await explorer.boundingBox())!.width <= 879;
    const layout = await explorer.locator("tbody tr").evaluate(row => getComputedStyle(row).display);
    expect(layout).toBe(compact ? "grid" : "table-row");
    await fits(page);
    await choose.click();
    const detail = explorer.getByRole("link", { name: "호출 c_1 상세" });
    await expect(detail).toHaveAttribute("href", "/ops?view=call&id=c_1");
    expect(reads.at(-1)?.searchParams.get("target")).toBe(target);
    await fits(page);
    // 줄의 단추와 링크는 높이가 같다. 좁은 화면에서는 마우스를 써도 손가락으로 누를 크기다.
    const heights = async (selector: string) => Promise.all(
      (await explorer.locator(selector).filter({ visible: true }).all()).map(async item => (await item.boundingBox())!.height));
    const row = await heights("tbody tr:first-child td:last-child :is(a, button)");
    expect(row).toHaveLength(2);
    expect(Math.abs(row[0] - row[1])).toBeLessThanOrEqual(1);
    if (width < 768) {
      const small = await heights('[data-slot="button"][data-size="sm"]:not([data-variant="link"])');
      expect(small.length).toBeGreaterThan(0);
      expect(Math.min(...row, ...small)).toBeGreaterThanOrEqual(44);
    }
    await explorer.getByRole("button", { name: "호출 c_1 JSON 보기" }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText("c_1");
    await expect(dialog).not.toContainText("hidden-");
    await fits(page);
    await page.keyboard.press("Escape");
    await explorer.getByRole("button", { name: "대상 필터 해제" }).click();
    await expect.poll(() => reads.at(-1)?.searchParams.has("target")).toBe(false);
    await explorer.getByRole("tab", { name: "인바운드 요청" }).click();
    const href = "/ops?view=request&id=" + id;
    const request = await expectInboundCall(page, {
      requestId: id, href, expected: "r_1", forbidden: /hidden-|bytes_out/,
    });
    await fits(page);
    await explorer.getByRole("button", { name: "다음", exact: true }).click();
    await expect(explorer.getByRole("link", { name: trace })).toBeVisible();
    expect(Object.fromEntries(reads.at(-1)!.searchParams)).toEqual({ page_size: "50", cursor: "next+/=" });
    await explorer.getByRole("button", { name: "처음" }).click();
    await expectCallTimeline(page, request, href, "요청 추적 결과");
  });
}

test.describe("넓은 터치 화면", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: { width: 1024, height: 768 } });

  test("호출 표의 단추와 링크가 44px 이상이다", async ({ page }) => {
    await setup(page);
    await page.goto("/ops?view=calls");
    const explorer = page.getByRole("region", { name: "API 호출", exact: true });
    await explorer.getByRole("button", { name: target }).click();
    await expect(explorer.getByRole("link", { name: "호출 c_1 상세" })).toBeVisible();
    expect(await page.evaluate(() => matchMedia("(pointer: coarse) and (min-width: 768px)").matches)).toBe(true);
    const controls = await explorer.locator("tbody tr:first-child td:last-child :is(a, button)").all();
    expect(controls).toHaveLength(2);
    for (const control of controls) expect((await control.boundingBox())!.height).toBeGreaterThanOrEqual(44);
    // 상자가 아니라 글자의 세로 가운데를 견준다.
    const [first, second] = await Promise.all(controls.map(control => control.evaluate(element => {
      const range = document.createRange();
      range.selectNodeContents(element);
      const box = range.getBoundingClientRect();
      return box.top + box.height / 2;
    })));
    expect(Math.abs(first - second)).toBeLessThanOrEqual(1);
    await fits(page);
  });
});

test("호출 상세와 원천 응답 JSON에 주소와 미허용 열을 전달하지 않는다", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 850 });
  await setup(page);
  await page.goto("/ops?view=call&id=c_1");
  await expect(page.getByText("호출 상세", { exact: true })).toBeVisible();
  await fits(page);
  for (const name of ["호출 c_1 JSON 보기", "JSON 보기"]) {
    await page.getByRole("button", { name, exact: true }).click();
    const dialog = page.getByRole("dialog");
    await expect(dialog).toContainText(name === "JSON 보기" ? "received" : "c_1");
    await expect(dialog).not.toContainText(/hidden-|raw_responses|endpoint/);
    await page.keyboard.press("Escape");
  }
});

test("로그 권한 없이 개별 호출과 상세·요청 추적을 열 수 없다", async ({ page }) => {
  const reads = await setup(page, ["calls"]);
  await page.goto("/ops?view=calls");
  await expect(page.getByText(target)).toBeVisible();
  await expect(page.getByRole("tab", { name: "아웃바운드 호출" })).toHaveCount(0);
  // 요청 목록도 서버에서 로그 권한을 검사한다. 집계만 허용된 세션은 목록을 요청하지 않는다.
  await expect(page.getByRole("tab", { name: "인바운드 요청" })).toHaveCount(0);
  await expect(page.getByText(id)).toHaveCount(0);
  await expect(page.getByRole("link", { name: id })).toHaveCount(0);
  await page.goto("/ops?view=call&id=c_1");
  await expect(page.getByText("이 운영 화면을 사용할 수 없습니다.")).toBeVisible();
  expect(reads.map(url => url.pathname)).toEqual(["/api/ops/calls/outbound"]);
});

test("첫 조회 실패는 빈 상태와 구별하고 재시도한다", async ({ page }) => {
  await setup(page);
  let fail = true;
  await page.route("**/api/ops/calls/**", route => fail
    ? route.fulfill({ status: 503, json: { code: "OPS_UNAVAILABLE" } })
    : route.fulfill({ json: { data: { ...aggregate, items: [] }, meta: { ...meta, page: { page_size: 50 } } } }));
  await page.goto("/ops?view=calls");
  for (const [tab, empty] of [["상위 API별", "집계할 아웃바운드 호출이 없습니다."],
    ["인바운드 요청", "기록된 인바운드 요청이 없습니다."], ["아웃바운드 호출", "조건에 맞는 호출이 없습니다."]]) {
    fail = true;
    await page.getByRole("tab", { name: tab }).click();
    const panel = page.getByRole("tabpanel", { name: tab });
    await expect(panel.getByRole("alert")).toContainText("불러오지 못했습니다.");
    await expect(panel.getByText(empty)).not.toBeVisible();
    if (tab === "아웃바운드 호출") {
      await expect(panel.locator('[data-slot="ops-outbound-call-table"]')).toHaveCount(0);
    }
    fail = false;
    await panel.getByRole("button", { name: "다시 시도" }).click();
    await expect(panel.getByText(empty)).toBeVisible();
    await expect(panel.getByRole("alert")).toHaveCount(0);
  }
});

test("호출 기능이 없으면 목록과 상세에 직접 접근해도 원천을 읽지 않는다", async ({ page }) => {
  const reads = await setup(page, ["logs"]);
  for (const view of ["calls", "call&id=c_1"]) {
    await page.goto("/ops?view=" + view);
    await expect(page.getByText("이 운영 화면을 사용할 수 없습니다.")).toBeVisible();
  }
  expect(reads).toEqual([]);
});

test("복귀 시 로그 권한이 사라지면 열어 둔 호출 JSON과 탭을 폐기한다", async ({ page }) => {
  const capabilities = ["calls", "logs"];
  await setup(page, capabilities);
  await page.goto("/ops?view=calls");
  await page.getByRole("button", { name: target }).click();
  await page.getByRole("button", { name: "호출 c_1 JSON 보기" }).click();
  await expect(page.getByRole("dialog")).toContainText("c_1");
  capabilities.pop();
  await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })));
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText(target)).toBeVisible();
  await expect(page.getByRole("tab", { name: "아웃바운드 호출" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: target })).toHaveCount(0);
});
