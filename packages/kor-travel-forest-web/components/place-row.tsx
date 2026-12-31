import { MapDot, MapRow } from "@kor-travel/ui/map-shell";

import type { Place } from "@/lib/api";
import { km, kindColor } from "@/lib/format";

export function PlaceRow({ place, meters, chosen = false, onSelect }: { place: Place; meters?: number; chosen?: boolean; onSelect: (place: Place) => void }) {
  return <MapRow mark={<>{chosen ? <span className="sr-only" data-chosen="">보고 있는 곳</span> : null}<MapDot color={kindColor(place.kind)} /></>} title={place.name} aside={meters === undefined ? null : km(meters)} lines={[place.caption]} onSelect={() => onSelect(place)} />;
}
