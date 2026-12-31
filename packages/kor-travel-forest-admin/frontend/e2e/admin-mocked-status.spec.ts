import { expect, test, type Page } from "@playwright/test";
import { loginPassword, requireLoginPassword } from "./login-password";

// forest-admin.spec.ts(배포 수용)에서 옮긴 응답 모의 화면 회귀. 운영 origin이 아니라 loopback `server.js`에서 돈다
// (playwright.config.ts). 운영 데이터로 확인하는 경로는 forest-admin.spec.ts에 남긴다.
const password = loginPassword;

async function login(page: Page) {
  await page.goto("/login");
  await page.getByLabel("아이디").fill(process.env.E2E_FOREST_UI_USER ?? "admin");
  await page.getByLabel("비밀번호").fill(password!);
  await page.getByRole("button", { name: "로그인", exact: true }).click();
  await expect(page).toHaveURL(/\/$/, { timeout: 15_000 });
}

test.beforeEach(requireLoginPassword);

test("축소 거부를 수집 화면에서 저장하지 않은 실패로 알린다", async ({ page }) => {
  await page.route("**/api/forest/forest/providers", (route) => route.fulfill({ json: {
    generated_at: "2026-12-22T09:00:00Z", items: [{ source: "krmount_courses", name: "숲길 코스",
      job_name: "mountain_course_collection_job", job_status: "failed", enabled: true, mode: "scheduled",
      status: "failed", interval_seconds: 2678400, last_started_at: "2026-12-22T08:55:00Z",
      last_success_at: "2026-11-22T08:00:00Z",
      error_code: "source_feature_shrink_refused" }] } }));
  await login(page);
  await page.goto("/collections");
  const row = page.locator("details.provider-row").filter({ hasText: "숲길 코스" });
  await expect(row.locator("summary [data-tone]").first()).toHaveAttribute("data-tone", "destructive");
  await row.locator("summary").click();
  await expect(row).toContainText("크게 줄어 이번 결과를 저장하지 않았습니다");
  await expect(row).toContainText("마지막 정상 자료는 그대로입니다");
});

test("안내를 연 채 뒤로 가면 안내만 닫힌다", async ({ page }) => {
  await login(page);
  await page.goto("/collections");
  await page.getByRole("button", { name: "수집 주기와 보호 안내" }).click();
  const popup = page.locator(".info-popup");
  await expect(popup).toBeVisible();
  await page.goBack();
  await expect(popup).toHaveCount(0);
  await expect(page).toHaveURL(/\/collections$/);
});

// 느린 수집 상태 조회가 홈의 다른 영역을 가로막지 않고, 늦게 와도 반영되는지 본다.
test("느린 수집 상태 조회가 홈을 가로막지 않는다", async ({ page }) => {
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
    await expect(page.getByRole("heading", { level: 1, name: "숲·산 - 홈", exact: true })).toBeVisible({ timeout: 5_000 });
    await expect(page.getByRole("navigation", { name: "숲·산 정보 바로가기" })).toBeVisible();
    await expect(page.getByText("수집 상태를 확인하는 중입니다…")).toBeVisible();
  } finally {
    release?.();
  }
  await expect(page.getByText("확인이 필요한 수집 오류가 없습니다.")).toBeVisible();
  await expect(page.getByText("수집 상태를 확인하는 중입니다…")).toHaveCount(0);
});
