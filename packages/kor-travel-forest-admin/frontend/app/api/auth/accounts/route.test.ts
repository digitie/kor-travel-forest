import { mkdtempSync, readFileSync, rmSync } from "node:fs";
import { randomUUID } from "node:crypto";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { hashAdminPassword } from "@kor-travel/ui/admin-password";
import { createPasswordRotation, initializePasswordStore } from "@kor-travel/ui/admin-password-rotation";
import { NextRequest } from "next/server";
import { afterEach, beforeAll, beforeEach, expect, it, vi } from "vitest";

import { GET as admin } from "@/app/api/admin/me/route";
import { GET as forest } from "@/app/api/forest/[...path]/route";
import { GET as ops } from "@/app/api/ops/[...path]/route";
import { POST as liveTicket } from "@/app/api/ops/live-ticket/route";
import { GET as release } from "@/app/api/release/route";
import { proxy } from "@/proxy";
import { POST as login } from "../login/route";
import { GET as readPassword, POST as changePassword } from "../password/route";
import { GET, POST } from "./route";

const origin = "https://admin.test";
const first = "first-admin";
const password = randomUUID();
let hash: string;
let directory: string;
let path: string;
let sent: { url: string; headers: Headers; body: string }[];
let client = 0;

beforeAll(async () => { hash = await hashAdminPassword(password, 100_000); });
beforeEach(() => {
  client += 1;
  directory = mkdtempSync(join(tmpdir(), "accounts-"));
  path = join(directory, "password.sqlite");
  initializePasswordStore(path, first);
  sent = [];
  for (const [name, value] of Object.entries({
    FOREST_UI_USER: first, FOREST_UI_PASSWORD: hash, FOREST_UI_PASSWORD_DB: path,
    FOREST_UI_SESSION_SECRET: randomUUID() + randomUUID(), FOREST_UI_PUBLIC_ORIGINS: origin, FOREST_UI_TRUSTED_PROXY_HOPS: "1",
    FOREST_ADMIN_WRITE_TOKEN: "t".repeat(40), FOREST_API_INTERNAL_URL: "http://backend.test",
  })) vi.stubEnv(name, value);
  vi.stubGlobal("fetch", vi.fn(async (url: URL | string, init: RequestInit = {}) => {
    sent.push({ url: String(url), headers: new Headers(init.headers), body: String(init.body ?? "") });
    return Response.json({});
  }));
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  rmSync(directory, { recursive: true, force: true });
});

function request(url: string, cookie = "", body?: object) {
  return new NextRequest(origin + url, {
    method: body ? "POST" : "GET",
    headers: { cookie, origin, "content-type": "application/json", "x-forwarded-for": `203.0.113.${client}` },
    body: body && JSON.stringify(body),
  });
}
const signIn = (username: string, value: string) => login(request("/api/auth/login", "", { username, password: value, next: "/collections" }));
const cookieOf = (response: Response) => response.headers.get("set-cookie")!.split(";")[0]!;
const manage = (cookie: string, body: object, current: string = password) =>
  POST(request("/api/auth/accounts", cookie, { ...body, current_password: current }));
/** 관리 API를 불러 백엔드가 받은 작업자 이름과 권한을 돌려준다. */
async function call(cookie: string) {
  sent = [];
  const response = await admin(request("/api/admin/me", cookie));
  const headers = sent.at(-1)?.headers;
  return [response.status, headers?.get("x-forest-admin-actor") ?? null, headers?.get("x-forest-admin-roles") ?? null];
}
/** 백엔드를 부르는 나머지 route. */
async function others(cookie: string) {
  sent = [];
  const ticket = request("/api/ops/live-ticket", cookie, {});
  const responses = [
    await ops(request("/api/ops/overview", cookie), { params: Promise.resolve({ path: ["overview"] }) }),
    await forest(request("/api/forest/forest/providers", cookie), { params: Promise.resolve({ path: ["forest", "providers"] }) }),
    await release(request("/api/release", cookie)),
    await liveTicket(ticket),
  ];
  return responses.map(response => response.status);
}
async function create(owner: string, username: string, roles: string[]) {
  const response = await manage(owner, { action: "create", username, roles });
  expect(response.status).toBe(200);
  return ((await response.json()) as { temporary: string }).temporary;
}
async function activate(username: string, temporary: string) {
  const next = randomUUID();
  const cookie = cookieOf(await signIn(username, temporary));
  const { version } = await (await readPassword(request("/api/auth/password", cookie))).json();
  const changed = await changePassword(request("/api/auth/password", cookie, {
    current_password: temporary, new_password: next, expected_version: version,
  }));
  expect(changed.status).toBe(200);
  return next;
}

it("지금 쓰는 계정이 첫 관리자이고 더한 계정의 이름과 권한이 백엔드로 간다", async () => {
  const owner = cookieOf(await signIn(first, password));
  expect(await call(owner)).toEqual([200, first, "admin,operator"]);
  const list = await (await GET(request("/api/auth/accounts", owner))).json();
  expect(list).toMatchObject({ state: "ready", roles: ["admin", "operator"], accounts: [{ username: first, first: true, self: true }] });

  const temporary = await create(owner, "second", ["operator"]);
  const signed = await signIn("second", temporary);
  expect(await signed.json()).toEqual({ ok: true, next: "/password" });
  const waiting = cookieOf(signed);
  // 임시 비밀번호를 바꾸기 전에는 비밀번호 화면만 열린다.
  expect(await call(waiting)).toEqual([403, null, null]);
  expect(await others(waiting)).toEqual([403, 403, 403, 403]);
  expect(sent).toEqual([]);
  expect((await proxy(request("/collections", waiting))).headers.get("location")).toContain("/password");
  expect((await proxy(request("/password", waiting))).headers.get("location")).toBeNull();

  const next = await activate("second", temporary);
  const operator = cookieOf(await signIn("second", next));
  expect(await call(operator)).toEqual([200, "second", "operator"]);
  // 운영 작업의 기록도 계정마다 다른 이름과 소유자로 남는다.
  const consoleOf = async (cookie: string) => {
    expect((await others(cookie)).slice(0, 3)).toEqual([200, 200, 200]);
    const headers = sent.find(({ url }) => url.includes("/v1/ops/overview"))!.headers;
    return ["actor-name", "roles", "actor"].map(name => headers.get(`x-forest-admin-${name}`));
  };
  const [name, roles, subject] = await consoleOf(operator);
  expect([name, roles]).toEqual(["second", "operator"]);
  const ownerConsole = await consoleOf(owner);
  expect(ownerConsole.slice(0, 2)).toEqual([first, "admin,operator"]);
  expect(ownerConsole[2]).not.toBe(subject);
  expect((await GET(request("/api/auth/accounts", operator))).status).toBe(403);
  expect((await manage(operator, { action: "create", username: "third", roles: ["admin"] }, next)).status).toBe(403);
  expect(await call(owner)).toEqual([200, first, "admin,operator"]);
}, 20_000);

it("권한을 바꾸거나 계정을 멈추면 다음 요청부터 적용한다", async () => {
  const owner = cookieOf(await signIn(first, password));
  const next = await activate("second", await create(owner, "second", ["operator"]));
  const other = cookieOf(await signIn("second", next));
  expect((await manage(owner, { action: "set_roles", username: "second", roles: ["admin", "operator"] })).status).toBe(200);
  expect(await call(other)).toEqual([200, "second", "admin,operator"]);
  expect((await manage(owner, { action: "disable", username: "second" }, "wrong-password")).status).toBe(403);
  expect(await call(other)).toEqual([200, "second", "admin,operator"]);
  expect((await manage(owner, { action: "disable", username: "second" })).status).toBe(200);
  expect(await call(other)).toEqual([401, null, null]);
  expect(await others(other)).toEqual([401, 401, 401, 401]);
  expect((await signIn("second", next)).status).toBe(401);
  expect((await manage(owner, { action: "disable", username: first })).status).toBe(409);
}, 20_000);

it("임시 비밀번호는 로그인 기록과 저장소에 남지 않는다", async () => {
  const owner = cookieOf(await signIn(first, password));
  const temporary = await create(owner, "second", ["operator"]);
  await signIn("second", temporary);
  expect(sent.length).toBeGreaterThan(0);
  expect(sent.map(({ body }) => body).join()).not.toContain(temporary);
  expect(readFileSync(path).includes(temporary)).toBe(false);
  const listed = await (await GET(request("/api/auth/accounts", owner))).text();
  expect(listed).not.toContain(temporary);
  expect(listed).not.toContain("pbkdf2");
}, 20_000);

it("이전 버전으로 되돌려도 첫 계정의 비밀번호와 로그인 시각이 그대로다", async () => {
  // 이전 버전이 저장소를 읽던 방법. 변경 시각이 같아야 남아 있던 세션도 유지된다.
  const before = () => createPasswordRotation({ path, actor: first, bootstrapHash: hash });
  expect(before().changedAt()).toBeNull();
  const owner = cookieOf(await signIn(first, password));
  await create(owner, "second", ["operator"]);
  expect(await before().verify(password)).toBe(true);
  expect(before().changedAt()).toBeNull();
}, 20_000);

it("저장소를 켜지 않아도 첫 계정으로 로그인되고 계정은 더하지 못한다", async () => {
  vi.stubEnv("FOREST_UI_PASSWORD_DB", undefined);
  const owner = cookieOf(await signIn(first, password));
  expect(await call(owner)).toEqual([200, first, "admin,operator"]);
  expect(await (await GET(request("/api/auth/accounts", owner))).json()).toMatchObject({ state: "unconfigured" });
  expect((await manage(owner, { action: "create", username: "second", roles: ["operator"] })).status).toBeGreaterThanOrEqual(400);
});

it("저장소를 읽지 못하면 권한을 짐작하지 않고 503으로 답한다", async () => {
  const owner = cookieOf(await signIn(first, password));
  vi.stubEnv("FOREST_UI_PASSWORD_DB", join(directory, "missing.sqlite"));
  expect(await call(owner)).toEqual([503, null, null]);
  expect(await others(owner)).toEqual([503, 503, 503, 503]);
  expect(sent).toEqual([]);
});
