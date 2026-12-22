import { expect, test, type Page } from "@playwright/test";

// forest-admin.spec.ts(배포 수용)에서 옮긴 응답 모의 화면 회귀. 운영 origin이 아니라 loopback `next start`에서 돈다
// (playwright.config.ts). 운영 데이터로 확인하는 경로는 forest-admin.spec.ts에 남긴다.
const password = process.env.E2E_FOREST_UI_PASSWORD;

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("아이디").fill(process.env.E2E_FOREST_UI_USER ?? "admin");
  await page.getByLabel("비밀번호").fill(password!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(/\/$/, { timeout: 15_000 });
}

test.beforeEach(() => { test.skip(!password, "E2E_FOREST_UI_PASSWORD가 필요합니다."); });

test("유가 읽기 모델 갱신 실패를 수집 화면 상단에 별도 경고한다", async ({ page }) => {
  await page.route("**/api/forest/forest/providers", (route) => route.fulfill({ json: {
    generated_at: "2026-09-30T09:00:00Z", items: [{ source: "fuel_latest_prices", name: "오피넷 최신 유가 읽기 모델",
      job_name: "fuel_collection_job", job_status: null, enabled: true, mode: "scheduled",
      status: "failed", interval_seconds: 300, last_started_at: "2026-09-30T08:55:00Z",
      last_success_at: "2026-09-30T08:00:00Z", next_due_at: "2026-09-30T09:05:00Z",
      error_code: "read_model_refresh_failed" }] } }));
  await login(page);
  await page.goto("/collections");
  const alert = page.getByRole("alert").filter({ hasText: "최신 유가 표시 지연" });
  await expect(alert).toContainText("주유소·가격 원본은 저장됐지만");
  await expect(alert).toContainText("다음 재시도");
  await expect(page.getByText("오피넷 최신 유가 읽기 모델")).toBeVisible();
  await page.locator("details.provider-row").filter({ hasText: "오피넷 최신 유가 읽기 모델" }).locator("summary").click();
  await expect(page.getByText("유가 원본은 저장됐지만 최신 가격 읽기 모델 갱신이 지연됩니다.")).toBeVisible();
});

// 옛 "느린 7일 통계가 수집 상태 화면을 가로막지 않는다"(ForestDashboard)의 후속. 지금 홈(운영 홈)은 7일 통계를 부르지
// 않고 수집 상태(`/forest/providers`)와 Dagster 요약을 따로 읽는다. 느린 수집 상태 조회(운영 공개 통계는 최대 45초가
// 관측됐다)가 홈의 다른 영역을 가로막지 않고, 늦게 와도 반영되는지 본다.
test("느린 수집 상태 조회가 운영 홈을 가로막지 않는다", async ({ page }) => {
  let release: (() => void) | undefined;
  const gate = new Promise<void>((resolve) => { release = resolve; });
  let started: (() => void) | undefined;
  const providersStarted = new Promise<void>((resolve) => { started = resolve; });
  await page.route("**/api/forest/forest/providers", async (route) => {
    started?.();
    await gate;
    await route.fulfill({ json: { generated_at: "2026-09-30T09:00:00Z", items: [] } });
  });
  await login(page);
  await providersStarted;
  try {
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - 운영 홈", exact: true })).toBeVisible({ timeout: 5_000 });
    await expect(page.getByRole("navigation", { name: "숲·산 정보 바로가기" })).toBeVisible();
    await expect(page.getByText("수집 상태를 확인하는 중입니다…")).toBeVisible();
  } finally {
    release?.();
  }
  await expect(page.getByText("확인이 필요한 수집 오류가 없습니다.")).toBeVisible();
  await expect(page.getByText("수집 상태를 확인하는 중입니다…")).toHaveCount(0);
});

function fuelPlaces(page: Page, body: Record<string, unknown>) {
  return page.route("**/api/forest/forest/features/places?**", (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("kind") !== "fuel_station") return route.fallback();
    return route.fulfill({ json: { generated_at: "2026-09-30T09:00:00Z", kind: "fuel_station", items: [], available_sources: [], ...body } });
  });
}

// 안내 줄(`.map-guidance`)은 유가 지도의 목록 보기에서만 그린다(지도 보기는 범위 요약이 같은 정보를 가진다).
test("유가 지도 목록은 최신 유가 읽기 모델 지연을 경고한다", async ({ page }) => {
  await fuelPlaces(page, { total: 10, truncated: true, kind_totals: { fuel_station: 10 }, fuel_prices_stale: true,
    fuel_prices_last_refreshed_at: "2026-09-30T08:00:00Z" });
  await login(page);
  await page.goto("/fuel");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  await expect(page.locator(".map-guidance").getByText(/^유가 갱신 지연 · 유종·가격은 .* 기준이며 판매 여부도 다를 수 있습니다\.$/)).toBeVisible();
});

test("유가 지도 목록은 정상 가격도 마지막 반영 시각을 알린다", async ({ page }) => {
  await fuelPlaces(page, { total: 0, truncated: false, fuel_prices_stale: false, fuel_prices_last_refreshed_at: "2026-09-30T08:00:00Z" });
  await login(page);
  await page.goto("/fuel");
  await page.getByRole("tab", { name: "목록", exact: true }).click();
  const guidance = page.locator(".map-guidance");
  await expect(guidance.getByText(/^유가 .* 갱신$/)).toBeVisible();
  await expect(guidance.getByText(/갱신 지연/)).toHaveCount(0);
});

test("지도 조회 중 상태는 보기 탭의 개수 자리에 표시하고 끝나면 지운다", async ({ page }) => {
  let finishRequest: (() => void) | undefined;
  const requestGate = new Promise<void>((resolve) => { finishRequest = resolve; });
  await page.route("**/api/forest/forest/features/places?**", async (route) => {
    await requestGate;
    return route.fulfill({ json: { generated_at: "2026-09-30T09:00:00Z", total: 0, kind_totals: {}, items: [], available_sources: [] } });
  });
  await login(page);
  await page.goto("/fuel");
  const loading = page.locator(".kt-map-count").filter({ hasText: "조회 중…" });
  try {
    await expect(loading).toBeVisible();
  } finally {
    finishRequest?.();
  }
  await expect(loading).toHaveCount(0);
});
