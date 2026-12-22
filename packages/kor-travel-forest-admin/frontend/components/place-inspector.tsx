"use client";

import { X } from "lucide-react";
import { Button } from "@/components/ui/button";
import { dateTime, type forestGet, type Place } from "@/lib/journey";
import { collectionSourceLabel, placeKindLabel } from "@/lib/forest-presentation";
import { PlaceDetails, PlaceIcon, type PublicFuelPriceControls } from "./journey-controls";

// 상세 패널 안의 구획: 위 구획과 hairline으로 나눈다(Map 상세 패널과 같은 리듬).
const SECTION = "flex min-w-0 flex-col gap-3 border-t border-border pt-4";

export function PlaceInspector({ place, onClose, onShowMap, showHeader = true, load, publicFuel }: { load?: typeof forestGet; publicFuel?: PublicFuelPriceControls; place: Place; onClose: () => void; onShowMap?: () => void; showHeader?: boolean }) {
  return <>
    {showHeader ? <header className="flex items-start justify-between gap-3 border-b border-border pb-3">
      <div className="flex min-w-0 flex-col gap-1">
        <span className="flex items-center gap-2 text-2xs font-medium text-text-secondary"><PlaceIcon kind={place.kind} brandCode={place.brand_code} brandName={place.brand_name} />{place.brand_name ?? placeKindLabel(place.kind)}</span>
        <h2 className="text-md leading-snug font-semibold break-words text-text-primary">{place.name}</h2>
        {place.kind !== "fuel_station" ? <>
          <p className="text-xs text-text-secondary">{collectionSourceLabel(place.source)}</p>
          <p className="text-2xs text-text-tertiary">기준정보 반영 {dateTime(place.updated_at)}</p>
        </> : null}
      </div>
      <Button type="button" variant="ghost" size="icon-sm" aria-label="장소 상세 닫기" onClick={onClose}><X aria-hidden="true" /></Button>
    </header> : null}
    <section className={SECTION} aria-label="장소 정보"><PlaceDetails place={place} load={load} publicFuel={publicFuel} showHeading={false} onShowMap={onShowMap} /></section>
  </>;
}
