import type { Place } from "@/lib/api";
import { km, kindColor } from "@/lib/format";

export function PlaceRow({ place, meters, onSelect }: { place: Place; meters?: number; onSelect: (place: Place) => void }) {
  return <li><button type="button" className="row" onClick={() => onSelect(place)}>
    <i className="dot" style={kindColor(place.kind)} aria-hidden="true" />
    <strong>{place.name}</strong>
    <span className="quiet">{meters === undefined ? null : km(meters)}</span>
    {place.caption ? <span className="quiet caption">{place.caption}</span> : null}
  </button></li>;
}
