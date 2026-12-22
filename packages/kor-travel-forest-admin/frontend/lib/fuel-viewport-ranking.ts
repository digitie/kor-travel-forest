import { z } from "zod";
import { distanceKm } from "./nearby";
import { FLAG_FILTERS, type PublicFuelFilters } from "./public-fuel-filters";

export type FuelRankingViewport = {
  center: [number, number];
  bounds: { west: number; south: number; east: number; north: number };
};

export function fuelRankingScope({ center: [longitude, latitude], bounds }: FuelRankingViewport) {
  const center = { longitude, latitude };
  const edgeDistances = [
    distanceKm(center, { longitude: bounds.west, latitude }),
    distanceKm(center, { longitude: bounds.east, latitude }),
    distanceKm(center, { longitude, latitude: bounds.north }),
    distanceKm(center, { longitude, latitude: bounds.south }),
  ];
  return Math.max(...edgeDistances) > 5 ? "viewport" : "radius_5km";
}

const stationSchema = z.object({
  station_key: z.string().min(1),
  name: z.string(), address: z.string().nullable(), longitude: z.number(), latitude: z.number(),
  price: z.number().positive(), distance_m: z.number().nonnegative(),
  is_kpetro: z.boolean().nullish(),
});

export type NearbyStation = z.infer<typeof stationSchema>;

const responseSchema = z.object({
  collection: z.object({ status: z.enum(["ready", "unavailable"]), stale: z.boolean(), generated_at: z.string().nullish() }),
  products: z.array(z.object({
    product_code: z.string(), cohort_revision: z.string().nullish(), station_count: z.number().int().nonnegative().nullable(),
    ranked_stations: z.array(stationSchema).max(100),
  })),
});

export async function loadFuelRanking(
  viewport: FuelRankingViewport, productCode: string, offset: number, signal: AbortSignal,
  filters: Partial<PublicFuelFilters> = {},
) {
  const scope = fuelRankingScope(viewport);
  const [longitude, latitude] = viewport.center;
  const enabledFlags = FLAG_FILTERS.filter(({ key }) => filters[key]).map(({ key }) => [key, true]);
  const upstream = await fetch("/api/public/forest/nearby", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({
      longitude, latitude, product_code: productCode, search_area: scope, offset,
      ...(scope === "viewport" && { bounds: viewport.bounds }),
      ...(filters.brands?.length && { brands: filters.brands }),
      ...(filters.near_min != null && { near_min: filters.near_min }),
      ...Object.fromEntries(enabledFlags),
    }),
    credentials: "omit", cache: "no-store", signal,
  });
  if (!upstream.ok) throw new Error(upstream.status === 429 || upstream.status === 503
    ? "최저가 조회가 혼잡합니다. 잠시 후 다시 시도해 주세요." : "주유소 가격을 불러오지 못했습니다.");
  const response = responseSchema.parse(await upstream.json());
  const group = response.products.find(row => row.product_code === productCode);
  if (response.collection.status !== "ready" || group?.station_count == null) {
    throw new Error("주유소 가격 정보를 아직 사용할 수 없습니다.");
  }
  return {
    stations: group.ranked_stations, total: group.station_count, scope, stale: response.collection.stale,
    generation: response.collection.generated_at ?? null, cohortRevision: group.cohort_revision ?? null,
  };
}
