"use client";

import { useCallback, useMemo, useState, useSyncExternalStore } from "react";
import { closeSession } from "./map-auth";
import { publicRequestId } from "@kor-travel/ui/request-id";

// 공개 API의 응답 모양. 정본은 docs/openapi.json의 Public* 스키마이고 lib/contract.test.ts가 대조한다.
export type Kind = "trail" | "forest" | "park" | "geosite" | "restroom";
export type Place = { id: string; kind: Kind; icon: string; name: string; longitude: number; latitude: number; caption: string };
export type MapItem = Place & { cluster: number | null };
export type Cluster = { longitude: number; latitude: number; count: number; same_spot: boolean };
/** 켠 종류 가운데 더 확대해야 나오는 것. 화장실과 수가 많은 종류다. */
export type Hidden = { kind: Kind; label: string; min_zoom: number };
export type MapData = { counts: Partial<Record<Kind, number>>; truncated: boolean; items: MapItem[]; clusters: Cluster[]; hidden: Hidden[] };
export type Source = { title: string; attribution: string; reference_date: string | null; url: string };
export type SourceState = Source & { kinds: Kind[]; group: string; collected_at: string | null };
/** 상세에 붙인 자료의 출처. 자료마다 기준일과 받은 날이 다르다. */
export type AttachedSource = Source & { collected_at: string | null };
export type Section = {
  key: string; title: string; summary: string | null; text: string | null; facts: { label: string; value: string }[]; rows: { title: string; line: string | null; aside: string | null }[];
  note: string | null; source: AttachedSource;
};
/** 통제 자료 한 건. `timing`은 적힌 날짜로 본 때이고 지금 통제하는지가 아니다. */
export type Control = { timing: "current" | "unknown" | "planned" | "past"; name: string; line: string; trail_unknown: boolean };
/** 받은 적이 없으면 상세의 `controls`가 null이고, 받았는데 없으면 `items`가 비어 있다. */
export type Controls = { items: Control[]; total: number; truncated: boolean; park_only_count: number | null; source: AttachedSource };
/** 산, 시설, 탐방로에서 국립공원으로 가는 줄. 확실히 그 공원일 때만 있다. `control_count`는 지난 이력까지 센 수이고, 통제 자료를 받은 적이 없으면 null이다. */
export type ParkLink = { id: string; name: string; control_count: number | null };
/** 국립공원 상세에서 여는 공단 탐방로. 지도에는 늘어놓지 않는다. */
export type ParkTrail = { id: string; name: string; length_meters: number | null; control_count: number | null };
export type PlaceDetail = {
  id: string; kind: Kind; icon: string; label: string; name: string; longitude: number | null; latitude: number | null;
  address: string | null; phone_number: string | null; homepage_url: string | null; operating_status: string | null;
  facts: { label: string; value: string }[]; source: Source; trail_id: string | null; retired_at: string | null;
  nearby_trails: (Place & { distance_meters: number })[]; location_source: "source" | "address" | null; lines: [number, number][][];
  sections: Section[]; controls: Controls | null; park: ParkLink | null; trails: ParkTrail[];
};
export type Course = {
  id: string; label: string; start_name: string | null; length_meters: number; ascent_meters: number | null; descent_meters: number | null;
  highest_meters: number | null; lowest_meters: number | null; profile: number[] | null; is_loop: boolean; part_count: number;
  lines: [number, number][][]; sections: Section[];
};
export type Trail = { id: string; name: string; longitude: number; latitude: number; source: Source; courses: Course[]; facilities: Place[]; sections: Section[]; park: ParkLink | null };
/** 좌표를 찾지 못한 곳도 검색에는 나온다. */
export type Found = { id: string; kind: Kind; icon: string; name: string; longitude: number | null; latitude: number | null; caption: string };
export type SearchResult = { items: Found[]; truncated: boolean };

/** 없는 장소(404)와 잠시 안 되는 것을 화면에서 가른다. */
export class ApiError extends Error {
  constructor(readonly status: number, readonly requestId?: string) { super(`공개 API 응답 ${status}`); }
}

/** 화면에 보일 요청 번호. 서버 오류일 때만 있다. */
export const requestIdOf = (error: Error | null) => error instanceof ApiError ? publicRequestId(error.status, error.requestId) : null;

const wait = (seconds: number, signal: AbortSignal) => new Promise<void>((resolve, reject) => {
  const timer = setTimeout(resolve, seconds * 1000);
  signal.addEventListener("abort", () => { clearTimeout(timer); reject(signal.reason); }, { once: true });
});

/** 답이 오지 않는 연결을 끊는 시간. gateway가 백엔드를 기다리는 시간(15초)보다 조금 길다. */
const TIMEOUT_MS = 20_000;
/** 이보다 오래 걸리면 새 자료를 받는 중이라고 알린다. 지도를 옮길 때마다 깜박이지 않게 한다. */
const LATE_MS = 700;

async function ask<T>(path: string, signal: AbortSignal): Promise<{ data: T } | { status: number; after: number; requestId?: string }> {
  const controller = new AbortController();
  const stop = () => controller.abort(signal.reason);
  signal.addEventListener("abort", stop, { once: true });
  const timer = setTimeout(() => controller.abort(new Error("공개 API가 제때 답하지 않았습니다.")), TIMEOUT_MS);
  try {
    const response = await fetch("/v1/public/" + path, {
      signal: controller.signal, mode: "same-origin", credentials: "same-origin", redirect: "error", cache: "no-store",
    });
    if (response.status === 401 && !signal.aborted) closeSession("expired");
    if (response.status === 503 && response.headers.get("X-Forest-Auth") === "unavailable") {
      if (!signal.aborted) closeSession("unavailable");
      throw new ApiError(503);
    }
    return response.ok ? { data: await response.json() as T } : { status: response.status, after: Number(response.headers.get("Retry-After")) || 2,
      requestId: response.headers.get("X-Request-ID") ?? undefined };
  } finally {
    clearTimeout(timer);
    signal.removeEventListener("abort", stop);
  }
}

/** 몰려서 거절됐으면(429, 503) 서버가 말한 시간만큼 기다렸다가 한 번만 다시 묻는다. */
export async function read<T>(path: string, signal: AbortSignal): Promise<T> {
  for (let attempt = 0; ; attempt++) {
    const answer = await ask<T>(path, signal);
    if ("data" in answer) return answer.data;
    if (attempt || ![429, 503].includes(answer.status)) throw new ApiError(answer.status, answer.requestId);
    await wait(Math.min(10, answer.after), signal);
  }
}

/** `late`는 새 답을 기다린 지 오래됐다는 뜻이다. 그동안 `data`는 앞의 답일 수 있다. */
export type Loaded<T> = { data: T | null; error: ApiError | Error | null; loading: boolean; late: boolean; retry: () => void };

type Entry<T> = { data: T | null; error: Error | null; late: boolean };
const EMPTY: Entry<never> = { data: null, error: null, late: false };

/** 요청 하나. 화면이 구독하는 동안만 돌고, 구독이 끝나면 멈춘다. */
function createRequest<T>(path: string) {
  let entry: Entry<T> = EMPTY;
  return {
    snapshot: () => entry,
    subscribe(notify: () => void) {
      const controller = new AbortController();
      if (entry.data || entry.error) return () => {};
      const change = (next: Partial<Entry<T>>) => { if (!controller.signal.aborted) { entry = { ...EMPTY, ...next }; notify(); } };
      const timer = setTimeout(() => change({ late: true }), LATE_MS);
      const finish = (next: Partial<Entry<T>>) => { clearTimeout(timer); change(next); };
      read<T>(path, controller.signal).then(data => finish({ data }), (error: Error) => finish({ error }));
      return () => { clearTimeout(timer); controller.abort(); };
    },
  };
}
const idle = { snapshot: () => EMPTY, subscribe: () => () => {} };

/** `path`의 응답. `path`가 없으면 묻지 않는다. `keep`이면 새 답이 올 때까지 앞의 답을 보여 준다. 받지 못했으면 앞의 답도 내린다. */
export function useApi<T>(path: string | null, keep = false): Loaded<T> {
  const [attempt, setAttempt] = useState(0);
  // eslint-disable-next-line react-hooks/exhaustive-deps -- 다시 시도하면 같은 주소로 새 요청을 만든다.
  const request = useMemo(() => path ? createRequest<T>(path) : idle, [path, attempt]);
  const entry: Entry<T> = useSyncExternalStore(request.subscribe, request.snapshot, () => EMPTY);
  const [last, setLast] = useState<T | null>(null);
  if (keep && entry.data && entry.data !== last) setLast(entry.data);
  const retry = useCallback(() => setAttempt(value => value + 1), []);
  return { data: entry.data ?? (path && keep && !entry.error ? last : null), error: entry.error, loading: Boolean(path) && !entry.data && !entry.error, late: entry.late, retry };
}
