import { z } from "zod";
import { page, station, type EvPage, type EvStation } from "./ev-stations";

export type EvBounds = { min_longitude: string; min_latitude: string; max_longitude: string; max_latitude: string };
export type Search = { q: string; bounds?: EvBounds; offset: number; generation?: string; reset?: boolean };
export const limit = 40;
export const initialSearch: Search = {
  q: "", offset: 0,
  bounds: { min_longitude: "126.967", max_longitude: "126.989", min_latitude: "37.559", max_latitude: "37.574" },
};

export function position(item: EvStation): [number, number] | undefined {
  const { longitude, latitude } = item;
  if (longitude !== null && latitude !== null && longitude >= 124 && longitude <= 132 && latitude >= 32 && latitude <= 40) {
    return [longitude, latitude];
  }
}

const detail = z.object({ item: station, collected_at: z.iso.datetime({ offset: true }), generation: z.string() });
export class Updated extends Error {}
class NotPublished extends Error {}
class Busy extends Error {}

export function publicEvError(error: unknown) {
  if (error instanceof NotPublished) return "아직 공개된 충전소 자료가 없습니다.";
  if (error instanceof Busy) return "조회가 몰리고 있습니다. 잠시 후 다시 시도해 주세요.";
  return "충전소 정보를 불러오지 못했습니다.";
}

async function read(path: string, params: URLSearchParams, signal: AbortSignal) {
  const response = await fetch("/api/public/ev/stations" + path + "?" + params, {
    credentials: "omit", cache: "no-store", redirect: "error",
    signal: AbortSignal.any([signal, AbortSignal.timeout(30_000)]),
  });
  if (response.status === 409 && params.has("generation")) throw new Updated();
  if (response.status === 429) throw new Busy();
  if (response.status === 503 && (await response.json())?.code === "EXPORT_NO_HISTORY") throw new NotPublished();
  if (!response.ok) throw new Error("조회 실패");
  return response.json() as Promise<unknown>;
}

export async function loadPage(search: Search, signal: AbortSignal) {
  const params = new URLSearchParams({ ...search.bounds, limit: String(limit), offset: String(search.offset) });
  if (search.q) params.set("q", search.q);
  if (search.generation) params.set("generation", search.generation);
  const data = page.parse(await read("", params, signal));
  if (search.generation && data.generation !== search.generation) throw new Updated();
  if (!/^[0-9a-f]{64}$/.test(data.generation) || data.items.some(item => !/^[A-Za-z0-9_-]{1,64}$/.test(item.station_id))) {
    throw new Error("자료 형식 오류");
  }
  return data;
}

export async function loadDetail(id: string, source: EvPage, signal: AbortSignal) {
  const params = new URLSearchParams({ generation: source.generation });
  const data = detail.parse(await read("/" + encodeURIComponent(id), params, signal));
  if (data.generation !== source.generation || data.collected_at !== source.collected_at) throw new Updated();
  if (data.item.station_id !== id) throw new Error("충전소 식별자 불일치");
  return data.item;
}
