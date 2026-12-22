import { SOURCE_FEATURE_DATASETS } from "./source-features";

export const FOREST_ENDPOINTS = [
  "forest/collector-status",
  "forest/providers",
  "forest/statistics",
  ...SOURCE_FEATURE_DATASETS.map((dataset) => `forest/source-features/${dataset}` as const),
  "forest/highways/traffic",
  "forest/highways/roads",
  "forest/highways/road-traffic",
  "forest/highways/incidents",
  "forest/fuel/stations",
  "forest/fuel/statistics",
  "forest/fuel/statistics/history",
  "forest/fuel/regions",
  "forest/features/places",
  "forest/mobility/ferry",
  "forest/mobility/forecast",
  "forest/mobility/specs",
  "forest/mobility/shelters",
  "forest/bus/terminals",
  "forest/bus/timetable",
  "forest/bus/connections",
  "forest/ports/timetables",
  "forest/ferry/reference",
  "forest/rail/timetables",
  "forest/rail/stations",
  "forest/rail/departures",
  "forest/rail/general/catalog", "forest/rail/general/guide",
  "forest/rail/general/stations",
  "forest/rail/general/timetable",
  "airports",
  "flights/status",
] as const;

export function isAllowedForestPath(path: string[]): boolean {
  return FOREST_ENDPOINTS.includes(path.join("/") as (typeof FOREST_ENDPOINTS)[number]) || (path.length === 4 && path[0] === "forest" && path[1] === "ports" && path[3] === "timetable")
    || (path.length === 5 && path[1] === "source-features" && isAllowedForestPath(path.slice(0, 3)) && /^[1-9][0-9]*$/.test(path[3]) && path[4] === "geometry")
    || (path.length === 5 && path[0] === "forest" && path[1] === "rail" && path[2] === "stations" && /^[1-9][0-9]*$/.test(path[3]) && path[4] === "timetable")
    || (path.length === 5 && path[0] === "forest" && path[1] === "fuel" && path[2] === "stations" && /^[1-9][0-9]*$/.test(path[3]) && path[4] === "price-history");
}


export type AddressItem = {
  target_key: string; name?: string; status: string; stale: boolean;
  address?: { full?: string } | null; region?: { legal_code?: string; admin_code?: string } | null;
  provider?: string | null; resolved_at?: string | null; next_refresh_at?: string | null; error_code?: string | null;
};
export type AddressRefreshSummary = {
  total: number; due: number; failed: number; refresh_months: number;
  configured: boolean; auto_enabled: boolean; in_progress: boolean; manual_cycle: boolean;
  last_resolved_at: string | null; items: AddressItem[];
};
