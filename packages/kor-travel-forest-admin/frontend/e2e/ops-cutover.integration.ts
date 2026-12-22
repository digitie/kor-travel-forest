import { expect, test } from "@playwright/test";

const runId = "6a1f2b3c-4d5e-4f60-8a71-92b3c4d5e6f7";
const foreign = "fa1f2b3c-4d5e-4f60-8a71-92b3c4d5e6f7";
const overview = "/api/ops/dagster/diagnostics";
const events = (id: string) => `/api/ops/dagster/runs/${id}/events`;

test("real authenticated BFF reads scoped Dagster diagnostics and keeps the old routes retired", async ({ page }, info) => {
  const origin = String(info.project.use.baseURL);
  const password = process.env.E2E_FOREST_UI_PASSWORD;
  if (!password) throw new Error("Set E2E_FOREST_UI_PASSWORD for the disposable integration stack");
  expect((await page.request.get(overview)).status()).toBe(401);
  expect((await page.request.get(events(runId))).status()).toBe(401);
  await page.goto("/login");
  const login = await page.evaluate(async ({ origin, password }) => (
    await fetch(origin + "/api/auth/login", {
      method: "POST", headers: { "content-type": "application/json" },
      body: JSON.stringify({ username: "admin", password }),
    })
  ).status, { origin, password });
  expect(login).toBe(200);

  const reads: string[] = [];
  page.on("request", request => reads.push(new URL(request.url()).pathname));
  await page.goto("/");
  await expect(page.getByRole("region", { name: "최근 실행", exact: true })).toContainText("자연휴양림");
  await expect(page.getByTestId("home-stat-pipeline")).toContainText("1");
  const actual = await page.request.get(overview);
  expect(actual.status()).toBe(200);
  const body = await actual.json();
  expect(body.data.recent_runs.map((row: { run_id: string }) => row.run_id)).toEqual([runId]);
  expect(body.data.active_runs).toHaveLength(1);
  expect(JSON.stringify(body)).not.toContain("server-only-canary");

  await page.goto("/collections");
  await expect(page.getByRole("region", { name: "최근 실행", exact: true })).toContainText("자연휴양림");
  expect(reads).not.toContain(events(runId));
  const [details] = await Promise.all([
    page.waitForResponse(response => {
      const url = new URL(response.url());
      return url.pathname === events(runId) && url.searchParams.get("errors_only") === "true";
    }),
    page.getByRole("button", { name: "실패 원인·진단 보기" }).click(),
  ]);
  expect(details.status()).toBe(200);
  expect(await details.text()).not.toContain("server-only-canary");
  const selected = page.getByLabel("선택한 수집 실패 상세");
  await expect(selected).toContainText("SOURCE_SCHEMA_DRIFT");
  await expect(selected).toContainText("실패 단계: 제공기관 응답 해석");
  const allEvents = await page.request.get(events(runId));
  expect(allEvents.status()).toBe(200);
  expect(await allEvents.text()).not.toContain("server-only-canary");
  expect((await page.request.get(events(foreign))).status()).toBe(404);

  await page.goto("/admin/dagster");
  await expect(page).toHaveURL(/\/ops\?view=dagster$/);
  for (const legacy of ["graphql", "console"]) {
    expect((await page.request.post(`/api/dagster/${legacy}`, { data: {} })).status()).toBe(404);
  }
  expect(reads.some(path => path.startsWith("/api/dagster/"))).toBe(false);
});
