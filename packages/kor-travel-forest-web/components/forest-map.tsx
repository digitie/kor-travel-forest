"use client";

import { useEffect, useEffectEvent, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { MinusIcon, PlusIcon } from "lucide-react";
import * as maplibregl from "maplibre-gl";
import { Marker, Popup, useMap, VWorldMapView, type MapLibreMap } from "vworld-map-web";
import { MapStatusOverlay, createMapStatusFallback, useMapBasemap } from "@kor-travel/ui/map-engine";
import { MapMarkerSkipLink, MapMarkerSkipTarget } from "@kor-travel/ui/map-marker-skip";
import { clusterCountLabel } from "@kor-travel/ui/map-markers";
import { focusClusterCanvas, MapOverlapPicker } from "@kor-travel/ui/map-presentation";
import { MapClusterMark, MapMark } from "@kor-travel/ui/map-shell";
import { NEUTRAL_TILE_DATA_URI, parseVWorldBrowserKey } from "@kor-travel/ui/vworld-key";

import type { Cluster, Course, MapData, MapItem, Place, Trail } from "@/lib/api";
import { KINDS, kindColor } from "@/lib/format";
import { bunchFacilities, closer, MAX_ZOOM, picks, TRAIL_ZOOM, trailOffsets } from "@/lib/spread";
import { KindIcon } from "./kind-icon";

maplibregl.setWorkerUrl("/maplibre/maplibre-gl-worker.mjs");

const VWORLD_KEY = parseVWorldBrowserKey(process.env.NEXT_PUBLIC_VWORLD_API_KEY).key;
const UNSUPPORTED_TILE = { imageUrl: NEUTRAL_TILE_DATA_URI };
const errorFallback = createMapStatusFallback({
  copy: {
    "missing-api-key": { hint: "지도 배경을 열 수 없습니다. 검색으로 장소를 찾을 수 있습니다." },
    "webgl-unsupported": { hint: "브라우저의 그래픽 가속을 켜거나 다른 브라우저로 열어 주세요. 검색으로 장소를 찾을 수 있습니다." },
  },
});
/** `byHand`는 사용자가 지도를 직접 움직였거나 지도의 단추와 묶음으로 옮겼을 때만 참이다. */
export type Seen = { bounds: string; zoom: number; center: { longitude: number; latitude: number }; byHand: boolean };
/** 지도를 한 번 옮기라는 부탁. 부탁할 때마다 `turn`이 오른다. 같은 곳을 다시 부탁해도 옮긴다. */
export type Camera = { turn: number } & ({ center: [number, number]; minZoom: number; byHand?: boolean } | { bounds: [number, number, number, number] });

/** 지도에서 시트에 가리지 않은 부분. 목록의 수와 지도에 보이는 수가 여기서 같아진다. */
function seen(map: MapLibreMap, bottom: number, left: number, byHand: boolean): Seen {
  const { clientWidth: width, clientHeight: height } = map.getContainer();
  const shown = Math.max(80, height - bottom);
  const northWest = map.unproject([0, 0]), southEast = map.unproject([width, shown]), center = map.unproject([(width + left) / 2, shown / 2]);
  return {
    bounds: Object.entries({ min_lon: northWest.lng, min_lat: southEast.lat, max_lon: southEast.lng, max_lat: northWest.lat })
      .map(([name, value]) => `${name}=${value.toFixed(4)}`).join("&"),
    zoom: map.getZoom(), center: { longitude: center.lng, latitude: center.lat }, byHand,
  };
}

/** 처음에 보일 범위(서, 남, 동, 북). 수도권 북쪽부터 제주까지다. */
const COUNTRY: [number, number, number, number] = [126, 33.2, 129.5, 38.4];
/** 휴대폰에서 검색창과 종류 단추가 가리는 높이(map-shell.css의 펼친 목록과 같다). */
const TOP_COVER = 116;
/** 첫 자료가 오면 늘어날 시트의 두 줄과 지도 출처의 자리. */
const BOTTOM_ROOM = 96;

/** 보이는 범위를 알리고 카메라 부탁을 처리한다. 부탁 하나에 한 번만 옮긴다. */
function MapLink({ listInset, coverInset, sideInset, camera, onSeen }: { listInset: number; coverInset: number; sideInset: number; camera: Camera | null; onSeen: (seen: Seen) => void }) {
  const map = useMap();
  const done = useRef<number | null>(null);
  const placed = useRef(false);
  // 처음 자리는 지도가 준비된 때 한 번만 잡는다. 화면을 돌리거나 시트가 바뀌어도 보던 곳을 그대로 둔다.
  useEffect(() => {
    if (!map || placed.current) return;
    placed.current = true;
    const [west, south, east, north] = COUNTRY;
    map.fitBounds([[west, south], [east, north]], { animate: false, padding: { top: listInset ? TOP_COVER + 16 : 24, left: 24, right: 24, bottom: listInset ? listInset + BOTTOM_ROOM : 48 } });
  }, [map, listInset]);
  useEffect(() => {
    if (!map) return;
    const report = (event?: { originalEvent?: unknown; byHand?: boolean }) => onSeen(seen(map, listInset, sideInset, Boolean(event?.originalEvent ?? event?.byHand)));
    report();
    map.on("moveend", report); map.on("resize", report);
    return () => { map.off("moveend", report); map.off("resize", report); };
  }, [map, listInset, sideInset, onSeen]);
  useEffect(() => {
    if (!map || !camera || done.current === camera.turn) return;
    const first = done.current === null;
    done.current = camera.turn;
    const animate = !first && !window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if ("bounds" in camera) {
      const [west, south, east, north] = camera.bounds;
      const small = map.getContainer().clientWidth < 700, side = small ? 24 : 60;
      // 왼쪽에는 출발점 옆의 "출발" 글자가, 시트가 없으면 오른쪽에 내 위치 단추와 아래에 축척이 들어갈 자리를 둔다.
      map.fitBounds([[west, south], [east, north]], { animate, maxZoom: 15, padding: { top: small && coverInset ? 80 : side, left: Math.max(side, 56) + sideInset, right: coverInset ? side : 72, bottom: coverInset ? coverInset + side : 84 } });
    } else {
      map.easeTo({ center: camera.center, zoom: Math.max(map.getZoom(), camera.minZoom), offset: [sideInset / 2, -coverInset / 2], animate }, { byHand: camera.byHand });
    }
  }, [map, camera, coverInset, sideInset]);
  // 상세 카드에 가린 표식으로 키보드 초점이 가면 카드 밖으로 지도를 민다.
  useEffect(() => {
    if (!map || !sideInset) return;
    const container = map.getContainer();
    const reveal = ({ target }: FocusEvent) => {
      if (!(target instanceof HTMLElement) || !target.matches(".maplibregl-marker:focus-visible")) return;
      const { left, top, width, height } = target.getBoundingClientRect();
      if (!document.elementFromPoint(left + width / 2, top + height / 2)?.closest(".kt-detail-sheet")) return;
      map.panBy([left + width / 2 - container.getBoundingClientRect().left - sideInset - 60, 0], { animate: false });
    };
    container.addEventListener("focusin", reveal);
    return () => container.removeEventListener("focusin", reveal);
  }, [map, sideInset]);
  useEffect(() => {
    if (!map) return;
    // 배경의 채도를 낮춰 표식과 산길이 먼저 보이게 한다. 스타일이 바뀔 때마다 다시 적용한다.
    const soften = () => { for (const layer of map.getStyle()?.layers ?? []) if (layer.type === "raster") map.setPaintProperty(layer.id, "raster-saturation", -0.35); };
    map.on("style.load", soften); soften();
    // 화면 시험이 카메라를 확인할 수 있게 지도를 컨테이너에 매단다.
    const container = map.getContainer() as HTMLElement & { _maplibreMap?: MapLibreMap };
    container._maplibreMap = map;
    return () => { map.off("style.load", soften); delete container._maplibreMap; };
  }, [map]);
  return null;
}

/** 넓은 화면의 확대와 축소. 상세 카드가 가리지 않은 부분의 가운데를 기준으로 한다. 휴대폰은 두 손가락으로 한다. */
function ZoomButtons({ sideInset }: { sideInset: number }) {
  const map = useMap();
  const zoom = (step: 1 | -1) => {
    if (!map) return;
    const { clientWidth: width, clientHeight: height } = map.getContainer();
    map.easeTo({ zoom: map.getZoom() + step, around: map.unproject([(width + sideInset) / 2, height / 2]), animate: !window.matchMedia("(prefers-reduced-motion: reduce)").matches }, { byHand: true });
  };
  return <div className="forest-zoom" role="group" aria-label="지도 확대와 축소">
    <button type="button" aria-label="확대" title="확대" onClick={() => zoom(1)}><PlusIcon aria-hidden="true" /></button>
    <button type="button" aria-label="축소" title="축소" onClick={() => zoom(-1)}><MinusIcon aria-hidden="true" /></button>
  </div>;
}

const SOURCE = "trail-lines";
const LAYERS = [
  { id: "trail-halo", filter: ["!", ["get", "chosen"]], color: "#ffffff", width: 4, faded: .5, clear: .8 },
  { id: "trail-line", filter: ["!", ["get", "chosen"]], color: "#8a4b12", width: 2, faded: .35, clear: .75 },
  { id: "chosen-halo", filter: ["get", "chosen"], color: "#ffffff", width: 9, faded: 1, clear: 1 },
  { id: "chosen-line", filter: ["get", "chosen"], color: "#2d5a08", width: 5, faded: 1, clear: 1 },
  // 가는 선을 손가락으로도 누를 수 있게 넓고 투명한 선을 겹친다.
  { id: "trail-hit", filter: ["!", ["get", "chosen"]], color: "#8a4b12", width: 18, faded: 0, clear: 0 },
] as const;

/** 산의 모든 길. 고른 길은 굵은 초록이다. 끊긴 조각은 원본대로 떨어져 보인다. */
function TrailLines({ courses, chosen, onCourse }: { courses: Course[]; chosen: string | null; onCourse: (id: string) => void }) {
  const map = useMap();
  const pick = useEffectEvent((event: maplibregl.MapLayerMouseEvent) => {
    const id = event.features?.[0]?.properties?.id;
    if (typeof id === "string") onCourse(id);
  });
  const data = useMemo(() => ({ type: "FeatureCollection" as const, features: courses.map(course => ({
    type: "Feature" as const, properties: { id: course.id, chosen: course.id === chosen },
    geometry: { type: "MultiLineString" as const, coordinates: course.lines } })) }), [courses, chosen]);
  useEffect(() => {
    if (!map) return;
    const install = () => {
      if (!map.isStyleLoaded() || map.getSource(SOURCE)) return;
      map.addSource(SOURCE, { type: "geojson", data });
      for (const layer of LAYERS) map.addLayer({
        id: layer.id, type: "line", source: SOURCE, filter: layer.filter as unknown as maplibregl.FilterSpecification,
        layout: { "line-cap": "round", "line-join": "round" },
        paint: { "line-color": layer.color, "line-width": layer.width, "line-opacity": chosen ? layer.faded : layer.clear },
      });
    };
    const click = (event: maplibregl.MapLayerMouseEvent) => pick(event);
    const over = () => { map.getCanvas().style.cursor = "pointer"; };
    const out = () => { map.getCanvas().style.cursor = ""; };
    map.on("style.load", install); map.on("idle", install); install();
    map.on("click", "trail-hit", click); map.on("mouseenter", "trail-hit", over); map.on("mouseleave", "trail-hit", out);
    return () => {
      map.off("style.load", install); map.off("idle", install);
      map.off("click", "trail-hit", click); map.off("mouseenter", "trail-hit", over); map.off("mouseleave", "trail-hit", out);
      out();
      if (!map.getStyle()) return;
      for (const { id } of LAYERS) if (map.getLayer(id)) map.removeLayer(id);
      if (map.getSource(SOURCE)) map.removeSource(SOURCE);
    };
  }, [map, data, chosen]);
  return null;
}

const HERE: [number, number] = [0, 0];
const kindName = (place: Place) => KINDS.find(({ kind }) => kind === place.kind)?.name ?? "";

function Pin({ place, label = false, chosen = false, small = false, offset, onSelect }: { place: Place; label?: boolean; small?: boolean; offset?: [number, number]; chosen?: boolean; onSelect?: (place: Place) => void }) {
  return <Marker lngLat={[place.longitude, place.latitude]} ariaLabel={`${place.name}, ${kindName(place)}`} interactionId={`place:${place.id}`}
    offset={offset ?? HERE} zIndex={chosen ? 4 : undefined} onClick={onSelect && (() => onSelect(place))}>
    <span className="contents" title={place.name}>
      <MapMark color={kindColor(place.kind)} size={chosen ? "chosen" : small ? "small" : undefined} label={label ? place.name : null}><KindIcon icon={place.icon} /></MapMark>
    </span>
  </Marker>;
}

/** 여러 곳을 묶은 표식. 산길 화면의 시설 묶음(`small`)은 시설과 같은 색이고 작다. */
function Bunch({ cluster, index, pick, small = false, onOpen }: { cluster: Cluster; index: number; pick: boolean; small?: boolean; onOpen: (cluster: Cluster, index: number, element: HTMLElement) => void }) {
  return <Marker lngLat={[cluster.longitude, cluster.latitude]} isCluster zIndex={3} interactionId={`cluster:${index}`}
    ariaLabel={`${clusterCountLabel(cluster.count)} 묶음, ${pick ? "눌러 고르기" : "눌러 확대"}`}
    onClick={(_event, _context, marker) => onOpen(cluster, index, marker.getElement())}>
    {small ? <MapMark color={kindColor("park")} size="small" className="small-bunch">{cluster.count.toLocaleString()}</MapMark> : <MapClusterMark count={cluster.count} />}
  </Marker>;
}

/** 지도가 준비되기 전의 자리. 바꾸면 지도가 옮겨 가므로 늘 같은 값을 넘긴다. */
const CENTER: [number, number] = [127.75, 35.8];

export type ForestMapProps = {
  data: MapData | null; zoom: number; trail: Trail | null; course: Course | null; chosen: Place | null; me: [number, number] | null;
  /** 아래에서 목록 시트와 상세 시트가 가린 높이. */
  listInset: number; coverInset: number; camera: Camera | null;
  /** 목록 옆 상세 카드가 왼쪽에서 가린 폭. */
  sideInset: number; roomy: boolean;
  onMove: (center: [number, number], minZoom: number) => void; onSeen: (seen: Seen) => void; onSelect: (place: Place) => void; onCourse: (id: string) => void; children?: ReactNode;
};

export default function ForestMap({ data, zoom, trail, course, chosen, me, listInset, coverInset, sideInset, roomy, camera, onMove, onSeen, onSelect, onCourse, children }: ForestMapProps) {
  const basemap = useMapBasemap();
  const skipId = useId();
  const container = useRef<HTMLDivElement>(null);
  const picker = useRef<HTMLDivElement>(null);
  const [overlap, setOverlap] = useState<{ center: [number, number]; items: MapItem[]; opener: HTMLElement } | null>(null);
  const closeOverlap = () => { if (overlap?.opener.isConnected) overlap.opener.focus(); setOverlap(null); };
  const pick = (place: Place) => { setOverlap(null); onSelect(place); };

  // 서버에 보낸 값과 같은 자리에서 반올림해야 묶지 않은 산과 이름이 함께 나타난다.
  const named = Number(zoom.toFixed(1)) >= TRAIL_ZOOM;
  const offsets = useMemo(() => {
    if (!named || !data) return null;
    const single = data.items.filter(item => item.cluster === null && item.id !== chosen?.id);
    return trailOffsets(chosen ? [...single, chosen] : single, data.clusters, zoom);
  }, [named, data, chosen, zoom]);

  const facilities = useMemo(() => trail && bunchFacilities(trail.facilities, zoom), [trail, zoom]);

  const open = (cluster: Cluster, index: number, element: HTMLElement) => {
    const center: [number, number] = [cluster.longitude, cluster.latitude];
    const items = (facilities ?? data)?.items.filter(item => item.cluster === index) ?? [];
    if (picks(cluster, zoom) && items.length) {
      setOverlap({ center, items, opener: element });
      // 고르는 창이 옆의 상세 카드에 가리지 않게 그 자리를 가운데로 옮긴다.
      if (sideInset) onMove(center, zoom);
      requestAnimationFrame(() => picker.current?.querySelector("button")?.focus());
      return;
    }
    focusClusterCanvas(element, container.current?.querySelector<HTMLCanvasElement>("canvas.maplibregl-canvas") ?? null);
    onMove(center, closer(zoom));
  };

  return <div ref={container} className="kt-map-shell-map" role="region" aria-label="숲·산 지도" tabIndex={-1}>
    <MapMarkerSkipLink targetId={skipId} label="지도 건너뛰기" />
    <VWorldMapView apiKey={VWORLD_KEY} center={CENTER} zoom={6} minZoom={5} maxZoom={MAX_ZOOM} className="map-canvas" {...basemap.mapProps}
      navigation={false} geolocate={false} scale={roomy} loadTimeoutMs={15_000} loadingSkeleton={<MapStatusOverlay state="loading" />}
      errorFallback={errorFallback} unsupportedTileFallback={UNSUPPORTED_TILE}>
      {roomy ? <ZoomButtons sideInset={sideInset} /> : null}
      <MapLink listInset={listInset} coverInset={coverInset} sideInset={sideInset} camera={camera} onSeen={onSeen} />
      {trail ? <>
        <TrailLines courses={trail.courses} chosen={course?.id ?? null} onCourse={onCourse} />
        {facilities?.items.map(item => item.cluster === null ? <Pin key={item.id} place={item} small onSelect={pick} /> : null)}
        {facilities?.clusters.map((cluster, index) => <Bunch key={`${cluster.longitude},${cluster.latitude}`} cluster={cluster} index={index} pick={picks(cluster, zoom)} small onOpen={open} />)}
        {course ? <Marker lngLat={course.lines[0][0]} zIndex={5}><span className="start-mark"><span>출발</span></span></Marker> : null}
      </> : <>
        {data?.items.map(item => item.cluster === null && item.id !== chosen?.id
          ? <Pin key={item.id} place={item} label={item.kind === "trail" && named} offset={offsets?.get(item.id)} onSelect={pick} /> : null)}
        {data?.clusters.map((cluster, index) => <Bunch key={`${cluster.longitude},${cluster.latitude}`} cluster={cluster} index={index} pick={picks(cluster, zoom)} onOpen={open} />)}
        {chosen ? <Pin place={chosen} chosen /> : null}
      </>}
      {me ? <Marker lngLat={me} zIndex={2}><span className="me" role="img" aria-label="내 위치" /></Marker> : null}
      {overlap ? <Popup lngLat={overlap.center} closeButton closeOnClick={false} maxWidth="260px" onClose={closeOverlap}>
        <section aria-label="겹친 장소 고르기">
          <MapOverlapPicker items={overlap.items} itemKey={item => item.id} onSelect={pick} onDismiss={closeOverlap} listRef={picker}
            popupRoot={panel => panel.closest<HTMLElement>(".maplibregl-popup")} renderItem={item => item.name} />
        </section>
      </Popup> : null}
    </VWorldMapView>
    <MapMarkerSkipTarget id={skipId} />
    {children}
    {basemap.notice}
  </div>;
}
