import { NextRequest } from "next/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { adminSession } from "@/lib/session";
import { GET as getMe } from "../me/route";
import { GET as getEvents } from "../auth-events/route";
import { GET, PATCH } from "./route";

const TOKEN = "w".repeat(40);

async function request(method: string, url: string, { origin = "http://forest.test", body, authorized = true, extra = {} }:
  { origin?: string; body?: object; authorized?: boolean; extra?: Record<string, string> } = {}) {
  const cookie = authorized ? await adminSession().issue("admin") : "";
  return new NextRequest(`http://forest.test${url}`, { method,
    headers: { origin, cookie: `kor_travel_forest_admin_session=${cookie}`, ...(body ? { "content-type": "application/json" } : {}), ...extra },
    ...(body ? { body: JSON.stringify(body) } : {}) });
}

beforeEach(() => {
  vi.stubEnv("FOREST_UI_PASSWORD", "password");
  vi.stubEnv("FOREST_UI_SESSION_SECRET", "s".repeat(32));
  vi.stubEnv("FOREST_UI_PUBLIC_ORIGIN", "http://forest.test");
  vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", TOKEN);
  vi.stubEnv("FOREST_API_INTERNAL_URL", "http://api.internal:12402");
});
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

describe("관리 설정 BFF", () => {
  it("세션·origin·JSON 없이 중계하지 않는다", async () => {
    const fetchMock = vi.fn(); vi.stubGlobal("fetch", fetchMock);
    expect((await GET(await request("GET", "/api/admin/settings", { authorized: false }))).status).toBe(401);
    expect((await PATCH(await request("PATCH", "/api/admin/settings", { origin: "https://elsewhere.test", body: {} }))).status).toBe(403);
    expect((await PATCH(await request("PATCH", "/api/admin/settings"))).status).toBe(415);
    vi.stubEnv("FOREST_ADMIN_WRITE_TOKEN", "short");
    expect((await GET(await request("GET", "/api/admin/settings"))).status).toBe(503);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("토큰·로그인한 계정의 이름과 권한을 BFF가 직접 싣고 브라우저의 역할 헤더는 버린다", async () => {
    const fetchMock = vi.fn(async () => Response.json({ provider_keys: [] }));
    vi.stubGlobal("fetch", fetchMock);
    const response = await PATCH(await request("PATCH", "/api/admin/settings", {
      body: { provider_keys: { kex_ex_api_key: "new-key-1234" } }, extra: { "x-forest-admin-roles": "viewer", "x-forest-admin-actor": "someone" },
    }));
    expect(response.status).toBe(200);
    expect(response.headers.get("cache-control")).toBe("no-store, private");
    const [target, init] = fetchMock.mock.calls[0] as unknown as [URL, RequestInit & { headers: Record<string, string> }];
    expect(String(target)).toBe("http://api.internal:12402/v1/admin/settings");
    expect(init.method).toBe("PATCH");
    expect(init.headers["x-forest-admin-token"]).toBe(TOKEN);
    expect(init.headers["x-kor-travel-forest-admin-proxy-secret"]).toBe(TOKEN);
    expect(init.headers["x-forest-admin-actor"]).toBe("admin");
    expect(init.headers["x-forest-admin-roles"]).toBe("admin,operator");
    expect(JSON.parse(String(init.body))).toEqual({ provider_keys: { kex_ex_api_key: "new-key-1234" } });
  });

  it("me·로그인 기록은 GET 중계이고 쿼리를 그대로 넘긴다", async () => {
    const fetchMock = vi.fn(async () => Response.json({}));
    vi.stubGlobal("fetch", fetchMock);
    await getMe(await request("GET", "/api/admin/me"));
    await getEvents(await request("GET", "/api/admin/auth-events?limit=20&before_id=9"));
    const targets = fetchMock.mock.calls.map(call => String((call as unknown as [URL])[0]));
    expect(targets).toEqual(["http://api.internal:12402/v1/admin/me", "http://api.internal:12402/v1/admin/auth-events?limit=20&before_id=9"]);
  });
});
