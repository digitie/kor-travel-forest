"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { MapFilterBar, MapFilterField } from "@kor-travel/ui/map-controls";

import { EmptyState } from "@/components/empty-state";
import { FilterBar, FilterField } from "@/components/filter-bar";
import { SectionCard } from "@/components/section-card";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useSeoulToday } from "@/lib/journey-hooks";
import { loadWithTransientRetry, retryNotice, useRetryReady, type RetryNotice } from "@/lib/place-retry";
import { dateTime, hasCoordinates, seoulDate, forestGet, type Place, type StoredFerry } from "@/lib/journey";
import { FerryDepartures, MultiSearch, PlaceDetails } from "./journey-controls";
import { RailTimetables } from "./rail-timetables";

const ForestMap = dynamic(() => import("./forest-map").then((module) => module.ForestMap), { ssr: false, loading: () => <p className="py-11 text-xs text-text-secondary">지도를 준비하는 중입니다…</p> });
import { effectiveFerryServiceDate, referenceDescription } from "@/lib/reference-places";

export function ForestReferenceList({ kind, children }: { kind: "rail_station" | "ferry_port"; children?: ReactNode }) {
  const { mapItems, activePlace, view, setView, focusRevision, inspect, selectedIds, keyOf, setSelectedIds, displayName, setActivePlace, effectiveDate, selected, rail, today, setServiceDate, line, setLine, lines, loading, reloadReady, setReload, message, error, filtered, items, query, setQuery, toggle, routeQuery, setRouteQuery, stored } = useForestReferenceList({ kind, children });
  return <section className="journey-workbench map-route">
    <div id="ferry-map" className="map-route-primary" tabIndex={-1}><ForestMap places={mapItems} selectedPlace={activePlace} view={view} onViewChange={setView} focusRevision={focusRevision}
      onSelectPlace={(place) => { inspect(place); if (!selectedIds.includes(keyOf(place)) && selectedIds.length < 5) setSelectedIds((current) => [...current, keyOf(place)]); }}
      detailTitle={activePlace ? displayName(activePlace) : undefined}
      onCloseDetails={() => setActivePlace(null)} details={activePlace ? <PlaceDetails place={activePlace} showHeading={false} onShowMap={() => setView("map")} /> : undefined}
      filterSummary={`${effectiveDate} · ${selected.length}/5곳 선택`}
      toolbar={<ReferenceFilters rail={rail} today={today} effectiveDate={effectiveDate} setServiceDate={setServiceDate} line={line} setLine={setLine} lines={lines} loading={loading} reloadReady={reloadReady} setReload={setReload} setView={setView} />}
      feedback={<>{message ? <p className="text-xs text-text-secondary" role="status">{message}</p> : null}{error ? <Alert variant="destructive"><AlertDescription>{error}</AlertDescription></Alert> : null}</>}
      listPlaces={false} listCount={Math.min(filtered.length, 60)} listContent={<>
      <p className="text-xs text-text-secondary">저장된 {rail ? "역" : "항구"} {items.length.toLocaleString("ko-KR")}곳 · 지도 좌표 {items.filter(hasCoordinates).length}곳</p>
        <MultiSearch label={rail ? "역 또는 노선 검색" : "항구 검색"} query={query} onQuery={setQuery}
          options={filtered.map((item) => ({ id: keyOf(item), name: displayName(item), description: referenceDescription(item, rail) }))}
          selected={selected.map((item) => ({ id: keyOf(item), name: displayName(item) }))} onSelect={toggle} onInspect={(id) => { const place = items.find((item) => keyOf(item) === id); if (place) inspect(place); }} scrollable={false} />
      <a className="inline-link" href="#ferry-comparison">선택한 항구 운항편 비교</a>
      </>} /></div>
      <ReferenceComparisons selected={selected} rail={rail} effectiveDate={effectiveDate} today={today} routeQuery={routeQuery} setRouteQuery={setRouteQuery} loading={loading} stored={stored} displayName={displayName} items={items} children={children} />
  </section>;
}


// 조회·선택·요청 수명은 이 도메인 훅이, 아래 컴포넌트는 표현을 소유한다.
function useForestReferenceList({ kind }: { kind: "rail_station" | "ferry_port"; children?: ReactNode }) {
  const [view, setView] = useState<"map" | "list">("map");
  const [items, setItems] = useState<Place[]>([]);
  const [query, setQuery] = useState("");
  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [activePlace, setActivePlace] = useState<Place | null>(null);
  const [focusRevision, setFocusRevision] = useState(0);
  const [message, setMessage] = useState("저장된 기준정보를 읽는 중입니다…");
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  // 기준정보 목록 조회 실패의 서버 안내·재조회 허락 시각(장소 지도 입장 제한의 429·504).
  const [catalogNotice, setCatalogNotice] = useState<RetryNotice | null>(null);
  const [serviceDate, setServiceDate] = useState(seoulDate);
  const [stored, setStored] = useState<StoredFerry | null>(null);
  const [loading, setLoading] = useState(false);
  const [routeQuery, setRouteQuery] = useState("");
  const [line, setLine] = useState("");
  const rail = kind === "rail_station";
  const restoredPort = useRef(false);
  const today = useSeoulToday();
  const effectiveDate = effectiveFerryServiceDate(serviceDate, today);
  useEffect(() => {
    const controller = new AbortController();
    // 장소 지도 입장 제한의 일시 혼잡(429)은 한 번 자동으로 다시 묻는다(lib/place-retry.ts).
    loadWithTransientRetry<{ items: Place[] }>(forestGet, `forest/features/places?kind=${kind}&include_unlocated=true&limit=5000`, controller.signal).then((payload) => {
      if (controller.signal.aborted) return;
      setError(""); setCatalogNotice(null); setItems(payload.items); setMessage(payload.items.length ? "" : "아직 저장된 기준정보가 없습니다.");
      const port = new URLSearchParams(window.location.search).get("port");
      if (!restoredPort.current && port) {
        if (payload.items.some((item) => item.provider_id === port)) setSelectedIds([port]);
        else setError("링크의 항구 코드를 저장된 항구에서 찾을 수 없습니다. 항구를 다시 검색해 주세요.");
      }
      restoredPort.current = true;
    }).catch((reason: unknown) => {
      if (controller.signal.aborted) return;
      const notice = retryNotice(reason);
      setMessage(""); setCatalogNotice(notice);
      setError(notice ? `기준정보를 불러오지 못했습니다. ${notice.message}` : "기준정보를 불러오지 못했습니다. 다시 조회해 주세요.");
    });
    return () => controller.abort();
  }, [kind, reload]);
  // "저장 정보 새로고침"은 기준정보 조회의 Retry-After가 지나기 전에는 누를 수 없다.
  const reloadReady = useRetryReady(catalogNotice?.retryAt);

  const keyOf = (place: Place) => rail ? String(place.id) : place.provider_id ?? String(place.id);
  const selectedKeys = new Set(selectedIds);
  const selected = items.filter((item) => selectedKeys.has(keyOf(item)));
  const nameCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const item of items) counts.set(item.name, (counts.get(item.name) ?? 0) + 1);
    return counts;
  }, [items]);
  const displayName = (item: Pick<Place, "name" | "provider_id">) => !rail && (nameCounts.get(item.name) ?? 0) > 1
    ? `${item.name} · ${item.provider_id ?? "코드 미제공"} · 지역 미확인` : item.name;
  const selectedKey = selectedIds.join(",");
  useEffect(() => {
    if (rail || !selectedKey) {
      // 취소된 요청의 finally는 실행 상태를 바꾸지 않으므로 빈 선택을 여기서 초기화한다.
      setLoading(false); setStored(null);
      return;
    }
    const controller = new AbortController();
    const date = effectiveDate;
    // 선택 조건별 비동기 조회가 시작될 때 이전 운항일의 결과를 숨긴다.
    setLoading(true); setError(""); setStored(null);
    forestGet<StoredFerry>(`forest/ports/timetables?${new URLSearchParams({ port_ids: selectedKey, date })}`, controller.signal)
      .then((payload) => { if (!controller.signal.aborted) setStored(payload); })
      .catch(() => { if (!controller.signal.aborted) setError("저장된 운항 정보를 불러오지 못했습니다. 다시 조회해 주세요."); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [rail, selectedKey, effectiveDate, reload]);

  const lines = useMemo(() => [...new Set(items.flatMap((item) => item.line_names))].sort(), [items]);
  const filtered = useMemo(() => items.filter((item) => (!line || item.line_names.includes(line)) && query.trim().split(/\s+/).every((term) => [item.name, item.provider_id, item.subtitle, item.address, ...item.line_names].join(" ").includes(term))), [items, query, line]);
  function toggle(id: string) {
    setSelectedIds((current) => current.includes(id) ? current.filter((value) => value !== id) : current.length < 5 ? [...current, id] : current);
    if (activePlace && keyOf(activePlace) === id) setActivePlace(null);
  }
  function inspect(place: Place) { setActivePlace(place); setFocusRevision((value) => value + 1); }
  const mapItems = (selected.length ? selected : filtered).filter(hasCoordinates);

  return { mapItems, activePlace, view, setView, focusRevision, inspect, selectedIds, keyOf, setSelectedIds, displayName, setActivePlace, effectiveDate, selected, rail, today, setServiceDate, line, setLine, lines, loading, reloadReady, setReload, message, error, filtered, items, query, setQuery, toggle, routeQuery, setRouteQuery, stored };
}


function ReferenceFilters({ rail, today, effectiveDate, setServiceDate, line, setLine, lines, loading, reloadReady, setReload, setView }: Pick<ReturnType<typeof useForestReferenceList>, "rail" | "today" | "effectiveDate" | "setServiceDate" | "line" | "setLine" | "lines" | "loading" | "reloadReady" | "setReload" | "setView">) {
  return (<MapFilterBar>
      {!rail ? <MapFilterField label="운항일" htmlFor="ferry-service-date"><input id="ferry-service-date" type="date" min={today} max={seoulDate(9)} value={effectiveDate} onChange={(event) => { if (event.target.value) setServiceDate(event.target.value); }} /></MapFilterField> : <MapFilterField label="노선"><select value={line} onChange={(event) => setLine(event.target.value)}><option value="">모든 노선</option>{lines.map((name) => <option key={name}>{name}</option>)}</select></MapFilterField>}
      <Button type="button" variant="outline" disabled={loading || !reloadReady} onClick={() => setReload((value) => value + 1)}>{reloadReady ? "저장 정보 새로고침" : "잠시 후 새로고침"}</Button>
      <Button type="button" variant="outline" onClick={() => setView("list")}>항구 검색·선택</Button><a className="inline-link" href="#ferry-comparison">운항편 비교</a>
      </MapFilterBar>);
}


function ReferenceComparisons({ selected, rail, effectiveDate, today, routeQuery, setRouteQuery, loading, stored, displayName, items, children }: Pick<ReturnType<typeof useForestReferenceList>, "selected" | "rail" | "effectiveDate" | "today" | "routeQuery" | "setRouteQuery" | "loading" | "stored" | "displayName" | "items"> & Pick<NonNullable<Parameters<typeof ForestReferenceList>[0]>, "children">) {
  return (<div className="map-route-followup flex min-w-0 flex-col gap-4">
      <FerryComparisonResults selected={selected} rail={rail} effectiveDate={effectiveDate} today={today} routeQuery={routeQuery} setRouteQuery={setRouteQuery} loading={loading} stored={stored} displayName={displayName} items={items} />
      <p className="text-xs text-text-secondary">좌표가 없는 장소는 검색·선택 목록에 계속 표시됩니다. {stored?.items.length ? `저장본 최근 확인 ${dateTime(stored.items[0].fetched_at)}` : ""}</p>
      {children}
    </div>);
}


function FerryComparisonResults({ selected, rail, effectiveDate, today, routeQuery, setRouteQuery, loading, stored, displayName, items }: Pick<NonNullable<Parameters<typeof ReferenceComparisons>[0]>, "selected" | "rail" | "effectiveDate" | "today" | "routeQuery" | "setRouteQuery" | "loading" | "stored" | "displayName" | "items">) {
  return (<div id="ferry-comparison" className="flex min-w-0 flex-col gap-6" aria-live="polite">
        <a className="inline-link w-fit" href="#ferry-map">지도 작업면으로</a>
        {!selected.length ? <EmptyState description={rail ? "역을 선택하면 노선·주소·연락처를 비교할 수 있습니다." : "출발 항구를 최대 5곳 선택하세요. 선택 즉시 저장된 운항편을 비교합니다."} framed title={rail ? "역·노선 비교" : "어디에서 출발하시나요?"} /> : null}
        {!rail && selected.length ? <FerryStoredDepartures effectiveDate={effectiveDate} today={today} routeQuery={routeQuery} setRouteQuery={setRouteQuery} loading={loading} stored={stored} displayName={displayName} items={items} /> : null}
        {rail && selected.length ? <RailTimetables placeIds={selected.map((place) => place.id)} /> : null}
        {rail ? selected.map((place) => <section className="border-b border-border pb-6 last:border-b-0" key={place.id}><PlaceDetails place={place} showRailTimetable={false} /></section>) : null}
      </div>);
}


function FerryStoredDepartures({ effectiveDate, today, routeQuery, setRouteQuery, loading, stored, displayName, items }: Pick<NonNullable<Parameters<typeof FerryComparisonResults>[0]>, "effectiveDate" | "today" | "routeQuery" | "setRouteQuery" | "loading" | "stored" | "displayName" | "items">) {
  return (<SectionCard title={effectiveDate === today ? "오늘 운항 비교" : `${effectiveDate} 운항 비교`}>
          <FilterBar>
            <FilterField className="w-full sm:w-72" htmlFor="ferry-route-query" label="도착항·선박 검색">
              <Input id="ferry-route-query" type="search" value={routeQuery} onChange={(event) => setRouteQuery(event.target.value)} placeholder="예: 제주, 퀸" />
            </FilterField>
          </FilterBar>
          {loading ? <p className="text-xs text-text-secondary" role="status">저장된 운항 정보를 확인하는 중입니다…</p> : null}
          {(stored?.service_date === effectiveDate ? stored.items : []).map((table) => <FerryDepartures key={table.port_id} timetable={table} query={routeQuery} name={displayName(items.find((item) => item.provider_id === table.port_id) ?? { name: table.port_id, provider_id: table.port_id })} />)}
          {(stored?.service_date === effectiveDate ? stored.missing_port_ids : []).map((id) => <EmptyState description="이 날짜는 아직 수집 중입니다. 운항편이 없다는 뜻은 아닙니다. 정기 수집 후 저장 정보 새로고침으로 확인해 주세요." framed key={id} title={displayName(items.find((item) => item.provider_id === id) ?? { name: id, provider_id: id })} />)}
        </SectionCard>);
}
