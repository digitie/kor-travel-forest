import { NextRequest } from "next/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { adminSession, SESSION_COOKIE } from "@/lib/session";
import { proxy } from "./proxy";

const open = (path: string, cookie = "") => proxy(new NextRequest(`https://forest.test${path}`, { headers: { cookie } }));
const passed = (response: Response) => response.headers.get("x-middleware-next") === "1";

beforeEach(() => {
  vi.stubEnv("FOREST_UI_USER", "admin");
  vi.stubEnv("FOREST_UI_SESSION_SECRET", "s".repeat(32));
});
afterEach(() => vi.unstubAllEnvs());

it.each(["", `${SESSION_COOKIE}=value`])("유효한 세션이 없는 화면 요청(%s)은 원래 주소를 담아 로그인으로 보낸다", async (cookie) => {
  const result = await open("/forests/recreation?q=숲", cookie);
  expect(result.status).toBe(307);
  const location = new URL(result.headers.get("location")!);
  expect(location.pathname).toBe("/login");
  expect(location.searchParams.get("next")).toBe("/forests/recreation?q=%EC%88%B2");
});

it("로그인했으면 화면을 열고, 로그인 화면에서는 가려던 화면으로 보낸다", async () => {
  const cookie = `${SESSION_COOKIE}=${await adminSession().issue("admin")}`;
  expect(passed(await open("/", cookie))).toBe(true);
  const login = await open("/login?next=/ops", cookie);
  expect(login.headers.get("location")).toBe("https://forest.test/ops");
  await adminSession().revoke(cookie.slice(SESSION_COOKIE.length + 1));
  expect((await open("/", cookie)).status).toBe(307);
});

it("로그인 화면, API, 정적 파일은 세션 없이 넘긴다", async () => {
  for (const path of ["/login", "/api/auth/login", "/_next/static/test.js"]) expect(passed(await open(path))).toBe(true);
});
