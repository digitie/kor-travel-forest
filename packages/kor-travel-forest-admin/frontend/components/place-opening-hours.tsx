import { OpeningHoursList } from "@kor-travel/ui/opening-hours";
import { dateTime, type Place } from "@/lib/journey";
import { parkingHours, type ParkingHoursSummary, type PublicParkingItem } from "@/lib/public-parking";

function parkingToday({ as_of, today }: ParkingHoursSummary) {
  // 전날 시작한 야간 영업과 오늘 영업일의 휴무 표시는 함께 성립한다.
  const status = { open: "운영 중", closed: "운영 시간 외", unknown: "운영 여부 미확인" }[today.status];
  const carry = today.carry_until ? " · 전날 영업 " + today.carry_until + "까지" : "";
  return {
    label: dateTime(as_of) + " KST 기준",
    value: status + carry + "\n오늘 일정 " + today.text,
  };
}

export function ParkingOpeningHours({ item }: { item: PublicParkingItem }) {
  const hours = item.opening_hours;
  const summary = item.hours_summary;
  return <OpeningHoursList
    label={item.name + " 운영시간"}
    today={summary ? parkingToday(summary) : null}
    week={summary?.week.map(({ label, text }) => ({ label, value: text }))}
    sources={[
      { label: "운영 요일", value: item.operating_days },
      { label: "평일", value: parkingHours(hours.weekday_open, hours.weekday_close) },
      { label: "토요일", value: parkingHours(hours.saturday_open, hours.saturday_close) },
      { label: "공휴일", value: parkingHours(hours.holiday_open, hours.holiday_close) },
      { label: "이용 안내", value: item.notes },
    ]}
  />;
}

export function RestAreaOpeningHours({ place }: { place: Place }) {
  const hours = place.opening_hours;
  return <OpeningHoursList
    label={place.name + " 운영시간"}
    sources={[{
      label: "휴게소 운영시간",
      value: parkingHours(hours?.open ?? null, hours?.close ?? null),
      source: "전국휴게소정보 표준데이터",
    }, {
      label: "이용 안내",
      value: "운영 요일과 개별 매장 영업시간은 휴게소에 확인해 주세요.",
    }]}
  />;
}
