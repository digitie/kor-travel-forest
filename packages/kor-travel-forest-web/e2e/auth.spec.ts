import { expect, test } from "@playwright/test";
import { mock } from "./fixtures";

for (const width of [320, 375, 414, 768, 1440]) test(width + "px 로그인 전에 지도와 자료 요청을 열지 않는다", async ({ page }) => {
  await page.setViewportSize({ width, height: 720 });
  const reads = await mock(page);
  const starts: object[] = [];
  await page.route("**/map-auth/forest/session", route => route.fulfill({ status: 401 }));
  await page.route("**/map-auth/forest/start", route => {
    starts.push(route.request().postDataJSON());
    return route.fulfill({ json: { authorize_url: "https://example.invalid/" } });
  });
  await page.goto("/?trail=forest");
  const remember = page.getByRole("checkbox", { name: /로그인 유지/ });
  const login = page.getByRole("button", { name: "Google로 로그인" });
  await expect(remember).toBeChecked();
  await remember.uncheck();
  await login.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toContainText("로그인을 완료하지 못했습니다");
  expect(starts).toEqual([{ remember_me: false, code_challenge: expect.stringMatching(/^[\w-]{43}$/) }]);
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
  await expect(page.getByRole("searchbox")).toHaveCount(0);
  expect(reads).toEqual([]);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
});

for (const width of [320, 390]) test(width + "px에서 글자를 200%로 키워도 로그인 화면이 넘치지 않고 보이는 순서로 초점이 간다", async ({ page }) => {
  await page.setViewportSize({ width, height: 844 });
  await page.addInitScript(() => document.addEventListener("DOMContentLoaded", () => { document.documentElement.style.fontSize = "200%"; }));
  await page.route("**/map-auth/forest/session", route => route.fulfill({ status: 401 }));
  await page.goto("/");
  const login = page.getByRole("button", { name: "Google로 로그인" });
  await expect(login).toBeVisible();
  expect(await page.locator(".forest-access").evaluate(element => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(0);
  await page.keyboard.press("Tab");
  await expect(login).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("checkbox", { name: /로그인 유지/ })).toBeFocused();
});

test("콜백을 한 번만 교환한 뒤 공유 링크를 열고 로그아웃한다", async ({ page }) => {
  const reads = await mock(page);
  const ticket = "c".repeat(43);
  let exchanges = 0, logouts = 0;
  await page.addInitScript(() => sessionStorage.setItem("forest.map-login", JSON.stringify({
    verifier: "v".repeat(43), path: "/?trail=" + encodeURIComponent("북한산"), at: Date.now(),
  })));
  await page.route("**/map-auth/forest/exchange", route => {
    exchanges++;
    expect(route.request().postDataJSON()).toEqual({ code: ticket, code_verifier: "v".repeat(43) });
    return route.fulfill({ json: { authenticated: true, remember_me: true } });
  });
  await page.route("**/map-auth/forest/logout", route => {
    logouts++;
    expect(route.request().postDataJSON()).toEqual({});
    return route.fulfill({ status: 204 });
  });
  await page.goto("/#map_code=" + ticket);
  await expect(page.getByRole("heading", { name: "북한산 산길 2개" })).toBeVisible();
  expect(new URL(page.url()).hash).toBe("");
  expect(await page.evaluate(() => sessionStorage.getItem("forest.map-login"))).toBeNull();
  expect(exchanges).toBe(1);
  expect(reads.every(url => url.origin === new URL(page.url()).origin)).toBe(true);
  await page.getByRole("button", { name: "로그아웃", exact: true }).click();
  await expect(page.getByRole("button", { name: "Google로 로그인" })).toBeVisible();
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
  expect(logouts).toBe(1);
});

test("자료 요청의 401은 즉시 지도를 닫고 다시 로그인을 안내한다", async ({ page }) => {
  await mock(page);
  await page.route("**/v1/public/map?**", route => route.fulfill({ status: 401 }));
  await page.goto("/");
  await expect(page.getByRole("status").filter({ hasText: "로그인이 만료" })).toBeVisible();
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Google로 로그인" })).toBeVisible();
});

test("세션 확인 실패·로그아웃 장애 때 지도는 열리지 않는다", async ({ page }) => {
  const reads = await mock(page);
  await page.route("**/map-auth/forest/session", route => route.fulfill({ status: 503 }), { times: 1 });
  await page.route("**/map-auth/forest/logout", route => route.fulfill({ status: 503 }));
  await page.goto("/");
  await page.getByRole("button", { name: "다시 확인" }).waitFor();
  expect(reads).toEqual([]);
  await page.getByRole("button", { name: "다시 확인" }).click();
  await page.getByRole("button", { name: "로그아웃", exact: true }).click();
  await expect(page.getByRole("button", { name: "로그아웃 다시 시도" })).toBeVisible();
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
});

test("거절 결과는 숨기고 사용자 선택 없이 로그인을 재시작하지 않는다", async ({ page }) => {
  const calls: string[] = [];
  await page.route("**/map-auth/**", route => {
    calls.push(route.request().method());
    return route.abort();
  });
  await page.goto("/#map_error=denied");
  await expect(page.getByRole("button", { name: "Google로 로그인" })).toBeVisible();
  await expect(page.getByRole("status")).toContainText("로그인을 완료하지 못했습니다");
  expect(new URL(page.url()).hash).toBe("");
  expect(calls).toEqual([]);
});

test("인증 확인 장애는 일반 자료 지연과 달리 지도를 닫고 세션을 재확인한다", async ({ page }) => {
  await mock(page);
  await page.route("**/v1/public/map?**", route => route.fulfill({ status: 503, headers: { "X-Forest-Auth": "unavailable" } }), { times: 1 });
  await page.goto("/");
  await page.getByRole("button", { name: "다시 확인" }).click();
  await expect(page.getByRole("button", { name: "로그아웃", exact: true })).toBeVisible();
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
});

test("다른 탭에서 로그아웃하면 이미 연 지도도 닫힌다", async ({ page, context }) => {
  const other = await context.newPage();
  await mock(page);
  await mock(other);
  await page.route("**/map-auth/forest/logout", route => route.fulfill({ status: 204 }));
  await page.goto("/");
  await other.goto("/");
  await expect(other.getByRole("button", { name: "로그아웃", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "로그아웃", exact: true }).click();
  await expect(other.getByRole("button", { name: "Google로 로그인" })).toBeVisible();
  await expect(other.locator(".maplibregl-canvas")).toHaveCount(0);
});
