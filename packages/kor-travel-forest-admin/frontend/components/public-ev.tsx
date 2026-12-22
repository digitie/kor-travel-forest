"use client";

import dynamic from "next/dynamic";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ArrowLeft, ChevronLeft, ChevronRight, Clock3, PlugZap, SearchIcon, Zap } from "lucide-react";
import { dateTime } from "@/lib/journey";
import type { EvPage, EvStation } from "@/lib/ev-stations";
import { initialSearch, limit, loadDetail, loadPage, position, publicEvError, Updated, type Search } from "@/lib/public-ev";
import { EvStationCard } from "./ev-station";
import "./public-ev.css";

const MapView = dynamic(() => import("./public-ev-map"), { ssr: false });
const empty: EvStation[] = [];
type Request = { search: Search; selection?: { item: EvStation; page: EvPage }; restored?: EvPage };
type Result = { request: Request; page?: EvPage; detail?: EvStation; error?: string };

function useStations() {
  const [request, setRequest] = useState<Request>({ search: initialSearch });
  const [result, setResult] = useState<Result>();
  useEffect(() => {
    const controller = new AbortController();
    if (request.restored) return;
    const { selection, search } = request;
    const pending = selection
      ? loadDetail(selection.item.station_id, selection.page, controller.signal).then(detail => ({ detail }))
      : loadPage(search, controller.signal).then(page => ({ page }));
    pending.then(data => {
      if (!controller.signal.aborted) setResult({ request, ...data });
    }).catch(error => {
      if (controller.signal.aborted) return;
      if (error instanceof Updated) {
        setRequest(current => current === request
          ? { search: { q: search.q, bounds: search.bounds, offset: 0, reset: true } } : current);
      } else {
        setResult({ request, error: publicEvError(error) });
      }
    });
    return () => controller.abort();
  }, [request]);
  const current: Result | undefined = request.restored ? { request, page: request.restored } : result?.request === request ? result : undefined;
  return { request, setRequest, current, page: request.selection?.page ?? current?.page };
}

function Summary({ page, label }: { page: EvPage; label: string }) {
  const total = page.items.reduce((n, s) => n + s.total, 0);
  const waiting = page.items.reduce((n, s) => n + s.available, 0);
  return <div className="ev-summary" role="status">
    <h2>{page.items.length ? label : "검색 결과가 없습니다."}</h2>
    {page.items.length
      ? <p>이 페이지 <b>{page.items.length}곳</b> · 총 {total}대 · <strong>대기 {waiting}대</strong></p>
      : <p>다른 이름이나 지도 범위로 찾아보세요.</p>}
    <p className="ev-time"><Clock3 aria-hidden size={14} /><time dateTime={page.collected_at}>{dateTime(page.collected_at)}</time> 수집 · 실시간 아님</p>
  </div>;
}

function StationRow({ item, select }: { item: EvStation; select: (item: EvStation) => void }) {
  return <li><button className="ev-row" type="button" onClick={() => select(item)} data-id={item.station_id}>
    <span className="ev-row-title"><b>{item.name || item.station_id}</b><ChevronRight size={18} aria-hidden /></span>
    <span>{item.address || "주소 미제공"}</span>
    <span className="ev-bits">
      <strong data-ready={item.available > 0}><Zap size={14} aria-hidden />대기 {item.available} / {item.total}대</strong>
      {item.max_kw !== null && <span>최대 {item.max_kw} kW</span>}
      {!position(item) && <span>좌표 미제공</span>}
    </span>
  </button></li>;
}

function Paging({ search, page, move }: { search: Search; page: EvPage; move: (search: Search) => void }) {
  const { offset } = search;
  if (!offset && !page.has_more) return null;
  function jump(delta: number) {
    move({ ...search, offset: offset + delta, generation: page.generation, reset: false });
  }
  return <nav aria-label="충전소 페이지">
    <button type="button" disabled={!offset} onClick={() => jump(-limit)}><ChevronLeft aria-hidden size={17} />이전</button>
    <b>{offset / limit + 1}페이지</b>
    <button type="button" disabled={!page.has_more} onClick={() => jump(limit)}>다음<ChevronRight aria-hidden size={17} /></button>
  </nav>;
}

export function PublicEv() {
  const { request, current, page, setRequest } = useStations();
  const { selection, search } = request;
  const [draft, setDraft] = useState("");
  const results = useRef<HTMLElement>(null);
  const ready = Boolean(current);
  // 낮은 화면은 문서도 스크롤된다. 응답을 기다리는 동안 다른 곳으로 옮긴 초점은 그대로 둔다.
  useLayoutEffect(() => {
    const panel = results.current;
    if (!panel || document.activeElement !== panel) return;
    const rect = panel.getBoundingClientRect();
    if (rect.top < 0 || rect.bottom > window.innerHeight) {
      panel.scrollIntoView({ block: "start", behavior: "instant" });
    }
  }, [request, ready]);

  function focusResults() {
    results.current?.focus({ preventScroll: true });
    if (results.current) results.current.scrollTop = 0;
  }
  function move(next: Search) {
    setRequest({ search: next });
    focusResults();
  }
  function select(item: EvStation) {
    if (!page) return;
    setRequest({ search, selection: { item, page } });
    focusResults();
  }
  const label = search.bounds ? (search.bounds === initialSearch.bounds ? "서울시청 주변" : "선택한 지도 범위")
    : search.q ? "“" + search.q + "” 전국 검색" : "전국 충전소";
  return <main className="ev-view">
    <header>
      <h1><span><PlugZap size={22} aria-hidden /></span>전기차 충전소 지도</h1>
      <form role="search" action={() => {
        move({ q: draft.trim(), offset: 0 });
      }}>
        <input aria-label="전국 충전소 검색" name="q" value={draft} onChange={event => setDraft(event.target.value)} type="search" maxLength={100} placeholder="충전소명, 주소, 운영사 또는 ID" />
        <button type="submit" aria-label="전국 검색"><SearchIcon size={21} aria-hidden /></button>
      </form>
    </header>
    <div className="ev-map">
      <MapView request={request} items={page?.items ?? empty} selected={selection?.item} select={select}
        fit={!search.bounds} searchArea={bounds => move({ q: "", offset: 0, bounds })} />
    </div>
    <section className="ev-results" aria-label={selection ? "충전소 상세" : "충전소 목록"} tabIndex={-1} ref={results}>
      {selection && <button className="ev-return" type="button" onClick={() => {
        setRequest({ search, restored: selection.page });
        requestAnimationFrame(() => results.current?.querySelector<HTMLButtonElement>(`[data-id="${selection.item.station_id}"]`)?.focus());
      }}>
        <ArrowLeft size={18} aria-hidden />목록으로
      </button>}
      {!current && <p className="ev-feedback" role="status">충전소를 불러오는 중…</p>}
      {current?.error && <div className="ev-feedback" role="alert">{current.error}
        <button type="button" onClick={() => setRequest({ ...request })}>다시 조회</button>
      </div>}
      {current?.detail && page && <div className="ev-detail">
        <p className="ev-time">{dateTime(page.collected_at)} 수집 · 실시간 아님</p>
        <EvStationCard station={current.detail} />
      </div>}
      {current?.page && <>
        {search.reset && <p role="status" className="ev-feedback">자료가 갱신되어 첫 페이지로 이동했습니다.</p>}
        <Summary page={current.page} label={label} />
        {current.page.items.length > 0 && <ul>{current.page.items.map(item =>
          <StationRow key={item.station_id} item={item} select={select} />)}</ul>}
        <Paging page={current.page} search={search} move={move} />
      </>}
    </section>
  </main>;
}
