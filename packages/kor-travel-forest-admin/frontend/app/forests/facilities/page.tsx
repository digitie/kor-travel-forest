import { FacilityExplorer } from "@/components/facility-explorer";
import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";

export default function FacilitiesPage() {
  return <><PageHeader {...PAGE_HEADINGS["/forests/facilities"]} /><FacilityExplorer /></>;
}
