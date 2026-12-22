import { PAGE_HEADINGS } from "@/components/admin-nav";
import { PageHeader } from "@/components/admin-shell";
import { SourceFeatureExplorer } from "@/components/source-feature-explorer";

export default function TrailPointsPage() {
  return <><PageHeader {...PAGE_HEADINGS["/forests/points"]} /><SourceFeatureExplorer dataset="krmount_points" /></>;
}
