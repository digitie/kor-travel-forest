import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { EvStations } from "@/components/ev-stations";

export default function EvStationsPage() {
  return <>
    <PageHeader {...PAGE_HEADINGS["/ev-stations"]} />
    <EvStations />
  </>;
}
