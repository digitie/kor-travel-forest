// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use client";

import { useCallback, useId, useMemo, useRef, useState } from "react";
import { setWorkerUrl } from "maplibre-gl";
import { ClusterLayer, VWorldMapView, type ClusterPoint, type MapLibreMap } from "vworld-map-web";
import { MapStatusOverlay, useMapBasemap } from "@kor-travel/ui/map-engine";
import { MapMarkerSkipLink, MapMarkerSkipTarget } from "@kor-travel/ui/map-marker-skip";
import { MAP_MARKERS, clusterCountLabel, clusterFlyZoom } from "@kor-travel/ui/map-markers";
import { focusClusterCanvas, MapOverlapPicker } from "@kor-travel/ui/map-presentation";
import { mapErrorFallback } from "@/lib/map-error-fallback";
import { MAP_FALLBACK_IMAGE } from "@/lib/map-fallback";
import { SOURCE_FEATURE_VIEWS, geometryBounds, type SourceFeature, type SourceFeatureDataset, type SourceGeometry } from "@/lib/source-features";
import { vworldApiKey } from "@/lib/vworld-presentation";
import { SourceRouteLayer } from "./source-route-layer";
import { CameraRequest, ClusterBubble, FitBoundsRequest, MapMarkerButton, MarkerBadge, OverlapPopup, ZoomButtons, type CameraTarget } from "./map-overlays";

const VWORLD_KEY = vworldApiKey(process.env.NEXT_PUBLIC_VWORLD_API_KEY);
setWorkerUrl("/maplibre/maplibre-gl-worker.mjs");

const CENTER: [number, number] = [127.9, 36.3];
const INITIAL_ZOOM = 6.3;
type FeaturePoint = ClusterPoint & { feature: SourceFeature };

export function SourceFeatureMap({ dataset, items, selected, geometry, onSelect }: {
  dataset: SourceFeatureDataset; items: SourceFeature[]; selected: SourceFeature | null; geometry: SourceGeometry | null;
  onSelect: (feature: SourceFeature) => void;
}) {
  const { noun, unit, marker: icon, route } = SOURCE_FEATURE_VIEWS[dataset];
  const basemap = useMapBasemap();
  const skipId = useId();
  const container = useRef<HTMLDivElement>(null);
  const [zoom, setZoom] = useState(INITIAL_ZOOM);
  const [expand, setExpand] = useState<CameraTarget>();
  const [overlap, setOverlap] = useState<{ center: [number, number]; features: SourceFeature[]; opener: HTMLElement } | null>(null);
  const picker = useRef<HTMLDivElement>(null);
  const requests = useRef(0);
  const moved = useCallback((map: MapLibreMap) => setZoom(map.getZoom()), []);
  const errorFallback = useMemo(() => mapErrorFallback(true, () => {}), []);
  const points = useMemo<FeaturePoint[]>(() => items.flatMap((feature) => feature.longitude == null || feature.latitude == null ? []
    : [{ id: String(feature.id), lngLat: [feature.longitude, feature.latitude] as [number, number], feature }]), [items]);
  // 고른 항목과 펼친 묶음 가운데 나중 요청이 카메라를 정한다. 항목을 고르면 펼침 요청을 비운다.
  // 코스는 선 전체를 화면에 맞추므로 시작점으로 옮기지 않는다.
  const camera: CameraTarget | undefined = expand ?? (!route && selected?.longitude != null && selected.latitude != null
    ? { center: [selected.longitude, selected.latitude], id: `feature:${selected.id}`, zoom: 12 } : undefined);
  const routeBounds = useMemo(() => geometry && selected ? { bounds: geometryBounds(geometry), id: `route:${selected.id}` } : undefined, [geometry, selected]);
  const select = (feature: SourceFeature) => { setExpand(undefined); setOverlap(null); onSelect(feature); };
  const closeOverlap = () => { if (overlap?.opener.isConnected) overlap.opener.focus(); setOverlap(null); };
  // 가까운 곳은 11단계까지 묶는다. 그 뒤에는 좌표가 같은 곳만 묶어 목록으로 고르게 한다.
  const grouping = Math.round(zoom) > MAP_MARKERS.clusterMaxZoom
    ? { radius: 0, maxZoom: 19 } : { radius: MAP_MARKERS.clusterRadius, maxZoom: MAP_MARKERS.clusterMaxZoom };

  const marker = (feature: SourceFeature, lngLat: [number, number], active: boolean) =>
    <MapMarkerButton lngLat={lngLat} ariaLabel={`${feature.name}${feature.operating_status ? `, ${feature.operating_status}` : ""}`}
      interactionId={`source-feature:${feature.id}`} className="forest-map-marker" title={feature.name} zIndex={active ? 4 : undefined}
      pressed={active} onClick={() => select(feature)}>
      <MarkerBadge {...icon} incident={false} selected={active} />
    </MapMarkerButton>;

  return <div ref={container} className="map-primary relative h-[60dvh] min-h-80 lg:h-[70dvh]" role="region" aria-label={`${noun} 지도`} tabIndex={-1}>
    <MapMarkerSkipLink targetId={skipId} label="지도 건너뛰기" />
    <VWorldMapView apiKey={VWORLD_KEY} center={CENTER} zoom={INITIAL_ZOOM} minZoom={5} className="forest-map-canvas h-full w-full" {...basemap.mapProps}
      navigation={false} geolocate={false} scale loadTimeoutMs={15_000} loadingSkeleton={<MapStatusOverlay state="loading" />}
      errorFallback={errorFallback} unsupportedTileFallback={{ imageUrl: MAP_FALLBACK_IMAGE }}
      onLoad={moved} onMoveEnd={(event) => moved(event.target)}>
      <ZoomButtons position="top-right" />
      <CameraRequest target={camera} />
      <FitBoundsRequest target={routeBounds} />
      {geometry ? <SourceRouteLayer geometry={geometry} /> : null}
      <ClusterLayer points={points} {...grouping}
        renderMarker={(point) => {
          const { feature, lngLat } = point as FeaturePoint;
          return feature.id === selected?.id ? null : marker(feature, lngLat as [number, number], false);
        }}
        renderCluster={(group, count, index) => {
          const id = group.properties.cluster_id;
          if (id == null) return null;
          const center = group.geometry.coordinates as [number, number];
          const features = index.getLeaves(id, count).map((leaf) => (leaf.properties as FeaturePoint).feature);
          const coincident = features.every((item) => item.longitude === features[0].longitude && item.latitude === features[0].latitude);
          return <MapMarkerButton lngLat={center} className="map-cluster" zIndex={3} isCluster interactionId={`source-cluster:${center.join(",")}`}
            ariaLabel={`${clusterCountLabel(count, unit)} 묶음 — ${coincident ? "겹친 항목 선택" : "눌러 확대"}`}
            onClick={(element) => {
              if (coincident) {
                setOverlap({ center, features, opener: element });
                requestAnimationFrame(() => picker.current?.querySelector("button")?.focus());
                return;
              }
              focusClusterCanvas(element, container.current?.querySelector<HTMLCanvasElement>("canvas.maplibregl-canvas") ?? null);
              requests.current += 1;
              setOverlap(null);
              setExpand({ center, id: `cluster:${requests.current}`, zoom: clusterFlyZoom(zoom, index.getClusterExpansionZoom(id)) });
            }}><ClusterBubble count={count} unit={unit} /></MapMarkerButton>;
        }} />
      {selected?.longitude != null && selected.latitude != null ? marker(selected, [selected.longitude, selected.latitude], true) : null}
      {overlap ? <OverlapPopup lngLat={overlap.center} onClose={closeOverlap}>
        <section className="min-w-62 text-text-primary" aria-label="겹친 항목 선택">
          <MapOverlapPicker items={overlap.features} itemKey={(item) => item.id} onSelect={select} onDismiss={closeOverlap} listRef={picker}
            popupRoot={(panel) => panel.closest<HTMLElement>(".maplibregl-popup")}
            renderItem={(item) => <span className="min-w-0 flex-1 truncate font-semibold">{item.name}</span>} />
        </section>
      </OverlapPopup> : null}
    </VWorldMapView>
    <MapMarkerSkipTarget id={skipId} />
    {VWORLD_KEY ? basemap.controls : basemap.notice}
  </div>;
}
