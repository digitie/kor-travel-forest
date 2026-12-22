import { NextRequest } from "next/server";
import { afterEach, expect, it, vi } from "vitest";
import { POST } from "./route";

const body = JSON.stringify({ latitude: 37.5, longitude: 127, product_code: "D047" });
const request = (payload: string, suffix = "") => new NextRequest("http://fuel.test/api/public/forest/nearby" + suffix, {
  method: "POST", headers: { "content-type": "application/json", cookie: "local-only=1", authorization: "Bearer test-only" }, body: payload,
});
afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

it("좌표는 POST 본문에만 전달하고 브라우저 쿠키를 전달하지 않는다", async () => {
  vi.stubEnv("FOREST_UI_MODE", "public");
  vi.stubEnv("BACKEND_INTERNAL_URL", "http://gateway.test");
  const fetcher = vi.fn().mockResolvedValue(Response.json({ products: [] }));
  vi.stubGlobal("fetch", fetcher);
  const response = await POST(request(body));
  expect(response.status).toBe(200);
  expect(response.headers.get("cache-control")).toBe("no-store");
  const [target, options] = fetcher.mock.calls[0];
  expect(String(target)).toBe("http://gateway.test/v1/forest/fuel/nearby");
  expect(options).toMatchObject({ method: "POST", body, credentials: "omit" });
  expect(Object.fromEntries(new Headers(options.headers))).toEqual({ accept: "application/json", "content-type": "application/json" });
});

it("공개 Fuel 이외의 모드, 쿼리 주소, 큰 본문은 전달하지 않는다", async () => {
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  vi.stubEnv("FOREST_UI_MODE", "admin");
  expect((await POST(request(body))).status).toBe(404);
  vi.stubEnv("FOREST_UI_MODE", "public");
  expect((await POST(request(body, "?latitude=37"))).status).toBe(400);
  expect((await POST(request("{"))).status).toBe(400);
  expect((await POST(request("x".repeat(1025)))).status).toBe(400);
  expect(fetcher).not.toHaveBeenCalled();
});

const center = { latitude: 37.500001, longitude: 127.123456, product_code: "K015" };
const bounds = { west: 126.9, south: 37.35, east: 127.29, north: 37.6754321 };
const filters = { brands: ["E1G", "SKG"], open_24h: true, self_only: true, carwash: true,
  maintenance: true, cvs: true, kpetro: true, near_min: 70 };

it("화면 중심·경계·페이지·필터를 그대로 보내고 전체 개수와 100개 행을 전달한다", async () => {
  vi.stubEnv("FOREST_UI_MODE", "public");
  const page = { products: [{ product_code: "K015", station_count: 231,
    ranked_stations: Array.from({ length: 100 }, (_, i) => ({ station_key: String(101 + i), address: "길".repeat(950) })) }] };
  const fetcher = vi.fn().mockResolvedValue(Response.json(page));
  vi.stubGlobal("fetch", fetcher);
  const payload = { ...center, search_area: "viewport", bounds, offset: 100, ...filters };
  const response = await POST(request(JSON.stringify(payload)));
  expect(response.status).toBe(200);
  expect(await response.json()).toEqual(page);
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual(payload);
});

it.each(["B027", "B034", "D047", "C004", "K015"])("5km 범위 유종 %s를 전달한다", async product_code => {
  vi.stubEnv("FOREST_UI_MODE", "public");
  const fetcher = vi.fn().mockResolvedValue(Response.json({}));
  vi.stubGlobal("fetch", fetcher);
  const payload = { ...center, product_code, search_area: "radius_5km", near_min: null };
  expect((await POST(request(JSON.stringify(payload)))).status).toBe(200);
  expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual(payload);
});

it.each([
  { latitude: "37.5" }, { longitude: 181 }, { product_code: "all" }, { search_area: "nationwide" },
  { search_area: "viewport" }, { search_area: "radius_5km", bounds },
  { search_area: undefined, offset: 0 }, { search_area: undefined, near_min: 70 },
  { search_area: "viewport", bounds: { ...bounds, west: bounds.east } },
  { search_area: "viewport", bounds: { ...bounds, north: -91 } },
  { search_area: "viewport", bounds: { ...bounds, zoom: 12 } },
  { offset: -1 }, { offset: 1.5 }, { offset: "100" }, { limit: 200 },
  { brands: "ALT" }, { brands: ["unknown"] }, { self_only: 1 }, { kpetro: "false" },
  { near_min: 33 }, { near_min: "70" },
])("허용하지 않는 JSON 필드를 upstream 호출 전에 거절한다 (%j)", async fields => {
  vi.stubEnv("FOREST_UI_MODE", "public");
  const fetcher = vi.fn();
  vi.stubGlobal("fetch", fetcher);
  const response = await POST(request(JSON.stringify({ ...center, search_area: "radius_5km", ...fields })));
  expect(response.status).toBe(422);
  expect(await response.text()).toBe("");
  expect(fetcher).not.toHaveBeenCalled();
});

it("큰 응답을 제한하고 429의 대기 시간만 전달한다", async () => {
  vi.stubEnv("FOREST_UI_MODE", "public");
  vi.stubGlobal("fetch", vi.fn()
    .mockResolvedValueOnce(new Response("x".repeat(512 * 1024 + 1)))
    .mockResolvedValueOnce(new Response("internal error detail", { status: 429, headers: { "retry-after": "2" } })));
  expect((await POST(request(body))).status).toBe(502);
  const busy = await POST(request(body));
  expect(busy.status).toBe(429);
  expect(busy.headers.get("retry-after")).toBe("2");
  expect(await busy.text()).toBe("");
});
