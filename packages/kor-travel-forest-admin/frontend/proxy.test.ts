import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { proxy } from "./proxy";

function request(path: string, method = "GET") {
  return new NextRequest(`https://forest-public.digitie.mywire.org${path}`, { method, headers: { cookie: "kor_travel_forest_admin_session=old-admin-cookie" } });
}
afterEach(() => vi.unstubAllEnvs());
describe("공개 유가 전용 실행", () => {
  it("루트는 공개 지도로 rewrite하며 지도 자산과 BFF만 허용한다", () => {
    vi.stubEnv("FOREST_UI_MODE", "public");
    expect(proxy(request("/?product=B027")).headers.get("x-middleware-rewrite")).toBe("https://forest-public.digitie.mywire.org/public/forest?product=B027");
    for (const path of ["/public/forest", "/api/public/forest/places", "/_next/static/test.js", "/maplibre/maplibre-gl-worker.mjs", "/fuel-brands/sk.gif", "/favicon.ico"]) {
      expect(proxy(request(path)).headers.get("x-middleware-next")).toBe("1");
    }
  });
  it("지역별 통계는 /statistics로 열고 query를 유지한다", () => {
    vi.stubEnv("FOREST_UI_MODE", "public");
    expect(proxy(request("/statistics?scope=sido&product=D047")).headers.get("x-middleware-rewrite")).toBe("https://forest-public.digitie.mywire.org/public/forest/statistics?scope=sido&product=D047");
    expect(proxy(request("/public/forest/statistics")).headers.get("x-middleware-next")).toBe("1");
    expect(proxy(request("/statistics", "POST")).status).toBe(405);
    for (const path of ["/statistics/x", "/fuel/statistics", "/public/forest/statistics/x"]) expect(proxy(request(path)).status).toBe(404);
  });
  it("관리자 cookie가 있어도 관리자·인증·범용 API와 쓰기를 열지 않는다", () => {
    vi.stubEnv("FOREST_UI_MODE", "public");
    for (const path of ["/login", "/fuel", "/api/auth/login", "/api/forest/forest/fuel/stations", "/api/admin/place-locations"]) expect(proxy(request(path)).status).toBe(404);
    expect(proxy(request("/api/public/forest/places", "POST")).status).toBe(405);
    expect(proxy(request("/", "POST")).status).toBe(405);
  });
  it("주변 유가 BFF는 POST와 OPTIONS만 허용한다", () => {
    vi.stubEnv("FOREST_UI_MODE", "public");
    const path = "/api/public/forest/nearby";
    for (const method of ["POST", "OPTIONS"]) expect(proxy(request(path, method)).headers.get("x-middleware-next")).toBe("1");
    for (const method of ["GET", "HEAD", "PUT"]) {
      const response = proxy(request(path, method));
      expect(response.status).toBe(405);
      expect(response.headers.get("allow")).toBe("POST, OPTIONS");
    }
  });
  it("기존 관리자 실행의 로그인 전환은 유지한다", () => {
    vi.stubEnv("FOREST_UI_MODE", "admin");
    const result = proxy(new NextRequest("https://forest.test/fuel"));
    expect(result.status).toBe(307);
    expect(result.headers.get("location")).toContain("/login?next=");
  });
});
