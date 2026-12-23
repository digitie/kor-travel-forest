import { SOURCE_FEATURE_DATASETS } from "./source-features";

export const FOREST_ENDPOINTS = [
  "forest/providers",
  "forest/place-lists",
  ...SOURCE_FEATURE_DATASETS.map((dataset) => `forest/source-features/${dataset}` as const),
] as const;

export function isAllowedForestPath(path: string[]): boolean {
  return FOREST_ENDPOINTS.includes(path.join("/") as (typeof FOREST_ENDPOINTS)[number])
    || (path.length === 5 && path[1] === "source-features" && isAllowedForestPath(path.slice(0, 3)) && /^[1-9][0-9]*$/.test(path[3]) && path[4] === "geometry");
}
