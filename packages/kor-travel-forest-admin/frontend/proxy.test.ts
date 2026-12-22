import { NextRequest } from "next/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { proxy } from "./proxy";

function request(path: string, method = "GET") {
  return new NextRequest(`https://fuel.digitie.mywire.org${path}`, { method, headers: { cookie: "kor_travel_forest_admin_session=old-admin-cookie" } });
}
afterEach(() => vi.unstubAllEnvs());
describe("공개 유가 전용 실행", () => {
  it("루트는 공개 지도로 rewrite하며 지도 자산과 BFF만 허용한다", () => {
    vi.stubEnv("FOREST_UI_MODE", "fuel");
    expect(proxy(request("/?product=B027")).headers.get("x-middleware-rewrite")).toBe("https://fuel.digitie.mywire.org/public/fuel?product=B027");
    for (const path of ["/public/fuel", "/api/public/fuel/places", "/_next/static/test.js", "/maplibre/maplibre-gl-worker.mjs", "/fuel-brands/sk.gif", "/favicon.ico"]) {
      expect(proxy(request(path)).headers.get("x-middleware-next")).toBe("1");
    }
  });
  it("지역별 통계는 /statistics로 열고 query를 유지한다", () => {
    vi.stubEnv("FOREST_UI_MODE", "fuel");
    expect(proxy(request("/statistics?scope=sido&product=D047")).headers.get("x-middleware-rewrite")).toBe("https://fuel.digitie.mywire.org/public/fuel/statistics?scope=sido&product=D047");
    expect(proxy(request("/public/fuel/statistics")).headers.get("x-middleware-next")).toBe("1");
    expect(proxy(request("/statistics", "POST")).status).toBe(405);
    for (const path of ["/statistics/x", "/fuel/statistics", "/public/fuel/statistics/x"]) expect(proxy(request(path)).status).toBe(404);
  });
  it("관리자 cookie가 있어도 관리자·인증·범용 API와 쓰기를 열지 않는다", () => {
    vi.stubEnv("FOREST_UI_MODE", "fuel");
    for (const path of ["/login", "/fuel", "/api/auth/login", "/api/forest/forest/fuel/stations", "/api/admin/place-locations"]) expect(proxy(request(path)).status).toBe(404);
    expect(proxy(request("/api/public/fuel/places", "POST")).status).toBe(405);
    expect(proxy(request("/", "POST")).status).toBe(405);
  });
  it("주변 유가 BFF는 POST와 OPTIONS만 허용한다", () => {
    vi.stubEnv("FOREST_UI_MODE", "fuel");
    const path = "/api/public/fuel/nearby";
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

describe("공개 전기차 지도", () => {
  it("관리자 쿠키와 무관하게 루트·정적 자산·충전소 조회만 연다", () => {
    vi.stubEnv("FOREST_UI_MODE", "ev");
    expect(proxy(request("/")).headers.get("x-middleware-rewrite")).toMatch(/\/public\/ev$/);
    for (const path of ["/login", "/admin", "/ev-stations", "/api/auth/login", "/api/forest/forest/ev/stations",
      "/api/public/fuel/places", "/v1/service/exports/ev-stations", "/api/public/ev/stations/A/collect",
      "/api/public/ev/stations/%2f", "/public/fuel", "/_next/image", "/_next/data/build/admin.json"]) {
      expect(proxy(request(path)).status).toBe(404);
    }
    for (const path of ["/public/ev", "/_next/static/chunks/map.js", "/maplibre/maplibre-gl-worker.mjs", "/api/public/ev/stations/A_01"]) {
      expect(proxy(request(path)).headers.get("x-middleware-next")).toBe("1");
    }
    for (const method of ["GET", "HEAD", "OPTIONS"]) expect(proxy(request("/api/public/ev/stations", method)).status).toBe(200);
    for (const path of ["/", "/api/public/ev/stations"]) expect(proxy(request(path, "POST")).status).toBe(405);
  });
});
