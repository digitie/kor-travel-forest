import { z } from "zod";
import { TransportError, forestGet } from "./journey";

const optionalText = z.string().nullable();
const power = z.number().nonnegative().nullable();
const charger = z.object({
  id: z.string().min(1), kind: optionalText, kw: power, status: optionalText, updated: optionalText,
});
export const station = z.object({
  station_id: z.string().min(1), name: z.string(), address: optionalText,
  operator: optionalText, hours: optionalText,
  latitude: z.number().nullable(), longitude: z.number().nullable(),
  available: z.number().int().nonnegative(), total: z.number().int().nonnegative(),
  max_kw: power, chargers: z.array(charger).min(1),
}).refine(item => item.total === item.chargers.length && item.available <= item.total
  && new Set(item.chargers.map(c => c.id)).size === item.total);
export const page = z.object({
  collected_at: z.iso.datetime({ offset: true }),
  generation: z.string().min(1), has_more: z.boolean(), items: z.array(station),
}).refine(data => new Set(data.items.map(item => item.station_id)).size === data.items.length);

export type EvStation = z.infer<typeof station>;
export type EvPage = z.infer<typeof page>;
export type EvQuery = { q: string; offset: number; generation?: string; reset?: boolean };
export const pageSize = 10;

export async function fetchEvStations(query: EvQuery, signal: AbortSignal) {
  const params = new URLSearchParams({ q: query.q, limit: String(pageSize), offset: String(query.offset) });
  if (query.generation) params.set("generation", query.generation);
  const response = await forestGet<unknown>("forest/ev/stations?" + params, signal);
  return page.parse(response);
}

export function evError(error: unknown) {
  if (error instanceof TransportError && error.status === 503) {
    return error.code === "EXPORT_NO_HISTORY" ? "아직 공개된 충전소 자료가 없습니다."
      : "충전소 조회가 일시적으로 불가능합니다. 잠시 후 다시 시도해 주세요.";
  }
  if (error instanceof TransportError && error.status === 401) return "로그인 상태를 다시 확인해 주세요.";
  return "충전소 자료를 불러오지 못했습니다. 다시 조회해 주세요.";
}
