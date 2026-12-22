import { OpeningHoursList } from "@kor-travel/ui/opening-hours";
import type { Place } from "@/lib/journey";

function openingHours(open: string | null, close: string | null): string {
  if (!open && !close) return "미제공";
  return `${open || "시작 미제공"} ~ ${close || "종료 미제공"}`;
}

export function RestAreaOpeningHours({ place }: { place: Place }) {
  const hours = place.opening_hours;
  return <OpeningHoursList
    label={place.name + " 운영시간"}
    sources={[{
      label: "휴게소 운영시간",
      value: openingHours(hours?.open ?? null, hours?.close ?? null),
      source: "전국휴게소정보 표준데이터",
    }, {
      label: "이용 안내",
      value: "운영 요일과 개별 매장 영업시간은 휴게소에 확인해 주세요.",
    }]}
  />;
}
