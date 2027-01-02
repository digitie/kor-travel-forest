import { MapDot, MapRow } from "@kor-travel/ui/map-shell";

import type { Found } from "@/lib/api";
import { km, kindColor } from "@/lib/format";

export function PlaceRow<T extends Found>({ place, meters, chosen = false, onSelect }: { place: T; meters?: number; chosen?: boolean; onSelect: (place: T) => void }) {
  return <MapRow mark={<>{chosen ? <span className="sr-only" data-chosen="">보고 있는 곳</span> : null}<MapDot color={kindColor(place.kind)} /></>} title={place.name} aside={meters === undefined ? null : km(meters)} lines={[place.caption]} onSelect={() => onSelect(place)} />;
}
