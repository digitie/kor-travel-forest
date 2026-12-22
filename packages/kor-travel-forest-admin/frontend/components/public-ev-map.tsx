"use client";

import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import { LocateFixed, ScanSearch, Zap } from "lucide-react";
import { setWorkerUrl } from "maplibre-gl";
import { ClusterLayer, ClusterMarker, VWorldMapView, type MapLibreMap } from "vworld-map-web";
import { MapStage } from "@kor-travel/ui/map-controls";
import { MapStatusOverlay, useMapBasemap } from "@kor-travel/ui/map-engine";
import { MapMarkerSkipLink, MapMarkerSkipTarget } from "@kor-travel/ui/map-marker-skip";
import { vworldApiKey } from "@/lib/vworld-presentation";
import { mapErrorFallback } from "@/lib/map-error-fallback";
import { MAP_FALLBACK_IMAGE } from "@/lib/map-fallback";
import { LOCATE_WATCHDOG_MS, requestUserPosition } from "@/lib/locate-user";
import { initialSearch, position, type EvBounds } from "@/lib/public-ev";
import type { EvStation } from "@/lib/ev-stations";
import { CameraRequest, CollapsedAttribution, FitBoundsRequest, MapMarkerButton, UserLocationMarker, ZoomButtons } from "./map-overlays";

setWorkerUrl("/maplibre/maplibre-gl-worker.mjs");
const key = vworldApiKey(process.env.NEXT_PUBLIC_VWORLD_API_KEY);
const center: [number, number] = [126.978, 37.5665];
const fallback = mapErrorFallback(true);

type Props = {
  request: object;
  items: EvStation[];
  selected?: EvStation;
  fit: boolean;
  select: (item: EvStation) => void;
  searchArea: (bounds: EvBounds) => void;
};

function Pin({ item, active, select }: { item: EvStation; active: boolean; select: Props["select"] }) {
  const location = position(item);
  if (!location) return null;
  return <MapMarkerButton lngLat={location} interactionId={"ev:" + item.station_id}
    ariaLabel={`${item.name || item.station_id}, 수집 당시 대기 ${item.available}대, 총 ${item.total}대`}
    className="ev-pin" zIndex={active ? 5 : 2} pressed={active} onClick={() => select(item)}>
    <span className="ev-pin-face" data-ready={item.available > 0}><Zap aria-hidden size={15} fill="currentColor" />{item.available}/{item.total}</span>
  </MapMarkerButton>;
}

async function locatePosition(controller: AbortController) {
  const timeout = new Promise<never>((_, reject) => {
    controller.signal.addEventListener("abort", () => reject(controller.signal.reason), { once: true });
  });
  const timer = window.setTimeout(() => controller.abort(), LOCATE_WATCHDOG_MS);
  try {
    return await Promise.race([requestUserPosition(navigator.geolocation, undefined, controller.signal), timeout]);
  } finally {
    window.clearTimeout(timer);
  }
}

function Locate({ map, request }: { map: MapLibreMap; request: object }) {
  const [notice, setNotice] = useState<{ map: MapLibreMap; request: object; text: string }>();
  const message = notice?.map === map && notice.request === request ? notice.text : "";
  const [user, setUser] = useState<[number, number]>();
  const pending = useRef<AbortController | null>(null);

  // 선택·검색 요청이 바뀌거나 지도를 직접 옮기면 이전 위치 응답의 성공과 실패를 모두 무시한다.
  useLayoutEffect(() => {
    function cancel() {
      const active = pending.current;
      pending.current = null;
      active?.abort();
    }
    function moved() {
      cancel();
      setNotice(undefined);
    }
    map.on("movestart", moved);
    map.on("remove", cancel);
    return () => {
      map.off("movestart", moved);
      map.off("remove", cancel);
      cancel();
    };
  }, [map, request]);

  async function locate() {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setNotice({ map, request, text: "위치 확인 중…" });
    try {
      const { coords: { longitude, latitude } } = await locatePosition(controller);
      if (pending.current !== controller) return;
      if (longitude < 124 || longitude > 132 || latitude < 32 || latitude > 40) {
        setNotice({ map, request, text: "국내에서만 위치를 표시할 수 있습니다." });
        return;
      }
      setUser([longitude, latitude]);
      setNotice(undefined);
      map.easeTo({ center: [longitude, latitude], zoom: 14 });
    } catch {
      if (pending.current === controller) {
        setNotice({ map, request, text: "위치를 확인하지 못했습니다. 위치 권한을 확인하세요." });
      }
    } finally {
      if (pending.current === controller) pending.current = null;
    }
  }
  return <>
    <UserLocationMarker position={user} />
    <button type="button" className="ev-locate" aria-label="내 위치로 이동" disabled={message === "위치 확인 중…"} onClick={locate}>
      <LocateFixed aria-hidden size={21} />
    </button>
    {message && <p className="ev-message" role="status">{message}</p>}
  </>;
}

function viewport(map: MapLibreMap): EvBounds {
  const b = map.getBounds();
  return {
    min_longitude: Math.max(-180, b.getWest()).toFixed(6), max_longitude: Math.min(180, b.getEast()).toFixed(6),
    min_latitude: b.getSouth().toFixed(6), max_latitude: b.getNorth().toFixed(6),
  };
}

export default function PublicEvMap({ request, items, selected, fit, select, searchArea }: Props) {
  const [map, setMap] = useState<MapLibreMap | null>(null);
  const basemap = useMapBasemap();
  const ready = useCallback((instance: MapLibreMap) => {
    const bounds = initialSearch.bounds;
    if (bounds) instance.fitBounds([
      [Number(bounds.min_longitude), Number(bounds.min_latitude)],
      [Number(bounds.max_longitude), Number(bounds.max_latitude)],
    ], { padding: 36, duration: 0 });
    setMap(instance);
  }, []);
  const points = useMemo(() => items.flatMap(item => {
    const lngLat = position(item);
    return lngLat ? [{ id: item.station_id, lngLat, item }] : [];
  }), [items]);
  const visible = useMemo(() => selected ? points.filter(p => p.id !== selected.station_id) : points, [points, selected]);
  const x = points.map(p => p.lngLat[0]);
  const y = points.map(p => p.lngLat[1]);
  const target = selected && position(selected);
  return <MapStage className="ev-stage" role="region" aria-label="충전소 지도">
    <MapMarkerSkipLink targetId="ev-map-end" label="지도 건너뛰기" />
    <VWorldMapView apiKey={key} center={center} zoom={13} minZoom={5} className="forest-map-canvas"
      {...basemap.mapProps} navigation={false} geolocate={false} scale onLoad={ready}
      loadTimeoutMs={15_000} loadingSkeleton={<MapStatusOverlay state="loading" />}
      errorFallback={fallback} unsupportedTileFallback={{ imageUrl: MAP_FALLBACK_IMAGE }}>
      <ZoomButtons /><CollapsedAttribution />
      {map && <Locate map={map} request={request} />}
      {target && <CameraRequest key={selected.station_id} target={{ id: selected.station_id, center: target, zoom: 16 }} />}
      {fit && !selected && points.length > 0 && <FitBoundsRequest key={points.map(p => p.id).join(",")}
        target={{ id: "results", bounds: [Math.min(...x), Math.min(...y), Math.max(...x), Math.max(...y)] }} />}
      <ClusterLayer points={visible} radius={52}
        renderCluster={(group, count, index) => {
          const id = group.properties.cluster_id;
          if (id == null || !map) return null;
          const coordinates = group.geometry.coordinates;
          return <ClusterMarker lngLat={coordinates} count={count} size={44} color="var(--text-primary)"
            onClick={() => map.flyTo({ center: coordinates, zoom: index.getClusterExpansionZoom(id), speed: 1.5 })} />;
        }}
        renderMarker={p => <Pin item={p.item as EvStation} active={false} select={select} />} />
      {selected && <Pin item={selected} active select={select} />}
    </VWorldMapView>
    {map && <button className="ev-area" type="button" onClick={() => searchArea(viewport(map))}>
      <ScanSearch aria-hidden size={18} />이 지도에서 찾기
    </button>}
    {basemap.notice}
    <MapMarkerSkipTarget id="ev-map-end" />
  </MapStage>;
}
