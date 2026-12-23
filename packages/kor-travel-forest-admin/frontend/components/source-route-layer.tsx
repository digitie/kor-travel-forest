// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use client";

import { useEffect } from "react";
import { useMap } from "vworld-map-web";
import type { SourceGeometry } from "@/lib/source-features";

const SOURCE = "source-feature-route", HALO = "source-feature-route-halo", LINE = "source-feature-route-line";

/** 고른 코스의 선이나 경계의 테두리. 끊어진 구간은 원본 그대로 떨어져 보인다. */
export function SourceRouteLayer({ geometry }: { geometry: SourceGeometry }) {
  const map = useMap();
  useEffect(() => {
    if (!map) return;
    const install = () => {
      if (!map.isStyleLoaded()) return;
      if (!map.getSource(SOURCE)) map.addSource(SOURCE, { type: "geojson", data: { type: "Feature", properties: {}, geometry } });
      for (const [id, color, width] of [[HALO, "#ffffff", 7], [LINE, "#b42318", 4]] as const) {
        if (!map.getLayer(id)) map.addLayer({ id, type: "line", source: SOURCE,
          layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": color, "line-width": width } });
      }
    };
    // 배경지도를 바꾸면 스타일과 함께 층이 사라지므로 다시 넣는다.
    map.on("style.load", install); map.on("idle", install); install();
    return () => {
      map.off("style.load", install); map.off("idle", install);
      for (const id of [LINE, HALO]) if (map.getLayer(id)) map.removeLayer(id);
      if (map.getSource(SOURCE)) map.removeSource(SOURCE);
    };
  }, [map, geometry]);
  return null;
}
