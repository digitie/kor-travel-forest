import { randomBytes } from "node:crypto";
import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { expect, type Locator, type Page, test } from "@playwright/test";

import { loginPassword } from "./login-password";
import { requireLoopbackOrigin } from "./mobile-navigation-fixture";
import { signIn } from "./signed-in";

// 사람이 볼 캡처를 남길 폴더. 없으면 찍지 않는다. 값은 모두 시험용이다.
const shots = process.env.FOREST_ACCOUNTS_SHOTS;
async function shoot(page: Page, name: string) {
  if (!shots) return;
  mkdirSync(shots, { recursive: true });
  await page.screenshot({ animations: "disabled", path: join(shots, `accounts-${page.viewportSize()!.width}-${name}.png`) });
}

const LABELS: Record<string, string> = { operator: "운영자", admin: "관리자" };

/** 계정 API(`/api/auth/*`)는 실제 화면 서버가 답한다. 백엔드가 줄 응답만 모의한다. */
async function mock(page: Page, actor: string, roles: string[]) {
  await page.route(/\/api\/(?!auth\/)/, route => {
    const { pathname } = new URL(route.request().url());
    if (pathname === "/api/admin/me") return route.fulfill({ json: { actor, roles: roles.map(key => ({ key, label: LABELS[key] })) } });
    if (pathname === "/api/admin/settings") return route.fulfill({ json: { writable: true, provider_keys: [
      { key: "data_go_kr_service_key", label: "공공데이터포털 공통 서비스 키", env_var: "TEST_PROVIDER_KEY", source: "env",
        status: { configured: true, hint: "0001" }, updated_at: null, updated_by: null },
    ] } });
    if (pathname === "/api/admin/auth-events") return route.fulfill({ json: { items: [
      { id: "1", at: "2026-12-24T01:00:00Z", type: "login", outcome: "success", username: actor, reason: null, client: null },
    ], next_before_id: null } });
    return route.fulfill({ status: 503, json: { detail: "모의하지 않은 API" } });
  });
}

/** 비밀번호 확인은 서버가 한 번에 하나씩 한다. 다른 worker의 로그인과 겹쳐 "1초 뒤"라고 답하면 다시 보낸다. */
async function submitPassword(input: Locator, password: string, button: Locator, done: () => Promise<boolean>) {
  await expect(async () => {
    if (await done()) return;
    await input.fill(password, { timeout: 1_000 });
    await button.click({ timeout: 1_000 });
    await expect.poll(done, { timeout: 4_000 }).toBe(true);
  }).toPass({ timeout: 20_000 });
}

for (const [width, height] of [[1440, 1000], [390, 844]] as const) {
  test(`계정을 더하고 임시 비밀번호로 로그인해 새 비밀번호를 정한다 (${width}px)`, async ({ page, browser, baseURL }) => {
    const origin = requireLoopbackOrigin(baseURL);
    const username = `reviewer-${width}-${randomBytes(3).toString("hex")}`;
    await page.setViewportSize({ width, height });
    await mock(page, "admin", ["operator", "admin"]);
    await signIn(page, origin);
    await page.goto("/settings/credentials");
    const accounts = page.locator("[data-slot=admin-accounts]");
    await expect(accounts.getByRole("list", { name: "관리자 계정 목록" })).toContainText("admin");
    await shoot(page, "1-list");

    await accounts.getByRole("button", { name: "계정 추가" }).click();
    const create = page.getByRole("dialog", { name: "계정 추가" });
    await create.getByLabel("아이디").fill(username);
    await expect(create.getByRole("checkbox", { name: "운영자" })).toBeChecked();
    await shoot(page, "2-create");
    const issued = page.getByRole("dialog", { name: `${username}의 임시 비밀번호` });
    await submitPassword(create.getByLabel("내 비밀번호"), loginPassword!, create.getByRole("button", { name: "계정 추가" }),
      () => issued.isVisible());
    const temporary = await issued.getByLabel("임시 비밀번호", { exact: true }).inputValue();
    // 다른 창에 다녀와 권한을 다시 읽어도 임시 비밀번호가 남아 있어야 한다.
    await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pageshow", { persisted: true })));
    await expect(issued.getByLabel("임시 비밀번호", { exact: true })).toHaveValue(temporary);
    await issued.getByRole("button", { name: "전달했습니다" }).click();
    await expect(accounts).toContainText("비밀번호 변경 대기");
    await shoot(page, "3-added");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - innerWidth)).toBeLessThanOrEqual(0);

    const other = await browser.newContext({ viewport: { width, height }, baseURL: origin });
    try {
      const second = await other.newPage();
      await mock(second, username, ["operator"]);
      const next = randomBytes(12).toString("hex");
      await second.goto("/login?next=/collections");
      await second.locator("[data-slot=login-username]").fill(username);
      await submitPassword(second.locator("[data-slot=login-password]"), temporary,
        second.getByRole("button", { name: "로그인", exact: true }),
        () => second.getByRole("heading", { name: "새 비밀번호를 정하세요" }).isVisible());
      await expect(second.getByLabel("임시 비밀번호", { exact: true })).toBeVisible();
      await shoot(second, "4-first-password");
      await second.goto("/collections");
      await expect(second).toHaveURL(/\/password$/);
      await second.getByLabel("임시 비밀번호", { exact: true }).fill(temporary);
      await second.getByLabel("새 비밀번호", { exact: true }).fill(next);
      await second.getByLabel("새 비밀번호 확인", { exact: true }).fill(next);
      await second.locator("[data-slot=admin-first-password] button[type=submit]").click();
      await expect(second).toHaveURL(/\/$/);

      // 운영자에게는 자기 비밀번호만 있고 계정, 키 편집, 연결 검사, 로그인 기록이 없다.
      await second.goto("/settings/credentials");
      await expect(second.getByRole("heading", { name: "내 비밀번호" })).toBeVisible();
      await expect(second.locator("[data-slot=secret-settings-form]")).toHaveAttribute("data-readonly", "true");
      await expect(second.locator("[data-slot=admin-accounts]")).toHaveCount(0);
      await shoot(second, "5-operator");
      await second.goto("/settings/audit");
      await expect(second.getByText("로그인 기록은 관리자만 볼 수 있습니다.")).toBeVisible();
      await second.goto("/api-test");
      await expect(second.getByRole("button", { name: /^GET/ }).first()).toBeVisible();
      await expect(second.getByRole("heading", { name: "연결 검사" })).toHaveCount(0);

      await accounts.getByRole("button", { name: `${username} 관리` }).click();
      await page.getByRole("dialog", { name: username }).getByRole("button", { name: "사용 중지" }).click();
      const confirm = page.getByRole("dialog", { name: `${username} 계정을 사용 중지할까요?` });
      await shoot(page, "6-disable");
      await submitPassword(confirm.getByLabel("내 비밀번호"), loginPassword!, confirm.getByRole("button", { name: "사용 중지" }),
        async () => !(await confirm.isVisible()));
      await second.goto("/collections");
      await expect(second).toHaveURL(/\/login/);
    } finally {
      await other.close();
    }
  });
}
