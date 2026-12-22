"use client";

import { ChevronDown, ChevronUp, Crosshair } from "lucide-react";
import { useEffect, useId, useMemo, useState, type UIEvent } from "react";
import { FUEL_CHART_ORDER } from "@/lib/fuel-chart-model";
import { loadFuelRanking, type FuelRankingViewport, type NearbyStation } from "@/lib/fuel-viewport-ranking";
import { hasCoordinates, type Place } from "@/lib/journey";
import { DEFAULT_PUBLIC_FUEL_FILTERS, sentBrands, type PublicFuelFilters } from "@/lib/public-fuel-filters";
import { fuelProductLabel } from "@/lib/forest-presentation";
import { FuelQualityIcon } from "./fuel-certification";
import { Button } from "./ui/button";
import { NativeSelect } from "./ui/native-select";
import { NativeSelectOption } from "./ui/native-select-option";

type Query = { viewport: FuelRankingViewport; product: string; filters: PublicFuelFilters };
type Ranking = Awaited<ReturnType<typeof loadFuelRanking>> & { nextOffset: number; exhausted: boolean };
type PageRequest = { query: Query; offset: number; previous?: Ranking };
type PageState = { request: PageRequest; data?: Ranking; error?: string };

function useRankedStations(query: Query | null) {
  const first = useMemo(() => query && { query, offset: 0 }, [query]);
  const [page, setPage] = useState<PageRequest>();
  const [state, setState] = useState<PageState>();
  const request: PageRequest | null = page && page.query === query ? page : first;

  useEffect(() => {
    if (!request) return;
    const { query, offset, previous } = request;
    const controller = new AbortController();
    // 연속 카메라 이동 중에는 마지막 실제 중심·경계만 조회한다.
    const timer = setTimeout(async () => {
      try {
        const result = await loadFuelRanking(query.viewport, query.product, offset, controller.signal, query.filters);
        if (controller.signal.aborted) return;
        if (previous && (previous.generation !== result.generation || previous.cohortRevision !== result.cohortRevision)) {
          setPage({ query, offset: 0 });
          return;
        }
        const nextOffset = offset + result.stations.length;
        const stations = previous ? [...previous.stations, ...result.stations] : result.stations;
        setState({ request, data: { ...result, stations, nextOffset, exhausted: !result.stations.length || nextOffset >= result.total } });
      } catch (err) {
        if (!controller.signal.aborted) setState({ request, data: previous, error: err instanceof Error && /[가-힣]/.test(err.message)
          ? err.message : "주유소 가격을 불러오지 못했습니다." });
      }
    }, offset ? 0 : 220);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [request]);

  const settled = state && state.request === request ? state : undefined;
  const data = settled?.data ?? request?.previous;
  const pending = Boolean(request && !settled);
  function more() {
    if (query && data && !data.exhausted && !pending && !settled?.error) setPage({ query, offset: data.nextOffset, previous: data });
  }
  function retry() {
    if (request && settled?.error) setPage({ ...request });
  }
  return { data, pending, error: settled?.error, more, retry };
}

function rankingPlace(station: NearbyStation, product: string): Place {
  return {
    kind: "fuel_station", source: "opinet_browser", id: Number(station.station_key), name: station.name,
    address: station.address, longitude: station.longitude, latitude: station.latitude, is_kpetro: station.is_kpetro,
    prices: [{ product_code: product, price: station.price, observed_at: "" }], updated_at: "", facilities: [], line_names: [],
  };
}

type Props = {
  rankingProduct: ReturnType<typeof useFuelRankingProduct>;
  sorted: boolean; viewport?: FuelRankingViewport; products: string[]; filters?: PublicFuelFilters;
  onCenter: (place: Place) => void;
  items: Place[]; clustered: boolean; selectedId?: number; onSelect: (place: Place, opener: HTMLButtonElement) => void;
};

type RowActions = Pick<Props, "onSelect" | "onCenter" | "selectedId">;

function StationCenterButton({ station, onClick }: {
  station: Pick<Place, "name" | "latitude" | "longitude">;
  onClick: () => void;
}) {
  if (!hasCoordinates(station)) return null;
  const label = `${station.name} 지도 위치로 이동`;
  return <Button type="button" variant="outline" size="icon" className="fuel-station-center"
    aria-label={label} title={label} onClick={onClick}><Crosshair aria-hidden="true" /></Button>;
}

function RankRows({ data, product, onSelect, onCenter, selectedId }: RowActions & { data: Ranking; product: string }) {
  return <ol className="fuel-station-rows">
    {data.stations.map((station, index) => <li key={station.station_key}>
      <StationCenterButton station={station} onClick={() => onCenter(rankingPlace(station, product))} />
      <button type="button" data-place-key={`fuel_station:${station.station_key}`} aria-pressed={String(selectedId) === station.station_key}
        onClick={event => onSelect(rankingPlace(station, product), event.currentTarget)}>
        <span className="rank">{index + 1}위</span><strong>{station.name}{" "}<FuelQualityIcon place={station} /></strong>
        <span>{station.distance_m < 1000 ? `${Math.round(station.distance_m)}m` : `${(station.distance_m / 1000).toFixed(1)}km`}</span>
        <b>{station.price.toLocaleString("ko-KR")}원/L</b>
      </button>
    </li>)}
  </ol>;
}

function RankedResults({ ranking, product, selectedId, onSelect, onCenter, hasViewport }: RowActions & {
  ranking: ReturnType<typeof useRankedStations>; product: string; hasViewport: boolean;
}) {
  const { data, pending, more, retry, error } = ranking;
  return <>
    {data && <p className="fuel-station-scope">{data.scope === "radius_5km" ? "지도 중심 반경 5km" : "현재 지도 범위"} · 가격순 · 같은 가격은 가까운 순</p>}
    {data?.stale && <p role="status">가격 갱신이 지연되고 있습니다.</p>}
    {data && <RankRows data={data} product={product} selectedId={selectedId} onSelect={onSelect} onCenter={onCenter} />}
    {data?.total === 0 && <p role="status">이 범위에 조건에 맞는 주유소가 없습니다.</p>}
    {error && <div role="alert">{error} <Button variant="outline" size="sm" onClick={retry}>다시 조회</Button></div>}
    {pending && <p role="status">주유소 가격을 불러오는 중…</p>}
    {!hasViewport && <p role="status">지도 범위를 기다리는 중입니다.</p>}
    {data && !data.exhausted && !error && <Button type="button" variant="outline" disabled={pending} onClick={more}>100곳 더 보기</Button>}
  </>;
}

function MapStationRows({ items, clustered, selectedId, onSelect, onCenter }: Pick<Props, "items" | "clustered"> & RowActions) {
  if (!items.length) return <p role="status">{clustered ? "지도를 확대하면 개별 주유소가 표시됩니다." : "현재 지도에 표시된 주유소가 없습니다."}</p>;
  return <ul className="fuel-station-rows">{items.map(place => <li key={place.id}>
    <StationCenterButton station={place} onClick={() => onCenter(place)} />
    <button type="button" data-place-key={`fuel_station:${place.id}`} aria-pressed={selectedId === place.id} onClick={event => onSelect(place, event.currentTarget)}>
      <strong>{place.name}{" "}<FuelQualityIcon place={place} /></strong><span>{place.address}</span>
    </button>
  </li>)}</ul>;
}

export function useFuelRankingProduct(products: string[]) {
  const [preferred, setProduct] = useState("B027");
  const selected = new Set(products);
  const choices = FUEL_CHART_ORDER.filter(code => !selected.size || selected.has(code));
  const product = choices.includes(preferred) ? preferred : choices[0];
  return { product, choices, setProduct };
}

export function FuelStationList({ sorted, viewport, products, rankingProduct, filters = DEFAULT_PUBLIC_FUEL_FILTERS, items, clustered, selectedId, onSelect, onCenter }: Props) {
  const [expanded, setExpanded] = useState(true);
  const id = useId();
  const { product, choices, setProduct } = rankingProduct;
  const query = useMemo(() => sorted && viewport && product ? {
    viewport, product, filters: { ...filters, brands: sentBrands(filters, products), near_min: products.length === 1 ? filters.near_min : null },
  } : null, [sorted, viewport, product, filters, products]);
  const ranking = useRankedStations(query);
  const count = sorted ? ranking.data?.total : items.length;
  function scroll(event: UIEvent<HTMLDivElement>) {
    const region = event.currentTarget;
    if (sorted && region.scrollTop > 0 && region.scrollHeight - region.clientHeight - region.scrollTop < 100) ranking.more();
  }
  return <section className="fuel-station-panel" aria-label="주유소 목록" data-expanded={expanded}>
    <header>
      <h2>주유소 목록{count != null && <span> {count.toLocaleString("ko-KR")}곳</span>}</h2>
      {sorted && (choices.length > 1 ? <NativeSelect size="sm" aria-label="정렬 기준 유종" value={product} onChange={e => setProduct(e.target.value)}>
        {choices.map(code => <NativeSelectOption key={code} value={code}>{fuelProductLabel(code)}</NativeSelectOption>)}
      </NativeSelect> : <span>{fuelProductLabel(product)}</span>)}
      <Button type="button" size="sm" variant="ghost" aria-expanded={expanded} aria-controls={id}
        aria-label={expanded ? "목록 접기" : "목록 펼치기"} onClick={() => setExpanded(value => !value)}>
        {expanded ? <ChevronDown aria-hidden="true" /> : <ChevronUp aria-hidden="true" />}
      </Button>
    </header>
    <div id={id} className="fuel-station-scroll" hidden={!expanded} onScroll={scroll}
      key={JSON.stringify([sorted, viewport, product, filters, products])}>
      {sorted ? <RankedResults ranking={ranking} product={product} selectedId={selectedId} onSelect={onSelect} onCenter={onCenter} hasViewport={Boolean(viewport)} />
        : <MapStationRows items={items} clustered={clustered} selectedId={selectedId} onSelect={onSelect} onCenter={onCenter} />}
    </div>
  </section>;
}
