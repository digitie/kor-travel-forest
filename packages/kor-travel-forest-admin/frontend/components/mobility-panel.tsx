"use client";

import { useParkingFreshness } from "./use-parking-freshness";
import { useCallback, useEffect, useRef, useState } from "react";
import { dateTime, serviceTime, forestGet, TransportError } from "@/lib/journey";
import { Button } from "./ui/button";

const titles = {
  parking: "전국 주차시설", "parking-live": "연계 주차장 잔여면",
  ev: "전기차 충전소", shelters: "졸음쉼터",
  ferry: "여객선 운항 현황", forecast: "운항 예보", specs: "여객선 제원",
};
type Dataset = keyof typeof titles;
type Item = {
  provider_id?: string; name?: string; address?: string; road_address?: string; lot_address?: string;
  capacity?: number; available_spaces?: number; free_minutes?: number; availability_collected_at?: string;
  total?: number; available?: number; max_kw?: number; hours?: string; operator?: string;
  route_name?: string; direction?: string; parking_spaces?: number; has_toilet?: boolean; amenities?: string;
  vessel_name?: string; operating_route_name?: string; departure_time?: string | number | null; port_name?: string;
  operation_status_name?: string; schedule_date?: string; forecast_date?: string; operation_type_name?: string;
  control_reason_name?: string; passenger_capacity?: string; gross_tonnage?: string; vessel_type_name?: string;
  schedule?: { control_reason_name?: string; destination_port_name?: string };
};
type Page = { items: Item[]; collected_at: string; has_more: boolean };
const units = (value?: number | string, unit = "면") => value == null ? "미제공" : value + unit;

function ferryDeparture(value: Item["departure_time"]) {
  const raw = String(value ?? "");
  const text = raw.trim();
  return /^(?:[01]?\d|2[0-3])[0-5]\d$/.test(text) ? serviceTime(text.padStart(4, "0")) : raw;
}

function record(dataset: Dataset, item: Item, fresh: boolean) {
  switch (dataset) {
    case "parking":
    case "parking-live":
      return [item.address, "총 " + units(item.capacity), dataset === "parking-live" && "잔여 " + units(fresh ? item.available_spaces : undefined),
        item.free_minutes != null && "무료 " + units(item.free_minutes, "분")];
    case "ev":
      return [item.address, item.operator, item.hours, "대기 " + units(item.available, "대") + " / 총 " + units(item.total, "대"), "최대 " + units(item.max_kw, "kW")];
    case "shelters":
      return [item.route_name, item.direction, item.road_address || item.lot_address, "주차 " + units(item.parking_spaces),
        item.has_toilet == null ? "화장실 미확인" : item.has_toilet ? "화장실 있음" : "화장실 없음", item.amenities];
    case "specs":
      return [item.vessel_type_name, "정원 " + units(item.passenger_capacity, "명"), "총톤수 " + units(item.gross_tonnage, "톤")];
    case "forecast":
      return [item.forecast_date, ferryDeparture(item.departure_time), item.operation_type_name || "예보 미상", item.control_reason_name];
    case "ferry":
      return [item.schedule_date, ferryDeparture(item.departure_time), item.operating_route_name, item.port_name, item.operation_status_name || "상태 미상", item.schedule?.control_reason_name];
  }
}

export function MobilityPanel({ dataset }: { dataset: Dataset }) {
  const [open, setOpen] = useState(false);
  // hydration 전에 사용자가 바꾼 open 속성은 브라우저가 관리한다. 이미 끝난 toggle도 반영한다.
  const syncOpen = useCallback((node: HTMLDetailsElement | null) => {
    if (node) setOpen(node.open);
  }, []);
  return <details ref={syncOpen} suppressHydrationWarning onToggle={e => syncOpen(e.currentTarget)}
    className="my-2 min-w-0 rounded-control border border-border bg-card p-3">
    <summary className="cursor-pointer font-semibold">{titles[dataset]}</summary>
    {open && <Results key={dataset} dataset={dataset} />}
  </details>;
}

function paginationFocus(node: HTMLButtonElement | null) {
  if (!node) return;
  const input = node.closest("[aria-busy]")?.querySelector("input");
  return () => {
    if (document.activeElement === node) input?.focus();
  };
}

function Results({ dataset }: { dataset: Dataset }) {
  const [query, setQuery] = useState("");
  const [request, setRequest] = useState<{ offset: number; q: string; snapshot?: string; reset?: boolean }>({ offset: 0, q: "" });
  const active = useRef<AbortController | null>(null);
  const [reload, setReload] = useState(0);
  const [result, setResult] = useState<{ request: typeof request; reload: number; data?: Page; error?: string }>();
  useEffect(() => {
    const controller = new AbortController();
    active.current = controller;
    const params = new URLSearchParams({ limit: "5", offset: String(request.offset), q: request.q });
    forestGet<Page>(`forest/mobility/${dataset}?${params}`, AbortSignal.any([controller.signal, AbortSignal.timeout(30000)]))
      .then(data => {
        if (controller.signal.aborted) return;
        if (request.snapshot && request.snapshot !== data.collected_at) {
          setRequest({ offset: 0, q: request.q, reset: true });
          return;
        }
        setResult({ request, reload, data });
      })
      .catch(error => { if (!controller.signal.aborted) setResult({ request, reload, error: error instanceof TransportError ? error.message : "자료 조회 실패" }); });
    return () => controller.abort();
  }, [request, dataset, reload]);
  const current = result?.request === request ? result : undefined;
  const busy = current?.reload !== reload;
  const data = current?.data;
  const refresh = useCallback(() => {
    if (dataset === "parking-live") setReload(value => value + 1);
  }, [dataset]);
  const fresh = useParkingFreshness(!busy && dataset === "parking-live" ? data?.collected_at : null, refresh);
  return <div aria-busy={busy} className="mt-3 grid min-w-0 grid-cols-1 gap-3 text-sm wrap-anywhere">
    <form className="grid min-w-0 grid-cols-[minmax(0,1fr)_auto] gap-2" action={() => {
      // 폼 전환이 커밋되기 전에 이전 페이지가 검색어를 되돌리지 못하게 한다.
      active.current?.abort();
      setRequest({ offset: 0, q: query.trim() });
    }}>
      <input className="w-full min-w-0 rounded-control border border-border px-3" name="q" value={query} onChange={e => setQuery(e.target.value)} maxLength={100}
        aria-label={titles[dataset] + " 검색"} placeholder="이름 또는 지역 검색" />
      <Button type="submit" variant="outline">검색</Button>
    </form>
    <p role="status" className="text-text-secondary">
      {request.reset && "자료가 갱신되어 첫 페이지로 이동했습니다. "}{busy ? "조회 중…" : current?.error ||
      (data?.items.length ? "저장 기준 " + dateTime(data.collected_at) : "검색 결과가 없습니다.")}</p>
    {data?.items.map((item, i) => <article key={request.offset + i} className="td-record min-w-0 border-t border-border pt-3 wrap-anywhere">
      <strong>{item.name || item.vessel_name || item.provider_id || "이름 미제공"}</strong>
      <p className="mt-1 text-text-secondary">{record(dataset, item, fresh).filter(Boolean).join(" · ")}</p>
    </article>)}
    {data && (request.offset > 0 || data.has_more) && <div className="flex min-w-0 flex-wrap gap-2">
      <Button ref={paginationFocus} variant="outline" disabled={!request.offset} onClick={() => setRequest({ q: request.q, snapshot: data.collected_at, offset: request.offset - 5 })}>이전</Button>
      <Button ref={data.has_more ? paginationFocus : undefined} variant="outline" disabled={!data.has_more} onClick={() => setRequest({ q: request.q, snapshot: data.collected_at, offset: request.offset + 5 })}>다음</Button>
    </div>}
  </div>;
}
