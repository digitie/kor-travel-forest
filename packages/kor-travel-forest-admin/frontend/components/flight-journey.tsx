"use client";

import { flightMoment } from "@/lib/flight-time";
import dynamic from "next/dynamic";
import { useEffect, useId, useRef, useState } from "react";
import { MapFilterBar, MapFilterField } from "@kor-travel/ui/map-controls";
import { dateTime, forestGet, type Place } from "@/lib/journey";
import { useSeoulToday } from "@/lib/journey-hooks";
import { loadWithTransientRetry, retryNotice, useRetryReady, type RetryNotice } from "@/lib/place-retry";
import { EmptyState } from "@/components/empty-state";
import { StatStrip } from "./stat-strip";
import { SectionCard } from "./section-card";
import { Alert, AlertDescription } from "./ui/alert";
import { Button } from "./ui/button";
import { buttonVariants } from "./ui/button-variants";
import { Input } from "./ui/input";
import { PlaceDetails } from "./journey-controls";
const ForestMap = dynamic(() => import("./forest-map").then((module) => module.ForestMap), { ssr: false });
// 바로가기는 현재 상태가 없는 이동 링크라 탭(segmented)이 아니라 버튼 모양 링크 줄로 둔다.
const shortcutLink = buttonVariants({ variant: "ghost" });
const departureRow = "departure-row grid gap-3 border-b border-border py-3 last:border-b-0 sm:grid-cols-[8rem_minmax(0,1fr)_minmax(0,1fr)_auto] sm:items-center";

type Flight = { flight_number: string; direction: string; airline: string | null; scheduled_at: string; estimated_at: string | null; origin_airport: string; destination_airport: string; status: string | null };
type Flights = { items: Flight[]; status: string; error_message: string | null };
type Resource<T> = { key: string; data?: T; error?: string };
export function FlightJourney() {
  const { mapOpener, setView, setMapInspected, selected, setMapOpen, airport, errors, key, unavailable, flights, clock, id, select, direction, setDirection, filter, setFilter, futureOnly, setFutureOnly, rows, flightState, mapOpen, items, mapInspected, view, closeMap, catalogError, setReload, retryCatalog, catalogRetryReady } = useFlightJourney();
  const airportControls = <MapFilterBar><MapFilterField label="공항" htmlFor={`${id}-airport`}><select id={`${id}-airport`} value={selected?.id ?? ""} onChange={(event) => { const place = items.find((item) => item.id === Number(event.target.value)); if (place) select(place); }}>{!selected ? <option value="">공항 선택</option> : null}{items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></MapFilterField><Button type="button" variant="outline" onClick={() => { setReload((value) => value + 1); if (catalogError && catalogRetryReady) retryCatalog(); }}>항공편 새로고침</Button></MapFilterBar>;
  // 공항 목록 실패는 전체 새로고침 없이 다시 조회할 수 있다. 혼잡 안내의 Retry-After가 지나기 전에는 막는다.
  const catalogFeedback = catalogError ? <Alert variant="destructive" key={catalogError}><AlertDescription>{catalogError} <Button type="button" variant="outline" disabled={!catalogRetryReady} onClick={retryCatalog}>{catalogRetryReady ? "공항 목록 다시 조회" : "잠시 후 다시 조회"}</Button></AlertDescription></Alert> : null;
if (mapOpen) return <section className="journey-workbench flight-journey map-route">
    <FlightMapWorkspace items={items} mapInspected={mapInspected} selected={selected} select={select} setMapInspected={setMapInspected} view={view} setView={setView} airportControls={airportControls} closeMap={closeMap} catalogFeedback={catalogFeedback} />
  </section>;
return <section className="journey-workbench flight-journey flex flex-col gap-6">
    <nav className="flex flex-wrap items-center gap-2" aria-label="공항 화면 바로가기"><Button ref={mapOpener} type="button" variant="outline" onClick={() => { setView("map"); setMapInspected(Boolean(selected)); setMapOpen(true); }}>공항 지도</Button><a className={shortcutLink} href="#airport-flights">이후 항공편</a></nav>
    {airportControls}
    {catalogFeedback}
    {errors.map((error) => <Alert variant="destructive" key={error}><AlertDescription>{error}</AlertDescription></Alert>)}
    <FlightMetrics selected={selected} flights={flights} clock={clock} />
    <div id="airport-flights" className="journey-map-target scroll-mt-6"><AirportDepartures id={id} direction={direction} setDirection={setDirection} filter={filter} setFilter={setFilter} futureOnly={futureOnly} setFutureOnly={setFutureOnly} flights={flights} rows={rows} flightState={flightState} resourceKey={key} airport={airport} unavailable={unavailable} /></div>
  </section>;
}


// 조회·선택·요청 수명은 이 도메인 훅이, 아래 컴포넌트는 표현을 소유한다.
function useFlightJourney() {
  const id = useId();
  const today = useSeoulToday();
  const [items, setItems] = useState<Place[]>([]);
  const [selected, setSelected] = useState<Place | null>(null);
  const [mapOpen, setMapOpen] = useState(false);
  const [mapInspected, setMapInspected] = useState(false);
  const [view, setView] = useState<"map" | "list">("map");
  const mapOpener = useRef<HTMLButtonElement | null>(null);
  const [catalogError, setCatalogError] = useState("");
  const [catalogLoaded, setCatalogLoaded] = useState(false);
  const [catalogReload, setCatalogReload] = useState(0);
  const [catalogNotice, setCatalogNotice] = useState<RetryNotice | null>(null);
  const [flightState, setFlights] = useState<Resource<Flights>>({ key: "" });
  const [direction, setDirection] = useState("");
  const [filter, setFilter] = useState("");
  const [futureOnly, setFutureOnly] = useState(true);
  const [reload, setReload] = useState(0);
  const [clock, setClock] = useState(() => Date.now());
  const airport = selected?.provider_id ?? "";
  const key = `${airport}/${today}/${reload}`;
  useEffect(() => {
    const timer = setInterval(() => setClock(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    const controller = new AbortController();
    // 장소 지도 입장 제한의 일시 혼잡(429)은 한 번 자동으로 다시 묻는다(lib/place-retry.ts).
    loadWithTransientRetry<{ items: Place[] }>(forestGet, "forest/features/places?kind=airport&include_unlocated=true", controller.signal).then((data) => {
      if (controller.signal.aborted) return;
      setCatalogError(""); setCatalogNotice(null);
      setItems(data.items); setCatalogLoaded(true);
      let preferred = new URLSearchParams(window.location.search).get("airport");
      try { preferred ??= window.localStorage.getItem("forest-last-airport"); } catch { /* 저장소 접근은 선택 사항이다. */ }
      setSelected(data.items.find((item) => item.provider_id === preferred) ?? data.items.find((item) => item.provider_id === "GMP") ?? data.items[0] ?? null);
    }).catch((reason: unknown) => {
      if (controller.signal.aborted) return;
      const notice = retryNotice(reason);
      setCatalogLoaded(true); setCatalogNotice(notice);
      setCatalogError(notice ? `공항 목록을 불러오지 못했습니다. ${notice.message}` : "공항 목록을 불러오지 못했습니다.");
    });
    return () => controller.abort();
  }, [catalogReload]);
  const catalogRetryReady = useRetryReady(catalogError ? catalogNotice?.retryAt : undefined);
  const retryCatalog = () => { setCatalogError(""); setCatalogNotice(null); setCatalogLoaded(false); setCatalogReload((value) => value + 1); };
  useEffect(() => {
    if (!airport) return;
    const controller = new AbortController();
    forestGet<Flights>(`flights/status?airport_code=${encodeURIComponent(airport)}&local_date=${today}`, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setFlights({ key, data }); })
      .catch(() => { if (!controller.signal.aborted) setFlights({ key, error: "항공편 정보를 불러오지 못했습니다." }); });
    return () => controller.abort();
  }, [airport, today, key]);
  function select(place: Place) { setSelected(place); try { window.localStorage.setItem("forest-last-airport", place.provider_id ?? ""); } catch { /* 선택을 메모리에 유지한다. */ } }
  const unavailable = catalogError ? "공항 목록을 확인하지 못했습니다." : catalogLoaded ? "저장된 공항이 없습니다." : "공항 목록을 확인하는 중입니다…";
  const flights = flightState.key === key ? flightState.data : undefined;
  const rows = flights?.items.filter((row) => (!direction || row.direction === direction) && (!futureOnly || flightMoment(row) >= clock) && [row.flight_number, row.airline, row.origin_airport, row.destination_airport].join(" ").toLocaleLowerCase().includes(filter.toLocaleLowerCase())).sort((a, b) => flightMoment(a) - flightMoment(b));
  const errors = [flightState.key === key ? flightState.error : null].filter(Boolean);
  const closeMap = () => { setMapOpen(false); requestAnimationFrame(() => mapOpener.current?.focus({ preventScroll: true })); };
  return { mapOpener, setView, setMapInspected, selected, setMapOpen, airport, errors, key, unavailable, flights, clock, id, select, direction, setDirection, filter, setFilter, futureOnly, setFutureOnly, rows, flightState, mapOpen, items, mapInspected, view, closeMap, catalogError, setReload, retryCatalog, catalogRetryReady };
}


function AirportDepartures({ id, direction, setDirection, filter, setFilter, futureOnly, setFutureOnly, flights, rows, flightState, resourceKey, airport, unavailable }: Pick<ReturnType<typeof useFlightJourney>, "id" | "direction" | "setDirection" | "filter" | "setFilter" | "futureOnly" | "setFutureOnly" | "flights" | "rows" | "flightState" | "airport" | "unavailable"> & { resourceKey: string }) {
  return (<SectionCard title="오늘 출도착 항공편" description="공항 선택 시 자동 조회합니다. 예정 시각보다 변경 예정 시각을 우선해 정렬합니다.">
      <MapFilterBar><MapFilterField label="방향" htmlFor={`${id}-direction`}><select id={`${id}-direction`} value={direction} onChange={(event) => setDirection(event.target.value)}><option value="">출발·도착 전체</option><option value="departure">출발</option><option value="arrival">도착</option></select></MapFilterField><MapFilterField label="항공편 검색" htmlFor={`${id}-flight`}><Input id={`${id}-flight`} type="search" value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="편명·항공사·목적지" /></MapFilterField><label className="inline-checkbox flex items-center gap-2 pb-2 text-sm"><input type="checkbox" className="size-4 accent-brand" checked={futureOnly} onChange={(event) => setFutureOnly(event.target.checked)} />지금 이후만</label></MapFilterBar>
      {flights?.status === "sample" ? <p role="status" className="text-sm text-text-secondary">예시 항공편 자료입니다. 실제 운항편이 아닙니다.</p> : null}
      {flights && (!["success", "sample"].includes(flights.status) || flights.error_message) ? <Alert variant="destructive"><AlertDescription>{{ disabled: "항공편 조회가 비활성화되어 있습니다.", config_error: "항공편 조회 설정을 확인해야 합니다.", rate_limited: "제공기관 호출 제한으로 조회를 보류했습니다.", upstream_error: "제공기관의 항공편 정보를 확인하지 못했습니다." }[flights.status] ?? "항공편 응답을 확인하지 못했습니다."}</AlertDescription></Alert> : flights ? <FlightDepartureRows rows={rows} /> : flightState.key === resourceKey && flightState.error ? null : <p role="status" className="text-sm text-text-secondary">{airport ? "항공편을 확인하는 중입니다…" : unavailable}</p>}
    </SectionCard>);
}


function FlightMapWorkspace({ items, mapInspected, selected, select, setMapInspected, view, setView, airportControls, closeMap, catalogFeedback }: { airportControls: import("react").ReactNode; catalogFeedback: import("react").ReactNode } & Pick<ReturnType<typeof useFlightJourney>, "items" | "mapInspected" | "selected" | "select" | "setMapInspected" | "view" | "setView" | "closeMap">) {
  return (<div id="airport-map" className="journey-map-target map-route-primary"><ForestMap places={items} selectedPlace={mapInspected ? selected : null} onSelectPlace={(place) => { select(place); setMapInspected(true); }} onCloseDetails={() => setMapInspected(false)} view={view} onViewChange={setView}
      filterSummary={selected?.name ?? "공항 선택"} toolbar={<>{airportControls}<Button type="button" variant="outline" onClick={closeMap}>항공편 보기</Button></>}
      feedback={catalogFeedback}
      details={mapInspected && selected ? <><PlaceDetails place={selected} showHeading={false} onShowMap={() => setView("map")} /><Button type="button" variant="outline" onClick={closeMap}>이후 항공편 확인</Button></> : undefined} /></div>);
}


function FlightMetrics({ selected, flights, clock }: Pick<ReturnType<typeof useFlightJourney>, "selected" | "flights" | "clock">) {
  return (<SectionCard title="오늘 이후 운항" description={`${selected?.name ?? "공항"} · 변경 예정 시각 기준`}><StatStrip items={[
        { label: "오늘 이후 출발", value: flights && ["success", "sample"].includes(flights.status) ? flights.items.filter((row) => row.direction === "departure" && flightMoment(row) >= clock).length : null, unit: "편" },
        { label: "오늘 이후 도착", value: flights && ["success", "sample"].includes(flights.status) ? flights.items.filter((row) => row.direction === "arrival" && flightMoment(row) >= clock).length : null, unit: "편" },
      ]} /></SectionCard>);
}


function FlightDepartureRows({ rows }: Pick<NonNullable<Parameters<typeof AirportDepartures>[0]>, "rows">) {
  return (<div aria-live="polite" className="grid">{rows?.map((row) => <article className={departureRow} key={`${row.flight_number}/${row.direction}/${row.scheduled_at}`}>
    <div className="departure-time flex flex-col gap-0.5"><strong className="text-base tabular-nums">{new Date(flightMoment(row)).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false })}</strong><span className="text-sm text-text-secondary">{row.flight_number} · {row.direction === "arrival" ? "도착" : "출발"}</span></div>
    <div className="departure-route flex flex-col gap-0.5"><strong className="text-sm">{row.origin_airport} → {row.destination_airport}</strong><small className="text-xs text-text-secondary">{row.airline}</small></div>
    <div className="departure-meta flex flex-col gap-0.5"><strong className="text-sm">{row.status ?? "상태 미제공"}</strong><small className="text-xs text-text-secondary">예정 {dateTime(row.scheduled_at)}</small></div>
  </article>)}{!rows?.length ? <EmptyState size="sm" title="조건에 맞는 이후 항공편이 없습니다." /> : null}</div>);
}
