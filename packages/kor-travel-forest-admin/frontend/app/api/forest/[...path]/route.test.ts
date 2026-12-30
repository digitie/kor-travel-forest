import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { adminSession } from "@/lib/session";
import { GET } from "./route";

const saved = { password: process.env.FOREST_UI_PASSWORD, secret: process.env.FOREST_UI_SESSION_SECRET };
async function protectedRequest(path: string) { process.env.FOREST_UI_PASSWORD = "password"; process.env.FOREST_UI_SESSION_SECRET = "s".repeat(32); vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "t".repeat(40)); const cookie = await adminSession().issue("admin"); return new NextRequest(`http://forest.test/api/forest/${path}`, { headers: { cookie: `kor_travel_forest_admin_session=${cookie}` } }); }

afterEach(() => { process.env.FOREST_UI_PASSWORD = saved.password; process.env.FOREST_UI_SESSION_SECRET = saved.secret; vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

describe("GET /api/forest/[...path]", () => {
  it("세션 없는 요청은 401로, 비허용 path는 404로 막는다", async () => {
    expect((await GET(new NextRequest("http://forest.test/api/forest/forest/providers"), { params: Promise.resolve({ path: ["forest", "providers"] }) })).status).toBe(401);
    expect((await GET(await protectedRequest("admin/collect"), { params: Promise.resolve({ path: ["admin", "collect"] }) })).status).toBe(404);
  });
  it("허용한 읽기 path의 query만 backend /v1에 전달한다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] }), { status: 429, headers: { "content-type": "application/json", "retry-after": "30" } })); vi.stubGlobal("fetch", fetchMock);
    const request = await protectedRequest("forest/source-features/krmount_points?q=a&q=b");
    const response = await GET(request, { params: Promise.resolve({ path: ["forest", "source-features", "krmount_points"] }) });
    expect(response.status).toBe(429); expect(response.headers.get("retry-after")).toBe("30"); expect(String(fetchMock.mock.calls[0][0])).toContain("/v1/forest/source-features/krmount_points?q=a&q=b");
  });
  it("로그인한 계정의 권한과 토큰을 서버가 직접 싣는다", async () => {
    const fetchMock = vi.fn().mockImplementation(async () => new Response("{}")); vi.stubGlobal("fetch", fetchMock);
    const path = ["forest", "source-features", "krmount_points"];
    const session = await protectedRequest(path.join("/"));
    session.headers.set("x-forest-admin-token", "browser"); session.headers.set("x-forest-admin-roles", "viewer");
    await GET(session, { params: Promise.resolve({ path }) });
    const sent = new Headers((fetchMock.mock.calls[0][1] as RequestInit).headers);
    expect(sent.get("x-forest-admin-token")).toBe("t".repeat(40));
    expect(sent.get("x-forest-admin-roles")).toContain("admin");
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "");
    expect((await GET(session, { params: Promise.resolve({ path }) })).status).toBe(503);
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect((await GET(session, { params: Promise.resolve({ path: ["forest", "providers"] }) })).status).toBe(503);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
  it("연결하지 못하면 백엔드에 보낸 요청 번호를 답에 싣고, redirect는 따라가지 않는다", async () => {
    const fetchMock = vi.fn().mockRejectedValue(new TypeError("fetch failed")); vi.stubGlobal("fetch", fetchMock);
    const response = await GET(await protectedRequest("forest/providers"), { params: Promise.resolve({ path: ["forest", "providers"] }) });
    const init = fetchMock.mock.calls[0][1] as RequestInit;
    const sent = new Headers(init.headers).get("x-request-id");
    expect(init.redirect).toBe("error"); expect(response.status).toBe(502); expect(sent).toMatch(/^[0-9a-f-]{36}$/);
    expect(response.headers.get("x-request-id")).toBe(sent); expect((await response.json()).request_id).toBe(sent);
  });
  it("브라우저가 취소한 조회는 upstream fetch도 끊고, 상한 timer는 그대로 둔다", async () => {
    let upstreamSignal: AbortSignal | undefined;
    const fetchMock = vi.fn((_target: URL, init: RequestInit) => {
      upstreamSignal = init.signal ?? undefined;
      return new Promise<Response>((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const browser = new AbortController();
    const session = await protectedRequest("forest/source-features/krmount_points?limit=300");
    const request = new NextRequest(session.url, { headers: session.headers, signal: browser.signal });
    const pending = GET(request, { params: Promise.resolve({ path: ["forest", "source-features", "krmount_points"] }) });
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    expect(upstreamSignal?.aborted).toBe(false);
    browser.abort();
    expect(upstreamSignal?.aborted).toBe(true);
    // 끊긴 브라우저에는 보낼 곳이 없지만 handler는 예외 없이 끝난다(502 JSON).
    expect((await pending).status).toBe(502);
  });
  it("upstream이 헤더를 30초 안에 주지 않으면 브라우저 취소 없이도 끊는다", async () => {
    // vi.waitFor는 가짜 timer를 앞으로 돌리므로 쓰지 않는다. setTimeout만 가짜로 두고 setImmediate로 기다린다.
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      let upstreamSignal: AbortSignal | undefined;
      const fetchMock = vi.fn((_target: URL, init: RequestInit) => {
        upstreamSignal = init.signal ?? undefined;
        return new Promise<Response>((_resolve, reject) => {
          init.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
        });
      });
      vi.stubGlobal("fetch", fetchMock);
      const pending = GET(await protectedRequest("forest/source-features/krmount_points"), { params: Promise.resolve({ path: ["forest", "source-features", "krmount_points"] }) });
      for (const deadline = Date.now() + 4_000; Date.now() < deadline && !fetchMock.mock.calls.length;) await new Promise(resolve => setImmediate(resolve));
      expect(fetchMock).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(29_999);
      expect(upstreamSignal?.aborted).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      expect(upstreamSignal?.aborted).toBe(true);
      expect((await pending).status).toBe(502);
    } finally { vi.useRealTimers(); }
  });
  it.each(["forest/source-features/krmount_courses/274/geometry", "forest/providers"])("저장 자료 읽기 %s도 인증이 필요하다", async (path) => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}")); vi.stubGlobal("fetch", fetchMock);
    const context = { params: Promise.resolve({ path: path.split("/") }) };
    expect((await GET(new NextRequest(`http://forest.test/api/forest/${path}`), context)).status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
    expect((await GET(await protectedRequest(path), context)).status).toBe(200);
    expect(String(fetchMock.mock.calls[0][0])).toContain(`/v1/${path}`);
  });
});

describe("숲·산 원천 읽기의 인증된 중계",()=>{
 it.each(["forest/providers","forest/source-features/krforest_recreation_forests?q=수지&limit=100&cursor=abc%2F%3D"])("%s는 인증 후 GET으로 중계한다",async path=>{
  const fetchMock=vi.fn().mockResolvedValue(new Response('{"items":[]}',{headers:{"content-type":"application/json"}}));vi.stubGlobal("fetch",fetchMock);
  const context={params:Promise.resolve({path:path.split("?")[0].split("/")})};
  expect((await GET(new NextRequest(`http://forest.test/api/forest/${path}`),context)).status).toBe(401);
  expect(fetchMock).not.toHaveBeenCalled();
  const response=await GET(await protectedRequest(path),context);
  expect(response.status).toBe(200);
  const forwarded = new URL(String(fetchMock.mock.calls[0][0]));
  const expected = new URL(`http://test/v1/${path}`);
  expect(forwarded.pathname).toBe(expected.pathname);
  expect([...forwarded.searchParams]).toEqual([...expected.searchParams]);
 });
});
