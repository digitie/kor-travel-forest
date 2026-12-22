import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { createSessionValue } from "@/lib/session";
import { GET } from "./route";

const saved = { password: process.env.FOREST_UI_PASSWORD, secret: process.env.FOREST_UI_SESSION_SECRET };
async function protectedRequest(path: string) { process.env.FOREST_UI_PASSWORD = "password"; process.env.FOREST_UI_SESSION_SECRET = "s".repeat(32); const cookie = await createSessionValue("admin"); return new NextRequest(`http://forest.test/api/forest/${path}`, { headers: { cookie: `kor_travel_forest_admin_session=${cookie}` } }); }

afterEach(() => { process.env.FOREST_UI_PASSWORD = saved.password; process.env.FOREST_UI_SESSION_SECRET = saved.secret; vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

describe("GET /api/forest/[...path]", () => {
  it("세션 없는 요청은 401로, 비허용 path는 404로 막는다", async () => {
    expect((await GET(new NextRequest("http://forest.test/api/forest/forest/statistics"), { params: Promise.resolve({ path: ["forest", "statistics"] }) })).status).toBe(401);
    expect((await GET(await protectedRequest("admin/collect"), { params: Promise.resolve({ path: ["admin", "collect"] }) })).status).toBe(404);
  });
  it("허용한 읽기 path의 query만 backend /v1에 전달한다", async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ items: [] }), { status: 429, headers: { "content-type": "application/json", "retry-after": "30" } })); vi.stubGlobal("fetch", fetchMock);
    const request = await protectedRequest("forest/highways/traffic?route_no=1&route_no=10");
    const response = await GET(request, { params: Promise.resolve({ path: ["forest", "highways", "traffic"] }) });
    expect(response.status).toBe(429); expect(response.headers.get("retry-after")).toBe("30"); expect(String(fetchMock.mock.calls[0][0])).toContain("/v1/forest/highways/traffic?route_no=1&route_no=10");
  });
  it("장소 지도 조회에만 쓰기 토큰이 아닌 파생 증명을 붙이고, 짧은 토큰이면 아무것도 보내지 않는다", async () => {
    const token = "t".repeat(40);
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", token);
    const fetchMock = vi.fn().mockImplementation(async (target: string | URL) => new Response("{}", { status: 200, headers: { "content-type": "application/json", ...(String(target).includes("features/places") ? { "x-limit-applied": "1000" } : {}) } })); vi.stubGlobal("fetch", fetchMock);
    const places = await GET(await protectedRequest("forest/features/places?kinds=rail_station"), { params: Promise.resolve({ path: ["forest", "features", "places"] }) });
    const traffic = await GET(await protectedRequest("forest/highways/traffic"), { params: Promise.resolve({ path: ["forest", "highways", "traffic"] }) });
    // 적용 limit header는 있으면 그대로 넘기고, 없는 경로에는 빈 값도 만들지 않는다.
    expect(places.headers.get("x-limit-applied")).toBe("1000"); expect(traffic.headers.has("x-limit-applied")).toBe(false);
    const sent = fetchMock.mock.calls.map(call => new Headers((call[1] as RequestInit).headers));
    // backend admin_lane_proof와 같은 HMAC-SHA256(token, "places-admin-lane").
    const { createHmac } = await import("node:crypto");
    expect(sent[0].get("x-forest-places-lane")).toBe(createHmac("sha256", token).update("places-admin-lane").digest("hex"));
    expect(sent[1].get("x-forest-places-lane")).toBeNull();
    expect(places.headers.has("x-forest-places-lane")).toBe(false);
    // 쓰기 토큰 자체는 어느 요청에도 실리지 않고, 응답에도 없다.
    for (const headers of sent) { expect(headers.get("x-forest-admin-token")).toBeNull(); expect([...headers.values()].join(" ")).not.toContain(token); }
    expect([...places.headers.values()].join(" ")).not.toContain(createHmac("sha256", token).update("places-admin-lane").digest("hex"));
    for (const short of ["", "s".repeat(31)]) {
      vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", short);
      await GET(await protectedRequest("forest/features/places?kinds=rail_station"), { params: Promise.resolve({ path: ["forest", "features", "places"] }) });
      expect(new Headers((fetchMock.mock.calls.at(-1)![1] as RequestInit).headers).has("x-forest-places-lane")).toBe(false);
    }
  });
  it("브라우저가 취소한 지도 조회는 upstream fetch도 끊고, 상한 timer는 그대로 둔다", async () => {
    let upstreamSignal: AbortSignal | undefined;
    const fetchMock = vi.fn((_target: URL, init: RequestInit) => {
      upstreamSignal = init.signal ?? undefined;
      return new Promise<Response>((_resolve, reject) => {
        init.signal?.addEventListener("abort", () => reject(init.signal?.reason), { once: true });
      });
    });
    vi.stubGlobal("fetch", fetchMock);
    const browser = new AbortController();
    const session = await protectedRequest("forest/features/places?kinds=rail_station&limit=300");
    const request = new NextRequest(session.url, { headers: session.headers, signal: browser.signal });
    const pending = GET(request, { params: Promise.resolve({ path: ["forest", "features", "places"] }) });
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
      const pending = GET(await protectedRequest("forest/features/places?kinds=rail_station"), { params: Promise.resolve({ path: ["forest", "features", "places"] }) });
      for (let turn = 0; turn < 1000 && !fetchMock.mock.calls.length; turn += 1) await new Promise(resolve => setImmediate(resolve));
      expect(fetchMock).toHaveBeenCalledTimes(1);
      await vi.advanceTimersByTimeAsync(29_999);
      expect(upstreamSignal?.aborted).toBe(false);
      await vi.advanceTimersByTimeAsync(1);
      expect(upstreamSignal?.aborted).toBe(true);
      expect((await pending).status).toBe(502);
    } finally { vi.useRealTimers(); }
  });
  it.each(["airports", "flights/status", "forest/collector-status"])("공항·항공 읽기 %s도 인증이 필요하다", async (path) => {
    const fetchMock = vi.fn().mockResolvedValue(new Response("{}")); vi.stubGlobal("fetch", fetchMock);
    const context = { params: Promise.resolve({ path: path.split("/") }) };
    expect((await GET(new NextRequest(`http://forest.test/api/forest/${path}`), context)).status).toBe(401);
    expect(fetchMock).not.toHaveBeenCalled();
    expect((await GET(await protectedRequest(path), context)).status).toBe(200);
    expect(String(fetchMock.mock.calls[0][0])).toContain(`/v1/${path}`);
  });
});

describe("새 역·지역 평균 읽기의 인증된 중계",()=>{
 it.each(["forest/fuel/regions","forest/rail/stations","forest/rail/stations/274/timetable","forest/bus/terminals?q=수지&limit=100&cursor=abc%2F%3D"])("%s는 인증 후 GET으로 중계한다",async path=>{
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
