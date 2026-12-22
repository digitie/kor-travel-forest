import { MobilityPanel } from "@/components/mobility-panel";
import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { PublicParkingLots } from "@/components/public-parking-lots";

export default function ParkingLotsPage() {
  return <><PageHeader {...PAGE_HEADINGS["/parking-lots"]} description="주차장별 총면수·요금·운영시간과 연계 시설의 잔여면을 확인합니다." /><MobilityPanel dataset="parking" /><MobilityPanel dataset="parking-live" /><PublicParkingLots /></>;
}
