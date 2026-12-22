"use client";

import { useEffect, useState } from "react";
import type { AdminBoundaryFeatureCollection } from "vworld-map-core";
import { AdminBoundaryLayer } from "vworld-map-web";
import { publicFuelGet } from "@/lib/public-fuel";
import type { FuelAreaChoice } from "./public-fuel-controls";

type Boundary = { code: string; data: AdminBoundaryFeatureCollection };

export function FuelRegionBoundary({ region }: { region?: FuelAreaChoice }) {
  if (!region?.sido_value.trim() || !region.sigungu_value.trim()) return null;
  const query = new URLSearchParams({ sido_value: region.sido_value, sigungu_value: region.sigungu_value }).toString();
  return <SelectedBoundary key={query} query={query} />;
}

function SelectedBoundary({ query }: { query: string }) {
  const [selected, setSelected] = useState<Boundary | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    void publicFuelGet<{ boundary: Boundary | null }>(`fuel/region-boundary?${query}`, controller.signal)
      .then(({ boundary }) => {
        if (!controller.signal.aborted && boundary && /^\d{5}$/.test(boundary.code)
          && boundary.data?.features?.length === 1
          && boundary.data.features[0].properties.__vworld_code === boundary.code) setSelected(boundary);
      })
      .catch(() => { /* 경계가 없어도 주유소 조회와 지역 이동은 유지한다. */ });
    return () => controller.abort();
  }, [query]);
  return selected ? <AdminBoundaryLayer id="fuel-boundary" level="sigg" selectedCode={selected.code}
    data={selected.data} selectedFillColor="rgba(37,99,235,0.20)" selectedLineWidth={3} /> : null;
}
