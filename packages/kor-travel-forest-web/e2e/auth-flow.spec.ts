import { createHash } from "node:crypto";
import { expect, test, type Page, type Route } from "@playwright/test";
import { mock } from "./fixtures";

const pending = "forest.map-login";
const cookie = "__Host-kt-forest";
const ticketCode = Buffer.alloc(32, 7).toString("base64url");
const shared = "/?trail=" + encodeURIComponent("북한산");
const login = (page: Page) => page.getByRole("button", { name: "Google로 로그인" });
const map = (page: Page) => page.getByRole("heading", { name: "북한산 산길 2개" });

// 실제 탭과 쿠키 저장소로 왕복한다. 공급자·콜백·인증 서버와 지도 응답은 합성한다.
// 세션 응답은 브라우저가 방금 받은 쿠키를 돌려보낼 때만 성공한다.
async function signIn(page: Page, baseURL: string, remember: boolean, dropCookie = false) {
  const origin = new URL(baseURL).origin;
  const reads = await mock(page);
  const events: string[] = [];
  const provider = "https://accounts.google.com/o/oauth2/v2/auth?state=forest-test";
  const callback = "https://fr-api.digitie.mywire.org/auth/oauth/google/callback?state=forest-test&code=test";
  const attributes = "; Path=/; HttpOnly; Secure; SameSite=Lax";
  let proof = "";
  let active = false;
  let ticket = false;
  let sessionConfirmed = false;

  // 공급자 도메인으로 실제 요청을 보내지 않는다. 모의 지도의 타일은 mock이 담당한다.
  await page.context().route("**/*", route =>
    new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  await page.route(provider, async route => {
    events.push("google");
    expect(route.request().isNavigationRequest()).toBe(true);
    expect(await route.request().headerValue("cookie")).toBeNull();
    await route.fulfill({ contentType: "text/html; charset=utf-8", body: '<a href="' + callback + '">승인</a>' });
  });
  await page.route(callback, async route => {
    events.push("callback");
    expect(await route.request().headerValue("cookie")).toBeNull();
    ticket = true;
    await route.fulfill({ status: 303, headers: { location: origin + "/#map_code=" + ticketCode } });
  });
  await page.route("**/map-auth/forest/*", async route => {
    const request = route.request();
    const url = new URL(request.url());
    const action = url.pathname.split("/").pop()!;
    events.push(action);
    expect(url.origin).toBe(origin);
    expect(url.search).toBe("");
    expect(await request.headerValue("referer")).toBeNull();
    const hasCookie = (await request.headerValue("cookie"))?.split("; ").includes(cookie + "=test-session") ?? false;
    const session = { authenticated: true, remember_me: remember };
    if (action === "session") {
      expect(request.method()).toBe("GET");
      sessionConfirmed = active && hasCookie;
      return route.fulfill(sessionConfirmed ? { json: session } : { status: 401 });
    }
    expect(request.method()).toBe("POST");
    expect(await request.headerValue("origin")).toBe(origin);
    const body = request.postDataJSON();
    if (action === "start") {
      expect(body).toEqual({ remember_me: remember, code_challenge: expect.stringMatching(/^[\w-]{43}$/) });
      proof = body.code_challenge;
      return route.fulfill({ json: { authorize_url: provider } });
    }
    if (action === "exchange") {
      expect(new URL(page.url()).hash).toBe("");
      expect(ticket).toBe(true);
      ticket = false;
      expect(body.code).toBe(ticketCode);
      expect(/^[\w-]{43}$/.test(body.code_verifier)).toBe(true);
      expect(createHash("sha256").update(body.code_verifier).digest("base64url") === proof).toBe(true);
      active = true;
      const value = cookie + "=test-session" + attributes + (remember ? "; Max-Age=2592000" : "");
      return route.fulfill({ json: session, headers: dropCookie ? {} : { "set-cookie": value } });
    }
    expect(action).toBe("logout");
    expect(body).toEqual({});
    expect(active && hasCookie).toBe(true);
    active = sessionConfirmed = false;
    return route.fulfill({ status: 204, headers: { "set-cookie": cookie + "=" + attributes + "; Max-Age=0" } });
  });
  await page.route("**/v1/public/**", route => {
    expect(sessionConfirmed).toBe(true);
    return route.fallback();
  });
  await page.goto(shared);
  const keep = page.getByRole("checkbox", { name: /로그인 유지/ });
  await expect(keep).toBeChecked();
  if (!remember) await keep.uncheck();
  await login(page).click();
  const approve = page.getByRole("link", { name: "승인" });
  await expect(approve).toBeVisible();
  expect(events).toEqual(["session", "start", "google"]);
  expect(reads).toHaveLength(0);
  return { approve, events, reads, expire: () => { active = sessionConfirmed = false; } };
}

for (const remember of [true, false]) {
  test("Google 왕복 후 공유 지도 복귀·새로고침·로그아웃 / " + (remember ? "30일 유지" : "세션만"), async ({ page, baseURL }) => {
    await page.setViewportSize({ width: remember ? 1440 : 390, height: 844 });
    const { approve, events, reads } = await signIn(page, baseURL!, remember);
    await approve.click();
    await expect(map(page)).toBeVisible();
    await expect(page).toHaveURL(new URL(shared, baseURL).href);
    expect(reads.length).toBeGreaterThan(0);
    expect(events).toEqual(["session", "start", "google", "callback", "exchange", "session"]);
    expect(await page.evaluate(slot => sessionStorage.getItem(slot) === null, pending)).toBe(true);
    expect(await page.evaluate(() => document.cookie)).not.toContain(cookie);
    const stored = (await page.context().cookies(baseURL)).find(c => c.name === cookie);
    expect(stored?.httpOnly && stored.secure && stored.sameSite === "Lax").toBe(true);
    if (remember) expect(Math.abs(stored!.expires - Date.now() / 1000 - 30 * 86400)).toBeLessThan(60);
    else expect(stored!.expires).toBe(-1);
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(map(page)).toBeVisible();
    expect(events.slice(6)).toEqual(["session"]);
    await page.getByRole("button", { name: "로그아웃", exact: true }).click();
    await expect(login(page)).toBeVisible();
    expect((await page.context().cookies(baseURL)).some(c => c.name === cookie)).toBe(false);
    const before = reads.length;
    await page.reload({ waitUntil: "domcontentloaded" });
    await expect(login(page)).toBeVisible();
    expect(events.slice(7)).toEqual(["logout", "session"]);
    expect(reads).toHaveLength(before);
  });
}

test("콜백이 15분을 넘기면 교환하지 않고 다시 로그인을 기다린다", async ({ page, baseURL }) => {
  const now = Date.now();
  await page.clock.setFixedTime(now);
  const { approve, events, reads } = await signIn(page, baseURL!, true);
  await page.clock.setFixedTime(now + 15 * 60_000 + 1);
  await approve.click();
  await expect(page.getByRole("status")).toContainText("로그인을 완료하지 못했습니다");
  expect(new URL(page.url()).hash).toBe("");
  expect(await page.evaluate(slot => sessionStorage.getItem(slot) === null, pending)).toBe(true);
  expect(events).toEqual(["session", "start", "google", "callback"]);
  expect(reads).toHaveLength(0);
});

test("교환이 성공해도 세션 쿠키가 없으면 자료를 읽지 않는다", async ({ page, baseURL }) => {
  const { approve, events, reads } = await signIn(page, baseURL!, false, true);
  await approve.click();
  await expect(login(page)).toBeVisible();
  expect(events.slice(3)).toEqual(["callback", "exchange", "session"]);
  expect(reads).toHaveLength(0);
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
});

test("유지 쿠키가 남아 있어도 서버에서 만료되면 공유 지도가 다시 열리지 않는다", async ({ page, baseURL }) => {
  const { approve, events, reads, expire } = await signIn(page, baseURL!, true);
  await approve.click();
  await expect(map(page)).toBeVisible();
  expect(reads.length).toBeGreaterThan(0);
  const before = reads.length;
  expire();
  await page.reload({ waitUntil: "domcontentloaded" });
  await expect(login(page)).toBeVisible();
  expect((await page.context().cookies(baseURL)).some(c => c.name === cookie)).toBe(true);
  expect(events.slice(6)).toEqual(["session"]);
  expect(reads).toHaveLength(before);
  await expect(page.locator(".maplibregl-canvas")).toHaveCount(0);
});

for (const from of ["검색 결과의 장소", "산에서 연 산길"]) test(`만료된 뒤 다시 로그인하면 보던 상세가 열린다 / ${from}`, async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { approve, expire } = await signIn(page, baseURL!, true);
  await approve.click();
  await expect(map(page)).toBeVisible();
  if (from === "산에서 연 산길") await page.getByRole("button", { name: /30번 길/ }).click();
  else {
    await page.getByRole("searchbox").fill("가평");
    await page.getByRole("region", { name: "검색 결과" }).getByRole("button", { name: /가평숲자연휴양림/ }).click();
  }
  const detail = page.getByRole("heading", { name: from === "산에서 연 산길" ? "정릉탐방안내소 출발" : "가평숲자연휴양림" });
  await expect(detail).toBeVisible();
  await expect(page).toHaveURL(from === "산에서 연 산길" ? /course=/ : /place=/);
  const address = page.url();
  expire();
  const refuse = (route: Route) => route.fulfill({ status: 401 });
  await page.route("**/v1/public/**", refuse);
  // 새 자료를 묻게 한다. 움직이던 지도가 먼저 물었으면 이미 만료 화면이다.
  await page.getByRole("button", { name: "지질명소", exact: true }).click({ timeout: 3000 }).catch(() => {});
  await expect(page.getByText("로그인이 만료됐습니다")).toBeVisible();
  await expect.poll(() => page.evaluate(() => (history.state as { ktBack?: { above: number } } | null)?.ktBack?.above ?? 0)).toBe(0);
  await page.unroute("**/v1/public/**", refuse);
  await login(page).click();
  await approve.click();
  await expect(detail).toBeVisible();
  await expect(page).toHaveURL(address);
});
