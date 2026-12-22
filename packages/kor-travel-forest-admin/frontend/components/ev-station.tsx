import { MapPinIcon, ZapIcon } from "lucide-react";
import { stationAppShare } from "@/lib/fuel-station-links";
import type { EvStation } from "@/lib/ev-stations";
import { buttonVariants } from "./ui/button-variants";

function power(kw: number | null) {
  return kw == null ? "미제공" : kw + " kW";
}

function stamp(value: string | null) {
  return value && /^\d{14}$/.test(value)
    ? value.replace(/(\d{4})(\d\d)(\d\d)(\d\d)(\d\d)(\d\d)/, "$1-$2-$3 $4:$5:$6")
    : "미제공";
}

function ChargerRow({ charger }: { charger: EvStation["chargers"][number] }) {
  return <li className="grid grid-cols-1 items-center gap-x-4 gap-y-1 py-3 @sm:grid-cols-2">
    <div>
      <strong>{charger.id}번</strong> · {power(charger.kw)}
      <p className="text-text-secondary">유형 코드 {charger.kind || "미제공"}</p>
    </div>
    <div>
      {charger.status === "2" ? "충전 대기" : charger.status ? "상태 코드 " + charger.status : "상태 미확인"}
      <p className="text-text-secondary">상태 갱신 {stamp(charger.updated)}</p>
    </div>
  </li>;
}

export function EvStationCard({ station }: { station: EvStation }) {
  const { latitude, longitude, station_id, address } = station;
  const name = station.name || station_id;
  const located = typeof latitude === "number" && latitude >= 32 && latitude <= 40
    && typeof longitude === "number" && longitude >= 124 && longitude <= 132;
  return <article className="@container min-w-0 rounded-control border border-border bg-card px-4 pt-4">
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="min-w-0">
        <h3 className="text-base font-bold">{name}</h3>
        <p className="mt-1 text-text-secondary">{address || "주소 미제공"}</p>
      </div>
      {located ? <a href={stationAppShare({ name, latitude, longitude }).url} target="_blank" rel="noopener noreferrer"
        className={buttonVariants({ variant: "outline" }) + " min-h-11"}>
        <MapPinIcon aria-hidden="true" />카카오맵<span className="sr-only">에서 {name} 보기 (새 창)</span>
      </a> : <span className="text-text-secondary">좌표 미제공</span>}
    </div>
    <div className="my-3 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-control bg-surface-subtle px-3 py-2">
      <strong className="inline-flex items-center gap-1 text-brand"><ZapIcon size={16} aria-hidden="true" />대기 {station.available}대 / 총 {station.total}대</strong>
      <span>최대 출력 {power(station.max_kw)}</span>
    </div>
    <p>{station.operator || "운영사 미제공"} · {station.hours || "이용 시간 미제공"}</p>
    <details className="mt-2 border-t border-border">
      <summary className="min-h-11 cursor-pointer py-3 font-semibold focus-visible:outline-2 focus-visible:outline-focus">
        충전기 상세<span className="sr-only"> · {name}</span>
      </summary>
      <p className="text-text-secondary">충전소 ID {station_id}</p>
      <ul className="divide-y divide-border">
        {station.chargers.map(charger => <ChargerRow key={charger.id} charger={charger} />)}
      </ul>
    </details>
  </article>;
}
