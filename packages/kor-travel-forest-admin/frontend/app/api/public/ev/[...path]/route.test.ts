import { NextRequest } from "next/server";
import { afterEach, expect, it, vi } from "vitest";
import { GET } from "./route";

function call(path: string, query = "") {
  const request = new NextRequest("https://ev.digitie.mywire.org/api/public/ev/" + path + query, {
    headers: { cookie: "admin=test", authorization: "test", "x-forest-places-lane": "test" },
  });
  return GET(request, { params: Promise.resolve({ path: path.split("/") }) });
}

afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

it("허용된 조회만 게이트웨이로 보내며 쿠키·내부 증명·응답 헤더를 중계하지 않는다", async () => {
  vi.stubEnv("FOREST_UI_MODE", "ev");
  vi.stubEnv("BACKEND_INTERNAL_URL", "http://127.0.0.1:12309");
  const fetcher = vi.fn().mockResolvedValue(Response.json({ items: [] }, { headers: { "set-cookie": "private" } }));
  vi.stubGlobal("fetch", fetcher);
  const query = "?generation=" + "a".repeat(64);
  const result = await call("stations/Ab_01", query);
  expect(await result.json()).toEqual({ items: [] });
  expect(result.headers.has("set-cookie")).toBe(false);
  const [url, init] = fetcher.mock.calls[0];
  expect(String(url)).toBe("http://127.0.0.1:12309/v1/forest/ev/stations/Ab_01" + query);
  expect(init).toMatchObject({ credentials: "omit", redirect: "error", cache: "no-store" });
  expect(init.headers).toEqual({ accept: "application/json", "accept-encoding": "identity" });
});

it("관리자·유가 모드, 잘못된 경로·쿼리와 백엔드 직접 연결을 거절한다", async () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  for (const mode of ["admin", "fuel"]) {
    vi.stubEnv("FOREST_UI_MODE", mode);
    expect((await call("stations")).status).toBe(404);
  }
  vi.stubEnv("FOREST_UI_MODE", "ev");
  for (const path of ["admin", "stations/..", "stations/1/x", "stations/A.B"]) expect((await call(path)).status).toBe(404);
  for (const query of ["limit=1001", "offset=-1", "q=a&q=b", "q=%00", "generation=x", "admin=true",
    "min_latitude=31", "min_longitude=128&max_longitude=127&min_latitude=32&max_latitude=39"]) {
    expect((await call("stations", "?" + query)).status).toBe(422);
  }
  expect((await call("stations/A", "?limit=1")).status).toBe(422);
  vi.stubEnv("BACKEND_INTERNAL_URL", "http://127.0.0.1:12302");
  expect((await call("stations")).status).toBe(502);
  expect(fetcher).not.toHaveBeenCalled();
});

it("409·429·미게시 503을 구분하고 내부 오류의 본문을 숨긴다", async () => {
  vi.stubEnv("FOREST_UI_MODE", "ev");
  vi.stubEnv("BACKEND_INTERNAL_URL", "http://127.0.0.1:12309");
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  for (const status of [409, 429, 503]) {
    fetcher.mockResolvedValueOnce(Response.json({ detail: "숨김", code: "EXPORT_NO_HISTORY" },
      { status, headers: { "retry-after": "60", "set-cookie": "private" } }));
    const result = await call("stations", "?q=서울&min_longitude=124&max_longitude=132&min_latitude=32&max_latitude=40&limit=1000");
    expect(result.status).toBe(status);
    expect(result.headers.has("set-cookie")).toBe(false);
    expect(await result.text()).toBe(status === 503 ? '{"code":"EXPORT_NO_HISTORY"}' : "");
    if (status === 429) expect(result.headers.get("retry-after")).toBe("60");
  }
});
