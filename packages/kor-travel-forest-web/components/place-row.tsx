import { MapDot, MapRow } from "@kor-travel/ui/map-shell";

import type { Place } from "@/lib/api";
import { km, kindColor } from "@/lib/format";

export function PlaceRow({ place, meters, onSelect }: { place: Place; meters?: number; onSelect: (place: Place) => void }) {
  return <MapRow mark={<MapDot color={kindColor(place.kind)} />} title={place.name} aside={meters === undefined ? null : km(meters)} lines={[place.caption]} onSelect={() => onSelect(place)} />;
}
