"use client";

import { useEffect, useRef, useState } from "react";
import { SearchIcon } from "lucide-react";
import { evError, fetchEvStations, pageSize, type EvPage, type EvQuery } from "@/lib/ev-stations";
import { dateTime, TransportError } from "@/lib/journey";
import { EvStationCard } from "./ev-station";
import { Alert, AlertDescription } from "./ui/alert";
import { Button } from "./ui/button";
import { Input } from "./ui/input";

type Result = { request: EvQuery; data?: EvPage; error?: string };

function useEvStations() {
  const [request, setRequest] = useState<EvQuery>({ q: "", offset: 0 });
  const [result, setResult] = useState<Result>();
  useEffect(() => {
    const controller = new AbortController();
    const signal = AbortSignal.any([controller.signal, AbortSignal.timeout(30_000)]);
    const restart = () => setRequest(current => current === request ? { q: request.q, offset: 0, reset: true } : current);
    fetchEvStations(request, signal).then(data => {
      if (controller.signal.aborted) return;
      if (request.generation && request.generation !== data.generation) restart();
      else setResult({ request, data });
    }).catch(error => {
      if (controller.signal.aborted) return;
      if (request.generation && error instanceof TransportError && error.status === 409) restart();
      else setResult({ request, error: evError(error) });
    });
    return () => controller.abort();
  }, [request]);
  return { request, setRequest, current: result?.request === request ? result : undefined };
}

function Results({ data, request, move }: { data: EvPage; request: EvQuery; move: (offset: number) => void }) {
  const { items, has_more, collected_at } = data;
  const { offset } = request;
  return <>
    <p role="status" className="text-text-secondary">
      {request.reset && "자료가 갱신되어 첫 페이지로 이동했습니다. "}
      <span className="block">수집 기준 <time dateTime={collected_at}>{dateTime(collected_at)} (한국 시각)</time></span>
      {items.length ? "수집 당시의 충전기 상태로, 실시간과 다를 수 있습니다." : "검색 결과가 없습니다."}
    </p>
    <div className="grid min-w-0 grid-cols-1 items-start gap-3 xl:grid-cols-2">
      {items.map(station => <EvStationCard key={station.station_id} station={station} />)}
    </div>
    {(offset > 0 || has_more) && <div className="flex flex-wrap items-center justify-center gap-2">
      <Button variant="outline" className="min-h-11!" disabled={!offset} onClick={() => move(offset - pageSize)}>이전</Button>
      <span>{offset + 1}–{offset + items.length}번째</span>
      <Button variant="outline" className="min-h-11!" disabled={!has_more} onClick={() => move(offset + pageSize)}>다음</Button>
    </div>}
  </>;
}

export function EvStations() {
  const { current, request, setRequest } = useEvStations();
  const [query, setQuery] = useState("");
  const heading = useRef<HTMLHeadingElement>(null);
  function navigate(next: EvQuery) {
    // 페이징과 재시도는 제출한 조건만 사용하고 작성 중인 검색어는 보존한다.
    setRequest(next);
    heading.current?.focus();
    heading.current?.scrollIntoView?.({ block: "start" });
  }
  return <section aria-label="충전소 조회" className="grid min-w-0 grid-cols-1 gap-3 text-sm wrap-anywhere">
    <form role="search" className="flex min-w-0 gap-2" action={() => {
      setRequest({ offset: 0, q: query.trim() });
    }}>
      <Input type="search" value={query} onChange={event => setQuery(event.target.value)} maxLength={100} className="min-h-11! min-w-0 flex-1"
        aria-label="전기차 충전소 검색" placeholder="충전소명, 주소, 운영사, ID" />
      <Button type="submit" className="min-h-11!"><SearchIcon aria-hidden="true" />검색</Button>
    </form>
    <h2 ref={heading} tabIndex={-1} className="scroll-mt-20 text-base font-semibold focus-visible:outline-2 focus-visible:outline-focus">
      {request.q ? "‘" + request.q + "’ 검색 결과" : "전체 충전소"} · {request.offset / pageSize + 1}페이지
    </h2>
    {!current && <p role="status">충전소 조회 중…</p>}
    {current?.error && <Alert><AlertDescription>
      <p>{current.error}</p>
      <Button className="min-h-11!" variant="outline" onClick={() => navigate({ ...request })}>다시 조회</Button>
    </AlertDescription></Alert>}
    {current?.data && <Results request={request} data={current.data}
      move={offset => navigate({ q: request.q, offset, generation: current.data?.generation })} />}
  </section>;
}
