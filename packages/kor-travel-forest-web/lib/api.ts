"use client";

import { useCallback, useEffect, useState } from "react";

// 공개 API의 응답 모양. 정본은 docs/openapi.json의 Public* 스키마이고 lib/contract.test.ts가 대조한다.
export type Kind = "trail" | "forest" | "park" | "geosite" | "restroom";
export type Place = { id: string; kind: Kind; icon: string; name: string; longitude: number; latitude: number; caption: string };
export type MapItem = Place & { cluster: number | null };
export type Cluster = { longitude: number; latitude: number; count: number; same_spot: boolean };
export type MapData = { counts: Partial<Record<Kind, number>>; truncated: boolean; items: MapItem[]; clusters: Cluster[] };
export type Source = { title: string; attribution: string; reference_date: string | null; url: string };
export type SourceState = Source & { kinds: Kind[]; collected_at: string | null };
export type PlaceDetail = {
  id: string; kind: Kind; icon: string; label: string; name: string; longitude: number | null; latitude: number | null;
  address: string | null; phone_number: string | null; homepage_url: string | null; operating_status: string | null;
  facts: { label: string; value: string }[]; source: Source; trail_id: string | null; retired_at: string | null;
  nearby_trails: (Place & { distance_meters: number })[];
};
export type Course = {
  id: string; label: string; start_name: string | null; length_meters: number; ascent_meters: number | null; descent_meters: number | null;
  highest_meters: number | null; lowest_meters: number | null; profile: number[] | null; is_loop: boolean; part_count: number;
  lines: [number, number][][];
};
export type Trail = { id: string; name: string; longitude: number; latitude: number; source: Source; courses: Course[]; facilities: Place[] };
export type SearchResult = { items: Place[]; truncated: boolean };

const BASE = (process.env.NEXT_PUBLIC_FOREST_API_URL ?? "").replace(/\/$/, "");

/** 없는 장소(404)와 잠시 안 되는 것을 화면에서 가른다. */
export class ApiError extends Error {
  constructor(readonly status: number) { super(`공개 API 응답 ${status}`); }
}

const wait = (seconds: number, signal: AbortSignal) => new Promise<void>((resolve, reject) => {
  const timer = setTimeout(resolve, seconds * 1000);
  signal.addEventListener("abort", () => { clearTimeout(timer); reject(signal.reason); }, { once: true });
});

/** 몰려서 거절됐으면(429, 503) 서버가 말한 시간만큼 기다렸다가 한 번만 다시 묻는다. */
export async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    const response = await fetch(`${BASE}/v1/public/${path}`, { signal, credentials: "omit" });
    if (response.ok) return await response.json() as T;
    if (attempt || ![429, 503].includes(response.status)) throw new ApiError(response.status);
    await wait(Math.min(10, Number(response.headers.get("Retry-After")) || 2), signal);
  }
}

export type Loaded<T> = { data: T | null; error: ApiError | Error | null; loading: boolean; retry: () => void };

/** `path`의 응답. `path`가 없으면 묻지 않는다. `keep`이면 새 답이 올 때까지 앞의 답을 보여 준다. */
export function useApi<T>(path: string | null, keep = false): Loaded<T> {
  const [state, setState] = useState<{ path: string | null; data: T | null; error: Error | null }>({ path: null, data: null, error: null });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    read<T>(path, controller.signal).then(
      data => setState({ path, data, error: null }),
      (error: Error) => { if (!controller.signal.aborted) setState(last => ({ path, data: keep ? last.data : null, error })); });
    return () => controller.abort();
  }, [path, attempt, keep]);
  const retry = useCallback(() => { setState(last => ({ ...last, path: null, error: null })); setAttempt(value => value + 1); }, []);
  const current = state.path === path;
  return { data: path && (current || keep) ? state.data : null, error: path && current ? state.error : null, loading: Boolean(path) && !current, retry };
}
