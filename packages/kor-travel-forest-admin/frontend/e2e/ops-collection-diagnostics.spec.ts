import { expect, test, type Page } from "@playwright/test";

const origin = process.env.E2E_BASE_URL ?? "http://127.0.0.1:12305";
const runId = "6a1f2b3c-4d5e-4f60-8a71-92b3c4d5e6f7";
const partialId = "7b2a3c4d-5e6f-4071-8b82-a3c4d5e6f708";
const base = "/api/ops/dagster";
const at = "2026-12-13T07:00:00+09:00";
const failureRun = { run_id: runId, job_key: "kor-travel-forest:fuel_collection_job", status: "FAILURE", started_at: at, ended_at: at };
const partialRun = {
  ...failureRun, run_id: partialId, job_key: "kor-travel-forest:realtime_collection_job",
  status: "SUCCESS", collection_outcome: "partial", field_completeness: "degraded",
};
const meta = { request_id: runId, duration_ms: 0, generated_at: at };
const diagnostics = { data: { recent_runs: [failureRun, partialRun], active_runs: [], active_limit_reached: false, schedules: [] }, meta };

async function fixtures(page: Page, capabilities = ["dagster"]) {
  await page.context().addCookies([{ name: "kor_travel_forest_admin_session", value: "isolated-e2e", url: origin, httpOnly: true }]);
  await page.route("**/api/forest/forest/providers", route => route.fulfill({ json: {
    items: [], generated_at: at, ferry_window_start: "2026-12-13", ferry_window_end: "2026-12-23",
    ferry_expected_snapshots: 0, ferry_stored_snapshots: 0,
  } }));
  await page.route(`**${base}/diagnostics`, route => route.fulfill({ json: diagnostics }));
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: {
    data: { capabilities, topics: [], actions: ["run.reexecute"] }, meta,
  } }));
}

test("320px에서 전체 운영 메뉴의 확장 링크를 키보드로 전환한다", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await fixtures(page, ["overview", "dagster", "failures", "datasets", "resources", "calls", "logs"]);
  await page.route("**/api/ops/dagster/catalog", route => route.fulfill({ json: { data: { locations: [] }, meta } }));
  await page.goto("/ops?view=request");
  await expect(page.getByRole("heading", { level: 1, name: "교통 - 로그·요청 타임라인" })).toBeVisible();
  const toggle = page.getByRole("button", { name: "메뉴 열기" });
  await toggle.click();
  const nav = page.getByRole("navigation", { name: "주요 메뉴" });
  const current = nav.locator('[aria-current="page"]');
  await expect(current).toHaveText("로그·요청 타임라인");
  await expect(nav.getByRole("link")).toHaveCount(31);
  // 공용 buildAdminMenu 순서: 홈 → 도메인 → 운영 콘솔(수집 파이프라인·모니터링·앱 전용 링크(교통 운영 도구)) → 시스템.
  const texts = await nav.getByRole("link").allTextContents();
  expect(texts.slice(0, 3)).toEqual(["홈", "교통 지도", "전기차 충전소"]);
  await expect(nav.getByRole("link", { name: "전기차 충전소", exact: true })).toHaveAttribute("href", "/ev-stations");
  expect(texts.slice(-14)).toEqual([
    "운영 개요", "Dagster 카탈로그", "실패 알림", "스케줄·센서", "데이터셋 신선도",
    "자원·실시간 지표", "API 호출", "로그·요청 타임라인", "수집 상태", "주소 갱신", "설정", "API 점검", "로그인·관리자 감사", "비밀번호·키",
  ]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await nav.getByRole("link", { name: "Dagster 카탈로그" }).press("Enter");
  await expect(page).toHaveURL(/view=dagster$/);
  await expect(page.getByRole("heading", { level: 1, name: "교통 - Dagster 카탈로그" })).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator("main")).toBeFocused();
  await toggle.click();
  await nav.getByRole("link", { name: "수집 상태", exact: true }).press("Enter");
  await expect(page).toHaveURL(/\/ops\/x\/collections$/);
  await expect(page.getByRole("heading", { level: 1, name: "교통 - 수집 상태" })).toBeVisible();
  await expect(page.getByText("일부 자료 미완료", { exact: true })).toBeVisible();
  await expect(page.locator("main")).toBeFocused();
  await toggle.click();
  await expect(current).toHaveText("수집 상태");
  await expect(nav.getByRole("link", { name: "로그·요청 타임라인" })).toHaveAttribute("href", "/ops?view=logs");
});

test("로그 권한이 없으면 수집 실패 진단을 노출하거나 요청하지 않는다", async ({ page }) => {
  await fixtures(page, ["dagster"]);
  const events: string[] = [];
  page.on("request", request => {
    const path = new URL(request.url()).pathname;
    if (path.startsWith(`${base}/runs/`) && path.endsWith("/events")) events.push(path);
  });
  await page.goto("/collections");
  await expect(page.getByText("실패", { exact: true })).toBeVisible();
  const nav = page.getByRole("navigation", { name: "주요 메뉴" });
  await expect(nav.getByRole("link", { name: "로그·요청 타임라인" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "실패 원인·진단 보기" })).toHaveCount(0);
  await expect(page.getByLabel("선택한 수집 실패 상세")).toHaveCount(0);
  expect(events).toEqual([]);
});

test("home and collection use the Ops BFF; failure details load only on selection", async ({ page }) => {
  await fixtures(page, ["dagster", "logs"]);
  const requested: string[] = [];
  // 개발 모드의 StrictMode가 취소한 첫 요청은 완료된 조회에 포함하지 않는다.
  const completed: string[] = [];
  page.on("requestfinished", request => { completed.push(new URL(request.url()).pathname); });
  page.on("request", request => { requested.push(new URL(request.url()).pathname); });
  await page.route(`**${base}/runs/${runId}/events?**`, route => {
    expect(new URL(route.request().url()).searchParams.get("errors_only")).toBe("true");
    return route.fulfill({ json: { data: { items: [{
      at, level: "ERROR", event_kind: "ExecutionStepFailureEvent", event_type: "STEP_FAILURE", step_key: "collect_fuel_forest",
      message: "fixture-hidden-canary", diagnostics: [
        { label: "error_code", text: "ALL_SOURCES_FAILED" }, { label: "provider_failed", intValue: 3 },
      ],
    }] }, meta: { ...meta, page: { next_cursor: null } } } });
  });
  await page.goto("/");
  const recent = page.getByRole("region", { name: "최근 실행", exact: true });
  await expect(recent.getByRole("link", { name: "상세", exact: true }).first()).toHaveAttribute("href", `/ops?view=run&id=${runId}`);
  await page.goto("/collections");
  const nav = page.getByRole("navigation", { name: "주요 메뉴" });
  await expect(nav.locator('[aria-current="page"]')).toHaveAttribute("href", "/ops/x/collections");
  await expect(nav.getByRole("link", { name: "로그·요청 타임라인" })).toHaveAttribute("href", "/ops?view=logs");
  await expect(page.getByText("일부 자료 미완료", { exact: true })).toBeVisible();
  await expect(page.getByText("원천 필드 채움률 저하", { exact: true })).toBeVisible();
  expect(requested).not.toContain(`${base}/runs/${runId}/events`);
  await page.getByRole("button", { name: "실패 원인·진단 보기" }).click();
  const selected = page.getByLabel("선택한 수집 실패 상세");
  await expect(selected).toContainText("ALL_SOURCES_FAILED");
  await expect(selected).toContainText("실패한 호출 수: 3");
  await expect(selected).not.toContainText("fixture-hidden-canary");
  expect(requested.filter(path => path.endsWith("/events"))).toEqual([`${base}/runs/${runId}/events`]);
  expect(completed.filter(path => path === `${base}/diagnostics`)).toHaveLength(2);
  expect(requested.some(path => path.startsWith("/api/dagster/"))).toBe(false);
});

test("old Dagster bookmark opens Common pipeline; run output and rerun use Ops endpoints", async ({ page }) => {
  await fixtures(page, ["dagster", "logs"]);
  await page.route(`**${base}/catalog`, route => route.fulfill({ json: { data: { locations: [] }, meta } }));
  await page.goto("/admin/dagster");
  await expect(page).toHaveURL(/\/ops\?view=dagster$/);
  const nav = page.getByRole("navigation", { name: "주요 메뉴" });
  await expect(nav.getByRole("link", { name: "Dagster 카탈로그" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("link", { name: "주소 갱신", exact: true })).toHaveAttribute("href", "/ops/x/address-refresh");
  for (const path of ["/api/dagster/graphql", "/api/dagster/console"]) {
    expect((await page.request.post(path, { data: {} })).status()).toBe(404);
  }
  await page.route(`**${base}/runs/${runId}`, route => route.fulfill({ json: { data: {
    run: failureRun, steps: [], tags: {}, allowed_actions: [{ action: "run.reexecute", tier: 1 }],
  }, meta } }));
  await page.route(`**${base}/runs/${runId}/stall`, route => route.fulfill({ json: { data: { stalled: false }, meta } }));
  await page.route(`**${base}/runs/${runId}/events?**`, route => route.fulfill({ json: { data: { items: [{
    at, level: "INFO", event_kind: "ExecutionStepOutputEvent", event_type: "STEP_OUTPUT", step_key: "collect_fuel_forest",
    message: "raw output", diagnostics: [
      { label: "fuel_statistics_cleanup", text: "budget_exhausted" },
      { label: "fuel_statistics_pruned_rows", intValue: 5000 },
      { label: "error_code", text: "INVALID_ROWS_ISOLATED" },
      { label: "isolated_rows", intValue: 2 },
    ],
  }] }, meta: { ...meta, page: { next_cursor: null } } } }));
  let submits = 0;
  await page.route("**/api/ops/actions", route => {
    submits++;
    const id = route.request().headers()["idempotency-key"];
    expect(id).toMatch(/^[0-9a-f-]{36}$/);
    const intent = route.request().postDataJSON();
    expect(intent).toMatchObject({ action: "run.reexecute", target: { kind: "run", id: runId } });
    return route.fulfill({ json: { data: { ...intent, action_id: id, result: "accepted", effect: { run_id: partialId } }, meta } });
  });
  await page.goto(`/ops?view=run&id=${runId}`);
  await expect(nav.locator('[aria-current="page"]')).toHaveAttribute("href", "/ops?view=dagster");
  const output = page.getByText(/이전 유가 통계 정리 진행 중/);
  await expect(output).toBeVisible();
  await expect(output).toContainText("정리한 이전 통계 행 5,000");
  await expect(output).toContainText("격리 행 2");
  await expect(output).toContainText("INVALID_ROWS_ISOLATED");
  await page.getByRole("button", { name: "재실행", exact: true }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "재실행", exact: true }).click();
  await expect.poll(() => submits).toBe(1);
});
