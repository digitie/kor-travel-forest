"use client";

import { parkingCounts } from "@kor-travel/parking-ui/parking-chart-model";
import { flightMoment } from "@/lib/flight-time";
import { VirtualTable } from "@kor-travel/ui/virtual-table";
import dynamic from "next/dynamic";
import { useEffect, useId, useRef, useState } from "react";
import { MapFilterBar, MapFilterField } from "@kor-travel/ui/map-controls";
import { dateTime, forestGet, type Place } from "@/lib/journey";
import { useSeoulToday } from "@/lib/journey-hooks";
import { loadWithTransientRetry, retryNotice, useRetryReady, type RetryNotice } from "@/lib/place-retry";
import { FilterBar, FilterField } from "@/components/filter-bar";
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
type Parking = { parking_lot_id: number; parking_lot_name: string; available_spaces: number; total_spaces: number; observed_at: string; terminal?: string | null };
type Outlook = { generated_at: string; weekday: number; hour: number; items: { parking_lot_id: number; parking_lot_name: string; sample_days: number; observations: number; average_available_spaces: number; minimum_available_spaces: number; maximum_available_spaces: number; full_days: number; full_day_ratio: number; minimum_capacity: number; maximum_capacity: number; latest_observed_at: string }[] };
type Resource<T> = { key: string; data?: T; error?: string };
const plannedClock = () => new Date(Date.now() + 9 * 3600_000).toISOString().slice(0, 16);
export function FlightJourney() {
  const { mapOpener, setView, setMapInspected, selected, setMapOpen, airport, parkingLot, errors, freshParking, parkingState, key, unavailable, flights, clock, parking, id, select, direction, setDirection, filter, setFilter, futureOnly, setFutureOnly, rows, flightState, arrival, setArrival, outlook, outlookState, outlookKey, mapOpen, items, mapInspected, view, closeMap, catalogError, setReload, retryCatalog, catalogRetryReady } = useFlightJourney();
  const airportControls = <MapFilterBar><MapFilterField label="공항" htmlFor={`${id}-airport`}><select id={`${id}-airport`} value={selected?.id ?? ""} onChange={(event) => { const place = items.find((item) => item.id === Number(event.target.value)); if (place) select(place); }}>{!selected ? <option value="">공항 선택</option> : null}{items.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></MapFilterField><Button type="button" variant="outline" onClick={() => { setReload((value) => value + 1); if (catalogError && catalogRetryReady) retryCatalog(); }}>주차·항공편 새로고침</Button></MapFilterBar>;
  // 공항 목록 실패는 전체 새로고침 없이 다시 조회할 수 있다. 혼잡 안내의 Retry-After가 지나기 전에는 막는다.
  const catalogFeedback = catalogError ? <Alert variant="destructive" key={catalogError}><AlertDescription>{catalogError} <Button type="button" variant="outline" disabled={!catalogRetryReady} onClick={retryCatalog}>{catalogRetryReady ? "공항 목록 다시 조회" : "잠시 후 다시 조회"}</Button></AlertDescription></Alert> : null;
if (mapOpen) return <section className="journey-workbench flight-journey map-route">
    <FlightMapWorkspace items={items} mapInspected={mapInspected} selected={selected} select={select} setMapInspected={setMapInspected} view={view} setView={setView} airportControls={airportControls} closeMap={closeMap} catalogFeedback={catalogFeedback} freshParking={freshParking} />
  </section>;
return <section className="journey-workbench flight-journey flex flex-col gap-6">
    <nav className="flex flex-wrap items-center gap-2" aria-label="공항 화면 바로가기"><Button ref={mapOpener} type="button" variant="outline" onClick={() => { setView("map"); setMapInspected(Boolean(selected)); setMapOpen(true); }}>공항 지도</Button><a className={shortcutLink} href="#airport-flights">이후 항공편</a><a className={shortcutLink} href="#parking-pattern">주차 패턴</a>{airport ? <a className={shortcutLink} href={`/parking?${new URLSearchParams({ airport, ...(parkingLot ? { lot: parkingLot } : {}) })}`}>공항 주차장 전체 보기</a> : null}</nav>
    {airportControls}
    {catalogFeedback}
    {errors.map((error) => <Alert variant="destructive" key={error}><AlertDescription>{error}</AlertDescription></Alert>)}
    <FlightParkingNow selected={selected} freshParking={freshParking} parkingState={parkingState} resourceKey={key} airport={airport} unavailable={unavailable} flights={flights} clock={clock} parking={parking} />
    <div id="airport-flights" className="journey-map-target scroll-mt-6"><AirportDepartures id={id} direction={direction} setDirection={setDirection} filter={filter} setFilter={setFilter} futureOnly={futureOnly} setFutureOnly={setFutureOnly} flights={flights} rows={rows} flightState={flightState} resourceKey={key} airport={airport} unavailable={unavailable} /></div>
    <div id="parking-pattern" className="journey-map-target scroll-mt-6"><AirportParkingPatterns arrival={arrival} setArrival={setArrival} outlook={outlook} outlookState={outlookState} outlookKey={outlookKey} airport={airport} unavailable={unavailable} /></div>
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
  const [parkingState, setParking] = useState<Resource<Parking[]>>({ key: "" });
  const [outlookState, setOutlook] = useState<Resource<Outlook>>({ key: "" });
  const [direction, setDirection] = useState("");
  const [filter, setFilter] = useState("");
  const [futureOnly, setFutureOnly] = useState(true);
  const [arrival, setArrival] = useState(plannedClock);
  const [reload, setReload] = useState(0);
  const [clock, setClock] = useState(() => Date.now());
  const [parkingLot, setParkingLot] = useState<string | null>(null);
  const airport = selected?.provider_id ?? "";
  const key = `${airport}/${today}/${reload}`;
  const outlookKey = `${airport}/${arrival}/${reload}`;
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
      setParkingLot(new URLSearchParams(window.location.search).get("lot"));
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
    forestGet<{ items: Parking[] }>(`parking/current?airport_code=${encodeURIComponent(airport)}`, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setParking({ key, data: data.items }); })
      .catch(() => { if (!controller.signal.aborted) setParking({ key, error: "주차 현황을 불러오지 못했습니다." }); });
    forestGet<Flights>(`flights/status?airport_code=${encodeURIComponent(airport)}&local_date=${today}`, controller.signal)
      .then((data) => { if (!controller.signal.aborted) setFlights({ key, data }); })
      .catch(() => { if (!controller.signal.aborted) setFlights({ key, error: "항공편 정보를 불러오지 못했습니다." }); });
    return () => controller.abort();
  }, [airport, today, key]);
  useEffect(() => {
    if (!airport || !arrival || !Number.isFinite(Date.parse(`${arrival}:00+09:00`))) return;
    const controller = new AbortController();
    const timer = setTimeout(() => {
      forestGet<Outlook>(`parking/outlook?${new URLSearchParams({ airport_code: airport, arrival_at: `${arrival}:00+09:00`, days: "28" })}`, controller.signal)
        .then((data) => { if (!controller.signal.aborted) setOutlook({ key: outlookKey, data }); })
        .catch(() => { if (!controller.signal.aborted) setOutlook({ key: outlookKey, error: "과거 주차 패턴을 불러오지 못했습니다." }); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [airport, arrival, outlookKey]);
  function select(place: Place) { if (place.provider_id !== airport) setParkingLot(null); setSelected(place); try { window.localStorage.setItem("forest-last-airport", place.provider_id ?? ""); } catch { /* 선택을 메모리에 유지한다. */ } }
  const unavailable = catalogError ? "공항 목록을 확인하지 못했습니다." : catalogLoaded ? "저장된 공항이 없습니다." : "공항 목록을 확인하는 중입니다…";
  const parking = parkingState.key === key ? parkingState.data : undefined;
  const flights = flightState.key === key ? flightState.data : undefined;
  const outlook = outlookState.key === outlookKey ? outlookState.data : undefined;
  const rows = flights?.items.filter((row) => (!direction || row.direction === direction) && (!futureOnly || flightMoment(row) >= clock) && [row.flight_number, row.airline, row.origin_airport, row.destination_airport].join(" ").toLocaleLowerCase().includes(filter.toLocaleLowerCase())).sort((a, b) => flightMoment(a) - flightMoment(b));
  // 현재 잔여 합계는 최근 15분 관측이면서 면수가 유효한(parkingCounts) 주차장만 더한다. 카드가 "확인 필요"로 표시하는 행은 빼서 합계와 카드가 어긋나지 않게 한다.
  const freshParking = parking?.filter((row) => clock - Date.parse(row.observed_at) >= -2 * 60_000 && clock - Date.parse(row.observed_at) <= 15 * 60_000 && parkingCounts(row) !== null);
  const errors = [parkingState.key === key ? parkingState.error : null, flightState.key === key ? flightState.error : null, outlookState.key === outlookKey ? outlookState.error : null].filter(Boolean);
  const closeMap = () => { setMapOpen(false); requestAnimationFrame(() => mapOpener.current?.focus({ preventScroll: true })); };
  return { mapOpener, setView, setMapInspected, selected, setMapOpen, airport, parkingLot, errors, freshParking, parkingState, key, unavailable, flights, clock, parking, id, select, direction, setDirection, filter, setFilter, futureOnly, setFutureOnly, rows, flightState, arrival, setArrival, outlook, outlookState, outlookKey, mapOpen, items, mapInspected, view, closeMap, catalogError, setReload, retryCatalog, catalogRetryReady };
}


function FlightParkingNow({ selected, freshParking, parkingState, resourceKey, airport, unavailable, flights, clock, parking }: Pick<ReturnType<typeof useFlightJourney>, "selected" | "freshParking" | "parkingState" | "airport" | "unavailable" | "flights" | "clock" | "parking"> & { resourceKey: string }) {
  return (<SectionCard title="지금 주차할 곳" description={`${selected?.name ?? "공항"} · 최근 15분 관측만 현재 잔여 합계에 포함합니다.`}>
      <ParkingFlightMetrics freshParking={freshParking} parkingState={parkingState} resourceKey={resourceKey} airport={airport} unavailable={unavailable} flights={flights} clock={clock} />
      {parking ? parking.length ? <ul aria-label="주차장별 잔여 주차면" className="parking-lots grid list-none grid-cols-[repeat(auto-fill,minmax(min(100%,13rem),1fr))] gap-3 p-0">{parking.map((row) => <ParkingLotCard key={row.parking_lot_id} row={row} clock={clock} />)}</ul> : <p className="text-sm text-text-secondary">저장된 주차 관측이 없습니다.</p> : parkingState.error && parkingState.key === resourceKey ? null : <p role="status" className="text-sm text-text-secondary">{airport ? "주차 현황을 확인하는 중입니다…" : unavailable}</p>}
    </SectionCard>);
}


// 주차장 한 곳: 잔여/전체 수치 + 잔여 비율 막대(장식 아님 — 같은 값을 글자로도 적는다) + 사용 면수 + 관측 시각.
// 면수 검증은 원그래프가 쓰던 parking-ui의 parkingCounts를 그대로 쓴다(정수·0 < 전체·잔여 ≤ 전체·사용 면수 일치).
function ParkingLotCard({ row, clock }: { row: Parking; clock: number }) {
  const counts = parkingCounts(row);
  const observed = Date.parse(row.observed_at);
  const age = clock - observed;
  // 브라우저 시계가 서버보다 조금 느린 경우(최대 2분)는 방금 관측으로 본다. 그보다 먼 미래만 확인 필요다.
  const timeKnown = Number.isFinite(observed) && age >= -2 * 60_000;
  return (<li className="flex min-w-0 flex-col gap-2 rounded-panel border border-border bg-card p-3.5">
    <div className="flex min-w-0 flex-wrap items-baseline justify-between gap-x-2 gap-y-0.5">
      <strong className="min-w-0 text-sm font-semibold break-words">{row.parking_lot_name}</strong>
      {row.terminal ? <span className="shrink-0 text-2xs text-text-tertiary">{row.terminal}</span> : null}
    </div>
    {counts ? <>
      <p className="m-0 flex flex-wrap items-baseline gap-1 tabular-nums"><span className="text-xs text-text-secondary">잔여</span><strong className="text-xl leading-none font-semibold tracking-tight">{counts.available.toLocaleString()}</strong><span className="text-xs text-text-tertiary">/ {counts.total.toLocaleString()}면</span></p>
      <div aria-hidden="true" className="h-1.5 overflow-hidden rounded-full bg-surface-muted"><div className="h-full rounded-full bg-success" style={{ width: `${(counts.available / counts.total) * 100}%` }} /></div>
      <p className="m-0 text-2xs text-text-secondary tabular-nums">잔여 {availableShare(counts.available, counts.total)} · 사용 {counts.occupied.toLocaleString()}면</p>
    </> : <p className="m-0 text-xs text-warning">주차면 수치 확인 필요</p>}
    <small className="text-2xs text-text-tertiary tabular-nums">{!timeKnown ? "관측 시각 확인 필요" : `${age > 15 * 60_000 ? "갱신 지연 · " : ""}${dateTime(row.observed_at)} 관측`}</small>
  </li>);
}

// 반올림으로 1/1000이 0%, 999/1000이 100%로 읽히지 않게 양 끝을 따로 적는다.
function availableShare(available: number, total: number) {
  if (available === 0) return "0%";
  if (available === total) return "100%";
  const percent = (available / total) * 100;
  if (percent < 1) return "1% 미만";
  if (percent > 99) return "99% 초과";
  return `${Math.round(percent)}%`;
}


function AirportDepartures({ id, direction, setDirection, filter, setFilter, futureOnly, setFutureOnly, flights, rows, flightState, resourceKey, airport, unavailable }: Pick<ReturnType<typeof useFlightJourney>, "id" | "direction" | "setDirection" | "filter" | "setFilter" | "futureOnly" | "setFutureOnly" | "flights" | "rows" | "flightState" | "airport" | "unavailable"> & { resourceKey: string }) {
  return (<SectionCard title="오늘 출도착 항공편" description="공항 선택 시 자동 조회합니다. 예정 시각보다 변경 예정 시각을 우선해 정렬합니다.">
      <MapFilterBar><MapFilterField label="방향" htmlFor={`${id}-direction`}><select id={`${id}-direction`} value={direction} onChange={(event) => setDirection(event.target.value)}><option value="">출발·도착 전체</option><option value="departure">출발</option><option value="arrival">도착</option></select></MapFilterField><MapFilterField label="항공편 검색" htmlFor={`${id}-flight`}><Input id={`${id}-flight`} type="search" value={filter} onChange={(event) => setFilter(event.target.value)} placeholder="편명·항공사·목적지" /></MapFilterField><label className="inline-checkbox flex items-center gap-2 pb-2 text-sm"><input type="checkbox" className="size-4 accent-brand" checked={futureOnly} onChange={(event) => setFutureOnly(event.target.checked)} />지금 이후만</label></MapFilterBar>
      {flights?.status === "sample" ? <p role="status" className="text-sm text-text-secondary">예시 항공편 자료입니다. 실제 운항편이 아닙니다.</p> : null}
      {flights && (!["success", "sample"].includes(flights.status) || flights.error_message) ? <Alert variant="destructive"><AlertDescription>{{ disabled: "항공편 조회가 비활성화되어 있습니다.", config_error: "항공편 조회 설정을 확인해야 합니다.", rate_limited: "제공기관 호출 제한으로 조회를 보류했습니다.", upstream_error: "제공기관의 항공편 정보를 확인하지 못했습니다." }[flights.status] ?? "항공편 응답을 확인하지 못했습니다."}</AlertDescription></Alert> : flights ? <FlightDepartureRows rows={rows} /> : flightState.key === resourceKey && flightState.error ? null : <p role="status" className="text-sm text-text-secondary">{airport ? "항공편을 확인하는 중입니다…" : unavailable}</p>}
    </SectionCard>);
}


function AirportParkingPatterns({ arrival, setArrival, outlook, outlookState, outlookKey, airport, unavailable }: Pick<ReturnType<typeof useFlightJourney>, "arrival" | "setArrival" | "outlook" | "outlookState" | "outlookKey" | "airport" | "unavailable">) {
  return (<SectionCard title="입차 예정 시각의 과거 패턴" description="최근 28일의 같은 요일·시간대 관측입니다. 평균은 날짜별 평균의 동일 비중 평균입니다. 만차 관측일은 잔여 0면이 한 번 이상 기록된 날이며, 관측이 없는 날은 제외합니다. 오늘의 입차 가능성을 보장하는 예측값은 아닙니다.">
      <FilterBar><FilterField label="주차장 도착 예정(KST)" className="arrival-time w-60 max-w-full"><Input type="datetime-local" value={arrival} onChange={(event) => setArrival(event.target.value)} /></FilterField></FilterBar>
      {outlook ? <><div className="overflow-x-auto"><VirtualTable ariaLabel="조회 결과" containerClassName="operations-table" data={outlook.items} getRowId={(row) => String(row.parking_lot_id)} virtualized={false} columns={[{ id: 'column0', header: '주차장', cell: ({ row: { original: row } }) => <>{row.parking_lot_name}{row.minimum_capacity !== row.maximum_capacity ? <small className="text-xs text-text-secondary"> · 수용 규모 변경 있음</small> : null}</> },
{ id: 'column1', header: '평균 잔여', cell: ({ row: { original: row } }) => <>{row.average_available_spaces.toLocaleString()}면</> },
{ id: 'column2', header: '최소~최대', cell: ({ row: { original: row } }) => <>{row.minimum_available_spaces}~{row.maximum_available_spaces}면</> },
{ id: 'column3', header: '만차 관측일', cell: ({ row: { original: row } }) => <>{row.full_days}/{row.sample_days}일 ({row.full_day_ratio}%)</> },
{ id: 'column4', header: '표본', cell: ({ row: { original: row } }) => <>{row.observations}건{row.sample_days < 3 ? " · 표본 부족" : ""}</> }]} /></div>{!outlook.items.length ? <EmptyState size="sm" title="같은 요일·시간대의 과거 관측이 없습니다." /> : null}<small className="text-xs text-text-secondary">{dateTime(outlook.generated_at)} 조회</small></> : outlookState.key === outlookKey && outlookState.error ? null : !airport ? <p role="status" className="text-sm text-text-secondary">{unavailable}</p> : arrival ? <p role="status" className="text-sm text-text-secondary">주차 패턴을 확인하는 중입니다…</p> : <p className="text-sm text-text-secondary">입차 예정 시각을 선택하세요.</p>}
    </SectionCard>);
}


function FlightMapWorkspace({ items, mapInspected, selected, select, setMapInspected, view, setView, airportControls, closeMap, catalogFeedback, freshParking }: { airportControls: import("react").ReactNode; catalogFeedback: import("react").ReactNode } & Pick<ReturnType<typeof useFlightJourney>, "items" | "mapInspected" | "selected" | "select" | "setMapInspected" | "view" | "setView" | "closeMap" | "freshParking">) {
  return (<div id="airport-map" className="journey-map-target map-route-primary"><ForestMap places={items} selectedPlace={mapInspected ? selected : null} onSelectPlace={(place) => { select(place); setMapInspected(true); }} onCloseDetails={() => setMapInspected(false)} view={view} onViewChange={setView}
      filterSummary={selected?.name ?? "공항 선택"} toolbar={<>{airportControls}<Button type="button" variant="outline" onClick={closeMap}>주차·항공편 보기</Button></>}
      feedback={catalogFeedback}
      details={mapInspected && selected ? <><PlaceDetails place={selected} showHeading={false} onShowMap={() => setView("map")} />{freshParking?.length ? <p className="text-sm">최근 15분 관측 잔여 {freshParking.reduce((sum, row) => sum + row.available_spaces, 0).toLocaleString()}면</p> : null}<Button type="button" variant="outline" onClick={closeMap}>주차·이후 항공편 확인</Button></> : undefined} /></div>);
}


function ParkingFlightMetrics({ freshParking, parkingState, resourceKey, airport, unavailable, flights, clock }: Pick<NonNullable<Parameters<typeof FlightParkingNow>[0]>, "freshParking" | "parkingState" | "resourceKey" | "airport" | "unavailable" | "flights" | "clock">) {
  return (<StatStrip items={[
        { label: "확인된 잔여 주차면", value: freshParking?.length ? freshParking.reduce((sum, row) => sum + row.available_spaces, 0) : null, unit: "면", caption: freshParking ? `${freshParking.length}개 주차장 기준` : parkingState.key === resourceKey && parkingState.error ? "조회 실패" : airport ? "조회 중" : unavailable },
        { label: "오늘 이후 출발", value: flights && ["success", "sample"].includes(flights.status) ? flights.items.filter((row) => row.direction === "departure" && flightMoment(row) >= clock).length : null, unit: "편" },
        { label: "오늘 이후 도착", value: flights && ["success", "sample"].includes(flights.status) ? flights.items.filter((row) => row.direction === "arrival" && flightMoment(row) >= clock).length : null, unit: "편" },
      ]} />);
}


function FlightDepartureRows({ rows }: Pick<NonNullable<Parameters<typeof AirportDepartures>[0]>, "rows">) {
  return (<div aria-live="polite" className="grid">{rows?.map((row) => <article className={departureRow} key={`${row.flight_number}/${row.direction}/${row.scheduled_at}`}>
    <div className="departure-time flex flex-col gap-0.5"><strong className="text-base tabular-nums">{new Date(flightMoment(row)).toLocaleTimeString("ko-KR", { timeZone: "Asia/Seoul", hour: "2-digit", minute: "2-digit", hour12: false })}</strong><span className="text-sm text-text-secondary">{row.flight_number} · {row.direction === "arrival" ? "도착" : "출발"}</span></div>
    <div className="departure-route flex flex-col gap-0.5"><strong className="text-sm">{row.origin_airport} → {row.destination_airport}</strong><small className="text-xs text-text-secondary">{row.airline}</small></div>
    <div className="departure-meta flex flex-col gap-0.5"><strong className="text-sm">{row.status ?? "상태 미제공"}</strong><small className="text-xs text-text-secondary">예정 {dateTime(row.scheduled_at)}</small></div>
  </article>)}{!rows?.length ? <EmptyState size="sm" title="조건에 맞는 이후 항공편이 없습니다." /> : null}</div>);
}
