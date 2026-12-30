import type { OpsResources } from "@kor-travel/ui/ops";
import { expect, test, type Page, type WebSocketRoute } from "@playwright/test";
import { signIn } from "./signed-in";

const origin = process.env.E2E_BASE_URL ?? "http://127.0.0.1:12405";
const socketUrl = "ws://127.0.0.1:12552/v1/ops/live";
const at = "2026-12-13T07:00:00+09:00";
const runId = "f74553e4-b136-46f6-a731-42fad6543dfa";
const requestId = "f8cf702e-5749-43b1-9443-017711876402";
const ledger = "dcf28811-dcda-4715-8b55-d0c921564ba9";

function envelope(data: object, extra = {}) {
  return { data, meta: { request_id: requestId, duration_ms: 0, generated_at: at, ...extra } };
}
function record(id: string, message: string) {
  return { log_id: id, source: "system", level: "WARNING", app: "forest", at, message };
}
function event(sub: string, seq: string, message: string) {
  return { type: "event", topic: "log.tail", key: seq, kind: "append", seq, ts: at, sub_ids: [sub], data: record(seq, message) };
}
type Spec = { sub_id: string; topic: string; since: string };
type Frame = { type: "subscribe"; id: string; subs: Spec[] };

async function session(page: Page, capabilities = ["overview", "dagster", "logs", "live"]) {
  await signIn(page, origin);
  await page.route("**/api/ops/logs/console?**", route => route.fulfill({
    json: envelope({ items: [], first_cursor: "p1" }, { page: { page_size: 9 } }),
  }));
  await page.route("**/api/ops/capabilities", route => route.fulfill({ json: envelope({
    capabilities, topics: ["log.tail"], actions: ["run.force_terminate"],
  }) }));
}

function greeting(socket: WebSocketRoute, topic = "log.tail") {
  socket.send(JSON.stringify({
    type: "hello", conn_id: "test", ledger_id: ledger, server_time: at,
    lease_expires_at: at, hb_interval_ms: 15_000, max_frame_bytes: 16_384,
    topics_allowed: [topic], replay: { purged_through: "0", max_events: 500 },
  }));
}

test("continues from delivered cursor after 1012 and resnapshots on reset", async ({ page }) => {
  await session(page);
  let tickets = 0;
  let snapshotCursor = "12";
  let sockets = 0;
  const subscribed: { socket: WebSocketRoute; spec: Spec; connection: number }[] = [];
  await page.route("**/api/ops/live-ticket", route => route.fulfill({ json: { ticket: `fixture-${++tickets}` } }));
  await page.route("**/api/ops/logs?**", route => route.fulfill({ json: envelope({
    items: [record(snapshotCursor, `snapshot-${snapshotCursor}`)],
  }, { ledger_id: ledger, live_cursor: snapshotCursor }) }));
  await page.routeWebSocket(socketUrl, socket => {
    const connection = ++sockets;
    socket.onMessage(message => {
      const frame = JSON.parse(String(message)) as Frame;
      if (frame.type !== "subscribe") return;
      const spec = frame.subs[0];
      subscribed.push({ socket, spec, connection });
      socket.send(JSON.stringify({ type: "subscribed", id: frame.id, subs: [{ sub_id: spec.sub_id }] }));
    });
    greeting(socket);
  });

  await page.goto("/ops?view=logs");
  await page.getByRole("button", { name: "실시간 로그 보기", exact: true }).click();
  await expect(page.getByText("snapshot-12", { exact: true })).toBeVisible();
  await expect.poll(() => subscribed.map(row => row.spec.since)).toEqual(["12"]);
  const first = subscribed[0];
  first.socket.send(JSON.stringify(event(first.spec.sub_id, "13", "socket-marker")));
  await expect(page.getByText("socket-marker", { exact: true })).toBeVisible();
  first.socket.send(JSON.stringify({ type: "bye", code: 1012, reason: "ledger_reset", reconnect_after_ms: 0 }));
  await first.socket.close({ code: 1012, reason: "ledger_reset" });

  await expect.poll(() => subscribed.map(row => [row.connection, row.spec.since])).toEqual([[1, "12"], [2, "13"]]);
  expect(tickets).toBe(2);
  snapshotCursor = "55";
  const second = subscribed[1];
  second.socket.send(JSON.stringify({ type: "reset", reason: "window_exceeded", sub_id: second.spec.sub_id }));
  await expect(page.getByText("snapshot-55", { exact: true })).toBeVisible();
  await expect.poll(() => subscribed.at(-1)?.spec.since).toBe("55");
  const current = subscribed.at(-1)!;
  let closed = false;
  current.socket.onClose(() => { closed = true; });
  await page.evaluate(() => {
    const channel = new BroadcastChannel("kor-travel-forest:admin-logout");
    channel.postMessage("logout");
    channel.close();
  });
  await expect(page.getByText("snapshot-55", { exact: true })).toHaveCount(0);
  await expect.poll(() => closed).toBe(true);
});

test("uses the HTTP ledger polling fallback when the socket cannot connect", async ({ page }) => {
  await session(page);
  await page.route("**/api/ops/live-ticket", route => route.fulfill({ json: { ticket: "fixture-poll" } }));
  await page.routeWebSocket(socketUrl, socket => socket.close({ code: 1008, reason: "unavailable" }));
  await page.route("**/api/ops/logs?**", route => route.fulfill({ json: envelope({ items: [] }, {
    ledger_id: ledger, live_cursor: "40",
  }) }));
  const since: string[] = [];
  await page.route("**/api/ops/live/events?**", route => {
    const encoded = new URL(route.request().url()).searchParams.get("subs") ?? "";
    const [spec] = JSON.parse(Buffer.from(encoded, "base64url").toString("utf8")) as Spec[];
    since.push(spec.since);
    return route.fulfill({ json: envelope({
      ledger_id: ledger, events: [event(spec.sub_id, "41", "polling-marker")],
      resets: [], delivered_through: { [spec.sub_id]: "41" },
    }) });
  });
  await page.goto("/ops?view=logs");
  await page.getByRole("button", { name: "실시간 로그 보기", exact: true }).click();
  await expect(page.getByText("polling-marker", { exact: true })).toBeVisible({ timeout: 24_000 });
  expect(since[0]).toBe("40");
});

test("tier three requires the exact phrase and recovery rechecks the same action", async ({ page }) => {
  await session(page);
  const path = `/api/ops/dagster/runs/${runId}`;
  const action = "run.force_terminate";
  const target = { kind: "run", id: runId };
  const confirmation = runId.slice(0, 8);
  const reason = "운영자가 정체 상태와 실행 범위를 확인했습니다";
  let actionId = "";
  let submissions = 0;
  let recoveries = 0;
  await page.route(`**${path}`, route => route.fulfill({ json: envelope({
    run: { run_id: runId, job_key: "forest:recreation_forest_collection_job", status: "CANCELING", started_at: at, ended_at: null, duration_ms: null },
    steps: [], tags: {}, allowed_actions: [{ action, tier: 3, confirm_phrase: confirmation }],
  }) }));
  await page.route(`**${path}/stall`, route => route.fulfill({ json: envelope({ stalled: false }) }));
  await page.route(`**${path}/events?**`, route => route.fulfill({ json: envelope({ items: [] }) }));
  const result = () => ({ action, target, action_id: actionId, result: recoveries ? "accepted" : "unknown", reason_code: recoveries ? null : "DAGSTER_UNKNOWN" });
  await page.route("**/api/ops/actions", route => {
    submissions++;
    actionId = route.request().headers()["idempotency-key"];
    expect(actionId).toMatch(/^[a-f0-9-]{36}$/);
    expect(route.request().postDataJSON()).toMatchObject({ action, target, reason, confirm_text: confirmation });
    return route.fulfill({ status: 202, json: envelope(result()) });
  });
  await page.route("**/api/ops/actions/*", route => {
    expect(new URL(route.request().url()).pathname).toBe(`/api/ops/actions/${actionId}`);
    return route.fulfill({ json: envelope(result()) });
  });
  await page.route("**/api/ops/actions/*/recover", route => {
    expect(new URL(route.request().url()).pathname).toBe(`/api/ops/actions/${actionId}/recover`);
    expect(route.request().postDataJSON()).toEqual({ reason, confirm_text: confirmation });
    recoveries++;
    return route.fulfill({ json: envelope(result()) });
  });

  await page.goto(`/ops?view=run&id=${runId}`);
  await page.getByRole("button", { name: "강제 종료", exact: true }).click();
  const dialog = page.getByRole("alertdialog");
  const execute = dialog.getByRole("button", { name: "강제 종료", exact: true });
  await expect(execute).toBeDisabled();
  await dialog.getByRole("textbox").nth(0).fill(reason);
  await dialog.getByRole("textbox").nth(1).fill("incorrect");
  await expect(execute).toBeDisabled();
  await dialog.getByRole("textbox").nth(1).fill(confirmation);
  await execute.click();
  await page.getByRole("link", { name: "동작 복구" }).click();
  // 앞 화면의 단추 옆에도 같은 말이 있어 화면이 바뀐 다음에 본다.
  await expect(page.getByRole("heading", { name: "동작 결과" })).toBeVisible();
  await expect(page.getByText("결과 미확정", { exact: false })).toBeVisible();
  await page.getByLabel("복구 사유").fill(reason);
  await page.getByLabel("강제 종료 확인 문구", { exact: false }).fill(confirmation);
  await page.getByRole("button", { name: "복구 요청" }).click();
  await expect(page.getByText("수락됨", { exact: true })).toBeVisible();
  expect({ submissions, recoveries }).toEqual({ submissions: 1, recoveries: 1 });
});

for (const width of [375, 1280]) {
  test(`resources keep host data visible during a database outage at ${width}px`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await session(page, ["resources"]);
    await page.route("**/api/ops/resources", route => route.fulfill({ json: envelope({
      hosts: ["n150", "odroid"].map(host => ({
        host, sampled_at: at, cpu_pct: 0, load1: 1, mem_used_bytes: 1024, mem_total_bytes: 2048,
        disks: [{ mount: "/", used_bytes: 512, total_bytes: 1024, avail_bytes: 400 }], psi: null,
      })),
      containers: [{
        name: "kor-travel-forest-dagster-code-server", host: "odroid", sampled: false,
        cpu_pct: null, mem_bytes: null, mem_limit_bytes: null, net_rx_bps: null, net_tx_bps: null,
        state: null, health: null,
      }],
      db: null, valkey: null, concurrency: null, run_queue: null,
    } satisfies OpsResources, { sources: [
      { name: "prometheus", status: "stale", checked_at: at, reason: "INCOMPLETE_SAMPLES" },
      { name: "postgres", status: "unavailable", checked_at: at },
    ] }) }));

    await page.goto("/ops");
    await expect(page.getByText("이 운영 화면을 사용할 수 없습니다.")).toBeVisible();
    const toggle = page.getByRole("button", { name: "메뉴 열기" });
    if (width < 1024) await toggle.click();
    const nav = page.getByRole("navigation", { name: "주요 메뉴" });
    await nav.getByRole("link", { name: "자원·실시간 지표", exact: true }).click();
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - 자원·실시간 지표" })).toBeVisible();
    await expect(page).toHaveURL(/\/ops\?view=resources$/);
    if (width < 1024) await toggle.click();
    await expect(nav.locator('[aria-current="page"]')).toHaveAttribute("href", "/ops?view=resources");
    if (width < 1024) await page.keyboard.press("Escape");
    const host = page.getByRole("region", { name: "odroid" });
    await expect(host).toContainText("0.0%");
    await expect(page.getByRole("region", { name: "PostgreSQL" })).toContainText("확인 불가");
    await expect(page.getByText("앱별 표본 확인 불가")).toBeVisible();
    const first = await page.getByRole("region", { name: "n150" }).boundingBox();
    const second = await host.boundingBox();
    expect(width < 1024 ? second!.y > first!.y : second!.x > first!.x).toBe(true);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for (const width of [320, 390, 1440]) {
  test("운영 개요의 검색·표·상세 부모 메뉴와 뒤로 가기 " + width + "px", async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await session(page, ["overview", "dagster", "failures", "datasets", "logs"]);
    await page.route("**/api/ops/overview", route => route.fulfill({ json: envelope({
      provided: ["open_signatures", "running_runs", "stalled_runs", "stale_datasets", "recent_actions"],
      running_runs: 2, stalled_runs: 0, open_signatures: 3, stale_datasets: 1, recent_actions: [],
    }) }));
    const run = { run_id: runId, job_key: "forest:recreation_forest_collection_job", status: "STARTED", started_at: at };
    await page.route("**/api/ops/dagster/diagnostics", route => route.fulfill({ json: envelope({
      active_runs: [run, { ...run, job_key: "forest:trail_point_collection_job", status: "QUEUED", started_at: null, run_id: requestId }],
      recent_runs: [], active_limit_reached: false, schedules: [],
    }) }));
    await page.route("**/api/ops/datasets", route => route.fulfill({ json: envelope({
      items: [{ dataset_key: "krforest_recreation_forests", label: "자연휴양림", state: "stale", actual: { last_success_at: at } }],
    }) }));
    await page.route("**/api/ops/failures?**", route => route.fulfill({ json: envelope({ items: [{
      signature: "sig", state: "open", job_keys: [run.job_key], last_seen_at: at, count_24h: 4, reason: "TIMEOUT",
    }] }, { page: { page_size: 25, next_cursor: null } }) }));
    await page.route("**/api/ops/dagster/runs/**", route => route.fulfill({ status: 503, json: { code: "NOT_AVAILABLE" } }));
    await page.goto("/ops");
    const dashboard = page.locator('[data-slot="ops-dashboard"]');
    await expect(dashboard).toContainText("자연휴양림 · 자료 지연");
    await expect(dashboard).toContainText("24시간 4회");
    await expect(dashboard).toContainText("주기 조회");
    await expect(page.getByRole("navigation", { name: "운영 콘솔 화면" })).toHaveCount(0);
    const search = dashboard.getByRole("searchbox", { name: "활성 실행에서 job · run ID 검색" });
    await expect(search).toHaveCSS("min-height", "44px");
    await expect(dashboard.getByRole("heading", { level: 2, name: "운영 개요" })).toHaveCSS("font-size", "28px");
    await expect(dashboard.getByRole("cell").first()).toHaveCSS("font-size", "13.5px");
    if (width === 1440) {
      // 공용 메뉴 순서(홈 → 도메인 → 운영 → 시스템)라 운영 항목은 rail 안에서 스크롤해 닿는다.
      const rail = page.getByRole("navigation", { name: "주요 메뉴" });
      for (const name of ["운영 개요", "수집 상태"]) {
        const link = rail.getByRole("link", { name });
        await link.scrollIntoViewIfNeeded();
        await expect(link).toBeInViewport();
      }
    }
    await expect(dashboard).toContainText(requestId);
    await search.fill("recreation");
    await search.press("Enter");
    await expect(dashboard).not.toContainText(requestId);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
    const link = dashboard.getByRole("link", { name: "forest:recreation_forest_collection_job · " + runId });
    await link.click();
    await expect(page).toHaveURL(/view=run&id=/);
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - Dagster 카탈로그" })).toBeVisible();
    if (width < 1024) await page.getByRole("button", { name: "메뉴 열기" }).click();
    const menu = page.getByRole("navigation", { name: "주요 메뉴" });
    await expect(menu.locator('[aria-current="page"]')).toHaveText("Dagster 카탈로그");
    if (width < 1024) await page.keyboard.press("Escape");
    await page.goBack();
    await expect(dashboard).toBeVisible();
    if (width < 1024) await page.getByRole("button", { name: "메뉴 열기" }).click();
    await expect(menu.locator('[aria-current="page"]')).toHaveText("운영 개요");
  });
}

test("320px에서 쿼리 뒤로 가기는 열린 서랍을 닫고 본문 초점과 부모 선택을 복귀시킨다", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 900 });
  await session(page, ["dagster", "logs"]);
  await page.route("**/api/ops/dagster/catalog", route => route.fulfill({ json: envelope({ locations: [] }) }));
  await page.route("**/api/ops/logs?**", route => route.fulfill({ json: envelope({ items: [] }) }));
  await page.goto("/ops?view=dagster");
  const open = page.getByRole("button", { name: "메뉴 열기" });
  const menu = page.getByRole("navigation", { name: "주요 메뉴" });
  const catalog = page.getByRole("heading", { level: 1, name: "숲·산 - Dagster 카탈로그" });
  await expect(catalog).toBeVisible();
  await open.click();
  await menu.getByRole("link", { name: "로그·요청 타임라인" }).click();
  await expect(page.getByRole("link", { name: "요청 추적" })).toHaveAttribute("href", "/ops?view=request");
  await expect(page.locator("main")).toBeFocused();
  await open.click();
  await expect(menu.locator('[aria-current="page"]')).toHaveText("로그·요청 타임라인");
  await page.goBack();
  await expect(catalog).toBeVisible();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.locator("main")).toBeFocused();
  await open.click();
  await expect(menu.locator('[aria-current="page"]')).toHaveText("Dagster 카탈로그");
});

test("실패함은 수동 취소를 숨긴 쪽에서도 사용자가 다음 쪽의 시간 초과로 이동할 수 있다", async ({ page }) => {
  await session(page, ["failures"]);
  const cursors: string[] = [];
  await page.route("**/api/ops/failures?**", route => {
    const params = new URL(route.request().url()).searchParams;
    expect(params.get("include_canceled")).toBe("true");
    const cursor = params.get("cursor");
    cursors.push(cursor ?? "first");
    const signature = cursor ? "CANCELED:max_runtime:slow" : "CANCELED:manual:stop";
    return route.fulfill({ json: envelope({ items: [{
      signature, state: "open", job_keys: ["job"], first_seen_at: at, last_seen_at: at, count_total: 1,
      count_24h: 1, reason: "CANCELED", allowed_actions: [], ack: null, delivery: null, mute_until: null,
    }] }, { page: { page_size: 25, next_cursor: cursor ? null : "second" } }) });
  });
  await page.goto("/ops?view=failures");
  await expect(page.getByText(/현재 페이지에서 수동 취소 1개/)).toBeVisible();
  await expect(page.getByText("열린 실패가 없습니다.")).not.toBeVisible();
  expect(cursors).not.toContain("second");
  await page.getByRole("button", { name: "다음", exact: true }).click();
  await expect(page.getByText("CANCELED:max_runtime:slow", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "다음", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "처음", exact: true }).click();
  await page.getByText("사람이 한 취소 포함", { exact: true }).click();
  await expect(page.getByText("CANCELED:manual:stop", { exact: true })).toBeVisible();
});

test("실패함은 구독 거절 후 권한과 목록을 다시 읽고 새 커서의 알림으로 갱신한다", async ({ page }) => {
  await session(page, ["failures", "live"]);
  const topic = "failure.signature";
  const steps: string[] = [];
  const cursors: string[] = [];
  let version = 40;
  let notify!: () => void;
  await page.route("**/api/ops/capabilities", route => {
    steps.push("access");
    return route.fulfill({ json: envelope({ capabilities: ["failures", "live"], topics: [topic], actions: [] }) });
  });
  await page.route("**/api/ops/live-ticket", route => route.fulfill({ json: { ticket: "fixture" } }));
  await page.route("**/api/ops/failures?**", route => {
    steps.push("snapshot-" + version);
    return route.fulfill({ json: envelope({ items: [{
      signature: "TIMEOUT:forest:" + version, state: "open", job_keys: ["job"], reason: "TIMEOUT",
      first_seen_at: at, last_seen_at: at, count_total: 1, count_24h: 1,
      allowed_actions: [], ack: null, delivery: null, mute_until: null,
    }] }, { live_cursor: String(version), ledger_id: ledger, page: { page_size: 25, next_cursor: null } }) });
  });
  await page.routeWebSocket(socketUrl, socket => {
    socket.onMessage(message => {
      const frame = JSON.parse(String(message)) as Frame;
      if (frame.type !== "subscribe") return;
      const spec = frame.subs[0];
      expect(spec.topic).toBe(topic);
      cursors.push(spec.since);
      steps.push("subscribe-" + spec.since);
      if (cursors.length === 1) {
        socket.send(JSON.stringify({ type: "error", id: frame.id, code: "UNAVAILABLE", message: "raw-ticket-error" }));
        return;
      }
      socket.send(JSON.stringify({ type: "subscribed", id: frame.id, subs: [{ sub_id: spec.sub_id }] }));
      notify = () => socket.send(JSON.stringify({
        type: "event", topic, seq: "42", key: "TIMEOUT:forest:41", kind: "update", ts: at,
        sub_ids: [spec.sub_id], data: { signature: "event-body-only" },
      }));
    });
    greeting(socket, topic);
  });
  await page.goto("/ops?view=failures");
  const inbox = page.locator('[data-slot="failure-inbox"]').first();
  const reconnect = page.getByRole("button", { name: "실시간 다시 연결" });
  await expect(reconnect).toBeVisible();
  await expect(page.getByText(/실시간 구독 거절/)).toContainText("UNAVAILABLE");
  await expect(page.locator("body")).not.toContainText("raw-ticket-error");
  await expect(inbox).toContainText("TIMEOUT:forest:40");
  steps.length = 0;
  version = 41;
  await reconnect.click();
  await expect.poll(() => cursors).toEqual(["40", "41"]);
  expect(steps.indexOf("access")).toBeGreaterThanOrEqual(0);
  expect(steps.indexOf("snapshot-41")).toBeGreaterThan(steps.indexOf("access"));
  expect(steps.indexOf("subscribe-41")).toBeGreaterThan(steps.indexOf("snapshot-41"));
  await expect(reconnect).toHaveCount(0);
  await expect(inbox).toContainText("TIMEOUT:forest:41");
  version = 42;
  notify();
  // 15초 폴링이 대신 성공할 수 없도록 구독 알림 직후의 재조회를 확인한다.
  await expect(inbox).toContainText("TIMEOUT:forest:42", { timeout: 5_000 });
  await expect(inbox).not.toContainText(/TIMEOUT:forest:4[01]|event-body-only/);
});

async function rejectLogSubscription(page: Page, code: "FORBIDDEN" | "SCOPE_DENIED" | "UNAVAILABLE") {
  await session(page);
  let reads = 0;
  let subscriptions = 0;
  let closed = false;
  let reject!: () => void;
  await page.route("**/api/ops/live-ticket", route => route.fulfill({ json: { ticket: "fixture" } }));
  await page.route("**/api/ops/logs?**", route => {
    reads++;
    return route.fulfill({ json: envelope({ items: [record("r1", "저장된 내용")] }, {
      ledger_id: ledger, live_cursor: "40",
    }) });
  });
  await page.routeWebSocket(socketUrl, socket => {
    socket.onClose(() => { closed = true; });
    socket.onMessage(message => {
      const frame = JSON.parse(String(message)) as Frame;
      if (frame.type !== "subscribe") return;
      subscriptions++;
      reject = () => socket.send(JSON.stringify({ type: "error", id: frame.id, code, message: "private-error" }));
    });
    greeting(socket);
  });
  await page.goto("/ops?view=logs");
  await page.getByRole("button", { name: "실시간 로그 보기", exact: true }).click();
  await expect.poll(() => subscriptions).toBe(1);
  await expect(page.getByText("저장된 내용", { exact: true })).toBeVisible();
  reject();
  return { closed: () => closed, counts: () => ({ reads, subscriptions }) };
}

test("실시간 로그 구독이 거절되면 거절 코드를 표시하고 자동 재구독을 멈춘다", async ({ page }) => {
  const live = await rejectLogSubscription(page, "UNAVAILABLE");
  const rejection = page.locator('[data-slot="ops-live-rejected"]');
  await expect(rejection).toContainText("UNAVAILABLE");
  await expect(page.locator("body")).not.toContainText("private-error");
  await page.getByRole("button", { name: "기간별 로그 검색으로 돌아가기" }).click();
  await expect(rejection).toHaveCount(0);
  expect(live.counts()).toEqual({ reads: 1, subscriptions: 1 });
});

for (const code of ["FORBIDDEN", "SCOPE_DENIED"] as const) {
  test(`실시간 로그 권한 거부 시 연결을 닫고 이전 로그를 지운다 (${code})`, async ({ page }) => {
    const live = await rejectLogSubscription(page, code);
    await expect(page.getByText("세션 또는 권한을 확인할 수 없습니다.")).toBeVisible();
    await expect.poll(live.closed).toBe(true);
    await expect(page.getByText("저장된 내용")).toHaveCount(0);
    await expect(page.locator('[data-slot="ops-live-rejected"]')).toHaveCount(0);
    await expect(page.getByRole("button", { name: "기간별 로그 검색으로 돌아가기" })).toHaveCount(0);
    await expect(page.locator("body")).not.toContainText("private-error");
    expect(live.counts()).toEqual({ reads: 1, subscriptions: 1 });
  });
}
