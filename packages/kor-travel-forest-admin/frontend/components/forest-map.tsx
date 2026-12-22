// SPDX-License-Identifier: GPL-3.0-or-later
// SPDX-FileCopyrightText: 2026 Youn-sok Choi (digitie)
"use client";

import { vworldApiKey } from "@/lib/vworld-presentation";

import { MapPin } from "lucide-react";
import { toast } from "sonner";
import { refreshPublicFuel, type FuelRefreshBounds, type FuelRefreshRequest } from "@/lib/public-fuel";
import { useCallback, useEffect, useEffectEvent, useId, useMemo, useRef, useState, type CSSProperties, type RefObject, type ReactNode, type MouseEvent as ReactMouseEvent } from "react";
import { ClusterLayer, VWorldMapView, type ClusterPoint, type MapLibreMap } from "vworld-map-web";
import { focusClusterCanvas, MapOverlapPicker, sumClusterCounts } from "@kor-travel/ui/map-presentation";
import { MAP_MARKERS, clusterCountLabel, clusterFlyZoom } from "@kor-travel/ui/map-markers";
import { MapStatusOverlay, useMapBasemap } from "@kor-travel/ui/map-engine";
import { MapMarkerSkipLink, MapMarkerSkipTarget, useClusterZoomAnnouncement } from "@kor-travel/ui/map-marker-skip";
import { mapErrorFallback, mapUnavailableNotice } from "@/lib/map-error-fallback";
import { setWorkerUrl } from "maplibre-gl";
import { clusterAtScale, dateTime, hasCoordinates, hasFuelPrice, TransportError, forestGet, type Place, type PlaceKind } from "@/lib/journey";
import { collectionSourceLabel, fuelProductLabel, placeKindLabel } from "@/lib/forest-presentation";
import { placeMarkerColor, placeMarkerStyle, priceMarkerLabel, priceSpeech } from "@/lib/place-marker-style";
import { FuelPriceStatus, FuelViewportSummary, type FuelViewportStatistics } from "@/components/fuel-statistics";
import type { FuelAreaChoice } from "@/components/public-fuel-controls";
import type { FuelCenterSigungu, FuelViewportSigungu } from "@/lib/fuel-price-distribution";
import { MAP_FALLBACK_IMAGE } from "@/lib/map-fallback";
import { cn } from "@/lib/utils";
import { CameraRequest, ClusterBubble, MapMarkerButton, MarkerBadge, OverlapPopup, CollapsedAttribution, ZoomButtons, type CameraTarget } from "./map-overlays";
import { PlaceIcon, type PublicFuelPriceControls } from "./journey-controls";
import { FuelCertificationMarks, FuelQualityButton } from "./fuel-certification";
import { fuelCertifications } from "@/lib/fuel-certification";
import { InfoButton } from "./info-button";
import { PlaceInspector } from "./place-inspector";
import { FuelStationList, useFuelRankingProduct } from "./fuel-station-list";
import { sharedStationPath } from "@/lib/fuel-station-share";
import type { FuelRankingViewport } from "@/lib/fuel-viewport-ranking";
import { FuelBrandIcon } from "./fuel-brand-icon";
import { fuelBrand } from "@/lib/fuel-brands";
import { MapDetailOverlay, MapFilterBar, MapFilterField, MapFilterPanel, MapKindFilter, MapSearchFields, MapStage, MapWorkspace, MapTabs as Tabs, MapTabPanel as TabsContent, MapViewTabs, type MapViewportReadout } from "@kor-travel/ui/map-controls";
import { Button } from "@/components/ui/button";
import { FilterCombobox } from "./filter-combobox";
import { railLines } from "@/lib/rail-line-style";
import { layoutFuelRegionCards } from "@/lib/fuel-region-layout";
import { loadWithTransientRetry, retryNotice, useRetryReady, type RetryNotice } from "@/lib/place-retry";

type MapPoint = { id: string; lngLat: [number, number]; place: Place };
type Viewport = { min_longitude: string; min_latitude: string; max_longitude: string; max_latitude: string };
type ObservedFuelViewport = { ranking: FuelRankingViewport; exact: FuelRefreshBounds; query: Viewport; zoom: number };
type MapCluster = { longitude: number; latitude: number; count: number; kind_counts: Partial<Record<PlaceKind, number>> };
type FuelRegion = { region_key: string; label: string; product_code: string; average_price: number; station_count: number; longitude: number; latitude: number };
function FuelRegionLabel({ label, prices, products = FUEL_PRODUCTS, showProductName = true }: { label: string; prices: Map<string, FuelRegion>; products?: readonly string[]; showProductName?: boolean }) {
  return <span className="fuel-region-label"><strong>{label}<small>원/L</small></strong>
    {products.map(code => { const price = prices.get(code); return <span key={code} className="fuel-region-price">{showProductName ? <span>{fuelProductLabel(code)}</span> : null}<b>{price ? Math.round(price.average_price).toLocaleString("ko-KR") : "미제공"}</b></span>; })}
  </span>;
}
type PublicFuelControls = {
  priceOrder?: boolean;
  /** 지도에 점으로 보이는 현위치. 주유소로 이동할 때 함께 담는다. */
  userPosition?: [number, number];
  products: string[];
  onProductsChange: (products: string[]) => void;
  refreshEnabled?: boolean;
  /** 공개 유가 서버 필터 query(lib/public-fuel-filters.ts `publicFuelFilterQuery`). */
  filterQuery?: string;
  /** 지역 이동 열기. center는 지금 지도 중심 [경도, 위도](지역 칩이 없을 때 대화상자가 미리 고를 시군구를 찾는다). */
  onOpenRegion?: (current?: FuelAreaChoice, opener?: HTMLElement | null, center?: [number, number]) => void;
} & Pick<PublicFuelSummary, "mapTools" | "filters" | "onFiltersChange" | "selectedRegion" | "onClearRegion" | "linkedProduct">;

type PublicFuelSummary = NonNullable<Parameters<typeof FuelViewportSummary>[0]["publicFuel"]>;

type PlaceResponse = { fuel_regions?: FuelRegion[]; fuel_statistics?: FuelViewportStatistics[]; fuel_viewport_sigungu?: FuelViewportSigungu[]; fuel_viewport_sigungu_total?: number; fuel_center_sigungu?: FuelCenterSigungu | null; items: Place[]; total: number; truncated: boolean; clustered?: boolean; kind_totals?: Partial<Record<PlaceKind, number>>; clusters?: MapCluster[]; available_sources?: string[]; fuel_prices_stale?: boolean; fuel_prices_last_refreshed_at?: string | null };
const FUEL_PRODUCTS = ["B027", "D047", "B034", "C004", "K015"] as const;
const KINDS: PlaceKind[] = ["fuel_station", "rail_station", "ferry_port", "bus_terminal", "airport", "rest_area", "highway_incident", "public_parking_lot"];
type MapMode = "all" | "forest" | "fuel" | "parking";
const REFERENCE_LIST_KINDS = new Set<string>(["ferry_port", "bus_terminal", "public_parking_lot"]);
const FOREST_KINDS: PlaceKind[] = ["rail_station", "ferry_port", "bus_terminal", "airport", "rest_area", "highway_incident", "public_parking_lot"];
const MAP_CLUSTER_CACHE_TTL_MS = 20_000;
const MAP_CLUSTER_CACHE_MAX = 8;
const DEFAULT_VIEWPORT: Viewport = { min_longitude: "124", min_latitude: "32", max_longitude: "132", max_latitude: "39" };
const keyOf = (place: Place) => `${place.kind}:${place.id}`;
const fuelMapScope = (view: Viewport, zoom: number, products: string) =>
  `${view.min_longitude},${view.min_latitude},${view.max_longitude},${view.max_latitude}|${Math.floor(zoom)}|${products}`;
const withinBounds = ([longitude, latitude]: [number, number], bounds: Viewport | FuelRefreshBounds) =>
  longitude >= Number(bounds.min_longitude) && longitude <= Number(bounds.max_longitude)
  && latitude >= Number(bounds.min_latitude) && latitude <= Number(bounds.max_latitude);
const canRestoreFocus = (element: HTMLElement | null): element is HTMLElement => Boolean(element?.isConnected && element !== document.body && element.getClientRects().length && !element.closest("[inert], [hidden]") && getComputedStyle(element).visibility !== "hidden");


function quantizeViewport(bounds: { min_longitude: number; min_latitude: number; max_longitude: number; max_latitude: number }, zoom: number): Viewport {
  const precision = zoom >= 14 ? 4 : zoom >= 11 ? 3 : zoom >= 8 ? 2 : 1;
  const factor = 10 ** precision;
  return {
    min_longitude: (Math.floor(Math.max(-180, bounds.min_longitude) * factor) / factor).toFixed(precision),
    min_latitude: (Math.floor(Math.max(-90, bounds.min_latitude) * factor) / factor).toFixed(precision),
    max_longitude: (Math.ceil(Math.min(180, bounds.max_longitude) * factor) / factor).toFixed(precision),
    max_latitude: (Math.ceil(Math.min(90, bounds.max_latitude) * factor) / factor).toFixed(precision),
  };
}

// Next.js는 정적 참조만 번들에 넣는다. 빈 값·자리표시자는 라이브러리 `missing-api-key` 대체 화면으로 간다.
const VWORLD_KEY = vworldApiKey(process.env.NEXT_PUBLIC_VWORLD_API_KEY);
// Map과 같은 배선: v6의 worker와 shared를 predev/prebuild에서 함께 복사한다.
setWorkerUrl("/maplibre/maplibre-gl-worker.mjs");

// 장소와 도로 돌발은 각각 공용 크기의 원형 배지(maki 글리프 + 팔레트 색)를 쓴다. 이름은 배지에 쓰지 않고 hover 제목과
// 접근 이름으로만 준다. 주유소 가격은 Map 가격 마커처럼 배지 오른쪽의 흰 라벨에 한 줄씩 쓴다.
function MapMarker({ point, onSelect, selected, products, passThrough = selected, showProductName = true }: { point: MapPoint; onSelect: (place: Place, recenter: boolean, opener: HTMLElement) => void; selected: boolean; products: string[]; passThrough?: boolean; showProductName?: boolean }) {
  const place = point.place;
  const { markerIcon, markerColor } = placeMarkerStyle(place.kind);
  const priceLabel = place.kind === "fuel_station" ? priceMarkerLabel(place.prices, products, showProductName) : null;
  const title = [place.name, place.brand_name, ...(place.kind === "fuel_station" ? fuelCertifications(place).map((item) => item.label) : []), place.kind === "rail_station" ? place.line_names.join("·") : null].filter(Boolean).join(" · ");
  const ariaLabel = [placeKindLabel(place.kind), place.name, place.kind === "fuel_station" ? fuelBrand(place.brand_code, place.brand_name).name : null, ...(place.kind === "fuel_station" ? fuelCertifications(place).map((item) => item.label) : []), place.line_names.join(" · "), priceLabel ? priceSpeech(place.prices, products) : null, "상세 보기"].filter(Boolean).join(" ");
  // 선택 마커를 묶음 위에 그린다. 중심 이동으로 강조한 마커는 다시 눌러 상세를 열 수 있다.
  return <MapMarkerButton lngLat={point.lngLat} interactionId={point.id} zIndex={selected ? 4 : undefined} passThrough={passThrough} pressed={selected}
    className={cn("forest-map-marker", place.kind, selected && "is-selected")}
    title={priceLabel ? `${title} ${priceLabel.replace(/\n/g, " ")}` : title} ariaLabel={ariaLabel} onClick={opener => onSelect(place, true, opener)}>
    {place.kind === "fuel_station" ? <span className="fuel-marker-brand"><FuelBrandIcon code={place.brand_code} name={place.brand_name} className="fuel-brand-marker" /><FuelCertificationMarks place={place} /></span> : place.kind === "rail_station" ? <span className="rail-map-label"><span className="rail-map-lines">{railLines(place).map(line => <span key={line.name} className="rail-line-badge" style={{"--rail-line-color":line.color} as CSSProperties}>{line.label}</span>)}</span><span className="rail-map-name">{place.name}</span></span> : <MarkerBadge incident={place.kind === "highway_incident"} markerIcon={markerIcon} markerColor={markerColor} selected={selected} />}
    {priceLabel ? <span className="map-marker-price" style={{ "--marker-color": placeMarkerColor(place.kind) } as CSSProperties}>{priceLabel}</span> : null}
  </MapMarkerButton>;
}

type MapCamera = { center: [number, number]; zoom: number };
const DEFAULT_CAMERA: MapCamera = { center: [127.8, 36.2], zoom: 7 };

// 지도 mount 때 한 번 잡은 카메라만 VWorldMapView에 넘긴다. 실시간 카메라를 center/zoom prop으로 되먹이면 SDK가
// prop 변화마다 pending camera(기본 smooth easeTo 300ms)를 만들어, 연속 확대나 묶음·장소 연속 선택에서 옛 위치로
// 되돌아가거나 흔들린다. 목록→지도 재mount 때는 그때의 마지막 카메라로 다시 시작한다.
function MountCamera({ camera, children }: { camera: MapCamera; children: (camera: MapCamera) => ReactNode }) {
  const [initial] = useState(camera);
  return children(initial);
}

function OverlapList({ places, onSelect, onDismiss, listRef }: {
  places: Place[]; onSelect: (place: Place) => void; onDismiss: () => void; listRef: RefObject<HTMLDivElement | null>;
}) {
  return <section className="min-w-62 text-text-primary" aria-label="겹친 장소 선택">
    <MapOverlapPicker items={places} itemKey={keyOf} onSelect={onSelect} onDismiss={onDismiss} listRef={listRef}
      popupRoot={panel => panel.closest<HTMLElement>(".maplibregl-popup")}
      renderItem={place => <>
        <span className="size-2.25 shrink-0 rounded-full bg-(--marker-color) shadow-[0_0_0_3px_color-mix(in_srgb,var(--marker-color)_13%,transparent)]"
          style={{ "--marker-color": placeMarkerColor(place.kind) } as CSSProperties} aria-hidden="true" />
        <span className="shrink-0 rounded-full bg-surface-subtle px-1.5 py-1 text-[10px] leading-none font-extrabold text-text-secondary" aria-hidden="true">{placeKindLabel(place.kind)}</span>
        <span className="min-w-0 flex-1 truncate font-semibold">{place.name}</span>
      </>} />
  </section>;
}

type ForestMapProps = { places?: Place[]; selectedPlace?: Place | null; onSelectPlace?: (place: Place) => void; mode?: MapMode; details?: ReactNode; detailTitle?: ReactNode; onCloseDetails?: () => void; focusRevision?: number; layers?: ReactNode; detailKey?: string; mapFeatureCount?: number; listFeatureCount?: number; listCount?: number; listContent?: ReactNode; listPlaces?: boolean; toolbar?: ReactNode; feedback?: ReactNode; filterSummary?: string; view?: "map" | "list"; onViewChange?: (view: "map" | "list") => void; load?: typeof forestGet; mapOnly?: boolean; publicFuel?: PublicFuelControls };
type ForestMapState = ReturnType<typeof useForestMap>;

function useFuelMapActions(controls: PublicFuelControls | undefined, map: ForestMapState) {
  const { refreshing, refreshPrices } = usePublicFuelRefresh(controls?.refreshEnabled, map.setReload);
  return publicFuelActions({
    controls, bounds: map.refreshViewport, current: map.current, refreshing, refreshPrices, freshness: map.fuelFreshness,
    loading: map.pending.length > 0, failed: map.failed.length > 0, clearSelection: () => map.setSelected(null),
    mapCenter: map.mapViewport ? [map.mapViewport.longitude, map.mapViewport.latitude] : map.initialCenter ?? DEFAULT_CAMERA.center,
  });
}

const nestedPopup = 'dialog, [role="dialog"], [role="alertdialog"], [role="menu"], [role="listbox"], [popover]';

function usePublicDetailEscape(open: boolean, workbench: RefObject<HTMLElement | null>, dismiss: () => void) {
  const close = useEffectEvent(dismiss);
  useEffect(() => {
    if (!open) return;
    // 자식 팝업과 도구가 먼저 Escape를 처리한다. 포털 밖 작업면에서 남은 이벤트만 받는다.
    const handle = (event: KeyboardEvent) => {
      if (event.key !== "Escape" || event.defaultPrevented || event.isComposing) return;
      const target = event.target;
      if (!(target instanceof Element) || !workbench.current?.contains(target) || target.closest(nestedPopup)) return;
      event.preventDefault();
      close();
    };
    window.addEventListener("keydown", handle);
    return () => window.removeEventListener("keydown", handle);
  }, [open, workbench]);
}

function keepCoveredControlVisible(event: React.FocusEvent<HTMLElement>, panel: HTMLElement | null) {
  const target = event.target;
  if (!panel || panel.contains(target) || !event.currentTarget.contains(target) || target.closest(nestedPopup)) return;
  const box = target.getBoundingClientRect();
  // 넓은 화면에서 노출된 지도·목록 버튼에는 계속 초점을 둘 수 있다.
  if (box.width && box.height && panel.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2))) {
    panel.focus({ preventScroll: true });
  }
}

export function ForestMap(props: ForestMapProps) {
  const { mode = "all", load = forestGet, publicFuel, toolbar, mapOnly = false } = props;
  const map = useForestMap({ ...props, fuelProducts: publicFuel?.products, fuelFilterQuery: publicFuel?.filterQuery, userPosition: publicFuel?.userPosition });
  const actions = useFuelMapActions(publicFuel, map);
  const rankingProduct = useFuelRankingProduct(map.products);
  function inspector(panelView: "map" | "list") {
    if (!(map.embedded ? props.details : map.current)) return null;
    return <MapInspector {...map} panelView={panelView} load={load} details={props.details}
      detailTitle={props.detailTitle} publicFuel={actions.detail && { ...actions.detail, activeProduct: publicFuel?.priceOrder ? rankingProduct.product : undefined }} />;
  }
  const { publicDetailOpen } = map;
  const workbench = useRef<HTMLElement>(null);
  usePublicDetailEscape(publicDetailOpen, workbench, map.closeDetail);
  return <section ref={workbench} className={cn("map-workbench", publicFuel && "public-fuel-workbench", publicFuel?.priceOrder !== undefined && "public-fuel-map-layout")}
    data-station-centered={map.centeredStation || undefined}
    aria-label={mode === "fuel" ? "유가 지도" : "교통 장소 지도"}
    onFocus={publicDetailOpen ? event => keepCoveredControlVisible(event, map.detail.current) : undefined}>
    <MapWorkspace expandable={!mapOnly} ref={map.workspace} className={map.embedded ? "embedded-map" : "forest-map-workspace"}
      onClickCapture={publicFuel ? undefined : event => captureDetailOpener(event, map.detail, map.detailOpener)}>
      {!publicFuel && (toolbar || !map.embedded) && <MapSearchFilters {...map} mode={mode} toolbar={toolbar} filterSummary={props.filterSummary} />}
      <ForestMapTabs map={map} options={props} mode={mode} load={load} fuelSummary={actions.summary}
        inspector={publicFuel ? undefined : inspector} />
      {publicFuel && toolbar}
    </MapWorkspace>
    {publicFuel?.priceOrder !== undefined && <FuelStationList rankingProduct={rankingProduct} sorted={publicFuel.priceOrder} viewport={map.rankingViewport}
      products={map.products} filters={publicFuel.filters} items={map.visiblePoints.map(point => point.place)} clustered={map.serverClustered}
      selectedId={map.current?.id} onCenter={map.centerStation} onSelect={(place, opener) => map.selectPlace(place, false, opener)} />}
    {publicDetailOpen && <div className="public-fuel-detail-layer">{inspector(map.view)}</div>}
  </section>;
}

function ForestMapTabs({ map, options, mode, load, fuelSummary, inspector }: {
  map: ForestMapState; options: ForestMapProps; mode: NonNullable<ForestMapProps["mode"]>; load: typeof forestGet;
  fuelSummary?: PublicFuelSummary; inspector?: (panelView: "map" | "list") => ReactNode;
}) {
  const { publicFuel, mapOnly, feedback, listPlaces = true, listContent } = options;
  const retrying = map.retrying.length > 0 && map.pending.length > 0;
  const status = <MapQueryStatus {...map} feedback={feedback} fuelStatistics={!map.embedded && mode === "fuel"} listAvailable={!mapOnly} />;
  const summary = <MapStatusSummary {...map} mode={mode} load={load} publicFuel={fuelSummary} status={status} retrying={retrying} />;
  return <Tabs value={map.view} onValueChange={value => {
    if (value === "map" || value === "list") { map.setView(value); map.setFiltersExpanded(false); }
  }} className="min-h-0">
    {!mapOnly && <MapResultTabs {...map} listCount={options.listCount} listPlaces={listPlaces} listFeatureCount={options.listFeatureCount}
      mapFeatureCount={options.mapFeatureCount} retrying={retrying} />}
    <TabsContent className="min-h-0" value="map">
      <MapStage className={mode === "fuel" ? "fuel-map-stage" : undefined} summary={summary} detail={inspector?.("map")}>
        <ForestMapCanvas {...map} layers={options.layers} fuelOnly={mode === "fuel"} publicFuel={Boolean(publicFuel)} listAvailable={!mapOnly} />
        {publicFuel?.mapTools && <div className="public-fuel-locate">{publicFuel.mapTools.locationButton}</div>}
      </MapStage>
    </TabsContent>
    {!mapOnly && <TabsContent className="min-h-0 data-[state=inactive]:hidden" value="list" forceMount>
      <MapStage view="list" detail={map.view === "list" ? inspector?.("list") : null}>
        <div className="map-primary"><MapPlaceRows {...map} status={status} listContent={listContent} listPlaces={listPlaces} /></div>
      </MapStage>
    </TabsContent>}
    <MapFuelGuidance {...map} mode={mode} />
  </Tabs>;
}

/** 지도 범위 업데이트를 지금 못 쓰는 이유(가격 아이콘 툴팁). 범위가 정해지지 않은 까닭이 조회 중·실패면 그것을 먼저 말한다. */
function viewportRefreshBlock(enabled: boolean | undefined, filterQuery: string | undefined, bounds: FuelRefreshBounds | undefined, loading: boolean, failed: boolean) {
  if (!enabled) return "disabled" as const;
  if (filterQuery) return "filters" as const;
  if (bounds) return undefined;
  return failed ? "failed" as const : loading ? "loading" as const : "range" as const;
}

function publicFuelActions({
  controls, bounds, current, refreshing, refreshPrices, freshness, loading, failed, clearSelection, mapCenter,
}: {
  controls?: PublicFuelControls; bounds?: FuelRefreshBounds; current?: Place | null;
  refreshing: boolean; refreshPrices: (target: FuelRefreshRequest) => Promise<void>;
  freshness?: { stale: boolean; lastRefreshedAt?: string | null }; loading: boolean; failed: boolean;
  clearSelection: () => void; mapCenter: [number, number];
}) {
  if (!controls) return {};
  const { products, refreshEnabled } = controls;
  // 필터를 켠 화면의 일괄 업데이트는 서버가 필터 없이 화면 안 전체 주유소 수로 판단해 거절할 수 있어 제공하지 않는다
  // (주유소 상세의 개별 업데이트는 그대로).
  const refreshViewport = refreshEnabled && bounds && !controls.filterQuery ? () => {
    void refreshPrices({ viewport: { ...bounds, product_codes: products } });
  } : undefined;
  const refreshStation = refreshEnabled && current?.kind === "fuel_station" ? () => {
    void refreshPrices({ station_id: current.id });
  } : undefined;
  const summary: PublicFuelSummary = {
    mapTools: controls.mapTools,
    products,
    onProductsChange: values => { clearSelection(); controls.onProductsChange(values); },
    onRefresh: freshness?.stale ? refreshViewport : undefined,
    refreshing,
    priceFreshness: freshness,
    refreshBlocked: viewportRefreshBlock(refreshEnabled, controls.filterQuery, bounds, loading, failed),
    filterQuery: controls.filterQuery,
    filters: controls.filters,
    // 필터도 유종과 같은 규칙이다: 조건이 바뀌면 그 주유소가 지도에서 빠질 수 있어 열린 상세를 닫는다.
    onFiltersChange: controls.onFiltersChange ? values => { clearSelection(); controls.onFiltersChange?.(values); } : undefined,
    selectedRegion: controls.selectedRegion,
    onClearRegion: controls.onClearRegion,
    linkedProduct: controls.linkedProduct ? { ...controls.linkedProduct, onUseSaved: () => { clearSelection(); controls.linkedProduct?.onUseSaved(); } } : undefined,
    onOpenRegion: controls.onOpenRegion ? (region, opener) => controls.onOpenRegion?.(region, opener, mapCenter) : undefined,
  };
  return { summary, detail: { onRefresh: refreshStation, refreshing, products, filterQuery: controls.filterQuery } };
}

function usePublicFuelRefresh(enabled: boolean | undefined, setReload: ReturnType<typeof useForestMap>["setReload"]) {
  const [refreshing, setRefreshing] = useState(false);
  const refreshInFlight = useRef(false);

  async function refreshPrices(target: FuelRefreshRequest) {
    if (!enabled || refreshInFlight.current) return;
    refreshInFlight.current = true;
    setRefreshing(true);
    try {
      const { results } = await refreshPublicFuel(target);
    if (!results.length) {
      toast.info("현재 범위에 업데이트할 주유소가 없습니다.");
      return;
    }
      const successful = results.filter(({ status }) => status === "updated" || status === "unchanged");
      if (!successful.length) {
        if (results.some(({ status }) => status === "cooldown")) {
          setReload(value => value + 1);
          toast.info("최근 갱신 요청이 있었습니다. 잠시 뒤 다시 시도해 주세요.");
        } else if (results.some(({ status }) => status === "rate_limited")) {
          toast.info("잠시 뒤 유가 업데이트를 다시 시도해 주세요.");
        } else {
          toast.error("유가를 업데이트하지 못했습니다.");
        }
        return;
      }
      setReload(value => value + 1);
      if (successful.length !== results.length) toast.warning(`주유소 ${successful.length}곳 업데이트 완료 · 일부 실패`);
      else if (successful.every(({ status }) => status === "unchanged")) toast.success("유가 업데이트 완료 · 가격 변화 없음");
      else toast.success("유가 업데이트 완료");
    } catch (error) {
      toast.error(error instanceof TransportError ? error.message : "유가를 업데이트하지 못했습니다.");
    } finally {
      refreshInFlight.current = false;
      setRefreshing(false);
    }
  }
  return { refreshing, refreshPrices };
}

function MapStatusSummary({ status, embedded, mode, loaded, pending, failed, current, fuelDetailScopeExpanded, setFuelDetailScopeExpanded, publicFuel, load, retrying }: { status: ReactNode; mode: MapMode; publicFuel?: PublicFuelSummary; load: typeof forestGet; retrying: boolean } & Pick<ReturnType<typeof useForestMap>, "embedded" | "loaded" | "pending" | "failed" | "current" | "fuelDetailScopeExpanded" | "setFuelDetailScopeExpanded">) {
  return <>
    <div className="map-feedback">{status}</div>
    {!embedded && mode === "fuel" ? <FuelViewportSummary publicFuel={publicFuel ? {
      ...publicFuel, load, sigungu: loaded.fuel_station?.fuel_viewport_sigungu ?? [], center: loaded.fuel_station?.fuel_center_sigungu,
    } : undefined} items={loaded.fuel_station?.fuel_statistics ?? []} pending={pending.length > 0} retrying={retrying} failed={failed.length > 0}
      detailOpen={Boolean(current)} detailExpanded={fuelDetailScopeExpanded} onDetailExpandedChange={setFuelDetailScopeExpanded}
      pricesStale={loaded.fuel_station?.fuel_prices_stale} pricesLastRefreshedAt={loaded.fuel_station?.fuel_prices_last_refreshed_at} /> : null}
  </>;
}

function MapFuelGuidance({ embedded, mode, view, kinds, loaded }: { mode: MapMode } & Pick<ReturnType<typeof useForestMap>, "embedded" | "view" | "kinds" | "loaded">) {
  return !embedded && !(mode === "fuel" && view === "map") ? <FuelMapGuidance kinds={kinds} loaded={loaded} /> : null;
}

// 숨은 panel의 자식은 opener로 저장하지 않아 닫기 뒤 보이는 컨트롤로 복귀한다.
function captureDetailOpener(event: ReactMouseEvent<HTMLElement>, detail: RefObject<HTMLElement | null>, openerRef: RefObject<HTMLElement | null>) {
  const opener = event.target instanceof Element ? event.target.closest<HTMLElement>("button, a") : null;
  if (opener && !detail.current?.contains(opener) && (opener.closest(".map-place-list") || opener.closest("[data-interaction-id]"))) openerRef.current = opener;
}


function truncatedListKinds(embedded: boolean, view: "map" | "list", kinds: PlaceKind[], loaded: Record<string, PlaceResponse>) {
  return !embedded && view === "list" ? kinds.filter(kind => loaded[kind]?.truncated === true) : [];
}

const mapClusterDetailZoom = (mode: MapMode) => mode === "fuel" ? 10 : 11;
const fuelQueryDetailZoom = (mode: MapMode) => mode === "fuel" ? 10 : 12;
// 공개 유가 지역 카드의 단위: 서버는 zoom 8 미만이면 시/도, 그 위로는 시군구 카드를 내고, 상세 zoom부터는 카드가 없다.
const publicFuelRegionBucket = (zoom: number) => Math.floor(zoom) < 8 ? "sido" : Math.floor(zoom) < fuelQueryDetailZoom("fuel") ? "sigungu" : "detail";
const NO_FUEL_REGIONS: FuelRegion[] = [];
// 공개 유가: 지역 이동(fitBounds)·확대처럼 카드 단위(시/도 ↔ 시군구 ↔ 상세)가 바뀌면 새 응답이 올 때까지 옛 단위의 카드를
// 그리지 않는다. 남겨 두면 새 화면 밖에 있는 옛 카드가 화면 가장자리로 밀려 몰린다. 관리 화면은 받은 그대로다.
function currentFuelRegions(loaded: { rows: FuelRegion[]; zoom?: number }, isPublicFuel: boolean, live: MapViewportReadout | null, settledZoom: number) {
  if (!isPublicFuel || loaded.zoom === undefined) return loaded.rows;
  const liveZoom = live ? live.zoom : settledZoom;
  return publicFuelRegionBucket(liveZoom) === publicFuelRegionBucket(loaded.zoom) ? loaded.rows : NO_FUEL_REGIONS;
}
const MODE_KINDS: Record<MapMode, PlaceKind[]> = { all: KINDS, forest: FOREST_KINDS, fuel: ["fuel_station"], parking: ["public_parking_lot"] };
const mapAllowedKinds = (mode: MapMode) => MODE_KINDS[mode];
const mapKindParameter = (mode: MapMode) => mode === "fuel" ? "kind" : "kinds";

function partitionMapPayload(payload: PlaceResponse, kinds: string[], publicFuel: boolean) {
  const byKind: Record<string, PlaceResponse> = {};
  for (const kind of kinds) {
    const items = payload.items.filter(item => item.kind === kind);
    const total = payload.kind_totals?.[kind as PlaceKind] ?? items.length;
    byKind[kind] = {
      ...payload, items, total,
      truncated: !payload.clustered && (total > items.length || (publicFuel && payload.truncated)),
    };
  }
  return byKind;
}

function mapPlaceSearch({
  kinds, viewport, zoom, perKindLimit, mode, includeSources, sources, query, products, publicFuel, filterQuery = "",
}: {
  kinds: string[]; viewport: Viewport; zoom: number; perKindLimit: number;
  mode: MapMode; includeSources: boolean;
  sources: string; query: string; products: string; publicFuel: boolean; filterQuery?: string;
}) {
  const search = new URLSearchParams({
    [mapKindParameter(mode)]: kinds.join(","),
    limit: String(Math.min(900, perKindLimit * kinds.length)),
    zoom: String(Math.floor(zoom)),
    include_sources: String(includeSources),
    ...viewport,
  });
  if (sources) search.set("sources", sources);
  if (query.trim()) search.set("query", query.trim());
  if (products && kinds.includes("fuel_station") && (publicFuel || zoom >= fuelQueryDetailZoom(mode))) {
    search.set("product_codes", products);
  }
  if (mode === "fuel") search.set("include_fuel_statistics", "true");
  // 화면 안 시군구 칩은 공개 유가 화면에서만 요청한다(관리 지도 응답은 그대로).
  if (publicFuel && kinds.includes("fuel_station")) {
    search.set("include_viewport_sigungu", "true");
    // 지역 칩 기본값(지도 중심 시군구). 조회 범위(정밀도 격자로 바깥 반올림)의 가운데라 실제 중심과 반 칸 이내이고,
    // 범위에서만 나오므로 지도를 옮겨도 요청 수·응답 캐시 키는 지금과 같다.
    // 지도가 첫 이동(moveend)을 알리기 전의 기본 범위(124~132, 32~39)는 실제 카메라 중심(127.8, 36.2)과 대칭이 아니라
    // 묻지 않는다. 그동안(또는 지도를 그리지 못하면 계속) 칩은 "화면에서 주유소가 가장 많은 시군구"로 대신한다.
    if (viewport !== DEFAULT_VIEWPORT) {
      const center = viewportCenter(viewport);
      search.set("center_longitude", center.longitude);
      search.set("center_latitude", center.latitude);
    }
  }
  // 공개 유가 서버 필터: 마커·묶음·통계·지역 카드·시군구 칩이 같은 조건으로 계산된다.
  if (publicFuel && filterQuery) for (const [key, value] of new URLSearchParams(filterQuery)) search.set(key, value);
  return search;
}

function viewportCenter(viewport: Viewport) {
  const middle = (low: string, high: string) => ((Number(low) + Number(high)) / 2).toFixed(5);
  return { longitude: middle(viewport.min_longitude, viewport.max_longitude), latitude: middle(viewport.min_latitude, viewport.max_latitude) };
}

function filterForestMapItems(items: Place[], sources: Set<string>, products: Set<string>, query: string) {
  const needle = query.trim().toLocaleLowerCase();
  return items.filter(item => {
    if (sources.size && !sources.has(item.source)) return false;
    if (needle && ![item.name, item.brand_name, item.address, item.subtitle, item.provider_id, ...item.line_names]
      .join(" ").toLocaleLowerCase().includes(needle)) return false;
    return !products.size || item.kind !== "fuel_station"
      || item.prices?.some(price => hasFuelPrice(price) && products.has(price.product_code));
  });
}

function publicSelectedFuelPlace(selected: Place | null, items: Place[], products: Set<string>) {
  if (!selected) return null;
  const loaded = items.find(item => keyOf(item) === keyOf(selected));
  if (loaded) return loaded;
  return !products.size || selected.prices?.some(price => hasFuelPrice(price) && products.has(price.product_code))
    ? selected : null;
}

function eligibleFuelViewport({
  bounds, loadedMapScope, productsKey, points, fuelResponse, serverClustered, pending, failed,
}: {
  bounds?: ObservedFuelViewport; loadedMapScope: string; productsKey: string; points: MapPoint[];
  fuelResponse?: PlaceResponse; serverClustered: boolean; pending: string[]; failed: string[];
}) {
  if (!bounds || !fuelResponse || fuelResponse.truncated || serverClustered || pending.length || failed.length) return undefined;
  if (loadedMapScope !== fuelMapScope(bounds.query, bounds.zoom, productsKey)) return undefined;
  const count = points.filter(point => withinBounds(point.lngLat, bounds.exact)).length;
  return count >= 1 && count < 10 ? bounds.exact : undefined;
}

function onlyRailStations(items: Place[]) {
  return items.length > 0 && items.every(item => item.kind === "rail_station");
}

// 조회·선택·요청 수명은 이 도메인 훅이, 아래 컴포넌트는 표현을 소유한다.
function useForestMap({ places, selectedPlace, onSelectPlace, mode = "all", details, onCloseDetails, focusRevision = 0, detailKey, view: controlledView, onViewChange, load = forestGet, fuelProducts, fuelFilterQuery = "", userPosition }: { userPosition?: [number, number]; places?: Place[]; selectedPlace?: Place | null; onSelectPlace?: (place: Place) => void; mode?: MapMode; details?: ReactNode; detailTitle?: ReactNode; onCloseDetails?: () => void; focusRevision?: number; layers?: ReactNode; detailKey?: string; mapFeatureCount?: number; listFeatureCount?: number; listCount?: number; listContent?: ReactNode; listPlaces?: boolean; toolbar?: ReactNode; feedback?: ReactNode; filterSummary?: string; view?: "map" | "list"; onViewChange?: (view: "map" | "list") => void; load?: typeof forestGet; fuelProducts?: string[]; fuelFilterQuery?: string }) {
  const controlId = useId();
  const embedded = places !== undefined;
  const allowedKinds = mapAllowedKinds(mode);
  const [initial] = useState(() => initialMapCamera(embedded));
  const [kinds, setKinds] = useState<PlaceKind[]>(allowedKinds);
  const [selectedSources, setSelectedSources] = useState<string[]>([]);
  const [localProducts, setProducts] = useState<string[]>([]);
  const products = fuelProducts ?? localProducts;
  const isPublicFuel = fuelProducts !== undefined;
  const [query, setQuery] = useState("");
  const [overlap, setOverlap] = useState<{ scope: string; places: Place[] }>({ scope: "", places: [] });

  const [clusterAnchor, setClusterAnchor] = useState<[number, number]>([127.8, 36.2]);
  const [stationCentered, setStationCentered] = useState(false);
  const [cameraTarget, setCameraTarget] = useState<Omit<CameraTarget, "id"> | undefined>(initial.camera);
  const [focusStationCamera, setFocusStationCamera] = useState(true);
  const [cameraRequest, setCameraRequest] = useState(0);
  const clusterList = useRef<HTMLDivElement | null>(null);
  const [searchQuery, setSearchQuery] = useState("");
  const [localView, setLocalView] = useState<"map" | "list">("map");
  const view = controlledView ?? localView;
  const setView = (value: "map" | "list") => { setLocalView(value); onViewChange?.(value); };
  const [selected, setSelected] = useState<Place | null>(null);
  const { viewport, zoom, mapViewport, visibleBounds, mapSize, mapContainer, moved } = useForestMapViewport(initial, view, isPublicFuel);
  const queryInput = useRef<HTMLInputElement | null>(null);
  const filterTrigger = useRef<HTMLButtonElement | null>(null);
  const workspace = useRef<HTMLDivElement | null>(null);
  const [filtersExpanded, setFiltersExpanded] = useState(false);
  const [fuelDetailScopeExpanded, setFuelDetailScopeExpanded] = useState(false);
  const basemap = useMapBasemap();
  // 지도를 열 수 없는 실패 code(키 없음·WebGL 등). 지도 판(공용 MapStatusOverlay)과 별도로 상태줄에 짧게 알린다.
  const [mapFailureCode, setMapFailureCode] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  const selectedEntry = selectedPlace === undefined ? selected : selectedPlace;
  const kindsKey = kinds.join(",");
  const sourcesKey = selectedSources.join(",");
  const productsKey = products.join(",");
  // 공개 유가 서버 필터(셀프·상표 등)의 query 문자열. 관리 화면은 빈 문자열이다.
  const filterQuery = fuelFilterQuery;
  // 조회 이동은 선택 팝업을 보존하고 검색 조건의 정체가 바뀌면 파생 목록에서 제외한다.
  const overlapScope = `${kindsKey}|${sourcesKey}|${searchQuery}|${productsKey}|${filterQuery}|${view}|${mode}`;
  const clusterPlaces = overlap.scope === overlapScope ? overlap.places : [];
  const setClusterPlaces = (places: Place[]) => setOverlap({ scope: overlapScope, places });
  const perKindLimit = Math.min(300, Math.floor(900 / Math.max(1, kinds.length)));
  const { loaded, knownSources, fuelRegions, fuelFreshness, serverClusters, serverClustered, serverTotal, loadedMapScope, pending, failed, failureNotice, retrying } = useForestMapResults({
    embedded, kindsKey, perKindLimit, viewport, zoom, reload, sourcesKey, searchQuery, productsKey, filterQuery, view, mode, isPublicFuel, load,
  });
  const regionMarkers = useFuelRegionCards({
    fuelRegions: currentFuelRegions(fuelRegions, isPublicFuel, mapViewport, zoom), mapContainer, view, serverClustered, mapViewport, mapSize,
    hideOffscreen: isPublicFuel,
  });
  const partialListKinds = truncatedListKinds(embedded, view, kinds, loaded);
  const sources = useMemo(() => [...new Set([...knownSources, ...(places ?? []).map((item) => item.source)])], [places, knownSources]);
  const all = useMemo(() => places ?? kinds.flatMap((kind) => loaded[kind]?.items ?? []), [places, kinds, loaded]);
  const sourceSet = useMemo(() => new Set(selectedSources), [selectedSources]);
  const productSet = useMemo(() => new Set(products), [products]);
  const items = useMemo(() => filterForestMapItems(all, sourceSet, productSet, embedded ? query : ""),
    [all, embedded, query, sourceSet, productSet]);
  const points = useMemo<MapPoint[]>(() => items.filter(hasCoordinates).map((place) => ({ id: keyOf(place), lngLat: [place.longitude, place.latitude], place })), [items]);
  const visiblePoints = points.filter(point => withinBounds(point.lngLat, viewport));
  const current = isPublicFuel ? publicSelectedFuelPlace(selectedEntry, items, productSet) : selectedEntry;
  useRankedStationDetails(isPublicFuel && !stationCentered, selected, current, setSelected, load);
  const refreshViewport = eligibleFuelViewport({
    bounds: visibleBounds, loadedMapScope, productsKey: filterQuery ? `${productsKey}|${filterQuery}` : productsKey, points, fuelResponse: loaded.fuel_station,
    serverClustered, pending, failed,
  });
  const cluster = !serverClustered && clusterAtScale(zoom, (Number(viewport.min_latitude) + Number(viewport.max_latitude)) / 2, visiblePoints.length, mapSize.width, mapSize.height, mapClusterDetailZoom(mode));
  const markerPoints = embedded ? points : visiblePoints;
  const railOnly = onlyRailStations(items);
  const { groupedPoints, selectedPoint } = useMarkerSelection(markerPoints, points, current);
  const detailPlace = stationCentered ? null : current;
  const publicDetailOpen = Boolean(isPublicFuel && detailPlace);
  const focusMapControl = () => (mapContainer.current?.querySelector<HTMLElement>(".maplibregl-canvas") ?? (filterTrigger.current?.getClientRects().length ? filterTrigger.current : workspace.current?.querySelector<HTMLElement>('[role="tab"][aria-selected="true"]')))?.focus({ preventScroll: true });
  const { detail, detailOpener, mapDetail, listDetail, dismissEmbeddedDetail } = useMapDetailFocus({
    view, embedded, current: detailPlace, detailKey, details, focusRevision, cameraRequest, onCloseDetails, focusMapControl, isPublicFuel,
  });
  // 겹친 지점 팝업을 연 묶음 원. 닫기(×·Escape) 뒤 포커스를 그 자리로 돌려준다. 장소를 고르면 상세로 간다.
  const overlapOpener = useRef<HTMLElement | null>(null);
  const overlapFocusCleanup = useRef<(() => void) | null>(null);
  useEffect(() => () => overlapFocusCleanup.current?.(), []);
  const closeOverlap = () => {
    overlapFocusCleanup.current?.();
    const opener = overlapOpener.current;
    overlapOpener.current = null;
    setClusterPlaces([]);
    overlapFocusCleanup.current = restoreOverlapFocus(opener, mapContainer.current);
  };
  const selectPlace = (place: Place, recenter = true, opener?: HTMLElement) => {
    if (isPublicFuel) {
      setStationCentered(false);
      detailOpener.current = opener ?? overlapOpener.current;
    }
    setFocusStationCamera(recenter);
    overlapOpener.current = null;
    setClusterPlaces([]); setCameraTarget(undefined);
    // 같은 장소를 다시 골라도(손으로 지도를 옮긴 뒤) 다시 그 자리로 이동하도록 요청 번호를 올린다.
    setCameraRequest((value) => value + 1);
    setSelected(place); onSelectPlace?.(place);
    if (!embedded) requestAnimationFrame(() => {
      detail.current?.focus({ preventScroll: true });
    });
  };

  useEffect(() => {
    if (query === searchQuery) return;
    const debounce = setTimeout(() => { setSearchQuery(query); setSelected(null); }, 250);
    return () => clearTimeout(debounce);
  }, [query, searchQuery]);


  // 카메라 요청 정체: 장소 key(부모가 선택을 바꾼 경우)와 요청 번호(같은 묶음·장소를 다시 누른 경우).
  // 현재 zoom은 이동 목표 계산에만 쓰고 정체에는 넣지 않는다 — 넣으면 손으로 확대할 때마다 다시 끌려간다.
  const camera = useMemo<CameraTarget | undefined>(() => cameraTarget ? { ...cameraTarget, id: `camera:${cameraRequest}` }
    : focusStationCamera && current && hasCoordinates(current) ? { center: [current.longitude, current.latitude], zoom: Math.max(zoom, 11), id: `${keyOf(current)}:${cameraRequest}:${focusRevision}` } : undefined,
  [current, cameraTarget, cameraRequest, focusRevision, focusStationCamera]); // eslint-disable-line react-hooks/exhaustive-deps
  function centerStation(place: Place) {
    if (!hasCoordinates(place)) return;
    detailOpener.current = null;
    overlapOpener.current = null;
    setClusterPlaces([]);
    setStationCentered(true);
    setSelected(place);
    setCameraTarget({ center: [place.longitude, place.latitude], withPrevious: { user: userPosition } });
    setCameraRequest(value => value + 1);
    requestAnimationFrame(focusMapControl);
  }
  function showCurrentOnMap() {
    if (isPublicFuel && current) {
      centerStation(current);
      return;
    }
    setView("map");
    setFocusStationCamera(true);
    setCameraRequest(value => value + 1);
  }
  const focusFilters = () => { if (queryInput.current?.getClientRects().length) queryInput.current.focus({ preventScroll: true }); else focusMapControl(); };
  const closeDetail = () => {
    const opener = detailOpener.current;
    detailOpener.current = null;
    setSelected(null);
    const root = workspace.current?.closest<HTMLElement>(".map-workbench") ?? null;
    requestAnimationFrame(() => restoreDetailFocus(opener, root, focusFilters));
  };
  return { zoomScope: JSON.stringify([overlapScope, embedded, query, reload, selectedEntry?.id, mapFailureCode]), loadedMapScope, workspace, embedded, detail, detailOpener, centerStation, centeredStation: stationCentered && Boolean(current), publicDetailOpen, showCurrentOnMap, query, selectedSources, products, kinds, allowedKinds, filtersExpanded, setFiltersExpanded, filterTrigger, setKinds, setSelected, controlId, queryInput, setQuery, setSelectedSources, sources, setProducts, view, setView, mapViewport, items, serverClustered, serverTotal, serverClusters, visiblePoints, pending, mapContainer, basemap, mapFailureCode, setMapFailureCode, moved, camera, setClusterPlaces, setCameraTarget, zoom, setCameraRequest, groupedPoints, cluster, overlapOpener, setClusterAnchor, clusterList, selectPlace, selectedPoint, clusterPlaces, clusterAnchor, closeOverlap, current, loaded, mapDetail, listDetail, dismissEmbeddedDetail, closeDetail, setReload, focusFilters, failed, failureNotice, fuelDetailScopeExpanded, setFuelDetailScopeExpanded, regionMarkers, railOnly, partialListKinds, perKindLimit, searchQuery, refreshViewport, fuelFreshness, retrying, initialCenter: initial.camera?.center, rankingViewport: visibleBounds?.ranking };
}

function useMarkerSelection(markerPoints: MapPoint[], points: MapPoint[], current: Place | null) {
  const groupedPoints = useMemo(() => current ? markerPoints.filter((point) => point.id !== keyOf(current)) : markerPoints, [markerPoints, current]);
  const selectedPoint = points.find((point) => current && point.id === keyOf(current))
    ?? (current && hasCoordinates(current) ? { id: keyOf(current), lngLat: [current.longitude, current.latitude] as [number, number], place: current } : undefined);
  return { groupedPoints, selectedPoint };
}

function useRankedStationDetails(enabled: boolean, selected: Place | null, current: Place | null,
  setSelected: React.Dispatch<React.SetStateAction<Place | null>>, load: typeof forestGet) {
  // 순위 행은 묶음 또는 화면 밖 5km 지점일 수 있어, 선택한 행의 목적지에서 일반 상세 자료를 보강한다.
  useEffect(() => {
    if (!enabled || !selected || selected.updated_at || !hasCoordinates(selected) || current !== selected) return;
    const controller = new AbortController();
    load<PlaceResponse>(sharedStationPath(selected), controller.signal).then(response => {
      const full = response.items.find(place => place.kind === "fuel_station" && place.source === selected.source && place.id === selected.id);
      if (!controller.signal.aborted && full?.updated_at) setSelected(previous => previous === selected ? full : previous);
    }).catch(() => { /* 순위 응답의 가격·주소와 목적지 동작은 계속 제공한다. */ });
    return () => controller.abort();
  }, [enabled, selected, current, setSelected, load]);
}

function useMapDetailFocus({
  view, embedded, current, detailKey, details, focusRevision, cameraRequest, onCloseDetails, focusMapControl, isPublicFuel,
}: {
  view: "map" | "list"; embedded: boolean; current: Place | null; detailKey?: string;
  details?: ReactNode; focusRevision: number; cameraRequest: number;
  onCloseDetails?: () => void; focusMapControl: () => void; isPublicFuel: boolean;
}) {
  // 전환 중 이전 Panel이 잠시 남으므로 각 Panel의 ref를 분리한다. 이전 상세의
  // 언마운트가 새 활성 상세의 ref를 비워 주소 이동 뒤 초점이 body로 빠지지 않게 한다.
  const mapDetail = useRef<HTMLElement | null>(null);
  const listDetail = useRef<HTMLElement | null>(null);
  const detail = view === "map" ? mapDetail : listDetail;
  const detailOpener = useRef<HTMLElement | null>(null);
  const selectedKey = detailKey ?? (current ? keyOf(current) : "");
  const hasEmbeddedDetails = embedded && details !== undefined;
  useEffect(() => {
    if (!selectedKey || (embedded && !hasEmbeddedDetails)) return;
    const active = document.activeElement;
    if ((!isPublicFuel || !detailOpener.current) && active instanceof HTMLElement && active !== document.body && !detail.current?.contains(active)) detailOpener.current = active;
    const frame = requestAnimationFrame(() => detail.current?.focus({ preventScroll: true }));
    return () => cancelAnimationFrame(frame);
  }, [embedded, hasEmbeddedDetails, selectedKey, focusRevision, cameraRequest, view, detail, isPublicFuel]);
  const dismissEmbeddedDetail = () => {
    onCloseDetails?.();
    const opener = detailOpener.current;
    detailOpener.current = null;
    requestAnimationFrame(() => {
      if (canRestoreFocus(opener)) opener.focus({ preventScroll: true });
      else focusMapControl();
    });
  };

  return { detail, detailOpener, mapDetail, listDetail, dismissEmbeddedDetail };
}

/**
 * 상세를 닫은 뒤 상세를 연 목록 행으로 초점을 돌린다. 유가 목록은 선택이 풀리면 지도 범위 재조회로 목록을 다시 그려
 * 초점을 준 행 DOM을 곧바로 지운다 — 그때 초점이 body로 빠졌다(2026-12-03 격리 E2E, focusin 행 → 행 제거 → body).
 * 2초 동안 초점이 body로 떨어지면 같은 장소(data-place-key)의 새 행을 다시 잡는다. 사용자가 다른 곳으로 옮겼으면 두지 않는다.
 */
function restoreDetailFocus(opener: HTMLElement | null, root: HTMLElement | null, fallback: () => void) {
  // 타입 가드가 거짓 쪽에서 opener를 null로 좁히므로 키를 먼저 읽는다.
  const key = opener?.dataset.placeKey ?? opener?.dataset.interactionId;
  const attribute = opener?.dataset.placeKey ? "data-place-key" : "data-interaction-id";
  const find = () => key && root ? root.querySelector<HTMLElement>(`[${attribute}="${CSS.escape(key)}"]`) : null;
  const first = canRestoreFocus(opener) ? opener : find();
  if (canRestoreFocus(first)) first.focus({ preventScroll: true });
  else fallback();
  if (!key || !root) return;
  const interim = canRestoreFocus(first) ? null : document.activeElement;
  const observer = new MutationObserver(() => {
    const active = document.activeElement;
    if (active && active !== document.body && active !== interim && active.isConnected) return;
    const next = find();
    if (canRestoreFocus(next)) next.focus({ preventScroll: true });
  });
  observer.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ["hidden", "inert", "class", "style"] });
  setTimeout(() => observer.disconnect(), 2000);
}

function restoreOverlapFocus(opener: HTMLElement | null, root: HTMLElement | null) {
  const id = opener?.dataset.interactionId;
  if (!opener || !id || !root) return null;
  // 팝업을 지우기 전에 포커스를 묶음 원으로 옮긴다(포커스된 목록 버튼이 먼저 사라지면 body로 간다).
  // 장소 재조회는 목록을 비웠다 다시 채우므로 같은 좌표의 묶음 원 DOM이 곧 새로 만들어질 수 있다. 잠시 동안
  // 포커스가 body로 떨어지면 같은 묶음(data-interaction-id)을 다시 잡는다. 사용자가 다른 곳으로 옮겼으면 건드리지 않는다.
  const find = () => root.querySelector<HTMLElement>(`[data-interaction-id="${CSS.escape(id)}"]`);
  (opener.isConnected ? opener : find())?.focus();
  const observer = new MutationObserver(() => {
    if (document.activeElement && document.activeElement !== document.body) return;
    find()?.focus();
  });
  observer.observe(root, { childList: true, subtree: true });
  const timer = setTimeout(() => observer.disconnect(), 2000);
  return () => { observer.disconnect(); clearTimeout(timer); };
}

function useForestMapViewport(
  initial: ReturnType<typeof initialMapCamera>, view: "map" | "list", isPublicFuel: boolean,
) {
  const [viewport, setViewport] = useState(initial.viewport);
  const [zoom, setZoom] = useState(initial.zoom);
  const [mapViewport, setMapViewport] = useState<MapViewportReadout | null>(null);
  const [visibleBounds, setVisibleBounds] = useState<ObservedFuelViewport>();
  const [mapSize, setMapSize] = useState({ width: 800, height: 540 });
  const mapContainer = useRef<HTMLDivElement | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    if (!mapContainer.current) return;
    const observer = new ResizeObserver(([entry]) => setMapSize({ width: entry.contentRect.width, height: entry.contentRect.height }));
    observer.observe(mapContainer.current);
    return () => observer.disconnect();
  }, [view]);

  useEffect(() => () => { if (timer.current) clearTimeout(timer.current); }, []);

  const moved = useCallback((map: MapLibreMap) => {
    const bounds = map.getBounds();
    const nextZoom = map.getZoom();
    const center = map.getCenter();
    setMapViewport({ longitude: center.lng, latitude: center.lat, zoom: nextZoom });
    const exact = { min_longitude: bounds.getWest(), min_latitude: bounds.getSouth(), max_longitude: bounds.getEast(), max_latitude: bounds.getNorth() };
    const next = quantizeViewport(exact, nextZoom);
    if (isPublicFuel) setVisibleBounds(previous => {
      if (previous?.zoom === nextZoom && previous.ranking.center[0] === center.lng && previous.ranking.center[1] === center.lat
        && previous.exact.min_longitude === exact.min_longitude && previous.exact.max_longitude === exact.max_longitude
        && previous.exact.min_latitude === exact.min_latitude && previous.exact.max_latitude === exact.max_latitude) return previous;
      return { exact, query: next, zoom: nextZoom, ranking: { center: [center.lng, center.lat], bounds: {
        west: exact.min_longitude, south: exact.min_latitude, east: exact.max_longitude, north: exact.max_latitude,
      } } };
    });
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      setZoom(nextZoom);
      setViewport((previous) => {
      // 패널 높이/스크롤 변화로 같은 bounds의 moveend가 와도 선택 목록을 지우거나
      // 같은 정밀도 셀 안에서 같은 DB 조회를 반복하지 않는다.
      return (Object.keys(next) as (keyof Viewport)[]).every((key) => next[key] === previous[key]) ? previous : next;
      });
    }, 250);
    return JSON.stringify([next, nextZoom]);
  }, [isPublicFuel]);

  return { viewport, zoom, mapViewport, visibleBounds, mapSize, mapContainer, moved };
}

function useForestMapResults({
  embedded, kindsKey, perKindLimit, viewport, zoom, reload, sourcesKey, searchQuery, productsKey, filterQuery, view, mode, isPublicFuel, load,
}: {
  embedded: boolean; kindsKey: string; perKindLimit: number; viewport: Viewport; zoom: number; reload: number;
  sourcesKey: string; searchQuery: string; productsKey: string; filterQuery: string; view: "map" | "list";
  mode: MapMode; isPublicFuel: boolean; load: typeof forestGet;
}) {
  const [loaded, setLoaded] = useState<Record<string, PlaceResponse>>({});
  const [knownSources, setKnownSources] = useState<string[]>([]);
  const [serverClusters, setServerClusters] = useState<MapCluster[]>([]);
  const [serverClustered, setServerClustered] = useState(false);
  const [serverTotal, setServerTotal] = useState(0);
  const [loadedMapScope, setLoadedMapScope] = useState("");
  const [pending, setPending] = useState<string[]>([]);
  const [failed, setFailed] = useState<string[]>([]);
  // 혼잡·시한 실패의 서버 안내와 "다시 조회"를 허락할 시각(Retry-After). 여러 종류가 실패하면 가장 늦은 시각을 쓴다.
  const [failureNotice, setFailureNotice] = useState<RetryNotice | null>(null);
  // 일시 혼잡으로 자동 재조회를 기다리는 종류(lib/place-retry.ts). 지도 단위 "다시 조회 중…" 표시에 쓴다.
  const [retrying, setRetrying] = useState<string[]>([]);
  const mapResponseCache = useRef(new Map<string, { expiresAt: number; payload: PlaceResponse }>());
  const lastReload = useRef(reload);
  const mapFilterSignature = useRef("");
  const knownSourcesReady = useRef(false);
  // 공개 유가: 가격 읽기 모델의 신선도(전역 값). 필터·유종을 바꿔 결과를 비워도(재조회 중) 마지막으로 받은 값을 유지해
  // 가격 아이콘이 빨강→회색→빨강으로 깜빡이지 않게 한다.
  const [fuelFreshness, setFuelFreshness] = useState<{ stale: boolean; lastRefreshedAt?: string | null }>();
  // 지역 카드와 그것을 받은 요청의 zoom(공개 유가가 카드 단위가 바뀌었는지 판단한다).
  const [fuelRegions, setFuelRegions] = useState<{ rows: FuelRegion[]; zoom?: number }>({ rows: [] });

  useEffect(() => {
    if (embedded) return;
    const controller = new AbortController();
    const selectedKinds = kindsKey ? kindsKey.split(",") : [];
    const filterSignature = `${kindsKey}|${sourcesKey}|${searchQuery}|${productsKey}|${filterQuery}|${view}`;
    if (lastReload.current !== reload) {
      mapResponseCache.current.clear();
      lastReload.current = reload;
    }
    // 필터가 바뀌면 이전 조건 결과를 비우지만, 이동 중에는 기존 viewport 결과를
    // 유지해 빈 화면 대신 현재 화면 안에 남아 있는 점을 계속 보여준다.
    if (mapFilterSignature.current !== filterSignature || view === "list") {
      setLoaded({}); setServerClusters([]); setServerClustered(false); setServerTotal(0);
      mapFilterSignature.current = filterSignature;
    }
    setPending(selectedKinds); setFailed([]); setFailureNotice(null); setRetrying([]);

    const applyPayload = (payload: PlaceResponse) => {
      setLoaded(partitionMapPayload(payload, selectedKinds, isPublicFuel));
      if (isPublicFuel) setLoadedMapScope(fuelMapScope(viewport, zoom, filterQuery ? `${productsKey}|${filterQuery}` : productsKey));
      else setLoadedMapScope(JSON.stringify([viewport, zoom]));
      setFuelRegions({ rows: payload.fuel_regions ?? [], zoom });
      if (isPublicFuel && typeof payload.fuel_prices_stale === "boolean") {
        setFuelFreshness({ stale: payload.fuel_prices_stale, lastRefreshedAt: payload.fuel_prices_last_refreshed_at });
      }
      setServerClusters(payload.clusters ?? []);
      setServerClustered(payload.clustered ?? false);
      setServerTotal(payload.total);
      knownSourcesReady.current = true;
      setKnownSources((value) => [...new Set([...value, ...(payload.available_sources ?? payload.items.map((item) => item.source))])]);
      setPending([]); setRetrying([]);
    };
    const retryWait = (kinds: string[]) => () => { if (!controller.signal.aborted) setRetrying((value) => [...new Set([...value, ...kinds])]); };

    if (view === "map" && selectedKinds.length) {
      const search = mapPlaceSearch({
        kinds: selectedKinds, viewport, zoom, perKindLimit, mode, includeSources: !knownSourcesReady.current,
        sources: sourcesKey, query: searchQuery, products: productsKey, publicFuel: isPublicFuel, filterQuery,
      });
      const cacheKey = search.toString();
      const cached = mapResponseCache.current.get(cacheKey);
      if (cached && cached.expiresAt > Date.now()) {
        mapResponseCache.current.delete(cacheKey);
        mapResponseCache.current.set(cacheKey, cached);
        applyPayload(cached.payload);
        return () => controller.abort();
      }
      mapResponseCache.current.delete(cacheKey);
      // 일시적 혼잡(429·503, Retry-After 5초 이하)은 같은 조건으로 한 번 자동 재조회한다(lib/place-retry.ts).
      // 지도 이동 중이면 기다리는 동안 이전 범위 결과가 그대로 보인다. 필터를 바꿨으면 위에서 이미 비웠다.
      loadWithTransientRetry<PlaceResponse>(load, `forest/features/places?${search}`, controller.signal, Math.random, retryWait(selectedKinds)).then((payload) => {
        if (controller.signal.aborted) return;
        mapResponseCache.current.set(cacheKey, { expiresAt: Date.now() + MAP_CLUSTER_CACHE_TTL_MS, payload });
        while (mapResponseCache.current.size > MAP_CLUSTER_CACHE_MAX) {
          const oldest = mapResponseCache.current.keys().next().value;
          if (oldest === undefined) break;
          mapResponseCache.current.delete(oldest);
        }
        applyPayload(payload);
      }).catch((reason: unknown) => {
        if (!controller.signal.aborted) { setFailed(selectedKinds); setFailureNotice(retryNotice(reason)); setPending([]); setRetrying([]); }
      });
      return () => controller.abort();
    }

    // 목록은 좌표 없는 항구·터미널도 찾아야 하므로 기존 종류별 reference 조회를 유지한다.
    selectedKinds.forEach((kind) => {
      // 좌표 없는 항구·터미널도 목록에서 코드/이름으로 찾되 지도에는 검증된 위치만 놓는다.
      const referenceList = view === "list" && REFERENCE_LIST_KINDS.has(kind);
      const search = new URLSearchParams({ kind, limit: String(referenceList && searchQuery.trim() ? 5000 : perKindLimit),
        ...(referenceList ? { include_unlocated: "true" } : viewport) });
      if (!knownSourcesReady.current) search.set("include_sources", "true");
      else search.set("include_sources", "false");
      if (sourcesKey) search.set("sources", sourcesKey);
      if (searchQuery.trim()) search.set("query", searchQuery.trim());
      if (productsKey && kind === "fuel_station") search.set("product_codes", productsKey);
      loadWithTransientRetry<PlaceResponse>(load, `forest/features/places?${search}`, controller.signal, Math.random, retryWait([kind])).then((payload) => {
        if (!controller.signal.aborted) {
          setLoaded((value) => ({ ...value, [kind]: payload }));
          setKnownSources((value) => [...new Set([...value, ...(payload.available_sources ?? payload.items.map((item) => item.source))])]);
        }
      }).catch((reason: unknown) => {
        if (controller.signal.aborted) return;
        setFailed((value) => [...value, kind]);
        const notice = retryNotice(reason);
        if (notice) setFailureNotice((current) => current && current.retryAt >= notice.retryAt ? current : notice);
      })
        .finally(() => { if (!controller.signal.aborted) { setPending((value) => value.filter((entry) => entry !== kind)); setRetrying((value) => value.filter((entry) => entry !== kind)); } });
    });
    return () => controller.abort();
  }, [embedded, kindsKey, perKindLimit, viewport, zoom, reload, sourcesKey, searchQuery, productsKey, filterQuery, view, mode, isPublicFuel, load]);

  return { loaded, knownSources, fuelRegions, fuelFreshness, serverClusters, serverClustered, serverTotal, loadedMapScope, pending, failed, failureNotice, retrying };
}

// 유가 지역 카드의 배치·넘침·접기 수명은 장소 조회와 겹친 장소 선택에서 분리한다.
function useFuelRegionCards({ fuelRegions, mapContainer, view, serverClustered, mapViewport, mapSize, hideOffscreen = false }: {
  fuelRegions: FuelRegion[]; mapContainer: RefObject<HTMLDivElement | null>; view: "map" | "list"; serverClustered: boolean;
  mapViewport: MapViewportReadout | null; mapSize: { width: number; height: number };
  /** 공개 유가: 원점(지역 좌표)이 지도 밖인 카드는 가장자리로 끌어오지 않고 접는다. 서버는 화면 안 지역만 내므로
   * 그런 카드는 이전 화면의 응답이다. */
  hideOffscreen?: boolean;
}) {
  const regionMarkers = useMemo(() => {
    const groups = new Map<string, FuelRegion[]>();
    for (const row of fuelRegions) groups.set(row.region_key, [...(groups.get(row.region_key) ?? []), row]);
    return [...groups.values()].map(rows => {
      const prices = new Map(rows.map(row => [row.product_code, row]));
      // 유종별 대표 좌표가 달라도 한 지역에는 카드 하나만 놓는다. 가격은 API 집계를 그대로 쓴다.
      const anchor = FUEL_PRODUCTS.map(code => prices.get(code)).find(Boolean) ?? rows[0];
      return { ...anchor, prices };
    });
  }, [fuelRegions]);

  useEffect(() => {
    const root = mapContainer.current;
    if (!root || view !== "map" || !serverClustered || !regionMarkers.length) return;
    let frame = 0;
    const position = () => {
      frame = 0;
      const bounds = root.getBoundingClientRect();
      if (!bounds.width || !bounds.height) return;
      const hosts = [...root.querySelectorAll<HTMLElement>(".fuel-region-marker")];
      const offscreen = hideOffscreen ? hosts.filter(host => {
        const anchor = host.getBoundingClientRect();
        return anchor.left < bounds.left || anchor.left > bounds.right || anchor.top < bounds.top || anchor.top > bounds.bottom;
      }) : [];
      const hidden = new Set(offscreen);
      // 원점이 지도 밖인 카드(이전 화면의 응답)는 접고 탭 순서·접근성 트리에서도 뺀다(inert). 초점을 받으면 지도 밖에 라벨이 그려진다.
      if (hideOffscreen) for (const host of hosts) {
        const away = hidden.has(host);
        host.inert = away;
        if (away) host.dataset.regionOffscreen = "true"; else delete host.dataset.regionOffscreen;
      }
      for (const host of offscreen) {
        host.style.setProperty("--region-offset-x", "0px");
        host.style.setProperty("--region-offset-y", "0px");
        host.dataset.regionOverflow = "true";
      }
      const cards = hosts.filter(host => !hidden.has(host)).flatMap(host => {
        const label = host.querySelector<HTMLElement>(".fuel-region-label");
        // Marker hosts can outlive their portal children; the child-list observer retries attachment.
        if (!label) return [];
        const anchor = host.getBoundingClientRect();
        return [{ host, left: anchor.left - bounds.left, top: anchor.top - bounds.top,
          width: label.offsetWidth, height: label.offsetHeight }];
      });
      if (cards.some(card => !card.width || !card.height)) return;
      const controls = root.closest(".fuel-map-stage")?.querySelectorAll<HTMLElement>(".fuel-viewport-summary, .maplibregl-ctrl-top-right, .maplibregl-ctrl-bottom-right, .maplibregl-ctrl-scale, .public-fuel-locate") ?? [];
      const reserved = [...controls].map(control => {
        const rect = control.getBoundingClientRect();
        return { left: rect.left - bounds.left, top: rect.top - bounds.top, width: rect.width, height: rect.height };
      }).filter(rect => rect.width && rect.height);
      const offsets = layoutFuelRegionCards(cards, bounds.width, bounds.height, reserved);
      offsets.forEach((offset, index) => {
        const host = cards[index].host;
        host.style.setProperty("--region-offset-x", `${offset.x}px`);
        host.style.setProperty("--region-offset-y", `${offset.y}px`);
        // 공간이 모자란 카드는 화면에서 접어 원점만 남긴다. 마커 버튼은 그대로 탭 순서에 두고(접근 이름에
        // 전 유종 가격이 있다) 키보드 포커스를 받으면 카드를 다시 보인다(globals.css).
        host.dataset.regionOverflow = String(!offset.placed);
        const line = host.querySelector(".fuel-region-link line");
        line?.setAttribute("x2", String(offset.x)); line?.setAttribute("y2", String(offset.y));
      });
    };
    const schedule = () => { if (!frame) frame = requestAnimationFrame(position); };
    // Marker는 portal로 늦게 붙는다. style 변경은 관찰하지 않아 자체 위치 보정이 반복되지 않는다.
    const observer = new MutationObserver(schedule);
    observer.observe(root, { childList: true, subtree: true });
    const resize = new ResizeObserver(schedule);
    root.closest(".fuel-map-stage")?.querySelectorAll<HTMLElement>(".fuel-viewport-summary").forEach(control => resize.observe(control));
    schedule();
    return () => { observer.disconnect(); resize.disconnect(); cancelAnimationFrame(frame); };
  }, [view, serverClustered, regionMarkers, mapViewport, mapSize, mapContainer, hideOffscreen]);
  return regionMarkers;
}

function initialMapCamera(embedded: boolean): { camera?: MapCamera; viewport: Viewport; zoom: number } {
  if (embedded || typeof window === "undefined") return { viewport: DEFAULT_VIEWPORT, zoom: 7 };
  const search = new URLSearchParams(window.location.search);
  const longitude = Number(search.get("longitude")), latitude = Number(search.get("latitude"));
  if (!search.has("longitude") || !search.has("latitude") || !Number.isFinite(longitude) || !Number.isFinite(latitude)
    || longitude < 124 || longitude > 132 || latitude < 32 || latitude > 39.5) return { viewport: DEFAULT_VIEWPORT, zoom: 7 };
  return { camera: { center: [longitude, latitude], zoom: 15 }, zoom: 15,
    viewport: { min_longitude: String(longitude - .015), max_longitude: String(longitude + .015), min_latitude: String(latitude - .015), max_latitude: String(latitude + .015) } };
}

function FuelCenterDetailButton({ place, publicFuel, onClick }: { place: Place; publicFuel?: PublicFuelPriceControls; onClick: () => void }) {
  if (!publicFuel || !hasCoordinates(place)) return null;
  return <Button type="button" variant="outline" size="icon" className="public-fuel-center-detail" aria-label="지도 위치로 이동" title="지도 위치로 이동" onClick={onClick}>
    <MapPin aria-hidden="true" />
  </Button>;
}

function MapInspector({ panelView, embedded, details, mapDetail, listDetail, detailTitle, current, dismissEmbeddedDetail, closeDetail, loaded, showCurrentOnMap, setSelected, setReload, focusFilters, load, publicFuel }: { publicFuel?: PublicFuelPriceControls; load: typeof forestGet; panelView: "map" | "list"; details?: ReactNode; detailTitle?: ReactNode } & Pick<ReturnType<typeof useForestMap>, "embedded" | "mapDetail" | "listDetail" | "current" | "dismissEmbeddedDetail" | "closeDetail" | "loaded" | "showCurrentOnMap" | "setSelected" | "setReload" | "focusFilters">) {
  const [priceSummaryTarget, setPriceSummaryTarget] = useState<HTMLDivElement | null>(null);
  if (embedded) return details ? <MapDetailOverlay ref={panelView === "map" ? mapDetail : listDetail} className="forest-map-detail" aria-label="선택 장소 상세" header={<h2>{detailTitle ?? current?.name ?? "선택 장소 상세"}</h2>} collapsible onDismiss={dismissEmbeddedDetail}>
    {details}
  </MapDetailOverlay> : null;
  if (!current) return null;
  return <MapDetailOverlay onKeyDown={publicFuel ? cycleFuelDetailTab : undefined} className={cn("forest-map-detail weather-inspector", current.kind === "fuel_station" && "fuel-inspector")} ref={panelView === "map" ? mapDetail : listDetail} aria-label="선택 장소 상세" header={<MapInspectorHeading current={current} priceSummaryRef={publicFuel ? setPriceSummaryTarget : undefined} locate={<FuelCenterDetailButton publicFuel={publicFuel} place={current} onClick={showCurrentOnMap} />} />} collapsible={current.kind !== "fuel_station"} onDismiss={closeDetail}>
    {!publicFuel && current.kind === "fuel_station" && loaded.fuel_station?.fuel_prices_stale ? <div className="inspector-section fuel-price-status"><FuelPriceStatus stale lastRefreshedAt={loaded.fuel_station.fuel_prices_last_refreshed_at} /></div> : null}
    <PlaceInspector key={keyOf(current)} load={load} place={current} showHeader={false} publicFuel={publicFuel && { ...publicFuel, priceSummaryTarget }} onShowMap={showCurrentOnMap} onClose={closeDetail} onSaved={(updated) => { setSelected(updated); setReload((value) => value + 1); }} onReload={() => { setSelected(null); setReload((value) => value + 1); focusFilters(); }} />
  </MapDetailOverlay>;
}

// 상세 내부의 기본 Tab 순서는 브라우저에 맡기고 양 끝에서만 순환한다.
function cycleFuelDetailTab(event: React.KeyboardEvent<HTMLElement>) {
  if (event.key !== "Tab" || event.defaultPrevented || event.altKey || event.ctrlKey || event.metaKey) return;
  const panel = event.currentTarget;
  const target = event.target;
  if (!(target instanceof HTMLElement) || !panel.contains(target) || target.closest(nestedPopup)) return;

  const controls = Array.from(panel.querySelectorAll<HTMLElement>(
    'button, a[href], input, select, textarea, details > summary:first-of-type, [tabindex]',
  )).filter(isFuelDetailTabStop);
  const first = controls[0];
  const last = controls.at(-1);
  const exitBackward = event.shiftKey && (target === panel || target === first);
  const exitForward = !event.shiftKey && target === last;
  if (exitBackward || exitForward) {
    event.preventDefault();
    (exitBackward ? last : first)?.focus();
  }
}

function isFuelDetailTabStop(element: HTMLElement) {
  return element.tabIndex >= 0 && !element.matches(":disabled") && canRestoreFocus(element)
    && (element.checkVisibility?.() ?? true);
}


function MapSearchFilters({ filterSummary, query, selectedSources, products, kinds, allowedKinds, filtersExpanded, setFiltersExpanded, filterTrigger, toolbar, mode, setKinds, setSelected, controlId, queryInput, setQuery, setSelectedSources, sources, setProducts }: Pick<ReturnType<typeof useForestMap>, "query" | "selectedSources" | "products" | "kinds" | "allowedKinds" | "filtersExpanded" | "setFiltersExpanded" | "filterTrigger" | "setKinds" | "setSelected" | "controlId" | "queryInput" | "setQuery" | "setSelectedSources" | "sources" | "setProducts"> & Pick<NonNullable<Parameters<typeof ForestMap>[0]>, "filterSummary" | "toolbar" | "mode">) {
  return (<MapFilterPanel label={filterSummary ?? ([query, selectedSources.length ? `${selectedSources.length}개 출처` : "", products.map(fuelProductLabel).join("·"), kinds.length !== allowedKinds.length ? `${kinds.length}종류` : ""].filter(Boolean).join(" · ") || "지도 필터")} expanded={filtersExpanded} onExpandedChange={setFiltersExpanded} triggerRef={filterTrigger}>
    {toolbar ?? <MapFilterBar>
      {mode !== "fuel" && mode !== "parking" ? <MapKindFilter ariaLabel={mode === "forest" ? "교통 종류" : "장소 종류"} options={allowedKinds.map((kind) => ({ value: kind, label: placeKindLabel(kind), icon: <PlaceIcon kind={kind} /> }))} value={kinds} onToggle={(value) => { const kind = value as PlaceKind; setKinds((previous) => previous.includes(kind) ? previous.filter((entry) => entry !== kind) : [...previous, kind]); setSelected(null); }} /> : null}
      <MapSearchFields
        searchId={`${controlId}-query`}
        sourceId={`${controlId}-source`}
        searchRef={queryInput}
        placeholder="이름·주소·브랜드·노선"
        query={query}
        onQueryChange={(value) => { setQuery(value); setSelected(null); }}
        renderSource={(id) => (
          <FilterCombobox compact id={id} value={selectedSources}
            onChange={(values) => { setSelectedSources(values); setSelected(null); }}
            placeholder="모든 출처"
            options={sources.map((value) => ({ value, label: collectionSourceLabel(value) }))}
          />
        )}
      />
      {kinds.includes("fuel_station") ? <MapFilterField htmlFor={`${controlId}-product`} label="표시 유종"><FilterCombobox compact id={`${controlId}-product`} value={products} onChange={(values) => { setProducts(values); setSelected(null); }} placeholder="전체 유종" options={FUEL_PRODUCTS.map((value) => ({ value, label: fuelProductLabel(value) }))} /></MapFilterField> : null}
    </MapFilterBar>}
    </MapFilterPanel>);
}


type Coordinates = [number, number];

function ClusterButton({ center, server = false, count, incidents, overlap = false, onClick }: {
  center: Coordinates; server?: boolean; count: number; incidents: boolean; overlap?: boolean;
  onClick: (element: HTMLElement) => void;
}) {
  // 돌발·통제는 같은 지점에서도 여러 건이므로 장소 수로 표시하지 않는다.
  const unit = incidents ? "건" : "곳";
  const action = overlap ? "겹친 장소 선택" : "눌러 확대";
  return <MapMarkerButton lngLat={center} className="map-cluster" zIndex={3} isCluster
    ariaLabel={`${clusterCountLabel(count, unit)} 묶음 — ${action}`}
    interactionId={`${server ? "server-cluster" : "cluster"}:${center.join(",")}`} onClick={onClick}>
    <ClusterBubble count={count} unit={unit} />
  </MapMarkerButton>;
}

type SummaryPoint = { id: string; lngLat: Coordinates; count: number; incidents: boolean };

function ServerClusters({ clusters, expand }: {
  clusters: MapCluster[]; expand: (trigger: HTMLElement, center: Coordinates, expansion?: number) => void;
}) {
  const points = useMemo<SummaryPoint[]>(() => clusters
    .filter(item => Number.isSafeInteger(item.count) && item.count > 0)
    .map(item => ({
      id: `server-cluster:${item.longitude},${item.latitude}`, lngLat: [item.longitude, item.latitude],
      count: item.count, incidents: (item.kind_counts?.highway_incident ?? 0) > 0,
    })), [clusters]);

  // 서버 요약끼리만 합친다. 셀 수가 아니라 각 셀의 원래 건수를 모두 더한다.
  return <ClusterLayer points={points} radius={MAP_MARKERS.clusterRadius} maxZoom={MAP_MARKERS.clusterMaxZoom}
    renderMarker={point => {
      const { lngLat, count, incidents } = point as SummaryPoint;
      return <ClusterButton server center={lngLat} count={count} incidents={incidents} onClick={element => expand(element, lngLat)} />;
    }}
    renderCluster={(group, _, index) => {
      const id = group.properties.cluster_id;
      if (id == null) return null;
      const center = group.geometry.coordinates;
      const leaves = index.getLeaves(id, Infinity);
      const count = sumClusterCounts(leaves, leaf => (leaf.properties as SummaryPoint).count);
      if (!count) return null;
      const incidents = leaves.some(leaf => (leaf.properties as SummaryPoint).incidents);
      return <ClusterButton server center={center} count={count} incidents={incidents}
        onClick={element => expand(element, center, index.getClusterExpansionZoom(id))} />;
    }} />;
}

function markerGrouping(points: MapPoint[], zoom: number, cluster: boolean, railOnly: boolean, fuelOnly: boolean) {
  if (railOnly) return { radius: 24, maxZoom: 10 };
  // 주유소와 돌발은 화면 예산을 넘을 때 14단계까지 묶는다. 이후에도 같은 좌표는 목록으로 고른다.
  const forest = fuelOnly || points.some(({ place }) => place.kind === "highway_incident" || place.kind === "fuel_station");
  const maxZoom = forest ? 14 : MAP_MARKERS.clusterMaxZoom;
  if ((forest && !cluster) || Math.round(zoom) > maxZoom) return { radius: 0, maxZoom: 19 };
  return { radius: forest ? 60 : MAP_MARKERS.clusterRadius, maxZoom };
}

function ForestMapCanvas({ zoomScope, loadedMapScope, pending, failed, embedded, mapContainer, mapViewport, basemap, setMapFailureCode, moved, camera, layers, serverClustered, serverClusters, setClusterPlaces, setCameraTarget, zoom, setCameraRequest, groupedPoints, cluster, products, overlapOpener, setClusterAnchor, clusterList, selectPlace, selectedPoint, clusterPlaces, clusterAnchor, closeOverlap, publicDetailOpen, regionMarkers, railOnly, fuelOnly, publicFuel, listAvailable }: { fuelOnly: boolean; publicFuel: boolean; listAvailable: boolean } & Pick<ReturnType<typeof useForestMap>, "zoomScope" | "loadedMapScope" | "pending" | "failed" | "embedded" | "mapContainer" | "mapViewport" | "basemap" | "setMapFailureCode" | "moved" | "camera" | "serverClustered" | "serverClusters" | "setClusterPlaces" | "setCameraTarget" | "zoom" | "setCameraRequest" | "groupedPoints" | "cluster" | "products" | "overlapOpener" | "setClusterAnchor" | "clusterList" | "selectPlace" | "selectedPoint" | "clusterPlaces" | "clusterAnchor" | "closeOverlap" | "publicDetailOpen" | "regionMarkers" | "railOnly"> & Pick<NonNullable<Parameters<typeof ForestMap>[0]>, "layers">) {
  const skipId = useId();
  const { begin, status } = useClusterZoomAnnouncement(zoomScope);
  const flight = useRef<{ task: ReturnType<typeof begin>; center: Coordinates; zoom: number } | null>(null);
  const [arrival, arrive] = useState<{ task: ReturnType<typeof begin>; range: string; map: MapLibreMap } | null>(null);
  const finishMove = (map: MapLibreMap) => {
    const range = moved(map);
    const request = flight.current;
    if (!request) return;
    const { lng, lat } = map.getCenter();
    if (Math.abs(lng - request.center[0]) > 1e-5 || Math.abs(lat - request.center[1]) > 1e-5 ||
        Math.abs(map.getZoom() - request.zoom) > 1e-6) {
      if (arrival?.task === request.task) {
        request.task.cancel();
        flight.current = null;
        arrive(null);
      }
      return;
    }
    request.task.moved(range);
    arrive({ task: request.task, range, map });
  };
  // 이동 중에는 직전 자료가 남는다. 최종 범위 조회와 표식 렌더가 모두 끝난 뒤만 읽는다.
  useEffect(() => {
    if (!arrival || (!embedded && (pending.length || failed.length || arrival.range !== loadedMapScope))) return;
    let frame = requestAnimationFrame(() => {
      frame = requestAnimationFrame(() => {
        const root = mapContainer.current;
        if (!root || flight.current?.task !== arrival.task || arrival.map.isMoving()) return;
        const view = root.getBoundingClientRect();
        if (!view.width || !view.height) return;
        let points = 0;
        let clusters = 0;
        for (const marker of root.querySelectorAll<HTMLElement>(".forest-map-marker, .map-cluster")) {
          const box = marker.getBoundingClientRect();
          if (!box.width || !box.height || box.right <= view.left || box.left >= view.right ||
              box.bottom <= view.top || box.top >= view.bottom ||
              marker.checkVisibility?.({ opacityProperty: true, visibilityProperty: true }) === false) continue;
          if (marker.classList.contains("map-cluster")) clusters++;
          else points++;
        }
        arrival.task.displayed(arrival.range, { points, clusters });
        flight.current = null;
        arrive(null);
      });
    });
    return () => cancelAnimationFrame(frame);
  }, [arrival, embedded, failed.length, loadedMapScope, mapContainer, pending.length]);
  const regionProducts = publicFuel && products.length ? products : FUEL_PRODUCTS;
  const showProductName = !publicFuel || products.length !== 1;
  // 서버 재조회용 zoom은 지연되므로 클릭 시점의 마지막 지도 확대 수준을 우선한다.
  const currentZoom = mapViewport?.zoom ?? zoom;
  const expand = (trigger: HTMLElement, center: Coordinates, expansion?: number) => {
    // 확대하면 묶음 버튼이 사라지므로 카메라를 움직이기 전에 캔버스로 초점을 옮긴다.
    focusClusterCanvas(trigger, mapContainer.current?.querySelector<HTMLCanvasElement>("canvas.maplibregl-canvas") ?? null);
    setClusterPlaces([]);
    const target = { center, zoom: clusterFlyZoom(currentZoom, expansion) };
    if (!publicFuel) {
      arrive(null);
      flight.current = { task: begin(), ...target };
    }
    setCameraTarget(target);
    setCameraRequest(value => value + 1);
  };
  const grouping = markerGrouping(groupedPoints, currentZoom, cluster, railOnly, fuelOnly);
  const errorFallback = useMemo(() => mapErrorFallback(listAvailable, setMapFailureCode), [listAvailable, setMapFailureCode]);
  // onLoad는 안정적인 참조여야 한다(엔진·시험 대역이 onLoad 변화에 다시 반응한다 — 매 렌더 새 함수면 moved→렌더→onLoad 반복).
  const onMapLoad = useCallback((map: MapLibreMap) => { setMapFailureCode(null); moved(map); }, [setMapFailureCode, moved]);
  return (<div className="map-primary relative" ref={mapContainer} role="region" aria-label="지도" tabIndex={-1}>
      <MapMarkerSkipLink targetId={skipId} label="지도 건너뛰기" />
      <MountCamera camera={mapViewport ? { center: [mapViewport.longitude, mapViewport.latitude], zoom: mapViewport.zoom } : DEFAULT_CAMERA}>{(initialCamera) => <VWorldMapView apiKey={VWORLD_KEY} center={initialCamera.center} zoom={initialCamera.zoom} minZoom={5}

        className="forest-map-canvas" {...basemap.mapProps} navigation={false} geolocate={false} scale
        loadTimeoutMs={15_000} loadingSkeleton={<MapStatusOverlay state="loading" />}
        errorFallback={errorFallback}
        unsupportedTileFallback={{ imageUrl: MAP_FALLBACK_IMAGE }}
        onLoad={onMapLoad} onMoveEnd={(event) => finishMove(event.target)}>
        <ZoomButtons position={publicFuel ? "bottom-right" : "top-right"} />
        {publicFuel && <CollapsedAttribution />}
        <CameraRequest target={camera} />
        {layers}
        {serverClustered && regionMarkers.map(r => <MapMarkerButton key={r.region_key} lngLat={[r.longitude, r.latitude]} passThrough
          ariaLabel={`${r.label}, ${regionProducts.map(code => { const price = r.prices.get(code); return `${fuelProductLabel(code)} ${price ? `${Math.round(price.average_price)}원/L, ${price.station_count}곳` : "미제공"}`; }).join(", ")}`}
          interactionId={`region:${r.region_key}`} className="fuel-region-marker" onClick={() => { setCameraTarget({center:[r.longitude,r.latitude],zoom:Math.floor(zoom)<8?8:fuelOnly?10:12});setCameraRequest(v=>v+1); }}>
          <svg className="fuel-region-link" aria-hidden="true" width="1" height="1"><line x1="0" y1="0" x2="0" y2="0" /></svg>
          <span className="fuel-region-origin" aria-hidden="true" />
          <FuelRegionLabel label={r.label} prices={r.prices} products={regionProducts} showProductName={showProductName} />
        </MapMarkerButton>)}
        {serverClustered ? <ServerClusters clusters={serverClusters} expand={expand} /> : <ClusterLayer
          points={groupedPoints} {...grouping}
          renderCluster={(group, count, index) => {
            const id = group.properties.cluster_id;
            if (id == null) return null;
            const center = group.geometry.coordinates;
            const expansion = index.getClusterExpansionZoom(id);
            const places = index.getLeaves(id, count).map(leaf => (leaf.properties as MapPoint).place);
            const incidents = places.some(place => place.kind === "highway_incident");
            const overlap = currentZoom >= MAP_MARKERS.maxFlyZoom || places.every(place =>
              place.longitude === places[0].longitude && place.latitude === places[0].latitude);
            return <ClusterButton center={center} count={count} incidents={incidents} overlap={overlap}
              onClick={element => {
                if (!overlap) return expand(element, center, expansion);
                overlapOpener.current = element;
                setClusterAnchor(center);
                setClusterPlaces(places);
                requestAnimationFrame(() => clusterList.current?.querySelector("button")?.focus());
              }} />;
          }}
          renderMarker={(point: ClusterPoint) => <MapMarker point={point as unknown as MapPoint} products={products} showProductName={showProductName} onSelect={selectPlace} selected={false} />} />}
        {selectedPoint ? <MapMarker point={selectedPoint} products={products} showProductName={showProductName} onSelect={selectPlace} selected passThrough={!publicFuel || publicDetailOpen} /> : null}
        {clusterPlaces.length ? <OverlapPopup lngLat={clusterAnchor} onClose={closeOverlap}>
          <OverlapList places={clusterPlaces} onSelect={selectPlace} listRef={clusterList} onDismiss={closeOverlap} />
        </OverlapPopup> : null}
      </VWorldMapView>}</MountCamera>
      <MapMarkerSkipTarget id={skipId} />
      {!publicFuel && status}
      {publicFuel || !VWORLD_KEY ? basemap.notice : basemap.controls}
      </div>);
}


function MapPlaceRows({ status, listContent, listPlaces, items, current, selectPlace }: { status: import("react").ReactNode } & Pick<ReturnType<typeof useForestMap>, "items" | "current" | "selectPlace"> & Pick<NonNullable<Parameters<typeof ForestMap>[0]>, "listContent" | "listPlaces">) {
  return (<div className="map-place-list"><div className="map-feedback">{status}</div>{listContent}{listPlaces ? items.map((place) => <button type="button" className="place-row" key={keyOf(place)} data-place-key={keyOf(place)} aria-pressed={current ? keyOf(current) === keyOf(place) : false} onClick={() => selectPlace(place)}><PlaceIcon kind={place.kind} brandCode={place.brand_code} brandName={place.brand_name} /><span><strong>{place.name}</strong><small>{place.line_names.join(" · ") || place.brand_name || place.subtitle || placeKindLabel(place.kind)}</small>{(place.kind === "ferry_port" || place.kind === "bus_terminal") && place.provider_id ? <small>{place.kind === "ferry_port" ? "항구" : "터미널"} 코드 {place.provider_id}</small> : null}{!hasCoordinates(place) ? <small>좌표 미등록</small> : null}</span></button>) : null}</div>);
}


function FuelMapGuidance({ kinds, loaded }: Pick<ReturnType<typeof useForestMap>, "kinds" | "loaded">) {
  return (<div className="map-feedback map-guidance text-xs text-text-secondary" role="status">

      {kinds.includes("fuel_station") && loaded.fuel_station?.fuel_prices_stale ? <p className="error text-destructive">유가 갱신 지연 · 유종·가격은 {dateTime(loaded.fuel_station.fuel_prices_last_refreshed_at)} 기준이며 판매 여부도 다를 수 있습니다.</p> : null}
      {kinds.includes("fuel_station") && loaded.fuel_station?.fuel_prices_last_refreshed_at && !loaded.fuel_station.fuel_prices_stale ? <p>유가 {dateTime(loaded.fuel_station.fuel_prices_last_refreshed_at)} 갱신</p> : null}
    </div>);
}


function MapResultTabs({ mapViewport, view, listCount, listPlaces, items, listFeatureCount = 0, mapFeatureCount = 0, serverClustered, serverTotal, visiblePoints, pending, partialListKinds, perKindLimit, searchQuery, retrying = false }: Pick<ReturnType<typeof useForestMap>, "mapViewport" | "view" | "items" | "serverClustered" | "serverTotal" | "visiblePoints" | "pending" | "partialListKinds" | "perKindLimit" | "searchQuery"> & Pick<NonNullable<Parameters<typeof ForestMap>[0]>, "listCount" | "listPlaces" | "listFeatureCount" | "mapFeatureCount"> & { retrying?: boolean }) {
  const count = view === "list" ? listCount ?? ((listPlaces ? items.length : 0) + listFeatureCount) : mapFeatureCount + (serverClustered ? serverTotal : visiblePoints.length);
  const partialCount = listCount ?? ((listPlaces ? items.length : 0) + listFeatureCount);
  const partial = partialListKinds.map(kind => {
    const searchable = kind === "ferry_port" || kind === "bus_terminal" || kind === "public_parking_lot";
    return placeKindLabel(kind) + " 최대 " + (searchable && searchQuery.trim() ? 5000 : perKindLimit).toLocaleString("ko-KR") + "건";
  }).join(" · ");
  return <MapViewTabs ariaLabel="장소 보기" viewport={mapViewport} count={count} status={pending.length ? <span className="kt-map-count">{retrying ? "다시 조회 중…" : "조회 중…"}</span> : partialListKinds.length ? <span className="inline-flex items-center gap-1"><span className="kt-map-count">{partialCount.toLocaleString("ko-KR")}건 표시</span><InfoButton label="목록 일부 표시">일부 결과만 조회했습니다. {partial}. 검색 조건을 좁혀 주세요.</InfoButton></span> : undefined} />;
}


function MapInspectorHeading({ current, priceSummaryRef, locate }: { locate?: ReactNode; current: NonNullable<ReturnType<typeof useForestMap>["current"]>; priceSummaryRef?: (node: HTMLDivElement | null) => void }) {
  // 로고 이미지가 있으면 브랜드는 로고가 보여 준다(접근 이름은 로고 alt). 로고가 없는 상표(자가상표·미등록)만 글자로 남긴다.
  const brand = current.kind === "fuel_station" ? fuelBrand(current.brand_code, current.brand_name) : null;
  if (current.kind === "fuel_station") {
    return <div className="fuel-detail-heading">
      {locate}
      <PlaceIcon kind={current.kind} brandCode={current.brand_code} brandName={current.brand_name} />
      {priceSummaryRef
        ? <div className="public-fuel-detail-title"><div className="public-fuel-detail-name"><h2>{current.name}</h2><FuelQualityButton place={current} /></div><div ref={priceSummaryRef} /></div>
        : <h2>{current.name}</h2>}
      {brand && !brand.image && current.brand_name ? <small>{current.brand_name}</small> : null}
    </div>;
  }
  return <div><span className="place-title"><PlaceIcon kind={current.kind} brandCode={current.brand_code} brandName={current.brand_name} />{current.brand_name ?? placeKindLabel(current.kind)}</span><h2>{current.name}</h2></div>;
}

function MapQueryStatus({ feedback, failed, failureNotice, setReload, mapFailureCode, view, fuelStatistics = false, listAvailable = true }: Pick<ReturnType<typeof useForestMap>, "failed" | "failureNotice" | "setReload" | "mapFailureCode" | "view"> & Pick<NonNullable<Parameters<typeof ForestMap>[0]>, "feedback"> & { fuelStatistics?: boolean; listAvailable?: boolean }) {
  // 혼잡·시한 실패는 서버 안내(범위를 좁히라는 등)를 함께 보이고, Retry-After가 지나기 전에는 다시 조회를 막는다.
  const retryReady = useRetryReady(failed.length ? failureNotice?.retryAt : undefined);
  return (<>
    {feedback}
    {/* 유가 지도의 범위 통계는 같은 응답에 실려 오므로 그 실패도 이 한 알림에 담는다(범위 요약은 글만 보이고 따로 알리지 않는다).
        목록 보기는 범위 통계를 묻지 않으므로 말하지 않는다. 버튼은 알림 밖에 둬서 "잠시 후 다시 조회" → "다시 조회"로 바뀔 때
        알림 전체가 다시 읽히지 않게 한다. */}
    {failed.length ? <div className="map-failure error"><p role="alert">{failed.map(placeKindLabel).join("·")}{fuelStatistics && view === "map" && failed.includes("fuel_station") ? "·범위 통계" : ""} 조회 실패{failureNotice ? ` · ${failureNotice.message}` : ""}</p> <Button variant="outline" type="button" disabled={!retryReady} onClick={() => setReload((value) => value + 1)}>{retryReady ? "다시 조회" : "잠시 후 다시 조회"}</Button></div> : null}
    {view === "map" && mapFailureCode ? <p className="error" role="alert">{mapUnavailableNotice(mapFailureCode, listAvailable)}</p> : null}
  </>);
}
