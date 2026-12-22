import { z } from "zod";
import { ALL_BRAND_KEYS, NEAR_MIN_STEPS } from "@/lib/public-fuel-filters";
import { FUEL_CHART_ORDER } from "@/lib/fuel-chart-model";
import { readBounded } from "@/lib/bounded-stream";
import { NextRequest, NextResponse } from "next/server";

const latitude = z.number().min(-90).max(90);
const longitude = z.number().min(-180).max(180);
const bounds = z.strictObject({ west: longitude, south: latitude, east: longitude, north: latitude })
  .refine(box => box.west < box.east && box.south < box.north);

const legacyRequest = z.strictObject({ latitude, longitude, product_code: z.enum(FUEL_CHART_ORDER) });
const rankingFields = {
  ...legacyRequest.shape,
  offset: z.int().nonnegative().optional(),
  brands: z.array(z.enum(ALL_BRAND_KEYS)).optional(),
  open_24h: z.boolean().optional(),
  self_only: z.boolean().optional(),
  carwash: z.boolean().optional(),
  maintenance: z.boolean().optional(),
  cvs: z.boolean().optional(),
  kpetro: z.boolean().optional(),
  near_min: z.literal(NEAR_MIN_STEPS).nullish(),
};
const nearbyRequest = z.union([
  legacyRequest,
  z.strictObject({ ...rankingFields, search_area: z.literal("radius_5km") }),
  z.strictObject({ ...rankingFields, search_area: z.literal("viewport"), bounds }),
]);

export async function POST(request: NextRequest) {
  if (process.env.FOREST_UI_MODE !== "public") return new NextResponse(null, { status: 404 });
  if (request.nextUrl.search) return new NextResponse(null, { status: 400 });
  if (request.headers.get("content-type")?.split(";")[0].trim().toLowerCase() !== "application/json") {
    return new NextResponse(null, { status: 415 });
  }
  let input: unknown;
  try {
    input = JSON.parse(await readBounded(request.body, 1024));
  } catch {
    return new NextResponse(null, { status: 400 });
  }
  const parsed = nearbyRequest.safeParse(input);
  if (!parsed.success) return new NextResponse(null, { status: 422 });
  try {
    const target = new URL("/v1/forest/fuel/nearby", process.env.BACKEND_INTERNAL_URL ?? "http://127.0.0.1:12307");
    const response = await fetch(target, {
      method: "POST", body: JSON.stringify(parsed.data), headers: { "content-type": "application/json", accept: "application/json" },
      credentials: "omit", cache: "no-store", redirect: "error",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(30_000)]),
    });
    const headers = new Headers({ "content-type": "application/json", "cache-control": "no-store" });
    const retry = response.headers.get("retry-after");
    if (retry) headers.set("retry-after", retry);
    if (!response.ok) {
      await response.body?.cancel();
      return new NextResponse(null, { status: response.status, headers });
    }
    // 한 페이지는 최대 100곳이다. 압축 해제 후 UTF-8 바이트 수를 제한한다.
    const body = await readBounded(response.body, 512 * 1024);
    return new NextResponse(body, { status: response.status, headers });
  } catch {
    return new NextResponse(null, { status: 502 });
  }
}
