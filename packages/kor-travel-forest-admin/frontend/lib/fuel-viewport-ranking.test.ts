import { afterEach, expect, it, vi } from "vitest";
import { fuelRankingScope, loadFuelRanking, type FuelRankingViewport } from "./fuel-viewport-ranking";

const center: [number, number] = [127, 37.5];
const narrow: FuelRankingViewport = { center, bounds: { west: 126.98, south: 37.48, east: 127.02, north: 37.52 } };
const wide = { center, bounds: { ...narrow.bounds, east: 127.08 } };
afterEach(() => vi.unstubAllGlobals());

it("가로·세로 가장자리 중 먼 쪽이 5km를 넘을 때 화면 전체를 사용한다", () => {
  expect(fuelRankingScope(narrow)).toBe("radius_5km");
  expect(fuelRankingScope(wide)).toBe("viewport");
  expect(fuelRankingScope({ center, bounds: { ...narrow.bounds, north: 37.548 } })).toBe("viewport");
  expect(fuelRankingScope({ center, bounds: { ...narrow.bounds, south: 37.452 } })).toBe("viewport");
  expect(fuelRankingScope({ center, bounds: { ...narrow.bounds, west: 126.92 } })).toBe("viewport");
});

it.each([narrow, wide])("10곳을 초과하는 결과와 전체 건수를 유지한다", async viewport => {
  const row = { name: "주유소", address: null, longitude: 127, latitude: 37.5, price: 1700, distance_m: 5 };
  const rows = Array.from({ length: 16 }, (_, i) => ({ ...row, station_key: String(i + 101) }));
  const fetchMock = vi.fn().mockResolvedValue(Response.json({
    collection: { status: "ready", stale: false, generated_at: "2026-12-07T01:00:00Z" },
    products: [{ product_code: "B027", ranked_stations: rows, station_count: 116, cohort_revision: "revision-a" }],
  }));
  vi.stubGlobal("fetch", fetchMock);
  const signal = new AbortController().signal;
  const result = await loadFuelRanking(viewport, "B027", 100, signal, { brands: ["SKE"], carwash: true, near_min: 20 });
  const scope = fuelRankingScope(viewport);
  expect(result).toEqual({ stations: rows, total: 116, scope, stale: false, cohortRevision: "revision-a", generation: "2026-12-07T01:00:00Z" });
  const [url, options] = fetchMock.mock.calls[0];
  expect(url).toBe("/api/public/forest/nearby");
  expect(options).toMatchObject({ method: "POST", signal, cache: "no-store", credentials: "omit" });
  expect(JSON.parse(options.body)).toEqual({ longitude: 127, latitude: 37.5, product_code: "B027",
    search_area: scope, offset: 100, brands: ["SKE"], carwash: true, near_min: 20,
    ...(scope === "viewport" && { bounds: viewport.bounds }),
  });
});
